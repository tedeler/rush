"""Meldet RUSH, wann ein Skript womit aufgerufen wurde und was es daraufhin gesendet hat."""
import contextvars
import functools
import inspect
import itertools
import json
import os
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from haus import laufzeit
from haus.wandeln import Wert

if TYPE_CHECKING:
    from haus.regel import Regel

EIGENE = Path(__file__).parent
GRENZE = 500      # Zeichen je Wert
_lauf: contextvars.ContextVar["Still | str | None"] = contextvars.ContextVar("lauf", default=None)
_nummer = itertools.count(1)
DAVOR = 10        # frühere Werte je Topic
TOPICS = 1000     # je Skript
_viele: dict[str, dict[str, Any]] = {}       # {Skript: Zähler und eine Gruppe je Topic}
_schloss = threading.Lock()


class Still:
    """Einer von vielen gleichen Aufrufen. Sie werden je Topic zusammengefasst, statt einzeln im Protokoll zu stehen."""

    def __init__(self, regel: "Regel", anlass: str, topic: str | None, wert: Wert) -> None:
        self.schritte: list[dict[str, Any]] = []
        jetzt, text = time.time(), als_text(wert)[:GRENZE]
        with _schloss:
            v = _viele.setdefault(regel.datei, {"seit": jetzt, "anzahl": 0, "gruppen": {}, "neu": set(), "wartet": False})
            if topic not in v["gruppen"] and len(v["gruppen"]) >= TOPICS:
                topic, anlass = None, "Weitere Topics"
            g = v["gruppen"].setdefault(topic, {"anlass": anlass, "topic": topic, "anzahl": 0, "davor": deque(maxlen=DAVOR)})
            if g["anzahl"]:
                g["davor"].appendleft({"zeit": g["zeit"], "wert": g["wert"]})
            g.update(anzahl=g["anzahl"] + 1, zeit=jetzt, wert=text, schritte=self.schritte)
            v["anzahl"] += 1
            v["neu"].add(topic)
            if v["wartet"] or os.environ.get("RUSH_MELDUNGEN") != "true":
                return
            v["wartet"] = True
        uhr = threading.Timer(2, melde_viele, [regel.datei])      # gesammelt, sonst wäre es wieder zu viel
        uhr.daemon = True
        uhr.start()

    def schritt(self, art: str, daten: Any) -> None:
        if len(self.schritte) < 20:
            self.schritte.append({
                "zeit": time.time(), "art": art, "topic": daten.get("topic"),
                "wert": als_text(daten.get("wert"))[:GRENZE], "text": als_text(daten.get("text"))[:GRENZE],
                "gesendet": daten.get("gesendet", True)})


def melde_viele(skript: str) -> None:
    """Schickt die Gruppen, in denen sich seit dem letzten Mal etwas getan hat."""
    with _schloss:
        if not (v := _viele.get(skript)):
            return
        gruppen = [{**(g := v["gruppen"][t]), "davor": list(g["davor"]), "schritte": list(g["schritte"])} for t in v["neu"]]
        v["neu"], v["wartet"] = set(), False
        kopf = {"skript": skript, "seit": v["seit"], "anzahl": v["anzahl"]}
    for g in gruppen:
        melde("viele", {**kopf, "gruppe": g})


def als_text(wert: object) -> str:
    if wert is None:
        return ""
    if isinstance(wert, (bool, dict, list)):
        return json.dumps(wert, ensure_ascii=False)
    return str(wert)


