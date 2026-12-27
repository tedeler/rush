"""Zeitpläne nur an Arbeitstagen, freien Tagen, am Wochenende oder an Feiertagen."""
import datetime

import pytest

from conftest import Broker
from haus import kalender
from haus import laufzeit as zaehlt
from haus.regel import Regel

TAG = 24 * 3600


def tage(land: str, jahr: int = 2026) -> set[str]:
    return set(kalender.feiertage(jahr, land).values())


def test_feiertage_je_bundesland() -> None:
    bundesweit = tage("")
    assert len(bundesweit) == 9 and all(bundesweit <= tage(land) for land in kalender.LAENDER)
    assert tage("SN") - bundesweit == {"Reformationstag", "Buß- und Bettag"}
    assert tage("NW") - bundesweit == {"Fronleichnam", "Allerheiligen"}
    assert tage("BY+") - tage("BY") == {"Mariä Himmelfahrt"} == tage("Augsburg") - tage("BY") - {"Augsburger Hohes Friedensfest"}
    assert tage("SN+") - tage("SN") == {"Fronleichnam"} == tage("TH+") - tage("TH")


def test_naechste_ueber_den_jahreswechsel() -> None:
    assert kalender.naechste("", datetime.date(2026, 12, 26), 2) == [
        (datetime.date(2026, 12, 26), "Zweiter Weihnachtstag"), (datetime.date(2027, 1, 1), "Neujahr")]


@pytest.fixture
def in_nrw(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FEIERTAGE_LAND", "NW")


@pytest.fixture
async def plan(broker: Broker) -> Regel:
    class Plan(Regel):
        def start(self) -> None:
            self.taeglich("06:30", lambda: self.sende("arbeitstag", self.heute()), nur="arbeitstag")
            self.taeglich("08:30", lambda: self.sende("frei", self.heute()), nur="frei")
            self.taeglich("09:00", lambda: self.sende("wochenende", self.heute()), nur="wochenende")
            self.bei_sonnenaufgang(lambda: self.sende("feiertag", self.heute()), nur="feiertag")
            self.bei_sonnenuntergang(lambda: self.sende("abends", self.heute()), versatz=-1800, nur="feiertag")

        def heute(self) -> str:
            return f"{datetime.date.today():%d.%m.}"
    return Plan()


@pytest.mark.beginn("2026-05-11 00:00")       # Montag vor Christi Himmelfahrt
async def test_eine_woche_mit_feiertag(plan: Regel, broker: Broker) -> None:
    await broker.warte(7 * TAG)
    assert broker.werte("arbeitstag") == ["11.05.", "12.05.", "13.05.", "15.05."]
    assert broker.werte("frei") == ["14.05.", "16.05.", "17.05."]
    assert broker.werte("wochenende") == ["16.05.", "17.05."]
    assert broker.werte("feiertag") == ["14.05."] == broker.werte("abends")


@pytest.mark.beginn("2026-06-01 00:00")
async def test_bundesland_zaehlt(in_nrw: None, plan: Regel, broker: Broker) -> None:
    await broker.warte(5 * TAG)      # Fronleichnam ist am 4. Juni
    assert "04.06." in broker.werte("frei") and "04.06." not in broker.werte("arbeitstag")


@pytest.mark.beginn("2026-05-13 12:00")       # Mittwoch vor Christi Himmelfahrt
async def test_tag_ist(broker: Broker, monkeypatch: pytest.MonkeyPatch) -> None:
    schritte = []
    monkeypatch.setattr("haus.laeufe.schritt", lambda _, art, **mehr: schritte.append(mehr["text"]))
    r = Regel()
    assert r.tag_ist("arbeitstag") and not r.tag_ist("frei") and not r.tag_ist("wochenende")
    assert r.tag_ist("feiertag", in_tagen=1) and r.tag_ist("frei", in_tagen=1) and not r.tag_ist("arbeitstag", in_tagen=1)
    assert r.tag_ist("wochenende", in_tagen=3) and r.tag_ist("arbeitstag", in_tagen=-1)
    assert schritte[-1] == "Bedingung trifft nicht zu: Der 14.05.2026 (Christi Himmelfahrt) ist kein Arbeitstag"
    with pytest.raises(ValueError, match="Möglich sind arbeitstag, frei"):
        r.tag_ist("werktag")


@pytest.mark.beginn("2026-05-13 12:00")
async def test_laufzeit_nennt_tage_und_naechsten_lauf(broker: Broker, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(zaehlt, "_ausloeser", {})

    class R(Regel):
        def start(self) -> None:
            self.taeglich("06:30", self.nichts, nur="arbeitstag")

        def nichts(self) -> None:
            pass
    R()
    a = next(a for a in zaehlt.stand("test_kalender.py")["ausloeser"] if a["art"] == "Zeitplan")
    assert a["name"] == "Um 06:30 an Arbeitstagen"
    assert a["naechster"] == datetime.datetime(2026, 5, 15, 6, 30).timestamp()
    with pytest.raises(ValueError, match="gibt es nicht"):
        Regel().taeglich("06:30", R.nichts, nur="werktag")
