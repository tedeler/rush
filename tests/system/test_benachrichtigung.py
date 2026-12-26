"""Wann RUSH sich meldet, über welche Kanäle und was in der Nachricht steht."""
import asyncio
from types import SimpleNamespace

import pytest
from aiohttp import web

from zentrale.benachrichtigung import ABGEKLUNGEN, PAUSE, SAMMELN, Benachrichtiger
from zentrale.kanaele import Email, KanalFehler, Signal
from zentrale.kanaele import stelle_zu as stelle_zu_mit_text
from zentrale.lage import lage, probleme


def punkt(zustand="schlecht", titel="Keller ist nicht erreichbar", warte=0, **mehr):
    return {"zustand": zustand, "titel": titel, "text": "HTTP 502", "seite": "ueberwachung", "warte": warte, **mehr}


class Attrappe:
    def __init__(self, name):
        self.name, self.fehler, self.hinweis, self.nachrichten = name, None, None, []

    async def sende(self, e, betreff, text, schritt):
        schritt("los")
        if self.fehler:
            raise KanalFehler(self.fehler)
        self.nachrichten.append((betreff, text))
        return self.hinweis


@pytest.fixture
def b(tmp_path):
    def neu():
        x = Benachrichtiger(tmp_path / "b.json", b.e, lies, lambda *a: b.protokoll.append(a[0]), lambda: b.jetzt, b.kanaele)
        b.x = x
        return x

    async def lies():
        return b.lage

    async def warte(sekunden):
        for _ in range(int(sekunden // 15)):
            b.jetzt += 15
            await b.x.runde()
    b = SimpleNamespace(jetzt=1e6, lage={}, protokoll=[], neu=neu, warte=warte,
                        kanaele={"email": Attrappe("E-Mail"), "signal": Attrappe("Signal")},
                        e={"email": {"an": True, "empfaenger": ["a@x"]}, "signal": {"an": False, "empfaenger": ["+49"]},
                           "benachrichtigung": {"behoben": True, "praefix": "RUSH:", "adresse": "https://rush.example.org"}})
    b.mails, b.signale = b.kanaele["email"].nachrichten, b.kanaele["signal"].nachrichten
    neu()
    return b


async def test_problem_und_entwarnung(b):
    b.lage["dienst/keller"] = punkt(zeit=b.jetzt - 600)
    await b.warte(SAMMELN + 30)
    betreff, text = b.mails[0]
    assert betreff == "RUSH: Keller ist nicht erreichbar"
    assert "HTTP 502\nSeit 11 Minuten\nhttps://rush.example.org/#ueberwachung" in text
    await b.warte(4 * PAUSE)
    assert len(b.mails) == 1               # kein zweites Mal, solange es anhält
    b.lage["dienst/keller"] = punkt("gut")
    await b.warte(ABGEKLUNGEN - 30)
    assert len(b.mails) == 1
    await b.warte(SAMMELN + 60)
    assert b.mails[1][0] == "RUSH: Wieder in Ordnung: Keller ist nicht erreichbar" and len(b.mails) == 2


async def test_was_sich_selbst_erledigt_wird_nicht_gemeldet(b):
    b.lage["broker"] = punkt(warte=300)
    await b.warte(240)
    b.lage["broker"] = punkt("gut", warte=300)
    await b.warte(600)
    b.lage["dienst/keller"] = punkt()      # beim Sammeln schon wieder gut
    await b.warte(30)
    b.lage["dienst/keller"] = punkt("gut")
    await b.warte(600)
    assert b.mails == []


async def test_neustart_in_schleife_zaehlt_durchgehend(b):
    for _ in range(8):                     # abgestürzt, startet, abgestürzt ...
        b.lage["motor"] = punkt(warte=300)
        await b.warte(30)
        b.lage["motor"] = punkt("unklar", warte=300)
        await b.warte(30)
    b.lage["motor"] = punkt(warte=300)
    await b.warte(90)
    assert len(b.mails) == 1


async def test_gleichzeitiges_in_einer_nachricht(b):
    b.lage = {"dienst/a": punkt(titel="a ist nicht erreichbar")}
    await b.warte(30)
    b.lage["dienst/b"] = punkt(titel="b ist nicht erreichbar")
    await b.warte(120)
    assert [m[0] for m in b.mails] == ["RUSH: 2 Probleme"] and "a ist nicht" in b.mails[0][1] and "b ist nicht" in b.mails[0][1]


async def test_flattern_meldet_hoechstens_stuendlich(b):
    for _ in range(12):                    # zwei Stunden lang fünf Minuten kaputt, fünf Minuten gut
        b.lage["dienst/a"] = punkt()
        await b.warte(300)
        b.lage["dienst/a"] = punkt("gut")
        await b.warte(300)
    assert sum("Wieder" not in betreff for betreff, _ in b.mails) == 2


async def test_neustart_von_rush_meldet_nichts_doppelt(b):
    b.lage["dienst/a"] = punkt()
    await b.warte(90)
    b.neu()
    b.lage["dienst/a"] = punkt("unklar")
    await b.warte(600)
    b.lage["dienst/a"] = punkt()
    await b.warte(600)
    assert len(b.mails) == 1


async def test_geloeschtes_verschwindet_ohne_entwarnung(b):
    b.lage["skript/a.py"] = punkt()
    await b.warte(90)
    b.lage.clear()
    await b.warte(900)
    assert len(b.mails) == 1 and b.x.gemeldet["skript/a.py"]["stand"] == "zu"


async def test_ohne_entwarnung(b):
    b.e["benachrichtigung"]["behoben"] = False
    b.lage["dienst/a"] = punkt()
    await b.warte(90)
    b.lage["dienst/a"] = punkt("gut")
    await b.warte(900)
    assert len(b.mails) == 1


@pytest.mark.parametrize("praefix,betreff", [("[Haus]", "[Haus] Keller ist nicht erreichbar"), ("", "Keller ist nicht erreichbar")])
async def test_eigenes_praefix(b, praefix, betreff):
    b.e["benachrichtigung"]["praefix"] = praefix
    b.lage["dienst/a"] = punkt()
    await b.warte(90)
    assert b.mails[0][0] == betreff


async def test_versucht_es_weiter_bis_ein_kanal_geht(b):
    b.kanaele["email"].fehler = "Der Postausgangsserver antwortet nicht"
    b.lage["dienst/a"] = punkt()
    await b.warte(600)
    assert b.mails == [] and b.x.stand()["kanaele"][0]["fehler"].startswith("Der Postausgang")
    assert "Neues Problem: Keller" in b.protokoll[0] and "wenn es 1 Minute anhält" in b.protokoll[0]
    assert "fehlgeschlagen" in b.protokoll[1] and "FEHLER: Der Postausgangsserver antwortet nicht" in b.protokoll[1]
    assert "Nächster Versuch in 1 Minute" in b.protokoll[2]
    b.kanaele["email"].fehler = None
    await b.warte(1800)
    assert len(b.mails) == 1 and b.x.stand()["kanaele"][0]["fehler"] is None
    neueste, davor = b.neu().zustellungen["email"][:2]       # übersteht einen Neustart
    assert neueste["ging"] and not davor["ging"] and [s["ok"] for s in davor["ablauf"]] == [True, False]


async def test_ein_kanal_genuegt(b):
    b.e["signal"]["an"], b.kanaele["email"].fehler = True, "kaputt"
    b.lage["dienst/a"] = punkt()
    await b.warte(900)
    assert len(b.signale) == 1 and b.mails == []


async def test_ausgeschaltet(b):
    b.e["email"]["an"] = False
    b.lage["dienst/a"] = punkt()
    await b.warte(900)
    b.e["email"]["an"] = True              # was noch immer kaputt ist, kommt nach dem Einschalten
    assert b.mails == []
    await b.warte(90)
    assert len(b.mails) == 1


# ---- Was als Problem gilt ----

def zustand(**mehr):
    return {"motor": {"zustand": "läuft", "systemfehler": None}, "influx": {"eingerichtet": False, "weitere": []},
            "mqtt": {"eingerichtet": True, "verbunden": True, "fehler": None}, "skripte": [], "wache": [], "server": {},
            "quelle": {"zustand": "ok", "text": ""}, "benachrichtigung": {"kanaele": []}, **mehr}


def test_lage():
    assert probleme(zustand()) == []
    wache = [{"art": "dienst", "name": "wiki", "ziel": "http://wiki/", "alarme": [{"beginn": 5, "ende": None, "grund": "HTTP 502"}]},
             {"art": "geraet", "name": "bad/temperatur", "ziel": "a/b", "alarme": [{"beginn": 1, "ende": 2, "grund": ""}]}]
    s = zustand(wache=wache, skripte=[{"datei": "x.py", "titel": "Licht", "zustand": "fehler", "fehler": {"text": "KeyError"}}],
                quelle={"zustand": "abgelehnt", "text": "Neue Version nicht übernommen"},
                server={"gitea": {"name": "Gitea", "eingerichtet": True}, "github": {"name": "GitHub", "eingerichtet": False}})
    assert [p["titel"] for p in probleme(s)] == [
        "Licht meldet einen Fehler", "wiki ist nicht erreichbar", "RUSH: Neue Version nicht übernommen"]
    assert probleme(s)[1] == {"titel": "wiki ist nicht erreichbar", "text": "http://wiki/, HTTP 502", "seite": "ueberwachung", "zeit": 5}
    assert lage(s)["geraet/bad/temperatur"]["zustand"] == "gut" and lage(s)["server/gitea"]["zustand"] == "unklar"


def test_ohne_broker_gilt_kein_geraet_als_kaputt():
    offen = [{"beginn": 5, "ende": None, "grund": ""}]
    s = zustand(mqtt={"eingerichtet": True, "verbunden": False, "fehler": "weg"},
                wache=[{"art": a, "name": a, "ziel": "", "alarme": offen} for a in ("dienst", "geraet", "gruppe")])
    assert [p["titel"] for p in probleme(s)] == ["Keine Verbindung zum Broker", "dienst ist nicht erreichbar"]


def test_stoerung_fuehrt_zur_passenden_einstellung():
    s = zustand(mqtt={"eingerichtet": True, "verbunden": False, "fehler": "weg"},
                influx={"eingerichtet": True, "fehler": "weg", "weitere": [{"name": "neu", "fehler": "weg"}]},
                benachrichtigung={"kanaele": [{"kanal": "email", "name": "E-Mail", "fehler": "weg"}]})
    assert [p["seite"] for p in probleme(s)] == [
        "einstellungen/mqtt", "einstellungen/influx", "einstellungen/influx/neu", "einstellungen/email"]


# ---- Kanäle ----

async def stelle_zu(*was):
    return (await stelle_zu_mit_text(*was))[0]


MAIL = {"host": "smtp.example.org", "nutzer": "rush@example.org", "passwort": "geheim", "empfaenger": "a@example.org, b@example.org"}
LEER = {"host": "", "passwort": ""}


def test_email_eingaben():
    e = Email.pruefe(MAIL, LEER)
    assert (e["port"], e["absender"], e["empfaenger"]) == (587, "rush@example.org", ["a@example.org", "b@example.org"])
    assert Email.pruefe({**MAIL, "passwort": None}, e)["passwort"] == "geheim"
    with pytest.raises(KanalFehler, match="fehlt das Passwort"):
        Email.pruefe({**MAIL, "passwort": None, "host": "smtp.fremd.org"}, e)
    for falsch in ({"empfaenger": ""}, {"empfaenger": "a@x.org\nBcc: b@x.org"}, {"port": "x"}, {"host": "smtp://x"},
                   {"sicherheit": "keine"}, {"nutzer": "rush"}, {"passwort": ""}):
        with pytest.raises(KanalFehler):
            Email.pruefe({**MAIL, **falsch}, LEER)


def test_signal_eingaben():
    s = Signal.pruefe({"url": "http://signal-api:8080/", "absender": "+49 170 1234567", "empfaenger": "+49-171-1234567, group.QWJj="}, {})
    assert s == {"url": "http://signal-api:8080", "absender": "+491701234567", "empfaenger": ["+491711234567", "group.QWJj="]}
    for falsch in ({"absender": "0170123456"}, {"absender": "group.QWJj="}, {"url": "signal-api"}, {"empfaenger": ""}):
        with pytest.raises(KanalFehler):
            Signal.pruefe({**s, **falsch}, {})


@pytest.fixture
async def signal_api():
    """Antwortet wie POST /v2/send von signal-cli-rest-api"""
    async def sende(anfrage):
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


async def test_signal_senden(signal_api):
    r = await stelle_zu(Signal, signal_api.ziel, "RUSH: Test", "Hallo")
    assert r["ging"] and r["grund"] is None and "201" in r["ablauf"][-1]["text"]
    assert signal_api.anfragen == [{"message": "RUSH: Test\n\nHallo", "number": "+491701234567", "recipients": ["+491711234567"]}]
    signal_api.antwort = ({"error": "Unregistered user"}, 400)
    assert (await stelle_zu(Signal, signal_api.ziel, "a", "b"))["grund"] == "Signal meldet: Unregistered user"
    assert "kein Signal-Container" in (await stelle_zu(Signal, {**signal_api.ziel, "url": "http://127.0.0.1:1"}, "a", "b"))["grund"]


@pytest.fixture
async def postamt():
    """Ein kleiner SMTP-Server ohne Verschlüsselung"""
    async def bediene(r, w):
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


async def test_email_senden(postamt):
    async def sende(**anders):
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


async def test_passwort_steht_nie_im_ablauf(postamt):
    r = await stelle_zu(Email, {**postamt.ziel, "nutzer": "rush", "passwort": "geheim"}, "x", "y")
    assert not r["ging"] and "535 falsch: ***" in r["grund"] and "geheim" not in str(r)
