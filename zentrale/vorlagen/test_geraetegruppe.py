async def test_erkennt_rolllaeden(broker, skript, geraete) -> None:
    await broker.empfange("beispiel/0001/level", "0.4")      # lag schon am Broker
    skript("SKRIPT.py")
    await broker.empfange("beispiel/0099/level", "1")
    await broker.empfange("beispiel/0001/temperatur", "21.5")
    assert set(geraete()) == {"Rollladen Küche", "Rollladen 0099"}
    assert geraete()["Rollladen Küche"]["setzen"] == "beispiel/0001/level/set"
