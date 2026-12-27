"""Die Dokumentation der Befehle für Skripte, zu sehen unter „Skripte“, „Doku“.

Aufrufe und Beschreibungen stammen aus haus/regel.py, genau wie die Hilfe im Editor. Hier stehen nur Reihenfolge, Erklärungen
und Beispiele. tests/system/test_doku.py prüft, dass kein Befehl fehlt und jedes Beispiel läuft.
"""
import ast
import re
from collections.abc import Collection
from typing import Any

from zentrale.codeanalyse import REGEL, WURZEL, befehle

SZENE = WURZEL / "zentrale/vorlagen/szene.py"
TEST = WURZEL / "zentrale/vorlagen/test_licht_nach_bewegung.py"

# Schritt für Schritt durch die Vorlage: (womit die erste Zeile des Schritts beginnt, Erklärung). Jeder reicht bis zum nächsten.
SCHRITTE = [
    ("from haus.regel", "Jedes Skript beginnt mit diesem Import. `Regel` bringt alle Befehle mit, die hier stehen. `Wert` ist der Typ "
                        "für alles, was in einer Nachricht stehen kann."),
    ("SZENE =", "Topics und Sollwerte stehen oben als Konstanten. So lässt sich das Skript anpassen, ohne den Ablauf anzufassen."),
    ("class Szene", "Ein Skript ist eine Klasse von `Regel`. RUSH ruft `start()` einmal auf, wenn es das Skript lädt. Dort steht nur, "
                    "worauf es reagiert."),
    ("for topic in GERAETE", "`merke` behält den letzten Wert jedes Geräts, damit `gilt` ihn später vergleichen kann."),
    ("self.bei(", "`bei` ruft `pruefe` bei jeder Nachricht des Geräts auf. `gebuendelt` wartet, bis eine Sekunde lang nichts mehr kam: Ein "
                  "Rollladen meldet während der Fahrt viele Werte, geprüft wird nur einmal am Ende. Jedes Gerät hat hier sein eigenes "
                  "Bündel. `self.pruefe` steht ohne Klammern, denn aufgerufen wird es erst später."),
    ("self.wenn(", "`wenn` reagiert nur auf Nachrichten, die passen, hier auf ON. Einen gespeicherten Befehl, den der Broker beim "
                   "Verbinden wiederholt, übergeht es. So stellt ein Neustart die Szene nicht ungewollt her."),
    ("def pruefe", "Funktionen für `bei` und `wenn` bekommen den Wert der Nachricht. Der Unterstrich in `_wert` sagt: Er wird hier nicht "
                   "gebraucht, denn es zählen alle Geräte zusammen."),
    ("stimmt =", "`gilt` vergleicht den letzten bekannten Wert mit dem Sollwert. Ist von einem Gerät noch keiner bekannt, ist das "
                 "Ergebnis `False`, und die Szene gilt als nicht erfüllt."),
    ("self.sende(SZENE", "Das ist ein Zustand, kein Befehl. Deshalb `behalten=True`: Der Broker merkt sich den Wert, und wer später "
                         "dazukommt, sieht ihn sofort. `nur_aenderung=True` sendet nur, wenn sich ON oder OFF wirklich ändert."),
    ("def stelle_her", "Läuft, wenn ON an das Topic mit `/set` kommt. Geschaltet wird nur, was abweicht. Befehle an Geräte gehen immer "
                       "ohne `behalten` hinaus, sonst wiederholt sie der Broker nach jedem Neustart. Ob das Gerät reagiert hat, prüft "
                       "`sende` nicht, das macht `befehl`."),
    ("Szene()", "Die letzte Zeile legt das Skript an. Ohne sie passiert nichts."),
]

