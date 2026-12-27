"""Alles, was gestört sein kann, meldet seinen Zustand hier: Geräte, Dienste und Grenzwerte.

Hier entsteht daraus, was im Protokoll, in der Liste der Alarme und damit in Nachrichten steht.
"""
from zentrale.alarme import Alarme
from zentrale.motor import Protokoll

# „gestört“ heißt bei Grenzwerten kritisch. Das Wort steht auch in den Topics für Home Assistant und bleibt deshalb.
RANG = {"ok": 0, "warnung": 1, "gestört": 2}


class Stoerungen:
    def __init__(self, protokoll: Protokoll, alarme: Alarme) -> None:
        self.protokoll, self.alarme = protokoll, alarme
        self._stufen: dict[str, str] = {}        # {Pfad: Stufe}

    def setze(self, pfad: str, name: str, stufe: str, grund: str = "", sofort: bool = True, wort: str = "gestört") -> None:
        """Darf beliebig oft kommen, nur ein Wechsel zählt.

        pfad: Kennung wie dienst/gitea. stufe: ok, warnung oder gestört. wort: so heißt gestört im Text.
        sofort: Eine Störung geht gleich als Nachricht hinaus. Alles andere steht im Tagesbericht."""
        # Nach einem Neustart zählt, was noch offen ist. Sonst käme dieselbe Störung noch einmal
        alt = self._stufen.get(pfad) or self.alarme.offen(pfad)
        self._stufen[pfad] = stufe
        if stufe == (alt or "ok"):
            return
        self.alarme.setze(pfad, stufe != "ok", grund, stufe)
        art = "INFO" if stufe == "ok" else "ERROR" if stufe == "gestört" and sofort else "WARNING"
        text = {"ok": "ok", "warnung": "Warnung", "gestört": wort}[stufe]
        self.protokoll.dazu(art, "ueberwachung", f"{name}: {text}" + (f" ({grund})" if grund and stufe != "ok" else ""),
                            problem=None if art == "WARNING" else pfad)
