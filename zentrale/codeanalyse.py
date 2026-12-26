"""Versteht den Quelltext eines Skripts: Vervollständigung, Parameter, Beschreibungen und Fehler.

Läuft als eigener Prozess ohne Zugangsdaten, gestartet von codehilfe.py. Je Zeile eine Anfrage und eine Antwort als JSON.
Der Quelltext wird nur gelesen, nie ausgeführt. Stellen zählen wie im Browser in UTF-16-Einheiten ab dem Anfang des Textes.
"""
import ast
import difflib
import json
import os
import re
import sys
from functools import cache
from pathlib import Path

import jedi
from pyflakes import checker

WURZEL = Path(__file__).resolve().parents[1]
REGEL = WURZEL / "habapp/lib/haus/regel.py"
# Von HABApp geerbt, aber in Skripten ohne Nutzen oder am Ablaufprotokoll vorbei
VERSTECKT = {"oh", "openhab", "async_oh", "async_openhab", "async_mqtt", "mqtt", "listen_event", "post_event", "get_rule",
             "on_rule_loaded", "on_rule_removed", "rule_name", "datei"}
FUNKTIONEN = {"funktion", "bei_erfolg", "bei_fehler"}       # Parameter, die eine Funktion erwarten
WERTE = {"bei": 1, "bei_aenderung": 1, "wenn": 1, "bei_allen": 2, "nacheinander": 0, "timer": 0, "alle": 0, "taeglich": 0,
         "erkenne": 2, "bei_sonnenaufgang": 0, "bei_sonnenuntergang": 0, "befehl": 0}       # so viele Werte bekommt die Funktion
LESEND = {"bei", "bei_aenderung", "wenn", "gilt", "merke", "seit"}


class Text:
    """Rechnet zwischen Stellen im Browser (UTF-16), Zeile und Spalte (Zeichen) und den Spalten von ast (UTF-8) um."""

    def __init__(self, text):
        self.text, self.zeilen = text, text.split("\n")
        self.anfang = [0]
        for z in self.zeilen:
            self.anfang.append(self.anfang[-1] + _utf16(z) + 1)

    def ort(self, stelle):
        """(Zeile ab 1, Spalte in Zeichen)"""
        nr = next((i for i in range(len(self.zeilen)) if stelle < self.anfang[i + 1]), len(self.zeilen) - 1)
        rest = self.zeilen[nr].encode("utf-16-le")[:max(0, stelle - self.anfang[nr]) * 2]
        return nr + 1, len(rest.decode("utf-16-le", "ignore"))

    def stelle(self, zeile, spalte):
        nr = min(max(zeile, 1), len(self.zeilen)) - 1
        return self.anfang[nr] + _utf16(self.zeilen[nr][:max(0, spalte)])

    def aus_bytes(self, zeile, spalte):
        nr = min(max(zeile, 1), len(self.zeilen)) - 1
        return self.anfang[nr] + _utf16(self.zeilen[nr].encode()[:spalte].decode("utf-8", "ignore"))

    def bereich(self, knoten):
        return {"von": self.aus_bytes(knoten.lineno, knoten.col_offset),
                "bis": self.aus_bytes(knoten.end_lineno, knoten.end_col_offset)}

    def wort(self, zeile, spalte):
        """Das Wort ab dieser Stelle, sonst der Rest der Zeile"""
        inhalt = self.zeilen[min(max(zeile, 1), len(self.zeilen)) - 1]
        fund = re.compile(r"\w+|\S.*").search(inhalt, max(0, spalte))
        von, bis = fund.span() if fund else (0, len(inhalt))
        return {"von": self.stelle(zeile, von), "bis": self.stelle(zeile, bis)}


def _utf16(text):
    return len(text.encode("utf-16-le")) // 2


# ---- Die Befehle von Regel ----

class Befehl:
    def __init__(self, knoten, vergleiche):
        a = knoten.args
        self.name, self.doku = knoten.name, ast.get_docstring(knoten) or ""
        self.stellen = [p.arg for p in a.posonlyargs + a.args][1:]          # ohne self
        ohne_vorgabe = len(self.stellen) - len(a.defaults)
        self.pflicht = self.stellen[:ohne_vorgabe]
        self.beliebig = bool(a.vararg)
        self.namen = [*self.stellen, *[p.arg for p in a.kwonlyargs], *(vergleiche if a.kwarg else [])]
        self.parameter = [*self.pflicht, *[f"{n}={ast.unparse(v)}" for n, v in
                                           zip(self.stellen[ohne_vorgabe:], a.defaults, strict=True)],
                          *([f"*{a.vararg.arg}"] if a.vararg else []), *([f"{v}=…" for v in vergleiche] if a.kwarg else [])]


