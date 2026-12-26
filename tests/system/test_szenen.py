"""Datenpunkte lesen und setzen, Szenen speichern, herstellen und wieder verlassen"""
import os
import subprocess
import sys
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any

import pytest
from ruamel.yaml import YAML

from conftest import Broker
from haus import datenpunkte as dp
from haus import tabellen
from haus.regel import Regel
from haus.szenen import Szenen

LAMPE = {"name": "lampe", "lesen": "z/lampe", "feld": "state", "setzen": "z/lampe/set", "vorlage": '{"state":"{wert}"}', "typ": "schalter"}
HELL = {"name": "lampe_hell", "lesen": "z/lampe", "feld": "brightness", "setzen": "z/lampe/set", "vorlage": '{"brightness":{wert}}',
        "typ": "zahl", "min": 0, "max": 255, "toleranz": 3, "gehoert_zu": "lampe"}
ROLLO = {"name": "rollo", "lesen": "s/status/cover:0", "feld": "current_pos", "setzen": "s/command/cover:0", "vorlage": "pos,{wert}",
         "typ": "zahl", "min": 0, "max": 100, "toleranz": 2}
DOSE = {"name": "dose", "lesen": "stat/dose/POWER", "ersatz": "tele/dose/STATE", "ersatz_feld": "POWER", "setzen": "cmnd/dose/POWER",
        "typ": "schalter"}
SCHLOSS = {"name": "haustuer", "lesen": "t/schloss", "setzen": "t/schloss/set", "typ": "schalter", "an": "LOCK", "aus": "UNLOCK",
           "meldet_an": "LOCKED", "meldet_aus": "UNLOCKED"}
ALLE: list[dict[str, Any]] = [LAMPE, HELL, ROLLO, DOSE, SCHLOSS]
FILM = {"name": "film", "aus": "vorher", "punkte": [
    {"punkt": "lampe", "wert": "ON"}, {"punkt": "lampe_hell", "wert": 50}, {"punkt": "rollo", "wert": 30}]}
AN, AUS, HELL50, ROLLO30 = '{"state":"ON"}', '{"state":"OFF"}', '{"brightness":50}', "pos,30"


def schreibe(ordner: Path, punkte: list[dict[str, Any]], *szenen: Any) -> None:
    for name, liste in (("datenpunkte", punkte), ("szenen", list(szenen))):
        with open(ordner / f"{name}.yml", "w") as f:
            YAML(typ="safe").dump({name: liste}, f)


@pytest.fixture
def ordner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(tabellen, "ORDNER", tmp_path)
    return tmp_path


@pytest.fixture
def lade(ordner: Path, broker: Broker) -> Callable[..., Any]:
    def _lade(*szenen: Any, punkte: list[dict[str, Any]] = ALLE) -> Szenen:
        schreibe(ordner, punkte, *szenen)
        p = tabellen.datenpunkte(ordner / "datenpunkte.yml")
        return Szenen(tabellen.szenen(p, ordner / "szenen.yml"), p)
    return _lade


async def melde(broker: Broker, lampe: tuple[str, int] | None = None, rollo: int | None = None) -> None:
    if lampe:
        await broker.empfange("z/lampe", f'{{"state":"{lampe[0]}","brightness":{lampe[1]}}}')
    if rollo is not None:
        await broker.empfange("s/status/cover:0", f'{{"current_pos": {rollo}}}')


def schalte(broker: Broker, wert: str, name: str = "film") -> Coroutine[Any, Any, Any]:
    return broker.empfange(f"haus/szene/{name}/set", wert)


# ---- Datenpunkte ----

def test_nachrichten_deuten_und_erzeugen() -> None:
    assert dp.lies(LAMPE, "z/lampe", {"state": "OFF"}) == "OFF"
    assert dp.lies(LAMPE, "z/lampe", {"linkquality": 3}) is None
    assert dp.lies(DOSE, "tele/dose/STATE", {"POWER": "ON"}) == "ON"
    assert dp.lies(SCHLOSS, "t/schloss", "LOCKED") == "ON"
    assert dp.nachricht(SCHLOSS, "OFF") == "UNLOCK"
    assert dp.nachricht(HELL, "50") == HELL50 and dp.nachricht(ROLLO, 30) == ROLLO30
    assert dp.stimmt(HELL, 52, 50) and not dp.stimmt(HELL, 54, 50) and not dp.stimmt(HELL, None, 50)
    with pytest.raises(ValueError):
        dp.nachricht(ROLLO, 120)


