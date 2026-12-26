#!/usr/bin/env python3
"""Kleiner Wächter außerhalb von RUSH: Meldet per E-Mail oder Signal, wenn RUSH selbst nicht mehr antwortet.

Läuft mit demselben Image in einem eigenen Stack, am besten auf einem anderen Docker-Host. Er braucht weder Daten noch
Zugriff auf Docker. Umgebungsvariablen: RUSH_URL, NACH (Sekunden), PRAEFIX und je Weg die Felder aus den Einstellungen,
zum Beispiel EMAIL_HOST oder SIGNAL_URL. Den fertigen Stack zeigen die Einstellungen unter „Wenn RUSH ausfällt“.
"""
import asyncio
import os
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import aiohttp

from zentrale.ablage import Uhr
from zentrale.benachrichtigung import dauer, mit_praefix, ortszeit
from zentrale.kanaele import KANAELE, KanalFehler, stelle_zu

TAKT = 30
VERSUCH, VERSUCH_MAX = 60, 1800          # Abstand der Versuche, wenn kein Weg geht
FELDER = {"email": ("host", "port", "sicherheit", "nutzer", "passwort", "absender", "empfaenger"),
          "signal": ("url", "absender", "empfaenger")}


async def frage(url: str, zeitlimit: int = 10) -> str | None:
    """Gibt None zurück, wenn RUSH antwortet, sonst den Grund."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=zeitlimit)) as s, \
                s.get(url.rstrip("/") + "/api/gesund") as antwort:
            if antwort.status != 200:
                return f"HTTP {antwort.status}"
            daten = await antwort.json(content_type=None)
            return None if isinstance(daten, dict) and daten.get("ok") is True else "Dort antwortet etwas anderes als RUSH"
    except TimeoutError:
        return f"keine Antwort in {zeitlimit} s"
    except ValueError:
        return "Dort antwortet etwas anderes als RUSH"
    except (aiohttp.ClientError, OSError) as fehler:
        return f"{type(fehler).__name__}: {fehler}"


def wege(umgebung: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    """{Kanal: Einstellung} aus den Umgebungsvariablen, geprüft wie in der Oberfläche"""
    gefunden = {}
    for k, felder in FELDER.items():
        d = {f: umgebung.get(f"{k}_{f}".upper(), "") for f in felder}
        if d[felder[0]]:
            gefunden[k] = KANAELE[k].pruefe(d, {})
    return gefunden


class Ausfallwaechter:
    def __init__(self, url: str, nach: int, sende: Callable[[str, str], Awaitable[bool]],
                 frage: Callable[[str], Awaitable[str | None]] = frage, uhr: Uhr = time.time) -> None:
        """sende(Betreff, Text): True, wenn die Nachricht hinausging"""
        self.url, self.nach, self.sende, self.frage, self.uhr = url, nach, sende, frage, uhr
        self.weg_seit: float | None = None
        self.wartend: list[tuple[str, str]] = []        # (Betreff, Text)
        self.gemeldet = self.begonnen = False
        self._naechster, self._abstand = 0.0, VERSUCH

    async def runde(self) -> None:
        grund, jetzt = await self.frage(self.url), self.uhr()
        if not self.begonnen:            # zeigt auch gleich, dass die Zustellung geht
            self.begonnen = True
            self.wartend.append(("Der Ausfallwächter läuft", f"Er beobachtet {self.url} und meldet sich, wenn RUSH "
                                 f"{dauer(self.nach)} lang nicht antwortet.\n" + (
                                     f"Gerade antwortet RUSH nicht: {grund}" if grund else "Gerade antwortet RUSH.")))
        if grund is None:
            if self.gemeldet and self.weg_seit is not None:
                self.wartend.append(("RUSH antwortet wieder", f"{ortszeit(jetzt):%d.%m. %H:%M} {self.url}\n"
                                     f"Es war seit {dauer(jetzt - self.weg_seit)} nicht erreichbar."))
            self.weg_seit, self.gemeldet = None, False
        else:
            if self.weg_seit is None:
                self.weg_seit = jetzt
                print(f"RUSH antwortet nicht: {grund}", flush=True)
            if not self.gemeldet and jetzt - self.weg_seit >= self.nach:
                self.gemeldet = True
                self.wartend.append(("RUSH antwortet nicht mehr", f"Seit {ortszeit(self.weg_seit):%d.%m. %H:%M} {self.url}\n{grund}\n\n"
                                     "Solange laufen vermutlich weder Skripte noch Überwachung, und RUSH meldet selbst nichts."))
        await self._verschicke(jetzt)

    async def _verschicke(self, jetzt: float) -> None:
        while self.wartend and jetzt >= self._naechster:
            if not await self.sende(*self.wartend[0]):
                self._naechster, self._abstand = jetzt + self._abstand, min(self._abstand * 2, VERSUCH_MAX)
                return
            self.wartend.pop(0)
            self._naechster, self._abstand = 0, VERSUCH


async def main() -> None:
    url, praefix = os.environ.get("RUSH_URL", ""), os.environ.get("PRAEFIX", "RUSH:")
    try:
        ueber, nach = wege(os.environ), int(os.environ.get("NACH") or 300)
    except (KanalFehler, ValueError) as fehler:
        raise SystemExit(str(fehler)) from None
    if not url.startswith(("http://", "https://")) or not ueber:
        raise SystemExit("RUSH_URL und mindestens einen Weg (EMAIL_HOST ... oder SIGNAL_URL ...) setzen")

    async def sende(betreff: str, text: str) -> bool:
        ergebnisse = await asyncio.gather(*(stelle_zu(KANAELE[k], e, mit_praefix(praefix, betreff), text) for k, e in ueber.items()))
        for r, ablauf in ergebnisse:
            print(f"„{betreff}“ {'verschickt' if r['ging'] else 'ging nicht hinaus'}{ablauf}", flush=True)
        return any(r["ging"] for r, _ in ergebnisse)
    w = Ausfallwaechter(url, nach, sende)
    while True:
        await w.runde()
        await asyncio.sleep(TAKT)


if __name__ == "__main__":
    asyncio.run(main())
