"""HTTP-Schnittstelle und Auslieferung der Oberfläche."""
import asyncio
import hashlib
import hmac
import re
import secrets
import tempfile
import time
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping
from datetime import date, datetime
from pathlib import Path
from typing import Any

from aiohttp import web
from aiohttp.typedefs import Handler
from yarl import URL

from haus import datenpunkte as dp
from haus import influx, kalender
from haus import tabellen as haus
from haus.tabellen import TabellenFehler
from zentrale import baukasten, doku, hochladen, kanaele, ki, laeufe, lage, laufzeit, mqtt, ordner, tabellen, vorschlaege
from zentrale.ablage import QUELLE, SERVER
from zentrale.ablauf import Zentrale, git_klartext
from zentrale.benachrichtigung import mit_praefix
from zentrale.hosts import TOPIC
from zentrale.meldung import Meldung
from zentrale.platzhalter import NichtLesbar
from zentrale.repo import GitFehler
from zentrale.ruhe import ALLES
from zentrale.verbindung import Schritt, loese_auf
from zentrale.waechter import rufe

STATIC = Path(__file__).with_name("static")
VORLAGEN = Path(__file__).with_name("vorlagen")
COOKIE, DAUER = "zentrale", 60 * 86400
ERLAUBT = re.compile(rf"skripte/(regeln/(?:{ordner.NAME}/){{0,{ordner.TIEFE}}}[a-z][a-z0-9_]{{0,60}}\.py|tests/test_[a-z0-9_]{{1,60}}\.py|"
                     r"tabellen/(topics|dienste|datenpunkte|szenen)\.yml)")
ARTEN = {"dienste": "dienst", "gruppen": "gruppe", "grenzwerte": "grenzwert", "werte": "geraet"}      # {Liste: Art in der Überwachung}
OFFEN = {"/api/gesund", "/api/sitzung", "/api/einrichten", "/api/anmelden"}
Z = web.AppKey("zentrale", Zentrale)
CODE = web.AppKey("code", str)
VERSUCHE = web.AppKey("versuche", list)
routen = web.RouteTableDef()


# ---- Anmeldung ----

def passwort_hash(passwort: str, salz: str | None = None) -> str:
    salz = salz or secrets.token_hex(16)
    return f"{salz}:{hashlib.scrypt(passwort.encode(), salt=bytes.fromhex(salz), n=2**14, r=8, p=1).hex()}"


def passwort_stimmt(passwort: str, gespeichert: str) -> bool:
    return hmac.compare_digest(passwort_hash(passwort, gespeichert.split(":")[0]), gespeichert)


def _unterschrift(z: Zentrale, ablauf: int | str) -> str:
    return hmac.new(z.einstellungen["geheim"].encode(), str(ablauf).encode(), "sha256").hexdigest()


def angemeldet(anfrage: web.Request) -> bool:
    ablauf, _, unterschrift = anfrage.cookies.get(COOKIE, "").partition(".")
    return ablauf.isdecimal() and int(ablauf) > time.time() and hmac.compare_digest(
        unterschrift.encode(), _unterschrift(anfrage.app[Z], ablauf).encode())


def _mit_cookie(anfrage: web.Request, daten: dict[str, Any]) -> web.Response:
    ablauf = int(time.time()) + DAUER
    antwort = web.json_response(daten)
    antwort.set_cookie(COOKIE, f"{ablauf}.{_unterschrift(anfrage.app[Z], ablauf)}", max_age=DAUER, httponly=True,
                       samesite="Strict", secure=anfrage.headers.get("X-Forwarded-Proto") == "https")
    return antwort


@web.middleware
async def waechter(anfrage: web.Request, handler: Handler) -> web.StreamResponse:
    try:
        if anfrage.path.startswith("/api/"):
            if anfrage.path not in OFFEN and not angemeldet(anfrage):
                raise Meldung("Bitte anmelden", 401)
            # Eigener Kopf und strenges Cookie: fremde Seiten können nichts auslösen
            if anfrage.method != "GET" and anfrage.headers.get("X-Zentrale") != "1":
                raise Meldung("Anfrage abgelehnt", 403)
        antwort = await handler(anfrage)
    except Meldung as fehler:
        antwort = web.json_response({"fehler": str(fehler), **fehler.mehr}, status=fehler.code)
    except (TabellenFehler, GitFehler, ConnectionError) as fehler:
        antwort = web.json_response({"fehler": str(fehler), "feld": getattr(fehler, "feld", None)}, status=400)
    except web.HTTPException:
        raise
    except Exception as fehler:
        anfrage.app[Z].melde(f"{anfrage.path}: {type(fehler).__name__}: {fehler}", "ERROR")
        antwort = web.json_response({"fehler": "Interner Fehler. Details stehen im Protokoll."}, status=500)
    antwort.headers["X-Content-Type-Options"] = "nosniff"
    antwort.headers["X-Frame-Options"] = "DENY"
    antwort.headers["Referrer-Policy"] = "same-origin"
    antwort.headers["Content-Security-Policy"] = \
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'"
    antwort.headers["Cache-Control"] = "no-cache" if not anfrage.path.startswith("/api/") else "no-store"
    return antwort


async def _daten(anfrage: web.Request, *pflicht: str) -> dict[str, Any]:
    try:
        daten = await anfrage.json()
    except ValueError:
        daten = None
    if not isinstance(daten, dict):
        raise Meldung("Ungültige Anfrage", 400)
    for name in pflicht:
        if name not in daten:
            raise Meldung(f"Es fehlt: {name}", 400)
    return daten


@routen.get("/api/gesund")
async def gesund(anfrage: web.Request) -> web.Response:
    z = anfrage.app[Z]
    ok = "gruendlich" not in anfrage.query or z.motor.bereit.is_set()
    return web.json_response({"ok": ok}, status=200 if ok else 503)


@routen.get("/api/sitzung")
async def sitzung(anfrage: web.Request) -> web.Response:
    return web.json_response({"eingerichtet": bool(anfrage.app[Z].einstellungen["passwort"]),
                              "angemeldet": angemeldet(anfrage)})


def _bremse(app: web.Application) -> None:
    """Höchstens 10 Fehlversuche in 5 Minuten."""
    app[VERSUCHE][:] = [t for t in app[VERSUCHE] if time.time() - t < 300]
    if len(app[VERSUCHE]) >= 10:
        raise Meldung("Zu viele Versuche. Bitte in fünf Minuten noch einmal.", 429)


@routen.post("/api/einrichten")
async def einrichten(anfrage: web.Request) -> web.Response:
    z, d = anfrage.app[Z], await _daten(anfrage, "code", "passwort")
    if z.einstellungen["passwort"]:
        raise Meldung("RUSH ist bereits eingerichtet.")
    _bremse(anfrage.app)
    if not hmac.compare_digest(str(d["code"]).strip().encode(), anfrage.app[CODE].encode()):
        anfrage.app[VERSUCHE].append(time.time())
        raise Meldung("Der Code stimmt nicht. Er steht im Protokoll des Containers in Dockge.", 403)
    if len(str(d["passwort"])) < 8:
        raise Meldung("Das Passwort braucht mindestens 8 Zeichen.", 400)
    z.einstellungen.daten["passwort"] = passwort_hash(str(d["passwort"]))
    z.einstellungen.sichern()
    return _mit_cookie(anfrage, {"ok": True})


@routen.post("/api/anmelden")
async def anmelden(anfrage: web.Request) -> web.Response:
    z, d = anfrage.app[Z], await _daten(anfrage, "passwort")
    _bremse(anfrage.app)
    gespeichert = z.einstellungen["passwort"]
    if not gespeichert or not await asyncio.to_thread(passwort_stimmt, str(d["passwort"]), gespeichert):
        anfrage.app[VERSUCHE].append(time.time())
        raise Meldung("Das Passwort stimmt nicht.", 403)
    return _mit_cookie(anfrage, {"ok": True})


@routen.post("/api/abmelden")
async def abmelden(anfrage: web.Request) -> web.Response:
    antwort = web.json_response({"ok": True})
    antwort.del_cookie(COOKIE)
    return antwort


# ---- Übersicht ----

@routen.get("/api/status")
async def status(anfrage: web.Request) -> web.Response:
    s = await lage.stand(anfrage.app[Z])
    return web.json_response({**s, "probleme": lage.probleme(s)})


