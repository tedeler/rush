/** Ablaufprotokoll: wann welches Skript womit aufgerufen wurde und was es gesendet hat. */
import {h, setze, knopf, api, hinweis, mache, uhr} from "./basis.js"

const tag = zeit => new Date(zeit * 1000).toLocaleDateString("de-DE", {weekday: "long", day: "numeric", month: "long"})

function schritt(x, beginn) {
  const spaeter = x.zeit - beginn >= 1 && h("time", {}, uhr(x.zeit) + " ")
  if (x.art === "sendet") return h("li", {class: "sendet"}, spaeter, "Sendet ", h("span", {class: "mono"}, x.topic), " = ", h("b", {}, x.wert || "(leer)"), !x.gesendet && h("span", {class: "leise"}, " nicht gesendet, „Nur zuhören“ ist an"))
  if (x.art === "influx") return h("li", {class: "sendet"}, spaeter, "InfluxDB: ", x.text)
  return h("li", {class: x.art === "fehler" ? "falsch" : "leise"}, spaeter, x.art === "fehler" && "Fehler: ", x.text)
}

export async function laeufe(e, s, skript, {oben, status, zeigeText}) {
  const wahl = (name, werte, jetzt) => h("select", {"aria-label": name, style: "width:auto;max-width:100%", onchange: () => neu()}, werte.map(([k, t]) => h("option", {value: k, selected: k === jetzt}, t)))
  const titel = Object.fromEntries(status().skripte.map(k => [k.datei, k.titel]))
  const namen = Object.entries(titel); if (skript && !titel[skript]) namen.push([skript, skript])
  const welches = wahl("Skript", [["", "Alle Skripte"], ...namen], skript || ""), art = wahl("Auswahl", [["", "Alle Aufrufe"], ["befehle", "Nur mit Befehlen"], ["fehler", "Nur mit Fehlern"]], "")
  const suche = h("input", {type: "search", placeholder: "Topic oder Wert suchen", "aria-label": "Ablauf durchsuchen", style: "flex:1 1 220px;width:auto", oninput: () => { clearTimeout(suche.t); suche.t = setTimeout(neu, 250) }})
  const liste = h("div", {class: "laeufe"}), mehr = h("div", {class: "reihe"})
  let stand = null, runde = 0, laedt = false, alt = []
  const frage = () => `skript=${encodeURIComponent(welches.value)}&art=${art.value}&suche=${encodeURIComponent(suche.value)}`
  function lauf(l) {
    return h("div", {class: "lauf"}, h("time", {}, uhr(l.zeit)), h("div", {},
      h("div", {}, h("a", {href: "#skripte/" + l.skript}, titel[l.skript] || l.skript)),
      h("div", {class: "anlass"}, l.topic ? [h("span", {class: "mono"}, l.topic), " = ", h("b", {}, l.wert || "(leer)")] : l.anlass),
      l.schritte.length > 0 && h("ul", {}, l.schritte.map(x => schritt(x, l.zeit)))))
  }
  function male(alle, gibtMehr) {
    let vorher
    setze(liste, alle.length ? alle.map(l => { const t = tag(l.zeit), kopf = t !== vorher && h("h3", {}, t); vorher = t; return [kopf, lauf(l)] })
      : h("div", {class: "leer"}, h("h2", {}, suche.value || art.value ? "Kein Treffer" : "Noch keine Aufrufe"), h("p", {}, "Sobald ein Skript auslöst, steht es hier mit Wert und gesendeten Befehlen.")))
    setze(mehr, gibtMehr && knopf("Ältere anzeigen", ev => mache(ev, async () => { const r = await api(`laeufe?${frage()}&vor=${alle.at(-1).id}`); alt = [...alt, ...r.laeufe]; male([...alle, ...r.laeufe], r.mehr) })))
  }
  // Wer ältere Einträge aufgeklappt hat, liest gerade: dann bleibt die Liste stehen
  async function lade() {
    if (laedt || alt.length) return; laedt = true
    const meine = runde
    try { const r = await api("laeufe?" + frage()); if (meine === runde && !alt.length) { stand = r.stand; male(r.laeufe, r.mehr) } } finally { laedt = false }
  }
  async function neu() { runde++; laedt = false; alt = []; await lade().catch(f => hinweis(f.message, true)) }
  const kopiere = knopf("Als Text kopieren", ev => mache(ev, async () => zeigeText((await api("laeufe/text?" + frage())).text, "Ablauf als Text")))
  setze(e, oben, h("div", {class: "reihe", style: "margin-bottom:12px"}, suche, welches, art, kopiere), liste, mehr)
  await lade()
  s.neu = () => { if (status().laeufe !== stand && !getSelection().toString()) lade().catch(() => {}) }
}
