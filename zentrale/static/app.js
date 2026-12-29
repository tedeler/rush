import {Fehler, h, setze, bild, marke, knopf, api, hinweis, mache, dialog, frage, feld, haken, vor, uhr, datum, mehrzahl, pruefung, fertig, skriptPfad} from "./basis.js"
import {doku} from "./doku.js"
import {laeufe} from "./laeufe.js"
import {laufzeit, laufzeitKasten} from "./laufzeit.js"
import {einstellungen, mqttZustand, influxZustand, gitZustand} from "./einstellungen.js"
import {flach, live, menue, oeffne} from "./live.js"
import {szenen} from "./szenen.js"
import {ordnerDialog, ordnerWahl, skriptBaum} from "./ordner.js"
import {frageKi} from "./ki.js"
import {verlauf} from "./verlauf.js"
import {hostListe} from "./hosts.js"

const app = document.getElementById("app")
let status = null, getrennt = false, seite = null, verlassen = null
const SEITEN = [["uebersicht", "Übersicht"], ["live", "Live"], ["skripte", "Skripte"], ["szenen", "Szenen"], ["topics", "Topics"], ["ueberwachung", "Überwachung"], ["laufzeit", "Laufzeit"], ["versionen", "Versionen"], ["protokoll", "Protokoll"], ["einstellungen", "Einstellungen"]]

// ---------- Anmeldung ----------
function tor(titel, text, felder, ja, tun) {
  setze(app, h("div", {class: "tor"}, h("div", {class: "bild"}, h("img", {src: "static/icon.svg", alt: ""})),
    h("form", {onsubmit: e => mache(e, tun)}, h("h1", {}, titel), h("p", {class: "leise"}, text), felder, h("button", {class: "knopf haupt"}, ja))))
  app.querySelector("input")?.focus()
}
async function beginne() {
  seite = null
  let s
  try { s = await api("sitzung") } catch { setTimeout(beginne, 1500); return }
  if (!s.eingerichtet) {
    const code = h("input", {id: "code", inputmode: "numeric", autocomplete: "one-time-code", required: true, maxlength: 6})
    const pw = h("input", {id: "neu", type: "password", autocomplete: "new-password", required: true, minlength: 8})
    return tor("RUSH einrichten", "Der Einrichtungscode steht in Dockge im Protokoll des Containers. So kann niemand anderes im Netz RUSH übernehmen.",
      [feld("Einrichtungscode", code), feld("Neues Passwort", pw, "Mindestens 8 Zeichen")], "Einrichten",
      async () => { await api("einrichten", {code: code.value, passwort: pw.value}); location.hash = "uebersicht"; beginne() })
  }
  if (!s.angemeldet) {
    const pw = h("input", {id: "passwort", type: "password", autocomplete: "current-password", required: true})
    return tor("Anmelden", "Regeln und Skripte fürs Haus", feld("Passwort", pw), "Anmelden", async () => { await api("anmelden", {passwort: pw.value}); beginne() })
  }
  await hole()
  baueGeruest(); zeige()
}
window.addEventListener("abgemeldet", () => { if (seite) beginne() })

// ---------- Gerüst ----------
let navi, fuss, meldung, verbindungen, inhalt
function baueGeruest() {
  const auf = offen => { app.firstChild.classList.toggle("offen", offen); schalter.setAttribute("aria-expanded", offen) }
  const schalter = h("button", {type: "button", "aria-expanded": "false", "aria-label": "Menü", onclick: () => auf(!app.firstChild.classList.contains("offen"))}, bild("menue"))
  navi = h("nav", {"aria-label": "Bereiche"}); fuss = h("footer"); inhalt = h("main", {tabindex: -1}); meldung = h("div"); verbindungen = h("ul", {class: "statusleiste", "aria-label": "Verbindungen und Zustand"})
  const name = () => h("div", {class: "marke"}, h("img", {src: "static/icon.svg", alt: ""}), "RUSH")
  setze(app, h("div", {class: "geruest", onkeydown: ev => { if (ev.key === "Escape" && app.firstChild.classList.contains("offen")) { auf(false); schalter.focus() } }}, h("header", {class: "kopfzeile"}, schalter, name()), h("aside", {class: "leiste"}, name(), navi, fuss), h("div", {}, h("div", {class: "oben"}, verbindungen, meldung), inhalt)))
  leisteAlt = ""
  maleRahmen()
}
const influxZiele = s => [...(s.influx.eingerichtet ? [{titel: "InfluxDB", ...s.influx}] : []), ...s.influx.weitere.map(i => ({titel: "InfluxDB " + i.name, ...i}))]
/** Was Aufmerksamkeit braucht, Warnungen nach allem Schlimmeren */
const probleme = s => s.probleme.map(p => ({t: p.titel, d: p.zeit ? `${p.text}, ${vor(p.zeit)}` : p.text, z: p.seite, warnung: p.stufe === "warnung"})).sort((a, b) => a.warnung - b.warnung)
const nurWarnungen = p => p.length > 0 && p.every(x => x.warnung)
const problemzahl = p => { const w = p.filter(x => x.warnung).length, n = p.length - w; return [n && mehrzahl(n, "Problem", "Probleme"), w && mehrzahl(w, "Warnung", "Warnungen")].filter(Boolean).join(", ") }
/** Alle Verbindungen auf einen Blick: [Name, Zustand, Text, Seite, Erklärung] */
function lage(s) {
  const m = s.mqtt, laufen = s.skripte.filter(k => k.zustand !== "aus").length, kaputt = s.skripte.filter(k => k.zustand === "fehler").length
  const wach = z => s.wache.filter(w => w.zustand === z && (z === "ok" || !w.ruhe)).length, gestoert = wach("gestört"), gut = wach("ok"), warnt = wach("warnung")
  return [
    ["Broker", ...mqttZustand(m), "einstellungen/mqtt", m.fehler && !m.verbunden ? m.fehler : m.eingerichtet ? `${m.host}, ${mehrzahl(m.topics, "Topic", "Topics")}` : ""],
    ["Skripte", ...(s.motor.zustand === "abgestürzt" ? ["schlecht", "abgestürzt"] : s.motor.zustand !== "läuft" ? ["ruhig", "starten"] : kaputt || s.motor.systemfehler ? ["schlecht", kaputt ? `${kaputt} mit Fehler` : "Fehler"] : ["gut", laufen ? `${laufen} aktiv` : "bereit"]), "skripte", "HABApp " + s.motor.zustand],
    ["Überwachung", ...(gestoert ? ["schlecht", `${gestoert} gestört`] : warnt ? ["achtung", mehrzahl(warnt, "Warnung", "Warnungen")] : gut ? ["gut", `${gut} OK`] : s.wache.some(w => w.ruhe) ? ["ruhig", "stumm"] : ["ruhig", s.wache.length ? "wartet" : "leer"]), "ueberwachung", `${gut} von ${s.wache.length} OK`],
    ...influxZiele(s).map(i => [i.titel, ...influxZustand(i, m), "einstellungen/influx" + (i.name ? "/" + i.name : ""), i.fehler ? `${i.fehler}, ${mehrzahl(i.wartend, "Wert wartet", "Werte warten")}` : i.zuletzt ? `${mehrzahl(i.geschrieben, "Wert", "Werte")} seit dem Start der Skripte` : ""]),
    ...Object.entries(s.server).map(([k, v]) => [v.name, ...gitZustand(v), v.eingerichtet ? "versionen/eigenes" : "einstellungen/" + k, v.text || ""]),
    ["RUSH", ...(s.startet_neu ? ["achtung", "startet neu"] : ({ok: ["gut", s.version || "aktuell"], verfuegbar: ["achtung", "Update verfügbar"], abgelehnt: ["schlecht", "Update abgelehnt"], fehler: ["achtung", "Update nicht prüfbar"]})[s.quelle.zustand] || ["ruhig", s.version || "läuft"]), "versionen", s.quelle.text || ""]]
}
let leisteAlt = ""
function maleLeiste() {
  const l = getrennt ? [["RUSH", "schlecht", "nicht erreichbar", "uebersicht", "Der Browser erreicht RUSH gerade nicht"]] : lage(status), neu = JSON.stringify(l)
  if (neu === leisteAlt) return
  leisteAlt = neu
  setze(verbindungen, l.map(([name, art, text, ziel, mehr]) => h("li", {}, h("a", {href: "#" + ziel, class: "z " + art, title: mehr || null}, bild(art), h("b", {}, name), h("span", {class: "sagt"}, text)))))
}
let rahmenAlt = ""
function maleRahmen() {
  if (!navi) return
  maleLeiste()
  const p = probleme(status), jetzt = (location.hash.slice(1) || "uebersicht").split("/")[0]
  const neu = JSON.stringify([problemzahl(p), jetzt, status.version, status.vorgang?.text, getrennt, status.startet_neu, status.motor.zustand])
  if (neu === rahmenAlt && navi.childElementCount) return
  rahmenAlt = neu
  setze(navi, SEITEN.map(([k, t]) => h("a", {href: "#" + k, "aria-current": k === jetzt && "page"}, bild(k), t, k === "uebersicht" && p.length > 0 && h("span", {class: "zahl" + (nurWarnungen(p) ? " achtung" : ""), title: problemzahl(p)}, p.length))))
  setze(fuss, h("div", {}, status.version ? ["Version ", h("b", {}, status.version)] : "RUSH"), h("a", {href: "#credits", "aria-current": jetzt === "credits" && "page"}, "Credits"), h("button", {type: "button", onclick: async () => { await api("abmelden", {}); beginne() }}, "Abmelden"))
  setze(meldung, getrennt ? h("div", {class: "getrennt", role: "alert"}, "Verbindung unterbrochen. Es geht gleich weiter …")
    : status.startet_neu ? h("div", {class: "getrennt", role: "status"}, "Eine neue Version startet …")
      : status.vorgang && h("div", {class: "vorgang", role: "status"}, h("span", {class: "dreher"}), status.vorgang.text + " …"))
}
let versatz = 0      // Uhr von RUSH gegenüber der des Browsers
async function hole() {
  try {
    const neu = await api("status")
    if (status && neu.lauf !== status.lauf && !neu.startet_neu) { location.reload(); return }
    status = neu; getrennt = false; versatz = neu.jetzt - Date.now() / 1000
  } catch (f) { if (f.code !== 401) getrennt = true }
}
async function takt() {
  if (navi?.isConnected) {
    await hole()
    if (navi?.isConnected && status) { maleRahmen(); try { seite?.neu?.() } catch (f) { console.error(f) } }
  }
  setTimeout(takt, document.hidden ? 10000 : status?.vorgang || getrennt ? 700 : 2000)
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && navi?.isConnected) hole().then(() => { maleRahmen(); seite?.neu?.() }) })

let letzterHash = location.hash
async function zeige() {
  if (verlassen && !verlassen()) { history.replaceState(null, "", letzterHash); return }
  verlassen = null; letzterHash = location.hash
  seite?.ende?.()
  const [name, ...rest] = (location.hash.slice(1) || "uebersicht").split("/").map(decodeURIComponent)
  app.firstChild.classList.remove("offen"); app.querySelector(".kopfzeile button")?.setAttribute("aria-expanded", "false")
  const bau = BAU[name] || BAU.uebersicht
  setze(inhalt); window.scrollTo(0, 0)
  document.title = `${{credits: "Credits", doku: "Doku für Skripte"}[name] || SEITEN.find(s => s[0] === name)?.[1] || "Übersicht"} – RUSH`
  const diese = seite = {}
  maleRahmen()
  try { await bau(inhalt, diese, ...rest) } catch (f) { if (seite === diese) setze(inhalt, h("div", {class: "leer"}, h("h2", {}, f.message), knopf("Noch einmal versuchen", zeige))) }
}
window.addEventListener("hashchange", () => { if (navi?.isConnected) zeige() })
const kopf = (titel, text, ...rechts) => h("div", {class: "seitenkopf"}, h("div", {}, h("h1", {}, titel), text && h("p", {}, text)), h("div", {class: "reihe"}, rechts))
/** Der Knopf „⋯“ mit seinem Menü. punkte: [[Text, Aktion], ...] */
const mehr = (name, punkte) => { const k = h("button", {type: "button", class: "mehr", "aria-haspopup": "menu", "aria-label": name, onclick: () => { const r = k.getBoundingClientRect(); menue(r.right - 300, r.bottom + 4, {topic: name}, punkte) }}, "⋯"); return k }
/** Knöpfe im Seitenkopf, die auf schmalen Bildschirmen im Menü „⋯“ liegen. punkte: [[Text, Aktion(Knopf) oder "#seite", Erklärung], ...] */
const seltene = (name, punkte) => {
  const m = mehr(name, punkte.map(([t, tun]) => [t, () => typeof tun === "string" ? location.hash = tun : tun(m)])); m.classList.add("nur-schmal")
  return [punkte.map(([t, tun, titel]) => typeof tun === "string" ? h("a", {class: "knopf nur-breit", href: tun}, t) : knopf(t, ev => tun(ev.currentTarget), {art: "nur-breit", titel})), m]
}
/** Malt einen Bereich nur neu, wenn sich seine Daten geändert haben. */
function bereich(daten, male) {
  const e = h("div"); let alt
  e.neu = trotzdem => { const d = JSON.stringify(daten()); if (trotzdem || d !== alt) { alt = d; setze(e, male()) } }
  e.neu(); return e
}
const skriptMarke = s => s.zustand === "aus" ? marke("ruhig", "Aus") : s.zustand === "fehler" ? marke("schlecht", "Fehler") : s.zustand === "läuft" ? marke("gut", "Läuft") : marke("ruhig", "Startet")
const wacheMarke = w => w.ruhe && SCHWERE.indexOf(w.zustand) > 0 ? marke("ruhig", w.zustand === "warnung" ? "Warnung" : w.art === "grenzwert" ? "Kritisch" : "Gestört") : w.zustand === "ok" ? marke("gut", "OK") : w.zustand === "warnung" ? marke("achtung", "Warnung") : w.zustand === "gestört" ? marke("schlecht", w.art === "grenzwert" ? "Kritisch" : "Gestört") : marke("ruhig", "Noch keine Meldung")

