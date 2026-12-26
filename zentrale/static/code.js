/** Hilfe beim Schreiben im Editor: Vorschläge, Parameter, Beschreibungen und Fehler. Den Quelltext versteht der Server (codeanalyse.py). */
import {StateEffect, StateField, ViewPlugin, autocompletion, hoverTooltip, keymap, linter, lintGutter, showTooltip, startCompletion, syntaxTree} from "./codemirror.js"
import {h, api, vor} from "./basis.js"

const ART = {function: "function", class: "class", module: "namespace", keyword: "keyword", param: "property", statement: "variable", property: "property", instance: "variable"}
// Welche Werte ohne Namen Topics sind
const TOPIC_AN = {bei: [0], bei_allen: [0], bei_aenderung: [0], wenn: [0], gilt: [0], merke: [0], seit: [0], sende: [0], befehl: [0, 2], empfange: [0], werte: [0]}
const FELD_AN = {wenn: 2, gilt: 1, befehl: 3}
const still = versprechen => versprechen.catch(() => null)       // beim Tippen stört keine Fehlermeldung

const doku = text => h("div", {class: "cm-doku"}, String(text).split(/\n\s*\n/).map(a => h("p", {}, a)))

// ---------- Wo steht der Cursor? ----------
const lies = (state, k) => state.sliceDoc(k.from, k.to)
/** Der Text, in dem die Stelle liegt: {von, bis} ohne Anführungszeichen */
function textUm(state, stelle) {
  const k = syntaxTree(state).resolveInner(stelle, -1)
  if (k.name !== "String") return null
  const [, vorne, zeichen] = lies(state, k).match(/^([a-z]*)("""|'''|"|')/i) || []
  if (!zeichen || zeichen.length === 3 || vorne) return null
  const von = k.from + 1, zu = k.to > von && state.sliceDoc(k.to - 1, k.to) === zeichen
  return stelle < von || zu && stelle === k.to ? null : {knoten: k, von, bis: zu ? k.to - 1 : k.to}
}
/** Der Aufruf um einen Knoten: {name, stellen: Knoten ohne Namen, benannt: {name: Knoten}, nr, wort} */
function aufruf(state, knoten) {
  const liste = knoten.parent
  if (liste?.name !== "ArgList" || liste.parent.name !== "CallExpression") return null
  const a = {name: lies(state, liste.parent.firstChild).split(".").pop(), stellen: [], benannt: {}, nr: null, wort: null}
  let wort = null
  for (let k = liste.firstChild; k; k = k.nextSibling) {
    if (k.name === "VariableName" && k.nextSibling?.name === "AssignOp") { wort = lies(state, k); continue }
    if (["(", ")", ",", "AssignOp", "Comment"].includes(k.name)) { if (k.name === ",") wort = null; continue }
    if (k.from === knoten.from && k.to === knoten.to) { a.wort = wort; if (!wort) a.nr = a.stellen.length }
    if (wort) a.benannt[wort] = k; else a.stellen.push(k)
  }
  return a
}
/** Text eines Knotens, auch über eine Konstante: TOPIC = "haus/bad/temperatur" */
function textVon(state, knoten) {
  const text = knoten && lies(state, knoten)
  if (knoten?.name === "VariableName") return state.doc.toString().match(new RegExp(`^${text}\\s*(?::[^=\\n]+)?=\\s*(["'])(.*?)\\1`, "m"))?.[2]
  return knoten?.name === "String" ? text.replace(/^["']|["']$/g, "") : undefined
}

// ---------- Vorschläge ----------
async function topicVorschlaege(state, t, stelle) {
  const liste = await still(api("code/topics?suche=" + encodeURIComponent(state.sliceDoc(t.von, stelle))))
  return liste?.length ? {from: t.von, to: t.bis, filter: false, options: liste.map(x => ({label: x.topic, type: "topic", detail: x.wert ?? ""}))} : null
}
async function feldVorschlaege(state, t, a) {
  const topic = textVon(state, a.name === "befehl" ? a.benannt.bestaetigung || a.stellen[2] : a.benannt.topic || a.stellen[0])
  const eintrag = topic && await still(api("topic?name=" + encodeURIComponent(topic)))
  return eintrag?.felder.length ? {from: t.von, to: t.bis, validFor: /^[^"']*$/, options: eintrag.felder.map(f => ({label: f.feld, type: "property", detail: String(f.wert).slice(0, 40)}))} : null
}
/** Fügt einen Befehl mit Klammern ein und zeigt dann gleich seine Parameter oder passende Topics. */
const mitKlammern = (name, topic) => (ansicht, _, von, bis) => {
  const da = ansicht.state.sliceDoc(bis, bis + 1) === "(", dazu = da ? "" : topic ? '("")' : "()"
  ansicht.dispatch({changes: {from: von, to: bis, insert: name + dazu}, selection: {anchor: von + name.length + (da ? 1 : dazu.length / 2)}, userEvent: "input.complete"})
  if (topic && !da) startCompletion(ansicht)
}
const vorschlaege = pfad => async kontext => {
  const {state, pos} = kontext, knoten = syntaxTree(state).resolveInner(pos, -1)
  if (knoten.name === "Comment") return null
  if (/String$/.test(knoten.name) && !(knoten.to === pos && textUm(state, pos) === null && /["']$/.test(lies(state, knoten)) && knoten.to - knoten.from > 1)) {
    const t = textUm(state, pos), a = t && aufruf(state, t.knoten)
    if (!t) return null
    if (a && (a.wort === "feld" || a.nr != null && FELD_AN[a.name] === a.nr)) return feldVorschlaege(state, t, a)
    const passt = a && (["topic", "bestaetigung", "filter_"].includes(a.wort) || a.nr != null && TOPIC_AN[a.name]?.includes(a.nr))
    return passt || kontext.explicit || state.sliceDoc(t.von, pos).includes("/") ? topicVorschlaege(state, t, pos) : null
  }
  const wort = kontext.matchBefore(/[\p{L}\p{N}_]*/u), davor = state.sliceDoc(Math.max(0, wort.from - 1), wort.from)
  if (!kontext.explicit && davor !== "." && (wort.from === wort.to || /^\d/.test(wort.text))) return null
  const text = state.doc.toString(), r = await still(api("code/vervollstaendige", {pfad, text, stelle: wort.from}))
  if (!r?.namen?.length || kontext.aborted) return null
  const beschreibe = async n => { const d = n.doku ?? (await still(api("code/beschreibe", {pfad, text, stelle: wort.from, name: n.name})))?.doku; return d ? doku(d) : null }
  return {from: wort.from, validFor: /^[\p{L}\p{N}_]*$/u, options: r.namen.map(n => ({
    label: n.name, type: n.befehl ? "befehl" : ART[n.art] || "variable", boost: n.rang * 20, detail: n.parameter ? `(${n.parameter.join(", ")})` : "",
    apply: n.befehl ? mitKlammern(n.name, TOPIC_AN[n.name]?.includes(0)) : n.name, info: () => beschreibe(n)}))}
}

// ---------- Parameter des Aufrufs, in dem der Cursor steht ----------
const setzeSignatur = StateEffect.define()
const signaturFeld = StateField.define({
  create: () => null,
  update(wert, tr) {
    for (const e of tr.effects) if (e.is(setzeSignatur)) return e.value
    return wert && tr.docChanged ? {...wert, pos: tr.changes.mapPos(wert.pos)} : wert
  },
  provide: f => showTooltip.from(f, s => s && {pos: s.pos, above: true, create: () => ({dom: h("div", {class: "cm-signatur"},
    h("code", {}, s.name + "(", s.parameter.map((p, i) => [i > 0 && ", ", i === s.nr ? h("b", {}, p) : p]), ")"), s.doku && h("p", {}, s.doku))})})})
const schliesse = ansicht => { if (!ansicht.state.field(signaturFeld)) return false; ansicht.dispatch({effects: setzeSignatur.of(null)}); return true }
/** Anfang des innersten Aufrufs um die Stelle, sonst null */
function klammer(state, stelle) {
  for (let k = syntaxTree(state).resolveInner(stelle, -1); k; k = k.parent) {
    if (k.name === "ArgList" && k.parent.name === "CallExpression" && stelle > k.from && (stelle < k.to || state.sliceDoc(k.to - 1, k.to) !== ")")) return k.from
    if (["Body", "Script", "LambdaExpression"].includes(k.name)) return null
  }
  return null
}
const signatur = pfad => ViewPlugin.fromClass(class {
  constructor(ansicht) { this.ansicht = ansicht; this.nr = 0 }
  update(u) {
    if (!u.docChanged && !u.selectionSet && !u.focusChanged) return
    clearTimeout(this.uhr); this.nr++
    this.uhr = setTimeout(() => this.hole(this.nr), 150)
  }
  async hole(nr) {
    const {state, hasFocus} = this.ansicht, {head, empty} = state.selection.main, pos = hasFocus && empty ? klammer(state, head) : null
    const s = pos == null ? null : await still(api("code/signatur", {pfad, text: state.doc.toString(), stelle: head}))
    if (nr !== this.nr || this.zu) return
    const neu = s?.name ? {...s, pos} : null
    if (neu || this.ansicht.state.field(signaturFeld)) this.ansicht.dispatch({effects: setzeSignatur.of(neu)})
  }
  destroy() { this.zu = true; clearTimeout(this.uhr) }
})

// ---------- Beschreibung beim Zeigen mit der Maus ----------
const zeigen = pfad => hoverTooltip(async (ansicht, pos) => {
  const {state} = ansicht, t = textUm(state, pos), wort = state.wordAt(pos)
  if (t) {
    const topic = state.sliceDoc(t.von, t.bis), e = topic.includes("/") && await still(api("topic?name=" + encodeURIComponent(topic)))
    return e ? {pos: t.von, end: t.bis, above: true, create: () => ({dom: h("div", {class: "cm-doku"}, h("code", {}, topic), h("p", {}, e.binaer ? "Binäre Daten" : e.wert.slice(0, 400)), h("p", {class: "leise"}, "Letzte Nachricht " + vor(e.zeit)))})} : null
  }
  if (!wort || /Comment|String/.test(syntaxTree(state).resolveInner(pos, 1).name)) return null
  const d = await still(api("code/doku", {pfad, text: state.doc.toString(), stelle: wort.from}))
  return d?.titel ? {pos: wort.from, end: wort.to, above: true, create: () => ({dom: h("div", {class: "cm-doku"}, h("code", {}, d.titel), d.doku && doku(d.doku), d.befehl && h("a", {href: "#doku/" + d.befehl, target: "_blank"}, "Beispiel in der Doku"))})} : null
})

// ---------- Fehler ----------
const fehler = pfad => linter(async ansicht => {
  const laenge = ansicht.state.doc.length, r = await still(api("code/pruefe", {pfad, text: ansicht.state.doc.toString()}))
  // Ergänzt gleich alle Typen, die der Server sicher kennt. Hat sich der Text inzwischen geändert, passen die Stellen nicht mehr.
  const stand = ansicht.state.doc, ergaenze = {name: "Typen im Skript ergänzen", apply: a => {
    if (a.state.doc.eq(stand)) a.dispatch({changes: r.typen.map(t => ({from: t.von, to: t.bis, insert: t.text})), userEvent: "input"})
  }}
  return (r?.funde || []).map(f => ({from: Math.min(f.von, laenge), to: Math.min(f.bis, laenge), severity: f.stufe, message: f.text,
    actions: f.typ && r.typen?.length ? [ergaenze] : []}))
}, {delay: 500})

export const codehilfe = pfad => [
  autocompletion({override: [vorschlaege(pfad)], maxRenderedOptions: 60}), signaturFeld, keymap.of([{key: "Escape", run: schliesse}]), signatur(pfad), zeigen(pfad), fehler(pfad), lintGutter()]
