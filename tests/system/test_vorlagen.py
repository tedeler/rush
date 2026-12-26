"""Jede Vorlage besteht ihren mitgelieferten Test."""
import inspect
import runpy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from conftest import Broker

ORDNER = Path(__file__).parents[2] / "zentrale/vorlagen"
FAELLE = [(t.name.removeprefix("test_"), name, f) for t in sorted(ORDNER.glob("test_*.py"))
          for name, f in runpy.run_path(str(t)).items() if name.startswith("test_")]


def test_zu_jeder_vorlage_gibt_es_einen_test() -> None:
    assert {f[0] for f in FAELLE} == {v.name for v in ORDNER.glob("*.py") if not v.name.startswith("test_")}


@pytest.mark.parametrize("vorlage,name,test", FAELLE, ids=[f"{v}-{n}" for v, n, _ in FAELLE])
async def test_vorlage(vorlage: str, name: str, test: Callable[..., Any], broker: Broker, influx: list[tuple[Any, ...]],
                       caplog: pytest.LogCaptureFixture, geraete: Callable[[], dict[str, dict[str, Any]]]) -> None:
    moeglich = {"geraete": geraete, "broker": broker, "influx": influx, "caplog": caplog,
                "skript": lambda datei: runpy.run_path(str(ORDNER / vorlage))}
    await test(**{n: moeglich[n] for n in inspect.signature(test).parameters})
