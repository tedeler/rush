"""Merkt sich, wann die Überwachung Alarm geschlagen hat und wann alles wieder in Ordnung war."""
import time

from zentrale.ablage import lies_json, schreibe_json

TAGE = 365
JE_EINTRAG = 200


class Alarme:
    def __init__(self, datei, melde, uhr=time.time):
        self.datei, self._melde, self.uhr = datei, melde, uhr
        try:
            self.daten = lies_json(datei)        # {"dienst/gitea": [{"beginn", "ende", "grund"}]}, älteste zuerst
        except ValueError:
            self.daten = {}
            melde("Die Liste der Alarme war beschädigt und beginnt neu", "WARNING")

    def setze(self, pfad, gestoert, grund=""):
        """Nur ein Wechsel zählt. Wer nach einem Neustart noch gestört ist, bekommt keinen zweiten Alarm."""
        liste = self.daten.get(pfad, [])
        offen = bool(liste) and liste[-1]["ende"] is None
        if bool(gestoert) == offen:
            return
        jetzt = self.uhr()
        if gestoert:
            liste = [a for a in liste if a["beginn"] > jetzt - TAGE * 86400][-JE_EINTRAG + 1:]
            self.daten[pfad] = [*liste, {"beginn": jetzt, "ende": None, "grund": grund}]
        else:
            liste[-1]["ende"] = jetzt
        try:
            schreibe_json(self.datei, self.daten)
        except OSError as fehler:                # die Überwachung selbst muss weiterlaufen
            self._melde(f"Alarme lassen sich nicht speichern: {fehler}", "WARNING")

    def stand(self, pfad, letzte=20):
        """Anzahl der Alarme im letzten Jahr und die neuesten zuerst"""
        liste = [a for a in self.daten.get(pfad, []) if a["beginn"] > self.uhr() - TAGE * 86400]
        return {"anzahl": len(liste), "alarme": liste[:-letzte - 1:-1]}
