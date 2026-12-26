/** KI-Hilfe im Editor: Frage stellen, sehen, was hinausgeht, Antwort ansehen und als Entwurf übernehmen. */
import {h, api, dialog, feld} from "./basis.js"

/** Zeilen, die sich unterscheiden, mit etwas Umgebung */
function unterschied(alt, neu) {
  const a = alt.trimEnd().split("\n"), b = neu.trimEnd().split("\n"), l = Array.from({length: a.length + 1}, () => new Uint16Array(b.length + 1))
  for (let i = a.length - 1; i >= 0; i--) for (let j = b.length - 1; j >= 0; j--) l[i][j] = a[i] === b[j] ? l[i + 1][j + 1] + 1 : Math.max(l[i + 1][j], l[i][j + 1])
  const zeilen = []
  for (let i = 0, j = 0; i < a.length || j < b.length;) {
    if (i < a.length && j < b.length && a[i] === b[j]) { zeilen.push(["", "  " + a[i++]]); j++ }
    else if (i < a.length && (j >= b.length || l[i + 1][j] >= l[i][j + 1])) zeilen.push(["minus", "- " + a[i++]])
    else zeilen.push(["plus", "+ " + b[j++]])
  }
  const nah = zeilen.map((_, i) => zeilen.slice(Math.max(0, i - 3), i + 4).some(z => z[0]))
  return h("pre", {}, zeilen.map(([art, t], i) => nah[i] ? h("span", {class: art}, t + "\n") : nah[i - 1] ? h("span", {class: "ort"}, "…\n") : null))
}

let letzteFrage = ""
async function eingerichtet() {
  if ((await api("einstellungen")).ki.hat_token) return true
  dialog("KI-Hilfe einrichten", h("p", {}, "Dafür brauchst du einen eigenen API-Schlüssel von Anthropic."), {ja: "Zu den Einstellungen", tun: () => { document.querySelectorAll("dialog").forEach(d => d.close()); location.hash = "einstellungen/ki" }})
  return false
}
/** Hilfe zu einer Regel für mehrere Geräte. uebernimm(regel) füllt den Dialog, gespeichert wird dort. */
export async function frageKiZurRegel(regel, uebernimm) {
  if (!await eingerichtet()) return
  const frage = h("textarea", {rows: 4, required: true, maxlength: 5000, value: "Was stimmt an dieser Regel nicht? Bitte korrigieren."})
  dialog("KI fragen", [feld("Was möchtest du erreichen?", frage, "Als Nächstes siehst du, was hinausgeht. Gesendet wird noch nichts.")], {ja: "Vorschau ansehen", tun: async () =>
    vorschau(await api("ki/regel", {regel, frage: frage.value}), "Namen in den Topics sind durch Platzhalter ersetzt, statt Messwerten steht nur ihre Art da. Prüfe vor allem deine Frage, sie geht sonst so hinaus, wie du sie geschrieben hast.",
      a => dialog("Antwort der KI", [h("p", {class: "ki-antwort"}, a.erklaerung), a.regel && h("p", {class: "hilfe"}, "Die Änderung kommt in den Dialog. Dort siehst du die Treffer, bevor du speicherst.")],
        a.regel ? {ja: "In die Regel übernehmen", tun: () => uebernimm(a.regel)} : {ja: "Schließen", nur: true, tun: () => true}))})
  frage.select()
}
/** text: {skript, test} im Editor, uebernimm({skript?, test?}) setzt neue Fassungen ein */
export async function frageKi({text, uebernimm}) {
  if (!await eingerichtet()) return
  const frage = h("textarea", {rows: 5, required: true, maxlength: 5000, placeholder: "Schalte das Gerät nachts nicht ein.", value: letzteFrage})
  dialog("KI fragen", [feld("Was soll sich ändern, oder was möchtest du wissen?", frage, "Als Nächstes siehst du, was hinausgeht. Gesendet wird noch nichts.")], {ja: "Vorschau ansehen", tun: async () => {
    letzteFrage = frage.value
    const stand = {...text}
    vorschau(await api("ki/vorschau", {...stand, frage: frage.value}), "Eigene Texte, Topics, Namen und Kommentare sind durch Platzhalter ersetzt. Prüfe vor allem deine Frage, sie geht sonst so hinaus, wie du sie geschrieben hast.", a => antwort(a, stand, uebernimm))
  }})
  frage.focus()
}
function vorschau(v, erklaerung, zeigeAntwort) {
  dialog("Das geht an Anthropic", [
    h("p", {}, erklaerung),
    h("div", {class: "kasten"}, h("pre", {class: "ki-gesendet"}, v.gesendet)),
    h("details", {}, h("summary", {class: "klein"}, "Dazu die feste Anleitung für RUSH, ohne etwas von dir"), h("pre", {}, v.anleitung))],
  {ja: "Senden", tun: async () => { zeigeAntwort(await api("ki/senden", {kennung: v.kennung})) }})
}
function antwort(a, stand, uebernimm) {
  const neu = Object.fromEntries(["skript", "test"].filter(k => a[k] != null && a[k].trimEnd() !== stand[k].trimEnd()).map(k => [k, a[k].trimEnd() + "\n"])), etwas = Object.keys(neu).length > 0
  dialog("Antwort der KI", [h("p", {class: "ki-antwort"}, a.erklaerung),
    Object.entries(neu).map(([k, t]) => h("div", {class: "diff"}, h("h3", {}, k === "skript" ? "Skript" : "Test"), unterschied(stand[k], t))),
    etwas && h("p", {class: "hilfe"}, "Die Änderung kommt als Entwurf in den Editor. Live ist sie erst nach „Testen und live schalten“.")],
  etwas ? {ja: "In den Editor übernehmen", tun: () => uebernimm(neu)} : {ja: "Schließen", nur: true, tun: () => true})
}
