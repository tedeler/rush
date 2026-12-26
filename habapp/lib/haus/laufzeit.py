"""Zählt je Auslöser und Timer eines Skripts, wie oft und wie lange er lief und wann er das nächste Mal läuft."""
import contextlib
import contextvars
import datetime
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Hashable, Iterator
from pathlib import Path
from types import FrameType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from haus.regel import Regel

EIGENE = Path(__file__).parent
MEHR = 300        # so viele Auslöser je Skript gehen höchstens an RUSH
_aktuell: contextvars.ContextVar["_Messung | None"] = contextvars.ContextVar("messung", default=None)
_schloss = threading.Lock()
_ausloeser: dict[str, dict[Hashable, "Ausloeser"]] = {}   # {Skript: {Kennung: Ausloeser}}
# {Skript: {Kennung: (Regel, Name, Uhr)}}, was nur einmal ansteht, zum Beispiel eine Pause
_wartet: dict[str, dict[Hashable, tuple["Regel", str, Any]]] = {}
# {Skript: Aufrufe, Fehler, Dauer und längste Dauer seit der letzten Meldung}
_summen: dict[str, list[float]] = {}
_gemeldet: dict[str, dict[str, Any] | None] = {}


class Ausloeser:
    def __init__(self, regel: "Regel", art: str, name: str, funktion: str | None, zeile: int | None) -> None:
        self.regel, self.art, self.name, self.funktion, self.zeile = regel, art, name, funktion, zeile
        self.anzahl = self.fehler = 0
        self.dauer = self.laengste = 0.0
        self.zuletzt: float | None = None
        self.uhren: deque[Any] = deque(maxlen=100)      # legt ein Skript an derselben Stelle immer neue an, zählen die letzten

    def als_dict(self) -> dict[str, Any]:
        return {"art": self.art, "name": self.name, "funktion": self.funktion, "zeile": self.zeile, "anzahl": self.anzahl,
                "fehler": self.fehler, "dauer": round(self.dauer, 6), "laengste": round(self.laengste, 6), "zuletzt": self.zuletzt,
                "naechster": min(filter(None, map(_naechster, list(self.uhren))), default=None)}


class _Messung:
    def __init__(self, ausloeser: Ausloeser | None) -> None:
        self.ausloeser, self.laeuft = ausloeser, True


def _naechster(uhr: Any) -> float | None:
    zeit: datetime.datetime | None = uhr.next_run_datetime
    return zeit.timestamp() if zeit else None


def entladen(regel: "Regel") -> bool:
    return regel._habapp_ctx is None


def _zeile() -> int | None:
    """Zeile im Skript, die den Auslöser anlegt"""
    ebene: FrameType | None = sys._getframe(1)
    while ebene and (Path(ebene.f_code.co_filename).is_relative_to(EIGENE) or
                     ebene.f_globals.get("__name__", "").startswith("HABApp")):
        ebene = ebene.f_back
    return ebene.f_lineno if ebene else None


def _funktionsname(funktion: Callable[..., object] | None) -> str | None:
    name: str | None = getattr(funktion, "__name__", None)
    return None if name == "<lambda>" or (getattr(funktion, "__module__", None) or "").startswith("haus.") else name


def ausloeser(regel: "Regel", art: str, name: str, funktion: Callable[..., object] | None = None) -> Ausloeser:
    """Meldet einen Auslöser an. An derselben Stelle mit demselben Namen ist es immer derselbe."""
    zeile, ruft = _zeile(), _funktionsname(funktion)
    with _schloss:
        alle = _ausloeser.setdefault(regel.datei, {})
        for k in [k for k, a in alle.items() if entladen(a.regel)]:      # das Skript wurde neu geladen
            del alle[k]
        return alle.setdefault((id(regel), art, name, ruft, zeile), Ausloeser(regel, art, name, ruft, zeile))


def wartet(regel: "Regel", kennung: Hashable, name: str, uhr: Any) -> None:
    """Merkt sich etwas, das einmal ansteht. Dieselbe Kennung ersetzt das vorige."""
    with _schloss:
        _wartet.setdefault(regel.datei, {})[(id(regel), kennung)] = (regel, name, uhr)


def _zaehle(regel: "Regel", a: Ausloeser | None, aufrufe: int = 0, fehler: int = 0, dauer: float = 0.0) -> None:
    with _schloss:
        s = _summen.setdefault(regel.datei, [0, 0, 0.0, 0.0])
        s[:] = s[0] + aufrufe, s[1] + fehler, s[2] + dauer, max(s[3], dauer)
        if a:
            a.anzahl, a.fehler, a.dauer = a.anzahl + aufrufe, a.fehler + fehler, a.dauer + dauer
            a.laengste = max(a.laengste, dauer)
            if aufrufe:
                a.zuletzt = time.time()


def aktueller() -> Ausloeser | None:
    return m.ausloeser if (m := _aktuell.get()) else None


@contextlib.contextmanager
def messe(regel: "Regel", a: Ausloeser | None, neu: bool = True) -> Iterator[None]:
    """Misst einen Aufruf. neu=False: Er geht nach einer Pause weiter und zählt nicht noch einmal."""
    if not neu and (m := _aktuell.get()) and m.laeuft:      # mitten in einer Messung, die Zeit zählt dort schon
        yield
        return
    m, beginn = _Messung(a), time.perf_counter()
    marke = _aktuell.set(m)
    try:
        yield
    finally:
        m.laeuft = False      # Uhren, die in diesem Aufruf gestellt wurden, erben die Messung
        _aktuell.reset(marke)
        _zaehle(regel, a, aufrufe=int(neu), dauer=time.perf_counter() - beginn)


def fehler(regel: "Regel") -> None:
    _zaehle(regel, aktueller(), fehler=1)


def stand(skript: str) -> dict[str, Any] | None:
    """Alle Auslöser eines Skripts und was gerade wartet, oder None, wenn es nicht mehr geladen ist"""
    with _schloss:
        alle = [a for a in _ausloeser.get(skript, {}).values() if not entladen(a.regel)]
        offen = list(_wartet.get(skript, {}).items())
    liste = [a.als_dict() for a in alle]
    for kennung, (regel, name, uhr) in offen:
        if not entladen(regel) and (zeit := _naechster(uhr)):
            liste.append({"art": "Wartet", "name": name, "naechster": zeit})
            continue
        with _schloss:
            if (jetzt := _wartet[skript].get(kennung)) and jetzt[2] is uhr:
                del _wartet[skript][kennung]
    return {"ausloeser": liste[:MEHR], "weitere": max(0, len(liste) - MEHR)} if alle else None


def aenderungen() -> Iterator[dict[str, Any]]:
    """Was sich seit dem letzten Mal getan hat, eine Meldung je Skript."""
    global _summen
    with _schloss:
        summen, _summen = _summen, {}
        skripte = list(_ausloeser)
    for skript in skripte:
        neu, summe = stand(skript), summen.pop(skript, None)
        if summe or neu != _gemeldet.get(skript):
            _gemeldet[skript] = neu
            yield {"skript": skript, "stand": neu, "summe": summe}
        if neu is None:
            with _schloss:
                if all(entladen(a.regel) for a in _ausloeser[skript].values()):
                    del _ausloeser[skript]
                    _gemeldet.pop(skript, None)
