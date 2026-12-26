"""Fehler, die der Nutzer lesen soll. Eigene Datei, weil fast alle anderen sie brauchen."""
from typing import Any


class Meldung(Exception):
    """Fehler mit verständlichem Text für die Oberfläche."""

    def __init__(self, text: str, code: int = 409, **mehr: Any) -> None:
        super().__init__(text)
        self.code, self.mehr = code, mehr