@cache
def befehle():
    baum = ast.parse(REGEL.read_text("utf-8"))
    vergleiche = next(ast.literal_eval(k.value) for k in baum.body
                      if isinstance(k, ast.Assign) and getattr(k.targets[0], "id", "") == "VERGLEICHE")
    klasse = next(k for k in baum.body if isinstance(k, ast.ClassDef) and k.name == "Regel")
    return {k.name: Befehl(k, list(vergleiche)) for k in klasse.body
            if isinstance(k, ast.FunctionDef) and not k.name.startswith("_")}


# ---- Jedi ----

@cache
def _projekt():
    return jedi.Project(WURZEL, sys_path=[p for p in sys.path if p], smart_sys_path=False)


def _lies(text, pfad):
    return jedi.Script(text, path=WURZEL / pfad, project=_projekt(), environment=jedi.InterpreterEnvironment())


@cache
def _von_regel():
    """Alles, was ein Skript mit self. erreicht, auch das von HABApp Geerbte"""
    text = "from haus.regel import Regel\nRegel()."
    return {n.name for n in _lies(text, "skripte/regeln/leer.py").complete(2, 8)}


def _ist_befehl(n):
    return n.module_name == "haus.regel" and n.name in befehle()


def vervollstaendige(text, pfad, stelle):
    """Alle Namen, die ab stelle möglich sind. Ein dort begonnenes Wort zählt nicht mit, der Browser filtert selbst."""
    zeile, spalte = Text(text).ort(stelle)
    zeilen = text.split("\n")
    rest = zeilen[zeile - 1][spalte:]
    zeilen[zeile - 1] = zeilen[zeile - 1][:spalte] + re.sub(r"^\w+", "", rest)
    eigenes, liste = Path(pfad).stem, []
    for n in _lies("\n".join(zeilen), pfad).complete(zeile, spalte):
        if n.name.startswith("_") and not rest.startswith("_"):
            continue
        modul = n.module_name or ""
        geerbt = modul.startswith(("HABApp.rule.rule", "haus.regel"))
        if geerbt and n.name in VERSTECKT:
            continue
        eintrag = {"name": n.name, "art": n.type}
        if _ist_befehl(n):
            b = befehle()[n.name]
            eintrag.update(rang=3, parameter=b.parameter, doku=b.doku, befehl=True)
        elif n.type == "param" and n.name.endswith("="):
            eintrag["rang"] = 4
        else:
            eintrag["rang"] = 2 if modul.split(".")[-1] == eigenes else -1 if modul == "builtins" and n.type == "class" else \
                -1 if geerbt else 0
        liste.append(eintrag)
    return {"namen": liste}


def beschreibe(text, pfad, stelle, name):
    """Beschreibung zu einem Vorschlag, erst wenn er ausgewählt ist: Alle auf einmal wären zu langsam."""
    zeile, spalte = Text(text).ort(stelle)
    for n in _lies(text, pfad).complete(zeile, spalte):
        if n.name == name:
            return {"doku": n.docstring()[:3000]}
    return {"doku": ""}


def signatur(text, pfad, stelle):
    for s in _lies(text, pfad).get_signatures(*Text(text).ort(stelle)):
        if _ist_befehl(s):
            b = befehle()[s.name]
            parameter, doku = b.parameter, b.doku
            jetzt = s.params[s.index].name if s.index is not None and s.index < len(s.params) else None
            nr = next((i for i, p in enumerate(parameter) if p.lstrip("*").split("=")[0] == jetzt), None)
        else:
            parameter, doku, nr = [p.to_string() for p in s.params], s.docstring(raw=True), s.index
        absatz = doku.strip().split("\n\n")[0]
        return {"name": s.name, "parameter": parameter, "nr": nr, "doku": absatz[:400]}
    return {}


