"""Hochgeladene Dateien und Zip-Archive den Ordnern für Skripte, Tests und Tabellen zuordnen."""
import io
import re
import zipfile
from pathlib import PurePosixPath

from zentrale.ablauf import Meldung

HOECHSTENS = 200                  # Dateien
GROESSE = 500_000                 # Bytes je Datei
NAME = re.compile(r"[a-z][a-z0-9_]{0,60}\.py")
TABELLEN = {"topics.yml", "dienste.yml", "datenpunkte.yml", "szenen.yml"}


def ordne_zu(pfad):
    """(Ziel, None) oder (None, Grund). Der Name entscheidet, denn nur test_*.py wird als Test ausgeführt."""
    teile = PurePosixPath(pfad.replace("\\", "/")).parts
    name, ordner = teile[-1], teile[-2] if len(teile) > 1 else ""
    if name in TABELLEN:
        return f"skripte/tabellen/{name}", None
    if not name.endswith(".py"):
        return None, "kein Skript"
    if not NAME.fullmatch(name):
        return None, "der Name darf nur aus Kleinbuchstaben, Ziffern und _ bestehen"
    if name.startswith("test_"):
        return f"skripte/tests/{name}", None
    if ordner == "tests":
        return None, "der Name eines Tests beginnt mit test_"
    return f"skripte/regeln/{name}", None


def _entpacke(name, roh):
    """[(Pfad, Bytes)], auch für eine einzelne Datei"""
    if not name.lower().endswith(".zip"):
        return [(name, roh)]
    try:
        with zipfile.ZipFile(io.BytesIO(roh)) as archiv:
            eintraege = [i for i in archiv.infolist() if not i.is_dir()
                         and not any(t.startswith((".", "__")) for t in PurePosixPath(i.filename).parts)]
            if len(eintraege) > HOECHSTENS:
                raise Meldung(f"{name} enthält mehr als {HOECHSTENS} Dateien.", 400)
            aus = []
            for i in eintraege:
                with archiv.open(i) as datei:       # nie mehr entpacken als erlaubt, egal was im Archiv steht
                    aus.append((i.filename, datei.read(GROESSE + 1)))
            return aus
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError, ValueError) as fehler:
        grund = "ist mit einem Passwort geschützt" if "password" in str(fehler) else "lässt sich nicht entpacken"
        raise Meldung(f"{name} {grund}.", 400) from None


def lies(name, roh):
    """{"dateien": {Ziel: Text}, "uebergangen": [{name, grund}]}"""
    dateien, uebergangen = {}, []
    for pfad, inhalt in _entpacke(name, roh):
        ziel, grund = ordne_zu(pfad)
        if ziel and len(inhalt) > GROESSE:
            ziel, grund = None, "zu groß"
        if ziel in dateien:
            raise Meldung(f"{name} enthält {PurePosixPath(ziel).name} mehrmals.", 400)
        if ziel:
            try:
                dateien[ziel] = inhalt.decode("utf-8-sig")
                continue
            except UnicodeDecodeError:
                grund = "kein Text in UTF-8"
        uebergangen.append({"name": pfad, "grund": grund})
    return {"dateien": dateien, "uebergangen": uebergangen}
