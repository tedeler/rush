"""Bedient die Weboberfläche in einem echten Browser. Braucht requirements-dev.txt, im Betrieb wird das übersprungen."""
import asyncio
import json
import os
import re
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any

import pytest
from ruamel.yaml import YAML

from ausfall import wege
from host import verbindung
from umgebung import SKRIPT, Umgebung, warte_bis

if TYPE_CHECKING:
    from playwright.async_api import Dialog, Page, Route

playwright = pytest.importorskip("playwright.async_api")
pytestmark = pytest.mark.skipif(bool(os.environ.get("ZENTRALE_IM_TEST")), reason="läuft schon im Systemtest")
expect = playwright.expect
SEITEN = ["Übersicht", "Live", "Skripte", "Szenen", "Topics", "Überwachung", "Laufzeit", "Versionen", "Protokoll", "Einstellungen"]


class KiErsatz(BaseHTTPRequestHandler):
    """Antwortet wie Anthropic und ergänzt im Skript eine Zeile"""

    def _antworte(self, art: str, inhalt: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", art)
        self.end_headers()
        self.wfile.write(inhalt.encode())

    def do_GET(self) -> None:
        self._antworte("application/json", '{"id": "x", "type": "model", "display_name": "x", "created_at": "2026-01-01T00:00:00Z"}')

    def do_POST(self) -> None:
        gefragt = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["messages"][0]["content"]
        neu = "<skript>" in gefragt and gefragt.split("<skript>\n")[1].split("</skript>")[0].replace("pass", "self.log.info('geht')")
        text = json.dumps({"erklaerung": "Schreibt jetzt ins Protokoll.", "skript": neu, "test": None} if neu else {
            "erklaerung": "Klein geschrieben.", "regel": {
                "name": "lampen", "lesen": "teil2/(teil3_[^/]+)/state", "setzen": r"teil2/\1/set", "typ": "schalter", "geraeteart": "licht",
                "angaben": [{"feld": "an", "wert": "on"}, {"feld": "aus", "wert": "off"}]}})
        nachricht = {"id": "m", "type": "message", "role": "assistant", "model": "x", "content": [], "stop_reason": None,
                     "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}
        self._antworte("text/event-stream", "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in (
            {"type": "message_start", "message": nachricht},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 5}},
            {"type": "message_stop"})))

    def log_message(self, *_: str) -> None:
        pass


@pytest.fixture(scope="module")
def rush(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Umgebung]:
    ki = ThreadingHTTPServer(("127.0.0.1", 0), KiErsatz)
    threading.Thread(target=ki.serve_forever, daemon=True).start()
    umgebung = Umgebung(tmp_path_factory.mktemp("rush"), quelle=True, RUSH_KI_URL=f"http://127.0.0.1:{ki.server_port}")
    yield umgebung
    umgebung.ende()
    ki.shutdown()


@pytest.fixture
async def seite(rush: Umgebung) -> AsyncIterator["Page"]:
    """Angemeldet auf der Übersicht. Jeder Fehler im JavaScript lässt den Test scheitern."""
    async with playwright.async_playwright() as p:
        # CHROMIUM: ein schon vorhandener Browser statt dem von „playwright install“
        browser = await p.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)
        s, fehler = await browser.new_page(locale="de-DE"), []
        s.on("pageerror", lambda f: fehler.append(str(f)))
        s.on("console", lambda m: fehler.append(m.text) if m.type == "error" else None)
        await s.goto(f"http://127.0.0.1:{rush.port}/")
        await s.get_by_label("Passwort").fill("geheim123")
        await s.get_by_role("button", name="Anmelden").click()
        await expect(s.get_by_role("navigation", name="Bereiche")).to_be_visible()
        yield s
        await browser.close()
    assert fehler == []


async def test_alle_seiten_oeffnen(seite: "Page") -> None:
    navi = seite.get_by_role("navigation", name="Bereiche")
    for name in SEITEN:
        await navi.get_by_role("link", name=re.compile(f"^{name}")).click()
        await expect(seite).to_have_title(f"{name} – RUSH")
        await expect(seite.locator("main h1").first).to_be_visible()
        await expect(seite.get_by_role("button", name="Noch einmal versuchen")).to_have_count(0)


async def test_skript_aus_vorlage_live_schalten(seite: "Page", rush: Umgebung) -> None:
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Skripte").click()
    await seite.get_by_role("button", name="Aus Vorlage").click()
    await seite.get_by_role("dialog").get_by_text("Leeres Skript").click()
    await seite.get_by_label("Dateiname").fill("probe")
    await seite.get_by_role("button", name="Weiter").click()
    await expect(seite.get_by_role("heading", name="probe.py")).to_be_visible()
    await seite.get_by_role("button", name="Testen und live schalten").click()
    await expect(seite.locator("main")).to_contain_text(re.compile(r"Alle \d+ Tests grün"), timeout=60000)
    assert "probe.py" in [s["datei"] for s in rush.status()["skripte"]]


async def test_texte_aus_skripten_werden_nicht_als_html_gelesen(seite: "Page", rush: Umgebung) -> None:
    assert rush.speichere("html.py", SKRIPT.format(titel="<img src=x onerror=alert(1)>"))["ok"]
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Skripte").click()
    await expect(seite.get_by_text("<img src=x onerror=alert(1)>")).to_be_visible()


async def test_doku_der_befehle(seite: "Page", rush: Umgebung) -> None:
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Skripte").click()
    await seite.get_by_role("link", name="Doku", exact=True).click()
    await expect(seite).to_have_title("Doku für Skripte – RUSH")
    await expect(seite.locator(".doku-schritt").first).to_contain_text("from haus.regel import Regel")
    artikel = seite.locator("article:visible")
    alle = await artikel.count()
    await seite.get_by_label("Doku durchsuchen").fill("influxdb")
    await expect(artikel).to_have_count(1)
    await expect(artikel).to_contain_text("self.influx(")
    await seite.get_by_label("Doku durchsuchen").fill("gibtesnicht")
    await expect(seite.get_by_text("Dazu gibt es keinen Befehl.")).to_be_visible()
    await seite.get_by_label("Doku durchsuchen").fill("")
    await expect(artikel).to_have_count(alle)
    await seite.get_by_role("navigation", name="Inhalt der Doku").get_by_role("link", name="gebuendelt").click()
    await expect(seite.locator("#doku-gebuendelt")).to_be_in_viewport()


