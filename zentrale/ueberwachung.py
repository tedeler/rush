"""Überwacht Geräte, Dienste und Grenzwerte aus den Tabellen.

Läuft in der Zentrale statt in HABApp, damit ein hängendes oder abgestürztes Skript die Überwachung nicht mitreißt.
"""
import asyncio
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import aiohttp
import aiomqtt
from HABApp.mqtt.mqtt_payload import get_msg_payload

from haus import tabellen
from haus.wandeln import Wert
from zentrale import zertifikate
from zentrale.ablage import Einstellbar, Uhr
from zentrale.grenzwerte import Grenzwert
from zentrale.hosts import Hosts
from zentrale.motor import Protokoll
from zentrale.mqtt import MAX_TOPICS, Beobachter
from zentrale.sensoren import Sensoren
from zentrale.stoerungen import Stoerungen
from zentrale.tabellen import wie_habapp

TAKT = 1
ERSTE_PRUEFUNG = 5       # Sekunden nach dem Start


async def pruefe(dienst: dict[str, Any], zeitlimit: int = 10) -> str | None:
    """Gibt None zurück, wenn der Dienst antwortet, sonst den Grund."""
    try:
        async with asyncio.timeout(zeitlimit):
            if "tcp" in dienst:
                host, _, port = dienst["tcp"].rpartition(":")
                _, schreiber = await asyncio.open_connection(host, int(port))
                schreiber.close()
                return None
            # Erreichbarkeit zählt, nicht das Zertifikat: Proxmox und Co. sind selbstsigniert
            async with aiohttp.ClientSession() as sitzung, sitzung.get(dienst["http"], ssl=False) as antwort:
                # 401/403 heißt: läuft, verlangt nur eine Anmeldung. Traefik meldet fehlende Router mit 404.
                if antwort.status < 400 or antwort.status in (401, 403):
                    return None
                return f"HTTP {antwort.status}"
    except TimeoutError:
        return f"keine Antwort in {zeitlimit} s"
    except Exception as fehler:          # auch eine unmögliche Adresse ist nur ein nicht erreichbarer Dienst
        return f"{type(fehler).__name__}: {fehler}"


def _lies(roh: Any) -> Wert:
    try:
        return wie_habapp(roh)
    except (ValueError, RecursionError):
        return None