# (Titel, Einleitung, Tabelle oder None, {Befehl: Beispiel, der Inhalt der Klasse})
GRUPPEN = [
    ("Auf Nachrichten reagieren", "Diese Befehle gehören in `start()`. Der Unterschied zwischen den ersten dreien:", [
        ["", "bei", "bei_aenderung", "wenn"],
        ["Löst aus bei", "jeder Nachricht", "einem anderen Wert als zuvor", "jeder Nachricht, die passt"],
        ["Derselbe Wert noch einmal", "ja", "nein", "ja, mit einmal=True nein"],
        ["Gespeicherter Wert beim Verbinden", "ja", "ja", "nein"],
        ["Feld aus einer JSON-Nachricht", "nein", "nein", "ja, mit feld"]], {
        "start": '''
def start(self) -> None:
    self.zaehler = 0      # eigene Werte merkt sich das Skript mit self., bis es neu lädt
    self.bei("haus/flur/klingel", self.geklingelt)

def geklingelt(self, wert: Wert) -> None:
    self.zaehler += 1
    self.log.info("Klingel meldet %s, zum %s. Mal", wert, self.zaehler)      # steht im Protokoll
''',
        "bei": '''
def start(self) -> None:
    self.bei("haus/bad/luftfeuchte", self.gemessen)

def gemessen(self, wert: float) -> None:
    self.sende("haus/bad/feucht", "ON" if wert > 65 else "OFF", behalten=True, nur_aenderung=True)
''',
        "bei_aenderung": '''
def start(self) -> None:
    self.bei_aenderung("haus/haustuer/schloss", self.anders)

def anders(self, wert: Wert) -> None:
    self.log.info("Das Schloss meldet jetzt %s", wert)
''',
        "wenn": '''
def start(self) -> None:
    self.wenn("haus/flur/bewegung", self.licht_an, gleich="ON")
    # Aus einer JSON-Nachricht, und nur beim Überschreiten statt bei jedem Messwert darüber
    self.wenn("haus/keller/klima", self.warnen, feld="AM2301.Humidity", groesser=70, einmal=True)

def licht_an(self, wert: Wert) -> None:
    self.sende("haus/flur/licht/set", "ON")

def warnen(self, wert: float) -> None:
    self.log.warning("Luftfeuchte im Keller: %s %%", wert)
''',
        "bei_allen": '''
def start(self) -> None:
    self.bei_allen("haus/+/fenster", self.fenster)      # + steht für genau einen Teil, # am Ende für alles dahinter

def fenster(self, topic: str, wert: Wert) -> None:
    raum = topic.split("/")[1]
    self.log.info("Fenster %s: %s", raum, wert)
''',
        "gebuendelt": '''
def start(self) -> None:
    # Erst wenn 5 Sekunden Ruhe ist, bei ständigen Meldungen spätestens nach einer Minute
    self.bei("haus/wohnzimmer/rollladen", self.gebuendelt(5, self.steht, spaetestens=60))

def steht(self, wert: Wert) -> None:
    self.log.info("Der Rollladen steht bei %s", wert)
'''}),
    ("Werte prüfen", "Beim Empfang wird aus „21.5“ eine Zahl, aus „true“ der Wert `True` und aus JSON ein `dict`. ON und OFF bleiben Text. "
     "`gilt` und `wenn` vergleichen mit `gleich`, `ungleich`, `groesser` und `kleiner`. Mehrere zusammen müssen alle zutreffen. "
     "Groß- und Kleinschreibung sind egal, und „21,5 °C“ zählt als Zahl.", None, {
        "merke": '''
def start(self) -> None:
    self.merke("haus/garten/helligkeit")      # ab jetzt kennt gilt() den letzten Wert
    self.wenn("haus/garten/bewegung", self.licht_an, gleich="ON")

def licht_an(self, wert: Wert) -> None:
    if self.gilt("haus/garten/helligkeit", kleiner=20):
        self.sende("haus/garten/licht/set", "ON")
''',
        "gilt": '''
def start(self) -> None:
    self.merke("haus/bad/temperatur")
    self.merke("haus/bad/fenster")
    self.alle(300, self.pruefe)

def pruefe(self) -> None:
    if self.gilt("haus/bad/temperatur", groesser=5, kleiner=19) and self.gilt("haus/bad/fenster", gleich="OFF"):
        self.sende("haus/bad/heizung/set", 21)
''',
        "seit": '''
def start(self) -> None:
    self.merke("haus/bad/fenster")
    self.alle(60, self.pruefe)

def pruefe(self) -> None:
    lange = self.gilt("haus/bad/fenster", gleich="ON") and self.seit("haus/bad/fenster") > 15 * 60
    self.sende("haus/bad/fenster/lange_offen", "ON" if lange else "OFF", behalten=True, nur_aenderung=True)
''',
        "uhrzeit_zwischen": '''
def start(self) -> None:
    self.wenn("haus/flur/bewegung", self.licht_an, gleich="ON")

def licht_an(self, wert: Wert) -> None:
    if self.uhrzeit_zwischen("sonnenuntergang-30", "06:00"):
        self.sende("haus/flur/licht/set", "ON")
''',
        "tag_ist": '''
def start(self) -> None:
    self.taeglich("21:00", self.erinnere)

def erinnere(self) -> None:
    if self.tag_ist("arbeitstag", in_tagen=1):      # ist morgen Arbeitstag?
        self.sende("haus/flur/anzeige/set", "Wecker stellen")
'''}),
    ("Senden", "Werte liegen unter `haus/raum/größe` und werden behalten. "
     "Befehle gehen an dasselbe Topic mit `/set` und werden nie behalten.",
     None, {
        "sende": '''
def start(self) -> None:
    self.bei("haus/keller/temperatur", self.gemessen)

def gemessen(self, wert: float) -> None:
    self.sende("haus/keller/zu_kalt", "ON" if wert < 8 else "OFF", behalten=True, nur_aenderung=True)      # ein Wert
    if wert < 5:
        self.sende("haus/keller/heizung/set", "ON")      # ein Befehl
''',
        "befehl": '''
def start(self) -> None:
    self.merke("haus/kueche/herd")
    self.taeglich("23:00", self.aus)

def aus(self) -> None:
    self.befehl("haus/kueche/herd/set", "OFF", bestaetigung="haus/kueche/herd", bei_fehler=self.melde)

def melde(self) -> None:
    self.sende("haus/kueche/herd/meldung", "reagiert nicht", behalten=True)
'''}),
    ("Zeit und Pausen", "Nie `time.sleep` benutzen, denn das hält alle Skripte an.", None, {
        "timer": '''
def start(self) -> None:
    self.nachlauf = self.timer(5 * 60, self.licht_aus)
    self.wenn("haus/flur/bewegung", self.bewegt, gleich="ON")

def bewegt(self, wert: Wert) -> None:
    self.sende("haus/flur/licht/set", "ON")
    self.nachlauf.starte()      # jede neue Bewegung verlängert

def licht_aus(self) -> None:
    self.sende("haus/flur/licht/set", "OFF")
''',
        "nacheinander": '''
def start(self) -> None:
    self.wenn("haus/flur/klingel", self.blinke, gleich="ON")

def blinke(self, wert: Wert) -> None:
    self.nacheinander(self.an, 2, self.aus, 1, self.an, 2, self.aus)

def an(self) -> None:
    self.sende("haus/wohnzimmer/lampe/set", "ON")

def aus(self) -> None:
    self.sende("haus/wohnzimmer/lampe/set", "OFF")
''',
        "alle": '''
def start(self) -> None:
    self.alle(3600, self.melde)

def melde(self) -> None:
    self.sende("haus/skripte/lebenszeichen", "ON")
''',
        "taeglich": '''
def start(self) -> None:
    self.taeglich("06:30", self.hoch, nur="arbeitstag")
    self.taeglich("08:30", self.hoch, nur="frei")      # Wochenende und Feiertage, das Bundesland steht in den Einstellungen

def hoch(self) -> None:
    self.sende("haus/wohnzimmer/rollladen/set", 100)
''',
        "bei_sonnenaufgang": '''
def start(self) -> None:
    self.bei_sonnenaufgang(self.licht_aus)

def licht_aus(self) -> None:
    self.sende("haus/garten/licht/set", "OFF")
''',
        "bei_sonnenuntergang": '''
def start(self) -> None:
    self.bei_sonnenuntergang(self.runter, versatz=-30 * 60)      # eine halbe Stunde vorher

def runter(self) -> None:
    self.sende("haus/wohnzimmer/rollladen/set", 0)
'''}),
    ("Datenpunkte und Geräte", "Ein Datenpunkt weiß, auf welchem Topic ein Gerät seinen Wert meldet und welche Nachricht es zum Schalten "
     "braucht. Angelegt und bestätigt werden Datenpunkte unter „Szenen“, „Datenpunkte“.", None, {
        "lies": '''
def start(self) -> None:
    self.lies("stehlampe")      # einmal in start(), damit der Wert von Anfang an bekannt ist
    self.taeglich("23:30", self.pruefe)

def pruefe(self) -> None:
    if self.lies("stehlampe") == "ON":
        self.log.info("Die Stehlampe ist noch an")
''',
        "setze": '''
def start(self) -> None:
    self.bei_sonnenuntergang(self.abend)

def abend(self) -> None:
    self.setze("stehlampe", "ON", bei_fehler=self.melde)

def melde(self) -> None:
    self.sende("haus/wohnzimmer/stehlampe/meldung", "reagiert nicht", behalten=True)
''',
        "erkenne": '''
def start(self) -> None:
    self.erkenne(self.geraet)

def geraet(self, topic: str, wert: Wert) -> Geraet | None:      # dazu oben: from haus.regel import Geraet, Regel, Wert
    teile = topic.split("/")
    if len(teile) != 3 or teile[0] != "beispiel" or teile[2] != "level":
        return None
    return Geraet(titel=f"Rollladen {teile[1]}", geraeteart="rollladen", lesen=topic, setzen=f"{topic}/set",
                  min=0, max=100, toleranz=2, einheit="%")
'''}),
    ("Messwerte speichern", "Die Datenbank steht in den Einstellungen unter „InfluxDB“.", None, {
        "influx": '''
def start(self) -> None:
    self.bei_allen("haus/+/temperatur", self.schreibe)

def schreibe(self, topic: str, wert: Wert) -> None:
    self.influx("Klima", {"raum": topic.split("/")[1]}, {"Temperatur": wert})
'''}),
]

