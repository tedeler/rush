"""KI-Hilfe: Es geht nichts Privates hinaus, und verschickt wird genau das Gezeigte."""
import ast
import json
from pathlib import Path

import pytest
from aiohttp import web

from zentrale import ki
from zentrale.platzhalter import NichtLesbar, Platzhalter

VORLAGEN = Path(__file__).parents[2] / "zentrale/vorlagen"
GEHEIM = "sk-ant-nur-fuer-tests"
SKRIPT = '''"""Fensterwarnung für Mustermann

Meldet sich bei Erika."""
import datetime

from haus.regel import Regel

SENSOR = "haus/gaestebad/fenster"   # hinter dem Schrank
STANDORT = 48.13743


class Mustermannfenster(Regel):
    def start(self):
        self.erika_wach = True
        self.wenn(SENSOR, self.melde_erika, gleich="offen", einmal=True)
        self.influx("Klima", {"raum": "gaestebad"}, {"Temperatur": 21.5})

    def melde_erika(self, wert):
        name_der_katze = f"haus/{wert}/minka/set"
        self.sende(name_der_katze, 'Hallo Erika, Tür \\'auf\\'')
        self.log.info(f"Um {datetime.datetime.now():%H:%M} bei Mustermann")


Mustermannfenster()
'''
PRIVAT = ["mustermann", "erika", "gaestebad", "fenster", "schrank", "48.13", "minka", "katze", "klima", "raum", "temperatur", "offen"]


class Einstellungen(dict):
    @property
    def daten(self):
        return self


@pytest.fixture
def einstellungen():
    return Einstellungen(ki={"token": GEHEIM, "modell": "claude-opus-5-6"}, mqtt={"host": "broker.example.org", "nutzer": "max"},
                         git={"gitea": {"url": "https://git.example.org/a/b.git", "token": "geheimes-token"}})


def test_nichts_privates_im_quelltext():
    p = Platzhalter()
    sauber = p.code(SKRIPT)
    assert [w for w in PRIVAT if w in sauber.lower()] == []
    assert "self.wenn(" in sauber and "gleich=" in sauber and "/set" in sauber and "datetime.datetime.now()" in sauber
    ast.parse(sauber)
    assert p.zurueck(sauber) == SKRIPT


def test_vorlagen_kommen_unveraendert_zurueck():
    for datei in VORLAGEN.glob("*.py"):
        p, quelle = Platzhalter(), datei.read_text("utf-8")
        sauber = p.code(quelle)
        ast.parse(sauber)
        assert ast.dump(ast.parse(p.zurueck(sauber))) == ast.dump(ast.parse(quelle)), datei.name


def test_frage_ohne_bekannte_namen_und_topics():
    p = Platzhalter()
    p.code(SKRIPT)
    frage = p.frage("Warum meldet melde_erika das Gaestebad nicht an haus/keller/pumpe/set?")
    assert not {"erika", "keller", "pumpe", "gaestebad"} & set(frage.lower().replace("/", " ").replace("_", " ").split())
    assert p.zurueck(frage).endswith("an haus/keller/pumpe/set?")


def test_unlesbares_geht_nicht_hinaus(einstellungen):
    for kaputt in ("def f(:\n", 'x = "offen', "x = (1,\n"):
        with pytest.raises(NichtLesbar):
            ki.Ki(einstellungen).vorschau(kaputt, "", "Was ist falsch?")


def test_einstellungen_verschwinden_auch_aus_der_frage(einstellungen):
    v = ki.Ki(einstellungen).vorschau("", "", f"Mein Broker broker.example.org mit {GEHEIM} und geheimes-token geht nicht")
    assert not any(g in v["gesendet"] for g in ("broker.example.org", GEHEIM, "geheimes-token"))


