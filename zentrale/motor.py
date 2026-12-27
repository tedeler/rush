"""Startet HABApp als eigenen Prozess, überwacht es und sammelt sein Protokoll."""
import asyncio
import hashlib
import json
import os
import re
import shutil
import signal
import sys
import time
from collections import deque
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from zentrale.ablage import DATEN, LAUF, Einstellbar
from zentrale.alarme import Alarme
from zentrale.laeufe import Laeufe
from zentrale.laufzeit import Laufzeit

PAUSEN = (1, 2, 5, 10, 30, 60)
SYSTEMREGEL = "00_system.py"
PULS, HAENGT = 5, 60          # Abstand der Lebenszeichen, und nach so vielen Sekunden ohne gilt HABApp als hängend


class Protokoll:
    def __init__(self, laenge: int = 3000) -> None:
        self.zeilen: deque[dict[str, Any]] = deque(maxlen=laenge)
        self.nummer = 0
        self.hoerer: Callable[[dict[str, Any]], None] | None = None

    def dazu(self, stufe: str, quelle: str, text: str, zeit: float | None = None, problem: str | None = None) -> None:
        """problem: Kennung für etwas, das wieder in Ordnung kommen kann. Ein ERROR damit öffnet es, ein INFO schließt es."""
        self.nummer += 1
        eintrag = {"nr": self.nummer, "zeit": zeit or time.time(), "stufe": stufe, "quelle": quelle, "text": text}
        self.zeilen.append(eintrag)
        if self.hoerer:
            self.hoerer({**eintrag, "problem": problem})
        print(f"{stufe:7} {quelle} | {text}", flush=True)