# Was ein Test benutzt, siehe conftest.py
TESTEN = [
    ['skript("name.py")', "Lädt das Skript wie im Betrieb."],
    ["await broker.empfange(topic, wert)", "Eine Nachricht kommt an. Mit `gespeichert=True` wiederholt der Broker einen alten Wert."],
    ["await broker.warte(300)", "Lässt 300 Sekunden vergehen, ohne wirklich zu warten."],
    ["broker.werte(topic)", "Alle Werte, die an dieses Topic gesendet wurden, der Reihe nach."],
    ["broker.gesendet", "Alles Gesendete als Liste von (topic, wert)."],
    ["influx", "Was das Skript nach InfluxDB schreibt, als Liste von (Messung, Tags, Felder)."],
    ["geraete()", "Was `erkenne` gefunden hat, nach Titel."],
    ['ohne("taeglich")', "Schaltet Befehle ab, damit der Test nicht von der Uhrzeit abhängt."],
    ['@pytest.mark.beginn("2026-05-14 05:00")', "Über dem Test: Er beginnt zu dieser Zeit statt jetzt, für Arbeitstage und Feiertage. "
     "Dazu oben `import pytest`. In Tests zählen nur die bundesweiten Feiertage."],
]


def absaetze(text: str, namen: Collection[str]) -> list[dict[str, Any]]:
    """[{parameter, text}]: Beginnt eine Zeile mit oder ein Satz „name: “, beschreibt das diesen Parameter.

    Umbrüche zählen sonst nicht."""
    liste: list[dict[str, Any]] = []
    text = re.sub(r"(?<=[.!?]) (?=(?:\w+, )*(\w+): )", lambda m: "\n" if m[1] in namen else " ", text)
    for block in re.split(r"\n\s*\n", text.strip()):
        neu = True
        for zeile in block.split("\n"):
            fund = re.match(r"(\w+(?:=\w+)?(?:, \w+)*): (.*)", zeile.strip())
            if fund and {n.split("=")[0] for n in fund[1].split(", ")} <= set(namen):
                liste.append({"parameter": fund[1], "text": fund[2]})
            elif neu:
                liste.append({"parameter": None, "text": zeile.strip()})
            else:
                liste[-1]["text"] += " " + zeile.strip()
            neu = False
    return liste


