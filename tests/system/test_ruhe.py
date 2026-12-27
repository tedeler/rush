"""Stummschalten und Wartung: wann die Überwachung schweigt und was sie danach nachholt"""
import datetime
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiomqtt import Message, Topic
from ruamel.yaml import YAML

from haus import tabellen as haus
from zentrale import tabellen
from zentrale.alarme import Alarme
from zentrale.benachrichtigung import zeitzone
from zentrale.hosts import Hosts
from zentrale.ruhe import Ruhe, gehoert_zu, laeuft_bis
from zentrale.stoerungen import Stoerungen


def um(text: str) -> float:
    return datetime.datetime.fromisoformat(text).replace(tzinfo=zeitzone()).timestamp()


@pytest.fixture
def s(tmp_path: Path) -> SimpleNamespace:
    s: Any = SimpleNamespace(jetzt=um("2026-01-05T12:00"), zeilen=[])      # ein Montag
    protokoll: Any = SimpleNamespace(dazu=lambda stufe, _quelle, text, problem=None: s.zeilen.append((stufe, text)))
    s.alarme = Alarme(tmp_path / "alarme.json", lambda *a: pytest.fail(str(a)), lambda: s.jetzt)
    s.neu = lambda: Ruhe(tmp_path / "stumm.json", lambda *a: None, lambda: s.jetzt)
    s.ruhe = s.neu()
    s.x = Stoerungen(protokoll, s.alarme, s.ruhe)
    return s


def test_stumm_wird_nachgeholt(s: SimpleNamespace) -> None:
    s.ruhe.stelle("dienst/gitea", s.jetzt + 3600)
    for _ in range(3):
        s.x.setze("dienst/gitea", "gitea", "gestört", "HTTP 502")
    assert s.zeilen == [("INFO", "gitea: gestört (HTTP 502). Keine Meldung, stumm bis 05.01. 13:00")]
    assert s.alarme.offen("dienst/gitea") is None
    s.x.setze("dienst/anderer", "anderer", "gestört")
    assert s.zeilen.pop() == ("ERROR", "anderer: gestört")
    s.jetzt += 3600
    s.x.runde()
    s.x.runde()
    assert s.zeilen[1:] == [("ERROR", "gitea: gestört (HTTP 502)")]
    assert s.alarme.offen("dienst/gitea") == "gestört"


def test_in_der_ruhe_wieder_da(s: SimpleNamespace) -> None:
    """Was sich von selbst erledigt, erfährt niemand. Was schon gemeldet war, meldet sich auch in der Ruhe zurück."""
    s.x.setze("dienst/alt", "alt", "gestört")
    s.ruhe.stelle("*", s.jetzt + 60)
    s.x.setze("dienst/neu", "neu", "gestört")
    s.zeilen.clear()
    s.x.setze("dienst/neu", "neu", "ok")
    s.x.setze("dienst/alt", "alt", "ok")
    s.jetzt += 60
    s.x.runde()
    assert s.zeilen == [("INFO", "alt: ok")]


def test_geloeschtes_wird_nicht_nachgeholt(s: SimpleNamespace) -> None:
    s.ruhe.stelle("*", s.jetzt + 60)
    s.x.setze("dienst/weg", "weg", "gestört")
    s.x.behalte("dienst", {"anderer"})
    s.zeilen.clear()
    s.jetzt += 60
    s.x.runde()
    assert s.zeilen == []


def test_stumm_ueberlebt_neustart_und_umbenennen(s: SimpleNamespace) -> None:
    s.ruhe.stelle("dienst/gitea", s.jetzt + 60)
    s.ruhe.benenne_um("dienst/gitea", "dienst/git")
    r = s.neu()
    assert r.grund("dienst/git") and r.grund("zertifikat/git") and not r.grund("dienst/gitea")
    r.stelle("dienst/git", None)
    assert s.neu().stumm == {} and r.bis("dienst/git") is None


def test_stummer_host(s: SimpleNamespace, tmp_path: Path) -> None:
    """Gilt für alles auf ihm. Ein gelöschter Host wird danach nicht mehr gemeldet."""
    hosts = Hosts(tmp_path / "hosts.json", s.x, lambda *a: None, lambda: s.jetzt)
    s.ruhe.stelle("host/nas", s.jetzt + 60)
    daten = {"cpu": 1, "ram": {"prozent": 99, "gb": 8}, "platten": {}, "container": {}}
    hosts.nachricht(Message(Topic("haus/host/nas"), json.dumps(daten).encode(), 0, False, 0, None))
    assert [stufe for stufe, _ in s.zeilen] == ["INFO"] and "Keine Meldung" in s.zeilen[0][1]
    hosts.entferne("nas")
    s.zeilen.clear()
    s.jetzt += 60
    s.x.runde()
    assert s.zeilen == []


