GERAET, ZUSTAND = "haus/beispiel/buegeleisen/set", "haus/beispiel/buegeleisen"
MELDUNG = "haus/beispiel/buegeleisen/meldung"


async def test_geraet_bestaetigt(broker, skript) -> None:
    skript("SKRIPT.py")
    await broker.empfange(ZUSTAND, "ON")
    while not broker.werte(GERAET):
        await broker.warte(5)
    await broker.empfange(ZUSTAND, "OFF")
    await broker.warte(60)
    assert broker.werte(GERAET) == ["OFF"]
    assert broker.werte(MELDUNG) == ["ist aus"]


async def test_geraet_reagiert_nicht(broker, skript) -> None:
    skript("SKRIPT.py")
    await broker.empfange(ZUSTAND, "ON")
    await broker.warte(24 * 3600 + 60)      # beginnt der Test genau um 23 Uhr, kommen die Versuche erst nach einem Tag
    assert broker.werte(GERAET) == ["OFF"] * 3
    assert broker.werte(MELDUNG) == ["reagiert nicht"]
