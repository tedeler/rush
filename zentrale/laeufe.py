"""Ablaufprotokoll der Skripte: Aufrufe mit ihrem Auslöser und allem, was das Skript daraufhin getan hat."""
import asyncio
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from zentrale.ablage import Melder
from zentrale.statistik import schwaerze

TAGE = 30
JE_SKRIPT = 5000           # Aufrufe mit Befehlen
OHNE_BEFEHL = 1000         # Aufrufe, bei denen nichts gesendet wurde
SCHEMA = """
CREATE TABLE IF NOT EXISTS laeufe (id INTEGER PRIMARY KEY, kennung TEXT UNIQUE, zeit REAL, skript TEXT, anlass TEXT,
    topic TEXT, wert TEXT, befehle INTEGER DEFAULT 0, fehler INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS nach_skript ON laeufe (skript, id);
CREATE TABLE IF NOT EXISTS schritte (id INTEGER PRIMARY KEY, lauf INTEGER REFERENCES laeufe ON DELETE CASCADE, zeit REAL,
    art TEXT, topic TEXT, wert TEXT, text TEXT, gesendet INTEGER);
CREATE INDEX IF NOT EXISTS nach_lauf ON schritte (lauf);
"""


class Laeufe:
    def __init__(self, datei: Path, melde: Melder) -> None:
        self.datei, self._melde, self._defekt = datei, melde, False
        self._timer: asyncio.TimerHandle | None = None
        self.viele: dict[str, Any] = {}      # {Skript: Anzahl und eine Zeile je Topic}, wenn es nicht einzeln mitschreibt
        self.stand = time.time_ns()        # ändert sich mit jedem Eintrag, auch über Neustarts hinweg
        try:
            self._oeffne()
        except sqlite3.DatabaseError:
            for d in datei.parent.glob(datei.name + "*"):
                d.unlink()
            self._oeffne()
            melde("Das Ablaufprotokoll war beschädigt und beginnt neu", "WARNING")

    def _oeffne(self) -> None:
        self.db = sqlite3.connect(self.datei)
        self.db.row_factory = sqlite3.Row
        for befehl in ("journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"):
            self.db.execute("PRAGMA " + befehl)
        self.db.executescript(SCHEMA)
        self.zuletzt = dict(self.db.execute(
            "SELECT skript, max(zeit) FROM laeufe WHERE anlass != 'Start' GROUP BY skript").fetchall())
        self.raeume_auf()

    def dazu(self, d: dict[str, Any]) -> None:
        """Nimmt eine Meldung aus haus.laeufe an."""
        try:
            self._schreibe(d)
            self._defekt = False
        except (sqlite3.Error, KeyError, TypeError) as fehler:      # das Protokoll darf Skripte nie aufhalten
            if not self._defekt:
                self._defekt = True
                self._melde(f"Ablaufprotokoll: {fehler}", "WARNING")
        if not self._timer:
            self._timer = asyncio.get_running_loop().call_later(1, self.sichern)

    def dazu_viele(self, d: dict[str, Any]) -> None:
        self.stand += 1
        v, g = self.viele.setdefault(d["skript"], {"skript": d["skript"], "gruppen": {}}), d["gruppe"]
        v.update(seit=d["seit"], anzahl=d["anzahl"])
        v["gruppen"][g["topic"]] = {**g, "skript": d["skript"]}
        self.zuletzt[d["skript"]] = v["zuletzt"] = max(v.get("zuletzt", 0), g["zeit"])

    def zusammengefasst(self, skript: str = "", suche: str = "") -> list[dict[str, Any]]:
        """Je Skript die Zeilen nach Topic sortiert. Ohne Skript nur die Zahlen, es können sehr viele sein."""
        wort, aus = suche.lower(), []
        for v in self.viele.values():
            if skript in ("", v["skript"]):
                gruppen = [g for g in v["gruppen"].values() if wort in json.dumps(g, ensure_ascii=False).lower()]
                gruppen.sort(key=lambda g: g["topic"] or "\uffff")
                if gruppen or not wort:
                    aus.append({**v, "topics": len(v["gruppen"]), "gruppen": gruppen if skript or wort else []})
        return aus

    def _schreibe(self, d: dict[str, Any]) -> None:
        self.stand += 1
        if d["art"] == "aufruf":
            self._lege_an(d, d["anlass"])
            if d["anlass"] == "Start":
                self.viele.pop(d["skript"], None)
            else:
                self.zuletzt[d["skript"]] = d["zeit"]
            return
        zeile = self.db.execute("SELECT id FROM laeufe WHERE kennung = ?", (d["lauf"],)).fetchone()
        nummer = zeile["id"] if zeile else self._lege_an(d, "Fortsetzung")
        self.db.execute("INSERT INTO schritte (lauf, zeit, art, topic, wert, text, gesendet) VALUES (?,?,?,?,?,?,?)", (
            nummer, d["zeit"], d["art"], d.get("topic"), d.get("wert"), d.get("text"), d.get("gesendet", True)))
        spalte = {"sendet": "befehle", "fehler": "fehler"}.get(d["art"])
        if spalte:
            self.db.execute(f"UPDATE laeufe SET {spalte} = {spalte} + 1 WHERE id = ?", (nummer,))

    def _lege_an(self, d: dict[str, Any], anlass: str) -> int | None:
        return self.db.execute(
            "INSERT INTO laeufe (kennung, zeit, skript, anlass, topic, wert) VALUES (?,?,?,?,?,?)",
            (d["lauf"], d["zeit"], d["skript"], anlass, *((d.get("topic"), d.get("wert")) if d["art"] == "aufruf"
                                                         else (None, None)))).lastrowid

    def sichern(self) -> None:
        self._timer = None
        try:
            self.db.commit()
        except sqlite3.Error as fehler:
            self._melde(f"Ablaufprotokoll: {fehler}", "WARNING")

    def raeume_auf(self) -> None:
        try:
            self.db.execute("DELETE FROM laeufe WHERE zeit < ?", (time.time() - TAGE * 86400,))
            for (skript,) in self.db.execute("SELECT DISTINCT skript FROM laeufe").fetchall():
                for bedingung, grenze in (("befehle > 0", JE_SKRIPT), ("befehle = 0", OHNE_BEFEHL)):
                    self.db.execute(f"""DELETE FROM laeufe WHERE skript = ? AND {bedingung} AND id <= (SELECT id FROM laeufe
                        WHERE skript = ? AND {bedingung} ORDER BY id DESC LIMIT 1 OFFSET ?)""", (skript, skript, grenze))
            self.db.commit()
        except sqlite3.OperationalError as fehler:      # zum Beispiel Platte voll
            self._melde(f"Ablaufprotokoll: {fehler}", "WARNING")

    def ende(self) -> None:
        self.sichern()
        self.db.close()

    def liste(self, skript: str = "", art: str = "", suche: str = "", vor: int = 0, grenze: int = 100) -> dict[str, Any]:
        """Neueste zuerst. art: befehle, fehler oder alles"""
        wo = ["1"]
        werte: list[str | int] = []
        if skript:
            wo.append("skript = ?")
            werte.append(skript)
        if art in ("befehle", "fehler"):
            wo.append(f"{art} > 0")
        if vor:
            wo.append("id < ?")
            werte.append(vor)
        if suche:
            muster = "%" + suche.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            wo.append(r"""(topic LIKE ? ESCAPE '\' OR wert LIKE ? ESCAPE '\' OR anlass LIKE ? ESCAPE '\' OR id IN (
                SELECT lauf FROM schritte WHERE topic LIKE ? ESCAPE '\' OR wert LIKE ? ESCAPE '\' OR text LIKE ? ESCAPE '\'))""")
            werte += [muster] * 6
        zeilen = self.db.execute(f"SELECT * FROM laeufe WHERE {' AND '.join(wo)} ORDER BY id DESC LIMIT ?",
                                 (*werte, grenze + 1)).fetchall()
        laeufe = {z["id"]: {**{k: z[k] for k in ("id", "zeit", "skript", "anlass", "topic", "wert")}, "schritte": []}
                  for z in zeilen[:grenze]}
        for s in self.db.execute(f"SELECT * FROM schritte WHERE lauf IN ({','.join('?' * len(laeufe))}) ORDER BY id",
                                 list(laeufe)):
            laeufe[s["lauf"]]["schritte"].append(
                {**{k: s[k] for k in ("zeit", "art", "topic", "wert", "text")}, "gesendet": bool(s["gesendet"])})
        return {"stand": self.stand, "laeufe": list(laeufe.values()), "mehr": len(zeilen) > grenze}