@routen.get("/api/protokoll")
async def protokoll(anfrage: web.Request) -> web.Response:
    ab = int(anfrage.query.get("ab", 0))
    return web.json_response([e for e in anfrage.app[Z].protokoll.zeilen if e["nr"] > ab])


def _laeufe(anfrage: web.Request, grenze: int) -> dict[str, Any]:
    q = anfrage.query
    vor = int(q["vor"]) if q.get("vor", "").isdigit() else 0
    return anfrage.app[Z].laeufe.liste(q.get("skript", ""), q.get("art", ""), q.get("suche", "").strip(), vor, grenze)


@routen.get("/api/laeufe")
async def zeige_laeufe(anfrage: web.Request) -> web.Response:
    q = anfrage.query
    return web.json_response({**_laeufe(anfrage, 100), "viele": [] if q.get("art") else
                              anfrage.app[Z].laeufe.zusammengefasst(q.get("skript", ""), q.get("suche", "").strip())})


@routen.get("/api/laeufe/text")
async def laeufe_als_text(anfrage: web.Request) -> web.Response:
    q, alle = anfrage.query, _laeufe(anfrage, 300)["laeufe"]
    if not q.get("art"):
        alle += [g for v in anfrage.app[Z].laeufe.zusammengefasst(q.get("skript", ""), q.get("suche", "").strip())
                 for g in v["gruppen"]]
        alle.sort(key=lambda lauf: -lauf["zeit"])
    return web.json_response({"text": laeufe.als_text(alle)})


def _stunden(anfrage: web.Request) -> int:
    if (stunden := anfrage.query.get("stunden", "24")) not in map(str, laufzeit.STUNDEN):
        raise Meldung("Diesen Zeitraum gibt es nicht.", 400)
    return int(stunden)


@routen.get("/api/laufzeit")
async def zeige_laufzeit(anfrage: web.Request) -> web.Response:
    return web.json_response(anfrage.app[Z].laufzeit.auswertung(_stunden(anfrage)))


@routen.get("/api/laufzeit/skript")
async def laufzeit_eines_skripts(anfrage: web.Request) -> web.Response:
    return web.json_response(anfrage.app[Z].laufzeit.skript(anfrage.query.get("datei", ""), _stunden(anfrage)))


@routen.post("/api/motor/neustart")
async def motor_neustart(anfrage: web.Request) -> web.Response:
    z = anfrage.app[Z]
    z.melde("Neustart der Skripte über die Oberfläche")
    await z.starte_skripte()
    return web.json_response({"ok": True})


@routen.post("/api/hosts/entfernen")
async def host_entfernen(anfrage: web.Request) -> web.Response:
    """Löscht den gespeicherten Stand am Broker, sonst käme der Host nach einem Neustart wieder."""
    z, name = anfrage.app[Z], (await _daten(anfrage, "host"))["host"]
    if name not in z.hosts.hosts:
        raise Meldung("Diesen Host gibt es nicht mehr.", 404)
    if z.einstellungen["mqtt"]["nur_lesen"] or not z.beobachter.verbunden:
        raise Meldung("Dafür muss RUSH am Broker senden dürfen.")
    await z.beobachter.sende(TOPIC + name, "", True)
    z.hosts.entferne(name)
    return web.json_response({"ok": True})


@routen.post("/api/alarme/zuruecksetzen")
async def alarme_zuruecksetzen(anfrage: web.Request) -> web.Response:
    anfrage.app[Z].alarme.setze_zurueck()
    return web.json_response({"ok": True})


@routen.post("/api/stumm")
async def stummschalten(anfrage: web.Request) -> web.Response:
    """{'pfad': 'dienst/gitea' oder '*', 'minuten': 0 hebt es auf}"""
    z, d = anfrage.app[Z], await _daten(anfrage, "pfad", "minuten")
    pfad, minuten = d["pfad"], d["minuten"]
    if not isinstance(pfad, str) or not (pfad == ALLES or re.fullmatch(rf"({'|'.join(haus.ARTEN)})/.{{1,200}}", pfad)):
        raise Meldung("Diesen Eintrag gibt es nicht.", 400)
    if isinstance(minuten, bool) or not isinstance(minuten, (int, float)) or not 0 <= minuten <= 366 * 1440:
        raise Meldung("Bitte eine Dauer bis zu einem Jahr angeben.", 400)
    z.ruhe.stelle(pfad, time.time() + minuten * 60 if minuten else None)
    return web.json_response({"ok": True})


# ---- Skripte ----

def _pfad(text: Any) -> str:
    if not isinstance(text, str) or not ERLAUBT.fullmatch(text):
        raise Meldung("Dateinamen bestehen aus Kleinbuchstaben, Ziffern und _ und beginnen mit einem Buchstaben.", 400)
    return text


@routen.get("/api/datei")
async def datei(anfrage: web.Request) -> web.Response:
    z, pfad = anfrage.app[Z], _pfad(anfrage.query.get("pfad"))
    dateien = await z.repo.dateien("main", "skripte")
    inhalt = await z.repo.datei("main", pfad) if pfad in dateien else None
    plan = baukasten.lies_plan(inhalt, Path(pfad).name) if inhalt and pfad.startswith(ordner.WURZEL) else None
    return web.json_response({"pfad": pfad, "blob": dateien.get(pfad), "inhalt": inhalt, "plan": plan})


def _aenderungen(d: dict[str, Any]) -> tuple[dict[str, str | None], dict[str, str | None]]:
    if not isinstance(d["aenderungen"], list) or not d["aenderungen"]:
        raise Meldung("Keine Änderungen", 400)
    inhalte, stand = {}, {}
    for a in d["aenderungen"]:
        pfad, inhalt = _pfad(a.get("pfad")), a.get("inhalt")
        if inhalt is not None and (not isinstance(inhalt, str) or len(inhalt) > 500_000):
            raise Meldung("Der Inhalt ist zu groß.", 400)
        if inhalt is not None:
            inhalt = inhalt.replace("\r\n", "\n").rstrip() + "\n"
        inhalte[pfad], stand[pfad] = inhalt, a.get("blob")
    return inhalte, stand


@routen.post("/api/pruefen")
async def pruefen(anfrage: web.Request) -> web.Response:
    inhalte, stand = _aenderungen(await _daten(anfrage, "aenderungen"))
    return web.json_response(await anfrage.app[Z].aendere(inhalte, "Entwurf", stand, nur_pruefen=True))


@routen.post("/api/speichern")
async def speichern(anfrage: web.Request) -> web.Response:
    d = await _daten(anfrage, "aenderungen")
    inhalte, stand = _aenderungen(d)
    namen = ", ".join(sorted(Path(p).name for p in inhalte if not p.startswith("skripte/tests/")) or
                      sorted(Path(p).name for p in inhalte))
    verb = "gelöscht" if all(i is None for i in inhalte.values()) else \
        "angelegt" if all(b is None for b in stand.values()) else "geändert"
    nachricht = " ".join(str(d.get("nachricht") or "").split())[:200] or f"{namen} {verb}"
    return web.json_response(await anfrage.app[Z].aendere(inhalte, nachricht, stand))


@routen.post("/api/hochladen")
async def lade_hoch(anfrage: web.Request) -> web.Response:
    """Sagt, was aus einer Datei oder einem Zip-Archiv würde. Gespeichert wird erst mit /api/speichern."""
    z, name = anfrage.app[Z], Path(anfrage.query.get("name", "")).name
    ergebnis = await asyncio.to_thread(hochladen.lies, name, await anfrage.read())
    vorhanden = await z.repo.dateien("main", "skripte")
    dateien = []
    for pfad, inhalt in sorted(ergebnis["dateien"].items()):
        if pfad.startswith(ordner.WURZEL):      # ein vorhandenes Skript bleibt in seinem Ordner
            pfad = ordner.finde(vorhanden, Path(pfad).name) or pfad
        alt = await z.repo.datei("main", pfad) if pfad in vorhanden else None
        inhalt = inhalt.replace("\r\n", "\n").rstrip() + "\n"
        dateien.append({"pfad": pfad, "inhalt": inhalt, "blob": vorhanden.get(pfad), "titel": lage.beschreibung(inhalt)[0],
                        "stand": "neu" if alt is None else "gleich" if alt == inhalt else "ersetzt"})
    return web.json_response({"dateien": dateien, "uebergangen": ergebnis["uebergangen"],
                              "getestet": [p for p in vorhanden if p.startswith("skripte/tests/")]})


