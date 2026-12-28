"""Der Zustand von RUSH auf einen Blick und daraus alles, was Aufmerksamkeit braucht.

Übersicht und Benachrichtigungen benutzen dieselbe Liste, damit beide nie etwas anderes sagen.
"""
import ast
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from zentrale import ordner, tabellen
from zentrale.ablage import SERVER, WURZEL, aktiv
from zentrale.hosts import TOPIC, wort
from zentrale.hosts import titel as hosttitel
from zentrale.motor import SYSTEMREGEL
from zentrale.ruhe import ALLES

if TYPE_CHECKING:       # ablauf braucht selbst lage
    from zentrale.ablauf import Zentrale

_GELESEN: dict[str, tuple[str, str]] = {}


def beschreibung(quelltext: str) -> tuple[str, str]:
    try:
        text = ast.get_docstring(ast.parse(quelltext)) or ""
    except SyntaxError:
        text = ""
    titel, _, rest = text.partition("\n")
    return titel.strip().rstrip("."), " ".join(rest.split())


async def _skripte(z: "Zentrale", dateien: dict[str, str]) -> list[dict[str, Any]]:
    aus = set(tabellen.lies(await z.repo.datei("main", tabellen.AUS)) or [])
    liste = []
    for pfad, blob in dateien.items():
        if not pfad.startswith("skripte/regeln/") or not pfad.endswith(".py"):
            continue
        name = Path(pfad).name
        if (merker := _GELESEN.get(blob)) is None:
            merker = _GELESEN[blob] = beschreibung(await z.repo.datei("main", pfad) or "")
        fehler = z.motor.fehler.get(name)
        frisch = fehler and (name not in z.motor.geladen or time.time() - fehler["zeit"] < 3600)
        zustand = "aus" if name in aus else "fehler" if frisch else "läuft" if name in z.motor.geladen else "wartet"
        liste.append({"datei": name, "ordner": ordner.von(pfad), "titel": merker[0] or name, "text": merker[1], "an": name not in aus,
                      "zustand": zustand, "fehler": fehler, "geladen": z.motor.geladen.get(name),
                      "zuletzt": z.laeufe.zuletzt.get(name),
                      "getestet": f"skripte/tests/test_{name}" in dateien})
    return sorted(liste, key=lambda s: s["titel"].lower())


