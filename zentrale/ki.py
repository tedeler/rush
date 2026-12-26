"""KI-Hilfe für Skripte über die API von Anthropic, mit dem eigenen Schlüssel des Nutzers.

Hinaus geht nur, was vorschau() gezeigt hat, Zeichen für Zeichen. Skript und Test gehen mit Platzhaltern statt eigener
Texte, Topics, Namen und Kommentare (platzhalter.py), Messwerte und Einstellungen gar nicht.
"""
import json
import os
import re
import secrets
import time
from collections.abc import Callable
from typing import Any

import anthropic

from haus.wandeln import AN, AUS, zahl
from zentrale.ablage import Einstellungen
from zentrale.codeanalyse import WURZEL, befehle
from zentrale.platzhalter import Platzhalter

ADRESSE = os.environ.get("RUSH_KI_URL", "https://api.anthropic.com")
MODELLE = {"claude-opus-5-6": "Claude Opus 5.6", "claude-sonnet-5-6": "Claude Sonnet 5.6"}
FRIST = 1800            # so lange lässt sich eine Vorschau noch abschicken
ANTWORT = {"type": "object", "additionalProperties": False, "required": ["erklaerung", "skript", "test"], "properties": {
    "erklaerung": {"type": "string", "description": "Antwort auf Deutsch, kurz und ohne Markdown"},
    "skript": {"anyOf": [{"type": "string"}, {"type": "null"}], "description": "Das ganze neue Skript, null ohne Änderung"},
    "test": {"anyOf": [{"type": "string"}, {"type": "null"}], "description": "Der ganze neue Test, null ohne Änderung"}}}


TEXTFELDER = ("name", "lesen", "setzen", "titel", "feld", "vorlage", "einheit", "an", "aus", "meldet_an", "meldet_aus")
ZAHLFELDER = ("min", "max", "toleranz", "faktor", "versatz")
ANTWORT_REGEL = {"type": "object", "additionalProperties": False, "required": ["erklaerung", "regel"], "properties": {
    "erklaerung": {"type": "string", "description": "Was nicht passte und was sich ändert, deutsch, höchstens drei Sätze ohne Markdown"},
    "regel": {"anyOf": [{"type": "null"}, {
        "type": "object", "additionalProperties": False, "required": ["name", "lesen", "setzen", "typ", "geraeteart", "angaben"],
        "properties": {
            **{k: {"type": "string"} for k in ("name", "lesen", "setzen")},
            "typ": {"type": "string", "enum": ["schalter", "zahl", "text"]},
            "geraeteart": {"type": "string", "enum": ["rollladen", "licht", "andere"]},
            "angaben": {"type": "array", "description": "Weitere Felder, nur soweit nötig", "items": {
                "type": "object", "additionalProperties": False, "required": ["feld", "wert"], "properties": {
                    "feld": {"type": "string", "enum": [*TEXTFELDER[3:], *ZAHLFELDER]},
                    "wert": {"type": "string"}}}}}}],
        "description": "Die ganze Regel, null ohne Änderung"}}}