def doku(text, pfad, stelle):
    s, ort = _lies(text, pfad), Text(text).ort(stelle)
    for n in s.help(*ort) or s.infer(*ort):
        if n.type == "keyword":
            return {}
        if _ist_befehl(n):
            b = befehle()[n.name]
            return {"titel": f"{n.name}({', '.join(b.parameter)})", "doku": b.doku, "befehl": n.name}
        titel = next((x.to_string() for x in n.get_signatures()), n.description) if n.type in ("function", "class") else n.description
        return {"titel": titel[:400], "doku": n.docstring(raw=True)[:3000]}
    return {}


# ---- Fehler ----

SYNTAX = [
    (r"expected ':'", "Hier fehlt ein Doppelpunkt"),
    (r"'(.)' was never closed", r"Die Klammer \1 wird nicht geschlossen"),
    (r"unmatched '(.)'", r"Zu \1 fehlt die öffnende Klammer"),
    (r"closing parenthesis '(.)' does not match opening parenthesis '(.)'.*", r"\1 passt nicht zur öffnenden Klammer \2"),
    (r"unterminated (?:f-)?string literal.*", "Der Text hat kein schließendes Anführungszeichen"),
    (r"unterminated triple-quoted (?:f-)?string literal.*", 'Der Text hat kein schließendes """'),
    (r"unexpected indent", "Diese Zeile ist zu weit eingerückt"),
    (r"expected an indented block after .* on line (\d+)", r"Nach Zeile \1 muss eingerückter Code folgen"),
    (r"unindent does not match any outer indentation level", "Die Einrückung passt zu keiner Zeile darüber"),
    (r"inconsistent use of tabs and spaces in indentation", "Tabulatoren und Leerzeichen sind gemischt"),
    (r"invalid syntax\. Perhaps you forgot a comma\?", "Das versteht Python nicht. Fehlt ein Komma?"),
    (r"invalid syntax\. Maybe you meant '==' .*", "Zum Vergleichen braucht es zwei Gleichheitszeichen: =="),
    (r"positional argument follows keyword argument.*", "Werte ohne Namen müssen vor denen mit Namen stehen"),
    (r"'(return|await|yield)' outside (?:async )?function", r"\1 geht nur in einer passenden Funktion"),
    (r"invalid syntax", "Das versteht Python nicht"),
]
HINWEISE = {      # Meldungen von Pyflakes: (Stufe, Text)
    "UndefinedName": ("error", "{0} gibt es hier nicht"),
    "UndefinedLocal": ("error", "{0} wird benutzt, bevor es einen Wert hat"),
    "UnusedImport": ("info", "{0} wird importiert, aber nicht benutzt"),
    "UnusedVariable": ("info", "{0} wird nie benutzt"),
    "RedefinedWhileUnused": ("warning", "{0} gibt es weiter oben schon, das gilt dann nicht mehr"),
    "ImportStarUsed": ("info", "Besser die Namen einzeln importieren"),
    "DuplicateArgument": ("error", "Den Parameter {0} gibt es doppelt"),
    "MultiValueRepeatedKeyLiteral": ("warning", "Der Schlüssel {0} kommt mehrmals vor"),
    "FStringMissingPlaceholders": ("info", "In diesem f-Text steht nichts in geschweiften Klammern"),
    "IsLiteral": ("warning", "Zum Vergleichen == statt is benutzen"),
    "IfTuple": ("warning", "Diese Bedingung ist immer erfüllt"),
    "AssertTuple": ("warning", "Diese Prüfung ist immer erfüllt"),
}


def _syntaxfehler(f, t):
    text = f"Python meldet: {f.msg}"
    for muster, deutsch in SYNTAX:
        if fund := re.fullmatch(muster, f.msg):
            text = fund.expand(deutsch)
            break
    return {**t.wort(f.lineno or 1, (f.offset or 1) - 1), "stufe": "error", "text": text}


def _aehnlich(name, moegliche):
    fund = difflib.get_close_matches(name, [m for m in moegliche if not m.startswith("_")], 1, 0.7)
    return f". Meinst du {fund[0]}?" if fund else ""


def _selbst(knoten):
    """Name hinter self., sonst None"""
    if isinstance(knoten, ast.Attribute) and isinstance(knoten.value, ast.Name) and knoten.value.id == "self":
        return knoten.attr


