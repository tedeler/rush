"""HTTP-Schnittstelle und Auslieferung der Oberfläche."""
import ast
import asyncio
import hashlib
import hmac
import re
import secrets
import time
from pathlib import Path

from aiohttp import web

from haus import influx
from haus.tabellen import TabellenFehler
from zentrale import baukasten, hochladen, laeufe, mqtt, tabellen
from zentrale.ablage import QUELLE, WURZEL, aktiv
from zentrale.ablauf import SERVER, Meldung, git_klartext
from zentrale.motor import SYSTEMREGEL
from zentrale.repo import GitFehler
from zentrale.waechter import rufe

STATIC = Path(__file__).with_name("static")
VORLAGEN = Path(__file__).with_name("vorlagen")
COOKIE, DAUER = "zentrale", 60 * 86400
ERLAUBT = re.compile(r"skripte/(regeln/[a-z][a-z0-9_]{0,60}\.py|tests/test_[a-z0-9_]{1,60}\.py|"
                     r"tabellen/(topics|dienste)\.yml)")
OFFEN = {"/api/gesund", "/api/sitzung", "/api/einrichten", "/api/anmelden"}
Z = web.AppKey("zentrale", object)
CODE = web.AppKey("code", str)
VERSUCHE = web.AppKey("versuche", list)
routen = web.RouteTableDef()


# ---- Anmeldung ----

def passwort_hash(passwort, salz=None):
    salz = salz or secrets.token_hex(16)
    return f"{salz}:{hashlib.scrypt(passwort.encode(), salt=bytes.fromhex(salz), n=2**14, r=8, p=1).hex()}"


def passwort_stimmt(passwort, gespeichert):
    return hmac.compare_digest(passwort_hash(passwort, gespeichert.split(":")[0]), gespeichert)


def _unterschrift(z, ablauf):
    return hmac.new(z.einstellungen["geheim"].encode(), str(ablauf).encode(), "sha256").hexdigest()


def angemeldet(anfrage):
    ablauf, _, unterschrift = anfrage.cookies.get(COOKIE, "").partition(".")
    return ablauf.isdecimal() and int(ablauf) > time.time() and hmac.compare_digest(
        unterschrift.encode(), _unterschrift(anfrage.app[Z], ablauf).encode())


def _mit_cookie(anfrage, daten):
    ablauf = int(time.time()) + DAUER
    antwort = web.json_response(daten)
    antwort.set_cookie(COOKIE, f"{ablauf}.{_unterschrift(anfrage.app[Z], ablauf)}", max_age=DAUER, httponly=True,
                       samesite="Strict", secure=anfrage.headers.get("X-Forwarded-Proto") == "https")
    return antwort


@web.middleware
async def waechter(anfrage, handler):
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
        antwort = web.json_response({"fehler": str(fehler)}, status=400)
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


async def _daten(anfrage, *pflicht):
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
async def gesund(anfrage):
    z = anfrage.app[Z]
    ok = "gruendlich" not in anfrage.query or z.motor.bereit.is_set()
    return web.json_response({"ok": ok}, status=200 if ok else 503)


@routen.get("/api/sitzung")
async def sitzung(anfrage):
    return web.json_response({"eingerichtet": bool(anfrage.app[Z].einstellungen["passwort"]),
                              "angemeldet": angemeldet(anfrage)})


def _bremse(app):
    """Höchstens 10 Fehlversuche in 5 Minuten."""
    app[VERSUCHE][:] = [t for t in app[VERSUCHE] if time.time() - t < 300]
    if len(app[VERSUCHE]) >= 10:
        raise Meldung("Zu viele Versuche. Bitte in fünf Minuten noch einmal.", 429)


