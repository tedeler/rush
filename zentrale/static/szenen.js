/** Szenen: Zustand mehrerer Geräte speichern und wiederherstellen. Dazu die Datenpunkte, aus denen sie bestehen. */
import {h, setze, marke, knopf, api, hinweis, mache, dialog, frage, feld, haken, mehrzahl, fertig, feldFehler} from "./basis.js"
import {frageKiZurRegel} from "./ki.js"

const TYP = {schalter: "Schalter", zahl: "Zahl", text: "Text"}
const kennung = t => { const k = t.toLowerCase().replace(/[äöüß]/g, z => ({ä: "ae", ö: "oe", ü: "ue", ß: "ss"})[z]).replace(/[^a-z0-9]+/g, "_").replace(/^[^a-z]+|_+$/g, ""); return k.slice(0, 60) }
const zeige = (wert, einheit) => wert == null ? "unbekannt" : wert === "ON" ? "An" : wert === "OFF" ? "Aus" : `${typeof wert === "number" ? wert.toLocaleString("de-DE") : wert}${einheit ? " " + einheit : ""}`
const nameVon = e => e.titel || e.name
const ARTEN = {rollladen: "Rollladen", licht: "Lampe", andere: "Etwas anderes"}, GRUPPEN = {rollladen: ["Rollläden", "Rollladen"], licht: ["Lampen", "Lampe"]}
const artWahl = (jetzt, mehr) => h("select", mehr, Object.entries(ARTEN).map(([k, t]) => h("option", {value: k, selected: k === (jetzt || "andere")}, t)))
const TABELLE = {szenen: "tabellen/szenen", datenpunkte: "tabellen/datenpunkte"}

export async function szenen(e, s, teil, name, m) {
  const reiter = h("div", {class: "reiter", role: "tablist"}, [["", "Szenen"], ["datenpunkte", "Datenpunkte"]].map(([k, t]) => h("button", {type: "button", role: "tab", "aria-selected": String((teil || "") === k), onclick: () => location.hash = "szenen" + (k && "/" + k)}, t)))
  if (teil === "neu" || teil === "bearbeiten") return bearbeite(e, s, teil === "neu" ? null : name, m)
  if (teil === "datenpunkte") return datenpunkte(e, s, reiter, m)
  const liste = h("div"); let alt
  const schalte = (x, an) => ev => mache(ev, async () => { await api(`szenen/${x.name}/schalten`, {an}); hinweis(an ? `${nameVon(x)} wird hergestellt` : "Der Zustand davor wird hergestellt") })
  function zeile(x) {
    const zaehlt = x.punkte.filter(p => p.zaehlt), falsch = zaehlt.filter(p => !p.stimmt), offen = x.punkte.filter(p => p.offen)
    return h("li", {}, h("a", {class: "haupt-text", href: "#szenen/bearbeiten/" + x.name}, h("b", {}, nameVon(x)),
      h("span", {}, x.aktiv ? mehrzahl(zaehlt.length, "Datenpunkt steht so", "Datenpunkte stehen so") : falsch.slice(0, 3).map(p => `${p.titel}: ${zeige(p.ist, p.einheit)} statt ${zeige(p.wert, p.einheit)}`).join(", ") + (falsch.length > 3 ? ` und ${falsch.length - 3} weitere` : ""))),
      offen.length > 0 && marke("achtung", "Bestätigung fehlt"), marke(x.aktiv ? "gut" : "ruhig", x.aktiv ? "Aktiv" : `${zaehlt.length - falsch.length} von ${zaehlt.length}`),
      h("div", {class: "reihe"}, knopf("Herstellen", schalte(x, true), {titel: "Schaltet nur, was abweicht"}), x.aus === "vorher" && knopf("Zurück", schalte(x, false), {art: "blass", titel: "Stellt den Zustand von vorher wieder her"})))
  }
  async function lade() {
    const d = await api("szenen"), neu = JSON.stringify([d.szenen, d.datenpunkte.length])
    if (seiteWeg() || neu === alt) return; alt = neu
    setze(liste, d.szenen.length ? h("ul", {class: "liste"}, d.szenen.map(zeile)) : h("div", {class: "leer"}, h("h2", {}, "Noch keine Szene"),
      d.datenpunkte.some(p => p.setzen) ? [h("p", {}, "Stelle die Geräte so ein, wie sie sein sollen, und speichere diesen Zustand als Szene."), h("a", {class: "knopf haupt", href: "#szenen/neu"}, "Zustand speichern")]
        : [h("p", {}, "Lege zuerst fest, welche Geräte RUSH lesen und schalten kann. Vieles erkennt es selbst, du bestätigst es nur."), h("a", {class: "knopf haupt", href: "#szenen/datenpunkte"}, "Datenpunkte festlegen")]))
  }
  const seiteWeg = () => !e.contains(liste)
  setze(e, m.kopf("Szenen", "Eine Szene merkt sich, wie mehrere Geräte stehen, und stellt das wieder her.", h("a", {class: "knopf haupt", href: "#szenen/neu"}, "Neue Szene")), reiter, liste)
  await lade(); s.neu = () => lade().catch(() => {})
}

/** Eingabe für einen Wert, passend zur Art des Datenpunkts */
function eingabe(p, wert, geaendert) {
  const mehr = {"aria-label": `Wert für ${nameVon(p)}`, onchange: geaendert}
  const x = p.typ === "schalter" ? h("select", mehr, [["ON", "An"], ["OFF", "Aus"]].map(([k, t]) => h("option", {value: k, selected: k === wert}, t)))
    : h("input", {...mehr, value: wert ?? "", ...(p.typ === "zahl" ? {type: "number", step: "any", min: p.min, max: p.max} : {}), required: true})
  x.lies = () => p.typ === "zahl" ? x.valueAsNumber : x.value
  x.stelle = w => { x.value = w }
  return x
}

