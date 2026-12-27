/** Einstellungen: eine Übersicht mit dem Zustand jeder Einstellung und je Einstellung eine eigene Seite. */
import {h, setze, bild, marke, knopf, api, Fehler, hinweis, mache, frage, feld, haken, vor, mehrzahl} from "./basis.js"
import {hostHelfer} from "./hosts.js"

// ---------- Zustände, auch für die Leiste oben: [Art, Text] ----------
export const mqttZustand = m => !m.eingerichtet ? ["ruhig", "nicht eingerichtet"] : m.verbunden ? m.nur_lesen ? ["achtung", "hört nur zu"] : ["gut", "verbunden"] : m.fehler ? ["schlecht", "getrennt"] : ["ruhig", "verbindet"]
export const influxZustand = (i, m) => i.fehler ? ["schlecht", "nimmt nichts an"] : m.nur_lesen ? ["achtung", "aus, nur zuhören"] : i.zuletzt ? ["gut", "schreibt"] : ["ruhig", "noch keine Werte"]
export const gitZustand = v => !v.eingerichtet ? ["ruhig", "nicht verbunden"] : ({ok: ["gut", "abgeglichen"], verfuegbar: ["achtung", "Update verfügbar"], konflikt: ["schlecht", "Entscheidung nötig"], abgelehnt: ["schlecht", "Update abgelehnt"], fehler: ["schlecht", "Fehler"]})[v.zustand] || ["ruhig", "wartet"]
const gross = ([art, text]) => [art, text[0].toUpperCase() + text.slice(1)]

