"""Befehl mit Bestätigung

Schaltet ein Gerät jeden Abend aus und prüft, ob es wirklich aus ist. Sonst versucht es das Skript noch zweimal."""
from haus.regel import Regel

GERAET = "haus/beispiel/buegeleisen/set"
ZUSTAND = "haus/beispiel/buegeleisen"      # hier meldet das Gerät ON oder OFF
MELDUNG = "haus/beispiel/buegeleisen/meldung"
UHRZEIT = "23:00"


class BefehlMitBestaetigung(Regel):
    def start(self) -> None:
        self.merke(ZUSTAND)
        self.taeglich(UHRZEIT, self.aus)

    def aus(self) -> None:
        self.befehl(GERAET, "OFF", bestaetigung=ZUSTAND, zeit=10, versuche=3,
                    bei_erfolg=lambda: self.sende(MELDUNG, "ist aus", behalten=True),
                    bei_fehler=lambda: self.sende(MELDUNG, "reagiert nicht", behalten=True))


BefehlMitBestaetigung()
