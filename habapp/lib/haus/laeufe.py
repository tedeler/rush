"""Meldet RUSH, wann ein Skript womit aufgerufen wurde und was es daraufhin gesendet hat."""
import contextvars
import functools
import inspect
import itertools
import json
import os
import sys
import time
from pathlib import Path

EIGENE = Path(__file__).parent
STILL = object()
GRENZE = 500      # Zeichen je Wert
_lauf = contextvars.ContextVar("lauf", default=None)
_nummer = itertools.count(1)


def als_text(wert):
    if wert is None:
        return ""
    if isinstance(wert, (bool, dict, list)):
        return json.dumps(wert, ensure_ascii=False)
    return str(wert)


def melde(quelle, daten):
    """Eine Zeile an RUSH, am Protokoll vorbei. Außerhalb von RUSH, zum Beispiel in Tests, passiert nichts."""
    if os.environ.get("RUSH_MELDUNGEN") == "true":
        sys.stdout.write(json.dumps({"rush": quelle, "daten": daten}, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def dateiname():
    """Datei des Skripts, das gerade angelegt wird: die erste aufrufende Stelle außerhalb von haus und HABApp"""
    ebene = sys._getframe(1)
    while Path(ebene.f_code.co_filename).is_relative_to(EIGENE) or \
            ebene.f_globals.get("__name__", "").startswith("HABApp"):
        ebene = ebene.f_back
    return Path(ebene.f_code.co_filename).name


def _melde_lauf(regel, art, lauf, **daten):
    for name in ("wert", "text"):
        if name in daten:
            daten[name] = als_text(daten[name])[:GRENZE]
    melde("lauf", {"lauf": lauf, "skript": regel.datei, "zeit": time.time(), "art": art, **daten})


def _beginne(regel, anlass, topic=None, wert=None):
    lauf = f"{time.time_ns()}-{next(_nummer)}"
    _melde_lauf(regel, "aufruf", lauf, anlass=anlass, topic=topic, wert=wert)
    return lauf


def schritt(regel, art, **daten):
    """Was ein Skript tut. Gehört zum laufenden Aufruf."""
    if _lauf.get() is STILL:
        return
    _melde_lauf(regel, art, _lauf.get() or _beginne(regel, "Ohne erkannten Auslöser"), **daten)


def _fehler(regel, fehler):
    schritt(regel, "fehler", text=f"{type(fehler).__name__}: {fehler}")


def rufe(regel, anlass, funktion, *werte, topic=None, wert=None, still=False):
    """Führt funktion(*werte) als neuen Aufruf aus. still: nur Fehler melden"""
    marke = _lauf.set(STILL if still else _beginne(regel, anlass, topic, wert))
    try:
        return funktion(*werte)
    except Exception as fehler:
        if still:
            _lauf.set(_beginne(regel, anlass, topic, wert))
        _fehler(regel, fehler)
        raise
    finally:
        _lauf.reset(marke)


def als_aufruf(regel, anlass, funktion):
    """Macht aus einer Funktion ohne Werte eine, die bei jedem Ablauf der Uhr einen neuen Aufruf meldet."""
    if inspect.iscoroutinefunction(funktion):
        @functools.wraps(funktion)
        async def spaeter():
            marke = _lauf.set(_beginne(regel, anlass))
            try:
                return await funktion()
            except Exception as fehler:
                _fehler(regel, fehler)
                raise
            finally:
                _lauf.reset(marke)
        return spaeter

    def jetzt():
        return rufe(regel, anlass, funktion)
    return jetzt


def fortsetzung(regel, funktion):
    """Nach einer Pause gehört alles weiter zum selben Aufruf."""
    lauf = _lauf.get()

    def weiter():
        marke = _lauf.set(lauf)
        try:
            return funktion()
        except Exception as fehler:
            _fehler(regel, fehler)
            raise
        finally:
            _lauf.reset(marke)
    return weiter
