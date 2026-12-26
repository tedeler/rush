"""Grundlage für eigene Skripte: kurze deutsche Befehle statt HABApp-Details."""
import datetime
import logging
import os
import re

import HABApp
from HABApp.core.errors import ItemNotFoundException
from HABApp.core.events import EventFilter
from HABApp.mqtt.connection.messages import MessagesHandler
from HABApp.mqtt.events import MqttValueUpdateEventFilter
from HABApp.mqtt.items import MqttItem

from haus import influx, laeufe
from haus.laeufe import als_text
from haus.wandeln import FeldFehlt, feld_lesen, zahl

_original = MessagesHandler.msg_to_event
_empfang = {"gespeichert": False}
_muster = {}      # {Topic-Filter: passender regulärer Ausdruck}


class MusterEvent:
    """Eine Nachricht, deren Topic zu einem Filter mit + oder # passt."""

    def __init__(self, topic, value, gespeichert):
        self.topic, self.value, self.gespeichert = topic, value, gespeichert


def _als_ausdruck(filter_):
    teile = ["[^/]*" if t == "+" else re.escape(t) for t in filter_.removesuffix("/#").split("/")]
    if filter_ == "#":
        return re.compile(r"[^$].*", re.S)
    return re.compile("/".join(teile) + ("(/.*)?" if filter_.endswith("/#") else ""), re.S)


def _msg_to_event(self, topic, payload, retain):
    """HABApp sagt Regeln nicht, ob der Broker nur einen gespeicherten Wert wiederholt. Das merken wir uns hier."""
    _empfang["gespeichert"] = retain
    try:
        _original(self, topic, payload, retain)
    finally:
        _empfang["gespeichert"] = False
    for filter_, ausdruck in list(_muster.items()):
        if ausdruck.fullmatch(topic):
            self._event_bus.post_event(filter_, MusterEvent(topic, payload, retain))


MessagesHandler.msg_to_event = _msg_to_event


class _NurNeue(MqttValueUpdateEventFilter):
    """Lässt gespeicherte Nachrichten nicht durch, meldet ihren Wert aber an merke."""

    def __init__(self, merke):
        super().__init__()
        self._merke = merke

    def trigger(self, event):
        if not super().trigger(event):
            return False
        if _empfang["gespeichert"]:
            self._merke(event.value)
            return False
        return True


def einsetzen(vorlage, wert):
    """Setzt den Wert des Auslösers an die Stelle von {wert}."""
    return vorlage.replace("{wert}", als_text(wert))


VERGLEICHE = {"gleich": "gleich", "ungleich": "nicht", "groesser": "größer als", "kleiner": "kleiner als"}


def _gleich(a, b):
    try:
        return zahl(a, stellen=6) == zahl(b, stellen=6)
    except ValueError:
        return als_text(a).strip().casefold() == als_text(b).strip().casefold()


def passt(wert, gleich=None, ungleich=None, groesser=None, kleiner=None):
    """Prüft einen Wert. Groß- und Kleinschreibung sind egal, '21,5 °C' zählt als Zahl."""
    if gleich is not None and not _gleich(wert, gleich) or ungleich is not None and _gleich(wert, ungleich):
        return False
    if groesser is None and kleiner is None:
        return True
    try:
        z = zahl(wert, stellen=6)
    except ValueError:
        return False
    return (groesser is None or z > groesser) and (kleiner is None or z < kleiner)


class Timer:
    """Läuft nach einer Zeit ab. starte() beginnt immer wieder von vorn."""

    def __init__(self, regel, sekunden, funktion):
        self._uhr = regel.run.countdown(sekunden, laeufe.als_aufruf(regel, "Timer abgelaufen", funktion))

    def starte(self, sekunden=None):
        if sekunden is not None:
            self._uhr.set_countdown(sekunden)
        self._uhr.reset()

    def stoppe(self):
        self._uhr.stop()


