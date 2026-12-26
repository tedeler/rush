"""Startet das ganze RUSH-System mit start.py und einem lokalen Git-Server, ohne Broker."""
import os

import pytest

from umgebung import SKRIPT, WURZEL, Umgebung, warte_bis
from zentrale.repo import kopiere

pytestmark = pytest.mark.skipif(bool(os.environ.get("ZENTRALE_IM_TEST")), reason="läuft schon im Systemtest")


@pytest.fixture
def z(tmp_path):
    umgebung = Umgebung(tmp_path)
    yield umgebung
    umgebung.ende()


def test_skripte_speichern_pruefen_und_schalten(z):
    assert z.status()["version"] == "0.01"
    assert z.speichere("licht.py", SKRIPT.format(titel="Licht"))["version"] == "0.02"
    skript = warte_bis(lambda: next((s for s in z.status()["skripte"] if s["zustand"] == "läuft"), None))
    assert skript["titel"] == "Licht"
    # Nach einem Neustart läuft weiter der neueste Stand, nicht der vom letzten Start von HABApp
    assert z.api("motor/neustart", {})["ok"]
    seit = z.status()["motor"]["seit"]
    warte_bis(lambda: z.status()["motor"]["zustand"] == "läuft" and z.status()["skripte"][0]["zustand"] == "läuft")
    assert (z.daten / "lauf/regeln/licht.py").exists() and z.status()["motor"]["seit"] >= seit

    antwort = z.speichere("kaputt.py", "x = (\n")
    assert not antwort["ok"]
    fehler = next(t for t in antwort["pruefung"]["tests"] if not t["ok"])
    assert (fehler["datei"], fehler["zeile"]) == ("skripte/regeln/kaputt.py", 1)
    assert z.status()["version"] == "0.02"

    assert z.speichere("licht.py", "# veraltet\n", blob="0" * 40)["code"] == 409
    assert z.speichere("../../x.py", "")["code"] == 400
    assert z.api("datei?pfad=skripte/tests/../../zentrale/web.py")["code"] == 400

    assert z.api("skripte/schalten", {"datei": "licht.py", "an": False})["ok"]
    assert z.status()["skripte"][0]["zustand"] == "aus"

    erste = z.api("versionen")[-1]
    assert z.api(f"versionen/{erste['sha']}/herstellen", {})["ok"]
    # Ein- und Ausschalten ist keine Version, deshalb folgt auf 0.02 die 0.03
    assert z.status()["skripte"] == [] and z.status()["version"] == "0.03"
    warte_bis(lambda: z.server_stand() == z.status()["sha"])


def test_benachrichtigung_einstellen(z):
    assert z.status()["benachrichtigung"]["kanaele"] == [] and z.status()["probleme"] == []
    signal = {"an": True, "url": "http://127.0.0.1:1", "absender": "+491701234567", "empfaenger": "+491711234567"}
    # Ohne geglückte Testnachricht wird nichts gespeichert
    antwort = z.api("einstellungen/benachrichtigung/signal", signal)
    assert "kein Signal-Container" in antwort["fehler"] and [s["ok"] for s in antwort["test"]["ablauf"]] == [True, True, False]
    assert z.api("einstellungen")["zustellungen"]["signal"][0]["betreff"] == "RUSH: Testnachricht"
    assert any(e["quelle"] == "benachrichtigung" and "Testnachricht" in e["text"] for e in z.api("protokoll"))
    assert z.api("einstellungen")["signal"]["url"] == "" and z.api("einstellungen/benachrichtigung/fax", {"an": True})["code"] == 404
    assert z.api("einstellungen/benachrichtigung/signal", {"an": False})["ok"]
    assert z.api("einstellungen/benachrichtigung", {"behoben": False, "praefix": " [Haus]\n"})["ok"]
    assert z.api("einstellungen/benachrichtigung", {"behoben": False, "praefix": "x" * 41})["code"] == 400
    e = z.api("einstellungen")
    assert e["benachrichtigung"]["behoben"] is False and e["benachrichtigung"]["praefix"] == "[Haus]" and "passwort" not in e["email"]


