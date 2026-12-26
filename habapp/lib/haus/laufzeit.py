"""Zählt je Auslöser und Timer eines Skripts, wie oft und wie lange er lief und wann er das nächste Mal läuft."""
import contextlib
import contextvars
import sys
import threading
import time
from collections import deque
from pathlib import Path

EIGENE = Path(__file__).parent
MEHR = 300        # so viele Auslöser je Skript gehen höchstens an RUSH
_aktuell = contextvars.ContextVar("messung", default=None)
_schloss = threading.Lock()
_ausloeser = {}   # {Skript: {Kennung: Ausloeser}}
_wartet = {}      # {Skript: {Kennung: (Regel, Name, Uhr)}}, was nur einmal ansteht, zum Beispiel eine Pause
_summen = {}      # {Skript: Aufrufe, Fehler, Dauer und längste Dauer seit der letzten Meldung}
_gemeldet = {}


class Ausloeser:
    def __init__(self, regel, art, name, funktion, zeile):
        self.regel, self.art, self.name, self.funktion, self.zeile = regel, art, name, funktion, zeile
        self.anzahl = self.fehler = 0
        self.dauer = self.laengste = 0.0
        self.zuletzt = None
        self.uhren = deque(maxlen=100)      # legt ein Skript an derselben Stelle immer neue an, zählen die letzten

    def als_dict(self):
        return {"art": self.art, "name": self.name, "funktion": self.funktion, "zeile": self.zeile, "anzahl": self.anzahl,
                "fehler": self.fehler, "dauer": round(self.dauer, 6), "laengste": round(self.laengste, 6), "zuletzt": self.zuletzt,
                "naechster": min(filter(None, map(_naechster, list(self.uhren))), default=None)}


class _Messung:
    def __init__(self, ausloeser):
        self.ausloeser, self.laeuft = ausloeser, True


def _naechster(uhr):
    return (zeit := uhr.next_run_datetime) and zeit.timestamp()


def _entladen(regel):
    return regel._habapp_ctx is None


def _zeile():
    """Zeile im Skript, die den Auslöser anlegt"""
    ebene = sys._getframe(1)
    while ebene and (Path(ebene.f_code.co_filename).is_relative_to(EIGENE) or
                     ebene.f_globals.get("__name__", "").startswith("HABApp")):
        ebene = ebene.f_back
    return ebene and ebene.f_lineno


def _funktionsname(funktion):
    name = getattr(funktion, "__name__", None)
    return None if name == "<lambda>" or (getattr(funktion, "__module__", None) or "").startswith("haus.") else name


def ausloeser(regel, art, name, funktion=None):
    """Meldet einen Auslöser an. An derselben Stelle mit demselben Namen ist es immer derselbe."""
    zeile, funktion = _zeile(), _funktionsname(funktion)
    with _schloss:
        alle = _ausloeser.setdefault(regel.datei, {})
        for k in [k for k, a in alle.items() if _entladen(a.regel)]:      # das Skript wurde neu geladen
            del alle[k]
        return alle.setdefault((id(regel), art, name, funktion, zeile), Ausloeser(regel, art, name, funktion, zeile))


def wartet(regel, kennung, name, uhr):
    """Merkt sich etwas, das einmal ansteht. Dieselbe Kennung ersetzt das vorige."""
    with _schloss:
        _wartet.setdefault(regel.datei, {})[(id(regel), kennung)] = (regel, name, uhr)


def _zaehle(regel, a, aufrufe=0, fehler=0, dauer=0.0):
    with _schloss:
        s = _summen.setdefault(regel.datei, [0, 0, 0.0, 0.0])
        s[:] = s[0] + aufrufe, s[1] + fehler, s[2] + dauer, max(s[3], dauer)
        if a:
            a.anzahl, a.fehler, a.dauer = a.anzahl + aufrufe, a.fehler + fehler, a.dauer + dauer
            a.laengste = max(a.laengste, dauer)
            if aufrufe:
                a.zuletzt = time.time()


def aktueller():
    return (m := _aktuell.get()) and m.ausloeser


@contextlib.contextmanager
def messe(regel, a, neu=True):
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


def fehler(regel):
    _zaehle(regel, aktueller(), fehler=1)


def stand(skript):
    """Alle Auslöser eines Skripts und was gerade wartet, oder None, wenn es nicht mehr geladen ist"""
    with _schloss:
        alle = [a for a in _ausloeser.get(skript, {}).values() if not _entladen(a.regel)]
        offen = list(_wartet.get(skript, {}).items())
    liste = [a.als_dict() for a in alle]
    for kennung, (regel, name, uhr) in offen:
        if not _entladen(regel) and (zeit := _naechster(uhr)):
            liste.append({"art": "Wartet", "name": name, "naechster": zeit})
            continue
        with _schloss:
            if (jetzt := _wartet[skript].get(kennung)) and jetzt[2] is uhr:
                del _wartet[skript][kennung]
    return {"ausloeser": liste[:MEHR], "weitere": max(0, len(liste) - MEHR)} if alle else None


def aenderungen():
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
                if all(_entladen(a.regel) for a in _ausloeser[skript].values()):
                    del _ausloeser[skript]
                    _gemeldet.pop(skript, None)
