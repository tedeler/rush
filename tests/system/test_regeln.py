import pytest

from conftest import Broker
from haus.ueberwachung import Lebenszeichen, Puls
from haus.vereinheitlichen import Vereinheitlichen

BAD = {"von": "tele/bad/SENSOR", "feld": "AM2301.Temperature", "nach": "haus/bad/temperatur", "typ": "zahl"}


async def test_verschiedene_formate_ein_ergebnis(broker: Broker) -> None:
    Vereinheitlichen([BAD, {"von": "alt/kueche", "nach": "haus/kueche/temperatur", "typ": "zahl"}], [])
    await broker.empfange("tele/bad/SENSOR", '{"AM2301":{"Temperature":21.5}}')
    await broker.empfange("alt/kueche", "19,5 °C")
    assert broker.werte("haus/bad/temperatur") == [21.5]
    assert broker.werte("haus/kueche/temperatur") == [19.5]


async def test_unbrauchbares_wird_verworfen(broker: Broker) -> None:
    Vereinheitlichen([BAD], [])
    await broker.empfange("tele/bad/SENSOR", '{"Time":"12:00"}')
    await broker.empfange("tele/bad/SENSOR", '{"AM2301":{"Temperature":"defekt"}}')
    assert broker.werte("haus/bad/temperatur") == []


async def test_befehl(broker: Broker) -> None:
    Vereinheitlichen([], [{"von": "haus/flur/licht/set", "nach": "z/flur/set", "werte": {"ON": {"state": "ON"}}}])
    await broker.empfange("haus/flur/licht/set", "ON")
    await broker.empfange("haus/flur/licht/set", "BLAU")
    assert [str(w).replace(" ", "") for w in broker.werte("z/flur/set")] == ['{"state":"ON"}']


async def test_lebenszeichen(broker: Broker) -> None:
    Lebenszeichen()
    await broker.warte(125)
    assert len(broker.werte("haus/ueberwachung/lebenszeichen")) == 3


async def test_puls_aus_ablauf_und_faeden(broker: Broker, monkeypatch: pytest.MonkeyPatch) -> None:
    gemeldet = []
    monkeypatch.setattr("haus.ueberwachung.melde", lambda art, daten: gemeldet.append((art, daten["teil"])))
    Puls()
    await broker.warte(7)
    assert sorted(gemeldet) == [("puls", "ablauf")] * 2 + [("puls", "faeden")] * 2