async def test_skripte_in_ordnern(seite: "Page", rush: Umgebung) -> None:
    assert rush.speichere("flur.py", SKRIPT.format(titel="Flurlicht"))["ok"]
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Skripte").click()
    await seite.get_by_role("button", name="Neuer Ordner").click()
    await seite.get_by_role("dialog").get_by_label("Name").fill("Licht")
    await seite.get_by_role("button", name="Anlegen").click()
    licht = seite.locator('[data-ordner="Licht"]')
    await expect(licht).to_contain_text("leer", timeout=60000)

    # mit der Maus hinein, per Dialog in einen neuen Ordner
    await seite.locator("li", has=seite.get_by_text("Flurlicht", exact=True)).last.drag_to(licht)
    await expect(licht.get_by_text("Flurlicht", exact=True)).to_be_visible(timeout=60000)
    assert rush.api("datei?pfad=skripte/regeln/Licht/flur.py")["blob"]
    await seite.get_by_role("button", name="Flurlicht in einen Ordner verschieben").click()
    await seite.get_by_role("dialog").locator("select").select_option(label="Neuer Ordner …")
    await seite.get_by_label("Name des neuen Ordners").fill("Küche")
    await seite.get_by_role("button", name="Verschieben", exact=True).click()
    kueche = seite.locator('[data-ordner="Küche"]')
    await expect(kueche.get_by_text("Flurlicht", exact=True)).to_be_visible(timeout=60000)

    # Ordner in Ordner, zugeklappt bleibt zugeklappt
    await seite.get_by_role("button", name="Ordner Küche ändern").click()
    await seite.get_by_label("Liegt in").select_option("Licht")
    await seite.get_by_role("button", name="Speichern").click()
    tief = licht.locator('[data-ordner="Licht/Küche"]')
    await expect(tief.get_by_text("Flurlicht", exact=True)).to_be_visible(timeout=60000)
    await tief.locator(".ordner-name").click()
    await expect(tief.get_by_text("Flurlicht", exact=True)).to_have_count(0)
    await seite.reload()
    await expect(tief.locator(".ordner-name")).to_have_attribute("aria-expanded", "false")

    # Bearbeiten und Speichern im Ordner
    await tief.locator(".ordner-name").click()
    await tief.get_by_role("link", name="Flurlicht").click()
    await expect(seite.locator("main")).to_contain_text("Licht / Küche")
    await seite.locator(".cm-content").first.click()
    await seite.keyboard.press("Control+End")
    await seite.keyboard.type("# neu")
    await seite.get_by_role("button", name="Testen und live schalten").click()
    await expect(seite.locator("main")).to_contain_text(re.compile(r"Alle \d+ Tests grün"), timeout=60000)
    assert rush.api("datei?pfad=skripte/regeln/Licht/K%C3%BCche/flur.py")["inhalt"].endswith("# neu\n")


async def test_credits_nennen_autor_und_projekt(seite: "Page") -> None:
    await seite.get_by_role("link", name="Credits").click()
    await expect(seite).to_have_title("Credits – RUSH")
    await expect(seite.get_by_role("link", name="she – smart home engine")).to_have_attribute(
        "href", "https://github.com/hobbyquaker/she")
    await expect(seite.get_by_text("Sebastian Raff (hobbyquaker)")).to_be_visible()


async def oeffne_einstellung(seite: "Page", name: str) -> None:
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Einstellungen").click()
    await seite.locator("main").get_by_role("link", name=re.compile(f"^{name}")).first.click()
    await expect(seite.get_by_role("heading", name=name, level=1)).to_be_visible()


async def test_jede_einstellung_hat_eine_seite(seite: "Page") -> None:
    for name in ("MQTT-Broker", "InfluxDB", "GitHub", "Gitea", "KI-Hilfe", "Was gemeldet wird", "E-Mail", "Signal", "Neustart des Brokers",
                 "Autoupdate", "Feiertage", "Passwort"):
        await oeffne_einstellung(seite, name)
        await expect(seite.locator("main form").get_by_role("button").first).to_be_visible()


async def test_tagesbericht_einstellen(seite: "Page", rush: Umgebung) -> None:
    await oeffne_einstellung(seite, "Was gemeldet wird")
    await seite.get_by_label("Uhrzeit").fill("07:30")
    await seite.get_by_role("button", name="Speichern").click()
    await expect(seite.get_by_text("Gespeichert", exact=True)).to_be_visible()
    gespeichert = rush.api("einstellungen")["benachrichtigung"]
    assert gespeichert["bericht"] and gespeichert["bericht_um"] == "07:30"


async def test_bundesland_waehlen(seite: "Page", rush: Umgebung) -> None:
    await oeffne_einstellung(seite, "Feiertage")
    await expect(seite.locator("main")).not_to_contain_text("Reformationstag")
    await seite.get_by_label("Bundesland").select_option(label="Sachsen")
    await seite.get_by_role("button", name="Speichern").click()
    await expect(seite.locator("main")).to_contain_text("Reformationstag")
    assert rush.api("einstellungen")["feiertage"]["land"] == "SN"
    warte_bis(lambda: rush.status()["motor"]["zustand"] == "läuft")


async def test_baukasten_kennt_arbeitstage(seite: "Page") -> None:
    await seite.goto(seite.url.split("#")[0] + "#live")
    kasten = seite.get_by_label("Baukasten")
    await kasten.get_by_role("button", name="+ Uhrzeit").first.click()
    await kasten.get_by_role("button", name="+ Tag").click()
    await kasten.get_by_label("Heute ist").select_option(label="freier Tag")
    await kasten.locator("section").last.get_by_role("button", name="+ Nachricht").click()
    await kasten.get_by_label("Topic").fill("haus/probe/set")
    await expect(kasten).to_contain_text("Wenn es 07:30 Uhr ist, und nur, solange heute ein freier Tag ist, dann ON an haus/probe/set.")


async def test_stack_fuer_den_ausfallwaechter(seite: "Page", rush: Umgebung) -> None:
    await oeffne_einstellung(seite, "Wenn RUSH ausfällt")
    await expect(seite.locator("main")).to_contain_text("Dafür zuerst E-Mail oder Signal einrichten.")

    async def mit_email(route: "Route") -> None:
        antwort = await route.fetch()
        d = await antwort.json()
        d["email"].update(an=True, host="smtp.example.org", nutzer="a@example.org", hat_passwort=True, absender="a@example.org",
                          empfaenger=["b@example.org", "c@example.org"])
        await route.fulfill(response=antwort, json=d)
    await seite.route("**/api/einstellungen", mit_email)
    await seite.reload()
    umgebung = YAML(typ="safe").load(await seite.locator("main pre").inner_text())["services"]["rush-ausfall"]["environment"]
    assert umgebung.pop("EMAIL_PASSWORT") == "HIER DAS PASSWORT EINTRAGEN" and umgebung["RUSH_URL"] == f"http://127.0.0.1:{rush.port}"
    email = wege({**{k: str(v) for k, v in umgebung.items()}, "EMAIL_PASSWORT": "x"})["email"]
    assert email["empfaenger"] == ["b@example.org", "c@example.org"]