ANLEITUNG_REGEL = """Du hilfst in RUSH, einer Hausautomation über MQTT, beim Ausfüllen einer Regel, die gleichartige Geräte an ihren
Topics erkennt.

lesen: regulärer Ausdruck in der Schreibweise von Python. Er muss auf das ganze Topic passen, auf dem das Gerät seinen Zustand meldet,
und fängt mit der ersten Klammer den Namen des Geräts, meistens mit ([^/]+).
setzen: Topic für Befehle, \\1 steht für die erste Klammer. Leer, wenn sich das Gerät nur lesen lässt.
typ: schalter, zahl oder text. geraeteart: rollladen, licht oder andere.
name: kurz, nur Kleinbuchstaben, Ziffern und _.
Weitere Angaben, nur wenn sie nötig sind: titel (Name der Geräte, sonst die erste Klammer), feld (bei JSON, Punkt trennt Ebenen), vorlage
(Nachricht beim Setzen, {wert} steht für den Wert), an und aus (was ein Schalter bekommt, sonst ON und OFF, viele Geräte achten auf
Groß- und Kleinschreibung), meldet_an und meldet_aus (nur wenn das Gerät etwas anderes meldet als on, true, 1 und off, false, 0), min, max,
toleranz, einheit, faktor, versatz (für Zahlen, gelesener Wert mal faktor plus versatz).
Bei state und set nimmt set oft nur Befehle wie up und stop an, die Höhe eines Rollladens gehört dann nach setLevel. Meldet ein Gerät
set_on, ist der Befehl nur unterwegs, das behandelt RUSH selbst.

Namen in Topics sind zum Schutz der Privatsphäre durch teil1, teil2 und so weiter ersetzt, name1 steht für den Namen einer Gruppe. Gleiche
Wörter haben dieselbe Nummer. Übernimm sie unverändert, sie werden danach zurückgetauscht. Statt Messwerten steht nur ihre Art da.
Du siehst nur einen Teil der Topics. Erfinde keine: Fehlt ein Topic zum Setzen, sag das und lass setzen leer.
Beantworte die Frage und gib die ganze Regel zurück. Ist nur eine Erklärung gefragt, bleibt regel null."""


class KiFehler(Exception):
    """Mit verständlichem Text für die Oberfläche"""


def anleitung() -> str:
    """Der feste Teil jeder Anfrage. Er stammt ganz aus dem öffentlichen Programm."""
    liste = "\n\n".join(f"self.{b.signatur}\n{b.doku}".strip() for b in befehle().values() if b.name != "start")
    vorlagen = WURZEL / "zentrale/vorlagen"
    return f"""Du hilfst beim Schreiben von Python-Skripten für RUSH, eine Hausautomation über MQTT auf Basis von HABApp.

Ein Skript ist eine Klasse von haus.regel.Regel mit start() und am Ende einer Instanz. Die erste Zeile des Docstrings ist der
Titel. Zu jedem Skript gehört ein Test mit den Fixtures broker und skript, die Zeit darin ist simuliert (await broker.warte).
Topics heißen haus/<raum>/<größe> für Werte und haus/<raum>/<gerät>/set für Befehle. Befehle nie mit behalten=True senden.
Jede Funktion nennt die Typen ihrer Parameter und ihres Ergebnisses. Wert (aus haus.regel) steht für alles, was in einer Nachricht
stehen kann, float oder str sind besser, wenn das Gerät immer eine Zahl oder einen Text schickt. Aktion ist eine Funktion ohne
Werte, Reaktion bekommt den Wert, TopicReaktion Topic und Wert. Leere Werte wie None oder [] in self brauchen auch einen Typ.
Nie self.mqtt.publish, self.listen_event oder time.sleep benutzen.

Eigene Texte, Topics, Namen und Kommentare sind zum Schutz der Privatsphäre durch Platzhalter wie teil1, text2, name3,
funktion4, Klasse5, Kommentar6 oder 9000001 ersetzt. Übernimm sie unverändert, sie werden danach zurückgetauscht. Frag nicht
nach ihrer Bedeutung. Brauchst du etwas Neues, gib ihm einen sprechenden deutschen Namen ohne Ziffer am Ende.

Ändere nur, was die Frage verlangt. Lass den Rest Zeichen für Zeichen stehen. Ändert sich das Verhalten, passe auch den Test an.
Ist nur eine Erklärung gefragt, bleiben skript und test null.

Die Befehle von Regel:

{liste}

Beispiel für ein Skript:

{(vorlagen / "grenzwert.py").read_text("utf-8")}
und der Test dazu:

{(vorlagen / "test_grenzwert.py").read_text("utf-8")}"""


