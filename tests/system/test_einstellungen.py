"""Zugang zur Oberfläche und alles, was die Einstellungen speichern, am laufenden RUSH."""
import base64
import io
import json
import os
import re
import threading
import urllib.request
import zipfile
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from umgebung import SKRIPT, Umgebung, warte_bis

pytestmark = pytest.mark.skipif(bool(os.environ.get("ZENTRALE_IM_TEST")), reason="läuft schon im Systemtest")


@pytest.fixture
def z(tmp_path: Path) -> Iterator[Umgebung]:
    umgebung = Umgebung(tmp_path)
    yield umgebung
    umgebung.ende()


class Gegenstelle:
    """Git-Server, InfluxDB, Helfer für den Neustart und Signal in einem. Merkt sich, wer womit gefragt hat."""

    def __init__(self) -> None:
        self.anfragen: list[tuple[str, dict[str, str], bytes]] = []
        aussen = self

        class Antwort(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.do_POST()

            def do_POST(self) -> None:
                koerper = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                aussen.anfragen.append((self.path, dict(self.headers), koerper))
                code, art, text = aussen.antwort(self.path, dict(self.headers), koerper)
                self.send_response(code)
                if code == 401:
                    self.send_header("WWW-Authenticate", 'Basic realm="git"')
                self.send_header("Content-Type", art)
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                self.wfile.write(text.encode())

            def log_message(self, *_: str) -> None:
                pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Antwort)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def antwort(self, pfad: str, kopf: dict[str, str], koerper: bytes) -> tuple[int, str, str]:
        if "/info/refs" in pfad:         # ein Git-Server, der nur Lesen kann
            geheim = kopf.get("Authorization", "").removeprefix("Basic ")
            if not base64.b64decode(geheim).endswith(b":git-geheim"):
                return 401, "text/plain", ""
            return 200, "text/plain", "1" * 40 + "\trefs/heads/main\n"
        if pfad == "/helfer":
            return (200 if kopf.get("X-Schluessel") else 403), "application/json", '{"container": "mosquitto"}'
        if pfad == "/health":
            return 200, "application/json", '{"version": "v2.6.1"}'
        if pfad.startswith("/api/v2/write"):
            gut = kopf.get("Authorization") == "Token influx-geheim"
            return (400, "application/json", '{"message": "writing requires points"}') if gut else (
                401, "application/json", '{"message": "unauthorized access"}')
        return 201, "application/json", '{"timestamp": "1"}'       # Signal


@pytest.fixture
def g() -> Iterator[Gegenstelle]:
    gegenstelle = Gegenstelle()
    yield gegenstelle
    gegenstelle.server.shutdown()
    gegenstelle.server.server_close()


def gespeichert(z: Umgebung) -> dict[str, Any]:
    daten: dict[str, Any] = json.loads((z.daten / "einstellungen.json").read_text("utf-8"))
    return daten


def test_ersteinrichtung_mit_code(z: Umgebung) -> None:
    z.halte_an()
    (z.daten / "einstellungen.json").write_text(json.dumps({**gespeichert(z), "passwort": None}))
    z.offen = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    z.starte(anmelden=False)
    assert z.api("sitzung")["eingerichtet"] is False and z.api("status")["code"] == 401
    code = warte_bis(lambda: re.findall(r"Einrichtungscode[^:]*: (\d{6})", (z.daten.parent / "protokoll.txt").read_text("utf-8")))[-1]
    falsch = f"{(int(code) + 1) % 10**6:06d}"
    assert z.api("einrichten", {"code": falsch, "passwort": "neues-geheimnis"})["code"] == 403
    assert z.api("einrichten", {"code": code, "passwort": "kurz"})["code"] == 400
    assert z.api("anmelden", {"passwort": ""})["code"] == 403 and gespeichert(z)["passwort"] is None
    assert z.api("einrichten", {"code": code, "passwort": "neues-geheimnis"})["ok"]
    assert z.api("sitzung") == {"eingerichtet": True, "angemeldet": True} and "motor" in z.status()
    assert "neues-geheimnis" not in json.dumps(gespeichert(z))
    # Der Code gilt nur einmal
    assert z.api("einrichten", {"code": code, "passwort": "noch-ein-geheimnis"})["code"] == 409


