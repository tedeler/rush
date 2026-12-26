/** Laufzeit: Speicher, CPU, Nachrichten und Aufrufe mit Verlauf, dazu alle Auslöser und Timer je Skript. */
import {h, setze, api, hinweis, vor, uhr, mehrzahl} from "./basis.js"

const zahl = (n, stellen = 0) => n.toLocaleString("de-DE", {maximumFractionDigits: stellen})
const anzahl = (n, eins, viele) => `${zahl(n)} ${n === 1 ? eins : viele}`
const mb = n => zahl(n / 1048576) + " MB", prozent = n => zahl(n, n < 10 ? 1 : 0) + " %", ms = n => zahl(n, n < 10 ? 1 : 0) + " ms"
/** Rechenzeit in Sekunden, von Mikrosekunden bis Stunden lesbar */
const dauer = s => s < 0.001 ? "unter 1 ms" : s < 1 ? ms(s * 1000) : s < 90 ? zahl(s, 1) + " s" : s < 5400 ? zahl(s / 60, 1) + " min" : zahl(s / 3600, 1) + " Std."
const minute = zeit => new Date(zeit * 1000).toLocaleTimeString("de-DE", {hour: "2-digit", minute: "2-digit"})
const spanne = s => s === 3600 ? "Stunde" : s === 60 ? "Minute" : `${s / 60} Minuten`
function wann(zeit) {
  const s = zeit - Date.now() / 1000, d = new Date(zeit * 1000)
  if (s < 90) return `in ${Math.max(0, Math.round(s))} s`
  if (s < 3600) return `in ${Math.round(s / 60)} min, ${minute(zeit)}`
  return (d.toDateString() === new Date().toDateString() ? "heute " : d.toLocaleDateString("de-DE", {weekday: "short", day: "numeric", month: "numeric"}) + " ") + minute(zeit)
}
function svg(name, attribute, ...kinder) {
  const e = document.createElementNS("http://www.w3.org/2000/svg", name)
  for (const [k, v] of Object.entries(attribute)) e.setAttribute(k, v)
  e.append(...kinder); return e
}
/** Die nächste glatte Zahl, damit an der Achse 250 steht und nicht 237 */
function glatt(n) {
  if (n <= 0) return 1
  const stufe = 10 ** Math.floor(Math.log10(n))
  return [1, 2, 2.5, 5, 10].find(f => f * stufe >= n * 0.9999) * stufe
}