async def stand(z: "Zentrale") -> dict[str, Any]:
    meldungen = z.beobachter.ueberwachung()
    dateien = await z.repo.dateien("main", "skripte")
    skripte = await _skripte(z, dateien)
    topics = tabellen.lies(await z.repo.datei("main", tabellen.TOPICS))
    dienste = tabellen.lies(await z.repo.datei("main", tabellen.DIENSTE))
    wache, b = [], z.beobachter

    def zustand(art: str, s: dict[str, Any] | None, name: str) -> dict[str, Any]:
        """Solange nach einem Neustart noch nichts feststeht, gilt die letzte Meldung am Broker."""
        if s and s["zustand"] != "unbekannt":
            return {"zustand": s["zustand"], "zeit": s["zeit"]}
        letzte: dict[str, Any] = meldungen.get(f"{art}/{name}", {"zustand": "unbekannt", "zeit": None})
        return letzte

    def alarm(zustand: str, beginn: float | None, frist: float) -> float | None:
        return beginn + frist if b.verbunden and beginn and zustand != "gestört" else None

    for d in dienste.get("dienste") or []:
        p, versuche = z.ueberwachung.dienste.get(d["name"]), d.get("fehlversuche", 3)
        wache.append({"art": "dienst", "name": d["name"], "ziel": d.get("http") or d.get("tcp"),
                      **(m := zustand("dienst", p, d["name"]))})
        if p and p["geprueft"]:
            wache[-1].update(geprueft=p["geprueft"], fehler=p["fehler"], fehlversuche=versuche, grund=p["grund"],
                             alarm_um=p["geprueft"] + (versuche - p["fehler"]) * d.get("alle", 60)
                             if p["fehler"] and m["zustand"] != "gestört" else None)
        if p and (c := p["zertifikat"]):
            wache.append({"art": "zertifikat", "name": d["name"], "ziel": wache[-1]["ziel"], "bis": c["gueltig"].bis or None,
                          "zustand": c["zustand"], "zeit": c["zeit"], "grund": c["grund"]})
    for g in dienste.get("gruppen") or []:
        wache.append({"art": "gruppe", "name": g["name"], "ziel": g["topic"], "stumm_nach": g["stumm_nach"],
                      "neustart": g.get("neustart", False),
                      **(m := z.waechter.stand.get(g["name"], {"zustand": "unbekannt", "zeit": None})),
                      "alarm_um": alarm(m["zustand"], max(b.gruppen.get(g["topic"]) or 0, b.verbunden_seit),
                                        g["stumm_nach"])})
    for e in topics.get("werte") or []:
        if "stumm_nach" in e:
            name = e["nach"].removeprefix("haus/")
            wache.append({"art": "geraet", "name": name, "ziel": e["von"], "stumm_nach": e["stumm_nach"],
                          **(m := zustand("geraet", z.ueberwachung.geraete.get(name), name)),
                          "alarm_um": alarm(m["zustand"], z.ueberwachung.frist_seit(name), e["stumm_nach"])})
    for g in dienste.get("grenzwerte") or []:
        x = z.ueberwachung.grenzwerte.get(g["name"])
        wache.append({"art": "grenzwert", "name": g["name"], "ziel": g["topic"], "wert": x.anzeige() if x else "",
                      "grund": x.grund if x else "",
                      **zustand("grenzwert", {"zustand": x.zustand, "zeit": x.zeit} if x else None, g["name"])})
    hosts, schlimmste = z.hosts.stand(), z.hosts.sensoren()
    wache += [{"art": "host", "name": h["name"], "ziel": TOPIC + h["name"], "zustand": schlimmste[f"host/{h['name']}"][1],
               "zeit": h["zeit"]} for h in hosts]
    for host in hosts:
        for x in host["stoerungen"]:
            x["ruhe"] = z.stoerungen.grund(f"host/{host['name']}/{x['teil']}")
    for w in wache:
        pfad = f"{w['art']}/{w['name']}"
        w.update(ruhe=z.stoerungen.grund(pfad), stumm=z.ruhe.bis(pfad), **z.alarme.stand(pfad))
    m = z.einstellungen["mqtt"]
    return {
        "version": z.nummer, "sha": aktiv()["aktiv"], "lauf": WURZEL.name, "vorgang": z.vorgang,
        "startet_neu": z.neustart.is_set() or bool(aktiv().get("probe")),
        "motor": {"zustand": z.motor.zustand, "seit": z.motor.seit, "neustarts": z.motor.neustarts,
                  "systemfehler": z.motor.fehler.get(SYSTEMREGEL)},
        "mqtt": {"eingerichtet": bool(m["host"]), "host": m["host"], "verbunden": z.beobachter.verbunden,
                 "fehler": z.beobachter.fehler, "topics": len(z.beobachter.topics), "nur_lesen": m["nur_lesen"]},
        "influx": {"eingerichtet": bool(z.einstellungen["influx"]["url"]), **z.motor.influx.get("", {}),
                   "weitere": [{"name": n, **z.motor.influx.get(n, {})} for n in z.einstellungen["influx_weitere"]]},
        "jetzt": time.time(), "wache": wache, "hosts": hosts, "skripte": skripte, "ordner": sorted(ordner.alle(dateien), key=str.casefold),
        "uebersetzt": len(topics.get("werte") or []),
        "server": {k: {"name": n, "eingerichtet": bool(z.einstellungen["git"][k]["url"]),
                       **{x: y for x, y in z.server.get(k, {}).items() if x != "pruefung"}}
                   for k, n in SERVER.items()},
        "stumm_bis": z.ruhe.bis(ALLES),
        "alarme_zurueckgesetzt": z.alarme.zurueckgesetzt,
        "neustart": {"an": z.einstellungen["neustart"]["an"], "letzter": z.waechter.neustart["letzter"],
                     "fehler": z.waechter.neustart["fehler"]},
        "quelle": z.quelle, "update": z.einstellungen["update"], "letzter_abgleich": z.letzter_abgleich,
        "image_neu_bauen": z.image_veraltet(), "protokoll": z.protokoll.nummer, "laeufe": z.laeufe.stand,
        "benachrichtigung": z.benachrichtiger.stand()}