def test_passwort_aendern_abmelden_und_bremse(z: Umgebung) -> None:
    sitzung = z.offen
    anderes_geraet = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    z.offen = anderes_geraet
    assert z.api("status")["code"] == 401 and z.api("anmelden", {"passwort": "geheim123"})["ok"] and "motor" in z.status()

    z.offen = sitzung
    assert z.api("einstellungen/passwort", {"alt": "falsch", "neu": "neues-geheimnis"})["code"] == 403
    assert z.api("einstellungen/passwort", {"alt": "geheim123", "neu": "kurz"})["code"] == 400
    assert z.api("einstellungen/passwort", {"alt": "geheim123", "neu": "neues-geheimnis"})["ok"] and "motor" in z.status()
    z.offen = anderes_geraet
    assert z.api("status")["code"] == 401      # alle anderen Geräte sind abgemeldet
    assert z.api("anmelden", {"passwort": "geheim123"})["code"] == 403

    z.offen = sitzung
    assert z.api("abmelden", {})["ok"] and z.api("status")["code"] == 401
    assert z.api("anmelden", {"passwort": "neues-geheimnis"})["ok"]
    versuche = [z.api("anmelden", {"passwort": "falsch"})["code"] for _ in range(9)]
    assert versuche == [403] * 8 + [429]       # zwei Fehlversuche gab es schon
    assert z.api("anmelden", {"passwort": "neues-geheimnis"})["code"] == 429


def test_git_server_und_autoupdate(z: Umgebung, g: Gegenstelle) -> None:
    def setze(server: str, url: str, **mehr: str) -> dict[str, Any]:
        antwort: dict[str, Any] = z.api(f"einstellungen/git/{server}", {"url": url, **mehr})
        return antwort
    vorher = gespeichert(z)["git"]
    for server, url in (("gitea", "git@example.org:a/b"), ("gitea", "https://name:geheim@example.org/a/b"),
                        ("github", "https://example.org/a/b")):
        assert setze(server, url)["code"] == 400
    assert setze("svn", "https://example.org/a/b")["code"] == 404

    antwort = setze("gitea", f"{g.url}/haus/skripte", token="falsch")
    assert antwort["code"] == 400 and antwort["fehler"] == "Der Zugangsschlüssel wird nicht akzeptiert"
    assert gespeichert(z)["git"] == vorher
    assert setze("gitea", f"{g.url}/haus/skripte/", token="git-geheim")["ok"]
    assert gespeichert(z)["git"]["gitea"] == {"url": f"{g.url}/haus/skripte.git", "token": "git-geheim"}
    assert z.api("einstellungen")["git"]["gitea"] == {"url": f"{g.url}/haus/skripte.git", "hat_token": True}
    assert setze("gitea", f"{g.url}/haus/skripte")["ok"]       # gleiche Adresse, der Schlüssel bleibt

    # An eine andere Adresse geht der gespeicherte Schlüssel nie
    assert setze("gitea", f"{g.url}/fremd/skripte")["code"] == 400
    fremd = [kopf for pfad, kopf, _ in g.anfragen if pfad.startswith("/fremd/")]
    assert fremd and not any(b"git-geheim" in base64.b64decode(k.get("Authorization", "").removeprefix("Basic ")) for k in fremd)
    assert setze("gitea", "")["ok"] and gespeichert(z)["git"]["gitea"] == {"url": "", "token": ""}

    assert z.api("einstellungen/update", {"an": False, "minuten": 60})["ok"]
    assert z.status()["update"] == gespeichert(z)["update"] == {"an": False, "minuten": 60}
    for minuten in (0, 1441, "5"):
        assert z.api("einstellungen/update", {"an": True, "minuten": minuten})["code"] == 400


