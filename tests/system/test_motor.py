"""Ein hängendes Skript stürzt nicht ab. RUSH muss es selbst merken. Mit echtem HABApp, ohne Broker."""
import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from umgebung import WURZEL
from zentrale import motor
from zentrale.repo import kopiere

KOPF = '"""Hängt"""\nimport subprocess\n\nfrom haus.regel import Regel\n\n\nclass S(Regel):\n    def __init__(self):\n' \
       "        super().__init__()\n"
SKRIPTE = {
    # Ein async-Skript mit einem Aufruf, der wartet, hält ganz HABApp an
    "ablauf": KOPF + "        self.run.soon(self.f)\n\n    async def f(self):\n        while True:\n            pass\n\n\nS()\n",
    # Zehn gewöhnliche belegen alle Fäden. Das gestartete Programm hielte die Ausgabe von HABApp offen
    "faeden": KOPF + "        for _ in range(10):\n            self.run.soon(self.f)\n\n    def f(self):\n"
                     "        subprocess.run(['sleep', '987.65'])\n\n\nS()\n"}


def laeuft(argument: bytes) -> bool:
    """Ob noch ein Programm mit diesem Argument läuft"""
    for datei in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if argument in datei.read_bytes().split(b"\0"):
                return True
        except OSError:          # inzwischen beendet
            pass
    return False


@pytest.mark.parametrize("art", SKRIPTE)
async def test_haengendes_skript_wird_erkannt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, art: str) -> None:
    monkeypatch.setattr(motor, "HAENGT", 10)
    monkeypatch.setattr(motor, "DATEN", tmp_path)
    monkeypatch.setattr(motor, "LAUF", tmp_path / "lauf")
    ordner = tmp_path / "rush"
    kopiere(WURZEL, ordner, ohne=("skripte",))
    for name in ("regeln", "tabellen"):
        (ordner / "skripte" / name).mkdir(parents=True)
    (ordner / "skripte/tabellen/topics.yml").write_text("werte: []\n", "utf-8")
    (ordner / "skripte/tabellen/dienste.yml").write_text("dienste: []\n", "utf-8")
    (ordner / "skripte/regeln/haengt.py").write_text(SKRIPTE[art], "utf-8")
    zeilen = []
    m = motor.Motor(SimpleNamespace(dazu=lambda stufe, quelle, text, *a, **k: zeilen.append((stufe, text, k.get("problem")))), {
        "mqtt": {"host": "", "port": 1883, "nutzer": "", "passwort": "", "tls": False, "ungeprueft": False, "nur_lesen": False},
        "influx": {}, "influx_weitere": {}, "feiertage": {"land": ""}},
        SimpleNamespace(dazu=lambda d: None, dazu_viele=lambda d: None), None,
        SimpleNamespace(neustart=lambda: None, dazu=lambda d: None))
    await m.starte(ordner)
    try:
        ende = time.monotonic() + 60
        while not m.neustarts and time.monotonic() < ende:
            await asyncio.sleep(0.2)
            assert m.bereit.is_set() or not m.fehler, zeilen
        fehler = [(text, problem) for stufe, text, problem in zeilen if problem == "motor" and stufe == "ERROR"]
        assert len(fehler) == 1, zeilen
        zeile = 1 + next(i for i, z in enumerate(SKRIPTE[art].splitlines()) if z.strip() == "pass" or "987.65" in z)
        assert "reagiert seit 10 s nicht mehr, steht in haengt.py Zeile " in fehler[0][0]
        assert int(fehler[0][0].split("Zeile ")[1].split(")")[0]) in (zeile, zeile - 1)     # die Schleife hat zwei Zeilen
        assert not [t for _, t, _ in zeilen if "Thread 0x" in t or 'File "' in t]
        await m.beende()
        assert art == "ablauf" or not laeuft(b"987.65")
    finally:
        await m.beende()


def test_geraete_eines_skripts_verschwinden_mit_ihm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(motor, "LAUF", tmp_path / "lauf")
    skript = tmp_path / "skripte/regeln/gruppe.py"
    skript.parent.mkdir(parents=True)
    (tmp_path / "skripte/tabellen").mkdir()
    (tmp_path / "habapp/rules").mkdir(parents=True)
    (tmp_path / "habapp/rules/system.py").touch()
    skript.write_text("# 1", "utf-8")
    m = motor.Motor(None, {}, None, None, None)

    def melde() -> None:
        m.richte_ein(tmp_path)
        m._meldung("erkannt", {"skript": "gruppe.py", "geraete": [{"titel": "Laden"}]})
    melde()
    m.richte_ein(tmp_path)
    assert m.erkannt["gruppe.py"]
    skript.write_text("# 2", "utf-8")
    m.richte_ein(tmp_path)
    assert not m.erkannt
    melde()
    skript.unlink()
    m.richte_ein(tmp_path)
    assert not m.erkannt
