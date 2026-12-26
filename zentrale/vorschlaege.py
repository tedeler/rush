"""Erkennt Datenpunkte an dem, was am Broker liegt. Das sind Vorschläge: Übernommen wird nur, was der Mensch bestätigt.

Gelesen werden Home Assistant Discovery, Homie 3 bis 5, die eigenen Übersetzungen und die Muster von CCU-Jack, Shelly und Tasmota,
dazu jedes Topic, zu dem es auch eines mit /set am Ende gibt, und die Paare state und set oder setLevel, wie sie in FHEM üblich sind.
"""
import json
import re

from haus import datenpunkte as dp
from haus.tabellen import EIGENE, NUR_LESEN
from haus.wandeln import AN, AUS

KURZ = {
    "stat_t": "state_topic", "cmd_t": "command_topic", "val_tpl": "value_template", "stat_val_tpl": "state_value_template",
    "cmd_tpl": "command_template", "pl_on": "payload_on", "pl_off": "payload_off", "stat_on": "state_on", "stat_off": "state_off",
    "pl_lock": "payload_lock", "pl_unlk": "payload_unlock", "stat_locked": "state_locked", "stat_unlocked": "state_unlocked",
    "bri_stat_t": "brightness_state_topic", "bri_cmd_t": "brightness_command_topic", "bri_val_tpl": "brightness_value_template",
    "bri_cmd_tpl": "brightness_command_template", "bri_scl": "brightness_scale", "sup_clrm": "supported_color_modes",
    "pos_t": "position_topic", "pos_tpl": "position_template", "set_pos_t": "set_position_topic", "set_pos_tpl": "set_position_template",
    "pos_open": "position_open", "pos_clsd": "position_closed", "temp_stat_t": "temperature_state_topic",
    "temp_stat_tpl": "temperature_state_template", "temp_cmd_t": "temperature_command_topic",
    "temp_cmd_tpl": "temperature_command_template",
    "unit_of_meas": "unit_of_measurement", "dev": "device", "dev_cla": "device_class", "ent_cat": "entity_category",
    "en": "enabled_by_default", "cmps": "components", "p": "platform"}
PFAD = re.compile(r"\{\{-?\s*value_json((?:\.\w+|\[(?:'[^']+'|\"[^\"]+\"|\d+)\])+)\s*"
                  r"(?:\|\s*(?:int|float|round|is_defined)(?:\(\s*\d*\s*\))?\s*)*-?\}\}")
WERT = re.compile(r"\{\{-?\s*value\s*(?:\|\s*(?:int|float|round|string|tojson|to_json)(?:\(\s*\d*\s*\))?\s*)*-?\}\}")
HA = re.compile(r"homeassistant/([a-z_]+)/(?:[^/]+/)?[^/]+/config")
GARAGE = {"garage", "gate", "door"}
KEIN_SCHLOSS = "Hier lässt sich nicht erkennen, ob es ein Schloss oder eine Alarmanlage ist. Ist es harmlos, „Heikel“ ausschalten."


def kennung(text):
    text = text.lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return (text if text[:1].isalpha() else f"punkt_{text}")[:56].strip("_")


def _json(roh):
    try:
        daten = json.loads(roh)
    except (ValueError, TypeError, RecursionError):
        return None
    return daten if isinstance(daten, dict) else None


def _feld(vorlage):
    """(geht, Feld) aus einer Vorlage von Home Assistant. Was sich nicht sicher deuten lässt, wird kein Vorschlag."""
    if not vorlage or not isinstance(vorlage, str) or WERT.fullmatch(vorlage.strip()):
        return not vorlage or isinstance(vorlage, str), None
    if not (fund := PFAD.fullmatch(vorlage.strip())):
        return False, None
    return True, ".".join(a or b or c or d for a, b, c, d in re.findall(r"\.(\w+)|\['([^']+)'\]|\[\"([^\"]+)\"\]|\[(\d+)\]", fund[1]))


def _senden(vorlage):
    """(geht, Vorlage mit {wert})"""
    if not vorlage:
        return True, None
    text = WERT.sub("{wert}", str(vorlage))
    return "{wert}" in text and "{{" not in text and "{%" not in text, None if text == "{wert}" else text


