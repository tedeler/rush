"""Gerätegruppe

Beschreibt gleichartige Geräte in Python. RUSH schlägt sie unter „Szenen“, „Datenpunkte“ vor, dort bestätigst du sie."""
import re

from haus.regel import Geraet, Regel, Wert

NAMEN = {"0001": "Küche", "0002": "Bad"}     # Kennung im Topic: Name im Haus


class Rolllaeden(Regel):
    def start(self) -> None:
        self.erkenne(self.geraet)

    def geraet(self, topic: str, wert: Wert) -> Geraet | None:
        """Gehört dieses Topic zu einem Rollladen? wert ist die letzte Nachricht."""
        fund = re.fullmatch(r"beispiel/([^/]+)/level", topic)
        if not fund or not isinstance(wert, (int, float)):
            return None
        kennung = fund[1]
        return Geraet(
            titel=f"Rollladen {NAMEN.get(kennung, kennung)}", geraeteart="rollladen",
            lesen=topic, setzen=f"beispiel/{kennung}/level/set",
            faktor=100, min=0, max=100, toleranz=2, einheit="%")      # das Gerät meldet 0 bis 1


Rolllaeden()