async function bearbeite(e, s, name, m) {
  const d = await api("szenen"), szene = name && d.szenen.find(x => x.name === name)
  if (name && !szene) throw new Error("Diese Szene gibt es nicht.")
  const punkte = d.datenpunkte.filter(p => p.setzen), nach = Object.fromEntries(punkte.map(p => [p.name, p]))
  const titel = h("input", {value: szene ? nameVon(szene) : "", required: true, maxlength: 80, placeholder: "Filmabend"})
  const aus = h("select", {}, [["vorher", "Den Zustand davor wiederherstellen"], ["nichts", "Nichts"]].map(([k, t]) => h("option", {value: k, selected: k === (szene ? szene.aus || "nichts" : "vorher")}, t)))
  const suche = h("input", {type: "search", placeholder: "Datenpunkte suchen", "aria-label": "Datenpunkte suchen", oninput: () => filtere()})
  const zeilen = punkte.map(p => {
    const drin = szene?.punkte.find(x => x.punkt === p.name)
    const wahl = h("input", {type: "checkbox", class: "schalter", checked: !!drin, "aria-label": `${nameVon(p)} aufnehmen`, onchange: () => waehle(z, wahl.checked)})
    const wert = eingabe(p, drin ? drin.wert : p.wert), jetzt = h("span", {})
    const z = {p, wahl, wert, jetzt, e: h("li", {}, wahl, h("div", {class: "haupt-text"}, h("b", {}, nameVon(p)), jetzt), p.heikel && marke("achtung", "Heikel"), h("div", {class: "szenen-wert"}, wert))}
    return z
  })
  const zu = Object.fromEntries(zeilen.map(z => [z.p.name, z]))
  function waehle(z, an) {
    z.wahl.checked = an
    if (an && z.p.wert != null && !szene) z.wert.stelle(z.p.wert)
    if (an && zu[z.p.gehoert_zu]) waehle(zu[z.p.gehoert_zu], true)      // die Helligkeit allein würde eine Lampe einschalten
    if (!an) zeilen.filter(y => y.p.gehoert_zu === z.p.name).forEach(y => { y.wahl.checked = false })
    male()
  }
  /** Alle Geräte einer Art, die ihren Zustand gemeldet haben. Heikles kommt nur einzeln dazu. */
  function nimmAlle(art) {
    const passend = zeilen.filter(z => z.p.geraeteart === art && !z.p.heikel), ohne = passend.filter(z => z.p.wert == null)
    for (const z of passend) if (z.p.wert != null) { waehle(z, true); z.wert.stelle(z.p.wert) }
    zeigen.value = art; suche.value = ""; filtere()
    const [viele, eine] = GRUPPEN[art], da = passend.filter(z => z.wahl.checked && !z.p.gehoert_zu).length
    hinweis(`${mehrzahl(da, eine, viele)} mit dem jetzigen Zustand übernommen.` + (ohne.length ? ` Noch kein Wert bekannt von ${ohne.map(z => nameVon(z.p)).join(", ")}` : ""), ohne.length > 0)
  }
  const zeigen = h("select", {"aria-label": "Anzeigen", onchange: () => filtere()}, [["", "Alle Datenpunkte"], ["gewaehlt", "Nur ausgewählte"], ...Object.entries(GRUPPEN).map(([k, [t]]) => [k, `Nur ${t}`])].map(([k, t]) => h("option", {value: k}, t)))
  const gruppen = h("div", {class: "reihe szenen-gruppen"}, Object.entries(GRUPPEN).map(([art, [viele]]) => {
    const n = punkte.filter(p => p.geraeteart === art && !p.heikel && !p.gehoert_zu).length
    return n > 0 && knopf(`Alle ${viele} (${n})`, () => nimmAlle(art), {titel: "Nimmt alle mit ihrem jetzigen Zustand auf. Danach lassen sich einzelne abwählen oder ändern."})
  }))
  const unbestaetigt = h("div")
  const gewaehlt = () => zeilen.filter(z => z.wahl.checked), zahl = h("span", {class: "leise klein"})
  function male() {
    for (const z of zeilen) { z.wert.hidden = !z.wahl.checked; z.wert.disabled = !z.wahl.checked; setze(z.jetzt, `Jetzt ${zeige(z.p.wert, z.p.einheit)}`) }
    setze(zahl, mehrzahl(gewaehlt().length, "Datenpunkt", "Datenpunkte") + " ausgewählt")
  }
  const filtere = () => { const w = suche.value.toLowerCase().split(/\s+/); for (const z of zeilen) z.e.hidden = zeigen.value === "gewaehlt" ? !z.wahl.checked : zeigen.value && z.p.geraeteart !== zeigen.value || !(z.wahl.checked && !zeigen.value) && !w.every(x => `${nameVon(z.p)} ${z.p.name} ${z.p.lesen}`.toLowerCase().includes(x)) }
  const uebernimm = () => { const ohne = []; for (const z of gewaehlt()) z.p.wert == null ? ohne.push(nameVon(z.p)) : z.wert.stelle(z.p.wert); hinweis(ohne.length ? `Noch kein Wert bekannt von ${ohne.join(", ")}` : "Ist-Zustand übernommen. Er gilt mit dem Speichern.", ohne.length > 0) }
  async function sichere(ja) {
    const eintrag = {name: name || kennung(titel.value), titel: titel.value.trim(), aus: aus.value, punkte: gewaehlt().map(z => ({punkt: z.p.name, wert: z.wert.lies(), ...(z.p.heikel ? {bestaetigt: ja} : {})}))}
    if (!eintrag.name) throw new Error("Der Name braucht mindestens einen Buchstaben.")
    if (!name && d.szenen.some(x => x.name === eintrag.name)) throw new Error("Eine Szene mit diesem Namen gibt es schon.")
    if (fertig(await api(TABELLE.szenen, {eintrag, alt: name}), `${eintrag.titel} gespeichert`)) location.hash = "szenen"
  }
  const speichere = ev => mache(ev, async () => {
    if (!f.reportValidity()) return
    const alle = gewaehlt(), heikel = alle.filter(z => z.p.heikel && !szene?.punkte.some(x => x.punkt === z.p.name && x.bestaetigt && x.wert === z.wert.lies()))
    if (!alle.length) throw new Error("Bitte mindestens einen Datenpunkt auswählen.")
    if (!heikel.length) return sichere(true)
    dialog("Darf die Szene das schalten?", [h("p", {}, "Jedes Herstellen dieser Szene, auch aus Skripten und Home Assistant, schaltet dann ohne weitere Rückfrage:"),
      h("ul", {}, heikel.map(z => h("li", {}, h("b", {}, nameVon(z.p)), " auf ", zeige(z.wert.lies(), z.p.einheit)))), h("p", {class: "hilfe"}, "Beim Verlassen der Szene bleibt es, wie es ist.")], {ja: "Erlauben und speichern", tun: () => sichere(true)})
  })
  const f = h("form", {novalidate: true, onsubmit: speichere},
    h("div", {class: "zwei"}, feld("Name", titel, name && `Topic: haus/szene/${name}`), feld("Beim Ausschalten", aus, "Was von Hand verstellt wurde, bleibt dabei so.")),
    h("section", {}, h("div", {class: "seitenkopf", style: "margin:0 0 12px"}, h("div", {}, h("h2", {}, "Was gehört dazu?"), zahl), h("div", {class: "reihe"}, knopf("Ist-Zustand übernehmen", uebernimm))),
      gruppen, unbestaetigt, punkte.length > 0 && h("div", {class: "reihe vorschlag-kopf"}, suche, zeigen), punkte.length ? h("ul", {class: "liste szenen-wahl"}, zeilen.map(z => z.e)) : h("div", {class: "leer"}, h("p", {}, "Noch kein Datenpunkt, der sich setzen lässt."), h("a", {class: "knopf", href: "#szenen/datenpunkte"}, "Datenpunkte festlegen"))),
    h("div", {class: "reihe"}, h("button", {class: "knopf haupt"}, "Szene speichern"), h("a", {class: "knopf blass", href: "#szenen"}, "Abbrechen"),
      name && knopf("Löschen", () => frage(`${nameVon(szene)} löschen?`, "Die Geräte bleiben, wie sie sind. Unter Versionen lässt sich das rückgängig machen.", "Löschen", async () => { if (fertig(await api(TABELLE.szenen, {eintrag: null, alt: name}), "Gelöscht")) location.hash = "szenen" }), {art: "blass gefahr"})))
  f.className = "szene"
  if (!szene) api("datenpunkte/vorschlaege").then(alle => {      // was noch niemand bestätigt hat, fehlt hier sonst unbemerkt
    const n = alle.filter(v => v.geraeteart && v.eintrag.setzen && !v.eintrag.gehoert_zu).length
    if (n && e.contains(f)) setze(unbestaetigt, h("p", {class: "leise klein"}, `${mehrzahl(n, "weiteres Gerät ist erkannt, aber noch nicht bestätigt.", "weitere Geräte sind erkannt, aber noch nicht bestätigt.")} `, h("a", {href: "#szenen/datenpunkte"}, "Ansehen und bestätigen")))
  }).catch(() => {})
  setze(e, m.kopf(szene ? nameVon(szene) : "Neue Szene", "Stelle die Geräte ein und wähle aus, was die Szene davon speichern soll."), f)
  male()
  s.neu = async () => {
    const neu = await api("szenen").catch(() => null); if (!neu || !e.contains(f)) return
    for (const p of neu.datenpunkte) if (nach[p.name]) nach[p.name].wert = p.wert
    for (const z of zeilen) setze(z.jetzt, `Jetzt ${zeige(z.p.wert, z.p.einheit)}`)
  }
}

