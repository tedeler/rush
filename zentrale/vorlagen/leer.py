"""Leeres Skript

Reagiert auf ein Topic und schreibt den Wert ins Protokoll."""
from haus.regel import Regel


class MeinSkript(Regel):
    def start(self):
        self.bei("haus/beispiel/wert", self.neuer_wert)

    def neuer_wert(self, wert):
        self.log.info("Neuer Wert: %s", wert)


MeinSkript()
