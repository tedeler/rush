"""Topic-Gruppen, Neustart des Brokers und der Helfer neustart.py."""
import asyncio
import json
import os
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from haus import tabellen
from zentrale import waechter
from zentrale.mqtt import Beobachter
from zentrale.waechter import PAUSE, Waechter, rufe

WURZEL = Path(__file__).parents[2]
TABELLE = """gruppen:
  - {name: shelly, topic: 'shelly/#', stumm_nach: 60, neustart: true}
  - {name: zaehler, topic: 'zaehler/#', stumm_nach: 3600}
"""


@pytest.fixture
def w(monkeypatch):
    zeit = SimpleNamespace(jetzt=1000.0)
    gesendet, rufe_ = [], []

    async def sende(topic, text, behalten=False):
        gesendet.append((topic, text))

    async def ruf(n, methode="GET"):
        rufe_.append(zeit.jetzt)
        return w.antwort

    async def lies():
        return TABELLE
    monkeypatch.setattr(waechter, "rufe", ruf)
    b = SimpleNamespace(gruppen={}, verbunden=True, verbunden_seit=1000.0, sende=sende, beobachte=lambda f: None)
    e = {"mqtt": {"host": "x", "nur_lesen": False}, "neustart": {"an": True}}
    w = Waechter(SimpleNamespace(dazu=lambda *a: None), e, b, lies, lambda: zeit.jetzt)
    w.gesendet, w.rufe, w.antwort, w.b, w.e = gesendet, rufe_, None, b, e

    async def warte(sekunden, lebt=()):
        for _ in range(int(sekunden // 5)):
            zeit.jetzt += 5
            for topic in lebt:
                b.gruppen[topic] = zeit.jetzt
            await w.runde()
    w.warte = warte
    return w


def werte(w, name):
    return [t for topic, t in w.gesendet if topic == f"haus/ueberwachung/gruppe/{name}"]


async def test_funkstille_startet_den_broker_neu(w):
    await w.warte(120, ["shelly/#", "zaehler/#"])
    assert werte(w, "shelly") == ["ok"] and w.rufe == []
    await w.warte(60)
    assert w.rufe == []
    await w.warte(10)
    assert werte(w, "shelly") == ["ok", "gestört"] and len(w.rufe) == 1
    # Hilft es nicht, werden die Abstände länger
    await w.warte(PAUSE * 7 + 60, ["zaehler/#"])
    assert [round((b - a) / PAUSE) for a, b in zip(w.rufe, w.rufe[1:])] == [1, 2, 4]
    await w.warte(10, ["shelly/#", "zaehler/#"])
    assert werte(w, "shelly") == ["ok", "gestört", "ok"] and w.neustart["pause"] == PAUSE


async def test_gruppe_ohne_neustart_meldet_nur(w):
    await w.warte(3700, ["shelly/#"])
    assert werte(w, "zaehler") == ["gestört"] and w.rufe == []


async def test_broker_weg(w):
    w.b.verbunden = False
    await w.warte(60)
    assert w.rufe == []
    await w.warte(10)
    assert len(w.rufe) == 1


async def test_nach_dem_neustart_zaehlt_die_zeit_neu(w):
    await w.warte(65)
    assert len(w.rufe) == 1
    w.b.verbunden_seit = 1065.0
    await w.warte(55)
    assert w.grund(1120.0) is not None      # bleibt gestört, bis wirklich etwas ankommt
    await w.warte(5, ["shelly/#"])
    assert w.grund(1125.0) is None


async def test_nur_zuhoeren_und_abgeschaltet(w):
    w.e["mqtt"]["nur_lesen"] = True
    await w.warte(200)
    w.e["mqtt"]["nur_lesen"], w.e["neustart"]["an"] = False, False
    await w.warte(50)
    assert w.rufe == [] and w.stand["shelly"]["zustand"] == "gestört"


async def test_fehlgeschlagener_neustart_wird_wiederholt(w):
    w.antwort = "Der Helfer antwortet nicht"
    await w.warte(130)
    assert len(w.rufe) == 2 and w.neustart["letzter"] is None


@pytest.mark.parametrize("gruppe,meldung", [
    ("{name: a, topic: 'a/#/b', stumm_nach: 5}", "steht nur am Ende"),
    ("{name: a, topic: 'a', stumm_nach: 0}", "positive"),
    ("{name: a b, topic: 'a', stumm_nach: 5}", "Name nur"),
    ("{name: a, topic: 'a', stumm_nach: 5, neustart: ja}", "true oder false"),
])
def test_tabelle(tmp_path, gruppe, meldung):
    (tmp_path / "d.yml").write_text(f"gruppen: [{gruppe}]", "utf-8")
    with pytest.raises(tabellen.TabellenFehler, match=meldung):
        tabellen.dienste(tmp_path / "d.yml")


async def test_helfer(tmp_path):
    """Echter Helfer, nachgestellte Docker-Schnittstelle."""
    anfragen = []

    async def docker(leser, schreiber):
        anfragen.append((await leser.readuntil(b"\r\n\r\n")).split(b"\r\n")[0].decode())
        text = json.dumps({"State": {"Running": True}}).encode() if anfragen[-1].startswith("GET") else b""
        code = "200 OK" if text else "204 No Content"
        schreiber.write(f"HTTP/1.1 {code}\r\nContent-Length: {len(text)}\r\n\r\n".encode() + text)
        await schreiber.drain()
        schreiber.close()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    async with await asyncio.start_unix_server(docker, tmp_path / "d.sock"):
        helfer = await asyncio.create_subprocess_exec(sys.executable, WURZEL / "neustart.py", env={
            "PATH": os.environ["PATH"], "CONTAINER": "mosquitto", "SCHLUESSEL": "k" * 32, "PORT": str(port),
            "DOCKER_SOCKET": str(tmp_path / "d.sock")})
        try:
            n = {"url": f"http://127.0.0.1:{port}", "schluessel": "k" * 32}
            for _ in range(50):
                if (grund := await rufe(n)) is None:
                    break
                await asyncio.sleep(0.1)
            assert grund is None
            assert await rufe(n, "POST") is None
            assert anfragen == ["GET /containers/mosquitto/json HTTP/1.1",
                                "POST /containers/mosquitto/restart?t=10 HTTP/1.1"]
            assert await rufe({**n, "schluessel": "falsch"}, "POST") == "Der Schlüssel stimmt nicht"
            assert len(anfragen) == 2
        finally:
            helfer.terminate()
            await helfer.wait()


@pytest.mark.parametrize("suche, treffer", [
    ("shelly/status/#", ["shelly/status/a"]), ("+/status/a", ["shelly/status/a"]), ("#", None),
    ("status 21", ["shelly/status/a"]), ("tele/bad", ["tele/bad/SENSOR"]), ("tele/#/x", [])])
async def test_live_filter(suche, treffer):
    e = {"mqtt": {"host": "", "nur_lesen": False}}
    b = Beobachter(SimpleNamespace(dazu=lambda *a: None), e)
    for nr, (topic, roh) in enumerate([("shelly/status/a", b"21"), ("tele/bad/SENSOR", b"5")], 1):
        b.verlauf.append((nr, 1.0, topic, roh, len(roh), False))
    gefunden = [n["topic"] for n in b.nachrichten(0, suche)["nachrichten"]]
    assert gefunden == (["shelly/status/a", "tele/bad/SENSOR"] if treffer is None else treffer)
