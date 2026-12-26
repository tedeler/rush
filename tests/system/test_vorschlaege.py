"""Datenpunkte aus dem erkennen, was am Broker liegt. Alle Geräte sind erfunden."""
import json
from typing import Any

import pytest

from haus import datenpunkte as dp
from haus import tabellen
from zentrale.vorschlaege import aehnliche, aus_topic, finde, nur_muster, passend, regel_aus, zur_frage


def punkte(topics: dict[str, Any], vorhanden: dict[str, Any] | None = None, **mehr: Any) -> dict[str, Any]:
    """{Name: Eintrag}, und jeder Vorschlag besteht die Prüfung der Tabelle"""
    texte = {t: w if isinstance(w, str) else json.dumps(w) for t, w in topics.items()}
    gefunden = {v["eintrag"]["name"]: v["eintrag"] for v in finde(texte, vorhanden or {}, **mehr)}
    for e in gefunden.values():
        tabellen._pruefe_datenpunkt(e, e["name"])
        assert "gehoert_zu" not in e or e["gehoert_zu"] in {**gefunden, **(vorhanden or {})}
    return gefunden


LAMPE = {"homeassistant/light/0x1/light/config": {
    "name": None, "schema": "json", "brightness": True, "stat_t": "z/lampe", "cmd_t": "z/lampe/set", "dev": {"name": "Stehlampe"}}}


def test_discovery_lampe_mit_helligkeit() -> None:
    p = punkte(LAMPE)
    assert dp.nachricht(p["stehlampe"], "ON") == '{"state":"ON"}'
    assert dp.nachricht(p["stehlampe_helligkeit"], 80) == '{"brightness":80}' and p["stehlampe_helligkeit"]["gehoert_zu"] == "stehlampe"


def test_vorhandenes_wird_nicht_noch_einmal_vorgeschlagen() -> None:
    p = punkte(LAMPE)
    da = {"meine": {**p["stehlampe"], "name": "meine"}}
    assert {n: e["gehoert_zu"] for n, e in punkte(LAMPE, da).items()} == {"stehlampe_helligkeit": "meine"}


def test_discovery_kurzformen_und_vorlagen() -> None:
    p = punkte({
        "homeassistant/switch/pumpe/config": {"~": "g/pumpe", "name": "Pumpe", "stat_t": "~/state", "cmd_t": "~/set", "pl_on": True,
                                              "pl_off": False, "val_tpl": "{{ value_json['relais'][0].an }}"},
        "homeassistant/climate/bad/config": {"name": "Bad", "temp_stat_t": "g/bad", "temp_stat_tpl": "{{ value_json.soll | float }}",
                                             "temp_cmd_t": "g/bad/soll/set", "temp_cmd_tpl": '{"soll": {{ value }} }', "max_temp": 28},
        "homeassistant/device/rollo/config": {"dev": {"name": "Rollo"}, "~": "g/rollo", "cmps": {
            "a": {"p": "cover", "pos_t": "~/pos", "set_pos_t": "~/pos/set"},
            "b": {"p": "sensor", "name": "Licht", "stat_t": "~/lux", "unit_of_meas": "lx"}}}})
    assert p["pumpe"]["lesen"] == "g/pumpe/state" and p["pumpe"]["feld"] == "relais.0.an" and dp.nachricht(p["pumpe"], "ON") == "true"
    assert dp.lies(p["pumpe"], "g/pumpe/state", {"relais": [{"an": False}]}) == "OFF"
    assert dp.nachricht(p["bad_solltemperatur"], 21.5) == '{"soll": 21.5 }' and p["bad_solltemperatur"]["max"] == 28
    assert dp.nachricht(p["rollo_position"], 40) == 40 and p["rollo_position"]["einheit"] == "%"
    assert p["rollo_licht"]["einheit"] == "lx" and "setzen" not in p["rollo_licht"]


