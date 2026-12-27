"""Orte auf der Platte und die Einstellungen."""
import json
import os
import secrets
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

Melder = Callable[..., None]        # melde(text) oder melde(text, stufe)
Uhr = Callable[[], float]

WURZEL = Path(__file__).resolve().parents[1]          # die laufende Version
IMAGE = Path(os.environ.get("ZENTRALE_IMAGE", WURZEL))
DATEN = Path(os.environ.get("ZENTRALE_DATEN", WURZEL / "data"))
VERSIONEN = DATEN / "versionen"
REPO = DATEN / "repo"
LAUF = DATEN / "lauf"
PORT = int(os.environ.get("ZENTRALE_PORT", "8080"))
QUELLE = os.environ.get("RUSH_QUELLE", "https://github.com/tedeler/rush.git")   # neue Versionen von RUSH, nur lesend
SERVER = {"github": "GitHub", "gitea": "Gitea"}


def schreibe_json(datei: Path, daten: Any) -> None:
    neu = datei.with_suffix(".neu")
    with open(os.open(neu, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(daten, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(neu, datei)


def lies_json(datei: Path) -> Any:
    try:
        return json.loads(datei.read_text("utf-8"))
    except FileNotFoundError:
        return {}


def aktiv() -> dict[str, Any]:
    stand: dict[str, Any] = lies_json(DATEN / "aktiv.json")
    return stand


def setze_aktiv(**werte: Any) -> None:
    schreibe_json(DATEN / "aktiv.json", {**aktiv(), **werte})


class Einstellbar(Protocol):
    """Die Einstellungen oder, wo nur daraus gelesen wird, ein einfaches dict."""

    def __getitem__(self, name: str, /) -> Any: ...


class Einstellungen:
    DATEI = DATEN / "einstellungen.json"

    def __init__(self) -> None:
        umgebung = os.environ
        self.daten: dict[str, Any] = {
            "passwort": None,
            "geheim": secrets.token_hex(32),
            "mqtt": {"host": umgebung.get("MQTT_HOST", ""), "port": int(umgebung.get("MQTT_PORT") or 1883),
                     "nutzer": umgebung.get("MQTT_USER", ""), "passwort": umgebung.get("MQTT_PASS", ""),
                     "tls": umgebung.get("MQTT_TLS") == "true", "ungeprueft": False, "nur_lesen": False},
            "git": {"github": {"url": "", "token": ""}, "gitea": {"url": "", "token": ""}},
            "neustart": {"an": False, "url": "", "container": "mosquitto", "schluessel": secrets.token_hex(16)},
            "influx": {"url": "", "org": "", "bucket": "", "token": ""},
            "influx_weitere": {},        # {Name: wie influx}
            "feiertage": {"land": ""},   # Schlüssel aus haus.kalender.LAENDER, leer sind es nur die bundesweiten
            "benachrichtigung": {"behoben": True, "praefix": "RUSH:", "bericht": True, "bericht_um": "08:00",
                                 "adresse": ""},             # der Oberfläche, für Links
            "email": {"an": False, "host": "", "port": 587, "sicherheit": "starttls", "nutzer": "", "passwort": "",
                      "absender": "", "empfaenger": []},
            "signal": {"an": False, "url": "", "absender": "", "empfaenger": []},
            "ki": {"token": "", "modell": "claude-opus-5-6"},
            "update": {"an": True, "minuten": 5},
        }
        for name, wert in lies_json(self.DATEI).items():
            if isinstance(wert, dict) and isinstance(self.daten.get(name), dict):
                self.daten[name].update(wert)
            else:
                self.daten[name] = wert
        self.sichern()

    def __getitem__(self, name: str) -> Any:
        return self.daten[name]

    def sichern(self) -> None:
        schreibe_json(self.DATEI, self.daten)
