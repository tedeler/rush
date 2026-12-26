"""Ordner für Skripte: echte Verzeichnisse unter skripte/regeln, auch verschachtelt.

Ein Ordner ordnet nur. Ein Skript heißt überall nach seiner Datei, egal wo es liegt, deshalb gibt es jeden Dateinamen nur
einmal. So behält es beim Verschieben seinen Test, seinen Ablauf und seinen Schalter und läuft ohne neu zu laden weiter.
"""
import re
import unicodedata
from collections.abc import Collection
from pathlib import PurePosixPath
from typing import Any

from zentrale.meldung import Meldung

WURZEL = "skripte/regeln/"
MERKER = ".gitkeep"               # Git kennt keine leeren Ordner
TIEFE = 5
NAME = r"[A-Za-zÄÖÜäöüß0-9](?:[A-Za-zÄÖÜäöüß0-9 _-]{0,38}[A-Za-zÄÖÜäöüß0-9_-])?"


def lies(text: Any) -> str:
    """'Licht/Außen' geprüft und einheitlich geschrieben, leer für die oberste Ebene"""
    if not isinstance(text, str):
        raise Meldung("Ungültiger Ordner", 400)
    teile = [t.strip() for t in unicodedata.normalize("NFC", text).split("/")] if text.strip() else []
    if not all(re.fullmatch(NAME, t) for t in teile):
        raise Meldung("Ordnernamen bestehen aus Buchstaben, Ziffern, Leerzeichen, - und _ und haben höchstens 40 Zeichen.", 400)
    if len(teile) > TIEFE:
        raise Meldung(f"Ordner lassen sich höchstens {TIEFE} Ebenen tief verschachteln.", 400)
    return "/".join(teile)


def von(pfad: str) -> str:
    """Ordner eines Skripts aus seinem Pfad im Repository"""
    return pfad.removeprefix(WURZEL).rpartition("/")[0]


def alle(pfade: Collection[str]) -> set[str]:
    """Alle Ordner, in denen etwas liegt, mit den Ordnern darüber"""
    return {str(o) for p in pfade if p.startswith(WURZEL)
            for o in PurePosixPath(p.removeprefix(WURZEL)).parents if str(o) != "."}


def finde(pfade: Collection[str], datei: str) -> str | None:
    """Pfad eines Skripts, egal in welchem Ordner es liegt"""
    return next((p for p in pfade if p.startswith(WURZEL) and p.endswith(".py") and PurePosixPath(p).name == datei), None)


def _vorhanden(pfade: Collection[str], ordner: str) -> str:
    """Licht und licht sind derselbe Ordner, denn auf Mac und Windows ließe sich beides nicht nebeneinander ablegen."""
    bekannt, aus = {o.casefold(): o for o in alle(pfade)}, ""
    for teil in filter(None, ordner.split("/")):
        aus = f"{aus}/{teil}".lstrip("/")
        aus = bekannt.get(aus.casefold(), aus)
    return aus


def _in(ordner: str, name: str) -> str:
    return f"{WURZEL}{ordner}/{name}" if ordner else WURZEL + name


def _halte(pfade: Collection[str], nachher: set[str], entfallen: Collection[str] = ()) -> dict[str, str | None]:
    """Merker für Ordner, die sonst mit ihrer letzten Datei verschwinden würden"""
    return {_in(o, MERKER): "" for o in alle(pfade) - alle(nachher) - set(entfallen)}


def verschiebe_skript(pfade: Collection[str], datei: str, ordner: Any) -> tuple[dict[str, str | None], dict[str, str]]:
    """({Pfad: Inhalt}, {alter Pfad: neuer Pfad}). Den Ordner darf es noch nicht geben."""
    if not (alt := finde(pfade, datei)):
        raise Meldung("Dieses Skript gibt es nicht.", 404)
    neu = _in(_vorhanden(pfade, lies(ordner)), datei)
    if neu == alt:
        return {}, {}
    return _halte(pfade, set(pfade) - {alt} | {neu}), {alt: neu}


def lege_an(pfade: Collection[str], ordner: Any) -> tuple[dict[str, str | None], dict[str, str]]:
    if not (ordner := _vorhanden(pfade, lies(ordner))):
        raise Meldung("Bitte einen Namen eintragen.", 400)
    if ordner in alle(pfade):
        raise Meldung(f"Den Ordner {ordner} gibt es schon.", 400)
    return {_in(ordner, MERKER): ""}, {}


def verschiebe(pfade: Collection[str], alt: str, neu: Any) -> tuple[dict[str, str | None], dict[str, str]]:
    """Benennt einen Ordner um oder hängt ihn woanders ein. neu=None löst ihn auf: Der Inhalt rückt eine Ebene höher."""
    if not alt or alt not in alle(pfade):
        raise Meldung("Diesen Ordner gibt es nicht mehr.", 404)
    if neu is None:
        ziel = alt.rpartition("/")[0]
    else:
        oben, _, name = lies(neu).rpartition("/")
        oben = _vorhanden(pfade, oben)
        ziel = f"{oben}/{name}".lstrip("/")
        if not name:
            raise Meldung("Bitte einen Namen eintragen.", 400)
        if ziel == alt:
            return {}, {}
        if f"{oben}/".startswith(alt + "/"):
            raise Meldung("Ein Ordner lässt sich nicht in sich selbst verschieben.", 400)
        if ziel.casefold() != alt.casefold() and ziel.casefold() in {o.casefold() for o in alle(pfade)}:
            raise Meldung(f"Den Ordner {ziel} gibt es schon.", 400)
    umzug: dict[str, str] = {}
    weg: dict[str, str | None] = {}
    for p in pfade:
        if not p.startswith(f"{WURZEL}{alt}/"):
            continue
        rest = p.removeprefix(f"{WURZEL}{alt}/")
        n = _in(ziel, rest)
        if neu is None and (rest == MERKER or n in pfade and PurePosixPath(p).name == MERKER):
            weg[p] = None
        elif n in pfade:
            raise Meldung(f"{rest} gibt es dort schon.", 400)
        else:
            umzug[p] = n
        if von(n).count("/") >= TIEFE:
            raise Meldung(f"Ordner lassen sich höchstens {TIEFE} Ebenen tief verschachteln.", 400)
    nachher = set(pfade) - umzug.keys() - weg.keys() | set(umzug.values())
    entfallen = {o for o in alle(pfade) if o == alt or o.startswith(alt + "/")}
    return {**weg, **_halte(pfade, nachher, entfallen)}, umzug