def test_schloesser_und_tore_sind_heikel() -> None:
    p = punkte({
        "homeassistant/lock/a/config": {"name": "Eingang", "stat_t": "g/a", "cmd_t": "g/a/set"},
        "homeassistant/cover/b/config": {"name": "Einfahrt", "device_class": "garage", "pos_t": "g/b", "set_pos_t": "g/b/set"},
        "homeassistant/alarm_control_panel/c/config": {"name": "Anlage", "stat_t": "g/c", "cmd_t": "g/c/set"},
        "homeassistant/switch/d/config": {"name": "Sirene", "stat_t": "g/d", "cmd_t": "g/d/set"},
        "homeassistant/switch/e/config": {"name": "Lüfter", "stat_t": "g/e", "cmd_t": "g/e/set"}})
    assert {n: e.get("heikel", False) for n, e in p.items()} == {
        "eingang_verriegelt": True, "einfahrt_position": True, "sirene": True, "luefter": False}
    assert dp.nachricht(p["eingang_verriegelt"], "ON") == "LOCK" and dp.lies(p["eingang_verriegelt"], "g/a", "UNLOCKED") == "OFF"


@pytest.mark.parametrize("config", [
    {"stat_t": "a", "cmd_t": "b", "val_tpl": "{% if value > 3 %}ON{% endif %}"}, {"cmd_t": "b"}, {"stat_t": "a", "cmd_t": 5, "name": []},
    {"stat_t": "a", "cmd_t": "b", "ent_cat": "config"}, {"stat_t": 3, "cmd_t": "b"}, {"stat_t": "a/#", "cmd_t": "b"}, {}])
def test_unklares_wird_kein_vorschlag(config: dict[str, Any]) -> None:
    assert not [e for e in punkte({"homeassistant/switch/x/config": config}).values() if e.get("setzen") == "b"]


def test_kaputte_nachrichten_stoeren_nicht() -> None:
    p = punkte({"homeassistant/device/x/config": {"cmps": [1]}, "homie/5/x/$description": {"nodes": 3},
                "homeassistant/light/x/config": "[]", "a/status/switch:0": "nix", **LAMPE})
    assert "stehlampe" in p


def test_nur_lesende_bridges_bekommen_kein_topic_zum_setzen() -> None:
    p = punkte({"homeassistant/number/v/config": {"name": "Limit", "stat_t": "victron/x/limit", "cmd_t": "victron/x/limit/set"},
                "victron/a": "5", "victron/a/set": "5"})
    assert p and all("setzen" not in e for e in p.values())


def test_homie() -> None:
    p = punkte({
        "homie/ofenrohr/$name": "Klappe", "homie/ofenrohr/k/pos/$name": "Stellung", "homie/ofenrohr/k/pos/$datatype": "integer",
        "homie/ofenrohr/k/pos/$format": "0:100", "homie/ofenrohr/k/pos/$settable": "true", "homie/ofenrohr/k/pos": "3",
        "homie/5/licht/$description": {"name": "Licht", "nodes": {"n": {"properties": {
            "an": {"name": "An", "datatype": "boolean", "settable": True}, "watt": {"datatype": "float", "unit": "W"}}}}}})
    assert p["klappe_stellung"]["max"] == 100 and p["klappe_stellung"]["setzen"] == "homie/ofenrohr/k/pos/set"
    assert dp.nachricht(p["licht_an"], "OFF") == "false" and p["licht_an"]["lesen"] == "homie/5/licht/n/an"
    assert "setzen" not in p["licht_watt"]


def test_ccu_jack() -> None:
    p = punkte({"device/status/ABC0000001/1/STATE": {"v": True, "ts": 1, "s": 0}, "device/status/ABC0000002/1/LEVEL": {"v": 0.4},
                "device/status/ABC0000003/1/STATE": {"v": 1}, "device/status/ABC0000001/0/RSSI": {"v": 1}, "sysvar/status/123": {"v": 7}})
    assert set(p) == {"ccu_abc0000001_1_state", "ccu_abc0000002_1_level", "systemvariable_123"}
    schalter = p["ccu_abc0000001_1_state"]
    assert schalter["heikel"] and schalter["setzen"] == "device/set/ABC0000001/1/STATE" and dp.nachricht(schalter, "OFF") == "false"
    assert dp.lies(schalter, schalter["lesen"], {"v": False}) == "OFF"


