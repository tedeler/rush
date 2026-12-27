"""Arbeitstage, Wochenenden und Feiertage. Das Bundesland steht in den Einstellungen, ohne zählen nur die bundesweiten Feiertage."""
import datetime
import os
from functools import lru_cache
from typing import Literal, get_args

from eascheduler.builder.filters import FilterObject
from eascheduler.producers.base import ProducerFilterBase
from holidays import country_holidays
from whenever import ZonedDateTime

Tag = Literal["arbeitstag", "frei", "wochenende", "feiertag"]
TAGE: tuple[str, ...] = get_args(Tag)
WANN = {"arbeitstag": "an Arbeitstagen", "frei": "an freien Tagen", "wochenende": "am Wochenende", "feiertag": "an Feiertagen"}
KEIN = {"arbeitstag": "kein Arbeitstag", "frei": "kein freier Tag", "wochenende": "kein Wochenende", "feiertag": "kein Feiertag"}

# Ein + dahinter: mit dem Feiertag, den dort nur überwiegend katholische Gemeinden haben
LAENDER = {
    "BW": "Baden-Württemberg", "BY": "Bayern, ohne Mariä Himmelfahrt", "BY+": "Bayern, mit Mariä Himmelfahrt",
    "Augsburg": "Bayern, Stadt Augsburg", "BE": "Berlin", "BB": "Brandenburg", "HB": "Bremen", "HH": "Hamburg", "HE": "Hessen",
    "MV": "Mecklenburg-Vorpommern", "NI": "Niedersachsen", "NW": "Nordrhein-Westfalen", "RP": "Rheinland-Pfalz", "SL": "Saarland",
    "SN": "Sachsen", "SN+": "Sachsen, mit Fronleichnam", "ST": "Sachsen-Anhalt", "SH": "Schleswig-Holstein",
    "TH": "Thüringen", "TH+": "Thüringen, mit Fronleichnam"}


@lru_cache(maxsize=64)
def feiertage(jahr: int, land: str = "") -> dict[datetime.date, str]:
    """{Tag: Name} für ein Jahr, der Reihe nach"""
    arten = ("public", "catholic") if land.endswith("+") else ("public",)
    return dict(sorted(country_holidays("DE", subdiv=land.removesuffix("+") or None, years=jahr, expand=False, language="de",
                                        categories=arten).items()))


def feiertag(tag: datetime.date) -> str | None:
    """Name des Feiertags im eingestellten Bundesland"""
    return feiertage(tag.year, os.environ.get("FEIERTAGE_LAND", "")).get(tag)


def pruefe(art: str) -> None:
    if art not in TAGE:
        raise ValueError(f"Diese Art von Tag gibt es nicht: {art!r}. Möglich sind {', '.join(TAGE)}")


def ist(art: Tag, tag: datetime.date) -> bool:
    if art == "feiertag":
        return feiertag(tag) is not None
    if art == "wochenende":
        return tag.weekday() >= 5
    return (tag.weekday() >= 5 or feiertag(tag) is not None) == (art == "frei")


def naechste(land: str, ab: datetime.date, anzahl: int) -> list[tuple[datetime.date, str]]:
    """Die nächsten Feiertage, der heutige zählt mit"""
    return [(tag, name) for jahr in range(ab.year, ab.year + 3) for tag, name in feiertage(jahr, land).items() if tag >= ab][:anzahl]


class _NurAn(ProducerFilterBase):
    """Lässt einen Zeitplan nur an solchen Tagen laufen. Es zählt der Tag, an dem er abläuft."""
    __slots__ = ("art",)

    def __init__(self, art: Tag) -> None:
        self.art = art

    def allow(self, dt: ZonedDateTime) -> bool:
        return ist(self.art, dt.date().to_stdlib())

    def copy(self) -> "_NurAn":
        return _NurAn(self.art)


def nur_an(art: Tag) -> FilterObject:
    pruefe(art)
    return FilterObject(_NurAn(art))
