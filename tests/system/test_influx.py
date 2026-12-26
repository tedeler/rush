"""Schreiben nach InfluxDB: Format, Prüfung der Einstellungen, Ausfall und Wiederkehr."""
import http.server
import json
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from conftest import Broker
from haus import influx
from haus.regel import Regel


class Attrappe:
    """Antwortet wie /api/v2/write von InfluxDB 2."""

    def __init__(self) -> None:
        self.zeilen: list[str] = []
        self.status: tuple[int, str] | None = None
        self.anfragen: list[tuple[str, str]] = []
        aussen = self

        class Antwort(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                text = self.rfile.read(int(self.headers["Content-Length"])).decode()
                aussen.anfragen.append((self.path, self.headers["Authorization"]))
                code, meldung = aussen.status or ((204, "") if text else (400, "writing requires points"))
                if code == 204:
                    aussen.zeilen += text.splitlines()
                koerper = json.dumps({"code": "invalid", "message": meldung}).encode() if code != 204 else b""
                self.send_response(code)
                if code == 302:
                    self.send_header("Location", "/anderswo")
                self.send_header("Content-Length", str(len(koerper)))
                self.end_headers()
                self.wfile.write(koerper)

            def log_message(self, *_: str) -> None:
                pass
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Antwort)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.ziel = {"url": f"http://127.0.0.1:{self.server.server_port}", "org": "Zuhause", "bucket": "Roh daten",
                     "token": "geheim"}


@pytest.fixture
def datenbank() -> Iterator["Attrappe"]:
    a = Attrappe()
    yield a
    a.server.shutdown()
    a.server.server_close()


def warte_bis(bedingung: Callable[..., Any], sekunden: int = 8) -> None:
    ende = time.monotonic() + sekunden
    while not bedingung():
        assert time.monotonic() < ende, "Zeit abgelaufen"
        time.sleep(0.02)


def test_zeile() -> None:
    assert influx.zeile("Smart Dosen", {"geraet": "küche, links=1", "leer": ""},
                        {"a": 230, "b": 1.5, "c": True, "d": 'x"y', "e": None}, 1700000000000) == \
        'Smart\\ Dosen,geraet=küche\\,\\ links\\=1 a=230.0,b=1.5,c=true,d="x\\"y" 1700000000000'
    assert influx.zeile("m", {}, {"a": None, "b": float("nan")}, 1) is None


def test_zahlen_und_tags() -> None:
    assert influx.zahlen({"id": 0, "a": {"b": 1.5}, "l": [3, "x"], "an": True, "t": "5", "n": None}) == \
        {"id": 0.0, "a_b": 1.5, "l_0": 3.0}
    assert influx.zahlen("12.5") == {"value": 12.5} == influx.zahlen(12.5)
    assert influx.zahlen("12 kWh") == influx.zahlen(None) == influx.zahlen(True) == {}
    assert influx.topic_tags("/a/bad/temp", "/_/raum/name") == {"raum": "bad", "name": "temp"}


def test_pruefung_schreibt_nichts(datenbank: Attrappe) -> None:
    assert influx.teste(datenbank.ziel) is None
    assert datenbank.zeilen == []
    assert datenbank.anfragen == [("/api/v2/write?org=Zuhause&bucket=Roh+daten&precision=ms", "Token geheim")]


@pytest.mark.parametrize("status,text", [((401, "unauthorized access"), "Schlüssel"), ((404, 'bucket "x" not found'), "Bucket"),
                                         ((302, ""), "302"), ((500, "kaputt"), "500")])
def test_pruefung_erklaert_fehler(datenbank: Attrappe, status: tuple[int, str], text: str) -> None:
    datenbank.status = status
    assert text in influx.teste(datenbank.ziel)
    assert len(datenbank.anfragen) == 1       # folgt keiner Umleitung


def test_nicht_erreichbar() -> None:
    assert "nicht erreichbar" in influx.teste({"url": "http://127.0.0.1:9", "org": "a", "bucket": "b", "token": "c"})


