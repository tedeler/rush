"""Der Kern: Jede Änderung wird geprüft, ein Commit und erst dann live geschaltet."""
import asyncio
import hashlib
import os
import shutil
import time
from collections.abc import Collection, Iterable
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Any

from haus.tabellen import TabellenFehler
from haus.tabellen import datenpunkte as lies_datenpunkte
from zentrale import ablage, lage
from zentrale.ablage import DATEN, IMAGE, LAUF, QUELLE, REPO, SERVER, VERSIONEN, WURZEL, aktiv, setze_aktiv
from zentrale.alarme import Alarme
from zentrale.benachrichtigung import Benachrichtiger
from zentrale.codehilfe import Codehilfe
from zentrale.hosts import Hosts
from zentrale.ki import Ki
from zentrale.laeufe import Laeufe
from zentrale.laufzeit import Laufzeit
from zentrale.meldung import Meldung
from zentrale.motor import Motor, Protokoll
from zentrale.mqtt import Beobachter
from zentrale.pruefung import pruefe
from zentrale.repo import EIGENES, HINWEIS, PROGRAMM, GitFehler, Repo
from zentrale.ruhe import Ruhe
from zentrale.stoerungen import Stoerungen
from zentrale.tabellen import DATENPUNKTE, DIENSTE
from zentrale.ueberwachung import Ueberwachung
from zentrale.verbindung import Verbindungstests
from zentrale.waechter import Waechter

ERSTER_COMMIT = "2026-12-26T12:00:00+0000"
NEUSTART = 42


def ist_system(pfade: Collection[str]) -> bool:
    return any(p.startswith("zentrale/") or p == "requirements.txt" for p in pfade)


def nur_skripte(pfade: Collection[str]) -> bool:
    return all(p.startswith("skripte/") for p in pfade)


def _pruefe_namen(vorhanden: dict[str, str], aenderungen: dict[str, str | None]) -> None:
    """Ein Skript heißt überall nach seiner Datei, deshalb darf es sie in keinem zweiten Ordner geben."""
    def skripte(pfade: Iterable[str]) -> list[str]:
        return [p for p in pfade if p.startswith("skripte/regeln/") and p.endswith(".py")]
    neu = skripte(p for p, inhalt in aenderungen.items() if inhalt is not None)
    for pfad in neu:
        for anderer in {*skripte(vorhanden), *neu} - {pfad}:
            if Path(anderer).name == Path(pfad).name and aenderungen.get(anderer, "") is not None:
                raise Meldung(f"{Path(pfad).name} gibt es schon als {anderer.removeprefix('skripte/regeln/')}.", 400)


