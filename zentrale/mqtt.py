"""Hört am Broker mit, damit die Oberfläche alle Topics mit ihren letzten Werten zeigen kann."""
import asyncio
import ssl
import time

import aiomqtt

from zentrale.ablage import DATEN
from zentrale.statistik import Statistik

MAX_TOPICS, MAX_LAENGE = 10000, 20000
BASIS = "haus/ueberwachung/"


def _tls(m):
    if not m["tls"]:
        return None
    kontext = ssl.create_default_context()
    if m.get("ungeprueft"):
        kontext.check_hostname, kontext.verify_mode = False, ssl.CERT_NONE
    return kontext


def klient(m, **mehr):
    return aiomqtt.Client(m["host"], int(m["port"]), username=m["nutzer"] or None, password=m["passwort"] or None,
                          tls_context=_tls(m), timeout=8, **mehr)


def klartext(fehler):
    text = str(fehler)
    for muster, meldung in (
            ("disconnected", "Die Verbindung zum Broker ist abgerissen"),
            ("not authori", "Benutzer oder Passwort stimmt nicht"),
            ("bad user", "Benutzer oder Passwort stimmt nicht"),
            ("certificate", "Das Zertifikat des Brokers ist nicht vertrauenswürdig. Bei einem selbst erstellten "
                            "„Zertifikat nicht prüfen“ einschalten"),
            ("refused", "Unter dieser Adresse antwortet kein Broker"),
            ("name or service", "Diese Adresse gibt es nicht"), ("name resolution", "Diese Adresse gibt es nicht"),
            ("timed out", "Der Broker antwortet nicht"), ("no route", "Der Broker ist nicht erreichbar"),
            ("unreachable", "Der Broker ist nicht erreichbar")):
        if muster in text.lower():
            return meldung
    return text or type(fehler).__name__


async def teste(m):
    try:
        async with asyncio.timeout(10), klient(m):
            return None
    except (aiomqtt.MqttError, OSError, ValueError) as fehler:
        return klartext(fehler)


class Beobachter:
    def __init__(self, protokoll, einstellungen):
        self.protokoll, self.einstellungen = protokoll, einstellungen
        self.topics, self.verbunden, self.fehler = {}, False, None
        self.gruppen, self.verbunden_seit = {}, 0     # {Topic-Filter: Zeit der letzten Nachricht}
        self.statistik = Statistik(DATEN / "statistik.json")
        self._klient = self._aufgabe = None

    async def starte(self):
        await self.beende()
        self.topics.clear()
        self.gruppen = dict.fromkeys(self.gruppen)
        self.fehler = None
        if self.einstellungen["mqtt"]["host"]:
            self._aufgabe = asyncio.gather(self._laufe(), self._sichere())

    async def beende(self):
        if self._aufgabe:
            self._aufgabe.cancel()
            await asyncio.gather(self._aufgabe, return_exceptions=True)
            self._aufgabe = None
        self.verbunden = False
        self._speichere()

    async def _sichere(self):
        while True:
            await asyncio.sleep(300)
            self._speichere()

    def _speichere(self):
        try:
            self.statistik.sichere()
        except OSError as fehler:
            self.protokoll.dazu("ERROR", "zentrale", f"Statistik lässt sich nicht speichern: {fehler}")

    def beobachte(self, filter_):
        if filter_ != self.gruppen.keys():
            self.gruppen = {f: self.gruppen.get(f) for f in filter_}

    async def _laufe(self):
        pause = 1
        while True:
            try:
                async with klient(self.einstellungen["mqtt"]) as k:
                    await k.subscribe("#")
                    self._klient, self.verbunden, self.fehler, pause = k, True, None, 1
                    self.verbunden_seit = time.time()
                    self.statistik.verbunden(f"{self.einstellungen['mqtt']['host']}:{self.einstellungen['mqtt']['port']}")
                    async for n in k.messages:
                        self._merke(n)
            except (aiomqtt.MqttError, OSError, ValueError) as fehler:
                if self.fehler is None:
                    self.protokoll.dazu("ERROR", "zentrale", f"MQTT: {klartext(fehler)}")
                self.fehler = klartext(fehler)
            finally:
                self._klient, self.verbunden = None, False
            await asyncio.sleep(pause)
            pause = min(pause * 2, 30)

    def _merke(self, n):
        name, roh = n.topic.value, n.payload if isinstance(n.payload, bytes) else b""
        self.statistik.merke(name, roh, bool(n.retain))
        if not n.retain:         # Gespeichertes schickt der Broker auch für ein totes Gerät
            for f in self.gruppen:
                if n.topic.matches(f):
                    self.gruppen[f] = time.time()
        t = self.topics.get(name)
        if t is None:
            if len(self.topics) >= MAX_TOPICS:
                return
            t = self.topics[name] = {"anzahl": 0}
        t.update(roh=roh[:MAX_LAENGE], laenge=len(roh), zeit=time.time(), retained=bool(n.retain),
                 anzahl=t["anzahl"] + 1)

    async def sende(self, topic, text, behalten=False):
        if not self._klient:
            raise ConnectionError("Keine Verbindung zum Broker")
        await self._klient.publish(topic, text, retain=behalten)

    def liste(self, suche="", grenze=400):
        worte = suche.lower().split()
        treffer = sorted(n for n in self.topics if all(w in n.lower() for w in worte))
        return {"gesamt": len(self.topics), "treffer": len(treffer),
                "topics": [self.eintrag(n, kurz=True) for n in treffer[:grenze]]}

    def eintrag(self, name, kurz=False):
        t = self.topics.get(name)
        if not t:
            return None
        try:
            wert = t["roh"].decode("utf-8", "strict" if t["laenge"] <= MAX_LAENGE else "ignore")
            binaer = "\x00" in wert
        except UnicodeDecodeError:
            binaer = True
        if binaer:
            wert = f"Binärdaten, {t['laenge']} Bytes"
        return {"topic": name, "wert": wert[:160] if kurz else wert, "binaer": binaer, "zeit": t["zeit"],
                "retained": t["retained"], "anzahl": t["anzahl"]}

    def ueberwachung(self):
        """{'geraet/bad/temperatur': 'ok', ...} aus den Meldungen von HABApp."""
        return {n.removeprefix(BASIS): {"zustand": t["roh"].decode("utf-8", "replace"), "zeit": t["zeit"]}
                for n, t in self.topics.items() if n.startswith(BASIS)}