def test_ausfall_verliert_nichts(datenbank: Attrappe, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(influx, "PAUSEN", [0.05])
    s = influx.Schreiber(datenbank.ziel, tmp_path)
    datenbank.status = (503, "")
    s.dazu("m a=1.0 1")
    s.dazu("m a=2.0 2")
    warte_bis(lambda: s.fehler)
    s.dazu("m a=3.0 3")
    datenbank.status = None
    warte_bis(lambda: len(datenbank.zeilen) == 3 and s.fehler is None)
    assert datenbank.zeilen == ["m a=1.0 1", "m a=2.0 2", "m a=3.0 3"]
    assert s.ausgelagert == 0 and not list(tmp_path.rglob("*.lp"))
    # Werte, die InfluxDB grundsätzlich ablehnt, halten die übrigen nicht auf
    datenbank.status = (422, "field type conflict")
    bisher = len(datenbank.anfragen)
    s.dazu("m a=falsch 4")
    warte_bis(lambda: not s.wartend and len(datenbank.anfragen) > bisher)
    datenbank.status = None
    s.dazu("m a=5.0 5")
    warte_bis(lambda: datenbank.zeilen[-1] == "m a=5.0 5")


def test_puffer_uebersteht_neustart(datenbank: Attrappe, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(influx, "PAUSEN", [60])
    datenbank.status = (503, "")
    alt = influx.Schreiber(datenbank.ziel, tmp_path)
    alt.dazu("m a=1.0 1")
    warte_bis(lambda: alt.ausgelagert == 1)
    alt.dazu("m a=2.0 2")
    alt.lagere_aus()                      # so endet HABApp
    datenbank.status = None
    neu = influx.Schreiber(datenbank.ziel, tmp_path)
    warte_bis(lambda: neu.geschrieben == 2 and neu.ausgelagert == 0)
    assert datenbank.zeilen == ["m a=1.0 1", "m a=2.0 2"]


def test_abbruch_rettet_was_im_speicher_ist(datenbank: Attrappe, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Vor dem Beenden eines hängenden HABApp, siehe haus/start.py"""
    monkeypatch.setattr(influx.Schreiber, "_laufe", lambda self: None)
    s = influx.Schreiber(datenbank.ziel, tmp_path)
    monkeypatch.setattr(influx, "_schreiber", {("", "b"): s})
    s.dazu("a v=1.0 1")
    s.unterwegs = ["a v=0.0 0"]
    influx.rette()
    assert [d.read_text("utf-8") for d in tmp_path.rglob("*.lp")] == ["a v=0.0 0\na v=1.0 1\n"]


def test_voller_puffer_verliert_das_aelteste(datenbank: Attrappe, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(influx, "PAUSEN", [60])
    monkeypatch.setattr(influx, "HOECHSTENS", 25)
    s = influx.Schreiber(datenbank.ziel, tmp_path)
    for i in range(4):
        s.dazu(f"m a={i}.0 {i}")
        s.lagere_aus()
    assert [d.read_text() for d in s._dateien()] == ["m a=2.0 2\n", "m a=3.0 3\n"] and s.ausgelagert == 2


def test_mehrere_buckets(datenbank: Attrappe, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for k, v in datenbank.ziel.items():
        monkeypatch.setenv("INFLUX_" + k.upper(), v)
    monkeypatch.setenv("INFLUX_PUFFER", str(tmp_path))
    monkeypatch.setattr(influx, "_schreiber", {})
    influx.schreibe("m", {}, {"a": influx.Ganzzahl(1)})
    influx.schreibe("m", {}, {"b": 1}, "Anderer/Ort")
    warte_bis(lambda: len(datenbank.zeilen) == 2)
    assert {a.split("bucket=")[1].split("&")[0] for a, _ in datenbank.anfragen} == {"Roh+daten", "Anderer%2FOrt"}
    assert any(" a=1i " in z for z in datenbank.zeilen) and any(" b=1.0 " in z for z in datenbank.zeilen)


def test_nur_zuhoeren_schreibt_nicht(datenbank: Attrappe, monkeypatch: pytest.MonkeyPatch) -> None:
    for k, v in datenbank.ziel.items():
        monkeypatch.setenv("INFLUX_" + k.upper(), v)
    monkeypatch.setenv("NUR_LESEN", "true")
    monkeypatch.setattr(influx, "_schreiber", {})
    influx.schreibe("m", {}, {"a": 1})
    assert influx._schreiber == {}


async def test_bei_allen(broker: Broker) -> None:
    gesehen = []

    class R(Regel):
        def start(self) -> None:
            self.bei_allen("tele/+/SENSOR", lambda t, w: gesehen.append((t, w)))
            self.bei_allen("zigbee/#", lambda t, w: gesehen.append((t, w)))
    R()
    for topic in ("tele/a/SENSOR", "tele/a/b/SENSOR", "tele/a/STATE", "zigbee", "zigbee/x/y", "zigbee2/x"):
        await broker.empfange(topic, "5")
    await broker.empfange("tele/alt/SENSOR", "5", gespeichert=True)
    assert gesehen == [("tele/a/SENSOR", 5), ("zigbee", 5), ("zigbee/x/y", 5)]

    # Auch Gespeichertes, egal ob es vor oder nach dem Laden des Skripts ankommt
    alle = []

    class G(Regel):
        def start(self) -> None:
            self.bei_allen("tele/+/SENSOR", lambda t, w: alle.append((t, w)), gespeichert=True)
    G()
    await broker.empfange("tele/neu/SENSOR", "6", gespeichert=True)
    assert alle == [("tele/alt/SENSOR", 5), ("tele/neu/SENSOR", 6)]


def test_zweites_ziel_ist_unabhaengig(datenbank: Attrappe, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    zweite, gemeldet = Attrappe(), []
    for k, v in datenbank.ziel.items():
        monkeypatch.setenv("INFLUX_" + k.upper(), v)
    monkeypatch.setenv("INFLUX_WEITERE", json.dumps({"neu": zweite.ziel}))
    monkeypatch.setenv("INFLUX_PUFFER", str(tmp_path / "influx"))
    monkeypatch.setattr(influx, "_schreiber", {})
    monkeypatch.setattr(influx, "_stand", {"gemeldet": 0, "hinweise": set()})
    monkeypatch.setattr(influx, "melde", lambda art, daten: gemeldet.append(daten))
    monkeypatch.setattr(influx, "PAUSEN", [0.05])
    zweite.status = (503, "")
    influx.schreibe("alt", {}, {"a": 1})
    influx.schreibe("strom", {}, {"a": 1}, ziel="neu")
    influx.schreibe("strom", {}, {"a": 1}, ziel="fehlt")
    warte_bis(lambda: datenbank.zeilen and influx._schreiber["neu", "Roh daten"].ausgelagert)
    assert list((tmp_path / "influx-ziele/neu").rglob("*.lp")) and not list((tmp_path / "influx").rglob("*.lp"))
    influx._melde(True)
    assert gemeldet[-1][""]["fehler"] is None and "503" in gemeldet[-1]["neu"]["fehler"]
    assert "fehlt" in influx._stand["hinweise"] and len(influx._schreiber) == 2
    zweite.status = None
    warte_bis(lambda: zweite.zeilen)
    assert zweite.zeilen[0].startswith("strom ") and len(datenbank.zeilen) == 1
    zweite.server.shutdown()
    zweite.server.server_close()
