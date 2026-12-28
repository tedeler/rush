"""Programm und Eigenes liegen lokal zusammen, haben aber getrennte Verläufe."""
from pathlib import Path
from typing import Any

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


async def test_neue_versionen_nur_mit_tag(repo: Repo, tmp_path: Path) -> None:
    """Den Tag vergibt die CI nach grünen Prüfungen. Ein roter Stand auf main kommt so nie an."""
    quelle, url = Repo(tmp_path / "rush"), str(tmp_path / "rush")
    await quelle.anlegen(tmp_path / "quelle", ZEIT)
    erste = await quelle.kopf()
    assert await repo.hole_programm(url) == erste       # eine Quelle ganz ohne Tags, etwa eine eigene: main zählt

    ohne_tag = await dazu(quelle, {"README.md": "zwei\n"}, "Zwei")
    assert await repo.hole_programm(url) == ohne_tag
    await quelle.git("tag", "v0.01", erste)
    assert await repo.hole_programm(url) == ohne_tag       # nie zurück auf eine ältere

    dritte = await dazu(quelle, {"README.md": "drei\n"}, "Drei")
    assert await repo.hole_programm(url) == ohne_tag == await repo.kopf(PROGRAMM)
    await quelle.git("tag", "v0.03", dritte)
    zehnte = await dazu(quelle, {"README.md": "zehn\n"}, "Zehn")
    await quelle.git("tag", "-a", "-m", "Zehn", "v0.10", zehnte)
    await dazu(quelle, {"README.md": "rot\n"}, "Rot")
    assert await repo.hole_programm(url) == zehnte == await repo.kopf(PROGRAMM)

    await quelle.git("tag", "v9.00", await quelle.aendere(dritte, {"README.md": "daneben\n"}, "Nicht auf main") or "")
    assert await repo.hole_programm(url) == zehnte


async def test_verlauf_des_eigenen_fragt_git_nicht_je_eintrag(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """Mit einem Aufruf je Eintrag dauerte die Seite „Versionen“ mehrere Sekunden."""
    for nr in range(4):
        await dazu(repo, {REGEL: f"{nr}\n", "README.md": f"{nr}\n"}, f"Stand {nr}")
    await dazu(repo, {REGEL: None, SZENEN: "szenen: []\n"}, "Skript weg, Szenen dazu")      # type: ignore[dict-item]  # None löscht
    await dazu(repo, {REGEL: "3\n"}, "Skript wieder da")
    git: Any = repo.git
    aufrufe: list[str] = []

    async def zaehle(*argumente: str, **mehr: Any) -> Any:
        aufrufe.append(argumente[0])
        return await git(*argumente, **mehr)
    monkeypatch.setattr(repo, "git", zaehle)
    liste = await repo.aenderungen()
    assert len(aufrufe) <= 5
    assert [(e["betreff"], e["dateien"], e["aktuell"]) for e in liste] == [
        ("Skript wieder da", [REGEL], True), ("Skript weg, Szenen dazu", [REGEL, SZENEN], False), ("Stand 3", [REGEL], True),
        ("Stand 2", [REGEL], False), ("Stand 1", [REGEL], False), ("Stand 0", [REGEL], False), ("RUSH 0.01", [TOPICS], True)]
    assert [e["betreff"] for e in await repo.aenderungen(2, 1)] == ["Skript weg, Szenen dazu", "Stand 3"]