@routen.post("/api/einrichten")
async def einrichten(anfrage):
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
async def anmelden(anfrage):
    z, d = anfrage.app[Z], await _daten(anfrage, "passwort")
    _bremse(anfrage.app)
    gespeichert = z.einstellungen["passwort"]
    if not gespeichert or not await asyncio.to_thread(passwort_stimmt, str(d["passwort"]), gespeichert):
        anfrage.app[VERSUCHE].append(time.time())
        raise Meldung("Das Passwort stimmt nicht.", 403)
    return _mit_cookie(anfrage, {"ok": True})


@routen.post("/api/abmelden")
async def abmelden(anfrage):
    antwort = web.json_response({"ok": True})
    antwort.del_cookie(COOKIE)
    return antwort


# ---- Übersicht ----

@routen.get("/api/status")
async def status(anfrage):
    z = anfrage.app[Z]
    meldungen = z.beobachter.ueberwachung()
    skripte = await _skripte(z)
    topics = tabellen.lies(await z.repo.datei("main", tabellen.TOPICS))
    dienste = tabellen.lies(await z.repo.datei("main", tabellen.DIENSTE))
    wache, b = [], z.beobachter

    def alarm(zustand, beginn, frist):
        return beginn + frist if b.verbunden and beginn and zustand != "gestört" else None

    for d in dienste.get("dienste") or []:
        wache.append({"art": "dienst", "name": d["name"], "ziel": d.get("http") or d.get("tcp"),
                      **(m := meldungen.get(f"dienst/{d['name']}", {"zustand": "unbekannt", "zeit": None}))})
        p, versuche = z.motor.dienste.get(d["name"]), d.get("fehlversuche", 3)
        if p:
            wache[-1].update(geprueft=p["zeit"], fehler=p["fehler"], fehlversuche=versuche, grund=p["grund"],
                             alarm_um=p["zeit"] + (versuche - p["fehler"]) * d.get("alle", 60)
                             if p["fehler"] and m["zustand"] != "gestört" else None)
    for g in dienste.get("gruppen") or []:
        wache.append({"art": "gruppe", "name": g["name"], "ziel": g["topic"], "stumm_nach": g["stumm_nach"],
                      "neustart": g.get("neustart", False),
                      **(m := z.waechter.stand.get(g["name"], {"zustand": "unbekannt", "zeit": None})),
                      "alarm_um": alarm(m["zustand"], max(b.gruppen.get(g["topic"]) or 0, b.verbunden_seit),
                                        g["stumm_nach"])})
    for e in topics.get("werte") or []:
        if "stumm_nach" in e:
            name = e["nach"].removeprefix("haus/")
            wache.append({"art": "geraet", "name": name, "ziel": e["von"], "stumm_nach": e["stumm_nach"],
                          **(m := meldungen.get(f"geraet/{name}", {"zustand": "unbekannt", "zeit": None})),
                          "alarm_um": alarm(m["zustand"], z.motor.geraete.get(name), e["stumm_nach"])})
    for w in wache:
        w.update(z.alarme.stand(f"{w['art']}/{w['name']}"))
    m = z.einstellungen["mqtt"]
    return web.json_response({
        "version": z.nummer, "sha": aktiv()["aktiv"], "lauf": WURZEL.name, "vorgang": z.vorgang,
        "startet_neu": z.neustart.is_set() or bool(aktiv().get("probe")),
        "motor": {"zustand": z.motor.zustand, "seit": z.motor.seit, "neustarts": z.motor.neustarts,
                  "systemfehler": z.motor.fehler.get(SYSTEMREGEL)},
        "mqtt": {"eingerichtet": bool(m["host"]), "host": m["host"], "verbunden": z.beobachter.verbunden,
                 "fehler": z.beobachter.fehler, "topics": len(z.beobachter.topics), "nur_lesen": m["nur_lesen"]},
        "influx": {"eingerichtet": bool(z.einstellungen["influx"]["url"]), **z.motor.influx.get("", {}),
                   "weitere": [{"name": n, **z.motor.influx.get(n, {})} for n in z.einstellungen["influx_weitere"]]},
        "jetzt": time.time(), "wache": wache, "skripte": skripte, "uebersetzt": len(topics.get("werte") or []),
        "server": {k: {"name": n, "eingerichtet": bool(z.einstellungen["git"][k]["url"]),
                       **{x: y for x, y in z.server.get(k, {}).items() if x != "pruefung"}}
                   for k, n in SERVER.items()},
        "neustart": {"an": z.einstellungen["neustart"]["an"], "letzter": z.waechter.neustart["letzter"],
                     "fehler": z.waechter.neustart["fehler"]},
        "quelle": z.quelle, "update": z.einstellungen["update"], "letzter_abgleich": z.letzter_abgleich,
        "image_neu_bauen": z.image_veraltet(), "protokoll": z.protokoll.nummer, "laeufe": z.laeufe.stand})


