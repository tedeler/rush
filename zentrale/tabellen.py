"""Ändert die YAML-Tabellen so, dass Kommentare und Reihenfolge erhalten bleiben."""
import io
import json

from ruamel.yaml import YAML

from haus.tabellen import wandle
from haus.wandeln import FeldFehlt

TOPICS, DIENSTE = "skripte/tabellen/topics.yml", "skripte/tabellen/dienste.yml"
AUS = "skripte/tabellen/ausgeschaltet.yml"
SCHLUESSEL = {"werte": "nach", "befehle": "von", "dienste": "name", "gruppen": "name"}


def _yaml():
    y = YAML()
    y.preserve_quotes, y.width = True, 110
    y.indent(mapping=2, sequence=4, offset=2)
    return y


def lies(text):
    return YAML(typ="safe").load(text or "") or {}


def setze(text, liste, eintrag, alt=None):
    """Fügt einen Eintrag hinzu, ersetzt den mit dem Schlüssel alt oder löscht ihn (eintrag=None)."""
    y, schluessel = _yaml(), SCHLUESSEL[liste]
    daten = y.load(text or "") or y.load("{}")
    if daten.get(liste) is None:
        daten[liste] = []
        daten = y.load(_text(y, daten))
    eintraege = daten[liste]
    stelle = next((i for i, e in enumerate(eintraege) if e[schluessel] == alt), None) if alt is not None else None
    if alt is not None and stelle is None:
        raise KeyError(alt)
    if eintrag is None:
        del eintraege[stelle]
    elif stelle is None:
        if not eintraege:
            eintraege.fa.set_block_style()
        eintraege.append(eintrag)
    else:
        vorhanden = eintraege[stelle]
        for name in [n for n in vorhanden if n not in eintrag]:
            del vorhanden[name]
        vorhanden.update(eintrag)
    return _text(y, daten)


def _text(y, daten):
    aus = io.StringIO()
    y.dump(daten, aus)
    return aus.getvalue()


def vorschau(eintrag, roh):
    """Was macht dieser Eintrag aus der Nachricht?"""
    from aiomqtt import Message
    from HABApp.mqtt.mqtt_payload import get_msg_payload
    wert = get_msg_payload(Message("t", str(roh).encode(), 0, False, 0, None))[1]
    try:
        return {"ok": True, "wert": wandle(eintrag, wert)}
    except FeldFehlt:
        return {"ok": False, "fehler": f"Das Feld {eintrag['feld']} kommt in dieser Nachricht nicht vor"}
    except (ValueError, TypeError, KeyError) as fehler:
        return {"ok": False, "fehler": str(fehler)}


def felder(roh):
    """Alle Einzelwerte einer JSON-Nachricht: [{'feld': 'AM2301.Temperature', 'wert': 21.5}, ...]"""
    try:
        return flach(json.loads(roh))
    except ValueError:
        return []


def flach(daten):
    gefunden = []

    def geh(wert, pfad):
        if isinstance(wert, dict):
            for name, w in wert.items():
                geh(w, [*pfad, str(name)])
        elif isinstance(wert, list):
            for i, w in enumerate(wert[:20]):
                geh(w, [*pfad, str(i)])
        elif pfad and len(gefunden) < 200:
            gefunden.append({"feld": ".".join(pfad), "wert": wert})
    geh(daten, [])
    return gefunden
