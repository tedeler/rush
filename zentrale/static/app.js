import {h, setze, bild, marke, knopf, api, hinweis, mache, dialog, frage, feld, haken, vor, uhr, datum, mehrzahl, pruefung, fertig} from "./basis.js"
import {laeufe} from "./laeufe.js"
import {flach, live, oeffne} from "./live.js"

const app = document.getElementById("app")
let status = null, getrennt = false, seite = null, verlassen = null
const SEITEN = [["uebersicht", "Übersicht"], ["live", "Live"], ["skripte", "Skripte"], ["topics", "Topics"], ["ueberwachung", "Überwachung"], ["versionen", "Versionen"], ["protokoll", "Protokoll"], ["einstellungen", "Einstellungen"]]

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
  const menue = h("button", {"aria-expanded": "false", onclick: () => menue.setAttribute("aria-expanded", app.firstChild.classList.toggle("offen"))}, "Menü")
  navi = h("nav", {"aria-label": "Bereiche"}); fuss = h("footer"); inhalt = h("main", {tabindex: -1}); meldung = h("div"); verbindungen = h("ul", {class: "statusleiste", "aria-label": "Verbindungen und Zustand"})
  const name = () => h("div", {class: "marke"}, h("img", {src: "static/icon.svg", alt: ""}), "RUSH")
  setze(app, h("div", {class: "geruest"}, h("header", {class: "kopfzeile"}, name(), menue), h("aside", {class: "leiste"}, name(), navi, fuss), h("div", {}, h("div", {class: "oben"}, verbindungen, meldung), inhalt)))
  leisteAlt = ""
  maleRahmen()
}
const influxZiele = s => [...(s.influx.eingerichtet ? [{titel: "InfluxDB", ...s.influx}] : []), ...s.influx.weitere.map(i => ({titel: "InfluxDB " + i.name, ...i}))]
const probleme = s => s.probleme.map(p => ({t: p.titel, d: p.zeit ? `${p.text}, ${vor(p.zeit)}` : p.text, z: p.seite}))
/** Alle Verbindungen auf einen Blick: [Name, Zustand, Text, Seite, Erklärung] */
function lage(s) {
  const m = s.mqtt, laufen = s.skripte.filter(k => k.zustand !== "aus").length, kaputt = s.skripte.filter(k => k.zustand === "fehler").length
  const gestoert = s.wache.filter(w => w.zustand === "gestört").length, gut = s.wache.filter(w => w.zustand === "ok").length
  const git = v => !v.eingerichtet ? ["ruhig", "nicht verbunden"] : ({ok: ["gut", "abgeglichen"], verfuegbar: ["achtung", "Update verfügbar"], konflikt: ["schlecht", "Entscheidung nötig"], abgelehnt: ["schlecht", "Update abgelehnt"], fehler: ["schlecht", "Fehler"]})[v.zustand] || ["ruhig", "wartet"]
  return [
    ["Broker", ...(!m.eingerichtet ? ["ruhig", "nicht eingerichtet"] : m.verbunden ? m.nur_lesen ? ["achtung", "hört nur zu"] : ["gut", "verbunden"] : m.fehler ? ["schlecht", "getrennt"] : ["ruhig", "verbindet"]), "einstellungen", m.fehler && !m.verbunden ? m.fehler : m.eingerichtet ? `${m.host}, ${mehrzahl(m.topics, "Topic", "Topics")}` : ""],
    ["Skripte", ...(s.motor.zustand === "abgestürzt" ? ["schlecht", "abgestürzt"] : s.motor.zustand !== "läuft" ? ["ruhig", "starten"] : kaputt || s.motor.systemfehler ? ["schlecht", kaputt ? `${kaputt} mit Fehler` : "Fehler"] : ["gut", laufen ? `${laufen} aktiv` : "bereit"]), "skripte", "HABApp " + s.motor.zustand],
    ["Überwachung", ...(gestoert ? ["schlecht", `${gestoert} gestört`] : gut ? ["gut", `${gut} OK`] : ["ruhig", s.wache.length ? "wartet" : "leer"]), "ueberwachung", `${gut} von ${s.wache.length} OK`],
    ...influxZiele(s).map(i => [i.titel, ...(i.fehler ? ["schlecht", "nimmt nichts an"] : m.nur_lesen ? ["achtung", "aus, nur zuhören"] : i.zuletzt ? ["gut", "schreibt"] : ["ruhig", "noch keine Werte"]), "einstellungen", i.fehler ? `${i.fehler}, ${mehrzahl(i.wartend, "Wert wartet", "Werte warten")}` : i.zuletzt ? `${mehrzahl(i.geschrieben, "Wert", "Werte")} seit dem Start der Skripte` : ""]),
    ...Object.values(s.server).map(v => [v.name, ...git(v), v.eingerichtet ? "versionen" : "einstellungen", v.text || ""]),
    ["RUSH", ...(s.startet_neu ? ["achtung", "startet neu"] : ({ok: ["gut", s.version], verfuegbar: ["achtung", "Update verfügbar"], abgelehnt: ["schlecht", "Update abgelehnt"], fehler: ["achtung", "Update nicht prüfbar"]})[s.quelle.zustand] || ["ruhig", s.version]), "versionen", s.quelle.text || ""]]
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
  const neu = JSON.stringify([p.length, jetzt, status.version, status.vorgang?.text, getrennt, status.startet_neu, status.motor.zustand])
  if (neu === rahmenAlt && navi.childElementCount) return
  rahmenAlt = neu
  setze(navi, SEITEN.map(([k, t]) => h("a", {href: "#" + k, "aria-current": k === jetzt && "page"}, bild(k), t, k === "uebersicht" && p.length > 0 && h("span", {class: "zahl", title: mehrzahl(p.length, "Problem", "Probleme")}, p.length))))
  setze(fuss, h("div", {}, "Version ", h("b", {}, status.version)), h("button", {type: "button", onclick: async () => { await api("abmelden", {}); beginne() }}, "Abmelden"))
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
  document.title = `${SEITEN.find(s => s[0] === name)?.[1] || "Übersicht"} – RUSH`
  const diese = seite = {}
  maleRahmen()
  try { await bau(inhalt, diese, ...rest) } catch (f) { if (seite === diese) setze(inhalt, h("div", {class: "leer"}, h("h2", {}, f.message), knopf("Noch einmal versuchen", zeige))) }
}
window.addEventListener("hashchange", () => { if (navi?.isConnected) zeige() })
const kopf = (titel, text, ...rechts) => h("div", {class: "seitenkopf"}, h("div", {}, h("h1", {}, titel), text && h("p", {}, text)), h("div", {class: "reihe"}, rechts))
/** Malt einen Bereich nur neu, wenn sich seine Daten geändert haben. */
function bereich(daten, male) {
  const e = h("div"); let alt
  e.neu = () => { const d = JSON.stringify(daten()); if (d !== alt) { alt = d; setze(e, male()) } }
  e.neu(); return e
}
const skriptMarke = s => s.zustand === "aus" ? marke("ruhig", "Aus") : s.zustand === "fehler" ? marke("schlecht", "Fehler") : s.zustand === "läuft" ? marke("gut", "Läuft") : marke("ruhig", "Startet")
const wacheMarke = w => w.zustand === "ok" ? marke("gut", "OK") : w.zustand === "gestört" ? marke("schlecht", "Gestört") : marke("ruhig", "Noch keine Meldung")

const BAU = {}

