# RUSH – Regeln und Skripte fürs Haus

Python-Skripte für die Hausautomation über MQTT, mit Weboberfläche. Ersatz für Node-RED und Monit, Home Assistant bleibt.

- **Skripte** im Browser schreiben, testen und schalten. Darunter arbeitet [HABApp](https://habapp.readthedocs.io).
- **Topics** ansehen und uneinheitliche Topics und Formate nach `haus/...` übersetzen.
- **Überwachung** von Geräten und Diensten, Störungen erscheinen auch in Home Assistant.
- **Versionen**: Jede Änderung ist ein Git-Commit und lässt sich wiederherstellen.
- **Autoupdate** für RUSH und eigene Skripte aus GitHub und Gitea, nur nach bestandenen Tests und mit automatischem
  Rückweg.

## In Dockge starten

1. „+ Compose“, als Namen `rush` eintragen und den Inhalt von [compose.yaml](compose.yaml) einfügen.
2. Bei `Host(...)` die eigene Adresse eintragen. Vorausgesetzt ist Traefik im Docker-Netz `proxy`.
3. „Deploy“ klicken. Im Terminal darunter steht der Einrichtungscode.
4. Die Adresse öffnen, Code eingeben, Passwort festlegen. Den Rest zeigt die Übersicht unter „Nächste Schritte“.

Läuft Node-RED noch, zuerst in den Einstellungen „Nur zuhören“ einschalten: Dann laufen die Skripte mit, senden aber
nichts.

Die Daten liegen neben der compose.yaml in `data` und gehören dem Benutzer aus `PUID` und `PGID`.

## Neue Versionen von RUSH

RUSH sieht alle fünf Minuten in diesem Repository nach. Eine neue Version wird zuerst in einem getrennten Ordner
getestet und dann gestartet. Kommt sie nicht hoch, läuft von selbst wieder die vorige. Eigene Skripte und Tabellen
bleiben unverändert, und hierher überträgt RUSH nichts.

Nur `start.py` und `Dockerfile` stecken fest im Image. Ändern sie sich, bittet die Übersicht darum, den Stack in Dockge
zu aktualisieren.

Für ein eigenes Repository als Quelle die Umgebungsvariable `RUSH_QUELLE` setzen, leer schaltet die Suche ab.

## Eigene Skripte in GitHub und Gitea

Je ein leeres, **privates** Repository anlegen und in den Einstellungen mit Adresse und Token eintragen. Beide bleiben
auf gleichem Stand. Der Ablauf bei jedem Abgleich:

1. Neue Commits holen und mit eigenen Änderungen zusammenführen. Bei Widersprüchen fragt die Oberfläche.
2. In einem getrennten Ordner testen. Bei roten Tests läuft der alte Stand weiter.
3. Live schalten. Nur die geänderten Skripte laden neu, Timer anderer Skripte laufen weiter.
4. Den geprüften Stand an die Server übertragen.

## Versionsnummer

Version 0.01 ist der erste Commit, jeder weitere zählt 0.01 hoch. Übersprungene Nummern gehören zu zusammengeführten
oder abgelehnten Commits.

## Sichern und wiederherstellen

Skripte und Verlauf liegen in den Git-Servern. Zugangsdaten liegen nur in `data/einstellungen.json` und kommen nie ins
Git, also `data` mitsichern. Nach einer Neuinstallation genügt es, den Git-Server wieder einzutragen: ein frisches
RUSH übernimmt den Stand von dort.

Passwort vergessen: In `data/einstellungen.json` den Wert von `passwort` auf `null` setzen und den Container neu
starten. Im Protokoll steht dann ein neuer Einrichtungscode.

## Aufbau

| Pfad | Inhalt |
|---|---|
| `skripte/` | eigene Skripte, ihre Tests und die Tabellen |
| `zentrale/` | Weboberfläche, Versionen, Autoupdate |
| `habapp/` | Konfiguration und gemeinsamer Code der Skripte |
| `tests/` | Tests für Tabellen, System und Vorlagen |
| `start.py` | startet alles und holt bei Problemen die vorige Version zurück |

Alle Tests von Hand: `python -m pytest -n 4`