async function datenpunkte(e, s, reiter, m) {
  const liste = h("div"), funde = h("div"), regeln = h("div"); let alt
  const danach = async () => { alt = null; await lade(); await suche() }
  async function lade() {
    const {datenpunkte: d, muster} = await api("szenen"), neu = JSON.stringify([muster, d.map(({zeit, ...p}) => p)])
    if (!e.contains(liste) || neu === alt) return; alt = neu
    setze(regeln, muster.length > 0 && h("ul", {class: "liste"}, muster.map(r => h("li", {}, h("button", {type: "button", class: "haupt-text", onclick: () => regel(r, danach, r.name)}, h("b", {}, r.name), h("span", {class: "mono"}, r.lesen)), h("span", {class: "leise klein"}, ARTEN[r.geraeteart] || TYP[r.typ])))))
    setze(liste, d.length ? h("ul", {class: "liste"}, d.map(p => h("li", {}, h("button", {type: "button", class: "haupt-text", onclick: () => punkt(p, danach, p.name, d)}, h("b", {}, nameVon(p)), h("span", {class: "mono"}, p.name)),
      p.heikel && marke("achtung", "Heikel"), !p.setzen && h("span", {class: "leise klein"}, "nur lesen"), h("span", {class: p.wert == null ? "leise klein" : ""}, zeige(p.wert, p.einheit)))))
      : h("div", {class: "leer"}, h("h2", {}, "Noch kein Datenpunkt"), h("p", {}, "Ein Datenpunkt sagt, wo ein Wert zu lesen ist, wie er gesetzt wird und was er bedeutet.")))
  }
  async function suche() {
    const alle = await api("datenpunkte/vorschlaege"); if (!e.contains(funde)) return
    if (!alle.length) return void setze(funde, h("p", {class: "leise"}, m.status().mqtt.verbunden ? "Nichts Neues erkannt. Von Hand geht es immer." : "Vorschläge erscheinen, sobald der Broker verbunden ist."))
    const filter = h("input", {type: "search", placeholder: "Vorschläge durchsuchen", "aria-label": "Vorschläge durchsuchen", oninput: () => male()}), messwerte = haken("Auch reine Messwerte", !alle.some(v => v.eintrag.setzen), null, () => male())
    const art = h("select", {"aria-label": "Geräteart", onchange: () => { alleWaehlen.eingabe.checked = false; male() }}, [["", "Alle Geräte"], ...Object.entries(GRUPPEN).map(([k, [t]]) => [k, `Nur ${t}`])].map(([k, t]) => h("option", {value: k}, t)))
    const alleWaehlen = haken("Alle auswählen", false, null, ev => { const an = ev.target.checked; for (const v of passt) if (!v.eintrag.heikel) { gewaehlt[an ? "add" : "delete"](v.eintrag.name); if (an && nach[v.eintrag.gehoert_zu]) gewaehlt.add(v.eintrag.gehoert_zu) } knopftext(); male() })
    let passt = []
    const gewaehlt = new Set(), platz = h("div"), nach = Object.fromEntries(alle.map(v => [v.eintrag.name, v]))
    const nimm = knopf("Auswahl bestätigen", ev => mache(ev, async () => { if (fertig(await api("datenpunkte", {eintraege: alle.filter(v => gewaehlt.has(v.eintrag.name)).map(v => v.eintrag)}), "Datenpunkte übernommen")) await danach() }), {art: "haupt"})
    const knopftext = () => { nimm.disabled = !gewaehlt.size; setze(nimm, gewaehlt.size ? `${gewaehlt.size} bestätigen` : "Auswahl bestätigen") }
    function male() {
      const w = filter.value.toLowerCase().split(/\s+/)
      passt = alle.filter(v => (v.eintrag.setzen || messwerte.eingabe.checked) && (!art.value || v.geraeteart === art.value) && w.every(x => `${v.eintrag.titel} ${v.eintrag.lesen} ${v.quelle}`.toLowerCase().includes(x)))
      setze(platz, h("ul", {class: "liste"}, passt.slice(0, 200).map(v => [v, v.eintrag, v]).map(([v, p, {quelle, hinweis: tipp, wert}]) => h("li", {},
        h("input", {type: "checkbox", class: "schalter", checked: gewaehlt.has(p.name), "data-punkt": p.name, "aria-label": `${p.titel} auswählen`, onchange: ev => {
          gewaehlt[ev.target.checked ? "add" : "delete"](p.name)
          if (ev.target.checked && nach[p.gehoert_zu]) gewaehlt.add(p.gehoert_zu)
          if (!ev.target.checked) alle.filter(v => v.eintrag.gehoert_zu === p.name).forEach(v => gewaehlt.delete(v.eintrag.name))
          knopftext(); platz.querySelectorAll("input").forEach(x => { x.checked = gewaehlt.has(x.dataset.punkt) })
        }}),
        h("button", {type: "button", class: "haupt-text", title: "Ansehen und ändern", onclick: () => punkt({...p, wert, geraeteart: v.geraeteart}, danach, null, alle.map(v => v.eintrag))}, h("b", {}, p.titel), h("span", {}, `${quelle}, ${p.lesen}${p.feld ? ", Feld " + p.feld : ""}${p.setzen ? ` → ${p.setzen}` : ""}`), tipp && h("span", {}, tipp)),
        p.setzen && !p.gehoert_zu && p.typ !== "text" && h("div", {class: "szenen-wert"}, artWahl(v.geraeteart, {"aria-label": `Geräteart von ${p.titel}`, onchange: ev => { const k = ev.target.value; p.geraeteart = k; for (const x of [v, ...alle.filter(x => x.eintrag.gehoert_zu === p.name)]) x.geraeteart = k === "andere" ? null : k }})),
        p.heikel && marke("achtung", "Heikel"), h("span", {class: "leise klein"}, zeige(wert, p.einheit))))),
        passt.length > 200 && h("p", {class: "leise klein"}, `Die ersten 200 von ${passt.length}. Die Suche schränkt sie ein.`), !passt.length && h("p", {class: "leise"}, "Kein Treffer"))
    }
    setze(funde, h("div", {class: "reihe vorschlag-kopf"}, filter, art, alleWaehlen, alle.some(v => !v.eintrag.setzen) && messwerte, nimm), platz); knopftext(); male()
  }
  setze(e, m.kopf("Szenen", "Datenpunkte sagen RUSH, was die Nachrichten bedeuten: wo ein Wert steht und wie man ihn setzt.", knopf("Von Hand anlegen", () => punkt({typ: "schalter"}, danach, null, []), {art: "haupt"})), reiter, liste,
    h("section", {class: "abschnitt"}, h("div", {class: "seitenkopf", style: "margin:0 0 12px"}, h("div", {}, h("h2", {}, "Regeln für mehrere Geräte"), h("p", {class: "leise klein"}, "Ein regulärer Ausdruck beschreibt die Topics gleichartiger Geräte. Neue Treffer erscheinen unten als Vorschlag.", " Für Sonderfälle gibt es bei den ", h("a", {href: "#skripte"}, "Skripten"), " die Vorlage „Gerätegruppe“.")), knopf("Regel anlegen", () => regel({typ: "schalter"}, danach))), regeln),
    h("section", {class: "abschnitt"}, h("h2", {}, "Am Broker erkannt"), h("p", {class: "leise klein", style: "margin:-6px 0 12px"}, "Vorschläge. Erst was du bestätigst, kann eine Szene oder ein Skript benutzen."), funde))
  await lade(); await suche(); s.neu = () => lade().catch(() => {})
}

