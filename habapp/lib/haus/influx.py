"""Schreibt Messwerte nach InfluxDB 2. Ist sie nicht erreichbar, warten die Werte auf der Platte."""
import atexit
import json
import logging
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from haus.datenpunkte import Eintrag
from haus.laeufe import melde

HOECHSTENS = 500 * 1024 ** 2      # Bytes im Puffer je Bucket, danach fallen die ältesten Werte weg
STAPEL = 5000
PAUSEN = [2, 5, 15, 30, 60]
log = logging.getLogger("haus.influx")


class Ganzzahl(int):
    """Für Felder, die in InfluxDB schon als integer angelegt sind: Ganzzahl(5)"""


class Abgewiesen(Exception):
    """InfluxDB nimmt genau diese Werte nicht an, ein neuer Versuch hilft nicht."""


class _KeineUmleitung(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_: Any) -> None:
        return None       # der Schlüssel geht nur an die eingetragene Adresse


_oeffner = urllib.request.build_opener(_KeineUmleitung)


def _name(text: object, zeichen: str) -> str:
    text = str(text).replace("\\", "\\\\").replace("\n", " ")
    for z in zeichen:
        text = text.replace(z, "\\" + z)
    return text


def _feld(wert: object) -> str | None:
    if isinstance(wert, bool):
        return "true" if wert else "false"
    if isinstance(wert, Ganzzahl):
        return f"{int(wert)}i"
    if isinstance(wert, (int, float)):       # immer als Kommazahl, sonst lehnt InfluxDB den Wechsel 230 / 230.5 ab
        return repr(float(wert)) if math.isfinite(wert) else None
    if wert is None:
        return None
    text = str(wert).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def zeile(messung: str, tags: Mapping[str, object], felder: Mapping[str, object], zeit_ms: int) -> str | None:
    """Eine Zeile im Line Protocol. None, wenn kein Feld einen Wert hat."""
    werte = [f"{_name(k, ',= ')}={w}" for k, v in felder.items() if (w := _feld(v)) is not None]
    if not werte:
        return None
    kopf = _name(messung, ", ") + "".join(
        f",{_name(k, ',= ')}={_name(v, ',= ')}" for k, v in sorted(tags.items()) if v not in (None, ""))
    return f"{kopf} {','.join(werte)} {zeit_ms}"


def zahlen(wert: Any, name: str = "value") -> dict[str, float]:
    """Alle Zahlen einer Nachricht als Felder, so wie Telegraf es macht: {"a": {"b": 1}} wird {"a_b": 1.0}, Texte und
    Schalter in JSON fallen weg. Eine einzelne Zahl kommt unter name, true und false zählen nicht."""
    if isinstance(wert, (dict, list)):
        felder = {}

        def geh(w: Any, pfad: list[str]) -> None:
            if isinstance(w, dict):
                for k, v in w.items():
                    geh(v, [*pfad, str(k)])
            elif isinstance(w, list):
                for i, v in enumerate(w):
                    geh(v, [*pfad, str(i)])
            elif isinstance(w, (int, float)) and not isinstance(w, bool):
                felder["_".join(pfad)] = float(w)
        geh(wert, [])
        return felder
    if isinstance(wert, bool):
        return {}
    try:
        return {name: float(wert)}
    except (TypeError, ValueError):
        return {}


def topic_tags(topic: str, muster: str) -> dict[str, str]:
    """Tags aus den Teilen eines Topics: topic_tags("a/bad/temp", "_/raum/name") ist {"raum": "bad", "name": "temp"}"""
    return {name: teil for name, teil in zip(muster.split("/"), topic.split("/"), strict=True) if name not in ("", "_")}


def sende(ziel: Eintrag, text: str, zeitlimit: float = 10) -> None:
    """Schickt Zeilen an InfluxDB. Fehler, die an den Werten liegen, kommen als Abgewiesen."""
    adresse = f"{ziel['url']}/api/v2/write?" + urllib.parse.urlencode(
        {"org": ziel["org"], "bucket": ziel["bucket"], "precision": "ms"})
    anfrage = urllib.request.Request(adresse, text.encode(), {
        "Authorization": f"Token {ziel['token']}", "Content-Type": "text/plain; charset=utf-8"})
    try:
        with _oeffner.open(anfrage, timeout=zeitlimit):
            return
    except urllib.error.HTTPError as fehler:
        roh = fehler.read(2000).decode("utf-8", "replace")
        try:
            grund = json.loads(roh)["message"]
        except (ValueError, KeyError, TypeError):
            grund = roh.strip()[:200]
        if fehler.code in (400, 413, 422):
            raise Abgewiesen(grund or f"Fehler {fehler.code}") from None
        if fehler.code in (401, 403):
            raise OSError("InfluxDB nimmt den Schlüssel nicht an oder er darf in diesen Bucket nicht schreiben") from None
        if fehler.code == 404:
            raise OSError(f"Organisation oder Bucket gibt es nicht ({grund})") from None
        raise OSError(f"InfluxDB antwortet mit Fehler {fehler.code}") from None
    except urllib.error.URLError as fehler:
        raise OSError(f"InfluxDB ist nicht erreichbar ({fehler.reason})") from None