@routen.post("/api/skripte/schalten")
async def schalten(anfrage: web.Request) -> web.Response:
    z, d = anfrage.app[Z], await _daten(anfrage, "datei", "an")
    if not ordner.finde(await z.repo.dateien("main", "skripte"), d["datei"]):
        raise Meldung("Dieses Skript gibt es nicht.", 404)
    aus = set(tabellen.lies(await z.repo.datei("main", tabellen.AUS)) or [])
    (aus.discard if d["an"] else aus.add)(d["datei"])
    text = "# Skripte, die nicht laufen sollen. Wird über die Oberfläche geschaltet.\n" + \
        ("".join(f"- {n}\n" for n in sorted(aus)) or "[]\n")
    return web.json_response(await z.aendere(
        {tabellen.AUS: text}, f"{d['datei']} {'ein' if d['an'] else 'aus'}geschaltet"))


async def _ziehe_um(z: Zentrale, pfade: dict[str, str], plan: tuple[dict[str, str | None], dict[str, str]], nachricht: str) -> web.Response:
    """Gibt es inzwischen einen anderen Stand, meldet aendere() das, statt das Falsche zu verschieben."""
    aenderungen, umzug = plan
    stand = {p: pfade.get(p) for p in (*aenderungen, *umzug, *umzug.values())}
    return web.json_response(await z.aendere(aenderungen, nachricht, stand, umzug=umzug))


@routen.post("/api/skripte/verschieben")
async def verschiebe_skript(anfrage: web.Request) -> web.Response:
    """{'datei': 'licht.py', 'ordner': 'Flur/Decke'}, leer ist die oberste Ebene. Fehlt der Ordner, entsteht er."""
    z, d = anfrage.app[Z], await _daten(anfrage, "datei", "ordner")
    pfade = await z.repo.dateien("main", "skripte")
    plan = ordner.verschiebe_skript(pfade, d["datei"], d["ordner"])
    ziel = next((ordner.von(p) for p in plan[1].values()), "")
    return await _ziehe_um(z, pfade, plan, f"{d['datei']} " + (f"in den Ordner {ziel} verschoben" if ziel else "aus dem Ordner geholt"))


@routen.post("/api/skripte/ordner")
async def aendere_ordner(anfrage: web.Request) -> web.Response:
    """{'alt': null, 'neu': 'Flur'} legt an, {'alt': 'Flur', 'neu': 'Haus/Flur'} verschiebt oder benennt um,
    {'alt': 'Flur', 'neu': null} löst auf, die Skripte darin bleiben."""
    z, d = anfrage.app[Z], await _daten(anfrage, "alt", "neu")
    pfade, alt, neu = await z.repo.dateien("main", "skripte"), d["alt"], d["neu"]
    if not all(o is None or isinstance(o, str) for o in (alt, neu)):
        raise Meldung("Ungültiger Ordner", 400)
    if alt is None:
        plan, text = ordner.lege_an(pfade, neu or ""), f"Ordner {neu} angelegt"
    else:
        plan = ordner.verschiebe(pfade, alt, neu)
        text = f"Ordner {alt} aufgelöst" if neu is None else f"Ordner {alt} heißt jetzt {neu}"
    return await _ziehe_um(z, pfade, plan, " ".join(text.split()))


@routen.post("/api/baukasten")
async def baukasten_erzeugen(anfrage: web.Request) -> web.Response:
    """Macht aus einem Bauplan Skript und Test. Gespeichert wird erst über /api/speichern."""
    d = await _daten(anfrage, "plan")
    name = str(d.get("datei") or "").removesuffix(".py") or None
    if name:
        _pfad(f"skripte/regeln/{name}.py")
    return web.json_response(baukasten.erzeuge(d["plan"], name))


@routen.get("/api/vorlagen")
async def vorlagen(_anfrage: web.Request) -> web.Response:
    liste = []
    for d in sorted(VORLAGEN.glob("[a-z]*.py")):
        if d.name.startswith("test_"):
            continue
        quelle = d.read_text("utf-8")
        titel, text = lage.beschreibung(quelle)
        liste.append({"name": d.stem, "titel": titel, "text": text, "inhalt": quelle,
                      "test": d.with_name(f"test_{d.name}").read_text("utf-8")})
    return web.json_response(liste)


# ---- Codehilfe im Editor ----

@routen.get("/api/doku")
async def dokumentation(_anfrage: web.Request) -> web.Response:
    return web.json_response(doku.alles())


async def _bekannte_topics(z: Zentrale) -> set[str]:
    """Alle Topics am Broker und in den Tabellen, dazu der letzte Wert, soweit bekannt"""
    t = tabellen.lies(await z.repo.datei("main", tabellen.TOPICS))
    szenen = tabellen.lies(await z.repo.datei("main", tabellen.SZENEN)).get("szenen") or []
    return {*z.beobachter.topics, *(w["nach"] for w in t.get("werte") or []), *(b["von"] for b in t.get("befehle") or []),
            *(f"haus/szene/{s['name']}{ende}" for s in szenen for ende in ("", "/set"))}


@routen.get("/api/code/topics")
async def code_topics(anfrage: web.Request) -> web.Response:
    """Vorschläge für ein Topic: einheitliche zuerst, dann solche, die mit der Suche beginnen."""
    z, suche = anfrage.app[Z], anfrage.query.get("suche", "").lower()
    treffer = sorted((t for t in await _bekannte_topics(z) if all(w in t.lower() for w in suche.split())),
                     key=lambda t: (not t.startswith("haus/"), not t.lower().startswith(suche), t))[:100]
    werte = {t: z.beobachter.eintrag(t, kurz=True) for t in treffer}
    return web.json_response([{"topic": t, "wert": e["wert"][:60] if (e := werte[t]) and not e["binaer"] else None}
                              for t in treffer])


@routen.post("/api/code/{art}")
async def code(anfrage: web.Request) -> web.Response:
    z, d, art = anfrage.app[Z], await _daten(anfrage, "pfad", "text"), anfrage.match_info["art"]
    if art not in ("vervollstaendige", "beschreibe", "signatur", "doku", "pruefe"):
        raise Meldung("Das gibt es nicht.", 404)
    pfad, text = _pfad(d["pfad"]), d["text"]
    if not pfad.endswith(".py") or not isinstance(text, str) or len(text) > 500_000:
        raise Meldung("Ungültige Anfrage", 400)
    mehr = {}
    if art != "pruefe":
        if type(d.get("stelle")) is not int or not 0 <= d["stelle"] <= 1_000_000:
            raise Meldung("Ungültige Anfrage", 400)
        mehr["stelle"] = d["stelle"]
    if art == "beschreibe":
        mehr["name"] = str(d.get("name", ""))
    antwort = await z.codehilfe.frage(art, text=text, pfad=pfad, **mehr)
    if art == "pruefe":
        antwort = {"funde": antwort.get("funde", []) + await _unbekannte_topics(z, antwort.get("topics", [])),
                   "typen": antwort.get("typen", [])}
    return web.json_response(antwort)


