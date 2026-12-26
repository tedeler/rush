"""Hört am Broker mit, damit die Oberfläche alle Topics mit ihren letzten Werten zeigen kann."""
import asyncio
import ssl
import time
from collections import deque
from collections.abc import Callable, Iterable
from typing import Any

import aiomqtt

from zentrale.ablage import DATEN, Einstellbar
from zentrale.motor import Protokoll
from zentrale.statistik import Statistik
from zentrale.tabellen import Punktwerte
from zentrale.verbindung import Schritt, loese_auf

MAX_TOPICS, MAX_LAENGE = 10000, 20000
VERLAUF = 5000       # so viele Nachrichten hält die Live-Ansicht vor
BASIS = "haus/ueberwachung/"


def _tls(m: dict[str, Any]) -> ssl.SSLContext | None:
    if not m["tls"]:
        return None
    kontext = ssl.create_default_context()
    if m.get("ungeprueft"):
        kontext.check_hostname, kontext.verify_mode = False, ssl.CERT_NONE
    return kontext


def klient(m: dict[str, Any], **mehr: Any) -> aiomqtt.Client:
    return aiomqtt.Client(m["host"], int(m["port"]), username=m["nutzer"] or None, password=m["passwort"] or None,
                          tls_context=_tls(m), timeout=8, **mehr)


def klartext(fehler: Exception) -> str:
    text = str(fehler) or type(fehler).__name__
    for muster, meldung in (
            ("disconnected", "Die Verbindung zum Broker ist abgerissen"),
            ("not authori", "Benutzer oder Passwort stimmt nicht"),
            ("bad user", "Benutzer oder Passwort stimmt nicht"),
            ("certificate", "Das Zertifikat des Brokers ist nicht vertrauenswürdig. Bei einem selbst erstellten "
                            "„Zertifikat nicht prüfen“ einschalten"),
            ("refused", "Unter dieser Adresse antwortet kein Broker"),
            ("[errno 111]", "Unter dieser Adresse antwortet kein Broker"), ("[errno 113]", "Der Broker ist nicht erreichbar"),
            ("name or service", "Diese Adresse gibt es nicht"), ("name resolution", "Diese Adresse gibt es nicht"),
            ("timed out", "Der Broker antwortet nicht"), ("timeout", "Der Broker antwortet nicht"),
            ("no route", "Der Broker ist nicht erreichbar"),
            ("unreachable", "Der Broker ist nicht erreichbar")):
        if muster in text.lower():
            return meldung
    return text


def _beide(fehler: Exception) -> str:
    """Verständlich und dazu, was wirklich gemeldet wurde"""
    roh = str(fehler) or type(fehler).__name__
    return klartext(fehler) if klartext(fehler) == roh else f"{klartext(fehler)} ({roh})"


async def teste(m: dict[str, Any], schritt: Schritt = lambda *_: None) -> str | None:
    """None, wenn die Verbindung steht, sonst der Grund."""
    host, port = m["host"], int(m["port"])
    await loese_auf(host, port, schritt)
    try:
        # Erst nur die Leitung, damit klar ist, woran es liegt
        async with asyncio.timeout(8):
            _, leitung = await asyncio.open_connection(host, port, ssl=_tls(m), server_hostname=host if m["tls"] else None)
        tls = leitung.get_extra_info("ssl_object")
        schritt(f"Verbunden, verschlüsselt mit {tls.version()}, Zertifikat {'nicht ' if m.get('ungeprueft') else ''}geprüft"
                if tls else "Verbunden, unverschlüsselt")
        leitung.close()
        async with asyncio.timeout(10), klient(m) as k:
            schritt(f"Angemeldet als {m['nutzer']}" if m["nutzer"] else "Angemeldet ohne Benutzer")
            codes = await k.subscribe("#")
            if any(getattr(c, "value", c) >= 128 for c in codes or ()):
                schritt("Der Broker lässt diesen Benutzer nicht alle Topics lesen", False)
                return None
            schritt("Alle Topics abonniert")
            try:
                async with asyncio.timeout(3):
                    schritt(f"Erste Nachricht empfangen: {(await anext(aiter(k.messages))).topic.value}")
            except TimeoutError:
                schritt("In 3 s kam keine Nachricht. Das kann stimmen, wenn gerade nichts sendet")
        return None
    except (aiomqtt.MqttError, OSError, ValueError) as fehler:
        return _beide(fehler)


