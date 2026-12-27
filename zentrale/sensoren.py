"""Zeigt Störungen in Home Assistant: je Eintrag der Überwachung ein Problem-Sensor per MQTT."""
import json
import re

from zentrale.ablage import Einstellbar
from zentrale.mqtt import BASIS, Beobachter

# Diese kennen neben ok und gestört auch „warnung“. Ein Problem-Sensor kann nur an oder aus sein
MIT_WARNUNG = ("grenzwert/", "zertifikat/", "host/")


class Sensoren:
    def __init__(self, beobachter: Beobachter, einstellungen: Einstellbar) -> None:
        self.beobachter, self.einstellungen = beobachter, einstellungen
        self._gemeldet: dict[str, str | None] = {}
        self._verbindung: float | None = None

    async def zeige(self, staende: dict[str, tuple[str, str]]) -> None:
        """staende: {Pfad: (Name, Zustand)}. Geschickt wird nur, was sich geändert hat, nach einer Trennung alles."""
        b = self.beobachter
        if not b.verbunden or self.einstellungen["mqtt"]["nur_lesen"]:
            return
        if self._verbindung != b.verbunden_seit:
            self._gemeldet, self._verbindung = {}, b.verbunden_seit
        for pfad, (name, zustand) in staende.items():
            if self._gemeldet.get(pfad) == zustand:
                continue
            kennung, topic = "habapp_" + re.sub(r"[^a-zA-Z0-9_-]", "_", pfad), BASIS + pfad
            try:
                if pfad not in self._gemeldet:
                    await b.sende(f"homeassistant/binary_sensor/{kennung}/config", json.dumps({
                        "name": name, "unique_id": kennung, "state_topic": topic,
                        "payload_on": "gestört", "payload_off": "ok", "device_class": "problem",
                        "device": {"identifiers": ["habapp_ueberwachung"], "name": "Überwachung"},
                        **({"value_template": "{{ 'ok' if value == 'ok' else 'gestört' }}"} if pfad.startswith(MIT_WARNUNG) else {})},
                        ensure_ascii=False), True)
                if zustand != "unbekannt":
                    await b.sende(topic, zustand, True)
            except Exception:       # Verbindung gerade abgerissen, nächste Runde noch einmal
                return
            self._gemeldet[pfad] = zustand
