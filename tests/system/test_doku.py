"""Die Doku der Befehle ist vollständig, und ihre Beispiele laufen."""
import re
from collections.abc import Callable
from typing import Any

import pytest

import conftest
from haus import tabellen
from haus.regel import Regel
from zentrale import codeanalyse, doku

BEISPIELE = {name: code for _, _, _, beispiele in doku.GRUPPEN for name, code in beispiele.items()}
LAMPE = {"name": "stehlampe", "lesen": "beispiel/lampe", "setzen": "beispiel/lampe/set", "typ": "schalter"}


def als_skript(code: str) -> str:
    namen = ("Geraet, " if "-> Geraet" in code else "") + "Regel" + (", Wert" if ": Wert" in code else "")
    innen = "".join(f"    {z}\n" if z else "\n" for z in code.strip("\n").split("\n"))
    return f'"""Beispiel"""\nfrom haus.regel import {namen}\n\n\nclass Beispiel(Regel):\n{innen}\n\nBeispiel()\n'


def test_jeder_befehl_steht_genau_einmal_da() -> None:
    namen = [name for _, _, _, beispiele in doku.GRUPPEN for name in beispiele]
    assert sorted(namen) == sorted(codeanalyse.befehle())
    for name, code in BEISPIELE.items():
        assert codeanalyse.befehle()[name].doku, name
        assert f"self.{name}(" in code or name == "start"


@pytest.mark.parametrize("name", BEISPIELE)
def test_beispiel_ist_fehlerfrei(name: str) -> None:
    assert codeanalyse.pruefe(als_skript(BEISPIELE[name]), "skripte/regeln/beispiel.py")["funde"] == []


@pytest.mark.parametrize("name", BEISPIELE)
async def test_beispiel_laeuft(name: str, broker: conftest.Broker, influx: list[tuple[Any, ...]],
                               geraete: Callable[[], dict[str, Any]], monkeypatch: pytest.MonkeyPatch,
                               caplog: pytest.LogCaptureFixture) -> None:
    """Einen Tag lang, mit einer passenden Nachricht auf jedem Topic"""
    monkeypatch.setattr(tabellen, "datenpunkt", lambda _: LAMPE)
    exec(compile(als_skript(BEISPIELE[name]), name, "exec"), {"__name__": name})
    zahlen = ("temperatur", "luftfeuchte", "helligkeit", "rollladen")
    for topic in dict.fromkeys(re.findall(r'"(haus/[^"]+|beispiel/[^"]+)"', BEISPIELE[name])):
        wert = '{"AM2301": {"Humidity": 80}}' if topic.endswith("klima") else 3 if topic.endswith(zahlen) else "ON"
        if not topic.endswith("/set"):
            await broker.empfange(topic.replace("+", "bad"), wert)
    await broker.empfange("beispiel/bad/level", 40)
    vorher = len(broker.gesendet)
    await broker.warte(24 * 3600)
    # Ein Befehl ohne Antwort warnt absichtlich, ein Fehler im Beispiel steht als ERROR im Protokoll
    assert [r.getMessage() for r in caplog.records if r.levelname in ("ERROR", "CRITICAL")] == []
    if name in ("timer", "nacheinander", "alle", "taeglich", "bei_sonnenaufgang", "bei_sonnenuntergang", "befehl", "setze", "seit"):
        assert len(broker.gesendet) > vorher
    if name == "influx":
        assert influx == [("Klima", {"raum": "bad"}, {"Temperatur": 3})]
    if name == "erkenne":
        assert set(geraete()) == {"Rollladen bad"}


async def test_vergleich_der_ausloeser_stimmt(broker: conftest.Broker) -> None:
    """Die Tabelle unter „Auf Nachrichten reagieren“"""
    gerufen: list[str] = []

    class Probe(Regel):
        def start(self) -> None:
            self.bei("haus/probe", lambda w: gerufen.append("bei"))
            self.bei_aenderung("haus/probe", lambda w: gerufen.append("bei_aenderung"))
            self.wenn("haus/probe", lambda w: gerufen.append("wenn"), gleich="ON")
            self.wenn("haus/probe", lambda w: gerufen.append("einmal"), gleich="ON", einmal=True)
    Probe()

    async def nach(wert: str, **mehr: bool) -> list[str]:
        gerufen.clear()
        await broker.empfange("haus/probe", wert, **mehr)
        return sorted(gerufen)
    assert await nach("OFF", gespeichert=True) == ["bei", "bei_aenderung"]
    assert await nach("ON") == ["bei", "bei_aenderung", "einmal", "wenn"]
    assert await nach("ON") == ["bei", "wenn"]
    assert await nach("ON", gespeichert=True) == ["bei"]


def test_schritte_ergeben_die_ganze_vorlage() -> None:
    def ohne_leere(text: str) -> list[str]:
        return [z for z in text.split("\n") if z.strip()]
    vorlage = doku.SZENE.read_text("utf-8")
    code = [z for s in doku.schritte() for z in ohne_leere(s["code"])]
    assert all(s["code"].strip() for s in doku.schritte())
    assert code == ohne_leere(vorlage[vorlage.index("from haus.regel"):])


def test_testhilfen_gibt_es(pytestconfig: pytest.Config) -> None:
    marken = [m.split("(")[0] for m in pytestconfig.getini("markers")]
    for aufruf, _ in doku.TESTEN:
        if marke := re.match(r"@pytest\.mark\.(\w+)", aufruf):
            assert marke[1] in marken, aufruf
            continue
        name = re.match(r"(?:await )?(\w+)(?:\.(\w+))?", aufruf)
        assert hasattr(conftest, name[1]), aufruf
        if name[2] and name[2] != "gesendet":
            assert hasattr(conftest.Broker, name[2]), aufruf


def test_beschreibung_trennt_die_parameter() -> None:
    b = codeanalyse.befehle()["befehl"]
    teile = doku.absaetze(b.doku, b.namen)
    assert teile[0]["parameter"] is None and "prüft" in teile[0]["text"]
    assert {"bestaetigung", "erwartet", "zeit"} <= {t["parameter"] for t in teile}
    assert doku.absaetze("Eins\nzwei\n\nmin, max: Grenzen\nHinweis: kein Parameter", {"min", "max"}) == [
        {"parameter": None, "text": "Eins zwei"}, {"parameter": "min, max", "text": "Grenzen Hinweis: kein Parameter"}]