def lesbar(roh: bytes, laenge: int) -> tuple[str, bool]:
    """(Text, ob es Binärdaten sind)"""
    try:
        wert = roh.decode("utf-8", "strict" if laenge <= MAX_LAENGE else "ignore")
    except UnicodeDecodeError:
        wert = "\x00"
    return (f"Binärdaten, {laenge} Bytes", True) if "\x00" in wert else (wert, False)


class Beobachter:
    def __init__(self, protokoll: Protokoll, einstellungen: Einstellbar) -> None:
        self.protokoll, self.einstellungen = protokoll, einstellungen
        self.topics: dict[str, dict[str, Any]] = {}
        self.verbunden = False
        self.fehler: str | None = None
        self.verlauf: deque[tuple[int, float, str, bytes, int, bool]] = deque(maxlen=VERLAUF)
        self.nummer = 0
        self.hoerer: Callable[[aiomqtt.Message], None] | None = None       # bekommt jede Nachricht
        self.neustart_bis = 0.0      # solange gehört eine Trennung zum Neustart, den RUSH selbst ausgelöst hat
        self.gruppen: dict[str, float | None] = {}    # {Topic-Filter: Zeit der letzten Nachricht}
        self.verbunden_seit = 0.0
        self.statistik = Statistik(DATEN / "statistik.json")
        self.punktwerte = Punktwerte()
        self._klient: aiomqtt.Client | None = None
        self._aufgabe: asyncio.Future[Any] | None = None

    async def starte(self) -> None:
        await self.beende()
        self.topics.clear()
        self.punktwerte.werte.clear()
        self.gruppen = dict.fromkeys(self.gruppen)
        self.fehler = None
        if self.einstellungen["mqtt"]["host"]:
            self._aufgabe = asyncio.gather(self._laufe(), self._sichere())

    async def beende(self) -> None:
        if self._aufgabe:
            self._aufgabe.cancel()
            await asyncio.gather(self._aufgabe, return_exceptions=True)
            self._aufgabe = None
        self.verbunden = False
        self._speichere()

    async def _sichere(self) -> None:
        while True:
            await asyncio.sleep(300)
            self._speichere()

    def _speichere(self) -> None:
        try:
            self.statistik.sichere()
        except OSError as fehler:
            self.protokoll.dazu("ERROR", "zentrale", f"Statistik lässt sich nicht speichern: {fehler}")

    def beobachte(self, filter_: Iterable[str]) -> None:
        if filter_ != self.gruppen.keys():
            self.gruppen = {f: self.gruppen.get(f) for f in filter_}

    def setze_punkte(self, punkte: dict[str, dict[str, Any]]) -> None:
        self.punktwerte.setze(punkte, [(t["zeit"], n, t["roh"]) for n, t in self.topics.items()])

    async def _laufe(self) -> None:
        pause, getrennt, m = 1, None, self.einstellungen["mqtt"]
        ziel = f"{m['host']}:{m['port']}"
        while True:
            try:
                async with klient(self.einstellungen["mqtt"]) as k:
                    await k.subscribe("#")
                    self._klient, self.verbunden, self.fehler, pause = k, True, None, 1
                    self.verbunden_seit = time.time()
                    self.protokoll.dazu("INFO", "mqtt", f"Verbunden mit {ziel}" + (
                        f" nach {time.time() - getrennt:.0f} s Unterbrechung" if getrennt else ""), problem="broker")
                    getrennt = None
                    self.statistik.verbunden(f"{self.einstellungen['mqtt']['host']}:{self.einstellungen['mqtt']['port']}")
                    async for n in k.messages:
                        self._merke(n)
            except (aiomqtt.MqttError, OSError, ValueError) as fehler:
                if self.fehler is None:
                    geplant = time.time() < self.neustart_bis
                    self.protokoll.dazu("WARNING" if geplant else "ERROR", "mqtt", f"{ziel}: {_beide(fehler)}. " + (
                        "Das gehört zum Neustart des Brokers" if geplant else "RUSH versucht es weiter, höchstens alle 30 s"),
                        problem=None if geplant else "broker")
                getrennt = getrennt or time.time()
                self.fehler = klartext(fehler)
            finally:
                self._klient, self.verbunden = None, False
            await asyncio.sleep(pause)
            pause = min(pause * 2, 30)

    def _merke(self, n: aiomqtt.Message) -> None:
        name, roh = n.topic.value, n.payload if isinstance(n.payload, bytes) else b""
        self.nummer += 1
        self.verlauf.append((self.nummer, time.time(), name, roh[:MAX_LAENGE], len(roh), bool(n.retain)))
        self.statistik.merke(name, roh, bool(n.retain))
        self.punktwerte.nimm(name, roh, time.time())
        if not n.retain:         # Gespeichertes schickt der Broker auch für ein totes Gerät
            for f in self.gruppen:
                if n.topic.matches(f):
                    self.gruppen[f] = time.time()
        if self.hoerer:
            self.hoerer(n)
        t = self.topics.get(name)
        if t is None:
            if len(self.topics) >= MAX_TOPICS:
                return
            t = self.topics[name] = {"anzahl": 0}
        t.update(roh=roh[:MAX_LAENGE], laenge=len(roh), zeit=time.time(), retained=bool(n.retain),
                 anzahl=t["anzahl"] + 1)

    async def sende(self, topic: str, text: str, behalten: bool = False) -> None:
        if not self._klient:
            raise ConnectionError("Keine Verbindung zum Broker")
        await self._klient.publish(topic, text, retain=behalten)

    def liste(self, suche: str = "", grenze: int = 400) -> dict[str, Any]:
        worte = suche.lower().split()
        treffer = sorted(n for n in self.topics if all(w in n.lower() for w in worte))
        return {"gesamt": len(self.topics), "treffer": len(treffer),
                "topics": [self.eintrag(n, kurz=True) for n in treffer[:grenze]]}

    def eintrag(self, name: str, kurz: bool = False) -> dict[str, Any] | None:
        t = self.topics.get(name)
        if not t:
            return None
        wert, binaer = lesbar(t["roh"], t["laenge"])
        return {"topic": name, "wert": wert[:160] if kurz else wert, "binaer": binaer, "zeit": t["zeit"],
                "retained": t["retained"], "anzahl": t["anzahl"]}

    def nachrichten(self, ab: int, suche: str = "", grenze: int = 300) -> dict[str, Any]:
        """Die neuesten Nachrichten nach der Nummer ab, älteste zuerst.

        suche: Wörter aus Topic oder Inhalt, oder ein Topic-Filter wie shelly/# oder tele/+/SENSOR"""
        suche = suche.strip()
        filter_ = suche if {"+", "#"} & set(suche.split("/")) and "#" not in suche[:-1] else None
        worte = [] if filter_ else suche.lower().split()
        gefunden: list[dict[str, Any]] = []
        for nr, zeit, topic, roh, laenge, gespeichert in reversed(self.verlauf):
            if nr <= ab or len(gefunden) >= grenze:
                break
            if filter_ and not aiomqtt.Topic(topic).matches(filter_):
                continue
            wert, binaer = lesbar(roh, laenge)
            text = f"{topic} {wert}".lower() if worte else ""
            if all(w in text for w in worte):
                gefunden.append({"nr": nr, "zeit": zeit, "topic": topic, "wert": wert, "binaer": binaer,
                                 "retained": gespeichert})
        return {"nummer": self.nummer, "nachrichten": gefunden[::-1]}

    def ueberwachung(self) -> dict[str, Any]:
        """{'geraet/bad/temperatur': 'ok', ...} aus den Meldungen am Broker, auch von vor einem Neustart."""
        return {n.removeprefix(BASIS): {"zustand": t["roh"].decode("utf-8", "replace"), "zeit": t["zeit"]}
                for n, t in self.topics.items() if n.startswith(BASIS)}