def _ohne_leeres(**e):
    return {k: v for k, v in e.items() if v not in (None, "")}


def _art(wert):
    if isinstance(wert, bool) or str(wert).strip().lower() in (AN | AUS) - {"0", "1"}:
        return "schalter"
    try:
        dp.zahl(wert)
        return "zahl"
    except ValueError:
        return "text"


class _Liste:
    """Sammelt Vorschläge. Was es schon gibt oder RUSH nicht setzen darf, fällt heraus."""

    def __init__(self, vorhanden):
        self.liste, self.namen = [], set(vorhanden)
        self.belegt = {self._schluessel(e): n for n, e in vorhanden.items()}

    @staticmethod
    def _schluessel(e):
        return e["lesen"], e.get("feld"), e.get("setzen")

    def dazu(self, quelle, titel, hinweis=None, **e):
        """Gibt den Namen zurück, auch den eines schon vorhandenen Datenpunkts. None, wenn sich nichts daraus machen lässt."""
        e = _ohne_leeres(**e)
        for topic in ("lesen", "setzen", "ersatz"):
            if topic in e and (not isinstance(e[topic], str) or "#" in e[topic] or "+" in e[topic]):
                return None
        if e.get("setzen", "").startswith(NUR_LESEN):
            for k in ("setzen", "vorlage"):
                e.pop(k, None)
        if e["lesen"].startswith(EIGENE) or e.get("setzen", "").startswith(EIGENE):
            return None
        if da := self.belegt.get(self._schluessel(e)):
            return da
        name = basis = kennung(titel)
        nr = 1
        while name in self.namen:
            nr += 1
            name = f"{basis}_{nr}"
        self.namen.add(name)
        self.belegt[self._schluessel(e)] = name
        eintrag = {"name": name, "titel": titel, **e}
        if dp.ist_heikel(eintrag):
            eintrag["heikel"] = True
        self.liste.append({"eintrag": eintrag, "quelle": quelle, "hinweis": hinweis})
        return name


# ---- Home Assistant Discovery ----

def _lang(daten):
    aus = {KURZ.get(k, k): v for k, v in daten.items()}
    basis = aus.pop("~", None)
    if isinstance(basis, str):
        for k, v in aus.items():
            if k.endswith("topic") and isinstance(v, str):
                aus[k] = basis + v[1:] if v.startswith("~") else v[:-1] + basis if v.endswith("~") else v
    return aus


