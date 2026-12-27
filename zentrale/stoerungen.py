"""Alles, was gestört sein kann, meldet seinen Zustand hier: Geräte, Dienste, Topic-Gruppen, Zertifikate und Grenzwerte.

Hier entsteht daraus, was im Protokoll, in der Liste der Alarme und damit in Nachrichten steht.
"""
from collections.abc import Collection
from typing import NamedTuple

from zentrale.alarme import Alarme
from zentrale.motor import Protokoll
from zentrale.ruhe import Ruhe

# „gestört“ heißt bei Grenzwerten kritisch. Das Wort steht auch in den Topics für Home Assistant und bleibt deshalb.
RANG = {"ok": 0, "warnung": 1, "gestört": 2}


class Stand(NamedTuple):
    name: str
    stufe: str
    grund: str
    sofort: bool
    wort: str


class Stoerungen:
    def __init__(self, protokoll: Protokoll, alarme: Alarme, ruhe: Ruhe) -> None:
        self.protokoll, self.alarme, self.ruhe = protokoll, alarme, ruhe
        self._stand: dict[str, Stand] = {}          # {Pfad: was zuletzt gemeldet wurde}
        self._zurueckgehalten: set[str] = set()     # gestört, aber gerade soll es niemand erfahren

    def setze(self, pfad: str, name: str, stufe: str, grund: str = "", sofort: bool = True, wort: str = "gestört") -> None:
        """Darf beliebig oft kommen, nur ein Wechsel zählt.

        pfad: Kennung wie dienst/gitea. stufe: ok, warnung oder gestört. wort: so heißt gestört im Text.
        sofort: Eine Störung geht gleich als Nachricht hinaus. Alles andere steht im Tagesbericht."""
        self._stand[pfad] = Stand(name, stufe, grund, sofort, wort)
        self._pruefe(pfad)

    def behalte(self, art: str, namen: Collection[str]) -> None:
        """Was sonst noch von dieser Art zurückgehalten wird, gibt es nicht mehr und wird nie gemeldet."""
        self._zurueckgehalten = {p for p in self._zurueckgehalten if not p.startswith(f"{art}/") or p.partition("/")[2] in namen}

    def runde(self) -> None:
        """Holt nach, was zurückgehalten wurde und nach der Ruhe immer noch gestört ist."""
        for pfad in sorted(self._zurueckgehalten):
            self._pruefe(pfad)

    def grund(self, pfad: str) -> str | None:
        """Warum eine Störung hier gerade nicht gemeldet wird"""
        return self.ruhe.grund(pfad)

    def _pruefe(self, pfad: str) -> None:
        s = self._stand[pfad]
        # Verglichen wird mit dem Alarm auf der Platte. Nach einem Neustart käme dieselbe Störung sonst noch einmal
        if s.stufe == (self.alarme.offen(pfad) or "ok"):
            self._zurueckgehalten.discard(pfad)
            return
        text = f"{s.name}: " + {"ok": "ok", "warnung": "Warnung", "gestört": s.wort}[s.stufe]
        if s.stufe != "ok":
            text += f" ({s.grund})" if s.grund else ""
            if ruhe := self.grund(pfad):
                if pfad not in self._zurueckgehalten:
                    self._zurueckgehalten.add(pfad)
                    self.protokoll.dazu("INFO", "ueberwachung", f"{text}. Keine Meldung, {ruhe}")
                return
        self._zurueckgehalten.discard(pfad)
        self.alarme.setze(pfad, s.stufe != "ok", s.grund, s.stufe)
        art = "INFO" if s.stufe == "ok" else "ERROR" if s.stufe == "gestört" and s.sofort else "WARNING"
        self.protokoll.dazu(art, "ueberwachung", text, problem=None if art == "WARNING" else pfad)