class Regel(HABApp.Rule):
    def __init__(self):
        super().__init__()
        self.datei = laeufe.dateiname()
        self.log = logging.getLogger(f"haus.{type(self).__name__}")
        self._pause = None
        laeufe.rufe(self, "Start", self.start)

    def start(self):
        """Hier legt das eigene Skript fest, worauf es reagiert."""

    def _rufe(self, funktion, topic, wert):
        laeufe.rufe(self, "Nachricht", funktion, wert, topic=topic, wert=wert)

    def bei(self, topic, funktion):
        """Ruft funktion(wert) bei jeder Nachricht auf."""
        self.listen_event(topic, lambda e: self._rufe(funktion, topic, e.value), MqttValueUpdateEventFilter())

    def bei_allen(self, filter_, funktion, ablauf=True, gespeichert=False):
        """Ruft funktion(topic, wert) bei jeder neuen Nachricht auf, deren Topic passt: 'tele/+/SENSOR', 'zigbee2mqtt/#'.

        ablauf=False: Für sehr viele Nachrichten. Das Ablaufprotokoll fasst sie je Topic zu einer Zeile zusammen.
        gespeichert=True: auch die gespeicherten Werte, die der Broker beim Verbinden schickt."""
        def rufe(topic, wert):
            laeufe.rufe(self, "Nachricht", funktion, topic, wert, topic=topic, wert=wert, still=not ablauf)

        _muster[filter_] = _als_ausdruck(filter_)
        self.listen_event(filter_, lambda e: rufe(e.topic, e.value) if gespeichert or not e.gespeichert else None,
                          EventFilter(MusterEvent))
        if gespeichert:       # kam schon an, bevor das Skript geladen war
            for item in self.get_items(MqttItem):
                if item.value is not None and _muster[filter_].fullmatch(item.name):
                    rufe(item.name, item.value)

    def bei_aenderung(self, topic, funktion):
        """Ruft funktion(wert) auf, wenn sich der Wert ändert. Der erste Wert nach dem Start zählt mit."""
        letzter = [object()]

        def pruefe(wert):
            if wert != letzter[0]:
                letzter[0] = wert
                self._rufe(funktion, topic, wert)
        self.listen_event(topic, lambda e: pruefe(e.value), MqttValueUpdateEventFilter())

    def wenn(self, topic, funktion, feld=None, einmal=False, **vergleich):
        """Ruft funktion(wert) auf, wenn eine neue Nachricht passt: gleich, ungleich, groesser, kleiner.

        feld: Wert aus einer JSON-Nachricht, zum Beispiel 'AM2301.Temperature'.
        einmal: nur, wenn es vorher nicht gepasst hat. Ohne Vergleich: nur, wenn sich der Wert ändert.
        Gespeicherte Nachrichten, die der Broker beim Verbinden wiederholt, lösen nicht aus."""
        stand = [None]

        def neu(roh):
            """(löst aus, Wert)"""
            try:
                wert = feld_lesen(roh, feld) if feld else roh
            except FeldFehlt:
                return False, None
            alt, stand[0] = stand[0], (passt(wert, **vergleich) if vergleich else (wert,))
            trifft = stand[0] if vergleich else True
            return bool(trifft) and not (einmal and alt == stand[0]), wert

        def nachricht(e):
            trifft, wert = neu(e.value)
            if trifft:
                self._rufe(funktion, f"{topic} ({feld})" if feld else topic, wert)
        if (bekannt := self._letzter(topic)) is not None:
            neu(bekannt)
        self.listen_event(topic, nachricht, _NurNeue(neu))

    def merke(self, topic):
        """Behält ab jetzt den letzten Wert des Topics für gilt(). Gespeicherte Werte kennt HABApp schon."""
        return MqttItem.get_create_item(topic)

    def _letzter(self, topic):
        try:
            return MqttItem.get_item(topic).value
        except ItemNotFoundException:
            return None

    def gilt(self, topic, feld=None, **vergleich):
        """Passt der letzte bekannte Wert? Solange keiner bekannt ist, gilt die Bedingung als nicht erfüllt."""
        wert = self.merke(topic).value
        try:
            if wert is not None and feld:
                wert = feld_lesen(wert, feld)
        except FeldFehlt:
            wert = None
        if wert is None:
            laeufe.schritt(self, "bedingung", text=f"Bedingung trifft nicht zu: Von {topic} ist noch kein Wert bekannt")
            return False
        if passt(wert, **vergleich):
            return True
        verlangt = " und ".join(f"{VERGLEICHE[k]} {als_text(v)}" for k, v in vergleich.items() if v is not None)
        laeufe.schritt(self, "bedingung", text=f"Bedingung trifft nicht zu: {topic}{f' ({feld})' if feld else ''} ist "
                                               f"{als_text(wert)[:100]}, verlangt ist {verlangt}")
        return False

    def uhrzeit_zwischen(self, von, bis):
        """'22:00' bis '06:00' geht über Mitternacht."""
        jetzt = datetime.datetime.now().strftime("%H:%M")
        drin = von <= jetzt < bis if von <= bis else jetzt >= von or jetzt < bis
        if not drin:
            laeufe.schritt(self, "bedingung", text=f"Bedingung trifft nicht zu: Es ist nicht zwischen {von} und {bis} Uhr")
        return drin

    def nacheinander(self, *schritte):
        """Führt Funktionen der Reihe nach aus, Zahlen sind Pausen in Sekunden. Ein neuer Aufruf beginnt von vorn."""
        if self._pause:
            self._pause.cancel()
            self._pause = None
        rest = list(schritte)

        def weiter():
            self._pause = None
            while rest:
                schritt = rest.pop(0)
                if not callable(schritt):
                    self._pause = self.run.once(schritt, laeufe.fortsetzung(self, weiter))
                    return
                schritt()
        weiter()

    def sende(self, topic, wert, behalten=False):
        laeufe.schritt(self, "sendet", topic=topic, wert=wert, gesendet=os.environ.get("NUR_LESEN") != "true")
        self.mqtt.publish(topic, wert, retain=behalten)

    def influx(self, messung, tags, felder, bucket=None, ziel=None):
        """Schreibt Messwerte mit der jetzigen Uhrzeit nach InfluxDB: influx("Klima", {"raum": "bad"}, {"Temperatur": 21.5})

        ziel: Name einer weiteren InfluxDB aus den Einstellungen, ohne Angabe die erste.
        bucket: ein anderer als der aus den Einstellungen. Zahlen werden float, für integer: haus.influx.Ganzzahl(5)"""
        wohin = " ".join([*([f"({ziel})"] if ziel else []), messung, *map(str, tags.values())])
        werte = ", ".join(f"{k} {als_text(v)}" for k, v in felder.items() if v is not None)
        laeufe.schritt(self, "influx", text=f"{wohin}: {werte}")
        influx.schreibe(messung, tags, felder, bucket, ziel)

    def timer(self, sekunden, funktion):
        """Timer anlegen. Er läuft erst mit starte()."""
        return Timer(self, sekunden, funktion)

    def alle(self, sekunden, funktion):
        self.run.at(self.run.trigger.interval(sekunden, sekunden),
                    laeufe.als_aufruf(self, f"Alle {sekunden} Sekunden", funktion))

    def taeglich(self, uhrzeit, funktion):
        """uhrzeit als '07:30'"""
        self.run.at(self.run.trigger.time(uhrzeit + ":00" if uhrzeit.count(":") == 1 else uhrzeit),
                    laeufe.als_aufruf(self, f"Täglich {uhrzeit}", funktion))

    def bei_sonnenaufgang(self, funktion, versatz=0):
        self.run.at(self.run.trigger.sunrise().offset(versatz), laeufe.als_aufruf(self, "Sonnenaufgang", funktion))

    def bei_sonnenuntergang(self, funktion, versatz=0):
        """versatz in Sekunden, negativ heißt vorher"""
        self.run.at(self.run.trigger.sunset().offset(versatz), laeufe.als_aufruf(self, "Sonnenuntergang", funktion))