def schritte() -> list[dict[str, str]]:
    """[{code, text}], die Vorlage ab dem Import in Stücken"""
    zeilen = SZENE.read_text("utf-8").rstrip().split("\n")
    anfang = [next(i for i, z in enumerate(zeilen) if z.strip().startswith(beginn)) for beginn, _ in SCHRITTE]
    for nr, i in enumerate(anfang):       # ein Kommentar darüber gehört dazu
        while zeilen[i - 1].startswith("#"):
            i -= 1
        anfang[nr] = i
    return [{"code": "\n".join(zeilen[von:bis]).strip("\n"), "text": text}
            for von, bis, (_, text) in zip(anfang, [*anfang[1:], len(zeilen)], SCHRITTE, strict=True)]


def _geraet() -> list[dict[str, Any]]:
    """Beschreibung von Geraet, das erkenne zurückgibt"""
    baum = ast.parse(REGEL.with_name("tabellen.py").read_text("utf-8"))
    klasse = next(k for k in baum.body if isinstance(k, ast.ClassDef) and k.name == "Geraet")
    init = next(k for k in klasse.body if isinstance(k, ast.FunctionDef) and k.name == "__init__")
    return absaetze(ast.get_docstring(klasse) or "", {a.arg for a in init.args.args})


def alles() -> dict[str, Any]:
    def befehl(name: str, beispiel: str) -> dict[str, Any]:
        b = befehle()[name]
        return {"name": name, "aufruf": b.signatur.removeprefix(name), "text": absaetze(b.doku, b.namen), "beispiel": beispiel.strip("\n"),
                **({"dazu": {"titel": "Geraet(...)", "text": _geraet()}} if name == "erkenne" else {})}
    return {"schritte": schritte(), "testen": {"tabelle": TESTEN, "beispiel": TEST.read_text("utf-8").replace("SKRIPT.py", "flurlicht.py")},
            "gruppen": [{"titel": titel, "text": text, "tabelle": tabelle, "befehle": [befehl(*x) for x in beispiele.items()]}
                        for titel, text, tabelle, beispiele in GRUPPEN]}
