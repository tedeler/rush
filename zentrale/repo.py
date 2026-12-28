"""Git-Zugriffe. Drei Verläufe liegen in einem lokalen Repository:

main                  was live ist, Programm und Eigenes zusammen. Bleibt hier, damit der Rückweg immer beides betrifft.
eigenes               nur skripte/ mit Skripten, Szenen und anderen Tabellen. Das geht zu GitHub und Gitea.
refs/server/rush      das Programm, wie es veröffentlicht ist. Von dort kommen Versionen und ihre Nummern.
"""
import asyncio
import io
import os
import shutil
import tarfile
import tempfile
from collections.abc import AsyncIterator, Collection
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal, overload

ASKPASS = Path(__file__).with_name("askpass.sh")
NAME, MAIL = "RUSH", "rush@localhost"
EIGENES, PROGRAMM = "refs/heads/eigenes", "refs/server/rush"
FORMAT = "%H%x1f%an%x1f%aI%x1f%s%x1f%P"      # ein Eintrag im Verlauf, gelesen von _kopf()
QUELLE_MAIN, QUELLE_TAGS = "refs/quelle/main", "refs/quelle/v"      # was dort liegt, auch Ungeprüftes
HINWEIS = "zentrale/vorlagen/eigenes.md"      # wird im eigenen Repository zur CLAUDE.md. Fehlt es, kennt die Version die Trennung nicht


class GitFehler(RuntimeError):
    pass


