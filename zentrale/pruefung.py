"""Führt die Tests einer Version aus, getrennt vom laufenden Betrieb und ohne Zugangsdaten."""
import asyncio
import hashlib
import os
import re
import shutil
import signal
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from zentrale.ablage import DATEN, IMAGE

PYTHON = os.environ.get("ZENTRALE_PYTHON", sys.executable)   # das Python des Images


async def _starte(*befehl: str, cwd: Path, zeitlimit: int, **umgebung: str) -> tuple[int | None, str]:
    prozess = await asyncio.create_subprocess_exec(
        *befehl, cwd=cwd, start_new_session=True, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        env={"PATH": os.environ["PATH"], "HOME": str(DATEN), "LANG": "C.UTF-8", "TZ": os.environ.get("TZ", "UTC"),
             "PYTHONDONTWRITEBYTECODE": "1", **umgebung})
    try:
        aus, _ = await asyncio.wait_for(prozess.communicate(), zeitlimit)
        return prozess.returncode, aus.decode("utf-8", "replace")
    except TimeoutError:
        return None, f"Abgebrochen nach {zeitlimit} Sekunden. Läuft irgendwo eine Endlosschleife?"
    finally:
        try:
            os.killpg(prozess.pid, signal.SIGKILL)   # auch übrig gebliebene Kindprozesse
        except ProcessLookupError:
            pass
        await prozess.wait()


async def python_fuer(ordner: Path) -> str:
    """Python mit den Paketen dieser Version. Legt bei Bedarf eine eigene Umgebung an."""
    pakete = (Path(ordner) / "requirements.txt").read_bytes()
    if pakete == (IMAGE / "requirements.txt").read_bytes():
        return PYTHON
    umgebung = DATEN / "umgebungen" / hashlib.sha256(pakete).hexdigest()[:16]
    if not (umgebung / ".fertig").exists():
        shutil.rmtree(umgebung, ignore_errors=True)
        for befehl in ([PYTHON, "-m", "venv", str(umgebung)],
                       [str(umgebung / "bin/python"), "-m", "pip", "install", "-q", "--no-cache-dir",
                        "--disable-pip-version-check", "-r", str(Path(ordner) / "requirements.txt")]):
            netz = {n: os.environ[n] for n in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "SSL_CERT_FILE")
                    if n in os.environ}
            code, text = await _starte(*befehl, cwd=ordner, zeitlimit=900, **netz)
            if code != 0:
                raise RuntimeError(f"Pakete ließen sich nicht installieren:\n{text[-3000:]}")
        (umgebung / ".fertig").touch()
    return str(umgebung / "bin/python")


async def pruefe(ordner: Path, alles: bool = False) -> dict[str, Any]:
    """alles: auch die Tests des Systems. Sonst nur die der Skripte, das dauert ein bis zwei Sekunden."""
    begonnen = time.monotonic()
    if os.environ.get("ZENTRALE_IM_TEST"):   # der Systemtest testet sich nicht selbst noch einmal
        alles = False
    try:
        python = await python_fuer(ordner)
    except RuntimeError as fehler:
        return {"ok": False, "dauer": time.monotonic() - begonnen, "tests": [], "ausgabe": str(fehler)}
    with tempfile.TemporaryDirectory() as tmp:
        bericht = Path(tmp) / "bericht.xml"
        code, text = await _starte(
            python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short", "--no-header",
            f"--junitxml={bericht}", f"--basetemp={tmp}/t", *(["-n", "4"] if alles else ["tests/skripte", "skripte/tests"]),
            cwd=ordner, zeitlimit=600 if alles else 120)
        tests = lies_bericht(bericht) if bericht.exists() else []
    return {"ok": code == 0, "dauer": round(time.monotonic() - begonnen, 2), "tests": tests,
            "ausgabe": re.sub(r"\x1b\[[0-9;]*m", "", text)[-12000:]}


def lies_bericht(datei: Path) -> list[dict[str, Any]]:
    tests = []
    for fall in ET.parse(datei).iter("testcase"):
        problem = next((k for k in fall if k.tag in ("failure", "error")), None)
        if problem is None and any(k.tag == "skipped" for k in fall):
            continue
        text = (problem.text or problem.get("message") or "") if problem is not None else ""
        # Die letzte Stelle im Skript selbst, sonst die im Test dazu
        stellen = re.findall(r"(skripte/(?:regeln|tests)/(?:[^/\n\":]+/)*\w+\.py)(?::|\", line )(\d+)", text)
        zeile = next((s for s in reversed(stellen) if s[0].startswith("skripte/regeln/")), stellen[-1] if stellen else None)
        wichtig = [z[1:].strip() for z in text.splitlines() if z.startswith("E ")]
        wichtig = [re.sub(r"/\S*/versionen/[0-9a-f]{40}/", "", z) for z in wichtig]
        tests.append({
            "name": fall.get("name"), "ort": fall.get("classname", "").replace(".", "/"),
            "ok": problem is None, "meldung": "\n".join(wichtig[:6]) or text.strip()[-400:],
            "datei": zeile and zeile[0], "zeile": zeile and int(zeile[1])})
    return tests