// ---------- Übersicht ----------
BAU.uebersicht = (e, s) => {
  const lage = bereich(() => [probleme(status).map(p => p.t), status.mqtt, status.motor.zustand, status.server, status.skripte.map(k => k.zustand)], () => {
    const p = probleme(status), m = status.mqtt, laufen = status.skripte.filter(k => k.zustand === "läuft").length
    const git = Object.values(status.server).filter(v => v.eingerichtet), gitGut = git.length && git.every(v => v.zustand === "ok"), gitOffen = git.every(v => !v.zustand)
    const titel = !m.eingerichtet ? "Fast fertig eingerichtet" : p.length ? mehrzahl(p.length, "Problem", "Probleme") : status.motor.zustand === "läuft" ? "Alles läuft" : "Skripte starten"
    return h("section", {class: "lage" + (p.length ? " schlecht" : "")},
      h("div", {}, h("h1", {}, titel), h("p", {}, !m.eingerichtet ? "Verbinde den MQTT-Broker, dann siehst du sofort alle Topics." : p.length ? "Die Einzelheiten stehen darunter." : `${mehrzahl(m.topics, "Topic", "Topics")} am Broker, ${status.uebersetzt} vereinheitlicht, ${mehrzahl(status.wache.length, "Gerät oder Dienst", "Geräte und Dienste")} überwacht.`)),
      h("ol", {class: "kette"},
        h("li", {class: gitOffen ? "aus" : gitGut ? "" : "schlecht"}, h("a", {href: "#versionen"}, h("b", {}, git.length ? git.map(v => v.name).join(" und ") : "Kein Git-Server"), h("span", {}, !git.length ? "Skripte nur hier gesichert" : gitGut ? `Abgeglichen ${vor(status.letzter_abgleich)}` : git.find(v => v.zustand !== "ok")?.text || "Abgleich steht aus"))),
        h("li", {class: status.motor.zustand === "läuft" ? "" : "schlecht"}, h("a", {href: "#skripte"}, h("b", {}, `Version ${status.version}`), h("span", {}, status.skripte.length ? `${laufen} von ${mehrzahl(status.skripte.length, "Skript läuft", "Skripten laufen")}` : "Noch keine eigenen Skripte"))),
        h("li", {class: !m.eingerichtet ? "aus" : m.verbunden ? "" : "schlecht"}, h("a", {href: "#topics"}, h("b", {}, "MQTT-Broker"), h("span", {}, !m.eingerichtet ? "Noch nicht eingerichtet" : m.verbunden ? m.host + (m.nur_lesen ? ", nur zuhören" : "") : m.fehler || "Verbindet …")))))
  })
  const problemliste = bereich(() => probleme(status), () => { const p = probleme(status); return p.length > 0 && h("section", {class: "abschnitt"}, h("h2", {}, "Das braucht Aufmerksamkeit"), h("ul", {class: "liste"}, p.map(x => h("li", {}, bild_z("schlecht"), h("a", {class: "haupt-text", href: "#" + x.z}, h("b", {}, x.t), h("span", {}, x.d)))))) })
  const schritte = bereich(() => [status.mqtt.eingerichtet, Object.values(status.server).map(v => v.eingerichtet), status.uebersetzt, status.skripte.length, status.image_neu_bauen, status.benachrichtigung.kanaele.length], () => {
    const offen = []
    if (!status.mqtt.eingerichtet) offen.push(["MQTT-Broker verbinden", "Adresse, Benutzer und Passwort eintragen.", "#einstellungen", "Verbinden"])
    if (!Object.values(status.server).some(v => v.eingerichtet)) offen.push(["GitHub oder Gitea verbinden", "Sichert jede Version und bringt neue Skripte automatisch hierher.", "#einstellungen", "Verbinden"])
    if (status.mqtt.eingerichtet && !status.uebersetzt) offen.push(["Erstes Topic vereinheitlichen", "Ein altes Topic auswählen und ihm einen einheitlichen Namen geben.", "#topics", "Topics ansehen"])
    if (!status.skripte.length) offen.push(["Erstes Skript anlegen", "Mit einer Vorlage beginnen, der passende Test ist schon dabei.", "#skripte", "Skript anlegen"])
    if (status.mqtt.eingerichtet && !status.benachrichtigung.kanaele.length) offen.push(["Benachrichtigung einrichten", "RUSH meldet sich per E-Mail oder Signal, wenn etwas deine Aufmerksamkeit braucht.", "#einstellungen", "Einrichten"])
    if (status.image_neu_bauen.length) offen.push(["Container aktualisieren", "Der feste Teil von RUSH hat eine neue Version. In Dockge beim Stack auf „Aktualisieren“ klicken."])
    return offen.length > 0 && h("section", {class: "abschnitt"}, h("h2", {}, "Nächste Schritte"), h("ul", {class: "schritte"}, offen.map(([t, d, z, k, befehl]) => h("li", {}, h("div", {}, h("b", {}, t), h("div", {class: "leise klein"}, d), befehl && h("code", {}, befehl)), z && h("a", {class: "knopf", href: z}, k)))))
  })
  const skripte = bereich(() => status.skripte.map(k => [k.titel, k.zustand]), () => status.skripte.length > 0 && [h("h2", {}, "Skripte"), h("ul", {class: "liste"}, status.skripte.map(k => h("li", {}, h("a", {class: "haupt-text", href: "#skripte/" + k.datei}, h("b", {}, k.titel)), skriptMarke(k))))])
  const zuletzt = h("div"); let stand
  const versionen = async () => { if (stand === status.sha) return; stand = status.sha; const v = await api("versionen"); setze(zuletzt, h("h2", {}, "Letzte Änderungen"), h("ul", {class: "liste"}, v.slice(0, 5).map(x => h("li", {}, h("b", {class: "mono"}, x.nummer), h("a", {class: "haupt-text", href: "#versionen"}, h("b", {}, x.betreff), h("span", {}, `${x.autor}, ${datum(x.zeit)}`)))))) }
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
    liste("Skripte", "regeln", x => [h("b", {}, x.titel || name(x)), h("span", {}, name(x) + (hatTest(x) ? "" : ", ohne eigenen Test"))]),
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
  const liste = bereich(() => status.skripte, () => status.skripte.length ? h("ul", {class: "liste"}, status.skripte.map(k => h("li", {},
    h("input", {type: "checkbox", role: "switch", class: "schalter", checked: k.an, "aria-label": `${k.titel} einschalten`, onchange: ev => { ev.target.disabled = true; schalte(k, ev.target.checked).then(() => { ev.target.disabled = false; ev.target.checked = status.skripte.find(x => x.datei === k.datei)?.an }) }}),
    h("a", {class: "haupt-text", href: "#skripte/" + k.datei}, h("b", {}, k.titel), h("span", {}, k.zustand === "fehler" ? k.fehler.text : k.text || k.datei)),
    !k.getestet && h("span", {class: "leise klein"}, "Ohne eigenen Test"), h("a", {class: "klein", href: "#protokoll/" + k.datei, title: "Ablauf ansehen"}, k.zuletzt ? "Zuletzt " + vor(k.zuletzt) : "Ablauf"), skriptMarke(k))))
    : h("div", {class: "leer"}, h("h2", {}, "Noch keine Skripte"), h("p", {}, "Stelle eines aus echten Nachrichten zusammen, wähle eine Vorlage oder lass Claude ein Skript in dein Repository legen."), h("a", {class: "knopf haupt", href: "#live"}, "Zusammenstellen")))
  setze(e, kopf("Skripte", "Jedes Skript wird vor dem Einschalten getestet.", h("a", {class: "knopf haupt", href: "#live"}, "Zusammenstellen"), knopf("Aus Vorlage", neuesSkript), knopf("Dateien hinzufügen", () => dateien.click(), {titel: "Skripte, Tests oder ein Zip. Du kannst sie auch auf diese Seite ziehen."})), dateien, liste)
  // Dateien dürfen irgendwo auf die Seite fallen, sonst öffnet der Browser sie
  const ziel = h("div", {class: "ablage", hidden: true}, h("p", {}, "Skripte, Tests oder Zip hier loslassen")), ende = new AbortController(), hoere = (name, tun) => window.addEventListener(name, ev => { if (ev.dataTransfer?.types.includes("Files")) { ev.preventDefault(); tun(ev) } }, {signal: ende.signal})
  e.append(ziel)
  hoere("dragover", () => { ziel.hidden = false })
  hoere("dragleave", ev => { if (!ev.relatedTarget) ziel.hidden = true })
  hoere("drop", ev => { ziel.hidden = true; const gezogen = [...ev.dataTransfer.files]; if (gezogen.length && !document.querySelector("dialog[open]")) mache(null, () => fuegeHinzu(gezogen)) })
  s.ende = () => ende.abort()
  s.neu = () => liste.neu()
}
async function neuesSkript() {
  const v = await api("vorlagen")
  const name = h("input", {required: true, pattern: "[a-z][a-z0-9_]{0,60}", placeholder: "flurlicht", autocomplete: "off", autocapitalize: "off", spellcheck: "false", title: "Kleinbuchstaben, Ziffern und _"})
  const wahl = h("fieldset", {class: "vorlagen"}, v.map((x, i) => h("label", {}, h("input", {type: "radio", name: "vorlage", value: i, checked: x.name === "licht_nach_bewegung"}), h("b", {}, x.titel), h("span", {}, x.text))))
  dialog("Skript anlegen", [h("div", {}, h("h3", {}, "Vorlage"), h("p", {class: "hilfe"}, "Zu jeder Vorlage gehört ein fertiger Test.")), wahl, feld("Dateiname", name, "Kleinbuchstaben, Ziffern und _")], {ja: "Weiter", tun: () => {
    const x = v[wahl.querySelector(":checked").value], d = name.value + ".py"
    if (status.skripte.some(k => k.datei === d)) throw new Error("Ein Skript mit diesem Namen gibt es schon.")
    localStorage.setItem("entwurf:" + d, JSON.stringify({neu: true, skript: x.inhalt, test: x.test.replaceAll("SKRIPT.py", d)}))
    location.hash = "skripte/" + d
  }})
  name.focus()
}
async function editorSeite(e, s, datei) {
  const {editor} = await import("./editor.js"), schluessel = "entwurf:" + datei
  const pfade = {skript: "skripte/regeln/" + datei, test: "skripte/tests/test_" + datei}
  let [a, b] = await Promise.all([api("datei?pfad=" + pfade.skript), api("datei?pfad=" + pfade.test)])
  if (seite !== s) return
  const entwurf = JSON.parse(localStorage.getItem(schluessel) || "null")
  if (a.inhalt == null && !entwurf) throw new Error(`${datei} gibt es nicht`)
  let gespeichert = {skript: a.inhalt ?? "", test: b.inhalt ?? ""}, blob = {skript: a.blob, test: b.blob}
  if (entwurf?.blob && JSON.stringify(entwurf.blob) !== JSON.stringify(blob)) hinweis("Das Skript wurde inzwischen woanders geändert. Du siehst deinen Entwurf.", true)
  const text = {skript: entwurf?.skript ?? gespeichert.skript, test: entwurf?.test ?? gespeichert.test}
  if (entwurf?.blob) blob = entwurf.blob
  const geaendert = () => text.skript !== gespeichert.skript || text.test !== gespeichert.test
  const zustand = h("span", {class: "klein leise"}), ergebnis = h("div", {"aria-live": "polite"}), felder = {}, reiter = {}
  const merke = () => { geaendert() ? localStorage.setItem(schluessel, JSON.stringify({...text, blob, neu: blob.skript == null})) : localStorage.removeItem(schluessel); setze(zustand, geaendert() ? "Entwurf, noch nicht live" : "Live"); verwerfen.hidden = !geaendert() || blob.skript == null }
  const zu = k => { for (const n in felder) { felder[n].hidden = n !== k; reiter[n].setAttribute("aria-selected", n === k) } }
  const eds = {}
  const aenderungen = () => ["skript", "test"].filter(k => text[k] !== gespeichert[k]).map(k => ({pfad: pfade[k], inhalt: text[k].trim() ? text[k] : k === "test" ? null : text[k], blob: blob[k]})).filter(x => x.inhalt != null || x.blob)
  const springe = (d, zeile) => { const k = d.includes("/tests/") ? "test" : "skript"; zu(k); eds[k].zeile(zeile) }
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
      zeigeErgebnis(r.pruefung); merke(); hinweis(`Version ${r.version} ist live.`); await hole(); loeschen.hidden = false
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
  setze(e, h("p", {class: "klein", style: "margin-bottom:8px"}, h("a", {href: "#skripte"}, "Alle Skripte")),
    h("div", {class: "seitenkopf"}, h("div", {}, h("h1", {}, datei), h("div", {style: "margin-top:8px"}, kopfzeile)), h("div", {class: "reihe"}, zustand, verwerfen, loeschen, a.plan && knopf("Im Baukasten öffnen", () => oeffne(a.plan, datei, {skript: a.blob, test: b.blob})), knopf("Nur testen", pruefe), knopf("Testen und live schalten", speichere, {art: "haupt", titel: "Strg+S"}))),
    h("div", {class: "reiter", role: "tablist"}, ["skript", "test"].map(k => reiter[k] = h("button", {type: "button", role: "tab", onclick: () => zu(k)}, k === "skript" ? "Skript" : "Test dazu"))),
    ["skript", "test"].map(k => felder[k] = h("div", {class: "editor", role: "tabpanel"})), h("div", {style: "margin-top:16px"}, ergebnis))
  for (const k of ["skript", "test"]) eds[k] = editor({eltern: felder[k], inhalt: text[k], sprache: "python", beiSpeichern: () => speichere(), beiAenderung: t => { text[k] = t; setze(ergebnis); merke() }})
  zu("skript"); merke()
  s.neu = () => kopfzeile.neu(); s.ende = () => { for (const k in eds) eds[k].weg() }
}

