async def test_schaltet_mit_abstand(broker, skript) -> None:
    skript("SKRIPT.py")
    for wert in (50, 60, 66, 70, 60, 54, 60):
        await broker.empfange("haus/beispiel/luftfeuchte", wert)
    assert broker.werte("haus/beispiel/luefter/set") == ["OFF", "ON", "OFF"]
