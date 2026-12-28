"""Startet das ganze RUSH-System mit start.py und einem lokalen Git-Server, ohne Broker."""
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from umgebung import SKRIPT, WURZEL, Umgebung, warte_bis

pytestmark = pytest.mark.skipif(bool(os.environ.get("ZENTRALE_IM_TEST")), reason="läuft schon im Systemtest")


@pytest.fixture
def z(tmp_path: Path) -> Iterator[Umgebung]:
    umgebung = Umgebung(tmp_path)
    yield umgebung
    umgebung.ende()


def test_skripte_speichern_pruefen_und_schalten(z: Umgebung) -> None:
    anfang = z.status()["sha"]
    assert z.speichere("licht.py", SKRIPT.format(titel="Licht"))["ok"]
    stand = z.status()["sha"]
    assert stand != anfang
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
    assert z.status()["sha"] == stand

    assert z.speichere("licht.py", "# veraltet\n", blob="0" * 40)["code"] == 409
    assert z.speichere("../../x.py", "")["code"] == 400
    assert z.api("datei?pfad=skripte/tests/../../zentrale/web.py")["code"] == 400

    assert z.api("skripte/schalten", {"datei": "licht.py", "an": False})["ok"]
    assert z.status()["skripte"][0]["zustand"] == "aus"

    # Das Programm hat damit nichts zu tun, im Gitea steht nur Eigenes
    assert z.api("versionen") == []
    assert [(e["betreff"], e["bereiche"]) for e in z.api("aenderungen")[:2]] == [
        ("licht.py ausgeschaltet", ["Skripte ein und aus"]), ("licht.py angelegt", ["Skripte"])]
    warte_bis(z.ist_uebertragen)
    assert z.git("ls-tree", "--name-only", "main", cwd=z.server).split() == ["CLAUDE.md", "skripte"]


def test_geloeschtes_skript_kommt_mit_test_und_ordner_zurueck(z: Umgebung) -> None:
    quelle, test = SKRIPT.format(titel="Licht"), "def test_x():\n    pass\n"
    pfad, tests = "skripte/regeln/licht.py", "skripte/tests/test_licht.py"
    assert z.speichere("licht.py", quelle)["ok"]
    assert z.api("speichern", {"aenderungen": [{"pfad": tests, "inhalt": test, "blob": None}]})["ok"]
    assert z.api("skripte/verschieben", {"datei": "licht.py", "ordner": "Flur"})["ok"]
    neu = z.api("datei?pfad=skripte/regeln/Flur/licht.py")
    assert z.api("speichern", {"aenderungen": [{"pfad": neu["pfad"], "inhalt": quelle + "# neu\n", "blob": neu["blob"]}]})["ok"]
    stand = {p: z.api(f"datei?pfad={p}")["blob"] for p in (neu["pfad"], tests)}
    assert z.api("speichern", {"aenderungen": [{"pfad": p, "inhalt": None, "blob": b} for p, b in stand.items()]})["ok"]
    assert z.status()["skripte"] == []

    liste = z.api("aenderungen")
    assert "gelöscht" in liste[0]["betreff"] and liste[0]["aktuell"]
    assert z.api(f"aenderungen/{liste[1]['sha']}/herstellen", {})["ok"]
    assert {p: z.api(f"datei?pfad={p}")["blob"] for p in stand} == stand
    # Aus der Zeit vor dem Verschieben: das Skript liegt danach nur am alten Ort
    assert z.api(f"aenderungen/{next(e['sha'] for e in liste if e['betreff'] == 'licht.py angelegt')}/herstellen", {})["ok"]
    assert z.api(f"datei?pfad={pfad}")["blob"] and z.api(f"datei?pfad={neu['pfad']}")["blob"] is None


def test_benachrichtigung_einstellen(z: Umgebung) -> None:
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