const SCHWERE = ["ok", "warnung", "gestört"]

const BAU = {}

// ---------- Übersicht ----------
BAU.uebersicht = (e, s) => {
  const lage = bereich(() => [probleme(status).map(p => [p.t, p.warnung]), status.mqtt, status.motor.zustand, status.server, status.skripte.map(k => k.zustand)], () => {
    const p = probleme(status), m = status.mqtt, laufen = status.skripte.filter(k => k.zustand === "läuft").length
    const git = Object.values(status.server).filter(v => v.eingerichtet), gitGut = git.length && git.every(v => v.zustand === "ok"), gitOffen = git.every(v => !v.zustand)
    const titel = !m.eingerichtet ? "Fast fertig eingerichtet" : p.length ? problemzahl(p) : status.motor.zustand === "läuft" ? "Alles läuft" : "Skripte starten"
    return h("section", {class: "lage" + (nurWarnungen(p) ? " achtung" : p.length ? " schlecht" : "")},
      h("div", {}, h("h1", {}, titel), h("p", {}, !m.eingerichtet ? "Verbinde den MQTT-Broker, dann siehst du sofort alle Topics." : p.length ? "Die Einzelheiten stehen darunter." : `${mehrzahl(m.topics, "Topic", "Topics")} am Broker, ${status.uebersetzt ? status.uebersetzt + " vereinheitlicht, " : ""}${mehrzahl(status.wache.length, "Gerät oder Dienst", "Geräte und Dienste")} überwacht.`)),
      h("ol", {class: "kette"},
        h("li", {class: gitOffen ? "aus" : gitGut ? "" : "schlecht"}, h("a", {href: "#versionen/eigenes"}, h("b", {}, git.length ? git.map(v => v.name).join(" und ") : "Kein Git-Server"), h("span", {}, !git.length ? "Skripte nur hier gesichert" : gitGut ? `Abgeglichen ${vor(status.letzter_abgleich)}` : git.find(v => v.zustand !== "ok")?.text || "Abgleich steht aus"))),
        h("li", {class: status.motor.zustand === "läuft" ? "" : "schlecht"}, h("a", {href: "#skripte"}, h("b", {}, status.version ? `Version ${status.version}` : "RUSH"), h("span", {}, status.skripte.length ? `${laufen} von ${mehrzahl(status.skripte.length, "Skript läuft", "Skripten laufen")}` : "Noch keine eigenen Skripte"))),
        h("li", {class: !m.eingerichtet ? "aus" : m.verbunden ? "" : "schlecht"}, h("a", {href: "#topics"}, h("b", {}, "MQTT-Broker"), h("span", {}, !m.eingerichtet ? "Noch nicht eingerichtet" : m.verbunden ? m.host + (m.nur_lesen ? ", nur zuhören" : "") : m.fehler || "Verbindet …")))))
  })
  const problemliste = bereich(() => probleme(status), () => { const p = probleme(status); return p.length > 0 && h("section", {class: "abschnitt"}, h("h2", {}, "Das braucht Aufmerksamkeit"), h("ul", {class: "liste"}, p.map(x => h("li", {}, bild_z(x.warnung ? "achtung" : "schlecht"), h("a", {class: "haupt-text", href: "#" + x.z}, h("b", {}, x.t), h("span", {}, x.d)))))) })
  const schritte = bereich(() => [status.mqtt.eingerichtet, Object.values(status.server).map(v => v.eingerichtet), status.skripte.length, status.image_neu_bauen, status.benachrichtigung.kanaele.length], () => {
    const offen = []
    if (!status.mqtt.eingerichtet) offen.push(["MQTT-Broker verbinden", "Adresse, Benutzer und Passwort eintragen.", "#einstellungen/mqtt", "Verbinden"])
    if (!Object.values(status.server).some(v => v.eingerichtet)) offen.push(["GitHub oder Gitea verbinden", "Sichert Skripte und Szenen und bringt neue Skripte automatisch hierher.", "#einstellungen", "Verbinden"])
    if (!status.skripte.length) offen.push(["Erstes Skript anlegen", "Mit einer Vorlage beginnen, der passende Test ist schon dabei.", "#skripte", "Skript anlegen"])
    if (status.mqtt.eingerichtet && !status.benachrichtigung.kanaele.length) offen.push(["Benachrichtigung einrichten", "RUSH meldet sich per E-Mail oder Signal bei Fehlern und einmal am Tag mit einem Bericht.", "#einstellungen", "Einrichten"])
    if (status.image_neu_bauen.length) offen.push(["Container aktualisieren", "Der feste Teil von RUSH hat eine neue Version. In Dockge beim Stack auf „Aktualisieren“ klicken."])
    return offen.length > 0 && h("section", {class: "abschnitt"}, h("h2", {}, "Nächste Schritte"), h("ul", {class: "schritte"}, offen.map(([t, d, z, k, befehl]) => h("li", {}, h("div", {}, h("b", {}, t), h("div", {class: "leise klein"}, d), befehl && h("code", {}, befehl)), z && h("a", {class: "knopf", href: z}, k)))))
  })
  const skripte = bereich(() => status.skripte.map(k => [k.titel, k.zustand]), () => status.skripte.length > 0 && [h("h2", {}, "Skripte"), h("ul", {class: "liste"}, status.skripte.map(k => h("li", {}, h("a", {class: "haupt-text", href: "#skripte/" + k.datei}, h("b", {}, k.titel)), skriptMarke(k))))])
  const zuletzt = h("div"); let stand
  const versionen = async () => { if (stand === status.sha) return; stand = status.sha; const v = await api("aenderungen"); setze(zuletzt, h("h2", {}, "Letzte Änderungen"), h("ul", {class: "liste"}, v.slice(0, 5).map(x => h("li", {}, h("a", {class: "haupt-text", href: "#versionen/eigenes"}, h("b", {}, x.betreff), h("span", {}, `${x.autor}, ${datum(x.zeit)}`)))))) }
  versionen().catch(() => { stand = null })
  setze(e, lage, problemliste, schritte, h("div", {class: "nebeneinander abschnitt"}, skripte, zuletzt))
  s.neu = () => { lage.neu(); problemliste.neu(); schritte.neu(); skripte.neu(); versionen().catch(() => { stand = null }) }
}
const bild_z = art => h("span", {class: "z " + art}, bild(art))