@pytest.mark.parametrize("titel,heikel", [
    ("Haustürschloss", True), ("Alarmanlage", True), ("Garagentor", True), ("Tor", True), ("Lock Eingang", True), ("Türöffner", True),
    ("Rollladen geschlossen", False), ("Clock", False), ("Stehlampe", False), ("Motor", False), ("Block 3", False)])
def test_heikles_wird_erkannt(titel: str, heikel: bool) -> None:
    e = {"name": "x", "titel": titel, "lesen": "a", "setzen": "b", "typ": "schalter"}
    assert dp.ist_heikel(e) is heikel and dp.ist_heikel({**e, "heikel": not heikel}) is not heikel


@pytest.mark.parametrize("falsch,meldung", [
    ({"setzen": "victron/x/set"}, "nur zum Lesen"), ({"setzen": "haus/szene/film/set"}, "gehört RUSH"),
    ({"setzen": "z/#"}, "kein einzelnes Topic"),
    ({"vorlage": "ON"}, "{wert}"), ({"gehoert_zu": "weg"}, "gehoert_zu"), ({"min": 1}, "nur bei Zahlen"), ({"name": "Ä b"}, "Name"),
    ({"farbe": 1}, "unbekannt")])
def test_falsche_datenpunkte(ordner: Path, falsch: dict[str, Any], meldung: str) -> None:
    schreibe(ordner, [{**LAMPE, **falsch}])
    with pytest.raises(tabellen.TabellenFehler, match=meldung):
        tabellen.datenpunkte(ordner / "datenpunkte.yml")


@pytest.mark.parametrize("punkt,meldung", [
    ({"punkt": "weg", "wert": 1}, "gibt es nicht"), ({"punkt": "rollo", "wert": 200}, "außerhalb"),
    ({"punkt": "lampe_hell", "wert": 5}, "braucht auch lampe")])
def test_falsche_szenen(lade: Callable[..., Any], punkt: dict[str, Any], meldung: str) -> None:
    with pytest.raises(tabellen.TabellenFehler, match=meldung):
        lade({"name": "s", "punkte": [punkt]})


def test_ohne_tabellen_gibt_es_nichts(ordner: Path) -> None:
    assert tabellen.datenpunkte(ordner / "datenpunkte.yml") == {} == tabellen.szenen({}, ordner / "szenen.yml")


async def test_skript_liest_und_setzt(ordner: Path, broker: Broker, caplog: pytest.LogCaptureFixture) -> None:
    schreibe(ordner, ALLE)
    r = Regel()
    assert r.lies("dose") is None
    await broker.empfange("tele/dose/STATE", '{"POWER":"ON"}')
    assert r.lies("dose") == "ON"
    await broker.empfange("stat/dose/POWER", "OFF")       # die neueste Meldung gilt, egal von wo
    await broker.empfange("tele/dose/STATE", '{"Uptime":1}')
    assert r.lies("dose") == "OFF"
    r.setze("dose", "ON", zeit=5)
    await broker.warte(6)
    await broker.empfange("stat/dose/POWER", "ON")
    await broker.warte(60)
    assert broker.werte("cmnd/dose/POWER") == ["ON", "ON"] and "nicht bestätigt" not in caplog.text
    with pytest.raises(ValueError, match="gibt es nicht"):
        r.lies("weg")


async def test_zwischenstand_ist_keine_bestaetigung(ordner: Path, broker: Broker) -> None:
    text = {"name": "modus", "lesen": "f/modus", "setzen": "f/modus/set", "typ": "text"}
    schreibe(ordner, [{**DOSE, "an": "on", "aus": "off"}, text])
    r = Regel()
    for topic, punkt, alt, neu in (("stat/dose/POWER", "dose", "off", "on"), ("f/modus", "modus", "nacht", "tag")):
        await broker.empfange(topic, alt)
        vorher = r.lies(punkt)
        r.setze(punkt, neu, zeit=5)
        await broker.empfange(topic, f"set_{neu}")
        assert r.lies(punkt) == vorher and r._befehle[f"punkt {punkt}"].wartet
        await broker.empfange(topic, neu)
        assert r.lies(punkt) != vorher and not r._befehle[f"punkt {punkt}"].wartet


async def test_rollladen_bekommt_zeit_zum_fahren(ordner: Path, broker: Broker, caplog: pytest.LogCaptureFixture) -> None:
    schreibe(ordner, [{**ROLLO, "geraeteart": "rollladen"}])
    r = Regel()
    r.setze("rollo", 30)
    await broker.warte(60)
    await broker.empfange("s/status/cover:0", '{"current_pos":30}')
    await broker.warte(300)
    assert broker.werte("s/command/cover:0") == [ROLLO30] and "nicht bestätigt" not in caplog.text


