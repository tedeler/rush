"""Alles, was gestört sein kann, meldet seinen Zustand hier: Geräte, Dienste, Topic-Gruppen, Zertifikate und Grenzwerte.

Hier entsteht daraus, was im Protokoll, in der Liste der Alarme und damit in Nachrichten steht.
"""
from collections.abc import Collection, Mapping
from typing import Any, NamedTuple

from haus.tabellen import vorfahren
from zentrale.alarme import Alarme
from zentrale.motor import Protokoll
from zentrale.ruhe import Ruhe

# „gestört“ heißt bei Grenzwerten kritisch. Das Wort steht auch in den Topics für Home Assistant und bleibt deshalb.
RANG = {"ok": 0, "warnung": 1, "gestört": 2}
# Fällt etwas aus, von dem anderes abhängt, merkt RUSH das oft beim Abhängigen zuerst. So lange wartet es höchstens auf Gewissheit
WARTEN = 600
ERHOLUNG = 300           # so lange haben abhängige Einträge Zeit, danach selbst wieder da zu sein


class Stand(NamedTuple):
    name: str
    stufe: str
    grund: str
    sofort: bool
    wort: str
    seit: float


class Stoerungen:
    def __init__(self, protokoll: Protokoll, alarme: Alarme, ruhe: Ruhe) -> None:
        self.protokoll, self.alarme, self.ruhe = protokoll, alarme, ruhe
        self._stand: dict[str, Stand] = {}          # {Pfad: was zuletzt gemeldet wurde}
        self._zurueckgehalten: set[str] = set()     # gestört, aber gerade soll es niemand erfahren
        self._abhaengig: dict[str, dict[str, tuple[list[str], float]]] = {}      # {Art: {Pfad: (hängt ab von, Zeit zur Erholung)}}
        self._zuletzt_ok: dict[str, float] = {}
        self._erholt: dict[str, float] = {}         # wann eine Störung zu Ende war

    def setze(self, pfad: str, name: str, stufe: str, grund: str = "", sofort: bool = True, wort: str = "gestört",
              zeit: float | None = None) -> None:
        """Darf beliebig oft kommen, nur ein Wechsel zählt.

        pfad: Kennung wie dienst/gitea. stufe: ok, warnung oder gestört. wort: so heißt gestört im Text.
        sofort: Eine Störung geht gleich als Nachricht hinaus. Alles andere steht im Tagesbericht.
        zeit: Wann es zuletzt wirklich zu sehen war, falls das nicht gerade eben ist."""
        alt, jetzt = self._stand.get(pfad), self.ruhe.uhr()
        if stufe == "ok":
            self._zuletzt_ok[pfad] = zeit or jetzt
            if alt and alt.stufe == "gestört":
                self._erholt[pfad] = jetzt
        self._stand[pfad] = Stand(name, stufe, grund, sofort, wort, alt.seit if alt and "ok" not in (alt.stufe, stufe) else jetzt)
        self._pruefe(pfad)

    def behalte(self, art: str, namen: Collection[str]) -> None:
        """Alles andere von dieser Art gibt es nicht mehr. Was davon zurückgehalten wird, kommt nie mehr."""
        for pfad in [p for p in self._stand if p.startswith(f"{art}/") and p.partition("/")[2] not in namen]:
            del self._stand[pfad]
            self._zurueckgehalten.discard(pfad)
            self._zuletzt_ok.pop(pfad, None)
            self._erholt.pop(pfad, None)

    def verbinde(self, art: str, eintraege: Mapping[str, dict[str, Any]]) -> None:
        """Übernimmt, wovon die Einträge abhängen. Ein Gerät bekommt nach einem Ausfall die Zeit, in der es sich melden muss."""
        self._abhaengig[art] = {f"{art}/{name}": (e["haengt_ab"], max(ERHOLUNG, e.get("stumm_nach", 0)))
                                for name, e in eintraege.items() if "haengt_ab" in e}

    def runde(self) -> None:
        """Holt nach, was zurückgehalten wurde und nach der Ruhe immer noch gestört ist."""
        for pfad in sorted(self._zurueckgehalten):
            self._pruefe(pfad)

    def grund(self, pfad: str) -> str | None:
        """Warum eine Störung hier gerade nicht gemeldet wird"""
        return self.ruhe.grund(pfad) or self._folge(pfad)

    def _eltern(self, pfad: str) -> list[str]:
        return self._abhaengig.get(pfad.partition("/")[0], {}).get(pfad, ([], 0))[0]

    def _folge(self, pfad: str) -> str | None:
        """Ist die Störung nur die Folge einer anderen? Dann genügt die eine Meldung."""
        s = self._stand.get(pfad)
        if not s or s.stufe == "ok" or pfad in (alle := vorfahren(pfad, self._eltern)):      # ein Kreis würde sich selbst verschweigen
            return None
        jetzt, erholung = self.ruhe.uhr(), self._abhaengig.get(pfad.partition("/")[0], {}).get(pfad, ([], 0))[1]
        for p in alle:
            name, eltern = p.partition("/")[2], self._stand.get(p)
            if eltern and eltern.stufe == "gestört":
                return f"hängt ab von {name}: {eltern.wort}"
            if jetzt - self._erholt.get(p, 0) < erholung:
                return f"hängt ab von {name}: erst seit kurzem wieder da"
            if self._zuletzt_ok.get(p, 0) <= s.seit and jetzt - s.seit < WARTEN:
                return f"hängt ab von {name}: wird gerade geprüft"
        return None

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