const wegZustand = (k, d, s) => !d[k].an ? ["ruhig", "Aus"] : s.benachrichtigung.kanaele.find(x => x.kanal === k)?.fehler ? ["schlecht", "Kommt nicht an"] : ["gut", "An"]
const wegFehler = (k, s) => s.benachrichtigung.kanaele.find(x => x.kanal === k)?.fehler
const takt = n => ({1: "Jede Minute", 60: "Jede Stunde", 1440: "Einmal am Tag"})[n] || (n % 60 ? `Alle ${n} Minuten` : `Alle ${n / 60} Stunden`)
const kurz = url => url.replace(/^https?:\/\//, "").replace(/\.git$/, "")

/** Alle Einstellungen in Gruppen. zustand ist [Art, Text], fehler ersetzt in der Übersicht die Kurzfassung. */
function gruppen(d, s) {
  const m = d.mqtt, n = d.neustart
  const influx = (name, i, stand) => ({pfad: name ? `influx/${name}` : "influx", titel: name ? `InfluxDB ${name}` : "InfluxDB", text: i.url ? `${kurz(i.url)}, Bucket ${i.bucket}` : "Messwerte aus Skripten aufzeichnen",
    zustand: i.url ? gross(influxZustand(stand || {}, s.mqtt)) : ["ruhig", "Nicht eingerichtet"], fehler: stand?.fehler})
  const git = (k, name) => ({pfad: k, titel: name, text: d.git[k].url ? kurz(d.git[k].url) : "Skripte sichern und abgleichen", zustand: gross(gitZustand(s.server[k])), fehler: s.server[k].eingerichtet && gitZustand(s.server[k])[0] === "schlecht" && s.server[k].text})
  const weg = (k, titel, text) => ({pfad: k, titel, text: d[k].an ? "An " + d[k].empfaenger.join(", ") : text, zustand: wegZustand(k, d, s), fehler: d[k].an && wegFehler(k, s)})
  return [
    {titel: "Verbindungen", punkte: [
      {pfad: "mqtt", titel: "MQTT-Broker", text: m.host ? `${m.host}, Port ${m.port}${m.tls ? ", verschlüsselt" : ""}` : "Damit beginnt alles: Von hier kommen die Topics", zustand: gross(mqttZustand(s.mqtt)), fehler: !s.mqtt.verbunden && s.mqtt.fehler},
      influx("", d.influx, s.influx), ...Object.entries(d.influx_weitere).map(([name, i]) => influx(name, i, s.influx.weitere.find(x => x.name === name))),
      git("github", "GitHub"), git("gitea", "Gitea"),
      {pfad: "ki", titel: "KI-Hilfe", text: d.ki.hat_token ? d.ki.modelle[d.ki.modell] : "Hilfe beim Schreiben von Skripten, mit eigenem Schlüssel", zustand: d.ki.hat_token ? ["gut", "Eingerichtet"] : ["ruhig", "Aus"]}]},
    {titel: "Benachrichtigung", punkte: [
      {pfad: "meldungen", titel: "Was gemeldet wird", text: d.benachrichtigung.bericht ? `Fehler und Ausfälle sofort, Tagesbericht um ${d.benachrichtigung.bericht_um} Uhr` : "Fehler und Ausfälle sofort, kein Tagesbericht"},
      weg("email", "E-Mail", "Meldungen an ein Postfach"), weg("signal", "Signal", "Meldungen aufs Handy, braucht einen eigenen Container"),
      {pfad: "ausfall", titel: "Wenn RUSH ausfällt", text: "Ein kleiner Wächter außerhalb von RUSH meldet sich dann"}]},
    {titel: "Betrieb", punkte: [
      {pfad: "neustart", titel: "Neustart des Brokers", text: n.an ? `Container ${n.container}` : "Den Broker bei einer Störung von selbst neu starten", zustand: !n.an ? ["ruhig", "Aus"] : s.neustart.fehler ? ["schlecht", "Fehlgeschlagen"] : ["gut", "An"], fehler: n.an && s.neustart.fehler},
      {pfad: "hosts", titel: "Hosts und Container", text: s.hosts.length ? s.hosts.map(x => x.name).join(", ") : "Festplatte, Arbeitsspeicher und Docker-Container überwachen", zustand: s.hosts.length ? ["gut", mehrzahl(s.hosts.length, "Host", "Hosts")] : ["ruhig", "Aus"]},
      {pfad: "update", titel: "Autoupdate", text: d.update.an ? `${takt(d.update.minuten)} nach Neuem sehen` : "Neue Versionen von Hand übernehmen", zustand: d.update.an ? ["gut", "An"] : ["ruhig", "Aus"]},
      {pfad: "feiertage", titel: "Feiertage", text: d.feiertage.laender[d.feiertage.land] || "Bundesland für Zeitpläne an Arbeitstagen und freien Tagen", zustand: d.feiertage.land ? ["gut", "Gewählt"] : ["ruhig", "Nur bundesweite"]},
      {pfad: "passwort", titel: "Passwort", text: "Anmeldung an RUSH"}]}]
}

const geheim = da => h("input", {type: "password", autocomplete: "off", placeholder: da ? "•••••••• gespeichert" : ""})
const text = (value, mehr) => h("input", {value, autocomplete: "off", spellcheck: "false", ...mehr})
const zwei = (...felder) => h("div", {class: "zwei"}, felder)
const block = (titel, ...felder) => h("fieldset", {class: "block"}, h("legend", {}, titel), felder)

// ---------- Ablauf eines Verbindungstests: {zeit, grund, ablauf: [{text, ok, nach}]} ----------
const sekunden = n => n.toLocaleString("de-DE", {minimumFractionDigits: 1, maximumFractionDigits: 1}) + " s"
const ablauf = test => h("ol", {class: "ablauf"}, test.ablauf.map(x => h("li", {class: x.ok ? "" : "falsch"}, bild(x.ok ? "gut" : "schlecht"), h("span", {}, x.text), x.nach != null && h("small", {}, sekunden(x.nach)))))
const letzterTest = (test, offen) => test && h("details", {class: "einst-test", open: offen}, h("summary", {}, `Letzter Test ${vor(test.zeit)}: `, test.grund ? "fehlgeschlagen" : "erfolgreich"), ablauf(test))
const nachrichten = (liste, offen) => liste?.length > 0 && h("section", {class: "einst-mehr"}, h("h2", {}, "Letzte Nachrichten"), h("ul", {class: "liste"}, liste.map((n, i) =>
  h("li", {}, h("details", {class: "einst-test", open: offen && !i}, h("summary", {}, h("b", {}, n.betreff), h("span", {class: "leise klein"}, ` ${vor(n.zeit)} an ${[n.an].flat().join(", ")}`)), ablauf(n)), marke(...(!n.grund ? ["gut", "Angenommen"] : ["schlecht", n.ging ? "Nur teilweise" : "Nicht verschickt"]))))))

let geradeGetestet = null      // Seite, deren Testablauf nach dem Speichern aufgeklappt erscheint

export async function einstellungen(e, s, wahl, name, {kopf, bereich, status, hole, zeige, aktuell, kopiere, sperre}) {
  const d = await api("einstellungen"); if (!aktuell()) return
  const pfad = [wahl, name].filter(Boolean).join("/"), alle = () => gruppen(d, status()).flatMap(g => g.punkte)
  const neuesZiel = wahl === "influx-neu", punkt = () => neuesZiel ? {pfad, titel: "Weitere InfluxDB"} : alle().find(p => p.pfad === pfad)

  if (!punkt()) {
    const liste = bereich(() => gruppen(d, status()), () => gruppen(d, status()).map(g => h("section", {class: "abschnitt"}, h("h2", {}, g.titel), h("ul", {class: "liste einst-liste"}, g.punkte.map(p =>
      h("li", {}, h("a", {href: "#einstellungen/" + p.pfad}, h("span", {class: "haupt-text"}, h("b", {}, p.titel), h("span", {}, p.fehler || p.text)), p.zustand && marke(...p.zustand), bild("weiter"))))))))
    setze(e, kopf("Einstellungen"), h("div", {class: "einst-uebersicht"}, liste))
    s.neu = liste.neu
    return
  }

  // ---------- Formulare ----------
  let geaendert = false
  const frischGetestet = geradeGetestet === pfad; geradeGetestet = null
  const frisch = async ziel => { geaendert = false; await hole(); if (ziel != null && location.hash !== "#" + ziel) location.hash = ziel; else zeige() }
  /** Speichert über api/einstellungen/<ziel>. Fehler bleiben unter dem Knopf stehen, bis erneut gespeichert wird. */
  const formular = (ziel, felder, daten, ja, gespeichert, {neben, danach, test} = {}) => {
    const fehler = h("div", {role: "alert"}), offen = h("span", {class: "leise klein", role: "status"})
    const f = h("form", {class: "formular", oninput: () => { geaendert = true; setze(offen, "Noch nicht gespeichert") }, onsubmit: ev => mache(ev, async () => {
      setze(fehler)
      let antwort
      try { antwort = await api("einstellungen/" + ziel, daten()) }
      catch (x) { if (!(x instanceof Fehler)) throw x; setze(fehler, h("div", {class: "kasten schlecht"}, marke("schlecht", "Nicht gespeichert"), x.daten.test ? ablauf(x.daten.test) : h("p", {}, x.message))); return }
      hinweis(typeof gespeichert === "function" ? gespeichert() : gespeichert)
      const neu = danach?.()
      geradeGetestet = antwort.test ? neu?.replace("einstellungen/", "") || pfad : null
      await frisch(neu)
    })}, felder, h("div", {class: "reihe"}, h("button", {class: "knopf haupt"}, ja), neben, offen), fehler, letzterTest(d.tests?.[test], frischGetestet))
    return f
  }
  const trenne = (titel, satz, ziel, daten, danach) => knopf("Trennen", () => frage(titel, satz, "Trennen", async () => { await api("einstellungen/" + ziel, daten); await frisch(danach) }), {art: "gefahr"})

  const mqtt = () => {
    const m = d.mqtt, host = text(m.host, {placeholder: "192.168.1.10", required: true}), port = text(m.port, {inputmode: "numeric"}), nutzer = text(m.nutzer), pw = geheim(m.hat_passwort)
    const ungeprueft = haken("Zertifikat nicht prüfen", m.ungeprueft, "Für einen Broker mit selbst erstelltem Zertifikat."), lesen = haken("Nur zuhören", m.nur_lesen, "Skripte laufen mit, senden aber nichts. Gut zum Ausprobieren neben Node-RED.")
    const tls = haken("Verschlüsselt (TLS)", m.tls, null, () => { ungeprueft.hidden = !tls.eingabe.checked; if (["1883", "8883"].includes(port.value)) port.value = tls.eingabe.checked ? 8883 : 1883 })
    ungeprueft.hidden = !m.tls
    return formular("mqtt", [block("Verbindung", zwei(feld("Adresse des Brokers", host), feld("Port", port)), tls, ungeprueft), block("Anmeldung", zwei(feld("Benutzer", nutzer), feld("Passwort", pw))), block("Verhalten", lesen)],
      () => ({host: host.value, port: port.value, nutzer: nutzer.value, passwort: pw.value || (nutzer.value ? null : ""), tls: tls.eingabe.checked, ungeprueft: ungeprueft.eingabe.checked, nur_lesen: lesen.eingabe.checked}), "Verbinden und speichern", "Verbunden und gespeichert", {test: "mqtt"})
  }
  const influx = () => {
    const erstes = !name && !neuesZiel, i = neuesZiel ? {url: "", org: "", bucket: ""} : erstes ? d.influx : d.influx_weitere[name]
    const iName = text("", {required: true, pattern: "[a-z0-9_\\-]{1,30}", title: "Kleinbuchstaben, Ziffern, - und _", placeholder: "neu"}), url = text(i.url, {required: true, placeholder: "http://192.168.1.10:8086"}), org = text(i.org), bucket = text(i.bucket), token = geheim(i.hat_token)
    const ziel = () => neuesZiel ? iName.value.trim() : name || ""
    return [formular("influx", [neuesZiel && feld("Name", iName, "So nennen Skripte dieses Ziel: self.influx(…, ziel=\"neu\")"), feld("Adresse", url), zwei(feld("Organisation", org), feld("Bucket", bucket)), feld("Zugangsschlüssel (Token)", token, "In InfluxDB unter Load Data, API Tokens. Schreibrecht auf diesen Bucket genügt.")],
      () => ({name: ziel(), neu: neuesZiel, url: url.value, org: org.value, bucket: bucket.value, token: token.value || null}), "Prüfen und speichern", "InfluxDB verbunden und gespeichert",
      {test: neuesZiel ? null : "influx/" + ziel(), danach: () => neuesZiel ? "einstellungen/influx/" + ziel() : null, neben: i.url && trenne(erstes ? "InfluxDB trennen?" : `InfluxDB „${name}“ trennen?`, "Skripte schreiben dann keine Messwerte mehr dorthin. Gespeicherte Werte bleiben erhalten.", "influx", {name: ziel(), url: "", org: "", bucket: ""}, erstes ? null : "einstellungen")}),
    erstes && i.url && h("div", {class: "einst-mehr"}, h("h2", {}, "Noch eine InfluxDB?"), h("p", {class: "leise"}, "Zum Beispiel für einen Umzug: Alte Skripte schreiben weiter in die erste, neue in die weitere. Fällt eine aus, schreibt die andere weiter."), h("div", {}, h("a", {class: "knopf", href: "#einstellungen/influx-neu"}, "Weitere InfluxDB hinzufügen")))]
  }
  const git = (titel, beispiel, hilfe) => {
    const g = d.git[wahl], url = text(g.url.replace(/\.git$/, ""), {placeholder: beispiel, type: "url", required: true}), token = geheim(g.hat_token)
    return formular("git/" + wahl, [feld("Adresse des Repositorys", url), feld("Zugangsschlüssel (Token)", token, hilfe)], () => ({url: url.value, token: token.value || null}), "Verbinden und speichern", `Mit ${titel} verbunden, der Abgleich läuft`,
      {test: "git/" + wahl, neben: g.url && trenne(`${titel} trennen?`, "Hier läuft alles weiter. Das Repository dort bleibt bestehen.", "git/" + wahl, {url: ""})})
  }
  const meldungen = () => {
    const b = d.benachrichtigung, behoben = haken("Auch melden, wenn es wieder geht", b.behoben, "Für alles, dessen Ausfall gemeldet wurde."), praefix = text(b.praefix, {maxlength: 40, placeholder: "ohne"})
    const um = h("input", {type: "time", value: b.bericht_um, required: true}), uhrzeit = feld("Uhrzeit", um), bericht = haken("Einmal am Tag einen Bericht schicken", b.bericht, null, () => { uhrzeit.hidden = !bericht.eingabe.checked })
    uhrzeit.hidden = !b.bericht
    return [formular("benachrichtigung", [
      block("Sofort", h("p", {class: "hilfe"}, "Jeder Fehler aus dem Protokoll, jeder Ausfall und jeder kritische Grenzwert. Unter „Überwachung“ lässt sich das für jeden Eintrag abschalten."), behoben),
      block("Tagesbericht", h("p", {class: "hilfe"}, "Zustand von RUSH, Skripten, Diensten und Geräten, dazu alle Fehler und Warnungen seit dem letzten Bericht."), bericht, uhrzeit),
      block("Text", feld("Präfix", praefix, "Steht am Anfang jeder Nachricht, bei E-Mails im Betreff. Zum Beispiel [RUSH]."))],
      () => ({behoben: behoben.eingabe.checked, praefix: praefix.value, bericht: bericht.eingabe.checked, bericht_um: um.value || b.bericht_um}), "Speichern", "Gespeichert"),
    h("div", {class: "einst-mehr"}, h("h2", {}, "Bericht ausprobieren"), d.email.an || d.signal.an
      ? [h("p", {class: "leise"}, "Schickt den Bericht mit dem jetzigen Stand sofort, mit den gespeicherten Einstellungen."), h("div", {}, knopf("Bericht jetzt schicken", ev => mache(ev, async () => { await api("einstellungen/bericht", {}); hinweis("Bericht verschickt") })))]
      : h("p", {class: "leise"}, "Dafür zuerst ", h("a", {href: "#einstellungen/email"}, "E-Mail"), " oder ", h("a", {href: "#einstellungen/signal"}, "Signal"), " einrichten."))]
  }
  const weg = (titel, felder, werte, danach) => [formular("benachrichtigung/" + wahl, felder, () => ({an: true, ...werte()}), d[wahl].an ? "Testen und speichern" : "Testen und einschalten", `Testnachricht per ${titel} verschickt und gespeichert`,
    {neben: d[wahl].an && knopf("Ausschalten", ev => mache(ev, async () => { await api("einstellungen/benachrichtigung/" + wahl, {an: false}); hinweis(`${titel} ausgeschaltet`); await frisch() }))}),
    frischGetestet && h("div", {class: "kasten einst-ergebnis"}, marke("gut", "Testnachricht angenommen"), h("p", {}, danach)), nachrichten(d.zustellungen?.[wahl], frischGetestet)]
  const email = () => {
    const m = d.email, PORT = {starttls: 587, tls: 465, keine: 25}, host = text(m.host, {required: true, placeholder: "smtp.example.org"}), port = text(m.port, {inputmode: "numeric"}), nutzer = text(m.nutzer), pw = geheim(m.hat_passwort)
    const art = h("select", {onchange: () => { if (Object.values(PORT).includes(Number(port.value))) port.value = PORT[art.value] }}, [["starttls", "STARTTLS"], ["tls", "TLS"], ["keine", "Keine"]].map(([k, t]) => h("option", {value: k, selected: k === m.sicherheit}, t)))
    const von = text(m.absender, {type: "email", placeholder: "wie der Benutzer"}), an = text(m.empfaenger.join(", "), {required: true, placeholder: "name@example.org"})
    return weg("E-Mail", [block("Nachricht", zwei(feld("Empfänger", an, "Mehrere mit Komma trennen."), feld("Absender", von))), block("Postausgang (SMTP)", feld("Server", host), zwei(feld("Verschlüsselung", art), feld("Port", port)), zwei(feld("Benutzer", nutzer), feld("Passwort", pw, "Manche Anbieter verlangen ein eigenes App-Passwort.")))],
      () => ({host: host.value, port: port.value, sicherheit: art.value, nutzer: nutzer.value, passwort: pw.value || null, absender: von.value, empfaenger: an.value}), "Der Server hat die Mail angenommen. Kommt sie nicht an, schau zuerst in den Spam-Ordner. Sonst hilft das Versandprotokoll beim Mailanbieter, die Kennung steht im Ablauf.")
  }
  const signal = () => {
    const g = d.signal, url = text(g.url, {required: true, placeholder: "http://signal-api:8080"}), von = text(g.absender, {required: true, inputmode: "tel", placeholder: "+491701234567"}), an = text(g.empfaenger.join(", "), {required: true, placeholder: "+491701234567"})
    return weg("Signal", [feld("Adresse des Containers", url), zwei(feld("Nummer des Absenders", von, "Die Nummer, die im Container angemeldet ist."), feld("Empfänger", an, "Mehrere mit Komma trennen, Gruppen als group.…"))], () => ({url: url.value, absender: von.value, empfaenger: an.value}), "Der Container hat die Nachricht angenommen. Sie sollte gleich auf dem Handy erscheinen.")
  }
  const neustart = () => {
    const n = d.neustart, an = haken("Broker bei Störung neu starten", n.an, "Wenn eine Topic-Gruppe mit dieser Option verstummt oder der Broker eine Minute nicht erreichbar ist. Hilft es nicht, wartet RUSH jedes Mal länger.")
    const url = text(n.url, {placeholder: "http://192.168.1.10:5001"}), container = text(n.container, {required: true, oninput: () => setze(stack, helfer())})
    const helfer = () => `services:
  rush-neustart:
    image: ghcr.io/tedeler/rush:latest
    container_name: rush-neustart
    command: python /app/neustart.py
    restart: unless-stopped
    ports:
      - "5001:5001"
    environment:
      CONTAINER: ${container.value.trim()}
      SCHLUESSEL: ${n.schluessel}
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
`
    const stack = h("pre", {}, helfer())
    return formular("neustart", [an, zwei(feld("Name des Broker-Containers", container), feld("Adresse des Helfers", url)),
      h("details", {open: !n.url}, h("summary", {}, "Helfer auf dem Host des Brokers einrichten"), h("p", {class: "hilfe", style: "margin:10px 0"}, "Dort als neuen Stack starten. Der Helfer kann nur diesen einen Container neu starten und nur mit diesem Schlüssel."), h("div", {class: "kasten"}, stack, h("div", {}, knopf("Kopieren", () => kopiere(helfer())))))],
      () => ({an: an.eingabe.checked, url: url.value, container: container.value}), "Prüfen und speichern", () => an.eingabe.checked ? "Helfer gefunden, Neustart eingerichtet" : "Gespeichert", {test: "neustart"})
  }
  const ki = () => {
    const k = d.ki, token = geheim(k.hat_token), modell = h("select", {}, Object.entries(k.modelle).map(([w, t]) => h("option", {value: w, selected: w === k.modell}, t)))
    if (!k.hat_token) token.required = true
    return [formular("ki", [feld("Schlüssel (API-Key)", token, "In der Claude Console unter API Keys anlegen. Er bleibt auf diesem Server und erscheint nie im Browser."), feld("Modell", modell, "Opus antwortet am besten, Sonnet kostet etwa die Hälfte.")],
      () => ({token: token.value || null, modell: modell.value}), "Prüfen und speichern", "KI-Hilfe eingerichtet", {test: "ki", neben: k.hat_token && trenne("KI-Hilfe ausschalten?", "Der Schlüssel wird hier gelöscht. In der Claude Console bleibt er bestehen, bis du ihn dort entfernst.", "ki", {token: "", modell: k.modell})}),
    h("div", {class: "einst-mehr"}, h("h2", {}, "Was hinausgeht"), h("p", {class: "leise"}, "Nur deine Frage und das offene Skript mit seinem Test. Texte, Topics, eigene Namen und Kommentare ersetzt RUSH vorher durch Platzhalter wie teil1 und setzt sie in der Antwort wieder ein. Messwerte, Adressen und Zugangsdaten gehen nie hinaus. Vor jedem Senden siehst du den ganzen Text."),
      h("p", {class: "leise"}, "Anthropic rechnet jede Anfrage über deinen Schlüssel ab und bewahrt sie bis zu 30 Tage auf."))]
  }
  const ausfall = () => {
    const wege = ["email", "signal"].filter(k => d[k].an), wert = x => JSON.stringify(String(x))
    if (!wege.length) return h("p", {}, "Dafür zuerst ", h("a", {href: "#einstellungen/email"}, "E-Mail"), " oder ", h("a", {href: "#einstellungen/signal"}, "Signal"), " einrichten.")
    const FELDER = {email: ["host", "port", "sicherheit", "nutzer", "passwort", "absender", "empfaenger"], signal: ["url", "absender", "empfaenger"]}
    const inhalt = (k, f) => f === "passwort" ? d.email.hat_passwort ? "HIER DAS PASSWORT EINTRAGEN" : "" : [d[k][f]].flat().join(", ")
    const stack = `services:
  rush-ausfall:
    image: ghcr.io/tedeler/rush:latest
    pull_policy: always
    container_name: rush-ausfall
    command: python /app/ausfall.py
    restart: unless-stopped
    init: true
    user: "1000:1000"
    environment:
      TZ: Europe/Berlin
      RUSH_URL: ${wert(location.origin)}
      NACH: 300               # Sekunden ohne Antwort
      PRAEFIX: ${wert(d.benachrichtigung.praefix)}
${wege.flatMap(k => FELDER[k].map(f => `      ${k.toUpperCase()}_${f.toUpperCase()}: ${wert(inhalt(k, f))}\n`)).join("")}`
    return h("div", {class: "formular"},
      h("p", {}, "Am besten auf einem anderen Docker-Host als RUSH als neuen Stack starten. Auf demselben Host bemerkt er nur einen Ausfall von RUSH, nicht den des ganzen Hosts. Fällt der Strom oder das Internet aus, kommt in keinem Fall etwas an."),
      d.email.an && d.email.hat_passwort && h("p", {}, "Das Passwort des Mailkontos steht nicht darin. Trage es im Stack selbst ein."),
      d.signal.an && h("p", {}, "Der Signal-Container muss von dort aus erreichbar sein, sonst die Zeilen mit SIGNAL weglassen."),
      h("div", {class: "kasten"}, h("pre", {}, stack), h("div", {}, knopf("Kopieren", () => kopiere(stack)))),
      h("p", {class: "leise"}, "Beim Start schickt der Wächter eine Nachricht. Kommt sie nicht an, steht der Grund im Protokoll des Containers."))
  }
  const update = () => {
    const an = haken("Neue Versionen automatisch übernehmen", d.update.an, "Nur nach bestandenen Tests. Startet eine neue Version nicht, läuft von selbst wieder die vorige.")
    const minuten = h("select", {}, [1, 5, 15, 60, 360, 1440].map(n => h("option", {value: n, selected: n === d.update.minuten}, takt(n))))
    return formular("update", [an, feld("Nach Neuem sehen", minuten)], () => ({an: an.eingabe.checked, minuten: Number(minuten.value)}), "Speichern", "Gespeichert")
  }
  const feiertage = () => {
    const f = d.feiertage, land = h("select", {}, [["", "Nur bundesweite Feiertage"], ...Object.entries(f.laender)].map(([k, t]) => h("option", {value: k, selected: k === f.land}, t)))
    const tag = new Intl.DateTimeFormat("de-DE", {weekday: "short", day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC"})
    return [formular("feiertage", [feld("Bundesland", land, "In Bayern, Sachsen und Thüringen haben manche Gemeinden einen Feiertag mehr. Wähle dort, was für deinen Ort gilt.")], () => ({land: land.value}), "Speichern", "Gespeichert"),
      h("div", {class: "einst-mehr"}, h("h2", {}, "Die nächsten Feiertage"), h("ul", {class: "liste"}, f.naechste.map(x => h("li", {}, h("span", {class: "haupt-text"}, h("b", {}, x.name), h("span", {}, tag.format(new Date(x.tag))))))))]
  }
  const passwort = () => {
    const alt = h("input", {type: "password", autocomplete: "current-password", required: true}), neu = h("input", {type: "password", autocomplete: "new-password", required: true, minlength: 8})
    return formular("passwort", [feld("Bisheriges Passwort", alt), feld("Neues Passwort", neu, "Mindestens 8 Zeichen")], () => ({alt: alt.value, neu: neu.value}), "Passwort ändern", "Passwort geändert, andere Geräte sind abgemeldet")
  }
  const sichern = "Hier werden deine Skripte gesichert. Lege dort ein leeres, privates Repository an und trage es hier ein. Du kannst GitHub, Gitea oder beide verbinden, beide bleiben auf gleichem Stand."
  const SEITEN = {
    mqtt: [mqtt, "Von diesem Broker liest RUSH alle Topics, und dorthin senden deine Skripte."],
    influx: [influx, "Für Skripte, die Messwerte aufzeichnen. Die Vorlage „Steckdosen nach InfluxDB“ ist ein fertiges Beispiel."],
    "influx-neu": [influx, "Ein zusätzliches Ziel, das Skripte mit seinem Namen ansprechen."],
    github: [() => git("GitHub", "https://github.com/name/skripte", "In GitHub unter Settings, Developer settings, Fine-grained tokens. Nur dieses Repository auswählen und bei Contents „Read and write“ erlauben."), sichern],
    gitea: [() => git("Gitea", "https://gitea.example.org/name/skripte", "In Gitea unter Einstellungen, Anwendungen. Bei repository „Lesen und Schreiben“ erlauben."), sichern],
    ki: [ki, "Beantwortet Fragen zu einem Skript und schlägt Änderungen vor. Ohne Schlüssel bleibt sie aus."],
    meldungen: [meldungen, "Fehler und Ausfälle meldet RUSH sofort, alles andere sammelt der Tagesbericht. Sind E-Mail und Signal an, gehen Nachrichten über beide."],
    email: [email, "RUSH schickt Meldungen über dein Mailkonto. Gespeichert wird erst, wenn eine Testnachricht hinausging."],
    signal: [signal, ["Braucht einen eigenen Container mit ", h("a", {href: "https://github.com/bbernhard/signal-cli-rest-api", target: "_blank", rel: "noreferrer"}, "signal-cli-rest-api"), " im selben Docker-Netz. Gespeichert wird erst, wenn eine Testnachricht hinausging."]],
    ausfall: [ausfall, "Steht RUSH selbst still, kann es nichts mehr melden. Das übernimmt ein kleiner Container, der alle 30 Sekunden nachsieht und sich nach fünf Minuten ohne Antwort meldet."],
    neustart: [neustart, "RUSH kann den Container des Brokers über einen kleinen Helfer neu starten."],
    hosts: [() => hostHelfer(d.mqtt, status().hosts, kopiere), "Ein kleiner Helfer je Docker-Host schickt Prozessor, Arbeitsspeicher, Festplatten und den Zustand der Container an RUSH."],
    update: [update, "Woher neue Versionen kommen und was zuletzt lief, steht unter Versionen."],
    feiertage: [feiertage, "Danach richten sich Zeitpläne wie self.taeglich(\"06:30\", …, nur=\"arbeitstag\") und die Bedingung „Tag“ im Baukasten. Beim Speichern starten die Skripte neu, wenn sich das Bundesland ändert."],
    passwort: [passwort, "Nach dem Ändern sind alle anderen Geräte abgemeldet."]}

  const [baue, erklaerung] = SEITEN[wahl]
  const zustand = bereich(() => [punkt().zustand, punkt().fehler], () => { const p = punkt(); return p.zustand && h("div", {class: "einst-zustand"}, marke(...p.zustand), p.fehler && h("p", {class: "leise klein"}, p.fehler)) })
  const spalte = bereich(() => gruppen(d, status()), () => gruppen(d, status()).map(g => [h("h2", {}, g.titel), h("ul", {}, g.punkte.map(p => h("li", {}, h("a", {href: "#einstellungen/" + p.pfad, "aria-current": (p.pfad === pfad || neuesZiel && p.pfad === "influx") && "page"}, p.titel, p.zustand && h("span", {class: "z " + p.zustand[0], title: p.zustand[1]}, bild(p.zustand[0])))))) ]))
  setze(e, h("div", {class: "einst"}, h("nav", {class: "einst-spalte", "aria-label": "Einstellungen"}, spalte),
    h("div", {class: "einst-seite"}, h("a", {class: "zurueck", href: "#einstellungen"}, bild("zurueck"), "Alle Einstellungen"), h("h1", {}, punkt().titel), h("p", {class: "leise"}, erklaerung), zustand, baue())))
  if (frischGetestet) e.querySelector(".einst-ergebnis, .einst-test[open]")?.scrollIntoView({block: "center"})
  sperre(() => !geaendert || confirm("Die Änderungen sind noch nicht gespeichert. Trotzdem verlassen?"))
  s.neu = () => { zustand.neu(); spalte.neu() }
}