def fassung(url: str, zeitlimit: float = 8) -> str | None:
    """Versionsnummer, falls die Datenbank sie nennt"""
    try:
        with _oeffner.open(url + "/health", timeout=zeitlimit) as antwort:
            return str(json.loads(antwort.read(5000)).get("version") or "").removeprefix("v")[:40] or None
    except (OSError, ValueError, AttributeError):
        return None


def teste(ziel: Eintrag) -> str | None:
    """None, wenn Adresse, Schlüssel und Bucket stimmen. Schreibt nichts: Die leere Anfrage weist InfluxDB erst nach
    der Prüfung von Schlüssel und Bucket ab."""
    try:
        sende(ziel, "", 8)
    except Abgewiesen as grund:
        text = str(grund).lower()
        return None if "points" in text or "empty" in text else f"InfluxDB meldet: {grund}"
    except (OSError, ValueError) as fehler:
        return str(fehler)
    return None


class Schreiber:
    """Schreibt in einen Bucket. Was InfluxDB nicht annimmt, wartet in Dateien und übersteht auch einen Neustart."""

    def __init__(self, ziel: Eintrag, ablage: Path) -> None:
        self.ziel, self.ablage = ziel, Path(ablage) / urllib.parse.quote(ziel["bucket"], safe="")
        self.ablage.mkdir(parents=True, exist_ok=True)
        self.wartend: deque[str] = deque()
        self.unterwegs: list[str] = []
        self.neu = threading.Event()
        self.geschrieben = self.ausgelagert = 0
        self.zuletzt: float | None = None
        self.fehler: str | None = None
        self._schloss, self._nummer = threading.Lock(), 0
        for datei in self._dateien():
            self.ausgelagert += datei.read_bytes().count(b"\n")
        if self.ausgelagert:
            self.neu.set()
        threading.Thread(target=self._laufe, name="influx", daemon=True).start()
        atexit.register(self.lagere_aus)

    def dazu(self, text: str) -> None:
        self.wartend.append(text)
        self.neu.set()

    def _dateien(self) -> list[Path]:
        return sorted(self.ablage.glob("*.lp"))

    def lagere_aus(self) -> None:
        """Verschiebt alles aus dem Speicher auf die Platte. Doppelt geschickte Werte überschreiben sich nur selbst."""
        with self._schloss:
            zeilen, self.unterwegs = self.unterwegs, []
            while self.wartend:
                zeilen.append(self.wartend.popleft())
            for i in range(0, len(zeilen), STAPEL):
                self._nummer += 1
                datei = self.ablage / f"{time.time_ns():020}-{self._nummer:06}.lp"
                neu = datei.with_suffix(".neu")
                neu.write_text("\n".join(zeilen[i:i + STAPEL]) + "\n", "utf-8")
                neu.rename(datei)
                self.ausgelagert += len(zeilen[i:i + STAPEL])
            self._begrenze()

    def _begrenze(self) -> None:
        dateien = self._dateien()
        zu_viel, weg = sum(d.stat().st_size for d in dateien) - HOECHSTENS, 0
        while zu_viel > 0:
            datei = dateien.pop(0)
            zu_viel -= datei.stat().st_size
            weg += datei.read_bytes().count(b"\n")
            datei.unlink()
        if weg:
            self.ausgelagert -= weg
            log.error("Der Puffer für InfluxDB ist voll, die ältesten %s Werte sind verloren", weg)

    def _sende(self, text: str, anzahl: int) -> None:
        try:
            sende(self.ziel, text)
        except Abgewiesen as grund:
            log.error("InfluxDB hat Werte für %s abgewiesen: %s", self.ziel["bucket"], grund)
            return
        self.geschrieben += anzahl
        self.zuletzt = time.time()

    def _leere(self) -> None:
        """Erst das Ausgelagerte, dann das Neue"""
        for datei in self._dateien():
            text = datei.read_text("utf-8")
            self._sende(text, text.count("\n"))
            datei.unlink()
            self.ausgelagert -= text.count("\n")
        while self.wartend:
            with self._schloss:
                self.unterwegs = [self.wartend.popleft() for _ in range(min(STAPEL, len(self.wartend)))]
            self._sende("\n".join(self.unterwegs), len(self.unterwegs))
            self.unterwegs = []

    def _laufe(self) -> None:
        versuch = 0
        while True:
            self.neu.wait()
            time.sleep(1)             # sammelt, was zusammen ankommt
            self.neu.clear()
            try:
                self._leere()
            except Exception as fehler:      # der Faden darf nie enden
                if str(fehler) != self.fehler:
                    log.warning("%s. Die Werte für %s warten, bis es wieder geht.", fehler, self.ziel["bucket"])
                self.fehler = str(fehler)
                try:
                    self.lagere_aus()
                except OSError as voll:
                    log.error("Der Puffer für InfluxDB lässt sich nicht schreiben: %s", voll)
                _melde(True)
                time.sleep(PAUSEN[min(versuch, len(PAUSEN) - 1)])
                versuch += 1
                self.neu.set()
                continue
            if self.fehler:
                log.info("InfluxDB nimmt wieder Werte für %s an", self.ziel["bucket"])
            war, self.fehler, versuch = self.fehler, None, 0
            _melde(bool(war))


