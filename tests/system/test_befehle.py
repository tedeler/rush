"""Befehle von Regel: Bestätigung, Bündeln, Alter eines Werts, nur bei Änderung senden, Zeitfenster mit Sonnenstand"""
from collections.abc import Callable
from typing import Any

import pytest

from conftest import Broker
from haus import regel
from haus.regel import Regel

SET, STATUS = "haus/bad/heizung/set", "haus/bad/heizung"


class Leer(Regel):
    pass


@pytest.fixture
def r(broker: Broker) -> Leer:
    return Leer()


@pytest.fixture
def ausgang(r: Leer) -> tuple[list[Any], Callable[..., Any]]:
    """befehl() mit Rückmeldungen, die in einer Liste landen"""
    liste = []

    def sende(wert: int | str, **mehr: Any) -> None:
        r.befehl(SET, wert, STATUS, bei_erfolg=lambda: liste.append("gut"), bei_fehler=lambda: liste.append("schlecht"), **mehr)
    return liste, sende


async def test_befehl_wird_bestaetigt(broker: Broker, ausgang: tuple[list[Any], Callable[..., Any]]) -> None:
    liste, sende = ausgang
    sende(21, toleranz=0.5)
    await broker.empfange(STATUS, "18")
    assert liste == []
    await broker.empfange(STATUS, "20.5")
    await broker.empfange(STATUS, "21")
    await broker.warte(60)
    assert liste == ["gut"] and broker.werte(SET) == [21]


async def test_befehl_wird_wiederholt_und_gibt_auf(broker: Broker, ausgang: tuple[list[Any], Callable[..., Any]],
                                                      caplog: pytest.LogCaptureFixture) -> None:
    liste, sende = ausgang
    sende("ON", zeit=5, versuche=3)
    await broker.warte(4)
    assert broker.werte(SET) == ["ON"]
    await broker.warte(2)
    assert broker.werte(SET) == ["ON"] * 2 and liste == []
    await broker.warte(60)
    assert broker.werte(SET) == ["ON"] * 3 and liste == ["schlecht"]
    assert "nicht bestätigt" in caplog.text


async def test_befehl_zweiter_versuch_klappt(broker: Broker, ausgang: tuple[list[Any], Callable[..., Any]]) -> None:
    liste, sende = ausgang
    sende("ON", zeit=5)
    await broker.warte(6)
    await broker.empfange(STATUS, "true")      # gilt wie ON
    await broker.warte(60)
    assert liste == ["gut"] and broker.werte(SET) == ["ON"] * 2


async def test_befehl_steht_schon_so(broker: Broker, ausgang: tuple[list[Any], Callable[..., Any]]) -> None:
    """Viele Geräte melden sich nicht, wenn sich nichts ändert. Gesendet wird trotzdem einmal."""
    liste, sende = ausgang
    await broker.empfange(STATUS, "OFF", gespeichert=True)
    sende("OFF")
    await broker.warte(60)
    assert liste == ["gut"] and broker.werte(SET) == ["OFF"]


async def test_neuer_befehl_ersetzt_den_wartenden(broker: Broker, ausgang: tuple[list[Any], Callable[..., Any]]) -> None:
    liste, sende = ausgang
    sende("ON", zeit=5)
    sende("OFF", zeit=5)
    await broker.empfange(STATUS, "OFF")
    await broker.warte(60)
    assert liste == ["gut"] and broker.werte(SET) == ["ON", "OFF"]


async def test_befehl_aus_dem_erfolg_heraus(broker: Broker, r: Leer) -> None:
    """Der nächste Befehl an dasselbe Topic darf aus bei_erfolg kommen."""
    r.befehl(SET, "ON", STATUS, zeit=5, bei_erfolg=lambda: r.befehl(SET, "OFF", STATUS, zeit=5, versuche=2))
    await broker.empfange(STATUS, "ON")
    await broker.warte(6)
    assert broker.werte(SET) == ["ON", "OFF", "OFF"]


async def test_befehl_mit_json(broker: Broker, r: Leer) -> None:
    gut = []
    r.befehl("z/lampe/set", {"state": "ON"}, "z/lampe", feld="state", erwartet="ON", bei_erfolg=lambda: gut.append(1))
    await broker.empfange("z/lampe", '{"linkquality": 80}')
    assert not gut
    await broker.empfange("z/lampe", '{"state": "ON"}')
    assert gut == [1]


