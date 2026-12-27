"""Erzeugt aus Auslösern, Bedingungen und Aktionen ein lesbares Skript mit Test.

Der Bauplan steht als Kommentar im Skript. Passt er noch zum Code, lässt es sich wieder im Baukasten öffnen.
"""
import copy
import json
import re
from collections.abc import Callable, Iterator
from typing import Any

from haus.kalender import TAGE
from haus.regel import als_text, einsetzen, passt
from haus.wandeln import FeldFehlt, Wert, feld_lesen, zahl
from zentrale.meldung import Meldung
from zentrale.statistik import schwaerze

MARKE = "# Baukasten: "
VERGLEICHE = {"gleich": "ist", "ungleich": "ist nicht", "groesser": "ist größer als", "kleiner": "ist kleiner als"}
TAG = {"arbeitstag": "Arbeitstag", "frei": "ein freier Tag", "wochenende": "Wochenende", "feiertag": "Feiertag"}
UHRZEIT = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def s(text: str) -> str:
    """Als Python-Zeichenkette mit doppelten Anführungszeichen."""
    return json.dumps(text, ensure_ascii=False)


# ---- Eingabe prüfen ----

def _text(d: dict[str, Any], name: str, was: str, grenze: int = 5000, leer: bool = False) -> str:
    wert = d.get(name)
    if wert is None and leer:
        return ""
    if not isinstance(wert, str) or not (wert.strip() or leer):
        raise Meldung(f"{was} fehlt.", 400)
    if len(wert) > grenze:
        raise Meldung(f"{was} ist zu lang.", 400)
    return wert


def _topic(d: dict[str, Any], wo: str) -> str:
    topic = _text(d, "topic", f"{wo}: Das Topic", 500).strip()
    if "#" in topic or "+" in topic:
        raise Meldung(f"{wo}: Bitte ein einzelnes Topic ohne # und + angeben.", 400)
    return topic


def _zahl(wert: Any, wo: str, unten: int | None = None, oben: int | None = None) -> float:
    try:
        z = zahl(wert, stellen=6)
    except ValueError:
        raise Meldung(f"{wo}: „{wert}“ ist keine Zahl.", 400) from None
    if unten is not None and oben is not None and not unten <= z <= oben:
        raise Meldung(f"{wo}: Bitte einen Wert zwischen {unten} und {oben} angeben.", 400)
    return z


def _uhrzeit(d: dict[str, Any], name: str, wo: str) -> str:
    wert = str(d.get(name) or "")
    if not UHRZEIT.fullmatch(wert):
        raise Meldung(f"{wo}: Bitte eine Uhrzeit wie 07:30 angeben.", 400)
    return wert


def _beispiel(text: str, feld: str | None) -> str:
    """Nur was der Test braucht: Das Beispiel landet mit dem Skript im Git, also kurz und ohne Zugangsdaten."""
    try:
        daten = json.loads(text)
    except ValueError:
        return text if len(text) <= 200 else ""
    if not isinstance(daten, (dict, list)):
        return text
    if feld and not any(t.isdecimal() for t in feld.split(".")):
        try:
            wert, daten = feld_lesen(daten, feld), {}
        except FeldFehlt:
            return ""
        _setze_feld(daten, feld, wert)
    kurz = json.dumps(schwaerze(daten), ensure_ascii=False)
    return kurz if feld or len(kurz) <= 500 else ""


def _vergleich(d: dict[str, Any], wo: str, pflicht: bool) -> dict[str, Any]:
    art = d.get("vergleich") or None
    neu: dict[str, Any] = {"topic": _topic(d, wo), "feld": _text(d, "feld", "Das Feld", 300, leer=True).strip() or None,
           "beispiel": _text(d, "beispiel", "Das Beispiel", 100_000, leer=True), "vergleich": art}
    neu["beispiel"] = _beispiel(neu["beispiel"], neu["feld"])
    if art is None and not pflicht:
        return neu
    if art not in VERGLEICHE:
        raise Meldung(f"{wo}: Bitte einen Vergleich auswählen.", 400)
    # Beim Öffnen eines fertigen Skripts sind Vergleichszahlen schon Zahlen
    wert = _text({"wert": als_text(d.get("wert"))}, "wert", f"{wo}: Der Vergleichswert", 500).strip()
    neu["wert"] = _zahl(wert, wo) if art in ("groesser", "kleiner") else wert
    return neu


