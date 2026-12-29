"""RUSH an einem echten Broker (Mosquitto) mit Anmeldung. In der CI Pflicht, sonst übersprungen, wenn mosquitto fehlt."""
import json
import os
import shutil
import socket
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from paho.mqtt.client import Client, MQTTMessage
from paho.mqtt.enums import CallbackAPIVersion

from umgebung import Umgebung, warte_bis

PASSWORT = "am-broker-geheim"
PROGRAMM = shutil.which("mosquitto", path=f"{os.environ['PATH']}:/usr/sbin")
pytestmark = [
    pytest.mark.skipif(bool(os.environ.get("ZENTRALE_IM_TEST")), reason="läuft schon im Systemtest"),
    pytest.mark.skipif(not PROGRAMM and not os.environ.get("CI"), reason="mosquitto ist nicht installiert")]
SKRIPT = '''"""Verdoppelt"""
from haus.regel import Regel


class S(Regel):
    def start(self) -> None:
        self.bei("haus/probe/zahl", self.neu)

    def neu(self, wert: float) -> None:
        self.sende("haus/probe/doppelt", wert * 2, behalten=True)
        self.sende("haus/probe/geraet/set", "ON")


S()
'''


class Broker:
    """Mosquitto mit Benutzer und Passwort, dazu ein Gerät, das mithört und sendet"""

    def __init__(self, tmp: Path) -> None:
        assert PROGRAMM, "mosquitto fehlt"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        passwoerter, self.konfiguration = tmp / "passwoerter", tmp / "mosquitto.conf"
        subprocess.run([str(Path(PROGRAMM).parent.parent / "bin/mosquitto_passwd"), "-b", "-c", passwoerter, "rush", PASSWORT], check=True)
        self.konfiguration.write_text(f"listener {self.port} 127.0.0.1\nallow_anonymous false\npassword_file {passwoerter}\n"
                                      + ("user root\n" if os.getuid() == 0 else ""))
        self.gehoert: list[tuple[str, str, bool]] = []
        self.starte()
        self.geraet = Client(CallbackAPIVersion.VERSION2)
        self.geraet.username_pw_set("rush", PASSWORT)
        self.geraet.reconnect_delay_set(1, 1)
        bereit = threading.Event()
        self.geraet.on_connect = lambda k, *_: k.subscribe("#")
        self.geraet.on_subscribe = lambda *_: bereit.set()
        self.geraet.on_message = self._hoere
        warte_bis(self._verbindet)
        self.geraet.loop_start()
        assert bereit.wait(20)

    def _verbindet(self) -> bool:
        assert self.prozess.poll() is None, f"mosquitto endet sofort mit Code {self.prozess.returncode}, darf es {self.konfiguration} lesen?"
        return self.geraet.connect("127.0.0.1", self.port) == 0

    def _hoere(self, _klient: Client, _daten: Any, n: MQTTMessage) -> None:
        self.gehoert.append((n.topic, n.payload.decode(), n.retain))

    def starte(self) -> None:
        assert PROGRAMM
        self.prozess = subprocess.Popen([PROGRAMM, "-c", self.konfiguration], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def halte_an(self) -> None:
        self.prozess.terminate()
        self.prozess.wait(10)

    def sende(self, topic: str, wert: object, behalten: bool = False) -> None:
        self.geraet.publish(topic, str(wert), qos=1, retain=behalten).wait_for_publish(10)

    def werte(self, topic: str) -> list[str]:
        return [w for t, w, _ in list(self.gehoert) if t == topic]

    def gespeichert(self, topic: str) -> str | None:
        """Was ein neuer Empfänger sofort bekommt, None ohne gespeicherte Nachricht"""
        da: list[tuple[str, str]] = []
        fertig = threading.Event()
        k = Client(CallbackAPIVersion.VERSION2)
        k.username_pw_set("rush", PASSWORT)
        k.on_connect = lambda k, *_: k.subscribe([(topic, 1), ("ende", 1)])
        k.on_subscribe = lambda k, *_: k.publish("ende", "x", qos=1)      # kommt nach allem Gespeicherten

        def hoere(_klient: Client, _daten: Any, n: MQTTMessage) -> None:
            da.append((n.topic, n.payload.decode()))
            if n.topic == "ende":
                fertig.set()
        k.on_message = hoere
        k.connect("127.0.0.1", self.port)
        k.loop_start()
        assert fertig.wait(10)
        k.disconnect()
        k.loop_stop()
        return next((w for t, w in da if t == topic), None)

    def ende(self) -> None:
        self.geraet.disconnect()
        self.geraet.loop_stop()
        self.halte_an()


@pytest.fixture
def broker(tmp_path: Path) -> Iterator[Broker]:
    b = Broker(tmp_path)
    yield b
    b.ende()


@pytest.fixture
def z(tmp_path: Path, broker: Broker) -> Iterator[Umgebung]:
    """RUSH, noch ohne Broker"""
    umgebung = Umgebung(tmp_path)
    yield umgebung
    umgebung.ende()


def verbinde(z: Umgebung, broker: Broker, **mehr: Any) -> dict[str, Any]:
    antwort: dict[str, Any] = z.api("einstellungen/mqtt", {
        "host": "127.0.0.1", "port": broker.port, "nutzer": "rush", "passwort": PASSWORT, **mehr})
    if antwort.get("ok"):
        warte_bis(lambda: z.status()["mqtt"]["verbunden"] and z.status()["motor"]["zustand"] == "läuft")
    return antwort


def test_verbinden_empfangen_senden(z: Umgebung, broker: Broker) -> None:
    broker.sende("alt/bad/temp", "21,5 °C", behalten=True)
    falsch = verbinde(z, broker, passwort="falsch")
    assert falsch["code"] == 400 and falsch["fehler"].startswith("Benutzer oder Passwort stimmt nicht")
    assert z.status()["mqtt"]["eingerichtet"] is False      # gespeichert wird nur, was geht
    assert verbinde(z, broker)["ok"]
    assert PASSWORT not in json.dumps(z.api("einstellungen"))

    broker.sende("alt/flur/licht", '{"an": true, "helligkeit": 40}')
    warte_bis(lambda: z.api("topics?suche=alt")["treffer"] == 2)
    temp, licht = z.api("topic?name=alt/bad/temp"), z.api("topic?name=alt/flur/licht")
    assert (temp["wert"], temp["retained"]) == ("21,5 °C", True) and licht["retained"] is False
    assert {f["feld"] for f in licht["felder"]} == {"an", "helligkeit"}
    assert z.api("topic?name=gibt/es/nicht")["code"] == 404
    assert [n["wert"] for n in z.api("nachrichten?suche=alt/%2B/temp")["nachrichten"]] == ["21,5 °C"]

    assert "alt/bad/temp" in z.api("statistik/text")["text"] and "alt/bad/temp" in z.api("statistik/export")["topics"]
    assert z.api("statistik")["topics"] >= 2
    assert z.api("statistik/zuruecksetzen", {})["ok"] and "alt/bad/temp" not in z.api("statistik/export")["topics"]

    assert z.api("senden", {"topic": "alt/flur/licht/set", "wert": "ON"})["ok"]
    warte_bis(lambda: broker.werte("alt/flur/licht/set") == ["ON"])
    assert broker.gespeichert("alt/flur/licht/set") is None and broker.gespeichert("alt/bad/temp") == "21,5 °C"
    assert z.api("senden", {"topic": "alt/#", "wert": "x"})["code"] == 400

    broker.sende("haus/host/nas", '{"cpu": 5, "ram": {"prozent": 40, "gb": 8}, "platten": {}, "container": {}}', behalten=True)
    warte_bis(lambda: [h["name"] for h in z.status()["hosts"]] == ["nas"])
    assert z.api("hosts/entfernen", {"host": "nas"})["ok"] and z.api("hosts/entfernen", {"host": "nas"})["code"] == 404
    assert z.status()["hosts"] == [] and broker.gespeichert("haus/host/nas") is None


def test_skript_szene_und_geraet_aus_der_live_ansicht(z: Umgebung, broker: Broker) -> None:
    assert verbinde(z, broker)["ok"]
    assert z.speichere("verdoppeln.py", SKRIPT)["ok"]
    warte_bis(lambda: z.status()["skripte"][0]["zustand"] == "läuft")
    broker.sende("haus/probe/zahl", 21)
    warte_bis(lambda: broker.werte("haus/probe/geraet/set") == ["ON"])
    assert float(broker.gespeichert("haus/probe/doppelt") or 0) == 42 and broker.gespeichert("haus/probe/geraet/set") is None
    assert "haus/probe/doppelt" in warte_bis(lambda: z.api("laeufe/text?skript=verdoppeln.py")["text"])

    broker.sende("x/LMP_A/state", "off", behalten=True)
    broker.sende("x/LMP_A/set", "off")
    warte_bis(lambda: z.api("topics?suche=LMP_A")["treffer"] == 2)
    gefunden = z.api("datenpunkte/aus_topic", {"topic": "x/LMP_A/state"})
    punkt = gefunden["neu"][0]["eintrag"]
    assert (punkt["lesen"], punkt["setzen"]) == ("x/LMP_A/state", "x/LMP_A/set")
    lampe = {"name": "lampe", "titel": "Lampe", "lesen": punkt["lesen"], "setzen": punkt["setzen"], "typ": "schalter", "an": "on",
             "aus": "off"}
    assert z.api("datenpunkte", {"eintraege": [lampe]})["ok"]
    assert z.api("tabellen/szenen", {"eintrag": {
        "name": "abend", "titel": "Abend", "aus": "vorher", "punkte": [{"punkt": "lampe", "wert": "ON"}]}})["ok"]
    warte_bis(lambda: broker.werte("haus/szene/abend")[-1:] == ["OFF"])
    assert z.api("szenen/abend/schalten", {"an": True})["ok"]
    warte_bis(lambda: "on" in broker.werte("x/LMP_A/set"))
    broker.sende("x/LMP_A/state", "on", behalten=True)
    warte_bis(lambda: broker.werte("haus/szene/abend")[-1:] == ["ON"] and z.api("szenen")["szenen"][0]["aktiv"])
    assert broker.gespeichert("haus/szene/abend/set") is None and broker.gespeichert("x/LMP_A/set") is None


def test_nur_zuhoeren_und_neustart_des_brokers(z: Umgebung, broker: Broker) -> None:
    assert verbinde(z, broker, nur_lesen=True)["ok"]
    assert z.speichere("verdoppeln.py", SKRIPT)["ok"]
    warte_bis(lambda: z.status()["skripte"][0]["zustand"] == "läuft")
    broker.sende("haus/probe/zahl", 1)
    warte_bis(lambda: z.api("laeufe/text?skript=verdoppeln.py")["text"])
    assert z.api("senden", {"topic": "a", "wert": "x"})["code"] == 409
    assert broker.werte("haus/probe/doppelt") == []

    # ohne Passwort gilt das gespeicherte, solange es derselbe Broker ist
    assert z.api("einstellungen/mqtt", {"host": "127.0.0.1", "port": broker.port, "nutzer": "rush"})["ok"]
    broker.halte_an()
    warte_bis(lambda: not z.status()["mqtt"]["verbunden"] and z.status()["mqtt"]["fehler"])
    assert z.api("senden", {"topic": "a", "wert": "x"}).get("ok") is None
    broker.starte()
    warte_bis(lambda: z.status()["mqtt"]["verbunden"])
    assert any("Unterbrechung" in e["text"] for e in z.api("protokoll"))
    warte_bis(lambda: broker.geraet.is_connected())

    def rechnet_wieder() -> bool:
        broker.sende("haus/probe/zahl", 4)
        return "8" in {w.removesuffix(".0") for w in broker.werte("haus/probe/doppelt")}
    warte_bis(rechnet_wieder)