// ---------- Skripte ----------
const schalte = (k, an) => mache(null, async () => { const a = await api("skripte/schalten", {datei: k.datei, an}); fertig(a, `${k.titel} ${an ? "eingeschaltet" : "ausgeschaltet"}`); await hole(); seite.neu?.() })
/** Übernimmt fertige Skripte mit ihren Tests vom Rechner, einzeln oder als Zip, alle zusammen in einer Version. */
async function fuegeHinzu(gewaehlt) {
  const alle = {}, uebergangen = []; let getestet = []
  for (const d of gewaehlt) {
    const r = await api("hochladen?name=" + encodeURIComponent(d.name), d)
    for (const x of r.dateien) { if (alle[x.pfad]) throw new Error(`${x.pfad.split("/").pop()} ist mehrmals dabei.`); alle[x.pfad] = x }
    uebergangen.push(...r.uebergangen); getestet = r.getestet
  }
  const dateien = Object.values(alle), name = x => x.pfad.split("/").pop(), stand = {neu: ["gut", "Neu"], ersetzt: ["achtung", "Ersetzt"], gleich: ["ruhig", "Unverändert"]}
  const liste = (titel, art, zeile) => { const l = dateien.filter(x => x.pfad.startsWith(`skripte/${art}/`)); return l.length > 0 && h("div", {}, h("h3", {}, titel), h("ul", {class: "liste"}, l.map(x => h("li", {}, h("div", {class: "haupt-text"}, zeile(x)), marke(...stand[x.stand]))))) }
  const hatTest = x => { const t = "skripte/tests/test_" + name(x); return alle[t] || getestet.includes(t) }
  const inhalt = [!dateien.length && h("p", {}, "Hier ist kein Skript dabei."),
    liste("Skripte", "regeln", x => [h("b", {}, x.titel || name(x)), h("span", {}, x.pfad.replace("skripte/regeln/", "") + (hatTest(x) ? "" : ", ohne eigenen Test"))]),
    liste("Tests", "tests", x => h("b", {class: "mono"}, name(x))), liste("Tabellen", "tabellen", x => h("b", {class: "mono"}, name(x))),
    dateien.some(x => x.stand === "ersetzt") && h("p", {class: "hilfe"}, "Was ersetzt wird, bleibt unter Versionen erhalten."),
    uebergangen.length > 0 && h("details", {open: !dateien.length}, h("summary", {class: "klein"}, mehrzahl(uebergangen.length, "Datei", "Dateien") + " übergangen"), h("ul", {class: "klein"}, uebergangen.map(u => h("li", {}, `${u.name}: ${u.grund}`))))]
  const neu = dateien.filter(x => x.stand !== "gleich")
  if (!neu.length) return void dialog(dateien.length ? "Alles schon vorhanden" : "Nichts zu übernehmen", inhalt, {ja: "Schließen", nur: true, tun: () => true})
  dialog("Dateien übernehmen", inhalt, {ja: "Testen und live schalten", tun: async () => {
    const r = await api("speichern", {aenderungen: neu.map(x => ({pfad: x.pfad, inhalt: x.inhalt, blob: x.blob}))})
    fertig(r, mehrzahl(neu.length, "Datei", "Dateien") + " übernommen"); await hole()
  }})
}
BAU.skripte = async (e, s, datei) => {
  if (datei) return editorSeite(e, s, datei)
  const dateien = h("input", {type: "file", multiple: true, accept: ".py,.zip,.yml", hidden: true, "aria-label": "Skripte und Tests auswählen", onchange: ev => { const gewaehlt = [...dateien.files]; dateien.value = ""; if (gewaehlt.length) mache(ev, () => fuegeHinzu(gewaehlt)) }})
  const zeile = (k, verschiebe) => [
    h("input", {type: "checkbox", role: "switch", class: "schalter", checked: k.an, "aria-label": `${k.titel} einschalten`, onchange: ev => { ev.target.disabled = true; schalte(k, ev.target.checked).then(() => { ev.target.disabled = false; ev.target.checked = status.skripte.find(x => x.datei === k.datei)?.an }) }}),
    h("a", {class: "haupt-text", href: "#skripte/" + k.datei}, h("b", {}, k.titel), h("span", {}, k.zustand === "fehler" ? k.fehler.text : k.text || k.datei)),
    h("div", {class: "neben"}, !k.getestet && h("span", {class: "leise klein"}, "Ohne eigenen Test"), h("a", {class: "klein", href: "#protokoll/" + k.datei, title: "Ablauf ansehen"}, k.zuletzt ? "Zuletzt " + vor(k.zuletzt) : "Ablauf"), skriptMarke(k)), verschiebe]
  const nachladen = async () => { await hole(); liste.neu() }, baum = skriptBaum({zeile, status: () => status, nachladen, neuMalen: () => liste.neu(true)})
  const liste = bereich(() => [status.skripte, status.ordner], () => status.skripte.length || status.ordner.length ? baum.male()
    : h("div", {class: "leer"}, h("h2", {}, "Noch keine Skripte"), h("p", {}, "Stelle eines aus echten Nachrichten zusammen, wähle eine Vorlage oder lass Claude ein Skript in dein Repository legen."), h("a", {class: "knopf haupt", href: "#live"}, "Zusammenstellen")))
  setze(e, kopf("Skripte", "Jedes Skript wird vor dem Einschalten getestet.", h("a", {class: "knopf haupt", href: "#live"}, "Zusammenstellen"), knopf("Aus Vorlage", neuesSkript), ...seltene("Mehr zu Skripten", [["Doku", "#doku"], ["Neuer Ordner", () => ordnerDialog(status, null, nachladen)],
    ["Dateien hinzufügen", () => dateien.click(), "Skripte, Tests oder ein Zip. Du kannst sie auch auf diese Seite ziehen."]])), dateien, liste)
  // Dateien dürfen irgendwo auf die Seite fallen, sonst öffnet der Browser sie
  const ziel = h("div", {class: "ablage", hidden: true}, h("p", {}, "Skripte, Tests oder Zip hier loslassen")), ende = new AbortController(), hoere = (name, tun) => window.addEventListener(name, ev => { if (ev.dataTransfer?.types.includes("Files")) { ev.preventDefault(); tun(ev) } }, {signal: ende.signal})
  e.append(ziel)
  hoere("dragover", () => { ziel.hidden = false })
  hoere("dragleave", ev => { if (!ev.relatedTarget) ziel.hidden = true })
  hoere("drop", ev => { ziel.hidden = true; const gezogen = [...ev.dataTransfer.files]; if (gezogen.length && !document.querySelector("dialog[open]")) mache(null, () => fuegeHinzu(gezogen)) })
  s.ende = () => ende.abort()
  s.neu = () => { if (!baum.zieht()) liste.neu() }      // neu malen würde das Ziehen abbrechen
}
async function neuesSkript() {
  const v = await api("vorlagen")
  const name = h("input", {required: true, pattern: "[a-z][a-z0-9_]{0,60}", placeholder: "flurlicht", autocomplete: "off", autocapitalize: "off", spellcheck: "false", title: "Kleinbuchstaben, Ziffern und _"})
  const wahl = h("fieldset", {class: "vorlagen"}, v.map((x, i) => h("label", {}, h("input", {type: "radio", name: "vorlage", value: i, checked: x.name === "licht_nach_bewegung"}), h("b", {}, x.titel), h("span", {}, x.text))))
  const ordner = status.ordner.length > 0 && ordnerWahl(status.ordner)
  dialog("Skript anlegen", [h("div", {}, h("h3", {}, "Vorlage"), h("p", {class: "hilfe"}, "Zu jeder Vorlage gehört ein fertiger Test.")), wahl, feld("Dateiname", name, "Kleinbuchstaben, Ziffern und _"), ordner && feld("Ordner", ordner)], {ja: "Weiter", tun: () => {
    const x = v[wahl.querySelector(":checked").value], d = name.value + ".py"
    if (status.skripte.some(k => k.datei === d)) throw new Error("Ein Skript mit diesem Namen gibt es schon.")
    localStorage.setItem("entwurf:" + d, JSON.stringify({neu: true, ordner: ordner ? ordner.value : "", skript: x.inhalt, test: x.test.replaceAll("SKRIPT.py", d)}))
    location.hash = "skripte/" + d
  }})
  name.focus()
}
async function editorSeite(e, s, datei) {
  const {editor} = await import("./editor.js"), schluessel = "entwurf:" + datei, kasten = laufzeitKasten(datei)
  const entwurf = JSON.parse(localStorage.getItem(schluessel) || "null")
  // Das Skript kann inzwischen in einem anderen Ordner liegen, deshalb jedes Mal nachsehen
  const pfade = {get skript() { return skriptPfad(status, datei, entwurf?.ordner) }, test: "skripte/tests/test_" + datei}
  let [a, b] = await Promise.all([api("datei?pfad=" + pfade.skript), api("datei?pfad=" + pfade.test)])
  if (seite !== s) return
  if (a.inhalt == null && !entwurf) throw new Error(`${datei} gibt es nicht`)
  let gespeichert = {skript: a.inhalt ?? "", test: b.inhalt ?? ""}, blob = {skript: a.blob, test: b.blob}
  if (entwurf?.blob && JSON.stringify(entwurf.blob) !== JSON.stringify(blob)) hinweis("Das Skript wurde inzwischen woanders geändert. Du siehst deinen Entwurf.", true)
  const text = {skript: entwurf?.skript ?? gespeichert.skript, test: entwurf?.test ?? gespeichert.test}
  if (entwurf?.blob) blob = entwurf.blob
  const geaendert = () => text.skript !== gespeichert.skript || text.test !== gespeichert.test
  const zustand = h("span", {class: "klein leise"}), ergebnis = h("div", {"aria-live": "polite"}), felder = {}, reiter = {}
  const merke = () => { geaendert() ? localStorage.setItem(schluessel, JSON.stringify({...text, blob, neu: blob.skript == null, ordner: entwurf?.ordner})) : localStorage.removeItem(schluessel); setze(zustand, geaendert() ? "Entwurf, noch nicht live" : "Live"); verwerfen.hidden = !geaendert() || blob.skript == null }
  const zu = k => { for (const n in felder) { felder[n].hidden = n !== k; reiter[n].setAttribute("aria-selected", n === k) } }
  const eds = {}
  const aenderungen = () => ["skript", "test"].filter(k => text[k] !== gespeichert[k]).map(k => ({pfad: pfade[k], inhalt: text[k].trim() ? text[k] : k === "test" ? null : text[k], blob: blob[k]})).filter(x => x.inhalt != null || x.blob)
  const springe = (d, zeile) => { const k = d.startsWith("skripte/tests/") ? "test" : "skript"; zu(k); eds[k].zeile(zeile) }
  const zeigeErgebnis = p => { setze(ergebnis, pruefung(p, springe)); ergebnis.scrollIntoView({block: "nearest", behavior: "smooth"}) }
  const pruefe = ev => mache(ev, async () => zeigeErgebnis((await api("pruefen", {aenderungen: geaendert() ? aenderungen() : [{pfad: pfade.skript, inhalt: text.skript, blob: blob.skript}]})).pruefung))
  const lade = async () => { [a, b] = await Promise.all([api("datei?pfad=" + pfade.skript), api("datei?pfad=" + pfade.test)]); gespeichert = {skript: a.inhalt ?? "", test: b.inhalt ?? ""}; blob = {skript: a.blob, test: b.blob} }
  let speichert = false
  const speichere = ev => mache(ev, async () => {
    if (speichert) return
    if (!geaendert()) { hinweis("Keine Änderung"); return }
    speichert = true
    const gesendet = {...text}
    try {
      const r = await api("speichern", {aenderungen: aenderungen()})
      if (r.pruefung) zeigeErgebnis(r.pruefung)
      if (!r.ok) { hinweis("Tests rot. Der bisherige Stand läuft weiter.", true); return }
      await lade()
      for (const k in text) if (text[k] === gesendet[k] && text[k] !== gespeichert[k]) { text[k] = gespeichert[k]; eds[k].setze(gespeichert[k]) }
      zeigeErgebnis(r.pruefung); merke(); hinweis("Gespeichert und live."); await hole(); loeschen.hidden = false
    } catch (f) {
      if (!f.daten?.konflikt) throw f
      frage("Inzwischen woanders geändert", "Dieses Skript hat einen neueren Stand, zum Beispiel aus Gitea. Soll dein Entwurf ihn ersetzen? Der andere Stand bleibt unter Versionen erhalten.", "Mit meinem Entwurf ersetzen", async () => { await lade(); merke(); setTimeout(() => speichere()) })
    } finally { speichert = false }
  })
  const verwerfen = knopf("Entwurf verwerfen", () => frage("Entwurf verwerfen?", "Der Editor zeigt danach wieder den Stand, der live ist.", "Verwerfen", async () => { await lade(); for (const k in text) { text[k] = gespeichert[k]; eds[k].setze(gespeichert[k]) } setze(ergebnis); merke() }), {art: "blass"})
  const loeschen = knopf("Löschen", () => frage(`${datei} löschen?`, "Skript und Test werden entfernt. Unter Versionen lässt sich das rückgängig machen.", "Löschen", async () => {
    await lade()
    const r = await api("speichern", {aenderungen: ["skript", "test"].filter(k => blob[k]).map(k => ({pfad: pfade[k], inhalt: null, blob: blob[k]}))})
    if (fertig(r, "Gelöscht")) { localStorage.removeItem(schluessel); location.hash = "skripte" }
  }), {art: "blass gefahr"})
  loeschen.hidden = blob.skript == null
  const kopfzeile = bereich(() => status.skripte.find(k => k.datei === datei), () => { const k = status.skripte.find(x => x.datei === datei); return k ? [h("div", {class: "reihe"}, skriptMarke(k), h("span", {class: "leise klein"}, k.geladen ? "geladen " + uhr(k.geladen) : "")), k.fehler && h("div", {class: "kasten schlecht", style: "margin-top:12px"}, h("b", {}, "Letzter Fehler im Betrieb, " + uhr(k.fehler.zeit)), h("pre", {}, k.fehler.text), h("a", {href: "#protokoll/" + datei}, "Im Protokoll ansehen"))] : marke("ruhig", "Neu") })
  setze(e, h("div", {class: "klein reihe", style: "margin-bottom:8px;gap:4px"}, h("a", {href: "#skripte"}, "Alle Skripte"), bereich(() => pfade.skript, () => h("span", {class: "leise"}, pfade.skript.split("/").slice(2, -1).map(o => " / " + o)))),
    h("div", {class: "seitenkopf"}, h("div", {}, h("h1", {}, datei), h("div", {style: "margin-top:8px"}, kopfzeile)), h("div", {class: "reihe"}, zustand, verwerfen, loeschen, a.plan && knopf("Im Baukasten öffnen", () => oeffne(a.plan, datei, {skript: a.blob, test: b.blob})), knopf("KI fragen", () => frageKi({text, uebernimm: neu => { for (const k in neu) eds[k].setze(neu[k]); zu(neu.skript != null ? "skript" : "test") }})), h("a", {class: "knopf", href: "#doku", target: "_blank", title: "Alle Befehle mit Beispielen, in einem neuen Tab"}, "Doku"), knopf("Nur testen", pruefe), knopf("Testen und live schalten", speichere, {art: "haupt", titel: "Strg+S"}))),
    h("div", {class: "reiter", role: "tablist"}, ["skript", "test"].map(k => reiter[k] = h("button", {type: "button", role: "tab", onclick: () => zu(k)}, k === "skript" ? "Skript" : "Test dazu"))),
    ["skript", "test"].map(k => felder[k] = h("div", {class: "editor", role: "tabpanel"})), h("div", {style: "margin-top:16px"}, ergebnis), kasten)
  for (const k of ["skript", "test"]) eds[k] = editor({eltern: felder[k], inhalt: text[k], sprache: "python", pfad: pfade[k], beiSpeichern: () => speichere(), beiAenderung: t => { text[k] = t; setze(ergebnis); merke() }})
  zu("skript"); merke()
  s.neu = () => { kopfzeile.neu(); kasten.neu() }; s.ende = () => { for (const k in eds) eds[k].weg() }
}

// ---------- Live ----------
BAU.live = (e, s, filter = "") => live(e, s, {filter, kopf, status: () => status, hole, uebersetze, sende, kopiere, grenzwert: topic => grenzwert({topic}, hole)})

// ---------- Doku ----------
BAU.doku = (e, s, befehl) => doku(e, befehl, {kopf, aktuell: () => seite === s})

// ---------- Szenen ----------
BAU.szenen = (e, s, teil, name) => szenen(e, s, teil, name, {kopf, status: () => status})