def lage(s: dict[str, Any]) -> dict[str, Any]:
    """{Schlüssel: Punkt} aus stand(). zustand ist schlecht, gut oder unklar, etwa solange nach einem Neustart noch nichts
    gemeldet wurde. Was nur eine Warnung ist, hat zusätzlich stufe=warnung."""
    punkte = {}

    def punkt(schluessel: str, zustand: str, titel: str, text: str | None = "", seite: str = "uebersicht", **mehr: Any) -> None:
        punkte[schluessel] = {"zustand": zustand, "titel": titel, "text": text or "", "seite": seite, **mehr}

    m, b = s["motor"], s["mqtt"]
    punkt("motor", {"abgestürzt": "schlecht", "läuft": "gut"}.get(m["zustand"], "unklar"), "Die Skripte laufen nicht",
          "HABApp wurde unerwartet beendet und startet gleich neu.", "protokoll/system")
    if m["systemfehler"]:
        punkt("system", "schlecht", "Vereinheitlichung oder Szenen melden einen Fehler", m["systemfehler"]["text"],
              "protokoll/system")
    if b["eingerichtet"]:
        punkt("broker", "gut" if b["verbunden"] else "schlecht" if b["fehler"] else "unklar",
              "Keine Verbindung zum Broker", b["fehler"], "einstellungen/mqtt")
    ziele = [("InfluxDB", s["influx"])] if s["influx"]["eingerichtet"] else []
    for titel, i in ziele + [(f"InfluxDB {i['name']}", i) for i in s["influx"]["weitere"]]:
        wartend = i.get("wartend", 0)
        punkt(f"influx/{i.get('name', '')}", "schlecht" if i.get("fehler") else "gut" if i.get("zuletzt") else "unklar",
              f"{titel} nimmt keine Werte an", f"{i.get('fehler')}. {wartend} {'Wert wartet' if wartend == 1 else 'Werte warten'}"
              ", bis es wieder geht.", "einstellungen/influx" + (f"/{i['name']}" if i.get("name") else ""))
    for k in s["skripte"]:
        if k["zustand"] == "fehler":      # ob es behoben ist, zeigt erst der nächste Auslöser, deshalb nie „gut“
            punkt(f"skript/{k['datei']}", "schlecht", f"{k['titel']} meldet einen Fehler", k["fehler"]["text"],
                  f"skripte/{k['datei']}")
    for w in s["wache"]:
        # Die Liste der Alarme stimmt auch ohne Broker und bei „Nur zuhören“, die Meldungen per MQTT nicht
        alarm = next((a for a in w["alarme"][:1] if a["ende"] is None), None)
        art, grund = w["art"], alarm and alarm["grund"]
        titel, text = {
            "dienst": (f"{w['name']} ist nicht erreichbar", [w["ziel"], grund]),
            "zertifikat": (f"Zertifikat von {w['name']} {w.get('grund') or grund}", [w["ziel"]]),
            "grenzwert": (f"{w['name']}: {'Warnung' if w.get('zustand') == 'warnung' else 'kritisch'}", [w.get("grund") or grund]),
        }.get(art, (f"{w['name']} meldet sich nicht mehr", [w["ziel"], grund]))
        # Ohne Broker ist jedes Gerät stumm, das ist dann nicht sein Fehler
        unklar = art in ("geraet", "gruppe", "host") and not b["verbunden"] or w.get("ruhe") and w["zustand"] != "ok"      # stummgeschaltet
        punkt(f"{art}/{w['name']}", "unklar" if unklar else "schlecht" if alarm else "gut", titel,
              ", ".join(filter(None, text)), "ueberwachung", zeit=alarm and alarm["beginn"], stufe=w.get("zustand"))
    for h in s["hosts"]:
        for x in h["stoerungen"]:
            punkt(f"host/{h['name']}/{x['teil']}", "schlecht" if b["verbunden"] and h["zustand"] == "ok" and not x["ruhe"] else "unklar",
                  hosttitel(h["name"], x["teil"]) + f": {'Warnung' if x['stufe'] == 'warnung' else wort(x['teil'])}", x["grund"],
                  "ueberwachung", stufe=x["stufe"])
    for k, v in {"rush": {"name": "RUSH", "eingerichtet": True, **s["quelle"]}, **s["server"]}.items():
        if v["eingerichtet"]:
            zustand = v.get("zustand")
            punkt(f"server/{k}", "unklar" if not zustand else "gut" if zustand in ("ok", "verfuegbar") else "schlecht",
                  f"{v['name']}: {v.get('text')}", "Der bisherige Stand läuft weiter.", "versionen" if k == "rush" else "versionen/eigenes")
    for k in s["benachrichtigung"]["kanaele"]:
        if k["fehler"]:
            punkt(f"kanal/{k['kanal']}", "schlecht", f"Zustellung per {k['name']} gestört", k["fehler"],
                  f"einstellungen/{k['kanal']}")
    return punkte


def probleme(s: dict[str, Any]) -> list[dict[str, Any]]:
    """Alles Schlechte mit stufe warnung oder gestört"""
    return [{**{k: p.get(k) for k in ("titel", "text", "seite", "zeit")}, "stufe": "warnung" if p.get("stufe") == "warnung" else "gestört"}
            for p in lage(s).values() if p["zustand"] == "schlecht"]