@routen.get("/api/protokoll")
async def protokoll(anfrage):
    ab = int(anfrage.query.get("ab", 0))
    return web.json_response([e for e in anfrage.app[Z].protokoll.zeilen if e["nr"] > ab])


def _laeufe(anfrage, grenze):
    q = anfrage.query
    vor = int(q["vor"]) if q.get("vor", "").isdigit() else 0
    return anfrage.app[Z].laeufe.liste(q.get("skript", ""), q.get("art", ""), q.get("suche", "").strip(), vor, grenze)


@routen.get("/api/laeufe")
async def zeige_laeufe(anfrage):
    q = anfrage.query
    return web.json_response({**_laeufe(anfrage, 100), "viele": [] if q.get("art") else
                              anfrage.app[Z].laeufe.zusammengefasst(q.get("skript", ""), q.get("suche", "").strip())})


@routen.get("/api/laeufe/text")
async def laeufe_als_text(anfrage):
    q, alle = anfrage.query, _laeufe(anfrage, 300)["laeufe"]
    if not q.get("art"):
        alle += [g for v in anfrage.app[Z].laeufe.zusammengefasst(q.get("skript", ""), q.get("suche", "").strip())
                 for g in v["gruppen"]]
        alle.sort(key=lambda lauf: -lauf["zeit"])
    return web.json_response({"text": laeufe.als_text(alle)})


@routen.post("/api/motor/neustart")
async def motor_neustart(anfrage):
    z = anfrage.app[Z]
    z.melde("Neustart der Skripte über die Oberfläche")
    await z.starte_skripte()
    return web.json_response({"ok": True})


# ---- Skripte ----

def _beschreibung(quelltext):
    try:
        text = ast.get_docstring(ast.parse(quelltext)) or ""
    except SyntaxError:
        text = ""
    titel, _, rest = text.partition("\n")
    return titel.strip().rstrip("."), " ".join(rest.split())


async def _skripte(z):
    dateien = await z.repo.dateien("main", "skripte")
    aus = set(tabellen.lies(await z.repo.datei("main", tabellen.AUS)) or [])
    liste = []
    for pfad, blob in dateien.items():
        if not pfad.startswith("skripte/regeln/") or not pfad.endswith(".py"):
            continue
        name = Path(pfad).name
        if (merker := _GELESEN.get(blob)) is None:
            merker = _GELESEN[blob] = _beschreibung(await z.repo.datei("main", pfad))
        fehler = z.motor.fehler.get(name)
        frisch = fehler and (name not in z.motor.geladen or time.time() - fehler["zeit"] < 3600)
        zustand = "aus" if name in aus else "fehler" if frisch else "läuft" if name in z.motor.geladen else "wartet"
        liste.append({"datei": name, "titel": merker[0] or name, "text": merker[1], "an": name not in aus,
                      "zustand": zustand, "fehler": fehler, "geladen": z.motor.geladen.get(name),
                      "zuletzt": z.laeufe.zuletzt.get(name),
                      "getestet": f"skripte/tests/test_{name}" in dateien})
    return sorted(liste, key=lambda s: s["titel"].lower())


_GELESEN = {}


