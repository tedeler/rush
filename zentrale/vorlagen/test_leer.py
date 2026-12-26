async def test_reagiert(broker, skript, caplog) -> None:
    skript("SKRIPT.py")
    await broker.empfange("haus/beispiel/wert", "21.5")
    assert "Neuer Wert: 21.5" in caplog.text
