"""Startet das ganze RUSH-System mit start.py und einem lokalen Git-Server, ohne Broker."""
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
from pathlib import Path

import pytest

from zentrale.repo import kopiere
from zentrale.web import passwort_hash

WURZEL = Path(__file__).parents[2]
pytestmark = pytest.mark.skipif(bool(os.environ.get("ZENTRALE_IM_TEST")), reason="läuft schon im Systemtest")
SKRIPT = '"""{titel}"""\nfrom haus.regel import Regel\n\n\nclass S(Regel):\n    pass\n\n\nS()\n'


def warte_bis(bedingung, sekunden=60):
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
    def __init__(self, tmp, quelle=False):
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
        if quelle:
            self.git("init", "-q", "--bare", "-b", "main", tmp / "quelle.git", cwd=tmp)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        (self.daten / "einstellungen.json").write_text(json.dumps({
            "passwort": passwort_hash("geheim123"), "update": {"an": True, "minuten": 1440},
            "git": {"gitea": {"url": str(self.server), "token": ""}}}))
        self.offen = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.protokoll = open(tmp / "protokoll.txt", "w")
        self.prozess = subprocess.Popen(
            [sys.executable, "start.py"], cwd=self.image, stdout=self.protokoll, stderr=subprocess.STDOUT,
            env={"PATH": os.environ["PATH"], "HOME": str(tmp), "ZENTRALE_DATEN": str(self.daten),
                 "ZENTRALE_PORT": str(self.port), "ZENTRALE_PROBEZEIT": "30", "ZENTRALE_IM_TEST": "1", "PUID": str(os.getuid()),
                 "RUSH_QUELLE": str(tmp / "quelle.git") if quelle else ""})
        warte_bis(lambda: self.api("anmelden", {"passwort": "geheim123"}).get("ok"))
        warte_bis(lambda: self.status()["motor"]["zustand"] == "läuft")

    def git(self, *argumente, cwd=None):
        return subprocess.run(["git", *map(str, argumente)], cwd=cwd or self.kopie, check=True, text=True,
                              capture_output=True, env={
                                  "PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null",
                                  "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Claude", "GIT_AUTHOR_EMAIL": "c@x",
                                  "GIT_COMMITTER_NAME": "Claude", "GIT_COMMITTER_EMAIL": "c@x"}).stdout.strip()

    def api(self, pfad, daten=None):
        anfrage = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/{pfad}", None if daten is None else json.dumps(daten).encode(),
            {"X-Zentrale": "1", "Content-Type": "application/json"})
        try:
            with self.offen.open(anfrage, timeout=60) as antwort:
                return json.load(antwort)
        except urllib.error.HTTPError as fehler:
            return {"code": fehler.code, **json.load(fehler)}

    def status(self):
        return self.api("status")

    def speichere(self, name, inhalt, blob=None):
        return self.api("speichern", {"aenderungen": [
            {"pfad": f"skripte/regeln/{name}", "inhalt": inhalt, "blob": blob}]})

    def schiebe(self, dateien, nachricht="Von Claude"):
        """Änderung von außen, wie sie Claude über Gitea oder GitHub liefert."""
        if not self.kopie.exists():
            warte_bis(lambda: self.git("for-each-ref", cwd=self.server))
            self.git("clone", "-q", self.server, self.kopie, cwd=self.server)
        self.git("pull", "-q", "--ff-only")
        for name, inhalt in dateien.items():
            (self.kopie / name).write_text(inhalt)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", nachricht)
        self.git("push", "-q", "origin", "HEAD:main")
        return self.git("rev-parse", "HEAD")

    def server_stand(self):
        return self.git("rev-parse", "main", cwd=self.server)

    def ende(self):
        self.prozess.send_signal(signal.SIGTERM)
        try:
            self.prozess.wait(20)
        finally:
            self.prozess.kill()
            self.protokoll.close()


@pytest.fixture
def z(tmp_path):
    umgebung = Umgebung(tmp_path)
    yield umgebung
    umgebung.ende()


