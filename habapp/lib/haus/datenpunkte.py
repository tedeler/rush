"""Ein Datenpunkt ist ein Wert im Haus: Er weiß, wo er zu lesen ist, wie er gesetzt wird und was die Nachrichten bedeuten.

Kennt weder MQTT noch HABApp, denn Skripte, Szenen und die Oberfläche benutzen dieselben Regeln.
"""
import re
from typing import Any

from haus.laeufe import als_text
from haus.wandeln import FeldFehlt, Wert, Zahl, feld_lesen, schalter, text, zahl

Eintrag = dict[str, Any]          # eine Zeile einer Tabelle, geprüft in tabellen.py
Punkte = dict[str, Eintrag]       # {Name: Eintrag}

# Woran sich Geräte erkennen lassen, die eine Szene nicht nebenbei schalten darf. „geschlossen“ und „clock“ zählen nicht.
HEIKEL = re.compile(r"(?<![a-zäöüß])(lock|nuki|tor|hoftor|gartentor|gate|herd|ofen|gas|gasventil|scharf|unscharf)(?![a-zäöüß])"
                    r"|schloss(?!en)|schloß|alarm|siren|garage|keymatic|verriegel|öffner|oeffner")

GERAETEARTEN = ("rollladen", "licht", "andere")
# Nur ein Anhaltspunkt aus den Namen. Was in der Tabelle steht, geht vor.
ERKENNE = (("rollladen", re.compile(r"rolll?[aä]den|rolll?aeden|rollo|jalousie|raffstore|(?<![a-z])(rol|cover|shutter|blinds?)(?![a-z])")),
           ("licht", re.compile(r"licht(?!schranke|sensor)|lampe|leuchte|strahler|dimmer|(?<![a-z])(lights?|led|lamp|lmp)(?![a-z])")))

UNTERWEGS = "set_"      # FHEM meldet set_on, solange der Befehl unterwegs ist, und erst danach on


def ist_heikel(e: Eintrag) -> bool:
    """Schlösser, Alarmanlagen und Ähnliches. Die Angabe in der Tabelle geht vor."""
    if "heikel" in e:
        return bool(e["heikel"])
    return bool(HEIKEL.search(" ".join(str(e.get(k, "")) for k in ("name", "titel", "lesen", "setzen")).lower()))


def geraeteart(e: Eintrag, punkte: Punkte) -> str | None:
    """rollladen, licht oder None. So findet die Oberfläche „alle Rollläden“, auch solche ohne Angabe in der Tabelle."""
    e = punkte.get(e.get("gehoert_zu", ""), e)      # die Helligkeit gehört zur Lampe
    if "geraeteart" in e:
        return None if e["geraeteart"] == "andere" else e["geraeteart"]
    if "setzen" not in e or e["typ"] == "text" or ist_heikel(e):
        return None
    worte = " ".join(str(e.get(k, "")) for k in ("name", "titel", "lesen", "setzen")).lower().replace("_", " ")
    return next((art for art, muster in ERKENNE if muster.search(worte)), None)


def quellen(e: Eintrag) -> list[tuple[str, str | None]]:
    """[(Topic, Feld oder None)], die den Wert melden. Es gilt immer die neueste Nachricht."""
    liste = [(e["lesen"], e.get("feld"))]
    return liste + ([(e["ersatz"], e.get("ersatz_feld"))] if "ersatz" in e else [])


def _schalter(e: Eintrag, roh: Wert) -> str:
    for wert, felder in (("ON", ("meldet_an", "an")), ("OFF", ("meldet_aus", "aus"))):
        if any(f in e and als_text(roh).strip().casefold() == str(e[f]).strip().casefold() for f in felder):
            return wert
    return schalter(roh)


def deute(e: Eintrag, roh: Wert) -> Zahl | str:
    """Macht aus dem, was das Gerät schreibt, den Wert des Datenpunkts. ValueError, wenn das nicht geht."""
    if e["typ"] == "zahl":
        return zahl(roh, faktor=e.get("faktor", 1), versatz=e.get("versatz", 0))
    return _schalter(e, roh) if e["typ"] == "schalter" else text(roh)


def lies(e: Eintrag, topic: str, roh: Wert) -> Zahl | str | None:
    """Wert aus einer Nachricht, oder None, wenn sie keinen enthält."""
    for quelle, feld in quellen(e):
        if quelle == topic:
            try:
                wert = feld_lesen(roh, feld) if feld else roh
                if "setzen" in e and isinstance(wert, str) and wert.startswith(UNTERWEGS):
                    return None
                return deute(e, wert)
            except (FeldFehlt, ValueError):
                continue
    return None


def pruefe_wert(e: Eintrag, wert: Wert) -> Zahl | str:
    """Der Wert in der Form des Datenpunkts. ValueError, wenn er nicht passt oder außerhalb der Grenzen liegt."""
    if e["typ"] == "zahl":
        return zahl(wert, min=e.get("min"), max=e.get("max"))
    return deute(e, wert)


def nachricht(e: Eintrag, wert: Wert) -> Wert:
    """Was das Gerät bekommt, damit es diesen Wert annimmt."""
    if "setzen" not in e:
        raise ValueError(f"{e['name']} lässt sich nur lesen")
    wert = pruefe_wert(e, wert)
    if e["typ"] == "schalter":
        wert = e.get("an", "ON") if wert == "ON" else e.get("aus", "OFF")
    elif "faktor" in e or "versatz" in e:       # zurück in das, was das Gerät versteht
        wert = zahl((wert - e.get("versatz", 0)) / e.get("faktor", 1), stellen=6)
    return e["vorlage"].replace("{wert}", als_text(wert)) if "vorlage" in e else wert


def stimmt(e: Eintrag, ist: Any, soll: Wert) -> bool:
    """Steht der Datenpunkt auf dem Sollwert? Ein unbekannter Wert stimmt nie."""
    if ist is None:
        return False
    if e["typ"] == "zahl":
        return bool(abs(ist - zahl(soll)) <= e.get("toleranz", 0) + 1e-9)
    return bool(ist == pruefe_wert(e, soll))


def wirksam(punkte: Punkte, werte: dict[str, Wert]) -> dict[str, Wert]:
    """Lässt weg, was an einem ausgeschalteten Gerät hängt: Die Helligkeit zu senden schaltet viele Lampen wieder ein."""
    return {n: w for n, w in werte.items()
            if not (haupt := punkte[n].get("gehoert_zu")) or haupt in werte and pruefe_wert(punkte[haupt], werte[haupt]) == "ON"}
