"""Wege, auf denen RUSH den Nutzer erreicht: E-Mail und Signal.

Ein Kanal hat einen Namen, pruefe(eingabe, bisher) für die Einstellungen und sende(einstellung, betreff, text, schritt, html).
html ist derselbe Inhalt gestaltet oder None. Nur die E-Mail nutzt es, text geht immer mit.
sende gibt None zurück oder einen Hinweis, falls nicht alle Empfänger erreicht wurden. Ging nichts hinaus, wirft es
KanalFehler. Mit schritt(text, ok=True) hält es fest, was der Reihe nach geschah.
"""
import asyncio
import json
import re
import smtplib
import socket
import ssl
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate, make_msgid
from typing import Any, Protocol

import aiohttp
from yarl import URL

from zentrale.verbindung import Ablauf, Schritt, loese_auf

PORTS = {"starttls": 587, "tls": 465, "keine": 25}


class Kanal(Protocol):
    name: str

    @staticmethod
    def pruefe(d: dict[str, Any], bisher: dict[str, Any], /) -> dict[str, Any]: ...

    async def sende(self, e: dict[str, Any], betreff: str, text: str, schritt: Schritt, html: str | None, /) -> str | None: ...


class KanalFehler(Exception):
    """Mit verständlichem Text für die Oberfläche."""


def _liste(wert: Any) -> list[str]:
    teile = wert if isinstance(wert, list) else re.split(r"[,;\n]", str(wert or ""))
    return [t for t in (str(x).strip() for x in teile) if t]


def _antwort(code: int, text: bytes | str) -> str:
    text = text.decode("utf-8", "replace") if isinstance(text, bytes) else str(text)
    return f"{code} {' '.join(text.split())[:300]}"


async def stelle_zu(kanal: Kanal, e: dict[str, Any], betreff: str, text: str,
                    html: str | None = None) -> tuple[dict[str, Any], str]:
    """Schickt eine Nachricht. Gibt Ergebnis und Ablauf zurück."""
    ablauf = Ablauf(e.get("passwort"))
    try:
        grund, ging = await kanal.sende(e, betreff, text, ablauf.schritt, html), True
    except Exception as fehler:          # auch ein Programmfehler in einem Kanal darf die anderen nicht aufhalten
        grund, ging = str(fehler) if isinstance(fehler, KanalFehler) else f"{type(fehler).__name__}: {fehler}", False
        ablauf.schritt(grund, False)
    return ablauf.ergebnis(grund, betreff=betreff, an=e["empfaenger"], ging=ging), ablauf.als_text()


