"""Liest und prüft die YAML-Tabellen. Fehler in einer Tabelle fallen damit im Test auf, nicht im Betrieb."""
import inspect
import os
import re
from collections.abc import Callable, Collection, Iterable
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from haus import datenpunkte as dp
from haus.datenpunkte import Eintrag, Punkte
from haus.wandeln import TYPEN, Wert, Zahl, feld_lesen

ORDNER = Path(os.environ.get("HAUS_TABELLEN") or Path(__file__).resolve().parents[3] / "skripte/tabellen")
PREFIX = "haus/"
SCHACHTEL = re.compile(r"\((?:[^()\\]|\\.)*(?<!\\)[+*](?:[^()\\]|\\.)*\)[+*{]")      # (a+)+ rechnet an manchen Topics ewig
VERWEIS = re.compile(r"\\(?:(\d+)|g<(\w+)>)")
KENNUNG = re.compile(r"[a-z][a-z0-9_]{0,60}")
WOCHENTAGE = ("mo", "di", "mi", "do", "fr", "sa", "so")
ARTEN = ("dienst", "gruppe", "geraet", "grenzwert", "host")       # was sich überwachen lässt, als Anfang von dienst/gitea
NUR_LESEN = ("victron/",)       # Bridges, über die RUSH nie etwas setzt
MUSTERFELDER = {"titel", "feld", "vorlage", "an", "aus", "meldet_an", "meldet_aus", "einheit", "min", "max", "toleranz", "heikel",
                "geraeteart", "faktor", "versatz"}
EIGENE = ("haus/szene/", "haus/ueberwachung/")       # veröffentlicht RUSH selbst


class TabellenFehler(ValueError):
    """feld: welche Angabe nicht stimmt, damit die Oberfläche sie markieren kann"""

    def __init__(self, text: str, feld: str | None = None) -> None:
        super().__init__(text)
        self.feld = feld


def _lesen(datei: Path) -> Any:
    return YAML(typ="safe").load(Path(datei).read_text("utf-8")) or {}


def _lesen_falls_da(datei: Path) -> Eintrag:
    """Datenpunkte und Szenen legt erst die Oberfläche an."""
    daten = _lesen(datei) if Path(datei).exists() else {}
    if not isinstance(daten, dict):
        raise TabellenFehler(f"{Path(datei).name}: hier werden Felder erwartet")
    return daten


def _liste(daten: Eintrag, name: str) -> list[Any]:
    liste = daten.get(name) or []
    if not isinstance(liste, list):
        raise TabellenFehler(f"{name}: hier wird eine Liste erwartet")
    return liste


def _pruefe_felder(eintrag: Any, pflicht: set[str], erlaubt: set[str], wo: str) -> None:
    if not isinstance(eintrag, dict):
        raise TabellenFehler(f"{wo}: kein Eintrag aus Feldern")
    if fehlt := pflicht - eintrag.keys():
        raise TabellenFehler(f"{wo}: es fehlt {', '.join(sorted(fehlt))}")
    if fremd := eintrag.keys() - pflicht - erlaubt:
        raise TabellenFehler(f"{wo}: unbekannt {', '.join(sorted(map(str, fremd)))}")


def _pruefe_topic(topic: Any, wo: str) -> None:
    if not isinstance(topic, str) or not topic or "#" in topic or "+" in topic:
        raise TabellenFehler(f"{wo}: '{topic}' ist kein einzelnes Topic (keine Platzhalter # oder +)")


def _pruefe_dauer(wert: Any, wo: str) -> None:
    if isinstance(wert, bool) or not isinstance(wert, (int, float)) or wert <= 0:
        raise TabellenFehler(f"{wo}: '{wert}' ist keine positive Anzahl Sekunden")


def _pruefe_sofort(eintrag: Eintrag, wo: str) -> None:
    if not isinstance(eintrag.get("sofort", True), bool):
        raise TabellenFehler(f"{wo}: sofort ist true oder false")


def wandle(eintrag: Eintrag, roh: Wert) -> Zahl | str:
    if "feld" in eintrag:
        roh = feld_lesen(roh, eintrag["feld"])
    return TYPEN[eintrag["typ"]](roh, **eintrag.get("optionen", {}))


