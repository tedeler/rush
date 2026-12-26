"""Hält fest, was beim Testen einer Verbindung der Reihe nach geschah, für Oberfläche und Protokoll.

Zugangsdaten kommen darin nie vor: Was als geheim übergeben wurde, wird durch *** ersetzt.
"""
import asyncio
import socket
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from zentrale.ablage import lies_json, schreibe_json

if TYPE_CHECKING:       # ausfall.py läuft allein und braucht den Rest von RUSH nicht
    from zentrale.motor import Protokoll

Schritt = Callable[..., None]        # schritt(text) oder schritt(text, ok)


class Ablauf:
    def __init__(self, *geheim: str | None) -> None:
        self.beginn = time.time()
        self.schritte: list[dict[str, Any]] = []
        self._geheim = sorted({str(g) for g in geheim if g}, key=len, reverse=True)

    def sauber(self, text: str) -> str:
        for g in self._geheim:
            text = text.replace(g, "***")
        return text

    def schritt(self, text: str, ok: bool = True) -> None:
        self.schritte.append({"text": self.sauber(str(text)), "ok": ok, "nach": round(time.time() - self.beginn, 1)})

    def ergebnis(self, grund: str | None, **mehr: Any) -> dict[str, Any]:
        """grund: None, wenn alles ging"""
        return {"zeit": self.beginn, "grund": grund and self.sauber(grund), "ablauf": self.schritte, **mehr}

    def als_text(self) -> str:
        return "".join(f"\n  {s['nach']:.1f} s  {'' if s['ok'] else 'FEHLER: '}{s['text']}" for s in self.schritte)


async def loese_auf(host: str | None, port: int | None, schritt: Schritt) -> None:
    """Nur zur Auskunft. Ob die Verbindung geht, zeigt erst der eigentliche Versuch."""
    try:
        funde = await asyncio.wait_for(
            asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM), 8)
    except (OSError, UnicodeError, TimeoutError):
        schritt(f"Zu {host} gibt es keine Adresse im Netz", False)
        return
    adressen = ", ".join(dict.fromkeys(str(f[4][0]) for f in funde))
    schritt(f"Ziel {host}, Port {port}" + ("" if adressen == host else f" ({adressen})"))


class Verbindungstests:
    """Merkt sich je Verbindung den letzten Test und schreibt ihn ins Protokoll."""

    def __init__(self, datei: Path, protokoll: "Protokoll") -> None:
        self.datei, self.protokoll = datei, protokoll
        try:
            self.letzte = lies_json(datei)
        except ValueError:
            self.letzte = {}

    async def laufe(self, schluessel: str, name: str, pruefung: Callable[[Schritt], Awaitable[str | None]],
                    *geheim: str | None) -> dict[str, Any]:
        """pruefung(schritt) gibt None zurück oder den Grund, warum es nicht geht."""
        ablauf = Ablauf(*geheim)
        if grund := await pruefung(ablauf.schritt):
            ablauf.schritt(grund, False)
        ergebnis = self.letzte[schluessel] = ablauf.ergebnis(grund)
        self.protokoll.dazu("WARNING" if grund else "INFO", "verbindung",
                            f"Test {name}: {'fehlgeschlagen' if grund else 'in Ordnung'}{ablauf.als_text()}")
        self._sichere()
        return ergebnis

    def vergiss(self, schluessel: str) -> None:
        if self.letzte.pop(schluessel, None):
            self._sichere()

    def _sichere(self) -> None:
        try:
            schreibe_json(self.datei, self.letzte)
        except OSError as fehler:
            self.protokoll.dazu("WARNING", "verbindung", f"{self.datei.name} lässt sich nicht speichern: {fehler}")
