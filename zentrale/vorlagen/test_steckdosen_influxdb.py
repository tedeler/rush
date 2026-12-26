async def test_tasmota(broker, skript, influx) -> None:
    skript("SKRIPT.py")
    await broker.empfange("tele/waschmaschine/SENSOR",
                          '{"Time":"2026-01-01T12:00:00","ENERGY":{"Total":12.345,"Power":7,"Voltage":231}}')
    assert influx == [("SmartSteckdosen", {"geraet": "waschmaschine"},
                       {"TotalEnergie": 12.345, "Spannung": 231, "Leistung": 7})]


async def test_shelly_rechnet_in_kwh(broker, skript, influx) -> None:
    skript("SKRIPT.py")
    await broker.empfange("shelly/kuehlschrank/status/switch:0",
                          '{"id":0,"output":true,"apower":61.5,"voltage":230.1,"aenergy":{"total":45600.0}}')
    assert influx == [("SmartSteckdosen", {"geraet": "kuehlschrank"},
                       {"TotalEnergie": 45.6, "Spannung": 230.1, "Leistung": 61.5})]


async def test_anderes_bleibt_draussen(broker, skript, influx) -> None:
    skript("SKRIPT.py")
    await broker.empfange("tele/bad/SENSOR", '{"AM2301":{"Temperature":21.5}}')
    await broker.empfange("tele/bad/SENSOR", "kaputt")
    await broker.empfange("shelly/tor/status/switch:0", '{"id":0,"output":false}')
    await broker.empfange("tele/bad/zimmer/SENSOR", '{"ENERGY":{"Total":1}}')
    # Beim Verbinden wiederholte Werte sind alt und gehören nicht mit der jetzigen Uhrzeit in die Datenbank
    await broker.empfange("tele/ofen/SENSOR", '{"ENERGY":{"Total":1}}', gespeichert=True)
    assert influx == []