def _pfad(text):
    if not isinstance(text, str) or not ERLAUBT.fullmatch(text):
        raise Meldung("Dateinamen bestehen aus Kleinbuchstaben, Ziffern und _ und beginnen mit einem Buchstaben.", 400)
    return text


@routen.get("/api/datei")
async def datei(anfrage):
    z, pfad = anfrage.app[Z], _pfad(anfrage.query.get("pfad"))
    dateien = await z.repo.dateien("main", "skripte")
    inhalt = await z.repo.datei("main", pfad) if pfad in dateien else None
    plan = baukasten.lies_plan(inhalt, Path(pfad).name) if inhalt and "/regeln/" in pfad else None
    return web.json_response({"pfad": pfad, "blob": dateien.get(pfad), "inhalt": inhalt, "plan": plan})


def _aenderungen(d):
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
async def pruefen(anfrage):
    inhalte, stand = _aenderungen(await _daten(anfrage, "aenderungen"))
    return web.json_response(await anfrage.app[Z].aendere(inhalte, "Entwurf", stand, nur_pruefen=True))


@routen.post("/api/speichern")
async def speichern(anfrage):
    d = await _daten(anfrage, "aenderungen")
    inhalte, stand = _aenderungen(d)
    namen = ", ".join(sorted(Path(p).name for p in inhalte if "/tests/" not in p) or
                      sorted(Path(p).name for p in inhalte))
    verb = "gelöscht" if all(i is None for i in inhalte.values()) else \
        "angelegt" if all(b is None for b in stand.values()) else "geändert"
    nachricht = " ".join(str(d.get("nachricht") or "").split())[:200] or f"{namen} {verb}"
    return web.json_response(await anfrage.app[Z].aendere(inhalte, nachricht, stand))


@routen.post("/api/hochladen")
async def lade_hoch(anfrage):
    """Sagt, was aus einer Datei oder einem Zip-Archiv würde. Gespeichert wird erst mit /api/speichern."""
    z, name = anfrage.app[Z], Path(anfrage.query.get("name", "")).name
    ergebnis = await asyncio.to_thread(hochladen.lies, name, await anfrage.read())
    vorhanden = await z.repo.dateien("main", "skripte")
    dateien = []
    for pfad, inhalt in sorted(ergebnis["dateien"].items()):
        alt = await z.repo.datei("main", pfad) if pfad in vorhanden else None
        inhalt = inhalt.replace("\r\n", "\n").rstrip() + "\n"
        dateien.append({"pfad": pfad, "inhalt": inhalt, "blob": vorhanden.get(pfad), "titel": _beschreibung(inhalt)[0],
                        "stand": "neu" if alt is None else "gleich" if alt == inhalt else "ersetzt"})
    return web.json_response({"dateien": dateien, "uebergangen": ergebnis["uebergangen"],
                              "getestet": [p for p in vorhanden if p.startswith("skripte/tests/")]})


@routen.post("/api/skripte/schalten")
async def schalten(anfrage):
    z, d = anfrage.app[Z], await _daten(anfrage, "datei", "an")
    pfad = _pfad(f"skripte/regeln/{d['datei']}")
    if pfad not in await z.repo.dateien("main", "skripte"):
        raise Meldung("Dieses Skript gibt es nicht.", 404)
    aus = set(tabellen.lies(await z.repo.datei("main", tabellen.AUS)) or [])
    (aus.discard if d["an"] else aus.add)(d["datei"])
    text = "# Skripte, die nicht laufen sollen. Wird über die Oberfläche geschaltet.\n" + \
        ("".join(f"- {n}\n" for n in sorted(aus)) or "[]\n")
    return web.json_response(await z.aendere(
        {tabellen.AUS: text}, f"{d['datei']} {'ein' if d['an'] else 'aus'}geschaltet"))


