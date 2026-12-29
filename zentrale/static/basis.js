// Bausteine: Elemente, Anfragen, Hinweise, Dialoge
export function h(name, attribute, ...kinder) {
  const e = name === "svg" ? null : document.createElement(name)
  for (const [k, v] of Object.entries(attribute || {})) {
    if (v == null || v === false) continue
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v)
    else if (k === "class") e.className = v
    else if (["value", "checked", "disabled", "hidden", "open", "selected"].includes(k)) e[k] = v
    else e.setAttribute(k, v === true ? "" : v)
  }
  e.append(...kinder.flat(3).filter(k => k != null && k !== false).map(k => k instanceof Node ? k : String(k)))
  return e
}
export const setze = (e, ...kinder) => { e.replaceChildren(...kinder.flat(3).filter(k => k != null && k !== false).map(k => k instanceof Node ? k : String(k))); return e }

const PFADE = {
  uebersicht: "M4 11 12 4l8 7M6 10v10h12V10M10 20v-5h4v5", skripte: "m8 7-5 5 5 5M16 7l5 5-5 5M13.500 5l-3 14",
  szenen: "M5 4h14v10H5ZM9 20h6M12 14v6M9 9l2 2 4-4",
  live: "M4 12h3m10 0h3M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6ZM6.500 6.500a8 8 0 0 0 0 11M17.500 6.500a8 8 0 0 1 0 11",
  topics: "M4 6h16M4 12h10M4 18h6M18 11v8m-3-3 3 3 3-3", ueberwachung: "M3 12h4l3-7 4 14 3-7h4",
  versionen: "M6 4v10a4 4 0 0 0 4 4h4M6 8a2 2 0 1 0 0-4 2 2 0 0 0 0 4ZM16 20a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z",
  protokoll: "M6 3h9l4 4v14H6ZM9 11h7M9 15h7", einstellungen: "M4 7h9m4 0h3M4 17h3m4 0h9M15 9.500a2.500 2.500 0 1 0 0-5 2.500 2.500 0 0 0 0 5ZM9 19.500a2.500 2.500 0 1 0 0-5 2.500 2.500 0 0 0 0 5Z",
  laufzeit: "M4 4v16h16M8 16v-4m4 4V8m4 8v-6",
  gut: "m5 13 4 4L19 7", schlecht: "M12 7v6m0 4v.010M12 3 2.500 20h19Z", achtung: "M12 8v5m0 3v.010M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z",
  ordner: "M3 7a1.500 1.500 0 0 1 1.500-1.500H9l2 2.500h8.500A1.500 1.500 0 0 1 21 9.500v8a1.500 1.500 0 0 1-1.500 1.500h-15A1.500 1.500 0 0 1 3 17.500Z",
  menue: "M4 6h16M4 12h16M4 18h16", weiter: "m9 5 7 7-7 7", zurueck: "m15 5-7 7 7 7",
  ruhig: "M7 12h10M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z",
}
export function bild(name) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg")
  for (const [k, v] of Object.entries({viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true"})) s.setAttribute(k, v)
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path")
  p.setAttribute("d", PFADE[name]); s.append(p)
  return s
}
export const marke = (art, text) => h("span", {class: "z " + art}, bild(art), text)
export const knopf = (text, tun, mehr = {}) => h("button", {type: "button", class: "knopf " + (mehr.art || ""), onclick: tun, disabled: mehr.aus, id: mehr.id, title: mehr.titel}, text)

export class Fehler extends Error { constructor(text, daten, code) { super(text); this.daten = daten; this.code = code } }
export async function api(pfad, daten) {
  let r
  try {
    r = await fetch("api/" + pfad, daten === undefined ? {} : daten instanceof Blob ? {method: "POST", headers: {"Content-Type": "application/octet-stream", "X-Zentrale": "1"}, body: daten} : {method: "POST", headers: {"Content-Type": "application/json", "X-Zentrale": "1"}, body: JSON.stringify(daten)})
  } catch { throw new Fehler("Keine Verbindung zu RUSH", {}, 0) }
  const antwort = await r.json().catch(() => ({}))
  if (!r.ok) {
    if (r.status === 401) window.dispatchEvent(new Event("abgemeldet"))
    throw new Fehler(antwort.fehler || (r.status >= 502 ? "RUSH startet gerade neu" : `Fehler ${r.status}`), antwort, r.status)
  }
  return antwort
}

export function hinweis(text, schlecht) {
  const e = h("div", {class: schlecht ? "schlecht" : ""}, text)
  const platz = document.getElementById("hinweise")
  platz.replaceChildren(e)
  // Ein offenes Fenster liegt über allem. Als neu geöffnetes Popover liegt der Hinweis noch darüber
  platz.popover = "manual"; if (platz.matches(":popover-open")) platz.hidePopover()
  platz.showPopover()
  setTimeout(() => e.remove(), schlecht ? 8000 : 4000)
}
/** Führt eine Aktion aus, sperrt solange den Knopf und zeigt Fehler verständlich an. */
export async function mache(ereignis, tun) {
  const k = ereignis?.submitter || ereignis?.currentTarget
  ereignis?.preventDefault?.()
  if (k?.disabled) return
  if (k instanceof HTMLButtonElement) { k.disabled = true; k.prepend(h("span", {class: "dreher"})) }
  try { return await tun() }
  catch (f) { hinweis(f.message, true); if (!(f instanceof Fehler)) console.error(f) }
  finally { if (k instanceof HTMLButtonElement) { k.disabled = false; k.querySelector(".dreher")?.remove() } }
}

export function dialog(titel, inhalt, {ja = "Speichern", tun, links, nur} = {}) {
  const fehler = h("div", {class: "kasten schlecht", role: "alert", hidden: true})
  const f = h("form", {novalidate: true, onsubmit: e => mache(e, async () => {
    fehler.hidden = true
    if (!f.reportValidity()) return
    try { if (await tun() !== false) d.close() } catch (x) {
      if (!(x instanceof Fehler)) throw x
      setze(fehler, x.message); fehler.hidden = false; fehler.scrollIntoView({block: "nearest"})
    }
  })},
    h("h2", {}, titel), inhalt, fehler,
    h("div", {class: "fuss"}, links && h("div", {class: "links"}, links(() => d.close())),
      !nur && knopf("Abbrechen", () => d.close()), h("button", {class: "knopf haupt"}, ja)))
  const d = h("dialog", {onclose: () => d.remove(), "aria-label": titel}, f)
  document.body.append(d); d.showModal()
  return d
}
export const frage = (titel, text, ja, tun) => dialog(titel, h("p", {}, text), {ja, tun})

let laufend = 0
export function feld(text, eingabe, hilfe) {
  eingabe.id ||= "f" + ++laufend
  return h("label", {class: "feld", for: eingabe.id}, text, eingabe, hilfe && h("small", {}, hilfe))
}
/** Zeigt einen Fehler direkt am Feld, text = null nimmt ihn wieder weg. */
export function feldFehler(eingabe, text) {
  const l = eingabe.closest("label"); l.querySelector(".feld-fehler")?.remove()
  eingabe.setAttribute("aria-invalid", String(!!text)); if (!text) return
  eingabe.after(h("small", {class: "feld-fehler", role: "alert"}, text))
  const zu = l.closest("details"); if (zu) zu.open = true
}
export const haken = (text, an, hilfe, tun) => { const e = h("input", {type: "checkbox", role: "switch", class: "schalter", checked: an, onchange: tun}); const l = h("label", {class: "haken"}, e, h("span", {}, text, hilfe && h("small", {}, hilfe))); l.eingabe = e; return l }

export function vor(zeit) {
  if (!zeit) return "nie"
  const s = Math.max(0, Date.now() / 1000 - zeit)
  if (s < 5) return "gerade"
  if (s < 90) return `vor ${Math.round(s)} s`
  if (s < 5400) return `vor ${Math.round(s / 60)} min`
  if (s < 129600) return `vor ${Math.round(s / 3600)} Std.`
  return `vor ${Math.round(s / 86400)} Tagen`
}
export const uhr = zeit => new Date(zeit * 1000).toLocaleTimeString("de-DE")
export const datum = text => new Date(text).toLocaleString("de-DE", {day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit"})
export const mehrzahl = (n, eins, viele) => `${n} ${n === 1 ? eins : viele}`

/** Testname für Menschen */
function testname(t) {
  const [name, fall] = t.name.match(/^(\w+?)(?:\[(.*)\])?$/s)?.slice(1) || [t.name]
  if (name === "test_laedt") return `${fall === "system.py" ? "Vereinheitlichung und Überwachung" : fall} lässt sich laden`
  if (name === "test_beispiel") return `Beispiel für ${fall}`
  if (name === "test_dienste") return "Tabelle der Dienste ist gültig"
  const text = name.replace(/^test_/, "").replaceAll("_", " ")
  return text[0].toUpperCase() + text.slice(1) + (fall ? ` (${fall})` : "")
}
/** Ergebnis einer Prüfung. springe(datei, zeile) ist optional. */
export function pruefung(p, springe) {
  if (!p) return ""
  const rot = p.tests.filter(t => !t.ok), gut = p.tests.length - rot.length
  if (p.ok) return h("div", {class: "kasten"}, marke("gut", `Alle ${mehrzahl(gut, "Test", "Tests")} grün`), h("span", {class: "leise klein"}, `in ${p.dauer.toLocaleString("de-DE")} s`),
    h("details", {}, h("summary", {class: "klein"}, "Was wurde geprüft?"), h("ul", {class: "klein"}, p.tests.map(t => h("li", {}, testname(t))))))
  return h("div", {class: "kasten schlecht"},
    marke("schlecht", rot.length ? `${rot.length} von ${mehrzahl(p.tests.length, "Test", "Tests")} rot` : "Die Tests laufen nicht durch"),
    h("ul", {class: "tests"}, rot.map(t => h("li", {}, h("b", {}, testname(t)), h("pre", {}, t.meldung),
      t.datei && springe && h("button", {type: "button", class: "knopf", onclick: () => springe(t.datei, t.zeile)}, `Zu ${t.datei.split("/").pop()}, Zeile ${t.zeile}`)))),
    h("details", {open: !rot.length}, h("summary", {class: "klein"}, "Vollständige Ausgabe"), h("pre", {}, p.ausgabe)))
}
/** Wo ein Skript im Repository liegt. Neue ohne Angabe auf der obersten Ebene */
export function skriptPfad(status, datei, ordner = "") {
  ordner = status.skripte.find(k => k.datei === datei)?.ordner ?? ordner
  return `skripte/regeln/${ordner && ordner + "/"}${datei}`
}
/** Antwort nach dem Speichern: true, wenn die Änderung live ist */
export function fertig(antwort, was = "Gespeichert") {
  if (antwort.unveraendert) { hinweis("Keine Änderung"); return true }
  if (antwort.ok) { hinweis(was.replace(/\.$/, "") + "."); return true }
  dialog("Nicht übernommen", [h("p", {}, "Die Tests sind rot. Der bisherige Stand läuft unverändert weiter."), pruefung(antwort.pruefung)], {ja: "Verstanden", nur: true, tun: () => true})
  return false
}
