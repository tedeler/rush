"""Der Helfer host.py, der auf jedem Docker-Host läuft."""
import asyncio
import json
import os
import socketserver
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiomqtt
import pytest

import host


def inspiziert(name: str = "paperless", policy: str = "unless-stopped", neustarts: int = 0, **state: Any) -> dict[str, Any]:
    """Wie GET /containers/<id>/json, gekürzt"""
    return {"Name": f"/{name}", "RestartCount": neustarts, "HostConfig": {"RestartPolicy": {"Name": policy}},
            "Config": {"Env": ["DB_PASSWORT=streng-geheim"], "Labels": {"com.docker.compose.project": "dokumente"}},
            "State": {"Status": "running", "Running": True, "OOMKilled": False, "ExitCode": 0,
                      "StartedAt": "2026-01-02T03:04:05.123456789Z", "FinishedAt": "0001-01-01T00:00:00Z", **state}}


def test_cpu() -> None:
    vorher = host.cpu_zeiten("cpu  100 0 100 700 100 0 0 0 0 0\ncpu0 1 2 3\n")
    assert vorher == (200, 1000)
    jetzt = host.cpu_zeiten("cpu  125 0 125 750 200 0 0 0 0 0\n")
    assert host.cpu_prozent(vorher, jetzt) == 25.0          # 50 von 200, Warten auf die Platte zählt nicht
    assert host.cpu_prozent(vorher, vorher) is None


def test_ram_ohne_zwischenspeicher() -> None:
    assert host.ram("MemTotal: 8388608 kB\nMemFree: 100 kB\nMemAvailable:   2097152 kB\n") == {"prozent": 75.0, "gb": 8.0}


def test_platten(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("System", "Daten", "Doppelt", "Weg.db"):
        (tmp_path / name).touch()

    def statvfs(ort: Path) -> SimpleNamespace:
        if ort.name == "Weg.db":
            raise OSError
        blocks = 2000 if ort.name == "Daten" else 1000
        return SimpleNamespace(f_frsize=1024 ** 3, f_blocks=blocks, f_bfree=250, f_bavail=200, f_files=blocks)
    monkeypatch.setattr(os, "statvfs", statvfs)
    # „Docker“ und „System“ sind dieselbe Platte wie „Doppelt“
    assert host.platten(tmp_path) == {"Daten": {"prozent": 89.7, "frei_gb": 200, "gb": 2000},
                                      "Doppelt": {"prozent": 78.9, "frei_gb": 200, "gb": 1000}}


def test_container() -> None:
    c = host.container(inspiziert(Health={"Status": "healthy"}))
    assert c == {"zustand": "running", "gesund": "healthy", "seit": 1767323045, "neustarts": 0, "dauerhaft": True, "stack": "dokumente"}
    c = host.container(inspiziert(policy="no", Status="exited", Running=False, ExitCode=137, OOMKilled=True,
                                  FinishedAt="2026-01-02T03:04:06Z"))
    assert (c["code"], c["speicher_voll"], c["seit"], c["dauerhaft"]) == (137, True, 1767323046, False)
    assert "seit" not in host.container(inspiziert(Status="created", Running=False))


@pytest.fixture
def docker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    """Docker an einem Unix-Socket, merkt sich jede Anfrage"""
    s = SimpleNamespace(anfragen=[], container={"a1": inspiziert(), "b2": inspiziert("web.1")}, liste=["a1", "b2"])

    class Anfrage(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            s.anfragen.append(self.requestline)
            daten = [{"Id": i} for i in s.liste] if self.path == "/containers/json?all=1" else s.container.get(self.path.split("/")[2])
            inhalt = json.dumps(daten or {"message": "weg"}).encode()
            self.send_response(200 if daten else 404)
            self.send_header("Content-Length", str(len(inhalt)))
            self.end_headers()
            self.wfile.write(inhalt)

        def address_string(self) -> str:
            return "unix"

        def log_message(self, *_: Any) -> None:
            pass
    pfad = str(tmp_path / "docker.sock")
    monkeypatch.setattr(host, "SOCKET", pfad)
    server = socketserver.ThreadingUnixStreamServer(pfad, Anfrage)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield s
    server.shutdown()
    server.server_close()


def test_fragt_docker_nur_ab(docker: SimpleNamespace) -> None:
    docker.liste.append("c3")                # zwischen Liste und Nachfrage gelöscht
    daten = host.Messung().lies()
    assert list(daten["container"]) == ["paperless", "web_1"] and "docker_fehler" not in daten
    assert "streng-geheim" not in json.dumps(daten)
    assert docker.anfragen and all(a.startswith("GET ") for a in docker.anfragen)


def test_ohne_docker_kommt_der_rest(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(host, "SOCKET", str(tmp_path / "fehlt.sock"))
    daten = host.Messung().lies()
    assert "container" not in daten and "Docker antwortet nicht" in daten["docker_fehler"]
    assert 0 < daten["ram"]["prozent"] < 100 and daten["platten"]


def test_verbindung() -> None:
    v = host.verbindung({"MQTT_HOST": "mqtt.example.org", "MQTT_TLS": "ja", "MQTT_NUTZER": "host"})
    assert (v["port"], v["username"], v["password"]) == (8883, "host", None) and v["tls_context"].check_hostname
    assert host.verbindung({"MQTT_HOST": "x"})["port"] == 1883
    with pytest.raises(ValueError, match="MQTT_TLS"):
        host.verbindung({"MQTT_HOST": "x", "MQTT_TLS": "true"})


async def test_sendet_und_verbindet_sich_neu(monkeypatch: pytest.MonkeyPatch, docker: SimpleNamespace) -> None:
    gesendet, verbindungen = [], []

    class Client:
        def __init__(self, **ziel: Any) -> None:
            verbindungen.append(ziel["hostname"])

        async def __aenter__(self) -> "Client":
            if len(verbindungen) == 1:
                raise aiomqtt.MqttError("weg")
            return self

        async def __aexit__(self, *_: object) -> None:
            pass

        async def publish(self, topic: str, text: str, retain: bool) -> None:
            gesendet.append((topic, json.loads(text), retain))
            if len(gesendet) == 2:
                raise asyncio.CancelledError
    monkeypatch.setattr(aiomqtt, "Client", Client)
    monkeypatch.setattr(host, "TAKT", 0)
    monkeypatch.setenv("HOST", "nas")
    monkeypatch.setenv("MQTT_HOST", "mqtt.example.org")
    with pytest.raises(asyncio.CancelledError):
        await host.main()
    assert len(verbindungen) == 2 and [(t, r) for t, _, r in gesendet] == [("haus/host/nas", True)] * 2
    assert set(gesendet[0][1]) == {"cpu", "ram", "platten", "container"}


async def test_ohne_namen_startet_er_nicht(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOST", "nas/keller")
    monkeypatch.setenv("MQTT_HOST", "x")
    with pytest.raises(SystemExit, match="HOST"):
        await host.main()