def _ha(liste, art, c):
    if c.get("entity_category") or c.get("enabled_by_default") is False:
        return
    geraet = c.get("device") if isinstance(c.get("device"), dict) else {}
    titel = " ".join(dict.fromkeys(str(t) for t in (geraet.get("name"), c.get("name")) if t)) or str(c.get("object_id") or art)

    def punkt(zusatz, lesen, vorlage, setzen=None, senden=None, roh=None, **mehr):
        geht_lesen, feld = _feld(vorlage)
        geht_senden, fertig = (True, roh) if roh else _senden(senden)
        if lesen and geht_lesen and geht_senden:
            return liste.dazu("Home Assistant Discovery", titel + zusatz, lesen=lesen, feld=feld, setzen=setzen, vorlage=fertig, **mehr)

    def schalter(**mehr):
        an, aus = c.get("payload_on", "ON"), c.get("payload_off", "OFF")
        return punkt("", c.get("state_topic"), c.get("value_template") or c.get("state_value_template"), c["command_topic"],
                     typ="schalter", **_abweichend(an, aus, c.get("state_on"), c.get("state_off")), **mehr)

    if art in ("switch", "fan", "siren", "light") and c.get("command_topic"):
        if art != "light" or c.get("schema", "default") in ("default", "basic"):
            if art == "siren" or c.get("command_template"):      # dort steckt mehr drin als an und aus
                return
            lampe = schalter(geraeteart="licht" if art == "light" else None)
            if art == "light" and lampe and c.get("brightness_command_topic"):
                punkt(" Helligkeit", c.get("brightness_state_topic"), c.get("brightness_value_template"), c["brightness_command_topic"],
                      c.get("brightness_command_template"), typ="zahl", min=0, max=c.get("brightness_scale", 255), toleranz=3,
                      gehoert_zu=lampe)
        elif c.get("schema") == "json":
            lampe = punkt("", c.get("state_topic"), "{{ value_json.state }}", c["command_topic"], roh='{"state":"{wert}"}', typ="schalter",
                          geraeteart="licht")
            if lampe and (c.get("brightness") or set(c.get("supported_color_modes") or []) - {"onoff"}):
                punkt(" Helligkeit", c.get("state_topic"), "{{ value_json.brightness }}", c["command_topic"], roh='{"brightness":{wert}}',
                      typ="zahl", min=0, max=c.get("brightness_scale", 255), toleranz=3, gehoert_zu=lampe)
    elif art == "cover" and c.get("set_position_topic"):
        zu, auf, tor = c.get("position_closed", 0), c.get("position_open", 100), c.get("device_class") in GARAGE
        punkt(" Position", c.get("position_topic"), c.get("position_template"), c["set_position_topic"], c.get("set_position_template"),
              typ="zahl", min=min(zu, auf), max=max(zu, auf), toleranz=2, einheit="%", heikel=tor or None,
              geraeteart="andere" if tor else "rollladen")
    elif art == "number" and c.get("command_topic"):
        punkt("", c.get("state_topic"), c.get("value_template"), c["command_topic"], c.get("command_template"), typ="zahl",
              min=c.get("min", 1), max=c.get("max", 100), einheit=c.get("unit_of_measurement"))
    elif art == "select" and c.get("command_topic"):
        punkt("", c.get("state_topic"), c.get("value_template"), c["command_topic"], c.get("command_template"), typ="text")
    elif art == "climate" and c.get("temperature_command_topic"):
        punkt(" Solltemperatur", c.get("temperature_state_topic"), c.get("temperature_state_template"), c["temperature_command_topic"],
              c.get("temperature_command_template"), typ="zahl", min=c.get("min_temp", 7), max=c.get("max_temp", 35), toleranz=0.25,
              einheit="°C")
    elif art == "lock" and c.get("command_topic") and not c.get("command_template"):
        punkt(" verriegelt", c.get("state_topic"), c.get("value_template"), c["command_topic"], typ="schalter", heikel=True,
              an=c.get("payload_lock", "LOCK"), aus=c.get("payload_unlock", "UNLOCK"),
              meldet_an=c.get("state_locked", "LOCKED"), meldet_aus=c.get("state_unlocked", "UNLOCKED"))
    elif art == "sensor":
        punkt("", c.get("state_topic"), c.get("value_template"), typ="zahl" if c.get("unit_of_measurement") else "text",
              einheit=c.get("unit_of_measurement"))
    elif art == "binary_sensor":
        punkt("", c.get("state_topic"), c.get("value_template"), typ="schalter",
              **_abweichend(None, None, c.get("payload_on"), c.get("payload_off")))


def _abweichend(an, aus, meldet_an, meldet_aus):
    """Nur nennen, was RUSH nicht ohnehin so senden und verstehen würde."""
    e = {"an": None if an in ("ON", None) else als(an), "aus": None if aus in ("OFF", None) else als(aus)}
    e["meldet_an"] = als(meldet_an) if meldet_an is not None and str(meldet_an).lower() not in AN else None
    e["meldet_aus"] = als(meldet_aus) if meldet_aus is not None and str(meldet_aus).lower() not in AUS else None
    return e


def als(wert):
    """true aus JSON geht als true hinaus, nicht als True"""
    return str(wert).lower() if isinstance(wert, bool) else wert if isinstance(wert, (int, float, str)) else str(wert)


def _discovery(liste, topic, roh, _):
    if not (fund := HA.fullmatch(topic)) or not (daten := _json(roh)):
        return
    c = _lang(daten)
    if fund[1] != "device":
        _ha(liste, fund[1], c)
        return
    for teil in c.pop("components", {}).values():
        _ha(liste, (ganz := {**c, **_lang({**({"~": daten["~"]} if "~" in daten else {}), **teil})}).get("platform"), ganz)