// ---------- Topics ----------
BAU.topics = async (e, s, teil, wort) => {
  if (teil === "suche") teil = ""
  // Vereinheitlichen braucht man selten, deshalb liegt es eine Ebene tiefer hinter „⋯“
  const tiefer = ["tabelle", "befehle"].includes(teil)
  const reiter = h("div", {class: "reiter", role: "tablist"}, (tiefer ? [["tabelle", "Vereinheitlicht"], ["befehle", "Befehle"]] : [["", "Am Broker"], ["statistik", "Statistik"]]).map(([k, t]) => h("button", {type: "button", role: "tab", "aria-selected": String((teil || "") === k), onclick: () => location.hash = "topics" + (k && "/" + k)}, t)))
  const zurueck = h("a", {class: "zurueck", href: "#topics"}, bild("zurueck"), "Alle Topics")
  let tab = await api("tabellen")
  if (seite !== s) return
  const nachladen = async () => { tab = await api("tabellen"); await hole(); zeige() }
  if (teil === "tabelle") {
    setze(e, zurueck, kopf("Vereinheitlichen", "Diese alten Topics werden in ein einheitliches Format übersetzt. Automationen nutzen nur die neuen.", knopf("Übersetzung hinzufügen", () => uebersetze({}, nachladen), {art: "haupt"})), reiter,
      tab.werte.length ? h("ul", {class: "liste"}, tab.werte.map(w => h("li", {}, h("button", {type: "button", class: "haupt-text", onclick: () => uebersetze(w, nachladen, w.nach)}, h("b", {class: "mono"}, w.nach), h("span", {}, `aus ${w.von}${w.feld ? ", Feld " + w.feld : ""}`)), h("span", {class: "leise klein"}, {zahl: "Zahl", schalter: "Schalter", text: "Text"}[w.typ]), w.stumm_nach && h("span", {class: "leise klein"}, `überwacht, ${dauer(w.stumm_nach)}`))))
        : h("div", {class: "leer"}, h("h2", {}, "Noch nichts vereinheitlicht"), h("p", {}, "Wähle unter „Am Broker“ ein Topic aus und gib ihm über „⋯“ einen einheitlichen Namen. Das alte Topic bleibt bestehen."), h("a", {class: "knopf", href: "#topics"}, "Topics am Broker ansehen")))
    return
  }
  if (teil === "befehle") {
    setze(e, zurueck, kopf("Vereinheitlichen", "Befehle an haus/…/set gehen übersetzt an das jeweilige Gerät.", knopf("Befehl hinzufügen", () => befehl({}, nachladen), {art: "haupt"})), reiter,
      tab.befehle.length ? h("ul", {class: "liste"}, tab.befehle.map(w => h("li", {}, h("button", {type: "button", class: "haupt-text", onclick: () => befehl(w, nachladen, w.von)}, h("b", {class: "mono"}, w.von), h("span", {}, "an " + w.nach)), h("span", {class: "leise klein"}, w.werte ? Object.keys(w.werte).join(", ") : "unverändert"))))
        : h("div", {class: "leer"}, h("h2", {}, "Noch keine Befehle"), h("p", {}, "Damit ein Skript eine Lampe schalten kann, braucht es hier einen Eintrag von haus/…/set zum Topic der Lampe.")))
    return
  }
  if (teil === "statistik") return statistik(e, s, reiter)
  const suche = h("input", {type: "search", placeholder: "Topics durchsuchen, zum Beispiel bad temp", "aria-label": "Topics durchsuchen", value: wort || "", oninput: () => { clearTimeout(suche.t); suche.t = setTimeout(lade, 200) }})
  const liste = h("div"), zahl = h("p", {class: "leise klein", style: "margin:10px 0"}), detail = h("aside", {class: "detail", hidden: true})
  const nachVon = Object.groupBy ? Object.groupBy(tab.werte, w => w.von) : tab.werte.reduce((m, w) => ((m[w.von] ||= []).push(w), m), {})
  let gewaehlt = null, laedt = false, zeilen = new Map()
  async function lade() {
    if (laedt) return; laedt = true
    try {
      const d = await api("topics?suche=" + encodeURIComponent(suche.value))
      if (seite !== s) return
      setze(zahl, d.gesamt ? `${mehrzahl(d.treffer, "Topic", "Topics")}${d.treffer > d.topics.length ? `, die ersten ${d.topics.length} werden gezeigt` : ""}` : "")
      const neu = new Map()
      for (const t of d.topics) {
        let z = zeilen.get(t.topic)
        if (!z) { const n = h("span", {class: "n"}, t.topic, nachVon[t.topic]?.map(w => h("small", {}, "wird zu " + w.nach))), w = h("span", {class: "w"}), a = h("span", {class: "a"}); z = h("button", {type: "button", class: "topic", "aria-pressed": "false", onclick: () => waehle(t.topic)}, n, w, a); z.w = w; z.a = a }
        if (z.w.textContent !== t.wert) z.w.textContent = t.wert
        const alter = t.retained && t.anzahl === 1 ? "gespeichert" : vor(t.zeit)
        if (z.a.textContent !== alter) z.a.textContent = alter
        neu.set(t.topic, z)
      }
      if ([...neu.keys()].join("\n") !== [...zeilen.keys()].join("\n") || !liste.childElementCount)
        setze(liste, neu.size ? [...neu.values()] : h("div", {class: "leer"}, d.gesamt ? [h("h2", {}, "Kein Treffer"), h("p", {}, "Mehrere Wörter schränken die Suche weiter ein.")] : !status.mqtt.eingerichtet ? [h("h2", {}, "Kein Broker verbunden"), h("a", {class: "knopf haupt", href: "#einstellungen/mqtt"}, "Broker verbinden")] : [h("h2", {}, status.mqtt.verbunden ? "Noch keine Nachrichten" : "Keine Verbindung zum Broker"), h("p", {}, status.mqtt.fehler || "Sobald ein Gerät etwas sendet, erscheint es hier.")]))
      zeilen = neu
      if (gewaehlt) await zeigeDetail(gewaehlt)
    } catch { /* die Statusleiste meldet Verbindungsprobleme */ } finally { laedt = false }
  }
  const waehle = t => { gewaehlt = t; detail.hidden = false; detail.alt = null; for (const [k, z] of zeilen) z.setAttribute("aria-pressed", k === t); zeigeDetail(t).then(() => innerWidth < 1080 && detail.scrollIntoView({block: "nearest"})).catch(() => {}) }
  async function zeigeDetail(name) {
    const t = await api("topic?name=" + encodeURIComponent(name))
    if (name !== gewaehlt || detail.alt === t.wert + t.zeit) return
    detail.alt = t.wert + t.zeit
    let schoen = t.wert; try { const j = JSON.parse(t.wert); if (typeof j === "object") schoen = JSON.stringify(j, null, 2) } catch { /* kein JSON */ }
    setze(detail, h("div", {class: "name"}, name), h("div", {class: "leise klein"}, `${t.retained && t.anzahl === 1 ? "Gespeicherte Nachricht" : "Zuletzt " + uhr(t.zeit)}, ${mehrzahl(t.anzahl, "Nachricht", "Nachrichten")} seit dem Start`), h("pre", {class: "nachricht"}, schoen),
      t.statistik && h("div", {class: "klein"}, "Format: ", Object.entries(t.statistik.formate).sort((a, b) => b[1] - a[1]).map(([f, n], i, l) => (i ? ", " : "") + f + (l.length > 1 ? ` (${zahlText(n)})` : "")), t.statistik.takt && h("div", {class: "leise"}, "Im Mittel alle " + takte(t.statistik.takt))),
      nachVon[name]?.map(w => h("div", {class: "klein"}, "Wird zu ", h("b", {class: "mono"}, w.nach))),
      h("div", {class: "reihe"}, !t.binaer && knopf("Nachricht senden", () => sende(name, t.wert)), knopf("Name kopieren", () => kopiere(name)), !t.binaer && mehr("Mehr zu " + name, [["Grenzwert überwachen", () => grenzwert({topic: name}, nachladen)], ...(name.startsWith("haus/") ? [] : [["Topic vereinheitlichen", () => uebersetze({von: name, roh: t.wert}, nachladen)]])])))
  }
  setze(e, kopf("Topics", "Alles, was gerade über den Broker läuft.", mehr("Mehr zu Topics", [["Vereinheitlichte Topics", () => location.hash = "topics/tabelle"], ["Befehle an Geräte", () => location.hash = "topics/befehle"]])), reiter, h("div", {class: "topics"}, h("div", {}, suche, zahl, liste), detail))
  s.neu = lade; await lade()
}
const zahlText = n => n.toLocaleString("de-DE")
const anzahl = (n, eins, viele) => `${zahlText(n)} ${n === 1 ? eins : viele}`
const takte = s => s < 1 ? "Sekunde oder öfter" : s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : s < 172800 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} Tage`
async function zeigeText(text, name) {
  try { await navigator.clipboard.writeText(text); hinweis(`Kopiert, ${zahlText(text.length)} Zeichen`) } catch {
    const t = h("textarea", {rows: 16, readonly: true, onfocus: () => t.select()}); t.value = text
    dialog("Text kopieren", [h("p", {}, "Der Browser erlaubt das Kopieren hier nicht. Der Text ist markiert, drücke Strg+C."), feld(name, t)], {ja: "Schließen", nur: true, tun: () => true}); t.focus()
  }
}
const fuerKi = async () => zeigeText((await api("statistik/text")).text, "Statistik als Text")
async function statistik(e, s, reiter) {
  const link = (t, text = t) => h("a", {class: "mono", href: "#topics/suche/" + encodeURIComponent(t)}, text)
  const tabelle = (spalten, zeilen) => h("div", {class: "tabelle"}, h("table", {}, h("thead", {}, h("tr", {}, spalten.map(([t, z]) => h("th", {scope: "col", class: z ? "zahl" : ""}, t)))), h("tbody", {}, zeilen.map(z => h("tr", {}, z.map((x, i) => h("td", {class: spalten[i][1] ? "zahl" : ""}, x)))))))
  const block = (titel, text, ...kinder) => h("section", {class: "abschnitt"}, h("h2", {}, titel), text && h("p", {class: "leise klein", style: "margin:-6px 0 12px"}, text), kinder)
  const inhaltS = h("div"); let zuletzt = 0, offen = new Set()
  async function lade() {
    if (Date.now() - zuletzt < 10000) return; zuletzt = Date.now()
    const d = await api("statistik"); if (seite !== s) return
    if (!d.topics) { setze(inhaltS, h("div", {class: "leer"}, h("h2", {}, "Noch nichts gezählt"), h("p", {}, status.mqtt.eingerichtet ? "Sobald ein Gerät etwas sendet, erscheint es hier." : "RUSH zählt mit, sobald der Broker verbunden ist."), !status.mqtt.eingerichtet && h("a", {class: "knopf haupt", href: "#einstellungen/mqtt"}, "Broker verbinden"))); return }
    setze(inhaltS, h("p", {}, h("b", {}, anzahl(d.topics, "Topic", "Topics")), ` und ${anzahl(d.nachrichten, "Nachricht", "Nachrichten")} seit ${new Date(d.seit * 1000).toLocaleString("de-DE", {day: "numeric", month: "long", hour: "2-digit", minute: "2-digit"})}. Zurzeit etwa ${zahlText(Math.round(d.je_minute))} je Minute.`),
      d.uebergangen > 0 && h("p", {class: "kasten achtung", style: "margin-top:12px"}, "Mehr als 10.000 Topics. Weitere werden nicht mehr gezählt."),
      block("Auffälligkeiten", null, d.auffaellig.length ? h("ul", {class: "liste"}, d.auffaellig.map(a => h("li", {}, h("div", {class: "haupt-text"}, h("b", {}, a.titel), h("span", {}, a.text), a.topics.length > 0 && h("details", {class: "klein", open: offen.has(a.titel), ontoggle: ev => offen[ev.target.open ? "add" : "delete"](a.titel)}, h("summary", {}, "Topics ansehen"), a.topics.map(t => h("div", {}, link(t))), a.anzahl > a.topics.length && h("div", {class: "leise"}, `und ${zahlText(a.anzahl - a.topics.length)} weitere`))), h("span", {class: "leise klein"}, a.topics.length ? anzahl(a.anzahl, "Topic", "Topics") : `${a.anzahl} Schreibweisen`)))) : h("p", {class: "leise"}, "Nichts gefunden, die Formate sind einheitlich.")),
      block("Formate", "Felder sind einzelne Werte innerhalb von JSON-Nachrichten.", tabelle([["Format"], ["Topics", 1], ["Felder", 1], ["Beispiele"]], d.formate.map(f => [f.name, zahlText(f.topics), zahlText(f.felder), f.beispiele.map(b => h("div", {}, link(b.topic), b.feld && h("span", {class: "leise"}, ` ${b.feld}`)))]))),
      block("Bereiche", "Der erste Teil des Topic-Namens zeigt meist, welches System sendet.", tabelle([["Bereich"], ["Topics", 1], ["Nachrichten", 1], ["Häufigste Formate"], ["Zuletzt"]], d.bereiche.map(b => [link(b.name + "/", b.name), zahlText(b.topics), zahlText(b.nachrichten), b.formate.join(", "), b.zuletzt ? vor(b.zuletzt) : "nur gespeichert"]))),
      d.haeufig.length > 0 && block("Die aktivsten Topics", null, tabelle([["Topic"], ["Nachrichten", 1], ["Im Mittel alle", 1]], d.haeufig.map(t => [link(t.topic), zahlText(t.anzahl), t.takt ? takte(t.takt) : ""]))))
  }
  setze(e, kopf("Topics", "Was über den Broker läuft und in welcher Schreibweise.", knopf("Für KI kopieren", ev => mache(ev, fuerKi), {art: "haupt", titel: "Kompakter Text mit allen Topics, Formaten und Beispielen"}), h("a", {class: "knopf", href: "api/statistik/export", download: "", title: "Alle Topics mit Formaten, Feldern und Beispielen als JSON"}, "Herunterladen"),
    knopf("Neu beginnen", () => frage("Statistik neu beginnen?", "Alle Zählungen werden gelöscht. Skripte und Übersetzungen bleiben.", "Neu beginnen", async () => { await api("statistik/zuruecksetzen", {}); zuletzt = 0; await lade() }), {art: "blass"})), reiter, inhaltS)
  s.neu = () => lade().catch(() => { zuletzt = 0 }); await lade()
}
const kopiere = async t => { try { await navigator.clipboard.writeText(t); hinweis("Kopiert") } catch { hinweis("Kopieren geht nur über HTTPS", true) } }
/** Restzeit zum Mitlesen: 0:42, 12:05, 3:07 Std. */
const restzeit = s => { s = Math.max(0, Math.round(s)); const zwei = n => String(n).padStart(2, "0"); return s < 3600 ? `${Math.floor(s / 60)}:${zwei(s % 60)} min` : s < 172800 ? `${Math.floor(s / 3600)}:${zwei(Math.floor(s % 3600 / 60))} Std.` : `${Math.floor(s / 86400)} Tage` }
const spanne = s => s < 60 ? `${Math.max(1, Math.round(s))} s` : s < 3600 ? `${Math.round(s / 60)} min` : restzeit(s)
const grundtext = g => /refused/i.test(g) ? "Verbindung abgelehnt" : g.replace(/^(\d+) s keine/, (_, s) => dauer(+s) + " keine").replace(/^seit (\d+) s kein/, (_, s) => dauer(+s) + " kein")
const dauer = s => s % 86400 === 0 ? mehrzahl(s / 86400, "Tag", "Tage") : s % 3600 === 0 ? mehrzahl(s / 3600, "Stunde", "Stunden") : s % 60 === 0 ? mehrzahl(s / 60, "Minute", "Minuten") : s + " s"
function sende(topic, wert) {
  const t = h("input", {value: topic, required: true}), w = h("textarea", {rows: 4}), b = haken("Am Broker speichern", false, "Neue Empfänger bekommen den Wert dann sofort (retained)")
  w.value = wert
  dialog("Nachricht senden", [feld("Topic", t), feld("Nachricht", w), b], {ja: "Senden", tun: async () => { await api("senden", {topic: t.value, wert: w.value, behalten: b.eingabe.checked}); hinweis("Gesendet") }})
}
const SCHALT = /^(on|off|true|false|an|aus|ein|open|closed|offen|zu|online|offline|yes|no|ja|nein)$/i
function uebersetze(w, danach, alt) {
  const o = w.optionen || {}
  const von = h("input", {value: w.von || "", required: true, spellcheck: "false", placeholder: "tele/bad/SENSOR"}), nach = h("input", {value: w.nach || "haus/", required: true, pattern: "haus/[^#+\\s]+", spellcheck: "false", title: "Beginnt mit haus/"})
  const roh = h("textarea", {rows: 3, required: true}); roh.value = w.roh ?? w.beispiele?.[0]?.roh ?? ""
  const feldwahl = h("select"), feldzeile = feld("Welcher Wert aus der Nachricht?", feldwahl)
  const typ = h("select", {}, [["zahl", "Zahl"], ["schalter", "Schalter (ON/OFF)"], ["text", "Text"]].map(([k, t]) => h("option", {value: k, selected: k === w.typ}, t)))
  const z = (v, p) => h("input", {inputmode: "decimal", value: v ?? "", placeholder: p})
  const faktor = z(o.faktor, "1"), versatz = z(o.versatz, "0"), min = z(o.min, "keine"), max = z(o.max, "keine")
  const an = h("input", {value: (o.an || []).join(", "), placeholder: "on, true, 1, open"}), aus = h("input", {value: (o.aus || []).join(", "), placeholder: "off, false, 0, closed"})
  const stumm = h("select", {}, [["", "Nicht überwachen"], [300, "Alarm nach 5 Minuten"], [900, "Alarm nach 15 Minuten"], [3600, "Alarm nach 1 Stunde"], [21600, "Alarm nach 6 Stunden"], [86400, "Alarm nach 1 Tag"]].map(([k, t]) => h("option", {value: k, selected: String(k) === String(w.stumm_nach ?? "")}, t)))
  if (w.stumm_nach && !stumm.querySelector(":checked")?.value) stumm.append(h("option", {value: w.stumm_nach, selected: true}, "Alarm nach " + dauer(w.stumm_nach)))
  const zahlen = h("div", {class: "zwei"}, feld("Faktor", faktor, "0,1 macht aus 215 die 21,5"), feld("Versatz", versatz), feld("Kleinster gültiger Wert", min), feld("Größter gültiger Wert", max)), schalt = h("div", {class: "zwei"}, feld("Heißt ON", an, "Mit Komma getrennt"), feld("Heißt OFF", aus, "Mit Komma getrennt"))
  const melde = sofortHaken(w), haengt = haengtAb(w, alt && "geraet/" + alt.replace("haus/", "")), meldeZeile = () => melde.hidden = haengt.hidden = !stumm.value; stumm.addEventListener("change", meldeZeile); meldeZeile()
  const zeigt = h("div", {class: "kasten", "aria-live": "polite"}); let ergebnis = null, lauf = 0
  const num = e => { const t = e.value.trim().replace(",", "."); if (!t) return undefined; if (isNaN(t)) throw new Error(`„${e.value}“ ist keine Zahl`); return Number(t) }
  const worte = e => { const l = e.value.split(",").map(x => x.trim()).filter(Boolean); return l.length ? l : undefined }
  const eintrag = () => {
    const opt = typ.value === "zahl" ? {faktor: num(faktor), versatz: num(versatz), min: num(min), max: num(max), stellen: o.stellen} : typ.value === "schalter" ? {an: worte(an), aus: worte(aus)} : {}
    const p = Object.fromEntries(Object.entries(opt).filter(([, v]) => v !== undefined))
    return {von: von.value.trim(), ...(feldwahl.value && !feldzeile.hidden ? {feld: feldwahl.value} : {}), nach: nach.value.trim(), typ: typ.value, ...(Object.keys(p).length ? {optionen: p} : {}), ...(stumm.value ? {stumm_nach: Number(stumm.value), ...sofortWert(melde), ...haengt.wert()} : {})}
  }
  const rate = v => typeof v === "number" || /^-?[\d.,]+\s*\S{0,5}$/.test(v) ? "zahl" : typeof v === "boolean" || SCHALT.test(v) ? "schalter" : "text"
  const felderNeu = wahl => { const f = flach(roh.value); feldzeile.hidden = !f.length; setze(feldwahl, f.map(x => h("option", {value: x.feld, selected: x.feld === wahl}, `${x.feld} = ${x.wert}`))); if (!wahl && f.length) { const erste = f.find(x => rate(x.wert) !== "text" && !/time|id$/i.test(x.feld)); if (erste) feldwahl.value = erste.feld } }
  const wert = () => feldzeile.hidden ? roh.value.trim() : flach(roh.value).find(x => x.feld === feldwahl.value)?.wert
  const rechne = async () => {
    zahlen.hidden = typ.value !== "zahl"; schalt.hidden = typ.value !== "schalter"
    const nr = ++lauf; let r
    try { r = roh.value.trim() ? await api("vorschau", {eintrag: eintrag(), roh: roh.value}) : {ok: false, fehler: "Füge eine echte Nachricht ein"} } catch (f) { r = {ok: false, fehler: f.message} }
    if (nr !== lauf) return
    ergebnis = r
    setze(zeigt, r.ok ? h("div", {}, "Ergebnis: ", h("b", {class: "mono"}, String(r.wert))) : marke("achtung", r.fehler))
  }
  felderNeu(w.feld)
  if (!w.typ && roh.value) typ.value = rate(wert())
  const inhalt = h("div", {style: "display:grid;gap:16px"}, feld("Altes Topic", von), feld("Beispielnachricht", roh, "Wird als Test gespeichert"), feldzeile, h("div", {class: "zwei"}, feld("Art", typ), feld("Bei Funkstille", stumm)), melde, feld("Neues Topic", nach, "Nach dem Muster haus/raum/größe, zum Beispiel haus/bad/temperatur"), h("details", {open: !!w.optionen}, h("summary", {}, "Umrechnen und prüfen"), h("div", {style: "margin-top:12px"}, zahlen, schalt)), haengt, zeigt)
  roh.addEventListener("input", () => { felderNeu(feldwahl.value); if (!w.typ) typ.value = rate(wert()) }); feldwahl.addEventListener("change", () => { if (!w.typ) typ.value = rate(wert()) })
  inhalt.addEventListener("input", rechne); inhalt.addEventListener("change", rechne); rechne()
  dialog(alt ? "Übersetzung ändern" : "Topic vereinheitlichen", inhalt, {ja: "Testen und live schalten",
    links: alt && (zu => knopf("Löschen", ev => mache(ev, async () => { if (fertig(await api("tabellen/werte", {eintrag: null, alt}), "Gelöscht")) { zu(); await danach() } }), {art: "blass gefahr"})),
    tun: async () => { await rechne(); if (!ergebnis?.ok) throw new Error(ergebnis?.fehler || "Bitte die Beispielnachricht prüfen"); const weitere = (w.beispiele || []).slice(1); if (!fertig(await api("tabellen/werte", {eintrag: {...eintrag(), beispiele: [{roh: roh.value, wert: ergebnis.wert}, ...weitere]}, alt}))) return false; await danach() }})
}
function befehl(w, danach, alt) {
  const von = h("input", {value: w.von || "haus/", required: true, pattern: "haus/[^#+\\s]+/set", title: "Form: haus/…/set", spellcheck: "false"}), nach = h("input", {value: w.nach || "", required: true, placeholder: "zigbee2mqtt/flur_licht/set", spellcheck: "false"})
  const text = v => typeof v === "object" ? JSON.stringify(v) : v
  const zeilen = h("div", {style: "display:grid;gap:8px"}), zeile = (k = "", v = "") => zeilen.append(h("div", {class: "reihe", style: "flex-wrap:nowrap"}, h("input", {value: k, placeholder: "ON", "aria-label": "Einheitlicher Wert", style: "flex:1 1 90px"}), h("input", {value: v, placeholder: '{"state":"ON"}', "aria-label": "Nachricht an das Gerät", style: "flex:3 1 160px"})))
  const direkt = haken("Wert unverändert weitergeben", !!alt && !w.werte, null, () => bereichW.hidden = direkt.eingabe.checked)
  if (w.werte) Object.entries(w.werte).forEach(([k, v]) => zeile(k, text(v))); else { zeile("ON", "ON"); zeile("OFF", "OFF") }
  const bereichW = h("div", {hidden: !!alt && !w.werte, style: "display:grid;gap:10px"}, h("div", {}, h("h3", {}, "Was bekommt das Gerät?"), h("p", {class: "hilfe"}, "Links der einheitliche Wert, rechts die Nachricht an das Gerät")), zeilen, h("div", {}, knopf("Zeile hinzufügen", () => zeile())))
  dialog(alt ? "Befehl ändern" : "Befehl hinzufügen", [feld("Einheitliches Topic", von, "Form: haus/raum/gerät/set"), feld("Topic des Geräts", nach), direkt, bereichW], {ja: "Testen und live schalten",
    links: alt && (zu => knopf("Löschen", ev => mache(ev, async () => { if (fertig(await api("tabellen/befehle", {eintrag: null, alt}), "Gelöscht")) { zu(); await danach() } }), {art: "blass gefahr"})),
    tun: async () => {
      const werte = {}
      for (const z of zeilen.children) { const [k, v] = [...z.children].map(x => x.value.trim()); if (!k) continue; let n = v; if (/^[{[]/.test(v)) try { n = JSON.parse(v) } catch { throw new Error(`Die Nachricht zu ${k} ist kein gültiges JSON`) } werte[k] = n }
      if (!direkt.eingabe.checked && !Object.keys(werte).length) throw new Error("Mindestens einen Wert eintragen")
      if (!fertig(await api("tabellen/befehle", {eintrag: {von: von.value.trim(), nach: nach.value.trim(), ...(direkt.eingabe.checked ? {} : {werte})}, alt}))) return false
      await danach()
    }})
}

// ---------- Überwachung ----------
BAU.ueberwachung = async (e, s) => {
  let tab = await api("tabellen")
  if (seite !== s) return
  const danach = async () => { tab = await api("tabellen"); await hole(); teil.forEach(t => t.neu()) }
  // Die Restzeit läuft im Sekundentakt weiter, ohne dass die Liste dafür neu gemalt wird
  const uhren = new Map(), ticke = () => { for (const [k, t] of uhren) {
    if (!t.isConnected) { uhren.delete(k); continue }
    const w = status.wache.find(w => w.art + w.name === k); if (!w) continue
    const rest = w.alarm_um && w.alarm_um - Date.now() / 1000 - versatz, knapp = rest != null && (w.fehler || rest < w.stumm_nach / 5)
    t.className = "frist klein " + (knapp ? "knapp" : "leise")
    setze(t, w.art === "grenzwert" ? (w.zustand === "ok" || w.zustand === "unbekannt" ? w.wert : w.grund) : w.art === "dienst" ? w.zustand === "gestört" ? grundtext(w.grund || "") : w.fehler ? `${w.fehler} von ${w.fehlversuche} Fehlversuchen, Alarm in ${restzeit(rest)}` : w.geprueft ? "Geprüft " + vor(w.geprueft - versatz) : ""
      : w.zustand === "gestört" ? `Alarm nach ${dauer(w.stumm_nach)}` : rest == null ? "Wartet auf Verbindung" : [`Alarm in ${restzeit(rest)}`, h("progress", {max: w.stumm_nach, value: Math.max(0, Math.min(w.stumm_nach, rest)), "aria-hidden": "true"})])
  } }
  const wann = t => new Date(t * 1000).toLocaleString("de-DE", {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}), offen = new Set()
  const verlauf = w => !w.anzahl ? h("span", {class: "klein"}, "Kein Alarm") : h("details", {class: "alarme", open: offen.has(w.art + w.name), ontoggle: ev => ev.target.open ? offen.add(w.art + w.name) : offen.delete(w.art + w.name)},
    h("summary", {}, `${mehrzahl(w.anzahl, "Alarm", "Alarme")}, zuletzt ${wann(w.alarme[0].beginn)}`),
    h("ul", {}, w.alarme.map(a => h("li", {}, h("b", {}, wann(a.beginn)), a.ende ? ` für ${spanne(a.ende - a.beginn)}` : " dauert noch an", a.grund && ", " + grundtext(a.grund)))),
    w.anzahl > w.alarme.length && h("p", {}, `Die neuesten ${w.alarme.length} aus einem Jahr.`))
  const schweige = async (pfad, minuten) => { await api("stumm", {pfad, minuten}); await hole(); teil.forEach(t => t.neu()); hinweis(minuten ? "Stummgeschaltet" : "Meldungen kommen wieder") }
  const dauern = (pfad, stumm) => [...[["1 Stunde", 60], ["8 Stunden", 480], ["1 Tag", 1440], ["1 Woche", 10080]].map(([t, m]) => ["Stumm für " + t, () => schweige(pfad, m)]), stumm && ["Nicht mehr stummschalten", () => schweige(pfad, 0)]]
  const zeile = (w, tun) => { const k = w.art + w.name, t = h("span", {title: w.stumm_nach && `Alarm nach ${dauer(w.stumm_nach)} ohne Nachricht`}); uhren.set(k, t)
    return h("li", {class: "zeile"}, h("div", {class: "haupt-text"}, h("button", {type: "button", class: "name", onclick: tun, title: "Bearbeiten"}, h("b", {}, w.name)), h("span", {}, w.art === "dienst" ? w.ziel : h("a", {href: "#live/" + encodeURIComponent(w.ziel), title: "In Live ansehen"}, w.ziel)), zertifikat(w), w.ruhe && h("span", {class: "klein", style: "font-weight:600"}, gross(w.ruhe)), verlauf(w)), h("div", {class: "neben"}, t, w.zeit && h("span", {class: "leise klein"}, "seit " + wann(w.zeit)), wacheMarke(w)), mehr("Mehr zu " + w.name, [["Bearbeiten", tun], ...dauern(w.art + "/" + w.name, w.stumm)])) }
  const zertifikat = w => { const z = w.art === "dienst" && status.wache.find(x => x.art === "zertifikat" && x.name === w.name); return z && (z.zustand === "ok" ? h("span", {}, `Zertifikat gültig bis ${tag(z.bis)}`) : h("span", {style: `color:var(--${z.zustand === "warnung" ? "achtung" : "schlecht"});font-weight:600`}, `Zertifikat ${z.grund}`)) }
  const fest = ({alarm_um, geprueft, fehler, grund, wert, ...w}) => w
  const sortiert = art => status.wache.filter(w => w.art === art).map(fest).sort((a, b) => SCHWERE.indexOf(b.zustand) - SCHWERE.indexOf(a.zustand) || a.name.localeCompare(b.name))
  const teil = [bereich(() => [sortiert("dienst"), sortiert("zertifikat")], () => { const l = sortiert("dienst"); return l.length ? h("ul", {class: "liste wache"}, l.map(w => zeile(w, () => dienst(tab.dienste.find(d => d.name === w.name) || {}, danach, w.name)))) : h("div", {class: "leer"}, h("p", {}, "Noch kein Dienst eingetragen.")) }),
    bereich(() => [sortiert("gruppe"), status.neustart, status.mqtt.nur_lesen], () => { const l = sortiert("gruppe"), n = status.neustart; return [l.length ? h("ul", {class: "liste wache"}, l.map(w => zeile(w, () => gruppe(tab.gruppen.find(g => g.name === w.name) || {}, danach, w.name)))) : h("div", {class: "leer"}, h("p", {}, "Noch keine Gruppe eingetragen.")),
      l.some(w => w.neustart) && h("p", {class: "leise klein", style: "margin-top:10px"}, !n.an ? ["Der Neustart des Brokers ist noch nicht eingerichtet. ", h("a", {href: "#einstellungen/neustart"}, "Einrichten")] : status.mqtt.nur_lesen ? "Solange „Nur zuhören“ an ist, startet RUSH den Broker nicht neu." : n.fehler ? "Letzter Neustart des Brokers fehlgeschlagen: " + n.fehler : n.letzter ? "Broker zuletzt neu gestartet " + vor(n.letzter) : "RUSH startet den Broker bei Funkstille neu.")] }),
    bereich(() => sortiert("geraet"), () => { const l = sortiert("geraet"); return l.length ? h("ul", {class: "liste wache"}, l.map(w => zeile(w, () => { const x = tab.werte.find(y => y.nach === "haus/" + w.name); if (x) uebersetze(x, danach, x.nach) }))) : h("div", {class: "leer"}, h("p", {}, "Wähle unter Topics ein Topic aus, dann „⋯“ und „Topic vereinheitlichen“. Mit einer Zeit bei „Bei Funkstille“ erscheint das Gerät hier.")) })]
  teil.push(bereich(() => sortiert("grenzwert"), () => { const l = sortiert("grenzwert"); return l.length ? h("ul", {class: "liste wache"}, l.map(w => zeile(w, () => grenzwert(tab.grenzwerte.find(g => g.name === w.name) || {}, danach, w.name)))) : h("div", {class: "leer"}, h("p", {}, "Noch kein Grenzwert eingetragen. RUSH meldet damit zum Beispiel leere Batterien oder eine zu warme Gefriertruhe.")) }))
  teil.push(bereich(() => tab.wartung, () => h("ul", {class: "liste"}, tab.wartung.map(w => h("li", {}, h("div", {class: "haupt-text"}, h("button", {type: "button", class: "name", title: "Bearbeiten", onclick: () => wartung(w, danach, w.name)}, h("b", {}, w.name)),
    h("span", {}, w.fuer ? w.fuer.map(p => p.slice(p.indexOf("/") + 1)).join(", ") : "Alles")), h("span", {class: "leise klein"}, `${w.tage ? w.tage.map(t => TAGE[t]).join(", ") : "Täglich"}, ${w.von} bis ${w.bis} Uhr`))))))
  teil.push(bereich(() => status.stumm_bis, () => status.stumm_bis && h("div", {class: "kasten", style: "margin-bottom:16px"}, h("b", {}, `Die ganze Überwachung ist stumm bis ${wann(status.stumm_bis)}`), h("div", {}, knopf("Nicht mehr stummschalten", ev => mache(ev, () => schweige("*", 0)))))))
  const offeneHosts = new Set(), hostMenue = x => { const w = status.wache.find(w => w.art === "host" && w.name === x.name); return [w?.ruhe && h("span", {class: "klein", style: "font-weight:600"}, gross(w.ruhe)), mehr("Mehr zu " + x.name, dauern("host/" + x.name, w?.stumm))] }
  const hosts = bereich(() => [status.hosts.map(({zeit, ...x}) => x.zustand === "ok" ? x : {...x, zeit}), sortiert("host").map(w => [w.ruhe, w.stumm])], () => hostListe(status.hosts, offeneHosts, danach, hostMenue))
  teil.push(bereich(() => status.alarme_zurueckgesetzt, () => h("p", {class: "leise klein", style: "margin-bottom:24px"}, status.alarme_zurueckgesetzt ? `Alarme zuletzt zurückgesetzt: ${datum(status.alarme_zurueckgesetzt * 1000)}` : "Alarme noch nie zurückgesetzt")))
  const zurueck = () => frage("Alarme zurücksetzen?", "Vergangene Alarme verschwinden aus der Liste. Was gerade gestört ist, bleibt stehen.", "Zurücksetzen", async () => { await api("alarme/zuruecksetzen", {}); await danach(); hinweis("Alarme zurückgesetzt") })
  setze(e, kopf("Überwachung", "Störungen erscheinen hier und in Home Assistant als Problem-Sensor.", knopf("Dienst hinzufügen", () => dienst({}, danach), {art: "haupt"}), ...seltene("Mehr zur Überwachung", [["Gruppe hinzufügen", () => gruppe({}, danach)],
    ["Alles stummschalten", k => { const r = k.getBoundingClientRect(); menue(r.left, r.bottom + 4, {topic: "Alles stummschalten"}, dauern("*", status.stumm_bis)) }],
    ["Alarme zurücksetzen", zurueck], ["Als Text", () => mache(null, () => alsText(danach)), "Alle Einträge auf einmal bearbeiten"]])),
    teil[5], teil[6], h("section", {}, h("h2", {style: "margin-bottom:10px"}, "Dienste"), teil[0]), h("section", {class: "abschnitt"}, h("h2", {}, "Hosts und Container"), hosts), h("section", {class: "abschnitt"}, h("h2", {}, "Topic-Gruppen"), teil[1]), h("section", {class: "abschnitt"}, h("h2", {}, "Geräte"), teil[2]), h("section", {class: "abschnitt"}, h("div", {class: "reihe", style: "justify-content:space-between;margin-bottom:10px"}, h("h2", {}, "Grenzwerte"), knopf("Grenzwert hinzufügen", () => grenzwert({}, danach))), teil[3]),
    h("section", {class: "abschnitt"}, h("div", {class: "reihe", style: "justify-content:space-between;margin-bottom:10px"}, h("h2", {}, "Wartung"), knopf("Wartung hinzufügen", () => wartung({}, danach))), h("p", {class: "leise klein", style: "margin-bottom:10px"}, "In dieser Zeit kommt keine Meldung, zum Beispiel während der nächtlichen Sicherung."), teil[4]))
  teil.push(hosts); ticke(); const uhrwerk = setInterval(ticke, 1000); s.ende = () => clearInterval(uhrwerk)
  s.neu = () => { teil.forEach(t => t.neu()); ticke() }
}
async function alsText(danach) {
  const pfad = "skripte/tabellen/dienste.yml", d = await api("datei?pfad=" + pfad), text = h("textarea", {rows: 18, spellcheck: "false", style: "font-family:var(--mono);font-size:13px;white-space:pre"}); text.value = d.inhalt || ""
  dialog("Überwachung als Text", [feld("dienste.yml", text)], {ja: "Testen und live schalten",
    tun: async () => { if (!fertig(await api("speichern", {aenderungen: [{pfad, inhalt: text.value, blob: d.blob}]}))) return false; await danach() }})
}
const TAGE = {mo: "Mo", di: "Di", mi: "Mi", do: "Do", fr: "Fr", sa: "Sa", so: "So"}
const WACHARTEN = {dienst: "Dienst", gruppe: "Topic-Gruppe", geraet: "Gerät", grenzwert: "Grenzwert", host: "Host"}
const gross = t => t[0].toUpperCase() + t.slice(1)
/** Auswahl aus allem, was überwacht wird. Was gewählt ist, bleibt auch dann stehen, wenn es gerade fehlt. */
function wachauswahl(titel, gewaehlt, ohne) {
  const alle = new Set([...status.wache.filter(w => WACHARTEN[w.art]).map(w => w.art + "/" + w.name), ...gewaehlt]); alle.delete(ohne)
  const kaesten = [...alle].map(p => { const [art, ...rest] = p.split("/"); return [p, haken(rest.join("/"), gewaehlt.includes(p), WACHARTEN[art])] })
  const e = h("fieldset", {class: "auswahl"}, h("legend", {}, titel), kaesten.map(([, k]) => k))
  e.wert = () => kaesten.filter(([, k]) => k.eingabe.checked).map(([p]) => p)
  return e
}
/** Wovon ein Eintrag abhängt. eigen: sein eigener Pfad, falls es ihn schon gibt */
function haengtAb(e, eigen) {
  const wahl = wachauswahl("Ist davon etwas gestört, kommt nur dessen Meldung", e.haengt_ab || [], eigen)
  const d = h("details", {open: !!e.haengt_ab}, h("summary", {}, "Hängt ab von"), h("div", {style: "margin-top:12px"}, wahl))
  d.wert = () => { const l = wahl.wert(); return l.length ? {haengt_ab: l} : {} }
  return d
}
function wartung(w, danach, alt) {
  const name = h("input", {value: w.name || "", required: true, pattern: "[\\p{L}\\p{N}_\\-]+", title: "Buchstaben, Ziffern, - und _", placeholder: "sicherung"}), von = h("input", {type: "time", value: w.von || "02:00", required: true}), bis = h("input", {type: "time", value: w.bis || "04:00", required: true})
  const tage = Object.entries(TAGE).map(([k, t]) => [k, h("input", {type: "checkbox", checked: !w.tage || w.tage.includes(k)}), t])
  const fuer = h("select", {onchange: () => { auswahl.hidden = !fuer.value }}, h("option", {value: ""}, "Die ganze Überwachung"), h("option", {value: "teil", selected: !!w.fuer}, "Ausgewählte Einträge")), auswahl = wachauswahl("Einträge", w.fuer || [])
  auswahl.hidden = !w.fuer
  dialog(alt ? "Wartung ändern" : "Wartung hinzufügen", [feld("Name", name), h("div", {class: "zwei"}, feld("Von", von), feld("Bis", bis, "Darf am nächsten Tag liegen")),
    h("fieldset", {class: "tage"}, h("legend", {}, "An diesen Tagen beginnt sie"), tage.map(([, e, t]) => h("label", {}, e, t))), feld("Gilt für", fuer), auswahl], {ja: "Testen und live schalten",
    links: alt && (zu => knopf("Löschen", ev => mache(ev, async () => { if (fertig(await api("tabellen/wartung", {eintrag: null, alt}), "Gelöscht")) { zu(); await danach() } }), {art: "blass gefahr"})),
    tun: async () => {
      const an = tage.filter(([, e]) => e.checked).map(([k]) => k), eintraege = auswahl.wert()
      if (!an.length) throw new Fehler("Bitte mindestens einen Tag auswählen")
      if (fuer.value && !eintraege.length) throw new Fehler("Bitte mindestens einen Eintrag auswählen")
      if (!fertig(await api("tabellen/wartung", {eintrag: {name: name.value.trim(), von: von.value, bis: bis.value, ...(an.length < 7 ? {tage: an} : {}), ...(fuer.value ? {fuer: eintraege} : {})}, alt}))) return false
      await danach()
    }})
}
const tag = t => new Date(t * 1000).toLocaleDateString("de-DE", {day: "numeric", month: "short", year: "numeric"})
const sofortHaken = (e, text = "Ausfall sofort melden") => haken(text, e.sofort !== false, "Sonst steht es nur im Tagesbericht.")
const sofortWert = melde => melde.eingabe.checked ? {} : {sofort: false}
function gruppe(g, danach, alt) {
  const name = h("input", {value: g.name || "", required: true, pattern: "[\\p{L}\\p{N}_\\-]+", title: "Buchstaben, Ziffern, - und _", placeholder: "hauptzaehler"}), topic = h("input", {value: g.topic || "", required: true, spellcheck: "false", placeholder: "shelly/status/#"})
  const zeit = h("input", {type: "number", min: 10, max: 604800, value: g.stumm_nach ?? 600, required: true}), neu = haken("Dann den Broker neu starten", !!g.neustart, "Hilft, wenn der Broker hängt. Trennt kurz alle Geräte. Eine Nachricht kommt dann nur, wenn der Neustart nicht hilft."), melde = sofortHaken(g), haengt = haengtAb(g, "gruppe/" + alt)
  dialog(alt ? "Gruppe ändern" : "Topic-Gruppe überwachen", [feld("Name", name), feld("Topics", topic, "Mit # am Ende zählt alles darunter. Es genügt, wenn eines davon sendet."), feld("Alarm nach … Sekunden ohne Nachricht", zeit), neu, melde, haengt], {ja: "Testen und live schalten",
    links: alt && (zu => knopf("Löschen", ev => mache(ev, async () => { if (fertig(await api("tabellen/gruppen", {eintrag: null, alt}), "Gelöscht")) { zu(); await danach() } }), {art: "blass gefahr"})),
    tun: async () => { if (!fertig(await api("tabellen/gruppen", {eintrag: {name: name.value.trim(), topic: topic.value.trim(), stumm_nach: Number(zeit.value), ...(neu.eingabe.checked ? {neustart: true} : {}), ...sofortWert(melde), ...haengt.wert()}, alt}))) return false; await danach() }})
}
function grenzwert(g, danach, alt) {
  const name = h("input", {value: g.name || "", required: true, pattern: "[\\p{L}\\p{N}_\\-]+", title: "Buchstaben, Ziffern, - und _", placeholder: "gefriertruhe"})
  const topics = h("datalist", {id: "grenzwert-topics"}), felder = h("datalist", {id: "grenzwert-felder"}), zeigt = h("div", {class: "kasten", "aria-live": "polite"})
  const topic = h("input", {value: g.topic || "", list: "grenzwert-topics", required: true, spellcheck: "false", autocomplete: "off", placeholder: "haus/keller/gefriertruhe"}), stelle = h("input", {value: g.feld || "", list: "grenzwert-felder", spellcheck: "false", autocomplete: "off"})
  const z = (v, p = "") => h("input", {inputmode: "decimal", value: v ?? "", placeholder: p})
  const num = e => { const t = e.value.trim().replace(",", "."); if (!t) return undefined; if (isNaN(t)) throw new Fehler(`„${e.value}“ ist keine Zahl`); return Number(t) }
  const grenzen = Object.fromEntries(["warnung_ueber", "kritisch_ueber", "warnung_unter", "kritisch_unter"].map(k => [k, z(g[k], "keine")])), abstand = z(g.abstand, "0"), dauerFeld = h("input", {type: "number", min: 0, max: 604800, value: g.dauer ?? 0}), einheit = h("input", {value: g.einheit || "", placeholder: "°C"}), melde = sofortHaken(g, "Kritisches sofort melden"), haengt = haengtAb(g, "grenzwert/" + alt)
  const stellenzeile = feld("Feld in der Nachricht", stelle, "Nur bei JSON, zum Beispiel AM2301.Temperature")
  let lauf = 0, frist
  const sieh = async () => {
    const nr = ++lauf, t = topic.value.trim(), muster = /[#+]/.test(t)
    const bekannte = !t || muster ? [] : (await api("topics?suche=" + encodeURIComponent(t)).catch(() => ({topics: []}))).topics
    const treffer = muster ? (await api("nachrichten?ab=0&suche=" + encodeURIComponent(t)).catch(() => null))?.nachrichten.at(-1) : bekannte.some(x => x.topic === t) ? await api("topic?name=" + encodeURIComponent(t)).catch(() => null) : null
    if (nr !== lauf) return
    if (!muster) setze(topics, bekannte.slice(0, 50).map(x => h("option", {value: x.topic})))
    const f = treffer ? flach(treffer.wert) : []
    setze(felder, f.map(x => h("option", {value: x.feld}, String(x.wert)))); stellenzeile.hidden = !f.length && !stelle.value
    const wert = !treffer ? null : stelle.value.trim() ? f.find(x => x.feld === stelle.value.trim())?.wert : f.length ? null : treffer.wert
    zeigt.hidden = !t
    setze(zeigt, !treffer ? "Zu diesem Topic war noch keine Nachricht zu sehen." : wert == null ? "Diese Nachricht enthält mehrere Werte. Bitte das Feld auswählen." : ["Letzter Wert: ", h("b", {class: "mono"}, String(wert))])
  }
  const bald = () => { clearTimeout(frist); frist = setTimeout(sieh, 250) }
  topic.addEventListener("input", bald); stelle.addEventListener("input", bald); sieh()
  dialog(alt ? "Grenzwert ändern" : "Grenzwert überwachen", [feld("Name", name), feld("Topic", topic, "Mit + oder # gilt die Grenze für viele Topics, zum Beispiel haus/+/batterie"), topics, stellenzeile, felder, zeigt,
    h("div", {class: "zwei"}, feld("Warnung über", grenzen.warnung_ueber), feld("Kritisch über", grenzen.kritisch_ueber), feld("Warnung unter", grenzen.warnung_unter), feld("Kritisch unter", grenzen.kritisch_unter)),
    h("div", {class: "zwei"}, feld("Einheit", einheit), feld("Alarm erst nach … Sekunden", dauerFeld, "Kurze Ausreißer zählen dann nicht")), feld("Abstand für den Rückweg", abstand, "So weit muss der Wert zurückgehen, bis es wieder OK ist"), melde, haengt], {ja: "Testen und live schalten",
    links: alt && (zu => knopf("Löschen", ev => mache(ev, async () => { if (fertig(await api("tabellen/grenzwerte", {eintrag: null, alt}), "Gelöscht")) { zu(); await danach() } }), {art: "blass gefahr"})),
    tun: async () => {
      const werte = Object.fromEntries(Object.entries({...grenzen, abstand}).map(([k, e]) => [k, num(e)]).filter(([k, v]) => v !== undefined && (k !== "abstand" || v)))
      if (!fertig(await api("tabellen/grenzwerte", {eintrag: {name: name.value.trim(), topic: topic.value.trim(), ...(stelle.value.trim() ? {feld: stelle.value.trim()} : {}), ...werte, ...(Number(dauerFeld.value) ? {dauer: Number(dauerFeld.value)} : {}), ...(einheit.value.trim() ? {einheit: einheit.value.trim()} : {}), ...sofortWert(melde), ...haengt.wert()}, alt}))) return false
      await danach()
    }})
}
function dienst(d, danach, alt) {
  const name = h("input", {value: d.name || "", required: true, pattern: "[\\p{L}\\p{N}_\\-]+", title: "Buchstaben, Ziffern, - und _", placeholder: "paperless"}), art = h("select", {}, h("option", {value: "http"}, "Webseite (HTTP)"), h("option", {value: "tcp", selected: !!d.tcp}, "Anderer Dienst (TCP-Port)"))
  const ziel = h("input", {value: d.http || d.tcp || "", required: true, spellcheck: "false"}), alle = h("input", {type: "number", min: 10, max: 86400, value: d.alle ?? 60, required: true}), fehl = h("input", {type: "number", min: 1, max: 100, value: d.fehlversuche ?? 3, required: true})
  const melde = sofortHaken(d), haengt = haengtAb(d, "dienst/" + alt), zert = haken("Vor Ablauf des Zertifikats warnen", d.zertifikat !== false, "14 Tage vorher als Warnung, 3 Tage vorher kritisch. Selbst erstellte Zertifikate zählen nicht.")
  const tipp = () => { ziel.placeholder = art.value === "http" ? "https://paperless.example.org/" : "192.168.1.10:1883"; zert.hidden = art.value !== "http" || /^http:/.test(ziel.value) }; art.onchange = ziel.oninput = tipp; tipp()
  dialog(alt ? "Dienst ändern" : "Dienst hinzufügen", [feld("Name", name), h("div", {class: "zwei"}, feld("Art", art), feld("Adresse", ziel)), h("div", {class: "zwei"}, feld("Prüfen alle … Sekunden", alle), feld("Alarm nach … Fehlversuchen", fehl)), melde, zert, haengt], {ja: "Testen und live schalten",
    links: alt && (zu => knopf("Löschen", ev => mache(ev, async () => { if (fertig(await api("tabellen/dienste", {eintrag: null, alt}), "Gelöscht")) { zu(); await danach() } }), {art: "blass gefahr"})),
    tun: async () => { if (!fertig(await api("tabellen/dienste", {eintrag: {name: name.value.trim(), [art.value]: ziel.value.trim(), ...(alle.value !== "60" ? {alle: Number(alle.value)} : {}), ...(fehl.value !== "3" ? {fehlversuche: Number(fehl.value)} : {}), ...sofortWert(melde), ...haengt.wert(), ...(!zert.hidden && !zert.eingabe.checked ? {zertifikat: false} : {})}, alt}))) return false; await danach() }})
}

// ---------- Laufzeit ----------
BAU.laufzeit = (e, s) => laufzeit(e, s, {kopf, status: () => status, aktuell: () => seite === s})

// ---------- Versionen ----------
const abgleiche = (ev, daten = {}) => mache(ev, async () => { await api("abgleich", daten); await hole(); seite.neu?.(); hinweis("Abgleich fertig") })
BAU.versionen = async (e, s, teil) => {
  const eigenes = teil === "eigenes"
  const gitServer = da => {
    if (!da.length) return h("div", {class: "kasten"}, h("b", {}, "Noch kein Git-Server verbunden"), h("p", {}, "Mit GitHub oder Gitea sind deine Skripte, Szenen und Datenpunkte gesichert, und neue Skripte kommen automatisch."), h("div", {}, h("a", {class: "knopf", href: "#einstellungen"}, "Server verbinden")))
    return h("ul", {class: "liste"}, da.map(([k, v]) => h("li", {}, h("div", {class: "haupt-text"}, h("b", {}, v.name), h("span", {}, v.text || "Abgleich steht aus", v.dateien?.length ? ": " + v.dateien.map(d => d.split("/").pop()).join(", ") : "")),
      v.zustand === "ok" ? marke("gut", "Abgeglichen") : v.zustand === "verfuegbar" ? marke("achtung", "Update verfügbar") : v.zustand ? marke("schlecht", {konflikt: "Entscheidung nötig", abgelehnt: "Abgelehnt", fehler: "Fehler"}[v.zustand]) : marke("ruhig", "Wartet"),
      v.zustand === "verfuegbar" && knopf("Testen und übernehmen", ev => abgleiche(ev, {server: k}), {art: "haupt"}),
      v.zustand === "abgelehnt" && [knopf("Tests ansehen", ev => mache(ev, async () => dialog("Warum abgelehnt?", (await api("abgleich/" + k)) ? pruefung(await api("abgleich/" + k)) : h("p", {}, v.text), {ja: "Schließen", nur: true, tun: () => true}))), knopf("Noch einmal testen", ev => abgleiche(ev, {server: k}))],
      v.zustand === "konflikt" && [knopf("Meinen Stand behalten", () => frage("Meinen Stand behalten?", `Bei den betroffenen Stellen gilt, was hier läuft. Die Fassung von ${v.name} bleibt im Verlauf.`, "Meinen behalten", () => abgleiche(null, {server: k, bevorzugt: "eigen"})), {art: "haupt"}), knopf(`Stand von ${v.name} nehmen`, () => frage(`Stand von ${v.name} nehmen?`, "Bei den betroffenen Stellen gilt die Fassung vom Server. Deine bleibt gesichert.", "Übernehmen", () => abgleiche(null, {server: k, bevorzugt: "fremd"})))])))
  }
  const server = bereich(() => [status.server, status.update, status.quelle], () => {
    if (eigenes) return gitServer(Object.entries(status.server).filter(([, v]) => v.eingerichtet))
    const q = status.quelle
    return q.zustand && h("ul", {class: "liste"}, h("li", {}, h("div", {class: "haupt-text"}, h("b", {}, "Neue Versionen von RUSH"), h("span", {}, q.text)),
      q.zustand === "ok" ? marke("gut", "Abgeglichen") : q.zustand === "verfuegbar" ? marke("achtung", "Update verfügbar") : marke("schlecht", q.zustand === "abgelehnt" ? "Abgelehnt" : "Fehler")))
  })
  const gemeinsam = {stand: () => status.vorgang ? null : status.sha + status.version + status.quelle.text, aktuell: () => seite === s, danach: async () => { await hole(); seite.neu?.() }}
  const v = verlauf(eigenes ? {...gemeinsam, pfad: "aenderungen", art: "breit", leer: "Noch nichts geändert.",
    kopf: x => h("span", {class: "leise klein"}, x.bereiche.join(", ")), marke: x => x.aktuell && marke("gut", "Aktuell"),
    frage: x => [`${x.bereiche.join(" und ")} wiederherstellen?`, `Es gilt wieder der Stand direkt nach „${x.betreff}“. Betroffen ist nur, was diese Änderung berührt hat: ${x.dateien.map(d => d.split("/").pop()).join(", ")}. Spätere Änderungen daran gelten dann nicht mehr, bleiben aber im Verlauf.`, "Testen und wiederherstellen"]}
    : {...gemeinsam, pfad: "versionen", ja: "Zu dieser Version", leer: "Die Liste erscheint nach dem ersten Abgleich mit dem Repository von RUSH.",
      kopf: x => h("span", {class: "nr"}, x.nummer), marke: x => x.live && marke("gut", "Live"),
      frage: x => x.herstellbar && [`Zu Version ${x.nummer} wechseln?`, "RUSH testet diese Version und startet dann neu. Skripte, Szenen und alles andere Eigene bleiben, wie sie sind. Die nächste neue Version kommt wieder von selbst, wenn das Autoupdate an ist.", "Testen und wechseln"]})
  const reiter = h("div", {class: "reiter", role: "tablist"}, [["", "RUSH"], ["eigenes", "Skripte und Szenen"]].map(([k, t]) => h("button", {type: "button", role: "tab", "aria-selected": String(eigenes === !!k), onclick: () => location.hash = "versionen" + (k && "/" + k)}, t)))
  setze(e, kopf("Versionen", eigenes ? "Deine Skripte, Szenen, Datenpunkte, Topics und Überwachung. Das liegt in deinem eigenen Repository." : "Das Programm selbst. Es kommt aus dem öffentlichen Repository von RUSH.", knopf("Jetzt abgleichen", ev => abgleiche(ev), {art: "haupt"})), reiter, server, h("section", {class: "abschnitt"}, h("h2", {}, "Verlauf"), v.element))
  s.neu = () => { server.neu(); v.neu() }
  await v.lade()
}

// ---------- Protokoll ----------
BAU.protokoll = async (e, s, teil, suchtext = "") => {
  const system = teil === "system"
  const reiter = h("div", {class: "reiter", role: "tablist"}, [["", "Skripte"], ["system", "System"]].map(([k, t]) => h("button", {type: "button", role: "tab", "aria-selected": String(system === !!k), onclick: () => location.hash = "protokoll" + (k && "/" + k)}, t)))
  const oben = [kopf("Protokoll", system ? "Meldungen von RUSH, HABApp und den Skripten." : "Wann welches Skript mit welchem Wert ausgelöst wurde und was es gesendet hat.", knopf("Skripte neu starten", () => frage("Skripte neu starten?", "Laufende Timer beginnen dabei von vorn.", "Neu starten", async () => { await api("motor/neustart", {}); hinweis("Skripte starten neu") }))), reiter]
  if (!system) return laeufe(e, s, teil, {oben, status: () => status, zeigeText})
  const stufe = h("select", {"aria-label": "Stufe", style: "width:auto"}, [["", "Alles"], ["WARNING", "Warnungen und Fehler"], ["ERROR", "Nur Fehler"]].map(([k, t]) => h("option", {value: k}, t))), suche = h("input", {type: "search", value: suchtext, placeholder: "Protokoll durchsuchen", "aria-label": "Protokoll durchsuchen", style: "flex:1 1 220px;width:auto"})
  const log = h("div", {class: "log", tabindex: 0, role: "log", "aria-label": "Protokoll"}); let ab = 0, alle = [], laedt = false
  const passt = z => (!stufe.value || ["ERROR", "CRITICAL"].includes(z.stufe) || stufe.value === "WARNING" && z.stufe === "WARNING") && (!suche.value || (z.quelle + " " + z.text).toLowerCase().includes(suche.value.toLowerCase()))
  const el = z => h("div", {class: z.stufe}, h("time", {}, uhr(z.zeit)), h("span", {}, (z.quelle === "zentrale" ? "" : z.quelle.replace(/^haus\./, "") + ": ") + z.text))
  const male = () => { const l = alle.filter(passt); setze(log, l.length ? l.slice(-1500).map(el) : h("p", {class: "leise"}, "Keine Einträge")); log.scrollTop = log.scrollHeight }
  const lade = async () => {
    if (laedt) return; laedt = true
    try {
      if (status.protokoll < ab) { ab = 0; alle = [] }
      const neu = await api("protokoll?ab=" + ab); if (!neu.length || seite !== s) return
      const unten = log.scrollHeight - log.scrollTop - log.clientHeight < 60, erstes = !ab
      ab = neu.at(-1).nr; alle = [...alle, ...neu].slice(-3000)
      if (erstes) male(); else { const p = neu.filter(passt); if (p.length) { if (!log.querySelector("div")) setze(log); log.append(...p.map(el)); while (log.childElementCount > 1500) log.firstChild.remove(); if (unten) log.scrollTop = log.scrollHeight } }
    } finally { laedt = false }
  }
  stufe.onchange = suche.oninput = male
  setze(e, oben, h("div", {class: "reihe", style: "margin-bottom:12px"}, suche, stufe), log)
  s.neu = () => { if (status.protokoll !== ab) lade().catch(() => {}) }
  await lade(); if (!alle.length) male()
}

// ---------- Einstellungen ----------
BAU.einstellungen = (e, s, wahl, name) => einstellungen(e, s, wahl, name, {kopf, bereich, status: () => status, hole, zeige, aktuell: () => seite === s, kopiere, sperre: darf => { verlassen = darf }})

// ---------- Credits ----------
const CREDITS = [
  ["Ideen", [["she – smart home engine", "https://github.com/hobbyquaker/she", "Sebastian Raff (hobbyquaker)", "GPL-3.0",
    "Von dort stammen die Ideen für Befehle mit Bestätigung, gebündelte Meldungen, das Alter eines Werts, Senden nur bei Änderung, Zeitfenster mit Sonnenstand, Ordner für Skripte, die Seite Laufzeit und Szenen, die sich als Topic speichern, prüfen und wiederherstellen lassen. In RUSH sind sie neu geschrieben, Code aus she ist nicht enthalten."]]],
  ["Darauf baut RUSH auf", [
    ["HABApp", "https://github.com/spacemanspiff2007/HABApp", "spacemanspiff2007", "EUPL-1.2", "Führt die Skripte aus."],
    ["holidays", "https://github.com/vacanza/holidays", "Vacanza und Mitwirkende", "MIT", "Kennt die Feiertage der Bundesländer."],
    ["CodeMirror", "https://codemirror.net", "Marijn Haverbeke und Mitwirkende", "MIT", "Der Editor für Skripte und Tests."],
    ["Jedi", "https://github.com/davidhalter/jedi", "David Halter und Mitwirkende", "MIT", "Vorschläge und Beschreibungen im Editor."],
    ["Pyflakes", "https://github.com/PyCQA/pyflakes", "Python Code Quality Authority", "MIT", "Fehler im Quelltext, noch während du schreibst."],
    ["Figtree", "https://github.com/erikdkennedy/figtree", "Erik Kennedy", "SIL Open Font License", "Die Schrift der Oberfläche."]]]]
BAU.credits = e => setze(e, kopf("Credits", "Danke an die Menschen, auf deren Arbeit und Ideen RUSH aufbaut."), CREDITS.map(([titel, liste]) => h("section", {class: "abschnitt credits"}, h("h2", {}, titel), h("ul", {class: "liste"},
  liste.map(([name, url, autor, lizenz, text]) => h("li", {}, h("div", {class: "haupt-text"}, h("a", {href: url, target: "_blank", rel: "noopener noreferrer"}, h("b", {}, name)), h("span", {}, "von " + autor + (lizenz && ", Lizenz " + lizenz)), h("p", {}, text))))))))

beginne(); takt()
