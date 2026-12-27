/** Live-Ansicht aller Nachrichten und der Baukasten, der aus ihnen Skripte macht. */
import {h, setze, bild, marke, knopf, api, hinweis, mache, frage, feld, haken, uhr, mehrzahl, fertig, skriptPfad} from "./basis.js"
import {ausTopic} from "./szenen.js"

const SPEICHER = "baukasten", ZEILEN = 400
const SCHALT = /^(on|off|true|false|an|aus|ein|open|closed|offen|zu|online|offline|yes|no|ja|nein)$/i
const ZEIT = /^(time|timestamp|ts|last_seen|zeit|datum|date|uptime)$/i
const leer = () => ({titel: "", ausloeser: [], bedingungen: [], aktionen: []})
const lies = () => { try { return JSON.parse(localStorage.getItem(SPEICHER)) || leer() } catch { return leer() } }
const merke = plan => localStorage.setItem(SPEICHER, JSON.stringify(plan))
const belegt = plan => plan.ausloeser.length + plan.bedingungen.length + plan.aktionen.length > 0

export function flach(roh) {
  const aus = []; const geh = (w, p) => { if (w && typeof w === "object") Object.entries(w).forEach(([k, v]) => geh(v, [...p, k])); else if (p.length) aus.push({feld: p.join("."), wert: w}) }
  try { geh(JSON.parse(roh), []) } catch { /* kein JSON */ }
  return aus.slice(0, 200)
}
const istZahl = w => w !== "" && w !== null && typeof w !== "boolean" && Number.isFinite(Number(String(w).replace(",", ".")))

/** Macht aus einer Nachricht einen Vorschlag für Auslöser oder Bedingung. */
function vergleich(n, bedingung) {
  const felder = flach(n.wert), f = felder.find(x => SCHALT.test(String(x.wert))) || felder.find(x => istZahl(x.wert) && !ZEIT.test(x.feld.split(".").pop())) || felder[0]
  const wert = String(f ? f.wert ?? "" : felder.length ? "" : n.wert), basis = {art: "nachricht", topic: n.topic, feld: f?.feld || "", beispiel: n.wert}
  if (istZahl(wert) && !bedingung) return {...basis, vergleich: "", wert, einmal: true}
  if (istZahl(wert)) return {...basis, vergleich: "groesser", wert}
  return wert.length > 200 || !wert ? {...basis, vergleich: bedingung ? "ungleich" : "", wert: ""} : {...basis, vergleich: "gleich", wert}
}

/** Öffnet ein fertiges Skript wieder im Baukasten. */
export function oeffne(plan, datei, blob) {
  const los = () => { merke({...plan, datei, blob}); location.hash = "live" }
  const alt = lies()
  belegt(alt) && alt.datei !== datei ? frage("Angefangenes Skript ersetzen?", "Im Baukasten liegt noch ein anderes, nicht gespeichertes Skript.", "Ersetzen", async () => los()) : los()
}

let zu = () => {}
/** Menü an einer Stelle, bei einer Nachricht mit ihrem Inhalt darüber.
    Schließt selbst: Beim automatischen Schließen verhalten sich die Browser nach einem Rechtsklick verschieden. */
export function menue(x, y, n, punkte) {
  zu()
  const m = h("div", {class: "menue", popover: "manual", role: "menu", "aria-label": n.topic},
    n.wert != null && h("div", {class: "menue-kopf"}, h("b", {class: "mono"}, n.topic), h("pre", {}, n.wert.slice(0, 2000))),
    punkte.filter(Boolean).map(([text, tun]) => h("button", {type: "button", role: "menuitem", onclick: () => { zu(); tun() }}, text)))
  const vorher = document.activeElement, daneben = e => { if (!m.contains(e.target)) zu() }
  zu = () => { zu = () => {}; document.removeEventListener("pointerdown", daneben, true); const drin = m.contains(document.activeElement); m.remove(); if (drin && vorher?.isConnected) vorher.focus({preventScroll: true}) }
  document.addEventListener("pointerdown", daneben, true)
  m.addEventListener("keydown", e => {
    const alle = [...m.querySelectorAll("[role=menuitem]")], i = alle.indexOf(document.activeElement)
    if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); return zu() }
    const ziel = {ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: -1}[e.key]
    if (ziel !== undefined) { e.preventDefault(); alle.at(ziel % alle.length).focus() }
  })
  document.body.append(m); m.showPopover()
  const r = m.getBoundingClientRect()
  m.style.left = Math.max(8, Math.min(x, innerWidth - r.width - 8)) + "px"; m.style.top = Math.max(8, Math.min(y, innerHeight - r.height - 8)) + "px"
  m.querySelector("[role=menuitem]").focus({preventScroll: true})
  return m
}