@routen.post("/api/baukasten")
async def baukasten_erzeugen(anfrage):
    """Macht aus einem Bauplan Skript und Test. Gespeichert wird erst über /api/speichern."""
    d = await _daten(anfrage, "plan")
    name = str(d.get("datei") or "").removesuffix(".py") or None
    if name:
        _pfad(f"skripte/regeln/{name}.py")
    return web.json_response(baukasten.erzeuge(d["plan"], name))


@routen.get("/api/vorlagen")
async def vorlagen(_anfrage):
    liste = []
    for d in sorted(VORLAGEN.glob("[a-z]*.py")):
        if d.name.startswith("test_"):
            continue
        quelle = d.read_text("utf-8")
        titel, text = _beschreibung(quelle)
        liste.append({"name": d.stem, "titel": titel, "text": text, "inhalt": quelle,
                      "test": d.with_name(f"test_{d.name}").read_text("utf-8")})
    return web.json_response(liste)


# ---- Topics und Tabellen ----

@routen.get("/api/topics")
async def topics(anfrage):
    return web.json_response(anfrage.app[Z].beobachter.liste(anfrage.query.get("suche", "")))


@routen.get("/api/nachrichten")
async def nachrichten(anfrage):
    ab = anfrage.query.get("ab", "0")
    return web.json_response(anfrage.app[Z].beobachter.nachrichten(
        int(ab) if ab.isdecimal() else 0, anfrage.query.get("suche", "")))


@routen.get("/api/topic")
async def topic(anfrage):
    eintrag = anfrage.app[Z].beobachter.eintrag(anfrage.query.get("name", ""))
    if not eintrag:
        raise Meldung("Zu diesem Topic kam noch keine Nachricht.", 404)
    s = anfrage.app[Z].beobachter.statistik.topics.get(eintrag["topic"], {})
    return web.json_response({**eintrag, "statistik": {k: s.get(k) for k in ("formate", "takt", "anzahl")} if s else None,
                              "felder": [] if eintrag["binaer"] else tabellen.felder(eintrag["wert"])})


@routen.get("/api/statistik")
async def statistik(anfrage):
    return web.json_response(anfrage.app[Z].beobachter.statistik.auswertung())


@routen.get("/api/statistik/text")
async def statistik_text(anfrage):
    return web.json_response({"text": anfrage.app[Z].beobachter.statistik.als_text()})


@routen.get("/api/statistik/export")
async def statistik_export(anfrage):
    s = anfrage.app[Z].beobachter.statistik
    return web.json_response({**s.auswertung(), "topics": s.topics}, headers={
        "Content-Disposition": f'attachment; filename="rush-statistik-{time.strftime("%Y-%m-%d")}.json"'})


@routen.post("/api/statistik/zuruecksetzen")
async def statistik_zuruecksetzen(anfrage):
    s = anfrage.app[Z].beobachter.statistik
    s.leere(s.broker)
    s.sichere()
    return web.json_response({"ok": True})


@routen.post("/api/senden")
async def senden(anfrage):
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
async def alle_tabellen(anfrage):
    z = anfrage.app[Z]
    t = tabellen.lies(await z.repo.datei("main", tabellen.TOPICS))
    d = tabellen.lies(await z.repo.datei("main", tabellen.DIENSTE))
    return web.json_response({"werte": t.get("werte") or [], "befehle": t.get("befehle") or [],
                              "dienste": d.get("dienste") or [], "gruppen": d.get("gruppen") or []})


@routen.post("/api/vorschau")
async def vorschau(anfrage):
    d = await _daten(anfrage, "eintrag", "roh")
    return web.json_response(tabellen.vorschau(d["eintrag"], d["roh"]))


