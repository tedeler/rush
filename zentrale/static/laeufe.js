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
  const namen = [...Object.entries(titel), ["Szenen", "Szenen"]]; if (skript && !titel[skript] && skript !== "Szenen") namen.push([skript, skript])
  const welches = wahl("Skript", [["", "Alle Skripte"], ...namen], skript || ""), art = wahl("Auswahl", [["", "Alle Aufrufe"], ["befehle", "Nur mit Befehlen"], ["fehler", "Nur mit Fehlern"]], "")
  const suche = h("input", {type: "search", placeholder: "Topic oder Wert suchen", "aria-label": "Ablauf durchsuchen", style: "flex:1 1 220px;width:auto", oninput: () => { clearTimeout(suche.t); suche.t = setTimeout(neu, 250) }})
  const viele = h("div", {class: "laeufe"}), liste = h("div", {class: "laeufe"}), mehr = h("div", {class: "reihe"})
  let stand = null, runde = 0, laedt = false, alt = []
  const frage = () => `skript=${encodeURIComponent(welches.value)}&art=${art.value}&suche=${encodeURIComponent(suche.value)}`
  function lauf(l) {
    return h("div", {class: "lauf"}, h("time", {}, uhr(l.zeit)), h("div", {},
      h("div", {}, h("a", {href: l.skript === "Szenen" ? "#szenen" : "#skripte/" + l.skript}, titel[l.skript] || l.skript)),
      h("div", {class: "anlass"}, l.topic ? [h("span", {class: "mono"}, l.topic), " = ", h("b", {}, l.wert || "(leer)")] : l.anlass),
      l.schritte.length > 0 && h("ul", {}, l.schritte.map(x => schritt(x, l.zeit)))))
  }
  // Skripte mit sehr vielen Nachrichten: gleiche Schreibzugriffe stehen in einer Zeile, frühere Werte zum Aufklappen
  const offen = new Set()
  function gruppe(g) {
    const k = g.skript + " " + g.topic
    return h("div", {class: "lauf"}, h("time", {}, uhr(g.zeit)), h("div", {},
      h("div", {class: "anlass"}, g.topic ? [h("span", {class: "mono"}, g.topic), " = ", h("b", {}, g.wert || "(leer)")] : g.anlass),
      g.schritte.length > 0 && h("ul", {}, g.schritte.map(x => schritt(x, g.zeit))),
      g.davor.length > 0 ? h("details", {open: offen.has(k), ontoggle: ev => ev.target.open ? offen.add(k) : offen.delete(k)}, h("summary", {}, `${g.anzahl.toLocaleString("de-DE")} Aufrufe`),
        h("ul", {}, g.davor.map(d => h("li", {}, h("time", {}, uhr(d.zeit) + " "), d.wert || "(leer)")))) : h("div", {class: "leise klein"}, "1 Aufruf")))
  }
  function vieles(v) {
    return h("section", {class: "viele"}, h("h3", {}, welches.value ? "Zusammengefasst je Topic" : h("a", {href: "#protokoll/" + v.skript}, titel[v.skript])),
      h("p", {class: "leise klein"}, `${v.anzahl.toLocaleString("de-DE")} Aufrufe über ${v.topics.toLocaleString("de-DE")} Topics seit ${uhr(v.seit)}, zuletzt ${uhr(v.zuletzt)}`), v.gruppen.map(gruppe))
  }
  function male(alle, gibtMehr, still) {
    let vorher
    setze(liste, alle.length ? alle.map(l => { const t = tag(l.zeit), kopf = t !== vorher && h("h3", {}, t); vorher = t; return [kopf, lauf(l)] })
      : still ? null : h("div", {class: "leer"}, h("h2", {}, suche.value || art.value ? "Kein Treffer" : "Noch keine Aufrufe"), h("p", {}, "Sobald ein Skript auslöst, steht es hier mit Wert und gesendeten Befehlen.")))
    setze(mehr, gibtMehr && knopf("Ältere anzeigen", ev => mache(ev, async () => { const r = await api(`laeufe?${frage()}&vor=${alle.at(-1).id}`); alt = [...alt, ...r.laeufe]; male([...alle, ...r.laeufe], r.mehr) })))
  }
  // Wer ältere Einträge aufgeklappt hat, liest gerade: dann bleibt die Liste stehen
  async function lade() {
    if (laedt || alt.length) return; laedt = true
    const meine = runde
    try { const r = await api("laeufe?" + frage()); if (meine === runde && !alt.length) { stand = r.stand; setze(viele, r.viele.filter(v => titel[v.skript]).map(vieles)); male(r.laeufe, r.mehr, r.viele.length) } } finally { laedt = false }
  }
  async function neu() { runde++; laedt = false; alt = []; await lade().catch(f => hinweis(f.message, true)) }
  const kopiere = knopf("Als Text kopieren", ev => mache(ev, async () => zeigeText((await api("laeufe/text?" + frage())).text, "Ablauf als Text")))
  setze(e, oben, h("div", {class: "reihe", style: "margin-bottom:12px"}, suche, welches, art, kopiere), viele, liste, mehr)
  await lade()
  s.neu = () => { if (status().laeufe !== stand && !getSelection().toString()) lade().catch(() => {}) }
}
