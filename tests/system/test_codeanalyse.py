"""Vervollständigung, Parameter und Fehler im Editor."""
from pathlib import Path

import jedi
import pytest

from zentrale import codeanalyse, codehilfe

VORLAGEN = Path(__file__).parents[2] / "zentrale/vorlagen"
PFAD = "skripte/regeln/probe.py"
KOPF = '"""Größe 🌡"""\nfrom haus.regel import Regel\n\n\nclass Probe(Regel):\n    def start(self) -> None:\n        '
ENDE = "\n\n    def neu(self, wert: float) -> None:\n        pass\n\n    def ohne(self) -> None:\n        pass\n\n\nProbe()\n"


@pytest.fixture(scope="module", autouse=True)
def cache_im_test(tmp_path_factory: pytest.TempPathFactory) -> None:
    jedi.settings.cache_directory = str(tmp_path_factory.mktemp("jedi"))


def an(zeile: str, kopf: str = KOPF, ende: str = ENDE) -> tuple[str, int]:
    """Quelltext mit dieser Zeile in start() und die Stelle von | darin, wie der Browser sie zählt"""
    text = kopf + zeile + ende
    return text.replace("|", "", 1), len(text[:text.index("|")].encode("utf-16-le")) // 2


def funde(zeile: str, kopf: str = KOPF, ende: str = ENDE, pfad: str = PFAD) -> list[tuple[str, str, str]]:
    """[(Stufe, markierter Text, Meldung)]"""
    text = kopf + zeile + ende
    roh = text.encode("utf-16-le")
    return [(f["stufe"], roh[f["von"] * 2:f["bis"] * 2].decode("utf-16-le"), f["text"])
            for f in codeanalyse.pruefe(text, pfad)["funde"]]


def test_befehle_stehen_mit_beschreibung_vorn() -> None:
    text, stelle = an("self.|be")
    namen = {n["name"]: n for n in codeanalyse.vervollstaendige(text, PFAD, stelle)["namen"]}
    assert namen["bei"]["befehl"] and "bei jeder Nachricht" in namen["bei"]["doku"]
    assert namen["bei"]["parameter"] == ["topic", "funktion"]
    assert namen["bei"]["rang"] > namen["neu"]["rang"] > namen["run"]["rang"]
    assert not {"mqtt", "listen_event", "openhab", "_rufe", "__init__"} & set(namen)


def test_benannte_parameter_und_module() -> None:
    text, stelle = an("self.befehl('a', 1, 'b', |)")
    assert "bei_fehler=" in {n["name"] for n in codeanalyse.vervollstaendige(text, PFAD, stelle)["namen"]}
    text, stelle = an("|", "from haus.", "")
    assert "influx" in {n["name"] for n in codeanalyse.vervollstaendige(text, PFAD, stelle)["namen"]}


