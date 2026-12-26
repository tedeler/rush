"""Versionsnummer des aktuellen Commits, gezählt wie in zentrale/repo.py: 0.01 je Commit."""
import subprocess

anzahl = subprocess.run(["git", "rev-list", "--count", "HEAD"], check=True, capture_output=True, text=True).stdout
print(f"{int(anzahl) / 100:.2f}")