def test_tabelle_behaelt_kommentare(z):
    eintrag = {"von": "alt/x", "nach": "haus/x", "typ": "zahl", "beispiele": [{"roh": "19,5 °C", "wert": 19.5}]}
    assert z.api("tabellen/werte", {"eintrag": eintrag})["ok"]
    assert "Liste" not in str(z.api("tabellen/werte", {"eintrag": {**eintrag, "nach": "haus/y", "typ": "zal"}}))
    assert z.api("tabellen/werte", {"eintrag": {**eintrag, "stumm_nach": 60}, "alt": "haus/x"})["ok"]
    assert z.api("datei?pfad=skripte/tabellen/topics.yml")["inhalt"].startswith("# Kopf\n")
    assert z.status()["wache"][0]["name"] == "x"
    assert z.api("tabellen/dienste", {"eintrag": {"name": "aus", "tcp": "127.0.0.1:1"}})["ok"]
    dienst = warte_bis(lambda: next((w for w in z.status()["wache"] if w["art"] == "dienst" and w.get("geprueft")), None))
    assert dienst["fehler"] == 1 and "Refused" in dienst["grund"]
    falsch = {**eintrag, "nach": "haus/z", "beispiele": [{"roh": "5", "wert": 6}]}
    assert not z.api("tabellen/werte", {"eintrag": falsch})["ok"]
    assert z.api("tabellen/werte", {"eintrag": None, "alt": "haus/x"})["ok"]
    assert z.api("tabellen")["werte"] == []


