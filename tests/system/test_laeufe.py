"""Ablaufprotokoll: was ein Skript meldet und wie RUSH es ablegt."""
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from conftest import Broker
from haus import laeufe
from haus.regel import Regel
from zentrale.laeufe import JE_SKRIPT, OHNE_BEFEHL, Laeufe, als_text


@pytest.fixture
def gemeldet(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    liste = []
    monkeypatch.setattr(laeufe, "melde", lambda quelle, daten: liste.append(daten))
    return liste


@pytest.fixture
async def protokoll(tmp_path: Path) -> AsyncIterator[Laeufe]:
    p = Laeufe(tmp_path / "laeufe.db", lambda *a: pytest.fail(str(a)))
    yield p
    p.ende()


async def test_aufruf_mit_allen_schritten(broker: Broker, gemeldet: list[Any], protokoll: Laeufe) -> None:
    class R(Regel):
        def start(self) -> None:
            self.wenn("melder", self.los, feld="bewegung", gleich=True)
            self.merke("helligkeit")

        def los(self, wert: bool) -> None:
            if self.gilt("helligkeit", kleiner=50):
                self.nacheinander(lambda: self.sende("licht/set", "ON"), 300, lambda: self.sende("licht/set", "OFF"))
    R()
    await broker.empfange("helligkeit", "80")
    await broker.empfange("melder", '{"bewegung": true}')
    await broker.empfange("helligkeit", "20")
    await broker.empfange("melder", '{"bewegung": true}')
    await broker.warte(301)
    for d in gemeldet:
        protokoll.dazu(d)
    neueste, davor, start = protokoll.liste()["laeufe"]
    assert start["anlass"] == "Start" and start["skript"] == "test_laeufe.py"
    assert (davor["topic"], davor["wert"]) == ("melder (bewegung)", "true")
    assert davor["schritte"][0]["text"] == \
        "Bedingung trifft nicht zu: helligkeit ist 80, verlangt ist kleiner als 50"
    assert [(s["topic"], s["wert"], s["gesendet"]) for s in neueste["schritte"]] == \
        [("licht/set", "ON", True), ("licht/set", "OFF", True)]
    assert len(protokoll.liste(art="befehle")["laeufe"]) == 1
    assert len(protokoll.liste(suche="licht/set")["laeufe"]) == 1
    assert protokoll.liste(suche="100%")["laeufe"] == []
    assert "melder (bewegung) = true" in als_text(protokoll.liste()["laeufe"])


async def test_uhr_fehler_und_nur_zuhoeren(broker: Broker, gemeldet: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NUR_LESEN", "true")

    class R(Regel):
        def start(self) -> None:
            self.uhr = self.timer(5, lambda: self.sende("a", 1))
            self.uhr.starte()
            self.alle(60, self.spaeter)

        async def spaeter(self) -> None:
            self.sende("b", {"x": 1})
    R()
    await broker.warte(61)
    assert [d.get("anlass") for d in gemeldet if d["art"] == "aufruf"] == ["Start", "Timer abgelaufen", "Alle 60 Sekunden"]
    assert [(d["topic"], d["wert"], d["gesendet"]) for d in gemeldet if d["art"] == "sendet"] == \
        [("a", "1", False), ("b", '{"x": 1}', False)]
    with pytest.raises(ZeroDivisionError):
        laeufe.rufe(R(), "Nachricht", lambda w: 1 / w, 0, topic="t", wert=0)
    assert gemeldet[-1]["text"] == "ZeroDivisionError: division by zero"


async def test_ohne_ablauf_nur_fehler(broker: Broker, gemeldet: list[Any], influx: list[tuple[Any, ...]]) -> None:
    class R(Regel):
        def start(self) -> None:
            self.bei_allen("viel/#", self.viel, ablauf=False)

        def viel(self, topic: str, wert: int) -> None:
            self.influx("m", {}, {"a": 1 / wert}, "anderer")
    R()
    await broker.empfange("viel/a", "2")
    assert [d["art"] for d in gemeldet] == ["aufruf"] and influx == [("m", {}, {"a": 0.5}, "anderer")]
    with pytest.raises(ZeroDivisionError):
        laeufe.rufe(R(), "Nachricht", lambda w: 1 / w, 0, topic="viel/b", wert=0, still=True)
    assert (gemeldet[-2]["topic"], gemeldet[-1]["art"]) == ("viel/b", "fehler")


def _aufruf(i: int | str, skript: str = "s.py", zeit: int | None = None) -> dict[str, Any]:
    import time
    return {"lauf": str(i), "skript": skript, "zeit": zeit or time.time(), "art": "aufruf", "anlass": "Nachricht",
            "topic": "t", "wert": str(i)}


async def test_aufraeumen_und_seiten(protokoll: Laeufe) -> None:
    for i in range(OHNE_BEFEHL + 50):
        protokoll.dazu(_aufruf(i))
    protokoll.dazu(_aufruf("alt", "alt.py", 1000))
    protokoll.dazu({**_aufruf("x", "licht.py"), "wert": "1"})
    protokoll.dazu({"lauf": "x", "skript": "licht.py", "zeit": 1, "art": "sendet", "topic": "l", "wert": "ON"})
    protokoll.raeume_auf()
    assert protokoll.db.execute("SELECT count(*) FROM laeufe WHERE skript = 's.py'").fetchone()[0] == OHNE_BEFEHL < JE_SKRIPT
    assert protokoll.liste("alt.py")["laeufe"] == []
    assert protokoll.liste("licht.py")["laeufe"][0]["schritte"][0]["wert"] == "ON"
    erste = protokoll.liste("s.py")
    zweite = protokoll.liste("s.py", vor=erste["laeufe"][-1]["id"])
    assert erste["mehr"] and int(zweite["laeufe"][0]["wert"]) == int(erste["laeufe"][-1]["wert"]) - 1
    # Ein Befehl nach einer langen Pause, dessen Aufruf schon aufgeräumt ist
    protokoll.dazu({"lauf": "weg", "skript": "s.py", "zeit": 1, "art": "sendet", "topic": "l", "wert": "OFF"})
    assert protokoll.liste("s.py")["laeufe"][0]["anlass"] == "Fortsetzung"


async def test_beschaedigte_datei(tmp_path: Path) -> None:
    (tmp_path / "laeufe.db").write_bytes(b"kaputt" * 1000)
    meldungen = []
    p = Laeufe(tmp_path / "laeufe.db", lambda *a: meldungen.append(a))
    p.dazu(_aufruf(1))
    assert p.liste()["laeufe"] and p.zuletzt["s.py"] and meldungen
    p.ende()


async def test_viele_gleiche_schreibzugriffe_stehen_in_einer_zeile(broker: Broker, gemeldet: list[Any], protokoll: Laeufe,
                                                                 influx: list[tuple[Any, ...]]) -> None:
    class R(Regel):
        def start(self) -> None:
            self.bei_allen("akku/+", self.neu, ablauf=False)

        def neu(self, topic: str, wert: int) -> None:
            self.influx("akku", {"topic": topic}, {"value": wert})
    R()
    for wert in range(15):
        await broker.empfange("akku/soc", str(wert))
    await broker.empfange("akku/volt", "52")
    laeufe.melde_viele("test_laeufe.py")
    await broker.empfange("akku/volt", "53")
    laeufe.melde_viele("test_laeufe.py")
    assert len(gemeldet) == 1 + 2 + 1             # Start, zwei Topics, danach nur das geänderte
    for d in gemeldet:
        protokoll.dazu_viele(d) if "gruppe" in d else protokoll.dazu(d)
    [v] = protokoll.zusammengefasst("test_laeufe.py")
    soc, volt = v["gruppen"]
    assert (v["anzahl"], v["topics"], soc["anzahl"], soc["wert"], volt["wert"]) == (17, 2, 15, "14", "53")
    assert [d["wert"] for d in soc["davor"]] == [str(w) for w in range(13, 3, -1)]
    assert soc["schritte"][0]["text"] == "akku akku/soc: value 14"
    assert protokoll.zusammengefasst()[0]["gruppen"] == []
    assert [g["topic"] for g in protokoll.zusammengefasst(suche="VOLT")[0]["gruppen"]] == ["akku/volt"]
    assert "akku/soc = 14 (15 Aufrufe, der letzte)" in als_text(v["gruppen"])
    assert protokoll.zuletzt["test_laeufe.py"] == volt["zeit"]
    protokoll.dazu({**gemeldet[0], "lauf": "neu"})    # Neustart: die Zählung beginnt von vorn
    assert protokoll.viele == {}
