/** Doku der Befehle für Skripte. Die Texte kommen vom Server (zentrale/doku.py), die Beschreibungen dort aus haus/regel.py. */
import {h, setze, api} from "./basis.js"

const PYTHON = /(?<notiz>#.*)|(?<text>f?"""[^]*?"""|f?"[^"\n]*"|f?'[^'\n]*')|(?<wort>\b(?:from|import|class|def|return|if|elif|else|for|in|not|and|or|is|lambda|None|True|False|async|await|assert|while)\b)|(?<zahl>\b\d[\d.]*\b)/g
/** Quelltext in Farbe, ohne dafür den ganzen Editor zu laden */
function quelltext(text) {
  const teile = []; let bis = 0
  for (const m of text.matchAll(PYTHON)) {
    const art = Object.keys(m.groups).find(k => m.groups[k] != null)
    teile.push(text.slice(bis, m.index), h("span", {class: art}, m[0])); bis = m.index + m[0].length
  }
  return h("pre", {tabindex: 0}, teile, text.slice(bis))
}
/** Was zwischen `…` steht, und ein ganzer Aufruf wie befehl("a", 1) erscheint als Code */
const mitCode = text => /^\w+\(.*\)$/.test(text) ? h("code", {}, text) : text.split("`").map((t, i) => i % 2 ? h("code", {}, t) : t)
/** Absätze, dazwischen die Parameter als Liste */
function beschreibung(absaetze) {
  const teile = []
  for (const a of absaetze) {
    if (!a.parameter) { teile.push(h("p", {}, mitCode(a.text))); continue }
    if (teile.at(-1)?.tagName !== "DL") teile.push(h("dl", {}))
    teile.at(-1).append(h("div", {}, h("dt", {}, a.parameter), h("dd", {}, mitCode(a.text))))
  }
  return teile
}
const tabelle = ([kopf, ...zeilen]) => h("div", {class: "doku-tabelle", tabindex: 0, role: "region", "aria-label": "Vergleich"}, h("table", {}, h("thead", {}, h("tr", {}, kopf.map(k => k ? h("th", {scope: "col"}, k) : h("td")))),
  h("tbody", {}, zeilen.map(([erste, ...rest]) => h("tr", {}, h("th", {scope: "row"}, erste), rest.map(w => h("td", {}, w)))))))

let daten = null
export async function doku(e, ziel, {kopf, aktuell}) {
  daten ||= await api("doku")
  if (!aktuell()) return
  const eintraege = []       // [Element in der Liste, Abschnitt, Text für die Suche]
  const befehl = b => {
    const artikel = h("article", {id: "doku-" + b.name}, h("h3", {}, "self." + b.name, h("span", {}, `(${b.name === "start" ? "" : b.parameter.join(", ")})`)), beschreibung(b.text), quelltext(b.beispiel),
      b.dazu && [h("h3", {}, b.dazu.titel), beschreibung(b.dazu.text)])
    const link = h("a", {class: "mono", href: "#doku/" + b.name}, b.name)
    eintraege.push([link, artikel, artikel.textContent.toLowerCase()])
    return [link, artikel]
  }
  const abschnitt = (id, titel, ...inhalt) => h("section", {id: "doku-" + id}, h("h2", {}, titel), inhalt)
  const gruppen = daten.gruppen.map(g => {
    const teile = g.befehle.map(befehl)
    return {titel: g.titel, links: teile.map(t => t[0]), abschnitt: abschnitt("", g.titel, h("div", {class: "nur-ohne-suche"}, h("p", {}, mitCode(g.text)), g.tabelle && tabelle(g.tabelle)), teile.map(t => t[1]))}
  })
  const beispiel = abschnitt("beispiel", "Ein Skript Schritt für Schritt", h("p", {}, "Die Vorlage „Szene als Skript“ meldet, ob mehrere Geräte wie gewünscht stehen, und stellt das auf Befehl her."),
    daten.schritte.map(s => h("div", {class: "doku-schritt"}, h("p", {}, mitCode(s.text)), quelltext(s.code))))
  const testen = abschnitt("testen", "Testen", h("p", {}, "Zu jedem Skript gehört ein Test. Er läuft vor jedem Einschalten, mit einem nachgebauten Broker und einer Uhr, die sich vorstellen lässt."),
    h("dl", {class: "breit"}, daten.testen.tabelle.map(([k, t]) => h("div", {}, h("dt", {}, k), h("dd", {}, mitCode(t))))), h("p", {}, "Der Test zur Vorlage „Licht nach Bewegung“:"), quelltext(daten.testen.beispiel.trim()))
  const nichts = h("p", {class: "leise", hidden: true, role: "status"}, "Dazu gibt es keinen Befehl.")
  const suche = h("input", {type: "search", placeholder: "Befehl suchen, zum Beispiel timer", "aria-label": "Doku durchsuchen", oninput: () => {
    const worte = suche.value.toLowerCase().split(/\s+/).filter(Boolean)
    for (const [link, artikel, text] of eintraege) link.hidden = artikel.hidden = !worte.every(w => text.includes(w))
    for (const g of gruppen) { g.abschnitt.hidden = g.kasten.hidden = g.links.every(l => l.hidden); g.abschnitt.querySelector(".nur-ohne-suche").hidden = worte.length > 0 }
    beispiel.hidden = testen.hidden = einstieg.hidden = worte.length > 0
    nichts.hidden = gruppen.some(g => !g.abschnitt.hidden)
  }})
  const einstieg = h("div", {}, h("b", {}, "Einstieg"), h("a", {href: "#doku/beispiel"}, "Schritt für Schritt"), h("a", {href: "#doku/testen"}, "Testen"))
  for (const g of gruppen) g.kasten = h("div", {}, h("b", {}, g.titel), g.links)
  setze(e, kopf("Doku für Skripte", "Alle Befehle, die ein Skript mit self. benutzen kann. In den Beispielen steht nur der Inhalt der Klasse."),
    h("div", {style: "margin-bottom:24px"}, suche), nichts,
    h("div", {class: "doku"}, h("nav", {class: "doku-liste", "aria-label": "Inhalt der Doku"}, einstieg, gruppen.map(g => g.kasten)), h("div", {class: "doku-inhalt"}, beispiel, gruppen.map(g => g.abschnitt), testen)))
  if (ziel) document.getElementById("doku-" + ziel)?.scrollIntoView()
}