/** Kurve oder Balken. reihen: [{name, art, werte: [[Zeit, Wert oder null]]}], alle mit denselben Zeiten */
function diagramm({titel, reihen, ab, bis, schritt, text, balken, hoechstens = 0, einheit = 1}) {
  const max = glatt(Math.max(hoechstens, ...reihen.flatMap(r => r.werte.map(w => w[1] || 0))) / einheit) * einheit
  const x = t => 100 * (t - ab) / (bis - ab), y = w => 40 - 40 * w / max
  const bild = svg("svg", {viewBox: "0 0 100 40", preserveAspectRatio: "none", "aria-hidden": "true"}), punkte = []
  for (const r of reihen) {
    if (balken) {
      const breite = 100 * schritt / (bis - ab)
      for (const [t, w] of r.werte) if (w) bild.append(svg("rect", {class: r.art, x: x(t) + breite * 0.12, width: breite * 0.76, y: Math.min(y(w), 39), height: Math.max(40 - y(w), 1)}))
      continue
    }
    // Lücken bleiben Lücken: da lief RUSH nicht
    const stuecke = []; let davor = null
    for (const [t, w] of r.werte) { if (w == null) { davor = null; continue } if (davor == null || t - davor > schritt * 2.5) stuecke.push([]); stuecke.at(-1).push(`${x(t).toFixed(2)} ${y(w).toFixed(2)}`); davor = t }
    for (const s of stuecke) bild.append(svg("path", {class: r.art, d: "M" + s.join("L") + (s.length === 1 ? "h.01" : "")}))
    const letzter = r.werte.at(-1)
    if (letzter?.[1] != null) punkte.push(h("i", {class: "punkt " + r.art, style: `left:${x(letzter[0])}%;top:${100 * y(letzter[1]) / 40}%`}))
  }
  const zeiten = [...new Set(reihen.flatMap(r => r.werte.map(w => w[0])))].sort((a, b) => a - b)
  const strich = h("i", {class: "strich", hidden: true}), info = h("div", {class: "info", hidden: true})
  let bei = -1
  const zeige = i => {
    bei = i; strich.hidden = info.hidden = i < 0; if (i < 0) return
    const t = zeiten[i], mitte = Math.min(100, x(t) + (balken ? 50 * schritt / (bis - ab) : 0))
    strich.style.left = mitte + "%"
    info.style[mitte > 50 ? "right" : "left"] = (mitte > 50 ? 100 - mitte : mitte) + "%"; info.style[mitte > 50 ? "left" : "right"] = "auto"
    setze(info, h("time", {}, balken ? `${minute(t)} bis ${minute(t + schritt)}` : minute(t)), reihen.map(r => { const w = r.werte.find(w => w[0] === t)?.[1]; return h("div", {}, h("i", {class: "farbe " + r.art}), h("b", {}, w == null ? "nicht gemessen" : text(w)), reihen.length > 1 && " " + r.name) }))
  }
  const flaeche = h("div", {class: "flaeche", tabindex: zeiten.length ? 0 : null, role: "img", "aria-label": `${titel}, Verlauf. Mit den Pfeiltasten durchgehen.`,
    onpointermove: ev => { const r = flaeche.getBoundingClientRect(), t = ab + (bis - ab) * (ev.clientX - r.left) / r.width - (balken ? schritt / 2 : 0); let n = -1; zeiten.forEach((z, i) => { if (n < 0 || Math.abs(z - t) < Math.abs(zeiten[n] - t)) n = i }); zeige(n) },
    onpointerleave: () => zeige(-1), onblur: () => zeige(-1), onfocus: () => { if (flaeche.matches(":focus-visible")) zeige(zeiten.length - 1) },
    onkeydown: ev => { const d = {ArrowLeft: -1, ArrowRight: 1}[ev.key]; if (d && zeiten.length) { ev.preventDefault(); zeige(Math.max(0, Math.min(zeiten.length - 1, (bei < 0 ? zeiten.length : bei) + d))) } }}, bild, punkte, strich, info)
  return h("div", {class: "diagramm"}, h("div", {class: "achse"}, text(max)), flaeche, h("div", {class: "achse unten"}, h("span", {}, minute(ab)), h("span", {}, "jetzt")))
}

