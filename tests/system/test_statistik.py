import json
import time
from pathlib import Path
from typing import Any

import pytest

from zentrale.statistik import Statistik, format_von


@pytest.mark.parametrize("text,fmt", [
    ("21.5", "Zahl"), ("-3", "Zahl"), ("1e3", "Zahl"), ("21,5", "Zahl mit Komma"), ("1.234,5", "Zahl mit Komma"),
    ("21,5 °C", "Zahl mit Einheit"), ("230 V", "Zahl mit Einheit"), ("12 m²", "Zahl mit Einheit"),
    ("ON", "Schalter ON/OFF"), ("off", "Schalter on/off"), ("Offline", "Schalter Online/Offline"),
    ("2026-12-26T12:00:00Z", "Zeitpunkt"), ("12:30", "Zeitpunkt"), ("192.168.1.5", "Text"),
    ("00158d0001a2", "Text"), ("Hallo", "Text"), ("1,2,3", "Text"), ("", "Leer"), (" ", "Leer"),
])
def test_format(text: str, fmt: str) -> None:
    assert format_von(text) == fmt


@pytest.fixture
def s(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:       # Statistik mit einer Uhr zum Stellen: zeit
    s: Any = Statistik(tmp_path / "s.json")
    s.zeit = 1000.0
    monkeypatch.setattr(time, "time", lambda: s.zeit)
    s.verbunden("a:1883")
    return s


def test_zaehlt_formate_felder_und_takt(s: Any) -> None:
    for _ in range(5):
        s.zeit += 60
        s.merke("tele/bad", b'{"AM2301":{"Temperature":21.5},"Ort":"Bad","an":true}', False)
    s.merke("x", b"\xff\x00", False)
    t = s.topics["tele/bad"]
    assert (t["anzahl"], t["formate"], t["takt"]) == (5, {"JSON-Objekt": 5}, 60)
    assert t["felder"] == {"AM2301.Temperature": "Zahl", "Ort": "Text", "an": "Schalter true/false"}
    assert s.topics["x"]["formate"] == {"Binärdaten": 1}
    a = s.auswertung()
    assert (a["topics"], a["nachrichten"], a["je_minute"]) == (2, 6, 1.0)
    assert {b["name"] for b in a["bereiche"]} == {"tele", "x"}


def test_gespeichertes_zaehlt_nicht_mehrfach(s: Any) -> None:
    for _ in range(3):
        s.merke("a", b"1", True)
    assert s.topics["a"]["anzahl"] == 0 and s.topics["a"]["formate"] == {"Zahl": 1}
    s.auswertung()


def test_getrennte_zeit_verfaelscht_den_takt_nicht(s: Any) -> None:
    s.merke("a", b"1", False)
    s.zeit += 10
    s.merke("a", b"1", False)
    s.zeit += 5000
    s.verbunden("a:1883")
    s.merke("a", b"1", False)
    assert s.topics["a"]["takt"] == 10


def test_auffaelligkeiten(s: Any) -> None:
    for topic, wert in [("a", "21,5"), ("a", "ON"), ("/b", "off"), ("Bad/t", "1"), ("bad/t", "2"), ("c d", "x")]:
        s.merke(topic, wert.encode(), False)
    funde = {f["titel"]: f["topics"] for f in s.auswertung()["auffaellig"]}
    assert funde == {"Wechselndes Format": ["a"], "Schalter verschieden geschrieben": [],
                     "Zahlen mit Komma oder Einheit": ["a"], "Fast gleiche Namen": ["Bad/t", "bad/t"],
                     "Beginnt mit /": ["/b"], "Leerzeichen im Namen": ["c d"]}


def test_beispiele_ohne_zugangsdaten(s: Any) -> None:
    s.merke("geraet", b'{"wifi":{"ssid":"Heim","password":"geheim"},"liste":[{"token":"abc"}],"t":1}', False)
    s.merke("geraet/api_key", b"abc", False)
    assert json.loads(s.topics["geraet"]["beispiel"]) == {
        "wifi": {"ssid": "***", "password": "***"}, "liste": [{"token": "***"}], "t": 1}
    assert s.topics["geraet/api_key"]["beispiel"] == "***"


def test_ueberdauert_neustart_und_beginnt_bei_anderem_broker_neu(s: Any) -> None:
    s.merke("a", b"1", False)
    s.sichere()
    neu = Statistik(s.datei)
    neu.verbunden("a:1883")
    neu.merke("a", b"2", False)
    assert neu.topics["a"]["anzahl"] == 2
    neu.verbunden("b:1883")
    assert neu.topics == {}
    s.datei.write_text("kaputt")
    assert Statistik(s.datei).topics == {}


def test_text_fuer_ki(s: Any) -> None:
    for name in "abcde":
        s.merke(f"victron/N/1/{name}", b'{"value":1.5}', False)
    s.merke("geraet", b'{"password":"geheim"}', False)
    s.merke("licht", b"ON", False)
    s.zeit += 30
    s.merke("licht", b"1", False)
    s.merke("x\ny", b"Zeile\nzwei", False)
    text = s.als_text()
    assert '- victron/N/1/{a, b, c, d, e} | JSON-Objekt | Felder: value: Zahl | Beispiel: {"value": 1.5}' in text
    assert "- licht | Schalter ON/OFF / Zahl | alle 30 s | Beispiel: 1" in text
    assert "Wechselndes Format (1)" in text and "geheim" not in text
    assert "Zeile zwei" in text


def test_text_bleibt_handlich(s: Any) -> None:
    for i in range(1600):
        s.merke(f"g{i}/wert", b"1", False)
    assert "und 100 weitere Zeilen" in s.als_text()
    assert "Keine." in Statistik(s.datei.with_name("leer.json")).als_text()
