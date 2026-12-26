#!/usr/bin/env python3
"""Kleiner Helfer für einen anderen Docker-Host: Startet auf Zuruf von RUSH genau einen Container neu, sonst nichts.

Läuft mit demselben Image wie RUSH. Umgebungsvariablen: CONTAINER, SCHLUESSEL.
"""
import hmac
import http.client
import json
import os
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import quote

CONTAINER, SCHLUESSEL = os.environ.get("CONTAINER", ""), os.environ.get("SCHLUESSEL", "")
SOCKET, PORT = os.environ.get("DOCKER_SOCKET", "/var/run/docker.sock"), int(os.environ.get("PORT", "5001"))


class Docker(http.client.HTTPConnection):
    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(SOCKET)


def docker(methode: str, pfad: str) -> tuple[int, dict[str, Any]]:
    verbindung = Docker("localhost", timeout=60)
    try:
        verbindung.request(methode, f"/containers/{quote(CONTAINER, safe='')}/{pfad}")
        antwort = verbindung.getresponse()
        return antwort.status, json.loads(antwort.read() or b"{}")
    finally:
        verbindung.close()


class Anfrage(BaseHTTPRequestHandler):
    timeout = 10

    def _antworte(self, code: int, **daten: Any) -> None:
        inhalt = json.dumps({"container": CONTAINER, **daten}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(inhalt)))
        self.end_headers()
        self.wfile.write(inhalt)

    def _bearbeite(self, methode: str, pfad: str) -> None:
        if not hmac.compare_digest(self.headers.get("X-Schluessel", "").encode(), SCHLUESSEL.encode()):
            return self._antworte(403, fehler="Der Schlüssel stimmt nicht")
        try:
            code, daten = docker(methode, pfad)
        except (OSError, ValueError, http.client.HTTPException) as fehler:
            return self._antworte(502, fehler=f"Docker antwortet nicht: {fehler}")
        if code >= 400:
            return self._antworte(502, fehler=daten.get("message") or f"Docker meldet {code}")
        self._antworte(200, laeuft=daten.get("State", {}).get("Running"))

    def do_GET(self) -> None:
        self._bearbeite("GET", "json")

    def do_POST(self) -> None:
        self._bearbeite("POST", "restart?t=10")


if __name__ == "__main__":
    if not CONTAINER or len(SCHLUESSEL) < 16:
        raise SystemExit("CONTAINER und SCHLUESSEL (mindestens 16 Zeichen) setzen")
    print(f"Bereit für den Neustart von {CONTAINER}", flush=True)
    ThreadingHTTPServer(("", PORT), Anfrage).serve_forever()