def test_bundesland_waehlen(z: Umgebung) -> None:
    f = z.api("einstellungen")["feiertage"]
    assert f["land"] == "" and f["laender"]["SN"] == "Sachsen" and len(f["naechste"]) == 12
    assert z.api("einstellungen/feiertage", {"land": "XX"})["code"] == 400
    assert z.api("einstellungen/feiertage", {"land": "SN"})["ok"]
    f = z.api("einstellungen")["feiertage"]
    assert f["land"] == "SN" and "Buß- und Bettag" in [x["name"] for x in f["naechste"]]
    warte_bis(lambda: z.status()["motor"]["zustand"] == "läuft")


def test_tabelle_behaelt_kommentare(z: Umgebung) -> None:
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


def test_datenpunkte_und_szenen(z: Umgebung) -> None:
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
    assert z.api("datenpunkte/muster/vorschau", {"eintrag": regel})["treffer"] == 0
    assert z.api("datenpunkte/muster/vorschau", {"eintrag": {**regel, "lesen": "q/("}})["feld"] == "lesen"
    assert z.api("datenpunkte", {"muster": {**regel, "lesen": "q/("}, "eintraege": []})["code"] == 400
    laden = {"name": "laden", "lesen": "q/a/level", "setzen": "q/a/level/set", "typ": "zahl", "geraeteart": "rollladen"}
    assert z.api("datenpunkte", {"muster": regel, "eintraege": [laden]})["ok"]
    assert z.api("datenpunkte", {"muster": {**regel, "typ": "text"}, "alt": "weg", "eintraege": []})["code"] == 409
    d = z.api("szenen")
    assert d["muster"] == [regel] and [p["geraeteart"] for p in d["datenpunkte"]] == ["licht", None, "rollladen"]
    assert z.api("tabellen/muster", {"eintrag": None, "alt": "laeden"})["ok"] and len(z.api("szenen")["datenpunkte"]) == 3

    stand = z.api("szenen")
    # Der Änderungsverlauf holt Gelöschtes zurück und lässt den Rest in Ruhe
    assert z.api("tabellen/szenen", {"eintrag": None, "alt": "abend"})["ok"]
    assert z.api("tabellen/datenpunkte", {"eintrag": None, "alt": "licht"})["ok"]
    liste = z.api("aenderungen")
    assert [(e["betreff"], e["bereiche"], e["aktuell"]) for e in liste[:2]] == [
        ("licht gelöscht", ["Datenpunkte"], True), ("Szene abend gelöscht", ["Szenen"], True)]
    assert "abend" in z.api(f"aenderungen/{liste[1]['sha']}")["unterschied"]
    szene_da = next(e["sha"] for e in liste if e["betreff"] == "Szene abend hinzugefügt")
    antwort = z.api(f"aenderungen/{szene_da}/herstellen", {})
    assert antwort["code"] == 400 and "Den Datenpunkt licht gibt es nicht" in antwort["fehler"]
    punkte_da = next(e["sha"] for e in liste if e["betreff"] == "laeden gelöscht")
    assert z.api(f"aenderungen/{punkte_da}/herstellen", {})["ok"] and z.api("szenen")["szenen"] == []
    assert z.api(f"aenderungen/{szene_da}/herstellen", {})["ok"]
    assert z.api("szenen") == stand
    assert z.api(f"aenderungen/{'0' * 40}/herstellen", {})["code"] == 404

    # Eine Tabelle, die es nicht mehr gibt, lässt auch im laufenden Betrieb keine Szene übrig
    warte_bis((z.daten / "lauf/tabellen/szenen.yml").exists)
    warte_bis(z.ist_uebertragen)
    z.schiebe({"skripte/tabellen/szenen.yml": None, "skripte/tabellen/datenpunkte.yml": None})
    z.api("abgleich", {})
    assert z.api("szenen") == {"szenen": [], "datenpunkte": [], "muster": []}
    warte_bis(lambda: not (z.daten / "lauf/tabellen/szenen.yml").exists())


