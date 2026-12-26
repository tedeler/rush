"""Git-Zugriffe. Jede Änderung wird ein Commit, der Zweig main ist immer der live geschaltete Stand."""
import asyncio
import io
import os
import shutil
import tarfile
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

ASKPASS = Path(__file__).with_name("askpass.sh")
NAME, MAIL = "RUSH", "rush@localhost"


class GitFehler(RuntimeError):
    pass


class Repo:
    def __init__(self, pfad):
        self.pfad = Path(pfad)
        self._nummern = {}

    async def git(self, *argumente, token=None, cwd=None, roh=False, zeit=None, zeitlimit=60, ok=(0,)):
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

    async def anlegen(self, quelle, zeit):
        """Neues Repository mit dem Inhalt des Images. Feste Zeit: Gleicher Inhalt ergibt den gleichen Commit."""
        self.pfad.mkdir(parents=True)
        await self.git("init", "-q", "-b", "main")
        kopiere(quelle, self.pfad)
        await self.git("add", "-A")
        await self.git("commit", "-q", "-m", "RUSH 0.01", zeit=zeit)
        return await self.kopf()

    async def kopf(self, ref="main"):
        return await self.git("rev-parse", "--verify", f"{ref}^{{commit}}")

    async def setze_main(self, sha):
        await self.git("update-ref", "refs/heads/main", sha)

    async def nummer(self, sha):
        """Versionsnummer: 0.01 für den ersten Commit, jeder weitere zählt 0.01 hoch."""
        if sha not in self._nummern:
            self._nummern[sha] = f"{int(await self.git('rev-list', '--count', sha)) / 100:.2f}"
        return self._nummern[sha]

    async def ist_vorfahre(self, alt, neu):
        try:
            await self.git("merge-base", "--is-ancestor", alt, neu)
            return True
        except GitFehler:
            return False

    async def datei(self, sha, pfad):
        try:
            return (await self.git("show", f"{sha}:{pfad}", roh=True)).decode("utf-8")
        except GitFehler:
            return None

    async def dateien(self, sha, ordner):
        """{Pfad: Blob-Kennung} unterhalb eines Ordners."""
        zeilen = (await self.git("ls-tree", "-r", sha, "--", ordner + "/")).splitlines()
        return {pfad: kopf.split()[2] for kopf, pfad in (z.split("\t", 1) for z in zeilen)}

    async def geaendert(self, alt, neu):
        return (await self.git("diff", "--name-only", "--no-renames", alt, neu)).splitlines()

    @asynccontextmanager
    async def arbeitskopie(self, sha):
        ordner = Path(tempfile.mkdtemp(prefix="arbeit-", dir=self.pfad.parent))
        try:
            await self.git("worktree", "add", "-q", "--detach", "-f", str(ordner / "w"), sha)
            yield ordner / "w"
        finally:
            shutil.rmtree(ordner, ignore_errors=True)
            await self.git("worktree", "prune")

    async def _commit(self, ordner, nachricht):
        await self.git("add", "-A", cwd=ordner)
        if not await self.git("status", "--porcelain", cwd=ordner):
            return None
        await self.git("commit", "-q", "-m", nachricht, cwd=ordner)
        return await self.git("rev-parse", "HEAD", cwd=ordner)

    async def aendere(self, basis, aenderungen, nachricht, umzug=None):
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

    async def ersetze_system(self, basis, quelle, nachricht):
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

    async def verbinde(self, eigen, fremd, bevorzugt=None):
        """Führt zwei Stände zusammen. Gibt (Commit, Konfliktdateien) zurück."""
        async with self.arbeitskopie(eigen) as ordner:
            strategie = {"eigen": ("-X", "ours"), "fremd": ("-X", "theirs")}.get(bevorzugt, ())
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

    async def wie(self, basis, alt, nachricht):
        """Neuer Commit auf basis mit exakt dem Inhalt eines alten Stands."""
        if await self.git("rev-parse", f"{basis}^{{tree}}") == await self.git("rev-parse", f"{alt}^{{tree}}"):
            return None
        return await self.git("commit-tree", f"{alt}^{{tree}}", "-p", basis, "-m", nachricht)

    async def auspacken(self, sha, ziel):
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

    async def verlauf(self, sha, anzahl=30, ab=0):
        text = await self.git("log", f"--skip={ab}", f"-{anzahl}", "--format=%H%x1f%an%x1f%aI%x1f%s%x1f%P%x1e", sha)
        liste = []
        for eintrag in filter(None, (e.strip("\n") for e in text.split("\x1e"))):
            kennung, autor, zeit, betreff, eltern = eintrag.split("\x1f")
            liste.append({"sha": kennung, "autor": autor, "zeit": zeit, "betreff": betreff,
                          "zusammengefuehrt": " " in eltern})
        for e in liste:
            e["nummer"] = await self.nummer(e["sha"])
        return liste

    async def unterschied(self, sha):
        eltern = (await self.git("rev-list", "--parents", "-1", sha)).split()[1:]
        basis = eltern[0] if eltern else await self.git("hash-object", "-t", "tree", "/dev/null")
        return await self.git("diff", "--no-color", "--no-ext-diff", basis, sha)

    async def hole(self, name, url, token):
        """Holt main vom Server. None, wenn das Repository dort noch leer ist."""
        ref = f"refs/server/{name}"
        zeilen = (await self.git("ls-remote", "--heads", url, token=token, zeitlimit=30)).splitlines()
        if not zeilen:
            return None
        if not any(z.endswith("\trefs/heads/main") for z in zeilen):
            raise GitFehler("Das Repository hat keinen Zweig 'main'")
        await self.git("fetch", "-q", "--no-tags", url, f"+refs/heads/main:{ref}", token=token)
        return await self.kopf(ref)

    async def schiebe(self, name, url, token, sha):
        await self.git("push", "-q", url, f"{sha}:refs/heads/main", token=token)
        await self.git("update-ref", f"refs/server/{name}", sha)


def kopiere(quelle, ziel, ohne=()):
    """Kopiert den Quellstand ohne Laufzeitdaten."""
    weg = {".git", "data", "__pycache__", ".pytest_cache", ".venv", ".env", *ohne}

    def ignoriere(ordner, namen):
        oben = Path(ordner) == Path(quelle)
        return {n for n in namen if n in ("__pycache__", ".pytest_cache") or (oben and n in weg)}
    shutil.copytree(quelle, ziel, ignore=ignoriere, dirs_exist_ok=True)
    (Path(ziel) / "data").mkdir(exist_ok=True)
    (Path(ziel) / "data/.gitkeep").touch()
