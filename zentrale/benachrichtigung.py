"""Schickt eine Nachricht, wenn etwas Aufmerksamkeit braucht, und auf Wunsch eine, wenn es wieder geht.

Was dazu zählt, steht in lage.py. Über welche Wege es hinausgeht, steht in kanaele.py.
"""
import asyncio
import time

from zentrale.ablage import lies_json, schreibe_json
from zentrale.kanaele import KANAELE, stelle_zu

TAKT = 15
SAMMELN = 60                             # was so kurz nacheinander kommt, geht in eine Nachricht
ABGEKLUNGEN = 180                        # so lange muss es gut sein, damit es als behoben gilt
PAUSE = 3600                             # dasselbe Problem frühestens danach wieder melden
VERSUCH, VERSUCH_MAX = 60, 1800          # Abstand der Versuche, wenn kein Kanal geht


JE_KANAL = 10                            # so viele Zustellungen bleiben zum Nachsehen


def dauer(sekunden):
    for teiler, eins, viele in ((86400, "Tag", "Tagen"), (3600, "Stunde", "Stunden"), (60, "Minute", "Minuten")):
        if sekunden >= teiler:
            n = int(sekunden // teiler)
            return f"{n} {eins if n == 1 else viele}"
    return "weniger als einer Minute"


def mit_praefix(praefix, betreff):
    return f"{praefix} {betreff}".strip()


def verfasse(neu, behoben, adresse, jetzt):
    """(Betreff, Text). neu: Punkte aus lage(), behoben: gemerkte Einträge"""
    if len(neu) == 1:
        betreff = neu[0]["titel"]
    elif neu:
        betreff = f"{len(neu)} Probleme"
    else:
        betreff = f"Wieder in Ordnung: {behoben[0]['titel']}" if len(behoben) == 1 else f"{len(behoben)} Probleme behoben"
    teile = []
    for p in neu:
        zeilen = [p["titel"], p["text"][:500], p.get("zeit") and f"Seit {dauer(jetzt - p['zeit'])}",
                  adresse and f"{adresse}/#{p['seite']}"]
        teile.append("\n".join(filter(None, zeilen)))
    if behoben:
        teile.append("Wieder in Ordnung:\n" + "\n".join(
            f"- {g['titel']} (gemeldet vor {dauer(jetzt - g['zeit'])})" for g in behoben))
    return " ".join(betreff.split())[:150], "\n\n".join(teile) + "\n"


class Benachrichtiger:
    def __init__(self, datei, einstellungen, lies_lage, melde, uhr=time.time, kanaele=KANAELE):
        self.datei, self.einstellungen, self.lies_lage = datei, einstellungen, lies_lage
        self._melde, self.uhr, self.kanaele = melde, uhr, kanaele
        try:
            self.gemeldet = lies_json(datei)     # {Schlüssel: {"titel", "zeit", "stand": offen|behoben|zu}}
        except ValueError:
            self.gemeldet = {}
        self.datei_zustellungen = datei.with_name("zustellungen.json")
        try:
            self.zustellungen = lies_json(self.datei_zustellungen)      # {Kanal: [Ergebnis von stelle_zu]}, neueste zuerst
        except ValueError:
            self.zustellungen = {}
        self.gesehen = {}                        # {Schlüssel: {"seit", "zuletzt"}}
        self.fehler, self.zuletzt = {}, None     # {Kanal: Grund}, Zeit der letzten Nachricht
        self._sammelt_seit, self._naechster, self._abstand = None, 0, VERSUCH
        self._aufgabe = None

    async def starte(self):
        self._aufgabe = asyncio.create_task(self._laufe())

    async def beende(self):
        if self._aufgabe:
            self._aufgabe.cancel()
            await asyncio.gather(self._aufgabe, return_exceptions=True)

    async def _laufe(self):
        while True:
            await asyncio.sleep(TAKT)
            try:
                await self.runde()
            except Exception as fehler:          # die Schleife muss weiterlaufen
                self._melde(f"Benachrichtigung: {type(fehler).__name__}: {fehler}", "ERROR")

    def aktive(self):
        return [k for k in self.kanaele if self.einstellungen[k]["an"]]

    def stand(self):
        return {"kanaele": [{"kanal": k, "name": self.kanaele[k].name, "fehler": self.fehler.get(k)} for k in self.aktive()],
                "zuletzt": self.zuletzt}

    async def runde(self):
        if not self.aktive():
            if self.gemeldet or self.gesehen:    # nach dem Einschalten beginnt alles von vorn
                self.gemeldet, self.gesehen = {}, {}
                self._sichere()
            self.fehler, self._sammelt_seit = {}, None
            return
        jetzt, lage = self.uhr(), await self.lies_lage()
        self._verfolge(lage, jetzt)
        neu = [s for s, p in lage.items() if p["zustand"] == "schlecht" and self._faellig(s, p, jetzt)]
        behoben = [s for s, g in self.gemeldet.items() if g["stand"] == "behoben"]
        if not neu and not behoben:
            self._sammelt_seit = None
            return
        self._sammelt_seit = self._sammelt_seit or jetzt
        if jetzt - self._sammelt_seit < SAMMELN or jetzt < self._naechster:
            return
        e = self.einstellungen["benachrichtigung"]
        betreff, text = verfasse([lage[s] for s in neu], [self.gemeldet[s] for s in behoben], e["adresse"], jetzt)
        if not await self._sende(mit_praefix(e["praefix"], betreff), text):
            self._melde(f"„{betreff}“ ging nicht hinaus. Nächster Versuch in {dauer(self._abstand)}", "WARNING")
            self._naechster, self._abstand = jetzt + self._abstand, min(self._abstand * 2, VERSUCH_MAX)
            return
        self._naechster, self._abstand, self._sammelt_seit, self.zuletzt = 0, VERSUCH, None, jetzt
        for s in neu:
            self.gemeldet[s] = {"titel": lage[s]["titel"], "zeit": jetzt, "stand": "offen"}
        for s in behoben:
            self.gemeldet[s]["stand"] = "zu"
        self._sichere()

    def _faellig(self, s, p, jetzt):
        alt = self.gemeldet.get(s)
        if alt and (alt["stand"] != "zu" or jetzt - alt["zeit"] < p.get("pause", PAUSE)):
            return False
        return jetzt - self.gesehen[s]["seit"] >= p["warte"]

    def _aussicht(self, s, p, jetzt):
        """Wann eine Nachricht dazu kommt, für das Protokoll"""
        rest = self.gemeldet[s]["zeit"] + p.get("pause", PAUSE) - jetzt if s in self.gemeldet else 0
        if rest > max(p["warte"], SAMMELN):
            return f". Schon einmal gemeldet, wieder frühestens in {dauer(rest)}"
        return f". Nachricht folgt, wenn es {dauer(max(p['warte'], SAMMELN))} anhält"

    def _verfolge(self, lage, jetzt):
        """Merkt sich, seit wann etwas gestört ist. Kurze Lichtblicke und Unklares nach einem Neustart zählen nicht."""
        geaendert = False
        for s, p in lage.items():
            if p["zustand"] == "schlecht":
                if s not in self.gesehen and self.gemeldet.get(s, {}).get("stand", "zu") == "zu":
                    self._melde(f"Neues Problem: {p['titel']}" + self._aussicht(s, p, jetzt))
                self.gesehen.setdefault(s, {"seit": jetzt})["zuletzt"] = jetzt
                if self.gemeldet.get(s, {}).get("stand") == "behoben":     # die Entwarnung war noch nicht verschickt
                    self.gemeldet[s]["stand"], geaendert = "offen", True
        offen = [s for s, g in self.gemeldet.items() if g["stand"] == "offen"]
        for s in {*self.gesehen, *offen}:
            zustand = lage.get(s, {}).get("zustand")       # None: gelöscht, oder es gibt keinen eindeutigen guten Zustand
            g = self.gesehen.setdefault(s, {"seit": jetzt, "zuletzt": jetzt})
            if zustand == "unklar":
                g["zuletzt"] = jetzt
            if zustand in ("schlecht", "unklar") or jetzt - g["zuletzt"] < ABGEKLUNGEN:
                continue
            del self.gesehen[s]
            if s not in offen:
                self._melde(f"Ohne neue Nachricht erledigt: {lage.get(s, self.gemeldet.get(s, {})).get('titel', s)}")
            if s in offen:
                sagen = zustand == "gut" and self.einstellungen["benachrichtigung"]["behoben"]
                self.gemeldet[s]["stand"], geaendert = "behoben" if sagen else "zu", True
        for s in [s for s, g in self.gemeldet.items() if g["stand"] == "zu" and jetzt - g["zeit"] > 86400]:
            del self.gemeldet[s]
            geaendert = True
        if geaendert:
            self._sichere()

    async def _sende(self, betreff, text):
        """Über alle Kanäle zugleich. Einer genügt, damit die Nachricht als zugestellt gilt."""
        ergebnisse = await asyncio.gather(*(self.stelle_zu(k, self.einstellungen[k], betreff, text) for k in self.aktive()))
        return any(r["ging"] for r in ergebnisse)

    async def stelle_zu(self, k, einstellung, betreff, text):
        """Schickt über einen Kanal, merkt sich den Ablauf und schreibt ihn ins Protokoll."""
        r, ablauf = await stelle_zu(self.kanaele[k], einstellung, betreff, text)
        self.fehler[k] = r["grund"]
        self.zustellungen[k] = [r, *self.zustellungen.get(k, [])][:JE_KANAL]
        self._schreibe(self.datei_zustellungen, self.zustellungen)
        kopf = f"„{betreff}“ per {self.kanaele[k].name} an {', '.join(r['an'])} " + (
            "übergeben" if r["ging"] and not r["grund"] else "nur teilweise übergeben" if r["ging"] else "fehlgeschlagen")
        self._melde(kopf + ablauf, "WARNING" if r["grund"] else "INFO")
        return r

    def vergiss_fehler(self, kanal):
        """Nach neuen Einstellungen gleich wieder versuchen"""
        self.fehler.pop(kanal, None)
        self._naechster, self._abstand = 0, VERSUCH

    def _sichere(self):
        self._schreibe(self.datei, self.gemeldet)

    def _schreibe(self, datei, daten):
        try:
            schreibe_json(datei, daten)
        except OSError as fehler:
            self._melde(f"{datei.name} lässt sich nicht speichern: {fehler}", "WARNING")
