"""Erkennt Datenpunkte an dem, was am Broker liegt. Das sind Vorschläge: Übernommen wird nur, was der Mensch bestätigt.

Gelesen werden Home Assistant Discovery, Homie 3 bis 5, die eigenen Übersetzungen und die Muster von CCU-Jack, Shelly und Tasmota,
dazu jedes Topic, zu dem es auch eines mit /set am Ende gibt, und die Paare state und set oder setLevel, wie sie in FHEM üblich sind.
"""
import json
import re
from collections.abc import Collection, Iterable, Sequence
from typing import Any

from haus import datenpunkte as dp
from haus.tabellen import EIGENE, MUSTERFELDER, NUR_LESEN
from haus.wandeln import AN, AUS, FeldFehlt, feld_lesen, zahl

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


def kennung(text: str) -> str:
    text = text.lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return (text if text[:1].isalpha() else f"punkt_{text}")[:56].strip("_")


def _json(roh: str) -> dict[str, Any] | None:
    try:
        daten = json.loads(roh)
    except (ValueError, TypeError, RecursionError):
        return None
    return daten if isinstance(daten, dict) else None


def _feld(vorlage: str | None) -> tuple[bool, str | None]:
    """(geht, Feld) aus einer Vorlage von Home Assistant. Was sich nicht sicher deuten lässt, wird kein Vorschlag."""
    if not vorlage or not isinstance(vorlage, str) or WERT.fullmatch(vorlage.strip()):
        return not vorlage or isinstance(vorlage, str), None
    if not (fund := PFAD.fullmatch(vorlage.strip())):
        return False, None
    return True, ".".join(a or b or c or d for a, b, c, d in re.findall(r"\.(\w+)|\['([^']+)'\]|\[\"([^\"]+)\"\]|\[(\d+)\]", fund[1]))


def _senden(vorlage: str | None) -> tuple[bool, str | None]:
    """(geht, Vorlage mit {wert})"""
    if not vorlage:
        return True, None
    text = WERT.sub("{wert}", str(vorlage))
    return "{wert}" in text and "{{" not in text and "{%" not in text, None if text == "{wert}" else text


def _ohne_leeres(**e: Any) -> dict[str, Any]:
    return {k: v for k, v in e.items() if v not in (None, "")}


def _art(wert: Any) -> str | None:
    if isinstance(wert, bool) or str(wert).strip().lower() in (AN | AUS) - {"0", "1"}:
        return "schalter"
    try:
        zahl(wert)
        return "zahl"
    except ValueError:
        return "text"


class _Liste:
    """Sammelt Vorschläge. Was es schon gibt oder RUSH nicht setzen darf, fällt heraus."""

    def __init__(self, vorhanden: dict[str, dict[str, Any]]) -> None:
        self.liste: list[dict[str, Any]] = []
        self.namen = set(vorhanden)
        self.belegt = {self._schluessel(e): n for n, e in vorhanden.items()}

    @staticmethod
    def _schluessel(e: dict[str, Any]) -> tuple[str, str | None, str | None]:
        return e["lesen"], e.get("feld"), e.get("setzen")

    def dazu(self, quelle: str, titel: str, hinweis: str | None = None, **e: Any) -> str | None:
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

def _lang(daten: dict[str, Any]) -> dict[str, Any]:
    aus = {KURZ.get(k, k): v for k, v in daten.items()}
    basis = aus.pop("~", None)
    if isinstance(basis, str):
        for k, v in aus.items():
            if k.endswith("topic") and isinstance(v, str):
                aus[k] = basis + v[1:] if v.startswith("~") else v[:-1] + basis if v.endswith("~") else v
    return aus


def _ha(liste: _Liste, art: str | None, c: dict[str, Any]) -> None:
    if c.get("entity_category") or c.get("enabled_by_default") is False:
        return
    geraet: dict[str, Any] = c["device"] if isinstance(c.get("device"), dict) else {}
    titel = " ".join(dict.fromkeys(str(t) for t in (geraet.get("name"), c.get("name")) if t)) or str(c.get("object_id") or art)

    def punkt(zusatz: str, lesen: Any, vorlage: str | None, setzen: Any = None, senden: str | None = None,
              roh: str | None = None, **mehr: Any) -> str | None:
        geht_lesen, feld = _feld(vorlage)
        geht_senden, fertig = (True, roh) if roh else _senden(senden)
        if lesen and geht_lesen and geht_senden:
            return liste.dazu("Home Assistant Discovery", titel + zusatz, lesen=lesen, feld=feld, setzen=setzen, vorlage=fertig, **mehr)
        return None

    def schalter(**mehr: Any) -> str | None:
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


