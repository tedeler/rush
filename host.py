#!/usr/bin/env python3
"""Kleiner Helfer je Docker-Host: Schickt CPU, RAM, Festplatten und den Zustand der Container per MQTT an RUSH.

Läuft mit demselben Image wie RUSH. Er abonniert nichts, öffnet keinen Port und fragt Docker nur ab, kann also nichts
schalten. Umgebungsvariablen: HOST, MQTT_HOST, MQTT_PORT, MQTT_TLS (ja, nein, ungeprueft), MQTT_NUTZER, MQTT_PASSWORT.
Weitere Festplatten zählen mit, sobald etwas von ihnen unter /platten/<Name> eingehängt ist. Den fertigen Stack zeigen die
Einstellungen unter „Hosts und Container“.
"""
import asyncio
import datetime
import http.client
import json
import os
import re
import socket
import ssl
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import quote

import aiomqtt

TAKT = 30
VERSUCH_MAX = 60
TOPIC = "haus/host/"
SOCKET = os.environ.get("DOCKER_SOCKET", "/var/run/docker.sock")
NIE = "0001-01-01"                   # so schreibt Docker „noch nie“
Zeiten = tuple[int, int]             # (beschäftigt, gesamt)


# ---- Host ----

def quelle(name: str) -> Path:
    """In einem LXC-Container zeigt nur das /proc des Hosts dessen eigene Werte. Deshalb hängt der Stack die Dateien ein."""
    eingehaengt = Path("/host") / name
    return eingehaengt if eingehaengt.is_file() else Path("/proc") / name


def cpu_zeiten(stat: str) -> Zeiten:
    """Aus der ersten Zeile von /proc/stat. Warten auf die Festplatte zählt nicht als Arbeit."""
    werte = [int(w) for w in stat.splitlines()[0].split()[1:9]]
    return sum(werte) - werte[3] - werte[4], sum(werte)


def cpu_prozent(vorher: Zeiten, jetzt: Zeiten) -> float | None:
    gesamt = jetzt[1] - vorher[1]
    return round(min(max((jetzt[0] - vorher[0]) / gesamt, 0), 1) * 100, 1) if gesamt > 0 else None


def ram(meminfo: str) -> dict[str, float]:
    """Belegt ist, was Programme wirklich brauchen, ohne den Zwischenspeicher für Dateien"""
    werte = {n: int(w) for n, w in re.findall(r"^(\w+):\s+(\d+)", meminfo, re.MULTILINE)}
    gesamt, frei = werte["MemTotal"], werte["MemAvailable"]
    return {"prozent": round((gesamt - frei) / gesamt * 100, 1), "gb": round(gesamt / 1024 ** 2, 1)}


def platten(ordner: Path = Path("/platten")) -> dict[str, dict[str, float]]:
    """Das eigene Dateisystem liegt dort, wo Docker seine Daten hat. Dazu kommt alles, was unter /platten eingehängt ist."""
    gefunden: dict[str, dict[str, float]] = {}
    gesehen: list[tuple[int, int, int]] = []
    orte = sorted(ordner.iterdir()) if ordner.is_dir() else []
    for name, ort in [*((o.name.replace(".", "_"), o) for o in orte), ("Docker", Path("/"))]:
        try:
            s = os.statvfs(ort)
        except OSError:                  # etwa eine Netzfreigabe, die gerade fehlt
            continue
        gesamt, frei = s.f_blocks * s.f_frsize, s.f_bavail * s.f_frsize
        belegt = (s.f_blocks - s.f_bfree) * s.f_frsize
        # Dieselbe Platte unter zwei Namen zählt einmal
        if not gesamt or any(g == gesamt and d == s.f_files and abs(b - belegt) < gesamt / 1000 for g, d, b in gesehen):
            continue
        gesehen.append((gesamt, s.f_files, belegt))
        # Wie df: was nur root noch nutzen darf, gilt als belegt
        gefunden[name] = {"prozent": round(belegt / (belegt + frei) * 100, 1) if belegt + frei else 100.0,
                          "frei_gb": round(frei / 1024 ** 3, 1), "gb": round(gesamt / 1024 ** 3, 1)}
    return gefunden


# ---- Docker ----

class Docker(http.client.HTTPConnection):
    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(SOCKET)


def frage(pfad: str) -> Any:
    verbindung = Docker("localhost", timeout=10)
    try:
        verbindung.request("GET", pfad)
        antwort = verbindung.getresponse()
        inhalt = antwort.read()
        if antwort.status == 404:
            return None
        if antwort.status != 200:
            raise ValueError(f"Docker meldet {antwort.status}")
        return json.loads(inhalt)
    finally:
        verbindung.close()