// ---------- Live ----------
BAU.live = (e, s, filter = "") => live(e, s, {filter, kopf, status: () => status, hole, uebersetze, sende, kopiere})

// ---------- Topics ----------
BAU.topics = async (e, s, teil, wort) => {
  if (teil === "suche") teil = ""
  const reiter = h("div", {class: "reiter", role: "tablist"}, [["", "Am Broker"], ["tabelle", "Vereinheitlicht"], ["befehle", "Befehle"], ["statistik", "Statistik"]].map(([k, t]) => h("button", {type: "button", role: "tab", "aria-selected": String((teil || "") === k), onclick: () => location.hash = "topics" + (k && "/" + k)}, t)))
  let tab = await api("tabellen")
  if (seite !== s) return
  const nachladen = async () => { tab = await api("tabellen"); await hole(); zeige() }
  if (teil === "tabelle") {
    setze(e, kopf("Topics", "Diese alten Topics werden in ein einheitliches Format übersetzt. Automationen nutzen nur die neuen.", knopf("Übersetzung hinzufügen", () => uebersetze({}, nachladen), {art: "haupt"})), reiter,
      tab.werte.length ? h("ul", {class: "liste"}, tab.werte.map(w => h("li", {}, h("button", {type: "button", class: "haupt-text", onclick: () => uebersetze(w, nachladen, w.nach)}, h("b", {class: "mono"}, w.nach), h("span", {}, `aus ${w.von}${w.feld ? ", Feld " + w.feld : ""}`)), h("span", {class: "leise klein"}, {zahl: "Zahl", schalter: "Schalter", text: "Text"}[w.typ]), w.stumm_nach && h("span", {class: "leise klein"}, `überwacht, ${dauer(w.stumm_nach)}`))))
        : h("div", {class: "leer"}, h("h2", {}, "Noch nichts vereinheitlicht"), h("p", {}, "Wähle unter „Am Broker“ ein Topic aus und gib ihm einen einheitlichen Namen. Das alte Topic bleibt bestehen."), h("a", {class: "knopf", href: "#topics"}, "Topics am Broker ansehen")))
    return
  }
  if (teil === "befehle") {
    setze(e, kopf("Topics", "Befehle an haus/…/set gehen übersetzt an das jeweilige Gerät.", knopf("Befehl hinzufügen", () => befehl({}, nachladen), {art: "haupt"})), reiter,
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
        setze(liste, neu.size ? [...neu.values()] : h("div", {class: "leer"}, d.gesamt ? [h("h2", {}, "Kein Treffer"), h("p", {}, "Mehrere Wörter schränken die Suche weiter ein.")] : !status.mqtt.eingerichtet ? [h("h2", {}, "Kein Broker verbunden"), h("a", {class: "knopf haupt", href: "#einstellungen"}, "Broker verbinden")] : [h("h2", {}, status.mqtt.verbunden ? "Noch keine Nachrichten" : "Keine Verbindung zum Broker"), h("p", {}, status.mqtt.fehler || "Sobald ein Gerät etwas sendet, erscheint es hier.")]))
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
      h("div", {class: "reihe"}, !name.startsWith("haus/") && !t.binaer && knopf("Vereinheitlichen", () => uebersetze({von: name, roh: t.wert}, nachladen), {art: "haupt"}), !t.binaer && knopf("Nachricht senden", () => sende(name, t.wert)), knopf("Name kopieren", () => kopiere(name))))
  }
  setze(e, kopf("Topics", "Alles, was gerade über den Broker läuft."), reiter, h("div", {class: "topics"}, h("div", {}, suche, zahl, liste), detail))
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
    if (!d.topics) { setze(inhaltS, h("div", {class: "leer"}, h("h2", {}, "Noch nichts gezählt"), h("p", {}, status.mqtt.eingerichtet ? "Sobald ein Gerät etwas sendet, erscheint es hier." : "RUSH zählt mit, sobald der Broker verbunden ist."), !status.mqtt.eingerichtet && h("a", {class: "knopf haupt", href: "#einstellungen"}, "Broker verbinden"))); return }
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
  const zeigt = h("div", {class: "kasten", "aria-live": "polite"}); let ergebnis = null, lauf = 0
  const num = e => { const t = e.value.trim().replace(",", "."); if (!t) return undefined; if (isNaN(t)) throw new Error(`„${e.value}“ ist keine Zahl`); return Number(t) }
  const worte = e => { const l = e.value.split(",").map(x => x.trim()).filter(Boolean); return l.length ? l : undefined }
  const eintrag = () => {
    const opt = typ.value === "zahl" ? {faktor: num(faktor), versatz: num(versatz), min: num(min), max: num(max), stellen: o.stellen} : typ.value === "schalter" ? {an: worte(an), aus: worte(aus)} : {}
    const p = Object.fromEntries(Object.entries(opt).filter(([, v]) => v !== undefined))
    return {von: von.value.trim(), ...(feldwahl.value && !feldzeile.hidden ? {feld: feldwahl.value} : {}), nach: nach.value.trim(), typ: typ.value, ...(Object.keys(p).length ? {optionen: p} : {}), ...(stumm.value ? {stumm_nach: Number(stumm.value)} : {})}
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
  const inhalt = h("div", {style: "display:grid;gap:16px"}, feld("Altes Topic", von), feld("Beispielnachricht", roh, "Wird als Test gespeichert"), feldzeile, h("div", {class: "zwei"}, feld("Art", typ), feld("Bei Funkstille", stumm)), feld("Neues Topic", nach, "Nach dem Muster haus/raum/größe, zum Beispiel haus/bad/temperatur"), h("details", {open: !!w.optionen}, h("summary", {}, "Umrechnen und prüfen"), h("div", {style: "margin-top:12px"}, zahlen, schalt)), zeigt)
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
    setze(t, w.art === "dienst" ? w.zustand === "gestört" ? grundtext(w.grund || "") : w.fehler ? `${w.fehler} von ${w.fehlversuche} Fehlversuchen, Alarm in ${restzeit(rest)}` : w.geprueft ? "Geprüft " + vor(w.geprueft - versatz) : ""
      : w.zustand === "gestört" ? `Alarm nach ${dauer(w.stumm_nach)}` : rest == null ? "Wartet auf Verbindung" : [`Alarm in ${restzeit(rest)}`, h("progress", {max: w.stumm_nach, value: Math.max(0, Math.min(w.stumm_nach, rest)), "aria-hidden": "true"})])
  } }
  const wann = t => new Date(t * 1000).toLocaleString("de-DE", {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}), offen = new Set()
  const verlauf = w => !w.anzahl ? h("span", {class: "klein"}, "Noch kein Alarm") : h("details", {class: "alarme", open: offen.has(w.art + w.name), ontoggle: ev => ev.target.open ? offen.add(w.art + w.name) : offen.delete(w.art + w.name)},
    h("summary", {}, `${mehrzahl(w.anzahl, "Alarm", "Alarme")}, zuletzt ${wann(w.alarme[0].beginn)}`),
    h("ul", {}, w.alarme.map(a => h("li", {}, h("b", {}, wann(a.beginn)), a.ende ? ` für ${spanne(a.ende - a.beginn)}` : " dauert noch an", a.grund && ", " + grundtext(a.grund)))),
    w.anzahl > w.alarme.length && h("p", {}, `Die neuesten ${w.alarme.length} aus einem Jahr.`))
  const zeile = (w, tun) => { const k = w.art + w.name, t = h("span", {title: w.stumm_nach && `Alarm nach ${dauer(w.stumm_nach)} ohne Nachricht`}); uhren.set(k, t)
    return h("li", {}, h("div", {class: "haupt-text"}, h("button", {type: "button", class: "name", onclick: tun, title: "Bearbeiten"}, h("b", {}, w.name)), h("span", {}, w.art === "dienst" ? w.ziel : h("a", {href: "#live/" + encodeURIComponent(w.ziel), title: "In Live ansehen"}, w.ziel)), verlauf(w)), t, w.zeit && h("span", {class: "leise klein"}, "seit " + wann(w.zeit)), wacheMarke(w)) }
  const fest = ({alarm_um, geprueft, fehler, grund, ...w}) => w
  const sortiert = art => status.wache.filter(w => w.art === art).map(fest).sort((a, b) => (b.zustand === "gestört") - (a.zustand === "gestört") || a.name.localeCompare(b.name))
  const teil = [bereich(() => sortiert("dienst"), () => { const l = sortiert("dienst"); return l.length ? h("ul", {class: "liste"}, l.map(w => zeile(w, () => dienst(tab.dienste.find(d => d.name === w.name) || {}, danach, w.name)))) : h("div", {class: "leer"}, h("p", {}, "Noch kein Dienst eingetragen.")) }),
    bereich(() => [sortiert("gruppe"), status.neustart, status.mqtt.nur_lesen], () => { const l = sortiert("gruppe"), n = status.neustart; return [l.length ? h("ul", {class: "liste"}, l.map(w => zeile(w, () => gruppe(tab.gruppen.find(g => g.name === w.name) || {}, danach, w.name)))) : h("div", {class: "leer"}, h("p", {}, "Noch keine Gruppe eingetragen.")),
      l.some(w => w.neustart) && h("p", {class: "leise klein", style: "margin-top:10px"}, !n.an ? ["Der Neustart des Brokers ist noch nicht eingerichtet. ", h("a", {href: "#einstellungen"}, "Einrichten")] : status.mqtt.nur_lesen ? "Solange „Nur zuhören“ an ist, startet RUSH den Broker nicht neu." : n.fehler ? "Letzter Neustart des Brokers fehlgeschlagen: " + n.fehler : n.letzter ? "Broker zuletzt neu gestartet " + vor(n.letzter) : "RUSH startet den Broker bei Funkstille neu.")] }),
    bereich(() => sortiert("geraet"), () => { const l = sortiert("geraet"); return l.length ? h("ul", {class: "liste"}, l.map(w => zeile(w, () => { const x = tab.werte.find(y => y.nach === "haus/" + w.name); if (x) uebersetze(x, danach, x.nach) }))) : h("div", {class: "leer"}, h("p", {}, "Wähle beim Vereinheitlichen eines Topics „Bei Funkstille“ eine Zeit. Dann erscheint das Gerät hier.")) })]
  setze(e, kopf("Überwachung", "Störungen erscheinen hier und in Home Assistant als Problem-Sensor.", h("div", {class: "reihe"}, knopf("Als Text", ev => mache(ev, () => alsText(danach)), {art: "blass", titel: "Alle Dienste und Gruppen auf einmal bearbeiten"}), knopf("Gruppe hinzufügen", () => gruppe({}, danach)), knopf("Dienst hinzufügen", () => dienst({}, danach), {art: "haupt"}))),
    h("section", {}, h("h2", {style: "margin-bottom:10px"}, "Dienste"), teil[0]), h("section", {class: "abschnitt"}, h("h2", {}, "Topic-Gruppen"), teil[1]), h("section", {class: "abschnitt"}, h("h2", {}, "Geräte"), teil[2]))
  ticke(); const uhrwerk = setInterval(ticke, 1000); s.ende = () => clearInterval(uhrwerk)
  s.neu = () => { teil.forEach(t => t.neu()); ticke() }
}
async function alsText(danach) {
  const pfad = "skripte/tabellen/dienste.yml", d = await api("datei?pfad=" + pfad), text = h("textarea", {rows: 18, spellcheck: "false", style: "font-family:var(--mono);font-size:13px;white-space:pre"}); text.value = d.inhalt || ""
  dialog("Dienste und Gruppen als Text", [feld("dienste.yml", text)], {ja: "Testen und live schalten",
    tun: async () => { if (!fertig(await api("speichern", {aenderungen: [{pfad, inhalt: text.value, blob: d.blob}]}))) return false; await danach() }})
}
function gruppe(g, danach, alt) {
  const name = h("input", {value: g.name || "", required: true, pattern: "[\\p{L}\\p{N}_\\-]+", title: "Buchstaben, Ziffern, - und _", placeholder: "hauptzaehler"}), topic = h("input", {value: g.topic || "", required: true, spellcheck: "false", placeholder: "shelly/status/#"})
  const zeit = h("input", {type: "number", min: 10, max: 604800, value: g.stumm_nach ?? 600, required: true}), neu = haken("Dann den Broker neu starten", !!g.neustart, "Hilft, wenn der Broker hängt. Trennt kurz alle Geräte.")
  dialog(alt ? "Gruppe ändern" : "Topic-Gruppe überwachen", [feld("Name", name), feld("Topics", topic, "Mit # am Ende zählt alles darunter. Es genügt, wenn eines davon sendet."), feld("Alarm nach … Sekunden ohne Nachricht", zeit), neu], {ja: "Testen und live schalten",
    links: alt && (zu => knopf("Löschen", ev => mache(ev, async () => { if (fertig(await api("tabellen/gruppen", {eintrag: null, alt}), "Gelöscht")) { zu(); await danach() } }), {art: "blass gefahr"})),
    tun: async () => { if (!fertig(await api("tabellen/gruppen", {eintrag: {name: name.value.trim(), topic: topic.value.trim(), stumm_nach: Number(zeit.value), ...(neu.eingabe.checked ? {neustart: true} : {})}, alt}))) return false; await danach() }})
}
function dienst(d, danach, alt) {
  const name = h("input", {value: d.name || "", required: true, pattern: "[\\p{L}\\p{N}_\\-]+", title: "Buchstaben, Ziffern, - und _", placeholder: "paperless"}), art = h("select", {}, h("option", {value: "http"}, "Webseite (HTTP)"), h("option", {value: "tcp", selected: !!d.tcp}, "Anderer Dienst (TCP-Port)"))
  const ziel = h("input", {value: d.http || d.tcp || "", required: true, spellcheck: "false"}), alle = h("input", {type: "number", min: 10, max: 86400, value: d.alle ?? 60, required: true}), fehl = h("input", {type: "number", min: 1, max: 100, value: d.fehlversuche ?? 3, required: true})
  const tipp = () => ziel.placeholder = art.value === "http" ? "https://paperless.example.org/" : "192.168.1.10:1883"; art.onchange = tipp; tipp()
  dialog(alt ? "Dienst ändern" : "Dienst hinzufügen", [feld("Name", name), h("div", {class: "zwei"}, feld("Art", art), feld("Adresse", ziel)), h("div", {class: "zwei"}, feld("Prüfen alle … Sekunden", alle), feld("Alarm nach … Fehlversuchen", fehl))], {ja: "Testen und live schalten",
    links: alt && (zu => knopf("Löschen", ev => mache(ev, async () => { if (fertig(await api("tabellen/dienste", {eintrag: null, alt}), "Gelöscht")) { zu(); await danach() } }), {art: "blass gefahr"})),
    tun: async () => { if (!fertig(await api("tabellen/dienste", {eintrag: {name: name.value.trim(), [art.value]: ziel.value.trim(), ...(alle.value !== "60" ? {alle: Number(alle.value)} : {}), ...(fehl.value !== "3" ? {fehlversuche: Number(fehl.value)} : {})}, alt}))) return false; await danach() }})
}

