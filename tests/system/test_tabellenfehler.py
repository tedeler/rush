from pathlib import Path

import pytest
from ruamel.yaml import YAML

from haus import tabellen

WURZEL = Path(__file__).parents[2]


def test_logging_yml() -> None:
    """HABApp startet nicht, wenn einem Logger 'handlers' fehlt."""
    konfig = YAML(typ="safe").load((WURZEL / "habapp/logging.yml").read_text("utf-8"))
    assert all(logger.get("handlers") for logger in konfig["loggers"].values())


GUT = "{von: a/b, nach: haus/x, typ: zahl, beispiele: [{roh: '1', wert: 1}]}"


@pytest.mark.parametrize("yaml,meldung", [
    (f"werte: [{GUT}, {GUT}]", "doppelt"),
    (f"werte: [{GUT.replace('a/b', 'a/#')}]", "einzelnes Topic"),
    (f"werte: [{GUT.replace('haus/x', 'x')}]", "beginnt mit haus/"),
    (f"werte: [{GUT.replace('zahl', 'zal')}]", "gibt es nicht"),
    (f"werte: [{GUT.replace('typ', 'optionen: {mim: 1}, typ')}]", "unbekannt mim"),
    (f"werte: [{GUT.replace('typ', 'stumm: 1, typ')}]", "unbekannt stumm"),
    ("werte: [{von: a/b, nach: haus/x, typ: zahl, beispiele: []}]", "mindestens ein Beispiel"),
    ("werte: 5", "Liste erwartet"),
    ("befehle: [{von: haus/x, nach: a/b}]", "/set"),
])
def test_tabellenfehler(tmp_path: Path, yaml: str, meldung: str) -> None:
    (tmp_path / "t.yml").write_text(yaml, "utf-8")
    with pytest.raises(tabellen.TabellenFehler, match=meldung):
        tabellen.topics(tmp_path / "t.yml")
