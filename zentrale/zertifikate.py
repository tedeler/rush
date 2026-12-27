"""Sieht nach, wann das Zertifikat eines Dienstes abläuft.

Nur bei Zertifikaten einer bekannten Stelle wie Let's Encrypt. Selbst erstellte warnt ohnehin jeder Browser an, und Proxmox und
Co. sollen dafür keinen Alarm auslösen.
"""
import asyncio
import ssl
from typing import NamedTuple

from yarl import URL

TAG = 86400
ABGELAUFEN = 10          # so nennt OpenSSL den Fehler X509_V_ERR_CERT_HAS_EXPIRED
ABSTAND, ABSTAND_FEHLER = 6 * 3600, 600      # Sekunden bis zur nächsten Prüfung


class Gueltig(NamedTuple):
    von: float
    bis: float           # 0, wenn es schon abgelaufen ist und niemand sagt, seit wann


async def lies(url: str, kontext: ssl.SSLContext | None = None, zeitlimit: int = 10) -> Gueltig | None:
    """None, wenn das Zertifikat nicht von einer bekannten Stelle stammt. Wirft OSError, wenn keine Verbindung zustande kommt."""
    ziel = URL(url)
    try:
        async with asyncio.timeout(zeitlimit):
            _, leitung = await asyncio.open_connection(ziel.host, ziel.port, ssl=kontext or ssl.create_default_context())
    except ssl.SSLCertVerificationError as fehler:
        return Gueltig(0, 0) if fehler.verify_code == ABGELAUFEN else None
    try:
        daten = leitung.get_extra_info("peercert")
        return Gueltig(ssl.cert_time_to_seconds(daten["notBefore"]), ssl.cert_time_to_seconds(daten["notAfter"]))
    finally:
        leitung.close()


def bewerte(g: Gueltig, jetzt: float) -> tuple[str, str]:
    """(Stufe, Grund). Gewarnt wird 14 und 3 Tage vorher, bei kurzlebigen Zertifikaten später: Die erneuert der Server erst, wenn
    noch ein Drittel der Zeit übrig ist."""
    rest, laufzeit = g.bis - jetzt, g.bis - g.von
    if rest <= 0:
        return "gestört", "ist abgelaufen"
    tage = int(rest // TAG)
    grund = "läuft heute ab" if tage == 0 else f"läuft in {tage} {'Tag' if tage == 1 else 'Tagen'} ab"
    if rest < min(3 * TAG, laufzeit / 30):
        return "gestört", grund
    return ("warnung" if rest < min(14 * TAG, laufzeit / 6) else "ok"), grund
