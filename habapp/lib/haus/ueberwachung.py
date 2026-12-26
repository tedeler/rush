"""Lebenszeichen von HABApp, für Home Assistant und für RUSH. Geräte und Dienste überwacht zentrale/ueberwachung.py."""
import HABApp

from haus.laeufe import melde
from haus.tabellen import PREFIX

BASIS = PREFIX + "ueberwachung/"


class Lebenszeichen(HABApp.Rule):
    """Fällt HABApp selbst aus, wird dieser Sensor in Home Assistant nach drei Minuten 'nicht verfügbar'."""

    def __init__(self):
        super().__init__()
        self.mqtt.publish("homeassistant/binary_sensor/habapp_lebenszeichen/config", {
            "name": "HABApp läuft", "unique_id": "habapp_lebenszeichen", "state_topic": BASIS + "lebenszeichen",
            "device_class": "running", "expire_after": 180,
            "device": {"identifiers": ["habapp_ueberwachung"], "name": "Überwachung"}}, retain=True)
        self.run.at(self.run.trigger.interval(5, 60),
                    lambda: self.mqtt.publish(BASIS + "lebenszeichen", "ON", retain=False))


class Puls(HABApp.Rule):
    """Zeigt RUSH alle fünf Sekunden, dass HABApp noch reagiert. Bleibt das aus, startet zentrale/motor.py es neu.

    HABApp kann auf zwei Arten stehen: Ein async-Skript hält den ganzen Ablauf an, oder andere belegen alle Fäden."""

    def __init__(self):
        super().__init__()
        self.run.at(self.run.trigger.interval(1, 5), self._ablauf)
        self.run.at(self.run.trigger.interval(1, 5), self._faeden)

    async def _ablauf(self):
        melde("puls", {"teil": "ablauf"})

    def _faeden(self):
        melde("puls", {"teil": "faeden"})
