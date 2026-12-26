import runpy
from pathlib import Path

import pytest
from aiomqtt import Message
from HABApp.mqtt.mqtt_payload import get_msg_payload
from HABApp.testing.conftest import *  # noqa: F403  (Fixtures von HABApp: simulierte Zeit und MQTT)


REGELN = Path(__file__).parent / "skripte/regeln"


def wie_vom_broker(payload):
    """Wandelt Text so um, wie HABApp es bei einer echten Nachricht tut (JSON, Zahl, Text)."""
    return get_msg_payload(Message("t", str(payload).encode(), 0, False, 0, None))[1]


class Broker:
    def __init__(self, handler, zeit):
        self._handler, self._zeit, self.gesendet = handler, zeit, []
        original = handler.msg_to_event

        def mitschreiben(topic, payload, retain):
            self.gesendet.append((topic, payload))
            original(topic, payload, retain)
        handler.msg_to_event = mitschreiben

    async def empfange(self, topic, payload):
        self._handler.msg_to_event(topic, wie_vom_broker(payload), False)
        await self._zeit.sleep()

    async def warte(self, sekunden):
        await self._zeit.advance(sekunden)

    def werte(self, topic):
        return [p for t, p in self.gesendet if t == topic]


@pytest.fixture
def broker(rule_testing, mqtt_msg_handler, time_control):
    return Broker(mqtt_msg_handler, time_control)


@pytest.fixture
def skript(rule_testing):
    """Lädt ein Skript aus skripte/regeln genau so, wie HABApp es tut."""
    return lambda name: runpy.run_path(str(REGELN / name))
