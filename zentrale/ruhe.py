"""Wann die Überwachung schweigt: von Hand stummgeschaltet oder während einer geplanten Wartung."""
import datetime
import time
from pathlib import Path
from typing import Any

from haus.tabellen import WOCHENTAGE
from zentrale.ablage import Melder, Uhr, lies_json, schreibe_json
from zentrale.benachrichtigung import ortszeit

ALLES = "*"


def gehoert_zu(pfad: str, eintrag: str) -> bool:
    """Das Zertifikat gehört zu seinem Dienst, alles unter host/nas/ zum Host."""
    pfad = "dienst/" + pfad.removeprefix("zertifikat/") if pfad.startswith("zertifikat/") else pfad
    return eintrag in (ALLES, pfad) or eintrag.startswith("host/") and pfad.startswith(eintrag + "/")


def laeuft_bis(w: dict[str, Any], jetzt: float) -> float | None:
    """Das Ende der Wartung, wenn sie gerade läuft. Geht sie über Mitternacht, zählt der Wochentag des Beginns."""
    hier = ortszeit(jetzt)
    von, bis = (datetime.time.fromisoformat(w[k]) for k in ("von", "bis"))
    for zurueck in (0, 1):
        tag = hier.date() - datetime.timedelta(days=zurueck)
        if "tage" in w and WOCHENTAGE[tag.weekday()] not in w["tage"]:
            continue
        beginn = datetime.datetime.combine(tag, von, hier.tzinfo)
        ende = datetime.datetime.combine(tag + datetime.timedelta(days=bis <= von), bis, hier.tzinfo)
        if beginn.timestamp() <= jetzt < ende.timestamp():
            return ende.timestamp()
    return None


class Ruhe:
    def __init__(self, datei: Path, melde: Melder, uhr: Uhr = time.time) -> None:
        self.datei, self._melde, self.uhr = datei, melde, uhr
        self.wartungen: list[dict[str, Any]] = []        # aus dienste.yml
        try:
            self.stumm: dict[str, float] = lies_json(datei)      # {Pfad oder *: bis wann}
        except ValueError:
            self.stumm = {}

    def stelle(self, pfad: str, bis: float | None) -> None:
        """bis: None hebt es auf"""
        jetzt = self.uhr()
        self.stumm = {p: b for p, b in self.stumm.items() if b > jetzt and p != pfad}
        if bis:
            self.stumm[pfad] = bis
        schreibe_json(self.datei, self.stumm)
        was = "die ganze Überwachung" if pfad == ALLES else pfad.partition("/")[2]
        self._melde(f"Stummgeschaltet: {was} bis {ortszeit(bis):%d.%m. %H:%M}" if bis else f"Nicht mehr stummgeschaltet: {was}")

    def benenne_um(self, alt: str, neu: str | None) -> None:
        """neu: None, wenn es den Eintrag nicht mehr gibt"""
        if (bis := self.stumm.pop(alt, None)) is None:
            return
        if neu:
            self.stumm[neu] = bis
        schreibe_json(self.datei, self.stumm)

    def bis(self, pfad: str) -> float | None:
        """Bis wann genau dieser Eintrag von Hand stummgeschaltet ist"""
        bis = self.stumm.get(pfad, 0)
        return bis if bis > self.uhr() else None

    def grund(self, pfad: str) -> str | None:
        """Warum gerade nichts gemeldet wird"""
        jetzt = self.uhr()
        stumm = max((b for p, b in self.stumm.items() if b > jetzt and gehoert_zu(pfad, p)), default=None)
        if stumm:
            return f"stumm bis {ortszeit(stumm):%d.%m. %H:%M}"
        for w in self.wartungen:
            if any(gehoert_zu(pfad, p) for p in w.get("fuer", [ALLES])) and (ende := laeuft_bis(w, jetzt)):
                return f"Wartung {w['name']} bis {ortszeit(ende):%H:%M}"
        return None