class Motor:
    def __init__(self, protokoll: Protokoll, einstellungen: Einstellbar, laeufe: Laeufe, alarme: Alarme, laufzeit: Laufzeit) -> None:
        self.protokoll, self.einstellungen = protokoll, einstellungen
        self.laeufe, self.alarme, self.laufzeit = laeufe, alarme, laufzeit
        self.ordner: Path | None = None                          # Version, aus der HABApp läuft
        self.prozess: asyncio.subprocess.Process | None = None
        self._aufgabe: asyncio.Task[None] | None = None
        self.zustand, self.seit, self.neustarts = "aus", time.time(), 0
        self.bereit = asyncio.Event()
        self.fehler: dict[str, Any] = {}                         # Skript → letzter Fehler
        self.geladen: dict[str, float] = {}                      # Skript → Zeitpunkt
        self.influx: dict[str, dict[str, Any]] = {}              # {Ziel: letzter Stand der Übertragung nach InfluxDB}
        self.still: dict[str, int] = {}                          # {Teil von HABApp: so oft blieb sein Lebenszeichen zuletzt aus}
        self._spur: list[str] | None = None                      # während eines Abbruchs: was HABApp gerade tat
        self._haengt: str | None = None                          # Grund für einen Abbruch
        self.erkannt: dict[str, list[dict[str, Any]]] = {}       # {Skript: Geräte, die es mit erkenne() gefunden hat}
        self._letzter: str | None = None                         # Skript, zu dem gerade ein Traceback durchläuft
        self._schloss = asyncio.Lock()

    def _setze(self, zustand: str) -> None:
        if zustand != self.zustand:
            self.zustand, self.seit = zustand, time.time()

    # ---- Dateien ----

    def richte_ein(self, ordner: Path) -> None:
        """Legt Skripte und Tabellen für HABApp bereit. HABApp lädt danach nur geänderte Dateien neu."""
        for name in ("regeln", "tabellen"):
            (LAUF / name).mkdir(parents=True, exist_ok=True)
        quelle = ordner / "skripte"
        for datei in (LAUF / "tabellen").glob("*.yml"):      # eine Tabelle, die es in dieser Version nicht gibt, gilt auch nicht mehr
            if not (quelle / "tabellen" / datei.name).exists():
                datei.unlink()
        for datei in quelle.glob("tabellen/*.yml"):
            _schreibe(LAUF / "tabellen" / datei.name, datei.read_text("utf-8"))
        # Alle Skripte kommen in einen Ordner. Wo sie im Repository liegen, ist für HABApp egal: Wer eines verschiebt,
        # ändert hier nichts, und seine Timer laufen weiter. Dass kein Name doppelt vorkommt, prüfen die Tests.
        aus = ausgeschaltet(quelle / "tabellen/ausgeschaltet.yml")
        soll = {d.name: d.read_text("utf-8") for d in quelle.glob("regeln/**/*.py") if d.name not in aus}
        # HABApp lädt eine Datei nur bei neuem Inhalt. Die Prüfsumme sorgt dafür, dass neue Tabellen ankommen.
        summe = hashlib.sha256()
        for datei in sorted((LAUF / "tabellen").iterdir()):
            summe.update(datei.read_bytes())
        soll[SYSTEMREGEL] = (ordner / "habapp/rules/system.py").read_text("utf-8") + \
            f"\n# Tabellen: {summe.hexdigest()}\n"
        for datei in (LAUF / "regeln").iterdir():
            if datei.name not in soll:
                shutil.rmtree(datei) if datei.is_dir() else datei.unlink()
                self.fehler.pop(datei.name, None)
                self.geladen.pop(datei.name, None)
                self.erkannt.pop(datei.name, None)
        for name, inhalt in soll.items():
            if _schreibe(LAUF / "regeln" / name, inhalt):
                self.fehler.pop(name, None)
                self.erkannt.pop(name, None)

    # ---- Prozess ----

    def pid(self) -> int | None:
        return self.prozess.pid if self.prozess and self.prozess.returncode is None else None

    async def starte(self, ordner: Path) -> None:
        async with self._schloss:
            await self._halte_an()
            self.ordner = ordner
            self.richte_ein(ordner)
            self._aufgabe = asyncio.create_task(self._halte_am_laufen())

    async def beende(self) -> None:
        async with self._schloss:
            await self._halte_an()

    async def _halte_an(self) -> None:
        self.bereit.clear()
        if self._aufgabe:
            self._aufgabe.cancel()
            await asyncio.gather(self._aufgabe, return_exceptions=True)
            self._aufgabe = None
        if self.prozess and self.prozess.returncode is None:
            self.prozess.terminate()
            try:   # HABApp wartet sonst auf laufende Prüfungen von Diensten, die nicht antworten
                await asyncio.wait_for(self.prozess.wait(), 4)
            except TimeoutError:
                self._toete()
                await self.prozess.wait()
        self._setze("aus")

    async def _halte_am_laufen(self) -> None:
        versuch = 0
        while True:
            begonnen = time.monotonic()
            try:
                code = await self._lauf()
            except OSError as fehler:
                code = str(fehler)
            self.bereit.clear()
            self._setze("abgestürzt")
            versuch = 0 if time.monotonic() - begonnen > 120 else versuch + 1
            pause = PAUSEN[min(versuch, len(PAUSEN)) - 1] if versuch else 1
            self.neustarts += 1
            self.protokoll.dazu("ERROR", "zentrale", f"HABApp wurde beendet ({code}). Neustart in {pause} s.", problem="motor")
            await asyncio.sleep(pause)

    async def _lauf(self) -> str:
        self._setze("startet")
        self.fehler.clear()
        self.geladen.clear()
        self.influx, self.still, self._spur, self._haengt = {}, {}, None, None
        self.erkannt.clear()
        self.laufzeit.neustart()
        ordner, mqtt = self.ordner, self.einstellungen["mqtt"]
        assert ordner is not None
        (DATEN / "log").mkdir(exist_ok=True)
        prozess = self.prozess = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "haus.start", "--config", str(ordner / "habapp"), cwd=ordner, env={
                "PATH": os.environ["PATH"], "HOME": str(DATEN), "TZ": os.environ.get("TZ", "Europe/Berlin"),
                "LANG": "C.UTF-8", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONPATH": str(ordner / "habapp/lib"), "HAUS_TABELLEN": str(LAUF / "tabellen"),
                "HAUS_REGELN": str(LAUF / "regeln"), "HAUS_LOG": str(DATEN / "log"),
                "MQTT_HOST": mqtt["host"], "MQTT_PORT": str(mqtt["port"]), "MQTT_USER": mqtt["nutzer"],
                "MQTT_PASS": mqtt["passwort"], "MQTT_TLS": str(bool(mqtt["tls"])).lower(),
                "MQTT_UNGEPRUEFT": str(bool(mqtt["tls"] and mqtt["ungeprueft"])).lower(),
                "RUSH_MELDUNGEN": "true", "NUR_LESEN": str(bool(mqtt["nur_lesen"])).lower(),
                "FEIERTAGE_LAND": self.einstellungen["feiertage"]["land"],
                "INFLUX_PUFFER": str(DATEN / "influx"),
                **{"INFLUX_" + k.upper(): v for k, v in self.einstellungen["influx"].items()},
                "INFLUX_WEITERE": json.dumps(self.einstellungen["influx_weitere"])},
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            limit=1 << 20, start_new_session=True)
        assert prozess.stdout
        wache = asyncio.create_task(self._warte_auf_stillstand())
        try:
            while True:
                try:
                    zeile = await prozess.stdout.readline()
                except ValueError:      # überlange Zeile
                    continue
                if not zeile:
                    break
                self._zeile(zeile.decode("utf-8", "replace").rstrip())
            code = await prozess.wait()
        finally:
            wache.cancel()
        self._toete()
        return self._haengt or f"Code {code}"

    async def _warte_auf_stillstand(self) -> None:
        """Ein hängendes HABApp stürzt nicht ab. Bleibt ein Lebenszeichen zu lange aus, wird es beendet.

        Gezählt wird statt auf die Uhr gesehen: War der ganze Rechner angehalten, ist HABApp nicht schuld."""
        while True:
            await asyncio.sleep(PULS)
            if not self.bereit.is_set():      # vorher gibt es noch keine Lebenszeichen
                self.still.clear()
                continue
            for teil in ("ablauf", "faeden"):
                self.still[teil] = self.still.get(teil, 0) + 1
            if max(self.still.values()) * PULS > HAENGT:
                await self._brich_ab()
                return

    async def _brich_ab(self) -> None:
        """Lässt sich zeigen, wo die Skripte stehen, und beendet HABApp."""
        self._spur = []
        self._signal(signal.SIGUSR1)
        await asyncio.sleep(1)
        stellen, self._spur = haenger(self._spur), None
        self._haengt = f"reagiert seit {HAENGT} s nicht mehr" + (f", steht in {', '.join(stellen)}" if stellen else "")
        self._signal(signal.SIGUSR2)          # rettet noch die Messwerte für InfluxDB, siehe haus/start.py
        for _ in range(50):
            if self.prozess is None or self.prozess.returncode is not None:
                break
            await asyncio.sleep(0.1)
        self._toete()

    def _signal(self, zeichen: signal.Signals) -> None:
        try:
            if self.prozess:
                self.prozess.send_signal(zeichen)
        except ProcessLookupError:            # gerade von selbst beendet
            pass

    def _toete(self) -> None:
        """HABApp und alle Programme, die ein Skript gestartet hat. Sie hielten sonst die Ausgabe offen."""
        try:
            if self.prozess:
                os.killpg(self.prozess.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def _meldung(self, art: str, daten: dict[str, Any]) -> None:
        if art == "influx":
            self.influx = daten
        elif art == "puls":
            self.still[daten["teil"]] = 0
        elif art == "erkannt":
            self.erkannt[daten["skript"]] = daten["geraete"]
        elif art == "lauf":
            self.laeufe.dazu(daten)
        elif art == "viele":
            self.laeufe.dazu_viele(daten)
        elif art == "laufzeit":
            self.laufzeit.dazu(daten)

    def _zeile(self, zeile: str) -> None:
        try:
            e = json.loads(zeile)
            if "rush" in e:
                self._meldung(e["rush"], e["daten"])
                return
            stufe, quelle, text, zeit = e["stufe"], e["quelle"], e["text"], e["zeit"]
        except (ValueError, KeyError, TypeError):
            if self._spur is not None and re.match(r'Thread 0x|Current thread|  File "|  \.\.\.|Stack \(|$', zeile):
                self._spur.append(zeile)
            elif zeile.strip() and not re.search(r"[|_]{2}|\x1b\[|^\s+[\d.]+$", zeile):   # ohne das Startlogo von HABApp
                self.protokoll.dazu("INFO", "HABApp", zeile)
            return
        if "does not exist (yet)! self.listen_event" in text:   # bei reinen MQTT-Topics normal
            return
        self.protokoll.dazu(stufe, quelle, text, zeit)
        if fund := re.match(r'Added rule ".*" from rules/(\S+\.py)', text):
            self.geladen[fund[1]] = zeit
            if fund[1] == SYSTEMREGEL:
                self._setze("läuft")
                self.protokoll.dazu("INFO", "zentrale", "Die Skripte laufen", problem="motor")
                self.bereit.set()
        if stufe in ("ERROR", "CRITICAL"):
            if fund := re.search(re.escape(str(LAUF / "regeln")) + r"/(\w+\.py)", text):
                self._letzter = fund[1]
            if self._letzter and (re.match(r"\w*(Error|Exception|Interrupt)\b.*", text) or
                                  self._letzter not in self.fehler):
                self.fehler[self._letzter] = {"text": text, "zeit": zeit}
        else:
            self._letzter = None


def haenger(spur: Sequence[str]) -> list[str]:
    """Stellen in eigenen Skripten, an denen die Fäden stehen. In der Spur steht je Faden der letzte Aufruf oben."""
    stellen, gefunden = [], False
    for zeile in spur:
        if not zeile.startswith("  "):
            gefunden = False
        elif not gefunden and (fund := re.search(r'/regeln/(\S+\.py)", line (\d+)', zeile)) and fund[1] != SYSTEMREGEL:
            stellen.append(f"{fund[1]} Zeile {fund[2]}")
            gefunden = True
    return list(dict.fromkeys(stellen))[:5]


def ausgeschaltet(datei: Path) -> set[str]:
    from ruamel.yaml import YAML
    if not datei.exists():
        return set()
    return set(YAML(typ="safe").load(datei.read_text("utf-8")) or [])


def _schreibe(ziel: Path, inhalt: str) -> bool:
    if ziel.exists() and ziel.read_text("utf-8") == inhalt:
        return False
    neu = LAUF / f".{ziel.name}.neu"
    neu.write_text(inhalt, "utf-8")
    os.replace(neu, ziel)
    return True
