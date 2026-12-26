"""Bedient die Weboberfläche in einem echten Browser. Braucht requirements-dev.txt, im Betrieb wird das übersprungen."""
import asyncio
import os
import re

import pytest

from umgebung import SKRIPT, Umgebung

playwright = pytest.importorskip("playwright.async_api")
pytestmark = pytest.mark.skipif(bool(os.environ.get("ZENTRALE_IM_TEST")), reason="läuft schon im Systemtest")
expect = playwright.expect
SEITEN = ["Übersicht", "Live", "Skripte", "Topics", "Überwachung", "Laufzeit", "Versionen", "Protokoll", "Einstellungen"]


@pytest.fixture(scope="module")
def rush(tmp_path_factory):
    umgebung = Umgebung(tmp_path_factory.mktemp("rush"))
    yield umgebung
    umgebung.ende()


@pytest.fixture
async def seite(rush):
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


async def test_alle_seiten_oeffnen(seite):
    navi = seite.get_by_role("navigation", name="Bereiche")
    for name in SEITEN:
        await navi.get_by_role("link", name=re.compile(f"^{name}")).click()
        await expect(seite).to_have_title(f"{name} – RUSH")
        await expect(seite.locator("main h1").first).to_be_visible()
        await expect(seite.get_by_role("button", name="Noch einmal versuchen")).to_have_count(0)


async def test_skript_aus_vorlage_live_schalten(seite, rush):
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Skripte").click()
    await seite.get_by_role("button", name="Aus Vorlage").click()
    await seite.get_by_role("dialog").get_by_text("Leeres Skript").click()
    await seite.get_by_label("Dateiname").fill("probe")
    await seite.get_by_role("button", name="Weiter").click()
    await expect(seite.get_by_role("heading", name="probe.py")).to_be_visible()
    await seite.get_by_role("button", name="Testen und live schalten").click()
    await expect(seite.locator("main")).to_contain_text(re.compile(r"Alle \d+ Tests grün"), timeout=60000)
    assert "probe.py" in [s["datei"] for s in rush.status()["skripte"]]


async def test_texte_aus_skripten_werden_nicht_als_html_gelesen(seite, rush):
    assert rush.speichere("html.py", SKRIPT.format(titel="<img src=x onerror=alert(1)>"))["ok"]
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Skripte").click()
    await expect(seite.get_by_text("<img src=x onerror=alert(1)>")).to_be_visible()


async def test_credits_nennen_autor_und_projekt(seite):
    await seite.get_by_role("link", name="Credits").click()
    await expect(seite).to_have_title("Credits – RUSH")
    await expect(seite.get_by_role("link", name="she – smart home engine")).to_have_attribute(
        "href", "https://github.com/hobbyquaker/she")
    await expect(seite.get_by_text("Sebastian Raff (hobbyquaker)")).to_be_visible()


async def oeffne_einstellung(seite, name):
    await seite.get_by_role("navigation", name="Bereiche").get_by_role("link", name="Einstellungen").click()
    await seite.locator("main").get_by_role("link", name=re.compile(f"^{name}")).first.click()
    await expect(seite.get_by_role("heading", name=name, level=1)).to_be_visible()


async def test_jede_einstellung_hat_eine_seite(seite):
    for name in ("MQTT-Broker", "InfluxDB", "GitHub", "Gitea", "Was gemeldet wird", "E-Mail", "Signal", "Neustart des Brokers",
                 "Autoupdate", "Passwort"):
        await oeffne_einstellung(seite, name)
        await expect(seite.locator("main form").get_by_role("button").first).to_be_visible()


async def test_tagesbericht_einstellen(seite, rush):
    await oeffne_einstellung(seite, "Was gemeldet wird")
    await seite.get_by_label("Uhrzeit").fill("07:30")
    await seite.get_by_role("button", name="Speichern").click()
    await expect(seite.get_by_text("Gespeichert", exact=True)).to_be_visible()
    gespeichert = rush.api("einstellungen")["benachrichtigung"]
    assert gespeichert["bericht"] and gespeichert["bericht_um"] == "07:30"


async def test_ungespeichertes_geht_nicht_unbemerkt_verloren(seite):
    gefragt = asyncio.Event()

    async def bleibe(dialog):
        await dialog.dismiss()
        gefragt.set()
    seite.on("dialog", bleibe)
    await oeffne_einstellung(seite, "MQTT-Broker")
    await seite.get_by_label("Adresse des Brokers").fill("broker.example.org")
    await seite.get_by_role("link", name="Alle Einstellungen").click()
    await asyncio.wait_for(gefragt.wait(), 10)
    await expect(seite).to_have_url(re.compile("#einstellungen/mqtt$"))
    await expect(seite.get_by_label("Adresse des Brokers")).to_have_value("broker.example.org")


async def test_laufzeit_zeigt_ausloeser_und_naechsten_lauf(seite, rush):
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
