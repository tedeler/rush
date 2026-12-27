"""Ändert die YAML-Tabellen so, dass Kommentare und Reihenfolge erhalten bleiben."""
import io
import json
from collections.abc import Collection
from typing import Any

from ruamel.yaml import YAML

from haus import datenpunkte as dp
from haus.tabellen import wandle
from haus.wandeln import FeldFehlt, Wert

TOPICS, DIENSTE = "skripte/tabellen/topics.yml", "skripte/tabellen/dienste.yml"
DATENPUNKTE, SZENEN = "skripte/tabellen/datenpunkte.yml", "skripte/tabellen/szenen.yml"
AUS = "skripte/tabellen/ausgeschaltet.yml"
SCHLUESSEL = {"werte": "nach", "befehle": "von", "dienste": "name", "gruppen": "name", "grenzwerte": "name", "hosts": "name",
              "wartung": "name",
              "datenpunkte": "name", "szenen": "name", "muster": "name"}
TITEL = {"topics.yml": "Topics", "dienste.yml": "Überwachung", "datenpunkte.yml": "Datenpunkte", "szenen.yml": "Szenen",
         "ausgeschaltet.yml": "Skripte ein und aus"}
# Diese Tabellen entstehen erst mit dem ersten Eintrag
LEER = {DATENPUNKTE: "# Was sich im Haus lesen und setzen lässt. Pflegen lässt es sich unter Szenen, Datenpunkte.\ndatenpunkte: []\n",
        SZENEN: "# Gespeicherte Szenen. Pflegen lassen sie sich unter Szenen.\nszenen: []\n"}


def _yaml() -> YAML:
    y = YAML()
    y.preserve_quotes, y.width = True, 110
    y.indent(mapping=2, sequence=4, offset=2)
    return y


def lies(text: str | None) -> Any:
    return YAML(typ="safe").load(text or "") or {}


def setze(text: str | None, liste: str, eintrag: dict[str, Any] | None, alt: Any = None) -> str:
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


def ersetze_verweise(text: str | None, alt: str, neu: str | None) -> str | None:
    """Was für dienst/gitea galt, gilt nach dem Umbenennen für den neuen Namen. neu: None, wenn es gelöscht wurde.
    Gibt None zurück, wenn es keinen Verweis gibt."""
    y = _yaml()
    daten = y.load(text or "") or {}
    treffer = False
    for liste, e in [(eintraege, e) for eintraege in daten.values() for e in eintraege or ()]:
        for feld in ("fuer", "haengt_ab"):
            if alt not in e.get(feld, ()):
                continue
            treffer, stelle = True, e[feld].index(alt)
            if neu:
                e[feld][stelle] = neu
            elif len(e[feld]) > 1:
                del e[feld][stelle]
            elif feld == "haengt_ab":
                del e[feld]
            else:                                # ohne Liste gälte die Wartung plötzlich für alles
                liste.remove(e)
    return _text(y, daten) if treffer else None


def _text(y: YAML, daten: Any) -> str:
    aus = io.StringIO()
    y.dump(daten, aus)
    return aus.getvalue()


def wie_habapp(roh: Any) -> Wert:
    """Dieselbe Umwandlung wie in den Skripten: JSON, Zahl oder Text"""
    from aiomqtt import Message
    from HABApp.mqtt.mqtt_payload import get_msg_payload
    wert: Wert = get_msg_payload(Message("t", roh if isinstance(roh, bytes) else str(roh).encode(), 0, False, 0, None))[1]
    return wert


class Punktwerte:
    """Behält zu jedem Datenpunkt den letzten guten Wert, denn nicht jede Nachricht enthält jedes Feld."""

    def __init__(self) -> None:
        self.punkte: dp.Punkte = {}
        self.werte: dict[str, tuple[Any, float]] = {}      # {Name: (Wert, Zeit)}
        self._nach_topic: dict[str, list[dp.Eintrag]] = {}

    def setze(self, punkte: dict[str, dict[str, Any]], bisher: list[tuple[float, str, bytes]]) -> None:
        """punkte: {Name: Eintrag}, bisher: [(Zeit, Topic, Bytes)] für neue Datenpunkte"""
        neu = {n for n, e in punkte.items() if self.punkte.get(n) != e}
        self.werte = {n: w for n, w in self.werte.items() if n in punkte and n not in neu}
        self.punkte, self._nach_topic = punkte, {}
        for e in punkte.values():
            for topic in {t for t, _ in dp.quellen(e)}:
                self._nach_topic.setdefault(topic, []).append(e)
        for zeit, topic, roh in sorted(b for b in bisher if b[1] in self._nach_topic):
            self.nimm(topic, roh, zeit, neu)

    def nimm(self, topic: str, roh: bytes, zeit: float, nur: Collection[str] | None = None) -> None:
        if not (betroffen := [e for e in self._nach_topic.get(topic, ()) if nur is None or e["name"] in nur]):
            return
        try:
            wert = wie_habapp(roh)
        except (ValueError, RecursionError):
            return
        for e in betroffen:
            if wert is not None and (gelesen := dp.lies(e, topic, wert)) is not None:
                self.werte[e["name"]] = gelesen, zeit


def vorschau(eintrag: dict[str, Any], roh: Any) -> dict[str, Any]:
    """Was macht dieser Eintrag aus der Nachricht?"""
    wert = wie_habapp(roh)
    try:
        return {"ok": True, "wert": wandle(eintrag, wert)}
    except FeldFehlt:
        return {"ok": False, "fehler": f"Das Feld {eintrag['feld']} kommt in dieser Nachricht nicht vor"}
    except (ValueError, TypeError, KeyError) as fehler:
        return {"ok": False, "fehler": str(fehler)}


def felder(roh: str | bytes) -> list[dict[str, Any]]:
    """Alle Einzelwerte einer JSON-Nachricht: [{'feld': 'AM2301.Temperature', 'wert': 21.5}, ...]"""
    try:
        return flach(json.loads(roh))
    except ValueError:
        return []


def flach(daten: Any) -> list[dict[str, Any]]:
    gefunden: list[dict[str, Any]] = []

    def geh(wert: Any, pfad: list[str]) -> None:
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