def topics(datei: Path = ORDNER / "topics.yml") -> tuple[list[Eintrag], list[Eintrag]]:
    daten = _lesen(datei)
    _pruefe_felder(daten, set(), {"werte", "befehle"}, "topics.yml")
    werte, befehle, ziele = _liste(daten, "werte"), _liste(daten, "befehle"), set()
    for e in werte:
        wo = f"werte → {e.get('nach') if isinstance(e, dict) else e}"
        _pruefe_felder(e, {"von", "nach", "typ", "beispiele"}, {"feld", "optionen", "stumm_nach", "sofort", "haengt_ab"}, wo)
        _pruefe_sofort(e, wo)
        if "haengt_ab" in e:
            _pruefe_pfade(e["haengt_ab"], wo, "haengt_ab")
        _pruefe_topic(e["von"], wo)
        _pruefe_topic(e["nach"], wo)
        if not e["nach"].startswith(PREFIX) or e["von"].startswith(PREFIX):
            raise TabellenFehler(f"{wo}: nur 'nach' beginnt mit {PREFIX}, 'von' nicht")
        if e["nach"] in ziele:
            raise TabellenFehler(f"{wo}: Ziel kommt doppelt vor")
        ziele.add(e["nach"])
        if e["typ"] not in TYPEN:
            raise TabellenFehler(f"{wo}: Typ '{e['typ']}' gibt es nicht ({', '.join(TYPEN)})")
        moeglich = set(inspect.signature(TYPEN[e["typ"]]).parameters) - {"roh"}
        _pruefe_felder(e.get("optionen", {}), set(), moeglich, f"{wo}, optionen")
        if "stumm_nach" in e:
            _pruefe_dauer(e["stumm_nach"], wo)
        if not isinstance(e["beispiele"], list) or not e["beispiele"]:
            raise TabellenFehler(f"{wo}: mindestens ein Beispiel angeben")
        for b in e["beispiele"]:
            _pruefe_felder(b, {"roh", "wert"}, set(), f"{wo}, beispiele")
    quellen = set()
    for e in befehle:
        wo = f"befehle → {e.get('von') if isinstance(e, dict) else e}"
        _pruefe_felder(e, {"von", "nach"}, {"werte"}, wo)
        _pruefe_topic(e["von"], wo)
        _pruefe_topic(e["nach"], wo)
        if not (e["von"].startswith(PREFIX) and e["von"].endswith("/set")) or e["nach"].startswith(PREFIX):
            raise TabellenFehler(f"{wo}: 'von' hat die Form {PREFIX}.../set, 'nach' ist das Topic des Geräts")
        if e["von"] in quellen:
            raise TabellenFehler(f"{wo}: Befehl kommt doppelt vor")
        quellen.add(e["von"])
        if "werte" in e and not isinstance(e["werte"], dict):
            raise TabellenFehler(f"{wo}: 'werte' ordnet jedem Wert eine Nachricht zu")
    return werte, befehle


def _pruefe_name(name: Any, namen: set[str], wo: str) -> None:
    if not isinstance(name, str) or not name.replace("_", "").replace("-", "").isalnum():
        raise TabellenFehler(f"{wo}: Name nur aus Buchstaben, Ziffern, - und _")
    if name in namen:
        raise TabellenFehler(f"{wo}: Name kommt doppelt vor")
    namen.add(name)


def _pruefe_gruppen(liste: list[Any]) -> None:
    """Gruppen überwacht zentrale/waechter.py, denn das muss auch ohne Broker laufen."""
    namen: set[str] = set()
    for g in liste:
        wo = f"gruppen → {g.get('name') if isinstance(g, dict) else g}"
        _pruefe_felder(g, {"name", "topic", "stumm_nach"}, {"neustart", "sofort", "haengt_ab"}, wo)
        _pruefe_sofort(g, wo)
        _pruefe_name(g["name"], namen, wo)
        _pruefe_topicfilter(g["topic"], wo)
        _pruefe_dauer(g["stumm_nach"], wo)
        if not isinstance(g.get("neustart", False), bool):
            raise TabellenFehler(f"{wo}: neustart ist true oder false")