def test_datenpunkte_und_szenen(z):
    vorher = z.api("versionen")
    licht = {"name": "licht", "titel": "Licht", "lesen": "x/licht", "setzen": "x/licht/set", "typ": "schalter"}
    schloss = {"name": "tuer", "titel": "Tür", "lesen": "x/schloss", "setzen": "x/schloss/set", "typ": "schalter", "heikel": True}
    assert z.api("datenpunkte", {"eintraege": []})["code"] == 400
    assert z.api("datenpunkte", {"eintraege": [licht, schloss]})["ok"]
    assert not z.api("tabellen/datenpunkte", {"eintrag": {**licht, "name": "akku", "setzen": "victron/x/set"}}).get("ok")

    szene = {"name": "abend", "titel": "Abend", "aus": "vorher", "punkte": [
        {"punkt": "licht", "wert": "ON"}, {"punkt": "tuer", "wert": "ON"}]}
    antwort = z.api("tabellen/szenen", {"eintrag": szene})
    assert antwort["code"] == 400 and "Tür" in antwort["fehler"]
    szene["punkte"][1]["bestaetigt"] = True
    assert z.api("tabellen/szenen", {"eintrag": szene})["ok"]
    assert [t["topic"] for t in z.api("code/topics?suche=szene")] == ["haus/szene/abend", "haus/szene/abend/set"]
    d = z.api("szenen")
    assert [(s["name"], s["aktiv"]) for s in d["szenen"]] == [("abend", False)] and [p["heikel"] for p in d["datenpunkte"]] == [False, True]
    antwort = z.api("tabellen/datenpunkte", {"eintrag": None, "alt": "licht"})
    assert antwort["code"] == 400 and "Abend" in antwort["fehler"]
    assert z.api("szenen/gibtsnicht/schalten", {"an": True})["code"] == 404

    assert z.speichere("film.py", SKRIPT.format(titel="Film") + "# haus/szene/film/set\n")["ok"]
    antwort = z.api("tabellen/szenen", {"eintrag": {**szene, "name": "film"}})
    assert antwort["code"] == 400 and "film.py" in antwort["fehler"]

    regel = {"name": "laeden", "lesen": "q/([^/]+)/level", "setzen": r"q/\1/level/set", "typ": "zahl", "geraeteart": "rollladen"}
    assert z.api("datenpunkte/muster/vorschau", {"eintrag": regel}) == {"treffer": 0, "neu": []}
    assert z.api("datenpunkte/muster/vorschau", {"eintrag": {**regel, "lesen": "q/("}})["code"] == 400
    laden = {"name": "laden", "lesen": "q/a/level", "setzen": "q/a/level/set", "typ": "zahl", "geraeteart": "rollladen"}
    assert z.api("datenpunkte", {"muster": regel, "eintraege": [laden]})["ok"]
    assert z.api("datenpunkte", {"muster": {**regel, "typ": "text"}, "alt": "weg", "eintraege": []})["code"] == 409
    d = z.api("szenen")
    assert d["muster"] == [regel] and [p["geraeteart"] for p in d["datenpunkte"]] == ["licht", None, "rollladen"]
    assert z.api("tabellen/muster", {"eintrag": None, "alt": "laeden"})["ok"] and len(z.api("szenen")["datenpunkte"]) == 3

    # Nichts davon ist eine Version, nur das Skript film.py
    assert [v["nummer"] for v in z.api("versionen")] == ["0.02", vorher[0]["nummer"]] and z.status()["version"] == "0.02"

    # Eine ältere Version von RUSH und den Skripten lässt Szenen und Datenpunkte stehen
    stand = z.api("szenen")
    assert z.api(f"versionen/{vorher[0]['sha']}/herstellen", {})["version"] == "0.03"
    assert z.status()["skripte"] == [] and z.api("szenen") == stand

    # Der Änderungsverlauf holt Gelöschtes zurück und lässt den Rest in Ruhe
    assert z.api("tabellen/szenen", {"eintrag": None, "alt": "abend"})["version"] is None
    assert z.api("tabellen/datenpunkte", {"eintrag": None, "alt": "licht"})["ok"]
    liste = z.api("aenderungen")
    assert [(e["betreff"], e["tabellen"], e["aktuell"]) for e in liste[:2]] == [
        ("licht gelöscht", ["Datenpunkte"], True), ("Szene abend gelöscht", ["Szenen"], True)]
    assert "abend" in z.api(f"aenderungen/{liste[1]['sha']}")["unterschied"]
    szene_da = next(e["sha"] for e in liste if e["betreff"] == "Szene abend hinzugefügt")
    antwort = z.api(f"aenderungen/{szene_da}/herstellen", {})
    assert antwort["code"] == 400 and "Den Datenpunkt licht gibt es nicht" in antwort["fehler"]
    punkte_da = next(e["sha"] for e in liste if e["betreff"] == "laeden gelöscht")
    assert z.api(f"aenderungen/{punkte_da}/herstellen", {})["ok"] and z.api("szenen")["szenen"] == []
    assert z.api(f"aenderungen/{szene_da}/herstellen", {}).get("version", "") is None
    assert z.api("szenen") == stand and z.status()["version"] == "0.03"
    assert z.api(f"aenderungen/{'0' * 40}/herstellen", {})["code"] == 404
    assert z.api(f"aenderungen/{z.api('versionen')[0]['sha']}/herstellen", {})["code"] == 404

    # Eine Tabelle, die es nicht mehr gibt, lässt auch im laufenden Betrieb keine Szene übrig
    warte_bis((z.daten / "lauf/tabellen/szenen.yml").exists)
    warte_bis(lambda: z.server_stand() == z.status()["sha"])
    z.schiebe({"skripte/tabellen/szenen.yml": None, "skripte/tabellen/datenpunkte.yml": None})
    z.api("abgleich", {})
    assert z.api("szenen") == {"szenen": [], "datenpunkte": [], "muster": []}
    warte_bis(lambda: not (z.daten / "lauf/tabellen/szenen.yml").exists())


def test_autoupdate_nimmt_nur_gepruefte_skripte(z):
    gut = z.schiebe({"skripte/regeln/a.py": SKRIPT.format(titel="A")})
    z.api("abgleich", {})
    assert z.status()["sha"] == gut

    z.schiebe({"skripte/regeln/a.py": "kaputt("})
    z.api("abgleich", {})
    status = z.status()
    assert status["sha"] == gut and status["server"]["gitea"]["zustand"] == "abgelehnt"
    assert any(not t["ok"] for t in z.api("abgleich/gitea")["tests"])

    besser = z.schiebe({"skripte/regeln/a.py": SKRIPT.format(titel="A2")})
    z.api("abgleich", {})
    assert z.status()["sha"] == besser