def melde(quelle: str, daten: dict[str, Any]) -> None:
    """Eine Zeile an RUSH, am Protokoll vorbei. Außerhalb von RUSH, zum Beispiel in Tests, passiert nichts."""
    if os.environ.get("RUSH_MELDUNGEN") == "true":
        sys.stdout.write(json.dumps({"rush": quelle, "daten": daten}, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def dateiname() -> str:
    """Datei des Skripts, das gerade angelegt wird: die erste aufrufende Stelle außerhalb von haus und HABApp"""
    ebene = sys._getframe(1)
    while ebene.f_back and (Path(ebene.f_code.co_filename).is_relative_to(EIGENE) or
                            ebene.f_globals.get("__name__", "").startswith("HABApp")):
        ebene = ebene.f_back
    return Path(ebene.f_code.co_filename).name


def _melde_lauf(regel: "Regel", art: str, lauf: str, **daten: Any) -> None:
    for name in ("wert", "text"):
        if name in daten:
            daten[name] = als_text(daten[name])[:GRENZE]
    melde("lauf", {"lauf": lauf, "skript": regel.datei, "zeit": time.time(), "art": art, **daten})


def _beginne(regel: "Regel", anlass: str, topic: str | None = None, wert: Wert = None) -> str:
    lauf = f"{time.time_ns()}-{next(_nummer)}"
    _melde_lauf(regel, "aufruf", lauf, anlass=anlass, topic=topic, wert=wert)
    return lauf


def schritt(regel: "Regel", art: str, **daten: Any) -> None:
    """Was ein Skript tut. Gehört zum laufenden Aufruf."""
    if art == "fehler":
        laufzeit.fehler(regel)
    if isinstance(lauf := _lauf.get(), Still):
        lauf.schritt(art, daten)
        return
    _melde_lauf(regel, art, lauf or _beginne(regel, "Ohne erkannten Auslöser"), **daten)


def _fehler(regel: "Regel", fehler: Exception) -> None:
    schritt(regel, "fehler", text=f"{type(fehler).__name__}: {fehler}")


def rufe[T](regel: "Regel", anlass: str, funktion: Callable[..., T], *werte: Any, topic: str | None = None, wert: Wert = None,
            still: bool = False, ausloeser: laufzeit.Ausloeser | None = None) -> T:
    """Führt funktion(*werte) als neuen Aufruf aus. still: je Topic zusammenfassen, einzeln nur Fehler

    ausloeser: aus haus.laufzeit, dort zählen Anzahl und Dauer."""
    if anlass == "Start":
        with _schloss:
            _viele.pop(regel.datei, None)
    marke = _lauf.set(Still(regel, anlass, topic, wert) if still else _beginne(regel, anlass, topic, wert))
    try:
        with laufzeit.messe(regel, ausloeser):
            try:
                return funktion(*werte)
            except Exception as fehler:
                if still:
                    _lauf.set(_beginne(regel, anlass, topic, wert))
                _fehler(regel, fehler)
                raise
    finally:
        _lauf.reset(marke)


def als_aufruf(regel: "Regel", anlass: str, funktion: Callable[[], Any], ausloeser: laufzeit.Ausloeser | None = None) -> Callable[[], Any]:
    """Macht aus einer Funktion ohne Werte eine, die bei jedem Ablauf der Uhr einen neuen Aufruf meldet."""
    if inspect.iscoroutinefunction(funktion):
        @functools.wraps(funktion)
        async def spaeter() -> Any:
            marke = _lauf.set(_beginne(regel, anlass))
            try:
                with laufzeit.messe(regel, ausloeser):
                    try:
                        return await funktion()
                    except Exception as fehler:
                        _fehler(regel, fehler)
                        raise
            finally:
                _lauf.reset(marke)
        return spaeter

    def jetzt() -> Any:
        return rufe(regel, anlass, funktion, ausloeser=ausloeser)
    return jetzt


def fortsetzung[T](regel: "Regel", funktion: Callable[[], T]) -> Callable[[], T]:
    """Nach einer Pause gehört alles weiter zum selben Aufruf."""
    lauf, ausloeser = _lauf.get(), laufzeit.aktueller()

    def weiter() -> T:
        marke = _lauf.set(lauf)
        try:
            with laufzeit.messe(regel, ausloeser, neu=False):
                try:
                    return funktion()
                except Exception as fehler:
                    _fehler(regel, fehler)
                    raise
        finally:
            _lauf.reset(marke)
    return weiter
