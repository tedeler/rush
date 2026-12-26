"""Licht nach Bewegung

Schaltet das Licht bei Bewegung ein und nach einer Weile ohne Bewegung wieder aus."""
from haus.regel import Regel

BEWEGUNG = "haus/beispiel/bewegung"
LICHT = "haus/beispiel/licht/set"
NACHLAUF = 5 * 60   # Sekunden


class LichtNachBewegung(Regel):
    def start(self) -> None:
        self.nachlauf = self.timer(NACHLAUF, self.aus)
        self.bei(BEWEGUNG, self.bewegt)

    def bewegt(self, wert: str) -> None:
        if wert == "ON":
            self.sende(LICHT, "ON")
            self.nachlauf.starte()

    def aus(self) -> None:
        self.sende(LICHT, "OFF")


LichtNachBewegung()
