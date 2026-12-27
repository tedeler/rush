"""Geräte und Dienste überwacht die Zentrale, unabhängig von den Skripten."""
import asyncio
import json
import ssl
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiomqtt import Message, Topic

from haus import tabellen
from haus.tabellen import TabellenFehler
from zentrale.alarme import Alarme
from zentrale.grenzwerte import Grenzwert
from zentrale.ruhe import Ruhe
from zentrale.stoerungen import Stoerungen
from zentrale.ueberwachung import Ueberwachung, pruefe
from zentrale.zertifikate import TAG, Gueltig, bewerte, lies

WERTE = """werte:
  - {von: tele/bad/SENSOR, feld: AM2301.Temperature, nach: haus/bad/temperatur, typ: zahl, stumm_nach: 3600,
     beispiele: [{roh: '{"AM2301":{"Temperature":21.5}}', wert: 21.5}]}
"""
GUT, STATUS = '{"AM2301":{"Temperature":21.5}}', "haus/ueberwachung/geraet/bad/temperatur"


@pytest.fixture
def u(tmp_path: Path) -> SimpleNamespace:
    s = SimpleNamespace(jetzt=1e9, grund=None, gesendet=[], zeilen=[], geprueft=0, gueltig=None, gelesen=0)

    async def sende(topic: str, text: str, behalten: bool = False) -> None:
        assert behalten
        s.gesendet.append((topic, text))

    async def pruefer(_dienst: dict[str, str]) -> str | None:
        s.geprueft += 1
        return s.grund
    async def zertifikat(_url: str) -> Gueltig | None:
        s.gelesen += 1
        return s.gueltig
    s.b = SimpleNamespace(verbunden=True, verbunden_seit=1e9, topics={}, sende=sende)
    s.e = {"mqtt": {"nur_lesen": False}}
    s.alarme = Alarme(tmp_path / "alarme.json", lambda *a: pytest.fail(str(a)), lambda: s.jetzt)
    s.ruhe = Ruhe(tmp_path / "stumm.json", lambda *a: None, lambda: s.jetzt)
    protokoll = SimpleNamespace(dazu=lambda *a, **k: s.zeilen.append(a))
    s.neu = lambda: Ueberwachung(protokoll, s.e, s.b, Stoerungen(protokoll, s.alarme, s.ruhe), tmp_path, pruefer, lambda: s.jetzt,
                                 zertifikat)
    s.x = s.neu()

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
    assert u.zeilen == [("ERROR", "ueberwachung", "bad/temperatur: meldet sich nicht (seit 3600 s kein Wert)")]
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


@pytest.mark.parametrize("mehr,stufe", [("", "ERROR"), (", sofort: false", "WARNING")])
async def test_ausfall_kommt_sofort_ausser_abgeschaltet(u: SimpleNamespace, mehr: str, stufe: str) -> None:
    u.tabelle("dienste.yml", f"dienste: [{{name: gitea, http: 'https://x', fehlversuche: 1{mehr}}}]\n")
    u.grund = "HTTP 502"
    await u.warte(7)
    assert u.zeilen == [(stufe, "ueberwachung", "gitea: nicht erreichbar (HTTP 502)")]
    u.x = u.neu()                               # derselbe Ausfall nach einem Neustart von RUSH
    await u.warte(7)
    assert len(u.zeilen) == 1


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


async def test_zertifikat_laeuft_ab(u: SimpleNamespace) -> None:
    u.tabelle("topics.yml", "werte: []\n")
    u.tabelle("dienste.yml", "dienste: [{name: gitea, http: 'https://x', alle: 3600}, {name: b, http: 'http://x', alle: 3600}]\n")
    u.gueltig = Gueltig(1e9 - 70 * TAG, 1e9 + 20 * TAG)
    await u.warte(20 * TAG + 7200, 3600)
    assert u.zeilen == [("WARNING", "ueberwachung", "Zertifikat von gitea: Warnung (läuft in 13 Tagen ab)"),
                        ("ERROR", "ueberwachung", "Zertifikat von gitea: kritisch (läuft in 2 Tagen ab)")]
    assert u.werte("haus/ueberwachung/zertifikat/gitea") == ["ok", "warnung", "gestört"] and 75 < u.gelesen < 90
    u.gueltig = Gueltig(u.jetzt, u.jetzt + 90 * TAG)
    await u.warte(7 * 3600, 3600)
    assert u.zeilen[-1][0] == "INFO"
    u.tabelle("dienste.yml", "dienste: [{name: gitea, http: 'https://x', zertifikat: false}]\n")
    await u.warte(60, 10)
    assert u.x.dienste["gitea"]["zertifikat"] is None


