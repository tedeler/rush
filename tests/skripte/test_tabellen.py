"""Prüft die echten Tabellen und jede Regeldatei. Neue Zeilen in topics.yml sind damit automatisch getestet."""
import runpy
from pathlib import Path
from typing import Any

import pytest

from conftest import Broker, wie_vom_broker
from haus import tabellen

WERTE, _ = tabellen.topics()
FAELLE = [(e, b) for e in WERTE for b in e["beispiele"]]
WURZEL = Path(__file__).parents[2]
REGELN = [WURZEL / "habapp/rules/system.py", *sorted((WURZEL / "skripte/regeln").rglob("*.py"))]


@pytest.mark.parametrize("eintrag,beispiel", FAELLE, ids=[e["nach"] for e, _ in FAELLE])
def test_beispiel(eintrag: dict[str, Any], beispiel: dict[str, Any]) -> None:
    assert tabellen.wandle(eintrag, wie_vom_broker(beispiel["roh"])) == beispiel["wert"]


def test_dienste() -> None:
    tabellen.dienste()


def test_datenpunkte_und_szenen() -> None:
    tabellen.szenen(tabellen.datenpunkte())


def test_dateinamen_nur_einmal_vergeben() -> None:
    """Ein Skript heißt überall nach seiner Datei, auch wenn es in einem Ordner liegt."""
    orte = {}
    for datei in REGELN[1:]:
        orte.setdefault(datei.name, []).append(str(datei.relative_to(WURZEL)))
    doppelt = [" und ".join(o) for o in orte.values() if len(o) > 1]
    assert not doppelt, f"Dateinamen müssen eindeutig sein: {', '.join(doppelt)}"


@pytest.mark.parametrize("datei", REGELN, ids=lambda d: d.name)
async def test_laedt(datei: Path, broker: Broker) -> None:
    runpy.run_path(str(datei))