/** Aus einer Nachricht der Live-Ansicht: ein Gerät, oder gleich eine Regel für alle, deren Topics genauso aussehen */
export async function ausTopic(topic) {
  const [{da, neu, regel: r}, {datenpunkte: alle}] = await Promise.all([api("datenpunkte/aus_topic", {topic}), api("szenen")])
  const danach = async () => {}
  if (!neu.length) return void punkt(alle.find(p => p.name === da), danach, da, alle)
  if (neu.length === 1) {
    const [v] = neu
    return void punkt({...v.eintrag, wert: v.wert, geraeteart: v.geraeteart}, danach, null, alle, {tipp: v.hinweis, links: r && (zu => knopf("Regel für alle gleichartigen", () => { zu(); regel(r, danach, null) }))})
  }
  const wahl = new Set(neu.filter(v => !v.eintrag.heikel && v.eintrag.setzen).map(v => v.eintrag.name))
  dialog("Geräte in diesem Topic", [h("p", {class: "mono"}, topic), h("ul", {class: "liste"}, neu.map(({eintrag: p, wert, hinweis: tipp}) => h("li", {},
    h("input", {type: "checkbox", class: "schalter", checked: wahl.has(p.name), "data-punkt": p.name, "aria-label": `${p.titel} bestätigen`, onchange: ev => {
      wahl[ev.target.checked ? "add" : "delete"](p.name)
      if (ev.target.checked && neu.some(v => v.eintrag.name === p.gehoert_zu)) wahl.add(p.gehoert_zu)
      if (!ev.target.checked) neu.filter(v => v.eintrag.gehoert_zu === p.name).forEach(v => wahl.delete(v.eintrag.name))
      ev.target.closest("ul").querySelectorAll("input").forEach(x => { x.checked = wahl.has(x.dataset.punkt) })
    }}),
    h("div", {class: "haupt-text"}, h("b", {}, p.titel), h("span", {}, p.setzen ? `→ ${p.setzen}` : "nur lesen"), tipp && h("span", {}, tipp)), p.heikel && marke("achtung", "Heikel"), h("span", {class: "leise klein"}, zeige(wert, p.einheit)))))],
  {ja: "Bestätigen und live schalten", tun: async () => fertig(await api("datenpunkte", {eintraege: neu.filter(v => wahl.has(v.eintrag.name)).map(v => v.eintrag)}), "Datenpunkte übernommen")})
}

