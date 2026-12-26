import io
import zipfile
from typing import Any

import pytest

from zentrale.hochladen import GROESSE, lies
from zentrale.meldung import Meldung


def archiv(dateien: dict[str, Any]) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, inhalt in dateien.items():
            z.writestr(name, inhalt)
    return puffer.getvalue()


@pytest.mark.parametrize("ordner", ["", "paket/", "skripte/regeln/"])
def test_zip_ordnet_skripte_und_tests_zu(ordner: str) -> None:
    tests = "skripte/tests/" if ordner.startswith("skripte") else ordner
    r = lies("a.zip", archiv({ordner + "licht.py": "a", tests + "test_licht.py": "b", "skripte/tabellen/topics.yml": "c",
                              "__MACOSX/._licht.py": "x", "LIESMICH.md": "x", "Licht 2.py": "x", "tests/licht.py": "x"}))
    assert r["dateien"] == {"skripte/regeln/licht.py": "a", "skripte/tests/test_licht.py": "b",
                            "skripte/tabellen/topics.yml": "c"}
    assert [u["name"] for u in r["uebergangen"]] == ["LIESMICH.md", "Licht 2.py", "tests/licht.py"]


def test_ordner_unter_regeln_bleiben_erhalten() -> None:
    r = lies("a.zip", archiv({"haus-main/skripte/regeln/Licht/Außen/a.py": "a", "skripte/regeln/a.b/c.py": "c",
                              "skripte/regeln/Licht/test_a.py": "t"}))
    assert set(r["dateien"]) == {"skripte/regeln/Licht/Außen/a.py", "skripte/regeln/c.py", "skripte/tests/test_a.py"}
    with pytest.raises(Meldung):
        lies("a.zip", archiv({"skripte/regeln/Licht/a.py": "1", "skripte/regeln/a.py": "2"}))


def test_pfade_koennen_nicht_ausbrechen() -> None:
    r = lies("a.zip", archiv({"../../zentrale/web.py": "a", "/etc/x.py": "b", "a\\b\\y.py": "c"}))
    assert set(r["dateien"]) == {"skripte/regeln/x.py", "skripte/regeln/y.py"}


def test_grosses_und_binaeres_bleibt_draussen() -> None:
    r = lies("a.zip", archiv({"bombe.py": b"0" * (GROESSE * 20), "bild.py": b"\xff\xd8"}))
    assert r["dateien"] == {} and [u["grund"] for u in r["uebergangen"]] == ["zu groß", "kein Text in UTF-8"]


@pytest.mark.parametrize("roh", [b"", b"kein zip", archiv({"a/x.py": "1", "b/x.py": "2"})])
def test_unbrauchbares_archiv(roh: bytes) -> None:
    with pytest.raises(Meldung):
        lies("a.zip", roh)


def test_einzelne_datei() -> None:
    assert lies("test_x.py", "ä".encode())["dateien"] == {"skripte/tests/test_x.py": "ä"}
