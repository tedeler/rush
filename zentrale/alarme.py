"""Merkt sich, wann die Überwachung Alarm geschlagen hat und wann alles wieder in Ordnung war."""
import time
from pathlib import Path
from typing import Any

from zentrale.ablage import Melder, Uhr, lies_json, schreibe_json

TAGE = 365
JE_EINTRAG = 200


class Alarme:
    def __init__(self, datei: Path, melde: Melder, uhr: Uhr = time.time) -> None:
        self.datei, self._melde, self.uhr = datei, melde, uhr
        try:
            self.daten = lies_json(datei)        # {"dienst/gitea": [{"beginn", "ende", "grund"}]}, älteste zuerst. Warnungen mit stufe
        except ValueError:
            self.daten = {}
            melde("Die Liste der Alarme war beschädigt und beginnt neu", "WARNING")
        self.datei_zurueckgesetzt = datei.with_name("alarme_zurueckgesetzt.json")
        try:
            self.zurueckgesetzt = lies_json(self.datei_zurueckgesetzt).get("zeit")
        except ValueError:
            self.zurueckgesetzt = None

    def offen(self, pfad: str) -> str | None:
        """Die Stufe des Alarms, der gerade besteht"""
        liste = self.daten.get(pfad)
        return liste[-1].get("stufe", "gestört") if liste and liste[-1]["ende"] is None else None

    def setze(self, pfad: str, gestoert: bool, grund: str = "", stufe: str = "gestört") -> None:
        """Nur ein Wechsel zählt. Wer nach einem Neustart noch gestört ist, bekommt keinen zweiten Alarm.
        Wird aus einer Warnung eine Störung oder umgekehrt, bleibt es derselbe Alarm."""
        liste, offen = self.daten.get(pfad, []), self.offen(pfad)
        if bool(gestoert) == bool(offen) and (not offen or offen == stufe):
            return
        jetzt, mehr = self.uhr(), {} if stufe == "gestört" else {"stufe": stufe}
        if offen and gestoert:
            liste[-1] = {"beginn": liste[-1]["beginn"], "ende": None, "grund": grund, **mehr}
        elif gestoert:
            liste = [a for a in liste if a["beginn"] > jetzt - TAGE * 86400][-JE_EINTRAG + 1:]
            self.daten[pfad] = [*liste, {"beginn": jetzt, "ende": None, "grund": grund, **mehr}]
        else:
            liste[-1]["ende"] = jetzt
        try:
            schreibe_json(self.datei, self.daten)
        except OSError as fehler:                # die Überwachung selbst muss weiterlaufen
            self._melde(f"Alarme lassen sich nicht speichern: {fehler}", "WARNING")

    def setze_zurueck(self) -> None:
        """Blendet alles aus, was schon vorbei ist. Gelöscht wird nichts, denn der Tagesbericht zählt weiter alle Alarme."""
        jetzt = self.uhr()
        schreibe_json(self.datei_zurueckgesetzt, {"zeit": jetzt})
        self.zurueckgesetzt = jetzt

    def stand(self, pfad: str, letzte: int = 20) -> dict[str, Any]:
        """Anzahl der Alarme im letzten Jahr und die neuesten zuerst, ohne zurückgesetzte. beginne: die neuesten mit ihnen"""
        alle = [a for a in self.daten.get(pfad, []) if a["beginn"] > self.uhr() - TAGE * 86400]
        liste = [a for a in alle if a["ende"] is None or a["ende"] > (self.zurueckgesetzt or 0)]
        return {"anzahl": len(liste), "alarme": liste[:-letzte - 1:-1], "beginne": [a["beginn"] for a in alle[:-letzte - 1:-1]]}