class Repo:
    def __init__(self, pfad: Path) -> None:
        self.pfad = Path(pfad)
        self._nummern: dict[str, str] = {}

    @overload
    async def git(self, *argumente: str | Path, token: str | None = None, cwd: Path | None = None, roh: Literal[False] = False,
                  zeit: str | None = None, zeitlimit: int = 60, ok: Collection[int] = (0,)) -> str: ...

    @overload
    async def git(self, *argumente: str | Path, token: str | None = None, cwd: Path | None = None, roh: Literal[True],
                  zeit: str | None = None, zeitlimit: int = 60, ok: Collection[int] = (0,)) -> bytes: ...

    async def git(self, *argumente: str | Path, token: str | None = None, cwd: Path | None = None, roh: bool = False,
                  zeit: str | None = None, zeitlimit: int = 60, ok: Collection[int] = (0,)) -> str | bytes:
        umgebung = {
            "PATH": os.environ["PATH"], "HOME": str(self.pfad.parent), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": str(ASKPASS), "ZENTRALE_TOKEN": token or "",
            "GIT_AUTHOR_NAME": NAME, "GIT_AUTHOR_EMAIL": MAIL, "GIT_COMMITTER_NAME": NAME, "GIT_COMMITTER_EMAIL": MAIL}
        for name in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "GIT_SSL_CAINFO", "SSL_CERT_FILE"):
            if name in os.environ:
                umgebung[name] = os.environ[name]
        if zeit:
            umgebung.update(GIT_AUTHOR_DATE=zeit, GIT_COMMITTER_DATE=zeit)
        prozess = await asyncio.create_subprocess_exec(
            "git", "-c", "core.quotepath=off", "-c", "push.negotiate=false", *argumente, cwd=cwd or self.pfad,
            env=umgebung, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE)
        try:
            aus, fehler = await asyncio.wait_for(prozess.communicate(), zeitlimit)
        except TimeoutError:
            raise GitFehler(f"git {argumente[0]} hat nach {zeitlimit} s nicht geantwortet") from None
        finally:
            if prozess.returncode is None:
                prozess.kill()
                await prozess.wait()
        if prozess.returncode not in ok:
            raise GitFehler(fehler.decode("utf-8", "replace").strip() or f"git {argumente[0]} fehlgeschlagen")
        return aus if roh else aus.decode("utf-8", "replace").rstrip("\n")

    async def anlegen(self, quelle: Path, zeit: str) -> str:
        """Neues Repository mit dem Inhalt des Images. Feste Zeit: Gleicher Inhalt ergibt den gleichen Commit."""
        self.pfad.mkdir(parents=True)
        await self.git("init", "-q", "-b", "main")
        kopiere(quelle, self.pfad)
        await self.git("add", "-A")
        await self.git("commit", "-q", "-m", "RUSH 0.01", zeit=zeit)
        return await self.kopf()

    async def kopf(self, ref: str = "main") -> str:
        return await self.git("rev-parse", "--verify", f"{ref}^{{commit}}")

    async def setze_main(self, sha: str) -> None:
        await self.git("update-ref", "refs/heads/main", sha)

    async def nummer(self, sha: str) -> str:
        """Versionsnummer eines Commits von RUSH: 0.01 für den ersten, jeder weitere zählt 0.01 hoch, wie in .github/version.py."""
        if sha not in self._nummern:
            self._nummern[sha] = f"{int(await self.git('rev-list', '--count', sha)) / 100:.2f}"
        return self._nummern[sha]

    async def gibt_es(self, ref: str) -> bool:
        return bool(await self.git("for-each-ref", "--format=%(refname)", ref))

    async def ist_vorfahre(self, alt: str, neu: str) -> bool:
        try:
            await self.git("merge-base", "--is-ancestor", alt, neu)
            return True
        except GitFehler:
            return False

    async def datei(self, sha: str, pfad: str) -> str | None:
        try:
            return (await self.git("show", f"{sha}:{pfad}", roh=True)).decode("utf-8")
        except GitFehler:
            return None

    async def dateien(self, sha: str, ordner: str) -> dict[str, str]:
        """{Pfad: Blob-Kennung} unterhalb eines Ordners."""
        zeilen = (await self.git("ls-tree", "-r", sha, "--", ordner + "/")).splitlines()
        return {pfad: kopf.split()[2] for kopf, pfad in (z.split("\t", 1) for z in zeilen)}

    async def geaendert(self, alt: str, neu: str) -> list[str]:
        return (await self.git("diff", "--name-only", "--no-renames", alt, neu)).splitlines()

    @asynccontextmanager
    async def arbeitskopie(self, sha: str) -> AsyncIterator[Path]:
        ordner = Path(tempfile.mkdtemp(prefix="arbeit-", dir=self.pfad.parent))
        try:
            await self.git("worktree", "add", "-q", "--detach", "-f", str(ordner / "w"), sha)
            yield ordner / "w"
        finally:
            shutil.rmtree(ordner, ignore_errors=True)
            await self.git("worktree", "prune")

    async def _commit(self, ordner: Path, nachricht: str) -> str | None:
        await self.git("add", "-A", cwd=ordner)
        if not await self.git("status", "--porcelain", cwd=ordner):
            return None
        await self.git("commit", "-q", "-m", nachricht, cwd=ordner)
        return await self.git("rev-parse", "HEAD", cwd=ordner)

    async def aendere(self, basis: str, aenderungen: dict[str, str | None], nachricht: str,
                      umzug: dict[str, str] | None = None) -> str | None:
        """Commit auf basis mit {Pfad: Inhalt oder None zum Löschen}, vorher umzug {alter Pfad: neuer Pfad}.
        None, wenn sich nichts ändert."""
        async with self.arbeitskopie(basis) as ordner:
            for alt, neu in (umzug or {}).items():
                (ordner / neu).parent.mkdir(parents=True, exist_ok=True)
                os.replace(ordner / alt, ordner / neu)
            for pfad, inhalt in aenderungen.items():
                ziel = ordner / pfad
                if inhalt is None:
                    ziel.unlink(missing_ok=True)
                else:
                    ziel.parent.mkdir(parents=True, exist_ok=True)
                    ziel.write_text(inhalt, "utf-8")
            return await self._commit(ordner, nachricht)

    async def ersetze_system(self, basis: str, quelle: str | Path, nachricht: str) -> str | None:
        """Übernimmt alles außer skripte/ aus einem Ordner oder einem Commit."""
        async with self.arbeitskopie(basis) as ordner:
            for eintrag in ordner.iterdir():
                if eintrag.name not in (".git", "skripte"):
                    shutil.rmtree(eintrag) if eintrag.is_dir() else eintrag.unlink()
            if isinstance(quelle, Path):
                kopiere(quelle, ordner, ohne=("skripte",))
            else:
                await self.git("checkout", quelle, "--", ".", ":(exclude)skripte", cwd=ordner)
            return await self._commit(ordner, nachricht)

    async def verbinde(self, eigen: str, fremd: str, bevorzugt: str | None = None) -> tuple[str | None, list[str]]:
        """Führt zwei Stände zusammen. Gibt (Commit, Konfliktdateien) zurück."""
        async with self.arbeitskopie(eigen) as ordner:
            strategie = {"eigen": ["-X", "ours"], "fremd": ["-X", "theirs"]}.get(bevorzugt or "", [])
            try:
                await self.git("merge", "-q", "--no-edit", "-m", "Änderungen zusammengeführt", *strategie, fremd,
                               cwd=ordner)
            except GitFehler:
                konflikte = (await self.git("diff", "--name-only", "--diff-filter=U", cwd=ordner)).splitlines()
                if not konflikte:
                    raise
                if not bevorzugt:
                    return None, konflikte
                # Hier hat eine Seite eine Datei gelöscht, die die andere geändert hat
                seite = "--ours" if bevorzugt == "eigen" else "--theirs"
                for datei in konflikte:
                    try:
                        await self.git("checkout", seite, "--", datei, cwd=ordner)
                    except GitFehler:
                        (ordner / datei).unlink(missing_ok=True)
                await self.git("add", "-A", cwd=ordner)
                await self.git("commit", "-q", "--no-edit", cwd=ordner)
            return await self.git("rev-parse", "HEAD", cwd=ordner), []

    async def ersetze_eigenes(self, basis: str, quelle: str, nachricht: str) -> str | None:
        """Übernimmt nur skripte/ aus einem Commit. None, wenn sich nichts ändert."""
        async with self.arbeitskopie(basis) as ordner:
            await self._nimm_skripte(ordner, quelle)
            return await self._commit(ordner, nachricht)

    async def _nimm_skripte(self, ordner: Path, quelle: str) -> None:
        shutil.rmtree(ordner / "skripte", ignore_errors=True)
        if await self.dateien(quelle, "skripte"):
            await self.git("checkout", quelle, "--", "skripte", cwd=ordner)

    async def halte_eigenes_fest(self, zeit: str) -> bool:
        """Bringt den Verlauf des Eigenen auf den Stand von main. Beim ersten Mal entsteht er: Gab es schon einen gemeinsamen,
        entfernt ein weiterer Commit daraus das Programm, damit die Geschichte der Skripte erhalten bleibt und ein Server ihn
        ohne Force-Push annimmt. True, wenn etwas dazukam."""
        main = await self.kopf()
        alt = await self.kopf(EIGENES) if await self.gibt_es(EIGENES) else None
        frisch = alt is None and int(await self.git("rev-list", "--count", main)) == 1
        gemischt = alt is None or await self.datei(alt, "zentrale/ablauf.py") is not None
        if alt and not gemischt and await self.dateien(alt, "skripte") == await self.dateien(main, "skripte"):
            return False
        async with self.arbeitskopie(alt or main) as ordner:
            if gemischt:
                for eintrag in ordner.iterdir():
                    if eintrag.name != ".git":
                        shutil.rmtree(eintrag) if eintrag.is_dir() else eintrag.unlink()
                (ordner / "CLAUDE.md").write_text(await self.datei(main, HINWEIS) or "", "utf-8")
            await self._nimm_skripte(ordner, main)
            await self.git("add", "-A", cwd=ordner)
            baum = await self.git("write-tree", cwd=ordner)
        if frisch:
            sha = await self.git("commit-tree", baum, "-m", "Eigene Skripte für RUSH", zeit=zeit)
        else:
            text = "Programm entfernt, es kommt jetzt direkt von RUSH" if gemischt else await self.git("log", "-1", "--format=%s", main)
            sha = await self.git("commit-tree", baum, "-p", alt or main, "-m", text)
        await self.git("update-ref", EIGENES, sha)
        return True

    async def programm(self, sha: str) -> str | None:
        """Welcher veröffentlichte Commit von RUSH steckt in diesem Stand? None, wenn es keiner ist."""
        async def inhalt(ref: str) -> list[str]:
            return [z for z in (await self.git("ls-tree", ref)).splitlines() if not z.endswith("\tskripte")]
        if not await self.gibt_es(PROGRAMM):
            return None
        hier = await inhalt(sha)
        for kandidat in (await self.git("log", "-300", "--format=%H", PROGRAMM)).splitlines():
            if await inhalt(kandidat) == hier:
                return kandidat
        return None

    async def auspacken(self, sha: str, ziel: Path) -> Path:
        """Legt einen Stand als schreibgeschützt gedachten Ordner ab."""
        if ziel.exists():
            return ziel
        archiv = await self.git("archive", "--format=tar", sha, roh=True)
        neu = Path(tempfile.mkdtemp(prefix="neu-", dir=ziel.parent))
        with tarfile.open(fileobj=io.BytesIO(archiv)) as tar:
            tar.extractall(neu, filter="data")
        neu.chmod(0o755)
        os.replace(neu, ziel)
        return ziel

    async def _log(self, sha: str, anzahl: int, ab: int) -> list[dict[str, Any]]:
        text = await self.git("log", "--full-history", f"--skip={ab}", f"-{anzahl}", f"--format={FORMAT}", sha)
        return [_kopf(z) for z in text.splitlines()]

    async def verlauf(self, laeuft: str | None, anzahl: int = 30, ab: int = 0) -> list[dict[str, Any]]:
        """Versionen von RUSH, die neueste zuerst. laeuft: der Commit, der gerade live ist"""
        if not await self.gibt_es(PROGRAMM):
            return []
        liste = await self._log(PROGRAMM, anzahl, ab)
        for e in liste:
            e.update(nummer=await self.nummer(e["sha"]), live=e["sha"] == laeuft,
                     herstellbar=await self.datei(e["sha"], HINWEIS) is not None)
        return liste

    async def eigenes(self) -> str:
        return EIGENES if await self.gibt_es(EIGENES) else "main"       # solange eine neue Version auf Probe läuft

    async def aenderungen(self, anzahl: int = 30, ab: int = 0) -> list[dict[str, Any]]:
        """Verlauf des Eigenen. aktuell: Die betroffenen Dateien sehen heute noch genauso aus."""
        jetzt = await self.dateien("main", "skripte")
        # Alles in einem Aufruf: Je Eintrag einzeln gefragt, dauert die Liste mehrere Sekunden
        text = await self.git("log", "--full-history", f"--skip={ab}", f"-{anzahl}", "--raw", "--no-abbrev", "--no-renames",
                              "--diff-merges=first-parent", f"--format=%x1e{FORMAT}", await self.eigenes(), "--", "skripte")
        liste = []
        for eintrag in text.split("\x1e")[1:]:
            kopf, *zeilen = eintrag.splitlines()
            # :alter Modus, neuer Modus, alter Blob, neuer Blob, Art und nach dem Tab der Pfad
            damals = {pfad: angaben.split()[3] for angaben, pfad in (z.split("\t", 1) for z in zeilen if z) if eigene_datei(pfad)}
            liste.append({**_kopf(kopf), "dateien": list(damals), "aktuell": all(
                blob == jetzt.get(pfad, "0" * len(blob)) for pfad, blob in damals.items())})
        return liste

    async def geaenderte_skripte(self, sha: str) -> list[str]:
        return [p for p in await self.geaendert(await self._davor(sha), sha) if eigene_datei(p)]

    async def _davor(self, sha: str) -> str:
        eltern = (await self.git("rev-list", "--parents", "-1", sha)).split()[1:]
        return eltern[0] if eltern else await self.git("hash-object", "-t", "tree", "/dev/null")

    async def unterschied(self, sha: str, nur: str = ".") -> str:
        return await self.git("diff", "--no-color", "--no-ext-diff", await self._davor(sha), sha, "--", nur)

    async def hole_programm(self, url: str) -> str | None:
        """Holt die neueste geprüfte Version von RUSH: die mit dem höchsten Tag auf main, den die CI erst nach grünen Prüfungen vergibt.
        Eine Quelle ganz ohne Tags zählt mit main. Zurück auf eine ältere Version als die zuletzt geholte geht es nie."""
        main = await self.hole("rush", url, "", QUELLE_MAIN)
        if main is None:
            return None
        await self.git("fetch", "-q", "--no-tags", "--prune", url, f"+refs/tags/v*:{QUELLE_TAGS}*")
        tags = (await self.git("for-each-ref", "--format=%(refname)", f"{QUELLE_TAGS}*")).splitlines()
        auf_main = (await self.git("for-each-ref", f"--merged={main}", "--sort=-v:refname", "--format=%(refname)",
                                   f"{QUELLE_TAGS}*")).splitlines()
        neu = await self.kopf(auf_main[0]) if auf_main else None if tags else main
        if await self.gibt_es(PROGRAMM):
            bisher = await self.kopf(PROGRAMM)
            if neu is None or await self.ist_vorfahre(neu, bisher):
                return bisher
        if neu:
            await self.git("update-ref", PROGRAMM, neu)
        return neu

    async def hole(self, name: str, url: str, token: str, ziel: str | None = None) -> str | None:
        """Holt main vom Server. None, wenn das Repository dort noch leer ist."""
        ref = ziel or f"refs/server/{name}"
        zeilen = (await self.git("ls-remote", "--heads", url, token=token, zeitlimit=30)).splitlines()
        if not zeilen:
            return None
        if not any(z.endswith("\trefs/heads/main") for z in zeilen):
            raise GitFehler("Das Repository hat keinen Zweig 'main'")
        await self.git("fetch", "-q", "--no-tags", url, f"+refs/heads/main:{ref}", token=token)
        return await self.kopf(ref)

    async def schiebe(self, name: str, url: str, token: str, sha: str) -> None:
        await self.git("push", "-q", url, f"{sha}:refs/heads/main", token=token)
        await self.git("update-ref", f"refs/server/{name}", sha)


def eigene_datei(pfad: str) -> bool:
    return pfad.startswith("skripte/") and pfad.endswith((".py", ".yml"))


def _kopf(zeile: str) -> dict[str, Any]:
    kennung, autor, zeit, betreff, eltern = zeile.split("\x1f")
    return {"sha": kennung, "autor": autor, "zeit": zeit, "betreff": betreff, "zusammengefuehrt": " " in eltern}


def kopiere(quelle: Path, ziel: Path, ohne: Collection[str] = ()) -> None:
    """Kopiert den Quellstand ohne Laufzeitdaten."""
    weg = {".git", "data", "__pycache__", ".pytest_cache", ".venv", ".env", *ohne}

    def ignoriere(ordner: str, namen: list[str]) -> set[str]:
        oben = Path(ordner) == Path(quelle)
        return {n for n in namen if n in ("__pycache__", ".pytest_cache") or (oben and n in weg)}
    shutil.copytree(quelle, ziel, ignore=ignoriere, dirs_exist_ok=True)
    (Path(ziel) / "data").mkdir(exist_ok=True)
    (Path(ziel) / "data/.gitkeep").touch()