def _abweichend(an: Any, aus: Any, meldet_an: Any, meldet_aus: Any) -> dict[str, Any]:
    """Nur nennen, was RUSH nicht ohnehin so senden und verstehen würde."""
    e = {"an": None if an in ("ON", None) else als(an), "aus": None if aus in ("OFF", None) else als(aus)}
    e["meldet_an"] = als(meldet_an) if meldet_an is not None and str(meldet_an).lower() not in AN else None
    e["meldet_aus"] = als(meldet_aus) if meldet_aus is not None and str(meldet_aus).lower() not in AUS else None
    return e


def als(wert: Any) -> str | int | float:
    """true aus JSON geht als true hinaus, nicht als True"""
    return str(wert).lower() if isinstance(wert, bool) else wert if isinstance(wert, (int, float, str)) else str(wert)


def _discovery(liste: _Liste, topic: str, roh: str, _: dict[str, str]) -> None:
    if not (fund := HA.fullmatch(topic)) or not (daten := _json(roh)):
        return
    c = _lang(daten)
    if fund[1] != "device":
        _ha(liste, fund[1], c)
        return
    for teil in c.pop("components", {}).values():
        _ha(liste, (ganz := {**c, **_lang({**({"~": daten["~"]} if "~" in daten else {}), **teil})}).get("platform"), ganz)


# ---- Homie ----

def _homie_punkt(liste: _Liste, topic: str, titel: str, art: str, format_: str | None, einheit: str | None, setzbar: bool | None) -> None:
    mehr: dict[str, Any] = {}
    typ = {"boolean": "schalter", "integer": "zahl", "float": "zahl", "percent": "zahl", "enum": "text",
                     "string": "text"}.get(art)
    if not typ:
        return
    if typ == "schalter" and setzbar:
        mehr = {"an": "true", "aus": "false"}
    if typ == "zahl" and (fund := re.match(r"(-?[\d.]+)?:(-?[\d.]+)?", str(format_ or ""))):
        mehr = {k: zahl(w) for k, w in (("min", fund[1]), ("max", fund[2])) if w}
    liste.dazu("Homie", titel, lesen=topic, setzen=f"{topic}/set" if setzbar else None, typ=typ, einheit=einheit, **mehr)


def _homie(liste: _Liste, topic: str, roh: str, topics: dict[str, str]) -> None:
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

def _uebersetzungen(liste: _Liste, werte: Sequence[dict[str, Any]], befehle: Sequence[dict[str, Any]]) -> None:
    setzbar = {b["von"].removesuffix("/set"): b for b in befehle}
    for w in werte:
        if b := setzbar.get(w["nach"]):
            o = w.get("optionen") or {}
            grenzen = {k: o.get(k) for k in ("min", "max")} if w["typ"] == "zahl" else {}
            liste.dazu("Vereinheitlicht", w["nach"].removeprefix("haus/").replace("/", " "), lesen=w["nach"], setzen=b["von"],
                       typ=w["typ"], **grenzen)


def _ccu_jack(liste: _Liste, topic: str, roh: str, _: dict[str, str]) -> None:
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


def _shelly(liste: _Liste, topic: str, roh: str, _: dict[str, str]) -> None:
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


def _tasmota(liste: _Liste, topic: str, roh: str, _: dict[str, str]) -> None:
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


def _muster(liste: _Liste, topics: dict[str, str], muster: Sequence[dict[str, Any]]) -> None:
    """Regeln aus der Oberfläche. Sie gehen vor, denn da hat jemand gesagt, was die Topics bedeuten."""
    for m in muster:
        ausdruck, rest = re.compile(m["lesen"]), {k: v for k, v in m.items() if k not in ("name", "lesen", "setzen", "titel")}
        for topic in topics:
            if not topic.endswith("/set") and (fund := ausdruck.fullmatch(topic)):
                titel = fund.expand(m.get("titel") or r"\1").strip() or topic
                liste.dazu(f"Regel {m['name']}", titel, lesen=topic, setzen=fund.expand(m["setzen"]), **rest)