async def test_hosts_und_container(seite: "Page", rush: Umgebung) -> None:
    host = {"name": "docker1", "zustand": "ok", "zeit": 1, "cpu": 12.5, "ram": {"prozent": 91, "gb": 8}, "ohne": [],
            "platten": {"System": {"prozent": 96, "frei_gb": 4, "gb": 100}},
            "container": {"web": {"zustand": "running", "neustarts": 0, "seit": 1}, "<b>db": {"zustand": "exited", "neustarts": 2}},
            "stoerungen": [{"teil": "ram", "stufe": "warnung", "grund": ""}, {"teil": "platte/System", "stufe": "gestört", "grund": ""},
                           {"teil": "container/<b>db", "stufe": "gestört", "grund": "beendet mit Code 1"}]}

    async def mit_host(route: "Route") -> None:
        antwort = await route.fetch()
        await route.fulfill(response=antwort, json={**await antwort.json(), "hosts": [host]})
    await seite.route("**/api/status", mit_host)
    await seite.reload()
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Überwachung").click()
    karte = seite.locator(".host")
    await expect(karte).to_contain_text("Gestört")
    await expect(karte.locator(".voll")).to_contain_text("96 %")
    await expect(karte.locator(".knapp")).to_contain_text("91 %")
    await karte.get_by_text("1 von 2 Containern laufen, gestört: <b>db").click()
    zeilen = karte.get_by_role("listitem")
    await expect(zeilen.first).to_contain_text("beendet mit Code 1")
    await karte.get_by_role("button", name="Mehr zu docker1").click()
    await seite.get_by_role("menuitem", name="Stumm für 1 Tag").click()
    await expect(seite.get_by_text("Stummgeschaltet")).to_be_visible()
    await zeilen.last.get_by_role("button", name="Kein Alarm").click()
    await expect(seite.get_by_text("web gibt keinen Alarm mehr")).to_be_visible(timeout=60000)
    assert "web" in rush.api("datei?pfad=skripte/tabellen/dienste.yml")["inhalt"]


async def test_uebersicht_trennt_warnungen_von_problemen(seite: "Page") -> None:
    def eintrag(titel: str, stufe: str) -> dict[str, Any]:
        return {"titel": titel, "text": "", "seite": "ueberwachung", "zeit": None, "stufe": stufe}
    liste = [eintrag("truhe: Warnung", "warnung"), eintrag("nas ist nicht erreichbar", "gestört")]

    async def mit_problemen(route: "Route") -> None:
        antwort = await route.fetch()
        s = await antwort.json()
        await route.fulfill(response=antwort, json={**s, "probleme": liste, "mqtt": {**s["mqtt"], "eingerichtet": True}})
    await seite.route("**/api/status", mit_problemen)
    await seite.reload()
    kopf, zeilen = seite.locator(".lage"), seite.locator(".abschnitt", has_text="Das braucht Aufmerksamkeit").get_by_role("listitem")
    await expect(kopf.get_by_role("heading")).to_have_text("1 Problem, 1 Warnung")
    await expect(kopf).to_have_class("lage schlecht")
    await expect(zeilen).to_contain_text(["nas ist nicht erreichbar", "truhe: Warnung"])       # das Schlimmere zuerst
    await expect(zeilen.nth(0).locator(".z")).to_have_class("z schlecht")
    await expect(zeilen.nth(1).locator(".z")).to_have_class("z achtung")

    del liste[1]
    await expect(kopf.get_by_role("heading")).to_have_text("1 Warnung")
    await expect(kopf).to_have_class("lage achtung")


async def test_stack_fuer_den_host_helfer(seite: "Page") -> None:
    await seite.route("**/api/einstellungen", mit_broker)
    await oeffne_einstellung(seite, "Hosts und Container")
    await seite.get_by_label("Name des Hosts").fill("nas")
    stack = YAML(typ="safe").load(await seite.locator("pre").inner_text())["services"]["rush-host"]
    umgebung = {k: str(v) for k, v in stack["environment"].items()}
    assert umgebung.pop("HOST") == "nas" and umgebung["MQTT_PASSWORT"].startswith("HIER")
    v = verbindung(umgebung)
    assert (v["hostname"], v["port"], v["username"]) == ("mqtt.example.org", 8883, "rush") and v["tls_context"]


async def mit_broker(route: "Route") -> None:
    antwort = await route.fetch()
    daten = await antwort.json()
    daten["mqtt"].update(host="mqtt.example.org", port=8883, tls=True, nutzer="rush")
    await route.fulfill(response=antwort, json=daten)


async def test_alarme_zuruecksetzen(seite: "Page", rush: Umgebung) -> None:
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Überwachung").click()
    await expect(seite.get_by_text("Alarme noch nie zurückgesetzt")).to_be_visible()
    await seite.get_by_role("button", name="Alarme zurücksetzen").click()
    await seite.get_by_role("dialog").get_by_role("button", name="Zurücksetzen").click()
    await expect(seite.get_by_text(re.compile(r"Alarme zuletzt zurückgesetzt: \d+\. .* \d{4}.*\d\d:\d\d"))).to_be_visible()
    assert rush.status()["alarme_zurueckgesetzt"] > 1e9


async def test_grenzwert_anlegen_aendern_loeschen(seite: "Page", rush: Umgebung) -> None:
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Überwachung").click()
    await seite.get_by_role("button", name="Grenzwert hinzufügen").click()
    d = seite.get_by_role("dialog")
    await d.get_by_label("Name").fill("truhe")
    await d.get_by_label("Topic", exact=False).first.fill("haus/keller/truhe")
    await expect(d.get_by_text("Zu diesem Topic war noch keine Nachricht zu sehen.")).to_be_visible()
    await d.get_by_label("Warnung über").fill("viel")
    await d.get_by_role("button", name="Testen und live schalten").click()
    await expect(d.get_by_role("alert")).to_contain_text("ist keine Zahl")
    await d.get_by_label("Warnung über").fill("-15,5")
    await d.get_by_label("Einheit").fill("°C")
    await d.get_by_label("Kritisches sofort melden").uncheck()
    await d.get_by_role("button", name="Testen und live schalten").click()
    await expect(d).to_have_count(0, timeout=60000)
    zeile = seite.locator("li", has_text="haus/keller/truhe")
    await expect(zeile).to_contain_text("Noch keine Meldung")
    assert rush.api("tabellen")["grenzwerte"] == [
        {"name": "truhe", "topic": "haus/keller/truhe", "warnung_ueber": -15.5, "einheit": "°C", "sofort": False}]
    await zeile.get_by_role("button", name="truhe", exact=True).click()
    await seite.get_by_role("dialog").get_by_role("button", name="Löschen").click()
    await expect(zeile).to_have_count(0, timeout=60000)


