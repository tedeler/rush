"""Startet Vereinheitlichung und Überwachung mit den Tabellen aus skripte/tabellen."""
from haus import tabellen
from haus.ueberwachung import DienstWaechter, GeraeteWaechter, Laufzeitmelder, Lebenszeichen
from haus.vereinheitlichen import Vereinheitlichen

werte, befehle = tabellen.topics()
Vereinheitlichen(werte, befehle)
GeraeteWaechter(werte)
DienstWaechter(tabellen.dienste())
Lebenszeichen()
Laufzeitmelder()