# ---- Homie ----

def _homie_punkt(liste, topic, titel, art, format_, einheit, setzbar):
    mehr, typ = {}, {"boolean": "schalter", "integer": "zahl", "float": "zahl", "percent": "zahl", "enum": "text",
                     "string": "text"}.get(art)
    if not typ:
        return
    if typ == "schalter" and setzbar:
        mehr = {"an": "true", "aus": "false"}
    if typ == "zahl" and (fund := re.match(r"(-?[\d.]+)?:(-?[\d.]+)?", str(format_ or ""))):
        mehr = {k: dp.zahl(w) for k, w in (("min", fund[1]), ("max", fund[2])) if w}
    liste.dazu("Homie", titel, lesen=topic, setzen=f"{topic}/set" if setzbar else None, typ=typ, einheit=einheit, **mehr)


def _homie(liste, topic, roh, topics):
    if topic.endswith("/$datatype"):
        basis = topic.removesuffix("/$datatype")
        geraet = basis.rsplit("/", 2)[0]
        titel = " ".join(topics.get(f"{t}/$name") or t.split("/")[-1] for t in (geraet, basis))
        _homie_punkt(liste, basis, titel, roh, topics.get(f"{basis}/$format"), topics.get(f"{basis}/$unit"),
                     topics.get(f"{basis}/$settable") == "true")
    elif re.fullmatch(r".+/5/[^/]+/\$description", topic) and (daten := _json(roh)):
        basis = topic.removesuffix("/$description")
        for n, knoten in daten.get("nodes", {}).items():
            for p, x in knoten.get("properties", {}).items():
                titel = " ".join(str(t) for t in (daten.get("name") or basis.split("/")[-1], x.get("name") or p))
                _homie_punkt(liste, f"{basis}/{n}/{p}", titel, x.get("datatype"), x.get("format"), x.get("unit"), x.get("settable"))


# ---- Eigene Übersetzungen und bekannte Geräte ----

def _uebersetzungen(liste, werte, befehle):
    setzbar = {b["von"].removesuffix("/set"): b for b in befehle}
    for w in werte:
        if b := setzbar.get(w["nach"]):
            o = w.get("optionen") or {}
            grenzen = {k: o.get(k) for k in ("min", "max")} if w["typ"] == "zahl" else {}
            liste.dazu("Vereinheitlicht", w["nach"].removeprefix("haus/").replace("/", " "), lesen=w["nach"], setzen=b["von"],
                       typ=w["typ"], **grenzen)


def _ccu_jack(liste, topic, roh, _):
    if not (fund := re.fullmatch(r"(device|virtdev|sysvar)/status/(.+)", topic)) or not (daten := _json(roh)) or "v" not in daten:
        return
    ziel, letzter, wert = f"{fund[1]}/set/{fund[2]}", fund[2].split("/")[-1], daten["v"]
    gemein = {"lesen": topic, "feld": "v", "setzen": ziel}
    name = "CCU " + fund[2].replace("/", " ")
    if fund[1] == "sysvar" and isinstance(wert, (bool, int, float, str)):
        mehr = {"an": "true", "aus": "false"} if isinstance(wert, bool) else {}
        liste.dazu("CCU-Jack, Systemvariable", "Systemvariable " + fund[2], KEIN_SCHLOSS, **gemein, heikel=True,
                   typ="schalter" if isinstance(wert, bool) else "text" if isinstance(wert, str) else "zahl", **mehr)
    elif letzter == "STATE" and isinstance(wert, bool):
        liste.dazu("CCU-Jack", name, KEIN_SCHLOSS + " Ein Kontakt meldet zwar STATE, lässt sich aber nicht setzen.", **gemein,
                   heikel=True, typ="schalter", an="true", aus="false")
    elif letzter == "LEVEL" and _art(wert) == "zahl":
        liste.dazu("CCU-Jack", name, "Rollladen oder Licht? Bitte auswählen. "
                   "Bei Homematic IP meldet oft ein anderer Kanal, als geschaltet wird.", **gemein,
                   typ="zahl", min=0, max=100, toleranz=2, faktor=100, einheit="%")
    elif letzter in ("SET_POINT_TEMPERATURE", "SET_TEMPERATURE") and _art(wert) == "zahl":
        liste.dazu("CCU-Jack", name, **gemein, typ="zahl", min=4.5, max=30.5, toleranz=0.25, einheit="°C")