async def test_eigener_prozess_kennt_die_fixtures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Wie im Betrieb: Der Prozess startet bei Bedarf, übersteht seinen Abbruch und endet."""
    text, stelle = an("|", "async def test_a(broker):\n    broker.", "\n")
    gemeldet = []
    monkeypatch.setattr(codehilfe, "DATEN", tmp_path)      # im Image ist der eigene Ordner nicht beschreibbar
    hilfe = codehilfe.Codehilfe(lambda text, stufe: gemeldet.append(text))
    try:
        for _ in range(2):
            antwort = await hilfe.frage("vervollstaendige", text=text, pfad="skripte/tests/test_probe.py", stelle=stelle)
            assert {"empfange", "warte", "werte"} <= {n["name"] for n in antwort["namen"]}
            hilfe._prozess.kill()
            await hilfe._prozess.wait()
    finally:
        await hilfe.beende()
    assert gemeldet == []


def test_signatur_zeigt_den_aktuellen_parameter() -> None:
    s = codeanalyse.signatur(*_mit_pfad("self.wenn('haus/a', |)"))
    assert s["name"] == "wenn" and s["parameter"][s["nr"]] == "funktion: Reaktion"
    assert "groesser: float = …" in s["parameter"]
    s = codeanalyse.signatur(*_mit_pfad("self.wenn('haus/a', self.neu, einmal=|)"))
    assert s["parameter"][s["nr"]] == "einmal: bool = False"
    assert codeanalyse.signatur(*_mit_pfad("x = 1|")) == {}


def _mit_pfad(zeile: str) -> tuple[str, str, int]:
    text, stelle = an(zeile)
    return text, PFAD, stelle


def test_doku_beim_zeigen() -> None:
    assert codeanalyse.doku(*_mit_pfad("self.se|it('haus/a')"))["titel"] == "seit(topic: str, meldung: bool = False) -> float | None"
    d = codeanalyse.doku(*_mit_pfad("self.ta|eglich('07:30', self.ohne)"))
    assert d["titel"] == "taeglich(uhrzeit: str, funktion: Aktion, nur: Tag | None = None)" and "07:30" in d["doku"]


def test_vorlagen_und_baukasten_sind_sauber() -> None:
    for datei in VORLAGEN.glob("*.py"):
        ordner = "tests" if datei.name.startswith("test_") else "regeln"
        assert codeanalyse.pruefe(datei.read_text("utf-8"), f"skripte/{ordner}/{datei.name}")["funde"] == [], datei.name


@pytest.mark.parametrize("zeile, stufe, stelle, meldung", [
    ("self.wen('haus/a', self.neu)", "error", "wen", "self.wen gibt es nicht. Meinst du wenn?"),
    ("self.wenn('haus/a', self.neu, grösser=3)", "error", "grösser=3", "wenn kennt grösser nicht. Meinst du groesser?"),
    ("self.bei('haus/a')", "error", "self.bei", "Bei bei fehlt funktion"),
    ("self.bei('haus/ä🌡', self.neu())", "error", "self.neu()", "self.neu ohne Klammern angeben, sonst läuft es sofort"),
    ("self.bei('haus/a', self.ohne)", "error", "self.ohne",
     "Diese Funktion bekommt von bei genau einen Wert, nimmt aber keinen"),
    ("self.timer(5, self.neu)", "error", "self.neu", "Diese Funktion bekommt von timer keinen Wert, nimmt aber 1"),
    ("self.bei('tele/+/SENSOR', self.neu)", "error", "'tele/+/SENSOR'", "Platzhalter gehen nur mit self.bei_allen"),
    ("self.mqtt.publish('haus/a', 1)", "warning", "self.mqtt.publish",
     "Bitte self.sende benutzen, sonst fehlt die Nachricht im Ablauf"),
    ("self.sende('haus/a/set', 'ON', behalten=True)", "warning", "True",
     "Befehle nicht behalten, sonst wiederholt sie der Broker nach jedem Neustart"),
    ("print(wert)", "error", "wert", "wert gibt es hier nicht"),
    ("self.bei('haus/a', self.neu", "error", "(", "Die Klammer ( wird nicht geschlossen"),
])
def test_fehler(zeile: str, stufe: str, stelle: str, meldung: str) -> None:
    gefunden = funde(zeile)
    assert len(gefunden) == 1, gefunden
    assert gefunden[0][0] == stufe and gefunden[0][2] == meldung
    assert gefunden[0][1].startswith(stelle)


@pytest.mark.parametrize("zeile", [
    "self.bei('haus/a', lambda w: self.sende('haus/b', w))",
    "self.bei('haus/a', self.gebuendelt(5, self.neu))",
    "self.wenn('haus/a', self.neu, feld='x.y', groesser=3, einmal=True)",
    "self.nacheinander(self.ohne, 5, lambda: self.sende('haus/b/set', 'ON'))",
    "self.bei_allen('tele/+/SENSOR', lambda topic, wert: self.log.info(topic))",
    "self.an: bool | None = None; self.an = None",
    "self.zaehler = 0; self.zaehler += 1; self.run.soon(self.ohne)",
])
def test_richtiges_bleibt_ohne_hinweis(zeile: str) -> None:
    assert funde(zeile) == []


def test_fehlende_instanz_und_sleep() -> None:
    ohne = funde("pass", ende="\n")
    assert ohne == [("warning", "Probe", "Das Skript läuft so nicht. Am Ende der Datei fehlt die Zeile Probe()")]
    assert "nacheinander" in funde("time.sleep(5)", "import time\n" + KOPF)[0][2]


@pytest.mark.parametrize("typ", ["", ": str"])
def test_topics_zum_nachsehen(typ: str) -> None:
    text = KOPF.replace("\n\n\nclass", f"\n\nEIN{typ} = 'haus/ein'\n\n\nclass") + \
        "self.bei(EIN, self.neu)\n        self.sende('haus/licht/set', 1)\n        self.sende('haus/neu', 1)" \
        "\n        self.gilt('haus/neu', gleich=1)" + ENDE
    assert [(t["topic"], t["art"]) for t in codeanalyse.pruefe(text, PFAD)["topics"]] == [
        ("haus/ein", "liest"), ("haus/licht/set", "sendet")]


def test_halbfertiges_bringt_nichts_durcheinander() -> None:
    for text in ("", "class", "self.", 'x = """', "def f(:\n", "\t x", "🌡"):
        for stelle in (0, len(text.encode("utf-16-le")) // 2, 99):
            codeanalyse.vervollstaendige(text, PFAD, stelle)
            codeanalyse.signatur(text, PFAD, stelle)
            codeanalyse.doku(text, PFAD, stelle)
        codeanalyse.pruefe(text, PFAD)


OHNE_TYPEN = '''"""Größe 🌡"""
from haus.regel import Regel, einsetzen


class Alt(Regel):
    def start(self):
        self.an = None
        self.bei_allen("a/+", self.zwei)

    def zwei(self, name, inhalt,
             n=3):   # Klammer )
        self.sende(name, einsetzen("{wert}", inhalt))

    def gilt_es(self, _wert, sonst):
        return True


Alt()
'''


def _ergaenzt(text: str) -> str:
    roh = text.encode("utf-16-le")
    for a in reversed(codeanalyse.pruefe(text, PFAD)["typen"]):
        roh = roh[:a["von"] * 2] + a["text"].encode("utf-16-le") + roh[a["bis"] * 2:]
    return roh.decode("utf-16-le")


def test_fehlende_typen_werden_gezeigt_und_ergaenzt() -> None:
    texte = [f["text"] for f in codeanalyse.pruefe(OHNE_TYPEN, PFAD)["funde"]]
    assert texte == [
        "Hier fehlen Typen: vor dem Doppelpunkt -> None",
        "Was in self.an stehen wird, ist nicht zu sehen. Bitte angeben, zum Beispiel self.an: float | None",
        "Hier fehlen Typen: name: str, inhalt: Wert, n: int, vor dem Doppelpunkt -> None",
        "Hier fehlen Typen: _wert: Wert, sonst: …, vor dem Doppelpunkt -> bool"]
    neu = _ergaenzt(OHNE_TYPEN)
    assert "import Regel, Wert, einsetzen\n" in neu and "def start(self) -> None:" in neu
    assert "def zwei(self, name: str, inhalt: Wert,\n             n: int = 3) -> None:   # Klammer )" in neu
    assert "def gilt_es(self, _wert: Wert, sonst) -> bool:" in neu
    assert _ergaenzt(neu) == neu
    assert [f["text"] for f in codeanalyse.pruefe(neu, PFAD)["funde"]] == [texte[1], "Hier fehlen Typen: sonst: …"]


def test_tests_und_baukasten_brauchen_keine_typen() -> None:
    assert codeanalyse.pruefe("async def test_a(broker):\n    pass\n", "skripte/tests/test_a.py")["funde"] == []
    assert codeanalyse.pruefe(OHNE_TYPEN + "\n# Baukasten: {}\n", PFAD)["funde"] == []


@pytest.mark.parametrize("typ, name", [
    ("Wert", "startswith"), ("float", "is_integer"), ("dict[str, float]", "items"), ("str | None", "upper")])
def test_vorschlaege_kennen_den_typ(typ: str, name: str) -> None:
    text = KOPF.replace("import Regel", "import Regel, Wert") + "pass" + ENDE.replace("float", typ).replace("pass", "wert.", 1)
    stelle = len(text[:text.index("wert.") + 5].encode("utf-16-le")) // 2
    assert name in {n["name"] for n in codeanalyse.vervollstaendige(text, PFAD, stelle)["namen"]}


def test_vorschlaege_kennen_das_ergebnis_der_befehle() -> None:
    for aufruf, name in (("self.seit('haus/a')", "is_integer"), ("self.timer(5, self.ohne)", "starte"), ("self.lies('lampe')", "upper")):
        text, stelle = an(f"{aufruf}.|")
        assert name in {n["name"] for n in codeanalyse.vervollstaendige(text, PFAD, stelle)["namen"]}, aufruf


def test_alle_befehle_haben_typen() -> None:
    for b in codeanalyse.befehle().values():
        assert all(":" in p for p in b.mit_typen), b.signatur
