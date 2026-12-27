"""Überwacht Docker-Hosts und ihre Container. Die Werte schickt der Helfer host.py per MQTT.

Ein Host erscheint mit seiner ersten Nachricht von selbst. Container zählen ab dann: Was schon vorher aus war, bleibt ohne Alarm.
"""
import json
import re
import time
from collections import deque
from pathlib import Path
from typing import Any, Protocol

import aiomqtt

from zentrale.ablage import Melder, Uhr, lies_json, schreibe_json

TOPIC = "haus/host/"
STUMM = 180                          # so lange darf der Helfer schweigen
GEDULD = 300                         # Updates und Sicherungen halten Container kurz an
KRANK = 120
NEUSTARTS, FENSTER = 3, 600          # so viele Neustarts in dieser Zeit sind kein Zufall mehr
CPU_DAUER = 900
# Prozent, ab denen gewarnt wird und ab denen es kritisch ist. Zurück geht es erst ABSTAND darunter.
GRENZEN: dict[str, tuple[float, float | None]] = {"platte": (85, 95), "ram": (90, 97), "cpu": (95, None)}
ABSTAND = 2


class Stoerungen(Protocol):
    def setze(self, pfad: str, name: str, stufe: str, grund: str = "", sofort: bool = True) -> None: ...


def stufe(wert: float, grenzen: tuple[float, float | None], bisher: str = "ok") -> str:
    warnung, kritisch = grenzen
    if kritisch is not None and wert >= kritisch - (ABSTAND if bisher == "gestört" else 0):
        return "gestört"
    return "warnung" if wert >= warnung - (ABSTAND if bisher != "ok" else 0) else "ok"


def zahl(wert: float) -> str:
    return f"{wert:.1f}".rstrip("0").rstrip(".").replace(".", ",")


def _ist_zahl(wert: Any) -> bool:
    return isinstance(wert, (int, float)) and not isinstance(wert, bool)


def lies(roh: Any) -> dict[str, Any] | None:
    """Prüft die Nachricht des Helfers, denn am Broker kann jeder senden. None, wenn sie nicht von ihm stammen kann."""
    try:
        d = json.loads(roh)
        ram, platten, container = d["ram"], d["platten"], d.get("container")
        gut = _ist_zahl(ram["prozent"]) and _ist_zahl(ram["gb"]) and (d.get("cpu") is None or _ist_zahl(d["cpu"])) \
            and all(_ist_zahl(p[k]) for p in platten.values() for k in ("prozent", "frei_gb", "gb")) \
            and all(isinstance(c["zustand"], str) and _ist_zahl(c.get("neustarts", 0)) and _ist_zahl(c.get("seit", 0))
                    for c in (container or {}).values())
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return None
    return d if gut else None


def titel(host: str, teil: str) -> str:
    """teil: was hinter dem Host im Pfad steht, etwa platte/System, leer für ihn selbst"""
    art, _, was = teil.partition("/")
    return {"": f"Host {host}", "platte": f"{host}: Festplatte {was}", "ram": f"{host}: Arbeitsspeicher", "cpu": f"{host}: Prozessor",
            "docker": f"{host}: Docker", "container": f"{host}: Container {was}"}[art]


class Host:
    def __init__(self, seit: float, jetzt: float) -> None:
        self.seit, self.beginn = seit, jetzt          # beginn: ab hier läuft die Frist, bis er als stumm gilt
        self.daten: dict[str, Any] = {}
        self.zeit: float | None = None                # der letzten Nachricht, die kein gespeicherter Stand war
        self.zustand = "unbekannt"
        self.stufen: dict[str, tuple[str, str]] = {}  # {Pfad hinter dem Hostnamen: (Stufe, Grund)}
        self.cpu_seit: float | None = None
        self.krank_seit: dict[str, float] = {}
        self.neustarts: dict[str, deque[tuple[float, int]]] = {}