def test_skripte_speichern_pruefen_und_schalten(z):
    assert z.status()["version"] == "0.01"
    assert z.speichere("licht.py", SKRIPT.format(titel="Licht"))["version"] == "0.02"
    skript = warte_bis(lambda: next((s for s in z.status()["skripte"] if s["zustand"] == "läuft"), None))
    assert skript["titel"] == "Licht"
    # Nach einem Neustart läuft weiter der neueste Stand, nicht der vom letzten Start von HABApp
    assert z.api("motor/neustart", {})["ok"]
    seit = z.status()["motor"]["seit"]
    warte_bis(lambda: z.status()["motor"]["zustand"] == "läuft" and z.status()["skripte"][0]["zustand"] == "läuft")
    assert (z.daten / "lauf/regeln/licht.py").exists() and z.status()["motor"]["seit"] >= seit

    antwort = z.speichere("kaputt.py", "x = (\n")
    assert not antwort["ok"]
    fehler = next(t for t in antwort["pruefung"]["tests"] if not t["ok"])
    assert (fehler["datei"], fehler["zeile"]) == ("skripte/regeln/kaputt.py", 1)
    assert z.status()["version"] == "0.02"

    assert z.speichere("licht.py", "# veraltet\n", blob="0" * 40)["code"] == 409
    assert z.speichere("../../x.py", "")["code"] == 400
    assert z.api("datei?pfad=skripte/tests/../../zentrale/web.py")["code"] == 400

    assert z.api("skripte/schalten", {"datei": "licht.py", "an": False})["ok"]
    assert z.status()["skripte"][0]["zustand"] == "aus"

    erste = z.api("versionen")[-1]
    assert z.api(f"versionen/{erste['sha']}/herstellen", {})["ok"]
    assert z.status()["skripte"] == [] and z.status()["version"] == "0.04"
    warte_bis(lambda: z.server_stand() == z.status()["sha"])


def test_benachrichtigung_einstellen(z):
    assert z.status()["benachrichtigung"]["kanaele"] == [] and z.status()["probleme"] == []
    signal = {"an": True, "url": "http://127.0.0.1:1", "absender": "+491701234567", "empfaenger": "+491711234567"}
    # Ohne geglückte Testnachricht wird nichts gespeichert
    antwort = z.api("einstellungen/benachrichtigung/signal", signal)
    assert "kein Signal-Container" in antwort["fehler"] and [s["ok"] for s in antwort["test"]["ablauf"]] == [True, True, False]
    assert z.api("einstellungen")["zustellungen"]["signal"][0]["betreff"] == "RUSH: Testnachricht"
    assert any(e["quelle"] == "benachrichtigung" and "Testnachricht" in e["text"] for e in z.api("protokoll"))
    assert z.api("einstellungen")["signal"]["url"] == "" and z.api("einstellungen/benachrichtigung/fax", {"an": True})["code"] == 404
    assert z.api("einstellungen/benachrichtigung/signal", {"an": False})["ok"]
    assert z.api("einstellungen/benachrichtigung", {"behoben": False, "praefix": " [Haus]\n"})["ok"]
    assert z.api("einstellungen/benachrichtigung", {"behoben": False, "praefix": "x" * 41})["code"] == 400
    e = z.api("einstellungen")
    assert e["benachrichtigung"]["behoben"] is False and e["benachrichtigung"]["praefix"] == "[Haus]" and "passwort" not in e["email"]


def test_tabelle_behaelt_kommentare(z):
    eintrag = {"von": "alt/x", "nach": "haus/x", "typ": "zahl", "beispiele": [{"roh": "19,5 °C", "wert": 19.5}]}
    assert z.api("tabellen/werte", {"eintrag": eintrag})["ok"]
    assert "Liste" not in str(z.api("tabellen/werte", {"eintrag": {**eintrag, "nach": "haus/y", "typ": "zal"}}))
    assert z.api("tabellen/werte", {"eintrag": {**eintrag, "stumm_nach": 60}, "alt": "haus/x"})["ok"]
    assert z.api("datei?pfad=skripte/tabellen/topics.yml")["inhalt"].startswith("# Kopf\n")
    assert z.status()["wache"][0]["name"] == "x"
    falsch = {**eintrag, "nach": "haus/z", "beispiele": [{"roh": "5", "wert": 6}]}
    assert not z.api("tabellen/werte", {"eintrag": falsch})["ok"]
    assert z.api("tabellen/werte", {"eintrag": None, "alt": "haus/x"})["ok"]
    assert z.api("tabellen")["werte"] == []


def test_autoupdate_nimmt_nur_gepruefte_skripte(z):
    gut = z.schiebe({"skripte/regeln/a.py": SKRIPT.format(titel="A")})
    z.api("abgleich", {})
    assert z.status()["sha"] == gut

    z.schiebe({"skripte/regeln/a.py": "kaputt("})
    z.api("abgleich", {})
    status = z.status()
    assert status["sha"] == gut and status["server"]["gitea"]["zustand"] == "abgelehnt"
    assert any(not t["ok"] for t in z.api("abgleich/gitea")["tests"])

    besser = z.schiebe({"skripte/regeln/a.py": SKRIPT.format(titel="A2")})
    z.api("abgleich", {})
    assert z.status()["sha"] == besser