def hosts(datei: Path = ORDNER / "dienste.yml") -> dict[str, list[str]]:
    """{Host: Container, die keinen Alarm geben}. Die Hosts selbst meldet ihr Helfer, siehe host.py."""
    ohne: dict[str, list[str]] = {}
    for e in _liste(_lesen(datei), "hosts"):
        wo = f"hosts → {e.get('name') if isinstance(e, dict) else e}"
        _pruefe_felder(e, {"name", "ohne"}, set(), wo)
        _pruefe_name(e["name"], set(ohne), wo)
        if not isinstance(e["ohne"], list) or not all(isinstance(c, str) and c for c in e["ohne"]):
            raise TabellenFehler(f"{wo}: ohne ist eine Liste von Containern")
        ohne[e["name"]] = e["ohne"]
    return ohne


def _pruefe_topicfilter(topic: Any, wo: str) -> None:
    teile = topic.split("/") if isinstance(topic, str) and topic else ["##"]
    if any("#" in t and (t != "#" or i < len(teile) - 1) or "+" in t and t != "+" for i, t in enumerate(teile)):
        raise TabellenFehler(f"{wo}: '{topic}' ist kein gültiges Topic. # steht nur am Ende")


def _pruefe_grenzwerte(liste: list[Any]) -> None:
    """Prüft zentrale/grenzwerte.py. Verletzt ist eine Grenze erst über oder unter ihr, nicht genau auf ihr."""
    namen: set[str] = set()
    grenzen = ("kritisch_unter", "warnung_unter", "warnung_ueber", "kritisch_ueber")
    for g in liste:
        wo = f"grenzwerte → {g.get('name') if isinstance(g, dict) else g}"
        _pruefe_felder(g, {"name", "topic"}, {"feld", "einheit", "abstand", "dauer", "sofort", "haengt_ab", *grenzen}, wo)
        _pruefe_sofort(g, wo)
        _pruefe_name(g["name"], namen, wo)
        _pruefe_topicfilter(g["topic"], wo)
        for feld in (*grenzen, "abstand"):
            if feld in g and (isinstance(g[feld], bool) or not isinstance(g[feld], (int, float))):
                raise TabellenFehler(f"{wo}: {feld} ist eine Zahl", feld)
        werte = [g[feld] for feld in grenzen if feld in g]
        if not werte:
            raise TabellenFehler(f"{wo}: mindestens eine Grenze angeben")
        if werte != sorted(werte) or any(g[f"{a}_unter"] == g.get(f"{b}_ueber") for a in ("warnung", "kritisch")
                                         for b in ("warnung", "kritisch") if f"{a}_unter" in g):
            raise TabellenFehler(f"{wo}: Die Grenzen passen nicht zusammen. Kritisch liegt weiter außen als Warnung, "
                                 "unter liegt tiefer als über")
        if g.get("abstand", 0) < 0:
            raise TabellenFehler(f"{wo}: abstand ist nicht negativ", "abstand")
        for feld in ("feld", "einheit"):
            if feld in g and (not isinstance(g[feld], str) or not g[feld]):
                raise TabellenFehler(f"{wo}: {feld} ist ein Text", feld)
        if "dauer" in g:
            _pruefe_dauer(g["dauer"], wo)


def _pruefe_pfade(liste: Any, wo: str, feld: str) -> None:
    if not isinstance(liste, list) or not liste or not all(
            isinstance(p, str) and p.partition("/")[0] in ARTEN and p.partition("/")[2] for p in liste):
        raise TabellenFehler(f"{wo}: {feld} ist eine Liste wie [dienst/gitea, geraet/bad/temperatur]. Möglich sind {', '.join(ARTEN)}")


def _pruefe_verweise(pfade: Any, bekannt: Collection[str], wo: str, feld: str) -> None:
    _pruefe_pfade(pfade, wo, feld)
    # Geräte stehen in topics.yml und lassen sich hier nicht nachsehen
    if fehlt := [p for p in pfade if p.startswith(("dienst/", "gruppe/", "grenzwert/")) and p not in bekannt]:
        raise TabellenFehler(f"{wo}: {fehlt[0]} gibt es nicht")


