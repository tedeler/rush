import logging
from collections.abc import Callable

import HABApp
from HABApp.mqtt.events import MqttValueUpdateEventFilter

from haus.datenpunkte import Eintrag
from haus.tabellen import wandle
from haus.wandeln import FeldFehlt, Wert

log = logging.getLogger("haus.vereinheitlichen")


class Vereinheitlichen(HABApp.Rule):
    """Übersetzt Gerätewerte nach haus/... und Befehle von haus/.../set zum Gerät."""

    def __init__(self, werte: list[Eintrag], befehle: list[Eintrag]) -> None:
        super().__init__()
        self._gemeldet: set[str] = set()
        for e in werte:
            self._hoere(e, self._wert)
        for b in befehle:
            self._hoere(b, self._befehl)

    def _hoere(self, eintrag: Eintrag, funktion: Callable[[Eintrag, Wert], None]) -> None:
        self.listen_event(eintrag["von"], lambda ev: funktion(eintrag, ev.value), MqttValueUpdateEventFilter())

    def _wert(self, e: Eintrag, roh: Wert) -> None:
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

    def _befehl(self, b: Eintrag, wert: Wert) -> None:
        if "werte" in b:
            tabelle = {str(k): v for k, v in b["werte"].items()}
            if str(wert) not in tabelle:
                log.warning("%s: unbekannter Befehl %r", b["von"], wert)
                return
            wert = tabelle[str(wert)]
        self.mqtt.publish(b["nach"], wert, retain=False)
