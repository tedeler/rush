"""Grundlage für eigene Skripte: kurze deutsche Befehle statt HABApp-Details."""
import logging

import HABApp
from HABApp.mqtt.events import MqttValueUpdateEventFilter


class Timer:
    """Läuft nach einer Zeit ab. starte() beginnt immer wieder von vorn."""

    def __init__(self, regel, sekunden, funktion):
        self._uhr = regel.run.countdown(sekunden, funktion)

    def starte(self, sekunden=None):
        if sekunden is not None:
            self._uhr.set_countdown(sekunden)
        self._uhr.reset()

    def stoppe(self):
        self._uhr.stop()


class Regel(HABApp.Rule):
    def __init__(self):
        super().__init__()
        self.log = logging.getLogger(f"haus.{type(self).__name__}")
        self.start()

    def start(self):
        """Hier legt das eigene Skript fest, worauf es reagiert."""

    def bei(self, topic, funktion):
        """Ruft funktion(wert) bei jeder Nachricht auf."""
        self.listen_event(topic, lambda e: funktion(e.value), MqttValueUpdateEventFilter())

    def bei_aenderung(self, topic, funktion):
        """Ruft funktion(wert) auf, wenn sich der Wert ändert. Der erste Wert nach dem Start zählt mit."""
        letzter = [object()]

        def pruefe(wert):
            if wert != letzter[0]:
                letzter[0] = wert
                funktion(wert)
        self.bei(topic, pruefe)

    def sende(self, topic, wert, behalten=False):
        self.mqtt.publish(topic, wert, retain=behalten)

    def timer(self, sekunden, funktion):
        """Timer anlegen. Er läuft erst mit starte()."""
        return Timer(self, sekunden, funktion)

    def alle(self, sekunden, funktion):
        self.run.at(self.run.trigger.interval(sekunden, sekunden), funktion)

    def taeglich(self, uhrzeit, funktion):
        """uhrzeit als '07:30'"""
        self.run.at(self.run.trigger.time(uhrzeit + ":00" if uhrzeit.count(":") == 1 else uhrzeit), funktion)

    def bei_sonnenaufgang(self, funktion, versatz=0):
        self.run.at(self.run.trigger.sunrise().offset(versatz), funktion)

    def bei_sonnenuntergang(self, funktion, versatz=0):
        """versatz in Sekunden, negativ heißt vorher"""
        self.run.at(self.run.trigger.sunset().offset(versatz), funktion)
