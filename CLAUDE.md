# Regeln für Claude in diesem Repository

Commits auf `main` gehen über das Autoupdate nach bestandenen Tests von selbst live. Entsprechend sorgfältig arbeiten.

## Git

- Für RUSH selbst nie direkt auf `main` arbeiten: Branch anlegen, Pull Request öffnen, CI abwarten. Zusammenführen heißt
  live schalten, das entscheidet der Mensch.
- Nach `main` ausschließlich per Squash, nie per Merge-Commit oder Rebase (`merge_method=squash`). So ist jeder Pull Request
  ein Commit und genau eine Version.
- Ein Pull Request behandelt ein Thema. Sein Titel sagt auf Deutsch, was sich für den Nutzer ändert, denn er wird zur
  Commit-Nachricht und erscheint in RUSH unter „Versionen“.
- Tags wie `v0.36` vergibt die CI nach grünen Prüfungen. Nie von Hand setzen, verschieben oder löschen.
- Ein Fehler bekommt zuerst einen Test, der ihn zeigt, dann die Korrektur.
- Schlägt eine Prüfung fehl, die Ursache beheben. Tests nicht abschalten oder aufweichen.
- Zurück geht es mit einem Revert als Pull Request, nie mit Force-Push auf `main`.
- Im privaten Repository mit den eigenen Skripten geht es ohne Pull Request: RUSH prüft dort jeden Commit selbst.

## Repositorys

- `https://github.com/tedeler/rush` ist öffentlich und enthält RUSH selbst. Dort keine eigenen Skripte, Adressen, Namen
  oder Topics aus einem Haushalt ablegen.
- Eigene Skripte liegen im privaten Repository, dort nur `skripte/` ändern. Das Programm liegt dort nicht. Wie man vor dem
  Übertragen testet, steht in `zentrale/vorlagen/eigenes.md`.

## Skripte schreiben

- Ein Skript ist eine Datei `skripte/regeln/<name>.py`: Klasse von `haus.regel.Regel`, am Ende eine Instanz.
  Name nur aus Kleinbuchstaben, Ziffern und `_`.
- Zusammengehörige Skripte dürfen in Ordnern liegen: `skripte/regeln/<Ordner>/<name>.py`, auch verschachtelt. Der Dateiname
  bleibt über alle Ordner hinweg eindeutig, Tests liegen immer direkt in `skripte/tests/` und laden mit `skript("<name>.py")`.
- Erste Zeile des Docstrings ist der Titel in der Oberfläche, der Rest die Beschreibung.
- Typen gehören dazu: `def start(self) -> None:`, `def neu(self, wert: float) -> None:`. Kann alles kommen, heißt der Typ `Wert`
  (`from haus.regel import Regel, Wert`).
- Dazu gehört immer ein Test `skripte/tests/test_<name>.py` mit den Fixtures `broker` und `skript`. Die Zeit ist
  simuliert: `await broker.warte(300)`, nie `sleep`. Für Arbeitstage und Feiertage legt `@pytest.mark.beginn("2026-05-14 05:00")`
  den Beginn fest.
- Skripte mit der letzten Zeile `# Baukasten: {...}` stammen aus der Oberfläche. Wer sie von Hand ändert, entfernt diese
  Zeile, denn der Baukasten würde die Änderung sonst überschreiben.
- Muster stehen in `zentrale/vorlagen/`, die Befehle (`bei`, `bei_allen`, `wenn`, `gilt`, `nacheinander`, `sende`, `befehl`, `gebuendelt`, `seit`, `tag_ist`, `influx`, `timer`, `taeglich` ...) in
  `habapp/lib/haus/regel.py`. Ein neuer Befehl braucht dort einen Docstring und in `zentrale/doku.py` ein Beispiel.
- Geräte mit einem Datenpunkt in `skripte/tabellen/datenpunkte.yml` liest und setzt ein Skript mit `self.lies(name)` und
  `self.setze(name, wert)`. Neue Datenpunkte und Szenen (`szenen.yml`) bestätigt der Mensch, sie werden nicht geraten.
- Gerätegruppen beschreibt ein Skript mit `self.erkenne(funktion)` und `Geraet(...)`, der Test prüft sie mit der Fixture `geraete`
  (Vorlage `geraetegruppe.py`). Sie ergeben Vorschläge, keine fertigen Datenpunkte.
- Skripte nutzen sonst nur `haus/...`-Topics. Fehlt eines, zuerst `skripte/tabellen/topics.yml` ergänzen. Ausnahme sind Skripte
  aus dem Baukasten.

- Der Ablauf (Auslöser, Werte, gesendete Befehle) wird von selbst mitgeschrieben, wenn das Skript die Befehle von `Regel`
  nutzt. Deshalb nie `self.mqtt.publish` oder `self.listen_event` direkt aufrufen.

## Topics

- `haus/<raum>/<größe>` für Werte (retained), `haus/<raum>/<gerät>/set` für Befehle (nicht retained).
- Zahlen ohne Einheit mit Punkt, Schalter `ON`/`OFF`.
- Jede Zeile unter `werte` braucht echte Nachrichten als `beispiele`. Rohwerte nie erfinden.
- HABApp wandelt beim Empfang um: `"21.5"` wird float, `"true"` bool, JSON dict.

## Allgemein

- Deutsch in Texten, Namen und Kommentaren.
- Typen sind Pflicht: jeder Parameter, jedes Ergebnis und jeder leere Wert (`self.an: bool | None = None`). Ruff (`ANN`) und mypy
  prüfen das in der CI, auch in den Tests. Ausgenommen ist nur noch `start.py`. `# type: ignore` nur mit Fehlercode und Grund.
- Vor dem Commit `ruff check .`, `mypy` und `python -m pytest -n 4`. Neue Pakete exakt gepinnt in `requirements.txt`, reine
  Entwicklungswerkzeuge in `requirements-dev.txt`.
- Änderungen an `zentrale/static/` deckt `tests/oberflaeche/` im echten Browser ab. Ohne Playwright wird das übersprungen.
- Keine Zugangsdaten ins Repository, sie liegen in `data/einstellungen.json`.
- `start.py` und `Dockerfile` wirken erst nach einem neuen Image. Nur ändern, wenn nötig.
