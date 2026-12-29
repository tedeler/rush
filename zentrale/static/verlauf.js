/** Eine Liste von Änderungen mit Unterschied und Wiederherstellen, für die Versionen von RUSH und für alles Eigene. */
import {h, setze, knopf, api, mache, frage as frageNach, datum, fertig} from "./basis.js"

const faerbe = t => t.split("\n").flatMap(z => {
  if (z.startsWith("diff --git")) return h("span", {class: "datei"}, z.replace(/.* b\//, ""))
  if (/^(index|---|\+\+\+|new file|deleted file|similarity|old mode|new mode)/.test(z)) return []
  return h("span", {class: z[0] === "+" ? "plus" : z[0] === "-" ? "minus" : z.startsWith("@@") ? "ort" : ""}, z + "\n")
})

/** pfad: Liste unter api/<pfad>. stand: ändert er sich, lädt neu() nach. null heißt, dass RUSH gerade etwas ändert, dann wartet
 *  neu() das Ende ab. kopf, marke und frage beschreiben einen Eintrag.
 *  Ohne frage(v) lässt er sich nicht wiederherstellen. ja: Text des Knopfs */
export function verlauf({pfad, stand, aktuell, danach, kopf, marke, frage, leer, ja = "Wiederherstellen", art = ""}) {
  const liste = h("div"), mehr = knopf("Ältere anzeigen", ev => mache(ev, () => lade(true))); let geladen, n = 0, lauf = 0
  const orte = new Map()       // {sha: Unterschied}, damit beim Nachladen offen bleibt, was offen ist
  const zeile = v => {
    const ort = orte.get(v.sha) || h("div", {class: "diff", hidden: true}); orte.set(v.sha, ort)
    const zeig = knopf("Änderungen", ev => mache(ev, async () => {
      if (ort.hidden && !ort.childElementCount) { const d = await api(`${pfad}/${v.sha}`); setze(ort, h("pre", {}, faerbe(d.unterschied), d.gekuerzt && "\n(gekürzt)")) }
      ort.hidden = !ort.hidden; ort.knopf.setAttribute("aria-expanded", !ort.hidden)
    }))
    ort.knopf = zeig; zeig.setAttribute("aria-expanded", !ort.hidden)      // der Klick kann noch vom Knopf vor dem Nachladen kommen
    const zurueck = () => { const f = frage(v); return f && knopf(ja, () => frageNach(...f, async () => { fertig(await api(`${pfad}/${v.sha}/herstellen`, {}), "Übernommen"); await danach() })) }
    return h("div", {class: "version " + art}, kopf(v), h("div", {}, h("b", {}, v.betreff), h("div", {class: "leise klein"}, `${v.autor}, ${datum(v.zeit)}`)),
      h("div", {class: "reihe"}, marke(v) || zurueck(), zeig), ort)
  }
  async function lade(weiter) {
    const ab = weiter ? n : 0, nr = weiter ? lauf : ++lauf; if (!weiter) geladen = stand()      // gleich, sonst fragt neu() währenddessen noch einmal
    let v; try { v = await api(`${pfad}?ab=${ab}`) } catch (f) { if (!weiter) geladen = undefined; throw f }
    if (!aktuell() || nr !== lauf || weiter && ab !== n) return      // inzwischen hat ein neuerer Aufruf die Liste geholt
    if (!weiter) { setze(liste); n = 0 }
    n += v.length; if (!n) setze(liste, h("p", {class: "leise"}, leer)); liste.append(...v.map(zeile)); mehr.hidden = v.length < 30
  }
  return {element: h("div", {}, liste, h("div", {style: "margin-top:16px"}, mehr)), lade, neu: () => { if (stand() && geladen !== stand()) lade().catch(() => {}) }}
}