def test_was_dazugehoert() -> None:
    assert gehoert_zu("host/nas/platte/daten", "host/nas") and not gehoert_zu("host/nas2", "host/nas")
    assert gehoert_zu("geraet/bad/temperatur", "geraet/bad/temperatur") and not gehoert_zu("geraet/bad/temperatur", "geraet/bad")


@pytest.mark.parametrize("wartung, zeit, bis", [
    ({"von": "02:00", "bis": "04:00"}, "2026-01-05T03:59", "2026-01-05T04:00"),
    ({"von": "02:00", "bis": "04:00"}, "2026-01-05T04:00", None),
    ({"von": "23:00", "bis": "01:00"}, "2026-01-05T23:30", "2026-01-06T01:00"),
    ({"von": "23:00", "bis": "01:00", "tage": ["mo"]}, "2026-01-06T00:30", "2026-01-06T01:00"),
    ({"von": "23:00", "bis": "01:00", "tage": ["mo"]}, "2026-01-05T00:30", None),
    ({"von": "02:00", "bis": "04:00", "tage": ["di", "so"]}, "2026-01-05T03:00", None)])
def test_wartung(wartung: dict[str, Any], zeit: str, bis: str | None) -> None:
    assert laeuft_bis(wartung, um(zeit)) == (bis and um(bis))


def test_wartung_schweigt_nur_fuer_ihre_eintraege(s: SimpleNamespace) -> None:
    s.ruhe.wartungen = [{"name": "sicherung", "von": "11:00", "bis": "13:00", "fuer": ["dienst/nas"]}]
    assert s.ruhe.grund("dienst/nas") == "Wartung sicherung bis 13:00"
    assert s.ruhe.grund("dienst/gitea") is None


@pytest.mark.parametrize("felder, meldung", [
    ("von: '2', bis: '04:00'", "von ist eine Uhrzeit"), ("von: 02:00, bis: 02:00", "sind gleich"),
    ("von: 02:00, bis: 04:00, tage: [montag]", "tage ist eine Liste"), ("von: 02:00, bis: 04:00, fuer: []", "fuer ist eine Liste"),
    ("von: 02:00, bis: 04:00, fuer: [dienst/fehlt]", "dienst/fehlt gibt es nicht")])
def test_falsche_wartung(tmp_path: Path, felder: str, meldung: str) -> None:
    datei = tmp_path / "dienste.yml"
    datei.write_text(f"wartung:\n  - {{name: nacht, {felder}}}\n", "utf-8")
    with pytest.raises(haus.TabellenFehler, match=meldung):
        haus.dienste(datei)


def test_verweise_folgen_dem_eintrag(tmp_path: Path) -> None:
    text = tabellen.setze("dienste: []\n", "dienste", {"name": "git", "tcp": "x:1"})
    text = tabellen.setze(text, "wartung", {"name": "nacht", "von": "22:00", "bis": "04:00", "fuer": ["dienst/git"]})
    (tmp_path / "dienste.yml").write_text(text, "utf-8")
    assert haus.wartung(tmp_path / "dienste.yml")[0]["von"] == "22:00"        # YAML macht daraus sonst gern eine Zahl
    neu = tabellen.ersetze_verweise(text, "dienst/git", "dienst/gitea") or ""
    assert YAML(typ="safe").load(neu)["wartung"][0]["fuer"] == ["dienst/gitea"]
    assert YAML(typ="safe").load(tabellen.ersetze_verweise(text, "dienst/git", None) or "")["wartung"] == []
    assert tabellen.ersetze_verweise(text, "dienst/anderer", None) is None


# ---- Abhängigkeiten ----

@pytest.fixture
def a(s: SimpleNamespace) -> SimpleNamespace:
    s.x.verbinde("dienst", {"router": {}, "nas": {"haengt_ab": ["dienst/router"]}, "wiki": {"haengt_ab": ["dienst/nas"]}})
    for name in ("router", "nas", "wiki"):
        s.x.setze(f"dienst/{name}", name, "ok")

    def gemeldet() -> list[str]:
        s.x.runde()
        texte = [t for stufe, t in s.zeilen if stufe == "ERROR"]
        s.zeilen.clear()
        return texte
    s.gemeldet = gemeldet
    return s


def test_nur_die_ursache_wird_gemeldet(a: SimpleNamespace) -> None:
    a.jetzt += 10
    a.x.setze("dienst/wiki", "wiki", "gestört")           # der Abhängige fällt zuerst auf
    assert a.gemeldet() == []
    assert a.x.grund("dienst/wiki") == "hängt ab von nas: wird gerade geprüft"
    a.jetzt += 60
    a.x.setze("dienst/router", "router", "gestört")
    a.x.setze("dienst/nas", "nas", "gestört")
    assert a.gemeldet() == ["router: gestört"]
    a.jetzt += 7200
    assert a.gemeldet() == [] and a.x.grund("dienst/wiki") == "hängt ab von nas: gestört"
    a.x.setze("dienst/router", "router", "ok")
    a.x.setze("dienst/nas", "nas", "ok")
    a.jetzt += 299
    assert a.gemeldet() == [] and a.x.grund("dienst/wiki") == "hängt ab von nas: erst seit kurzem wieder da"
    a.jetzt += 1
    a.x.setze("dienst/nas", "nas", "ok")
    a.x.setze("dienst/router", "router", "ok")
    assert a.gemeldet() == ["wiki: gestört"]