@routen.post("/api/tabellen/{liste}")
async def tabelle_aendern(anfrage):
    """{'eintrag': {...} oder null zum Löschen, 'alt': Schlüssel des bisherigen Eintrags}"""
    z, d, liste = anfrage.app[Z], await _daten(anfrage, "eintrag"), anfrage.match_info["liste"]
    if liste not in tabellen.SCHLUESSEL:
        raise Meldung("Diese Tabelle gibt es nicht.", 404)
    eintrag, alt = d["eintrag"], d.get("alt")
    if eintrag is None and alt is None or eintrag is not None and not isinstance(eintrag, dict):
        raise Meldung("Ungültiger Eintrag", 400)
    pfad = tabellen.DIENSTE if liste in ("dienste", "gruppen") else tabellen.TOPICS
    try:
        text = tabellen.setze(await z.repo.datei("main", pfad), liste, eintrag, alt)
    except KeyError:
        raise Meldung("Diesen Eintrag gibt es nicht mehr.") from None
    _pruefe_tabelle(pfad, text)
    name = alt if eintrag is None else eintrag.get(tabellen.SCHLUESSEL[liste])
    verb = "gelöscht" if eintrag is None else "geändert" if alt else "hinzugefügt"
    return web.json_response(await z.aendere({pfad: text}, f"{name} {verb}"))


