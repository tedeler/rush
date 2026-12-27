import datetime
import runpy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import eascheduler
import pytest
from aiomqtt import Message
from HABApp.mqtt.mqtt_payload import get_msg_payload
from HABApp.testing.conftest import *  # noqa: F403  (Fixtures von HABApp: simulierte Zeit und MQTT)
from HABApp.testing.time import UserStartTimeOptions
from whenever import Instant

from haus import regel
from haus.datenpunkte import Eintrag
from haus.regel import Regel

REGELN = Path(__file__).parent / "skripte/regeln"


def wie_vom_broker(payload: object) -> Any:
    """Wandelt Text so um, wie HABApp es bei einer echten Nachricht tut (JSON, Zahl, Text)."""
    return get_msg_payload(Message("t", str(payload).encode(), 0, False, 0, None))[1]


@pytest.fixture(scope="session", autouse=True)
def ort(set_scheduler_config: None) -> None:
    """Für Sonnenauf- und -untergang, wie in habapp/config.yml"""
    eascheduler.set_location(51.0, 10.0, 200.0)


@pytest.fixture      # type: ignore[no-redef]  # ersetzt die gleichnamige von HABApp
def user_start_time(request: pytest.FixtureRequest) -> UserStartTimeOptions:
    """Beginn der simulierten Zeit: die letzte volle Stunde oder @pytest.mark.beginn("2026-05-14 05:00")"""
    marke = request.node.get_closest_marker("beginn")
    start = Instant(datetime.datetime.fromisoformat(marke.args[0]).astimezone()) if marke else Instant.now().round("hour", mode="floor")
    return UserStartTimeOptions(start=start, keep_ticking=False)


class Broker:
    def __init__(self, handler: Any, zeit: Any) -> None:
        self._handler, self._zeit = handler, zeit
        self.gesendet: list[tuple[str, Any]] = []
        original = handler.msg_to_event

        def mitschreiben(topic: str, payload: Any, retain: bool) -> None:
            self.gesendet.append((topic, payload))
            original(topic, payload, retain)
        handler.msg_to_event = mitschreiben

    async def empfange(self, topic: str, payload: object, gespeichert: bool = False) -> None:
        self._handler.msg_to_event(topic, wie_vom_broker(payload), gespeichert)
        await self._zeit.sleep()

    async def warte(self, sekunden: float) -> None:
        await self._zeit.advance(sekunden)

    def werte(self, topic: str) -> list[Any]:
        return [p for t, p in self.gesendet if t == topic]


@pytest.fixture
def broker(rule_testing: Any, mqtt_msg_handler: Any, time_control: Any) -> Broker:
    regel._letzte.clear()
    return Broker(mqtt_msg_handler, time_control)


@pytest.fixture
def skript(rule_testing: Any) -> Callable[[str], dict[str, Any]]:
    """Lädt ein Skript aus skripte/regeln genau so, wie HABApp es tut. Der Dateiname genügt, egal in welchem Ordner es liegt."""
    return lambda name: runpy.run_path(str(next(REGELN.rglob(Path(name).name), REGELN / name)))


@pytest.fixture
def influx(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    """Sammelt, was ein Skript nach InfluxDB schreibt: [(Messung, Tags, Felder)], bei eigenem Bucket mit ihm als viertem, bei einem
    weiteren Ziel (Messung, Tags, Felder, Bucket oder None, Ziel)"""
    liste: list[tuple[Any, ...]] = []
    monkeypatch.setattr("haus.influx.schreibe", lambda messung, tags, felder, bucket=None, ziel=None: liste.append(
        (messung, tags, felder, bucket, ziel) if ziel else (messung, tags, felder, bucket) if bucket else (messung, tags, felder)))
    return liste


@pytest.fixture
def geraete(broker: Broker) -> Callable[[], dict[str, Eintrag]]:
    """Was Skripte mit erkenne() gefunden haben: geraete()["Rollladen Bad"]["setzen"]"""
    regel._erkannt.clear()
    return lambda: {e["titel"]: e for alle in regel._erkannt.values() for topics in alle.values()
                    for liste in topics.values() for e in liste}


@pytest.fixture
def ohne(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Schaltet Befehle von Regel ab, damit ein Test nicht von der Uhrzeit abhängt: ohne("taeglich", "alle")"""
    def schalte_ab(*befehle: str) -> None:
        for b in befehle:
            monkeypatch.setattr(Regel, b, lambda *_, **__: True)
    return schalte_ab
