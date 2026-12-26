"""Startet Vereinheitlichung, Szenen und Überwachung mit den Tabellen aus skripte/tabellen."""
from haus import tabellen
from haus.szenen import Szenen
from haus.ueberwachung import DienstWaechter, GeraeteWaechter, Laufzeitmelder, Lebenszeichen
from haus.vereinheitlichen import Vereinheitlichen

werte, befehle = tabellen.topics()
Vereinheitlichen(werte, befehle)
punkte = tabellen.datenpunkte()
Szenen(tabellen.szenen(punkte), punkte)
GeraeteWaechter(werte)
DienstWaechter(tabellen.dienste())
Lebenszeichen()
Laufzeitmelder()
