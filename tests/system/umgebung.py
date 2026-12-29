"""Ein ganzes RUSH für Tests: start.py mit eigenem Datenordner und lokalem Git-Server, ohne Broker."""
import http.cookiejar
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from zentrale.repo import kopiere
from zentrale.web import passwort_hash

WURZEL = Path(__file__).parents[2]
SKRIPT = '"""{titel}"""\nfrom haus.regel import Regel\n\n\nclass S(Regel):\n    pass\n\n\nS()\n'


def warte_bis(bedingung: Callable[..., Any], sekunden: int = 60) -> Any:
    ende = time.monotonic() + sekunden
    while time.monotonic() < ende:
        try:
            if wert := bedingung():
                return wert
        except (OSError, KeyError):
            pass
        time.sleep(0.2)
    raise AssertionError("Zeit abgelaufen")


class Umgebung:
    def __init__(self, tmp: Path, quelle: bool = False, **mehr: str) -> None:
        self.daten, self.server, self.kopie = tmp / "data", tmp / "server.git", tmp / "kopie"
        self.daten.mkdir()
        self.image = tmp / "image"
        kopiere(WURZEL, self.image, ohne=("skripte",))
        for name in ("regeln", "tests", "tabellen"):
            (self.image / "skripte" / name).mkdir(parents=True)
            (self.image / "skripte" / name / ".gitkeep").touch()
        (self.image / "skripte/tabellen/topics.yml").write_text("# Kopf\nwerte: []\nbefehle: []\n")
        (self.image / "skripte/tabellen/dienste.yml").write_text("dienste: []\n")
        self.git("init", "-q", "--bare", "-b", "main", self.server, cwd=tmp)
        self.quelle = tmp / "rush"
        if quelle:
            self.git("init", "-q", "--bare", "-b", "main", tmp / "quelle.git", cwd=tmp)
            kopiere(self.image, self.quelle)
            self.git("init", "-q", "-b", "main", cwd=self.quelle)
            self.git("remote", "add", "origin", tmp / "quelle.git", cwd=self.quelle)
            self.veroeffentliche({}, "Erste", abgleich=False)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        (self.daten / "einstellungen.json").write_text(json.dumps({
            "passwort": passwort_hash("geheim123"), "update": {"an": True, "minuten": 1440},
            "git": {"gitea": {"url": str(self.server), "token": ""}}}))
        self.umgebung = {"PATH": os.environ["PATH"], "HOME": str(tmp), "ZENTRALE_DATEN": str(self.daten),
                         "ZENTRALE_PORT": str(self.port), "ZENTRALE_PROBEZEIT": "30", "ZENTRALE_IM_TEST": "1", "PUID": str(os.getuid()),
                         "RUSH_QUELLE": str(tmp / "quelle.git") if quelle else "", **mehr}
        self.offen = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.protokoll = open(tmp / "protokoll.txt", "w")
        self.starte()

    def starte(self, anmelden: bool = True) -> None:
        self.prozess = subprocess.Popen(
            [sys.executable, "start.py"], cwd=self.image, stdout=self.protokoll, stderr=subprocess.STDOUT,
            env=self.umgebung)
        if not anmelden:
            warte_bis(lambda: "eingerichtet" in self.api("sitzung"))
            return
        warte_bis(lambda: self.api("anmelden", {"passwort": "geheim123"}).get("ok"))
        warte_bis(lambda: self.status()["motor"]["zustand"] == "läuft")

    def veroeffentliche(self, dateien: dict[str, str], nachricht: str = "Verbessert", abgleich: bool = True, geprueft: bool = True) -> str:
        """Eine neue Version von RUSH, wie sie auf GitHub erscheint. geprueft: Die CI war grün und hat sie mit einem Tag versehen"""
        for name, inhalt in dateien.items():
            (self.quelle / name).write_text(inhalt)
        self.git("add", "-A", cwd=self.quelle)
        self.git("commit", "-q", "-m", nachricht, cwd=self.quelle)
        self.git("push", "-q", "origin", "HEAD:main", cwd=self.quelle)
        if geprueft:
            self.vergib_nummer()
        if abgleich:
            self.api("abgleich", {})
        return self.git("rev-parse", "HEAD", cwd=self.quelle)

    def vergib_nummer(self) -> None:
        """Wie der Job „version“ in .github/workflows/image.yml"""
        nummer = int(self.git("rev-list", "--count", "HEAD", cwd=self.quelle)) / 100
        self.git("push", "-q", "origin", f"HEAD:refs/tags/v{nummer:.2f}", cwd=self.quelle)

    def git(self, *argumente: Any, cwd: Path | None = None) -> str:
        return subprocess.run(["git", *map(str, argumente)], cwd=cwd or self.kopie, check=True, text=True,
                              capture_output=True, env={
                                  "PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null",
                                  "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Claude", "GIT_AUTHOR_EMAIL": "c@x",
                                  "GIT_COMMITTER_NAME": "Claude", "GIT_COMMITTER_EMAIL": "c@x"}).stdout.strip()

    def api(self, pfad: str, daten: dict[str, Any] | None = None) -> Any:
        anfrage = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/{pfad}", None if daten is None else json.dumps(daten).encode(),
            {"X-Zentrale": "1", "Content-Type": "application/json"})
        try:
            with self.offen.open(anfrage, timeout=60) as antwort:
                return json.load(antwort)
        except urllib.error.HTTPError as fehler:
            return {"code": fehler.code, **json.load(fehler)}

    def status(self) -> dict[str, Any]:
        return self.api("status")

    def speichere(self, name: str, inhalt: str, blob: str | None = None) -> dict[str, Any]:
        return self.api("speichern", {"aenderungen": [
            {"pfad": f"skripte/regeln/{name}", "inhalt": inhalt, "blob": blob}]})

    def schiebe(self, dateien: dict[str, Any], nachricht: str = "Von Claude") -> str:
        """Änderung von außen, wie sie Claude über Gitea oder GitHub liefert. Inhalt None löscht die Datei."""
        if not self.kopie.exists():
            warte_bis(lambda: self.git("for-each-ref", cwd=self.server))
            self.git("clone", "-q", self.server, self.kopie, cwd=self.server)
        self.git("pull", "-q", "--ff-only")
        for name, inhalt in dateien.items():
            if inhalt is None:
                (self.kopie / name).unlink()
                continue
            (self.kopie / name).parent.mkdir(parents=True, exist_ok=True)
            (self.kopie / name).write_text(inhalt)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", nachricht)
        self.git("push", "-q", "origin", "HEAD:main")
        return self.git("rev-parse", "HEAD")

    def server_stand(self) -> str:
        return self.git("rev-parse", "main", cwd=self.server)

    def eigenes(self) -> str:
        return self.git("rev-parse", "eigenes", cwd=self.daten / "repo")

    def ist_uebertragen(self) -> bool:
        return self.server_stand() == self.eigenes()

    def halte_an(self) -> None:
        self.prozess.send_signal(signal.SIGTERM)
        self.prozess.wait(20)

    def ende(self) -> None:
        self.prozess.send_signal(signal.SIGTERM)
        try:
            self.prozess.wait(20)
        finally:
            self.prozess.kill()
            self.protokoll.close()
