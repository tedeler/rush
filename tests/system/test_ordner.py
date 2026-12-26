"""Skripte in Ordnern: was verschoben wird und dass ein ganzes RUSH damit weiterläuft."""
import os
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest

from umgebung import SKRIPT, Umgebung, warte_bis
from zentrale import ordner
from zentrale.meldung import Meldung

R = "skripte/regeln/"
PFADE = [R + p for p in (".gitkeep", "a.py", "Licht/b.py", "Licht/Außen/c.py", "Klima/.gitkeep")] + ["skripte/tests/test_b.py"]


def test_ordner_und_skripte_finden() -> None:
    assert ordner.alle(PFADE) == {"Licht", "Licht/Außen", "Klima"}
    assert ordner.finde(PFADE, "c.py") == R + "Licht/Außen/c.py" and ordner.finde(PFADE, "test_b.py") is None
    assert (ordner.von(R + "a.py"), ordner.von(R + "Licht/Außen/c.py")) == ("", "Licht/Außen")


def test_geleerter_ordner_bleibt() -> None:
    assert ordner.verschiebe_skript(PFADE, "c.py", "") == ({R + "Licht/Außen/.gitkeep": ""}, {R + "Licht/Außen/c.py": R + "c.py"})
    assert ordner.verschiebe_skript(PFADE, "a.py", "licht / Neu") == ({}, {R + "a.py": R + "Licht/Neu/a.py"})
    assert ordner.verschiebe_skript(PFADE, "b.py", "Licht") == ({}, {})


def test_ordner_verschieben_und_aufloesen() -> None:
    alles = {R + "Licht/b.py": R + "Klima/Lampen/b.py", R + "Licht/Außen/c.py": R + "Klima/Lampen/Außen/c.py"}
    assert ordner.verschiebe(PFADE, "Licht", "klima/Lampen") == ({}, alles)
    assert ordner.verschiebe(PFADE, "Licht", None) == ({}, {R + "Licht/b.py": R + "b.py", R + "Licht/Außen/c.py": R + "Außen/c.py"})
    assert ordner.verschiebe(PFADE, "Klima", None) == ({R + "Klima/.gitkeep": None}, {})
    # Der Ordner darüber bleibt, auch wenn er dadurch leer wird
    assert ordner.verschiebe([R + "A/B/.gitkeep"], "A/B", None)[0] == {R + "A/B/.gitkeep": None, R + "A/.gitkeep": ""}
    assert list(ordner.verschiebe(PFADE, "Licht", "licht")[1].values()) == [R + "licht/b.py", R + "licht/Außen/c.py"]


@pytest.mark.parametrize("alt,neu", [
    ("Licht", "Licht/Innen"), ("Licht", "KLIMA"), ("Fehlt", "X"), ("", None), ("Licht", ""), ("Licht", "../x"), ("Licht", "a//b"),
    ("Licht", "x" * 41), ("Licht", "A/B/C/D/E")])
def test_ungueltiges_verschieben(alt: str, neu: str | None) -> None:
    with pytest.raises(Meldung):
        ordner.verschiebe(PFADE, alt, neu)


@pytest.mark.parametrize("name", ["", "  ", "licht", "..", ".versteckt", "a\nb", "A/B/C/D/E/F", 5])
def test_ungueltiger_neuer_ordner(name: int | str) -> None:
    with pytest.raises(Meldung):
        ordner.lege_an(PFADE, name)


@pytest.mark.skipif(bool(os.environ.get("ZENTRALE_IM_TEST")), reason="läuft schon im Systemtest")
def test_ordner_im_ganzen_system(tmp_path: Path) -> None:
    z = Umgebung(tmp_path)

    def skript(datei: str) -> dict[str, Any]:
        return next(s for s in z.status()["skripte"] if s["datei"] == datei)

    def laeuft(datei: str) -> float:
        return warte_bis(lambda: skript(datei)["zustand"] == "läuft" and skript(datei)["geladen"])

    try:
        assert z.speichere("licht.py", SKRIPT.format(titel="Licht"))["ok"]
        assert z.speichere("aus.py", SKRIPT.format(titel="Aus"))["ok"]
        assert z.api("skripte/schalten", {"datei": "aus.py", "an": False})["ok"]
        geladen = laeuft("licht.py")
        assert z.api("skripte/ordner", {"alt": None, "neu": "Flur"})["ok"] and z.status()["ordner"] == ["Flur"]
        for datei in ("licht.py", "aus.py"):
            assert z.api("skripte/verschieben", {"datei": datei, "ordner": "Flur/Küche"})["ok"]
        assert (skript("licht.py")["ordner"], skript("aus.py")["zustand"]) == ("Flur/Küche", "aus")

        # Ein Skript aus einem Ordner auf dem Server lädt, und die Lampe lief die ganze Zeit durch
        warte_bis(z.ist_uebertragen)
        z.schiebe({R + "Bad/lüfter.py".replace("ü", "ue"): SKRIPT.format(titel="Lüfter")})
        z.api("abgleich", {})
        laeuft("luefter.py")
        assert z.status()["ordner"] == ["Bad", "Flur", "Flur/Küche"] and laeuft("licht.py") == geladen
        z.api("motor/neustart", {})
        warte_bis(lambda: skript("licht.py")["geladen"] not in (None, geladen))

        # Jeder Name nur einmal, hier wie von außen
        doppelt = z.speichere("licht.py", SKRIPT.format(titel="Zwei"))
        assert doppelt["code"] == 400 and "Flur/Küche/licht.py" in doppelt["fehler"]
        gut = z.status()["sha"]
        warte_bis(z.ist_uebertragen)
        z.schiebe({R + "licht.py": SKRIPT.format(titel="Zwei")})
        z.api("abgleich", {})
        assert z.status()["sha"] == gut and z.status()["server"]["gitea"]["zustand"] == "abgelehnt"
        assert any("eindeutig" in t["meldung"] for t in z.api("abgleich/gitea")["tests"])

        # Fehler nennen Datei und Zeile auch im Ordner
        pfad = "Flur/Küche/licht.py"
        blob = z.api("datei?pfad=" + quote(R + pfad))["blob"]
        rot = next(t for t in z.speichere(pfad, "x = 1\nx = 1 / 0\n", blob)["pruefung"]["tests"] if not t["ok"])
        assert (rot["datei"], rot["zeile"]) == (R + pfad, 2)

        assert z.api("skripte/ordner", {"alt": "Flur", "neu": None})["ok"]
        assert z.status()["ordner"] == ["Bad", "Küche"] and skript("licht.py")["ordner"] == "Küche"
        assert z.api("skripte/verschieben", {"datei": "fehlt.py", "ordner": ""})["code"] == 404
    finally:
        z.ende()
