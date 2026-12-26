"""Szene als Skript

Für Szenen mit eigener Logik. Einfache Szenen speicherst du ohne Skript auf der Seite „Szenen“."""
from haus.regel import Regel, Wert

# ON, solange alles passt. ON an dasselbe Topic mit /set stellt die Szene her und schaltet nur, was abweicht.
SZENE = "haus/szene/filmabend"
GERAETE: dict[str, Wert] = {     # Topic mit dem Zustand: Sollwert. Der Befehl geht an dasselbe Topic mit /set
    "haus/beispiel/deckenlicht": "OFF",
    "haus/beispiel/stehlampe": "ON",
    "haus/beispiel/rollladen": 30,
}


class Szene(Regel):
    def start(self) -> None:
        for topic in GERAETE:
            self.merke(topic)
            self.bei(topic, self.gebuendelt(1, self.pruefe))
        self.wenn(SZENE + "/set", self.stelle_her, gleich="ON")

    def pruefe(self, _wert: Wert) -> None:
        stimmt = all(self.gilt(topic, gleich=soll) for topic, soll in GERAETE.items())
        self.sende(SZENE, "ON" if stimmt else "OFF", behalten=True, nur_aenderung=True)

    def stelle_her(self, _wert: Wert) -> None:
        for topic, soll in GERAETE.items():
            if not self.gilt(topic, gleich=soll):
                self.sende(topic + "/set", soll)


Szene()
