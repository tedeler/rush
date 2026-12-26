"""Gerätegruppen in Python: self.erkenne()"""
from collections.abc import Callable
from typing import Any

import pytest

from conftest import Broker
from haus import laeufe, regel
from haus.regel import Geraet, Regel


def gruppe(funktion: Callable[..., Any]) -> Regel:
    class Gruppe(Regel):
        def start(self) -> None:
            self.erkenne(funktion)
    return Gruppe()


async def test_alte_und_neue_topics(broker: Broker, geraete: Callable[[], dict[str, dict[str, Any]]]) -> None:
    gefragt = []

    def finde(topic: str, wert: dict[str, int]) -> Geraet | None:
        gefragt.append((topic, wert))
        return Geraet(topic, topic, f"{topic}/set") if topic.startswith("a/") and "v" in wert else None
    await broker.empfange("a/1", '{"v": 1}')
    gruppe(finde)
    await broker.empfange("a/2", '{"x": 1}')
    await broker.empfange("a/2", '{"v": 1}')      # das Feld kommt erst mit der zweiten Nachricht
    for _ in range(9):
        await broker.empfange("b/1", '{"v": 1}')
        await broker.empfange("a/1", '{"v": 2}')
    assert set(geraete()) == {"a/1", "a/2"}
    assert len([t for t, _ in gefragt if t == "b/1"]) == regel.VERSUCHE and len([t for t, _ in gefragt if t == "a/1"]) == 1


async def test_meldet_gesammelt(broker: Broker, geraete: Callable[[], dict[str, dict[str, Any]]], monkeypatch: pytest.MonkeyPatch) -> None:
    gemeldet = []
    monkeypatch.setattr(laeufe, "melde", lambda art, daten: gemeldet.append(daten) if art == "erkannt" else None)
    gruppe(lambda topic, wert: [Geraet(topic, topic), Geraet(f"{topic} hell", topic, feld="hell")])
    await broker.empfange("a", "1")
    await broker.empfange("b", "1")
    await broker.warte(2)
    assert [len(d["geraete"]) for d in gemeldet] == [4] and gemeldet[0]["skript"] == "test_erkenne.py"


async def test_fehler_kommt_nur_einmal(broker: Broker, geraete: Callable[[], dict[str, dict[str, Any]]],
                                      caplog: pytest.LogCaptureFixture) -> None:
    gruppe(lambda topic, wert: "kein Gerät")
    for n in range(5):
        await broker.empfange(f"a/{n}", "1")
    assert len([e for e in caplog.records if e.levelname == "ERROR"]) == 1 and geraete() == {}
