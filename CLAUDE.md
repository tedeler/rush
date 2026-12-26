# Regeln für Claude in diesem Repository

Commits auf `main` gehen über das Autoupdate nach bestandenen Tests von selbst live. Entsprechend sorgfältig arbeiten.

- `https://github.com/tedeler/rush` ist öffentlich und enthält RUSH selbst. Dort keine eigenen Skripte, Adressen, Namen
  oder Topics aus einem Haushalt ablegen.
- Eigene Skripte liegen im privaten Repository, dort nur `skripte/` ändern. Alles andere überschreibt die nächste
  Version von RUSH.

## Skripte schreiben

- Ein Skript ist eine Datei `skripte/regeln/<name>.py`: Klasse von `haus.regel.Regel`, am Ende eine Instanz.
  Name nur aus Kleinbuchstaben, Ziffern und `_`.
- Erste Zeile des Docstrings ist der Titel in der Oberfläche, der Rest die Beschreibung.
- Dazu gehört immer ein Test `skripte/tests/test_<name>.py` mit den Fixtures `broker` und `skript`. Die Zeit ist
  simuliert: `await broker.warte(300)`, nie `sleep`.
- Skripte mit der letzten Zeile `# Baukasten: {...}` stammen aus der Oberfläche. Wer sie von Hand ändert, entfernt diese
  Zeile, denn der Baukasten würde die Änderung sonst überschreiben.
- Muster stehen in `zentrale/vorlagen/`, die Befehle (`bei`, `bei_allen`, `wenn`, `gilt`, `nacheinander`, `sende`, `befehl`, `gebuendelt`, `seit`, `influx`, `timer`, `taeglich` ...) in
  `habapp/lib/haus/regel.py`.
- Skripte nutzen nur `haus/...`-Topics. Fehlt eines, zuerst `skripte/tabellen/topics.yml` ergänzen. Ausnahme sind Skripte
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
- Vor dem Commit `python -m pytest -n 4`. Neue Pakete exakt gepinnt in `requirements.txt`.
- Keine Zugangsdaten ins Repository, sie liegen in `data/einstellungen.json`.
- `start.py` und `Dockerfile` wirken erst nach einem neuen Image. Nur ändern, wenn nötig.