def test_autoupdate_nimmt_nur_gepruefte_skripte(z: Umgebung) -> None:
    gut = z.schiebe({"skripte/regeln/a.py": SKRIPT.format(titel="A")})
    z.api("abgleich", {})
    assert z.eigenes() == gut

    z.schiebe({"skripte/regeln/a.py": "kaputt("})
    z.api("abgleich", {})
    status = z.status()
    assert z.eigenes() == gut and status["server"]["gitea"]["zustand"] == "abgelehnt"
    assert any(not t["ok"] for t in z.api("abgleich/gitea")["tests"])

    besser = z.schiebe({"skripte/regeln/a.py": SKRIPT.format(titel="A2")})
    z.api("abgleich", {})
    assert z.eigenes() == besser


def test_gleichzeitige_aenderungen(z: Umgebung) -> None:
    assert z.speichere("a.py", SKRIPT.format(titel="A"))["ok"]
    warte_bis(z.ist_uebertragen)
    # Server vor neuem Stand schützen, damit beide Seiten auseinanderlaufen
    z.schiebe({"skripte/regeln/b.py": SKRIPT.format(titel="B")})
    assert z.speichere("c.py", SKRIPT.format(titel="C"))["ok"]
    warte_bis(lambda: len(z.status()["skripte"]) == 3)
    warte_bis(z.ist_uebertragen)

    z.schiebe({"skripte/regeln/a.py": SKRIPT.format(titel="Vom Server")})
    blob = z.api("datei?pfad=skripte/regeln/a.py")["blob"]
    assert z.speichere("a.py", SKRIPT.format(titel="Von hier"), blob)["ok"]
    warte_bis(lambda: z.status()["server"]["gitea"].get("zustand") == "konflikt")
    assert z.status()["server"]["gitea"]["dateien"] == ["skripte/regeln/a.py"]
    z.api("abgleich", {"server": "gitea", "bevorzugt": "fremd"})
    assert {s["titel"] for s in z.status()["skripte"]} == {"Vom Server", "B", "C"}
    warte_bis(z.ist_uebertragen)


def test_programm_im_eigenen_repository_wirkt_nicht(z: Umgebung) -> None:
    z.schiebe({"skripte/regeln/a.py": SKRIPT.format(titel="A"), "zentrale/__main__.py": "raise SystemExit(1)\n"})
    z.api("abgleich", {})
    assert [s["titel"] for s in z.status()["skripte"]] == ["A"] and not z.status()["startet_neu"]
    assert "SystemExit(1)" not in z.git("show", "main:zentrale/__main__.py", cwd=z.daten / "repo")


def test_neuinstallation_uebernimmt_den_stand_vom_server(tmp_path: Path) -> None:
    (tmp_path / "eins").mkdir()
    eins = Umgebung(tmp_path / "eins")
    try:
        eins.schiebe({"skripte/regeln/a.py": SKRIPT.format(titel="A"), "README.md": "anders"})
        # Verlauf ohne gemeinsamen Anfang
        eins.git("checkout", "-q", "--orphan", "neu")
        eins.git("commit", "-q", "-m", "Neuer Anfang")
        eins.git("push", "-q", "-f", "origin", "HEAD:main")
        eins.api("abgleich", {})
        assert eins.eigenes() == eins.git("rev-parse", "HEAD")
        assert eins.status()["skripte"][0]["titel"] == "A"
    finally:
        eins.ende()