def _shelly(liste, topic, roh, _):
    if fund := re.fullmatch(r"(.+)/status/((switch|light|cover):\d+)", topic):
        daten, titel, ziel = _json(roh) or {}, re.sub("[/:]", " ", f"{fund[1]} {fund[2]}"), f"{fund[1]}/command/{fund[2]}"
        hinweis = "Am Shelly muss „MQTT Control“ eingeschaltet sein."
        if fund[3] == "cover" and "current_pos" in daten:
            liste.dazu("Shelly", titel, hinweis, lesen=topic, feld="current_pos", setzen=ziel, vorlage="pos,{wert}", typ="zahl", min=0,
                       max=100, toleranz=2, einheit="%", geraeteart="rollladen")
        elif fund[3] != "cover" and "output" in daten:
            liste.dazu("Shelly", titel, hinweis, lesen=topic, feld="output", setzen=ziel, typ="schalter", an="on", aus="off",
                       geraeteart="licht" if fund[3] == "light" else None)
    elif fund := re.fullmatch(r"(shellies/(.+)/roller/(\d+))/pos", topic):
        liste.dazu("Shelly", f"{fund[2]} roller {fund[3]}".replace("/", " "), lesen=topic, setzen=f"{fund[1]}/command/pos", typ="zahl",
                   min=0, max=100, toleranz=2, einheit="%", geraeteart="rollladen")
    elif fund := re.fullmatch(r"shellies/.+/(relay|light)/\d+", topic):
        liste.dazu("Shelly", topic.removeprefix("shellies/").replace("/", " "), lesen=topic, setzen=f"{topic}/command", typ="schalter",
                   an="on", aus="off", geraeteart="licht" if fund[1] == "light" else None)


def _tasmota(liste, topic, roh, _):
    if (fund := re.fullmatch(r"tele/(.+)/SENSOR", topic)) and (daten := _json(roh)):
        for k in [k for k, w in daten.items() if re.fullmatch(r"Shutter\d+", k) and "Position" in w]:
            liste.dazu("Tasmota", f"{fund[1]} Rollladen {k.removeprefix('Shutter')}", lesen=f"stat/{fund[1]}/RESULT", feld=f"{k}.Position",
                       ersatz=topic, ersatz_feld=f"{k}.Position", setzen=f"cmnd/{fund[1]}/ShutterPosition{k.removeprefix('Shutter')}",
                       typ="zahl", min=0, max=100, toleranz=2, einheit="%", geraeteart="rollladen")
    if not (fund := re.fullmatch(r"tele/(.+)/STATE", topic)) or not (daten := _json(roh)):
        return
    geraet, ausgaenge = fund[1], [k for k in daten if re.fullmatch(r"POWER\d*", k)]
    dimmbar = "Dimmer" in daten and len(ausgaenge) == 1
    namen = [liste.dazu("Tasmota", f"{geraet} {k.removeprefix('POWER')}".strip(), lesen=f"stat/{geraet}/{k}", ersatz=topic,
                        ersatz_feld=k, setzen=f"cmnd/{geraet}/{k}", typ="schalter",
                        geraeteart="licht" if dimmbar else None) for k in ausgaenge]
    if dimmbar and namen[0]:
        liste.dazu("Tasmota", f"{geraet} Helligkeit", lesen=f"stat/{geraet}/RESULT", feld="Dimmer", ersatz=topic, ersatz_feld="Dimmer",
                   setzen=f"cmnd/{geraet}/Dimmer", typ="zahl", min=0, max=100, toleranz=1, einheit="%", gehoert_zu=namen[0])