def _pruefe_tabelle(pfad, text):
    """Verständliche Meldung sofort, statt erst im Test."""
    import tempfile

    from haus import tabellen as haus
    with tempfile.NamedTemporaryFile("w", suffix=".yml", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        (haus.dienste if pfad == tabellen.DIENSTE else haus.topics)(f.name)


# ---- Versionen ----

def _sha(anfrage):
    sha = anfrage.match_info["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise Meldung("Diese Version gibt es nicht.", 404)
    return sha


@routen.get("/api/versionen")
async def versionen(anfrage):
    ab = max(0, int(anfrage.query.get("ab", 0)))
    return web.json_response(await anfrage.app[Z].repo.verlauf("main", 30, ab))


@routen.get("/api/versionen/{sha}")
async def version(anfrage):
    text = await anfrage.app[Z].repo.unterschied(_sha(anfrage))
    return web.json_response({"unterschied": text[:400_000], "gekuerzt": len(text) > 400_000})


@routen.post("/api/versionen/{sha}/herstellen")
async def herstellen(anfrage):
    return web.json_response(await anfrage.app[Z].stelle_her(_sha(anfrage)))


# ---- Abgleich ----

@routen.post("/api/abgleich")
async def abgleich(anfrage):
    z, d = anfrage.app[Z], await _daten(anfrage)
    if d.get("server") not in (None, *SERVER) or d.get("bevorzugt") not in (None, "eigen", "fremd"):
        raise Meldung("Ungültige Anfrage", 400)
    await z.gleiche_ab(d.get("server"), jetzt=True, bevorzugt=d.get("bevorzugt"))
    return web.json_response({"ok": True})


@routen.get("/api/abgleich/{server}")
async def abgleich_details(anfrage):
    return web.json_response(anfrage.app[Z].server.get(anfrage.match_info["server"], {}).get("pruefung"))


# ---- Einstellungen ----

def _influx_ohne_schluessel(i):
    return {**{k: v for k, v in i.items() if k != "token"}, "hat_token": bool(i["token"])}


@routen.get("/api/einstellungen")
async def einstellungen(anfrage):
    e = anfrage.app[Z].einstellungen
    return web.json_response({
        "mqtt": {**{k: v for k, v in e["mqtt"].items() if k != "passwort"}, "hat_passwort": bool(e["mqtt"]["passwort"])},
        "git": {k: {"url": g["url"], "hat_token": bool(g["token"])} for k, g in e["git"].items()},
        "influx": _influx_ohne_schluessel(e["influx"]),
        "influx_weitere": {n: _influx_ohne_schluessel(i) for n, i in e["influx_weitere"].items()},
        "neustart": e["neustart"], "update": e["update"]})


def _mqtt_eingabe(z, d):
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
async def setze_mqtt(anfrage):
    z, d = anfrage.app[Z], await _daten(anfrage, "host")
    neu = _mqtt_eingabe(z, d)
    if neu["host"] and (fehler := await mqtt.teste(neu)):
        raise Meldung(fehler, 400)
    z.einstellungen.daten["mqtt"] = neu
    z.einstellungen.sichern()
    await z.beobachter.starte()
    await z.starte_skripte()
    return web.json_response({"ok": True})


@routen.post("/api/einstellungen/git/{server}")
async def setze_git(anfrage):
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
    if url:
        try:
            await z.repo.git("ls-remote", "--heads", url, token=str(token).strip(), zeitlimit=20)
        except GitFehler as fehler:
            raise Meldung(git_klartext(str(fehler)), 400) from None
    z.einstellungen["git"][kennung] = {"url": url, "token": str(token).strip() if url else ""}
    z.einstellungen.sichern()
    z.server.pop(kennung, None)
    try:
        await z.repo.git("update-ref", "-d", f"refs/server/{kennung}")
    except GitFehler:
        pass
    z.stosse_abgleich_an()
    return web.json_response({"ok": True})


@routen.post("/api/einstellungen/neustart")
async def setze_neustart(anfrage):
    z, d = anfrage.app[Z], await _daten(anfrage, "an", "url", "container")
    alt = z.einstellungen["neustart"]
    neu = {**alt, "an": bool(d["an"]), "url": str(d["url"]).strip().rstrip("/"),
           "container": str(d["container"]).strip()}
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", neu["container"]):
        raise Meldung("Bitte den Namen des Broker-Containers eintragen.", 400)
    if neu["url"] and not re.fullmatch(r"https?://[^\s/@]+(/[^\s@]*)?", neu["url"]):
        raise Meldung("Die Adresse hat die Form http://name:5001", 400)
    if neu["an"]:
        if not neu["url"]:
            raise Meldung("Bitte die Adresse des Helfers eintragen.", 400)
        if fehler := await rufe(neu):
            raise Meldung(fehler, 400)
    z.einstellungen.daten["neustart"] = neu
    z.einstellungen.sichern()
    return web.json_response({"ok": True})


@routen.post("/api/einstellungen/influx")
async def setze_influx(anfrage):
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
        neu = leer
    else:
        if not re.fullmatch(r"https?://[^\s/@?#]+(/[^\s@?#]*)?", neu["url"]):
            raise Meldung("Die Adresse hat die Form http://name:8086", 400)
        if not neu["org"] or not neu["bucket"] or not neu["token"]:
            raise Meldung("Bitte Organisation, Bucket und Schlüssel eintragen.", 400)
        if not neu["token"].isascii():
            raise Meldung("Der Schlüssel enthält ungültige Zeichen.", 400)
        if fehler := await asyncio.to_thread(influx.teste, neu):
            raise Meldung(fehler, 400)
    if not name:
        z.einstellungen.daten["influx"] = neu
    elif neu["url"]:
        weitere[name] = neu
    else:
        weitere.pop(name, None)
    z.einstellungen.sichern()
    await z.starte_skripte()
    return web.json_response({"ok": True})


@routen.post("/api/einstellungen/update")
async def setze_update(anfrage):
    z, d = anfrage.app[Z], await _daten(anfrage, "an", "minuten")
    if not isinstance(d["minuten"], int) or not 1 <= d["minuten"] <= 1440:
        raise Meldung("Der Abstand liegt zwischen 1 und 1440 Minuten.", 400)
    z.einstellungen.daten["update"] = {"an": bool(d["an"]), "minuten": d["minuten"]}
    z.einstellungen.sichern()
    z.stosse_abgleich_an()
    return web.json_response({"ok": True})


@routen.post("/api/einstellungen/passwort")
async def setze_passwort(anfrage):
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
async def start(_anfrage):
    return web.FileResponse(STATIC / "index.html")


def baue(zentrale):
    app = web.Application(middlewares=[waechter], client_max_size=4 * 1024 * 1024)
    app[Z], app[VERSUCHE] = zentrale, []
    app[CODE] = f"{secrets.randbelow(10**6):06d}"
    app.add_routes(routen)
    app.router.add_static("/static/", STATIC)
    return app


