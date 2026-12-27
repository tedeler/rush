"""Ersetzt alles Private in einem Skript durch Platzhalter und setzt es in der Antwort wieder ein.

Die Zuordnung bleibt auf dem Server. Im Zweifel wird ersetzt: Bekannt bleiben nur Python, die Befehle von RUSH und wenige
allgemeine Wörter. Aus haus/bad/licht/set wird haus/teil1/teil2/set, der Aufbau bleibt also erkennbar.
"""
import ast
import builtins
import io
import re
import tokenize
from token import tok_name

from haus.kalender import TAGE
from zentrale.codeanalyse import befehle

ALLGEMEIN = {"ON", "OFF", "on", "off", "true", "false", "set", "get", "state", "haus", "tele", "stat", "cmnd", "+", "#", "",
             "utf-8", "sonnenaufgang", "sonnenuntergang", "__main__", *TAGE}
FEST = {"self", "wert", "topic", "start", "broker", "skript", "influx", "ohne", "caplog", "log", "run", "Regel", "Wert"}
TEXT = re.compile(r"([a-zA-Z]*)(\"\"\"|'''|\"|')(.*)\2", re.S)
PLATZHALTER = re.compile(r"(?<![^\W_])(?:(?:teil|text|name|funktion|test_funktion|Klasse|Kommentar)\d+|900\d{4})(?!\w)")


# Übliche Teile von Topics und Nachrichten, die nichts über einen Haushalt verraten
AUFBAU = ALLGEMEIN | {"setLevel", "level", "LEVEL", "STATE", "POWER", "RESULT", "SENSOR", "Dimmer", "Position", "status", "command", "pos",
                      "position", "current", "brightness", "temperature", "output", "light", "cover", "switch", "roller", "relay",
                      "open", "closed", "value", "wert", "ja", "nein", "an", "aus", "auf", "zu", "C"}
# Ein regulärer Ausdruck oder ein Topic: erst, was zur Schreibweise gehört, dann Wörter
BAUSTEIN = re.compile(r"(\(\?P[<=]|\\g<|\(\?<(?![=!]))(\w+)|\(\?(?:[:=!]|<[=!]|[aiLmsux]+[:)])|\\.|\{\d+(?:,\d*)?\}"
                      r"|\[\^?[^\w\s]*(?:\w-\w[^\w\s]*)*\]|([^\W_]+)|.", re.S)
TEIL = re.compile(r"(?:(?<![^\W_])|(?<=\\\w))(?:teil|name)\d+(?![^\W_])")


class NichtLesbar(ValueError):
    """Der Quelltext lässt sich nicht zerlegen, also auch nicht sicher bereinigen"""


