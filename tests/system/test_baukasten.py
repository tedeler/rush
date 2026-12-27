"""Jeder Bauplan muss ein Skript ergeben, dessen erzeugter Test besteht."""
import inspect
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import conftest
from conftest import Broker
from haus.regel import Regel, passt
from zentrale.baukasten import dateiname, erzeuge, lies_plan
from zentrale.meldung import Meldung


def nachricht(topic: str = "sensor/a", **mehr: Any) -> dict[str, Any]:
    return {"art": "nachricht", "topic": topic, "beispiel": "ON", **mehr}


def senden(topic: str = "licht/set", wert: str = "ON", **mehr: bool) -> dict[str, Any]:
    return {"art": "senden", "topic": topic, "wert": wert, **mehr}


JSON = '{"AM2301":{"Temperature":21.5,"ok":true},"liste":[{"x":1}]}'
WARTEN = {"art": "warten", "sekunden": 300}
PLAENE = {
    "einfach": ([nachricht(vergleich="gleich", wert="ON")], [], [senden()]),
    "jede_nachricht": ([nachricht()], [], [senden(wert="Wert: {wert}")]),
    "aenderung": ([nachricht(einmal=True, beispiel="21.0")], [], [senden(wert='{"t": {wert}}', behalten=True)]),
    "feld_groesser": ([nachricht(feld="AM2301.Temperature", vergleich="groesser", wert="25,5", einmal=True,
                                 beispiel=JSON)], [], [senden(wert='{"state":"ON"}'), senden("b/set", "{wert}")]),
    "feld_wahr": ([nachricht(feld="AM2301.ok", vergleich="gleich", wert="true", beispiel=JSON)], [], [senden(wert="{wert}")]),
    "feld_in_liste": ([nachricht(feld="liste.0.x", vergleich="kleiner", wert="0", beispiel=JSON)], [], [senden()]),
    "feld_ohne_beispiel": ([nachricht(feld="a.b", vergleich="gleich", wert="7", beispiel="")], [], [senden()]),
    "ungleich": ([nachricht(vergleich="ungleich", wert="ON")], [], [senden()]),
    "warten": ([nachricht(vergleich="gleich", wert="ON")], [], [senden(), WARTEN, senden(wert="OFF"), WARTEN]),
    "bedingungen": ([nachricht(vergleich="gleich", wert="ON")],
                    [nachricht("lux", vergleich="kleiner", wert="50", beispiel="80 lx"),
                     nachricht("lux", vergleich="groesser", wert="10", beispiel="80 lx"),
                     nachricht("modus", vergleich="ungleich", wert="Urlaub", beispiel="Urlaub"),
                     {"art": "zeitfenster", "von": "22:00", "bis": "06:00"}], [senden()]),
    "nur_an_arbeitstagen": ([{"art": "uhrzeit", "uhrzeit": "06:30"}], [{"art": "tag", "tag": "arbeitstag"}], [senden()]),
    "bedingung_auf_ausloeser": ([nachricht("klima", feld="t", vergleich="groesser", wert="20", beispiel='{"t":1,"f":2}')],
                                [nachricht("klima", feld="f", vergleich="kleiner", wert="1", beispiel='{"t":1,"f":2}')],
                                [senden()]),
    "alles_gemischt": ([nachricht(vergleich="gleich", wert="ON"), {"art": "uhrzeit", "uhrzeit": "07:30"},
                        {"art": "sonne", "ereignis": "untergang", "versatz": -30}, {"art": "alle", "sekunden": 900}],
                       [], [senden(), WARTEN, senden(wert="")]),
    "sonnenaufgang": ([{"art": "sonne", "ereignis": "aufgang"}], [], [senden()]),
    "sonderzeichen": ([nachricht('a "b"/ü\\n', vergleich="gleich", wert='x"y\\z\'')], [], [senden(wert='zeile\n"""ende\\')]),
}


def plan(name: str) -> dict[str, Any]:
    a, b, c = PLAENE[name]
    return {"titel": name.replace("_", " "), "ausloeser": a, "bedingungen": b, "aktionen": c}


FAELLE = [(n, i) for n, (a, *_) in PLAENE.items() for i in range(1, len(a) + 1)]


@pytest.mark.parametrize("name,nr", FAELLE)
async def test_erzeugter_test_besteht(name: str, nr: int, tmp_path: Path, broker: Broker,
                                       skript: Callable[[str], dict[str, Any]], ohne: Callable[..., None],
                                       monkeypatch: pytest.MonkeyPatch) -> None:
    x = erzeuge(plan(name))
    (tmp_path / x["datei"]).write_text(x["skript"], "utf-8")
    monkeypatch.setattr(conftest, "REGELN", tmp_path)
    raum = {}
    exec(compile(x["test"], "test", "exec"), raum)
    test = raum[f"test_ausloeser_{nr}"]
    fixtures = {"broker": broker, "skript": skript, "ohne": ohne}
    await test(**{n: fixtures[n] for n in inspect.signature(test).parameters})
    assert lies_plan(x["skript"], x["datei"])["titel"] == name.replace("_", " ")


