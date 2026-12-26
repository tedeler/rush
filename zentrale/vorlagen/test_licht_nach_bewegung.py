BEWEGUNG, LICHT = "haus/beispiel/bewegung", "haus/beispiel/licht/set"


async def test_licht_geht_nach_fuenf_minuten_aus(broker, skript) -> None:
    skript("SKRIPT.py")
    await broker.empfange(BEWEGUNG, "ON")
    await broker.warte(4 * 60)
    await broker.empfange(BEWEGUNG, "ON")   # neue Bewegung verlängert
    await broker.warte(4 * 60)
    assert broker.werte(LICHT) == ["ON", "ON"]
    await broker.warte(2 * 60)
    assert broker.werte(LICHT) == ["ON", "ON", "OFF"]