def test_gleichzeitige_aenderungen(z):
    assert z.speichere("a.py", SKRIPT.format(titel="A"))["ok"]
    warte_bis(lambda: z.server_stand() == z.status()["sha"])
    # Server vor neuem Stand schützen, damit beide Seiten auseinanderlaufen
    z.schiebe({"skripte/regeln/b.py": SKRIPT.format(titel="B")})
    assert z.speichere("c.py", SKRIPT.format(titel="C"))["ok"]
    warte_bis(lambda: len(z.status()["skripte"]) == 3)
    warte_bis(lambda: z.server_stand() == z.status()["sha"])

    z.schiebe({"skripte/regeln/a.py": SKRIPT.format(titel="Vom Server")})
    blob = z.api("datei?pfad=skripte/regeln/a.py")["blob"]
    assert z.speichere("a.py", SKRIPT.format(titel="Von hier"), blob)["ok"]
    warte_bis(lambda: z.status()["server"]["gitea"].get("zustand") == "konflikt")
    assert z.status()["server"]["gitea"]["dateien"] == ["skripte/regeln/a.py"]
    z.api("abgleich", {"server": "gitea", "bevorzugt": "fremd"})
    assert {s["titel"] for s in z.status()["skripte"]} == {"Vom Server", "B", "C"}
    warte_bis(lambda: z.server_stand() == z.status()["sha"])


def test_systemupdate_und_automatischer_rueckweg(z):
    datei = "zentrale/ablage.py"
    alt = (WURZEL / datei).read_text("utf-8")
    neu = z.schiebe({datei: alt + "\n# neue Version\n"})
    z.api("abgleich", {})
    warte_bis(lambda: z.status()["lauf"] == neu and not z.status()["startet_neu"])

    z.schiebe({"zentrale/__main__.py": "raise SystemExit(1)\n"})
    z.api("abgleich", {})
    warte_bis(lambda: z.status()["server"]["gitea"].get("zustand") == "abgelehnt")
    assert z.status()["sha"] == neu
    warte_bis(lambda: z.status()["motor"]["zustand"] == "läuft")


def test_neuinstallation_uebernimmt_den_stand_vom_server(tmp_path):
    (tmp_path / "eins").mkdir()
    eins = Umgebung(tmp_path / "eins")
    try:
        eins.schiebe({"skripte/regeln/a.py": SKRIPT.format(titel="A"), "README.md": "anders"})
        # Verlauf ohne gemeinsamen Anfang
        eins.git("checkout", "-q", "--orphan", "neu")
        eins.git("commit", "-q", "-m", "Neuer Anfang")
        eins.git("push", "-q", "-f", "origin", "HEAD:main")
        eins.api("abgleich", {})
        assert eins.status()["sha"] == eins.git("rev-parse", "HEAD")
        assert eins.status()["skripte"][0]["titel"] == "A"
    finally:
        eins.ende()


def test_neue_version_von_rush_laesst_skripte_in_ruhe(tmp_path):
    z = Umgebung(tmp_path, quelle=True)
    quelle = tmp_path / "rush"

    def veroeffentliche(name, inhalt):
        (quelle / name).write_text(inhalt)
        z.git("add", "-A", cwd=quelle)
        z.git("commit", "-q", "-m", "Verbessert", cwd=quelle)
        z.git("push", "-q", tmp_path / "quelle.git", "HEAD:main", cwd=quelle)
        z.api("abgleich", {})

    try:
        assert z.speichere("a.py", SKRIPT.format(titel="A"))["ok"]
        kopiere(z.image, quelle)
        z.git("init", "-q", "-b", "main", cwd=quelle)
        (quelle / "skripte/regeln/fremd.py").write_text(SKRIPT.format(titel="Fremd"))
        alt = (WURZEL / "zentrale/ablage.py").read_text("utf-8")
        veroeffentliche("zentrale/ablage.py", alt + "\n# neue Version\n")
        warte_bis(lambda: z.status()["version"] == "0.03" and not z.status()["startet_neu"])
        warte_bis(lambda: z.status()["quelle"].get("zustand") == "ok")
        gut = z.status()["sha"]
        assert [s["titel"] for s in z.status()["skripte"]] == ["A"]
        assert (z.daten / "versionen" / gut / "zentrale/ablage.py").read_text("utf-8").endswith("# neue Version\n")
        warte_bis(lambda: z.server_stand() == gut)

        veroeffentliche("zentrale/__main__.py", "raise SystemExit(1)\n")
        warte_bis(lambda: z.status()["quelle"].get("zustand") == "abgelehnt")
        assert z.status()["sha"] == gut
    finally:
        z.ende()