async def test_wartung_und_stummschalten(seite: "Page", rush: Umgebung) -> None:
    assert rush.api("tabellen/dienste", {"eintrag": {"name": "nas", "tcp": "127.0.0.1:1"}})["ok"]
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Überwachung").click()
    await seite.get_by_role("button", name="Mehr zu nas").click()
    await seite.get_by_role("menuitem", name="Stumm für 8 Stunden").click()
    zeile = seite.locator("li", has_text="127.0.0.1:1")
    await expect(zeile).to_contain_text("Stumm bis")
    await seite.get_by_role("button", name="Mehr zu nas").click()
    await seite.get_by_role("menuitem", name="Nicht mehr stummschalten").click()
    await expect(zeile).not_to_contain_text("Stumm bis")
    await seite.get_by_role("button", name="Alles stummschalten").click()
    await seite.get_by_role("menuitem", name="Stumm für 1 Stunde").click()
    await seite.get_by_role("button", name="Nicht mehr stummschalten").click()
    await expect(seite.get_by_text("Die ganze Überwachung ist stumm")).to_have_count(0)

    await seite.get_by_role("button", name="Wartung hinzufügen").click()
    d = seite.get_by_role("dialog")
    await d.get_by_label("Name").fill("nacht")
    await d.get_by_label("Von").fill("22:00")
    await d.get_by_label("Mo", exact=True).uncheck()
    await d.get_by_label("Gilt für").select_option("Ausgewählte Einträge")
    await d.get_by_role("button", name="Testen und live schalten").click()
    await expect(d.get_by_role("alert")).to_contain_text("mindestens einen Eintrag")
    await d.get_by_label("nas").check()
    await d.get_by_role("button", name="Testen und live schalten").click()
    await expect(d).to_have_count(0, timeout=60000)
    assert rush.api("tabellen")["wartung"] == [
        {"name": "nacht", "von": "22:00", "bis": "04:00", "tage": ["di", "mi", "do", "fr", "sa", "so"], "fuer": ["dienst/nas"]}]
    # Mit dem Dienst verschwindet auch die Wartung, die nur für ihn galt
    assert rush.api("tabellen/dienste", {"eintrag": None, "alt": "nas"})["ok"]
    assert rush.api("tabellen")["wartung"] == []


async def test_menue_am_handy(seite: "Page") -> None:
    await seite.set_viewport_size({"width": 390, "height": 844})
    menue, navi = seite.get_by_role("button", name="Menü", exact=True), seite.get_by_role("navigation", name="Bereiche")
    ort = await menue.bounding_box()
    assert ort and ort["x"] < 20                       # links oben, wie bei Apps mit seitlichem Menü üblich
    await menue.click()
    await expect(navi).to_be_visible()
    await seite.keyboard.press("Escape")
    await expect(navi).to_be_hidden()
    await expect(menue).to_be_focused()
    await expect(menue).to_have_attribute("aria-expanded", "false")

    # Seltenes liegt schmal im Menü, breit steht es als Knopf da
    await menue.click()
    await navi.get_by_role("link", name="Überwachung").click()
    await expect(seite.get_by_role("button", name="Dienst hinzufügen")).to_be_visible()
    await expect(seite.get_by_role("button", name="Alarme zurücksetzen")).to_be_hidden()
    await seite.get_by_role("button", name="Mehr zur Überwachung").click()
    await seite.get_by_role("menuitem", name="Alles stummschalten").click()
    await expect(seite.get_by_role("menuitem", name="Stumm für 1 Stunde")).to_be_visible()
    await seite.keyboard.press("Escape")
    await menue.click()
    await navi.get_by_role("link", name="Skripte").click()
    await seite.get_by_role("button", name="Mehr zu Skripten").click()
    await seite.get_by_role("menuitem", name="Neuer Ordner").click()
    await expect(seite.get_by_role("dialog", name="Neuer Ordner")).to_be_visible()


@pytest.mark.parametrize("breite", [390, 820, 1100, 1440])
async def test_zeilen_brechen_gleichmaessig_um(seite: "Page", rush: Umgebung, breite: int) -> None:
    offen = [{"beginn": 1.7e9, "ende": None, "grund": "HTTP 502"}]
    wache = [{"art": "dienst", "name": n, "ziel": "https://dienst.example.org/", "zustand": z, "zeit": 1.7e9, "geprueft": 1.7e9,
              "fehler": 0, "fehlversuche": 3, "grund": "Zeitüberschreitung beim Verbinden", "alarme": offen,
              "anzahl": 1, "ruhe": "", "stumm": None}
             for n, z in (("wiki", "gestört"), ("router", "ok"))]
    skripte = [{"datei": f"{n}.py", "titel": n, "text": "Schaltet das Licht bei Bewegung ein und nach einer Weile wieder aus.",
                "an": True, "zustand": "läuft", "ordner": "", "getestet": g, "zuletzt": 1.7e9, "fehler": None}
               for n, g in (("flur", False), ("bad", True))]

    async def mit_zeilen(route: "Route") -> None:
        antwort = await route.fetch()
        await route.fulfill(response=antwort, json={**await antwort.json(), "wache": wache, "skripte": skripte, "ordner": []})
    await seite.route("**/api/status", mit_zeilen)
    await seite.set_viewport_size({"width": breite, "height": 900})
    for ziel, letzter in (("ueberwachung", ".mehr"), ("skripte", ".nurbild")):
        await seite.goto(seite.url.split("#")[0] + "#" + ziel)
        zeilen = seite.locator(".liste>.zeile")
        await expect(zeilen).to_have_count(2)
        for i in range(2):
            zeile, knopf, text = [await o.bounding_box() for o in (
                zeilen.nth(i), zeilen.nth(i).locator(f">{letzter}"), zeilen.nth(i).locator(".haupt-text"))]
            assert zeile and knopf and text
            assert zeile["x"] + zeile["width"] - knopf["x"] - knopf["width"] < 8      # immer ganz rechts
            assert knopf["y"] < text["y"] + text["height"]                            # und neben dem Namen, nie allein darunter