class Hosts:
    def __init__(self, datei: Path, stoerungen: Stoerungen, melde: Melder, uhr: Uhr = time.time) -> None:
        self.datei, self.stoerungen, self._melde, self.uhr = datei, stoerungen, melde, uhr
        self.ohne: dict[str, list[str]] = {}          # {Host: Container, die nie Alarm geben}
        try:
            seit: dict[str, float] = lies_json(datei)
        except ValueError:
            seit = {}
        self.hosts = {n: Host(s, uhr()) for n, s in seit.items()}

    def _sichere(self) -> None:
        try:
            schreibe_json(self.datei, {n: h.seit for n, h in self.hosts.items()})
        except OSError as fehler:
            self._melde(f"{self.datei.name} lässt sich nicht speichern: {fehler}", "WARNING")

    # ---- Eingang ----

    def nachricht(self, n: aiomqtt.Message) -> None:
        topic = n.topic.value
        name = topic.removeprefix(TOPIC)
        if not topic.startswith(TOPIC) or not re.fullmatch(r"[\w-]+", name):
            return
        if not n.payload:                             # so wird der gespeicherte Stand am Broker gelöscht
            self.entferne(name)
            return
        if (daten := lies(n.payload)) is None:
            return
        jetzt = self.uhr()
        if (h := self.hosts.get(name)) is None:
            h = self.hosts[name] = Host(jetzt, jetzt)
            self._sichere()
            self._melde(f"Neuer Host {name} wird überwacht", "INFO")
        h.daten = daten
        if not n.retain:                              # Gespeichertes schickt der Broker auch für einen toten Host
            h.zeit = jetzt
            self._bewerte(name, h, jetzt)

    def entferne(self, name: str) -> None:
        if (h := self.hosts.pop(name, None)) is None:
            return
        for pfad in ("", *h.stufen):
            self._setze(name, h, pfad, "ok")
        self._sichere()

    # ---- Bewerten ----

    def runde(self, verbunden_seit: float | None) -> None:
        """verbunden_seit: None ohne Broker, dann ist jeder Host stumm und das nicht sein Fehler"""
        jetzt = self.uhr()
        for name, h in self.hosts.items():
            if h.zeit is not None and jetzt - h.zeit <= STUMM:
                h.zustand = "ok"
                self._setze(name, h, "", "ok")
            elif verbunden_seit is not None and jetzt - max(h.zeit or h.beginn, verbunden_seit) > STUMM:
                h.zustand = "gestört"
                self._setze(name, h, "", "gestört", f"seit {STUMM // 60} Minuten keine Werte vom Helfer")

    def _setze(self, name: str, h: Host, teil: str, neu: str, grund: str = "") -> None:
        self.stoerungen.setze(f"host/{name}" + (f"/{teil}" if teil else ""), titel(name, teil), neu, grund)

    def _bewerte(self, name: str, h: Host, jetzt: float) -> None:
        alt, neu = h.stufen, {}

        def grenze(teil: str, wert: float, text: str, art: str) -> None:
            s = stufe(wert, GRENZEN[art], alt.get(teil, ("ok", ""))[0])
            neu[teil] = s, "" if s == "ok" else text
        d = h.daten
        for p, w in d["platten"].items():
            grenze(f"platte/{p}", w["prozent"], f"zu {zahl(w['prozent'])} % voll, noch {zahl(w['frei_gb'])} GB frei", "platte")
        grenze("ram", d["ram"]["prozent"], f"zu {zahl(d['ram']['prozent'])} % belegt", "ram")
        if stufe(d.get("cpu") or 0, GRENZEN["cpu"], alt.get("cpu", ("ok", ""))[0]) == "ok":
            h.cpu_seit = None
            neu["cpu"] = "ok", ""
        else:
            h.cpu_seit = h.cpu_seit or jetzt
            neu["cpu"] = ("warnung", f"seit {CPU_DAUER // 60} Minuten ausgelastet") if jetzt - h.cpu_seit >= CPU_DAUER else ("ok", "")
        container = d.get("container")
        neu["docker"] = ("gestört", str(d.get("docker_fehler") or "")) if container is None else ("ok", "")
        if container is None:                         # über die Container ist dann nichts bekannt, ihr Stand bleibt
            neu.update({t: s for t, s in alt.items() if t.startswith("container/")})
            container = {}
        for c, w in container.items():
            if c in self.ohne.get(name, ()):
                neu[f"container/{c}"] = "ok", ""
            elif (grund := self._container(h, c, w, jetzt)) is not None:
                neu[f"container/{c}"] = ("gestört", grund) if grund else ("ok", "")
        if d.get("container") is not None:
            for gemerkt in (h.neustarts, h.krank_seit):
                for c in gemerkt.keys() - container.keys():
                    del gemerkt[c]
        h.stufen = neu
        for teil in {**alt, **neu}:                   # was es nicht mehr gibt, etwa ein gelöschter Container, ist nicht gestört
            if teil in neu or teil.removeprefix("container/") not in container:
                self._setze(name, h, teil, *neu.get(teil, ("ok", "")))

    def _container(self, h: Host, name: str, c: dict[str, Any], jetzt: float) -> str | None:
        """Warum der Container gestört ist, sonst leer. None: Nach einem Neustart von RUSH steht es noch nicht fest"""
        erstmals = name not in h.neustarts
        verlauf = h.neustarts.setdefault(name, deque())
        anzahl = c.get("neustarts", 0)
        if verlauf and anzahl < verlauf[-1][1]:       # neu angelegt, die Zählung beginnt von vorn
            verlauf.clear()
        verlauf.append((jetzt, anzahl))
        while verlauf[0][0] < jetzt - FENSTER:
            verlauf.popleft()
        krank = c.get("gesund") == "unhealthy"
        if not krank:
            h.krank_seit.pop(name, None)
        elif jetzt - h.krank_seit.setdefault(name, jetzt - KRANK if erstmals else jetzt) >= KRANK:
            return "Die Prüfung im Container schlägt fehl (unhealthy)"
        if (oft := anzahl - verlauf[0][1]) >= NEUSTARTS:
            return f"startet ständig neu, {oft}-mal in {FENSTER // 60} Minuten"
        if c.get("zustand") in ("exited", "dead"):
            seit = c.get("seit") or 0
            fertig = c.get("code") == 0 and not c.get("dauerhaft")       # eine Aufgabe, die einmal läuft
            if not fertig and seit > h.seit and jetzt - seit >= GEDULD:
                return f"beendet mit Code {c.get('code')}" + (", der Arbeitsspeicher war voll" if c.get("speicher_voll") else "")
        elif anzahl >= NEUSTARTS and jetzt - (c.get("seit") or 0) < FENSTER and jetzt - h.beginn < FENSTER:
            return None
        return ""

    # ---- Für die Oberfläche ----

    def stand(self) -> list[dict[str, Any]]:
        return [{"name": n, "zustand": h.zustand, "zeit": h.zeit, **{k: h.daten.get(k) for k in ("cpu", "ram", "platten", "container")},
                 "ohne": self.ohne.get(n, []),
                 "stoerungen": [{"teil": t, "stufe": s, "grund": g} for t, (s, g) in h.stufen.items() if s != "ok"]}
                for n, h in sorted(self.hosts.items())]

    def sensoren(self) -> dict[str, tuple[str, str]]:
        """Für Home Assistant genügt je Host ein Sensor: {Pfad: (Name, Zustand)}"""
        return {f"host/{n}": (f"Host {n}", "gestört" if h.zustand == "ok" and any(s == "gestört" for s, _ in h.stufen.values())
                              else h.zustand) for n, h in self.hosts.items()}