def _ueberwachtes(daten: Eintrag) -> dict[str, Eintrag]:
    return {f"{art}/{e.get('name')}": e for art, name in (("dienst", "dienste"), ("gruppe", "gruppen"), ("grenzwert", "grenzwerte"))
            for e in _liste(daten, name) if isinstance(e, dict)}


def _pruefe_abhaengigkeiten(daten: Eintrag) -> None:
    alle = _ueberwachtes(daten)
    for pfad, e in alle.items():
        if "haengt_ab" in e:
            _pruefe_verweise(e["haengt_ab"], alle, pfad, "haengt_ab")
    for pfad in alle:
        if pfad in vorfahren(pfad, lambda p: alle.get(p, {}).get("haengt_ab", ())):
            raise TabellenFehler(f"{pfad}: hängt über andere Einträge von sich selbst ab")


def vorfahren(pfad: str, eltern: Callable[[str], Iterable[str]]) -> list[str]:
    """Alles, wovon ein Eintrag direkt oder über andere abhängt. Bei einem Kreis kommt er selbst darin vor."""
    gefunden: list[str] = []
    offen = list(eltern(pfad))
    while offen:
        if (p := offen.pop(0)) not in gefunden:
            gefunden.append(p)
            offen += eltern(p)
    return gefunden


