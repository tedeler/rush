from typing import Any

import pytest

from haus.wandeln import FeldFehlt, feld_lesen, schalter, text, zahl


@pytest.mark.parametrize("roh,wert", [
    (21.5, 21.5), (21, 21), ("21,5 °C", 21.5), ("21.5°C", 21.5), ("-3,0", -3), ("1.234,5 W", 1234.5),
    ("1,234.5", 1234.5), ("55 %", 55)])
def test_zahl(roh: float | str, wert: float) -> None:
    assert zahl(roh) == wert


@pytest.mark.parametrize("roh", [None, True, "", "unavailable", "1.2.3", float("nan"), {}, "12:30"])
def test_keine_zahl(roh: bool | dict[str, Any] | float | str | None) -> None:
    with pytest.raises(ValueError):
        zahl(roh)


def test_zahl_optionen() -> None:
    assert zahl(2150, faktor=0.01) == 21.5
    with pytest.raises(ValueError, match="außerhalb"):
        zahl(85, max=60)


@pytest.mark.parametrize("roh,wert", [("ON", "ON"), (True, "ON"), (1, "ON"), (1.0, "ON"), ("open", "ON"),
                                      ("off", "OFF"), (0, "OFF"), (False, "OFF"), ("closed", "OFF")])
def test_schalter(roh: bool | float | str, wert: str) -> None:
    assert schalter(roh) == wert


def test_schalter_eigene_werte() -> None:
    assert schalter("closed", an=["closed"], aus=["open"]) == "ON"
    with pytest.raises(ValueError):
        schalter("vielleicht")


def test_feld() -> None:
    assert feld_lesen({"a": [{"b": 5}]}, "a.0.b") == 5
    with pytest.raises(FeldFehlt):
        feld_lesen({"a": 1}, "b")
    with pytest.raises(FeldFehlt):
        feld_lesen("nur text", "b")


def test_text() -> None:
    assert text(5) == "5"
    with pytest.raises(ValueError):
        text({"a": 1})