@pytest.mark.parametrize("laufzeit,rest,stufe", [
    (90, 30, "ok"), (90, 13, "warnung"), (90, 2, "gestört"), (45, 13, "ok"), (45, 7, "warnung"), (6, 2, "ok"), (6, 0.9, "warnung"),
    (365, 13, "warnung"), (90, -1, "gestört")])
def test_kurze_laufzeit_warnt_spaeter(laufzeit: float, rest: float, stufe: str) -> None:
    assert bewerte(Gueltig(1e9 + (rest - laufzeit) * TAG, 1e9 + rest * TAG), 1e9)[0] == stufe


async def test_zertifikat_lesen(tmp_path: Path) -> None:
    """Mit einem echten Server. Als bekannte Stelle gilt nur, wem der Kontext vertraut."""
    def erstelle(name: str) -> Path:
        datei = tmp_path / name
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", datei, "-out", f"{datei}.crt", "-subj",
                        "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1", "-days", "30"], check=True, capture_output=True)
        datei.write_text(datei.read_text() + Path(f"{datei}.crt").read_text())
        return datei

    async def frage(datei: Path, vertraut: bool) -> Gueltig | None:
        server_kontext = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        server_kontext.load_cert_chain(datei)
        async with await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0, ssl=server_kontext) as server:
            port = server.sockets[0].getsockname()[1]
            kontext = ssl.create_default_context(cafile=str(datei) if vertraut else None)
            return await lies(f"https://127.0.0.1:{port}/pfad", kontext)
    datei = erstelle("gut")
    gueltig = await frage(datei, True)
    assert gueltig and round((gueltig.bis - gueltig.von) / TAG) == 30
    assert await frage(datei, False) is None
    with pytest.raises(OSError):
        await lies("https://127.0.0.1:1/")


async def test_abgelaufenes_zertifikat(monkeypatch: pytest.MonkeyPatch) -> None:
    async def verbinde(*_: object, **__: object) -> None:
        fehler = ssl.SSLCertVerificationError("certificate has expired")
        fehler.verify_code = 10
        raise fehler
    monkeypatch.setattr(asyncio, "open_connection", verbinde)
    gueltig = await lies("https://x/")
    assert gueltig and bewerte(gueltig, 1e9) == ("gestört", "ist abgelaufen")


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


# ---- Grenzwerte ----

TRUHE_STATUS = "haus/ueberwachung/grenzwert/truhe"
TRUHE = "{name: truhe, topic: haus/keller/truhe, warnung_ueber: -15, kritisch_ueber: -10, abstand: 1, einheit: °C}"


def grenze(eintrag: str) -> str:
    return f"grenzwerte:\n  - {eintrag}\n"


async def test_warnung_kritisch_und_zurueck(u: SimpleNamespace) -> None:
    u.tabelle("dienste.yml", grenze(TRUHE))
    await u.warte(1)
    for wert in ("-18", "-15", "-14.5", "-15.5", "-9", "-10.5", "-12", "kaputt", "-16.5"):
        u.empfange("haus/keller/truhe", wert)
        await u.warte(1)
    assert u.werte(TRUHE_STATUS) == ["ok", "warnung", "gestört", "warnung", "ok"]
    assert u.zeilen == [
        ("WARNING", "ueberwachung", "truhe: Warnung (-14,5 °C, über -15)"),
        ("ERROR", "ueberwachung", "truhe: kritisch (-9 °C, über -10)"),
        ("WARNING", "ueberwachung", "truhe: Warnung (-12 °C, über -15)"),
        ("INFO", "ueberwachung", "truhe: ok")]
    assert u.alarme.stand("grenzwert/truhe")["anzahl"] == 1        # ein Vorfall, auch wenn sich die Stufe ändert


