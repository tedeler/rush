"""Zeitplan

Schaltet ein Gerät jeden Tag zu festen Zeiten."""
from haus.regel import Regel

GERAET = "haus/beispiel/steckdose/set"
EIN = "07:00"
AUS = "22:30"


class Zeitplan(Regel):
    def start(self) -> None:
        self.taeglich(EIN, lambda: self.sende(GERAET, "ON"))
        self.taeglich(AUS, lambda: self.sende(GERAET, "OFF"))


Zeitplan()