def test_shelly_und_tasmota() -> None:
    p = punkte({"g/status/switch:0": {"id": 0, "output": False}, "g/status/cover:1": {"current_pos": 40}, "g/status/sys": {},
                "shellies/alt/relay/0": "on", "tele/dose/STATE": {"POWER": "ON", "Dimmer": 30},
                "tele/leiste/STATE": {"POWER1": "ON", "POWER2": "ON"}})
    assert dp.nachricht(p["g_switch_0"], "ON") == "on" and p["g_switch_0"]["setzen"] == "g/command/switch:0"
    assert dp.nachricht(p["g_cover_1"], 20) == "pos,20" and p["alt_relay_0"]["setzen"] == "shellies/alt/relay/0/command"
    assert dp.lies(p["dose"], "tele/dose/STATE", {"POWER": "ON"}) == "ON" and p["dose_helligkeit"]["gehoert_zu"] == "dose"
    assert {"leiste_1", "leiste_2"} <= set(p)


def test_uebersetzungen_und_set_topics() -> None:
    p = punkte({"g/x": "21.5", "g/x/set": "20", "g/y": "true", "g/y/set": "false", "g/z": "5"},
               werte=[{"von": "g/a", "nach": "haus/bad/heizung", "typ": "zahl", "optionen": {"max": 30}},
                      {"von": "g/b", "nach": "haus/b", "typ": "text"}],
               befehle=[{"von": "haus/bad/heizung/set", "nach": "g/a/set"}])
    assert p["bad_heizung"] == {"name": "bad_heizung", "titel": "bad heizung", "lesen": "haus/bad/heizung",
                                "setzen": "haus/bad/heizung/set", "typ": "zahl", "max": 30}
    assert p["g_x"]["typ"] == "zahl" and dp.nachricht(p["g_y"], "ON") == "true" and "g_z" not in p and "haus_b" not in p


def art(topics: dict[str, Any], **mehr: Any) -> dict[str, Any]:
    texte = {t: w if isinstance(w, str) else json.dumps(w) for t, w in topics.items()}
    return {v["eintrag"]["name"]: v["geraeteart"] for v in finde(texte, {}, **mehr)}


def test_geraeteart() -> None:
    assert art(LAMPE) == {"stehlampe": "licht", "stehlampe_helligkeit": "licht"}
    assert art({"shellies/a/roller/0/pos": "40", "shellies/b/light/0": "on", "shellies/c/relay/0": "on",
                "g/status/cover:0": {"current_pos": 1}, "tele/dose/STATE": {"POWER": "ON"},
                "tele/fenster/SENSOR": {"Shutter1": {"Position": 30}}, "device/status/A/1/LEVEL": {"v": 0.5}}) == {
        "a_roller_0": "rollladen", "b_light_0": "licht", "c_relay_0": None, "g_cover_0": "rollladen", "dose": None,
        "fenster_rollladen_1": "rollladen", "ccu_a_1_level": None}
    p = punkte({"shellies/a/roller/0/pos": "40", "tele/fenster/SENSOR": {"Shutter1": {"Position": 30}}})
    assert p["a_roller_0"]["setzen"] == "shellies/a/roller/0/command/pos"
    assert p["fenster_rollladen_1"]["setzen"] == "cmnd/fenster/ShutterPosition1"
    assert dp.lies(p["fenster_rollladen_1"], "stat/fenster/RESULT", {"Shutter1": {"Position": 70}}) == 70


@pytest.mark.parametrize("e, erwartet", [
    ({"titel": "Rolladen Küche"}, "rollladen"), ({"titel": "Rollläden"}, "rollladen"), ({"titel": "Deckenlampe"}, "licht"),
    ({"titel": "Rollladen", "geraeteart": "andere"}, None), ({"titel": "X", "geraeteart": "licht"}, "licht"),
    ({"titel": "Lichtschranke"}, None), ({"titel": "Garage Licht"}, None), ({"titel": "Pumpe"}, None)])
