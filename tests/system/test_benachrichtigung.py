"""Wann RUSH sich meldet, über welche Kanäle und was in der Nachricht steht."""
import asyncio
import datetime
import zoneinfo
from collections.abc import AsyncIterator, Callable
from email import message_from_string
from email.policy import default
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web

from zentrale.benachrichtigung import Benachrichtiger
from zentrale.kanaele import Email, KanalFehler, Signal
from zentrale.kanaele import stelle_zu as stelle_zu_mit_text
from zentrale.lage import lage, probleme
from zentrale.motor import Protokoll


class Attrappe:
    def __init__(self, name: str) -> None:
        self.name, self.nachrichten = name, []
        self.html: list[str | None] = []
        self.fehler: str | None = None
        self.hinweis: str | None = None

    async def sende(self, e: dict[str, Any], betreff: str, text: str, schritt: Callable[..., Any],
                    html: str | None = None) -> str | None:
        schritt("los")
        if self.fehler:
            raise KanalFehler(self.fehler)
        self.nachrichten.append((betreff, text))
        self.html.append(html)
        return self.hinweis


@pytest.fixture
def b(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    b: SimpleNamespace
    monkeypatch.setenv("TZ", "Europe/Berlin")

    def neu() -> Benachrichtiger:
        b.x = Benachrichtiger(tmp_path / "b.json", b.e, lies, protokoll.dazu_eigenes, lambda: b.jetzt, b.kanaele)
        protokoll.hoerer = b.x.hoere
        return b.x

    async def lies() -> tuple[dict[str, Any], dict[str, Any]]:
        return b.stand, lage(b.stand)

    async def warte(sekunden: float) -> None:
        for _ in range(int(sekunden // 5)):
            b.jetzt += 5
            await b.x.runde()

    def log(stufe: str, text: str, quelle: str = "zentrale", problem: str | None = None) -> None:
        b.jetzt += 0.001
        for zeile in text.splitlines():
            protokoll.dazu(stufe, quelle, zeile, b.jetzt, problem)
    protokoll: Any = Protokoll()
    protokoll.dazu_eigenes = lambda text, stufe="INFO": protokoll.dazu(stufe, "benachrichtigung", text, b.jetzt)
    beginn = datetime.datetime(2026, 1, 5, 12, tzinfo=zoneinfo.ZoneInfo("Europe/Berlin")).timestamp()
    b = SimpleNamespace(jetzt=beginn, stand=zustand(), protokoll=protokoll, neu=neu, warte=warte, log=log,
                        kanaele={"email": Attrappe("E-Mail"), "signal": Attrappe("Signal")},
                        e={"email": {"an": True, "empfaenger": ["a@x"]}, "signal": {"an": False, "empfaenger": ["+49"]},
                           "benachrichtigung": {"behoben": True, "praefix": "RUSH:", "bericht": True, "bericht_um": "08:00",
                                                "adresse": "https://rush.example.org"}})
    b.mails, b.signale = b.kanaele["email"].nachrichten, b.kanaele["signal"].nachrichten
    neu()
    return b


TRACEBACK = """Error in nachricht: division by zero
Traceback (most recent call last):
  File "/data/lauf/regeln/licht.py", line 12, in f
    1 / 0
ZeroDivisionError: division by zero"""


async def test_fehler_kommt_sofort(b: SimpleNamespace) -> None:
    b.log("ERROR", TRACEBACK, "HABApp.Rule")
    await b.warte(15)
    betreff, text = b.mails[0]
    assert betreff == "RUSH: licht.py: ZeroDivisionError: division by zero" and len(b.mails) == 1
    assert "12:00:00 HABApp.Rule\nlicht.py: ZeroDivisionError: division by zero\nTraceback" in text
    assert "line 12" in text and "https://rush.example.org/#protokoll/system" in text


async def test_warnung_und_info_kommen_nicht_sofort(b: SimpleNamespace) -> None:
    b.log("WARNING", "Zähler: gestört")
    b.log("INFO", "RUSH startet")
    await b.warte(3600)
    assert b.mails == []


async def test_derselbe_fehler_wird_zusammengefasst(b: SimpleNamespace) -> None:
    for n in range(60):                    # alle zwei Minuten, mit wechselnden Zahlen
        b.log("ERROR", f"Abgleich: Zeitlimit nach {n} s")
        await b.warte(120)
    assert len(b.mails) == 1
    await b.warte(5 * 3600)
    b.log("ERROR", "Abgleich: Zeitlimit nach 7 s")
    await b.warte(60)
    assert len(b.mails) == 2 and "Schon 59-mal seit der letzten Nachricht" in b.mails[1][1]


async def test_verschiedene_fehler_zugleich_in_einer_nachricht(b: SimpleNamespace) -> None:
    b.log("ERROR", "Erster Fehler")
    await b.warte(5)
    b.log("ERROR", "Zweiter Fehler", "mqtt")
    await b.warte(30)
    assert [m[0] for m in b.mails] == ["RUSH: 2 Fehler"] and "Erster Fehler" in b.mails[0][1] and "Zweiter Fehler" in b.mails[0][1]


async def test_fehlerflut_wird_gebremst(b: SimpleNamespace) -> None:
    for n in range(120):                   # jede halbe Minute ein anderer Fehler, eine Stunde lang
        b.log("ERROR", "Fehler " + "x" * n)
        await b.warte(30)
    assert len(b.mails) <= 12


async def test_wieder_in_ordnung(b: SimpleNamespace) -> None:
    b.log("INFO", "Verbunden mit broker", "mqtt", "broker")      # war nie gestört
    b.log("ERROR", "Broker weg", "mqtt", "broker")
    await b.warte(20)
    b.log("INFO", "Verbunden mit broker nach 20 s", "mqtt", "broker")
    await b.warte(20)
    assert [m[0] for m in b.mails] == ["RUSH: Broker weg", "RUSH: Wieder in Ordnung: Broker weg"]
    b.e["benachrichtigung"]["behoben"] = False
    await b.warte(6 * 3600)
    b.log("ERROR", "Broker weg", "mqtt", "broker")
    await b.warte(20)
    b.log("INFO", "Verbunden mit broker", "mqtt", "broker")
    await b.warte(20)
    assert len(b.mails) == 3


async def test_erneuter_ausfall_kommt_nach_kurzer_pause(b: SimpleNamespace) -> None:
    def wechsel(gestoert: bool) -> None:
        b.log("ERROR" if gestoert else "INFO", f"gitea: {'nicht erreichbar' if gestoert else 'ok'}", problem="dienst/gitea")
    for _ in range(4):                     # flattert zehn Minuten lang
        wechsel(True)
        await b.warte(75)
        wechsel(False)
        await b.warte(75)
    assert len(b.mails) == 2               # der erste Ausfall und sein Ende
    wechsel(True)                          # und bleibt dann weg
    await b.warte(900)
    assert len(b.mails) == 2
    b.neu()                                # auch über einen Neustart hinweg
    await b.warte(600)
    assert len(b.mails) == 3 and "nicht erreichbar" in b.mails[2][0]
    wechsel(False)
    await b.warte(20)
    assert b.mails[3][0].startswith("RUSH: Wieder in Ordnung")


async def test_behoben_bevor_die_nachricht_hinausging(b: SimpleNamespace) -> None:
    b.kanaele["email"].fehler = "kaputt"
    b.log("ERROR", "gitea: nicht erreichbar", problem="dienst/gitea")
    await b.warte(120)
    b.log("INFO", "gitea: ok", problem="dienst/gitea")
    b.kanaele["email"].fehler = None
    await b.warte(300)
    assert len(b.mails) == 1 and "Wieder in Ordnung:" in b.mails[0][1] and b.x.daten["offen"] == {}


async def test_versand_meldet_sich_nie_selbst(b: SimpleNamespace) -> None:
    b.kanaele["email"].fehler = "Der Postausgangsserver antwortet nicht"
    b.log("ERROR", "Erster Fehler")
    await b.warte(600)
    assert b.mails == [] and b.x.stand()["kanaele"][0]["fehler"].startswith("Der Postausgang")
    texte = [z["text"] for z in b.protokoll.zeilen if z["quelle"] == "benachrichtigung"]
    assert "fehlgeschlagen" in texte[0] and "FEHLER: Der Postausgangsserver antwortet nicht" in texte[0]
    assert "Nächster Versuch in 1 Minute" in texte[1]
    b.neu()                                # was wartet, übersteht einen Neustart
    b.kanaele["email"].fehler = None
    await b.warte(1800)
    assert [m[0] for m in b.mails] == ["RUSH: Erster Fehler"]
    neueste, davor = b.neu().zustellungen["email"][:2]
    assert neueste["ging"] and not davor["ging"] and [s["ok"] for s in davor["ablauf"]] == [True, False]


async def test_ein_kanal_genuegt(b: SimpleNamespace) -> None:
    b.e["signal"]["an"], b.kanaele["email"].fehler = True, "kaputt"
    b.log("ERROR", "x")
    await b.warte(900)
    assert len(b.signale) == 1 and b.mails == []


async def test_ausgeschaltet(b: SimpleNamespace) -> None:
    b.e["email"]["an"] = False
    b.log("ERROR", "alt")
    await b.warte(900)
    b.e["email"]["an"] = True
    await b.warte(900)
    assert b.mails == []


@pytest.mark.parametrize("praefix,betreff", [("[Haus]", "[Haus] Fehler"), ("", "Fehler")])
async def test_eigenes_praefix(b: SimpleNamespace, praefix: str, betreff: str) -> None:
    b.e["benachrichtigung"]["praefix"] = praefix
    b.log("ERROR", "Fehler")
    await b.warte(30)
    assert b.mails[0][0] == betreff


async def test_alte_datei_stoert_nicht(b: SimpleNamespace, tmp_path: Path) -> None:
    (tmp_path / "b.json").write_text('{"broker": {"titel": "x", "zeit": 1, "stand": "offen"}}')
    b.neu()
    b.log("ERROR", "x")
    await b.warte(30)
    assert len(b.mails) == 1


# ---- Tagesbericht ----

async def test_bericht_einmal_am_tag(b: SimpleNamespace) -> None:
    for _ in range(3):
        b.log("WARNING", "Zähler: gestört", "waechter")
    b.stand["wache"] = [{"art": "dienst", "name": "wiki", "ziel": "http://wiki/", "alarme": [
        {"beginn": b.jetzt + 60, "ende": None, "grund": "HTTP 502"}], "beginne": [b.jetzt + 60]}]
    await b.warte(19.9 * 3600)
    assert b.mails == []                   # 7:54 Uhr
    await b.warte(600)
    betreff, text = b.mails[0]
    assert betreff == "RUSH: Tagesbericht: 1 Problem, 1 Warnung"
    assert "Vom 05.01. 12:00 bis 06.01. 08:00" in text and "- Zähler: gestört (waechter, 3-mal, zuletzt 12:00)" in text
    assert "- wiki ist nicht erreichbar: http://wiki/, HTTP 502, seit 19 Stunden" in text and "- wiki: 1-mal gestört" in text
    b.neu()
    b.stand["wache"] = []
    await b.warte(23.8 * 3600)
    assert len(b.mails) == 1
    await b.warte(1800)
    assert b.mails[1][0] == "RUSH: Tagesbericht: alles in Ordnung" and "Keine Warnungen" in b.mails[1][1]


async def test_bericht_ausgeschaltet_oder_von_hand(b: SimpleNamespace) -> None:
    b.e["benachrichtigung"]["bericht"] = False
    b.log("WARNING", "gestern")
    await b.warte(24 * 3600)
    assert b.mails == []
    b.log("WARNING", "heute")
    b.jetzt += 5
    assert await b.x.bericht_jetzt()
    assert "heute" in b.mails[0][1] and "gestern" not in b.mails[0][1]


async def test_bericht_wird_nachgeholt(b: SimpleNamespace) -> None:
    b.kanaele["email"].fehler = "kaputt"
    b.log("WARNING", "wichtig")
    await b.warte(20.5 * 3600)
    b.kanaele["email"].fehler = None
    await b.warte(3600)
    assert len(b.mails) == 1 and "wichtig" in b.mails[0][1]


async def test_bericht_ist_gestaltet(b: SimpleNamespace) -> None:
    await b.x.runde()                      # ab hier zählt der Bericht
    b.log("WARNING", "Zähler: <b>gestört</b> & stumm", "waechter")
    b.stand["wache"] = [{"art": "dienst", "name": "wiki", "ziel": "http://wiki/", "alarme": [
        {"beginn": b.jetzt, "ende": None, "grund": "HTTP 502"}], "beginne": [b.jetzt]}]
    b.jetzt += 5
    assert await b.x.bericht_jetzt()
    html = b.kanaele["email"].html[0]
    assert "1&nbsp;Problem, 1&nbsp;Warnung</h1>" in html and "0 von 1 ohne Störung" in html and "1-mal gestört" in html
    assert 'href="https://rush.example.org/#ueberwachung"' in html and "wiki ist nicht erreichbar" in html
    assert "&lt;b&gt;gestört&lt;/b&gt; &amp; stumm" in html and "<b>gestört" not in html      # Text aus dem Protokoll bleibt Text
    b.stand["wache"], b.e["benachrichtigung"]["adresse"] = [], ""
    b.jetzt += 5
    assert await b.x.bericht_jetzt()
    html = b.kanaele["email"].html[1]
    assert "Alles in Ordnung</h1>" in html and "Warnungen" not in html and "href" not in html


async def test_voller_bericht_wird_von_gmail_nicht_gekuerzt(b: SimpleNamespace) -> None:
    offen = [{"beginn": b.jetzt, "ende": None, "grund": "x" * 300}]
    b.stand["wache"] = [{"art": "dienst", "name": f"dienst{n}", "ziel": "", "alarme": offen, "beginne": [b.jetzt]} for n in range(60)]
    for n in range(100):
        b.log("WARNING", "x" * n + "ä" * 300)
        b.log("ERROR", "x" * n + "ö" * 300)
    b.jetzt += 5
    assert await b.x.bericht_jetzt()
    html = b.kanaele["email"].html[-1]
    assert "und 75 weitere, siehe Protokoll" in html and len(html.encode()) < 102_000


# ---- Was als Problem gilt ----

def zustand(**mehr: Any) -> dict[str, Any]:
    return {"version": "0.42", "motor": {"zustand": "läuft", "seit": 0, "systemfehler": None},
            "influx": {"eingerichtet": False, "weitere": []},
            "mqtt": {"eingerichtet": True, "verbunden": True, "fehler": None, "topics": 5}, "skripte": [], "wache": [], "hosts": [],
            "server": {},
            "quelle": {"zustand": "ok", "text": ""}, "benachrichtigung": {"kanaele": []}, **mehr}


def test_lage() -> None:
    assert probleme(zustand()) == []
    wache = [{"art": "dienst", "name": "wiki", "ziel": "http://wiki/", "alarme": [{"beginn": 5, "ende": None, "grund": "HTTP 502"}]},
             {"art": "geraet", "name": "bad/temperatur", "ziel": "a/b", "alarme": [{"beginn": 1, "ende": 2, "grund": ""}]}]
    s = zustand(wache=wache, skripte=[{"datei": "x.py", "titel": "Licht", "zustand": "fehler", "fehler": {"text": "KeyError"}}],
                quelle={"zustand": "abgelehnt", "text": "Neue Version nicht übernommen"},
                server={"gitea": {"name": "Gitea", "eingerichtet": True}, "github": {"name": "GitHub", "eingerichtet": False}})
    assert [p["titel"] for p in probleme(s)] == [
        "Licht meldet einen Fehler", "wiki ist nicht erreichbar", "RUSH: Neue Version nicht übernommen"]
    assert probleme(s)[1] == {"titel": "wiki ist nicht erreichbar", "text": "http://wiki/, HTTP 502", "seite": "ueberwachung", "zeit": 5,
                              "stufe": "gestört"}
    assert lage(s)["geraet/bad/temperatur"]["zustand"] == "gut" and lage(s)["server/gitea"]["zustand"] == "unklar"


def test_warnung_ist_kein_ausfall() -> None:
    offen = [{"beginn": 5, "ende": None, "grund": ""}]
    s = zustand(wache=[{"art": "grenzwert", "name": n, "ziel": "", "zustand": z, "alarme": offen}
                       for n, z in (("truhe", "warnung"), ("akku", "gestört"))],
                hosts=[{"name": "nas", "zustand": "ok", "stoerungen": [
                    {"teil": "ram", "stufe": "warnung", "grund": "", "ruhe": ""},
                    {"teil": "docker", "stufe": "gestört", "grund": "", "ruhe": ""}]}])
    assert [p["stufe"] for p in probleme(s)] == ["warnung", "gestört", "warnung", "gestört"]


def test_ohne_broker_gilt_kein_geraet_als_kaputt() -> None:
    offen = [{"beginn": 5, "ende": None, "grund": ""}]
    s = zustand(mqtt={"eingerichtet": True, "verbunden": False, "fehler": "weg"},
                wache=[{"art": a, "name": a, "ziel": "", "alarme": offen} for a in ("dienst", "geraet", "gruppe")])
    assert [p["titel"] for p in probleme(s)] == ["Keine Verbindung zum Broker", "dienst ist nicht erreichbar"]


def test_stoerung_fuehrt_zur_passenden_einstellung() -> None:
    s = zustand(mqtt={"eingerichtet": True, "verbunden": False, "fehler": "weg"},
                influx={"eingerichtet": True, "fehler": "weg", "weitere": [{"name": "neu", "fehler": "weg"}]},
                benachrichtigung={"kanaele": [{"kanal": "email", "name": "E-Mail", "fehler": "weg"}]})
    assert [p["seite"] for p in probleme(s)] == [
        "einstellungen/mqtt", "einstellungen/influx", "einstellungen/influx/neu", "einstellungen/email"]


# ---- Kanäle ----

async def stelle_zu(*was: Any) -> dict[str, Any]:
    return (await stelle_zu_mit_text(*was))[0]


MAIL = {"host": "smtp.example.org", "nutzer": "rush@example.org", "passwort": "geheim", "empfaenger": "a@example.org, b@example.org"}
LEER = {"host": "", "passwort": ""}


def test_email_eingaben() -> None:
    e = Email.pruefe(MAIL, LEER)
    assert (e["port"], e["absender"], e["empfaenger"]) == (587, "rush@example.org", ["a@example.org", "b@example.org"])
    assert Email.pruefe({**MAIL, "passwort": None}, e)["passwort"] == "geheim"
    with pytest.raises(KanalFehler, match="fehlt das Passwort"):
        Email.pruefe({**MAIL, "passwort": None, "host": "smtp.fremd.org"}, e)
    for falsch in ({"empfaenger": ""}, {"empfaenger": "a@x.org\nBcc: b@x.org"}, {"port": "x"}, {"host": "smtp://x"},
                   {"sicherheit": "keine"}, {"nutzer": "rush"}, {"passwort": ""}):
        with pytest.raises(KanalFehler):
            Email.pruefe({**MAIL, **falsch}, LEER)


def test_signal_eingaben() -> None:
    s = Signal.pruefe({"url": "http://signal-api:8080/", "absender": "+49 170 1234567", "empfaenger": "+49-171-1234567, group.QWJj="}, {})
    assert s == {"url": "http://signal-api:8080", "absender": "+491701234567", "empfaenger": ["+491711234567", "group.QWJj="]}
    for falsch in ({"absender": "0170123456"}, {"absender": "group.QWJj="}, {"url": "signal-api"}, {"empfaenger": ""}):
        with pytest.raises(KanalFehler):
            Signal.pruefe({**s, **falsch}, {})


@pytest.fixture
async def signal_api() -> AsyncIterator[SimpleNamespace]:
    """Antwortet wie POST /v2/send von signal-cli-rest-api"""
    async def sende(anfrage: web.Request) -> web.Response:
        api.anfragen.append(await anfrage.json())
        return web.json_response(api.antwort[0], status=api.antwort[1])
    api = SimpleNamespace(anfragen=[], antwort=({"timestamp": "1"}, 201))
    app = web.Application()
    app.router.add_post("/v2/send", sende)
    laeufer = web.AppRunner(app)
    await laeufer.setup()
    ort = web.TCPSite(laeufer, "127.0.0.1", 0)
    await ort.start()
    api.ziel = {"url": f"http://127.0.0.1:{laeufer.addresses[0][1]}", "absender": "+491701234567", "empfaenger": ["+491711234567"]}
    yield api
    await laeufer.cleanup()


async def test_signal_senden(signal_api: SimpleNamespace) -> None:
    r = await stelle_zu(Signal, signal_api.ziel, "RUSH: Test", "Hallo")
    assert r["ging"] and r["grund"] is None and "201" in r["ablauf"][-1]["text"]
    assert signal_api.anfragen == [{"message": "RUSH: Test\n\nHallo", "number": "+491701234567", "recipients": ["+491711234567"]}]
    signal_api.antwort = ({"error": "Unregistered user"}, 400)
    assert (await stelle_zu(Signal, signal_api.ziel, "a", "b"))["grund"] == "Signal meldet: Unregistered user"
    assert "kein Signal-Container" in (await stelle_zu(Signal, {**signal_api.ziel, "url": "http://127.0.0.1:1"}, "a", "b"))["grund"]


@pytest.fixture
async def postamt() -> AsyncIterator[SimpleNamespace]:
    """Ein kleiner SMTP-Server ohne Verschlüsselung"""
    async def bediene(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        w.write(b"220 test\r\n")
        while zeile := await r.readline():
            befehl = zeile.split()[0].upper().decode()
            if befehl == "DATA":
                w.write(b"354 los\r\n")
                post.briefe.append((await r.readuntil(b"\r\n.\r\n")).decode())
                w.write(b"250 OK id=1tQabc-0001\r\n")
                continue
            if befehl == "EHLO":
                w.write(b"250-test\r\n250 AUTH PLAIN\r\n")
                continue
            if befehl == "AUTH":
                w.write(b"535 falsch: geheim\r\n")
                continue
            if befehl == "RCPT" and any(x.encode() in zeile for x in post.unbekannt):
                w.write(b"550 unbekannt\r\n")
            else:
                w.write(b"221 ende\r\n" if befehl == "QUIT" else b"250 ok\r\n")
        w.close()
    post = SimpleNamespace(briefe=[], unbekannt=[])
    server = await asyncio.start_server(bediene, "127.0.0.1", 0)
    post.ziel = {"host": "127.0.0.1", "port": server.sockets[0].getsockname()[1], "sicherheit": "keine", "nutzer": "", "passwort": "",
                 "absender": "rush@example.org", "empfaenger": ["a@example.org", "b@example.org"]}
    yield post
    server.close()


async def test_email_senden(postamt: SimpleNamespace) -> None:
    async def sende(**anders: Any) -> dict[str, Any]:
        return await stelle_zu(Email, {**postamt.ziel, **anders}, "RUSH: Zähler\ngestört", "Größe\n.\nEnde")
    r = await sende()
    texte = [s["text"] for s in r["ablauf"]]
    assert r["ging"] and r["grund"] is None and all(s["ok"] for s in r["ablauf"])
    assert "Mail vom Server angenommen: 250 OK id=1tQabc-0001" in texte and texte[-1].startswith("Message-ID <")
    brief = postamt.briefe[0]
    assert "To: a@example.org, b@example.org" in brief and "Auto-Submitted: auto-generated" in brief and brief.isascii()
    assert "=C3=B6=C3=9Fe\r\n..\r\nEnde" in brief
    postamt.unbekannt = ["b@"]
    r = await sende()
    assert r["ging"] and "b@example.org" in r["grund"] and len(postamt.briefe) == 2
    postamt.unbekannt = ["a@", "b@"]
    r = await sende()
    assert not r["ging"] and "nimmt nichts an für a@example.org" in r["grund"]
    assert "Empfänger a@example.org abgewiesen: 550 unbekannt" in [s["text"] for s in r["ablauf"]]
    assert "Verschlüsselung oder Anmeldung" in (await sende(sicherheit="starttls"))["grund"]      # nie unverschlüsselt weiter
    assert "kein Postausgangsserver" in (await sende(port=1))["grund"]


async def test_email_gestaltet_und_als_text(postamt: SimpleNamespace) -> None:
    assert (await stelle_zu(Email, postamt.ziel, "RUSH: x", "Größe als Text", "<p>Größe gestaltet</p>"))["ging"]
    brief = message_from_string(postamt.briefe[0], policy=default)
    assert brief.get_content_type() == "multipart/alternative" and brief["Auto-Submitted"] == "auto-generated"
    assert [(t.get_content_type(), t.get_content().strip()) for t in brief.iter_parts()] == [
        ("text/plain", "Größe als Text"), ("text/html", "<p>Größe gestaltet</p>")]      # das Beste steht zuletzt


async def test_passwort_steht_nie_im_ablauf(postamt: SimpleNamespace) -> None:
    r = await stelle_zu(Email, {**postamt.ziel, "nutzer": "rush", "passwort": "geheim"}, "x", "y")
    assert not r["ging"] and "535 falsch: ***" in r["grund"] and "geheim" not in str(r)
