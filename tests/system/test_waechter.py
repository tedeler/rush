"""Topic-Gruppen, Neustart des Brokers und der Helfer neustart.py."""
import asyncio
import json
import os
import socket
import sys
from collections.abc import Sequence
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from haus import tabellen
from zentrale import waechter
from zentrale.alarme import JE_EINTRAG, Alarme
from zentrale.mqtt import Beobachter
from zentrale.ruhe import Ruhe
from zentrale.stoerungen import Stoerungen
from zentrale.waechter import PAUSE, Waechter, rufe

WURZEL = Path(__file__).parents[2]
TABELLE = """gruppen:
  - {name: shelly, topic: 'shelly/#', stumm_nach: 60, neustart: true}
  - {name: zaehler, topic: 'zaehler/#', stumm_nach: 3600}
"""


@pytest.fixture
def w(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:       # Waechter mit Zusätzen: warte, zeilen, gesendet ...
    w: Any
    zeit = SimpleNamespace(jetzt=1000.0)
    gesendet, rufe_ = [], []

    async def sende(topic: str, text: str, behalten: bool = False) -> None:
        gesendet.append((topic, text))

    async def ruf(n: dict[str, bool], methode: str = "GET") -> str | None:
        rufe_.append(zeit.jetzt)
        return w.antwort

    async def lies() -> str:
        return TABELLE
    monkeypatch.setattr(waechter, "rufe", ruf)
    b = SimpleNamespace(gruppen={}, verbunden=True, verbunden_seit=1000.0, sende=sende, beobachte=lambda f: None)
    e = {"mqtt": {"host": "x", "nur_lesen": False}, "neustart": {"an": True}}
    protokoll: Any = SimpleNamespace(dazu=lambda *a, **k: w.zeilen.append((*a, k.get("problem"))))
    alarme = Alarme(tmp_path / "alarme.json", lambda *a: pytest.fail(str(a)), lambda: zeit.jetzt)
    ruhe = Ruhe(tmp_path / "stumm.json", lambda *a: None, lambda: zeit.jetzt)
    w = Waechter(protokoll, e, b, lies, Stoerungen(protokoll, alarme, ruhe), lambda: zeit.jetzt)
    w.zeilen, w.ruhe = [], ruhe
    w.gesendet, w.rufe, w.antwort, w.b, w.e = gesendet, rufe_, None, b, e

    async def warte(sekunden: int, lebt: Sequence[str] = ()) -> None:
        for _ in range(int(sekunden // 5)):
            zeit.jetzt += 5
            for topic in lebt:
                b.gruppen[topic] = zeit.jetzt
            await w.runde()
    w.warte = warte
    return w


def werte(w: Any, name: str) -> list[str]:
    return [t for topic, t in w.gesendet if topic == f"haus/ueberwachung/gruppe/{name}"]


async def test_funkstille_startet_den_broker_neu(w: Any) -> None:
    await w.warte(120, ["shelly/#", "zaehler/#"])
    assert werte(w, "shelly") == ["ok"] and w.rufe == []
    await w.warte(60)
    assert w.rufe == []
    await w.warte(10)
    assert werte(w, "shelly") == ["ok", "gestört"] and len(w.rufe) == 1
    # Hilft es nicht, werden die Abstände länger
    await w.warte(PAUSE * 7 + 60, ["zaehler/#"])
    assert [round((b - a) / PAUSE) for a, b in pairwise(w.rufe)] == [1, 2, 4]
    await w.warte(10, ["shelly/#", "zaehler/#"])
    assert werte(w, "shelly") == ["ok", "gestört", "ok"] and w.neustart["pause"] == PAUSE


async def test_gruppe_ohne_neustart_meldet_nur(w: Any) -> None:
    await w.warte(3700, ["shelly/#"])
    assert werte(w, "zaehler") == ["gestört"] and w.rufe == []
    assert w.zeilen == [("ERROR", "ueberwachung", "zaehler: meldet sich nicht (3600 s keine Nachricht)", "gruppe/zaehler")]


async def test_ohne_eingerichteten_neustart_kommt_der_ausfall_sofort(w: Any) -> None:
    w.e["neustart"]["an"] = False
    await w.warte(70, ["zaehler/#"])
    assert [z[0] for z in w.zeilen] == ["ERROR"]


async def test_broker_weg(w: Any) -> None:
    w.b.verbunden = False
    await w.warte(60)
    assert w.rufe == []
    await w.warte(10)
    assert len(w.rufe) == 1


async def test_nach_dem_neustart_zaehlt_die_zeit_neu(w: Any) -> None:
    await w.warte(65)
    assert len(w.rufe) == 1
    w.b.verbunden_seit = 1065.0
    await w.warte(55)
    assert w.grund(1120.0) is not None      # bleibt gestört, bis wirklich etwas ankommt
    await w.warte(5, ["shelly/#"])
    assert w.grund(1125.0) is None


async def test_topic_bleibt_trotz_neustart_aus(w: Any) -> None:
    def fehler() -> list[tuple[str, str]]:
        return [(text, problem) for stufe, _, text, problem in w.zeilen if stufe == "ERROR"]
    await w.warte(65, ["zaehler/#"])
    assert len(w.rufe) == 1
    w.b.verbunden_seit = 1070.0
    await w.warte(50, ["zaehler/#"])
    assert fehler() == []
    await w.warte(1000, ["zaehler/#"])     # auch ein zweiter Neustart meldet es nicht noch einmal
    assert len(w.rufe) == 2
    assert fehler() == [("shelly: auch nach dem Neustart des Brokers kommt nichts unter shelly/#", "gruppe/shelly")]
    await w.warte(5, ["shelly/#", "zaehler/#"])
    assert w.zeilen[-1][0] == "INFO" and w.zeilen[-1][-1] == "gruppe/shelly"


async def test_broker_bleibt_trotz_neustart_weg(w: Any) -> None:
    w.b.verbunden = False
    await w.warte(150)
    assert len(w.rufe) == 1 and not [x for x in w.zeilen if x[0] == "ERROR"]
    await w.warte(200)
    assert [x[2:] for x in w.zeilen if x[0] == "ERROR"] == [("Auch nach dem Neustart keine Verbindung zum Broker", "broker")]


async def test_nur_zuhoeren_und_abgeschaltet(w: Any) -> None:
    w.e["mqtt"]["nur_lesen"] = True
    await w.warte(200)
    w.e["mqtt"]["nur_lesen"], w.e["neustart"]["an"] = False, False
    await w.warte(50)
    assert w.rufe == [] and w.stand["shelly"]["zustand"] == "gestört"


async def test_fehlgeschlagener_neustart_wird_wiederholt(w: Any) -> None:
    w.antwort = "Der Helfer antwortet nicht"
    await w.warte(130)
    assert len(w.rufe) == 2 and w.neustart["letzter"] is None


@pytest.mark.parametrize("gruppe,meldung", [
    ("{name: a, topic: 'a/#/b', stumm_nach: 5}", "steht nur am Ende"),
    ("{name: a, topic: 'a', stumm_nach: 0}", "positive"),
    ("{name: a b, topic: 'a', stumm_nach: 5}", "Name nur"),
    ("{name: a, topic: 'a', stumm_nach: 5, neustart: ja}", "true oder false"),
])
def test_tabelle(tmp_path: Path, gruppe: str, meldung: str) -> None:
    (tmp_path / "d.yml").write_text(f"gruppen: [{gruppe}]", "utf-8")
    with pytest.raises(tabellen.TabellenFehler, match=meldung):
        tabellen.dienste(tmp_path / "d.yml")


async def test_helfer(tmp_path: Path) -> None:
    """Echter Helfer, nachgestellte Docker-Schnittstelle."""
    anfragen = []

    async def docker(leser: asyncio.StreamReader, schreiber: asyncio.StreamWriter) -> None:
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
            grund: str | None = "noch nicht gefragt"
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
async def test_live_filter(suche: str, treffer: list[str] | None) -> None:
    e = {"mqtt": {"host": "", "nur_lesen": False}}
    b = Beobachter(SimpleNamespace(dazu=lambda *a, **k: None), e)
    for nr, (topic, roh) in enumerate([("shelly/status/a", b"21"), ("tele/bad/SENSOR", b"5")], 1):
        b.verlauf.append((nr, 1.0, topic, roh, len(roh), False))
    gefunden = [n["topic"] for n in b.nachrichten(0, suche)["nachrichten"]]
    assert gefunden == (["shelly/status/a", "tele/bad/SENSOR"] if treffer is None else treffer)


def test_alarme_zaehlen_nur_wechsel(tmp_path: Path) -> None:
    zeit = SimpleNamespace(jetzt=1e9)

    def neu() -> Alarme:
        return Alarme(tmp_path / "alarme.json", lambda *a: pytest.fail(str(a)), lambda: zeit.jetzt)

    a = neu()
    a.setze("dienst/gitea", False)
    assert a.stand("dienst/gitea") == {"anzahl": 0, "alarme": [], "beginne": []}
    a.setze("dienst/gitea", True, "HTTP 502")
    zeit.jetzt += 60
    a = neu()                                      # Neustart während der Störung: kein zweiter Alarm
    a.setze("dienst/gitea", True, "HTTP 503")
    a.setze("dienst/gitea", False)
    a.setze("dienst/gitea", False)
    assert neu().stand("dienst/gitea") == {
        "anzahl": 1, "alarme": [{"beginn": 1e9, "ende": 1e9 + 60, "grund": "HTTP 502"}], "beginne": [1e9]}
    for _ in range(JE_EINTRAG + 5):
        zeit.jetzt += 10
        a.setze("dienst/gitea", True)
        a.setze("dienst/gitea", False)
    stand = a.stand("dienst/gitea")
    assert stand["anzahl"] == JE_EINTRAG and len(stand["alarme"]) == 20 and stand["alarme"][0]["beginn"] == zeit.jetzt
    zeit.jetzt += 366 * 86400
    assert a.stand("dienst/gitea")["anzahl"] == 0


def test_alarme_zuruecksetzen(tmp_path: Path) -> None:
    zeit = SimpleNamespace(jetzt=1e9)

    def neu() -> Alarme:
        return Alarme(tmp_path / "alarme.json", lambda *a: pytest.fail(str(a)), lambda: zeit.jetzt)
    a = neu()
    assert a.zurueckgesetzt is None
    for pfad in ("dienst/vorbei", "dienst/dauert"):
        a.setze(pfad, True, "HTTP 502")
    zeit.jetzt += 60
    a.setze("dienst/vorbei", False)
    a.setze_zurueck()
    a = neu()                                      # gilt auch nach einem Neustart
    assert a.zurueckgesetzt == 1e9 + 60
    assert a.stand("dienst/vorbei") == {"anzahl": 0, "alarme": [], "beginne": [1e9]}      # der Tagesbericht zählt ihn noch
    assert a.stand("dienst/dauert")["anzahl"] == 1
    zeit.jetzt += 60
    a.setze("dienst/dauert", True)                 # noch dieselbe Störung, also kein neuer Alarm
    a.setze("dienst/vorbei", True)
    assert a.stand("dienst/dauert")["anzahl"] == 1 and a.stand("dienst/vorbei")["anzahl"] == 1


async def test_gruppen_melden_alarme(w: Any) -> None:
    await w.warte(70)
    await w.warte(10, ["shelly/#"])
    await w.warte(70)
    alarme = w.stoerungen.alarme.stand("gruppe/shelly")["alarme"]
    assert [bool(a["ende"]) for a in alarme] == [False, True] and "60 s" in alarme[0]["grund"]
    assert w.stoerungen.alarme.stand("gruppe/zaehler")["anzahl"] == 0