class Pruefer:
    """Fehler, die nur in RUSH welche sind"""

    def __init__(self, baum, t):
        self.baum, self.t, self.funde, self.topics = baum, t, [], []
        self.texte = {}      # {NAME: Knoten mit dem Text}, nur wenn der Name genau einmal gesetzt wird
        doppelt = set()
        for k in baum.body:
            if isinstance(k, ast.Assign) and isinstance(k.targets[0], ast.Name):
                name = k.targets[0].id
                if name in self.texte:
                    doppelt.add(name)
                if isinstance(k.value, ast.Constant) and isinstance(k.value.value, str):
                    self.texte[name] = k.value
        for name in doppelt:
            del self.texte[name]

    def melde(self, knoten, stufe, text):
        self.funde.append({**self.t.bereich(knoten), "stufe": stufe, "text": text})

    def pruefe(self):
        klassen = {k.name: k for k in self.baum.body if isinstance(k, ast.ClassDef)}
        regeln = [k for k in klassen.values() if any(getattr(b, "id", getattr(b, "attr", "")) == "Regel" for b in k.bases)]
        gerufen = {getattr(k.func, "id", "") for k in ast.walk(self.baum) if isinstance(k, ast.Call)}
        geerbt = {getattr(b, "id", "") for k in klassen.values() for b in k.bases}
        for k in regeln:
            if k.name not in gerufen | geerbt:
                zeile = self.t.zeilen[k.lineno - 1].encode()[k.col_offset:].decode()
                von = self.t.aus_bytes(k.lineno, k.col_offset) + zeile.index(k.name)
                self.funde.append({"von": von, "bis": von + _utf16(k.name), "stufe": "warning",
                                   "text": f"Das Skript läuft so nicht. Am Ende der Datei fehlt die Zeile {k.name}()"})
            if len(k.bases) == 1:
                self._klasse(k)
        for k in ast.walk(self.baum):
            if isinstance(k, ast.Call) and ast.unparse(k.func) == "time.sleep":
                self.melde(k, "warning", "sleep hält alle Skripte an. Für Pausen gibt es self.nacheinander und self.timer")
        gesendet = {x["topic"] for x in self.topics if x["art"] == "sendet"}
        return self.funde, [x for x in self.topics if x["art"] == "liest" and x["topic"] not in gesendet or
                            x["art"] == "sendet" and re.fullmatch(r"haus/.+/set", x["topic"])]

    def _klasse(self, klasse):
        eigene = {k.name: k for k in klasse.body if isinstance(k, ast.FunctionDef | ast.AsyncFunctionDef)}
        bekannt = _von_regel() | set(eigene) | {k.name for k in klasse.body if isinstance(k, ast.ClassDef)}
        for k in ast.walk(klasse):
            if (name := _selbst(k)) and not isinstance(k.ctx, ast.Load):
                bekannt.add(name)
            elif isinstance(k, ast.Name) and isinstance(k.ctx, ast.Store):
                bekannt.add(k.id)
        dynamisch = any(isinstance(k, ast.Name) and k.id == "setattr" for k in ast.walk(klasse)) or "__getattr__" in eigene
        for k in ast.walk(klasse):
            if (name := _selbst(k)) and name not in bekannt and not dynamisch:
                ende = self.t.bereich(k)["bis"]
                self.funde.append({"von": ende - _utf16(name), "bis": ende, "stufe": "error",
                                   "text": f"self.{name} gibt es nicht{_aehnlich(name, bekannt - VERSTECKT)}"})
            if isinstance(k, ast.Call):
                self._aufruf(k, eigene)

    def _aufruf(self, k, eigene):
        if ast.unparse(k.func) == "self.mqtt.publish":
            return self.melde(k.func, "warning", "Bitte self.sende benutzen, sonst fehlt die Nachricht im Ablauf")
        name = _selbst(k.func)
        if name == "listen_event":
            return self.melde(k.func, "warning", "Bitte self.bei oder self.wenn benutzen, sonst fehlt der Aufruf im Ablauf")
        if name not in befehle() or name in eigene:
            return None
        b = befehle()[name]
        if any(isinstance(a, ast.Starred) for a in k.args) or any(a.arg is None for a in k.keywords):
            return None
        werte = dict(zip(b.stellen, k.args, strict=False))
        if len(k.args) > len(b.stellen) and not b.beliebig:
            self.melde(k.args[len(b.stellen)], "error", f"{name} nimmt höchstens {len(b.stellen)} Werte ohne Namen")
        for a in k.keywords:
            if a.arg not in b.namen:
                self.melde(a, "error", f"{name} kennt {a.arg} nicht{_aehnlich(a.arg, b.namen)}")
            elif a.arg in werte:
                self.melde(a, "error", f"{a.arg} ist schon angegeben")
            werte[a.arg] = a.value
        if fehlt := [p for p in b.pflicht if p not in werte]:
            self.melde(k.func, "error", f"Bei {name} fehlt {' und '.join(fehlt)}")
        uebergeben = k.args if name == "nacheinander" else [w for p, w in werte.items() if p in FUNKTIONEN]
        for f in uebergeben:
            self._funktion(name, f, eigene)
        self._topics(name, werte)

    def _funktion(self, name, f, eigene):
        if isinstance(f, ast.Call) and (gerufen := _selbst(f.func)) in eigene and not any(
                isinstance(r, ast.Return) and r.value for r in ast.walk(eigene[gerufen])):
            return self.melde(f, "error", f"self.{gerufen} ohne Klammern angeben, sonst läuft es sofort")
        ziel = f if isinstance(f, ast.Lambda) else eigene.get(_selbst(f))
        if ziel is None or name not in WERTE or getattr(ziel, "decorator_list", None):
            return None
        a, soll = ziel.args, WERTE[name]
        anzahl = len(a.posonlyargs + a.args) - (0 if isinstance(f, ast.Lambda) else 1)
        if anzahl - len(a.defaults) <= soll and (anzahl >= soll or a.vararg):
            return None
        bekommt = ["keinen Wert", "genau einen Wert", "zwei Werte: topic und wert"][soll]
        return self.melde(f, "error", f"Diese Funktion bekommt von {name} {bekommt}, nimmt aber {anzahl or 'keinen'}")

    def _topics(self, name, werte):
        for p in ("topic", "bestaetigung"):
            w = werte.get(p)
            quelle = self.texte.get(w.id) if isinstance(w, ast.Name) else w
            if not isinstance(quelle, ast.Constant) or not isinstance(quelle.value, str):
                continue
            topic, liest = quelle.value, name in LESEND or p == "bestaetigung"
            if {"+", "#"} & set(topic.split("/")):
                self.melde(quelle, "error", "Platzhalter gehen nur mit self.bei_allen" if liest else
                           "Senden geht nur an genau ein Topic, ohne + und #")
            elif liest or name in ("sende", "befehl"):
                self.topics.append({**self.t.bereich(quelle), "topic": topic, "art": "liest" if liest else "sendet"})
            behalten = werte.get("behalten")
            if p == "topic" and topic.endswith("/set") and isinstance(behalten, ast.Constant) and behalten.value:
                self.melde(behalten, "warning", "Befehle nicht behalten, sonst wiederholt sie der Broker nach jedem Neustart")