class Zentrale:
    def __init__(self) -> None:
        self.einstellungen = ablage.Einstellungen()
        self.protokoll = Protokoll()
        self.repo = Repo(REPO)
        self.tests = Verbindungstests(DATEN / "verbindungstests.json", self.protokoll)
        self.laeufe = Laeufe(DATEN / "laeufe.db", self.melde)
        self.alarme = Alarme(DATEN / "alarme.json", self.melde)
        self.laufzeit = Laufzeit(DATEN / "laufzeit.db", self.melde)
        self.motor = Motor(self.protokoll, self.einstellungen, self.laeufe, self.alarme, self.laufzeit)
        self.beobachter = Beobachter(self.protokoll, self.einstellungen)
        self.codehilfe = Codehilfe(self.melde)
        self.ki = Ki(self.einstellungen)
        self.ruhe = Ruhe(DATEN / "stumm.json", self.melde)
        self.stoerungen = Stoerungen(self.protokoll, self.alarme, self.ruhe)
        self.waechter = Waechter(self.protokoll, self.einstellungen, self.beobachter,
                                 lambda: self.repo.datei("main", DIENSTE), self.stoerungen)
        self.hosts = Hosts(DATEN / "hosts.json", self.stoerungen, self.melde)
        self.ueberwachung = Ueberwachung(self.protokoll, self.einstellungen, self.beobachter, self.stoerungen, LAUF / "tabellen",
                                         hosts=self.hosts)
        self.benachrichtiger = Benachrichtiger(DATEN / "benachrichtigt.json", self.einstellungen, self._stand,
                                              lambda text, stufe="INFO": self.protokoll.dazu(stufe, "benachrichtigung", text))
        self.protokoll.hoerer = self.benachrichtiger.hoere
        self.server: dict[str, dict[str, Any]] = {}
        self.quelle: dict[str, Any] = {}
        self.vorgang: dict[str, Any] | None = None
        self.programm: str | None = None          # der veröffentlichte Commit von RUSH, der läuft
        self.nummer: str | None = None            # und seine Nummer
        self.neustart = asyncio.Event()
        self._schloss = asyncio.Lock()
        self._anstoss = asyncio.Event()
        self._schleife: asyncio.Task[None] | None = None
        self.letzter_abgleich: float | None = None

    def melde(self, text: str, stufe: str = "INFO") -> None:
        self.protokoll.dazu(stufe, "zentrale", text)

    async def _stand(self) -> tuple[dict[str, Any], dict[str, Any]]:
        s = await lage.stand(self)
        return s, lage.lage(s)

    # ---- Start und Ende ----

    async def starte(self) -> None:
        VERSIONEN.mkdir(parents=True, exist_ok=True)
        for rest in [*DATEN.glob("arbeit-*"), *VERSIONEN.glob("neu-*")]:
            shutil.rmtree(rest, ignore_errors=True)
        if not aktiv().get("aktiv"):
            if REPO.exists():        # erster Start wurde unterbrochen
                shutil.rmtree(REPO)
            sha = await self.repo.anlegen(IMAGE, ERSTER_COMMIT)
            setze_aktiv(aktiv=sha, vorher=None, probe=False, image=fingerabdruck(IMAGE))
        stand = aktiv()
        sha = stand["aktiv"]
        if (abgelehnt := await self.repo.kopf()) != sha:
            # start.py hat die neue Version zurückgenommen
            grund = stand.get("gesperrt", {}).get(abgelehnt, "Die Version ließ sich nicht starten")
            if stand.get("herkunft"):
                self.sperre(stand["herkunft"], grund)
            self.melde(f"Neue Version zurückgenommen: {grund}", "ERROR")
            await self.repo.setze_main(sha)
        await self._bestimme_programm()
        ordner = await self.repo.auspacken(sha, VERSIONEN / sha)
        self.melde(f"RUSH {self.nummer or ''} startet".replace("  ", " "))
        await self.motor.starte(ordner)
        self._lade_datenpunkte(ordner)
        await self.ueberwachung.starte()      # vor dem Beobachter, sonst fehlen ihr die ersten Nachrichten
        await self.beobachter.starte()
        await self.waechter.starte()
        self.laufzeit.starte(self.motor.pid, lambda: self.beobachter.nummer)
        await self.benachrichtiger.starte()
        self._schleife = asyncio.create_task(self._pflege())

    def _lade_datenpunkte(self, ordner: Path) -> None:
        try:
            self.beobachter.setze_punkte(lies_datenpunkte(ordner / DATENPUNKTE))
        except (TabellenFehler, ValueError) as fehler:       # RUSH muss auch damit starten
            self.melde(f"datenpunkte.yml: {fehler}", "ERROR")

    async def starte_skripte(self) -> None:
        """HABApp neu starten, immer mit der Version, die live ist. motor.ordner kann eine ältere sein, weil neue
        Skripte ohne Neustart dazukommen."""
        await self.motor.starte(await self.repo.auspacken(aktiv()["aktiv"], VERSIONEN / aktiv()["aktiv"]))

    async def beende(self) -> None:
        if self._schleife:
            self._schleife.cancel()
            await asyncio.gather(self._schleife, return_exceptions=True)
        await self.benachrichtiger.beende()
        await self.ueberwachung.beende()
        await self.waechter.beende()
        await self.beobachter.beende()
        await self.codehilfe.beende()
        await self.motor.beende()
        self.laeufe.ende()
        await self.laufzeit.beende()

    async def _pflege(self) -> None:
        while aktiv().get("probe"):
            await asyncio.sleep(1)
        for schritt in (self.trenne, self.uebernimm_image, self.raeume_auf):
            try:
                await schritt()
            except Meldung as fehler:     # gerade kam eine neue Version, nach ihrem Start folgt der Schritt
                self.melde(str(fehler), "WARNING")
            except Exception as fehler:   # die Schleife muss weiterlaufen
                self.melde(f"{schritt.__name__}: {fehler}", "ERROR")
        while not self.neustart.is_set():
            try:
                self.laeufe.raeume_auf()
                await self.gleiche_ab()
            except Meldung as fehler:
                self.melde(str(fehler), "WARNING")
            except Exception as fehler:
                self.melde(f"Abgleich: {type(fehler).__name__}: {fehler}", "ERROR")
            try:
                await asyncio.wait_for(self._anstoss.wait(), max(1, self.einstellungen["update"]["minuten"]) * 60)
            except TimeoutError:
                pass
            self._anstoss.clear()

    def stosse_abgleich_an(self) -> None:
        self._anstoss.set()

    # ---- Prüfen und live schalten ----

    def _schritt(self, text: str | None) -> None:
        self.vorgang = {"text": text, "seit": time.time()} if text else None

    def _exklusiv(self) -> AbstractAsyncContextManager[None]:
        zentrale = self

        class Exklusiv:
            async def __aenter__(self) -> None:
                await zentrale._schloss.acquire()
                if zentrale.neustart.is_set() or aktiv().get("probe"):
                    zentrale._schloss.release()
                    raise Meldung("Gerade startet eine neue Version. Bitte gleich noch einmal versuchen.")

            async def __aexit__(self, *_: object) -> None:
                zentrale._schritt(None)
                zentrale._schloss.release()
        return Exklusiv()

    def sperre(self, sha: str, grund: str) -> None:
        gesperrt = {**aktiv().get("gesperrt", {}), sha: grund}
        setze_aktiv(gesperrt=dict(list(gesperrt.items())[-50:]))

    async def _pruefe(self, sha: str, alles: bool) -> dict[str, Any]:
        self._schritt("Tests laufen")
        ordner = await self.repo.auspacken(sha, VERSIONEN / sha)
        return await pruefe(ordner, alles)

    async def _aktiviere(self, sha: str, herkunft: str | None = None, eigenes: str | None = None) -> None:
        """eigenes: der dazugehörige Commit im Verlauf des Eigenen, wenn er von einem Server kommt"""
        alt = aktiv()["aktiv"]
        pfade = await self.repo.geaendert(alt, sha)
        ordner = await self.repo.auspacken(sha, VERSIONEN / sha)
        self._schritt("Wird live geschaltet")
        system = ist_system(pfade)
        # Reihenfolge: Nach einem Stromausfall gilt aktiv.json, main wird beim Start nachgezogen
        setze_aktiv(aktiv=sha, vorher=alt, probe=system, herkunft=herkunft)
        if system:
            await self.repo.setze_main(sha)
            self.melde("Die neue Version wird gestartet")
            asyncio.get_running_loop().call_later(0.7, self.neustart.set)
            return
        if any(p.startswith("habapp/") for p in pfade):
            await self.motor.starte(ordner)
            try:
                await asyncio.wait_for(self.motor.bereit.wait(), 40)
            except TimeoutError:
                grund = "HABApp startet mit dieser Version nicht"
                setze_aktiv(aktiv=alt, vorher=None, probe=False)
                self.sperre(sha, grund)
                await self.motor.starte(VERSIONEN / alt)
                raise Meldung(grund) from None
        else:
            self.motor.richte_ein(ordner)
        self._lade_datenpunkte(ordner)
        await self.repo.setze_main(sha)
        if eigenes:
            await self.repo.git("update-ref", EIGENES, eigenes)
        await self._halte_eigenes_fest()
        if nur_skripte(pfade):
            self.melde(f"Live: {await self.repo.git('log', '-1', '--format=%s', sha)}")
        else:
            await self._bestimme_programm()
            self.melde(f"Version {self.nummer} ist live")

    async def _bestimme_programm(self) -> None:
        self.programm = await self.repo.programm("main")
        self.nummer = await self.repo.nummer(self.programm) if self.programm else None

    async def _halte_eigenes_fest(self) -> bool:
        return await self.repo.halte_eigenes_fest(ERSTER_COMMIT)

    async def trenne(self) -> None:
        """Erst wenn diese Version nachweislich läuft, bekommt das Eigene seinen Verlauf ohne das Programm. Holt auch nach, was
        zwischen zwei Schritten verloren ging, etwa bei einem Stromausfall."""
        async with self._exklusiv():
            if await self._halte_eigenes_fest():
                self.melde("Skripte und Tabellen haben jetzt ihren eigenen Verlauf")

    async def aendere(self, aenderungen: dict[str, str | None], nachricht: str, stand: dict[str, str | None] | None = None,
                      nur_pruefen: bool = False, umzug: dict[str, str] | None = None) -> dict[str, Any]:
        """Prüft Änderungen {Pfad: Inhalt|None} und schaltet sie live. stand: {Pfad: Blob}, auf dem sie beruhen.
        umzug: {alter Pfad: neuer Pfad}"""
        async with self._exklusiv():
            main = await self.repo.kopf()
            if stand:
                jetzt = await self.repo.dateien(main, "skripte")
                for pfad, blob in stand.items():
                    if jetzt.get(pfad) != blob:
                        raise Meldung(f"{Path(pfad).name} wurde inzwischen an anderer Stelle geändert.", konflikt=pfad)
                _pruefe_namen(jetzt, aenderungen)
            sha = await self.repo.aendere(main, aenderungen, nachricht, umzug)
            if sha is None:
                if not nur_pruefen:
                    return {"ok": True, "unveraendert": True}
                sha = main
            ergebnis = await self._pruefe(sha, alles=False)
            if nur_pruefen or not ergebnis["ok"]:
                return {"ok": ergebnis["ok"], "pruefung": ergebnis}
            await self._aktiviere(sha)
            self.stosse_abgleich_an()
            return {"ok": True, "pruefung": ergebnis}

    async def stelle_her(self, alt: str) -> dict[str, Any]:
        """Wechselt zu einer anderen Version von RUSH. Eigenes bleibt, wie es ist."""
        async with self._exklusiv():
            if not await self.repo.gibt_es(PROGRAMM) or not await self.repo.ist_vorfahre(alt, PROGRAMM):
                raise Meldung("Diese Version gibt es nicht.", 404)
            if await self.repo.datei(alt, HINWEIS) is None:
                raise Meldung("Diese Version kennt die Trennung von RUSH und eigenen Skripten noch nicht.", 400)
            sha = await self.repo.ersetze_system(await self.repo.kopf(), alt, f"RUSH auf Version {await self.repo.nummer(alt)} gestellt")
            if sha is None:
                return {"ok": True, "unveraendert": True}
            ergebnis = await self._pruefe(sha, alles=True)
            if not ergebnis["ok"]:
                return {"ok": False, "pruefung": ergebnis}
            await self._aktiviere(sha)
            return {"ok": True, "pruefung": ergebnis}

    # ---- Abgleich mit RUSH, GitHub und Gitea ----

    async def gleiche_ab(self, name: str | None = None, jetzt: bool = False, bevorzugt: str | None = None) -> None:
        """Holt neue Commits, prüft sie, schaltet sie live und schiebt den eigenen Stand zurück.

        jetzt: auch bei ausgeschaltetem Autoupdate übernehmen und Abgelehntes neu prüfen."""
        async with self._exklusiv():
            if QUELLE:
                self._schritt("Suche neue Version von RUSH")
                try:
                    zustand = await self._hole_rush(jetzt and name is None)
                except (GitFehler, Meldung) as fehler:
                    text = git_klartext(str(fehler))
                    if "Zugangsschlüssel" in text:      # RUSH meldet sich dort nie an
                        text = "Das Repository von RUSH ist nicht öffentlich lesbar"
                    zustand = {"zustand": "fehler", "text": text}
                if zustand["zustand"] != "ok" and zustand["text"] != self.quelle.get("text"):
                    self.melde(f"RUSH: {zustand['text']}", "WARNING")
                self.quelle = zustand
            for kennung in SERVER:
                if not self.einstellungen["git"][kennung]["url"]:
                    self.server.pop(kennung, None)
                    continue
                if self.neustart.is_set():
                    return
                gemeint = name in (None, kennung)
                self._schritt(f"Abgleich mit {SERVER[kennung]}")
                try:
                    zustand = await self._hole_von(kennung, jetzt and gemeint, bevorzugt if gemeint else None)
                except (GitFehler, Meldung) as fehler:
                    zustand = {"zustand": "fehler", "text": git_klartext(str(fehler))}
                if zustand != {k: v for k, v in self.server.get(kennung, {}).items() if k != "zeit"} and \
                        zustand["zustand"] != "ok":
                    self.melde(f"{SERVER[kennung]}: {zustand['text']}", "WARNING")
                self.server[kennung] = {**zustand, "zeit": time.time()}
            if self.neustart.is_set():
                return     # erst zeigen, dass die neue Version läuft, dann weitergeben
            await self._halte_eigenes_fest()
            eigen = await self.repo.kopf(EIGENES)
            for kennung in SERVER:
                if self.server.get(kennung, {}).get("zustand") != "ok":
                    continue
                g = self.einstellungen["git"][kennung]
                try:
                    if await self._server_stand(kennung) != eigen:
                        self._schritt(f"Übertrage zu {SERVER[kennung]}")
                        await self.repo.schiebe(kennung, g["url"], g["token"], eigen)
                        self.melde(f"Eigenes zu {SERVER[kennung]} übertragen")
                except GitFehler as fehler:
                    self.server[kennung] = {"zustand": "fehler", "text": git_klartext(str(fehler), True),
                                            "zeit": time.time()}
                    self.melde(f"{SERVER[kennung]}: {self.server[kennung]['text']}", "WARNING")
            self.letzter_abgleich = time.time()

    async def _hole_rush(self, jetzt: bool) -> dict[str, Any]:
        """Übernimmt neue Versionen von RUSH selbst. Eigene Skripte bleiben, dorthin übertragen wird nichts."""
        ok = {"zustand": "ok", "text": "RUSH ist aktuell"}
        neu = await self.repo.hole("rush", QUELLE, "")
        stand = aktiv()
        if self.programm is None:
            await self._bestimme_programm()
        if neu is None:
            return ok
        if stand.get("quelle") == neu:
            if self.programm not in (None, neu):
                ok["text"] = f"Du nutzt eine ältere Version, die neueste ist {await self.repo.nummer(neu)}"
            return ok
        if (grund := stand.get("gesperrt", {}).get(neu)) and not jetzt:
            return {"zustand": "abgelehnt", "text": f"Neue Version nicht übernommen: {grund}"}
        if not (self.einstellungen["update"]["an"] or jetzt):
            return {"zustand": "verfuegbar", "text": "Neue Version verfügbar"}
        if "zentrale/ablauf.py" not in await self.repo.dateien(neu, "zentrale"):
            return {"zustand": "fehler", "text": "Die Quelle enthält kein RUSH"}
        betreff = await self.repo.git("log", "-1", "--format=%s", neu)
        sha = await self.repo.ersetze_system(await self.repo.kopf(), neu, f"RUSH aktualisiert: {betreff}")
        if sha is None:       # auch der Abschluss nach einem Neustart mit der neuen Version
            setze_aktiv(quelle=neu)
            return ok
        self.melde("Neue Version von RUSH gefunden, prüfe")
        ergebnis = await self._pruefe(sha, alles=True)
        if not ergebnis["ok"]:
            grund = "Tests laufen nicht durch"
            self.sperre(neu, grund)
            return {"zustand": "abgelehnt", "text": f"Neue Version nicht übernommen: {grund}"}
        try:
            await self._aktiviere(sha, herkunft=neu)
        except Meldung as fehler:
            self.sperre(neu, str(fehler))
            raise
        return ok

    async def _server_stand(self, kennung: str) -> str | None:
        try:
            return await self.repo.kopf(f"refs/server/{kennung}")
        except GitFehler:
            return None

    async def _hole_von(self, kennung: str, jetzt: bool, bevorzugt: str | None) -> dict[str, Any]:
        g, ok = self.einstellungen["git"][kennung], {"zustand": "ok", "text": "Auf gleichem Stand"}
        fremd = await self.repo.hole(kennung, g["url"], g["token"])
        main = await self.repo.kopf()
        await self._halte_eigenes_fest()
        eigen = await self.repo.kopf(EIGENES)
        if fremd is None:
            if await self._server_stand(kennung):     # Repository wurde dort geleert
                await self.repo.git("update-ref", "-d", f"refs/server/{kennung}")
            return ok
        if await self.repo.ist_vorfahre(fremd, eigen):
            return ok
        if (grund := aktiv().get("gesperrt", {}).get(fremd)) and not (jetzt or bevorzugt):
            return {"zustand": "abgelehnt", "text": f"Neue Version nicht übernommen: {grund}",
                    "pruefung": self.server.get(kennung, {}).get("pruefung")}
        neu = int(await self.repo.git("rev-list", "--count", f"{eigen}..{fremd}"))
        if not (self.einstellungen["update"]["an"] or jetzt or bevorzugt):
            return {"zustand": "verfuegbar", "text": f"{neu} neue {'Änderung' if neu == 1 else 'Änderungen'}"}

        if await self.repo.ist_vorfahre(eigen, fremd):
            kandidat = fremd
        elif not await self._verwandt(eigen, fremd):
            if int(await self.repo.git("rev-list", "--count", eigen)) == 1 or bevorzugt == "fremd":
                # Frische Installation: den gesicherten Stand vom Server übernehmen
                await self.repo.git("update-ref", f"refs/sicherung/{int(time.time())}", eigen)
                kandidat = fremd
            elif bevorzugt == "eigen":
                kandidat = await self.repo.git("commit-tree", f"{eigen}^{{tree}}", "-p", eigen, "-p", fremd, "-m",
                                               f"Eigenen Stand mit {SERVER[kennung]} verbunden")
            else:
                return {"zustand": "konflikt", "dateien": [],
                        "text": "Dort liegt ein anderer Stand ohne gemeinsamen Verlauf"}
        else:
            zusammen, dateien = await self.repo.verbinde(eigen, fremd, bevorzugt)
            if zusammen is None:
                return {"zustand": "konflikt", "dateien": dateien,
                        "text": "Hier und dort wurden dieselben Stellen geändert"}
            kandidat = zusammen
        if not await self.repo.dateien(kandidat, "skripte"):
            return {"zustand": "fehler", "text": "Das Repository enthält keinen Ordner skripte"}
        sha = await self.repo.ersetze_eigenes(main, kandidat, await self.repo.git("log", "-1", "--format=%s", fremd))
        if sha is None:
            await self.repo.git("update-ref", EIGENES, kandidat)
            await self._halte_eigenes_fest()
            return ok
        self.melde(f"{neu} neue {'Änderung' if neu == 1 else 'Änderungen'} von {SERVER[kennung]}, prüfe")
        ergebnis = await self._pruefe(sha, alles=False)
        if not ergebnis["ok"]:
            rot = sum(not t["ok"] for t in ergebnis["tests"])
            grund = f"{rot} {'Test ist' if rot == 1 else 'Tests sind'} rot" if rot else "Tests laufen nicht durch"
            self.sperre(fremd, grund)
            return {"zustand": "abgelehnt", "text": f"Änderungen nicht übernommen: {grund}", "pruefung": ergebnis}
        try:
            await self._aktiviere(sha, herkunft=fremd, eigenes=kandidat)
        except Meldung as fehler:
            self.sperre(fremd, str(fehler))
            raise
        return ok

    async def _verwandt(self, a: str, b: str) -> bool:
        try:
            await self.repo.git("merge-base", a, b)
            return True
        except GitFehler:
            return False

    # ---- Pflege ----

    async def uebernimm_image(self) -> None:
        """Wurde das Image mit neuem Code gebaut, kommt dieser als eigene Version dazu. Skripte bleiben."""
        abdruck = fingerabdruck(IMAGE)
        if aktiv().get("image") == abdruck:
            return
        async with self._exklusiv():
            main = await self.repo.kopf()
            sha = await self.repo.ersetze_system(main, IMAGE, "RUSH aus dem Image aktualisiert")
            setze_aktiv(image=abdruck, quelle=None)
            if sha is None:
                return
            ergebnis = await self._pruefe(sha, alles=True)
            if not ergebnis["ok"]:
                self.melde("Der Code aus dem Image besteht die Tests nicht und bleibt außen vor:\n" +
                           ergebnis["ausgabe"], "ERROR")
                return
            await self._aktiviere(sha)

    async def raeume_auf(self) -> None:
        stand = aktiv()
        behalten = {stand["aktiv"], stand.get("vorher"), WURZEL.name, *([self.motor.ordner.name] if self.motor.ordner else [])}
        alte = sorted((o for o in VERSIONEN.iterdir() if o.name not in behalten), key=lambda o: o.stat().st_mtime)
        for ordner in alte[:-5]:
            shutil.rmtree(ordner, ignore_errors=True)
        await self.repo.git("gc", "-q", "--auto")

    def image_veraltet(self) -> list[str]:
        """Diese Dateien liegen fest im Image. Unterscheiden sie sich, muss es neu gebaut werden."""
        ordner = VERSIONEN / aktiv()["aktiv"]
        return [n for n in ("start.py", "Dockerfile")
                if (IMAGE / n).exists() and (ordner / n).exists()
                and (IMAGE / n).read_bytes() != (ordner / n).read_bytes()]


