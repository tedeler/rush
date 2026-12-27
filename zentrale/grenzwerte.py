"""Prüft Messwerte vom Broker gegen die Grenzen aus dienste.yml.

Ein Eintrag gilt für ein Topic oder mit + und # für viele. Er ist so schlecht wie der schlechteste Wert darunter.
"""
from typing import Any

import aiomqtt

from haus.tabellen import wandle
from haus.wandeln import Wert, Zahl
from zentrale.stoerungen import RANG

GRENZEN = (("gestört", "kritisch"), ("warnung", "warnung"))      # (Stufe, Anfang der Felder in der Tabelle)
MAX_TOPICS = 1000        # je Eintrag
IM_GRUND = 3


def lesbar(zahl: Zahl, einheit: str = "") -> str:
    return f"{zahl} {einheit}".strip().replace(".", ",", 1)


def verletzt(e: dict[str, Any], art: str, wert: Zahl, schon: bool = False) -> str | None:
    """Welche Grenze verletzt ist, etwa „über 30“. schon: Sie war es bisher, dann zählt der Abstand für den Rückweg."""
    abstand = e.get("abstand", 0) if schon else 0
    oben, unten = e.get(f"{art}_ueber"), e.get(f"{art}_unter")
    if oben is not None and wert > oben - abstand:
        return f"über {lesbar(oben)}"
    if unten is not None and wert < unten + abstand:
        return f"unter {lesbar(unten)}"
    return None


class Messwert:
    """Der letzte Wert eines Topics und seit wann er welche Grenze verletzt"""

    def __init__(self) -> None:
        self.wert: Zahl | None = None
        self.seit: dict[str, float] = {}         # {Stufe: Zeit}
        self.grenze: dict[str, str] = {}         # {Stufe: Text}

    def nimm(self, e: dict[str, Any], wert: Zahl, jetzt: float) -> None:
        self.wert = wert
        for stufe, art in GRENZEN:
            # Der Abstand gilt erst, wenn wirklich Alarm war, nicht schon während der Wartezeit
            text = verletzt(e, art, wert, stufe in self.seit and jetzt - self.seit[stufe] >= e.get("dauer", 0))
            if text is None:
                self.seit.pop(stufe, None)
            else:
                self.seit.setdefault(stufe, jetzt)
                self.grenze[stufe] = text

    def stufe(self, e: dict[str, Any], jetzt: float) -> str:
        return next((s for s, _ in GRENZEN if s in self.seit and jetzt - self.seit[s] >= e.get("dauer", 0)), "ok")


class Grenzwert:
    def __init__(self, eintrag: dict[str, Any]) -> None:
        self.eintrag = eintrag
        self.werte: dict[str, Messwert] = {}     # {Topic: Messwert}
        self.zustand, self.grund, self.zeit = "unbekannt", "", None

    zeit: float | None

    def nimm(self, topic: str, roh: Wert, jetzt: float) -> None:
        """Was keine Zahl ist oder das Feld nicht enthält, zählt nicht."""
        try:
            wert = wandle({**self.eintrag, "typ": "zahl"}, roh)
        except (LookupError, ValueError, TypeError):
            return
        if isinstance(wert, str) or topic not in self.werte and len(self.werte) >= MAX_TOPICS:
            return
        self.werte.setdefault(topic, Messwert()).nimm(self.eintrag, wert, jetzt)

    def pruefe(self, jetzt: float) -> None:
        """Bringt zustand und grund auf den neuesten Stand."""
        if not self.werte:
            return
        stufen = {t: w.stufe(self.eintrag, jetzt) for t, w in self.werte.items()}
        zustand = max(stufen.values(), key=RANG.__getitem__)
        if zustand != self.zustand:
            self.zustand, self.zeit = zustand, jetzt
        schuld = sorted(t for t, s in stufen.items() if s == zustand != "ok")
        einheit, viele = self.eintrag.get("einheit", ""), self.viele
        texte = []
        for t in schuld[:IM_GRUND]:
            w = self.werte[t]
            texte.append((f"{t}: " if viele else "") + f"{lesbar(w.wert or 0, einheit)}, {w.grenze[zustand]}")
        if len(schuld) > IM_GRUND:
            texte.append(f"und {len(schuld) - IM_GRUND} weitere")
        self.grund = "; ".join(texte)

    @property
    def viele(self) -> bool:
        return bool({"+", "#"} & set(self.eintrag["topic"].split("/")))

    def anzeige(self) -> str:
        """Der letzte Wert, bei mehreren Topics deren Anzahl"""
        if not self.werte:
            return ""
        if self.viele:
            return f"{len(self.werte)} {'Wert' if len(self.werte) == 1 else 'Werte'}"
        return lesbar(next(iter(self.werte.values())).wert or 0, self.eintrag.get("einheit", ""))

    def passt(self, topic: str) -> bool:
        return aiomqtt.Topic(topic).matches(self.eintrag["topic"])
