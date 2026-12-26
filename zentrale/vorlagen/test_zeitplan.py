async def test_schaltet_einmal_am_tag_ein_und_aus(broker, skript) -> None:
    skript("SKRIPT.py")
    await broker.warte(24 * 3600)
    assert sorted(broker.werte("haus/beispiel/steckdose/set")) == ["OFF", "ON"]
