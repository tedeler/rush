SZENE = "haus/szene/filmabend"
DECKE, LAMPE, ROLLLADEN = "haus/beispiel/deckenlicht", "haus/beispiel/stehlampe", "haus/beispiel/rollladen"


async def test_szene_schaltet_nur_was_abweicht(broker, skript) -> None:
    skript("SKRIPT.py")
    await broker.empfange(DECKE, "OFF")
    await broker.empfange(LAMPE, "OFF")
    await broker.empfange(ROLLLADEN, 100)
    await broker.warte(2)
    assert broker.werte(SZENE) == ["OFF"]
    await broker.empfange(SZENE + "/set", "ON")
    assert broker.werte(DECKE + "/set") == []
    assert broker.werte(LAMPE + "/set") == ["ON"]
    assert broker.werte(ROLLLADEN + "/set") == [30]


async def test_topic_zeigt_ob_die_szene_gilt(broker, skript) -> None:
    skript("SKRIPT.py")
    for topic, wert in ((DECKE, "OFF"), (LAMPE, "ON"), (ROLLLADEN, 30)):
        await broker.empfange(topic, wert)
    await broker.warte(2)
    await broker.empfange(LAMPE, "OFF")      # von Hand ausgeschaltet
    await broker.warte(2)
    await broker.empfange(LAMPE, "ON")
    await broker.warte(2)
    assert broker.werte(SZENE) == ["ON", "OFF", "ON"]
