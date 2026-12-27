"""Schickt jeden Fehler aus dem Protokoll sofort und einmal am Tag einen Bericht mit Zustand und Warnungen.

Was im Bericht als Zustand steht, kommt aus lage.py. Über welche Wege es hinausgeht, steht in kanaele.py.
"""
import asyncio
import datetime
import os
import re
import time
import zoneinfo
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any

from zentrale.ablage import Einstellbar, Melder, Uhr, lies_json, schreibe_json
from zentrale.kanaele import KANAELE, Kanal, stelle_zu
from zentrale.tagesmail import Punkt, Zeile, gestalte

TAKT = 5
SAMMELN, SAMMELN_VIEL = 10, 600          # ein Fehler zieht oft weitere nach sich, die kommen in eine Nachricht
VIELE = 6                                # so viele Nachrichten in einer Stunde, dann wird länger gesammelt
PAUSE = 6 * 3600                         # derselbe Fehler frühestens danach wieder sofort, sonst nur im Bericht
PAUSE_AUSFALL = 1800                     # was zwischendurch wieder in Ordnung war, frühestens danach noch einmal
VERSUCH, VERSUCH_MAX = 60, 1800          # Abstand der Versuche, wenn kein Kanal geht
JE_KANAL = 10                            # so viele Zustellungen bleiben zum Nachsehen
HOECHSTENS = 200                         # verschiedene Meldungen zwischen zwei Berichten
JE_NACHRICHT, IM_BERICHT = 20, 50
EIGENE = ("benachrichtigung", "verbindung")        # der Versand meldet sich nie selbst, Tests sieht man in der Oberfläche


