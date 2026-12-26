"""Der Wächter ausfall.py, der außerhalb von RUSH läuft."""
import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from ausfall import Ausfallwaechter, frage, wege
from zentrale.kanaele import KanalFehler

WURZEL = Path(__file__).parents[2]


@pytest.fixture
def w() -> SimpleNamespace:
    s = SimpleNamespace(jetzt=1e9, grund=None, geht=True, versuche=0, mails=[])

    async def sende(betreff: str, text: str) -> bool:
        s.versuche += 1
        if s.geht:
            s.mails.append((betreff, text))
        return s.geht

    async def frage_(_url: str) -> str | None:
        return s.grund
    s.x = Ausfallwaechter("http://rush", 300, sende, frage_, lambda: s.jetzt)

    async def warte(sekunden: int) -> None:
        for _ in range(sekunden // 30):
            s.jetzt += 30
            await s.x.runde()
    s.warte = warte
    return s


async def test_meldet_ausfall_und_rueckkehr_einmal(w: SimpleNamespace) -> None:
    await w.warte(600)
    assert [m[0] for m in w.mails] == ["Der Ausfallwächter läuft"] and "Gerade antwortet RUSH." in w.mails[0][1]
    w.grund = "HTTP 502"
    await w.warte(300)                       # ein Update von RUSH dauert nicht so lange
    assert len(w.mails) == 1
    await w.warte(3600)
    assert [m[0] for m in w.mails[1:]] == ["RUSH antwortet nicht mehr"] and "HTTP 502" in w.mails[1][1]
    w.grund = None
    await w.warte(600)
    assert [m[0] for m in w.mails[2:]] == ["RUSH antwortet wieder"] and "1 Stunde" in w.mails[2][1]


async def test_kurze_aussetzer_zaehlen_nicht_zusammen(w: SimpleNamespace) -> None:
    await w.warte(30)
    for _ in range(5):
        w.grund = "weg"
        await w.warte(240)
        w.grund = None
        await w.warte(30)
    assert len(w.mails) == 1


async def test_zustellung_wird_nachgeholt(w: SimpleNamespace) -> None:
    w.geht, w.grund = False, "weg"
    await w.warte(3600)
    assert 5 <= w.versuche <= 8              # immer seltener, nicht alle 30 s
    w.geht = True
    await w.warte(1800)
    assert [m[0] for m in w.mails] == ["Der Ausfallwächter läuft", "RUSH antwortet nicht mehr"]


@pytest.mark.parametrize("status, inhalt, grund", [
    (200, '{"ok": true}', None), (404, "", "HTTP 404"), (200, "<html>", "Dort antwortet etwas anderes als RUSH")])
async def test_frage(status: int, inhalt: str, grund: str | None) -> None:
    async def antworte(leser: asyncio.StreamReader, schreiber: asyncio.StreamWriter) -> None:
        assert (await leser.readuntil(b"\r\n\r\n")).startswith(b"GET /api/gesund ")
        schreiber.write(f"HTTP/1.1 {status} X\r\nContent-Length: {len(inhalt)}\r\nConnection: close\r\n\r\n{inhalt}".encode())
        await schreiber.drain()
        schreiber.close()
    async with await asyncio.start_server(antworte, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        assert await frage(f"http://127.0.0.1:{port}/") == grund
    assert "ClientConnectorError" in await frage(f"http://127.0.0.1:{port}")


def test_wege_aus_der_umgebung() -> None:
    mail = {"EMAIL_HOST": "smtp.example.org", "EMAIL_NUTZER": "a@example.org", "EMAIL_PASSWORT": "x", "EMAIL_EMPFAENGER": "b@example.org"}
    e = wege(mail)
    assert list(e) == ["email"] and e["email"]["port"] == 587 and e["email"]["absender"] == "a@example.org"
    with pytest.raises(KanalFehler, match="Passwort"):
        wege({**mail, "EMAIL_PASSWORT": ""})
    assert wege({}) == {}


async def test_als_programm() -> None:
    """So wie im Container: ohne Datenordner, die Meldung kommt beim Signal-Container an."""
    gesendet = asyncio.get_running_loop().create_future()

    async def signal(leser: asyncio.StreamReader, schreiber: asyncio.StreamWriter) -> None:
        kopf = (await leser.readuntil(b"\r\n\r\n")).decode()
        laenge = next(int(z.split(":")[1]) for z in kopf.split("\r\n") if z.lower().startswith("content-length"))
        text = (await leser.readexactly(laenge)).decode()
        schreiber.write(b"HTTP/1.1 201 Created\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}")
        await schreiber.drain()
        schreiber.close()
        if not gesendet.done():
            gesendet.set_result(text)
    async with await asyncio.start_server(signal, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        prozess = await asyncio.create_subprocess_exec(sys.executable, WURZEL / "ausfall.py", cwd="/", env={
            "PATH": os.environ["PATH"], "PYTHONDONTWRITEBYTECODE": "1", "RUSH_URL": "http://127.0.0.1:1", "PRAEFIX": "[Haus]",
            "SIGNAL_URL": f"http://127.0.0.1:{port}", "SIGNAL_ABSENDER": "+491701234567", "SIGNAL_EMPFAENGER": "+491711234567"})
        try:
            text = await asyncio.wait_for(gesendet, 30)
            assert "[Haus] Der Ausfallw" in text and "Gerade antwortet RUSH nicht" in text
        finally:
            prozess.kill()
            await prozess.wait()
