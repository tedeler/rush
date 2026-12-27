"""Grundlage für eigene Skripte: kurze deutsche Befehle statt HABApp-Details."""
import datetime
import logging
import os
import re
import threading
import weakref
from collections.abc import Callable, Mapping
from typing import Any, TypedDict, Unpack

import HABApp
from astral import sun
from eascheduler.producers import prod_sun
from HABApp.core.errors import ItemNotFoundException
from HABApp.core.events import EventFilter
from HABApp.core.internals import EventBusListener
from HABApp.mqtt.connection.messages import MessagesHandler
from HABApp.mqtt.events import MqttValueUpdateEventFilter
from HABApp.mqtt.items import MqttItem
from HABApp.rule.scheduler.job_ctrl import OneTimeJobControl

from haus import datenpunkte, influx, kalender, laeufe, laufzeit, tabellen
from haus.datenpunkte import Eintrag
from haus.kalender import Tag
from haus.laeufe import als_text
from haus.tabellen import Geraet
from haus.wandeln import FeldFehlt, Wert, Zahl, feld_lesen, schalter, zahl

# Was Skripte von hier importieren
__all__ = ["Aktion", "Geraet", "Reaktion", "Regel", "Tag", "TopicReaktion", "Wert", "Zahl", "als_text", "einsetzen"]

# Funktionen eines Skripts, die RUSH später aufruft
Aktion = Callable[[], object]                    # ohne Werte
Reaktion = Callable[[Any], object]               # bekommt den Wert
TopicReaktion = Callable[[str, Any], object]     # bekommt Topic und Wert

_original = MessagesHandler.msg_to_event
_empfang = {"gespeichert": False}
_muster: dict[str, re.Pattern[str]] = {}      # {Topic-Filter: passender regulärer Ausdruck}
_punkte: dict[str, "weakref.WeakSet[Punkt]"] = {}      # {Topic: Datenpunkte, die dort ihren Wert lesen}
# {Topic: letzte Nachricht}, die neueste hinten. Der Broker wiederholt sie einem neuen Skript nicht.
_letzte: dict[str, Any] = {}
# {Skript: {(Regel, Funktion): {Topic: Geräte}}}
_erkannt: dict[str, dict[tuple["Regel", Any], dict[str, list[Eintrag]]]] = {}
VERSUCHE = 3      # so viele Nachrichten je Topic sieht erkenne(), falls in der ersten noch etwas fehlt
_schloss = threading.Lock()


class MusterEvent:
    """Eine Nachricht, deren Topic zu einem Filter mit + oder # passt."""

    def __init__(self, topic: str, value: Wert, gespeichert: bool) -> None:
        self.topic, self.value, self.gespeichert = topic, value, gespeichert


def _als_ausdruck(filter_: str) -> re.Pattern[str]:
    teile = ["[^/]*" if t == "+" else re.escape(t) for t in filter_.removesuffix("/#").split("/")]
    if filter_ == "#":
        return re.compile(r"[^$].*", re.S)
    return re.compile("/".join(teile) + ("(/.*)?" if filter_.endswith("/#") else ""), re.S)


def _msg_to_event(self: MessagesHandler, topic: str, payload: Any, retain: bool) -> None:
    """HABApp sagt Regeln nicht, ob der Broker nur einen gespeicherten Wert wiederholt. Das merken wir uns hier."""
    _empfang["gespeichert"] = retain
    # Hier kommen die Nachrichten der Reihe nach an. Die Skripte ruft HABApp danach in mehreren Threads zugleich auf.
    with _schloss:
        _letzte.pop(topic, None)
        if payload not in (None, "") and not isinstance(payload, bytes):
            _letzte[topic] = payload
        punkte = list(_punkte.get(topic, ()))
    for punkt in punkte:
        punkt.nimm(topic, payload)
    try:
        _original(self, topic, payload, retain)
    finally:
        _empfang["gespeichert"] = False
    for filter_, ausdruck in list(_muster.items()):
        if ausdruck.fullmatch(topic):
            self._event_bus.post_event(filter_, MusterEvent(topic, payload, retain))


MessagesHandler.msg_to_event = _msg_to_event      # type: ignore[method-assign]


class _NurNeue(MqttValueUpdateEventFilter):
    """Lässt gespeicherte Nachrichten nicht durch, meldet ihren Wert aber an merke."""

    def __init__(self, merke: Callable[[Any], object]) -> None:
        super().__init__()
        self._merke = merke

    def trigger(self, event: Any) -> bool:
        if not super().trigger(event):
            return False
        if _empfang["gespeichert"]:
            self._merke(event.value)
            return False
        return True