def test_geraeteart_aus_dem_namen(e: dict[str, str], erwartet: str | None) -> None:
    assert dp.geraeteart({"name": "x", "lesen": "a", "setzen": "b", "typ": "zahl", **e}, {}) == erwartet


REGEL = {"name": "laeden", "lesen": "^q/([^/]+)/(level)$", "setzen": r"q/\1/\2/set", "titel": r"Laden \1", "typ": "zahl", "min": 0,
         "max": 1, "geraeteart": "rollladen"}


def test_regel_trifft_mehrere_geraete() -> None:
    topics = {"q/kueche/level": "0.5", "q/kueche/level/set": "1", "q/bad/level": "1", "q/bad/temp": "20", "xq/a/level": "1",
              "q/garage/level": "0"}
    p = punkte(topics, muster=[REGEL])
    assert set(p) == {"laden_kueche", "laden_bad", "laden_garage"} and p["laden_bad"]["setzen"] == "q/bad/level/set"
    assert p["laden_garage"]["heikel"] and "heikel" not in p["laden_bad"] and p["laden_bad"]["geraeteart"] == "rollladen"
    assert set(punkte(topics, {"mein": {**p["laden_bad"], "name": "mein"}}, muster=[REGEL])) == {"laden_kueche", "laden_garage"}


@pytest.mark.parametrize("falsch, meldung", [
    ({"lesen": "q/("}, "reguläre Ausdruck"), ({"lesen": "q/.+"}, "runden Klammern"), ({"setzen": r"q/\3"}, "Gruppe 3"),
    ({"setzen": "q/set"}, "denselben Befehl"), ({"lesen": "((a+)+)/(b)"}, "anhalten"), ({"heikel": False}, "einzeln"),
    ({"setzen": r"victron/\1/set"}, "sendet RUSH nichts"), ({"setzen": r"q\d/\1"}, "Schrägstrich"), ({"geraeteart": "auto"}, "Geräteart"),
    ({"titel": r"\2 \9"}, "Gruppe 9")])
def test_falsche_regeln(falsch: dict[str, Any], meldung: str) -> None:
    with pytest.raises(tabellen.TabellenFehler, match=meldung):
        tabellen._pruefe_muster({**REGEL, **falsch}, "x")


def test_state_mit_set_und_setlevel() -> None:
    """So richtet man MQTT in FHEM oft ein. set_on heißt dort nur: Der Befehl ist unterwegs."""
    p = punkte({"/bus/LMP_A/state": "set_on", "/bus/LMP_A/set": "on",
                "/bus/ROL_B/state": "40", "/bus/ROL_B/set": "stop", "/bus/ROL_B/setLevel": "40",
                "/bus/ROL_C/state": "40", "/bus/ROL_C/set": "up", "/bus/KONTAKT/state": "closed"})
    assert set(p) == {"bus_lmp_a", "bus_rol_b"}       # bei C ist nicht zu sehen, wohin die Höhe gehört
    lampe, rollladen = p["bus_lmp_a"], p["bus_rol_b"]
    assert lampe["setzen"] == "/bus/LMP_A/set" and [dp.nachricht(lampe, w) for w in ("ON", "OFF")] == ["on", "off"]
    assert [dp.lies(lampe, "/bus/LMP_A/state", w) for w in ("set_on", "set_off", "on", "off")] == [None, None, "ON", "OFF"]
    assert rollladen["setzen"] == "/bus/ROL_B/setLevel" and dp.lies(rollladen, "/bus/ROL_B/state", "set_50") is None
    assert [dp.geraeteart(e, p) for e in (lampe, rollladen)] == ["licht", "rollladen"]


