"""Versionen zählen nur RUSH und die Skripte. Was in der Oberfläche gepflegt wird, hat einen eigenen Verlauf."""
import pytest

from zentrale.repo import Repo

REGEL, SZENEN, PUNKTE = "skripte/regeln/a.py", "skripte/tabellen/szenen.yml", "skripte/tabellen/datenpunkte.yml"


@pytest.fixture
async def repo(tmp_path):
    quelle = tmp_path / "quelle"
    (quelle / "skripte/tabellen").mkdir(parents=True)
    (quelle / "skripte/tabellen/topics.yml").write_text("werte: []\n")
    (quelle / "programm.txt").write_text("1\n")
    r = Repo(tmp_path / "repo")
    await r.anlegen(quelle, "2026-01-01T00:00:00+0000")
    return r


async def dazu(repo, aenderungen, nachricht, basis="main"):
    sha = await repo.aendere(await repo.kopf(basis), aenderungen, nachricht)
    if basis == "main":
        await repo.setze_main(sha)
    return sha


async def test_tabellen_sind_keine_version(repo):
    await dazu(repo, {REGEL: "a = 1\n"}, "Skript")
    szene = await dazu(repo, {SZENEN: "szenen: []\n"}, "Szene")
    assert await repo.nummer(szene) == "0.02"
    beides = await dazu(repo, {REGEL: "a = 2\n", SZENEN: "szenen: [1]\n"}, "Beides")
    await dazu(repo, {PUNKTE: "datenpunkte: []\n"}, "Datenpunkt")

    assert [(e["nummer"], e["betreff"], e["live"]) for e in await repo.verlauf("main")] == [
        ("0.03", "Beides", True), ("0.02", "Skript", False), ("0.01", "RUSH 0.01", False)]
    assert [e["betreff"] for e in await repo.verlauf("main", 1, 1)] == ["Skript"]
    assert "szenen.yml" not in await repo.unterschied(beides)

    liste = await repo.aenderungen("main")
    assert [(e["betreff"], e["tabellen"], e["aktuell"]) for e in liste] == [
        ("Datenpunkt", ["datenpunkte.yml"], True), ("Beides", ["szenen.yml"], True), ("Szene", ["szenen.yml"], False),
        ("RUSH 0.01", ["topics.yml"], True)]
    assert "a.py" not in await repo.unterschied(beides, tabellen=True)


async def test_alte_version_laesst_tabellen_wie_sie_sind(repo):
    alt = await dazu(repo, {REGEL: "a = 1\n", SZENEN: "szenen: [alt]\n"}, "Alt")
    await dazu(repo, {REGEL: None, SZENEN: "szenen: [neu]\n", PUNKTE: "datenpunkte: []\n"}, "Neu")
    sha = await repo.wie(await repo.kopf(), alt, "Zurück")
    assert await repo.datei(sha, REGEL) == "a = 1\n"
    assert await repo.datei(sha, SZENEN) == "szenen: [neu]\n" and await repo.datei(sha, PUNKTE)
    assert await repo.wie(sha, alt, "Noch einmal") is None


async def test_zusammengefuehrtes_zaehlt_richtig(repo):
    start = await repo.kopf()
    await dazu(repo, {REGEL: "a = 1\n"}, "Skript hier")
    fremd = await dazu(repo, {SZENEN: "szenen: []\n"}, "Szene dort", start)
    zusammen, konflikte = await repo.verbinde(await repo.kopf(), fremd)
    assert konflikte == []
    await repo.setze_main(zusammen)
    spaeter = await dazu(repo, {"skripte/regeln/b.py": "b = 1\n"}, "Danach")
    namen = [e["betreff"] for e in await repo.verlauf("main")]
    assert "Szene dort" not in namen and {"Skript hier", "Danach"} <= set(namen)
    assert await repo.nummer(spaeter) == f"{len(namen) / 100:.2f}" > await repo.nummer(zusammen)
    assert "Szene dort" in [e["betreff"] for e in await repo.aenderungen("main")]