ALT = '''"""einfach

Wenn sensor/a ist ON, dann ON an licht/set."""
from haus.regel import Regel


class Einfach(Regel):
    def start(self):
        self.wenn("sensor/a", self.ausfuehren, gleich="ON")

    def ausfuehren(self, wert=None):
        self.sende("licht/set", "ON")


Einfach()
'''


def test_skript_ohne_typen_oeffnet_weiter_im_baukasten() -> None:
    """So hat der Baukasten geschrieben, bevor es Typen gab."""
    x = erzeuge(plan("einfach"))
    assert "def ausfuehren(self, wert: Wert = None) -> None:" in x["skript"]
    alt = ALT + "\n" + x["skript"].rstrip().rpartition("\n")[2] + "\n"
    assert lies_plan(alt, "einfach.py")["titel"] == "einfach"


def test_von_hand_geaendert_oeffnet_nicht_im_baukasten() -> None:
    x = erzeuge(plan("einfach"))
    assert lies_plan(x["skript"], x["datei"])
    assert lies_plan(x["skript"].replace("licht/set\", \"ON", "licht/set\", \"OFF"), x["datei"]) is None
    assert lies_plan("x = 1\n", "x.py") is None


@pytest.mark.parametrize("aenderung,meldung", [
    ({"ausloeser": []}, "fehlt ein Auslöser"), ({"aktionen": [WARTEN]}, "fehlt eine Aktion"), ({"titel": " "}, "Name"),
    ({"aktionen": [senden("sensor/a")]}, "endlos"), ({"ausloeser": [nachricht("a/#")]}, "einzelnes Topic"),
    ({"ausloeser": [nachricht(vergleich="groesser", wert="viel")]}, "keine Zahl"),
    ({"ausloeser": [{"art": "uhrzeit", "uhrzeit": "25:00"}]}, "Uhrzeit wie"),
    ({"bedingungen": [{"art": "tag", "tag": "werktag"}]}, "Art von Tag"),
    ({"ausloeser": [{"art": "alle", "sekunden": 60}], "aktionen": [senden(), WARTEN, senden()]}, "dauert länger"),
    ({"ausloeser": [{"art": "alle", "sekunden": 60}], "aktionen": [senden(wert="{wert}")]}, "Zeitpunkt"),
    ({"bedingungen": [nachricht("x", vergleich="groesser", wert="5"), nachricht("x", vergleich="kleiner", wert="3")]},
     "widersprechen"),
])
def test_unvollstaendige_plaene(aenderung: dict[str, Any], meldung: str) -> None:
    with pytest.raises(Meldung, match=re.escape(meldung)):
        erzeuge({**plan("einfach"), **aenderung})


def test_dateiname() -> None:
    assert dateiname("Flur: Licht für Gäste!") == "flur_licht_fuer_gaeste"
    assert dateiname("3 Uhr") == "skript_3_uhr"


def test_passt() -> None:
    assert passt("on", gleich="ON") and passt(True, gleich="true") and passt("21,5 °C", groesser=21)
    assert passt(1, gleich="1.0") and not passt("Text", groesser=0) and not passt("ON", ungleich="on")


async def test_gespeicherte_nachrichten_loesen_nicht_aus(broker: Broker) -> None:
    rufe = []

    class R(Regel):
        def start(self) -> None:
            self.wenn("t", rufe.append, groesser=20, einmal=True)
            self.wenn("t", lambda w: rufe.append("jede"))
    R()
    await broker.empfange("t", "25", gespeichert=True)
    await broker.empfange("t", "26")          # war schon über 20
    assert rufe == ["jede"]
    await broker.empfange("t", "10")
    await broker.empfange("t", "30")
    assert sorted(map(str, rufe)) == ["30", "jede", "jede", "jede"]


async def test_neuer_ausloeser_beginnt_von_vorn(broker: Broker) -> None:
    class R(Regel):
        def start(self) -> None:
            self.wenn("t", self.los)

        def los(self, wert: int) -> None:
            self.nacheinander(lambda: self.sende("x", "ON"), 60, lambda: self.sende("x", "OFF"))
    R()
    await broker.empfange("t", "1")
    await broker.warte(40)
    await broker.empfange("t", "1")
    await broker.warte(40)
    assert broker.werte("x") == ["ON", "ON"]
    await broker.warte(30)
    assert broker.werte("x") == ["ON", "ON", "OFF"]


async def test_bedingung_ohne_bekannten_wert(broker: Broker) -> None:
    r = Regel()
    assert not r.gilt("lampe", ungleich="ON")
    await broker.empfange("lampe", "OFF")
    assert r.gilt("lampe", ungleich="ON")
