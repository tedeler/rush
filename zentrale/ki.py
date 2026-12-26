"""KI-Hilfe für Skripte über die API von Anthropic, mit dem eigenen Schlüssel des Nutzers.

Hinaus geht nur, was vorschau() gezeigt hat, Zeichen für Zeichen. Skript und Test gehen mit Platzhaltern statt eigener
Texte, Topics, Namen und Kommentare (platzhalter.py), Messwerte und Einstellungen gar nicht.
"""
import json
import os
import re
import secrets
import time

from zentrale.codeanalyse import WURZEL, befehle
from zentrale.platzhalter import Platzhalter

ADRESSE = os.environ.get("RUSH_KI_URL", "https://api.anthropic.com")
MODELLE = {"claude-opus-5-6": "Claude Opus 5.6", "claude-sonnet-5-6": "Claude Sonnet 5.6"}
FRIST = 1800            # so lange lässt sich eine Vorschau noch abschicken
ANTWORT = {"type": "object", "additionalProperties": False, "required": ["erklaerung", "skript", "test"], "properties": {
    "erklaerung": {"type": "string", "description": "Antwort auf Deutsch, kurz und ohne Markdown"},
    "skript": {"anyOf": [{"type": "string"}, {"type": "null"}], "description": "Das ganze neue Skript, null ohne Änderung"},
    "test": {"anyOf": [{"type": "string"}, {"type": "null"}], "description": "Der ganze neue Test, null ohne Änderung"}}}


class KiFehler(Exception):
    """Mit verständlichem Text für die Oberfläche"""


def anleitung():
    """Der feste Teil jeder Anfrage. Er stammt ganz aus dem öffentlichen Programm."""
    liste = "\n\n".join(f"self.{b.name}({', '.join(b.parameter)})\n{b.doku}".strip() for b in befehle().values() if b.name != "start")
    vorlagen = WURZEL / "zentrale/vorlagen"
    return f"""Du hilfst beim Schreiben von Python-Skripten für RUSH, eine Hausautomation über MQTT auf Basis von HABApp.

Ein Skript ist eine Klasse von haus.regel.Regel mit start() und am Ende einer Instanz. Die erste Zeile des Docstrings ist der
Titel. Zu jedem Skript gehört ein Test mit den Fixtures broker und skript, die Zeit darin ist simuliert (await broker.warte).
Topics heißen haus/<raum>/<größe> für Werte und haus/<raum>/<gerät>/set für Befehle. Befehle nie mit behalten=True senden.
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


def _geheimes(einstellungen):
    """Alle Texte aus den Einstellungen, die nirgends hinausgehen dürfen: Adressen, Benutzer, Passwörter, Schlüssel"""
    offen, funde = [einstellungen.daten], set()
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
    def __init__(self, einstellungen):
        self._einstellungen, self._offen = einstellungen, {}

    def vorschau(self, skript, test, frage):
        """{'kennung', 'gesendet', 'anleitung'}: genau das, was sende(kennung) verschickt"""
        p = Platzhalter()
        teile = [f"<skript>\n{p.code(skript)}</skript>", f"<test>\n{p.code(test)}</test>"]
        text = "\n\n".join([*teile, f"<frage>\n{p.frage(frage.strip())}\n</frage>"])
        for geheim in _geheimes(self._einstellungen):
            text = text.replace(geheim, "[entfernt]")
        jetzt = time.monotonic()
        self._offen = {k: v for k, v in self._offen.items() if jetzt - v[0] < FRIST}
        kennung, fest = secrets.token_urlsafe(16), anleitung()
        self._offen[kennung] = (jetzt, fest, text, p)
        return {"kennung": kennung, "gesendet": text, "anleitung": fest}

    async def sende(self, kennung):
        """{'erklaerung', 'skript', 'test'} mit den echten Namen. Jede Vorschau gilt für ein Mal."""
        import anthropic
        token, modell = self._einstellungen["ki"]["token"], self._einstellungen["ki"]["modell"]
        if not token:
            raise KiFehler("Bitte zuerst in den Einstellungen den Schlüssel für die KI-Hilfe eintragen.")
        zeit, fest, text, p = self._offen.pop(kennung, (None,) * 4)
        if zeit is None or time.monotonic() - zeit > FRIST:
            raise KiFehler("Diese Vorschau ist abgelaufen. Bitte noch einmal ansehen und senden.")
        try:
            async with _client(token) as client, client.beta.messages.stream(
                    model=modell, max_tokens=64000, system=fest, messages=[{"role": "user", "content": text}],
                    output_config={"effort": "medium", "format": {"type": "json_schema", "schema": ANTWORT}},
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default") as strom:
                antwort = await strom.get_final_message()
        except anthropic.AnthropicError as fehler:
            raise KiFehler(klartext(fehler)) from None
        if antwort.stop_reason != "end_turn":
            raise KiFehler({"refusal": "Die KI hat diese Anfrage abgelehnt.",
                            "max_tokens": "Die Antwort war zu lang. Bitte eine kleinere Änderung erfragen."}.get(
                                antwort.stop_reason, "Die Antwort war unbrauchbar. Bitte noch einmal versuchen."))
        try:
            daten = json.loads("".join(b.text for b in antwort.content if b.type == "text"))
            return {k: daten[k] and p.zurueck(daten[k]) for k in ("erklaerung", "skript", "test")}
        except (ValueError, KeyError, TypeError):
            raise KiFehler("Die Antwort war unbrauchbar. Bitte noch einmal versuchen.") from None


def _client(token):
    import anthropic
    return anthropic.AsyncAnthropic(api_key=token, base_url=ADRESSE, timeout=300, max_retries=1)


async def teste(token, modell):
    """None, wenn der Schlüssel gilt, sonst der Grund. Fragt nur nach dem Modell, das kostet nichts."""
    import anthropic
    try:
        async with _client(token) as client:
            await client.models.retrieve(modell, timeout=20)
    except anthropic.AnthropicError as fehler:
        return klartext(fehler)


def klartext(fehler):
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
