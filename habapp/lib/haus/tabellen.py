"""Liest und prüft die YAML-Tabellen. Fehler in einer Tabelle fallen damit im Test auf, nicht im Betrieb."""
import inspect
import os
from pathlib import Path

from ruamel.yaml import YAML

from haus.wandeln import TYPEN, feld_lesen

ORDNER = Path(os.environ.get("HAUS_TABELLEN") or Path(__file__).resolve().parents[3] / "skripte/tabellen")
PREFIX = "haus/"


class TabellenFehler(ValueError):
    pass


def _lesen(datei):
    return YAML(typ="safe").load(Path(datei).read_text("utf-8")) or {}


def _liste(daten, name):
    liste = daten.get(name) or []
    if not isinstance(liste, list):
        raise TabellenFehler(f"{name}: hier wird eine Liste erwartet")
    return liste


def _pruefe_felder(eintrag, pflicht, erlaubt, wo):
    if not isinstance(eintrag, dict):
        raise TabellenFehler(f"{wo}: kein Eintrag aus Feldern")
    if fehlt := pflicht - eintrag.keys():
        raise TabellenFehler(f"{wo}: es fehlt {', '.join(sorted(fehlt))}")
    if fremd := eintrag.keys() - pflicht - erlaubt:
        raise TabellenFehler(f"{wo}: unbekannt {', '.join(sorted(map(str, fremd)))}")


def _pruefe_topic(topic, wo):
    if not isinstance(topic, str) or not topic or "#" in topic or "+" in topic:
        raise TabellenFehler(f"{wo}: '{topic}' ist kein einzelnes Topic (keine Platzhalter # oder +)")


def _pruefe_dauer(wert, wo):
    if isinstance(wert, bool) or not isinstance(wert, (int, float)) or wert <= 0:
        raise TabellenFehler(f"{wo}: '{wert}' ist keine positive Anzahl Sekunden")


def wandle(eintrag, roh):
    if "feld" in eintrag:
        roh = feld_lesen(roh, eintrag["feld"])
    return TYPEN[eintrag["typ"]](roh, **eintrag.get("optionen", {}))


def topics(datei=ORDNER / "topics.yml"):
    daten = _lesen(datei)
    _pruefe_felder(daten, set(), {"werte", "befehle"}, "topics.yml")
    werte, befehle, ziele = _liste(daten, "werte"), _liste(daten, "befehle"), set()
    for e in werte:
        wo = f"werte → {e.get('nach') if isinstance(e, dict) else e}"
        _pruefe_felder(e, {"von", "nach", "typ", "beispiele"}, {"feld", "optionen", "stumm_nach"}, wo)
        _pruefe_topic(e["von"], wo)
        _pruefe_topic(e["nach"], wo)
        if not e["nach"].startswith(PREFIX) or e["von"].startswith(PREFIX):
            raise TabellenFehler(f"{wo}: nur 'nach' beginnt mit {PREFIX}, 'von' nicht")
        if e["nach"] in ziele:
            raise TabellenFehler(f"{wo}: Ziel kommt doppelt vor")
        ziele.add(e["nach"])
        if e["typ"] not in TYPEN:
            raise TabellenFehler(f"{wo}: Typ '{e['typ']}' gibt es nicht ({', '.join(TYPEN)})")
        moeglich = set(inspect.signature(TYPEN[e["typ"]]).parameters) - {"roh"}
        _pruefe_felder(e.get("optionen", {}), set(), moeglich, f"{wo}, optionen")
        if "stumm_nach" in e:
            _pruefe_dauer(e["stumm_nach"], wo)
        if not isinstance(e["beispiele"], list) or not e["beispiele"]:
            raise TabellenFehler(f"{wo}: mindestens ein Beispiel angeben")
        for b in e["beispiele"]:
            _pruefe_felder(b, {"roh", "wert"}, set(), f"{wo}, beispiele")
    quellen = set()
    for e in befehle:
        wo = f"befehle → {e.get('von') if isinstance(e, dict) else e}"
        _pruefe_felder(e, {"von", "nach"}, {"werte"}, wo)
        _pruefe_topic(e["von"], wo)
        _pruefe_topic(e["nach"], wo)
        if not (e["von"].startswith(PREFIX) and e["von"].endswith("/set")) or e["nach"].startswith(PREFIX):
            raise TabellenFehler(f"{wo}: 'von' hat die Form {PREFIX}.../set, 'nach' ist das Topic des Geräts")
        if e["von"] in quellen:
            raise TabellenFehler(f"{wo}: Befehl kommt doppelt vor")
        quellen.add(e["von"])
        if "werte" in e and not isinstance(e["werte"], dict):
            raise TabellenFehler(f"{wo}: 'werte' ordnet jedem Wert eine Nachricht zu")
    return werte, befehle


def _pruefe_name(name, namen, wo):
    if not isinstance(name, str) or not name.replace("_", "").replace("-", "").isalnum():
        raise TabellenFehler(f"{wo}: Name nur aus Buchstaben, Ziffern, - und _")
    if name in namen:
        raise TabellenFehler(f"{wo}: Name kommt doppelt vor")
    namen.add(name)


def _pruefe_gruppen(liste):
    """Gruppen überwacht zentrale/waechter.py, denn das muss auch ohne Broker laufen."""
    namen = set()
    for g in liste:
        wo = f"gruppen → {g.get('name') if isinstance(g, dict) else g}"
        _pruefe_felder(g, {"name", "topic", "stumm_nach"}, {"neustart"}, wo)
        _pruefe_name(g["name"], namen, wo)
        teile = g["topic"].split("/") if isinstance(g["topic"], str) and g["topic"] else ["##"]
        if any("#" in t and (t != "#" or i < len(teile) - 1) or "+" in t and t != "+" for i, t in enumerate(teile)):
            raise TabellenFehler(f"{wo}: '{g['topic']}' ist kein gültiges Topic. # steht nur am Ende")
        _pruefe_dauer(g["stumm_nach"], wo)
        if not isinstance(g.get("neustart", False), bool):
            raise TabellenFehler(f"{wo}: neustart ist true oder false")


def dienste(datei=ORDNER / "dienste.yml"):
    daten = _lesen(datei)
    _pruefe_felder(daten, set(), {"dienste", "gruppen"}, "dienste.yml")
    _pruefe_gruppen(_liste(daten, "gruppen"))
    liste, namen = _liste(daten, "dienste"), set()
    for d in liste:
        wo = f"dienste → {d.get('name') if isinstance(d, dict) else d}"
        _pruefe_felder(d, {"name"}, {"http", "tcp", "alle", "fehlversuche"}, wo)
        _pruefe_name(d["name"], namen, wo)
        if ("http" in d) == ("tcp" in d):
            raise TabellenFehler(f"{wo}: entweder http oder tcp angeben")
        if "tcp" in d and not str(d["tcp"]).rpartition(":")[2].isdecimal():
            raise TabellenFehler(f"{wo}: tcp hat die Form host:port")
        if "http" in d and not str(d["http"]).startswith(("http://", "https://")):
            raise TabellenFehler(f"{wo}: http beginnt mit http:// oder https://")
        _pruefe_dauer(d.get("alle", 60), wo)
        _pruefe_dauer(d.get("fehlversuche", 3), wo)
    return liste
