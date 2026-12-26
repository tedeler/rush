"""Startet die Vereinheitlichung mit den Tabellen aus skripte/tabellen und zeigt RUSH, dass HABApp noch reagiert."""
from haus import tabellen
from haus.ueberwachung import Laufzeitmelder, Lebenszeichen, Puls
from haus.vereinheitlichen import Vereinheitlichen

werte, befehle = tabellen.topics()
Vereinheitlichen(werte, befehle)
Lebenszeichen()
Puls()
Laufzeitmelder()
