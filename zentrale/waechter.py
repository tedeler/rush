"""Überwacht Gruppen von Topics und den Broker selbst und lässt ihn bei einer Störung neu starten.

Läuft in der Zentrale statt in HABApp, weil es auch ohne Broker arbeiten muss.
"""
import asyncio
import json
import re
import time

import aiohttp

from zentrale import tabellen
from zentrale.mqtt import BASIS

TAKT = 5
OHNE_BROKER = 60                      # so lange darf die Verbindung fehlen
NACH_NEUSTART = 300                   # so lange dürfen Topics nach einem Neustart des Brokers höchstens fehlen
PAUSE, PAUSE_MAX = 600, 6 * 3600      # Abstand zwischen zwei Neustarts, verdoppelt sich, solange es nicht hilft


async def rufe(n, methode="GET"):
    """Fragt den Helfer (neustart.py). Gibt None zurück, wenn alles gut ging, sonst den Grund."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=75 if methode == "POST" else 8)) as s, \
                s.request(methode, n["url"], headers={"X-Schluessel": n["schluessel"]}) as antwort:
            daten = await antwort.json(content_type=None)
            if antwort.status == 200 and isinstance(daten, dict) and "container" in daten:
                return None
            return (daten.get("fehler") if isinstance(daten, dict) else None) or f"HTTP {antwort.status}"
    except TimeoutError:
        return "Der Helfer antwortet nicht"
    except (aiohttp.ClientError, OSError, ValueError):
        return "Unter dieser Adresse antwortet kein Helfer"


class Waechter:
    def __init__(self, protokoll, einstellungen, beobachter, lies_tabelle, uhr=time.time, alarme=None):
        self.protokoll, self.einstellungen, self.beobachter = protokoll, einstellungen, beobachter
        self.lies_tabelle, self.uhr, self.alarme = lies_tabelle, uhr, alarme
        self.gruppen, self.stand = [], {}
        self.getrennt_seit = None
        self.neustart = {"letzter": None, "naechster": 0, "pause": PAUSE, "fehler": None}
        self._vergeblich = set()              # Neustart hat nicht geholfen, schon gemeldet
        self._gemeldet, self._verbindung, self._aufgabe = {}, None, None

    async def starte(self):
        self._aufgabe = asyncio.create_task(self._laufe())

    async def beende(self):
        if self._aufgabe:
            self._aufgabe.cancel()
            await asyncio.gather(self._aufgabe, return_exceptions=True)

    async def _laufe(self):
        while True:
            try:
                await self.runde()
            except Exception as fehler:      # die Schleife muss weiterlaufen
                self.protokoll.dazu("ERROR", "waechter", f"{type(fehler).__name__}: {fehler}")
            await asyncio.sleep(TAKT)

    async def runde(self):
        self.gruppen = tabellen.lies(await self.lies_tabelle()).get("gruppen") or []
        b, jetzt = self.beobachter, self.uhr()
        b.beobachte({g["topic"] for g in self.gruppen})
        if not self.einstellungen["mqtt"]["host"]:
            self.stand, self.getrennt_seit = {}, None
            return
        if b.verbunden:
            self.getrennt_seit = None
            self._pruefe_gruppen(jetzt)
            await self._veroeffentliche()
        else:
            self.getrennt_seit = self.getrennt_seit or jetzt
        await self._neustart(jetzt)

    def _pruefe_gruppen(self, jetzt):
        neu = {}
        for g in self.gruppen:
            # Nach einem Verbindungsaufbau bekommt jede Gruppe erst wieder ihre volle Zeit
            letzte = self.beobachter.gruppen.get(g["topic"])
            stumm = jetzt - max(letzte or 0, self.beobachter.verbunden_seit) > g["stumm_nach"]
            alt = self.stand.get(g["name"], {"zustand": "unbekannt", "zeit": None})
            seit_verbindung = letzte and letzte >= self.beobachter.verbunden_seit
            zustand = "gestört" if stumm else "ok" if seit_verbindung else alt["zustand"]
            if zustand != alt["zustand"]:
                if zustand == "gestört" or alt["zustand"] == "gestört":
                    self.protokoll.dazu("WARNING" if stumm else "INFO", "waechter", f"{g['name']}: {zustand}" + (
                        f" (seit {g['stumm_nach']} s keine Nachricht unter {g['topic']})" if stumm else ""),
                        problem=None if stumm else f"gruppe/{g['name']}")
                alt = {"zustand": zustand, "zeit": jetzt}
            neu[g["name"]] = alt
            if self.alarme and zustand != "unbekannt":
                self.alarme.setze(f"gruppe/{g['name']}", stumm, f"{g['stumm_nach']} s keine Nachricht")
            if zustand == "ok":
                self._vergeblich.discard(g["name"])
            elif g.get("neustart") and zustand == "gestört" and g["name"] not in self._vergeblich and (
                    self.neustart["letzter"] or jetzt) < self.beobachter.verbunden_seit <= jetzt - min(g["stumm_nach"], NACH_NEUSTART):
                self._vergeblich.add(g["name"])
                self.protokoll.dazu("ERROR", "waechter", f"{g['name']}: auch nach dem Neustart des Brokers kommt nichts unter "
                                    f"{g['topic']}", problem=f"gruppe/{g['name']}")
        self.stand = neu

    async def _veroeffentliche(self):
        """Problem-Sensoren für Home Assistant, wie sie auch haus.ueberwachung anlegt."""
        if self.einstellungen["mqtt"]["nur_lesen"]:
            return
        if self._verbindung != self.beobachter.verbunden_seit:
            self._gemeldet, self._verbindung = {}, self.beobachter.verbunden_seit
        for name, s in self.stand.items():
            if s["zustand"] == "unbekannt" or self._gemeldet.get(name) == s["zustand"]:
                continue
            kennung, topic = "habapp_gruppe_" + re.sub(r"[^a-zA-Z0-9_-]", "_", name), f"{BASIS}gruppe/{name}"
            try:
                if name not in self._gemeldet:
                    await self.beobachter.sende(f"homeassistant/binary_sensor/{kennung}/config", json.dumps({
                        "name": name, "unique_id": kennung, "state_topic": topic,
                        "payload_on": "gestört", "payload_off": "ok", "device_class": "problem",
                        "device": {"identifiers": ["habapp_ueberwachung"], "name": "Überwachung"}},
                        ensure_ascii=False), True)
                await self.beobachter.sende(topic, s["zustand"], True)
            except Exception:       # Verbindung gerade abgerissen, nächste Runde noch einmal
                return
            self._gemeldet[name] = s["zustand"]

    # ---- Broker neu starten ----

    def grund(self, jetzt):
        if self.getrennt_seit is not None:
            return "keine Verbindung zum Broker" if jetzt - self.getrennt_seit >= OHNE_BROKER else None
        stumm = [g["name"] for g in self.gruppen
                 if g.get("neustart") and self.stand.get(g["name"], {}).get("zustand") == "gestört"]
        return f"keine Nachrichten von {', '.join(stumm)}" if stumm else None

    async def _neustart(self, jetzt):
        e, n = self.einstellungen["neustart"], self.neustart
        grund = self.grund(jetzt)
        if grund is None:
            # Erst wenn wirklich alles wieder da ist, gilt die Störung als behoben
            if self.getrennt_seit is None and all(
                    self.stand[g["name"]]["zustand"] == "ok" for g in self.gruppen if g.get("neustart")):
                n["pause"] = PAUSE
            return
        if self.getrennt_seit is None:
            self._vergeblich.discard("")
        elif n["letzter"] and jetzt - max(n["letzter"], self.getrennt_seit) >= 2 * OHNE_BROKER and "" not in self._vergeblich:
            self._vergeblich.add("")
            self.protokoll.dazu("ERROR", "waechter", "Auch nach dem Neustart keine Verbindung zum Broker", problem="broker")
        if not e["an"] or self.einstellungen["mqtt"]["nur_lesen"] or jetzt < n["naechster"]:
            return
        self.protokoll.dazu("WARNING", "waechter", f"Starte den Broker neu: {grund}")
        self.beobachter.neustart_bis = time.time() + 2 * OHNE_BROKER
        n["fehler"] = await rufe(e, "POST")
        if n["fehler"]:
            self.protokoll.dazu("ERROR", "waechter", f"Neustart des Brokers fehlgeschlagen: {n['fehler']}")
            n["naechster"] = jetzt + 60
            return
        n.update(letzter=jetzt, naechster=jetzt + n["pause"], pause=min(n["pause"] * 2, PAUSE_MAX))
