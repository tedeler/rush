"""Szenen: ein gespeicherter Zustand mehrerer Datenpunkte, der sich wiederherstellen lässt.

haus/szene/<name>         ON, solange alles so steht, sonst OFF (gespeichert)
haus/szene/<name>/set     ON stellt die Szene her, OFF macht je nach Szene nichts oder stellt den Zustand davor wieder her
haus/szene/<name>/vorher  der Zustand vor dem Herstellen (gespeichert, übersteht also einen Neustart)
"""
import json
from collections.abc import Callable, Collection
from functools import wraps

from haus import datenpunkte as dp
from haus import laeufe, tabellen
from haus.datenpunkte import Eintrag, Punkte
from haus.regel import Regel
from haus.wandeln import Wert

BASIS = "haus/szene/"


def _einzeln(funktion: Callable[["Szenen", Eintrag], None]) -> Callable[["Szenen", Eintrag], None]:
    """HABApp ruft in mehreren Threads zugleich auf. Zwei Szenen sollen sich nicht gegenseitig hineinschalten."""
    @wraps(funktion)
    def rufe(self: "Szenen", szene: Eintrag) -> None:
        with self._schloss:
            return funktion(self, szene)
    return rufe


class Szenen(Regel):
    """Eine Regel für alle Szenen: So ersetzt der Befehl einer Szene den noch wartenden einer anderen."""

    def __init__(self, szenen: Punkte, punkte: Punkte) -> None:
        self._szenen, self._eintraege = szenen, punkte
        super().__init__()

    def start(self) -> None:
        self.datei = "Szenen"      # so heißt sie im Ablaufprotokoll
        for name, szene in self._szenen.items():
            self._beginne(BASIS + name, szene)

    def _beginne(self, topic: str, szene: Eintrag) -> None:
        pruefe = self.gebuendelt(1, lambda: self.pruefe(szene))
        self.merke(topic + "/vorher")
        for e in (self._eintraege[m["punkt"]] for m in szene["punkte"]):
            for quelle in {t for t, _ in dp.quellen(e)}:
                self.listen_event(quelle, lambda _: pruefe())
            self._punkt(e["name"])
        self.wenn(topic + "/set", lambda _: self.stelle_her(szene), gleich="ON")
        self.wenn(topic + "/set", lambda _: self.schalte_aus(szene), gleich="OFF")
        pruefe()

    def _soll(self, szene: Eintrag) -> dict[str, Wert]:
        return dp.wirksam(self._eintraege, {m["punkt"]: m["wert"] for m in szene["punkte"]})

    def _stimmt(self, name: str, soll: Wert) -> bool:
        return dp.stimmt(self._eintraege[name], self.lies(name), soll)

    def _unterwegs(self, name: str) -> Wert:
        """Der Wert, den ein Datenpunkt gerade annehmen soll, solange das Gerät ihn noch nicht gemeldet hat"""
        befehl = self._befehle.get(f"punkt {name}")
        return befehl.erwartet if befehl and befehl.wartet else None

    @_einzeln
    def pruefe(self, szene: Eintrag) -> None:
        soll = self._soll(szene)
        if all(self.lies(n) is None for n in soll):      # nach dem Start ist der Broker vielleicht noch nicht da
            return
        self.sende(BASIS + szene["name"], "ON" if all(self._stimmt(n, w) for n, w in soll.items()) else "OFF",
                   behalten=True, nur_aenderung=True)

    def _setze(self, werte: dict[str, Wert], gesperrt: Collection[str] = ()) -> None:
        """Schaltet nur, was abweicht oder gerade woandershin unterwegs ist."""
        for name, wert in werte.items():
            if name in gesperrt:
                laeufe.schritt(self, "bedingung", text=f"{name} bleibt, wie es ist: In der Szene noch nicht ausdrücklich bestätigt")
            elif (ziel := self._unterwegs(name)) is None and not self._stimmt(name, wert) or \
                    ziel is not None and not dp.stimmt(self._eintraege[name], ziel, wert):
                self.setze(name, wert)

    @_einzeln
    def stelle_her(self, szene: Eintrag) -> None:
        if szene.get("aus") == "vorher":
            self._merke_zustand(szene)
        self._setze(self._soll(szene), tabellen.unbestaetigt(szene, self._eintraege))

    def _vorher(self, szene: Eintrag) -> dict[str, Wert]:
        wert = self.merke(BASIS + szene["name"] + "/vorher").value
        if isinstance(wert, str):
            try:
                wert = json.loads(wert)
            except ValueError:
                return {}
        return {n: w for n, w in wert.items() if n in self._eintraege} if isinstance(wert, dict) else {}

    def _merke_zustand(self, szene: Eintrag) -> None:
        """Heikles kommt nicht hinein: Ein Schloss soll nicht aufgehen, weil eine Szene endet."""
        soll, alt = self._soll(szene), self._vorher(szene)
        unterwegs = any((z := self._unterwegs(n)) is not None and dp.stimmt(self._eintraege[n], z, w) for n, w in soll.items())
        gilt = all(self._stimmt(n, w) for n, w in soll.items())
        if alt and (unterwegs or gilt):       # zweimal gedrückt, der Zustand davor bleibt der von vorhin
            return
        ist = {m["punkt"]: self.lies(m["punkt"]) for m in szene["punkte"] if not dp.ist_heikel(self._eintraege[m["punkt"]])}
        if fehlt := [n for n, w in ist.items() if w is None]:
            laeufe.schritt(self, "bedingung", text=f"Zustand davor unbekannt, bleibt beim Ausschalten so: {', '.join(fehlt)}")
        self.sende(BASIS + szene["name"] + "/vorher", {n: w for n, w in ist.items() if w is not None}, behalten=True)

    @_einzeln
    def schalte_aus(self, szene: Eintrag) -> None:
        vorher = self._vorher(szene) if szene.get("aus") == "vorher" else {}
        if not vorher:
            laeufe.schritt(self, "bedingung", text="Nichts zu tun: " + (
                "Es ist kein Zustand von vorher bekannt" if szene.get("aus") == "vorher" else "Diese Szene lässt sich nur einschalten"))
            return
        # Was seitdem jemand von Hand verstellt hat, bleibt so. Was die Szene gerade erst schaltet, zählt als nicht verstellt.
        soll = self._soll(szene)
        unberuehrt = {n for n, w in soll.items() if self._stimmt(n, w) or self._unterwegs(n) is not None}
        moeglich = {n: w for n, w in dp.wirksam(self._eintraege, vorher).items() if not dp.ist_heikel(self._eintraege[n])}
        self._setze({n: w for n, w in moeglich.items() if n in unberuehrt})
        self.sende(BASIS + szene["name"] + "/vorher", "", behalten=True)
