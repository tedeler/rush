import logging

import HABApp
from HABApp.mqtt.events import MqttValueUpdateEventFilter

from haus.tabellen import wandle
from haus.wandeln import FeldFehlt

log = logging.getLogger("haus.vereinheitlichen")


class Vereinheitlichen(HABApp.Rule):
    """Übersetzt Gerätewerte nach haus/... und Befehle von haus/.../set zum Gerät."""

    def __init__(self, werte, befehle):
        super().__init__()
        self._gemeldet = set()
        for e in werte:
            self.listen_event(e["von"], lambda ev, e=e: self._wert(e, ev.value), MqttValueUpdateEventFilter())
        for b in befehle:
            self.listen_event(b["von"], lambda ev, b=b: self._befehl(b, ev.value), MqttValueUpdateEventFilter())

    def _wert(self, e, roh):
        try:
            wert = wandle(e, roh)
        except FeldFehlt:
            return
        except ValueError as fehler:
            if e["nach"] not in self._gemeldet:   # pro Topic nur einmal, bis wieder ein guter Wert kommt
                self._gemeldet.add(e["nach"])
                log.warning("%s verworfen: %s", e["von"], fehler)
            return
        self._gemeldet.discard(e["nach"])
        self.mqtt.publish(e["nach"], wert, retain=True)

    def _befehl(self, b, wert):
        if "werte" in b:
            tabelle = {str(k): v for k, v in b["werte"].items()}
            if str(wert) not in tabelle:
                log.warning("%s: unbekannter Befehl %r", b["von"], wert)
                return
            wert = tabelle[str(wert)]
        self.mqtt.publish(b["nach"], wert, retain=False)