class Email:
    name = "E-Mail"

    @staticmethod
    def pruefe(d: dict[str, Any], bisher: dict[str, Any]) -> dict[str, Any]:
        sicherheit = d.get("sicherheit") or "starttls"
        if sicherheit not in PORTS:
            raise KanalFehler("Diese Verschlüsselung gibt es nicht.")
        try:
            port = int(d.get("port") or PORTS[sicherheit])
        except (TypeError, ValueError):
            port = 0
        if not 0 < port < 65536:
            raise KanalFehler("Der Port ist eine Zahl zwischen 1 und 65535.")
        host, nutzer = str(d.get("host") or "").strip(), str(d.get("nutzer") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9.:_-]+", host):
            raise KanalFehler("Beim Postausgangsserver nur Name oder IP-Adresse eintragen, zum Beispiel smtp.example.org")
        # Das gespeicherte Passwort geht nur an den Server, für den es eingegeben wurde
        passwort = d.get("passwort")
        if passwort is None:
            passwort = bisher["passwort"] if host == bisher["host"] and nutzer else ""
        if nutzer and not passwort:
            raise KanalFehler("Zu diesem Benutzer fehlt das Passwort.")
        if passwort and sicherheit == "keine":
            raise KanalFehler("Ohne Verschlüsselung schickt RUSH kein Passwort. Bitte STARTTLS oder TLS wählen.")
        absender = str(d.get("absender") or "").strip() or nutzer
        empfaenger = _liste(d.get("empfaenger"))
        for adresse in [absender, *empfaenger]:
            if not re.fullmatch(r"[!-~]+@[A-Za-z0-9.-]+", adresse) or re.search(r"[<>,;:\"()\[\]\\]", adresse):
                raise KanalFehler(f"Das ist keine E-Mail-Adresse: {adresse or 'Absender fehlt'}")
        if not empfaenger:
            raise KanalFehler("Bitte mindestens einen Empfänger eintragen.")
        return {"host": host, "port": port, "sicherheit": sicherheit, "nutzer": nutzer, "passwort": str(passwort),
                "absender": absender, "empfaenger": empfaenger}

    @staticmethod
    def _sende(e: dict[str, Any], betreff: str, text: str, schritt: Schritt, html: str | None) -> str | None:
        n = EmailMessage()
        n["Subject"], n["From"], n["To"] = " ".join(betreff.split())[:200], e["absender"], ", ".join(e["empfaenger"])
        n["Date"], n["Message-ID"] = formatdate(localtime=True), make_msgid(domain=e["absender"].rpartition("@")[2])
        n["Auto-Submitted"] = "auto-generated"          # sonst antworten Abwesenheitsnotizen
        n.set_content(text, cte="quoted-printable")
        if html:
            n.add_alternative(html, subtype="html", cte="quoted-printable")
        kontext = ssl.create_default_context()

        def verbinde() -> smtplib.SMTP:
            if e["sicherheit"] == "tls":
                return smtplib.SMTP_SSL(e["host"], e["port"], timeout=20, context=kontext)
            return smtplib.SMTP(e["host"], e["port"], timeout=20)
        with verbinde() as s:
            schritt(f"Verbunden mit {s.sock.getpeername()[0] if s.sock else e['host']}")
            if e["sicherheit"] == "starttls":
                s.starttls(context=kontext)
            schritt(f"Verschlüsselt mit {s.sock.version()}, Zertifikat geprüft" if isinstance(s.sock, ssl.SSLSocket) else "Unverschlüsselt")
            if e["nutzer"]:
                schritt(f"Angemeldet als {e['nutzer']}: {_antwort(*s.login(e['nutzer'], e['passwort']))}")
            else:
                schritt("Ohne Anmeldung")
                s.ehlo_or_helo_if_needed()
            # Einzeln statt mit send_message, denn das verschweigt die Antworten des Servers
            code, antwort = s.mail(e["absender"])
            if code != 250:
                raise smtplib.SMTPSenderRefused(code, antwort, e["absender"])
            schritt(f"Absender {e['absender']} angenommen: {_antwort(code, antwort)}")
            abgewiesen = {}
            for adresse in e["empfaenger"]:
                code, antwort = s.rcpt(adresse)
                if code in (250, 251):
                    schritt(f"Empfänger {adresse} angenommen: {_antwort(code, antwort)}")
                else:
                    abgewiesen[adresse] = code, antwort
                    schritt(f"Empfänger {adresse} abgewiesen: {_antwort(code, antwort)}", False)
            if len(abgewiesen) == len(e["empfaenger"]):
                raise smtplib.SMTPRecipientsRefused(abgewiesen)
            code, antwort = s.data(n.as_bytes(policy=SMTP))
            if code != 250:
                raise smtplib.SMTPDataError(code, antwort)
            schritt(f"Mail vom Server angenommen: {_antwort(code, antwort)}")
            schritt(f"Message-ID {n['Message-ID']}")
        return f"Nicht angenommen für {', '.join(abgewiesen)}" if abgewiesen else None

    @classmethod
    async def sende(cls, e: dict[str, Any], betreff: str, text: str, schritt: Schritt, html: str | None) -> str | None:
        await loese_auf(e["host"], e["port"], schritt)
        try:
            return await asyncio.to_thread(cls._sende, e, betreff, text, schritt, html)
        except smtplib.SMTPAuthenticationError as fehler:
            grund = "Benutzer oder Passwort stimmt nicht. Manche Anbieter verlangen ein eigenes App-Passwort. " \
                    f"Der Server antwortet: {_antwort(fehler.smtp_code, fehler.smtp_error)}"
        except smtplib.SMTPNotSupportedError:
            grund = "Der Server bietet diese Verschlüsselung oder Anmeldung nicht an"
        except smtplib.SMTPRecipientsRefused as fehler:
            grund = f"Der Server nimmt nichts an für {', '.join(fehler.recipients)}"
        except smtplib.SMTPSenderRefused as fehler:
            grund = f"Der Server lässt {e['absender']} nicht als Absender zu: {_antwort(fehler.smtp_code, fehler.smtp_error)}"
        except smtplib.SMTPServerDisconnected:
            grund = "Der Server hat die Verbindung beendet. Passen Port und Verschlüsselung zusammen?"
        except smtplib.SMTPResponseException as fehler:
            grund = f"Der Server antwortet: {_antwort(fehler.smtp_code, fehler.smtp_error)}"
        except ssl.SSLCertVerificationError:
            grund = "Das Zertifikat des Servers passt nicht zu dieser Adresse oder ist nicht vertrauenswürdig"
        except ssl.SSLError:
            grund = "Die Verschlüsselung kommt nicht zustande. Passen Port und Verschlüsselung zusammen?"
        except socket.gaierror:
            grund = "Diese Adresse gibt es nicht"
        except TimeoutError:
            grund = "Der Postausgangsserver antwortet nicht"
        except ConnectionRefusedError:
            grund = "Unter dieser Adresse antwortet kein Postausgangsserver"
        except (OSError, smtplib.SMTPException, ValueError) as fehler:
            grund = f"{type(fehler).__name__}: {fehler}"
        raise KanalFehler(grund)


