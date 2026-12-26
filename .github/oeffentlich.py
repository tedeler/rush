"""Dieses Repository ist öffentlich: Es enthält nur das Programm, nichts aus einem Haushalt."""
import re
import subprocess
import sys
from pathlib import Path

from ruamel.yaml import YAML

ERLAUBT = {"skripte/regeln/.gitkeep", "skripte/tests/.gitkeep", "skripte/tabellen/dienste.yml", "skripte/tabellen/topics.yml"}
# Private Adressen außer dem Beispielnetz 192.168.1.x, dazu Namen aus Heimnetzen
PRIVAT = re.compile(r"\b(?:192\.168\.(?!1\.)\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
                    r"|[\w-]+\.(?:myhome|fritz\.box)|[\w-]+\.home\.[\w-]+\.[a-z]{2,})\b")

dateien = subprocess.run(["git", "ls-files", "-z"], check=True, capture_output=True, text=True).stdout.split("\0")[:-1]
funde = [f"{d}: Eigene Skripte gehören ins private Repository" for d in dateien if d.startswith("skripte/") and d not in ERLAUBT]
for tabelle in ("dienste", "topics"):
    if any((YAML(typ="safe").load(Path(f"skripte/tabellen/{tabelle}.yml").read_text("utf-8")) or {}).values()):
        funde.append(f"skripte/tabellen/{tabelle}.yml: Die Tabelle muss hier leer bleiben")
for datei in dateien:
    try:
        zeilen = Path(datei).read_text("utf-8").splitlines()
    except UnicodeDecodeError:
        continue
    funde += [f"{datei}:{nr}: Adresse aus einem Heimnetz" for nr, zeile in enumerate(zeilen, 1) if PRIVAT.search(zeile)]
sys.exit("\n".join(funde) or 0)