async def test_neustart_meldet_nicht_noch_einmal(u: SimpleNamespace) -> None:
    u.tabelle("dienste.yml", grenze(TRUHE))
    await u.warte(1)
    u.empfange("haus/keller/truhe", "-5")
    await u.warte(1)
    u.x = u.neu()
    u.b.topics["haus/keller/truhe"] = {"roh": b"-5"}
    await u.warte(1)
    assert len(u.zeilen) == 1 and u.x.grenzwerte["truhe"].zustand == "gestört"
    u.empfange("haus/keller/truhe", "-20")
    await u.warte(1)
    assert u.zeilen[-1] == ("INFO", "ueberwachung", "truhe: ok")


async def test_wartezeit(u: SimpleNamespace) -> None:
    u.tabelle("dienste.yml", grenze("{name: truhe, topic: t, kritisch_ueber: 80, dauer: 60}"))
    await u.warte(1)
    u.empfange("t", "90")
    await u.warte(50)
    u.empfange("t", "70")                    # nur ein Ausreißer
    await u.warte(50)
    u.empfange("t", "90")
    await u.warte(58)
    assert u.werte(TRUHE_STATUS) == ["ok"]
    await u.warte(3)                         # auch ohne neue Nachricht
    assert u.werte(TRUHE_STATUS) == ["ok", "gestört"]


async def test_viele_topics_und_felder(u: SimpleNamespace) -> None:
    u.tabelle("dienste.yml", grenze(
        "{name: truhe, topic: geraet/+/info, feld: akku.prozent, warnung_unter: 20, kritisch_unter: 10, einheit: '%'}"))
    await u.warte(1)
    for name, akku in (("a", 90), ("b", 15), ("c", 5), ("d", 4)):
        u.empfange(f"geraet/{name}/info", f'{{"akku": {{"prozent": {akku}}}}}')
    u.empfange("geraet/c/info", '{"anderes": 1}')
    u.empfange("geraet/x/y/info", '{"akku": {"prozent": 1}}')
    await u.warte(1)
    w = u.x.grenzwerte["truhe"]
    assert (w.zustand, w.anzeige()) == ("gestört", "4 Werte")
    assert w.grund == "geraet/c/info: 5 %, unter 10; geraet/d/info: 4 %, unter 10"


async def test_neue_grenze_gilt_sofort(u: SimpleNamespace) -> None:
    u.tabelle("dienste.yml", grenze(TRUHE))
    await u.warte(1)
    u.empfange("haus/keller/truhe", "-18")
    u.b.topics["haus/keller/truhe"] = {"roh": b"-18"}
    await u.warte(1)
    u.tabelle("dienste.yml", grenze(TRUHE.replace("-15", "-19")))
    await u.warte(1)
    assert u.werte(TRUHE_STATUS) == ["ok", "warnung"]


@pytest.mark.parametrize("mehr,fehler", [
    ({}, "mindestens eine Grenze"), ({"warnung_ueber": 5, "kritisch_ueber": 3}, "passen nicht"),
    ({"warnung_unter": 5, "warnung_ueber": 5}, "passen nicht"), ({"warnung_ueber": "5"}, "ist eine Zahl"),
    ({"warnung_ueber": 5, "abstand": -1}, "abstand"), ({"warnung_ueber": 5, "dauer": 0}, "positive"),
    ({"warnung_ueber": 5, "topic": "a/#/b"}, "gültiges Topic"), ({"warnung_ueber": 5, "feld": 3}, "Text")])
def test_falsche_eintraege(tmp_path: Path, mehr: dict[str, Any], fehler: str) -> None:
    datei = tmp_path / "dienste.yml"
    felder = {"name": "x", "topic": "t", **mehr}
    datei.write_text("grenzwerte:\n  - " + "\n    ".join(f"{k}: {v!r}" for k, v in felder.items()) + "\n", "utf-8")
    with pytest.raises(TabellenFehler, match=fehler):
        tabellen.dienste(datei)


def test_ohne_zahl_bleibt_es_unbekannt() -> None:
    w = Grenzwert({"name": "x", "topic": "t", "warnung_ueber": 1})
    w.nimm("t", "offen", 1)
    w.nimm("t", True, 1)
    w.pruefe(2)
    assert w.zustand == "unbekannt" and w.anzeige() == ""