def test_influx_helfer_und_bericht(z: Umgebung, g: Gegenstelle) -> None:
    ziel = {"url": g.url, "org": "haus", "bucket": "roh"}
    assert z.api("einstellungen/influx", ziel)["code"] == 400       # noch ohne Schlüssel
    assert "nimmt den Schlüssel nicht an" in z.api("einstellungen/influx", {**ziel, "token": "falsch"})["fehler"]
    assert gespeichert(z)["influx"]["url"] == ""
    antwort = z.api("einstellungen/influx", {**ziel, "token": "influx-geheim"})
    assert antwort["ok"] and any("InfluxDB 2.6.1 antwortet" in s["text"] for s in antwort["test"]["ablauf"])
    assert z.api("einstellungen/influx", {**ziel, "name": "neu", "neu": True, "token": "influx-geheim"})["ok"]
    assert z.api("einstellungen/influx", {**ziel, "name": "neu", "neu": True, "token": "influx-geheim"})["code"] == 400
    assert gespeichert(z)["influx_weitere"] == {"neu": {**ziel, "token": "influx-geheim"}}
    assert z.api("einstellungen/influx", {**ziel, "url": g.url.replace("127.0.0.1", "localhost")})["code"] == 400
    assert z.api("einstellungen/influx", {"name": "neu", "url": "", "org": "", "bucket": ""})["ok"]
    assert gespeichert(z)["influx_weitere"] == {} and gespeichert(z)["influx"]["token"] == "influx-geheim"
    assert "influx-geheim" not in json.dumps(z.api("einstellungen"))

    helfer = {"an": True, "container": "mosquitto"}
    assert z.api("einstellungen/neustart", {**helfer, "url": ""})["code"] == 400
    assert z.api("einstellungen/neustart", {**helfer, "url": f"{g.url}/helfer", "container": "a b"})["code"] == 400
    stumm = z.api("einstellungen/neustart", {**helfer, "url": "http://127.0.0.1:1"})
    assert stumm["fehler"] == "Unter dieser Adresse antwortet kein Helfer"
    assert z.status()["neustart"]["an"] is False
    assert z.api("einstellungen/neustart", {**helfer, "url": f"{g.url}/helfer/"})["ok"] and z.status()["neustart"]["an"] is True

    assert z.api("einstellungen/bericht", {})["code"] == 400        # noch kein Weg eingerichtet
    assert z.api("einstellungen/benachrichtigung/signal", {
        "an": True, "url": g.url, "absender": "+491701234567", "empfaenger": "+491711234567"})["ok"]
    vorher = len(g.anfragen)
    assert z.api("einstellungen/bericht", {})["ok"]
    assert any(b"Tagesbericht" in k for _, _, k in g.anfragen[vorher:])


def test_hochladen_und_nur_testen(z: Umgebung) -> None:
    def lade(name: str, inhalt: bytes) -> dict[str, Any]:
        anfrage = urllib.request.Request(f"http://127.0.0.1:{z.port}/api/hochladen?name={name}", inhalt, {"X-Zentrale": "1"})
        with z.offen.open(anfrage, timeout=60) as antwort:
            daten: dict[str, Any] = json.load(antwort)
            return daten
    alt, neu = SKRIPT.format(titel="Alt"), SKRIPT.format(titel="Neu")
    assert z.speichere("gleich.py", alt)["ok"] and z.speichere("licht.py", alt)["ok"]
    assert z.api("skripte/verschieben", {"datei": "licht.py", "ordner": "Flur"})["ok"]
    archiv = io.BytesIO()
    with zipfile.ZipFile(archiv, "w") as a:
        for name, inhalt in {"gleich.py": alt, "licht.py": neu.replace("\n", "\r\n"), "dazu.py": neu, "Bild.png": "x"}.items():
            a.writestr(name, inhalt)
    d = lade("skripte.zip", archiv.getvalue())
    assert {(x["pfad"], x["stand"], x["titel"]) for x in d["dateien"]} == {
        ("skripte/regeln/gleich.py", "gleich", "Alt"), ("skripte/regeln/Flur/licht.py", "ersetzt", "Neu"),
        ("skripte/regeln/dazu.py", "neu", "Neu")}
    assert "Bild.png" in json.dumps(d["uebergangen"]) and len(z.status()["skripte"]) == 2      # gespeichert ist noch nichts

    # „Nur testen“ prüft wie beim Speichern und ändert nichts
    stand, wege = z.status()["sha"], [{k: x[k] for k in ("pfad", "inhalt", "blob")} for x in d["dateien"]]
    assert z.api("pruefen", {"aenderungen": wege})["ok"]
    kaputt = z.api("pruefen", {"aenderungen": [{"pfad": "skripte/regeln/x.py", "inhalt": "x = (", "blob": None}]})
    assert kaputt["ok"] is False and any(not t["ok"] for t in kaputt["pruefung"]["tests"])
    assert z.status()["sha"] == stand
    assert z.api("speichern", {"aenderungen": wege})["ok"] and {s["titel"] for s in z.status()["skripte"]} == {"Alt", "Neu"}