def _wert(text: str) -> str:
    try:
        daten = json.loads(text or "")
    except ValueError:
        return text or ""
    return json.dumps(schwaerze(daten), ensure_ascii=False) if isinstance(daten, (dict, list)) else text


def als_text(laeufe: list[dict[str, Any]]) -> str:
    """Zum Weitergeben, zum Beispiel an einen KI-Agenten. Älteste zuerst, Zugangsdaten in JSON geschwärzt."""
    aus = ["# Ablaufprotokoll der Skripte", ""]
    for lauf in reversed(laeufe):
        zeit = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(lauf["zeit"]))
        aus.append(f"{zeit} {lauf['skript']}: " + (
            f"{lauf['topic']} = {_wert(lauf['wert'])}" if lauf["topic"] else lauf["anlass"]) + (
            f" ({lauf['anzahl']} Aufrufe, der letzte)" if lauf.get("anzahl", 1) > 1 else ""))
        for s in lauf["schritte"]:
            uhr = time.strftime("%H:%M:%S", time.localtime(s["zeit"]))
            if s["art"] == "sendet":
                was = f"{'sendet' if s['gesendet'] else 'nur zuhören, nicht gesendet:'} {s['topic']} = {_wert(s['wert'])}"
            elif s["art"] == "influx":
                was = f"InfluxDB {s['text']}"
            else:
                was = ("Fehler: " if s["art"] == "fehler" else "") + (s["text"] or "")
            aus.append(f"  {uhr} {was}")
    return "\n".join(aus) + "\n"