def pruefe(plan: dict[str, Any]) -> dict[str, Any]:
    """Gibt den Bauplan bereinigt zurück oder meldet verständlich, was fehlt."""
    if not isinstance(plan, dict):
        raise Meldung("Ungültiger Bauplan", 400)
    titel = " ".join(re.sub(r'["\\]', " ", _text(plan, "titel", "Der Name des Skripts", 80)).split())
    if not re.search(r"\w", titel):
        raise Meldung("Der Name des Skripts fehlt.", 400)
    listen = {}
    for name in ("ausloeser", "bedingungen", "aktionen"):
        listen[name] = plan.get(name) or []
        if not isinstance(listen[name], list) or len(listen[name]) > 30 or \
                not all(isinstance(x, dict) for x in listen[name]):
            raise Meldung("Ungültiger Bauplan", 400)
    if not listen["ausloeser"]:
        raise Meldung("Es fehlt ein Auslöser: Wann soll das Skript etwas tun?", 400)
    if not any(a.get("art") == "senden" for a in listen["aktionen"]):
        raise Meldung("Es fehlt eine Aktion: Welche Nachricht soll das Skript senden?", 400)

    ausloeser: list[dict[str, Any]] = []
    bedingungen: list[dict[str, Any]] = []
    aktionen: list[dict[str, Any]] = []
    for i, a in enumerate(listen["ausloeser"], 1):
        wo, art = f"Auslöser {i}", a.get("art")
        if art == "nachricht":
            neu = {**_vergleich(a, wo, False), "einmal": bool(a.get("einmal"))}
        elif art == "uhrzeit":
            neu = {"uhrzeit": _uhrzeit(a, "uhrzeit", wo)}
        elif art == "sonne":
            if a.get("ereignis") not in ("aufgang", "untergang"):
                raise Meldung(f"{wo}: Sonnenaufgang oder Sonnenuntergang auswählen.", 400)
            neu = {"ereignis": a["ereignis"], "versatz": int(_zahl(a.get("versatz") or 0, wo, -720, 720))}
        elif art == "alle":
            neu = {"sekunden": int(_zahl(a.get("sekunden"), wo, 5, 86400))}
        else:
            raise Meldung(f"{wo}: Diese Art gibt es nicht.", 400)
        ausloeser.append({"art": art, **neu})
    for i, b in enumerate(listen["bedingungen"], 1):
        wo = f"Bedingung {i}"
        if b.get("art") == "zeitfenster":
            bedingungen.append({"art": "zeitfenster", "von": _uhrzeit(b, "von", wo), "bis": _uhrzeit(b, "bis", wo)})
        elif b.get("art") == "tag":
            if b.get("tag") not in TAGE:
                raise Meldung(f"{wo}: Bitte eine Art von Tag auswählen.", 400)
            bedingungen.append({"art": "tag", "tag": b["tag"]})
        else:
            bedingungen.append({"art": "nachricht", **_vergleich(b, wo, True)})
    for i, a in enumerate(listen["aktionen"], 1):
        wo = f"Aktion {i}"
        if a.get("art") == "warten":
            aktionen.append({"art": "warten", "sekunden": int(_zahl(a.get("sekunden"), wo, 1, 86400))})
        else:
            aktionen.append({"art": "senden", "topic": _topic(a, wo),
                             "wert": _text(a, "wert", "Die Nachricht", leer=True),
                             "behalten": bool(a.get("behalten"))})

    hoert = {a["topic"] for a in ausloeser if a["art"] == "nachricht"}
    for a in aktionen:
        if a["art"] == "senden" and a["topic"] in hoert:
            raise Meldung(f"{a['topic']} ist Auslöser und Ziel zugleich. Das Skript würde sich endlos selbst auslösen.",
                          400)
    if any("{wert}" in a.get("wert", "") for a in aktionen) and any(a["art"] != "nachricht" for a in ausloeser):
        raise Meldung("{wert} steht für den Wert der auslösenden Nachricht. Ein Zeitpunkt als Auslöser hat keinen.", 400)
    dauer = sum(a["sekunden"] for a in aktionen if a["art"] == "warten")
    for a in ausloeser:
        if a["art"] == "alle" and a["sekunden"] <= dauer:
            raise Meldung("Der Ablauf mit Wartezeit dauert länger als der Abstand der Wiederholung.", 400)
    return {"titel": titel, "ausloeser": ausloeser, "bedingungen": bedingungen, "aktionen": aktionen}