def sekunden(zeit: str) -> int | None:
    """Docker schreibt 2026-01-02T03:04:05.123456789Z"""
    if zeit.startswith(NIE) or not (m := re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", zeit)):
        return None
    return int(datetime.datetime.fromisoformat(m[0]).replace(tzinfo=datetime.UTC).timestamp())


def container(daten: Mapping[str, Any]) -> dict[str, Any]:
    """Nur das Nötigste. Umgebungsvariablen und Befehle gehen nie hinaus, darin stehen oft Passwörter."""
    s, ergebnis = daten["State"], {"zustand": daten["State"]["Status"]}
    if gesund := s.get("Health", {}).get("Status"):
        ergebnis["gesund"] = gesund
    if s["Status"] in ("exited", "dead"):
        ergebnis["code"] = s.get("ExitCode", 0)
        if s.get("OOMKilled"):
            ergebnis["speicher_voll"] = True
    if (seit := sekunden(s.get("StartedAt" if s.get("Running") else "FinishedAt", NIE))) is not None:
        ergebnis["seit"] = seit
    ergebnis["neustarts"] = daten.get("RestartCount", 0)
    ergebnis["dauerhaft"] = daten["HostConfig"]["RestartPolicy"]["Name"] in ("always", "unless-stopped")
    if stack := (daten["Config"].get("Labels") or {}).get("com.docker.compose.project"):
        ergebnis["stack"] = stack
    return ergebnis


def alle_container() -> dict[str, dict[str, Any]]:
    gefunden = {}
    for c in frage("/containers/json?all=1") or []:
        if daten := frage(f"/containers/{quote(c['Id'], safe='')}/json"):      # inzwischen gelöscht: None
            # Der Punkt trennt bei Grenzwerten die Ebenen des JSON
            gefunden[daten["Name"].lstrip("/").replace(".", "_")] = container(daten)
    return dict(sorted(gefunden.items()))


# ---- Senden ----

class Messung:
    def __init__(self) -> None:
        self.vorher = cpu_zeiten(quelle("stat").read_text())

    def lies(self) -> dict[str, Any]:
        jetzt = cpu_zeiten(quelle("stat").read_text())
        daten: dict[str, Any] = {"cpu": cpu_prozent(self.vorher, jetzt), "ram": ram(quelle("meminfo").read_text()),
                                 "platten": platten()}
        self.vorher = jetzt
        try:
            daten["container"] = alle_container()
        except (OSError, ValueError, KeyError, http.client.HTTPException) as fehler:
            daten["docker_fehler"] = f"Docker antwortet nicht: {fehler}"
        return daten


def verbindung(umgebung: Mapping[str, str]) -> dict[str, Any]:
    """Angaben für aiomqtt.Client aus den Umgebungsvariablen"""
    tls = umgebung.get("MQTT_TLS", "nein")
    if tls not in ("ja", "nein", "ungeprueft"):
        raise ValueError("MQTT_TLS ist ja, nein oder ungeprueft")
    kontext = None
    if tls != "nein":
        kontext = ssl.create_default_context()
        if tls == "ungeprueft":
            kontext.check_hostname, kontext.verify_mode = False, ssl.CERT_NONE
    return {"hostname": umgebung["MQTT_HOST"], "port": int(umgebung.get("MQTT_PORT") or (1883 if tls == "nein" else 8883)),
            "username": umgebung.get("MQTT_NUTZER") or None, "password": umgebung.get("MQTT_PASSWORT") or None,
            "tls_context": kontext, "timeout": 10}


async def main() -> None:
    name = os.environ.get("HOST", "")
    if not re.fullmatch(r"[\w-]+", name) or not os.environ.get("MQTT_HOST"):
        raise SystemExit("HOST (Buchstaben, Ziffern, - und _) und MQTT_HOST setzen")
    try:
        ziel = verbindung(os.environ)
    except ValueError as fehler:
        raise SystemExit(str(fehler)) from None
    messung, pause = Messung(), 1
    await asyncio.sleep(1)               # die CPU braucht zwei Messungen
    while True:
        try:
            async with aiomqtt.Client(**ziel) as k:
                print(f"Verbunden mit {ziel['hostname']}:{ziel['port']}, sende {TOPIC}{name}", flush=True)
                pause = 1
                while True:
                    daten = await asyncio.to_thread(messung.lies)
                    await k.publish(TOPIC + name, json.dumps(daten, ensure_ascii=False), retain=True)
                    await asyncio.sleep(TAKT)
        except (aiomqtt.MqttError, OSError) as fehler:
            print(f"Keine Verbindung zum Broker: {fehler}. Nächster Versuch in {pause} s", flush=True)
        await asyncio.sleep(pause)
        pause = min(pause * 2, VERSUCH_MAX)


if __name__ == "__main__":
    asyncio.run(main())
