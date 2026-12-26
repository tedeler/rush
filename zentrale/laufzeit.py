"""Laufzeit: Speicher, CPU, Nachrichten und Aufrufe der Skripte mit ihrem Verlauf über einen Tag."""
import asyncio
import os
import sqlite3
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from zentrale.ablage import Melder

TAKT = 5                    # Sekunden zwischen zwei Messungen
FACH = 300                  # Sekunden, für die Aufrufe zusammengezählt werden
STUNDEN = {1: (60, 300), 6: (60, 300), 24: (300, 900)}      # {Zeitraum: Sekunden je Punkt und je Balken}
WERTE = ("speicher_skripte", "speicher_rush", "cpu_skripte", "cpu_rush", "verzug", "nachrichten")
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS minuten (zeit INTEGER PRIMARY KEY, {', '.join(f'{w} REAL' for w in WERTE)});
CREATE TABLE IF NOT EXISTS aufrufe (zeit INTEGER, skript TEXT, aufrufe INTEGER, fehler INTEGER, dauer REAL, laengste REAL,
    PRIMARY KEY (zeit, skript)) WITHOUT ROWID;
"""


def prozess(pid: int) -> tuple[int, float] | None:
    """(Speicher in Bytes, verbrauchte Rechenzeit in Sekunden), oder None, wenn es ihn nicht gibt"""
    try:
        felder = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
        seiten = int(Path(f"/proc/{pid}/statm").read_text().split()[1])
    except (OSError, IndexError):
        return None
    return seiten * os.sysconf("SC_PAGE_SIZE"), (int(felder[11]) + int(felder[12])) / os.sysconf("SC_CLK_TCK")


class Laufzeit:
    def __init__(self, datei: Path, melde: Melder) -> None:
        self.datei, self._melde, self._defekt = datei, melde, False
        self._aufgabe: asyncio.Task[None] | None = None
        self.skripte: dict[str, Any] = {}           # {Skript: seine Auslöser, seit es geladen ist}
        self.jetzt = dict.fromkeys(WERTE)
        self._minute: int | None = None
        self._werte: dict[str, Any] = {}
        self._cpu: dict[str, Any] = {}
        self._verzug: float | None = None
        self._zaehler: deque[Any] = deque(maxlen=60 // TAKT + 1)
        try:
            self._oeffne()
        except sqlite3.DatabaseError:
            for d in datei.parent.glob(datei.name + "*"):
                d.unlink()
            self._oeffne()
            melde("Der Verlauf der Laufzeit war beschädigt und beginnt neu", "WARNING")

    def _oeffne(self) -> None:
        self.db = sqlite3.connect(self.datei)
        for befehl in ("journal_mode=WAL", "synchronous=NORMAL"):
            self.db.execute("PRAGMA " + befehl)
        self.db.executescript(SCHEMA)

    def _versuche(self, tun: Callable[[], object]) -> None:
        """Eine volle Platte darf weder Skripte noch Oberfläche aufhalten."""
        try:
            tun()
            self._defekt = False
        except sqlite3.Error as fehler:
            if not self._defekt:
                self._defekt = True
                self._melde(f"Verlauf der Laufzeit: {fehler}", "WARNING")

    # ---- Messen ----

    def starte(self, pid: Callable[[], int | None], nachrichten: Callable[[], int]) -> None:
        """pid() ist der Prozess der Skripte oder None, nachrichten() die Zahl der bisher empfangenen Nachrichten."""
        async def laufe() -> None:
            while True:
                self.miss(time.time(), pid(), nachrichten())
                await asyncio.sleep(TAKT)
        self._aufgabe = asyncio.create_task(laufe())

    async def beende(self) -> None:
        if self._aufgabe:
            self._aufgabe.cancel()
            await asyncio.gather(self._aufgabe, return_exceptions=True)
        self._versuche(self._schreibe)
        self.db.close()

    def miss(self, zeit: float, pid: int | None, nachrichten: int) -> None:
        minute = int(zeit // 60 * 60)
        if minute != self._minute:
            self._versuche(self._schreibe)
            self._minute, self._werte = minute, {}
        for name, nummer in (("skripte", pid), ("rush", os.getpid())):
            stand, uhr = nummer and prozess(nummer), time.monotonic()
            alt = self._cpu.pop(name, None)
            self.jetzt[f"speicher_{name}"], self.jetzt[f"cpu_{name}"] = stand and stand[0], None
            if stand:
                self._cpu[name] = nummer, uhr, stand[1]
                if alt and alt[0] == nummer and uhr > alt[1]:
                    self.jetzt[f"cpu_{name}"] = max(0, 100 * (stand[1] - alt[2]) / (uhr - alt[1]))
        self.jetzt["verzug"], self._verzug = self._verzug if pid else None, None
        # Beim ersten Mal ist noch unbekannt, wie viele in dieser Zeit kamen
        neue = nachrichten - self._zaehler[-1][1] if self._zaehler else 0
        self._zaehler.append((zeit, nachrichten))
        dauer = zeit - self._zaehler[0][0]
        self.jetzt["nachrichten"] = 60 * (nachrichten - self._zaehler[0][1]) / dauer if dauer > 0 else None
        for name in WERTE[:-1]:
            if self.jetzt[name] is not None:
                self._werte.setdefault(name, []).append(self.jetzt[name])
        self._werte["nachrichten"] = self._werte.get("nachrichten", 0) + neue

    def _schreibe(self) -> None:
        """Eine Zeile je Minute: CPU im Mittel, Speicher und Verzögerung mit dem höchsten Wert"""
        if self._minute is None:
            return
        w = self._werte
        zeile = [sum(w[n]) / len(w[n]) if n in w and n.startswith("cpu") else max(w[n]) if n in w else None for n in WERTE[:-1]]
        self.db.execute(f"INSERT OR REPLACE INTO minuten VALUES ({','.join('?' * (len(WERTE) + 1))})",
                        (self._minute, *zeile, w.get("nachrichten", 0)))
        for tabelle in ("minuten", "aufrufe"):
            self.db.execute(f"DELETE FROM {tabelle} WHERE zeit < ?", (self._minute - max(STUNDEN) * 3600 - 900,))
        self.db.commit()

    # ---- Meldungen aus haus.laufzeit ----

    def neustart(self) -> None:
        self.skripte.clear()

    def dazu(self, d: dict[str, Any]) -> None:
        if "verzug" in d:
            self._verzug = max(self._verzug or 0, d["verzug"])
            return
        if d["stand"]:
            self.skripte[d["skript"]] = d["stand"]
        else:
            self.skripte.pop(d["skript"], None)
        if d["summe"]:
            self._versuche(lambda: self.db.execute(
                """INSERT INTO aufrufe VALUES (?,?,?,?,?,?) ON CONFLICT DO UPDATE SET aufrufe = aufrufe + excluded.aufrufe,
                fehler = fehler + excluded.fehler, dauer = dauer + excluded.dauer, laengste = max(laengste, excluded.laengste)""",
                (int(time.time() // FACH * FACH), d["skript"], *d["summe"])))

    # ---- Anzeigen ----

    def _balken(self, ab: int, breite: int, skript: str | None = None) -> list[Any]:
        wo, werte = ("AND skript = ?", (skript,)) if skript else ("", ())
        return self.db.execute(f"""SELECT zeit / {breite} * {breite}, sum(aufrufe), sum(fehler), sum(dauer) FROM aufrufe
            WHERE zeit >= ? {wo} GROUP BY 1 ORDER BY 1""", (ab, *werte)).fetchall()

    def _zeitraum(self, stunden: int) -> dict[str, int]:
        """Beginnt an einer Grenze der Balken, damit der erste vollständig ist"""
        punkt, balken = STUNDEN[stunden]
        bis = int(time.time())
        return {"ab": (bis - stunden * 3600) // balken * balken, "bis": bis, "punkt": punkt, "balken": balken}

    def auswertung(self, stunden: int) -> dict[str, Any]:
        z = self._zeitraum(stunden)
        mittel = ", ".join(f"{'avg' if w == 'nachrichten' else 'max'}({w})" for w in WERTE)
        punkte = self.db.execute(f"""SELECT zeit / {z['punkt']} * {z['punkt']}, {mittel} FROM minuten WHERE zeit >= ?
            GROUP BY 1 ORDER BY 1""", (z["ab"],)).fetchall()
        summen = {s: {"aufrufe": a, "fehler": f, "dauer": d, "laengste": m} for s, a, f, d, m in self.db.execute(
            "SELECT skript, sum(aufrufe), sum(fehler), sum(dauer), max(laengste) FROM aufrufe WHERE zeit >= ? GROUP BY 1", (z["ab"],))}
        return {**z, "jetzt": self.jetzt, "kerne": os.cpu_count(), "werte": WERTE, "punkte": punkte,
                "aufrufe": self._balken(z["ab"], z["balken"]), "summen": summen, "skripte": self.skripte}

    def skript(self, name: str, stunden: int) -> dict[str, Any]:
        z = self._zeitraum(stunden)
        return {**z, "aufrufe": self._balken(z["ab"], z["balken"], name), "stand": self.skripte.get(name)}