# ---- Skript schreiben ----

def dateiname(titel: str) -> str:
    name = titel.lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))
    name = re.sub(r"[^a-z0-9]+", "_", name).strip("_")[:50].strip("_")
    return name if re.match(r"[a-z]", name) else f"skript_{name}".rstrip("_")


def dauertext(sekunden: int) -> str:
    for teiler, eins, viele in ((3600, "Stunde", "Stunden"), (60, "Minute", "Minuten")):
        if sekunden % teiler == 0:
            n = sekunden // teiler
            return f"{n} {eins if n == 1 else viele}"
    return f"{sekunden} Sekunden"


def _vergleichstext(x: dict[str, Any]) -> str:
    ort = x["topic"] + (f" ({x['feld']})" if x["feld"] else "")
    if x["vergleich"]:
        return f"{ort} {VERGLEICHE[x['vergleich']]} {x['wert']}"
    return f"{ort} sich ändert" if x.get("einmal") else f"{ort} etwas sendet"


def _bedingungstext(b: dict[str, Any]) -> str:
    if b["art"] == "zeitfenster":
        return f"es zwischen {b['von']} und {b['bis']} Uhr ist"
    return f"heute {TAG[b['tag']]} ist" if b["art"] == "tag" else _vergleichstext(b)


def beschreibung(plan: dict[str, Any]) -> str:
    wann: dict[str, Callable[[dict[str, Any]], str]] = {
            "nachricht": _vergleichstext, "uhrzeit": lambda a: f"es {a['uhrzeit']} Uhr ist",
            "alle": lambda a: f"{dauertext(a['sekunden'])} vergangen sind",
            "sonne": lambda a: f"die Sonne {'auf' if a['ereignis'] == 'aufgang' else 'unter'}geht" + (
                f" ({abs(a['versatz'])} Minuten {'davor' if a['versatz'] < 0 else 'danach'})" if a["versatz"] else "")}
    teile = ["Wenn " + " oder ".join(wann[a["art"]](a) for a in plan["ausloeser"])]
    if plan["bedingungen"]:
        teile.append("und nur, solange " + " und ".join(map(_bedingungstext, plan["bedingungen"])))
    teile.append("dann " + ", ".join(
        f"{dauertext(a['sekunden'])} warten" if a["art"] == "warten" else f"{a['wert'] or 'leer'} an {a['topic']}"
        for a in plan["aktionen"]))
    return re.sub(r'["\\]', "'", " ".join(", ".join(teile).split())) + "."


def _argumente(x: dict[str, Any]) -> str:
    teile = [f"feld={s(x['feld'])}"] if x["feld"] else []
    if x["vergleich"]:
        teile.append(f"{x['vergleich']}={s(x['wert']) if isinstance(x['wert'], str) else x['wert']}")
    if x.get("einmal"):
        teile.append("einmal=True")
    return "".join(", " + t for t in teile)


def _senden(a: dict[str, Any]) -> str:
    wert = f"einsetzen({s(a['wert'])}, wert)" if "{wert}" in a["wert"] else s(a["wert"])
    return f"self.sende({s(a['topic'])}, {wert}{', behalten=True' if a['behalten'] else ''})"


def _umbrochen(text: str, breite: int = 110) -> str:
    zeilen, zeile = [], ""
    for wort in text.split():
        if zeile and len(zeile) + len(wort) + 1 > breite:
            zeilen.append(zeile)
            zeile = wort
        else:
            zeile = f"{zeile} {wort}".strip()
    return "\n".join([*zeilen, zeile])


