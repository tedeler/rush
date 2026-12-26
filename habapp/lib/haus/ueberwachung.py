import asyncio
import logging
import re
import time

import aiohttp
import HABApp
from HABApp.mqtt.events import MqttValueUpdateEventFilter

from haus import laufzeit
from haus.laeufe import melde
from haus.tabellen import PREFIX, wandle

log = logging.getLogger("haus.ueberwachung")
BASIS = PREFIX + "ueberwachung/"


class Melder:
    """Meldet einen Zustand per MQTT und legt dafür in Home Assistant einen Problem-Sensor an."""

    def __init__(self, regel, pfad, name):
        self.mqtt, self.topic, self.name, self.gestoert = regel.mqtt, BASIS + pfad, name, None
        self.pfad = pfad
        kennung = "habapp_" + re.sub(r"[^a-zA-Z0-9_-]", "_", pfad)
        self.mqtt.publish(f"homeassistant/binary_sensor/{kennung}/config", {
            "name": name, "unique_id": kennung, "state_topic": self.topic,
            "payload_on": "gestört", "payload_off": "ok", "device_class": "problem",
            "device": {"identifiers": ["habapp_ueberwachung"], "name": "Überwachung"}}, retain=True)

    def melde(self, gestoert, grund=""):
        if gestoert == self.gestoert:
            return
        self.gestoert = gestoert
        melde("alarm", {"pfad": self.pfad, "gestoert": gestoert, "grund": grund.removeprefix("(").removesuffix(")")})
        log.log(logging.WARNING if gestoert else logging.INFO,
                "%s: %s %s", self.name, "gestört" if gestoert else "ok", grund)
        self.mqtt.publish(self.topic, "gestört" if gestoert else "ok", retain=True)


class GeraeteWaechter(HABApp.Rule):
    """Schlägt Alarm, wenn ein Wert länger als stumm_nach Sekunden nicht mehr brauchbar ankommt."""

    def __init__(self, werte):
        super().__init__()
        for e in werte:
            if "stumm_nach" in e:
                self._ueberwache(e)

    def _ueberwache(self, e):
        pfad = e["nach"].removeprefix(PREFIX)
        melder = Melder(self, "geraet/" + pfad, pfad.replace("/", " "))
        uhr = self.run.countdown(
            e["stumm_nach"], lambda: melder.melde(True, f"(seit {e['stumm_nach']} s kein Wert)"))
        uhr.reset()
        gemeldet = 0

        def frist_neu():
            """Sagt der Oberfläche, ab wann die Frist läuft, bei schnellen Geräten höchstens alle 2 s."""
            nonlocal gemeldet
            if time.time() - gemeldet >= 2:
                gemeldet = time.time()
                melde("geraet", {"name": pfad, "zeit": gemeldet})
        frist_neu()

        def nachricht(ereignis):
            try:
                wandle(e, ereignis.value)
            except (LookupError, ValueError):
                return
            uhr.reset()
            frist_neu()
            melder.melde(False)

        self.listen_event(e["von"], nachricht, MqttValueUpdateEventFilter())


async def pruefe(dienst, zeitlimit=10):
    """Gibt None zurück, wenn der Dienst antwortet, sonst den Grund."""
    try:
        async with asyncio.timeout(zeitlimit):
            if "tcp" in dienst:
                host, _, port = dienst["tcp"].rpartition(":")
                _, schreiber = await asyncio.open_connection(host, int(port))
                schreiber.close()
                return None
            # Erreichbarkeit zählt, nicht das Zertifikat: Proxmox und Co. sind selbstsigniert
            async with aiohttp.ClientSession() as sitzung, sitzung.get(dienst["http"], ssl=False) as antwort:
                # 401/403 heißt: läuft, verlangt nur eine Anmeldung. Traefik meldet fehlende Router mit 404.
                if antwort.status < 400 or antwort.status in (401, 403):
                    return None
                return f"HTTP {antwort.status}"
    except TimeoutError:
        return f"keine Antwort in {zeitlimit} s"
    except (OSError, aiohttp.ClientError) as fehler:
        return f"{type(fehler).__name__}: {fehler}"


class DienstWaechter(HABApp.Rule):
    def __init__(self, dienste, pruefer=pruefe):
        super().__init__()
        self._pruefer = pruefer
        for d in dienste:
            stand = {"melder": Melder(self, "dienst/" + d["name"], d["name"]), "fehler": 0}
            self.run.at(self.run.trigger.interval(5, d.get("alle", 60)), self._runde, d, stand)

    async def _runde(self, d, stand):
        grund = await self._pruefer(d)
        stand["fehler"] = 0 if grund is None else stand["fehler"] + 1
        melde("dienst", {"name": d["name"], "zeit": time.time(), "fehler": stand["fehler"], "grund": grund})
        if grund is None:
            stand["melder"].melde(False)
            return
        if stand["fehler"] >= d.get("fehlversuche", 3):
            stand["melder"].melde(True, f"({grund})")


class Lebenszeichen(HABApp.Rule):
    """Fällt HABApp selbst aus, wird dieser Sensor in Home Assistant nach drei Minuten 'nicht verfügbar'."""

    def __init__(self):
        super().__init__()
        self.mqtt.publish("homeassistant/binary_sensor/habapp_lebenszeichen/config", {
            "name": "HABApp läuft", "unique_id": "habapp_lebenszeichen", "state_topic": BASIS + "lebenszeichen",
            "device_class": "running", "expire_after": 180,
            "device": {"identifiers": ["habapp_ueberwachung"], "name": "Überwachung"}}, retain=True)
        self.run.at(self.run.trigger.interval(5, 60),
                    lambda: self.mqtt.publish(BASIS + "lebenszeichen", "ON", retain=False))


class Laufzeitmelder(HABApp.Rule):
    """Meldet RUSH alle fünf Sekunden, was die Skripte getan haben und wie lange HABApp selbst zuletzt aufgehalten war."""

    def __init__(self, abstand=0.2):
        super().__init__()
        self._abstand = abstand
        self.run.at(self.run.trigger.interval(5, 5), self._runde)

    async def _runde(self):
        verzug, uhr = 0.0, asyncio.get_running_loop().time
        for _ in range(20):       # vier Sekunden lang nachsehen, ob HABApp pünktlich weitermacht
            beginn = uhr()
            await asyncio.sleep(self._abstand)
            verzug = max(verzug, uhr() - beginn - self._abstand)
        melde("laufzeit", {"verzug": round(verzug * 1000, 1)})
        for daten in laufzeit.aenderungen():
            melde("laufzeit", daten)
