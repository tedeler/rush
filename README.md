# RUSH – Regeln und Skripte fürs Haus

Python-Skripte für die Hausautomation über MQTT, mit Weboberfläche. Ersatz für Node-RED und Monit, Home Assistant bleibt.

- **Skripte** im Browser schreiben, als Zip hochladen, testen und schalten, auf Wunsch in Ordnern, auch verschachtelt. Darunter arbeitet [HABApp](https://habapp.readthedocs.io).
- **Doku** aller Befehle für Skripte mit Beispielen, unter „Skripte“, „Doku“.
- **Befehle mit Bestätigung**: `self.befehl(...)` prüft, ob das Gerät reagiert hat, und versucht es sonst noch einmal.
- **Zeitpläne** nach Uhrzeit und Sonnenstand, auf Wunsch nur an Arbeitstagen, am Wochenende oder an Feiertagen des eigenen Bundeslands.
- **Ablaufprotokoll**: Wann welches Skript mit welchem Wert ausgelöst wurde und was es wohin gesendet hat, 30 Tage zurück.
- **Szenen** speichern, wie mehrere Geräte stehen, und stellen es auf Knopfdruck, per MQTT oder aus einem Skript wieder her.
- **Laufzeit**: Speicher, CPU, Nachrichten und Aufrufe über den letzten Tag, dazu je Skript alle Auslöser und Timer mit Anzahl,
  Dauer und nächstem Lauf.
- **Topics** ansehen und uneinheitliche Topics und Formate nach `haus/...` übersetzen (im Menü „⋯“).
- **Live-Ansicht** aller Nachrichten. Das Kontextmenü einer Nachricht macht sie zum Auslöser, zur Bedingung oder zur Aktion,
  der Baukasten daneben setzt daraus ein Skript mit Test zusammen.
- **Statistik** über Topics, Formate und uneinheitliche Schreibweisen, auch zum Herunterladen oder als Text für einen KI-Agenten.
- **InfluxDB 2**: Skripte schreiben Messwerte mit `self.influx(...)`, auch in mehrere Datenbanken (`ziel="neu"`). Fällt die Datenbank aus, warten die Werte auf
  der Platte und werden nachgetragen.
- **Überwachung** von Geräten, Diensten und Grenzwerten, unabhängig von den Skripten. Störungen erscheinen auch in Home Assistant.
- **Hosts und Container**: Festplatte, Arbeitsspeicher, Prozessor und der Zustand der Docker-Container auf jedem Host.
- **Benachrichtigung** per E-Mail oder Signal, wenn etwas Aufmerksamkeit braucht.
- **Versionen**: Das Programm trägt die Nummer aus diesem Repository, der Wechsel auf eine andere Version geht mit einem Klick.
  Skripte, Szenen, Datenpunkte, Topics und Überwachung haben einen eigenen Verlauf und lassen sich einzeln wiederherstellen.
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

RUSH sieht alle fünf Minuten in diesem Repository nach. Es übernimmt nur Versionen mit einem Tag wie `v0.36`, und den
vergibt GitHub erst nach bestandenen Prüfungen. Eine neue Version wird zuerst in einem getrennten Ordner
getestet und dann gestartet. Kommt sie nicht hoch, läuft von selbst wieder die vorige. Eigene Skripte und Tabellen
bleiben unverändert, und hierher überträgt RUSH nichts.

Nur `start.py` und `Dockerfile` stecken fest im Image. Ändern sie sich, bittet die Übersicht darum, den Stack in Dockge
zu aktualisieren.

Für ein eigenes Repository als Quelle die Umgebungsvariable `RUSH_QUELLE` setzen, leer schaltet die Suche ab. Gibt es dort keine
Tags, die mit `v` beginnen, zählt der neueste Stand von `main`.

## Eigene Skripte in GitHub und Gitea

Je ein leeres, **privates** Repository anlegen und in den Einstellungen mit Adresse und Token eintragen. Beide bleiben
auf gleichem Stand. Dort liegt nur `skripte/` und eine kurze Anleitung, das Programm kommt immer von hier. Repositorys aus der
Zeit davor enthalten es noch: RUSH entfernt es dort mit einem weiteren Commit, die Geschichte bleibt erhalten.

Der Ablauf bei jedem Abgleich:

1. Neue Commits holen und mit eigenen Änderungen zusammenführen. Bei Widersprüchen fragt die Oberfläche.
2. In einem getrennten Ordner testen. Bei roten Tests läuft der alte Stand weiter.
3. Live schalten. Nur die geänderten Skripte laden neu, Timer anderer Skripte laufen weiter.
4. Den geprüften Stand an die Server übertragen.

Die Ordner aus der Oberfläche sind echte Verzeichnisse unter `skripte/regeln/` und lassen sich auch dort anlegen. Ein Skript
heißt überall nach seiner Datei, deshalb gibt es jeden Dateinamen nur einmal, auch in verschiedenen Ordnern. Beim Verschieben
läuft es ohne Unterbrechung weiter und behält Test, Ablauf und Schalter. Die Tests liegen alle in `skripte/tests/`.

## Skripte im Editor schreiben

Der Editor schlägt beim Tippen vor, was an dieser Stelle passt: die Befehle von RUSH mit ihrer Beschreibung, eigene
Funktionen, die Topics vom Broker und aus den Tabellen mit ihrem letzten Wert und die Felder einer JSON-Nachricht.
Tab oder Enter übernimmt, Strg+Leertaste öffnet die Vorschläge von Hand. In den Klammern eines Aufrufs stehen seine Parameter,
beim Zeigen mit der Maus erscheint die Beschreibung, über einem Topic die letzte Nachricht. Fehler sind sofort
unterstrichen, auch solche, die nur hier welche sind: ein vertippter Befehl, eine Funktion mit der falschen Zahl von
Werten oder ein Topic, das es nicht gibt. Alles davon läuft auf dem eigenen Server, nichts geht ins Internet.

Jede Funktion nennt ihre Typen: `def neu(self, wert: float) -> None`. Daran erkennt der Editor, was hinter einem Punkt möglich
ist. `Wert` aus `haus.regel` steht für alles, was in einer Nachricht stehen kann. Fehlen Typen, unterstreicht der Editor die Stelle
gelb, und „Typen im Skript ergänzen“ trägt ein, was sich sicher sagen lässt. Skripte ohne Typen laufen trotzdem weiter.

Der Knopf „Doku“ öffnet alle Befehle mit Beispielen und eine Erklärung der Vorlage „Szene als Skript“ Schritt für Schritt.
Aufrufe und Beschreibungen kommen wie die Hilfe im Editor aus den Docstrings in `habapp/lib/haus/regel.py`, Beispiele aus
`zentrale/doku.py`.

### KI-Hilfe

Unter Einstellungen, KI-Hilfe lässt sich ein eigener API-Schlüssel von Anthropic eintragen. Dann beantwortet „KI fragen“ im
Editor Fragen zum Skript und schlägt Änderungen vor, die erst als Entwurf im Editor landen. Hinaus gehen nur die Frage, das
Skript und sein Test. Texte, Topics, eigene Namen und Kommentare ersetzt RUSH vorher durch Platzhalter, Messwerte und
Einstellungen bleiben immer hier. Vor jedem Senden zeigt RUSH den ganzen Text. Der Schlüssel liegt nur in
`data/einstellungen.json`.

## Datenpunkte und Szenen

Ein Datenpunkt sagt, was eine Nachricht bedeutet: auf welchem Topic ein Wert steht, wie er gesetzt wird, seine Art, Einheit
und Grenzen. RUSH erkennt viele davon an Home Assistant Discovery, Homie, CCU-Jack, Shelly und Tasmota und schlägt sie unter
„Szenen“, „Datenpunkte“ vor. Benutzt wird nur, was dort bestätigt ist. Skripte lesen und setzen sie mit
`self.lies("stehlampe")` und `self.setze("stehlampe", "ON")`.

Gleichartige Geräte beschreibt eine Regel mit regulärem Ausdruck: lesen `quelle/([^/]+)/level`, setzen `quelle/\1/level/set`.
Ein Topic als Beispiel genügt, den Rest füllt RUSH aus. Die Treffer stehen immer darunter, ebenso Tipps, wenn etwas nicht zu dem passt,
was die Geräte melden. Mit eigenem Schlüssel hilft auch hier die KI, Namen in Topics und Messwerte gehen dabei nicht hinaus. Was später dazukommt, erscheint als Vorschlag und rutscht nicht von selbst in eine Szene.
Für Geräte aus FHEM zum Beispiel: lesen `/fhem/(LMP_[^/]+)/state`, setzen `/fhem/\1/set`, Senden für An `on` und für Aus `off`. Meldet
ein Gerät erst `set_on` und dann `on`, wartet RUSH auf das `on`.
Für Sonderfälle beschreibt ein Skript die Gruppe in Python, mit Test und Versionen wie jedes andere: `self.erkenne(funktion)` fragt
die Funktion zu jedem Topic, und die gibt `Geraet(...)` zurück. Die Vorlage „Gerätegruppe“ zeigt, wie es geht.

Am schnellsten geht es aus der Live-Ansicht: „Gerät für Szenen“ im Menü einer Nachricht füllt alles aus, auf Wunsch auch die Regel für
alle gleichartigen Geräte. War noch kein Befehl zu sehen, das Gerät vorher einmal schalten.

Eine Szene speichert den Zustand ausgewählter Datenpunkte, auf Wunsch von allen Rollläden oder Lampen auf einmal:

| Topic | Bedeutung |
|---|---|
| `haus/szene/<name>` | `ON`, solange alles so steht, sonst `OFF` |
| `haus/szene/<name>/set` | `ON` stellt die Szene her und schaltet nur, was abweicht. `OFF` stellt auf Wunsch den Zustand davor her, aber nur bei dem, was seitdem niemand verstellt hat |

Schlösser, Alarmanlagen und Ähnliches schaltet eine Szene nur, wenn das beim Speichern ausdrücklich erlaubt wurde, und beim
Ausschalten nie. Unter `victron/` sendet RUSH nichts.

## Überwachung und Neustart des Brokers

Geräte, Dienste und Topic-Gruppen überwacht RUSH in einem anderen Prozess als dem der Skripte. Reagieren die Skripte 60
Sekunden lang nicht mehr, beendet RUSH sie, startet sie neu und meldet, in welchem Skript und welcher Zeile sie standen.
Messwerte für InfluxDB, die noch im Speicher waren, kommen vorher auf die Platte. Ein einzelnes hängendes Skript, das die
anderen nicht aufhält, fällt so nicht auf.

Eine Topic-Gruppe wie `shelly/status/#` gilt als gestört, wenn darunter zu lange nichts ankommt. Auf Wunsch startet RUSH
dann den Broker neu, ebenso wenn er eine Minute lang nicht erreichbar ist. Hilft das nicht, folgt der nächste Versuch
nach 10 Minuten, dann nach 20, 40 und so weiter, höchstens alle 6 Stunden.

Dafür läuft auf dem Docker-Host des Brokers ein kleiner Helfer (`neustart.py`, gleiches Image). Er kann nur diesen einen
Container neu starten. Den fertigen Stack mit Schlüssel zeigen die Einstellungen unter „Neustart des Brokers“.

„Alarme zurücksetzen“ blendet auf der Seite „Überwachung“ vergangene Alarme aus. Was gerade gestört ist, bleibt stehen, und
Mails, Tagesbericht und Home Assistant ändern sich dadurch nicht.

### Zertifikate

Bei Diensten mit `https://` sieht RUSH alle sechs Stunden nach, wann das Zertifikat abläuft. 14 Tage vorher gibt es eine
Warnung, ab 3 Tagen vorher ist es kritisch, bei Zertifikaten mit kurzer Laufzeit entsprechend später. Selbst erstellte Zertifikate
und solche einer eigenen Stelle, etwa von Proxmox, bleiben außen vor. Je Dienst lässt es sich abschalten.

### Grenzwerte

Ein Grenzwert meldet, wenn ein Messwert zu hoch oder zu niedrig ist, zum Beispiel eine leere Batterie, eine volle Festplatte
oder eine zu warme Gefriertruhe. Er gilt für jedes Topic am Broker, bei JSON für ein Feld darin, mit `+` und `#` auch für viele
Topics auf einmal. Es gibt zwei Stufen: Kritisches kommt sofort als Nachricht, eine Warnung steht im Tagesbericht. Mit einer
Wartezeit zählen kurze Ausreißer nicht, mit einem Abstand für den Rückweg springt ein Wert an der Grenze nicht hin und her.

### Hosts und Container

Auf jedem Docker-Host läuft dafür ein kleiner Helfer (`host.py`, gleiches Image). Er schickt alle 30 Sekunden Prozessor,
Arbeitsspeicher, Festplatten und Container als JSON an `haus/host/<name>`, der Host erscheint in RUSH von selbst. Den fertigen Stack
zeigen die Einstellungen unter „Hosts und Container“, nur das Passwort des Brokers fehlt darin.

| | Warnung | Kritisch |
|---|---|---|
| Festplatte | über 85 % | über 95 % |
| Arbeitsspeicher | über 90 % | über 97 % |
| Prozessor | 15 Minuten über 95 % | |
| Container | | 5 Minuten aus, 3 Neustarts in 10 Minuten oder 2 Minuten `unhealthy` |
| Host | | 3 Minuten keine Werte |

Ein Container, der schon aus war, als der Host dazukam, gibt keinen Alarm, ebenso eine Aufgabe, die ohne Fehler fertig wurde, und
ein gelöschter Container. „Kein Alarm“ nimmt einzelne Container aus. In Home Assistant hat jeder Host einen Problem-Sensor.

Der Helfer fragt Docker nur ab, öffnet keinen Port und nimmt keine Befehle an. Der Zugang zum Docker-Socket selbst erlaubt
trotzdem mehr, auch wenn er nur zum Lesen eingehängt wäre.

### Stummschalten und Wartung

Über „⋯“ neben einem Eintrag bleibt er für eine Stunde bis zu einer Woche stumm, „Alles stummschalten“ gilt für die ganze
Überwachung. Was regelmäßig ausfällt, etwa während der nächtlichen Sicherung, bekommt unten auf der Seite eine Wartung mit
Uhrzeit und Wochentagen. In dieser Zeit kommt keine Nachricht, und RUSH startet wegen einer stummen Gruppe auch nicht den
Broker neu. Ist danach immer noch etwas gestört, kommt die Meldung dann. Die Seite „Überwachung“ und Home Assistant zeigen
weiterhin den wahren Zustand. Fehler in Skripten und eine getrennte Verbindung zum Broker meldet RUSH trotzdem.

### Abhängigkeiten

Fällt der Router aus, ist alles dahinter auch weg. Trägt man bei den Einträgen unter „Hängt ab von“ den Router ein, kommt
nur eine Meldung statt vieler. Das geht über mehrere Stufen. Merkt RUSH den Ausfall bei einem abhängigen Eintrag zuerst, wartet
es die nächste Prüfung des Routers ab, höchstens zehn Minuten. Ist der Router wieder da, haben die anderen fünf Minuten Zeit,
Geräte so lange, wie sie sonst schweigen dürfen. Was dann noch fehlt, wird gemeldet.

## Benachrichtigung

Per E-Mail oder Signal meldet RUSH sofort

- jeden Fehler (`ERROR`) aus dem Protokoll. Mehrere kurz nacheinander kommen in einer Nachricht, derselbe Fehler
  höchstens alle sechs Stunden.
- jeden Ausfall eines Geräts, eines Dienstes oder einer Topic-Gruppe und jeden Grenzwert, der kritisch ist. Für jeden Eintrag
  lässt sich das abschalten. Bei einer Gruppe mit „Dann den Broker neu starten“ kommt die Nachricht erst, wenn auch nach dem
  Neustart nichts ankommt. Fällt etwas immer wieder aus, kommt die nächste Nachricht frühestens nach einer halben Stunde.

Einmal am Tag, von Haus aus um 8:00 Uhr, kommt ein Bericht mit dem Zustand von RUSH, seinen Skripten, Diensten und Geräten,
dazu alle Fehler und Warnungen seit dem letzten Bericht. Als E-Mail ist er gestaltet, auch für dunkle Darstellung und
schmale Bildschirme, der reine Text liegt immer bei. Geht gerade kein Weg, versucht RUSH es weiter. Das Präfix am Anfang
jeder Nachricht ist frei wählbar.

Jeder Versand steht mit allen Schritten und den Antworten des Servers in den Einstellungen unter „Letzte Nachrichten“ und im
Protokoll unter „System“. „Übergeben“ heißt, dass der Postausgangsserver die Mail angenommen hat. Ob sie ankommt, weiß nur
der Mailanbieter.

Für Signal läuft zusätzlich ein Container mit
[signal-cli-rest-api](https://github.com/bbernhard/signal-cli-rest-api) im selben Docker-Netz.

### Wenn RUSH selbst ausfällt

Dann kann es nichts mehr melden. Das übernimmt ein zweiter, kleiner Container (`ausfall.py`, gleiches Image): Er fragt RUSH
alle 30 Sekunden und schreibt eine Mail oder Signal-Nachricht, wenn fünf Minuten lang keine Antwort kommt, und noch eine, wenn
RUSH wieder da ist. Den fertigen Stack zeigen die Einstellungen unter „Wenn RUSH ausfällt“, nur das Mailpasswort fehlt darin.

Er gehört auf einen anderen Docker-Host. Auf demselben bemerkt er einen Ausfall des ganzen Hosts nicht. Fallen Strom,
Internet oder der Mailanbieter aus, kommt nichts an. In Home Assistant wird außerdem der Sensor „HABApp läuft“ nach drei
Minuten „nicht verfügbar“, wenn die Skripte stehen.

## Versionsnummer

Version 0.01 ist der erste Commit, jeder weitere zählt 0.01 hoch. Übersprungene Nummern gehören zu zusammengeführten
oder abgelehnten Commits.

Dieses Repository zählt genauso. Hat ein Commit auf `main` alle Prüfungen bestanden, bekommt er einen Git-Tag wie `v0.36`,
und das Image `ghcr.io/tedeler/rush` gibt es zusätzlich unter `0.36`. Fehlt eine Nummer, war die Prüfung rot oder der Stand
ist älter als die Tags. Die Nummer in der Oberfläche ist meist höher, weil dort auch jede Änderung an den eigenen Skripten
zählt.

Das Autoupdate richtet sich nach diesen Tags und prüft jeden Stand zusätzlich selbst.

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
| `werkzeuge/` | baut CodeMirror für den Editor neu: `npm ci && npm run baue` in `werkzeuge/codemirror` |
| `neustart.py` | Helfer, der auf einem anderen Host den Broker neu startet |
| `host.py` | Helfer, der auf jedem Docker-Host Festplatten, Speicher und Container meldet |
| `ausfall.py` | Wächter, der auf einem anderen Host meldet, wenn RUSH ausfällt |
| `start.py` | startet alles und holt bei Problemen die vorige Version zurück |

## Entwickeln

```sh
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
playwright install chromium       # für die Tests der Weboberfläche
sudo apt install mosquitto        # für die Tests am echten Broker, sonst werden sie übersprungen
ruff check .
mypy
python -m pytest -n 4
```

Änderungen kommen über einen Branch und einen Pull Request nach `main`. Dort prüft GitHub Actions in drei Schritten:

| Job | prüft |
|---|---|
| `code` | Python mit Ruff und mypy (Typen sind Pflicht), JavaScript auf Syntaxfehler, keine Daten aus einem Haushalt |
| `oberflaeche` | Weboberfläche in einem echten Browser, dazu Empfangen, Senden, Skripte und Szenen an einem echten Broker (Mosquitto) |
| `image` | Image bauen, alle Tests darin, Start, InfluxDB, Autoupdate und Neustart des Brokers |

Was auf `main` landet und diese Prüfungen besteht, übernimmt jedes RUSH mit eingeschaltetem Autoupdate innerhalb von Minuten,
sobald es die Tests selbst noch einmal bestanden hat. Wer in Dockge einen bestimmten Stand festhält, schaltet zusätzlich
das Autoupdate in den Einstellungen aus.

## Credits

Einige Ideen stammen aus [she – smart home engine](https://github.com/hobbyquaker/she) von Sebastian Raff
([hobbyquaker](https://github.com/hobbyquaker)), GPL-3.0: Befehle mit Bestätigung, gebündelte Meldungen, das Alter eines
Werts, Senden nur bei Änderung, Zeitfenster mit Sonnenstand, Ordner für Skripte, die Seite Laufzeit und Szenen, die sich als
Topic speichern, prüfen und wiederherstellen lassen. Sie sind hier neu geschrieben, Code aus she ist nicht enthalten. Die
Weboberfläche nennt alle Projekte unter „Credits“.
