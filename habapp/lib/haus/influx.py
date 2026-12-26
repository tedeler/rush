"""Schreibt Messwerte nach InfluxDB 2. Ist sie nicht erreichbar, warten die Werte im Speicher."""
import atexit
import json
import logging
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque

HOECHSTENS = 100_000      # wartende Werte, danach fallen die ältesten weg
STAPEL = 5000
PAUSEN = [2, 5, 15, 30, 60]
log = logging.getLogger("haus.influx")
melder = logging.getLogger("haus.influx.stand")     # liest RUSH für die Oberfläche, steht nicht im Protokoll


class Abgewiesen(Exception):
    """InfluxDB nimmt genau diese Werte nicht an, ein neuer Versuch hilft nicht."""


class _KeineUmleitung(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None       # der Schlüssel geht nur an die eingetragene Adresse


_oeffner = urllib.request.build_opener(_KeineUmleitung)


def _name(text, zeichen):
    text = str(text).replace("\\", "\\\\").replace("\n", " ")
    for z in zeichen:
        text = text.replace(z, "\\" + z)
    return text


def _feld(wert):
    if isinstance(wert, bool):
        return "true" if wert else "false"
    if isinstance(wert, (int, float)):       # immer als Kommazahl, sonst lehnt InfluxDB den Wechsel 230 / 230.5 ab
        return repr(float(wert)) if math.isfinite(wert) else None
    if wert is None:
        return None
    text = str(wert).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def zeile(messung, tags, felder, zeit_ms):
    """Eine Zeile im Line Protocol. None, wenn kein Feld einen Wert hat."""
    werte = [f"{_name(k, ',= ')}={w}" for k, v in felder.items() if (w := _feld(v)) is not None]
    if not werte:
        return None
    kopf = _name(messung, ", ") + "".join(
        f",{_name(k, ',= ')}={_name(v, ',= ')}" for k, v in sorted(tags.items()) if v not in (None, ""))
    return f"{kopf} {','.join(werte)} {zeit_ms}"


def sende(ziel, text, zeitlimit=10):
    """Schickt Zeilen an InfluxDB. Fehler, die an den Werten liegen, kommen als Abgewiesen."""
    adresse = f"{ziel['url']}/api/v2/write?" + urllib.parse.urlencode(
        {"org": ziel["org"], "bucket": ziel["bucket"], "precision": "ms"})
    anfrage = urllib.request.Request(adresse, text.encode(), {
        "Authorization": f"Token {ziel['token']}", "Content-Type": "text/plain; charset=utf-8"})
    try:
        with _oeffner.open(anfrage, timeout=zeitlimit):
            return
    except urllib.error.HTTPError as fehler:
        roh = fehler.read(2000).decode("utf-8", "replace")
        try:
            grund = json.loads(roh)["message"]
        except (ValueError, KeyError, TypeError):
            grund = roh.strip()[:200]
        if fehler.code in (400, 413, 422):
            raise Abgewiesen(grund or f"Fehler {fehler.code}") from None
        if fehler.code in (401, 403):
            raise OSError("InfluxDB nimmt den Schlüssel nicht an oder er darf in diesen Bucket nicht schreiben") from None
        if fehler.code == 404:
            raise OSError(f"Organisation oder Bucket gibt es nicht ({grund})") from None
        raise OSError(f"InfluxDB antwortet mit Fehler {fehler.code}") from None
    except urllib.error.URLError as fehler:
        raise OSError(f"InfluxDB ist nicht erreichbar ({fehler.reason})") from None


def teste(ziel):
    """None, wenn Adresse, Schlüssel und Bucket stimmen. Schreibt nichts: Die leere Anfrage weist InfluxDB erst nach
    der Prüfung von Schlüssel und Bucket ab."""
    try:
        sende(ziel, "", 8)
    except Abgewiesen as grund:
        text = str(grund).lower()
        return None if "points" in text or "empty" in text else f"InfluxDB meldet: {grund}"
    except (OSError, ValueError) as fehler:
        return str(fehler)
    return None


class Schreiber:
    def __init__(self, ziel):
        self.ziel, self.wartend, self.neu = ziel, deque(maxlen=HOECHSTENS), threading.Event()
        self.geschrieben, self.zuletzt, self.fehler, self._gemeldet = 0, None, None, 0
        self._schloss = threading.Lock()
        threading.Thread(target=self._laufe, name="influx", daemon=True).start()
        atexit.register(self._letzte)

    def dazu(self, text):
        self.wartend.append(text)
        self.neu.set()

    def _stapel(self, zeitlimit=10):
        """Schickt den ältesten Stapel. Er bleibt liegen, bis InfluxDB ihn hat."""
        with self._schloss:
            stapel = [self.wartend.popleft() for _ in range(min(STAPEL, len(self.wartend)))]
            if not stapel:
                return
            try:
                sende(self.ziel, "\n".join(stapel), zeitlimit)
            except Abgewiesen as grund:
                log.error("InfluxDB hat Werte abgewiesen: %s", grund)
                return
            except Exception:
                frei = HOECHSTENS - len(self.wartend)
                self.wartend.extendleft(reversed(stapel[-frei:] if frei else []))
                raise
            self.geschrieben += len(stapel)
            self.zuletzt = time.time()

    def _laufe(self):
        versuch = 0
        while True:
            self.neu.wait()
            time.sleep(1)             # sammelt, was zusammen ankommt
            self.neu.clear()
            try:
                while self.wartend:
                    self._stapel()
            except Exception as fehler:      # der Faden darf nie enden
                if str(fehler) != self.fehler:
                    log.warning("%s. Die Werte warten, bis es wieder geht.", fehler)
                self.fehler = str(fehler)
                self._melde(True)
                time.sleep(PAUSEN[min(versuch, len(PAUSEN) - 1)])
                versuch += 1
                self.neu.set()
                continue
            if self.fehler:
                log.info("InfluxDB nimmt wieder Werte an")
            war, self.fehler, versuch = self.fehler, None, 0
            self._melde(bool(war))

    def _melde(self, sofort):
        if sofort or time.monotonic() - self._gemeldet > 10:
            self._gemeldet = time.monotonic()
            melder.info(json.dumps({"geschrieben": self.geschrieben, "zuletzt": self.zuletzt,
                                    "wartend": len(self.wartend), "fehler": self.fehler}, ensure_ascii=False))

    def _letzte(self):
        try:
            self._stapel(2)
        except Exception:
            pass


_schreiber = None
_hinweis = False


def schreibe(messung, tags, felder):
    global _schreiber, _hinweis
    ziel = {k: os.environ.get("INFLUX_" + k.upper(), "") for k in ("url", "org", "bucket", "token")}
    if not ziel["url"] or os.environ.get("NUR_LESEN") == "true":
        if not _hinweis:
            _hinweis = True
            log.warning("Werte gehen nicht nach InfluxDB: %s", "„Nur zuhören“ ist an" if ziel["url"] else
                        "In den Einstellungen ist keine InfluxDB eingetragen")
        return
    if text := zeile(messung, tags, felder, int(time.time() * 1000)):
        _schreiber = _schreiber or Schreiber(ziel)
        _schreiber.dazu(text)