function punkt(p, danach, alt, andere, {tipp, links} = {}) {
  const t = (k, mehr = {}) => h("input", {value: p[k] ?? "", spellcheck: "false", autocomplete: "off", ...mehr})
  const titel = t("titel", {required: true, maxlength: 80, placeholder: "Stehlampe"}), name = t("name", {maxlength: 60, placeholder: "wie der Titel", disabled: !!alt})
  const lesen = t("lesen", {required: true, placeholder: "zigbee2mqtt/stehlampe"}), felder = {feld: t("feld", {placeholder: "state"}), setzen: t("setzen", {placeholder: "zigbee2mqtt/stehlampe/set"}), vorlage: t("vorlage", {placeholder: '{"state":"{wert}"}'}),
    ersatz: t("ersatz"), ersatz_feld: t("ersatz_feld"), einheit: t("einheit", {placeholder: "%"})}
  const schalt = {an: t("an", {placeholder: "ON"}), aus: t("aus", {placeholder: "OFF"}), meldet_an: t("meldet_an", {placeholder: "ON, true, 1 …"}), meldet_aus: t("meldet_aus", {placeholder: "OFF, false, 0 …"})}
  const zahlen = Object.fromEntries(["min", "max", "toleranz", "faktor", "versatz"].map(k => [k, t(k, {type: "number", step: "any"})]))
  const typ = h("select", {onchange: () => arten()}, Object.entries(TYP).map(([k, x]) => h("option", {value: k, selected: k === p.typ}, x)))
  const haupt = h("select", {}, h("option", {value: ""}, "Nichts"), andere.filter(x => x.typ === "schalter" && x.setzen && !x.gehoert_zu && x.name !== p.name || x.name === p.gehoert_zu).map(x => h("option", {value: x.name, selected: x.name === p.gehoert_zu}, nameVon(x))))
  const heikel = haken("Heikel", !!p.heikel, "Schloss, Alarmanlage, Tor, Herd: Eine Szene schaltet das nur, wenn du es dort ausdrücklich erlaubst.")
  const geraet = artWahl(p.geraeteart), geraetFeld = feld("Gerät", geraet, "Damit eine Szene alle Rollläden oder Lampen auf einmal aufnehmen kann")
  const fuerSchalter = h("div", {class: "zwei"}, feld("Senden für An", schalt.an), feld("Senden für Aus", schalt.aus), feld("Gerät meldet An als", schalt.meldet_an, "Nur, wenn es anders heißt"), feld("Gerät meldet Aus als", schalt.meldet_aus))
  const fuerZahl = h("div", {class: "zwei"}, feld("Kleinster Wert", zahlen.min), feld("Größter Wert", zahlen.max), feld("Erlaubte Abweichung", zahlen.toleranz, "Viele Geräte runden"), feld("Einheit", felder.einheit), feld("Umrechnen: mal", zahlen.faktor, "100 macht aus 0 bis 1 Prozent"), feld("Umrechnen: plus", zahlen.versatz, "Mal -1 und plus 100 dreht Prozent um"))
  const arten = () => { fuerSchalter.hidden = typ.value !== "schalter"; fuerZahl.hidden = typ.value !== "zahl"; geraetFeld.hidden = typ.value === "text" }; arten()
  dialog(alt ? "Datenpunkt ändern" : p.lesen ? "Vorschlag bestätigen" : "Datenpunkt anlegen", [
    tipp && h("p", {class: "leise"}, tipp),
    h("div", {class: "zwei"}, feld("Titel", titel), feld("Name in Skripten", name)), h("div", {class: "zwei"}, feld("Art", typ), p.wert != null && h("div", {class: "kasten"}, "Jetzt: ", h("b", {}, zeige(p.wert, p.einheit)))),
    h("h3", {}, "Lesen"), h("div", {class: "zwei"}, feld("Topic", lesen), feld("Feld", felder.feld, "Nur bei JSON, Punkt trennt Ebenen")),
    h("h3", {}, "Setzen"), h("div", {class: "zwei"}, feld("Topic zum Setzen", felder.setzen, "Leer: nur lesen"), feld("Nachricht", felder.vorlage, "{wert} steht für den Wert. Leer: nur der Wert")), !p.gehoert_zu && geraetFeld, fuerSchalter, fuerZahl, heikel,
    h("details", {open: !!(p.ersatz || p.gehoert_zu)}, h("summary", {}, "Weitere Angaben"), h("div", {class: "zwei", style: "margin-top:12px"}, feld("Zweites Topic zum Lesen", felder.ersatz, "Die neueste Meldung gilt"), feld("Feld darin", felder.ersatz_feld), feld("Wirkt nur, solange an ist", haupt, "Zum Beispiel die Lampe zu einer Helligkeit")))],
  {ja: alt ? "Testen und live schalten" : "Bestätigen und live schalten",
    links: links || alt && (zu => knopf("Löschen", ev => mache(ev, async () => { if (fertig(await api(TABELLE.datenpunkte, {eintrag: null, alt}), "Gelöscht")) { zu(); await danach() } }), {art: "blass gefahr"})),
    tun: async () => {
      const eintrag = {name: alt || kennung(name.value) || kennung(titel.value), titel: titel.value.trim(), lesen: lesen.value.trim(), typ: typ.value}
      const texte = {...felder, ...(typ.value === "schalter" ? schalt : {})}; if (typ.value !== "zahl") delete texte.einheit
      for (const [k, x] of Object.entries(texte)) if (x.value.trim()) eintrag[k] = x.value.trim()
      if (typ.value === "zahl") for (const [k, x] of Object.entries(zahlen)) if (x.value !== "") eintrag[k] = x.valueAsNumber
      if (haupt.value) eintrag.gehoert_zu = haupt.value
      if (eintrag.setzen && !haupt.value && typ.value !== "text") eintrag.geraeteart = geraet.value
      if (heikel.eingabe.checked || p.heikel) eintrag.heikel = heikel.eingabe.checked      // ein ausdrückliches Nein bleibt gespeichert
      if (!fertig(await api(TABELLE.datenpunkte, {eintrag, alt}))) return false
      await danach()
    }})
}