@pytest.fixture
async def anthropic(monkeypatch):
    """Spricht wie die API von Anthropic, soweit RUSH sie braucht"""
    pfad = {"anfragen": [], "status": 200, "stop": "end_turn", "antwort": {"erklaerung": "Gut.", "skript": None, "test": None}}

    async def nachricht(anfrage):
        pfad["anfragen"].append((dict(anfrage.headers), await anfrage.json()))
        if pfad["status"] != 200:
            return web.json_response({"type": "error", "error": {"type": "x", "message": "nein"}}, status=pfad["status"])
        strom = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await strom.prepare(anfrage)
        for e in (
                {"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
                                                      "content": [], "stop_reason": None, "stop_sequence": None,
                                                      "usage": {"input_tokens": 1, "output_tokens": 1}}},
                {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": json.dumps(pfad["antwort"])}},
                {"type": "content_block_stop", "index": 0},
                {"type": "message_delta", "delta": {"stop_reason": pfad["stop"], "stop_sequence": None}, "usage": {"output_tokens": 5}},
                {"type": "message_stop"}):
            await strom.write(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode())
        return strom

    async def modell(anfrage):
        if anfrage.headers["Authorization"] != f"Bearer {GEHEIM}":
            return web.json_response({"type": "error", "error": {"type": "authentication_error", "message": "x"}}, status=401)
        return web.json_response({"id": anfrage.match_info["id"], "type": "model", "display_name": "x",
                                  "created_at": "2026-01-01T00:00:00Z"})
    app = web.Application()
    app.add_routes([web.post("/v1/messages", nachricht), web.get("/v1/models/{id}", modell)])
    laeufer = web.AppRunner(app)
    await laeufer.setup()
    ort = web.TCPSite(laeufer, "127.0.0.1", 0)
    await ort.start()
    monkeypatch.setattr(ki, "ADRESSE", f"http://127.0.0.1:{laeufer.addresses[0][1]}")
    yield pfad
    await laeufer.cleanup()


async def test_verschickt_wird_genau_die_vorschau(einstellungen, anthropic):
    k = ki.Ki(einstellungen)
    v = k.vorschau(SKRIPT, "", "Nur nachts")
    assert anthropic["anfragen"] == []
    anthropic["antwort"]["skript"] = v["gesendet"].split("<skript>\n")[1].split("</skript>")[0].replace("einmal=True", "einmal=False")
    antwort = await k.sende(v["kennung"])
    assert antwort == {"erklaerung": "Gut.", "skript": SKRIPT.replace("einmal=True", "einmal=False"), "test": None}
    [(_, daten)] = anthropic["anfragen"]
    assert daten["messages"] == [{"role": "user", "content": v["gesendet"]}] and daten["system"] == v["anleitung"]
    assert set(daten) == {"model", "max_tokens", "system", "messages", "output_config", "fallbacks", "stream"}
    with pytest.raises(ki.KiFehler, match="abgelaufen"):
        await k.sende(v["kennung"])


@pytest.mark.parametrize("status, stop, meldung", [
    (401, "", "Schlüssel nicht an"), (200, "refusal", "abgelehnt"), (200, "max_tokens", "zu lang"), (400, "", "Fehler 400")])
async def test_fehler_in_klartext(einstellungen, anthropic, status, stop, meldung):
    k = ki.Ki(einstellungen)
    anthropic.update(status=status, stop=stop)
    with pytest.raises(ki.KiFehler, match=meldung) as fehler:
        await k.sende(k.vorschau("", "", "Hallo")["kennung"])
    assert GEHEIM not in str(fehler.value)


async def test_schluessel_pruefen(anthropic):
    assert await ki.teste(GEHEIM, "claude-opus-5-6") is None
    assert await ki.teste("falsch", "claude-opus-5-6") == "Anthropic nimmt den Schlüssel nicht an."


def test_anleitung_nennt_alle_befehle():
    text = ki.anleitung()
    assert "self.befehl(topic, wert, bestaetigung" in text and "self.start(" not in text