def _skripte(liste: _Liste, erkannt: dict[str, list[dict[str, Any]]]) -> None:
    """Was Skripte mit erkenne() gefunden haben. gehoert_zu nennt dort einen Titel, hier den Namen."""
    for skript, geraete in erkannt.items():
        namen: dict[str, str | None] = {}
        for e in sorted(geraete, key=lambda e: "gehoert_zu" in e):
            mehr = {k: v for k, v in e.items() if k not in ("titel", "gehoert_zu")}
            if "gehoert_zu" in e:
                if e["gehoert_zu"] not in namen:
                    continue
                mehr["gehoert_zu"] = namen[e["gehoert_zu"]]
            if name := liste.dazu(f"Skript {skript}", e["titel"], **mehr):
                namen[e["titel"]] = name


def _mit_set(liste: _Liste, topics: dict[str, str], benutzt: Collection[str | None]) -> None:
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


def finde(topics: dict[str, str], vorhanden: dp.Punkte, werte: Sequence[dict[str, Any]] = (), befehle: Sequence[dict[str, Any]] = (),
          muster: Sequence[dict[str, Any]] = (), erkannt: dict[str, list[dict[str, Any]]] | None = None) -> list[dict[str, Any]]:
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


def nur_muster(topics: dict[str, str], vorhanden: dict[str, dict[str, Any]], muster: dict[str, Any]) -> list[dict[str, Any]]:
    liste = _Liste(vorhanden)
    _muster(liste, topics, [muster])
    return _mit_art(liste, vorhanden)


