"""Laufzeit: was je Auslöser gezählt wird und wie RUSH den Verlauf ablegt."""
import os
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from conftest import Broker
from haus import laufzeit as zaehlt
from haus.regel import Regel
from zentrale.laufzeit import FACH, Laufzeit

DATEI = "test_laufzeit.py"


@pytest.fixture
def leer(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("_ausloeser", "_wartet", "_summen", "_gemeldet"):
        monkeypatch.setattr(zaehlt, name, {})


@pytest.fixture
async def verlauf(tmp_path: Path) -> AsyncIterator[Laufzeit]:
    v = Laufzeit(tmp_path / "laufzeit.db", lambda *a: pytest.fail(str(a)))
    yield v
    await v.beende()


def ausloeser(name: str) -> dict[str, Any] | None:
    return next((a for a in zaehlt.stand(DATEI)["ausloeser"] if a["name"].startswith(name)), None)


async def test_jeder_ausloeser_zaehlt_fuer_sich(broker: Broker, leer: None) -> None:
    class R(Regel):
        def start(self) -> None:
            self.wenn("melder", self.an, feld="bewegung", gleich=True)
            self.bei("taster", lambda w: None)
            self.aus_uhr = self.timer(60, self.aus)
            self.alle(600, self.aus)

        def an(self, wert: bool) -> None:
            self.aus_uhr.starte()

        def aus(self) -> None:
            pass
    R()
    assert ausloeser("Beim Laden")["anzahl"] == 1
    assert ausloeser("Nach 60 Sekunden")["naechster"] is None
    for _ in range(3):
        await broker.empfange("melder", '{"bewegung": true}')
    await broker.empfange("melder", '{"bewegung": false}')
    melder, uhr = ausloeser("melder"), ausloeser("Nach 60 Sekunden")
    assert (melder["art"], melder["name"], melder["funktion"], melder["anzahl"]) == \
        ("Nachricht", "melder (bewegung) gleich true", "an", 3)
    assert melder["zeile"] and 0 < melder["laengste"] <= melder["dauer"] and melder["zuletzt"] == pytest.approx(time.time())
    assert uhr["naechster"] == pytest.approx(time.time() + 60, abs=1) and uhr["anzahl"] == 0
    assert ausloeser("Alle 600 Sekunden")["naechster"] == pytest.approx(time.time() + 600, abs=1)
    assert ausloeser("taster")["funktion"] is None
    await broker.warte(61)
    assert ausloeser("Nach 60 Sekunden")["anzahl"] == 1 and ausloeser("Nach 60 Sekunden")["naechster"] is None
    [d] = zaehlt.aenderungen()
    assert d["skript"] == DATEI and d["summe"][:2] == [5, 0]
    assert list(zaehlt.aenderungen()) == []         # nichts Neues, keine Meldung


async def test_pause_zaehlt_zum_selben_aufruf_und_steht_als_wartend_da(broker: Broker, leer: None) -> None:
    class R(Regel):
        def start(self) -> None:
            self.bei("los", lambda w: self.nacheinander(lambda: time.sleep(0.02), 300, lambda: time.sleep(0.05)))
    R()
    await broker.empfange("los", "1")
    assert ausloeser("Nach der Pause")["naechster"] == pytest.approx(time.time() + 300, abs=1)
    assert ausloeser("los")["laengste"] < 0.05
    await broker.warte(301)
    los = ausloeser("los")
    assert los["anzahl"] == 1 and los["dauer"] >= 0.07 and ausloeser("Nach der Pause") is None


async def test_bestaetigung_zaehlt_die_zeit_nur_einmal(broker: Broker, leer: None) -> None:
    class R(Regel):
        def start(self) -> None:
            self.bei("los", lambda w: self.befehl("licht/set", "ON", "licht", bei_erfolg=lambda: time.sleep(0.05)))
    R()
    await broker.empfange("licht", "ON", gespeichert=True)
    await broker.empfange("los", "1")
    los = ausloeser("los")
    assert los["anzahl"] == 1 and 0.05 <= los["dauer"] == los["laengste"] < 0.1
    assert ausloeser("Bestätigung") is None


async def test_fehler_zaehlen_beim_ausloeser(broker: Broker, leer: None) -> None:
    from haus import laeufe

    class R(Regel):
        pass
    r = R()
    a = zaehlt.ausloeser(r, "Nachricht", "t")
    with pytest.raises(ZeroDivisionError):
        laeufe.rufe(r, "Nachricht", lambda w: 1 / w, 0, topic="t", wert=0, ausloeser=a)
    assert (a.anzahl, a.fehler) == (1, 1)
    [d] = zaehlt.aenderungen()
    assert d["summe"][:2] == [2, 1]


async def test_neu_geladenes_skript_beginnt_von_vorn(broker: Broker, leer: None) -> None:
    class R(Regel):
        def start(self) -> None:
            self.bei("t", lambda w: None)
    alt = R()
    await broker.empfange("t", "1")
    list(zaehlt.aenderungen())
    await alt._habapp_ctx.unload_rule()
    [d] = zaehlt.aenderungen()
    assert d == {"skript": DATEI, "stand": None, "summe": None} and zaehlt._ausloeser == {}
    R()
    assert ausloeser("t")["anzahl"] == 0


async def test_verlauf_einer_minute(verlauf: Laufzeit) -> None:
    start = time.time() // 60 * 60 - 120
    verlauf.dazu({"verzug": 12.5})
    verlauf.miss(start, os.getpid(), 1000)        # die ersten tausend kamen vorher und zählen nicht
    verlauf.miss(start + 30, os.getpid(), 1040)
    assert verlauf.jetzt["nachrichten"] == 80 and verlauf.jetzt["verzug"] is None
    assert verlauf.jetzt["cpu_rush"] >= 0
    verlauf.miss(start + 60, None, 1050)
    verlauf.miss(start + 120, None, 1050)
    a = verlauf.auswertung(1)
    (_, *erste), (_, *zweite) = a["punkte"]
    w = dict(zip(a["werte"], erste, strict=True))
    assert w["speicher_skripte"] > 1e6 and w["verzug"] == 12.5 and w["nachrichten"] == 40
    w = dict(zip(a["werte"], zweite, strict=True))
    assert w["speicher_skripte"] is None and w["speicher_rush"] > 1e6 and w["nachrichten"] == 10


async def test_aufrufe_je_skript(verlauf: Laufzeit) -> None:
    stand = {"ausloeser": [], "weitere": 0}
    for summe in ([3, 0, 0.5, 0.4], [2, 1, 0.1, 0.1], None):
        verlauf.dazu({"skript": "a.py", "stand": stand, "summe": summe})
    verlauf.dazu({"skript": "b.py", "stand": stand, "summe": [1, 0, 0.1, 0.1]})
    a = verlauf.auswertung(24)
    assert a["summen"]["a.py"] == {"aufrufe": 5, "fehler": 1, "dauer": pytest.approx(0.6), "laengste": 0.4}
    assert sum(b[1] for b in a["aufrufe"]) == 6
    assert sum(b[1] for b in verlauf.skript("b.py", 1)["aufrufe"]) == 1
    verlauf.dazu({"skript": "b.py", "stand": None, "summe": None})
    assert list(verlauf.skripte) == ["a.py"] and verlauf.skript("b.py", 1)["stand"] is None


async def test_verlauf_bleibt_einen_tag_und_uebersteht_neustarts(tmp_path: Path) -> None:
    v, jetzt = Laufzeit(tmp_path / "l.db", lambda *a: pytest.fail(str(a))), int(time.time())
    v.db.execute("INSERT INTO aufrufe VALUES (?, 'a.py', 1, 0, 0, 0)", (jetzt - 90000,))
    v.db.execute("INSERT INTO aufrufe VALUES (?, 'a.py', 1, 0, 0, 0)", (jetzt - FACH,))
    v.miss(jetzt, None, 0)
    await v.beende()
    v = Laufzeit(tmp_path / "l.db", lambda *a: pytest.fail(str(a)))
    assert v.db.execute("SELECT count(*) FROM aufrufe").fetchone()[0] == 1
    assert v.db.execute("SELECT count(*) FROM minuten").fetchone()[0] == 1
    await v.beende()


async def test_beschaedigter_verlauf_beginnt_neu(tmp_path: Path) -> None:
    (tmp_path / "l.db").write_bytes(b"kaputt" * 1000)
    meldungen = []
    v = Laufzeit(tmp_path / "l.db", lambda *a: meldungen.append(a))
    assert v.auswertung(6)["punkte"] == [] and len(meldungen) == 1
    await v.beende()