export async function live(e, s, {filter, kopf, status, hole, uebersetze, sende, kopiere, grenzwert}) {
  // ---------- Nachrichten ----------
  const suche = h("input", {type: "search", value: filter, placeholder: "Filtern nach Topic oder Inhalt", "aria-label": "Nachrichten filtern", title: "Auch mit Platzhaltern: shelly/# oder tele/+/SENSOR", oninput: () => { clearTimeout(suche.t); suche.t = setTimeout(neuLaden, 250) }})
  const liste = h("div", {class: "strom"}), lage = h("p", {class: "leise klein", "aria-live": "off"})
  const pauseKnopf = knopf("Anhalten", () => { angehalten = !angehalten; setze(pauseKnopf, angehalten ? "Weiter" : "Anhalten"); male() })
  let ab = 0, wartend = [], angehalten = false, maus = false, offen = null, holt = false, runde = 0, gezeigt = 0
  liste.addEventListener("pointerenter", ev => { if (ev.pointerType === "mouse") { maus = true; male() } })
  liste.addEventListener("pointerleave", () => { maus = false; male() })
  const steht = () => angehalten || (maus && gezeigt > 0) || offen?.isConnected
  const waehle = z => { liste.querySelector(".gewaehlt")?.classList.remove("gewaehlt"); z.classList.add("gewaehlt") }
  function zeile(n) {
    const auf = (x, y) => { waehle(mehr.parentElement); offen = menue(x, y, n, [
      !n.binaer && ["Als Auslöser verwenden", () => dazu("ausloeser", vergleich(n))],
      !n.binaer && ["Als Bedingung verwenden", () => dazu("bedingungen", vergleich(n, true))],
      !n.binaer && ["Als Aktion verwenden", () => dazu("aktionen", {art: "senden", topic: n.topic, wert: n.wert, behalten: n.retained})],
      !n.binaer && ["Gerät für Szenen", () => ausTopic(n.topic).catch(x => hinweis(x.message, true))],
      !n.binaer && ["Grenzwert überwachen", () => grenzwert(n.topic)],
      ["Nur dieses Topic zeigen", () => { suche.value = n.topic; neuLaden() }],
      !n.binaer && ["Nachricht senden", () => sende(n.topic, n.wert)],
      ["Topic kopieren", () => kopiere(n.topic)], !n.binaer && ["Inhalt kopieren", () => kopiere(n.wert)],
      !n.binaer && !n.topic.startsWith("haus/") && ["Topic vereinheitlichen", () => uebersetze({von: n.topic, roh: n.wert}, async () => {})]]) }
    const mehr = h("button", {type: "button", class: "mehr", "aria-haspopup": "menu", "aria-label": `Menü zu ${n.topic}`, onclick: ev => { ev.stopPropagation(); const r = mehr.getBoundingClientRect(); auf(r.right - 260, r.bottom + 4) }}, "⋯")
    return h("div", {class: "strom-zeile", oncontextmenu: ev => { ev.preventDefault(); auf(ev.clientX, ev.clientY) }, onclick: ev => {
      // Mit der Maus wählt ein Klick nur aus, auf dem Touchscreen gibt es keinen Rechtsklick
      if (ev.pointerType === "touch") return auf(ev.clientX, ev.clientY)
      waehle(ev.currentTarget)
    }},
      h("time", {}, uhr(n.zeit)), h("span", {class: "n"}, n.topic), h("span", {class: "w"}, n.retained && h("small", {}, "gespeichert "), n.wert.slice(0, 300)), mehr)
  }
  function male() {
    if (!steht() && wartend.length) {
      liste.querySelector(".leer")?.remove()
      liste.prepend(...wartend.slice(-ZEILEN).reverse().map(zeile)); wartend = []
      while (liste.childElementCount > ZEILEN) liste.lastChild.remove()
      gezeigt = liste.childElementCount
    }
    const st = status()
    setze(lage, !st.mqtt.eingerichtet ? "" : !st.mqtt.verbunden ? "Keine Verbindung zum Broker" : steht() ? `${angehalten ? "Angehalten" : "Angehalten, solange die Maus über der Liste ist"}${wartend.length ? `, ${wartend.length >= ZEILEN ? "mehr als " : ""}${mehrzahl(wartend.length, "neue Nachricht", "neue Nachrichten")}` : ""}` : "Läuft mit. Rechtsklick auf eine Nachricht oder „⋯“ öffnet das Menü.")
    if (!gezeigt && !wartend.length && !liste.childElementCount)
      setze(liste, h("div", {class: "leer"}, !st.mqtt.eingerichtet ? [h("h2", {}, "Kein Broker verbunden"), h("a", {class: "knopf haupt", href: "#einstellungen/mqtt"}, "Broker verbinden")] : [h("h2", {}, suche.value ? "Kein Treffer" : "Noch keine Nachrichten"), h("p", {}, "Neue Nachrichten erscheinen hier sofort.")]))
  }
  async function holeNeue() {
    if (holt) return; holt = true
    const meine = runde
    try {
      const d = await api(`nachrichten?ab=${ab}&suche=${encodeURIComponent(suche.value)}`)
      if (meine !== runde) return
      // Nach einem Neustart zählt RUSH wieder von vorn
      if (d.nummer < ab) { ab = 0; return }
      ab = d.nummer; wartend = [...wartend, ...d.nachrichten].slice(-ZEILEN); male()
    } finally { holt = false }
  }
  async function neuLaden() { runde++; ab = 0; wartend = []; gezeigt = 0; maus = false; holt = false; setze(liste); await holeNeue().catch(() => {}) }

  // ---------- Baukasten ----------
  let plan = lies(), entwurf = 0
  const kasten = h("aside", {class: "baukasten", "aria-label": "Baukasten"}), satz = h("p", {class: "klein", "aria-live": "polite"})
  const dazu = (wohin, x) => { plan[wohin].push(x); geaendert(true); hinweis({ausloeser: "Als Auslöser übernommen", bedingungen: "Als Bedingung übernommen", aktionen: "Als Aktion übernommen"}[wohin]); if (innerWidth < 1080) kasten.scrollIntoView({behavior: "smooth"}) }
  const sauber = () => ({titel: plan.titel || "Neues Skript", ausloeser: plan.ausloeser, bedingungen: plan.bedingungen, aktionen: plan.aktionen})
  function geaendert(neuMalen) {
    merke(plan); if (neuMalen) baue()
    clearTimeout(satz.t); const nr = ++entwurf
    satz.t = setTimeout(async () => {
      if (!belegt(plan)) return
      try { const r = await api("baukasten", {plan: sauber()}); if (nr === entwurf) { satz.className = "klein"; setze(satz, r.beschreibung) } } catch (f) { if (nr === entwurf) { satz.className = "klein leise"; setze(satz, f.message) } }
    }, 350)
  }
  const wahl = (x, name, werte, danach) => { const w = h("select", {onchange: () => { x[name] = w.value; danach?.(); geaendert(!!danach) }}, werte.map(([k, t]) => h("option", {value: k, selected: String(x[name] ?? "") === k}, t))); return w }
  const text = (x, name, mehr = {}) => { const t = h("input", {value: x[name] ?? "", autocomplete: "off", spellcheck: "false", oninput: () => { x[name] = t.value; geaendert() }, ...mehr}); return t }
  const an = (x, name, titel, hilfe) => { const k = haken(titel, !!x[name], hilfe, () => { x[name] = k.eingabe.checked; geaendert() }); return k }
  function karte(listenname, x, i, titel, ...inhalt) {
    const l = plan[listenname], schiebe = d => { l.splice(i, 1); l.splice(i + d, 0, x); geaendert(true) }
    return h("li", {class: "karte"}, h("div", {class: "reihe"}, h("b", {}, titel), h("span", {class: "knoepfe"},
      listenname === "aktionen" && l.length > 1 && [h("button", {type: "button", "aria-label": "Nach oben", disabled: i === 0, onclick: () => schiebe(-1)}, "↑"), h("button", {type: "button", "aria-label": "Nach unten", disabled: i === l.length - 1, onclick: () => schiebe(1)}, "↓")],
      h("button", {type: "button", "aria-label": `${titel} entfernen`, onclick: () => { l.splice(i, 1); geaendert(true) }}, "×"))), inhalt)
  }
  function nachrichtKarte(name, x, i) {
    const felder = flach(x.beispiel || ""), ausloeser = name === "ausloeser"
    if (x.feld && !felder.some(f => f.feld === x.feld)) felder.unshift({feld: x.feld, wert: ""})
    const arten = [...(ausloeser ? [["", felder.length || x.einmal ? "irgendein Wert" : "jede Nachricht"]] : []), ["gleich", "ist"], ["ungleich", "ist nicht"], ["groesser", "größer als"], ["kleiner", "kleiner als"]]
    return karte(name, x, i, "Nachricht", feld("Topic", text(x, "topic")),
      felder.length > 0 && feld("Wert aus der Nachricht", wahl(x, "feld", [["", "ganze Nachricht"], ...felder.map(f => [f.feld, f.wert === "" ? f.feld : `${f.feld} = ${String(f.wert).slice(0, 40)}`])], () => { const f = felder.find(f => f.feld === x.feld); if (f && x.vergleich) x.wert = String(f.wert ?? "") })),
      h("div", {class: "zwei"}, feld("Vergleich", wahl(x, "vergleich", arten, () => { if (ausloeser) x.einmal = ["groesser", "kleiner"].includes(x.vergleich) })), x.vergleich && feld("Wert", text(x, "wert"))),
      ausloeser && an(x, "einmal", x.vergleich ? "Nur, wenn es neu zutrifft" : "Nur, wenn sich der Wert ändert", x.vergleich ? "Sonst löst jede passende Nachricht aus." : null))
  }
  const zeitwahl = (x, was) => h("div", {class: "zwei"}, feld(was, text(x, "menge", {type: "number", min: 1, required: true, oninput: ev => { x.menge = ev.target.value; x.sekunden = x.menge * x.einheit; geaendert() }})), feld("Einheit", wahl(x, "einheit", [["1", "Sekunden"], ["60", "Minuten"], ["3600", "Stunden"]], () => { x.sekunden = x.menge * x.einheit })))
  const mitEinheit = x => { if (x.menge == null) { x.einheit = String([3600, 60, 1].find(n => x.sekunden % n === 0)); x.menge = x.sekunden / x.einheit } return x }
  const ARTEN = {
    nachricht: nachrichtKarte, zeitfenster: (n, x, i) => karte(n, x, i, "Uhrzeit", h("div", {class: "zwei"}, feld("Von", text(x, "von", {type: "time"})), feld("Bis", text(x, "bis", {type: "time"})))),
    tag: (n, x, i) => karte(n, x, i, "Tag", feld("Heute ist", wahl(x, "tag", [["arbeitstag", "Arbeitstag"], ["frei", "freier Tag"], ["wochenende", "Wochenende"], ["feiertag", "Feiertag"]]), "Arbeitstag ist Montag bis Freitag ohne Feiertage, frei ist jeder andere. Das Bundesland steht in den Einstellungen.")),
    uhrzeit: (n, x, i) => karte(n, x, i, "Täglich", feld("Uhrzeit", text(x, "uhrzeit", {type: "time"}))),
    sonne: (n, x, i) => karte(n, x, i, "Sonne", h("div", {class: "zwei"}, feld("Ereignis", wahl(x, "ereignis", [["aufgang", "Sonnenaufgang"], ["untergang", "Sonnenuntergang"]])), feld("Versatz in Minuten", text(x, "versatz", {type: "number", min: -720, max: 720}), "Negativ heißt vorher"))),
    alle: (n, x, i) => karte(n, mitEinheit(x), i, "Regelmäßig", zeitwahl(x, "Alle")),
    warten: (n, x, i) => karte(n, mitEinheit(x), i, "Warten", zeitwahl(x, "Dauer")),
    senden: (n, x, i) => { const w = h("textarea", {rows: 2, spellcheck: "false", oninput: () => { x.wert = w.value; geaendert() }}); w.value = x.wert; return karte(n, x, i, "Nachricht senden", feld("Topic", text(x, "topic")), feld("Inhalt", w, plan.ausloeser.length && plan.ausloeser.every(a => a.art === "nachricht") ? "{wert} setzt den Wert des Auslösers ein." : null), an(x, "behalten", "Am Broker speichern", "Neue Empfänger bekommen den Wert dann sofort.")) }}
  const leereNachricht = {art: "nachricht", topic: "", feld: "", beispiel: "", vergleich: "gleich", wert: "", einmal: false}
  const DAZU = {ausloeser: [["Nachricht", leereNachricht], ["Uhrzeit", {art: "uhrzeit", uhrzeit: "07:30"}], ["Sonne", {art: "sonne", ereignis: "untergang", versatz: "0"}], ["Regelmäßig", {art: "alle", sekunden: 900}]],
    bedingungen: [["Nachricht", leereNachricht], ["Uhrzeit", {art: "zeitfenster", von: "22:00", bis: "06:00"}], ["Tag", {art: "tag", tag: "arbeitstag"}]], aktionen: [["Nachricht", {art: "senden", topic: "", wert: "ON", behalten: false}], ["Warten", {art: "warten", sekunden: 300}]]}
  const block = (name, titel, hilfe) => h("section", {}, h("h3", {}, titel), !plan[name].length && h("p", {class: "hilfe"}, hilfe),
    plan[name].length > 0 && h("ol", {class: "karten"}, plan[name].map((x, i) => (ARTEN[x.art] || nachrichtKarte)(name, x, i))),
    h("div", {class: "reihe dazu"}, DAZU[name].map(([t, x]) => knopf("+ " + t, () => { plan[name].push({...x}); geaendert(true) }, {art: "blass"}))))
  async function erzeuge() {
    if (!plan.titel.trim()) { kasten.querySelector("input").focus(); throw new Error("Gib dem Skript einen Namen.") }
    const r = await api("baukasten", {plan: sauber(), datei: plan.datei})
    if (!plan.datei && status().skripte.some(k => k.datei === r.datei)) throw new Error("Ein Skript mit diesem Namen gibt es schon.")
    return r
  }
  const weg = () => { plan = leer(); merke(plan); setze(satz); baue() }
  const speichere = ev => mache(ev, async () => {
    const r = await erzeuge(), b = plan.blob || {}
    const a = await api("speichern", {aenderungen: [{pfad: skriptPfad(status(), r.datei), inhalt: r.skript, blob: b.skript ?? null}, {pfad: "skripte/tests/test_" + r.datei, inhalt: r.test, blob: b.test ?? null}]})
    if (!fertig(a, plan.titel + " gespeichert")) return
    localStorage.removeItem("entwurf:" + r.datei); weg(); await hole(); location.hash = "skripte"
  })
  const alsCode = ev => mache(ev, async () => {
    const r = await erzeuge(), b = plan.blob || {}
    localStorage.setItem("entwurf:" + r.datei, JSON.stringify({neu: !b.skript, skript: r.skript, test: r.test, blob: {skript: b.skript ?? null, test: b.test ?? null}}))
    weg(); location.hash = "skripte/" + r.datei
  })
  function baue() {
    const da = belegt(plan)
    setze(kasten, h("div", {class: "reihe"}, h("h2", {}, plan.datei ? "Skript ändern" : "Skript zusammenstellen"), (da || plan.datei) && knopf("Verwerfen", () => frage("Zusammenstellung verwerfen?", plan.datei ? "Das gespeicherte Skript läuft unverändert weiter." : "Auslöser, Bedingungen und Aktionen gehen verloren.", "Verwerfen", async () => weg()), {art: "blass"})),
      !da && h("p", {class: "leise"}, "Klicke in der Liste mit der rechten Maustaste auf eine Nachricht oder auf „⋯“ und wähle, ob sie Auslöser, Bedingung oder Aktion sein soll."),
      feld("Name", text(plan, "titel", {placeholder: "Flurlicht bei Bewegung", maxlength: 80})),
      block("ausloeser", "Wenn", "Eines davon genügt, damit das Skript startet."), block("bedingungen", "Aber nur, solange", "Freiwillig. Alle müssen zutreffen."), block("aktionen", "Dann", "Läuft der Reihe nach ab."),
      da && [h("div", {class: "kasten"}, satz), status().mqtt.nur_lesen && h("p", {class: "klein z achtung", style: "white-space:normal"}, "„Nur zuhören“ ist an: Das Skript läuft, sendet aber nichts."),
        h("div", {class: "reihe"}, knopf("Testen und live schalten", speichere, {art: "haupt"}), knopf("Als Code öffnen", alsCode))])
  }
  // Beim Öffnen eines fertigen Skripts kennt der Plan nur noch das benutzte Feld, der Broker kennt alle
  async function ergaenze() {
    for (const x of [...plan.ausloeser, ...plan.bedingungen]) if (x.art === "nachricht" && x.topic && flach(x.beispiel || "").length < 2) try { const t = await api("topic?name=" + encodeURIComponent(x.topic)); if (!t.binaer) x.beispiel = t.wert } catch { /* sendet gerade nicht */ }
    if (seiteLebt) baue()
  }

  let seiteLebt = true
  setze(e, kopf("Live", "Alle Nachrichten am Broker, die neueste oben. Aus jeder kann ein Skript werden."),
    h("div", {class: "live"}, h("div", {}, h("div", {class: "live-kopf"}, suche, pauseKnopf), lage, liste), kasten))
  baue(); if (belegt(plan)) geaendert()
  if (plan.datei) ergaenze()
  const uhrwerk = async () => { if (!seiteLebt) return; if (!document.hidden) await holeNeue().catch(() => {}); setTimeout(uhrwerk, 1000) }
  s.ende = () => { seiteLebt = false; clearTimeout(satz.t); zu() }
  await uhrwerk()
}