async def test_abhaengigkeit_eintragen(seite: "Page", rush: Umgebung) -> None:
    for name in ("router", "nas"):
        assert rush.api("tabellen/dienste", {"eintrag": {"name": name, "tcp": "127.0.0.1:1"}})["ok"]
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Überwachung").click()
    await seite.get_by_role("button", name="nas", exact=True).click()
    d = seite.get_by_role("dialog")
    await d.get_by_text("Hängt ab von").click()
    await expect(d.get_by_label("nas")).to_have_count(0)
    await d.get_by_label("router").check()
    await d.get_by_role("button", name="Testen und live schalten").click()
    await expect(d).to_have_count(0, timeout=60000)
    assert rush.api("tabellen")["dienste"][1]["haengt_ab"] == ["dienst/router"]
    assert rush.api("tabellen/dienste", {"eintrag": {"name": "fritz", "tcp": "127.0.0.1:1"}, "alt": "router"})["ok"]
    assert rush.api("tabellen")["dienste"][1]["haengt_ab"] == ["dienst/fritz"]
    for name in ("fritz", "nas"):
        assert rush.api("tabellen/dienste", {"eintrag": None, "alt": name})["ok"]


async def test_ungespeichertes_geht_nicht_unbemerkt_verloren(seite: "Page") -> None:
    gefragt = asyncio.Event()

    async def bleibe(dialog: "Dialog") -> None:
        await dialog.dismiss()
        gefragt.set()
    seite.on("dialog", bleibe)
    await oeffne_einstellung(seite, "MQTT-Broker")
    await seite.get_by_label("Adresse des Brokers").fill("broker.example.org")
    await seite.get_by_role("link", name="Alle Einstellungen").click()
    await asyncio.wait_for(gefragt.wait(), 10)
    await expect(seite).to_have_url(re.compile("#einstellungen/mqtt$"))
    await expect(seite.get_by_label("Adresse des Brokers")).to_have_value("broker.example.org")


async def test_laufzeit_zeigt_ausloeser_und_naechsten_lauf(seite: "Page", rush: Umgebung) -> None:
    skript = SKRIPT.format(titel="Uhrprobe").replace("    pass\n", """    def start(self):
        self.alle(1, self.ticke)
        self.taeglich("04:30", self.nachts)

    def ticke(self):
        pass

    def nachts(self):
        pass
""")
    assert rush.speichere("uhrprobe.py", skript)["ok"]
    navi = seite.get_by_role("navigation", name="Bereiche")
    await navi.get_by_role("link", name="Laufzeit").click()
    for karte in ("Speicher", "CPU", "Verzögerung", "MQTT-Nachrichten", "Aufrufe der Skripte", "Fehler der Skripte"):
        await expect(seite.get_by_role("heading", name=karte, exact=True)).to_be_visible()
    zeile = seite.locator("details.skript-lz", has_text="Uhrprobe")
    await expect(zeile.locator("summary")).to_contain_text(re.compile(r"[1-9]\d* Aufruf"), timeout=30000)
    await zeile.locator("summary").click()
    await expect(zeile.get_by_role("row", name=re.compile("Alle 1 Sekunden.*ticke, Zeile 7"))).to_contain_text(re.compile(r"in \d s"))
    await expect(zeile.get_by_role("row", name=re.compile("Täglich 04:30.*nachts"))).to_contain_text("nie")
    await seite.get_by_role("button", name="24 Stunden").click()
    await expect(seite.get_by_role("button", name="24 Stunden")).to_have_attribute("aria-pressed", "true")
    await seite.get_by_text("Verlauf als Tabelle").click()
    await expect(seite.get_by_role("columnheader", name="Speicher RUSH")).to_be_visible()
    await zeile.get_by_role("link", name="Skript öffnen").click()
    await expect(seite.get_by_role("heading", name="uhrprobe.py")).to_be_visible()
    kasten = seite.locator("details.skript-lz")
    await expect(kasten.locator("summary")).to_contain_text("in 24 Stunden", timeout=15000)
    await kasten.locator("summary").click()
    await expect(kasten.get_by_role("row", name=re.compile("Alle 1 Sekunden"))).to_be_visible()


async def test_editor_hilft_beim_schreiben(seite: "Page", rush: Umgebung) -> None:
    assert rush.api("tabellen/befehle", {"eintrag": {"von": "haus/flur/licht/set", "nach": "geraet/licht/set"}})["ok"]
    assert rush.speichere("hilfe.py", SKRIPT.format(titel="Hilfe").replace("    pass", "    def start(self):\n        pass"))["ok"]
    await seite.goto(f"http://127.0.0.1:{rush.port}/#skripte/hilfe.py")
    text, vorschlaege = seite.locator(".editor:not([hidden]) .cm-content"), seite.locator(".cm-tooltip-autocomplete li")
    await text.get_by_text("pass").dblclick()
    await seite.keyboard.type("self.sen")
    await expect(vorschlaege.first).to_contain_text("sende(topic, wert", timeout=30000)
    await seite.wait_for_timeout(300)        # gerade erst erschienene Vorschläge übernimmt CodeMirror noch nicht
    await seite.keyboard.press("Tab")
    await expect(seite.locator(".cm-signatur b")).to_have_text("topic: str")
    await seite.keyboard.type("licht")
    await expect(vorschlaege).to_have_text(["haus/flur/licht/set"])
    await seite.wait_for_timeout(300)
    await seite.keyboard.press("Tab")
    await expect(text).to_contain_text('self.sende("haus/flur/licht/set")')
    await seite.wait_for_timeout(1500)       # die Prüfung nach der letzten Eingabe schließt offene Hinweise
    await seite.locator(".cm-lintRange-error").hover()
    await expect(seite.locator(".cm-tooltip .cm-diagnostic")).to_have_text("Bei sende fehlt wert")


async def test_editor_ergaenzt_typen(seite: "Page", rush: Umgebung) -> None:
    assert rush.speichere("alt.py", SKRIPT.format(titel="Alt").replace("    pass", """    def start(self):
        self.bei("haus/a", self.neu)

    def neu(self, wert):
        pass"""))["ok"]
    await seite.goto(f"http://127.0.0.1:{rush.port}/#skripte/alt.py")
    text = seite.locator(".editor:not([hidden]) .cm-content")
    hinweis = seite.locator(".cm-tooltip .cm-diagnostic")
    for _ in range(10):      # kommt die Schrift erst jetzt an, rutscht die Zeile unter der Maus weg
        await seite.locator(".cm-lintRange-warning").first.hover(timeout=30000)
        await seite.wait_for_timeout(700)
        if await hinweis.count():
            break
    await expect(hinweis).to_contain_text("Hier fehlen Typen")
    await seite.get_by_role("button", name="Typen im Skript ergänzen").click()
    await expect(text).to_contain_text("def neu(self, wert: Wert) -> None:")
    await expect(text).to_contain_text("from haus.regel import Regel, Wert")
    await expect(seite.locator(".cm-lintRange-warning")).to_have_count(0, timeout=15000)       # erst nach der nächsten Prüfung