def test_regel_fuer_state_und_setlevel() -> None:
    regel = {"name": "laeden", "lesen": "/bus/(ROL_[^/]+)/state", "setzen": r"/bus/\1/setLevel", "typ": "zahl"}
    p = punkte({"/bus/ROL_C/state": "40", "/bus/LMP_A/state": "on"}, muster=[regel])
    assert p["rol_c"]["setzen"] == "/bus/ROL_C/setLevel" and len(p) == 1


def test_umrechnen() -> None:
    e = punkte({"device/status/A/1/LEVEL": {"v": 0.4}})["ccu_a_1_level"]
    assert dp.lies(e, e["lesen"], {"v": 0.4}) == 40 and dp.nachricht(e, 40) == 0.4 and dp.nachricht(e, 100) == 1
    umgekehrt = {"name": "x", "lesen": "x", "setzen": "y", "typ": "zahl", "faktor": -1, "versatz": 100, "min": 0, "max": 100}
    assert dp.lies(umgekehrt, "x", 30) == 70 and dp.nachricht(umgekehrt, 70) == 30
    with pytest.raises(tabellen.TabellenFehler, match="Faktor 0"):
        tabellen._pruefe_datenpunkt({**umgekehrt, "faktor": 0}, "x")


def test_geraete_aus_skripten() -> None:
    lampe = tabellen.Geraet("Lampe", "q/l", "q/l/set", typ="schalter", geraeteart="licht").eintrag
    hell = tabellen.Geraet("Hell", "q/h", "q/h/set", gehoert_zu="Lampe").eintrag
    fremd = tabellen.Geraet("Fremd", "q/f", "q/f/set", gehoert_zu="Gibt es nicht").eintrag
    tor = tabellen.Geraet("Tor", "q/t", "q/t/set", geraeteart="rollladen").eintrag
    akku = tabellen.Geraet("Akku", "victron/x").eintrag
    p = punkte({}, erkannt={"a.py": [hell, lampe, fremd, tor, akku]})
    assert set(p) == {"lampe", "hell", "tor", "akku"} and p["hell"]["gehoert_zu"] == "lampe" and p["tor"]["heikel"]
    with pytest.raises(tabellen.TabellenFehler, match="Typ"):
        tabellen.Geraet("X", "a", typ="zal")


FHEM = {"/bus/LMP_A/state": "on", "/bus/LMP_B/state": "set_off", "/bus/LMP_B/set": "off", "/bus/FENSTER_A/state": "closed",
        "/bus/ROL_A/state": "40", "/bus/ROL_B/state": "100", "/bus/ROL_B/setLevel": "100", "/bus/ROL_C/state": "0", "/bus/ROL_C/set": "up"}


