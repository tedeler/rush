"""Grenzwert mit Schaltabstand

Schaltet ein Gerät ein, wenn ein Messwert zu hoch wird, und erst deutlich darunter wieder aus."""
from haus.regel import Regel

MESSWERT = "haus/beispiel/luftfeuchte"
GERAET = "haus/beispiel/luefter/set"
EIN_AB = 65
AUS_UNTER = 55


class Grenzwert(Regel):
    def start(self) -> None:
        self.an: bool | None = None   # nach dem Start unbekannt
        self.bei(MESSWERT, self.gemessen)

    def gemessen(self, wert: float) -> None:
        if wert >= EIN_AB and self.an is not True:
            self.schalte(True)
        elif wert < AUS_UNTER and self.an is not False:
            self.schalte(False)

    def schalte(self, an: bool) -> None:
        self.an = an
        self.sende(GERAET, "ON" if an else "OFF")


Grenzwert()
