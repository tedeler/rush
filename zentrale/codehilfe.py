"""Hilfe beim Schreiben im Editor. Die Analyse läuft in einem eigenen Prozess, der bei Bedarf startet und wieder endet."""
import asyncio
import json
import os
import sys

from zentrale.ablage import DATEN, WURZEL

ZEITLIMIT = 20          # beim ersten Mal liest Jedi HABApp ein, das dauert auf kleinen Rechnern
RUHE = 600              # so lange ohne Anfrage, dann endet der Prozess und gibt seinen Speicher frei


class Codehilfe:
    def __init__(self, melde):
        self._melde, self._prozess, self._uhr = melde, None, None
        self._schloss = asyncio.Lock()

    async def frage(self, art, **anfrage):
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

    async def _stelle(self, anfrage):
        if self._prozess is None or self._prozess.returncode is not None:
            cache = DATEN / "codehilfe"
            cache.mkdir(exist_ok=True)
            self._prozess = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "zentrale.codeanalyse", cwd=WURZEL, limit=16 * 1024 * 1024,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                env={"PATH": os.environ["PATH"], "HOME": str(DATEN), "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
                     "PYTHONPATH": f"{WURZEL}:{WURZEL / 'habapp/lib'}", "CODEHILFE_CACHE": str(cache)})
        self._prozess.stdin.write(json.dumps(anfrage).encode() + b"\n")
        await self._prozess.stdin.drain()
        zeile = await self._prozess.stdout.readline()
        if not zeile:
            raise OSError("beendet")
        return json.loads(zeile)

    def _ruhe(self):
        if self._prozess and self._prozess.returncode is None:
            self._prozess.kill()

    async def _stoppe(self):
        if self._prozess:
            self._ruhe()
            await self._prozess.wait()
            self._prozess = None

    async def beende(self):
        if self._uhr:
            self._uhr.cancel()
        await self._stoppe()