class _NeueTopics(EventFilter):
    """Lässt jedes Topic nur mit seinen ersten Nachrichten durch, denn danach ändert sich nicht mehr, was es für ein Gerät ist."""

    def __init__(self) -> None:
        super().__init__(MusterEvent)
        self.gesehen: dict[str, int] = {}

    def neu(self, topic: str) -> bool:
        self.gesehen[topic] = n = self.gesehen.get(topic, 0) + 1
        return n <= VERSUCHE

    def trigger(self, event: Any) -> bool:
        return super().trigger(event) and self.neu(event.topic)


def einsetzen(vorlage: str, wert: Wert) -> str:
    """Setzt den Wert des Auslösers an die Stelle von {wert}."""
    return vorlage.replace("{wert}", als_text(wert))


VERGLEICHE = {"gleich": "gleich", "ungleich": "nicht", "groesser": "größer als", "kleiner": "kleiner als"}


def _gleich(a: Wert, b: Wert) -> bool:
    try:
        return zahl(a, stellen=6) == zahl(b, stellen=6)
    except ValueError:
        return als_text(a).strip().casefold() == als_text(b).strip().casefold()


class Vergleich(TypedDict, total=False):
    """Was wenn() und gilt() vergleichen können, dieselben Namen wie in VERGLEICHE"""
    gleich: Wert
    ungleich: Wert
    groesser: float
    kleiner: float


def passt(wert: Wert, gleich: Wert = None, ungleich: Wert = None, groesser: float | None = None,
          kleiner: float | None = None) -> bool:
    """Prüft einen Wert. Groß- und Kleinschreibung sind egal, '21,5 °C' zählt als Zahl."""
    if gleich is not None and not _gleich(wert, gleich) or ungleich is not None and _gleich(wert, ungleich):
        return False
    if groesser is None and kleiner is None:
        return True
    try:
        z = zahl(wert, stellen=6)
    except ValueError:
        return False
    return (groesser is None or z > groesser) and (kleiner is None or z < kleiner)


def _verlangt(vergleich: Vergleich) -> str:
    return " und ".join(f"{VERGLEICHE[k]} {als_text(v)}" for k, v in vergleich.items() if v is not None)


def _bestaetigt(wert: Wert, erwartet: Wert, toleranz: float) -> bool:
    """Wie _gleich, aber ON, true und 1 bedeuten dasselbe, und Zahlen dürfen um toleranz abweichen."""
    try:
        return schalter(wert) == schalter(erwartet)
    except ValueError:
        pass
    try:
        return abs(zahl(wert, stellen=6) - zahl(erwartet, stellen=6)) <= toleranz + 1e-9
    except ValueError:
        return _gleich(wert, erwartet)


SONNE = re.compile(r"(sonnenaufgang|sonnenuntergang)\s*([+-]\s*\d+)?")


def _uhrzeit(angabe: str) -> str:
    """'22:00' bleibt, 'sonnenuntergang-30' wird zur heutigen Uhrzeit 30 Minuten vor Sonnenuntergang."""
    if not (fund := SONNE.fullmatch(angabe.strip().lower())):
        if not re.fullmatch(r"\d{1,2}:\d\d(:\d\d)?", angabe):
            raise ValueError(f"Keine Uhrzeit: {angabe!r}. Möglich sind '07:30', 'sonnenaufgang' und 'sonnenuntergang-30'")
        return angabe if angabe[2] == ":" else "0" + angabe
    rechne = sun.sunrise if fund[1] == "sonnenaufgang" else sun.sunset
    if not (ort := prod_sun.OBSERVER):
        raise ValueError("Für den Sonnenstand fehlt der Ort in habapp/config.yml")
    zeit = rechne(ort, datetime.date.today()).astimezone()
    return (zeit + datetime.timedelta(minutes=int((fund[2] or "0").replace(" ", "")))).strftime("%H:%M")