def test_gleichzeitige_aenderungen(z):
    assert z.speichere("a.py", SKRIPT.format(titel="A"))["ok"]
    warte_bis(lambda: z.server_stand() == z.status()["sha"])
    # Server vor neuem Stand schützen, damit beide Seiten auseinanderlaufen
    z.schiebe({"skripte/regeln/b.py": SKRIPT.format(titel="B")})
    assert z.speichere("c.py", SKRIPT.format(titel="C"))["ok"]
    warte_bis(lambda: len(z.status()["skripte"]) == 3)
    warte_bis(lambda: z.server_stand() == z.status()["sha"])

    z.schiebe({"skripte/regeln/a.py": SKRIPT.format(titel="Vom Server")})
    blob = z.api("datei?pfad=skripte/regeln/a.py")["blob"]
    assert z.speichere("a.py", SKRIPT.format(titel="Von hier"), blob)["ok"]
    warte_bis(lambda: z.status()["server"]["gitea"].get("zustand") == "konflikt")
    assert z.status()["server"]["gitea"]["dateien"] == ["skripte/regeln/a.py"]
    z.api("abgleich", {"server": "gitea", "bevorzugt": "fremd"})
    assert {s["titel"] for s in z.status()["skripte"]} == {"Vom Server", "B", "C"}
    warte_bis(lambda: z.server_stand() == z.status()["sha"])


def test_systemupdate_und_automatischer_rueckweg(z):
    datei = "zentrale/ablage.py"
    alt = (WURZEL / datei).read_text("utf-8")
    neu = z.schiebe({datei: alt + "\n# neue Version\n"})
    z.api("abgleich", {})
    warte_bis(lambda: z.status()["lauf"] == neu and not z.status()["startet_neu"])

    z.schiebe({"zentrale/__main__.py": "raise SystemExit(1)\n"})
    z.api("abgleich", {})
    warte_bis(lambda: z.status()["server"]["gitea"].get("zustand") == "abgelehnt")
    assert z.status()["sha"] == neu
    warte_bis(lambda: z.status()["motor"]["zustand"] == "läuft")


def test_neuinstallation_uebernimmt_den_stand_vom_server(tmp_path):
    (tmp_path / "eins").mkdir()
    eins = Umgebung(tmp_path / "eins")
    try:
        eins.schiebe({"skripte/regeln/a.py": SKRIPT.format(titel="A"), "README.md": "anders"})
        # Verlauf ohne gemeinsamen Anfang
        eins.git("checkout", "-q", "--orphan", "neu")
        eins.git("commit", "-q", "-m", "Neuer Anfang")
        eins.git("push", "-q", "-f", "origin", "HEAD:main")
        eins.api("abgleich", {})
        assert eins.status()["sha"] == eins.git("rev-parse", "HEAD")
        assert eins.status()["skripte"][0]["titel"] == "A"
    finally:
        eins.ende()


def test_neue_version_von_rush_laesst_skripte_in_ruhe(tmp_path):
    z = Umgebung(tmp_path, quelle=True)
    quelle = tmp_path / "rush"

    def veroeffentliche(name, inhalt):
        (quelle / name).write_text(inhalt)
        z.git("add", "-A", cwd=quelle)
        z.git("commit", "-q", "-m", "Verbessert", cwd=quelle)
        z.git("push", "-q", tmp_path / "quelle.git", "HEAD:main", cwd=quelle)
        z.api("abgleich", {})

    try:
        assert z.speichere("a.py", SKRIPT.format(titel="A"))["ok"]
        kopiere(z.image, quelle)
        z.git("init", "-q", "-b", "main", cwd=quelle)
        (quelle / "skripte/regeln/fremd.py").write_text(SKRIPT.format(titel="Fremd"))
        alt = (WURZEL / "zentrale/ablage.py").read_text("utf-8")
        veroeffentliche("zentrale/ablage.py", alt + "\n# neue Version\n")
        warte_bis(lambda: z.status()["version"] == "0.03" and not z.status()["startet_neu"])
        warte_bis(lambda: z.status()["quelle"].get("zustand") == "ok")
        gut = z.status()["sha"]
        assert [s["titel"] for s in z.status()["skripte"]] == ["A"]
        assert (z.daten / "versionen" / gut / "zentrale/ablage.py").read_text("utf-8").endswith("# neue Version\n")
        warte_bis(lambda: z.server_stand() == gut)

        veroeffentliche("zentrale/__main__.py", "raise SystemExit(1)\n")
        warte_bis(lambda: z.status()["quelle"].get("zustand") == "abgelehnt")
        assert z.status()["sha"] == gut
    finally:
        z.ende()
