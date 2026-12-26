"""Wandelt Rohwerte beliebiger Geräte in einheitliche Werte. Kennt weder MQTT noch HABApp."""
import math
import re
from collections.abc import Callable, Iterable
from typing import Any

Zahl = int | float
# Alles, was HABApp aus einer Nachricht macht: Zahl, Text, true und false, JSON oder nichts
Wert = str | int | float | bool | dict[str, Any] | list[Any] | None

AN = {"on", "true", "1", "an", "ein", "yes", "ja", "open", "offen", "online"}
AUS = {"off", "false", "0", "aus", "no", "nein", "closed", "zu", "offline"}
ZAHL = re.compile(r"\s*([-+]?[\d.,]*\d[\d.,]*(?:[eE][-+]?\d+)?)\s*([^\d\s.,:;/_-]\S*)?\s*")


class FeldFehlt(LookupError):
    """Die Nachricht enthält das gesuchte Feld nicht. Bei Teil-Updates ist das normal."""


def feld_lesen(roh: Wert, pfad: str) -> Any:
    for teil in str(pfad).split("."):
        if isinstance(roh, dict) and teil in roh:
            roh = roh[teil]
        elif isinstance(roh, list) and teil.isdecimal() and int(teil) < len(roh):
            roh = roh[int(teil)]
        else:
            raise FeldFehlt(pfad)
    return roh


def zahl(roh: Wert, faktor: float = 1, versatz: float = 0, min: float | None = None, max: float | None = None, stellen: int = 3) -> Zahl:
    if isinstance(roh, bool) or not isinstance(roh, (int, float, str)):
        raise ValueError(f"keine Zahl: {roh!r}")
    if isinstance(roh, str):
        treffer = ZAHL.fullmatch(roh)
        if not treffer:
            raise ValueError(f"keine Zahl: {roh!r}")
        text = treffer[1]
        if "," in text and "." in text:   # das hintere Zeichen ist das Dezimalzeichen
            tausender = "," if text.rfind(".") > text.rfind(",") else "."
            text = text.replace(tausender, "")
        roh = float(text.replace(",", "."))
    if not math.isfinite(roh):
        raise ValueError(f"keine endliche Zahl: {roh!r}")
    wert = round(roh * faktor + versatz, stellen)
    if (min is not None and wert < min) or (max is not None and wert > max):
        raise ValueError(f"{wert} liegt außerhalb von {min} bis {max}")
    return int(wert) if wert == int(wert) else wert


def schalter(roh: Wert, an: Iterable[object] | None = None, aus: Iterable[object] | None = None) -> str:
    text = str(roh).strip().lower()
    if text.endswith(".0"):
        text = text[:-2]
    if text in ({str(w).lower() for w in an} if an else AN):
        return "ON"
    if text in ({str(w).lower() for w in aus} if aus else AUS):
        return "OFF"
    raise ValueError(f"kein Schaltwert: {roh!r}")


def text(roh: Wert) -> str:
    if roh is None or isinstance(roh, (dict, list, bytes)):
        raise ValueError(f"kein Text: {roh!r}")
    return str(roh)


TYPEN: dict[str, Callable[..., Zahl | str]] = {"zahl": zahl, "schalter": schalter, "text": text}