class Befehl:
    """Ein gesendeter Befehl, der auf seine Bestätigung wartet. Angelegt wird er mit Regel.befehl() oder Regel.setze().

    quellen: {Topic: Funktion, die sagt, ob eine Nachricht von dort den Befehl bestätigt}"""

    def __init__(self, regel: "Regel", topic: str, wert: Wert, quellen: dict[str, Callable[[Wert], bool]], erwartet: Wert,
                 zeit: float, versuche: int, bei_erfolg: Aktion | None, bei_fehler: Aktion | None, steht_schon: bool | None = None) -> None:
        self._regel, self._topic, self._wert, self._status = regel, topic, wert, " oder ".join(quellen)
        self.erwartet, self._zeit, self._versuche, self._versuch = erwartet, zeit, versuche, 0
        self._bei_erfolg, self._bei_fehler = bei_erfolg, bei_fehler
        self._uhr: OneTimeJobControl | None = None
        self._erfolg = laeufe.fortsetzung(regel, self._bestaetigt)      # gehört zum selben Aufruf wie der Befehl
        if steht_schon is None:
            steht_schon = any(passt(regel.merke(t).value) for t, passt in quellen.items())
        self._hoerer = [self._hoere(t, passt) for t, passt in quellen.items()]
        self._sende()
        if steht_schon and self._hoerer:       # viele Geräte melden sich nur, wenn sich etwas ändert
            self._erfolg()

    @property
    def wartet(self) -> bool:
        return bool(self._hoerer)

    def _hoere(self, topic: str, passt: Callable[[Wert], bool]) -> EventBusListener:
        return self._regel.listen_event(topic, lambda e: self._nachricht(passt, e.value), MqttValueUpdateEventFilter())

    def _nachricht(self, passt: Callable[[Wert], bool], roh: Wert) -> None:
        if self._hoerer and passt(roh):
            self._erfolg()

    def _beende(self) -> bool:
        """True nur beim ersten Mal, auch wenn zwei Nachrichten zugleich bestätigen."""
        with self._regel._schloss:
            hoerer, self._hoerer = self._hoerer, []
            uhr, self._uhr = self._uhr, None
        if uhr:
            uhr.cancel()
        for h in hoerer:
            h.cancel()
        return bool(hoerer)

    def _sende(self) -> None:
        self._versuch += 1
        self._uhr = self._regel.run.once(self._zeit, laeufe.fortsetzung(self._regel, self._abgelaufen))
        laufzeit.wartet(self._regel, ("befehl", self._topic), f"Bestätigung für {self._topic}", self._uhr)
        self._regel.sende(self._topic, self._wert)

    def _bestaetigt(self) -> None:
        if not self._beende():
            return
        laeufe.schritt(self._regel, "bestaetigt", text=f"Bestätigt von {self._status}" + (
            f" nach {self._versuch} Versuchen" if self._versuch > 1 else ""))
        if self._bei_erfolg:
            self._bei_erfolg()

    def _abgelaufen(self) -> None:
        self._uhr = None
        if not self._hoerer:
            return
        if self._versuch < self._versuche:
            self._sende()
            return
        if not self._beende():
            return
        text = (f"{self._topic} = {als_text(self._wert)} wurde nicht bestätigt: {self._status} meldet nach "
                f"{self._versuche} {'Versuch' if self._versuche == 1 else 'Versuchen'} nicht {als_text(self.erwartet)}")
        laeufe.schritt(self._regel, "fehler", text=text)
        self._regel.log.warning("%s", text)
        if self._bei_fehler:
            self._bei_fehler()

    def stoppe(self) -> None:
        """Wartet nicht weiter und sendet nicht noch einmal."""
        self._beende()


def _melde_erkannt(datei: str) -> None:
    with _schloss:
        liste = [g for geraete in list(_erkannt.get(datei, {}).values()) for g in list(geraete.values())]
    laeufe.melde("erkannt", {"skript": datei, "geraete": [e for g in liste for e in g]})


class Punkt:
    """Behält den letzten guten Wert eines Datenpunkts, auch wenn eine Nachricht nur andere Felder enthält."""

    def __init__(self, eintrag: Eintrag) -> None:
        self.eintrag = eintrag
        self.wert: Zahl | str | None = None
        topics = {t for t, _ in datenpunkte.quellen(eintrag)}
        with _schloss:
            for t, roh in _letzte.items() if len(topics) > 1 else [(t, _letzte.get(t)) for t in topics]:
                if t in topics:
                    self.nimm(t, roh)
            for t in topics:
                _punkte.setdefault(t, weakref.WeakSet()).add(self)      # verschwindet mit dem Skript

    def nimm(self, topic: str, roh: Wert) -> None:
        if roh is not None and (wert := datenpunkte.lies(self.eintrag, topic, roh)) is not None:
            self.wert = wert


class Timer:
    """Läuft nach einer Zeit ab. starte() beginnt immer wieder von vorn."""

    def __init__(self, regel: "Regel", sekunden: float, funktion: Aktion) -> None:
        ausloeser = laufzeit.ausloeser(regel, "Timer", f"Nach {sekunden} Sekunden", funktion)
        self._uhr = regel.run.countdown(sekunden, laeufe.als_aufruf(regel, "Timer abgelaufen", funktion, ausloeser))
        ausloeser.uhren.append(self._uhr)

    def starte(self, sekunden: float | None = None) -> None:
        if sekunden is not None:
            self._uhr.set_countdown(sekunden)
        self._uhr.reset()

    def stoppe(self) -> None:
        self._uhr.stop()