async def test_ki_zeigt_vorher_was_hinausgeht(seite: "Page", rush: Umgebung) -> None:
    await oeffne_einstellung(seite, "KI-Hilfe")
    await seite.get_by_label("Schlüssel").fill("sk-ant-probe")
    await seite.get_by_role("button", name="Prüfen und speichern").click()
    await expect(seite.get_by_text("KI-Hilfe eingerichtet", exact=True)).to_be_visible()
    assert "sk-ant-probe" not in json.dumps(rush.api("einstellungen")) + json.dumps(rush.api("protokoll"))

    assert rush.speichere("ki.py", SKRIPT.format(titel="Lampe bei Erika").replace("    pass", "    def start(self):\n        pass"))["ok"]
    await seite.goto(f"http://127.0.0.1:{rush.port}/#skripte/ki.py")
    await seite.get_by_role("button", name="KI fragen").click()
    await seite.get_by_label("Was soll sich ändern").fill("Schreib ins Protokoll")
    await seite.get_by_role("button", name="Vorschau ansehen").click()
    gesendet = seite.locator(".ki-gesendet")
    await expect(gesendet).to_contain_text("Schreib ins Protokoll")
    await expect(gesendet).not_to_contain_text("Erika")
    await seite.get_by_role("button", name="Senden", exact=True).click()
    await expect(seite.locator("dialog .plus")).to_have_text("+         self.log.info('geht')\n")
    await seite.get_by_role("button", name="In den Editor übernehmen").click()
    await expect(seite.locator(".cm-content").first).to_contain_text("Lampe bei Erika")
    await expect(seite.locator(".cm-content").first).to_contain_text("self.log.info('geht')")
    await expect(seite.get_by_text("Entwurf, noch nicht live")).to_be_visible()


async def test_datenpunkt_und_szene_anlegen(seite: "Page", rush: Umgebung) -> None:
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Szenen").click()
    await seite.get_by_role("link", name="Datenpunkte festlegen").click()
    for titel, heikel in (("Leselampe", False), ("Tür verriegelt", True)):
        await seite.get_by_role("button", name="Von Hand anlegen").click()
        fenster = seite.get_by_role("dialog")
        await fenster.get_by_label("Titel").fill(titel)
        await fenster.get_by_label("Topic", exact=True).fill(f"x/{heikel}")
        await fenster.get_by_label("Topic zum Setzen").fill(f"x/{heikel}/set")
        if heikel:
            await fenster.get_by_label("Heikel").check()
        await fenster.get_by_role("button", name="Bestätigen und live schalten").click()
        await expect(seite.get_by_role("button", name=titel)).to_be_visible(timeout=60000)
        await expect(fenster).to_have_count(0)
    await seite.get_by_role("tab", name="Szenen").click()
    await seite.get_by_role("link", name="Neue Szene").click()
    await seite.get_by_label("Name", exact=True).fill("Gute Nacht")
    await seite.get_by_label("Leselampe aufnehmen").check()
    await seite.get_by_label("Tür verriegelt aufnehmen").check()
    await seite.get_by_label("Wert für Leselampe").select_option("OFF")
    await seite.get_by_role("button", name="Szene speichern").click()
    await expect(seite.get_by_role("dialog")).to_contain_text("Tür verriegelt auf An")
    await seite.get_by_role("button", name="Erlauben und speichern").click()
    await expect(seite.get_by_role("button", name="Herstellen")).to_be_visible(timeout=60000)
    szene = rush.api("szenen")["szenen"][0]
    assert szene["name"] == "gute_nacht" and [(p["wert"], p.get("bestaetigt")) for p in szene["punkte"]] == [("OFF", None), ("ON", True)]


async def test_vereinheitlichen_liegt_im_menue(seite: "Page") -> None:
    topic = {"topic": "alt/bad", "wert": "21.5", "zeit": 1, "anzahl": 2, "retained": False, "binaer": False}
    await seite.route("**/api/topics?*", lambda r: r.fulfill(json={"gesamt": 1, "treffer": 1, "topics": [topic]}))
    await seite.route("**/api/topic?*", lambda r: r.fulfill(json=topic))
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Topics").click()
    await expect(seite.get_by_role("tab")).to_have_text(["Am Broker", "Statistik"])

    await seite.get_by_role("button", name="alt/bad 21.5").click()
    await expect(seite.get_by_role("button", name="Nachricht senden")).to_be_visible()
    await expect(seite.get_by_text(re.compile("vereinheitlich", re.I))).to_have_count(0)
    await seite.get_by_role("button", name="Mehr zu alt/bad").click()
    await seite.get_by_role("menuitem", name="Topic vereinheitlichen").click()
    dialog = seite.get_by_role("dialog", name="Topic vereinheitlichen")
    await expect(dialog.get_by_label("Altes Topic")).to_have_value("alt/bad")
    await dialog.get_by_role("button", name="Abbrechen").click()

    for punkt, reiter in (("Vereinheitlichte Topics", "Vereinheitlicht"), ("Befehle an Geräte", "Befehle")):
        await seite.get_by_role("button", name="Mehr zu Topics").click()
        await seite.get_by_role("menuitem", name=punkt).click()
        await expect(seite.get_by_role("heading", name="Vereinheitlichen", level=1)).to_be_visible()
        await expect(seite.get_by_role("tab", name=reiter, selected=True)).to_be_visible()
        await seite.get_by_role("link", name="Alle Topics").click()
        await expect(seite.get_by_role("heading", name="Topics", level=1)).to_be_visible()


async def test_szene_aus_allen_rolllaeden(seite: "Page") -> None:
    def punkt(name: str, wert: int | None, **mehr: Any) -> dict[str, Any]:
        return {"name": name, "titel": name.title(), "lesen": name, "setzen": f"{name}/set", "typ": "zahl", "wert": wert, "heikel": False,
                "geraeteart": "rollladen", **mehr}
    daten = {"szenen": [], "muster": [], "datenpunkte": [punkt("nord", 30), punkt("west", None), punkt("sued", 80),
                                                         punkt("tor", 0, heikel=True), punkt("pumpe", 1, geraeteart=None)]}
    gesendet = []
    await seite.route("**/api/szenen", lambda r: r.fulfill(json=daten))

    async def speichern(r: "Route") -> None:
        gesendet.append(r.request.post_data_json)
        await r.fulfill(json={"ok": True})
    await seite.route("**/api/tabellen/szenen", speichern)
    await seite.goto(seite.url.split("#")[0] + "#szenen/neu")
    await seite.get_by_label("Name", exact=True).fill("Abend")
    await seite.get_by_role("button", name="Alle Rollläden (3)").click()
    await expect(seite.locator("body")).to_contain_text("2 Rollläden mit dem jetzigen Zustand übernommen. Noch kein Wert bekannt von West")
    await expect(seite.get_by_label("Pumpe aufnehmen")).to_be_hidden()
    await expect(seite.get_by_label("Tor aufnehmen")).not_to_be_checked()
    await seite.get_by_label("Nord aufnehmen").uncheck()
    await seite.get_by_label("Wert für Sued").fill("55")
    await seite.get_by_role("button", name="Szene speichern").click()
    await expect(seite).to_have_title("Szenen – RUSH")
    assert gesendet[0]["eintrag"]["punkte"] == [{"punkt": "sued", "wert": 55}]