def pruefe(text, pfad):
    """funde: [{von, bis, stufe, text}], topics: [{von, bis, topic, art}], ob es sie gibt, weiß nur der Beobachter"""
    t = Text(text)
    try:
        baum = ast.parse(text)
    except SyntaxError as fehler:
        return {"funde": [_syntaxfehler(fehler, t)], "topics": []}
    funde, topics = Pruefer(baum, t).pruefe() if "/regeln/" in pfad else ([], [])
    for m in checker.Checker(baum, pfad).messages:
        stufe, vorlage = HINWEISE.get(type(m).__name__, ("warning", ""))
        werte = [str(a).strip("'") for a in m.message_args]
        wo = t.wort(m.lineno, t.ort(t.aus_bytes(m.lineno, m.col))[1])
        funde.append({**wo, "stufe": stufe, "text": vorlage.format(*werte) if vorlage else m.message % m.message_args})
    return {"funde": sorted(funde, key=lambda f: f["von"]), "topics": topics}


ARTEN = {f.__name__: f for f in (vervollstaendige, beschreibe, signatur, doku, pruefe)}


def main():
    jedi.settings.cache_directory = os.environ["CODEHILFE_CACHE"]
    antworten, sys.stdout = sys.stdout, sys.stderr       # nichts darf zwischen die Antworten geraten
    for zeile in sys.stdin:
        anfrage = json.loads(zeile)
        try:
            antwort = ARTEN[anfrage.pop("art")](**anfrage)
        except Exception as fehler:      # Jedi scheitert an manchem halbfertigen Quelltext
            antwort = {"fehler": f"{type(fehler).__name__}: {fehler}"}
        print(json.dumps(antwort), file=antworten, flush=True)


if __name__ == "__main__":
    main()