class Signal:
    """Über einen eigenen Container mit signal-cli-rest-api (github.com/bbernhard/signal-cli-rest-api)."""
    name = "Signal"

    @staticmethod
    def pruefe(d: dict[str, Any], bisher: dict[str, Any]) -> dict[str, Any]:
        url = str(d.get("url") or "").strip().rstrip("/")
        if not re.fullmatch(r"https?://[^\s/@?#]+(/[^\s@?#]*)?", url):
            raise KanalFehler("Die Adresse hat die Form http://signal-api:8080")

        def nummer(text: str) -> str:
            return text if text.startswith("group.") else re.sub(r"[\s()/-]", "", text)
        absender, empfaenger = nummer(str(d.get("absender") or "")), [nummer(n) for n in _liste(d.get("empfaenger"))]
        if not empfaenger:
            raise KanalFehler("Bitte mindestens einen Empfänger eintragen.")
        for n in [absender, *empfaenger]:
            if not re.fullmatch(r"\+[1-9]\d{5,14}", n) and (n is absender or not re.fullmatch(r"group\.[\w+/=-]+", n)):
                raise KanalFehler(f"Rufnummern bitte mit Ländervorwahl, zum Beispiel +491701234567: {n or 'Absender fehlt'}")
        return {"url": url, "absender": absender, "empfaenger": empfaenger}

    @staticmethod
    async def sende(e: dict[str, Any], betreff: str, text: str, schritt: Schritt, html: str | None) -> None:
        ziel = URL(e["url"])
        await loese_auf(ziel.host, ziel.port, schritt)
        schritt(f"Sende an {e['url']} mit {e['absender']} als Absender")
        try:       # signal-cli braucht für die erste Nachricht nach dem Start oft lange
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s, s.post(
                    e["url"] + "/v2/send", allow_redirects=False,
                    json={"message": f"{betreff}\n\n{text}", "number": e["absender"], "recipients": e["empfaenger"]}) as a:
                roh = (await a.content.read(4000)).decode("utf-8", "replace")
                if a.status in (200, 201):
                    schritt(f"Vom Signal-Container verschickt: {_antwort(a.status, roh)}")
                    return None
        except TimeoutError:
            raise KanalFehler("Der Signal-Container antwortet nicht") from None
        except (aiohttp.ClientError, OSError, ValueError):
            raise KanalFehler("Unter dieser Adresse antwortet kein Signal-Container") from None
        try:
            roh = str(json.loads(roh)["error"])
        except (ValueError, KeyError, TypeError):
            roh = ""
        raise KanalFehler(f"Signal meldet: {' '.join(roh.split())[:300]}" if roh else f"Signal antwortet mit Fehler {a.status}")


KANAELE: dict[str, Kanal] = {"email": Email, "signal": Signal}