const FARBEN = {skripte: "Skripte", rush: "RUSH"}
function karten(d) {
  const spalte = n => { const i = d.werte.indexOf(n) + 1; return d.punkte.map(p => [p[0], p[i]]) }
  const hoch = werte => Math.max(...werte.map(w => w[1] ?? -1)), basis = {ab: d.ab, bis: d.bis}
  const karte = (titel, wert, unter, chart, legende) => h("section", {class: "karte-lz"}, h("h3", {}, titel), h("div", {class: "wert"}, wert), h("p", {class: "leise klein"}, unter),
    legende && h("div", {class: "legende klein"}, Object.entries(FARBEN).map(([k, t]) => h("span", {}, h("i", {class: "farbe " + k}), t))), chart)
  const paar = (titel, name, text, unter, mehr) => {
    const reihen = Object.entries(FARBEN).map(([k, t]) => ({name: t, art: k, werte: spalte(`${name}_${k}`)})), jetzt = Object.keys(FARBEN).map(k => d.jetzt[`${name}_${k}`]).filter(w => w != null)
    return karte(titel, jetzt.length ? text(jetzt.reduce((a, b) => a + b, 0)) : "–", unter, diagramm({titel, reihen, schritt: d.punkt, text, ...mehr, ...basis}), true)
  }
  const eine = (titel, name, wert, text, unter, mehr) => { const werte = spalte(name), m = hoch(werte); return karte(titel, wert, unter(m < 0 ? "–" : text(m)), diagramm({titel, reihen: [{name: titel, art: "skripte", werte}], schritt: d.punkt, text, ...mehr, ...basis})) }
  const summe = i => d.aufrufe.reduce((a, b) => a + b[i], 0), balken = (titel, art, i, eins, viele) => diagramm({titel, reihen: [{name: titel, art, werte: d.aufrufe.map(a => [a[0], a[i]])}], schritt: d.balken, balken: true, hoechstens: 5, text: n => anzahl(n, eins, viele), ...basis})
  return h("div", {class: "karten-lz"},
    paar("Speicher", "speicher", mb, "Skripte und RUSH zusammen", {einheit: 1048576}),
    paar("CPU", "cpu", prozent, `Anteil an einem von ${mehrzahl(d.kerne, "Kern", "Kernen")}`, {hoechstens: 5}),
    eine("Verzögerung", "verzug", d.jetzt.verzug == null ? "–" : ms(d.jetzt.verzug), ms, m => `So lange kam HABApp nicht zum Zug, höchstens ${m}`, {hoechstens: 10}),
    eine("MQTT-Nachrichten", "nachrichten", d.jetzt.nachrichten == null ? "–" : zahl(d.jetzt.nachrichten), n => `${zahl(n)} je Minute`, m => m === "–" ? "je Minute" : `je Minute, höchstens ${m.split(" ")[0]}`, {hoechstens: 10}),
    karte("Aufrufe der Skripte", zahl(summe(1)), `${dauer(summe(3))} Laufzeit, ein Balken sind ${spanne(d.balken)}`, balken("Aufrufe der Skripte", "skripte", 1, "Aufruf", "Aufrufe")),
    karte("Fehler der Skripte", zahl(summe(2)), summe(2) ? h("a", {href: "#protokoll"}, "Im Protokoll ansehen") : "Kein Fehler in diesem Zeitraum", balken("Fehler der Skripte", "fehler", 2, "Fehler", "Fehler")))
}

const tabelle = (spalten, zeilen) => h("div", {class: "tabelle"}, h("table", {}, h("thead", {}, h("tr", {}, spalten.map(([t, z]) => h("th", {scope: "col", class: z ? "zahl" : ""}, t)))), h("tbody", {}, zeilen.map(z => h("tr", {}, z.map((x, i) => h("td", {class: spalten[i][1] ? "zahl" : ""}, x)))))))
const naechste = stand => (stand?.ausloeser || []).map(a => a.naechster).filter(Boolean).sort((a, b) => a - b)[0]
function ausloeser(stand) {
  if (!stand) return h("p", {class: "leise klein"}, "Zurzeit nicht geladen.")
  return [tabelle([["Auslöser"], ["Aufrufe", 1], ["Im Mittel", 1], ["Längste", 1], ["Fehler", 1], ["Zuletzt", 1], ["Nächster Lauf", 1]], stand.ausloeser.map(a => [
    [h("small", {class: "art"}, a.art), h("span", {class: a.art === "Nachricht" ? "mono" : ""}, a.name), (a.funktion || a.zeile) && h("div", {class: "leise klein"}, [a.funktion, a.zeile && `Zeile ${a.zeile}`].filter(Boolean).join(", "))],
    ...(a.art === "Wartet" ? ["", "", "", "", ""] : [zahl(a.anzahl), a.anzahl ? dauer(a.dauer / a.anzahl) : "", a.anzahl ? dauer(a.laengste) : "", a.fehler ? h("b", {class: "falsch"}, zahl(a.fehler)) : "0", a.zuletzt ? vor(a.zuletzt) : "nie"]),
    a.naechster ? wann(a.naechster) : a.art === "Timer" ? "steht" : ""])),
  stand.weitere > 0 && h("p", {class: "leise klein"}, `und ${zahl(stand.weitere)} weitere`)]
}