def skript(plan: dict[str, Any], datei: str, typen: bool = True) -> str:
    """typen=False: so, wie der Baukasten bis Dezember 2026 geschrieben hat. Damit lassen sich ältere Skripte weiter öffnen."""
    klasse = "".join(t.capitalize() for t in datei.split("_"))
    mit_wert = any("{wert}" in a.get("wert", "") for a in plan["aktionen"])
    z = [f'"""{plan["titel"]}', "", _umbrochen(beschreibung(plan)) + '"""',
         f"from haus.regel import Regel{', Wert' if typen else ''}{', einsetzen' if mit_wert else ''}", "", "",
         f"class {klasse}(Regel):", f"    def start(self){' -> None' if typen else ''}:"]
    for topic in dict.fromkeys(b["topic"] for b in plan["bedingungen"] if b["art"] == "nachricht"):
        z.append(f"        self.merke({s(topic)})")
    for a in plan["ausloeser"]:
        if a["art"] == "nachricht":
            z.append(f"        self.wenn({s(a['topic'])}, self.ausfuehren{_argumente(a)})")
        elif a["art"] == "uhrzeit":
            z.append(f"        self.taeglich({s(a['uhrzeit'])}, self.ausfuehren)")
        elif a["art"] == "alle":
            z.append(f"        self.alle({a['sekunden']}, self.ausfuehren)   # {dauertext(a['sekunden'])}")
        else:
            versatz = f", {a['versatz'] * 60}" if a["versatz"] else ""
            z.append(f"        self.bei_sonnen{a['ereignis']}(self.ausfuehren{versatz})")
    z += ["", f"    def ausfuehren(self, {'wert: Wert = None) -> None' if typen else 'wert=None)'}:"]
    for b in plan["bedingungen"]:
        ruf = f"self.uhrzeit_zwischen({s(b['von'])}, {s(b['bis'])})" if b["art"] == "zeitfenster" else \
            f"self.tag_ist({s(b['tag'])})" if b["art"] == "tag" else \
            f"self.gilt({s(b['topic'])}{_argumente(b)})"
        z += [f"        if not {ruf}:", "            return"]
    if any(a["art"] == "warten" for a in plan["aktionen"]):
        z.append("        self.nacheinander(")
        z += [f"            {a['sekunden']},   # {dauertext(a['sekunden'])} warten" if a["art"] == "warten"
              else f"            lambda: {_senden(a)}," for a in plan["aktionen"]]
        z.append("        )")
    else:
        z += [f"        {_senden(a)}" for a in plan["aktionen"]]
    return "\n".join([*z, "", "", f"{klasse}()", "", MARKE + json.dumps(plan, ensure_ascii=False)]) + "\n"


# ---- Test schreiben ----

def _kandidaten(vergleiche: list[dict[str, Any]], vorhanden: Any) -> Iterator[Any]:
    if vorhanden is not None:
        yield vorhanden
    werte = [v["wert"] for v in vergleiche if v["vergleich"]]
    yield from werte
    zahlen = []
    for w in werte:
        try:
            zahlen.append(zahl(w, stellen=6))
        except ValueError:
            pass
    for z in zahlen:
        yield from (z + 1, z - 1, z + 0.1, z - 0.1)
    if zahlen:
        yield (min(zahlen) + max(zahlen)) / 2
    yield from ("1", "anders", "noch anders")


def _setze_feld(daten: dict[str, Any], pfad: str, wert: Any) -> bool:
    teile = pfad.split(".")
    for i, teil in enumerate(teile):
        letzter = i == len(teile) - 1
        if isinstance(daten, list) and teil.isdecimal() and int(teil) < len(daten):
            teil = int(teil)
        elif not isinstance(daten, dict):
            return False
        if letzter:
            daten[teil] = wert
        else:
            if isinstance(daten, dict) and not isinstance(daten.get(teil), (dict, list)):
                daten[teil] = {}
            daten = daten[teil]
    return True


