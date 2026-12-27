"""Was RUSH aus den Meldungen von host.py macht"""
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiomqtt import Message, Topic

from haus import tabellen
from zentrale.hosts import Hosts

START = 1_000_000.0


@pytest.fixture
def x(tmp_path: Path) -> SimpleNamespace:
    s = SimpleNamespace(jetzt=START, offen={}, meldungen=[], container={}, cpu=5.0, ram=40.0, platte=50.0, docker=True)

    class Stoerungen:
        def setze(self, pfad: str, name: str, stufe: str, grund: str = "", sofort: bool = True, wort: str = "",
                  zeit: float | None = None) -> None:
            if s.offen.get(pfad, "ok") != stufe:
                s.meldungen.append((name, stufe, grund))
            s.offen[pfad] = stufe

    def neu() -> None:
        s.h = Hosts(tmp_path / "hosts.json", Stoerungen(), lambda *_: None, lambda: s.jetzt)

    def sende(gespeichert: bool = False, **mehr: Any) -> None:
        daten = {"cpu": s.cpu, "ram": {"prozent": s.ram, "gb": 8}, "platten": {"System": {"prozent": s.platte, "frei_gb": 12.5, "gb": 100}},
                 **({"container": s.container} if s.docker else {"docker_fehler": "Docker antwortet nicht: weg"}), **mehr}
        s.h.nachricht(Message(Topic("haus/host/nas"), json.dumps(daten).encode(), 0, gespeichert, 0, None))

    def warte(sekunden: int, still: bool = False) -> None:
        for _ in range(sekunden // 30):
            s.jetzt += 30
            if not still:
                sende()
            s.h.runde(START)
    s.neu, s.sende, s.warte = neu, sende, warte
    neu()
    return s


def c(zustand: str = "running", neustarts: int = 0, **mehr: Any) -> dict[str, Any]:
    return {"zustand": zustand, "seit": START - 9000, "neustarts": neustarts, "dauerhaft": True, **mehr}


def test_festplatte_warnt_und_wird_kritisch(x: SimpleNamespace) -> None:
    x.warte(60)
    assert x.meldungen == []
    x.platte = 86
    x.warte(30)
    x.platte = 84                            # knapp darunter gilt noch, sonst ginge es ständig hin und her
    x.warte(30)
    assert x.meldungen == [("nas: Festplatte System", "warnung", "86 %, über 85, noch 12,5 GB frei")]
    x.platte = 95.5
    x.warte(30)
    x.platte = 50
    x.warte(30)
    assert [m[1] for m in x.meldungen] == ["warnung", "gestört", "ok"]


def test_prozessor_erst_nach_einer_viertelstunde(x: SimpleNamespace) -> None:
    x.cpu = 99
    x.warte(840)
    assert x.meldungen == []
    x.warte(120)
    assert x.meldungen == [("nas: Prozessor", "warnung", "99 %, über 95, seit mindestens 15 Minuten")]


def test_container_aus(x: SimpleNamespace) -> None:
    x.container = {"web": c()}
    x.warte(60)
    x.container = {"web": c("exited", code=137, speicher_voll=True, seit=x.jetzt)}
    x.warte(240)
    assert x.meldungen == []                 # ein Update dauert auch so lange
    x.warte(90)
    assert x.meldungen == [("nas: Container web", "gestört", "beendet mit Code 137, der Arbeitsspeicher war voll")]
    x.neu()                                  # auch nach einem Neustart von RUSH bleibt es dabei
    x.warte(60)
    assert len(x.meldungen) == 1
    x.container = {}                         # gelöscht, dann ist das so gewollt
    x.warte(30)
    assert x.meldungen[-1][:2] == ("nas: Container web", "ok")


def test_kein_alarm_fuer_altes_und_einmaliges(x: SimpleNamespace) -> None:
    x.warte(30)
    x.container = {"alt": c("exited", code=1), "nie": {"zustand": "created", "neustarts": 0, "dauerhaft": True},
                   "aufgabe": c("exited", code=0, dauerhaft=False, seit=x.jetzt)}
    x.warte(900)
    assert x.meldungen == []


def test_staendige_neustarts(x: SimpleNamespace) -> None:
    for n in range(4):
        x.container = {"web": c("restarting", neustarts=n, seit=x.jetzt)}
        x.warte(60)
    assert x.meldungen == [("nas: Container web", "gestört", "startet ständig neu, 3-mal in 10 Minuten")]
    x.neu()
    x.warte(60)
    assert len(x.meldungen) == 1             # RUSH weiß noch nichts Neues, also auch keine Entwarnung
    x.warte(900)
    assert x.meldungen[-1][1] == "ok"


def test_eigene_pruefung_schlaegt_fehl(x: SimpleNamespace) -> None:
    x.container = {"web": c(gesund="healthy")}
    x.warte(60)
    x.container = {"web": c(gesund="unhealthy")}
    x.warte(90)
    assert x.meldungen == []
    x.warte(60)
    assert x.meldungen == [("nas: Container web", "gestört", "Die Prüfung im Container schlägt fehl (unhealthy)")]
    x.neu()
    x.warte(60)
    assert len(x.meldungen) == 1


def test_container_ohne_alarm(x: SimpleNamespace) -> None:
    x.container = {"web": c(gesund="unhealthy")}
    x.warte(180)
    x.h.ohne = {"nas": ["web"]}
    x.warte(300)
    assert [m[1] for m in x.meldungen] == ["gestört", "ok"] and x.h.stand()[0]["ohne"] == ["web"]


def test_docker_weg_sagt_nichts_ueber_container(x: SimpleNamespace) -> None:
    x.container = {"web": c(gesund="unhealthy")}
    x.warte(180)
    x.docker = False
    x.warte(60)
    assert [m[:2] for m in x.meldungen] == [("nas: Container web", "gestört"), ("nas: Docker", "gestört")]
    assert x.offen["host/nas/container/web"] == "gestört"


def test_host_verstummt(x: SimpleNamespace) -> None:
    x.warte(60)
    x.warte(180, still=True)
    assert x.meldungen == []
    x.warte(30, still=True)
    assert x.meldungen == [("Host nas", "gestört", "seit 3 Minuten keine Werte vom Helfer")]
    assert x.h.sensoren() == {"host/nas": ("Host nas", "gestört")}
    x.sende(gespeichert=True)                # der gespeicherte Stand am Broker ist kein Lebenszeichen
    x.h.runde(START)
    assert x.offen["host/nas"] == "gestört"
    x.warte(30)
    assert x.offen["host/nas"] == "ok"


def test_ohne_broker_ist_kein_host_schuld(x: SimpleNamespace) -> None:
    x.warte(60)
    x.jetzt += 9000
    x.h.runde(None)
    x.h.runde(x.jetzt - 10)                  # gerade wieder verbunden, die Frist beginnt neu
    assert x.meldungen == []


def test_entfernen(x: SimpleNamespace) -> None:
    x.platte = 99
    x.warte(30)
    x.h.nachricht(Message(Topic("haus/host/nas"), b"", 0, False, 0, None))
    assert x.h.stand() == [] and x.offen["host/nas/platte/System"] == "ok"
    x.neu()
    assert x.h.stand() == []


@pytest.mark.parametrize("roh", [b"\xff", b"5", b"{}", b'{"ram": 1, "platten": {}}', b'{"ram": {}, "platten": {"a": 1}}',
                                 b'{"ram": {"prozent": "x"}, "platten": {}, "container": {"a": null}}'])
def test_unbrauchbares(x: SimpleNamespace, roh: bytes) -> None:
    """Am Broker kann jeder senden, die Überwachung muss das aushalten."""
    x.h.nachricht(Message(Topic("haus/host/nas"), roh, 0, False, 0, None))
    x.h.runde(START)
    assert x.h.stand() == []


def test_tabelle(tmp_path: Path) -> None:
    datei = tmp_path / "dienste.yml"
    datei.write_text("dienste: []\nhosts:\n  - {name: nas, ohne: [web, db]}\n")
    assert tabellen.hosts(datei) == {"nas": ["web", "db"]} and tabellen.dienste(datei) == []
    datei.write_text("hosts:\n  - {name: nas, ohne: web}\n")
    with pytest.raises(tabellen.TabellenFehler, match="Liste von Containern"):
        tabellen.dienste(datei)
