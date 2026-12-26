"""Programm und Eigenes liegen lokal zusammen, haben aber getrennte Verläufe."""
from pathlib import Path

import pytest

from zentrale.repo import EIGENES, HINWEIS, PROGRAMM, Repo

REGEL, SZENEN, TOPICS = "skripte/regeln/a.py", "skripte/tabellen/szenen.yml", "skripte/tabellen/topics.yml"
ZEIT = "2026-01-01T00:00:00+0000"


@pytest.fixture
async def repo(tmp_path: Path) -> Repo:
    quelle = tmp_path / "quelle"
    for name, inhalt in {TOPICS: "werte: []\n", "zentrale/ablauf.py": "1\n", HINWEIS: "# Eigene Skripte\n", "README.md": "RUSH\n"}.items():
        (quelle / name).parent.mkdir(parents=True, exist_ok=True)
        (quelle / name).write_text(inhalt)
    r = Repo(tmp_path / "repo")
    await r.anlegen(quelle, ZEIT)
    return r


async def dazu(repo: Repo, aenderungen: dict[str, str], nachricht: str) -> str:
    sha = await repo.aendere(await repo.kopf(), aenderungen, nachricht)
    assert sha
    await repo.setze_main(sha)
    return sha


async def test_frische_installation_beginnt_ohne_programm(repo: Repo) -> None:
    assert await repo.halte_eigenes_fest(ZEIT) and not await repo.halte_eigenes_fest(ZEIT)
    assert await repo.git("rev-list", "--count", EIGENES) == "1"
    assert (await repo.git("ls-tree", "-r", "--name-only", EIGENES)).split() == ["CLAUDE.md", TOPICS]


async def test_gemeinsames_repository_wird_getrennt(repo: Repo) -> None:
    await dazu(repo, {REGEL: "a = 1\n"}, "Skript")
    alt = await dazu(repo, {SZENEN: "szenen: []\n"}, "Szene")
    await repo.halte_eigenes_fest(ZEIT)
    # Ein weiterer Commit auf dem alten Stand: kein Force-Push nötig, die Geschichte der Skripte bleibt
    assert await repo.kopf(f"{EIGENES}^") == alt
    assert (await repo.git("ls-tree", "-r", "--name-only", EIGENES)).split() == ["CLAUDE.md", REGEL, SZENEN, TOPICS]
    assert await repo.kopf() == alt and await repo.datei("main", "zentrale/ablauf.py")
    assert [(e["betreff"], e["dateien"]) for e in await repo.aenderungen()] == [
        ("Szene", [SZENEN]), ("Skript", [REGEL]), ("RUSH 0.01", [TOPICS])]

    await dazu(repo, {REGEL: "a = 2\n"}, "Skript geändert")
    await repo.halte_eigenes_fest(ZEIT)
    assert [(e["betreff"], e["aktuell"]) for e in await repo.aenderungen(2)] == [("Skript geändert", True), ("Szene", True)]
    # Was nur das Programm betrifft, steht dort nicht
    await dazu(repo, {"README.md": "neu\n"}, "RUSH aktualisiert")
    assert not await repo.halte_eigenes_fest(ZEIT)


async def test_programm_wird_am_inhalt_erkannt(repo: Repo) -> None:
    assert await repo.verlauf(None) == [] and await repo.programm("main") is None
    # So sieht die Veröffentlichung aus: eigene Geschichte, leere Tabellen
    erste = await repo.git("commit-tree", "main^{tree}", "-m", "Erste")
    zweite = await repo.aendere(erste, {"README.md": "neu\n"}, "Zweite")
    await repo.git("update-ref", PROGRAMM, zweite)
    await dazu(repo, {REGEL: "a = 1\n"}, "Skript")
    assert await repo.programm("main") == erste
    assert [(v["nummer"], v["betreff"], v["live"], v["herstellbar"]) for v in await repo.verlauf(erste)] == [
        ("0.02", "Zweite", False, True), ("0.01", "Erste", True, True)]
    await repo.setze_main(await repo.ersetze_system("main", zweite, "RUSH aktualisiert"))
    assert await repo.programm("main") == zweite and await repo.datei("main", REGEL)


async def test_vom_server_kommt_nur_eigenes(repo: Repo) -> None:
    fremd = await repo.aendere("main", {REGEL: "a = 1\n", "zentrale/ablauf.py": "böse\n"}, "Von außen")
    sha = await repo.ersetze_eigenes("main", fremd, "Von außen")
    assert await repo.datei(sha, REGEL) == "a = 1\n" and await repo.datei(sha, "zentrale/ablauf.py") == "1\n"