// ---------- Versionen ----------
const abgleiche = (ev, daten = {}) => mache(ev, async () => { await api("abgleich", daten); await hole(); seite.neu?.(); hinweis("Abgleich fertig") })
BAU.versionen = async (e, s) => {
  const gitServer = da => {
    if (!da.length) return h("div", {class: "kasten"}, h("b", {}, "Noch kein Git-Server verbunden"), h("p", {}, "Mit GitHub oder Gitea ist jede Version gesichert, und neue Skripte kommen automatisch."), h("div", {}, h("a", {class: "knopf", href: "#einstellungen"}, "Server verbinden")))
    return h("ul", {class: "liste"}, da.map(([k, v]) => h("li", {}, h("div", {class: "haupt-text"}, h("b", {}, v.name), h("span", {}, v.text || "Abgleich steht aus", v.dateien?.length ? ": " + v.dateien.map(d => d.split("/").pop()).join(", ") : "")),
      v.zustand === "ok" ? marke("gut", "Abgeglichen") : v.zustand === "verfuegbar" ? marke("achtung", "Update verfügbar") : v.zustand ? marke("schlecht", {konflikt: "Entscheidung nötig", abgelehnt: "Abgelehnt", fehler: "Fehler"}[v.zustand]) : marke("ruhig", "Wartet"),
      v.zustand === "verfuegbar" && knopf("Testen und übernehmen", ev => abgleiche(ev, {server: k}), {art: "haupt"}),
      v.zustand === "abgelehnt" && [knopf("Tests ansehen", ev => mache(ev, async () => dialog("Warum abgelehnt?", (await api("abgleich/" + k)) ? pruefung(await api("abgleich/" + k)) : h("p", {}, v.text), {ja: "Schließen", nur: true, tun: () => true}))), knopf("Noch einmal testen", ev => abgleiche(ev, {server: k}))],
      v.zustand === "konflikt" && [knopf("Meinen Stand behalten", () => frage("Meinen Stand behalten?", `Bei den betroffenen Stellen gilt, was hier läuft. Die Fassung von ${v.name} bleibt im Verlauf.`, "Meinen behalten", () => abgleiche(null, {server: k, bevorzugt: "eigen"})), {art: "haupt"}), knopf(`Stand von ${v.name} nehmen`, () => frage(`Stand von ${v.name} nehmen?`, "Bei den betroffenen Stellen gilt die Fassung vom Server. Deine bleibt gesichert.", "Übernehmen", () => abgleiche(null, {server: k, bevorzugt: "fremd"})))])))
  }
  const server = bereich(() => [status.server, status.update, status.quelle], () => {
    const da = Object.entries(status.server).filter(([, v]) => v.eingerichtet)
    const q = status.quelle, rush = q.zustand && h("ul", {class: "liste"}, h("li", {}, h("div", {class: "haupt-text"}, h("b", {}, "Neue Versionen von RUSH"), h("span", {}, q.text)),
      q.zustand === "ok" ? marke("gut", "Aktuell") : q.zustand === "verfuegbar" ? marke("achtung", "Update verfügbar") : marke("schlecht", q.zustand === "abgelehnt" ? "Abgelehnt" : "Fehler")))
    return [rush, gitServer(da)]
  })
  const liste = h("div"), mehr = knopf("Ältere anzeigen", ev => mache(ev, () => lade(true))); let stand, n = 0
  const zeile = v => {
    const ort = h("div", {class: "diff", hidden: true})
    const zeig = knopf("Änderungen", ev => mache(ev, async () => { if (ort.hidden && !ort.childElementCount) { const d = await api("versionen/" + v.sha); setze(ort, h("pre", {}, faerbe(d.unterschied), d.gekuerzt && "\n(gekürzt)")) } ort.hidden = !ort.hidden; zeig.setAttribute("aria-expanded", !ort.hidden) }))
    return h("div", {class: "version"}, h("span", {class: "nr"}, v.nummer), h("div", {}, h("b", {}, v.betreff), h("div", {class: "leise klein"}, `${v.autor}, ${datum(v.zeit)}`)),
      h("div", {class: "reihe"}, v.sha === status.sha ? marke("gut", "Live") : knopf("Wiederherstellen", () => frage(`Zurück zu Version ${v.nummer}?`, "Es entsteht eine neue Version mit genau diesem Inhalt. Nichts geht verloren, auch diese Aktion lässt sich rückgängig machen.", "Testen und wiederherstellen", async () => { fertig(await api(`versionen/${v.sha}/herstellen`, {}), "Wiederhergestellt"); await hole(); seite.neu?.() })), zeig), ort)
  }
  async function lade(weiter) { const v = await api("versionen?ab=" + (weiter ? n : 0)); if (seite !== s) return; if (!weiter) { setze(liste); n = 0 } n += v.length; liste.append(...v.map(zeile)); mehr.hidden = v.length < 30; stand = status.sha }
  setze(e, kopf("Versionen", "Jede Änderung ist eine Version. Jede lässt sich wiederherstellen.", knopf("Jetzt abgleichen", ev => abgleiche(ev), {art: "haupt"})), server, h("section", {class: "abschnitt"}, h("h2", {}, "Verlauf"), liste, h("div", {style: "margin-top:16px"}, mehr)))
  s.neu = () => { server.neu(); if (stand !== status.sha) lade().catch(() => {}) }
  await lade()
}
const faerbe = t => t.split("\n").flatMap(z => {
  if (z.startsWith("diff --git")) return h("span", {class: "datei"}, z.replace(/.* b\//, ""))
  if (/^(index|---|\+\+\+|new file|deleted file|similarity|old mode|new mode)/.test(z)) return []
  return h("span", {class: z[0] === "+" ? "plus" : z[0] === "-" ? "minus" : z.startsWith("@@") ? "ort" : ""}, z + "\n")
})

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
BAU.einstellungen = async (e, s) => {
  const d = await api("einstellungen"); if (seite !== s) return
  const m = d.mqtt, geheim = da => h("input", {type: "password", autocomplete: "off", placeholder: da ? "gespeichert, zum Ändern neu eingeben" : ""})
  const schritte = z => h("ol", {class: "ablauf"}, z.ablauf.map(x => h("li", {class: x.ok ? "" : "schlecht"}, bild(x.ok ? "gut" : "schlecht"), h("span", {}, x.text), h("time", {}, `${x.nach.toLocaleString("de-DE", {minimumFractionDigits: 1})} s`))))
  const zeigTest = (name, text, z) => dialog(z.grund ? `${name}: Test fehlgeschlagen` : `${name}: Test in Ordnung`, [h("p", {}, z.grund ? "Es wurde nichts gespeichert. So lief der Versuch ab:" : text), schritte(z)], {ja: "Schließen", nur: true, tun: () => true})
  /** Testet und speichert eine Verbindung und zeigt danach den Ablauf */
  const verbinde = async (pfad, daten, name, text = "Die Verbindung steht und ist gespeichert.") => {
    let test
    try { test = (await api("einstellungen/" + pfad, daten)).test } catch (f) { if (!f.daten?.test) throw f; return zeigTest(name, text, f.daten.test) }
    await hole(); await zeige(); test ? zeigTest(name, text, test) : hinweis("Gespeichert")
  }
  const letzterTest = k => { const z = d.tests[k]; return z && h("details", {}, h("summary", {}, `Letzter Test ${datum(z.zeit * 1000)} `, z.grund ? marke("schlecht", "Fehlgeschlagen") : marke("gut", "In Ordnung")), schritte(z)) }
  const host = h("input", {value: m.host, placeholder: "192.168.1.10", required: true, spellcheck: "false"}), port = h("input", {inputmode: "numeric", value: m.port}), nutzer = h("input", {value: m.nutzer, autocomplete: "off", spellcheck: "false"}), pw = geheim(m.hat_passwort), tls = haken("Verschlüsselt (TLS)", m.tls), ungeprueft = haken("Zertifikat nicht prüfen", m.ungeprueft, "Für einen Broker mit selbst erstelltem Zertifikat."), lesen = haken("Nur zuhören", m.nur_lesen, "Skripte laufen mit, senden aber nichts. Gut zum Ausprobieren neben Node-RED.")
  const mqttForm = h("form", {class: "formular", onsubmit: ev => mache(ev, async () => { await verbinde("mqtt", {host: host.value, port: port.value, nutzer: nutzer.value, passwort: pw.value || (nutzer.value ? null : ""), tls: tls.eingabe.checked, ungeprueft: ungeprueft.eingabe.checked, nur_lesen: lesen.eingabe.checked}, "MQTT-Broker") })},
    h("div", {class: "zwei"}, feld("Adresse des Brokers", host), feld("Port", port)), h("div", {class: "zwei"}, feld("Benutzer", nutzer), feld("Passwort", pw)), tls, ungeprueft, lesen, h("div", {}, h("button", {class: "knopf haupt"}, "Verbinden und speichern")), letzterTest("mqtt"))
  const git = (k, name, bsp, hilfe) => {
    const g = d.git[k], url = h("input", {value: g.url.replace(/\.git$/, ""), placeholder: bsp, spellcheck: "false", type: "url"}), token = geheim(g.hat_token)
    return h("form", {class: "formular", onsubmit: ev => mache(ev, async () => { await verbinde("git/" + k, {url: url.value, token: token.value || null}, name, "Verbunden und gespeichert, der Abgleich läuft.") })},
      h("div", {class: "reihe"}, h("h3", {}, name), g.url ? (status.server[k].zustand === "ok" ? marke("gut", "Verbunden") : marke("achtung", status.server[k].text || "Abgleich steht aus")) : marke("ruhig", "Nicht verbunden")), feld("Adresse des Repositorys", url), feld("Zugangsschlüssel (Token)", token, hilfe),
      h("div", {class: "reihe"}, h("button", {class: "knopf haupt"}, "Verbinden und speichern"), g.url && knopf("Trennen", () => frage(`${name} trennen?`, "Hier läuft alles weiter. Das Repository dort bleibt bestehen.", "Trennen", async () => { await api("einstellungen/git/" + k, {url: ""}); await hole(); zeige() }))), letzterTest("git/" + k))
  }
  const n = d.neustart, nAn = haken("Broker bei Störung neu starten", n.an, "Wenn eine Topic-Gruppe mit dieser Option verstummt oder der Broker eine Minute nicht erreichbar ist. Hilft es nicht, wartet RUSH jedes Mal länger."), nUrl = h("input", {value: n.url, placeholder: "http://192.168.1.10:5001", spellcheck: "false"}), nName = h("input", {value: n.container, required: true, spellcheck: "false"})
  const helfer = () => `services:
  rush-neustart:
    image: ghcr.io/tedeler/rush:latest
    container_name: rush-neustart
    command: python /app/neustart.py
    restart: unless-stopped
    ports:
      - "5001:5001"
    environment:
      CONTAINER: ${nName.value.trim()}
      SCHLUESSEL: ${n.schluessel}
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
`
  const helferText = h("pre", {}, helfer()); nName.oninput = () => setze(helferText, helfer())
  const neustartForm = h("form", {class: "formular", onsubmit: ev => mache(ev, async () => { await verbinde("neustart", {an: nAn.eingabe.checked, url: nUrl.value, container: nName.value}, "Neustart des Brokers", "Helfer gefunden, der Neustart ist eingerichtet.") })},
    nAn, h("div", {class: "zwei"}, feld("Name des Broker-Containers", nName), feld("Adresse des Helfers", nUrl)),
    h("details", {}, h("summary", {}, "Helfer auf dem Host des Brokers einrichten"), h("p", {class: "hilfe", style: "margin:10px 0"}, "Dort als neuen Stack starten. Der Helfer kann nur diesen einen Container neu starten und nur mit diesem Schlüssel."), h("div", {class: "kasten"}, helferText, h("div", {}, knopf("Kopieren", () => kopiere(helfer()))))),
    h("div", {}, h("button", {class: "knopf haupt"}, "Prüfen und speichern")), letzterTest("neustart"))
  const influxForm = (name, i) => {        // name "": das erste Ziel, null: ein neues
    const erstes = name === "", iName = h("input", {required: true, pattern: "[a-z0-9_\\-]{1,30}", title: "Kleinbuchstaben, Ziffern, - und _", placeholder: "neu", autocomplete: "off", spellcheck: "false"})
    const iUrl = h("input", {value: i.url, required: !erstes, placeholder: "http://192.168.1.10:8086", spellcheck: "false"}), iOrg = h("input", {value: i.org, autocomplete: "off", spellcheck: "false"}), iBucket = h("input", {value: i.bucket, autocomplete: "off", spellcheck: "false"}), iToken = geheim(i.hat_token)
    const ziel = () => name ?? iName.value.trim()
    return h("form", {class: "formular", onsubmit: ev => mache(ev, async () => { await verbinde("influx", {name: ziel(), neu: name === null, url: iUrl.value, org: iOrg.value, bucket: iBucket.value, token: iToken.value || null}, ziel() ? `InfluxDB ${ziel()}` : "InfluxDB") })},
      name === null && feld("Name", iName, "So nennen Skripte dieses Ziel: self.influx(…, ziel=\"neu\")"),
      feld("Adresse", iUrl), h("div", {class: "zwei"}, feld("Organisation", iOrg), feld("Bucket", iBucket)), feld("Zugangsschlüssel (Token)", iToken, "In InfluxDB unter Load Data, API Tokens. Schreibrecht auf diesen Bucket genügt."), h("div", {class: "reihe"}, h("button", {class: "knopf haupt"}, "Prüfen und speichern"), i.url && knopf("Trennen", () => frage(erstes ? "InfluxDB trennen?" : `InfluxDB „${name}“ trennen?`, "Skripte schreiben dann keine Messwerte mehr dorthin. Gespeicherte Werte bleiben erhalten.", "Trennen", async () => { await api("einstellungen/influx", {name, url: "", org: "", bucket: ""}); await hole(); zeige() }))), name !== null && letzterTest("influx/" + name))
  }
  const influxTeil = [influxForm("", d.influx), Object.entries(d.influx_weitere).map(([n, i]) => [h("h3", {style: "margin:28px 0 12px"}, `Weitere InfluxDB: ${n}`), influxForm(n, i)]),
    d.influx.url && h("details", {style: "margin-top:20px"}, h("summary", {}, "Weitere InfluxDB hinzufügen"), h("p", {class: "hilfe", style: "margin:10px 0"}, "Zum Beispiel für einen Umzug: Alte Skripte schreiben weiter in die erste, neue in diese. Fällt eine aus, schreibt die andere weiter."), influxForm(null, {url: "", org: "", bucket: ""}))]
  // Benachrichtigung: je Weg ein Formular, gespeichert wird erst nach einer Testnachricht
  const letzte = l => l?.length > 0 && h("details", {}, h("summary", {}, `Letzte Nachrichten (${l.length})`), h("ul", {class: "zustellungen"}, l.map(z => h("li", {}, h("details", {}, h("summary", {}, `${datum(z.zeit * 1000)}: ${z.betreff} `, z.grund ? marke("schlecht", z.ging ? "Nur teilweise" : "Fehlgeschlagen") : marke("gut", "Übergeben")), h("p", {class: "leise klein"}, "An " + z.an.join(", ")), schritte(z))))))
  const weg = (k, name, felder, werte, text) => { const stand = status.benachrichtigung.kanaele.find(x => x.kanal === k), an = d[k].an
    return h("form", {class: "formular", onsubmit: ev => mache(ev, () => verbinde("benachrichtigung/" + k, {an: true, ...werte()}, name, k === "email" ? "Der Postausgangsserver hat die Mail angenommen, ab hier ist sie nicht mehr in der Hand von RUSH. Kommt sie nicht an, schau zuerst in den Spam-Ordner. Sonst hilft das Versandprotokoll beim Mailanbieter, die Kennung steht im Ablauf." : "Der Signal-Container hat die Nachricht verschickt."))},
      h("div", {class: "reihe"}, h("h3", {}, name), !an ? marke("ruhig", "Aus") : stand?.fehler ? marke("schlecht", "Kommt nicht an") : marke("gut", "An")), stand?.fehler && h("p", {class: "leise klein"}, stand.fehler), text && h("p", {class: "leise klein"}, text), felder,
      h("div", {class: "reihe"}, h("button", {class: "knopf haupt"}, an ? "Testen und speichern" : "Testen und einschalten"), an && knopf("Ausschalten", ev => mache(ev, async () => { await api("einstellungen/benachrichtigung/" + k, {an: false}); hinweis(`${name} ausgeschaltet`); await hole(); zeige() }))), letzte(d.zustellungen[k])) }
  const ml = d.email, sg = d.signal, PORT = {starttls: 587, tls: 465, keine: 25}
  const mHost = h("input", {value: ml.host, required: true, placeholder: "smtp.example.org", spellcheck: "false"}), mPort = h("input", {inputmode: "numeric", value: ml.port}), mArt = h("select", {}, [["starttls", "STARTTLS"], ["tls", "TLS"], ["keine", "Keine"]].map(([k, t]) => h("option", {value: k, selected: k === ml.sicherheit}, t)))
  mArt.onchange = () => { if (Object.values(PORT).includes(Number(mPort.value))) mPort.value = PORT[mArt.value] }
  const mNutzer = h("input", {value: ml.nutzer, autocomplete: "off", spellcheck: "false"}), mPw = geheim(ml.hat_passwort), mVon = h("input", {value: ml.absender, type: "email", placeholder: "wie der Benutzer"}), mAn = h("input", {value: ml.empfaenger.join(", "), required: true, spellcheck: "false", placeholder: "name@example.org"})
  const emailForm = weg("email", "E-Mail", [feld("Postausgangsserver (SMTP)", mHost), h("div", {class: "zwei"}, feld("Verschlüsselung", mArt), feld("Port", mPort)), h("div", {class: "zwei"}, feld("Benutzer", mNutzer), feld("Passwort", mPw, "Manche Anbieter verlangen ein eigenes App-Passwort.")), h("div", {class: "zwei"}, feld("Absender", mVon), feld("Empfänger", mAn, "Mehrere mit Komma trennen."))],
    () => ({host: mHost.value, port: mPort.value, sicherheit: mArt.value, nutzer: mNutzer.value, passwort: mPw.value || null, absender: mVon.value, empfaenger: mAn.value}))
  const gUrl = h("input", {value: sg.url, required: true, placeholder: "http://signal-api:8080", spellcheck: "false"}), gVon = h("input", {value: sg.absender, required: true, inputmode: "tel", placeholder: "+491701234567"}), gAn = h("input", {value: sg.empfaenger.join(", "), required: true, spellcheck: "false", placeholder: "+491701234567"})
  const signalForm = weg("signal", "Signal", [feld("Adresse des Containers", gUrl), h("div", {class: "zwei"}, feld("Nummer des Absenders", gVon, "Die Nummer, die im Container angemeldet ist."), feld("Empfänger", gAn, "Mehrere mit Komma trennen, Gruppen als group.…"))],
    () => ({url: gUrl.value, absender: gVon.value, empfaenger: gAn.value}), ["Braucht einen eigenen Container mit ", h("a", {href: "https://github.com/bbernhard/signal-cli-rest-api", target: "_blank", rel: "noreferrer"}, "signal-cli-rest-api"), " im selben Docker-Netz."])
  const wiederGut = haken("Auch melden, wenn es wieder geht", d.benachrichtigung.behoben), praefix = h("input", {value: d.benachrichtigung.praefix, maxlength: 40, placeholder: "ohne", autocomplete: "off", spellcheck: "false"})
  const meldeForm = h("form", {class: "formular", style: "margin-bottom:28px", onsubmit: ev => mache(ev, async () => { await api("einstellungen/benachrichtigung", {behoben: wiederGut.eingabe.checked, praefix: praefix.value}); hinweis("Gespeichert") })},
    feld("Präfix", praefix, "Steht am Anfang jeder Nachricht, bei E-Mails im Betreff. Zum Beispiel [RUSH]."), wiederGut, h("div", {}, h("button", {class: "knopf"}, "Speichern")))
  const auto = haken("Neue Versionen automatisch übernehmen", d.update.an, "Nur nach bestandenen Tests. Startet eine neue Version nicht, läuft von selbst wieder die vorige."), minuten = h("select", {}, [1, 5, 15, 60, 360, 1440].map(n => h("option", {value: n, selected: n === d.update.minuten}, `Alle ${dauer(n * 60)}`.replace("Alle 1 Minute", "Jede Minute").replace("Alle 1 Stunde", "Jede Stunde").replace("Alle 1 Tag", "Einmal am Tag"))))
  const updateForm = h("form", {class: "formular", onsubmit: ev => mache(ev, async () => { await api("einstellungen/update", {an: auto.eingabe.checked, minuten: Number(minuten.value)}); hinweis("Gespeichert") })}, auto, feld("Nach Neuem sehen", minuten), h("div", {}, h("button", {class: "knopf haupt"}, "Speichern")))
  const alt = h("input", {type: "password", autocomplete: "current-password", required: true}), neu = h("input", {type: "password", autocomplete: "new-password", required: true, minlength: 8})
  const pwForm = h("form", {class: "formular", onsubmit: ev => mache(ev, async () => { await api("einstellungen/passwort", {alt: alt.value, neu: neu.value}); alt.value = neu.value = ""; hinweis("Passwort geändert, andere Geräte sind abgemeldet") })}, h("div", {class: "zwei"}, feld("Bisheriges Passwort", alt), feld("Neues Passwort", neu, "Mindestens 8 Zeichen")), h("div", {}, h("button", {class: "knopf"}, "Passwort ändern")))
  setze(e, kopf("Einstellungen"), h("section", {}, h("h2", {style: "margin-bottom:14px"}, "MQTT-Broker"), mqttForm),
    h("section", {class: "abschnitt"}, h("h2", {}, "Benachrichtigung"), h("p", {class: "leise", style: "max-width:65ch;margin-bottom:18px"}, "RUSH meldet sich, wenn auf der Übersicht etwas Aufmerksamkeit braucht. Was sich in ein paar Minuten von selbst erledigt, wird nicht gemeldet. Sind beide Wege an, gehen Nachrichten über beide."),
      meldeForm, h("div", {class: "nebeneinander"}, signalForm, emailForm)),
    h("section", {class: "abschnitt"}, h("h2", {}, "Neustart des Brokers"), neustartForm),
    h("section", {class: "abschnitt"}, h("h2", {}, "InfluxDB"), h("p", {class: "leise", style: "max-width:65ch;margin-bottom:18px"}, "Für Skripte, die Messwerte aufzeichnen. Die Vorlage „Steckdosen nach InfluxDB“ ist ein fertiges Beispiel."), influxTeil),
    h("section", {class: "abschnitt"}, h("h2", {}, "GitHub und Gitea"), h("p", {class: "leise", style: "max-width:65ch;margin-bottom:18px"}, "Hier werden deine Skripte gesichert. Lege dort ein leeres, privates Repository an und trage es hier ein. Du kannst eines oder beide verbinden, beide bleiben auf gleichem Stand."),
      h("div", {class: "nebeneinander"}, git("github", "GitHub", "https://github.com/name/skripte", h("span", {}, "In GitHub unter Settings, Developer settings, Fine-grained tokens. Nur dieses Repository auswählen und bei Contents „Read and write“ erlauben.")), git("gitea", "Gitea", "https://gitea.example.org/name/skripte", "In Gitea unter Einstellungen, Anwendungen. Bei repository „Lesen und Schreiben“ erlauben."))),
    h("section", {class: "abschnitt"}, h("h2", {}, "Autoupdate"), updateForm), h("section", {class: "abschnitt"}, h("h2", {}, "Passwort"), pwForm))
}

beginne(); takt()
