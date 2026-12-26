import asyncio
from types import SimpleNamespace

import pytest

from haus.ueberwachung import DienstWaechter, GeraeteWaechter, Lebenszeichen, pruefe
from haus.vereinheitlichen import Vereinheitlichen

BAD = {"von": "tele/bad/SENSOR", "feld": "AM2301.Temperature", "nach": "haus/bad/temperatur", "typ": "zahl",
       "stumm_nach": 3600}
STATUS = "haus/ueberwachung/geraet/bad/temperatur"


async def test_verschiedene_formate_ein_ergebnis(broker):
    Vereinheitlichen([BAD, {"von": "alt/kueche", "nach": "haus/kueche/temperatur", "typ": "zahl"}], [])
    await broker.empfange("tele/bad/SENSOR", '{"AM2301":{"Temperature":21.5}}')
    await broker.empfange("alt/kueche", "19,5 °C")
    assert broker.werte("haus/bad/temperatur") == [21.5]
    assert broker.werte("haus/kueche/temperatur") == [19.5]


async def test_unbrauchbares_wird_verworfen(broker):
    Vereinheitlichen([BAD], [])
    await broker.empfange("tele/bad/SENSOR", '{"Time":"12:00"}')
    await broker.empfange("tele/bad/SENSOR", '{"AM2301":{"Temperature":"defekt"}}')
    assert broker.werte("haus/bad/temperatur") == []


async def test_befehl(broker):
    Vereinheitlichen([], [{"von": "haus/flur/licht/set", "nach": "z/flur/set", "werte": {"ON": {"state": "ON"}}}])
    await broker.empfange("haus/flur/licht/set", "ON")
    await broker.empfange("haus/flur/licht/set", "BLAU")
    assert [str(w).replace(" ", "") for w in broker.werte("z/flur/set")] == ['{"state":"ON"}']


async def test_stummes_geraet(broker):
    GeraeteWaechter([BAD])
    await broker.empfange("tele/bad/SENSOR", '{"AM2301":{"Temperature":21.5}}')
    await broker.warte(3599)
    assert broker.werte(STATUS) == ["ok"]
    await broker.empfange("tele/bad/SENSOR", '{"Time":"12:00"}')   # ohne Messwert zählt nicht
    await broker.warte(2)
    assert broker.werte(STATUS) == ["ok", "gestört"]
    await broker.empfange("tele/bad/SENSOR", '{"AM2301":{"Temperature":21.5}}')
    assert broker.werte(STATUS) == ["ok", "gestört", "ok"]


async def test_geraet_meldet_sich_nie(broker):
    GeraeteWaechter([BAD])
    await broker.warte(3601)
    assert broker.werte(STATUS) == ["gestört"]


async def test_dienst_erst_nach_drei_fehlern(broker):
    antwort = {"grund": None}

    async def pruefer(_dienst):
        return antwort["grund"]
    DienstWaechter([{"name": "gitea", "http": "https://x"}], pruefer)
    status = "haus/ueberwachung/dienst/gitea"
    await broker.warte(6)
    assert broker.werte(status) == ["ok"]
    antwort["grund"] = "HTTP 502"
    await broker.warte(120)
    assert broker.werte(status) == ["ok"]
    await broker.warte(60)
    assert broker.werte(status) == ["ok", "gestört"]
    antwort["grund"] = None
    await broker.warte(60)
    assert broker.werte(status) == ["ok", "gestört", "ok"]


async def test_lebenszeichen(broker):
    Lebenszeichen()
    await broker.warte(125)
    assert len(broker.werte("haus/ueberwachung/lebenszeichen")) == 3


async def test_pruefe_tcp():
    server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    assert await pruefe({"tcp": f"127.0.0.1:{port}"}) is None
    server.close()
    await server.wait_closed()
    assert "Refused" in await pruefe({"tcp": f"127.0.0.1:{port}"})


@pytest.mark.parametrize("status,ok", [(200, True), (401, True), (404, False), (502, False)])
async def test_pruefe_http(status, ok):
    async def antworte(leser, schreiber):
        await leser.readuntil(b"\r\n\r\n")
        schreiber.write(f"HTTP/1.1 {status} X\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
        await schreiber.drain()
        schreiber.close()
    async with await asyncio.start_server(antworte, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        assert await pruefe({"http": f"http://127.0.0.1:{port}/"}) == (None if ok else f"HTTP {status}")


async def test_fristen_werden_gemeldet(broker, monkeypatch):
    gemeldet = []
    monkeypatch.setattr("haus.ueberwachung.melde", lambda art, daten: gemeldet.append((art, daten)))

    async def pruefer(_dienst):
        return "HTTP 502"
    DienstWaechter([{"name": "gitea", "http": "https://x"}], pruefer)
    await broker.warte(70)
    assert [d["fehler"] for art, d in gemeldet if art == "dienst"] == [1, 2]
    await broker.warte(60)
    assert [d for art, d in gemeldet if art == "alarm"] == [{"pfad": "dienst/gitea", "gestoert": True, "grund": "HTTP 502"}]
    gemeldet.clear()
    GeraeteWaechter([BAD])
    monkeypatch.setattr("haus.ueberwachung.time", SimpleNamespace(time=lambda: 2e9))
    await broker.empfange("tele/bad/SENSOR", '{"AM2301":{}}')          # unbrauchbar, Frist läuft weiter
    assert len(gemeldet) == 1
    await broker.empfange("tele/bad/SENSOR", '{"AM2301":{"Temperature":21.5}}')
    assert [m for m in gemeldet[1:] if m[0] == "geraet"] == [("geraet", {"name": "bad/temperatur", "zeit": 2e9})]