def test_neue_version_und_rueckweg_lassen_eigenes_in_ruhe(tmp_path: Path) -> None:
    z = Umgebung(tmp_path, quelle=True)
    try:
        warte_bis(lambda: z.status()["version"] == "0.01")
        assert z.speichere("a.py", SKRIPT.format(titel="A"))["ok"]
        (z.quelle / "skripte/regeln/fremd.py").write_text(SKRIPT.format(titel="Fremd"))
        alt = (WURZEL / "zentrale/ablage.py").read_text("utf-8")
        zweite = z.veroeffentliche({"zentrale/ablage.py": alt + "\n# neue Version\n"})
        warte_bis(lambda: z.status()["version"] == "0.02" and not z.status()["startet_neu"])
        warte_bis(lambda: z.status()["quelle"].get("zustand") == "ok")
        gut = z.status()["sha"]
        assert [s["titel"] for s in z.status()["skripte"]] == ["A"]
        assert (z.daten / "versionen" / gut / "zentrale/ablage.py").read_text("utf-8").endswith("# neue Version\n")
        warte_bis(z.ist_uebertragen)
        assert "zentrale" not in z.git("ls-tree", "--name-only", "main", cwd=z.server)

        # Von Hand auf eine ältere Version, das Skript bleibt, und das Autoupdate springt nicht gleich zurück
        ziel = z.api("versionen")[-1]["sha"]
        assert z.api(f"versionen/{ziel}/herstellen", {})["ok"]
        warte_bis(lambda: z.status()["version"] == "0.01" and not z.status()["startet_neu"])
        z.api("abgleich", {})
        assert z.status()["version"] == "0.01" and [s["titel"] for s in z.status()["skripte"]] == ["A"]
        assert z.api(f"versionen/{zweite}/herstellen", {})["ok"]
        warte_bis(lambda: z.status()["version"] == "0.02" and not z.status()["startet_neu"])
        warte_bis(lambda: z.status()["quelle"].get("zustand") == "ok")

        # Ohne Tag war die CI noch nicht grün, dann bleibt alles, wie es ist
        z.veroeffentliche({"zentrale/__main__.py": "raise SystemExit(1)\n"}, geprueft=False)
        assert z.status()["quelle"]["zustand"] == "ok" and z.status()["version"] == "0.02" and len(z.api("versionen")) == 2
        z.vergib_nummer()
        z.api("abgleich", {})
        warte_bis(lambda: z.status()["quelle"].get("zustand") == "abgelehnt")
        warte_bis(lambda: z.status()["motor"]["zustand"] == "läuft")
        assert z.status()["version"] == "0.02" and [s["titel"] for s in z.status()["skripte"]] == ["A"]
        assert [(v["nummer"], v["live"]) for v in z.api("versionen")] == [("0.03", False), ("0.02", True), ("0.01", False)]
    finally:
        z.ende()


def test_umzug_aus_dem_gemeinsamen_repository(tmp_path: Path) -> None:
    """Vor der Trennung lag auf dem Server auch das Programm."""
    z = Umgebung(tmp_path, quelle=True)
    try:
        assert z.speichere("a.py", SKRIPT.format(titel="A"))["ok"]
        assert z.api("tabellen/dienste", {"eintrag": {"name": "x", "tcp": "127.0.0.1:1"}})["ok"]
        warte_bis(z.ist_uebertragen)
        z.halte_an()
        repo = z.daten / "repo"
        alt = z.git("rev-parse", "main", cwd=repo)
        z.git("update-ref", "-d", "refs/heads/eigenes", cwd=repo)
        z.git("push", "-q", "-f", z.server, "main:main", cwd=repo)
        z.git("update-ref", "refs/server/gitea", alt, cwd=repo)

        z.starte()
        warte_bis(lambda: z.server_stand() != alt and z.ist_uebertragen())
        z.git("merge-base", "--is-ancestor", alt, "main", cwd=z.server)
        assert z.git("ls-tree", "--name-only", "main", cwd=z.server).split() == ["CLAUDE.md", "skripte"]
        assert z.status()["sha"] == alt and [s["titel"] for s in z.status()["skripte"]] == ["A"]
        assert z.api("tabellen")["dienste"][0]["name"] == "x"
        assert {"a.py angelegt", "x hinzugefügt"} <= {e["betreff"] for e in z.api("aenderungen")}

        # Jemand arbeitet noch mit einem Klon von vorher
        z.git("clone", "-q", z.server, z.kopie, cwd=z.server)
        z.git("checkout", "-q", "-b", "von_vorher", alt)
        (z.kopie / "skripte/regeln/b.py").write_text(SKRIPT.format(titel="B"))
        z.git("add", "-A")
        z.git("commit", "-q", "-m", "B dazu")
        z.git("merge", "-q", "--no-edit", "origin/main")
        z.git("push", "-q", "origin", "HEAD:main")
        z.api("abgleich", {})
        assert {s["titel"] for s in z.status()["skripte"]} == {"A", "B"}
    finally:
        z.ende()