async def test_regel_zeigt_erst_ihre_treffer(seite: "Page", rush: Umgebung) -> None:
    treffer = {"eintrag": {"name": "bad", "titel": "Bad", "lesen": "q/bad", "setzen": "q/bad/set", "typ": "zahl"}, "wert": 3}
    await seite.route("**/api/datenpunkte/muster/vorschau", lambda r: r.fulfill(json={"treffer": 1, "neu": [treffer]}))
    await seite.goto(seite.url.split("#")[0] + "#szenen/datenpunkte")
    await seite.get_by_role("button", name="Regel anlegen").click()
    fenster = seite.get_by_role("dialog")
    await fenster.get_by_label("Name der Regel").fill("laeden")
    await fenster.get_by_label("Topic zum Lesen").fill("q/([^/]+)")
    await fenster.get_by_label("Topic zum Setzen").fill(r"q/\1/set")
    await fenster.get_by_text("Weitere Angaben").click()
    await fenster.get_by_label("Art", exact=True).select_option("zahl")
    await fenster.get_by_label("Umrechnen: mal").fill("100")
    await expect(fenster.get_by_label("Bad bestätigen")).to_be_checked()
    await fenster.get_by_role("button", name="Speichern und live schalten").click()
    await expect(seite.get_by_role("button", name="laeden q/([^/]+)")).to_be_visible(timeout=60000)
    d = rush.api("szenen")
    assert d["muster"][0]["setzen"] == r"q/\1/set" and d["muster"][0]["faktor"] == 100 and "bad" in [p["name"] for p in d["datenpunkte"]]


async def test_versionen_trennen_programm_und_eigenes(seite: "Page", rush: Umgebung) -> None:
    dienst = {"name": "Probedienst", "tcp": "127.0.0.1:1"}
    warte_bis(lambda: rush.status()["version"] == "0.01")
    assert rush.api("tabellen/dienste", {"eintrag": dienst})["ok"]
    assert rush.api("tabellen/dienste", {"eintrag": None, "alt": "Probedienst"})["ok"]
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Versionen").click()
    await expect(seite.locator(".version")).to_have_count(1)
    await expect(seite.locator(".version")).to_contain_text("0.01")
    await expect(seite.locator(".version")).to_contain_text("Live")

    await seite.get_by_role("tab", name="Skripte und Szenen").click()
    await expect(seite.locator(".version").first).to_contain_text("Probedienst gelöscht")
    await expect(seite.locator(".version").first).to_contain_text("Aktuell")
    dazu = seite.locator(".version", has_text="Probedienst hinzugefügt")
    await dazu.get_by_role("button", name="Änderungen").click()
    await expect(dazu.locator(".plus").first).to_be_visible()
    await dazu.get_by_role("button", name="Wiederherstellen").click()
    await expect(seite.get_by_role("dialog")).to_contain_text("dienste.yml")
    await seite.get_by_role("button", name="Testen und wiederherstellen").click()
    await expect(seite.locator(".version").first).to_contain_text("Überwachung zurück auf den Stand", timeout=60000)
    assert rush.api("tabellen")["dienste"] == [dienst] and rush.status()["version"] == "0.01"


async def test_aufgeklappte_aenderung_bleibt_offen(seite: "Page", rush: Umgebung) -> None:
    """Die Liste lädt nach, sobald sich etwas ändert. Was gerade offen ist, klappt dabei nicht zu."""
    dienst = {"name": "Nachgeladen", "tcp": "127.0.0.1:1"}
    assert rush.api("tabellen/dienste", {"eintrag": dienst})["ok"]
    await seite.goto(seite.url.split("#")[0] + "#versionen/eigenes")
    dazu = seite.locator(".version", has_text="Nachgeladen hinzugefügt")
    await dazu.get_by_role("button", name="Änderungen").click()
    await expect(dazu.locator(".plus").first).to_be_visible()
    assert rush.api("tabellen/dienste", {"eintrag": None, "alt": "Nachgeladen"})["ok"]
    await expect(seite.locator(".version").first).to_contain_text("Nachgeladen gelöscht", timeout=20000)
    await expect(dazu.locator(".plus").first).to_be_visible()
    await dazu.get_by_role("button", name="Änderungen").click()
    await expect(dazu.locator(".plus").first).to_be_hidden()


async def test_langsamer_verlauf_wird_nur_einmal_geholt(seite: "Page", rush: Umgebung) -> None:
    """Der Stand kommt alle zwei Sekunden. Lädt die Liste noch, fragt die Seite nicht noch einmal."""
    anfragen: list[str] = []

    async def langsam(route: "Route") -> None:
        anfragen.append(route.request.url)
        await asyncio.sleep(5)
        await route.continue_()
    warte_bis(lambda: not rush.status()["vorgang"])
    await seite.route("**/api/aenderungen?*", langsam)
    await seite.goto(seite.url.split("#")[0] + "#versionen/eigenes")
    await expect(seite.locator(".version").first).to_be_visible(timeout=15000)
    assert len(anfragen) == 1


async def test_verlauf_laedt_nach_wenn_live_geschaltet_ist(seite: "Page", rush: Umgebung) -> None:
    """Beim Live-Schalten nennt der Status den neuen Stand schon, kurz bevor er im Verlauf steht."""
    mehr: dict[str, Any] = {"sha": "neu", "vorgang": {"text": "Wird live geschaltet", "seit": 0}}
    anfragen: list[str] = []

    async def status(route: "Route") -> None:
        antwort = await route.fetch()
        await route.fulfill(response=antwort, json={**await antwort.json(), **mehr})
    seite.on("request", lambda r: anfragen.append(r.url) if "/api/aenderungen?" in r.url else None)
    warte_bis(lambda: not rush.status()["vorgang"])
    await seite.route("**/api/status", status)
    await seite.goto(seite.url.split("#")[0] + "#versionen/eigenes")
    await seite.reload()
    await expect(seite.locator(".version").first).to_be_visible()
    vorher = len(anfragen)
    async with seite.expect_request("**/api/aenderungen?*", timeout=10000):
        mehr["vorgang"] = None
    assert len(anfragen) == vorher + 1