def fingerabdruck(ordner: Path) -> str:
    summe = hashlib.sha256()
    for wurzel, unter, dateien in os.walk(ordner):
        oben = Path(wurzel) == Path(ordner)
        unter[:] = sorted(u for u in unter if u not in ("__pycache__", ".pytest_cache") and
                          not (oben and u in (".git", "data", "skripte", ".venv")))
        for datei in sorted(dateien):
            if oben and datei == ".env":
                continue
            pfad = Path(wurzel) / datei
            summe.update(str(pfad.relative_to(ordner)).encode() + b"\0" + pfad.read_bytes())
    return summe.hexdigest()


def git_klartext(text: str, schreiben: bool = False) -> str:
    klein = text.lower()
    if "authentication failed" in klein or "invalid username or" in klein or "could not read" in klein:
        return "Der Zugangsschlüssel wird nicht akzeptiert"
    if "403" in klein or "permission" in klein or "denied" in klein:
        return "Der Zugangsschlüssel darf dort nicht schreiben" if schreiben else "Zugriff verweigert"
    if "not found" in klein or "404" in klein:
        return "Dieses Repository gibt es nicht, oder der Zugangsschlüssel darf es nicht sehen"
    if "could not resolve" in klein:
        return "Diese Adresse gibt es nicht"
    if "fetch first" in klein or "non-fast-forward" in klein:
        return "Dort kam gerade etwas Neues an. Der nächste Abgleich holt es"
    if "failed to connect" in klein or "timed out" in klein or "nicht geantwortet" in klein:
        return "Der Server ist nicht erreichbar"
    return text.splitlines()[-1] if text else "Unbekannter Fehler"