async def test_skript_merkt_geaenderte_datenpunkte(ordner: Path, broker: Broker) -> None:
    schreibe(ordner, ALLE)
    r = Regel()
    r.lies("dose")
    schreibe(ordner, [{**DOSE, "setzen": "cmnd/neu/POWER"}])
    tabellen._stand.clear()
    r.setze("dose", "ON")
    assert broker.werte("cmnd/neu/POWER") == ["ON"] and broker.werte("cmnd/dose/POWER") == []


# ---- Szenen ----

async def test_szene_herstellen_schaltet_nur_was_abweicht(lade: Callable[..., Any], broker: Broker) -> None:
    lade(FILM)
    await melde(broker, ("ON", 200), 30)
    await broker.warte(2)
    assert broker.werte("haus/szene/film") == ["OFF"]
    await schalte(broker, "ON")
    assert broker.werte("z/lampe/set") == [HELL50] and broker.werte("s/command/cover:0") == []
    await melde(broker, ("ON", 51))
    await broker.warte(2)
    assert broker.werte("haus/szene/film") == ["OFF", "ON"]
    await broker.warte(60)
    assert broker.werte("z/lampe/set") == [HELL50]


async def test_befehle_werden_nie_gespeichert(lade: Callable[..., Any], broker: Broker, monkeypatch: pytest.MonkeyPatch) -> None:
    regel, behalten = lade(FILM), {}
    original = regel.sende

    def sende(topic: str, wert: dict[str, Any] | str, **mehr: bool) -> None:
        behalten[topic] = mehr.get("behalten", False)
        original(topic, wert, **mehr)
    monkeypatch.setattr(regel, "sende", sende)
    await melde(broker, ("OFF", 200), 100)
    await schalte(broker, "ON")
    await broker.warte(2)
    assert behalten == {"haus/szene/film/vorher": True, "z/lampe/set": False, "s/command/cover:0": False, "haus/szene/film": True}


async def test_szene_verlassen_stellt_den_zustand_davor_her(lade: Callable[..., Any], broker: Broker) -> None:
    lade(FILM)
    await melde(broker, ("OFF", 200), 100)
    await schalte(broker, "ON")
    assert broker.werte("z/lampe/set") == [AN, HELL50] and broker.werte("s/command/cover:0") == [ROLLO30]
    await melde(broker, ("ON", 50), 30)
    await broker.warte(2)
    await schalte(broker, "ON")       # noch einmal gedrückt, davor bleibt davor
    await schalte(broker, "OFF")
    # Die Lampe war aus. Die alte Helligkeit zu senden würde sie wieder einschalten
    assert broker.werte("z/lampe/set") == [AN, HELL50, AUS] and broker.werte("s/command/cover:0") == [ROLLO30, "pos,100"]
    await melde(broker, ("OFF", 50), 100)
    await broker.warte(60)
    await schalte(broker, "OFF")
    assert broker.werte("z/lampe/set") == [AN, HELL50, AUS]


async def test_sofort_wieder_verlassen(lade: Callable[..., Any], broker: Broker) -> None:
    """Die Geräte haben die Szene noch nicht gemeldet, trotzdem geht alles zurück."""
    lade(FILM)
    await melde(broker, ("ON", 200), 100)
    await schalte(broker, "ON")
    await schalte(broker, "ON")
    await melde(broker, ("ON", 50))
    await schalte(broker, "OFF")
    assert broker.werte("z/lampe/set")[-1] == '{"brightness":200}'
    await melde(broker, ("ON", 200), 100)
    await broker.warte(60)
    assert ROLLO30 not in broker.werte("s/command/cover:0")[2:]


async def test_von_hand_verstelltes_bleibt(lade: Callable[..., Any], broker: Broker) -> None:
    lade(FILM)
    await melde(broker, ("ON", 200), 100)
    await schalte(broker, "ON")
    await melde(broker, ("ON", 50), 30)
    await melde(broker, rollo=60)
    await broker.warte(2)
    await schalte(broker, "OFF")
    assert broker.werte("z/lampe/set") == [HELL50, '{"brightness":200}'] and broker.werte("s/command/cover:0") == [ROLLO30]


async def test_ohne_vorher_macht_off_nichts(lade: Callable[..., Any], broker: Broker) -> None:
    lade({**FILM, "aus": "nichts"})
    await melde(broker, ("OFF", 200), 100)
    await schalte(broker, "ON")
    await melde(broker, ("ON", 50), 30)
    anzahl = len(broker.werte("z/lampe/set"))
    await schalte(broker, "OFF")
    assert len(broker.werte("z/lampe/set")) == anzahl and broker.werte("haus/szene/film/vorher") == []


