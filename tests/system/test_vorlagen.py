"""Jede Vorlage besteht ihren mitgelieferten Test."""
import inspect
import runpy
from pathlib import Path

import pytest

ORDNER = Path(__file__).parents[2] / "zentrale/vorlagen"
FAELLE = [(t.name.removeprefix("test_"), name, f) for t in sorted(ORDNER.glob("test_*.py"))
          for name, f in runpy.run_path(str(t)).items() if name.startswith("test_")]


def test_zu_jeder_vorlage_gibt_es_einen_test():
    assert {f[0] for f in FAELLE} == {v.name for v in ORDNER.glob("*.py") if not v.name.startswith("test_")}


@pytest.mark.parametrize("vorlage,name,test", FAELLE, ids=[f"{v}-{n}" for v, n, _ in FAELLE])
async def test_vorlage(vorlage, name, test, broker, influx, caplog):
    moeglich = {"broker": broker, "influx": influx, "caplog": caplog,
                "skript": lambda datei: runpy.run_path(str(ORDNER / vorlage))}
    with caplog.at_level("INFO"):
        await test(**{n: moeglich[n] for n in inspect.signature(test).parameters})