_schreiber: dict[tuple[str, str], Schreiber] = {}        # {(Ziel, Bucket): Schreiber}, "" ist das Ziel aus den Einstellungen ohne Namen
_anlegen = threading.Lock()
_stand: dict[str, Any] = {"gemeldet": 0, "hinweise": set()}


def _melde(sofort: bool) -> None:
    if sofort or time.monotonic() - _stand["gemeldet"] > 10:
        _stand["gemeldet"] = time.monotonic()
        je_ziel: dict[str, list[Schreiber]] = {}
        for (ziel, _), s in list(_schreiber.items()):
            je_ziel.setdefault(ziel, []).append(s)
        melde("influx", {ziel: {
            "geschrieben": sum(s.geschrieben for s in alle), "zuletzt": max(s.zuletzt or 0 for s in alle),
            "wartend": sum(s.ausgelagert + len(s.wartend) for s in alle),
            "fehler": next((s.fehler for s in alle if s.fehler), None)} for ziel, alle in je_ziel.items()})


def _ziel(name: str) -> Eintrag | None:
    """Adresse, Organisation, Bucket und Schlüssel, None, wenn das Ziel nicht eingerichtet ist"""
    if name:
        weitere: dict[str, Eintrag] = json.loads(os.environ.get("INFLUX_WEITERE") or "{}")
        return weitere.get(name)
    ziel = {k: os.environ.get("INFLUX_" + k.upper(), "") for k in ("url", "org", "bucket", "token")}
    return ziel if ziel["url"] else None


def rette() -> None:
    """Alles, was noch im Speicher ist, auf die Platte. Für den Abbruch von HABApp, siehe haus/start.py"""
    for s in list(_schreiber.values()):
        try:
            s.lagere_aus()
        except OSError as fehler:
            log.error("Der Puffer für InfluxDB lässt sich nicht schreiben: %s", fehler)


def schreibe(messung: str, tags: Mapping[str, object], felder: Mapping[str, object], bucket: str | None = None,
             ziel: str | None = None) -> None:
    name = ziel or ""
    daten = _ziel(name)
    if not daten or os.environ.get("NUR_LESEN") == "true":
        if name not in _stand["hinweise"]:
            _stand["hinweise"].add(name)
            log.warning("Werte gehen nicht nach InfluxDB%s: %s", f" ({name})" if name else "",
                        "„Nur zuhören“ ist an" if daten else "In den Einstellungen ist dieses Ziel nicht eingetragen"
                        if name else "In den Einstellungen ist keine InfluxDB eingetragen")
        return
    if text := zeile(messung, tags, felder, int(time.time() * 1000)):
        bucket = bucket or daten["bucket"]
        if (name, bucket) not in _schreiber:
            with _anlegen:
                if (name, bucket) not in _schreiber:
                    puffer = Path(os.environ["INFLUX_PUFFER"])       # je Ziel ein eigener Ordner
                    _schreiber[name, bucket] = Schreiber(
                        {**daten, "bucket": bucket}, puffer.with_name(puffer.name + "-ziele") / name if name else puffer)
        _schreiber[name, bucket].dazu(text)