def _mit_art(liste: _Liste, vorhanden: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Was nur geraten ist, steht nicht im Eintrag, sondern daneben."""
    alle = {**vorhanden, **{v["eintrag"]["name"]: v["eintrag"] for v in liste.liste}}
    for v in liste.liste:
        v["geraeteart"] = dp.geraeteart(v["eintrag"], alle)
    return liste.liste


# ---- Aus einem Topic der Live-Ansicht ----

NEBENBEI = re.compile(r"(time|timestamp|ts|last_seen|zeit|datum|date|uptime|linkquality|rssi|battery|voltage)", re.I)
VORSILBE = re.compile(r"[^\W\d_]{2,}[_-]")      # LMP_ in LMP_Flur


def _bestes_feld(daten: dict[str, Any]) -> tuple[str, Any] | None:
    """(Feld, Wert), am liebsten etwas zum Schalten, dann eine Zahl"""
    alle = [(k, w) for k, w in daten.items() if isinstance(w, (bool, int, float, str)) and w != "" and not NEBENBEI.fullmatch(k)
            and "." not in k]
    for art in ("schalter", "zahl", "text"):
        if passt := next(((k, w) for k, w in alle if _art(w) == art), None):
            return passt
    return None


def _ziel(topic: str, typ: str | None, topics: dict[str, str]) -> tuple[str | None, bool]:
    """(Topic zum Setzen, ob es schon zu sehen war). Notfalls so, wie es ein Nachbar macht."""
    basis = topic.removesuffix("/state")
    enden = ("/setLevel", "/set") if typ == "zahl" else ("/set",)
    kandidaten = list(dict.fromkeys([f"{topic}/set"] + ([basis + e for e in enden] if basis != topic else [])))
    if da := [k for k in kandidaten if k in topics]:
        # Zahlen gehören bei state und set nach setLevel, set nimmt dort Befehle wie up und stop
        if typ != "zahl" or da[0] != f"{basis}/set" or basis == topic:
            return da[0], True
        return None, False
    if "/" not in basis.strip("/"):
        return None, False
    ordner = basis.rsplit("/", 1)[0] + "/"
    # Heißt das Gerät LMP_Flur, zählt nur ein anderes mit LMP_, sonst bekäme auch ein Fensterkontakt ein Topic zum Setzen
    start = ordner + (f[0] if (f := VORSILBE.match(basis[len(ordner):])) else "")
    for k in kandidaten:
        ende = k.removeprefix(basis)
        if typ == "zahl" and basis != topic and ende == "/set":
            continue
        for t in topics:
            if t.startswith(start) and t.endswith(ende) and "/" not in (nachbar := t[len(ordner):].removesuffix(ende)) and nachbar \
                    and ordner + nachbar + topic.removeprefix(basis) in topics:
                return k, False
    return None, False


def _geraten(liste: _Liste, topic: str, topics: dict[str, str]) -> None:
    """Für ein Topic, das keiner der bekannten Arten entspricht"""
    roh = topics[topic].removeprefix(dp.UNTERWEGS)
    daten, feld, wert = _json(roh), None, roh
    if daten is not None:
        if not (fund := _bestes_feld(daten)):
            return
        feld, wert = fund
    elif roh == "" or roh.lstrip().startswith("["):
        return
    typ, klein = _art(wert), str(als(wert))
    mehr: dict[str, Any] = {}
    setzen, gesehen = _ziel(topic, typ, topics)
    if typ == "schalter" and klein in ("true", "false", "on", "off"):
        mehr = {"an": "true", "aus": "false"} if klein in ("true", "false") else {"an": "on", "aus": "off"}
    if typ == "zahl" and setzen and setzen.endswith("/setLevel"):
        mehr = {"min": 0, "max": 100, "toleranz": 2, "einheit": "%"}
    if feld and setzen:
        mehr["vorlage"] = json.dumps({feld: "{wert}"}, ensure_ascii=False)
        if typ == "zahl" or isinstance(wert, bool):
            mehr["vorlage"] = mehr["vorlage"].replace('"{wert}"', "{wert}")
    hinweis = ("Aus den Namen geraten. Bitte Art und Inhalt prüfen." if gesehen else
               "Das Topic zum Setzen ist von einem ähnlichen Gerät abgeleitet. Bitte prüfen." if setzen else
               "Ein Topic zum Setzen war noch nicht zu sehen. Schalte das Gerät einmal oder trage es ein, sonst lässt es sich nur lesen.")
    liste.dazu("Live-Ansicht", topic.removesuffix("/state").strip("/").replace("/", " "), hinweis, lesen=topic, feld=feld, setzen=setzen,
               typ=typ, **mehr)


def _ausdruck(text: str) -> str:
    return re.sub(r"([.^$*+?{}\[\]\\|()])", r"\\\1", text)


def regel_aus(v: dict[str, Any], topics: dict[str, str], muster: Sequence[dict[str, Any]] = ()) -> dict[str, Any] | None:
    """Eine Regel für alle Geräte, deren Topics so aussehen wie die dieses Vorschlags, oder None.

    Welcher Teil des Pfads das Gerät nennt, zeigt sich daran, bei welchem es die meisten ähnlichen Topics gibt."""
    e = v["eintrag"]
    if "ersatz" in e or "gehoert_zu" in e or v["quelle"].startswith(("Regel ", "Skript ")):
        return None
    teile, ziel, beste = e["lesen"].split("/"), e["setzen"].split("/") if "setzen" in e else None, None
    aehnlich = [t.split("/") for t, roh in topics.items() if t != e["lesen"] and t.count("/") == len(teile) - 1 and (
        roh.startswith(dp.UNTERWEGS) or dp.lies({**e, "lesen": t}, t, _json(roh) if "feld" in e else roh) is not None)]
    for i, teil in enumerate(teile):
        if not teil or (teil not in ziel if ziel else i == len(teile) - 1):
            continue
        namen = {t[i] for t in aehnlich if t[:i] + t[i + 1:] == teile[:i] + teile[i + 1:] and t[i]}
        if namen and (beste is None or len(namen) > len(beste[1])):
            beste = i, namen
    if not beste:
        return None
    i, namen = beste
    vorsilbe = f[0] if (f := VORSILBE.match(teile[i])) and any(n.startswith(f[0]) for n in namen) else ""
    fest = [_ausdruck(t) for t in teile]
    fest[i] = f"({_ausdruck(vorsilbe)}[^/]+)"
    regel = {k: w for k, w in e.items() if k in MUSTERFELDER and k != "titel"}
    name = basis = {"rollladen": "rolllaeden", "licht": "lampen"}.get(v.get("geraeteart") or "") or \
        kennung(vorsilbe or teile[0] or teile[1])
    nr = 1
    while name in {m["name"] for m in muster}:
        nr += 1
        name = f"{basis}_{nr}"
    if ziel:
        j = i if i < len(ziel) and ziel[i] == teile[i] else ziel.index(teile[i])
        regel["setzen"] = "/".join(r"\1" if n == j else t.replace("\\", "\\\\") for n, t in enumerate(ziel))
    if e["typ"] != "text":
        regel["geraeteart"] = v.get("geraeteart") or "andere"
    return {"name": name, "lesen": "/".join(fest), "typ": e["typ"], **regel}


def aus_topic(topic: str, topics: dict[str, str], vorhanden: dp.Punkte, werte: Sequence[dict[str, Any]] = (),
              befehle: Sequence[dict[str, Any]] = (), muster: Sequence[dict[str, Any]] = (),
              erkannt: dict[str, list[dict[str, Any]]] | None = None) -> tuple[str | None, list[dict[str, Any]]]:
    """(Name eines schon bestätigten Datenpunkts oder None, neue Vorschläge) zu einem Topic, egal ob es meldet oder setzt"""
    def gehoert(e: dict[str, Any]) -> bool:
        return topic in (e["lesen"], e.get("ersatz"), e.get("setzen"))
    neu = [v for v in finde(topics, vorhanden, werte, befehle, muster, erkannt) if gehoert(v["eintrag"])]
    da = next((n for n, e in vorhanden.items() if gehoert(e)), None)
    if neu or da:
        return da, neu
    liste = _Liste(vorhanden)
    if topic.endswith(("/set", "/setLevel")):
        basis = topic.rsplit("/", 1)[0]
        topic = next((t for t in (basis, f"{basis}/state") if t in topics), "")
    if topic in topics:
        _geraten(liste, topic, topics)
    return None, _mit_art(liste, vorhanden)


# ---- Hilfe beim Schreiben einer Regel ----

def _haeufigstes(werte: Iterable[Any]) -> Any:
    werte = [w for w in werte if w is not None]
    return max(dict.fromkeys(werte), key=werte.count) if werte else None


def passend(m: dict[str, Any], topics: dict[str, str]) -> dict[str, Any]:
    """Was bei den Treffern dieser Regel am Broker zu sehen ist, in den Feldern einer Regel: {typ, geraeteart, an, aus, setzen, ...}"""
    ausdruck, typen, arten, texte, ziele, zahlen = re.compile(m["lesen"]), [], [], set(), [], []
    for topic, roh in topics.items():
        if topic.endswith(("/set", "/setLevel")) or not (fund := ausdruck.fullmatch(topic)):
            continue
        roh, daten = roh.removeprefix(dp.UNTERWEGS), _json(roh)
        if daten is not None:
            try:
                wert = feld_lesen(daten, m["feld"]) if m.get("feld") else (_bestes_feld(daten) or ("", None))[1]
            except FeldFehlt:
                continue
        else:
            wert = roh
        if wert in (None, "") or isinstance(wert, dict | list):
            continue
        typen.append(typ := _art(wert))
        texte.add(str(als(wert)))
        if typ == "zahl":
            zahlen.append(zahl(wert))
        arten.append(dp.geraeteart({"name": topic, "lesen": topic, "setzen": topic, "typ": "zahl", "heikel": False}, {}))
        ziel, gesehen = _ziel(topic, typ, topics)
        if ziel and gesehen and fund[1]:
            ziele.append(ziel.replace("\\", "\\\\").replace(fund[1], r"\1", 1))
    if not (typ := _haeufigstes(typen)):
        return {}
    aus = {"typ": typ}
    if (art := _haeufigstes(arten)) and typ != "text":
        aus["geraeteart"] = art
    if (setzen := _haeufigstes(ziele)) and r"\1" in setzen:
        aus["setzen"] = setzen
    if typ == "schalter":
        aus |= next(({"an": an, "aus": ab} for an, ab in (("on", "off"), ("true", "false")) if texte & {an, ab}), {"an": "ON", "aus": "OFF"}
                    if texte & {"ON", "OFF"} else {})
    if typ == "zahl" and art and 1 < max(zahlen) <= 100 and min(zahlen) >= 0:
        aus |= {"min": 0, "max": 100, "toleranz": 2, "einheit": "%"}
    return aus


def aehnliche(lesen: str, topics: dict[str, str]) -> list[str]:
    """Topics, die so anfangen wie der feste Teil des Ausdrucks. Hilft, wenn eine Regel nichts trifft."""
    fund = re.match(r"(?:\\[^\w]|[^\\.^$*+?{}\[\]|()])*", lesen)
    fest = fund[0].replace("\\", "") if fund else ""
    while len(fest) > 1:
        if passt := sorted((t for t in topics if t.lower().startswith(fest.lower())), key=lambda t: t.endswith(("/set", "/setLevel"))):
            return passt
        fest = fest[:-1]
    return []


def zur_frage(lesen: str, frage: str, topics: dict[str, str], anzahl: int = 40) -> list[str]:
    """Die Topics, die eine KI kennen muss, um bei dieser Regel zu helfen"""
    worte = {w for w in re.findall(r"[^\W_]{3,}", frage.lower())}
    nah = {t: i for i, t in enumerate(aehnliche(lesen, topics))} if lesen else {}
    return sorted(topics, key=lambda t: (-sum(w in t.lower() for w in worte), nah.get(t, len(nah)), t))[:anzahl]
