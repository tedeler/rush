/** Eine Liste von Änderungen mit Unterschied und Wiederherstellen, für Versionen und für den Änderungsverlauf. */
import {h, setze, knopf, api, mache, frage as frageNach, datum, fertig} from "./basis.js"

const faerbe = t => t.split("\n").flatMap(z => {
  if (z.startsWith("diff --git")) return h("span", {class: "datei"}, z.replace(/.* b\//, ""))
  if (/^(index|---|\+\+\+|new file|deleted file|similarity|old mode|new mode)/.test(z)) return []
  return h("span", {class: z[0] === "+" ? "plus" : z[0] === "-" ? "minus" : z.startsWith("@@") ? "ort" : ""}, z + "\n")
})

/** pfad: Liste unter api/<pfad>. stand: ändert er sich, lädt neu() nach. kopf, marke und frage beschreiben einen Eintrag. */
export function verlauf({pfad, stand, aktuell, danach, kopf, marke, frage}) {
  const liste = h("div"), mehr = knopf("Ältere anzeigen", ev => mache(ev, () => lade(true))); let geladen, n = 0
  const zeile = v => {
    const ort = h("div", {class: "diff", hidden: true})
    const zeig = knopf("Änderungen", ev => mache(ev, async () => {
      if (ort.hidden && !ort.childElementCount) { const d = await api(`${pfad}/${v.sha}`); setze(ort, h("pre", {}, faerbe(d.unterschied), d.gekuerzt && "\n(gekürzt)")) }
      ort.hidden = !ort.hidden; zeig.setAttribute("aria-expanded", !ort.hidden)
    }))
    const zurueck = () => knopf("Wiederherstellen", () => frageNach(...frage(v), "Testen und wiederherstellen", async () => { fertig(await api(`${pfad}/${v.sha}/herstellen`, {}), "Wiederhergestellt"); await danach() }))
    return h("div", {class: "version"}, kopf(v), h("div", {}, h("b", {}, v.betreff), h("div", {class: "leise klein"}, `${v.autor}, ${datum(v.zeit)}`)),
      h("div", {class: "reihe"}, marke(v) || zurueck(), zeig), ort)
  }
  async function lade(weiter) {
    const v = await api(`${pfad}?ab=${weiter ? n : 0}`); if (!aktuell()) return
    if (!weiter) { setze(liste); n = 0 }
    n += v.length; liste.append(...v.map(zeile)); mehr.hidden = v.length < 30; geladen = stand()
  }
  return {element: h("div", {}, liste, h("div", {style: "margin-top:16px"}, mehr)), lade, neu: () => { if (geladen !== stand()) lade().catch(() => {}) }}
}