async def test_ausgeschaltete_lampe_braucht_keine_helligkeit(lade: Callable[..., Any], broker: Broker) -> None:
    lade({"name": "nacht", "punkte": [{"punkt": "lampe", "wert": "OFF"}, {"punkt": "lampe_hell", "wert": 50}]})
    await melde(broker, ("ON", 200))
    await schalte(broker, "ON", "nacht")
    assert broker.werte("z/lampe/set") == [AUS]
    await melde(broker, ("OFF", 200))
    await broker.warte(2)
    assert broker.werte("haus/szene/nacht") == ["ON"]


async def test_heikles_nur_mit_bestaetigung(lade: Callable[..., Any], broker: Broker) -> None:
    nacht = {"name": "nacht", "aus": "vorher", "punkte": [{"punkt": "haustuer", "wert": "ON"}, {"punkt": "dose", "wert": "OFF"}]}
    lade(nacht)
    await broker.empfange("t/schloss", "UNLOCKED")
    await broker.empfange("stat/dose/POWER", "ON")
    await schalte(broker, "ON", "nacht")
    assert broker.werte("t/schloss/set") == [] and broker.werte("cmnd/dose/POWER") == ["OFF"]


async def test_schloss_geht_beim_verlassen_nicht_auf(lade: Callable[..., Any], broker: Broker) -> None:
    lade({"name": "nacht", "aus": "vorher", "punkte": [
        {"punkt": "haustuer", "wert": "ON", "bestaetigt": True}, {"punkt": "dose", "wert": "OFF"}]})
    await broker.empfange("t/schloss", "UNLOCKED")
    await broker.empfange("stat/dose/POWER", "ON")
    await schalte(broker, "ON", "nacht")
    assert broker.werte("t/schloss/set") == ["LOCK"]
    await broker.empfange("t/schloss", "LOCKED")
    await broker.empfange("stat/dose/POWER", "OFF")
    await schalte(broker, "OFF", "nacht")
    assert broker.werte("t/schloss/set") == ["LOCK"] and broker.werte("cmnd/dose/POWER") == ["OFF", "ON"]


async def test_zweite_szene_gewinnt(lade: Callable[..., Any], broker: Broker) -> None:
    lade({"name": "a", "punkte": [{"punkt": "rollo", "wert": 30}]}, {"name": "b", "punkte": [{"punkt": "rollo", "wert": 100}]})
    await melde(broker, rollo=100)
    await schalte(broker, "ON", "a")
    await schalte(broker, "ON", "b")       # steht noch auf 100, der wartende Befehl von a darf es nicht mehr ändern
    await broker.warte(60)
    assert broker.werte("s/command/cover:0")[-1] == "pos,100"


async def test_gespeicherter_befehl_loest_nichts_aus(lade: Callable[..., Any], broker: Broker) -> None:
    lade(FILM)
    await melde(broker, ("OFF", 200), 100)
    await broker.empfange("haus/szene/film/set", "ON", gespeichert=True)
    assert broker.werte("z/lampe/set") == []


async def test_neue_szene_kennt_den_zustand_sofort(lade: Callable[..., Any], broker: Broker) -> None:
    """Die Geräte haben sich gemeldet, bevor es die Szene gab, und der Broker wiederholt das nicht."""
    await melde(broker, ("OFF", 200), 80)
    lade(FILM)
    await broker.warte(5)
    assert broker.werte("haus/szene/film") == ["OFF"]
    await schalte(broker, "ON")
    assert broker.werte("haus/szene/film/vorher") == ['{"lampe":"OFF","lampe_hell":200,"rollo":80}']


def test_gespeicherte_werte_gehen_beim_start_nicht_verloren() -> None:
    """Der Broker schickt sie gleich nach dem Verbinden, oft bevor HABApp das erste Skript lädt."""
    code = ("import runpy, sys; echt = runpy.run_module\n"
            "def lauf(name, **_):\n"
            "    from HABApp.mqtt.connection.messages import MessagesHandler as m\n"
            "    print(name, m.msg_to_event.__module__)\n"
            "runpy.run_module = lauf; echt('haus.start', run_name='__main__')")
    lib = Path(__file__).parents[2] / "habapp/lib"
    aus = subprocess.run([sys.executable, "-c", code], env={"PATH": os.environ["PATH"], "PYTHONPATH": str(lib)},
                         capture_output=True, text=True, timeout=60)
    assert aus.stdout.split() == ["HABApp", "haus.regel"], aus.stderr
