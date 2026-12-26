"""Versionsnummer des aktuellen Commits, 0.01 je Commit. Tabellen aus einem Haushalt, die zentrale/repo.py auslässt, gibt es hier nicht."""
import subprocess

anzahl = subprocess.run(["git", "rev-list", "--count", "HEAD"], check=True, capture_output=True, text=True).stdout
print(f"{int(anzahl) / 100:.2f}")