def _muster(liste, topics, muster):
    """Regeln aus der Oberfläche. Sie gehen vor, denn da hat jemand gesagt, was die Topics bedeuten."""
    for m in muster:
        ausdruck, rest = re.compile(m["lesen"]), {k: v for k, v in m.items() if k not in ("name", "lesen", "setzen", "titel")}
        for topic in topics:
            if not topic.endswith("/set") and (fund := ausdruck.fullmatch(topic)):
                titel = fund.expand(m.get("titel") or r"\1").strip() or topic
                liste.dazu(f"Regel {m['name']}", titel, lesen=topic, setzen=fund.expand(m["setzen"]), **rest)


def _skripte(liste, erkannt):
    """Was Skripte mit erkenne() gefunden haben. gehoert_zu nennt dort einen Titel, hier den Namen."""
    for skript, geraete in erkannt.items():
        namen = {}
        for e in sorted(geraete, key=lambda e: "gehoert_zu" in e):
            mehr = {k: v for k, v in e.items() if k not in ("titel", "gehoert_zu")}
            if "gehoert_zu" in e:
                if e["gehoert_zu"] not in namen:
                    continue
                mehr["gehoert_zu"] = namen[e["gehoert_zu"]]
            if name := liste.dazu(f"Skript {skript}", e["titel"], **mehr):
                namen[e["titel"]] = name


def _mit_set(liste, topics, benutzt):
    """X und X/set oder X/state und X/set: Das Muster ist verbreitet, aber der Inhalt ist geraten."""
    for topic, roh in topics.items():
        roh = roh.removeprefix(dp.UNTERWEGS)
        if topic.endswith("/set") or _json(roh) is not None or roh == "":
            continue
        typ, basis, mehr, hinweis = _art(roh), topic, {}, "Aus den Namen geraten. Bitte Art und Inhalt prüfen."
        ziel = f"{topic}/set"
        if topic.endswith("/state") and ziel not in topics:
            basis = topic.removesuffix("/state")
            ziel = f"{basis}/set"
            if typ == "zahl":      # set nimmt dort Befehle wie up und stop, die Höhe hat ihr eigenes Topic
                ziel, hinweis = f"{basis}/setLevel", "Aus den Namen geraten. Bitte prüfen, ob die Werte von 0 bis 100 gehen."
                mehr = {"min": 0, "max": 100, "toleranz": 2, "einheit": "%"}
        if ziel in topics and ziel not in benutzt:
            if typ == "schalter" and roh in ("true", "false", "on", "off"):      # manche Geräte achten auf Groß und Klein
                mehr = {"an": "true", "aus": "false"} if roh in ("true", "false") else {"an": "on", "aus": "off"}
            liste.dazu("Topic mit /set", basis.strip("/").replace("/", " "), hinweis, lesen=topic, setzen=ziel, typ=typ, **mehr)


def finde(topics, vorhanden, werte=(), befehle=(), muster=(), erkannt=None):
    """topics: {Topic: Text der letzten Nachricht}, vorhanden: {Name: Datenpunkt}. [{eintrag, quelle, hinweis, geraeteart}]"""
    liste = _Liste(vorhanden)
    _skripte(liste, erkannt or {})
    _muster(liste, topics, muster)
    _uebersetzungen(liste, werte, befehle)
    for erkenne in (_discovery, _homie, _ccu_jack, _shelly, _tasmota):
        for topic, roh in topics.items():
            try:
                erkenne(liste, topic, roh, topics)
            except (TypeError, ValueError, AttributeError, KeyError):      # am Broker kann alles Mögliche stehen
                continue
    _mit_set(liste, topics, {v["eintrag"].get("setzen") for v in liste.liste} | {e.get("setzen") for e in vorhanden.values()})
    return _mit_art(liste, vorhanden)


def nur_muster(topics, vorhanden, muster):
    liste = _Liste(vorhanden)
    _muster(liste, topics, [muster])
    return _mit_art(liste, vorhanden)


def _mit_art(liste, vorhanden):
    """Was nur geraten ist, steht nicht im Eintrag, sondern daneben."""
    alle = {**vorhanden, **{v["eintrag"]["name"]: v["eintrag"] for v in liste.liste}}
    for v in liste.liste:
        v["geraeteart"] = dp.geraeteart(v["eintrag"], alle)
    return liste.liste