def einer(topic: str, topics: dict[str, str] = FHEM, vorhanden: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    da, neu = aus_topic(topic, topics, vorhanden or {})
    assert not da and len(neu) == 1
    tabellen._pruefe_datenpunkt(neu[0]["eintrag"], topic)
    return neu[0]


@pytest.mark.parametrize("topic,setzen,lesen,regel_setzen,treffer", [
    ("/bus/LMP_A/state", "/bus/LMP_A/set", "/bus/(LMP_[^/]+)/state", r"/bus/\1/set", ["LMP_A", "LMP_B"]),
    ("/bus/LMP_B/set", "/bus/LMP_B/set", "/bus/(LMP_[^/]+)/state", r"/bus/\1/set", ["LMP_A", "LMP_B"]),
    ("/bus/ROL_A/state", "/bus/ROL_A/setLevel", "/bus/(ROL_[^/]+)/state", r"/bus/\1/setLevel", ["ROL_A", "ROL_B", "ROL_C"])])
def test_aus_einem_topic_wird_geraet_und_regel(topic: str, setzen: str, lesen: str, regel_setzen: str, treffer: list[str]) -> None:
    """Wohin ein Befehl geht, zeigt notfalls ein Nachbar, bei dem schon einmal geschaltet wurde."""
    v = einer(topic)
    assert v["eintrag"]["setzen"] == setzen and v["geraeteart"] == ("licht" if "LMP" in topic else "rollladen")
    regel = regel_aus(v, FHEM, [{"name": "lampen"}])
    tabellen._pruefe_muster(regel, "x")
    assert (regel["lesen"], regel["setzen"]) == (lesen, regel_setzen) and regel["typ"] == v["eintrag"]["typ"] and \
        regel["name"] in ("lampen_2", "rolllaeden")
    assert [x["eintrag"]["titel"] for x in nur_muster(FHEM, {}, regel)] == treffer


def test_ohne_sichtbaren_befehl_nur_lesen() -> None:
    """Bei ROL_C war nur set zu sehen. Dorthin gehört keine Höhe."""
    topics = {t: w for t, w in FHEM.items() if not t.endswith("/setLevel") and t != "/bus/LMP_B/set"}
    for topic in ("/bus/LMP_A/state", "/bus/ROL_C/state"):
        v = einer(topic, topics)
        assert "setzen" not in v["eintrag"] and "noch nicht zu sehen" in v["hinweis"]
        assert "_[^/]+)/state" in regel_aus(v, topics)["lesen"]


def test_aus_json() -> None:
    topics = {"z/a": '{"linkquality": 90, "helle": 7, "state": "ON"}', "z/a/set": "",
              "z/b": '{"state": "OFF"}', "z/c": '{"temperatur": 21}'}
    v = einer("z/a", topics)
    assert v["eintrag"]["feld"] == "state" and dp.nachricht(v["eintrag"], "OFF") == '{"state": "OFF"}'
    regel = regel_aus(v, topics)
    assert (regel["lesen"], regel["setzen"], regel["feld"]) == ("z/([^/]+)", r"z/\1/set", "state")
    assert {x["eintrag"]["lesen"] for x in nur_muster(topics, {}, regel)} >= {"z/a", "z/b"}


def test_schon_bestaetigt_oder_nichts_zu_machen() -> None:
    lampe = einer("/bus/LMP_A/state")["eintrag"]
    assert aus_topic("/bus/LMP_A/state", FHEM, {lampe["name"]: lampe}) == (lampe["name"], [])
    topics = {"a/leer": "", "a/liste": "[1]", "a/json": '{"zeit": 1}', "b/set": "on", "haus/szene/film": "ON"}
    assert all(aus_topic(t, topics, {}) == (None, []) for t in [*topics, "weg"])
    nur = einer("victron/x/state", {"victron/x/state": "1", "victron/x/set": "1"})
    assert "setzen" not in nur["eintrag"] and regel_aus(nur, {}) is None


def test_regel_wird_an_den_treffern_geprueft() -> None:
    """Was der Mensch in der Regel falsch hat, zeigt der Broker: Art, on statt ON und das Topic zum Setzen."""
    lampen = {"lesen": "/bus/(LMP_.*)/state", "setzen": "", "typ": "zahl"}
    assert passend(lampen, FHEM) == {"typ": "schalter", "geraeteart": "licht", "setzen": r"/bus/\1/set", "an": "on", "aus": "off"}
    laeden = passend({"lesen": "/bus/(ROL_[^/]+)/state", "setzen": r"/bus/\1/set", "typ": "schalter"}, FHEM)
    assert laeden["setzen"] == r"/bus/\1/setLevel" and (laeden["typ"], laeden["max"]) == ("zahl", 100)
    assert passend({"lesen": "nichts/(.*)", "setzen": "", "typ": "zahl"}, FHEM) == {}
    assert passend({"lesen": "z/(.*)", "setzen": "", "typ": "zahl", "feld": "s"}, {"z/a": '{"s": true}', "z/b": '{"x": 1}'}) == {
        "typ": "schalter", "an": "true", "aus": "false"}
    assert aehnliche("/bus/(LAMPE_.*)/state", FHEM)[0].startswith("/bus/") and aehnliche("weg/(.*)", FHEM) == []
    assert zur_frage("", "Was ist mit fenster_a?", FHEM)[0] == "/bus/FENSTER_A/state"
