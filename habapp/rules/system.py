"""Startet Vereinheitlichung und Szenen mit den Tabellen aus skripte/tabellen und zeigt RUSH, dass HABApp noch reagiert."""
from haus import tabellen
from haus.szenen import Szenen
from haus.ueberwachung import Laufzeitmelder, Lebenszeichen, Puls
from haus.vereinheitlichen import Vereinheitlichen

werte, befehle = tabellen.topics()
Vereinheitlichen(werte, befehle)
punkte = tabellen.datenpunkte()
Szenen(tabellen.szenen(punkte), punkte)
Lebenszeichen()
Puls()
Laufzeitmelder()
