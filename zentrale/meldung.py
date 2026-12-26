"""Fehler, die der Nutzer lesen soll. Eigene Datei, weil fast alle anderen sie brauchen."""


class Meldung(Exception):
    """Fehler mit verständlichem Text für die Oberfläche."""

    def __init__(self, text, code=409, **mehr):
        super().__init__(text)
        self.code, self.mehr = code, mehr
