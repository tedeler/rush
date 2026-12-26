"""Lebenszeichen von HABApp, für Home Assistant und für RUSH. Geräte und Dienste überwacht zentrale/ueberwachung.py."""
import asyncio

import HABApp

from haus import laufzeit
from haus.laeufe import melde
from haus.tabellen import PREFIX

BASIS = PREFIX + "ueberwachung/"


class Lebenszeichen(HABApp.Rule):
    """Fällt HABApp selbst aus, wird dieser Sensor in Home Assistant nach drei Minuten 'nicht verfügbar'."""

    def __init__(self) -> None:
        super().__init__()
        self.mqtt.publish("homeassistant/binary_sensor/habapp_lebenszeichen/config", {
            "name": "HABApp läuft", "unique_id": "habapp_lebenszeichen", "state_topic": BASIS + "lebenszeichen",
            "device_class": "running", "expire_after": 180,
            "device": {"identifiers": ["habapp_ueberwachung"], "name": "Überwachung"}}, retain=True)
        self.run.at(self.run.trigger.interval(5, 60), self._lebt)

    def _lebt(self) -> None:
        self.mqtt.publish(BASIS + "lebenszeichen", "ON", retain=False)


class Puls(HABApp.Rule):
    """Zeigt RUSH alle fünf Sekunden, dass HABApp noch reagiert. Bleibt das aus, startet zentrale/motor.py es neu.

    HABApp kann auf zwei Arten stehen: Ein async-Skript hält den ganzen Ablauf an, oder andere belegen alle Fäden."""

    def __init__(self) -> None:
        super().__init__()
        self.run.at(self.run.trigger.interval(1, 5), self._ablauf)
        self.run.at(self.run.trigger.interval(1, 5), self._faeden)

    async def _ablauf(self) -> None:
        melde("puls", {"teil": "ablauf"})

    def _faeden(self) -> None:
        melde("puls", {"teil": "faeden"})


class Laufzeitmelder(HABApp.Rule):
    """Meldet RUSH alle fünf Sekunden, was die Skripte getan haben und wie lange HABApp selbst zuletzt aufgehalten war."""

    def __init__(self, abstand: float = 0.2) -> None:
        super().__init__()
        self._abstand = abstand
        self.run.at(self.run.trigger.interval(5, 5), self._runde)

    async def _runde(self) -> None:
        verzug, uhr = 0.0, asyncio.get_running_loop().time
        for _ in range(20):       # vier Sekunden lang nachsehen, ob HABApp pünktlich weitermacht
            beginn = uhr()
            await asyncio.sleep(self._abstand)
            verzug = max(verzug, uhr() - beginn - self._abstand)
        melde("laufzeit", {"verzug": round(verzug * 1000, 1)})
        for daten in laufzeit.aenderungen():
            melde("laufzeit", daten)