const ORDNUNG = {zeit: ["Meiste Laufzeit", s => -s.dauer], aufrufe: ["Meiste Aufrufe", s => -s.aufrufe], fehler: ["Meiste Fehler", s => -s.fehler], name: ["Name", () => 0]}
export async function laufzeit(e, s, {kopf, status, aktuell}) {
  let stunden = +localStorage.getItem("laufzeit") || 6, d = null, zuletzt = 0, runde = 0; const offen = new Set()
  if (![1, 6, 24].includes(stunden)) stunden = 6
  const zeitraum = h("div", {class: "reihe", role: "group", "aria-label": "Zeitraum"}), oben = h("div"), plan = h("div"), liste = h("div"), werte = h("div")
  const ordnung = h("select", {"aria-label": "Sortierung", style: "width:auto", onchange: () => maleListe()}, Object.entries(ORDNUNG).map(([k, [t]]) => h("option", {value: k}, t)))
  const verlauf = h("details", {class: "klein", ontoggle: () => maleWerte()}, h("summary", {}, "Verlauf als Tabelle"), werte)
  const knoepfe = () => setze(zeitraum, [1, 6, 24].map(n => h("button", {type: "button", class: "knopf", "aria-pressed": String(n === stunden), onclick: () => { stunden = n; localStorage.setItem("laufzeit", n); knoepfe(); lade(true).catch(f => hinweis(f.message, true)) }}, n === 1 ? "1 Stunde" : `${n} Stunden`)))
  const titel = datei => status().skripte.find(k => k.datei === datei)?.titel || datei
  function maleWerte() {
    if (!verlauf.open) return
    const zeige = (w, t) => w == null ? "" : t(w)
    setze(werte, tabelle([["Zeit"], ["Speicher Skripte", 1], ["Speicher RUSH", 1], ["CPU Skripte", 1], ["CPU RUSH", 1], ["Verzögerung", 1], ["Nachrichten je Minute", 1]], d.punkte.toReversed().map(p => [minute(p[0]), zeige(p[1], mb), zeige(p[2], mb), zeige(p[3], prozent), zeige(p[4], prozent), zeige(p[5], ms), zeige(p[6], zahl)])))
  }
  function malePlan() {
    const alle = Object.entries(d.skripte).flatMap(([datei, stand]) => stand.ausloeser.filter(a => a.naechster).map(a => ({datei, ...a}))).sort((a, b) => a.naechster - b.naechster)
    setze(plan, alle.length > 0 && h("section", {class: "abschnitt"}, h("h2", {}, "Als Nächstes"), h("ul", {class: "liste"}, alle.slice(0, 6).map(a => h("li", {}, h("a", {class: "haupt-text", href: a.datei === "Szenen" ? "#szenen" : "#skripte/" + a.datei}, h("b", {}, titel(a.datei)), h("span", {}, [a.name, a.funktion].filter(Boolean).join(", "))), h("span", {class: "klein"}, wann(a.naechster)))))))
  }
  function maleListe() {
    const leer = {aufrufe: 0, fehler: 0, dauer: 0, laengste: 0}
    const alle = status().skripte.map(k => ({...k, ...(d.summen[k.datei] || leer), stand: d.skripte[k.datei]})).sort((a, b) => ORDNUNG[ordnung.value][1](a) - ORDNUNG[ordnung.value][1](b) || a.titel.localeCompare(b.titel))
    const mitTaste = document.activeElement?.closest?.(".skript-lz")?.dataset.datei
    setze(liste, alle.length ? alle.map(k => h("details", {class: "skript-lz", "data-datei": k.datei, open: offen.has(k.datei), ontoggle: ev => { ev.target.open ? offen.add(k.datei) : offen.delete(k.datei) }},
      h("summary", {}, h("b", {}, k.titel), h("span", {class: "leise klein"}, [k.zustand === "aus" ? "Aus" : anzahl(k.aufrufe, "Aufruf", "Aufrufe"), k.aufrufe > 0 && `${dauer(k.dauer)} Laufzeit, längste ${dauer(k.laengste)}`, naechste(k.stand) && "nächster Lauf " + wann(naechste(k.stand))].filter(Boolean).join(" · ")), k.fehler > 0 && h("span", {class: "klein falsch"}, `${zahl(k.fehler)} Fehler`)),
      ausloeser(k.stand), h("p", {class: "reihe klein"}, k.geladen && h("span", {class: "leise"}, `Gezählt seit dem Laden um ${uhr(k.geladen)}.`), h("a", {href: "#skripte/" + k.datei}, "Skript öffnen"), h("a", {href: "#protokoll/" + k.datei}, "Ablauf ansehen"))))
      : h("div", {class: "leer"}, h("h2", {}, "Noch keine Skripte"), h("p", {}, "Sobald ein Skript läuft, stehen hier seine Auslöser und Timer."), h("a", {class: "knopf", href: "#skripte"}, "Skript anlegen")))
    if (mitTaste) [...liste.children].find(x => x.dataset.datei === mitTaste)?.firstChild.focus({preventScroll: true})
  }
  async function lade(sofort) {
    if (!sofort && Date.now() - zuletzt < 5000) return
    zuletzt = Date.now(); const meine = ++runde, neu = await api("laufzeit?stunden=" + stunden)
    if (meine !== runde || !aktuell()) return
    d = neu
    // Wer gerade einen Wert abliest oder Text markiert, dem wird nichts unter der Maus weggezogen
    if (sofort || !oben.querySelector(".info:not([hidden])")) setze(oben, karten(d))
    malePlan()
    if (sofort || !getSelection().toString()) maleListe()
    if (sofort || !getSelection().toString()) maleWerte()
  }
  knoepfe()
  const m = status().motor
  setze(e, kopf("Laufzeit", `Wie es RUSH und den Skripten geht. Die Skripte laufen seit ${new Date(m.seit * 1000).toLocaleString("de-DE", {day: "numeric", month: "long", hour: "2-digit", minute: "2-digit"})}${m.neustarts ? `, ${mehrzahl(m.neustarts, "Absturz", "Abstürze")} seit dem Start von RUSH` : ""}.`, zeitraum), oben, h("div", {style: "margin-top:12px"}, verlauf), plan,
    h("section", {class: "abschnitt"}, h("div", {class: "kopf"}, h("h2", {}, "Skripte"), ordnung), liste))
  await lade(true)
  s.neu = () => lade().catch(() => { zuletzt = 0 })
}

