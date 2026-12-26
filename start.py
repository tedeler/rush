#!/usr/bin/env python3
"""Startet RUSH und hält es am Laufen. Liegt fest im Image und aktualisiert sich nicht selbst.

Neue Versionen laufen zuerst auf Probe. Meldet sich eine nicht gesund, startet automatisch wieder die vorige.
"""
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

IMAGE = Path(os.environ.get("ZENTRALE_IMAGE", Path(__file__).resolve().parent))
DATEN = Path(os.environ.get("ZENTRALE_DATEN", "/data"))
PORT = int(os.environ.get("ZENTRALE_PORT", "8080"))
PROBEZEIT = float(os.environ.get("ZENTRALE_PROBEZEIT", "90"))
NEUSTART = 42   # Exit-Code: bitte mit der jetzt aktiven Version neu starten
AKTIV = DATEN / "aktiv.json"


def lies():
    try:
        return json.loads(AKTIV.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def schreibe(stand):
    neu = AKTIV.with_suffix(".neu")
    neu.write_text(json.dumps(stand, indent=1), "utf-8")
    os.replace(neu, AKTIV)


def gib_rechte_ab():
    """Docker legt ./data als root an. Als root gestartet, übergibt RUSH den Ordner an PUID:PGID und läuft so weiter."""
    if os.getuid() != 0:
        return
    nutzer, gruppe = int(os.environ.get("PUID", "1000")), int(os.environ.get("PGID", "1000"))
    if DATEN.stat().st_uid != nutzer:
        for wurzel, ordner, dateien in os.walk(DATEN):
            for pfad in (wurzel, *(os.path.join(wurzel, n) for n in ordner + dateien)):
                os.lchown(pfad, nutzer, gruppe)
    os.setgroups([])
    os.setgid(gruppe)
    os.setuid(nutzer)
    os.environ["HOME"] = str(DATEN)


def python_fuer(ordner):
    """Braucht eine Version andere Pakete als das Image, hat sie eine eigene Umgebung unter /data/umgebungen."""
    pakete = (ordner / "requirements.txt").read_bytes()
    if pakete != (IMAGE / "requirements.txt").read_bytes():
        umgebung = DATEN / "umgebungen" / hashlib.sha256(pakete).hexdigest()[:16]
        if (umgebung / ".fertig").exists():
            return str(umgebung / "bin/python")
    return sys.executable


def zurueck(stand, grund):
    print(f"[start] {grund}. Zurück zur vorigen Version.", flush=True)
    stand.setdefault("gesperrt", {})[stand["aktiv"]] = grund
    stand.update(aktiv=stand["vorher"], vorher=None, probe=False)
    schreibe(stand)


def gesund():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/gesund?gruendlich=1", timeout=3) as antwort:
            return antwort.status == 200
    except OSError:
        return False


def main():
    gib_rechte_ab()
    if not os.access(DATEN, os.W_OK):
        sys.exit(f"[start] {DATEN} ist nicht beschreibbar. Auf dem Docker-Host im Stack-Ordner ausführen: "
                 f"sudo chown -R {os.getuid()}:{os.getgid()} data")
    kind, ende = None, False

    def beenden(*_):
        nonlocal ende
        ende = True
        if kind and kind.poll() is None:
            kind.terminate()
    signal.signal(signal.SIGTERM, beenden)
    signal.signal(signal.SIGINT, beenden)

    abstuerze = []
    while not ende:
        stand = lies()
        ordner = DATEN / "versionen" / str(stand.get("aktiv"))
        if not (ordner / "zentrale").is_dir():
            ordner = IMAGE
        kind = subprocess.Popen([python_fuer(ordner), "-m", "zentrale"], cwd=ordner, env={
            **os.environ, "PYTHONPATH": f"{ordner}:{ordner / 'habapp/lib'}",
            "ZENTRALE_IMAGE": str(IMAGE), "ZENTRALE_DATEN": str(DATEN), "ZENTRALE_PYTHON": sys.executable,
            "ZENTRALE_PORT": str(PORT)})
        begonnen = time.monotonic()
        probe = bool(stand.get("probe") and stand.get("vorher"))
        while kind.poll() is None:
            time.sleep(0.3)
            if not probe or ende:
                continue
            if gesund():
                probe = False
                stand = lies()
                stand["probe"] = False
                schreibe(stand)
                print("[start] Neue Version läuft.", flush=True)
            elif time.monotonic() - begonnen > PROBEZEIT:
                kind.kill()
                kind.wait()
        if ende:
            break
        if probe:
            zurueck(lies(), "Die Version wurde nach dem Start nicht gesund")
            abstuerze = []
            continue
        if kind.returncode == NEUSTART:
            continue
        jetzt = time.monotonic()
        abstuerze = [t for t in abstuerze if jetzt - t < 300] + [jetzt]
        print(f"[start] Unerwartet beendet (Code {kind.returncode}), Neustart.", flush=True)
        if len(abstuerze) >= 4 and (stand := lies()).get("vorher"):
            zurueck(stand, "Die Version ist mehrfach abgestürzt")
            abstuerze = []
        time.sleep(min(2 ** len(abstuerze), 30))
    if kind:
        try:
            kind.wait(15)
        except subprocess.TimeoutExpired:
            kind.kill()


if __name__ == "__main__":
    main()