async def test_geraet_und_regel_aus_der_live_ansicht(seite: "Page", rush: Umgebung) -> None:
    punkt = {"name": "lmp_a", "titel": "LMP A", "lesen": "/bus/LMP_A/state", "setzen": "/bus/LMP_A/set", "typ": "schalter", "an": "on",
             "aus": "off"}
    regel = {"name": "lampen", "lesen": "/bus/(LMP_[^/]+)/state", "setzen": r"/bus/\1/set", "typ": "schalter", "an": "on", "aus": "off",
             "geraeteart": "licht"}
    neu = {"eintrag": punkt, "wert": "ON", "hinweis": "Aus den Namen geraten.", "geraeteart": "licht", "quelle": "Live-Ansicht"}
    nachricht = {"nummer": 1, "zeit": 1.7e9, "topic": punkt["lesen"], "wert": "on", "retained": False, "binaer": False}
    await seite.route("**/api/nachrichten?*", lambda r: r.fulfill(
        json={"nummer": 1, "nachrichten": [nachricht] if "ab=0" in r.request.url else []}))
    await seite.route("**/api/datenpunkte/aus_topic", lambda r: r.fulfill(json={"da": None, "neu": [neu], "regel": regel}))
    await seite.route("**/api/datenpunkte/muster/vorschau", lambda r: r.fulfill(json={"treffer": 1, "neu": [neu]}))
    await seite.goto(seite.url.split("#")[0] + "#live")
    await seite.get_by_role("button", name="Menü zu /bus/LMP_A/state").click()
    await seite.get_by_role("menuitem", name="Gerät für Szenen").click()
    fenster = seite.get_by_role("dialog")
    await expect(fenster.get_by_label("Topic zum Setzen")).to_have_value("/bus/LMP_A/set")
    await fenster.get_by_role("button", name="Regel für alle gleichartigen").click()
    await expect(fenster.get_by_label("LMP A bestätigen")).to_be_checked()      # die Treffer stehen sofort da
    await fenster.get_by_role("button", name="Speichern und live schalten").click()
    await expect(fenster).to_have_count(0, timeout=60000)
    d = rush.api("szenen")
    assert regel in d["muster"] and "lmp_a" in [p["name"] for p in d["datenpunkte"]]


async def test_regel_erklaert_was_nicht_stimmt(seite: "Page", rush: Umgebung) -> None:
    """Ohne Broker, deshalb kommen die Treffer von hier. Fehler im Ausdruck findet RUSH selbst."""
    async def vorschau(route: "Route") -> None:
        e = route.request.post_data_json["eintrag"]
        if "LMP" not in e["lesen"] or e["lesen"].count("(") != e["lesen"].count(")"):
            return await route.continue_()
        punkt = {**e, "name": "lmp_c", "titel": "LMP_C", "lesen": "q/LMP_C/state", "setzen": "q/LMP_C/set"}
        await route.fulfill(json={"treffer": 1, "neu": [{"eintrag": punkt, "wert": "ON"}], "vorschlag": {
            "typ": "schalter", "geraeteart": "licht", "an": "on", "aus": "off"}})
    await seite.route("**/api/datenpunkte/muster/vorschau", vorschau)
    await seite.goto(seite.url.split("#")[0] + "#szenen/datenpunkte")
    await seite.get_by_role("button", name="Regel anlegen").click()
    fenster, lesen = seite.get_by_role("dialog"), seite.get_by_label("Topic zum Lesen")
    await fenster.get_by_label("Name der Regel").fill("Leselampen Süd")
    await expect(fenster.get_by_text("Gespeichert als leselampen_sued")).to_be_visible()
    await lesen.fill("q/(LMP_.*/state")
    await expect(fenster.locator("label", has=lesen).get_by_role("alert")).to_contain_text("Der reguläre Ausdruck stimmt nicht")
    await fenster.get_by_role("button", name="Speichern und live schalten").click()
    await expect(lesen).to_be_focused()
    await fenster.get_by_label("Gerät", exact=True).select_option("rollladen")
    await fenster.get_by_text("Weitere Angaben").click()
    await fenster.get_by_label("Senden für An").fill("ON")
    await fenster.get_by_label("Topic zum Setzen").fill(r"q/\1/set")
    await lesen.fill("q/(LMP_.*)/state")
    await expect(fenster.get_by_text("Den Topics nach sind es Lampen")).to_be_visible()
    await expect(fenster.get_by_text("Die Geräte melden on und off, gesendet würde ON und")).to_be_visible()
    while await fenster.get_by_role("button", name="Übernehmen").count():
        vorher = await fenster.get_by_role("button", name="Übernehmen").count()
        await fenster.get_by_role("button", name="Übernehmen").first.click()
        await expect(fenster.get_by_role("button", name="Übernehmen")).to_have_count(vorher - 1)
    await fenster.get_by_role("button", name="Speichern und live schalten").click()
    await expect(fenster).to_have_count(0, timeout=60000)
    regel = next(m for m in rush.api("szenen")["muster"] if m["name"] == "leselampen_sued")
    assert (regel["geraeteart"], regel["an"], regel["aus"]) == ("licht", "on", "off")


async def test_ki_hilft_bei_der_regel(seite: "Page", rush: Umgebung) -> None:
    assert rush.api("einstellungen/ki", {"token": "sk-ant-probe", "modell": "claude-opus-5-6"})["ok"]
    await seite.reload()
    await seite.goto(seite.url.split("#")[0] + "#szenen/datenpunkte")
    await seite.get_by_role("button", name="Regel anlegen").click()
    await seite.get_by_label("Topic zum Lesen").fill("erika/(MINKA_.*)/state")
    await seite.get_by_role("button", name="KI fragen").click()
    await seite.get_by_role("button", name="Vorschau ansehen").click()
    await expect(seite.locator(".ki-gesendet")).to_contain_text("teil2/(teil3_.*)/state")
    assert not {"erika", "minka"} & set(re.findall("[a-z]+", (await seite.locator(".ki-gesendet").inner_text()).lower()))
    await seite.get_by_role("button", name="Senden", exact=True).click()
    await seite.get_by_role("button", name="In die Regel übernehmen").click()
    await expect(seite.get_by_label("Topic zum Lesen")).to_have_value("erika/(MINKA_[^/]+)/state")
    await expect(seite.get_by_label("Topic zum Setzen")).to_have_value(r"erika/\1/set")
    await expect(seite.get_by_text("Weitere Angaben, sendet on und off")).to_be_visible()