/** Kasten unter dem Editor: dasselbe für das offene Skript, zugeklappt nur eine Zeile */
export function laufzeitKasten(datei) {
  const zeile = h("span", {class: "leise klein"}), inhalt = h("div"), e = h("details", {class: "skript-lz", hidden: true}, h("summary", {}, h("b", {}, "Laufzeit"), zeile), inhalt)
  let zuletzt = 0
  e.neu = async () => {
    if (Date.now() - zuletzt < 5000) return
    zuletzt = Date.now()
    try {
      const d = await api("laufzeit/skript?stunden=24&datei=" + encodeURIComponent(datei)), summe = i => d.aufrufe.reduce((a, b) => a + b[i], 0)
      e.hidden = !d.stand && !d.aufrufe.length
      setze(zeile, [`${anzahl(summe(1), "Aufruf", "Aufrufe")} in 24 Stunden`, `${zahl(summe(2))} Fehler`, naechste(d.stand) && "nächster Lauf " + wann(naechste(d.stand))].filter(Boolean).join(" · "))
      if (inhalt.querySelector(".info:not([hidden])") || getSelection().toString()) return
      setze(inhalt, diagramm({titel: "Aufrufe", reihen: [{name: "Aufrufe", art: "skripte", werte: d.aufrufe.map(a => [a[0], a[1]])}, ...(summe(2) ? [{name: "Fehler", art: "fehler", werte: d.aufrufe.map(a => [a[0], a[2]])}] : [])], ab: d.ab, bis: d.bis, schritt: d.balken, balken: true, hoechstens: 5, text: n => summe(2) ? zahl(n) : anzahl(n, "Aufruf", "Aufrufe")}), h("div", {style: "margin-top:16px"}, ausloeser(d.stand)), d.stand && h("p", {class: "leise klein"}, "Die Tabelle zählt, seit das Skript zuletzt geladen wurde."))
    } catch { zuletzt = 0 }
  }
  e.neu(); return e
}