class Platzhalter:
    def __init__(self) -> None:
        self.fuer: dict[tuple[str, str], str] = {}         # {(Art, Original): Platzhalter}
        self.original: dict[str, str] = {}     # {Platzhalter: Original}
        self._anzahl: dict[str, int] = {}

    def _ersatz(self, art: str, original: str) -> str:
        if (art, original) not in self.fuer:
            nr = self._anzahl[art] = self._anzahl.get(art, 0) + 1
            neu = str(9000000 + nr) if art == "zahl" else f"{art}{nr}"
            self.fuer[art, original], self.original[neu] = neu, original
        return self.fuer[art, original]

    def text(self, inhalt: str) -> str:
        """Der Inhalt eines Textes. Topics behalten ihre Ebenen, alles andere wird ganz ersetzt."""
        if inhalt in ALLGEMEIN:
            return inhalt
        if "/" in inhalt and not re.search(r"[\s\\]", inhalt):
            return "/".join(t if t in ALLGEMEIN else self._ersatz("teil", t) for t in inhalt.split("/"))
        return self._ersatz("text", inhalt)

    def code(self, quelle: str) -> str:
        """Quelltext ohne Private Texte, Kommentare und Namen"""
        if not quelle.strip():
            return ""
        try:
            namen = _eigene_namen(ast.parse(quelle))
            marken = list(tokenize.generate_tokens(io.StringIO(quelle).readline))
        except (SyntaxError, ValueError, tokenize.TokenError):
            raise NichtLesbar("Der Quelltext hat noch einen Fehler, den der Editor rot anzeigt. Erst danach lässt sich sicher "
                              "erkennen, was privat ist. Bis dahin geht nichts hinaus.") from None
        zeilen, anfang = quelle.splitlines(keepends=True), [0]
        for z in zeilen:
            anfang.append(anfang[-1] + len(z))
        aus, ende = [], 0
        for m in marken:
            art, neu = tok_name[m.type], None
            if art == "COMMENT":
                neu = "# " + self._ersatz("Kommentar", m.string.removeprefix("#").strip()) if m.string.strip("# ") else None
            elif art == "STRING":
                if not (ganz := TEXT.fullmatch(m.string)):       # lieber gar nichts verschicken als einen Text im Klartext
                    raise NichtLesbar("Einen Text im Quelltext kann RUSH nicht sicher ersetzen. Deshalb geht nichts hinaus.")
                vorne, zeichen, inhalt = ganz.groups()
                neu = f"{vorne}{zeichen}{self.text(inhalt)}{zeichen}"
            elif art in ("FSTRING_MIDDLE", "TSTRING_MIDDLE"):
                neu = self.text(quelle[anfang[m.start[0] - 1] + m.start[1]:anfang[m.end[0] - 1] + m.end[1]])
            elif art == "NAME" and m.string in namen:
                neu = self._ersatz(namen[m.string], m.string)
            elif art == "NUMBER" and len(re.sub(r"\D", "", m.string)) > 4:       # Standort, Rufnummer, Kennung
                neu = self._ersatz("zahl", m.string)
            if neu is not None:
                von, bis = (anfang[z - 1] + s for z, s in (m.start, m.end))
                aus += [quelle[ende:von], neu]
                ende = bis
        return "".join(aus) + quelle[ende:]

    def frage(self, text: str) -> str:
        """Was in der Frage steht, hat der Mensch selbst geschrieben. Bekannte Topics und Namen werden trotzdem ersetzt."""
        text = re.sub(r"[^\s\"'„“‚‘,;()]*/[^\s\"'„“‚‘,;()]*", lambda f: self.text(f[0].rstrip(".?!:")) +
                      f[0][len(f[0].rstrip(".?!:")):], text)
        bekannt = {o.casefold(): n for (art, o), n in self.fuer.items() if len(o) > 2 and art not in ("Kommentar", "zahl")}
        return re.sub(r"\w+", lambda f: f[0] if PLATZHALTER.fullmatch(f[0]) else bekannt.get(f[0].casefold(), f[0]), text)

    def muster(self, text: str) -> str:
        """Ein Topic oder ein regulärer Ausdruck dafür. Gleiche Wörter werden gleich ersetzt: aus LMP_Bad wird teil1_teil2."""
        def ersetze(f: re.Match[str]) -> str:
            if f[2]:
                return f[1] + self._ersatz("name", f[2])
            return f[0] if not f[3] or f[3] in AUFBAU else self._ersatz("teil", f[3])
        return BAUSTEIN.sub(ersetze, text)

    def frage_zum_muster(self, text: str) -> str:
        text = re.sub(r"[^\s\"'„“‚‘,;]*/[^\s\"'„“‚‘,;]*", lambda f: self.muster(f[0]), text)
        bekannt = {o.casefold(): n for (_, o), n in self.fuer.items() if len(o) > 1}
        return re.sub(r"[^\W_]+", lambda f: f[0] if TEIL.fullmatch(f[0]) else bekannt.get(f[0].casefold(), f[0]), text)

    def muster_zurueck(self, text: str) -> str:
        return TEIL.sub(lambda f: self.original.get(f[0], f[0]), text)

    def zurueck(self, text: str) -> str:
        return PLATZHALTER.sub(lambda f: self.original.get(f[0], f[0]), text)


def _eigene_namen(baum: ast.AST) -> dict[str, str]:
    """{Name: Art} für alles, was das Skript selbst benennt"""
    b = befehle()
    bekannt = FEST | set(dir(builtins)) | set(b) | {n for x in b.values() for n in x.namen + x.stellen}
    namen = {}
    for k in ast.walk(baum):
        if isinstance(k, ast.ClassDef):
            namen[k.name] = "Klasse"
        elif isinstance(k, ast.FunctionDef | ast.AsyncFunctionDef):
            namen[k.name] = "test_funktion" if k.name.startswith("test_") else "funktion"
        elif isinstance(k, ast.arg):
            namen.setdefault(k.arg, "name")
        elif isinstance(k, ast.Name | ast.Attribute) and not isinstance(k.ctx, ast.Load):
            namen.setdefault(k.id if isinstance(k, ast.Name) else k.attr, "name")
        elif isinstance(k, ast.alias) and k.asname:
            namen.setdefault(k.asname, "name")
        elif isinstance(k, ast.keyword) and k.arg:
            namen.setdefault(k.arg, "name")
        elif isinstance(k, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and k.name:
            namen.setdefault(k.name, "name")
        elif isinstance(k, ast.Global | ast.Nonlocal):
            namen.update({n: "name" for n in k.names})
    return {n: a for n, a in namen.items() if n not in bekannt and not re.fullmatch(r"__\w+__", n)}
