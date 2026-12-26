"""Der Ablauf beim Testen einer Verbindung, wie ihn Oberfläche und Protokoll zeigen."""
import asyncio
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from haus import influx
from zentrale import mqtt
from zentrale.verbindung import Verbindungstests

VERBINDUNG = {"host": "127.0.0.1", "nutzer": "rush", "passwort": "geheim", "tls": False}


@pytest.fixture
async def broker() -> AsyncIterator[SimpleNamespace]:
    """Spricht gerade genug MQTT 3.1.1: Anmelden, abonnieren, eine Nachricht"""
    async def bediene(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            while kopf := await r.read(1):
                laenge = (await r.readexactly(1))[0]
                inhalt = await r.readexactly(laenge)
                art = kopf[0] >> 4
                if art == 1:
                    w.write(bytes([0x20, 2, 0, b.code]))
                elif art == 8:
                    w.write(bytes([0x90, 3]) + inhalt[:2] + bytes([b.abo]))
                    if b.nachricht:
                        w.write(bytes([0x30, 6]) + b"\0\3a/b5")
                elif art == 14:
                    break
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        w.close()
    b = SimpleNamespace(code=0, abo=0, nachricht=True)
    server = await asyncio.start_server(bediene, "127.0.0.1", 0)
    b.m = {**VERBINDUNG, "port": server.sockets[0].getsockname()[1]}
    yield b
    server.close()


async def pruefe(m: dict[str, Any]) -> tuple[str | None, list[str]]:
    schritte = []
    grund = await mqtt.teste(m, lambda text, ok=True: schritte.append(text))
    return grund, schritte


async def test_mqtt_schritt_fuer_schritt(broker: SimpleNamespace) -> None:
    grund, schritte = await pruefe(broker.m)
    assert grund is None and schritte[0].startswith("Ziel 127.0.0.1, Port ")
    assert schritte[1:] == ["Verbunden, unverschlüsselt", "Angemeldet als rush", "Alle Topics abonniert",
                            "Erste Nachricht empfangen: a/b"]
    broker.abo = 128
    assert "nicht alle Topics" in (await pruefe(broker.m))[1][-1]
    broker.code = 5
    grund, schritte = await pruefe(broker.m)
    assert grund.startswith("Benutzer oder Passwort stimmt nicht (") and schritte[-1] == "Verbunden, unverschlüsselt"


async def test_mqtt_ohne_broker() -> None:
    grund, schritte = await pruefe({**VERBINDUNG, "port": 1})
    assert grund.startswith("Unter dieser Adresse antwortet kein Broker") and len(schritte) == 1


async def test_ergebnis_ohne_zugangsdaten(tmp_path: Path) -> None:
    zeilen = []
    protokoll = SimpleNamespace(dazu=lambda stufe, quelle, text: zeilen.append((stufe, quelle, text)))

    async def pruefung(schritt: Callable[..., Any]) -> str:
        schritt("Antwort: geheim-123 passt nicht")
        return "geheim-123 abgelehnt"
    r = await Verbindungstests(tmp_path / "t.json", protokoll).laufe("influx/", "InfluxDB", pruefung, "geheim-123", "")
    assert r["grund"] == "*** abgelehnt" and [s["ok"] for s in r["ablauf"]] == [True, False]
    assert zeilen[0][:2] == ("WARNING", "verbindung") and "FEHLER: *** abgelehnt" in zeilen[0][2]
    assert "geheim" not in json.dumps([r, zeilen]) + (tmp_path / "t.json").read_text()
    t = Verbindungstests(tmp_path / "t.json", protokoll)
    assert t.letzte["influx/"] == r
    t.vergiss("influx/")
    assert Verbindungstests(tmp_path / "t.json", protokoll).letzte == {}


def test_influx_ohne_auskunft() -> None:
    assert influx.fassung("http://127.0.0.1:9") is None