async def _unbekannte_topics(z: Zentrale, benutzt: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not benutzt or not z.beobachter.verbunden:       # ohne Broker wäre jedes Topic unbekannt
        return []
    bekannt = await _bekannte_topics(z)
    return [{"von": t["von"], "bis": t["bis"], "stufe": "info",
             "text": "Zu diesem Topic kam noch keine Nachricht, und in den Tabellen steht es auch nicht. Vertippt?"}
            for t in benutzt if t["topic"] not in bekannt]


# ---- KI-Hilfe ----

@routen.post("/api/ki/vorschau")
async def ki_vorschau(anfrage: web.Request) -> web.Response:
    """Zeigt, was an die KI ginge. Verschickt wird hier noch nichts."""
    z, d = anfrage.app[Z], await _daten(anfrage, "skript", "test", "frage")
    if not all(isinstance(d[k], str) and len(d[k]) <= 200_000 for k in ("skript", "test", "frage")) or not d["frage"].strip():
        raise Meldung("Bitte eine Frage eingeben.", 400)
    if not z.einstellungen["ki"]["token"]:
        raise Meldung("Bitte zuerst in den Einstellungen den Schlüssel für die KI-Hilfe eintragen.", 400)
    try:
        return web.json_response(z.ki.vorschau(d["skript"], d["test"], d["frage"]))
    except NichtLesbar as fehler:
        raise Meldung(str(fehler), 400) from None


@routen.post("/api/ki/regel")
async def ki_regel(anfrage: web.Request) -> web.Response:
    """Wie /api/ki/vorschau, für eine Regel über mehrere Geräte"""
    z, d = anfrage.app[Z], await _daten(anfrage, "regel", "frage")
    if not isinstance(d["regel"], dict) or not isinstance(d["frage"], str) or not d["frage"].strip() or len(d["frage"]) > 5000 or \
            not all(isinstance(w, str | int | float) for w in d["regel"].values()):
        raise Meldung("Bitte eine Frage eingeben.", 400)
    if not z.einstellungen["ki"]["token"]:
        raise Meldung("Bitte zuerst in den Einstellungen den Schlüssel für die KI-Hilfe eintragen.", 400)
    topics = _texte(z)
    return web.json_response(z.ki.vorschau_regel(d["regel"], d["frage"], {
        t: topics[t] for t in vorschlaege.zur_frage(str(d["regel"].get("lesen") or ""), d["frage"], topics)}))


@routen.post("/api/ki/senden")
async def ki_senden(anfrage: web.Request) -> web.Response:
    z, d = anfrage.app[Z], await _daten(anfrage, "kennung")
    try:
        return web.json_response(await z.ki.sende(str(d["kennung"])))
    except ki.KiFehler as fehler:
        raise Meldung(str(fehler), 400) from None


# ---- Topics und Tabellen ----

@routen.get("/api/topics")
async def topics(anfrage: web.Request) -> web.Response:
    return web.json_response(anfrage.app[Z].beobachter.liste(anfrage.query.get("suche", "")))


@routen.get("/api/nachrichten")
async def nachrichten(anfrage: web.Request) -> web.Response:
    ab = anfrage.query.get("ab", "0")
    return web.json_response(anfrage.app[Z].beobachter.nachrichten(
        int(ab) if ab.isdecimal() else 0, anfrage.query.get("suche", "")))


@routen.get("/api/topic")
async def topic(anfrage: web.Request) -> web.Response:
    eintrag = anfrage.app[Z].beobachter.eintrag(anfrage.query.get("name", ""))
    if not eintrag:
        raise Meldung("Zu diesem Topic kam noch keine Nachricht.", 404)
    s = anfrage.app[Z].beobachter.statistik.topics.get(eintrag["topic"], {})
    return web.json_response({**eintrag, "statistik": {k: s.get(k) for k in ("formate", "takt", "anzahl")} if s else None,
                              "felder": [] if eintrag["binaer"] else tabellen.felder(eintrag["wert"])})


@routen.get("/api/statistik")
async def statistik(anfrage: web.Request) -> web.Response:
    return web.json_response(anfrage.app[Z].beobachter.statistik.auswertung())


@routen.get("/api/statistik/text")
async def statistik_text(anfrage: web.Request) -> web.Response:
    return web.json_response({"text": anfrage.app[Z].beobachter.statistik.als_text()})


@routen.get("/api/statistik/export")
async def statistik_export(anfrage: web.Request) -> web.Response:
    s = anfrage.app[Z].beobachter.statistik
    return web.json_response({**s.auswertung(), "topics": s.topics}, headers={
        "Content-Disposition": f'attachment; filename="rush-statistik-{time.strftime("%Y-%m-%d")}.json"'})


@routen.post("/api/statistik/zuruecksetzen")
async def statistik_zuruecksetzen(anfrage: web.Request) -> web.Response:
    s = anfrage.app[Z].beobachter.statistik
    s.leere(s.broker)
    s.sichere()
    return web.json_response({"ok": True})


@routen.post("/api/senden")
async def senden(anfrage: web.Request) -> web.Response:
    z, d = anfrage.app[Z], await _daten(anfrage, "topic", "wert")
    name = str(d["topic"]).strip()
    if not name or "#" in name or "+" in name:
        raise Meldung("Bitte genau ein Topic ohne # und + angeben.", 400)
    if z.einstellungen["mqtt"]["nur_lesen"]:
        raise Meldung("In den Einstellungen ist „Nur zuhören“ eingeschaltet.")
    await z.beobachter.sende(name, str(d["wert"]), bool(d.get("behalten")))
    z.melde(f"Von Hand gesendet: {name}")
    return web.json_response({"ok": True})


@routen.get("/api/tabellen")
async def alle_tabellen(anfrage: web.Request) -> web.Response:
    z = anfrage.app[Z]
    t = tabellen.lies(await z.repo.datei("main", tabellen.TOPICS))
    d = tabellen.lies(await z.repo.datei("main", tabellen.DIENSTE))
    return web.json_response({"werte": t.get("werte") or [], "befehle": t.get("befehle") or [],
                              "dienste": d.get("dienste") or [], "gruppen": d.get("gruppen") or [],
                              "grenzwerte": d.get("grenzwerte") or [], "wartung": d.get("wartung") or []})


@routen.post("/api/vorschau")
async def vorschau(anfrage: web.Request) -> web.Response:
    d = await _daten(anfrage, "eintrag", "roh")
    return web.json_response(tabellen.vorschau(d["eintrag"], d["roh"]))


@routen.post("/api/tabellen/{liste}")
async def tabelle_aendern(anfrage: web.Request) -> web.Response:
    """{'eintrag': {...} oder null zum Löschen, 'alt': Schlüssel des bisherigen Eintrags}"""
    z, d, liste = anfrage.app[Z], await _daten(anfrage, "eintrag"), anfrage.match_info["liste"]
    if liste not in tabellen.SCHLUESSEL:
        raise Meldung("Diese Tabelle gibt es nicht.", 404)
    eintrag, alt = d["eintrag"], d.get("alt")
    if eintrag is None and alt is None or eintrag is not None and not isinstance(eintrag, dict):
        raise Meldung("Ungültiger Eintrag", 400)
    pfad = {"muster": tabellen.DATENPUNKTE, "werte": tabellen.TOPICS, "befehle": tabellen.TOPICS, "datenpunkte": tabellen.DATENPUNKTE,
            "szenen": tabellen.SZENEN}.get(liste, tabellen.DIENSTE)
    if liste == "datenpunkte" and eintrag is None and (
            drin := [s.get("titel") or n for n, s in (await _punkte_und_szenen(z))[1].items() if alt in [m["punkt"] for m in s["punkte"]]]):
        raise Meldung(f"Der Datenpunkt gehört noch zu: {', '.join(drin)}", 400)
    if liste == "szenen" and eintrag is not None and alt is None:
        await _pruefe_szenenname(z, eintrag.get("name"))
    try:
        text = tabellen.setze(await z.repo.datei("main", pfad) or tabellen.LEER.get(pfad), liste, eintrag, alt)
    except KeyError:
        raise Meldung("Diesen Eintrag gibt es nicht mehr.") from None
    neu: dict[str, str | None] = {pfad: text}
    name = alt if eintrag is None else eintrag.get(tabellen.SCHLUESSEL[liste])
    umbenannt = None
    if liste in ARTEN and alt is not None and (eintrag is None or name != alt):
        umbenannt = _wachpfad(liste, alt), None if eintrag is None else _wachpfad(liste, name)
        for datei in (tabellen.DIENSTE, tabellen.TOPICS):
            if verweise := tabellen.ersetze_verweise(text if datei == pfad else await z.repo.datei("main", datei), *umbenannt):
                neu[datei] = verweise
    if pfad in tabellen.LEER:
        punkte, szenen = await _punkte_und_szenen(z, {pfad: text})
        if liste == "szenen" and eintrag and (heikel := haus.unbestaetigt(szenen[eintrag["name"]], punkte)):
            titel = ", ".join(punkte[n].get("titel") or n for n in heikel)
            raise Meldung(f"Bitte ausdrücklich bestätigen, dass die Szene auch das schaltet: {titel}", 400, heikel=heikel)
    else:
        _pruefe_tabelle(pfad, neu[pfad] or "")
    verb = "gelöscht" if eintrag is None else "geändert" if alt else "hinzugefügt"
    antwort = await z.aendere(neu, f"{'Szene ' if liste == 'szenen' else ''}{name} {verb}")
    if liste == "szenen" and eintrag is None and antwort["ok"]:
        await _vergiss_szenen(z, [str(alt)])
    if umbenannt and antwort["ok"]:
        z.ruhe.benenne_um(*umbenannt)
    return web.json_response(antwort)


async def _vergiss_szenen(z: Zentrale, namen: Iterable[str]) -> None:
    """Sonst behält der Broker den Zustand einer Szene, die es nicht mehr gibt."""
    if z.beobachter.verbunden and not z.einstellungen["mqtt"]["nur_lesen"]:
        for name in namen:
            for ende in ("", "/vorher"):
                await z.beobachter.sende(f"haus/szene/{name}{ende}", "", True)


def _wachpfad(liste: str, name: Any) -> str:
    return f"{ARTEN[liste]}/{str(name).removeprefix(haus.PREFIX)}"


def _pruefe_tabelle(pfad: str, text: str) -> None:
    """Verständliche Meldung sofort, statt erst im Test."""
    with tempfile.NamedTemporaryFile("w", suffix=".yml", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        (haus.dienste if pfad == tabellen.DIENSTE else haus.topics)(Path(f.name))


# ---- Datenpunkte und Szenen ----

async def _punkte_und_szenen(z: Zentrale, neu: Mapping[str, str | None] | None = None) -> tuple[dp.Punkte, dict[str, dict[str, Any]]]:
    """({Name: Datenpunkt}, {Name: Szene}), zusammen geprüft. neu: {Pfad: Text}, der noch nicht gespeichert ist"""
    with tempfile.TemporaryDirectory() as ordner:
        dateien = {}
        for pfad in tabellen.LEER:
            dateien[pfad] = Path(ordner) / Path(pfad).name
            text = (neu or {}).get(pfad) or await z.repo.datei("main", pfad)
            dateien[pfad].write_text(text or tabellen.LEER[pfad], "utf-8")
        punkte = haus.datenpunkte(dateien[tabellen.DATENPUNKTE])
        return punkte, haus.szenen(punkte, dateien[tabellen.SZENEN])


async def _pruefe_szenenname(z: Zentrale, name: Any) -> None:
    """Ein Skript aus der Vorlage Szene kann dasselbe Topic benutzen."""
    if not isinstance(name, str) or not name:
        raise Meldung("Bitte einen Namen eintragen.", 400)
    for pfad in await z.repo.dateien("main", "skripte/regeln"):
        if pfad.endswith(".py") and re.search(rf"haus/szene/{re.escape(name)}(?![a-z0-9_])", await z.repo.datei("main", pfad) or ""):
            raise Meldung(f"haus/szene/{name} benutzt schon das Skript {Path(pfad).name}. Bitte einen anderen Namen wählen.", 400)


@routen.get("/api/szenen")
async def zeige_szenen(anfrage: web.Request) -> web.Response:
    z = anfrage.app[Z]
    punkte, szenen = await _punkte_und_szenen(z)
    werte = z.beobachter.punktwerte.werte
    liste = []
    for s in szenen.values():
        soll, offen = dp.wirksam(punkte, {m["punkt"]: m["wert"] for m in s["punkte"]}), haus.unbestaetigt(s, punkte)
        stand = []
        for m in s["punkte"]:
            e, ist = punkte[m["punkt"]], werte.get(m["punkt"], (None,))[0]
            stand.append({**m, "titel": e.get("titel") or e["name"], "ist": ist, "einheit": e.get("einheit"), "zaehlt": m["punkt"] in soll,
                          "stimmt": dp.stimmt(e, ist, m["wert"]), "offen": m["punkt"] in offen})
        liste.append({**s, "punkte": stand, "aktiv": all(p["stimmt"] for p in stand if p["zaehlt"])})
    alle = [{**e, "heikel": dp.ist_heikel(e), "geraeteart": dp.geraeteart(e, punkte), "wert": werte.get(n, (None, None))[0],
             "zeit": werte.get(n, (None, None))[1]} for n, e in punkte.items()]
    return web.json_response({"szenen": liste, "datenpunkte": alle, "muster": await _muster(z)})


async def _muster(z: Zentrale) -> list[dict[str, Any]]:
    return tabellen.lies(await z.repo.datei("main", tabellen.DATENPUNKTE)).get("muster") or []


@routen.post("/api/szenen/{name}/schalten")
async def schalte_szene(anfrage: web.Request) -> web.Response:
    z, d, name = anfrage.app[Z], await _daten(anfrage, "an"), anfrage.match_info["name"]
    if name not in (await _punkte_und_szenen(z))[1]:
        raise Meldung("Diese Szene gibt es nicht.", 404)
    if z.einstellungen["mqtt"]["nur_lesen"]:
        raise Meldung("In den Einstellungen ist „Nur zuhören“ eingeschaltet.")
    if z.motor.zustand != "läuft":
        raise Meldung("Die Skripte starten gerade. Bitte gleich noch einmal versuchen.")
    await z.beobachter.sende(f"haus/szene/{name}/set", "ON" if d["an"] else "OFF")
    return web.json_response({"ok": True})


@routen.get("/api/datenpunkte/vorschlaege")
async def zeige_vorschlaege(anfrage: web.Request) -> web.Response:
    z = anfrage.app[Z]
    punkte, _ = await _punkte_und_szenen(z)
    t = tabellen.lies(await z.repo.datei("main", tabellen.TOPICS))
    topics = _texte(z)
    gefunden = vorschlaege.finde(topics, punkte, t.get("werte") or [], t.get("befehle") or [], await _muster(z),
                                 z.motor.erkannt)
    return web.json_response(_mit_wert(gefunden, topics))


@routen.post("/api/datenpunkte/aus_topic")
async def zeige_aus_topic(anfrage: web.Request) -> web.Response:
    """Welches Gerät steckt hinter diesem Topic, und welche Regel träfe auch die gleichartigen? Gespeichert wird nichts."""
    z, d = anfrage.app[Z], await _daten(anfrage, "topic")
    if not isinstance(d["topic"], str):
        raise Meldung("Ungültige Anfrage", 400)
    punkte, _ = await _punkte_und_szenen(z)
    t, regeln, topics = tabellen.lies(await z.repo.datei("main", tabellen.TOPICS)), await _muster(z), _texte(z)
    if d.get("auch_bestaetigte"):       # für eine Regel zählt auch, was einzeln schon bestätigt ist
        punkte = {}
    da, neu = vorschlaege.aus_topic(d["topic"], topics, punkte, t.get("werte") or [], t.get("befehle") or [], regeln, z.motor.erkannt)
    if not da and not neu:
        raise Meldung("Aus diesem Topic lässt sich kein Gerät ableiten. Bei einem Befehl fehlt vielleicht noch das Topic, das den "
                      "Zustand meldet.", 404)
    regel = vorschlaege.regel_aus(neu[0], topics, regeln) if len(neu) == 1 else None
    return web.json_response({"da": da, "neu": _mit_wert(neu, topics), "regel": regel})


def _texte(z: Zentrale) -> dict[str, str]:
    return {n: x["wert"] for n in list(z.beobachter.topics) if (x := z.beobachter.eintrag(n)) and not x["binaer"]}


def _mit_wert(gefunden: list[dict[str, Any]], topics: dict[str, str]) -> list[dict[str, Any]]:
    for v in gefunden:
        for topic, _ in dp.quellen(v["eintrag"]):
            if v.get("wert") is None and topic in topics:
                v["wert"] = dp.lies(v["eintrag"], topic, tabellen.wie_habapp(topics[topic]))
    return gefunden


@routen.post("/api/datenpunkte/muster/vorschau")
async def zeige_muster(anfrage: web.Request) -> web.Response:
    """Welche Geräte trifft diese Regel gerade? Gespeichert wird nichts."""
    z, d = anfrage.app[Z], await _daten(anfrage, "eintrag")
    text = tabellen.setze(tabellen.LEER[tabellen.DATENPUNKTE], "muster", d["eintrag"])
    try:
        await _punkte_und_szenen(z, {tabellen.DATENPUNKTE: text, tabellen.SZENEN: tabellen.LEER[tabellen.SZENEN]})
    except TabellenFehler as fehler:       # beim Tippen normal, die Oberfläche zeigt ihn am Feld
        return web.json_response({"treffer": 0, "neu": [], "fehler": str(fehler), "feld": fehler.feld})
    topics, punkte = _texte(z), (await _punkte_und_szenen(z))[0]
    alle, neu = (_mit_wert(vorschlaege.nur_muster(topics, p, d["eintrag"]), topics) for p in ({}, punkte))
    return web.json_response({"treffer": len(alle), "neu": neu, "vorschlag": vorschlaege.passend(d["eintrag"], topics),
                              "aehnlich": [] if alle else vorschlaege.aehnliche(d["eintrag"]["lesen"], topics)[:8]})


@routen.post("/api/datenpunkte")
async def nimm_datenpunkte(anfrage: web.Request) -> web.Response:
    """Übernimmt mehrere bestätigte Vorschläge in einer Version."""
    z, d = anfrage.app[Z], await _daten(anfrage, "eintraege")
    regel = d.get("muster")
    if not isinstance(d["eintraege"], list) or not all(isinstance(e, dict) for e in d["eintraege"]) or not isinstance(regel, dict | None):
        raise Meldung("Ungültige Anfrage", 400)
    if not d["eintraege"] and not regel:
        raise Meldung("Bitte mindestens einen Datenpunkt auswählen.", 400)
    text = await z.repo.datei("main", tabellen.DATENPUNKTE) or tabellen.LEER[tabellen.DATENPUNKTE]
    for e in d["eintraege"]:
        text = tabellen.setze(text, "datenpunkte", e)
    if regel:
        try:
            text = tabellen.setze(text, "muster", regel, d.get("alt"))
        except KeyError:
            raise Meldung("Diese Regel gibt es nicht mehr.") from None
    await _punkte_und_szenen(z, {tabellen.DATENPUNKTE: text})
    was = [f"Regel {regel['name']}"] if regel else []
    if n := len(d["eintraege"]):
        was.append(f"{n} Datenpunkte" if n > 1 else d["eintraege"][0]["name"])
    return web.json_response(await z.aendere({tabellen.DATENPUNKTE: text}, f"{' und '.join(was)} gespeichert"))


# ---- Versionen ----

def _sha(anfrage: web.Request) -> str:
    sha = anfrage.match_info["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise Meldung("Diese Version gibt es nicht.", 404)
    return sha


@routen.get("/api/versionen")
async def versionen(anfrage: web.Request) -> web.Response:
    ab = max(0, int(anfrage.query.get("ab", 0)))
    return web.json_response(await anfrage.app[Z].repo.verlauf(anfrage.app[Z].programm, 30, ab))


@routen.get("/api/versionen/{sha}")
async def version(anfrage: web.Request) -> web.Response:
    text = await anfrage.app[Z].repo.unterschied(_sha(anfrage))
    return web.json_response({"unterschied": text[:400_000], "gekuerzt": len(text) > 400_000})


@routen.post("/api/versionen/{sha}/herstellen")
async def herstellen(anfrage: web.Request) -> web.Response:
    return web.json_response(await anfrage.app[Z].stelle_her(_sha(anfrage)))


# ---- Verlauf von Skripten und Tabellen ----

def _bereiche(pfade: Collection[str]) -> list[str]:
    """Wie die Oberfläche nennt, was sich geändert hat: ['Skripte', 'Szenen']"""
    return list(dict.fromkeys(tabellen.TITEL.get(Path(p).name, Path(p).name) if p.startswith("skripte/tabellen/") else "Skripte"
                              for p in pfade))


@routen.get("/api/aenderungen")
async def aenderungen(anfrage: web.Request) -> web.Response:
    ab = max(0, int(anfrage.query.get("ab", 0)))
    return web.json_response([{**e, "bereiche": _bereiche(e["dateien"])} for e in await anfrage.app[Z].repo.aenderungen(30, ab)])


@routen.get("/api/aenderungen/{sha}")
async def aenderung(anfrage: web.Request) -> web.Response:
    text = await anfrage.app[Z].repo.unterschied(_sha(anfrage), "skripte")
    return web.json_response({"unterschied": text[:400_000], "gekuerzt": len(text) > 400_000})


@routen.post("/api/aenderungen/{sha}/herstellen")
async def aenderung_herstellen(anfrage: web.Request) -> web.Response:
    """Bringt nur die Dateien auf den damaligen Stand, die diese Änderung betraf, ein Skript immer mit seinem Test und Ordner."""
    z, sha = anfrage.app[Z], _sha(anfrage)
    pfade = await z.repo.geaenderte_skripte(sha) if await z.repo.ist_vorfahre(sha, await z.repo.eigenes()) else []
    if not pfade:
        raise Meldung("Diese Änderung gibt es nicht.", 404)
    damals, jetzt = await z.repo.dateien(sha, "skripte"), await z.repo.dateien("main", "skripte")
    betroffen = {p for p in pfade if p.startswith("skripte/tabellen/")}
    for name in {Path(p).name.removeprefix("test_" if p.startswith("skripte/tests/") else "") for p in {*pfade} - betroffen}:
        betroffen |= {p for p in (*damals, *jetzt)
                      if p == f"skripte/tests/test_{name}" or p.startswith(ordner.WURZEL) and Path(p).name == name}
    neu = {p: await z.repo.datei(sha, p) if p in damals else None for p in betroffen}
    for pfad in {tabellen.TOPICS, tabellen.DIENSTE} & neu.keys():
        if (text := neu[pfad]) is not None:
            _pruefe_tabelle(pfad, text)
    weg = []
    if geraete := {p: neu[p] or tabellen.LEER[p] for p in tabellen.LEER if p in neu}:
        szenen = (await _punkte_und_szenen(z, geraete))[1]
        weg = [s["name"] for s in tabellen.lies(await z.repo.datei("main", tabellen.SZENEN)).get("szenen") or [] if s["name"] not in szenen]
    zeit = datetime.fromisoformat(await z.repo.git("log", "-1", "--format=%aI", sha)).astimezone()
    skripte = sorted({Path(p).name for p in neu if p.startswith(ordner.WURZEL)})
    namen = ", ".join([*skripte, *(b for b in _bereiche(pfade) if b != "Skripte" or not skripte)])
    antwort = await z.aendere(neu, f"{namen} zurück auf den Stand vom {zeit:%d.%m.%Y, %H:%M}", {p: jetzt.get(p) for p in neu})
    if antwort["ok"]:
        await _vergiss_szenen(z, weg)
    return web.json_response(antwort)


# ---- Abgleich ----

@routen.post("/api/abgleich")
async def abgleich(anfrage: web.Request) -> web.Response:
    z, d = anfrage.app[Z], await _daten(anfrage)
    if d.get("server") not in (None, *SERVER) or d.get("bevorzugt") not in (None, "eigen", "fremd"):
        raise Meldung("Ungültige Anfrage", 400)
    await z.gleiche_ab(d.get("server"), jetzt=True, bevorzugt=d.get("bevorzugt"))
    return web.json_response({"ok": True})


@routen.get("/api/abgleich/{server}")
async def abgleich_details(anfrage: web.Request) -> web.Response:
    return web.json_response(anfrage.app[Z].server.get(anfrage.match_info["server"], {}).get("pruefung"))


# ---- Einstellungen ----

async def _teste(z: Zentrale, schluessel: str, name: str, pruefung: Callable[[Schritt], Awaitable[str | None]],
                 *geheim: str | None) -> dict[str, Any] | None:
    """Bricht mit dem Ablauf ab, wenn die Verbindung nicht geht. Gespeichert wird also nur, was geprüft ist."""
    test = await z.tests.laufe(schluessel, name, pruefung, *geheim)
    if test["grund"]:
        raise Meldung(test["grund"], 400, test=test)
    return test


def _influx_ohne_schluessel(i: dict[str, Any]) -> dict[str, Any]:
    return {**{k: v for k, v in i.items() if k != "token"}, "hat_token": bool(i["token"])}


def _feiertage(land: str) -> dict[str, Any]:
    return {"land": land, "laender": kalender.LAENDER,
            "naechste": [{"tag": t.isoformat(), "name": n} for t, n in kalender.naechste(land, date.today(), 12)]}


@routen.get("/api/einstellungen")
async def einstellungen(anfrage: web.Request) -> web.Response:
    e = anfrage.app[Z].einstellungen
    return web.json_response({
        "mqtt": {**{k: v for k, v in e["mqtt"].items() if k != "passwort"}, "hat_passwort": bool(e["mqtt"]["passwort"])},
        "git": {k: {"url": g["url"], "hat_token": bool(g["token"])} for k, g in e["git"].items()},
        "influx": _influx_ohne_schluessel(e["influx"]),
        "influx_weitere": {n: _influx_ohne_schluessel(i) for n, i in e["influx_weitere"].items()},
        "feiertage": _feiertage(e["feiertage"]["land"]),
        "ki": {"modell": e["ki"]["modell"], "hat_token": bool(e["ki"]["token"]), "modelle": ki.MODELLE},
        "neustart": e["neustart"], "update": e["update"], "benachrichtigung": e["benachrichtigung"],
        "email": {**{k: v for k, v in e["email"].items() if k != "passwort"}, "hat_passwort": bool(e["email"]["passwort"])},
        "signal": e["signal"], "tests": anfrage.app[Z].tests.letzte,
        "zustellungen": anfrage.app[Z].benachrichtiger.zustellungen})


def _mqtt_eingabe(z: Zentrale, d: dict[str, Any]) -> dict[str, Any]:
    try:
        port = int(d.get("port") or 1883)
    except (TypeError, ValueError):
        port = 0
    if not 0 < port < 65536:
        raise Meldung("Der Port ist eine Zahl zwischen 1 und 65535.", 400)
    host = str(d.get("host", "")).strip()
    if "/" in host or " " in host:
        raise Meldung("Beim Broker nur Name oder IP-Adresse eintragen, ohne mqtt://", 400)
    alt = z.einstellungen["mqtt"]
    # Das gespeicherte Passwort geht nur an den Broker, für den es eingegeben wurde
    passwort = d.get("passwort")
    if passwort is None:
        passwort = alt["passwort"] if host == alt["host"] else ""
    return {"host": host, "port": port, "nutzer": str(d.get("nutzer", "")).strip(), "passwort": str(passwort),
            "tls": bool(d.get("tls")), "ungeprueft": bool(d.get("ungeprueft")), "nur_lesen": bool(d.get("nur_lesen"))}


@routen.post("/api/einstellungen/mqtt")
async def setze_mqtt(anfrage: web.Request) -> web.Response:
    z, d = anfrage.app[Z], await _daten(anfrage, "host")
    neu = _mqtt_eingabe(z, d)
    if neu["host"]:
        test = await _teste(z, "mqtt", "MQTT-Broker", lambda schritt: mqtt.teste(neu, schritt), neu["passwort"])
    else:
        test = None
        z.tests.vergiss("mqtt")
    z.einstellungen.daten["mqtt"] = neu
    z.einstellungen.sichern()
    await z.beobachter.starte()
    await z.starte_skripte()
    return web.json_response({"ok": True, "test": test})


@routen.post("/api/einstellungen/git/{server}")
async def setze_git(anfrage: web.Request) -> web.Response:
    z, d, kennung = anfrage.app[Z], await _daten(anfrage, "url"), anfrage.match_info["server"]
    if kennung not in SERVER:
        raise Meldung("Diesen Server gibt es nicht.", 404)
    url, alt = str(d["url"]).strip().rstrip("/"), z.einstellungen["git"][kennung]
    if url:
        if not re.fullmatch(r"https?://[^\s/@]+/[^\s@]+/[^\s@/]+", url):
            raise Meldung("Bitte die HTTPS-Adresse des Repositorys eintragen, zum Beispiel "
                          "https://github.com/name/skripte", 400)
        if kennung == "github" and not url.startswith("https://github.com/"):
            raise Meldung("Eine GitHub-Adresse beginnt mit https://github.com/", 400)
        if not url.endswith(".git"):
            url += ".git"
        if url.lower() == QUELLE.lower():
            raise Meldung("Dort liegt RUSH selbst, öffentlich lesbar. Neue Versionen kommen schon automatisch von dort. "
                          "Für deine Skripte bitte ein eigenes, privates Repository eintragen.", 400)
    # Ein gespeicherter Schlüssel geht nie an eine andere Adresse
    token = d.get("token") if d.get("token") is not None else (alt["token"] if url == alt["url"] else "")
    token = str(token).strip()

    async def pruefung(schritt: Schritt) -> str | None:
        await loese_auf(URL(url).host, URL(url).port, schritt)
        try:
            zweige = [z.split("refs/heads/")[-1] for z in (
                await z.repo.git("ls-remote", "--heads", url, token=token, zeitlimit=20)).splitlines()]
        except GitFehler as fehler:
            schritt(f"Git meldet: {' '.join(str(fehler).split())[:500]}", False)
            return git_klartext(str(fehler))
        schritt(f"{'Mit' if token else 'Ohne'} Schlüssel gelesen: " + (
            f"Zweige {', '.join(zweige[:5])}" if zweige else "das Repository ist noch leer"))
        schritt("Ob der Schlüssel dort auch schreiben darf, zeigt der Abgleich, der jetzt beginnt")
        return None
    if url:
        test = await _teste(z, f"git/{kennung}", SERVER[kennung], pruefung, token)
    else:
        test = None
        z.tests.vergiss(f"git/{kennung}")
    z.einstellungen["git"][kennung] = {"url": url, "token": token if url else ""}
    z.einstellungen.sichern()
    z.server.pop(kennung, None)
    try:
        await z.repo.git("update-ref", "-d", f"refs/server/{kennung}")
    except GitFehler:
        pass
    z.stosse_abgleich_an()
    return web.json_response({"ok": True, "test": test})


@routen.post("/api/einstellungen/neustart")
async def setze_neustart(anfrage: web.Request) -> web.Response:
    z, d = anfrage.app[Z], await _daten(anfrage, "an", "url", "container")
    alt = z.einstellungen["neustart"]
    neu = {**alt, "an": bool(d["an"]), "url": str(d["url"]).strip().rstrip("/"),
           "container": str(d["container"]).strip()}
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", neu["container"]):
        raise Meldung("Bitte den Namen des Broker-Containers eintragen.", 400)
    if neu["url"] and not re.fullmatch(r"https?://[^\s/@]+(/[^\s@]*)?", neu["url"]):
        raise Meldung("Die Adresse hat die Form http://name:5001", 400)
    test = None
    if neu["an"]:
        if not neu["url"]:
            raise Meldung("Bitte die Adresse des Helfers eintragen.", 400)

        async def pruefung(schritt: Schritt) -> str | None:
            await loese_auf(URL(neu["url"]).host, URL(neu["url"]).port, schritt)
            if fehler := await rufe(neu):
                return fehler
            schritt("Der Helfer antwortet, nimmt den Schlüssel an und findet seinen Container. Neu gestartet wurde nichts")
            return None
        test = await _teste(z, "neustart", "Neustart des Brokers", pruefung, neu["schluessel"])
    z.einstellungen.daten["neustart"] = neu
    z.einstellungen.sichern()
    return web.json_response({"ok": True, "test": test})


@routen.post("/api/einstellungen/feiertage")
async def setze_feiertage(anfrage: web.Request) -> web.Response:
    z, d = anfrage.app[Z], await _daten(anfrage, "land")
    if d["land"] not in ("", *kalender.LAENDER):
        raise Meldung("Dieses Bundesland gibt es nicht.", 400)
    if d["land"] != z.einstellungen["feiertage"]["land"]:
        z.einstellungen.daten["feiertage"] = {"land": d["land"]}
        z.einstellungen.sichern()
        await z.starte_skripte()          # die Zeitpläne sind schon berechnet
    return web.json_response({"ok": True})


@routen.post("/api/einstellungen/influx")
async def setze_influx(anfrage: web.Request) -> web.Response:
    z, d = anfrage.app[Z], await _daten(anfrage, "url", "org", "bucket")
    leer, weitere = dict.fromkeys(("url", "org", "bucket", "token"), ""), z.einstellungen["influx_weitere"]
    name = str(d.get("name") or "").strip()          # leer ist das erste Ziel, das Skripte ohne Angabe benutzen
    if name and not re.fullmatch(r"[a-z0-9_-]{1,30}", name):
        raise Meldung("Der Name besteht aus Kleinbuchstaben, Ziffern, - und _.", 400)
    if d.get("neu") and name in weitere:
        raise Meldung("Diesen Namen gibt es schon.", 400)
    alt = weitere.get(name, leer) if name else z.einstellungen["influx"]
    neu = {k: str(d[k]).strip() for k in ("url", "org", "bucket")}
    neu["url"] = neu["url"].rstrip("/")
    # Ein gespeicherter Schlüssel geht nie an eine andere Adresse
    neu["token"] = str(d["token"]).strip() if d.get("token") else alt["token"] if neu["url"] == alt["url"] else ""
    if not neu["url"]:
        neu, test = leer, None
        z.tests.vergiss(f"influx/{name}")
    else:
        if not re.fullmatch(r"https?://[^\s/@?#]+(/[^\s@?#]*)?", neu["url"]):
            raise Meldung("Die Adresse hat die Form http://name:8086", 400)
        if not neu["org"] or not neu["bucket"] or not neu["token"]:
            raise Meldung("Bitte Organisation, Bucket und Schlüssel eintragen.", 400)
        if not neu["token"].isascii():
            raise Meldung("Der Schlüssel enthält ungültige Zeichen.", 400)

        async def pruefung(schritt: Schritt) -> str | None:
            await loese_auf(URL(neu["url"]).host, URL(neu["url"]).port, schritt)
            if fassung := await asyncio.to_thread(influx.fassung, neu["url"]):
                schritt(f"InfluxDB {fassung} antwortet")
            if fehler := await asyncio.to_thread(influx.teste, neu):
                return fehler
            schritt(f"Der Schlüssel darf in Organisation {neu['org']}, Bucket {neu['bucket']} schreiben. "
                    "Geschrieben wurde beim Test nichts")
            return None
        test = await _teste(z, f"influx/{name}", f"InfluxDB {name}".strip(), pruefung, neu["token"])
    if not name:
        z.einstellungen.daten["influx"] = neu
    elif neu["url"]:
        weitere[name] = neu
    else:
        weitere.pop(name, None)
    z.einstellungen.sichern()
    await z.starte_skripte()
    return web.json_response({"ok": True, "test": test})


@routen.post("/api/einstellungen/ki")
async def setze_ki(anfrage: web.Request) -> web.Response:
    z, d = anfrage.app[Z], await _daten(anfrage, "modell")
    alt = z.einstellungen["ki"]
    if d["modell"] not in ki.MODELLE:
        raise Meldung("Dieses Modell gibt es nicht.", 400)
    token = alt["token"] if d.get("token") is None else str(d["token"]).strip()
    if token and not re.fullmatch(r"[\x21-\x7e]+", token):
        raise Meldung("Der Schlüssel enthält ungültige Zeichen.", 400)
    if token:
        async def pruefung(schritt: Schritt) -> str | None:
            if fehler := await ki.teste(token, d["modell"]):
                return fehler
            schritt(f"Der Schlüssel gilt, {ki.MODELLE[d['modell']]} ist erreichbar. Verschickt wurde nur der Name des Modells")
            return None
        test = await _teste(z, "ki", "KI-Hilfe", pruefung, token)
    elif d.get("token") is None:
        raise Meldung("Bitte den Schlüssel eintragen.", 400)
    else:
        test = None
        z.tests.vergiss("ki")
    z.einstellungen.daten["ki"] = {"token": token, "modell": d["modell"]}
    z.einstellungen.sichern()
    return web.json_response({"ok": True, "test": test})


@routen.post("/api/einstellungen/benachrichtigung")
async def setze_benachrichtigung(anfrage: web.Request) -> web.Response:
    z, d = anfrage.app[Z], await _daten(anfrage, "behoben", "praefix")
    e = z.einstellungen["benachrichtigung"]
    praefix, um = " ".join(str(d["praefix"]).split()), str(d.get("bericht_um", e["bericht_um"]))
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", um):
        raise Meldung("Die Uhrzeit hat die Form 08:00.", 400)
    if len(praefix) > 40:
        raise Meldung("Das Präfix hat höchstens 40 Zeichen.", 400)
    e.update(behoben=bool(d["behoben"]), praefix=praefix, bericht=bool(d.get("bericht", e["bericht"])), bericht_um=um)
    z.einstellungen.sichern()
    return web.json_response({"ok": True})


@routen.post("/api/einstellungen/bericht")
async def bericht_jetzt(anfrage: web.Request) -> web.Response:
    b = anfrage.app[Z].benachrichtiger
    if not b.aktive():
        raise Meldung("Bitte zuerst E-Mail oder Signal einrichten.", 400)
    if not await b.bericht_jetzt():
        raise Meldung(next(filter(None, b.fehler.values()), "Der Bericht ging nicht hinaus."), 400)
    return web.json_response({"ok": True})


@routen.post("/api/einstellungen/benachrichtigung/{kanal}")
async def setze_kanal(anfrage: web.Request) -> web.Response:
    """Speichert einen Kanal erst, wenn eine Testnachricht darüber hinausging. Ausschalten geht immer."""
    z, d, kennung = anfrage.app[Z], await _daten(anfrage, "an"), anfrage.match_info["kanal"]
    if kennung not in kanaele.KANAELE:
        raise Meldung("Diesen Weg gibt es nicht.", 404)
    kanal, alt = kanaele.KANAELE[kennung], z.einstellungen[kennung]
    zustellung = None
    if not d["an"]:
        neu = {**alt, "an": False}
    else:
        try:
            neu = {"an": True, **kanal.pruefe(d, alt)}
        except kanaele.KanalFehler as fehler:
            raise Meldung(str(fehler), 400) from None
        betreff = mit_praefix(z.einstellungen["benachrichtigung"]["praefix"], "Testnachricht")
        zustellung = await z.benachrichtiger.stelle_zu(kennung, neu, betreff, "Das hat geklappt. Ab jetzt meldet sich RUSH "
                                                       "hier, wenn etwas deine Aufmerksamkeit braucht.\n")
        if zustellung["grund"]:
            z.benachrichtiger.vergiss_fehler(kennung)      # es gelten weiter die bisherigen Einstellungen
            raise Meldung(zustellung["grund"], 400, test=zustellung)
        # Der Browser nennt die Adresse, unter der RUSH erreichbar ist. Sie kommt als Link in die Nachrichten.
        if re.fullmatch(r"https?://[A-Za-z0-9.:\[\]-]+", herkunft := anfrage.headers.get("Origin", "")):
            z.einstellungen["benachrichtigung"]["adresse"] = herkunft
    z.einstellungen.daten[kennung] = neu
    z.einstellungen.sichern()
    z.benachrichtiger.vergiss_fehler(kennung)
    z.melde(f"Benachrichtigung per {kanal.name} {'eingeschaltet' if d['an'] else 'ausgeschaltet'}")
    return web.json_response({"ok": True, "test": zustellung})


@routen.post("/api/einstellungen/update")
async def setze_update(anfrage: web.Request) -> web.Response:
    z, d = anfrage.app[Z], await _daten(anfrage, "an", "minuten")
    if not isinstance(d["minuten"], int) or not 1 <= d["minuten"] <= 1440:
        raise Meldung("Der Abstand liegt zwischen 1 und 1440 Minuten.", 400)
    z.einstellungen.daten["update"] = {"an": bool(d["an"]), "minuten": d["minuten"]}
    z.einstellungen.sichern()
    z.stosse_abgleich_an()
    return web.json_response({"ok": True})


@routen.post("/api/einstellungen/passwort")
async def setze_passwort(anfrage: web.Request) -> web.Response:
    z, d = anfrage.app[Z], await _daten(anfrage, "alt", "neu")
    _bremse(anfrage.app)
    if not await asyncio.to_thread(passwort_stimmt, str(d["alt"]), z.einstellungen["passwort"]):
        anfrage.app[VERSUCHE].append(time.time())
        raise Meldung("Das bisherige Passwort stimmt nicht.", 403)
    if len(str(d["neu"])) < 8:
        raise Meldung("Das Passwort braucht mindestens 8 Zeichen.", 400)
    z.einstellungen.daten["passwort"] = passwort_hash(str(d["neu"]))
    z.einstellungen.daten["geheim"] = secrets.token_hex(32)     # meldet alle anderen Geräte ab
    z.einstellungen.sichern()
    return _mit_cookie(anfrage, {"ok": True})


@routen.get("/")
async def start(_anfrage: web.Request) -> web.FileResponse:
    return web.FileResponse(STATIC / "index.html")


def baue(zentrale: Zentrale) -> web.Application:
    app = web.Application(middlewares=[waechter],  # type: ignore[list-item]  # aiohttp verlangt den Namen request statt anfrage
                          client_max_size=4 * 1024 * 1024)
    app[Z], app[VERSUCHE] = zentrale, []
    app[CODE] = f"{secrets.randbelow(10**6):06d}"
    app.add_routes(routen)
    app.router.add_static("/static/", STATIC)
    return app