const ZAHLFELDER = ["min", "max", "toleranz", "faktor", "versatz"]
/** Eine Regel für gleichartige Geräte. Die Treffer stehen immer aktuell darunter, bestätigt wird jedes Gerät einzeln.
    Was sich an den Treffern ablesen lässt, füllt RUSH selbst aus. Widerspricht es dem, was schon dasteht, gibt es einen Tipp. */
function regel(r, danach, alt) {
  const t = (k, mehr = {}) => h("input", {value: r[k] ?? "", spellcheck: "false", autocomplete: "off", ...mehr})
  const name = t("name", {maxlength: 60, placeholder: "Lampen", disabled: !!alt})
  const texte = {lesen: t("lesen", {required: true, class: "mono", placeholder: "quelle/([^/]+)/level"}), setzen: t("setzen", {class: "mono", placeholder: "quelle/\\1/level/set"}), titel: t("titel", {placeholder: "Rollladen \\1"}),
    feld: t("feld", {placeholder: "state"}), vorlage: t("vorlage", {placeholder: "nur der Wert"}), einheit: t("einheit"), an: t("an", {placeholder: "ON"}), aus: t("aus", {placeholder: "OFF"}), meldet_an: t("meldet_an", {placeholder: "ON, true, 1 …"}), meldet_aus: t("meldet_aus", {placeholder: "OFF, false, 0 …"})}
  const zahlen = Object.fromEntries(ZAHLFELDER.map(k => [k, t(k, {type: "number", step: "any"})]))
  const typ = h("select", {"aria-label": "Art"}, Object.entries(TYP).map(([k, x]) => h("option", {value: k, selected: k === r.typ}, x))), geraeteart = artWahl(r.geraeteart, {"aria-label": "Gerät"})
  const alle = {...texte, ...zahlen, typ, geraeteart}, beruehrt = new Set(alt ? Object.keys(alle) : [])
  const fuerSchalter = h("div", {class: "zwei"}, feld("Senden für An", texte.an, "Groß und klein zählt"), feld("Senden für Aus", texte.aus), feld("Gerät meldet An als", texte.meldet_an, "Nur, wenn es anders heißt"), feld("Gerät meldet Aus als", texte.meldet_aus))
  const fuerZahl = h("div", {class: "zwei"}, feld("Kleinster Wert", zahlen.min), feld("Größter Wert", zahlen.max), feld("Erlaubte Abweichung", zahlen.toleranz, "Viele Geräte runden"), feld("Einheit", texte.einheit), feld("Umrechnen: mal", zahlen.faktor, "100 macht aus 0 bis 1 Prozent"), feld("Umrechnen: plus", zahlen.versatz, "Mal -1 und plus 100 dreht Prozent um"))
  const heikel = haken("Heikel", !!r.heikel, "Alle Treffer sind Schlösser, Tore oder Ähnliches.")
  const kurz = h("span", {class: "leise"}), nameHilfe = h("small"), nameFeld = feld("Name der Regel", name); nameFeld.append(nameHilfe)
  const schluessel = () => alt || kennung(name.value) || {rollladen: "rolllaeden", licht: "lampen"}[geraeteart.value] || "geraete"
  const tipps = h("ul", {class: "tipps", "aria-live": "polite", hidden: true}), vorschau = h("div", {"aria-live": "polite"}); let gezeigt = null, neu = [], wahl = new Set(), uhr, runde = 0
  function male() {
    fuerSchalter.hidden = typ.value !== "schalter"; fuerZahl.hidden = typ.value !== "zahl"
    setze(kurz, typ.value === "schalter" ? `, sendet ${texte.an.value || "ON"} und ${texte.aus.value || "OFF"}` : typ.value === "zahl" && zahlen.max.value ? `, ${zahlen.min.value || "?"} bis ${zahlen.max.value}${texte.einheit.value && " " + texte.einheit.value}` : "")
    nameHilfe.textContent = !alt && name.value.trim() && name.value.trim().toLowerCase() !== schluessel() ? `Gespeichert als ${schluessel()}` : ""
  }
  function eintrag() {
    const e = {name: schluessel(), lesen: texte.lesen.value.trim(), setzen: texte.setzen.value.trim(), typ: typ.value}
    const nicht = typ.value === "zahl" ? ["an", "aus", "meldet_an", "meldet_aus"] : typ.value === "schalter" ? ["einheit"] : ["an", "aus", "meldet_an", "meldet_aus", "einheit"]
    for (const [k, x] of Object.entries(texte)) if (!(k in e) && !nicht.includes(k) && x.value.trim()) e[k] = x.value.trim()
    if (typ.value === "zahl") for (const [k, x] of Object.entries(zahlen)) if (x.value !== "") e[k] = x.valueAsNumber
    if (typ.value !== "text") e.geraeteart = geraeteart.value
    if (heikel.eingabe.checked) e.heikel = true
    return e
  }
  /** Ohne Namen, denn der ändert nichts an den Treffern */
  const stand = () => JSON.stringify({...eintrag(), name: ""})
  function nimm(werte) { for (const [k, w] of Object.entries(werte)) if (k in alle) alle[k].value = w; male() }
  function fuelle(neue) {
    for (const [k, x] of Object.entries(alle)) if (k !== "geraeteart" || neue[k]) x.value = neue[k] ?? ""
    if (!alt && neue.name) name.value = neue.name
    beruehrt.clear(); for (const k in neue) beruehrt.add(k)
    male(); return zeigeTreffer()
  }
  function zeigeTipps(v) {
    const an = texte.an.value || "ON", aus = texte.aus.value || "OFF", liste = []
    const dazu = (text, werte) => liste.push(h("li", {}, h("span", {}, text), knopf("Übernehmen", ev => mache(ev, async () => { nimm(werte); await zeigeTreffer() }))))
    if (v.typ && v.typ !== typ.value) dazu(`Die Geräte melden ${{schalter: "An und Aus", zahl: "Zahlen", text: "Texte"}[v.typ]}, eingestellt ist „${TYP[typ.value]}“.`, {typ: v.typ})
    if (v.geraeteart && v.geraeteart !== geraeteart.value) dazu(`Den Topics nach sind es ${GRUPPEN[v.geraeteart][0]}, eingestellt ist „${ARTEN[geraeteart.value]}“.`, {geraeteart: v.geraeteart})
    if (v.an && typ.value === "schalter" && (v.an !== an || v.aus !== aus)) dazu(`Die Geräte melden ${v.an} und ${v.aus}, gesendet würde ${an} und ${aus}.`, {an: v.an, aus: v.aus})
    if (v.setzen && v.setzen !== texte.setzen.value.trim()) dazu(`Am Broker war dieses Topic zum Setzen zu sehen: ${v.setzen}`, {setzen: v.setzen})
    setze(tipps, liste); tipps.hidden = !liste.length
  }
  async function zeigeTreffer() {
    clearTimeout(uhr); const meine = ++runde
    for (const x of Object.values(alle)) if (x.closest("label")) feldFehler(x, null)
    if (!texte.lesen.value.trim()) { gezeigt = null; neu = []; setze(tipps); return void setze(vorschau, h("p", {class: "leise"}, "Wähle oben ein Gerät als Beispiel oder schreibe den Ausdruck selbst. Hier stehen dann die Treffer.")) }
    const jetzt = stand(), d = await api("datenpunkte/muster/vorschau", {eintrag: eintrag()})
    if (meine !== runde) return
    if (d.fehler) {
      gezeigt = null; neu = []; setze(tipps); setze(vorschau)
      const text = d.fehler.replace(/^muster → [^:]*: /, ""), ziel = alle[d.feld]
      if (ziel) feldFehler(ziel, text); else setze(vorschau, h("div", {class: "kasten schlecht", role: "alert"}, text))
      return
    }
    const v = d.vorschlag || {}, fehlt = Object.fromEntries(Object.entries(v).filter(([k, w]) => !beruehrt.has(k) && String(w) !== alle[k].value))
    if (Object.keys(fehlt).length) { for (const k in fehlt) beruehrt.add(k); nimm(fehlt); return zeigeTreffer() }
    const vorher = new Map(neu.map(x => [x.eintrag.name, wahl.has(x.eintrag.name)]))
    gezeigt = jetzt; neu = d.neu; wahl = new Set(neu.filter(x => vorher.get(x.eintrag.name) ?? (!x.eintrag.heikel && x.wert != null)).map(x => x.eintrag.name)); zeigeTipps(v)
    if (!d.treffer) return void setze(vorschau, h("div", {class: "kasten achtung"}, h("b", {}, "Kein Gerät passt"), h("span", {}, d.aehnlich?.length ? "Diese Topics am Broker sind ähnlich:" : "Am Broker war noch kein ähnliches Topic zu sehen."), d.aehnlich?.map(x => h("span", {class: "mono klein"}, x))))
    setze(vorschau, h("p", {}, h("b", {}, mehrzahl(d.treffer, "Gerät passt", "Geräte passen")), d.treffer > neu.length && `, ${d.treffer - neu.length} davon schon bestätigt`, neu.length > 0 && ". Ausgewählte werden mit der Regel bestätigt."),
      h("ul", {class: "liste"}, neu.slice(0, 200).map(({eintrag: p, wert}) => h("li", {}, h("input", {type: "checkbox", class: "schalter", checked: wahl.has(p.name), "aria-label": `${p.titel} bestätigen`, onchange: ev => wahl[ev.target.checked ? "add" : "delete"](p.name)}),
        h("div", {class: "haupt-text"}, h("b", {}, p.titel), h("span", {}, `${p.lesen}${p.setzen ? ` → ${p.setzen}` : ", nur lesen"}`)), p.heikel && marke("achtung", "Heikel"), h("span", {class: "leise klein"}, zeige(wert, p.einheit))))),
      neu.length > 200 && h("p", {class: "leise klein"}, `Die ersten 200 von ${neu.length}. Der Ausdruck trifft vielleicht zu viel.`))
  }
  const auswahl = h("datalist", {id: "regel-topics"}), beispiel = h("input", {list: "regel-topics", class: "mono", spellcheck: "false", autocomplete: "off", placeholder: "Topic suchen", oninput: () => { clearTimeout(beispiel.t); beispiel.t = setTimeout(async () => {
    const d = await api("topics?suche=" + encodeURIComponent(beispiel.value)).catch(() => ({topics: []})); setze(auswahl, d.topics.slice(0, 50).map(x => h("option", {value: x.topic})))
  }, 250) }})
  const ausBeispiel = ev => mache(ev, async () => {
    feldFehler(beispiel, null)
    try {
      const d = await api("datenpunkte/aus_topic", {topic: beispiel.value.trim(), auch_bestaetigte: true})
      if (d.regel) return await fuelle(d.regel)
      const regelName = d.neu[0]?.quelle.match(/^Regel (.+)/)?.[1]
      feldFehler(beispiel, regelName ? `Dieses Gerät trifft schon die Regel ${regelName}.` : "Zu diesem Gerät gibt es kein zweites mit ähnlichem Topic. Bestätige es einfach einzeln unter „Am Broker erkannt“.")
    } catch (x) { feldFehler(beispiel, x.message) }
  })
  const f = dialog(alt ? "Regel ändern" : "Regel für mehrere Geräte", [
    !alt && !r.lesen && h("div", {class: "kasten"}, feld("Ein Gerät als Beispiel", beispiel, "Topic, auf dem es seinen Zustand meldet. RUSH leitet daraus die Regel für alle gleichartigen ab."), auswahl, h("div", {class: "reihe"}, knopf("Ausfüllen", ausBeispiel))),
    h("div", {class: "zwei"}, nameFeld, feld("Gerät", geraeteart)),
    feld("Topic zum Lesen, als regulärer Ausdruck", texte.lesen, "([^/]+) fängt den Namen des Geräts. Der Ausdruck muss auf das ganze Topic passen."),
    feld("Topic zum Setzen", texte.setzen, "\\1 steht für die erste Klammer, \\2 für die zweite. Leer: nur lesen"),
    tipps, vorschau,
    h("details", {}, h("summary", {}, "Weitere Angaben", kurz), h("div", {class: "form", style: "display:grid;gap:18px;margin-top:12px"}, h("div", {class: "zwei"}, feld("Art", typ), feld("Titel der Geräte", texte.titel, "Leer: der Teil aus der ersten Klammer"), feld("Feld", texte.feld, "Nur bei JSON, Punkt trennt Ebenen"), feld("Nachricht", texte.vorlage, "{wert} steht für den Wert")), fuerSchalter, fuerZahl, heikel)),
    alt && h("p", {class: "hilfe"}, "Schon bestätigte Geräte ändern sich mit der Regel nicht.")],
  {ja: "Speichern und live schalten",
    links: zu => [knopf("KI fragen", ev => mache(ev, () => frageKiZurRegel(eintrag(), async x => { await fuelle(x) }))),
      alt && knopf("Löschen", ev => mache(ev, async () => { if (fertig(await api("tabellen/muster", {eintrag: null, alt}), "Regel gelöscht. Die Geräte bleiben.")) { zu(); await danach() } }), {art: "blass gefahr"})],
    tun: async () => {
      if (gezeigt !== stand()) {
        await zeigeTreffer(); const falsch = f.querySelector("[aria-invalid=true]")
        if (falsch) falsch.focus(); else hinweis("Die Treffer haben sich geändert. Bitte ansehen, dann speichern.")
        return false
      }
      if (!fertig(await api("datenpunkte", {muster: eintrag(), alt, eintraege: neu.filter(v => wahl.has(v.eintrag.name)).map(v => v.eintrag)}), "Regel gespeichert")) return false
      await danach()
    }})
  f.addEventListener("input", ev => {
    const k = Object.keys(alle).find(k => alle[k] === ev.target); if (!k && ev.target !== name && ev.target !== heikel.eingabe) return
    if (k) beruehrt.add(k)
    male(); if (ev.target !== name) { clearTimeout(uhr); uhr = setTimeout(() => zeigeTreffer().catch(() => {}), 400) }
  })
  male(); zeigeTreffer().catch(x => hinweis(x.message, true))
}
