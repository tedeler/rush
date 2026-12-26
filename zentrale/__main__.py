import asyncio
import signal
import sys

from aiohttp import web

from zentrale.ablage import PORT
from zentrale.ablauf import NEUSTART, Zentrale
from zentrale.web import CODE, baue


async def main() -> int:
    zentrale, ende = Zentrale(), asyncio.Event()
    for zeichen in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(zeichen, ende.set)
    await zentrale.starte()
    app = baue(zentrale)
    laeufer = web.AppRunner(app, access_log=None, shutdown_timeout=3)
    await laeufer.setup()
    await web.TCPSite(laeufer, None, PORT).start()
    if not zentrale.einstellungen["passwort"]:
        print(f"\n{'=' * 60}\n  Einrichtungscode für die Weboberfläche: {app[CODE]}\n{'=' * 60}\n", flush=True)
    await asyncio.wait([asyncio.create_task(ende.wait()), asyncio.create_task(zentrale.neustart.wait())],
                       return_when=asyncio.FIRST_COMPLETED)
    await laeufer.cleanup()
    await zentrale.beende()
    return NEUSTART if zentrale.neustart.is_set() and not ende.is_set() else 0


sys.exit(asyncio.run(main()))