class Ueberwachung:
    def __init__(self, protokoll: Protokoll, einstellungen: Einstellbar, beobachter: Beobachter, stoerungen: Stoerungen, ordner: Path,
                 pruefer: Callable[[dict[str, Any]], Awaitable[str | None]] = pruefe, uhr: Uhr = time.time,
                 lies_zertifikat: Callable[[str], Awaitable[zertifikate.Gueltig | None]] = zertifikate.lies,
                 hosts: Hosts | None = None) -> None:
        """ordner: die Tabellen, die gerade live sind"""
        self.protokoll, self.einstellungen, self.beobachter, self.stoerungen = protokoll, einstellungen, beobachter, stoerungen
        self.ordner, self.uhr, self._pruefer, self._lies_zertifikat, self.hosts = ordner, uhr, pruefer, lies_zertifikat, hosts
        self.geraete: dict[str, dict[str, Any]] = {}        # {Name: Eintrag, Zustand seit zeit, Beginn der laufenden Frist}
        self.dienste: dict[str, dict[str, Any]] = {}        # {Name: Eintrag, Zustand seit zeit, letzte Prüfung}
        self.grenzwerte: dict[str, Grenzwert] = {}
        self._grenzen_je_topic: dict[str, list[Grenzwert]] = {}      # merkt sich, welche Grenzwerte zu einem Topic gehören
        self.sensoren = Sensoren(beobachter, einstellungen)
        self._nach_topic: dict[str, list[str]] = {}
        self._fassung: dict[str, Any] = {}
        self._aufgabe: asyncio.Task[None] | None = None
        self._pruefungen: set[asyncio.Task[None]] = set()

    async def starte(self) -> None:
        self.beobachter.hoerer = self.nachricht
        self._aufgabe = asyncio.create_task(self._laufe())

    async def beende(self) -> None:
        aufgaben = [a for a in (self._aufgabe, *self._pruefungen) if a]
        for a in aufgaben:
            a.cancel()
        await asyncio.gather(*aufgaben, return_exceptions=True)

    async def _laufe(self) -> None:
        while True:
            try:
                await self.runde()
            except Exception as fehler:      # die Schleife muss weiterlaufen
                self.protokoll.dazu("ERROR", "ueberwachung", f"{type(fehler).__name__}: {fehler}")
            await asyncio.sleep(TAKT)

    async def runde(self) -> None:
        await self._lies_tabellen()
        jetzt = self.uhr()
        if self.beobachter.verbunden:        # ohne Broker ist jedes Gerät stumm, das ist dann nicht sein Fehler
            for name, g in self.geraete.items():
                frist = g["eintrag"]["stumm_nach"]
                if jetzt - (self.frist_seit(name) or 0) > frist:
                    self._setze(f"geraet/{name}", g, True, f"seit {frist} s kein Wert")
        for name, w in self.grenzwerte.items():
            w.pruefe(jetzt)
            if w.zustand != "unbekannt":
                self.stoerungen.setze(f"grenzwert/{name}", name, w.zustand, w.grund, w.eintrag.get("sofort", True), "kritisch")
        for name, d in self.dienste.items():
            if not d["laeuft"] and jetzt >= d["naechste"]:
                d.update(laeuft=True, naechste=jetzt + d["eintrag"].get("alle", 60))
                aufgabe = asyncio.create_task(self._pruefe(name, d))
                self._pruefungen.add(aufgabe)
                aufgabe.add_done_callback(self._pruefungen.discard)
            self._bewerte_zertifikat(name, d, jetzt)
        if self.hosts:
            self.hosts.runde(self.beobachter.verbunden_seit if self.beobachter.verbunden else None)
        self.stoerungen.runde()
        await self.sensoren.zeige({
            **(self.hosts.sensoren() if self.hosts else {}),
            **{f"geraet/{n}": (n.replace("/", " "), g["zustand"]) for n, g in self.geraete.items()},
            **{f"dienst/{n}": (n, d["zustand"]) for n, d in self.dienste.items()},
            **{f"grenzwert/{n}": (n, w.zustand) for n, w in self.grenzwerte.items()},
            **{f"zertifikat/{n}": (f"Zertifikat {n}", d["zertifikat"]["zustand"]) for n, d in self.dienste.items() if d["zertifikat"]}})

    # ---- Tabellen ----

    async def _lies_tabellen(self) -> None:
        """Neu gelesen wird nur nach einer Änderung. Wer schon überwacht wurde, behält seinen Stand."""
        def dienste(datei: Path) -> tuple[list[dict[str, Any]], ...]:
            return tabellen.dienste(datei), tabellen.grenzwerte(datei), tabellen.wartung(datei), [tabellen.hosts(datei)]
        tabellenarten: tuple[tuple[str, Callable[[Path], Any], Callable[[Any], None]], ...] = (
            ("topics.yml", tabellen.topics, self._uebernimm_werte),
            ("dienste.yml", dienste, self._uebernimm_dienste))
        for name, lies, uebernimm in tabellenarten:
            datei = self.ordner / name
            if not datei.exists():
                continue
            s = datei.stat()
            fassung = s.st_mtime_ns, s.st_ino, s.st_size
            if self._fassung.get(name) == fassung:
                continue
            self._fassung[name] = fassung    # auch bei einem Fehler, sonst käme er jede Sekunde
            uebernimm(await asyncio.to_thread(lies, datei))

    def _uebernimm_werte(self, daten: tuple[list[dict[str, Any]], list[dict[str, Any]]]) -> None:
        alt, jetzt = self.geraete, self.uhr()
        self.geraete, self._nach_topic = {}, {}
        for e in daten[0]:
            if "stumm_nach" not in e:
                continue
            name = e["nach"].removeprefix(tabellen.PREFIX)
            g = alt.get(name)
            if not g or g["eintrag"]["von"] != e["von"]:
                g = {"zustand": "unbekannt", "zeit": None, "beginn": jetzt}
            self.geraete[name] = g
            g["eintrag"] = e
            self._nach_topic.setdefault(e["von"], []).append(name)
        self.stoerungen.verbinde("geraet", {n: g["eintrag"] for n, g in self.geraete.items()})
        self.stoerungen.behalte("geraet", {n for n, g in self.geraete.items() if g is alt.get(n)})

    def _uebernimm_dienste(self, daten: tuple[list[dict[str, Any]], ...]) -> None:
        liste, grenzwerte, self.stoerungen.ruhe.wartungen, (ohne,) = daten
        self._uebernimm_grenzwerte(grenzwerte)
        if self.hosts:
            self.hosts.ohne = ohne
        alt, jetzt = self.dienste, self.uhr()
        self.dienste = {}
        for e in liste:
            d = alt.get(e["name"])
            if not d or any(d["eintrag"].get(k) != e.get(k) for k in ("http", "tcp")):
                d = {"zustand": "unbekannt", "zeit": None, "fehler": 0, "grund": None, "geprueft": None, "laeuft": False,
                     "zertifikat": None, "zertifikat_naechste": 0}
            if e.get("zertifikat") is False:
                d.update(zertifikat=None, zertifikat_naechste=0)
            d.update(eintrag=e, naechste=min(d.get("naechste", jetzt + ERSTE_PRUEFUNG), jetzt + e.get("alle", 60)))
            self.dienste[e["name"]] = d
        self.stoerungen.verbinde("dienst", {e["name"]: e for e in liste})
        self.stoerungen.behalte("dienst", {n for n, d in self.dienste.items() if d is alt.get(n)})
        self.stoerungen.behalte("zertifikat", {n for n, d in self.dienste.items() if d["zertifikat"]})

    def _uebernimm_grenzwerte(self, liste: list[dict[str, Any]]) -> None:
        alt, jetzt = self.grenzwerte, self.uhr()
        self.grenzwerte, self._grenzen_je_topic = {}, {}
        for e in liste:
            w = alt.get(e["name"])
            if not w or w.eintrag != e:          # geänderte Grenzen gelten sofort für die Werte, die schon da sind
                w = Grenzwert(e)
                for topic, t in self.beobachter.topics.items():
                    if w.passt(topic):
                        w.nimm(topic, _lies(t["roh"]), jetzt)
            self.grenzwerte[e["name"]] = w
        self.stoerungen.verbinde("grenzwert", {e["name"]: e for e in liste})
        self.stoerungen.behalte("grenzwert", {n for n, w in self.grenzwerte.items() if w is alt.get(n)})

    # ---- Prüfen ----

    def frist_seit(self, name: str) -> float | None:
        """Nach einem Verbindungsaufbau bekommt jedes Gerät erst wieder seine volle Zeit."""
        g = self.geraete.get(name)
        return max(g["beginn"], self.beobachter.verbunden_seit) if g else None

    def nachricht(self, n: aiomqtt.Message) -> None:
        """Bekommt jede Nachricht vom Broker. Nur ein brauchbarer Wert zählt."""
        self._nimm_messwert(n)
        if self.hosts:
            self.hosts.nachricht(n)
        for name in self._nach_topic.get(n.topic.value, ()):
            g = self.geraete[name]
            try:
                tabellen.wandle(g["eintrag"], get_msg_payload(n)[1])
            except Exception:                # Unbrauchbares meldet schon die Vereinheitlichung
                continue
            g["beginn"] = self.uhr()
            self._setze(f"geraet/{name}", g, False)

    def _nimm_messwert(self, n: aiomqtt.Message) -> None:
        if not self.grenzwerte:
            return
        topic = n.topic.value
        if (dazu := self._grenzen_je_topic.get(topic)) is None:
            dazu = [w for w in self.grenzwerte.values() if w.passt(topic)]
            if len(self._grenzen_je_topic) < MAX_TOPICS:
                self._grenzen_je_topic[topic] = dazu
        if dazu:
            roh = _lies(n.payload)
            for w in dazu:
                w.nimm(topic, roh, self.uhr())

    async def _pruefe(self, name: str, d: dict[str, Any]) -> None:
        try:
            grund = await self._pruefer(d["eintrag"])
            if grund is None:
                await self._hole_zertifikat(d)
        finally:
            d["laeuft"] = False
        if self.dienste.get(name) is not d:      # inzwischen gelöscht oder geändert
            return
        d.update(geprueft=self.uhr(), grund=grund, fehler=0 if grund is None else d["fehler"] + 1)
        if grund is None or d["fehler"] >= d["eintrag"].get("fehlversuche", 3):
            self._setze(f"dienst/{name}", d, grund is not None, grund or "")

    async def _hole_zertifikat(self, d: dict[str, Any]) -> None:
        e = d["eintrag"]
        if not e.get("http", "").startswith("https://") or e.get("zertifikat") is False or self.uhr() < d["zertifikat_naechste"]:
            return
        try:
            gueltig = await self._lies_zertifikat(e["http"])
        except OSError:                          # der Dienst antwortet, also ist das vorübergehend. Der letzte Stand gilt weiter
            d["zertifikat_naechste"] = self.uhr() + zertifikate.ABSTAND_FEHLER
            return
        d["zertifikat_naechste"] = self.uhr() + zertifikate.ABSTAND
        neu = {"zustand": "unbekannt", "zeit": None, "grund": ""}
        d["zertifikat"] = {**(d["zertifikat"] or neu), "gueltig": gueltig} if gueltig else None

    def _bewerte_zertifikat(self, name: str, d: dict[str, Any], jetzt: float) -> None:
        if not (z := d["zertifikat"]):
            return
        stufe, z["grund"] = zertifikate.bewerte(z["gueltig"], jetzt)
        if stufe != z["zustand"]:
            z.update(zustand=stufe, zeit=jetzt)
        self.stoerungen.setze(f"zertifikat/{name}", f"Zertifikat von {name}", stufe, z["grund"],
                              d["eintrag"].get("sofort", True), "kritisch")

    def _setze(self, pfad: str, s: dict[str, Any], gestoert: bool, grund: str = "") -> None:
        neu = "gestört" if gestoert else "ok"
        if neu != s["zustand"]:
            s.update(zustand=neu, zeit=self.uhr())
        art, _, name = pfad.partition("/")
        self.stoerungen.setze(pfad, name, neu, grund, s["eintrag"].get("sofort", True),
                              "nicht erreichbar" if art == "dienst" else "meldet sich nicht")
