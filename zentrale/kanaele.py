"""Wege, auf denen RUSH den Nutzer erreicht: E-Mail und Signal.

Ein Kanal hat einen Namen, pruefe(eingabe, bisher) für die Einstellungen und sende(einstellung, betreff, text). sende gibt
None zurück oder einen Hinweis, falls nicht alle Empfänger erreicht wurden. Ging nichts hinaus, wirft es KanalFehler.
"""
import asyncio
import json
import re
import smtplib
import socket
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import aiohttp

PORTS = {"starttls": 587, "tls": 465, "keine": 25}


class KanalFehler(Exception):
    """Mit verständlichem Text für die Oberfläche."""


def _liste(wert):
    teile = wert if isinstance(wert, list) else re.split(r"[,;\n]", str(wert or ""))
    return [t for t in (str(x).strip() for x in teile) if t]


class Email:
    name = "E-Mail"

    @staticmethod
    def pruefe(d, bisher):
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
    def _sende(e, betreff, text):
        n = EmailMessage()
        n["Subject"], n["From"], n["To"] = " ".join(betreff.split())[:200], e["absender"], ", ".join(e["empfaenger"])
        n["Date"], n["Message-ID"] = formatdate(localtime=True), make_msgid(domain=e["absender"].rpartition("@")[2])
        n["Auto-Submitted"] = "auto-generated"          # sonst antworten Abwesenheitsnotizen
        n.set_content(text)
        kontext = ssl.create_default_context()
        verbinde = (lambda: smtplib.SMTP_SSL(e["host"], e["port"], timeout=20, context=kontext)) \
            if e["sicherheit"] == "tls" else (lambda: smtplib.SMTP(e["host"], e["port"], timeout=20))
        with verbinde() as s:
            if e["sicherheit"] == "starttls":
                s.starttls(context=kontext)
            if e["nutzer"] and e["passwort"]:
                s.login(e["nutzer"], e["passwort"])
            abgewiesen = s.send_message(n)
        return f"Nicht angenommen für {', '.join(abgewiesen)}" if abgewiesen else None

    @classmethod
    async def sende(cls, e, betreff, text):
        try:
            return await asyncio.to_thread(cls._sende, e, betreff, text)
        except smtplib.SMTPAuthenticationError:
            grund = "Benutzer oder Passwort stimmt nicht. Manche Anbieter verlangen ein eigenes App-Passwort"
        except smtplib.SMTPNotSupportedError:
            grund = "Der Server bietet diese Verschlüsselung oder Anmeldung nicht an"
        except smtplib.SMTPRecipientsRefused as fehler:
            grund = f"Der Server nimmt nichts an für {', '.join(fehler.recipients)}"
        except smtplib.SMTPSenderRefused:
            grund = f"Der Server lässt {e['absender']} nicht als Absender zu"
        except smtplib.SMTPServerDisconnected:
            grund = "Der Server hat die Verbindung beendet. Passen Port und Verschlüsselung zusammen?"
        except smtplib.SMTPResponseException as fehler:
            roh = fehler.smtp_error
            antwort = roh.decode("utf-8", "replace") if isinstance(roh, bytes) else str(roh)
            grund = f"Der Server antwortet: {fehler.smtp_code} {' '.join(antwort.split())[:200]}"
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
    def pruefe(d, bisher):
        url = str(d.get("url") or "").strip().rstrip("/")
        if not re.fullmatch(r"https?://[^\s/@?#]+(/[^\s@?#]*)?", url):
            raise KanalFehler("Die Adresse hat die Form http://signal-api:8080")

        def nummer(text):
            return text if text.startswith("group.") else re.sub(r"[\s()/-]", "", text)
        absender, empfaenger = nummer(str(d.get("absender") or "")), [nummer(n) for n in _liste(d.get("empfaenger"))]
        if not empfaenger:
            raise KanalFehler("Bitte mindestens einen Empfänger eintragen.")
        for n in [absender, *empfaenger]:
            if not re.fullmatch(r"\+[1-9]\d{5,14}", n) and (n is absender or not re.fullmatch(r"group\.[\w+/=-]+", n)):
                raise KanalFehler(f"Rufnummern bitte mit Ländervorwahl, zum Beispiel +491701234567: {n or 'Absender fehlt'}")
        return {"url": url, "absender": absender, "empfaenger": empfaenger}

    @staticmethod
    async def sende(e, betreff, text):
        try:       # signal-cli braucht für die erste Nachricht nach dem Start oft lange
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s, s.post(
                    e["url"] + "/v2/send", allow_redirects=False,
                    json={"message": f"{betreff}\n\n{text}", "number": e["absender"], "recipients": e["empfaenger"]}) as a:
                if a.status in (200, 201):
                    return None
                roh = (await a.content.read(4000)).decode("utf-8", "replace")
        except TimeoutError:
            raise KanalFehler("Der Signal-Container antwortet nicht") from None
        except (aiohttp.ClientError, OSError, ValueError):
            raise KanalFehler("Unter dieser Adresse antwortet kein Signal-Container") from None
        try:
            roh = str(json.loads(roh)["error"])
        except (ValueError, KeyError, TypeError):
            roh = ""
        raise KanalFehler(f"Signal meldet: {' '.join(roh.split())[:300]}" if roh else f"Signal antwortet mit Fehler {a.status}")


KANAELE = {"email": Email, "signal": Signal}