def _geheimes(einstellungen: Einstellungen) -> list[str]:
    """Alle Texte aus den Einstellungen, die nirgends hinausgehen dürfen: Adressen, Benutzer, Passwörter, Schlüssel"""
    offen: list[Any] = [einstellungen.daten]
    funde: set[str] = set()
    while offen:
        x = offen.pop()
        if isinstance(x, dict):
            offen += [v for k, v in x.items() if k not in ("sicherheit", "bericht_um", "praefix", "modell")]
        elif isinstance(x, list):
            offen += x
        elif isinstance(x, str) and len(x) > 3:
            funde |= {x, re.sub(r"^https?://", "", x)}
    return sorted(funde - {"mosquitto"}, key=len, reverse=True)


class Ki:
    def __init__(self, einstellungen: Einstellungen) -> None:
        self._einstellungen = einstellungen
        self._offen: dict[str, Any] = {}

    def vorschau(self, skript: str, test: str, frage: str) -> dict[str, Any]:
        """{'kennung', 'gesendet', 'anleitung'}: genau das, was sende(kennung) verschickt"""
        p = Platzhalter()
        teile = [f"<skript>\n{p.code(skript)}</skript>", f"<test>\n{p.code(test)}</test>"]
        return self._merke("\n\n".join([*teile, f"<frage>\n{p.frage(frage.strip())}\n</frage>"]), anleitung(), ANTWORT,
                           lambda d: {k: d[k] and p.zurueck(d[k]) for k in ("erklaerung", "skript", "test")})

    def vorschau_regel(self, regel: dict[str, Any], frage: str, topics: dict[str, str]) -> dict[str, Any]:
        """Wie vorschau(). topics: {Topic: letzte Nachricht}, davon geht nur der Aufbau hinaus und die Art des Werts"""
        p = Platzhalter()
        felder = {k: p.muster(w) if isinstance(w, str) and k not in ("typ", "geraeteart") else w for k, w in regel.items()
                  if k in (*TEXTFELDER, *ZAHLFELDER, "typ", "geraeteart")}
        zeilen = [f"{p.muster(t)}: {_art_des_werts(p, roh)}" for t, roh in topics.items()]
        text = "\n\n".join([f"<regel>\n{json.dumps(felder, ensure_ascii=False, indent=1)}\n</regel>",
                            "<topics>\n" + "\n".join(zeilen) + "\n</topics>", f"<frage>\n{p.frage_zum_muster(frage.strip())}\n</frage>"])

        def lies(d: dict[str, Any]) -> dict[str, Any]:
            r: dict[str, Any] | None = d["regel"]
            neu: dict[str, Any] | None = None
            if r:
                neu = {k: p.muster_zurueck(r[k]) for k in ("name", "lesen", "setzen")} | {k: r[k] for k in ("typ", "geraeteart")}
                for a in r["angaben"]:
                    if a["feld"] in ZAHLFELDER:
                        neu[a["feld"]] = zahl(a["wert"])
                    elif a["wert"]:
                        neu[a["feld"]] = p.muster_zurueck(a["wert"])
            return {"erklaerung": p.muster_zurueck(d["erklaerung"]), "regel": neu}
        return self._merke(text, ANLEITUNG_REGEL, ANTWORT_REGEL, lies)

    def _merke(self, text: str, fest: str, schema: dict[str, Any], lies: Callable[[dict[str, Any]], dict[str, Any]]) -> dict[str, Any]:
        for geheim in _geheimes(self._einstellungen):
            text = text.replace(geheim, "[entfernt]")
        jetzt = time.monotonic()
        self._offen = {k: v for k, v in self._offen.items() if jetzt - v[0] < FRIST}
        kennung = secrets.token_urlsafe(16)
        self._offen[kennung] = (jetzt, fest, text, schema, lies)
        return {"kennung": kennung, "gesendet": text, "anleitung": fest}

    async def sende(self, kennung: str) -> dict[str, Any]:
        """{'erklaerung', 'skript', 'test'} oder {'erklaerung', 'regel'} mit den echten Namen. Jede Vorschau gilt für ein Mal."""
        import anthropic
        token, modell = self._einstellungen["ki"]["token"], self._einstellungen["ki"]["modell"]
        if not token:
            raise KiFehler("Bitte zuerst in den Einstellungen den Schlüssel für die KI-Hilfe eintragen.")
        zeit, fest, text, schema, lies = self._offen.pop(kennung, (None,) * 5)
        if zeit is None or time.monotonic() - zeit > FRIST:
            raise KiFehler("Diese Vorschau ist abgelaufen. Bitte noch einmal ansehen und senden.")
        try:
            async with _client(token) as client, client.beta.messages.stream(
                    model=modell, max_tokens=64000, system=fest, messages=[{"role": "user", "content": text}],
                    output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default") as strom:
                antwort = await strom.get_final_message()
        except anthropic.AnthropicError as fehler:
            raise KiFehler(klartext(fehler)) from None
        if antwort.stop_reason != "end_turn":
            raise KiFehler({"refusal": "Die KI hat diese Anfrage abgelehnt.",
                            "max_tokens": "Die Antwort war zu lang. Bitte eine kleinere Änderung erfragen."}.get(
                                antwort.stop_reason or "", "Die Antwort war unbrauchbar. Bitte noch einmal versuchen."))
        try:
            ergebnis: dict[str, Any] = lies(json.loads("".join(b.text for b in antwort.content if b.type == "text")))
            return ergebnis
        except (ValueError, KeyError, TypeError, AttributeError):
            raise KiFehler("Die Antwort war unbrauchbar. Bitte noch einmal versuchen.") from None


def _art_des_werts(p: Platzhalter, roh: str) -> str:
    """on, off und Ähnliches bleiben stehen, von allem anderen nur, was es ist"""
    ohne = roh.removeprefix("set_")
    if ohne.strip().lower() in (AN | AUS) - {"0", "1"}:
        return roh.strip()
    try:
        daten = json.loads(roh)
    except (ValueError, RecursionError):
        daten = None
    if isinstance(daten, dict):
        return "JSON mit " + ", ".join(f"{p.muster(k)} ({'Objekt' if isinstance(w, dict | list) else _art_des_werts(p, _als_text(w))})"
                                       for k, w in list(daten.items())[:30])
    try:
        zahl(ohne)
        return "Zahl"
    except ValueError:
        return "Text" if roh else "leer"


def _als_text(wert: Any) -> str:
    return str(wert).lower() if isinstance(wert, bool) else "" if wert is None else str(wert)


def _client(token: str) -> anthropic.AsyncAnthropic:
    import anthropic
    return anthropic.AsyncAnthropic(api_key=token, base_url=ADRESSE, timeout=300, max_retries=1)


async def teste(token: str, modell: str) -> str | None:
    """None, wenn der Schlüssel gilt, sonst der Grund. Fragt nur nach dem Modell, das kostet nichts."""
    import anthropic
    try:
        async with _client(token) as client:
            await client.models.retrieve(modell, timeout=20)
    except anthropic.AnthropicError as fehler:
        return klartext(fehler)
    return None


def klartext(fehler: Exception) -> str:
    import anthropic
    for art, text in (
            (anthropic.AuthenticationError, "Anthropic nimmt den Schlüssel nicht an."),
            (anthropic.PermissionDeniedError, "Der Schlüssel darf dieses Modell nicht benutzen."),
            (anthropic.NotFoundError, "Dieses Modell gibt es für den Schlüssel nicht."),
            (anthropic.RateLimitError, "Das Limit bei Anthropic ist erreicht. Bitte später noch einmal."),
            (anthropic.APITimeoutError, "Anthropic hat zu lange nicht geantwortet."),
            (anthropic.APIConnectionError, "Anthropic ist nicht erreichbar. Hat RUSH Zugang zum Internet?")):
        if isinstance(fehler, art):
            return text
    if isinstance(fehler, anthropic.APIStatusError):
        if "credit balance" in str(fehler):
            return "Das Guthaben bei Anthropic ist aufgebraucht."
        return f"Anthropic meldet Fehler {fehler.status_code}. Bitte später noch einmal."
    return "Die Anfrage an Anthropic ist gescheitert."