async def test_befehl_nur_zuhoeren(broker: Broker, ausgang: tuple[list[Any], Callable[..., Any]], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NUR_LESEN", "true")
    liste, sende = ausgang
    sende("ON", zeit=5)
    await broker.warte(60)
    assert liste == []


@pytest.mark.parametrize("wert,mehr", [("TOGGLE", {}), ({"state": "ON"}, {}), ("ON", {"versuche": 0})])
async def test_befehl_lehnt_unsinn_ab(broker: Broker, r: Leer, wert: dict[str, str] | str, mehr: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        r.befehl(SET, wert, STATUS, **mehr)
    assert broker.werte(SET) == []


async def test_befehl_steht_im_ablauf(broker: Broker, r: Leer, monkeypatch: pytest.MonkeyPatch) -> None:
    gemeldet = []
    monkeypatch.setattr("haus.laeufe.melde", lambda art, daten: gemeldet.append(daten))
    r.bei("haus/taster", lambda _w: r.befehl(SET, "ON", STATUS, zeit=5, versuche=2))
    await broker.empfange("haus/taster", "1")
    await broker.warte(6)
    await broker.empfange(STATUS, "ON")
    assert [d["art"] for d in gemeldet] == ["aufruf", "sendet", "sendet", "bestaetigt"]
    assert len({d["lauf"] for d in gemeldet}) == 1
    assert gemeldet[-1]["text"] == f"Bestätigt von {STATUS} nach 2 Versuchen"


async def test_gebuendelt(broker: Broker, r: Leer) -> None:
    werte = []
    r.bei("haus/a", r.gebuendelt(5, werte.append))
    for w in (1, 2, 3):
        await broker.empfange("haus/a", w)
        await broker.warte(3)
    assert werte == []
    await broker.warte(3)
    assert werte == [3]
    await broker.empfange("haus/a", 4)
    await broker.warte(6)
    assert werte == [3, 4]


async def test_gebuendelt_spaetestens(broker: Broker, r: Leer) -> None:
    werte = []
    r.bei("haus/a", r.gebuendelt(5, werte.append, spaetestens=10))
    for w in range(1, 8):
        await broker.empfange("haus/a", w)
        await broker.warte(3)
    assert werte == [4]      # nach 10 Sekunden, obwohl alle 3 Sekunden etwas kam


async def test_seit(broker: Broker, r: Leer) -> None:
    assert r.seit("haus/a") is None
    await broker.empfange("haus/a", 1)
    await broker.warte(60)
    await broker.empfange("haus/a", 1)
    await broker.warte(30)
    assert r.seit("haus/a") == pytest.approx(90, abs=1)
    assert r.seit("haus/a", meldung=True) == pytest.approx(30, abs=1)


async def test_sende_nur_aenderung(broker: Broker, r: Leer) -> None:
    await broker.empfange("haus/summe", "5", gespeichert=True)
    for wert in (5, 6, "6.0", 5):
        r.sende("haus/summe", wert, behalten=True, nur_aenderung=True)
    assert broker.werte("haus/summe") == [5, 6, 5]      # die erste 5 kam vom Broker


async def test_zeitfenster_mit_sonnenstand(broker: Broker, r: Leer, monkeypatch: pytest.MonkeyPatch) -> None:
    zeiten = {"sonnenaufgang": "07:00", "sonnenuntergang": "17:00"}
    echt = regel._uhrzeit
    assert echt("sonnenaufgang") < echt("sonnenuntergang")
    assert echt("sonnenuntergang-30") < echt("sonnenuntergang") < echt("Sonnenuntergang + 30")
    assert echt("22:30") == "22:30" and echt("7:00") == "07:00"
    with pytest.raises(ValueError, match="Keine Uhrzeit"):
        echt("abends")
    monkeypatch.setattr(regel, "_uhrzeit", lambda a: zeiten.get(a, a))
    assert r.uhrzeit_zwischen("sonnenaufgang", "sonnenuntergang") != r.uhrzeit_zwischen("sonnenuntergang", "sonnenaufgang")


@pytest.mark.parametrize("mehr", [{}, {"spaetestens": 4}])
async def test_buendeln_meldet_keinen_fehler(broker: Broker, r: Leer, caplog: pytest.LogCaptureFixture, mehr: dict[str, int]) -> None:
    """Der Planer meldete bei jedem Ablauf einen Fehler, weil die laufende Uhr sich selbst abbrach."""
    liste = []
    neu = r.gebuendelt(5, liste.append, **mehr)
    neu(1)
    await broker.warte(20)
    assert liste == [1] and not [e for e in caplog.records if e.levelname == "ERROR"]


async def test_buendeln_mit_gleichzeitigen_nachrichten(r: Leer, monkeypatch: pytest.MonkeyPatch) -> None:
    """HABApp ruft in mehreren Threads auf: Eine Uhr kann noch ablaufen, obwohl die nächste Nachricht sie schon abgelöst hat."""
    uhren, liste = [], []

    class Uhr:
        def cancel(self) -> None:
            pass

    def once(_zeit: float, funktion: Callable[..., None], *werte: Any) -> Uhr:
        uhren.append(lambda: funktion(*werte))
        return Uhr()
    monkeypatch.setattr(r.run, "once", once, raising=False)
    neu = r.gebuendelt(5, liste.append)
    neu(1)
    neu(2)
    uhren[0]()
    assert liste == []
    uhren[1]()
    uhren[1]()
    assert liste == [2]