class Regel(HABApp.Rule):
    def __init__(self) -> None:
        super().__init__()
        self._schloss = threading.RLock()
        self.datei = laeufe.dateiname()
        self.log = logging.getLogger(f"haus.{type(self).__name__}")
        self._pause: OneTimeJobControl | None = None
        self._gesendet: dict[str, Wert] = {}      # {Topic: zuletzt mit nur_aenderung gesendeter Wert}
        self._befehle: dict[str, Befehl] = {}       # {Topic oder Datenpunkt: Befehl, der auf seine Bestätigung wartet}
        self._punkte: dict[str, Punkt] = {}        # {Name: Punkt}
        laeufe.rufe(self, "Start", self.start, ausloeser=laufzeit.ausloeser(self, "Start", "Beim Laden"))

    def start(self) -> None:
        """Hier legt das eigene Skript fest, worauf es reagiert. Läuft einmal, wenn das Skript geladen wird."""

    def _rufe(self, ausloeser: laufzeit.Ausloeser, funktion: Reaktion, topic: str, wert: Wert) -> None:
        laeufe.rufe(self, "Nachricht", funktion, wert, topic=topic, wert=wert, ausloeser=ausloeser)

    def bei(self, topic: str, funktion: Reaktion) -> None:
        """Ruft funktion(wert) bei jeder Nachricht auf, auch bei gespeicherten Werten, die der Broker beim Verbinden schickt."""
        ausloeser = laufzeit.ausloeser(self, "Nachricht", topic, funktion)
        self.listen_event(topic, lambda e: self._rufe(ausloeser, funktion, topic, e.value), MqttValueUpdateEventFilter())

    def bei_allen(self, filter_: str, funktion: TopicReaktion, ablauf: bool = True, gespeichert: bool = False) -> None:
        """Ruft funktion(topic, wert) bei jeder neuen Nachricht auf, deren Topic passt: 'tele/+/SENSOR', 'zigbee2mqtt/#'.

        ablauf=False: Für sehr viele Nachrichten. Das Ablaufprotokoll fasst sie je Topic zu einer Zeile zusammen.
        gespeichert=True: auch die gespeicherten Werte, die der Broker beim Verbinden schickt."""
        ausloeser = laufzeit.ausloeser(self, "Nachricht", filter_, funktion)

        def rufe(topic: str, wert: Wert) -> None:
            laeufe.rufe(self, "Nachricht", funktion, topic, wert, topic=topic, wert=wert, still=not ablauf, ausloeser=ausloeser)

        _muster[filter_] = _als_ausdruck(filter_)
        self.listen_event(filter_, lambda e: rufe(e.topic, e.value) if gespeichert or not e.gespeichert else None,
                          EventFilter(MusterEvent))
        if gespeichert:       # kam schon an, bevor das Skript geladen war
            for item in self.get_items(MqttItem):
                if isinstance(item, MqttItem) and item.value is not None and _muster[filter_].fullmatch(item.name):
                    rufe(item.name, item.value)

    def erkenne(self, funktion: Callable[[str, Any], Geraet | list[Geraet] | None]) -> None:
        """Beschreibt eine Gerätegruppe: Ruft funktion(topic, wert) für jedes Topic am Broker auf.

        Gehört das Topic zu einem Gerät, gibt die Funktion Geraet(...) zurück, auch mehrere als Liste, sonst nichts.
        RUSH schlägt die Geräte unter Szenen, Datenpunkte vor. Benutzt werden sie erst, wenn du sie dort bestätigst.
        Die Funktion bekommt je Topic nur die ersten Nachrichten und soll selbst nichts senden."""
        filter_ = _NeueTopics()
        geraete: dict[str, list[Eintrag]] = {}
        fehler: list[str] = []
        ausloeser = laufzeit.ausloeser(self, "Nachricht", "Neue Topics", funktion)
        with _schloss:
            alle = _erkannt.setdefault(self.datei, {})
            for k in [k for k in alle if laufzeit.entladen(k[0])]:      # das Skript wurde neu geladen
                del alle[k]
            alle[self, funktion] = geraete
        melde = self.gebuendelt(1, lambda: _melde_erkannt(self.datei), spaetestens=5)

        def pruefe(topic: str, wert: Wert) -> None:
            if fehler or topic in geraete or topic.startswith(tabellen.EIGENE):
                return
            try:
                with laufzeit.messe(self, ausloeser):
                    gefunden = funktion(topic, wert)
                gefunden = gefunden if isinstance(gefunden, list) else [gefunden] if gefunden else []
                if not all(isinstance(g, Geraet) for g in gefunden):
                    raise TypeError("erkenne erwartet Geraet(...), eine Liste davon oder nichts")
            except Exception as f:
                fehler.append(topic)      # sonst käme derselbe Fehler für tausend Topics
                laeufe.schritt(self, "fehler", text=f"{topic}: {type(f).__name__}: {f}")
                self.log.exception("Geräte erkennen: Fehler bei %s, bis zum nächsten Laden pausiert", topic)
                return
            if gefunden:
                geraete[topic] = [g.eintrag for g in gefunden]
                melde()

        def bekannte() -> None:
            with _schloss:
                stand = list(_letzte.items())
            for topic, wert in stand:
                if filter_.neu(topic):
                    pruefe(topic, wert)
        _muster["#"] = _als_ausdruck("#")
        self.listen_event("#", lambda e: pruefe(e.topic, e.value), filter_)
        bekannte()
        melde()

    def bei_aenderung(self, topic: str, funktion: Reaktion) -> None:
        """Ruft funktion(wert) auf, wenn sich der Wert ändert. Der erste Wert nach dem Start zählt mit."""
        letzter: list[Any] = [object()]
        ausloeser = laufzeit.ausloeser(self, "Nachricht", f"{topic}, wenn sich der Wert ändert", funktion)

        def pruefe(wert: Wert) -> None:
            if wert != letzter[0]:
                letzter[0] = wert
                self._rufe(ausloeser, funktion, topic, wert)
        self.listen_event(topic, lambda e: pruefe(e.value), MqttValueUpdateEventFilter())

    def wenn(self, topic: str, funktion: Reaktion, feld: str | None = None, einmal: bool = False, **vergleich: Unpack[Vergleich]) -> None:
        """Ruft funktion(wert) auf, wenn eine neue Nachricht passt: gleich, ungleich, groesser, kleiner.

        feld: Wert aus einer JSON-Nachricht, zum Beispiel 'AM2301.Temperature'.
        einmal: nur, wenn es vorher nicht gepasst hat. Ohne Vergleich: nur, wenn sich der Wert ändert.

        Gespeicherte Nachrichten, die der Broker beim Verbinden wiederholt, lösen nicht aus."""
        stand: list[Any] = [None]
        quelle = f"{topic} ({feld})" if feld else topic
        ausloeser = laufzeit.ausloeser(self, "Nachricht", f"{quelle} {_verlangt(vergleich)}" if vergleich else
                                       f"{quelle}, wenn sich der Wert ändert" if einmal else quelle, funktion)

        def neu(roh: Wert) -> tuple[bool, Wert]:
            """(löst aus, Wert)"""
            try:
                wert = feld_lesen(roh, feld) if feld else roh
            except FeldFehlt:
                return False, None
            alt, stand[0] = stand[0], (passt(wert, **vergleich) if vergleich else (wert,))
            trifft = stand[0] if vergleich else True
            return bool(trifft) and not (einmal and alt == stand[0]), wert

        def nachricht(e: Any) -> None:
            trifft, wert = neu(e.value)
            if trifft:
                self._rufe(ausloeser, funktion, quelle, wert)
        if (bekannt := self._letzter(topic)) is not None:
            neu(bekannt)
        self.listen_event(topic, nachricht, _NurNeue(neu))

    def merke(self, topic: str) -> MqttItem:
        """Behält ab jetzt den letzten Wert des Topics für gilt(). Gespeicherte Werte kennt HABApp schon."""
        return MqttItem.get_create_item(topic)

    def _letzter(self, topic: str) -> Wert:
        try:
            wert: Wert = MqttItem.get_item(topic).value
            return wert
        except ItemNotFoundException:
            return None

    def gilt(self, topic: str, feld: str | None = None, **vergleich: Unpack[Vergleich]) -> bool:
        """Passt der letzte bekannte Wert? Solange keiner bekannt ist, gilt die Bedingung als nicht erfüllt."""
        wert = self.merke(topic).value
        try:
            if wert is not None and feld:
                wert = feld_lesen(wert, feld)
        except FeldFehlt:
            wert = None
        if wert is None:
            laeufe.schritt(self, "bedingung", text=f"Bedingung trifft nicht zu: Von {topic} ist noch kein Wert bekannt")
            return False
        if passt(wert, **vergleich):
            return True
        laeufe.schritt(self, "bedingung", text=f"Bedingung trifft nicht zu: {topic}{f' ({feld})' if feld else ''} ist "
                                               f"{als_text(wert)[:100]}, verlangt ist {_verlangt(vergleich)}")
        return False

    def uhrzeit_zwischen(self, von: str, bis: str) -> bool:
        """'22:00' bis '06:00' geht über Mitternacht. Auch 'sonnenaufgang' und 'sonnenuntergang-30' (Minuten davor)."""
        von, bis = _uhrzeit(von), _uhrzeit(bis)
        jetzt = datetime.datetime.now().strftime("%H:%M")
        drin = von <= jetzt < bis if von <= bis else jetzt >= von or jetzt < bis
        if not drin:
            laeufe.schritt(self, "bedingung", text=f"Bedingung trifft nicht zu: Es ist nicht zwischen {von} und {bis} Uhr")
        return drin

    def tag_ist(self, art: Tag, in_tagen: int = 0) -> bool:
        """Ist heute so ein Tag? art: "arbeitstag", "frei", "wochenende" oder "feiertag".

        "arbeitstag" ist Montag bis Freitag ohne Feiertage, "frei" ist jeder andere Tag. Das Bundesland steht in den Einstellungen
        unter „Feiertage“, ohne zählen nur die bundesweiten.
        in_tagen: 1 fragt nach morgen, -1 nach gestern."""
        kalender.pruefe(art)
        tag = datetime.date.today() + datetime.timedelta(days=in_tagen)
        if kalender.ist(art, tag):
            return True
        name = kalender.feiertag(tag)
        laeufe.schritt(self, "bedingung", text=f"Bedingung trifft nicht zu: Der {tag:%d.%m.%Y}{f' ({name})' if name else ''} ist "
                                               f"{kalender.KEIN[art]}")
        return False

    def nacheinander(self, *schritte: Aktion | float) -> None:
        """Führt Funktionen der Reihe nach aus, Zahlen sind Pausen in Sekunden. Ein neuer Aufruf beginnt von vorn."""
        if self._pause:
            self._pause.cancel()
            self._pause = None
        rest = list(schritte)

        def weiter() -> None:
            self._pause = None
            while rest:
                schritt = rest.pop(0)
                if not callable(schritt):
                    self._pause = self.run.once(schritt, laeufe.fortsetzung(self, weiter))
                    laufzeit.wartet(self, "pause", "Nach der Pause in nacheinander", self._pause)
                    return
                schritt()
        weiter()

    def gebuendelt(self, sekunden: float, funktion: Callable[..., object], spaetestens: float | None = None) -> Callable[..., None]:
        """Macht aus vielen Meldungen einen Aufruf: self.bei(topic, self.gebuendelt(5, self.neu))

        funktion läuft erst, wenn so viele Sekunden lang nichts mehr kam, und bekommt die letzte Meldung.
        spaetestens: nach so vielen Sekunden auch dann, wenn ständig etwas kommt."""
        uhren: dict[str, tuple[object, OneTimeJobControl]] = {}      # {Name: (Nummer, Uhr)}
        letzte: list[Aktion] = []
        schloss = threading.Lock()

        def stelle(name: str, zeit: float) -> None:
            nummer = object()
            uhren[name] = nummer, self.run.once(zeit, ablauf, name, nummer)

        def ablauf(name: str, nummer: object) -> None:
            with schloss:
                if name not in uhren or uhren[name][0] is not nummer:      # inzwischen kam doch noch etwas
                    return
                uhren.pop(name)      # die eben abgelaufene Uhr abzubrechen meldet der Planer als Fehler
                for _, uhr in uhren.values():
                    uhr.cancel()
                uhren.clear()
                jetzt = letzte[0]
            jetzt()

        def rufe(*werte: Any) -> None:
            with schloss:
                letzte[:] = [laeufe.fortsetzung(self, lambda: funktion(*werte))]
                if "ruhe" in uhren:
                    uhren.pop("ruhe")[1].cancel()
                stelle("ruhe", sekunden)
                laufzeit.wartet(self, ("gebuendelt", id(uhren)), "Gebündelte Meldungen", uhren["ruhe"][1])
                if spaetestens is not None and "ende" not in uhren:
                    stelle("ende", spaetestens)
        return rufe

    def seit(self, topic: str, meldung: bool = False) -> float | None:
        """Sekunden, seit sich der Wert zuletzt geändert hat, oder None, solange keiner bekannt ist.

        meldung=True: seit der letzten Nachricht, auch wenn sie denselben Wert brachte.

        In start() einmal self.merke(topic) aufrufen, sonst zählt es erst ab der ersten Abfrage.
        Nach einem Neustart der Skripte beginnt die Zeit mit dem gespeicherten Wert von vorn."""
        item = self.merke(topic)
        if item.value is None:
            return None
        return (item.last_update if meldung else item.last_change).delta_now().total("seconds")

    def befehl(self, topic: str, wert: Wert, bestaetigung: str, feld: str | None = None, erwartet: Wert = None, toleranz: float = 0,
               zeit: float = 10, versuche: int = 3, bei_erfolg: Aktion | None = None, bei_fehler: Aktion | None = None) -> None:
        """Sendet einen Befehl und prüft, ob das Gerät ihn ausführt. Sonst sendet er ihn noch einmal.

        befehl("haus/bad/heizung/set", 21, "haus/bad/heizung", toleranz=0.5)
        bestaetigung: Topic, auf dem das Gerät seinen Zustand meldet. feld: Wert aus einer JSON-Nachricht.
        erwartet: was dort stehen soll, ohne Angabe der gesendete Wert. ON, true und 1 gelten als gleich.
        Steht es dort schon, geht der Befehl einmal hinaus und gilt als bestätigt.
        toleranz: so weit darf eine Zahl davon abweichen.
        zeit: Sekunden je Versuch. versuche: so oft wird höchstens gesendet.
        bei_erfolg, bei_fehler: Funktionen ohne Werte. Ein Fehlschlag steht auch im Protokoll.

        Ein neuer Befehl an dasselbe Topic ersetzt den wartenden. Nicht für Befehle zum Umschalten wie TOGGLE."""
        if erwartet is None:
            if isinstance(wert, (dict, list)):
                raise ValueError("Bei JSON-Befehlen bitte erwartet angeben")
            erwartet = wert
        if als_text(wert).strip().casefold() in ("toggle", "umschalten"):
            raise ValueError("Umschalten lässt sich nicht wiederholen. Bitte ON oder OFF senden")
        if versuche < 1:
            raise ValueError("versuche muss mindestens 1 sein")

        def passt(roh: Wert) -> bool:
            try:
                gemeldet = feld_lesen(roh, feld) if feld else roh
            except FeldFehlt:
                return False
            return gemeldet is not None and _bestaetigt(gemeldet, erwartet, toleranz)
        self._sende_bis(topic, topic, wert, {bestaetigung: passt}, erwartet, zeit, versuche, bei_erfolg, bei_fehler)

    def _sende_bis(self, schluessel: str, topic: str, wert: Wert, *mehr: Any, **mehr_benannt: Any) -> None:
        if alt := self._befehle.pop(schluessel, None):
            alt.stoppe()
        if os.environ.get("NUR_LESEN") == "true":      # es geht nichts hinaus, also kommt auch keine Bestätigung
            self.sende(topic, wert)
            return
        # Die Bestätigung kann sofort kommen und selbst wieder einen Befehl auslösen, der dann der neuere ist
        befehl = Befehl(self, topic, wert, *mehr, **mehr_benannt)
        self._befehle.setdefault(schluessel, befehl)

    def _punkt(self, name: str) -> Punkt:
        eintrag = tabellen.datenpunkt(name)
        with self._schloss:
            if (punkt := self._punkte.get(name)) is None or punkt.eintrag != eintrag:
                punkt = self._punkte[name] = Punkt(eintrag)
        return punkt

    def lies(self, punkt: str) -> Zahl | str | None:
        """Der jetzige Wert eines Datenpunkts: ON oder OFF, eine Zahl oder ein Text. None, solange keiner bekannt ist.

        Datenpunkte stehen in der Oberfläche unter Szenen, Datenpunkte. In start() einmal aufrufen, sonst kennt das Skript
        Werte, die der Broker nicht speichert, erst ab der ersten Abfrage."""
        return self._punkt(punkt).wert

    def setze(self, punkt: str, wert: Wert, zeit: float | None = None, versuche: int = 3,
              bei_erfolg: Aktion | None = None, bei_fehler: Aktion | None = None) -> None:
        """Setzt einen Datenpunkt und prüft wie befehl(), ob das Gerät den Wert annimmt: self.setze("stehlampe", "ON")

        Welches Topic welche Nachricht braucht, weiß der Datenpunkt.
        zeit: Sekunden je Versuch, ohne Angabe 10, bei Rollläden 90, denn sie melden das Ziel erst nach der Fahrt."""
        if versuche < 1:
            raise ValueError("versuche muss mindestens 1 sein")
        p = self._punkt(punkt)
        e, roh, wert = p.eintrag, datenpunkte.nachricht(p.eintrag, wert), datenpunkte.pruefe_wert(p.eintrag, wert)
        if zeit is None:
            zeit = 90 if datenpunkte.geraeteart(e, {}) == "rollladen" else 10

        def passt(topic: str) -> Callable[[Wert], bool]:
            return lambda nachricht: datenpunkte.stimmt(e, datenpunkte.lies(e, topic, nachricht), wert)
        self._sende_bis(f"punkt {punkt}", e["setzen"], roh, {t: passt(t) for t, _ in datenpunkte.quellen(e)}, wert, zeit, versuche,
                        bei_erfolg, bei_fehler, steht_schon=datenpunkte.stimmt(e, p.wert, wert))

    def sende(self, topic: str, wert: Wert, behalten: bool = False, nur_aenderung: bool = False) -> None:
        """Sendet einen Wert an genau ein Topic.

        behalten: Der Broker merkt sich den Wert (retained). Für Werte richtig, für Befehle nie.
        nur_aenderung: nur, wenn dieses Skript zuletzt etwas anderes gesendet hat. Für berechnete Werte, nicht für Befehle:
        Ein von Hand geschaltetes Gerät bekäme den Befehl sonst nicht noch einmal."""
        if nur_aenderung:
            zuletzt = self._gesendet.get(topic, self._letzter(topic))
            if zuletzt is not None and _gleich(zuletzt, wert):
                return
            self._gesendet[topic] = wert
        laeufe.schritt(self, "sendet", topic=topic, wert=wert, gesendet=os.environ.get("NUR_LESEN") != "true")
        self.mqtt.publish(topic, wert, retain=behalten)

    def influx(self, messung: str, tags: Mapping[str, object], felder: Mapping[str, object], bucket: str | None = None,
               ziel: str | None = None) -> None:
        """Schreibt Messwerte mit der jetzigen Uhrzeit nach InfluxDB: influx("Klima", {"raum": "bad"}, {"Temperatur": 21.5})

        ziel: Name einer weiteren InfluxDB aus den Einstellungen, ohne Angabe die erste.
        bucket: ein anderer als der aus den Einstellungen.

        Zahlen werden float, für integer: haus.influx.Ganzzahl(5)"""
        wohin = " ".join([*([f"({ziel})"] if ziel else []), messung, *map(str, tags.values())])
        werte = ", ".join(f"{k} {als_text(v)}" for k, v in felder.items() if v is not None)
        laeufe.schritt(self, "influx", text=f"{wohin}: {werte}")
        influx.schreibe(messung, tags, felder, bucket, ziel)

    def timer(self, sekunden: float, funktion: Aktion) -> Timer:
        """Legt einen Timer an, der nach dieser Zeit funktion() aufruft. Er läuft erst mit starte().

        starte() beginnt jedes Mal von vorn, starte(60) stellt ihn vorher auf 60 Sekunden um, stoppe() hält ihn an."""
        return Timer(self, sekunden, funktion)

    def _nach_plan(self, trigger: Any, name: str, funktion: Aktion, nur: Tag | None = None) -> None:
        if nur is not None:
            trigger, name = trigger.only_on(kalender.nur_an(nur)), f"{name} {kalender.WANN[nur]}"
        ausloeser = laufzeit.ausloeser(self, "Zeitplan", name, funktion)
        ausloeser.uhren.append(self.run.at(trigger, laeufe.als_aufruf(self, name, funktion, ausloeser)))

    def alle(self, sekunden: float, funktion: Aktion) -> None:
        """Ruft funktion() immer wieder in diesem Abstand auf."""
        self._nach_plan(self.run.trigger.interval(sekunden, sekunden), f"Alle {sekunden} Sekunden", funktion)

    def taeglich(self, uhrzeit: str, funktion: Aktion, nur: Tag | None = None) -> None:
        """Ruft funktion() jeden Tag auf, uhrzeit als '07:30'.

        nur: "arbeitstag", "frei", "wochenende" oder "feiertag". Was sie bedeuten, steht bei tag_ist."""
        self._nach_plan(self.run.trigger.time(uhrzeit + ":00" if uhrzeit.count(":") == 1 else uhrzeit),
                        f"{'Um' if nur else 'Täglich'} {uhrzeit}", funktion, nur)

    def bei_sonnenaufgang(self, funktion: Aktion, versatz: float = 0, nur: Tag | None = None) -> None:
        """Ruft funktion() bei Sonnenaufgang auf. versatz in Sekunden, negativ heißt vorher.

        nur: "arbeitstag", "frei", "wochenende" oder "feiertag". Was sie bedeuten, steht bei tag_ist."""
        self._nach_plan(self.run.trigger.sunrise().offset(versatz), "Sonnenaufgang", funktion, nur)

    def bei_sonnenuntergang(self, funktion: Aktion, versatz: float = 0, nur: Tag | None = None) -> None:
        """Ruft funktion() bei Sonnenuntergang auf. versatz in Sekunden, negativ heißt vorher.

        nur: "arbeitstag", "frei", "wochenende" oder "feiertag". Was sie bedeuten, steht bei tag_ist."""
        self._nach_plan(self.run.trigger.sunset().offset(versatz), "Sonnenuntergang", funktion, nur)