def test_eigene_stoerung_wird_nach_der_pruefung_gemeldet(a: SimpleNamespace) -> None:
    a.jetzt += 10
    a.x.setze("dienst/nas", "nas", "gestört")
    a.jetzt += 30
    assert a.gemeldet() == []
    a.x.setze("dienst/router", "router", "ok")
    assert a.gemeldet() == ["nas: gestört"]
    assert a.x.grund("dienst/router") is None


def test_ohne_gewissheit_kommt_die_meldung_nach_zehn_minuten(a: SimpleNamespace) -> None:
    a.jetzt += 10
    a.x.setze("dienst/nas", "nas", "gestört")
    a.jetzt += 599
    assert a.gemeldet() == []
    a.jetzt += 1
    assert a.gemeldet() == ["nas: gestört"]


def test_geraet_hat_nach_dem_ausfall_seine_volle_zeit(a: SimpleNamespace) -> None:
    a.x.verbinde("geraet", {"bad": {"haengt_ab": ["dienst/router"], "stumm_nach": 3600}})
    a.x.setze("dienst/router", "router", "gestört")
    a.x.setze("geraet/bad", "bad", "gestört")
    a.x.setze("dienst/router", "router", "ok")
    a.zeilen.clear()
    a.jetzt += 3599
    assert a.gemeldet() == []
    a.x.setze("dienst/router", "router", "ok")
    a.jetzt += 1
    a.x.setze("dienst/router", "router", "ok")
    assert a.gemeldet() == ["bad: gestört"]


def test_dienst_wartet_auf_das_naechste_lebenszeichen_des_hosts(a: SimpleNamespace, tmp_path: Path) -> None:
    hosts = Hosts(tmp_path / "hosts.json", a.x, lambda *_: None, lambda: a.jetzt)
    a.x.verbinde("dienst", {"wiki": {"haengt_ab": ["host/nas"]}})
    daten = json.dumps({"ram": {"prozent": 1, "gb": 8}, "platten": {}, "container": {}}).encode()

    def lebt() -> None:
        hosts.nachricht(Message(Topic("haus/host/nas"), daten, 0, False, 0, None))
        hosts.runde(1)
    lebt()
    a.jetzt += 60
    a.x.setze("dienst/wiki", "wiki", "gestört")
    hosts.runde(1)                       # gilt noch als erreichbar, hat sich aber seitdem nicht gemeldet
    assert a.gemeldet() == []
    a.jetzt += 130
    hosts.runde(1)
    assert a.gemeldet() == ["Host nas: gestört (seit 3 Minuten keine Werte vom Helfer)"]
    lebt()
    a.jetzt += 300
    lebt()
    assert a.gemeldet() == ["wiki: gestört"]


def test_kreis_verschweigt_nichts(a: SimpleNamespace) -> None:
    a.x.verbinde("geraet", {"x": {"haengt_ab": ["geraet/y"]}, "y": {"haengt_ab": ["geraet/x"]}})
    a.x.setze("geraet/x", "x", "gestört")
    a.x.setze("geraet/y", "y", "gestört")
    assert a.gemeldet() == ["x: gestört", "y: gestört"]


@pytest.mark.parametrize("a_ab, b_ab, meldung", [
    ("dienst/b", "dienst/a", "von sich selbst ab"), ("dienst/a", "geraet/x", "von sich selbst ab"),
    ("gruppe/fehlt", "geraet/x", "gruppe/fehlt gibt es nicht"), ("router", "geraet/x", "haengt_ab ist eine Liste")])
def test_falsche_abhaengigkeit(tmp_path: Path, a_ab: str, b_ab: str, meldung: str) -> None:
    datei = tmp_path / "dienste.yml"
    datei.write_text(f"dienste:\n  - {{name: a, tcp: 'x:1', haengt_ab: [{a_ab}]}}\n"
                     f"  - {{name: b, tcp: 'x:1', haengt_ab: [{b_ab}]}}\n", "utf-8")
    with pytest.raises(haus.TabellenFehler, match=meldung):
        haus.dienste(datei)


def test_abhaengigkeit_folgt_dem_eintrag() -> None:
    text = "werte:\n  - {nach: haus/x, haengt_ab: [dienst/git]}\n  - {nach: haus/y, haengt_ab: [dienst/git, dienst/z]}\n"
    neu = YAML(typ="safe").load(tabellen.ersetze_verweise(text, "dienst/git", None) or "")["werte"]
    assert neu == [{"nach": "haus/x"}, {"nach": "haus/y", "haengt_ab": ["dienst/z"]}]