def _pruefe_wartung(daten: Eintrag) -> None:
    """Wann das gilt, rechnet zentrale/ruhe.py aus."""
    liste, bekannt = _liste(daten, "wartung"), _ueberwachtes(daten)
    namen: set[str] = set()
    for w in liste:
        wo = f"wartung → {w.get('name') if isinstance(w, dict) else w}"
        _pruefe_felder(w, {"name", "von", "bis"}, {"tage", "fuer"}, wo)
        _pruefe_name(w["name"], namen, wo)
        for feld in ("von", "bis"):
            if not isinstance(w[feld], str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", w[feld]):
                raise TabellenFehler(f"{wo}: {feld} ist eine Uhrzeit wie 02:30", feld)
        if w["von"] == w["bis"]:
            raise TabellenFehler(f"{wo}: von und bis sind gleich")
        if "tage" in w and (not isinstance(w["tage"], list) or not w["tage"] or any(t not in WOCHENTAGE for t in w["tage"])):
            raise TabellenFehler(f"{wo}: tage ist eine Liste aus {', '.join(WOCHENTAGE)}")
        if "fuer" in w:
            _pruefe_verweise(w["fuer"], bekannt, wo, "fuer")


def wartung(datei: Path = ORDNER / "dienste.yml") -> list[Eintrag]:
    daten = _lesen(datei)
    _pruefe_wartung(daten)
    return _liste(daten, "wartung")


def grenzwerte(datei: Path = ORDNER / "dienste.yml") -> list[Eintrag]:
    liste = _liste(_lesen(datei), "grenzwerte")
    _pruefe_grenzwerte(liste)
    return liste


def dienste(datei: Path = ORDNER / "dienste.yml") -> list[Eintrag]:
    daten = _lesen(datei)
    _pruefe_felder(daten, set(), {"dienste", "gruppen", "grenzwerte", "hosts", "wartung"}, "dienste.yml")
    _pruefe_wartung(daten)
    _pruefe_grenzwerte(_liste(daten, "grenzwerte"))
    hosts(datei)
    _pruefe_gruppen(_liste(daten, "gruppen"))
    liste = _liste(daten, "dienste")
    namen: set[str] = set()
    for d in liste:
        wo = f"dienste → {d.get('name') if isinstance(d, dict) else d}"
        _pruefe_felder(d, {"name"}, {"http", "tcp", "alle", "fehlversuche", "sofort", "zertifikat", "haengt_ab"}, wo)
        _pruefe_sofort(d, wo)
        _pruefe_name(d["name"], namen, wo)
        if ("http" in d) == ("tcp" in d):
            raise TabellenFehler(f"{wo}: entweder http oder tcp angeben")
        if "tcp" in d and not str(d["tcp"]).rpartition(":")[2].isdecimal():
            raise TabellenFehler(f"{wo}: tcp hat die Form host:port")
        if "http" in d and not str(d["http"]).startswith(("http://", "https://")):
            raise TabellenFehler(f"{wo}: http beginnt mit http:// oder https://")
        if not isinstance(d.get("zertifikat", True), bool):
            raise TabellenFehler(f"{wo}: zertifikat ist true oder false")
        _pruefe_dauer(d.get("alle", 60), wo)
        _pruefe_dauer(d.get("fehlversuche", 3), wo)
    _pruefe_abhaengigkeiten(daten)
    return liste


def _pruefe_kennung(name: Any, namen: Collection[str], wo: str) -> None:
    if not isinstance(name, str) or not KENNUNG.fullmatch(name):
        raise TabellenFehler(f"{wo}: Name nur aus Kleinbuchstaben, Ziffern und _, am Anfang ein Buchstabe")
    if name in namen:
        raise TabellenFehler(f"{wo}: Name kommt doppelt vor")


def _pruefe_datenpunkt(e: Eintrag, wo: str) -> None:
    _pruefe_topic(e["lesen"], wo)
    if e["typ"] not in TYPEN:
        raise TabellenFehler(f"{wo}: Typ '{e['typ']}' gibt es nicht ({', '.join(TYPEN)})")
    if "ersatz" in e:
        _pruefe_topic(e["ersatz"], wo)
    for feld in ("titel", "feld", "ersatz_feld", "vorlage", "einheit"):
        if feld in e and not isinstance(e[feld], str):
            raise TabellenFehler(f"{wo}: {feld} ist ein Text", feld)
    for feld in ("min", "max", "toleranz", "faktor", "versatz"):
        if feld in e and (isinstance(e[feld], bool) or not isinstance(e[feld], (int, float))):
            raise TabellenFehler(f"{wo}: {feld} ist eine Zahl", feld)
        if feld in e and e["typ"] != "zahl":
            raise TabellenFehler(f"{wo}: {feld} gibt es nur bei Zahlen", feld)
    if e.get("faktor", 1) == 0:
        raise TabellenFehler(f"{wo}: Mit dem Faktor 0 wäre jeder Wert gleich")
    if e.get("toleranz", 0) < 0 or e.get("min", float("-inf")) > e.get("max", float("inf")):
        raise TabellenFehler(f"{wo}: min, max und toleranz passen nicht zusammen")
    for feld in ("an", "aus", "meldet_an", "meldet_aus"):
        if feld in e and (e["typ"] != "schalter" or isinstance(e[feld], (dict, list)) or e[feld] is None):
            raise TabellenFehler(f"{wo}: {feld} ist ein einzelner Wert und gehört zu einem Schalter")
    if not isinstance(e.get("heikel", False), bool):
        raise TabellenFehler(f"{wo}: heikel ist true oder false")
    if "geraeteart" in e and e["geraeteart"] not in dp.GERAETEARTEN:
        raise TabellenFehler(f"{wo}: Geräteart '{e['geraeteart']}' gibt es nicht ({', '.join(dp.GERAETEARTEN)})")
    if "vorlage" in e and "{wert}" not in e["vorlage"]:
        raise TabellenFehler(f"{wo}: In der Vorlage steht {{wert}} an der Stelle des Werts")
    if "setzen" in e:
        _pruefe_topic(e["setzen"], wo)
        if e["setzen"].startswith(NUR_LESEN):
            raise TabellenFehler(f"{wo}: {e['setzen'].split('/')[0]}/ ist nur zum Lesen da, dort sendet RUSH nichts")
        if e["setzen"].startswith(EIGENE):
            raise TabellenFehler(f"{wo}: {e['setzen']} gehört RUSH selbst")


def _pruefe_muster(m: Eintrag, wo: str) -> None:
    """Eine Regel für mehrere Geräte. Sie schlägt Datenpunkte nur vor, bestätigt wird jeder einzeln."""
    if not isinstance(m["lesen"], str) or not isinstance(m["setzen"], str):
        raise TabellenFehler(f"{wo}: lesen und setzen sind Texte")
    try:
        ausdruck = re.compile(m["lesen"])
    except re.error as fehler:
        raise TabellenFehler(f"{wo}: Der reguläre Ausdruck stimmt nicht ({fehler})", "lesen") from None
    if SCHACHTEL.search(m["lesen"]):
        raise TabellenFehler(f"{wo}: Eine Wiederholung in einer Wiederholung wie (a+)+ kann RUSH anhalten. Bitte einfacher schreiben",
                             "lesen")
    if not ausdruck.groups:
        raise TabellenFehler(f"{wo}: In lesen fehlt eine Gruppe in runden Klammern, zum Beispiel ([^/]+)", "lesen")
    for feld in ("setzen", "titel"):
        if not isinstance(m.get(feld, ""), str) or "\\" in VERWEIS.sub("", m.get(feld, "")):
            raise TabellenFehler(f"{wo}: In {feld} geht der umgekehrte Schrägstrich nur mit der Nummer einer Gruppe, zum Beispiel \\1",
                                 feld)
        for nummer, name in VERWEIS.findall(m.get(feld, "")):
            if nummer and not 0 < int(nummer) <= ausdruck.groups or name and name not in ausdruck.groupindex:
                raise TabellenFehler(f"{wo}: Die Gruppe {nummer or name} aus {feld} gibt es in lesen nicht", feld)
    if m["setzen"] and not VERWEIS.search(m["setzen"]):
        raise TabellenFehler(f"{wo}: In setzen fehlt \\1, sonst bekämen alle Geräte denselben Befehl", "setzen")
    if m.get("heikel") is False:
        raise TabellenFehler(f"{wo}: Als harmlos gilt ein Gerät nur einzeln, nicht über eine Regel")
    _pruefe_datenpunkt({**{k: v for k, v in m.items() if k != "setzen"}, "lesen": "x"}, wo)
    if m["setzen"].startswith((*NUR_LESEN, *EIGENE)):
        raise TabellenFehler(f"{wo}: Auf {m['setzen'].split('/')[0]}/ sendet RUSH nichts", "setzen")


def muster(datei: Path = ORDNER / "datenpunkte.yml") -> Punkte:
    """Regeln, die ganze Gerätegruppen erkennen: {Name: Eintrag}"""
    daten = _lesen_falls_da(datei)
    alle: Punkte = {}
    for m in _liste(daten, "muster"):
        wo = f"muster → {m.get('name') if isinstance(m, dict) else m}"
        _pruefe_felder(m, {"name", "lesen", "setzen", "typ"}, MUSTERFELDER, wo)
        _pruefe_kennung(m["name"], alle, wo)
        _pruefe_muster(m, wo)
        alle[m["name"]] = m
    return alle


class Geraet:
    """Ein Gerät, das ein Skript mit self.erkenne gefunden hat.

    titel: so heißt es in der Oberfläche. lesen, setzen: seine Topics. Ohne setzen lässt es sich nur lesen.
    typ: zahl, schalter oder text. geraeteart: rollladen, licht oder andere.
    feld: Feld in einer JSON-Nachricht. vorlage: Nachricht beim Setzen, {wert} steht für den Wert.
    min, max, toleranz, einheit: für Zahlen. faktor, versatz: rechnen um, 0 bis 1 wird mit faktor=100 zu Prozent.
    an, aus: was ein Schalter bekommt. meldet_an, meldet_aus: was er meldet, wenn es anders heißt.
    heikel=True: Schloss, Tor oder Ähnliches. gehoert_zu: Titel der Lampe, zu der eine Helligkeit gehört."""

    def __init__(self, titel: str, lesen: str, setzen: str | None = None, typ: str = "zahl", geraeteart: str | None = None,
                 feld: str | None = None, vorlage: str | None = None, min: float | None = None, max: float | None = None,
                 toleranz: float | None = None, einheit: str | None = None, faktor: float | None = None,
                 versatz: float | None = None, an: Wert = None, aus: Wert = None, meldet_an: Wert = None,
                 meldet_aus: Wert = None, heikel: bool = False, gehoert_zu: str | None = None) -> None:
        werte = {k: v for k, v in locals().items() if k != "self" and v is not None}
        if not heikel:
            del werte["heikel"]
        self.eintrag, wo = werte, f"Gerät {titel}"
        if not isinstance(titel, str) or not titel.strip():
            raise TabellenFehler("Ein Gerät braucht einen Titel")
        _pruefe_datenpunkt({k: v for k, v in werte.items() if k != "gehoert_zu"}, wo)


def datenpunkte(datei: Path = ORDNER / "datenpunkte.yml") -> Punkte:
    """{Name: Eintrag}"""
    daten = _lesen_falls_da(datei)
    punkte: Punkte = {}
    _pruefe_felder(daten, set(), {"datenpunkte", "muster"}, "datenpunkte.yml")
    muster(datei)
    for e in _liste(daten, "datenpunkte"):
        wo = f"datenpunkte → {e.get('name') if isinstance(e, dict) else e}"
        _pruefe_felder(e, {"name", "lesen", "typ"}, MUSTERFELDER | {"ersatz", "ersatz_feld", "setzen", "gehoert_zu"}, wo)
        _pruefe_kennung(e["name"], punkte, wo)
        _pruefe_datenpunkt(e, wo)
        punkte[e["name"]] = e
    for e in punkte.values():
        haupt = punkte.get(e["gehoert_zu"]) if "gehoert_zu" in e else None
        if "gehoert_zu" in e and (haupt is None or haupt["typ"] != "schalter" or "setzen" not in haupt or "gehoert_zu" in haupt):
            raise TabellenFehler(f"datenpunkte → {e['name']}: gehoert_zu nennt einen Schalter, der sich setzen lässt")
    return punkte


def szenen(punkte: Punkte, datei: Path = ORDNER / "szenen.yml") -> Punkte:
    """{Name: Eintrag}. punkte: was datenpunkte() liefert"""
    daten = _lesen_falls_da(datei)
    alle: Punkte = {}
    _pruefe_felder(daten, set(), {"szenen"}, "szenen.yml")
    for s in _liste(daten, "szenen"):
        wo = f"szenen → {s.get('name') if isinstance(s, dict) else s}"
        _pruefe_felder(s, {"name", "punkte"}, {"titel", "aus"}, wo)
        _pruefe_kennung(s["name"], alle, wo)
        if not isinstance(s.get("titel", ""), str) or s.get("aus", "nichts") not in ("nichts", "vorher"):
            raise TabellenFehler(f"{wo}: titel ist ein Text, aus ist nichts oder vorher")
        if not isinstance(s["punkte"], list) or not s["punkte"]:
            raise TabellenFehler(f"{wo}: mindestens einen Datenpunkt aufnehmen")
        dabei = set()
        for m in s["punkte"]:
            _pruefe_felder(m, {"punkt", "wert"}, {"bestaetigt"}, wo)
            name = m["punkt"]
            if not isinstance(name, str) or (e := punkte.get(name)) is None:
                raise TabellenFehler(f"{wo}: Den Datenpunkt {name} gibt es nicht")
            if name in dabei:
                raise TabellenFehler(f"{wo}: {name} kommt doppelt vor")
            dabei.add(name)
            try:
                dp.nachricht(e, m["wert"])
            except ValueError as fehler:
                raise TabellenFehler(f"{wo}, {name}: {fehler}") from None
        for name in dabei:
            if (haupt := punkte[name].get("gehoert_zu")) and haupt not in dabei:
                raise TabellenFehler(f"{wo}: {name} braucht auch {haupt}, sonst ginge das Gerät beim Setzen ungewollt an")
        alle[s["name"]] = s
    return alle


def unbestaetigt(szene: Eintrag, punkte: Punkte) -> list[str]:
    """Namen der heiklen Datenpunkte, für die das ausdrückliche Ja noch fehlt"""
    return [m["punkt"] for m in szene["punkte"] if dp.ist_heikel(punkte[m["punkt"]]) and m.get("bestaetigt") is not True]


_stand: dict[Path, tuple[int | None, Punkte]] = {}      # {Datei: (Änderungszeit, Datenpunkte)}


def datenpunkt(name: str) -> Eintrag:
    """Ein Eintrag aus der Tabelle, immer in der neuesten Fassung"""
    datei = ORDNER / "datenpunkte.yml"
    zeit = datei.stat().st_mtime_ns if datei.exists() else None
    if datei not in _stand or _stand[datei][0] != zeit:
        _stand[datei] = zeit, datenpunkte(datei)
    if name not in _stand[datei][1]:
        raise ValueError(f"Den Datenpunkt {name} gibt es nicht. Angelegt werden sie unter Szenen, Datenpunkte")
    return _stand[datei][1][name]