def dauer(sekunden: float) -> str:
    for teiler, eins, viele in ((86400, "Tag", "Tagen"), (3600, "Stunde", "Stunden"), (60, "Minute", "Minuten")):
        if sekunden >= teiler:
            n = int(sekunden // teiler)
            return f"{n} {eins if n == 1 else viele}"
    return "weniger als einer Minute"


def zeitzone() -> zoneinfo.ZoneInfo | None:
    try:
        return zoneinfo.ZoneInfo(os.environ.get("TZ") or "Europe/Berlin")
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return None                      # dann gilt die des Containers


def ortszeit(zeit: float) -> datetime.datetime:
    return datetime.datetime.fromtimestamp(zeit, zeitzone())


def mit_praefix(praefix: str, betreff: str) -> str:
    return f"{praefix} {' '.join(betreff.split())[:150]}".strip()


def bloecke(eintraege: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ein Traceback kommt Zeile für Zeile ins Protokoll. Hier wird daraus wieder ein Fehler."""
    fertig: list[dict[str, Any]] = []
    for e in eintraege:
        letzter = fertig[-1] if fertig else None
        # Zeilen eines Eintrags haben dieselbe Zeit. HABApp macht aus einem Fehler aber auch mehrere Einträge.
        abstand = 0.5 if e["quelle"].startswith("HABApp") and e["stufe"] != "WARNING" else 0
        if letzter and not e.get("problem") and (letzter["quelle"], letzter["stufe"]) == (e["quelle"], e["stufe"]) \
                and 0 <= e["zeit"] - letzter["ende"] <= abstand:
            letzter["text"] += "\n" + e["text"]
            letzter["ende"] = e["zeit"]
        else:
            fertig.append({**e, "ende": e["zeit"]})
    return fertig


def kern(block: dict[str, Any]) -> str:
    """Die aussagekräftige Zeile: bei einem Traceback Skript und Fehler, sonst die erste"""
    zeilen: list[str] = [z.strip() for z in block["text"].splitlines() if z.strip()] or ["Ohne Text"]
    if any(z.startswith("Traceback") or re.match(r'File ".*", line \d+', z) for z in zeilen):
        for z in reversed(zeilen):
            if re.match(r"[\w.]*(Error|Exception|Interrupt)\b", z):
                skripte = re.findall(r"/regeln/(\w+\.py)", block["text"])
                return f"{skripte[-1]}: {z}" if skripte else z
    return zeilen[0]


def kuerze(text: str) -> str:
    """HABApp schreibt vor den Traceback noch den Wert jeder Variablen. In der Nachricht stört das."""
    return text[max(text.rfind("Traceback (most recent"), 0):][-3000:]


def kennung(block: dict[str, Any]) -> str:
    """Gleicher Fehler, auch wenn darin andere Zahlen stehen"""
    return f"{block['quelle']}|" + re.sub(r"0x[0-9a-f]+|\d+", "#", kern(block))[:200]


def als_liste(tagebuch: list[dict[str, Any]]) -> str:
    zeilen = []
    for t in sorted(tagebuch, key=lambda t: -t["letzte"])[:IM_BERICHT]:
        wann = f"{ortszeit(t['letzte']):%H:%M}"
        zeilen.append(f"- {t['text']} ({t['quelle']}, " + (wann if t["anzahl"] == 1 else f"{t['anzahl']}-mal, zuletzt {wann}") + ")")
    if len(tagebuch) > IM_BERICHT:
        zeilen.append(f"- und {len(tagebuch) - IM_BERICHT} weitere, siehe Protokoll")
    return "\n".join(zeilen)


def als_zeilen(tagebuch: list[dict[str, Any]]) -> list[Zeile]:
    """Dasselbe wie als_liste für die gestaltete Mail"""
    return [Zeile(t["text"], t["quelle"], ("" if t["anzahl"] == 1 else f"{t['anzahl']}-mal, zuletzt ") + f"{ortszeit(t['letzte']):%H:%M}")
            for t in sorted(tagebuch, key=lambda t: -t["letzte"])]


def verfasse_fehler(neu: list[dict[str, Any]], behoben: list[dict[str, Any]], adresse: str) -> tuple[str, str]:
    """(Betreff, Text) der Sofortmeldung"""
    if len(neu) == 1:
        betreff = neu[0]["titel"]
    elif neu:
        betreff = f"{len(neu)} Fehler"
    else:
        betreff = "Wieder in Ordnung: " + ", ".join(b["titel"] for b in behoben)
    teile = []
    for b in neu[:JE_NACHRICHT]:
        zeilen = [f"{ortszeit(b['zeit']):%H:%M:%S} {b['quelle']}", "" if b["text"].startswith(b["titel"]) else b["titel"], b["text"],
                  f"Schon {b['vorher']}-mal seit der letzten Nachricht dazu" if b["vorher"] else ""]
        teile.append("\n".join(filter(None, zeilen)))
    if len(neu) > JE_NACHRICHT:
        teile.append(f"Und {len(neu) - JE_NACHRICHT} weitere, siehe Protokoll")
    if neu and behoben:
        teile.append("Wieder in Ordnung:")
    teile += [f"{ortszeit(b['zeit']):%H:%M:%S} {b['text']}" for b in behoben]
    if adresse:
        teile.append(f"{adresse}/#protokoll/system")
    return betreff, "\n\n".join(teile) + "\n"


def wachname(w: dict[str, Any]) -> str:
    return f"Zertifikat von {w['name']}" if w["art"] == "zertifikat" else str(w["name"])


def verfasse_bericht(s: dict[str, Any], punkte: dict[str, Any], tagebuch: list[dict[str, Any]],
                     seit: float, jetzt: float, adresse: str) -> tuple[str, str, str]:
    """(Betreff, Text, HTML). s: stand() und punkte: lage() aus lage.py"""
    schlecht = [p for p in punkte.values() if p["zustand"] == "schlecht"]
    fehler = [t for t in tagebuch if t["stufe"] != "WARNING"]
    warnungen = [t for t in tagebuch if t["stufe"] == "WARNING"]

    def zahl(n: int, eins: str, viele: str) -> str:
        return f"{n} {eins if n == 1 else viele}"
    kurz = [zahl(len(x), *w) for x, w in ((schlecht, ("Problem", "Probleme")), (fehler, ("Fehler", "Fehler")),
                                          (warnungen, ("Warnung", "Warnungen"))) if x]
    m, wache, skripte = s["mqtt"], s["wache"], s["skripte"]
    alarme = [(w, n) for w in wache if (n := sum(b >= seit for b in w["beginne"]))]
    je = {z: sum(k["zustand"] == z for k in skripte) for z in ("läuft", "fehler", "aus")}
    offen = {p for p, x in punkte.items() if x["zustand"] == "schlecht"}
    gestoert = sum(f"{w['art']}/{w['name']}" in offen or w["art"] == "host" and any(p.startswith(f"host/{w['name']}/") for p in offen)
                   for w in wache)

    def wie(schluessel: str) -> str:
        return str(punkte.get(schluessel, {}).get("zustand", "unklar"))
    zustand = [
        Punkt(f"RUSH {s['version']}", f"HABApp {s['motor']['zustand']} seit {dauer(jetzt - s['motor']['seit'])}", wie("motor")),
        Punkt("Broker", "nicht eingerichtet" if not m["eingerichtet"] else f"verbunden, {zahl(m['topics'], 'Topic', 'Topics')}"
              if m["verbunden"] else "nicht verbunden", wie("broker")),
        Punkt("Eigene Skripte", f"{je['läuft']} aktiv, {je['fehler']} mit Fehler, {je['aus']} aus",
              "schlecht" if je["fehler"] else "gut" if je["läuft"] else "unklar"),
        Punkt("Überwachung", f"{len(wache) - gestoert} von {len(wache)} ohne Störung",
              "schlecht" if gestoert else "gut" if wache else "unklar")]
    ziele = [("InfluxDB", s["influx"])] if s["influx"]["eingerichtet"] else []
    for name, i in ziele + [(f"InfluxDB {i['name']}", i) for i in s["influx"]["weitere"]]:
        zustand.append(Punkt(name, i["fehler"] if i.get("fehler") else
                             f"{zahl(i['geschrieben'], 'Wert', 'Werte')} seit dem Start der Skripte" if i.get("geschrieben") else
                             "noch keine Werte", wie(f"influx/{i.get('name', '')}")))
    zustand += [Punkt(v["name"], v.get("text") or "Abgleich steht aus", wie(f"server/{k}"))
                for k, v in s["server"].items() if v["eingerichtet"]]
    zeitraum = f"Vom {ortszeit(seit):%d.%m. %H:%M} bis {ortszeit(jetzt):%d.%m. %H:%M}"
    teile = [zeitraum]
    if schlecht:
        teile.append("Das braucht Aufmerksamkeit\n" + "\n".join(
            f"- {p['titel']}" + (f": {' '.join(p['text'].split())[:300]}" if p["text"] else "") +
            (f", seit {dauer(jetzt - p['zeit'])}" if p.get("zeit") else "") for p in schlecht))
    teile.append("Zustand\n" + "\n".join(f"- {p.name}: {p.text}" for p in zustand))
    if alarme:
        teile.append("Ausfälle\n" + "\n".join(f"- {wachname(w)}: {n}-mal gestört" for w, n in alarme))
    if fehler:
        teile.append("Fehler\n" + als_liste(fehler))
    teile.append("Warnungen\n" + als_liste(warnungen) if warnungen else "Keine Warnungen")
    if adresse:
        teile.append(adresse)
    html = gestalte(
        ", ".join(kurz) or "Alles in Ordnung", "schlecht" if schlecht or fehler else "achtung" if warnungen else "gut", zeitraum,
        [Zeile(p["titel"], " ".join(p["text"].split())[:300], f"seit {dauer(jetzt - p['zeit'])}" if p.get("zeit") else "",
               f"{adresse}/#{p['seite']}" if adresse else "") for p in schlecht],
        zustand,
        [("Ausfälle", [Zeile(wachname(w), rechts=f"{n}-mal gestört") for w, n in alarme]),
         ("Fehler", als_zeilen(fehler)), ("Warnungen", als_zeilen(warnungen))], adresse)
    return "Tagesbericht: " + (", ".join(kurz) or "alles in Ordnung"), "\n\n".join(teile) + "\n", html


class Benachrichtiger:
    def __init__(self, datei: Path, einstellungen: Einstellbar, lies_stand: Callable[[], Awaitable[tuple[dict[str, Any], dict[str, Any]]]],
                 melde: Melder, uhr: Uhr = time.time, kanaele: Mapping[str, Kanal] = KANAELE) -> None:
        """lies_stand: gibt (stand(), lage()) aus lage.py"""
        self.datei, self.einstellungen, self.lies_stand = datei, einstellungen, lies_stand
        self._melde, self.uhr, self.kanaele = melde, uhr, kanaele
        self.daten: dict[str, Any] = {
                      "bericht": None,           # Zeit des letzten Berichts
                      "tagebuch": {},            # {Kennung: alles seit dem letzten Bericht}
                      "gemeldet": {},            # {Kennung: {"zeit", "seither"}}, wann ein Fehler sofort hinausging
                      "offen": {},               # {Problem: Titel}, gemeldet und noch nicht wieder in Ordnung
                      "spaeter": {},             # {Problem: Meldung}, noch in der Pause und seitdem nicht behoben
                      "wartend": [], "behoben": []}
        try:
            alt = lies_json(datei)
            if "tagebuch" in alt:                # die Datei der ersten Fassung sah anders aus
                self.daten.update(alt)
        except ValueError:
            pass
        self.datei_zustellungen = datei.with_name("zustellungen.json")
        try:
            # {Kanal: [Ergebnis von stelle_zu]}, neueste zuerst
            self.zustellungen: dict[str, list[dict[str, Any]]] = lies_json(self.datei_zustellungen)
        except ValueError:
            self.zustellungen = {}
        self.fehler: dict[str, str | None] = {}  # {Kanal: Grund}
        self.zuletzt: float | None = None        # Zeit der letzten Nachricht
        self._eingang: deque[dict[str, Any]] = deque(maxlen=5000)
        self._verschickt: deque[float] = deque(maxlen=VIELE)
        self._naechster, self._abstand = 0.0, VERSUCH
        self._aufgabe: asyncio.Task[None] | None = None
        self._schloss = asyncio.Lock()

    def hoere(self, eintrag: dict[str, Any]) -> None:
        """Bekommt jede Zeile des Protokolls"""
        if eintrag["quelle"] not in EIGENE and (eintrag["stufe"] in ("WARNING", "ERROR", "CRITICAL") or eintrag.get("problem")):
            self._eingang.append(eintrag)

    async def starte(self) -> None:
        self._aufgabe = asyncio.create_task(self._laufe())

    async def beende(self) -> None:
        if self._aufgabe:
            self._aufgabe.cancel()
            await asyncio.gather(self._aufgabe, return_exceptions=True)
        if self._ordne_ein(self.uhr()):
            self._sichere()

    async def _laufe(self) -> None:
        while True:
            await asyncio.sleep(TAKT)
            try:
                await self.runde()
            except Exception as fehler:          # die Schleife muss weiterlaufen
                self._melde(f"{type(fehler).__name__}: {fehler}", "ERROR")

    def aktive(self) -> list[str]:
        return [k for k in self.kanaele if self.einstellungen[k]["an"]]

    def stand(self) -> dict[str, Any]:
        return {"kanaele": [{"kanal": k, "name": self.kanaele[k].name, "fehler": self.fehler.get(k)} for k in self.aktive()],
                "zuletzt": self.zuletzt}

    async def runde(self) -> None:
        async with self._schloss:
            jetzt = self.uhr()
            if self._ordne_ein(jetzt) | self._hole_nach(jetzt):
                self._sichere()
            await self._sofort(jetzt)
            if self._bericht_faellig(jetzt):
                await self._bericht(jetzt)

    # ---- Fehler ----

    def _ordne_ein(self, jetzt: float) -> bool:
        """Neue Zeilen ins Tagebuch, Fehler außerdem in die nächste Nachricht"""
        # Kommt gerade noch ein Traceback an, bis zur nächsten Runde warten
        if not self._eingang or 0 <= jetzt - self._eingang[-1]["zeit"] < 1:
            return False
        eintraege = [self._eingang.popleft() for _ in range(len(self._eingang))]
        d = self.daten
        for b in bloecke(eintraege):
            problem = b.pop("problem", None)
            if b["stufe"] == "INFO":             # wieder in Ordnung
                self._behoben(problem, b)
                continue
            k = kennung(b)
            if k in d["tagebuch"] or len(d["tagebuch"]) < HOECHSTENS:
                t = d["tagebuch"].setdefault(k, {"stufe": b["stufe"], "quelle": b["quelle"], "anzahl": 0})
                t.update(text=kern(b)[:300], letzte=b["zeit"], anzahl=t["anzahl"] + 1)
            if b["stufe"] == "WARNING" or not self.aktive():
                continue
            if problem:
                d["behoben"] = [x for x in d["behoben"] if x["problem"] != problem]
            alt = d["gemeldet"].get(k)
            meldung = {"quelle": b["quelle"], "zeit": b["zeit"], "text": kuerze(b["text"]), "titel": kern(b), "problem": problem,
                       "vorher": alt["seither"] if alt else 0}
            erneut = problem and problem not in d["offen"] and not any(x["problem"] == problem for x in d["wartend"])
            if alt and jetzt - alt["zeit"] < (PAUSE_AUSFALL if erneut else PAUSE):
                alt["seither"] += 1
                if erneut:
                    d["spaeter"][problem] = {**meldung, "kennung": k, "ab": alt["zeit"] + PAUSE_AUSFALL}
                continue
            self._reihe_ein(k, meldung, jetzt)
        d["gemeldet"] = {k: g for k, g in d["gemeldet"].items() if jetzt - g["zeit"] < 7 * 86400}
        return True

    def _reihe_ein(self, k: str, meldung: dict[str, Any], jetzt: float) -> None:
        self.daten["wartend"] = [*self.daten["wartend"], meldung][-HOECHSTENS:]
        self.daten["gemeldet"][k] = {"zeit": jetzt, "seither": 0}

    def _hole_nach(self, jetzt: float) -> bool:
        """Was nach der Pause immer noch gestört ist, geht jetzt hinaus."""
        faellig = [p for p, m in self.daten["spaeter"].items() if jetzt >= m["ab"]]
        for p in faellig:
            m = self.daten["spaeter"].pop(p)
            self._reihe_ein(m["kennung"], {k: w for k, w in m.items() if k not in ("kennung", "ab")}, jetzt)
        return bool(faellig)

    def _behoben(self, problem: str, b: dict[str, Any]) -> None:
        self.daten["spaeter"].pop(problem, None)
        # Auch was noch gar nicht verschickt ist, dann steht beides in derselben Nachricht
        wartet = next((m["titel"][:150] for m in self.daten["wartend"] if problem and m["problem"] == problem), None)
        titel = self.daten["offen"].pop(problem, None) or wartet
        if titel and self.einstellungen["benachrichtigung"]["behoben"]:
            self.daten["behoben"].append({"problem": problem, "titel": titel, "text": b["text"], "zeit": b["zeit"]})

    async def _sofort(self, jetzt: float) -> None:
        d = self.daten
        if not self.aktive():
            if d["wartend"] or d["behoben"] or d["offen"] or d["spaeter"]:
                d.update(wartend=[], behoben=[], offen={}, spaeter={})
                self._sichere()
            self.fehler = {}
            return
        if not d["wartend"] and not d["behoben"] or jetzt < self._naechster:
            return
        voll = len(self._verschickt) == VIELE and jetzt - self._verschickt[0] < 3600
        if jetzt - min(x["zeit"] for x in d["wartend"] + d["behoben"]) < (SAMMELN_VIEL if voll else SAMMELN):
            return
        neu, behoben = d["wartend"], d["behoben"]
        betreff, text = verfasse_fehler(neu, behoben, self.einstellungen["benachrichtigung"]["adresse"])
        if not await self._sende(betreff, text, jetzt):
            return
        self._verschickt.append(jetzt)
        schon = {b["problem"] for b in behoben}
        for b in neu:
            if b["problem"] and b["problem"] not in schon:
                d["offen"][b["problem"]] = b["titel"][:150]
        d.update(wartend=[], behoben=[])
        self._sichere()

    # ---- Tagesbericht ----

    def _bericht_faellig(self, jetzt: float) -> bool:
        e, letzter = self.einstellungen["benachrichtigung"], self.daten["bericht"]
        stunde, minute = map(int, e["bericht_um"].split(":"))
        faellig = ortszeit(jetzt).replace(hour=stunde, minute=minute, second=0, microsecond=0)
        if letzter is None:                      # der erste kommt zur nächsten eingestellten Uhrzeit
            letzter = self.daten["bericht"] = jetzt
            self._sichere()
        if jetzt < faellig.timestamp() or letzter >= faellig.timestamp():
            return False
        if not e["bericht"] or not self.aktive():       # trotzdem jeden Tag neu anfangen
            self._neuer_tag(jetzt)
            return False
        return jetzt >= self._naechster

    def _neuer_tag(self, jetzt: float) -> None:
        self.daten.update(bericht=jetzt, tagebuch={})
        self._sichere()

    async def _bericht(self, jetzt: float) -> bool:
        s, punkte = await self.lies_stand()
        betreff, text, html = verfasse_bericht(s, punkte, list(self.daten["tagebuch"].values()), self.daten["bericht"], jetzt,
                                               self.einstellungen["benachrichtigung"]["adresse"])
        if ging := await self._sende(betreff, text, jetzt, html):
            self._neuer_tag(jetzt)
        return ging

    async def bericht_jetzt(self) -> bool:
        """Von Hand. Der nächste kommt trotzdem zur eingestellten Zeit und beginnt dort, wo dieser aufhört."""
        async with self._schloss:
            self._ordne_ein(self.uhr())
            if self.daten["bericht"] is None:
                self.daten["bericht"] = self.uhr()
            return await self._bericht(self.uhr())

    # ---- Versand ----

    async def _sende(self, betreff: str, text: str, jetzt: float, html: str | None = None) -> bool:
        """Über alle Kanäle zugleich. Einer genügt, damit die Nachricht als zugestellt gilt."""
        betreff = mit_praefix(self.einstellungen["benachrichtigung"]["praefix"], betreff)
        ergebnisse = await asyncio.gather(*(self.stelle_zu(k, self.einstellungen[k], betreff, text, html) for k in self.aktive()))
        if any(r["ging"] for r in ergebnisse):
            self._naechster, self._abstand, self.zuletzt = 0, VERSUCH, jetzt
            return True
        self._melde(f"„{betreff}“ ging nicht hinaus. Nächster Versuch in {dauer(self._abstand)}", "WARNING")
        self._naechster, self._abstand = jetzt + self._abstand, min(self._abstand * 2, VERSUCH_MAX)
        return False

    async def stelle_zu(self, k: str, einstellung: dict[str, Any], betreff: str, text: str,
                        html: str | None = None) -> dict[str, Any]:
        """Schickt über einen Kanal, merkt sich den Ablauf und schreibt ihn ins Protokoll."""
        r, ablauf = await stelle_zu(self.kanaele[k], einstellung, betreff, text, html)
        self.fehler[k] = r["grund"]
        self.zustellungen[k] = [r, *self.zustellungen.get(k, [])][:JE_KANAL]
        self._schreibe(self.datei_zustellungen, self.zustellungen)
        kopf = f"„{betreff}“ per {self.kanaele[k].name} an {', '.join(r['an'])} " + (
            "übergeben" if r["ging"] and not r["grund"] else "nur teilweise übergeben" if r["ging"] else "fehlgeschlagen")
        self._melde(kopf + ablauf, "WARNING" if r["grund"] else "INFO")
        return r

    def vergiss_fehler(self, kanal: str) -> None:
        """Nach neuen Einstellungen gleich wieder versuchen"""
        self.fehler.pop(kanal, None)
        self._naechster, self._abstand = 0, VERSUCH

    def _sichere(self) -> None:
        self._schreibe(self.datei, self.daten)

    def _schreibe(self, datei: Path, daten: dict[str, Any]) -> None:
        try:
            schreibe_json(datei, daten)
        except OSError as fehler:
            self._melde(f"{datei.name} lässt sich nicht speichern: {fehler}", "WARNING")
