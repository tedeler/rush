"""Geräte und Dienste überwacht die Zentrale, unabhängig von den Skripten."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiomqtt import Message, Topic

from zentrale.alarme import Alarme
from zentrale.ueberwachung import Ueberwachung, pruefe

WERTE = """werte:
  - {von: tele/bad/SENSOR, feld: AM2301.Temperature, nach: haus/bad/temperatur, typ: zahl, stumm_nach: 3600,
     beispiele: [{roh: '{"AM2301":{"Temperature":21.5}}', wert: 21.5}]}
"""
GUT, STATUS = '{"AM2301":{"Temperature":21.5}}', "haus/ueberwachung/geraet/bad/temperatur"


@pytest.fixture
def u(tmp_path: Path) -> SimpleNamespace:
    s = SimpleNamespace(jetzt=1e9, grund=None, gesendet=[], zeilen=[], geprueft=0)

    async def sende(topic: str, text: str, behalten: bool = False) -> None:
        assert behalten
        s.gesendet.append((topic, text))

    async def pruefer(_dienst: dict[str, str]) -> str | None:
        s.geprueft += 1
        return s.grund
    s.b = SimpleNamespace(verbunden=True, verbunden_seit=1e9, sende=sende)
    s.e = {"mqtt": {"nur_lesen": False}}
    s.alarme = Alarme(tmp_path / "alarme.json", lambda *a: pytest.fail(str(a)), lambda: s.jetzt)
    s.x = Ueberwachung(SimpleNamespace(dazu=lambda *a, **k: s.zeilen.append(a)), s.e, s.b, s.alarme, tmp_path, pruefer, lambda: s.jetzt)

    def tabelle(name: str, text: str) -> None:
        (tmp_path / name).write_text(text, "utf-8")

    async def warte(sekunden: int, takt: int = 1) -> None:
        for _ in range(int(sekunden / takt)):
            s.jetzt += takt
            await s.x.runde()
            if s.x._pruefungen:
                await asyncio.gather(*s.x._pruefungen)
        await s.x.runde()
    s.tabelle, s.warte = tabelle, warte
    s.empfange = lambda topic, text: s.x.nachricht(Message(Topic(topic), text.encode(), 0, False, 0, None))
    s.werte = lambda topic: [t for n, t in s.gesendet if n == topic]
    tabelle("topics.yml", WERTE)
    tabelle("dienste.yml", "dienste: []\n")
    return s


async def test_stummes_geraet(u: SimpleNamespace) -> None:
    await u.warte(1)
    u.empfange("tele/bad/SENSOR", GUT)
    await u.warte(3599, 59)
    assert u.werte(STATUS) == ["ok"]
    u.empfange("tele/bad/SENSOR", '{"Time":"12:00"}')   # ohne Messwert zählt nicht
    await u.warte(2)
    assert u.werte(STATUS) == ["ok", "gestört"]
    assert u.zeilen == [("WARNING", "ueberwachung", "bad/temperatur: gestört (seit 3600 s kein Wert)")]
    u.empfange("tele/bad/SENSOR", GUT)
    await u.warte(1)
    assert u.werte(STATUS) == ["ok", "gestört", "ok"]
    assert [bool(a["ende"]) for a in u.alarme.stand("geraet/bad/temperatur")["alarme"]] == [True]


async def test_sensor_in_home_assistant_bleibt_wie_bisher(u: SimpleNamespace) -> None:
    await u.warte(1)
    config = dict(u.gesendet)["homeassistant/binary_sensor/habapp_geraet_bad_temperatur/config"]
    assert json.loads(config) == {
        "name": "bad temperatur", "unique_id": "habapp_geraet_bad_temperatur", "state_topic": STATUS,
        "payload_on": "gestört", "payload_off": "ok", "device_class": "problem",
        "device": {"identifiers": ["habapp_ueberwachung"], "name": "Überwachung"}}


async def test_geraet_meldet_sich_nie(u: SimpleNamespace) -> None:
    await u.warte(3720, 60)
    assert u.werte(STATUS) == ["gestört"]


async def test_ohne_broker_ist_kein_geraet_schuld(u: SimpleNamespace) -> None:
    await u.warte(1)
    u.empfange("tele/bad/SENSOR", GUT)
    u.b.verbunden = False
    await u.warte(7200, 60)
    u.b.verbunden, u.b.verbunden_seit = True, u.jetzt
    await u.warte(3600, 60)
    assert u.werte(STATUS) == ["ok"]            # nach der Trennung noch einmal gemeldet, mit der vollen Frist
    await u.warte(60)
    assert u.werte(STATUS) == ["ok", "gestört"]


async def test_nur_zuhoeren_sendet_nichts(u: SimpleNamespace) -> None:
    u.e["mqtt"]["nur_lesen"] = True
    await u.warte(3720, 60)
    assert u.gesendet == [] and u.x.geraete["bad/temperatur"]["zustand"] == "gestört"


async def test_dienst_erst_nach_drei_fehlern(u: SimpleNamespace) -> None:
    u.tabelle("dienste.yml", "dienste: [{name: gitea, http: 'https://x'}]\n")
    status = "haus/ueberwachung/dienst/gitea"
    await u.warte(7)
    assert u.werte(status) == ["ok"] and u.geprueft == 1
    u.grund = "HTTP 502"
    await u.warte(120)
    assert u.werte(status) == ["ok"] and u.x.dienste["gitea"]["fehler"] == 2
    await u.warte(60)
    assert u.werte(status) == ["ok", "gestört"] and u.alarme.stand("dienst/gitea")["alarme"][0]["grund"] == "HTTP 502"
    u.grund = None
    await u.warte(60)
    assert u.werte(status) == ["ok", "gestört", "ok"]


async def test_neue_tabelle_behaelt_den_stand(u: SimpleNamespace) -> None:
    await u.warte(1)
    u.empfange("tele/bad/SENSOR", GUT)
    await u.warte(3000, 60)
    u.tabelle("topics.yml", WERTE.replace("3600", "3100"))
    await u.warte(60)
    assert u.x.geraete["bad/temperatur"]["zustand"] == "ok"
    await u.warte(60)
    assert u.x.geraete["bad/temperatur"]["zustand"] == "gestört"
    u.tabelle("topics.yml", "werte: 5\n")       # eine kaputte Tabelle lässt die bisherige gelten
    with pytest.raises(ValueError, match="Liste"):
        await u.x.runde()
    await u.x.runde()
    assert list(u.x.geraete) == ["bad/temperatur"]
    u.tabelle("topics.yml", "werte: []\n")
    await u.x.runde()
    u.empfange("tele/bad/SENSOR", GUT)
    assert u.x.geraete == {}


async def test_pruefe_tcp() -> None:
    server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    assert await pruefe({"tcp": f"127.0.0.1:{port}"}) is None
    server.close()
    await server.wait_closed()
    assert "Refused" in await pruefe({"tcp": f"127.0.0.1:{port}"})


@pytest.mark.parametrize("status,ok", [(200, True), (401, True), (404, False), (502, False)])
async def test_pruefe_http(status: int, ok: bool) -> None:
    async def antworte(leser: asyncio.StreamReader, schreiber: asyncio.StreamWriter) -> None:
        await leser.readuntil(b"\r\n\r\n")
        schreiber.write(f"HTTP/1.1 {status} X\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
        await schreiber.drain()
        schreiber.close()
    async with await asyncio.start_server(antworte, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        assert await pruefe({"http": f"http://127.0.0.1:{port}/"}) == (None if ok else f"HTTP {status}")
