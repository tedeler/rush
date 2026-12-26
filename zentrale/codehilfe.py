"""Hilfe beim Schreiben im Editor. Die Analyse läuft in einem eigenen Prozess, der bei Bedarf startet und wieder endet."""
import asyncio
import json
import os
import sys
from typing import Any

from zentrale.ablage import DATEN, WURZEL, Melder

ZEITLIMIT = 20          # beim ersten Mal liest Jedi HABApp ein, das dauert auf kleinen Rechnern
RUHE = 600              # so lange ohne Anfrage, dann endet der Prozess und gibt seinen Speicher frei


class Codehilfe:
    def __init__(self, melde: Melder) -> None:
        self._melde = melde
        self._prozess: asyncio.subprocess.Process | None = None
        self._uhr: asyncio.TimerHandle | None = None
        self._schloss = asyncio.Lock()

    async def frage(self, art: str, **anfrage: Any) -> dict[str, Any]:
        """Antwort der Analyse oder {}, wenn sie nichts weiß. Ein Fehler hier darf beim Tippen nie stören."""
        async with self._schloss:
            if self._uhr:
                self._uhr.cancel()
            try:
                antwort = await asyncio.wait_for(self._stelle({"art": art, **anfrage}), ZEITLIMIT)
            except (TimeoutError, OSError, ValueError) as fehler:
                self._melde(f"Hilfe im Editor neu gestartet ({art}): {type(fehler).__name__}", "WARNING")
                await self._stoppe()
                return {}
            except asyncio.CancelledError:       # die Antwort käme sonst bei der nächsten Frage an
                await self._stoppe()
                raise
            self._uhr = asyncio.get_running_loop().call_later(RUHE, self._ruhe)
            return {} if "fehler" in antwort else antwort

    async def _stelle(self, anfrage: dict[str, Any]) -> dict[str, Any]:
        if self._prozess is None or self._prozess.returncode is not None:
            cache = DATEN / "codehilfe"
            cache.mkdir(exist_ok=True)
            self._prozess = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "zentrale.codeanalyse", cwd=WURZEL, limit=16 * 1024 * 1024,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                env={"PATH": os.environ["PATH"], "HOME": str(DATEN), "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
                     "PYTHONPATH": f"{WURZEL}:{WURZEL / 'habapp/lib'}", "CODEHILFE_CACHE": str(cache)})
        ein, aus = self._prozess.stdin, self._prozess.stdout
        assert ein and aus
        ein.write(json.dumps(anfrage).encode() + b"\n")
        await ein.drain()
        zeile = await aus.readline()
        if not zeile:
            raise OSError("beendet")
        antwort: dict[str, Any] = json.loads(zeile)
        return antwort

    def _ruhe(self) -> None:
        if self._prozess and self._prozess.returncode is None:
            self._prozess.kill()

    async def _stoppe(self) -> None:
        if self._prozess:
            self._ruhe()
            await self._prozess.wait()
            self._prozess = None

    async def beende(self) -> None:
        if self._uhr:
            self._uhr.cancel()
        await self._stoppe()
