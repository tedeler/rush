/** Skripte in Ordnern: der Baum in der Skriptliste, Verschieben per Dialog oder mit der Maus. */
import {h, setze, bild, knopf, api, mache, dialog, feld, fertig, mehrzahl} from "./basis.js"

const NEU = "\n"                // kann kein Ordnername sein
const SPEICHER = "ordner-zu"
const zugeklappt = () => { try { return new Set(JSON.parse(localStorage.getItem(SPEICHER))) } catch { return new Set() } }
const oben = o => o.split("/").slice(0, -1).join("/"), name = o => o.split("/").pop()
const liegtIn = (o, darueber) => (o + "/").startsWith(darueber + "/")

export function ordnerWahl(ordner, jetzt = "", neu) {
  return h("select", {}, [["", "Kein Ordner"], ...ordner.map(o => [o, o.split("/").join(" / ")]), ...(neu ? [[NEU, "Neuer Ordner …"]] : [])]
    .map(([k, t]) => h("option", {value: k, selected: k === jetzt}, t)))
}
const namensfeld = (wert = "") => h("input", {value: wert, required: true, maxlength: 40, autocomplete: "off", placeholder: "Wohnzimmer"})

async function sende(pfad, daten, was, danach) {
  const ok = fertig(await api(pfad, daten), was)
  await danach()
  return ok
}
const verschiebeSkript = (k, ordner, danach) => sende("skripte/verschieben", {datei: k.datei, ordner}, `${k.titel} verschoben`, danach)

/** Neuer Ordner (alt = null) oder Name und Ort eines vorhandenen */
export function ordnerDialog(status, alt, danach) {
  const titel = namensfeld(alt ? name(alt) : ""), wo = ordnerWahl(status.ordner.filter(o => !alt || !liegtIn(o, alt)), alt ? oben(alt) : "")
  const d = dialog(alt ? "Ordner ändern" : "Neuer Ordner", [feld("Name", titel, "Buchstaben, Ziffern, Leerzeichen, - und _"), status.ordner.length > (alt ? 1 : 0) && feld("Liegt in", wo),
    alt && h("p", {class: "hilfe"}, "Beim Auflösen bleiben die Skripte erhalten und rücken eine Ebene höher.")], {
    ja: alt ? "Speichern" : "Anlegen",
    tun: () => {
      if (titel.value.includes("/")) throw new Error("Ein Ordnername enthält keinen Schrägstrich.")
      const neu = (wo.value && wo.value + "/") + titel.value.trim()
      return sende("skripte/ordner", {alt, neu}, alt ? "Ordner geändert" : "Ordner angelegt", danach).then(() => true)
    },
    links: alt && (zu => knopf("Ordner auflösen", ev => mache(ev, async () => { await sende("skripte/ordner", {alt, neu: null}, "Ordner aufgelöst", danach); zu() }), {art: "blass gefahr"}))})
  titel.focus(); return d
}

function skriptDialog(status, k, danach) {
  const neu = namensfeld(), neuFeld = feld("Name des neuen Ordners", neu), wahl = ordnerWahl(status.ordner, k.ordner, true)
  const zeige = () => { neuFeld.hidden = neu.disabled = wahl.value !== NEU; if (!neu.disabled) neu.focus() }
  if (!status.ordner.length) wahl.value = NEU
  wahl.onchange = zeige
  dialog(`${k.titel} verschieben`, [feld("Ordner", wahl), neuFeld, h("p", {class: "hilfe"}, "Das Skript läuft dabei ohne Unterbrechung weiter.")], {ja: "Verschieben",
    tun: () => verschiebeSkript(k, wahl.value === NEU ? neu.value : wahl.value, danach).then(() => true)})
  zeige()
}

/** zeile(k, knopf) liefert den Inhalt einer Zeile, nachladen holt den neuen Stand, neuMalen malt nur neu. */
export function skriptBaum({zeile, status, nachladen, neuMalen}) {
  let gezogen = null, ziel = null
  const markiere = e => { ziel?.classList.remove("ziel"); ziel = e; ziel?.classList.add("ziel") }
  const ziehbar = was => ({draggable: "true", ondragstart: ev => { ev.stopPropagation(); gezogen = was; ev.dataTransfer.effectAllowed = "move"; ev.dataTransfer.setData("text/plain", was.titel || was.ordner) }, ondragend: () => { gezogen = null; markiere(null) }})
  const skript = k => h("li", {class: "zeile", ...ziehbar(k)}, zeile(k, h("button", {type: "button", class: "nurbild", "aria-label": `${k.titel} in einen Ordner verschieben`, title: "In einen Ordner verschieben", onclick: () => skriptDialog(status(), k, nachladen)}, bild("ordner"))))

  function ebene(o) {
    const s = status()
    return [...s.ordner.filter(x => oben(x) === o).map(ordner), ...s.skripte.filter(k => k.ordner === o).map(skript)]
  }
  function ordner(o) {
    const zu = zugeklappt(), offen = !zu.has(o), drin = status().skripte.filter(k => liegtIn(k.ordner, o)), kaputt = drin.filter(k => k.zustand === "fehler").length
    const schalte = () => { offen ? zu.add(o) : zu.delete(o); localStorage.setItem(SPEICHER, JSON.stringify([...zu])); neuMalen(); document.querySelector(`[data-ordner="${CSS.escape(o)}"] .ordner-name`)?.focus() }
    return h("li", {class: "ordner", "data-ordner": o},
      h("div", {class: "ordner-kopf", ...ziehbar({ordner: o, istOrdner: true})},
        h("button", {type: "button", class: "ordner-name", "aria-expanded": String(offen), onclick: schalte}, bild("weiter"), bild("ordner"), h("b", {}, name(o)), h("span", {class: "leise klein"}, drin.length ? mehrzahl(drin.length, "Skript", "Skripte") : "leer")),
        kaputt > 0 && h("span", {class: "z schlecht"}, bild("schlecht"), `${kaputt} mit Fehler`),
        h("button", {type: "button", class: "nurbild", "aria-label": `Ordner ${name(o)} ändern`, title: "Umbenennen, verschieben oder auflösen", onclick: () => ordnerDialog(status(), o, nachladen)}, bild("einstellungen"))),
      offen && h("ul", {class: "liste"}, ebene(o)))
  }
  function ablage(ev) {
    const e = gezogen && ev.target.closest("[data-ordner]"), o = e?.dataset.ordner
    if (!e || (gezogen.istOrdner ? liegtIn(o, gezogen.ordner) || oben(gezogen.ordner) === o : gezogen.ordner === o)) return null
    return e
  }
  const wurzel = h("ul", {class: "liste baum", "data-ordner": "",
    ondragover: ev => { const e = ablage(ev); if (e !== ziel) markiere(e); if (e) ev.preventDefault() },
    ondragleave: ev => { if (!wurzel.contains(ev.relatedTarget)) markiere(null) },
    ondrop: ev => {
      const e = ablage(ev), was = gezogen; if (!e) return
      ev.preventDefault(); gezogen = null; markiere(null)
      const o = e.dataset.ordner
      mache(null, () => was.istOrdner ? sende("skripte/ordner", {alt: was.ordner, neu: (o && o + "/") + name(was.ordner)}, `Ordner ${name(was.ordner)} verschoben`, nachladen) : verschiebeSkript(was, o, nachladen))
    }})
  return {male: () => setze(wurzel, ebene("")), zieht: () => gezogen !== null}
}