def _nachricht(topic: str, vergleiche: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    """(Nachricht, die alle Vergleiche erfüllt, Werte je Feld)"""
    beispiel = next((v["beispiel"] for v in vergleiche if v["beispiel"]), "")
    mit_feld = any(v["feld"] for v in vergleiche)
    try:
        daten = json.loads(beispiel)
    except ValueError:
        daten = None
    if mit_feld and not isinstance(daten, (dict, list)):
        daten = {}
    werte = {}
    for feld in dict.fromkeys(v["feld"] for v in vergleiche):
        dazu = [v for v in vergleiche if v["feld"] == feld]
        try:
            vorhanden = feld_lesen(daten, feld) if feld else beispiel or None
        except FeldFehlt:
            vorhanden = None
        for k in _kandidaten(dazu, vorhanden):
            if all(passt(k, **({v["vergleich"]: v["wert"]} if v["vergleich"] else {})) for v in dazu):
                break
        else:
            raise Meldung(f"Die Vergleiche für {topic} widersprechen sich, das Skript würde nie etwas tun.", 400)
        werte[feld] = k
        if feld and not _setze_feld(daten, feld, k):
            raise Meldung(f"Das Feld {feld} passt nicht zur Beispielnachricht von {topic}.", 400)
    if mit_feld:
        return json.dumps(daten, ensure_ascii=False), werte
    return als_text(werte[None]), werte


def _wie_habapp(text: str) -> Wert:
    """Der Wert, den HABApp aus der Nachricht macht, wieder als Text."""
    from aiomqtt import Message
    from HABApp.mqtt.mqtt_payload import get_msg_payload
    wert: Wert = get_msg_payload(Message("t", text.encode(), 0, False, 0, None))[1]
    return wert


def test(plan: dict[str, Any], datei: str) -> str:
    dauer = sum(a["sekunden"] for a in plan["aktionen"] if a["art"] == "warten")
    bedingt = [b for b in plan["bedingungen"] if b["art"] == "nachricht"]
    zeitarten = {"uhrzeit": "taeglich", "alle": "alle", "sonne": None}
    z = [f'"""Erzeugt vom Baukasten: Löst {plan["titel"]} einmal je Auslöser aus."""']
    for i, a in enumerate(plan["ausloeser"], 1):
        aus = {"taeglich", "alle", "bei_sonnenaufgang", "bei_sonnenuntergang"}
        benutzt = {zeitarten[x["art"]] or f"bei_sonnen{x['ereignis']}" for x in plan["ausloeser"]
                   if x["art"] != "nachricht"}
        if a["art"] != "nachricht":
            aus.discard(zeitarten[a["art"]] or f"bei_sonnen{a['ereignis']}")
        ohne = sorted(aus & benutzt)
        if any(b["art"] == "zeitfenster" for b in plan["bedingungen"]):
            ohne.append("uhrzeit_zwischen")
        if any(b["art"] == "tag" for b in plan["bedingungen"]):
            ohne.append("tag_ist")
        z += ["", "", f"async def test_ausloeser_{i}(broker, skript{', ohne' if ohne else ''}):"]
        if ohne:
            z.append(f"    ohne({', '.join(map(s, ohne))})   # sonst hinge der Test von der Uhrzeit ab")
        z.append(f"    skript({s(datei + '.py')})")
        eigen = a["topic"] if a["art"] == "nachricht" else None
        for topic in dict.fromkeys(b["topic"] for b in bedingt if b["topic"] != eigen):
            passend, _ = _nachricht(topic, [b for b in bedingt if b["topic"] == topic])
            z.append(f"    await broker.empfange({s(topic)}, {s(passend)})")
        z.append("    vorher = len(broker.gesendet)")
        wert = None
        if eigen:
            text, _ = _nachricht(eigen, [a, *(b for b in bedingt if b["topic"] == eigen)])
            wert = _wie_habapp(text)
            if a["feld"]:
                wert = feld_lesen(wert, a["feld"])
            z.append(f"    await broker.empfange({s(eigen)}, {s(text)})")
            warte, start = dauer, "vorher + 1"
        else:
            warte, start = {"uhrzeit": 86400, "sonne": 2 * 86400}.get(a["art"], a.get("sekunden")) + dauer, "vorher"
        if warte:
            z.append(f"    await broker.warte({warte + 1})")
        erwartet = [(x["topic"], einsetzen(x["wert"], wert)) for x in plan["aktionen"] if x["art"] == "senden"]
        z.append(f"    assert broker.gesendet[{start}:][:{len(erwartet)}] == [")
        z += [f"        ({s(t)}, {s(w)})," for t, w in erwartet]
        z.append("    ]")
    return "\n".join(z) + "\n"


def erzeuge(plan: dict[str, Any], datei: str | None = None) -> dict[str, str]:
    plan = pruefe(copy.deepcopy(plan))
    datei = datei or dateiname(plan["titel"])
    return {"datei": datei + ".py", "skript": skript(plan, datei), "test": test(plan, datei),
            "beschreibung": beschreibung(plan)}


def lies_plan(quelltext: str, datei: str) -> dict[str, Any] | None:
    """Der Bauplan eines Skripts, wenn seither niemand den Code von Hand geändert hat."""
    letzte = quelltext.rstrip().rpartition("\n")[2]
    if not letzte.startswith(MARKE):
        return None
    try:
        plan = json.loads(letzte.removeprefix(MARKE))
        sauber, name = pruefe(copy.deepcopy(plan)), datei.removesuffix(".py")
        return plan if quelltext.strip() in (skript(sauber, name).strip(), skript(sauber, name, typen=False).strip()) else None
    except (ValueError, KeyError, TypeError, Meldung):
        return None
