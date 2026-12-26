"""Szene

Stellt mehrere Geräte auf einmal ein und zeigt auf einem Topic, ob gerade alles so steht."""
from haus.regel import Regel

# ON, solange alles passt. ON an dasselbe Topic mit /set stellt die Szene her und schaltet nur, was abweicht.
SZENE = "haus/szene/filmabend"
GERAETE = {     # Topic mit dem Zustand: Sollwert. Der Befehl geht an dasselbe Topic mit /set
    "haus/beispiel/deckenlicht": "OFF",
    "haus/beispiel/stehlampe": "ON",
    "haus/beispiel/rollladen": 30,
}


class Szene(Regel):
    def start(self):
        for topic in GERAETE:
            self.merke(topic)
            self.bei(topic, self.gebuendelt(1, self.pruefe))
        self.wenn(SZENE + "/set", self.stelle_her, gleich="ON")

    def pruefe(self, _wert):
        stimmt = all(self.gilt(topic, gleich=soll) for topic, soll in GERAETE.items())
        self.sende(SZENE, "ON" if stimmt else "OFF", behalten=True, nur_aenderung=True)

    def stelle_her(self, _wert):
        for topic, soll in GERAETE.items():
            if not self.gilt(topic, gleich=soll):
                self.sende(topic + "/set", soll)


Szene()
