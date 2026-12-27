/** Hosts und ihre Container auf der Seite „Überwachung“ und der Stack für den Helfer in den Einstellungen. */
import {h, setze, marke, knopf, feld, frage, api, hinweis, fertig, mache, mehrzahl, vor} from "./basis.js"

const zahl = n => n.toLocaleString("de-DE", {maximumFractionDigits: 1})
const groesse = gb => gb >= 1000 ? `${zahl(gb / 1024)} TB` : `${zahl(gb)} GB`
const MARKE = {ok: ["gut", "OK"], warnung: ["achtung", "Warnung"], "gestört": ["schlecht", "Gestört"], unbekannt: ["ruhig", "Noch keine Meldung"]}
/** Der Host selbst ist so schlecht dran wie das Schlimmste auf ihm. */
export const hostStufe = x => x.zustand !== "ok" ? x.zustand : x.stoerungen.some(s => s.stufe === "gestört") ? "gestört" : x.stoerungen.length ? "warnung" : "ok"

const ZUSTAND = {running: "läuft", exited: "aus", created: "nie gestartet", paused: "angehalten", restarting: "startet neu", dead: "defekt", removing: "wird gelöscht"}
function containerZeile(name, c, x, danach) {
  const s = x.stoerungen.find(s => s.teil === "container/" + name), ohne = x.ohne.includes(name), laeuft = c.zustand === "running"
  const text = [c.stack && c.stack !== name && `Stack ${c.stack}`, s ? s.grund : ZUSTAND[c.zustand] || c.zustand, c.seit && `seit ${new Date(c.seit * 1000).toLocaleString("de-DE", {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"})}`, c.neustarts > 0 && mehrzahl(c.neustarts, "Neustart", "Neustarts")]
  return h("li", {}, h("div", {class: "haupt-text"}, h("b", {}, name), h("span", {}, text.filter(Boolean).join(", "))),
    ohne ? marke("ruhig", "Ohne Alarm") : s ? marke("schlecht", "Gestört") : laeuft ? marke("gut", c.gesund === "healthy" ? "Gesund" : "Läuft") : marke("ruhig", "Aus"),
    knopf(ohne ? "Überwachen" : "Kein Alarm", ev => mache(ev, async () => {
      const liste = ohne ? x.ohne.filter(n => n !== name) : [...x.ohne, name]
      if (fertig(await api("tabellen/hosts", {eintrag: liste.length ? {name: x.name, ohne: liste} : null, ...(x.ohne.length ? {alt: x.name} : {})}), ohne ? `${name} wird wieder überwacht` : `${name} gibt keinen Alarm mehr`)) await danach()
    }), {art: "blass", titel: ohne ? null : "Für Container, die auch einmal aus sein dürfen"}))
}
function messwert(x, teil, name, prozent, mehr) {
  const s = x.stoerungen.find(s => s.teil === teil)
  return prozent != null && h("div", {class: "messwert " + (s ? s.stufe === "warnung" ? "knapp" : "voll" : "")}, h("span", {}, name), h("progress", {max: 100, value: prozent, "aria-label": name}), h("span", {}, `${zahl(prozent)} %`), h("small", {}, mehr))
}

/** offen: Namen der Hosts, deren Container aufgeklappt sind, zusatz: was in der Kopfzeile eines Hosts noch steht */
export function hostListe(hosts, offen, danach, zusatz) {
  if (!hosts.length) return h("div", {class: "leer"}, h("p", {}, "Festplatte, Arbeitsspeicher, Prozessor und Container eines Docker-Hosts schickt ein kleiner Helfer."), h("a", {class: "knopf", href: "#einstellungen/hosts"}, "Helfer einrichten"))
  return h("div", {class: "hosts"}, hosts.map(x => {
    const container = Object.entries(x.container || {}), schlecht = n => x.stoerungen.some(s => s.teil === "container/" + n), laufen = container.filter(([, c]) => c.zustand === "running").length
    container.sort(([a], [b]) => schlecht(b) - schlecht(a) || a.localeCompare(b))
    const docker = x.stoerungen.find(s => s.teil === "docker")
    return h("article", {class: "host"},
      h("div", {class: "reihe"}, h("h3", {}, x.name), marke(...MARKE[hostStufe(x)]),
        x.zustand === "gestört" && h("span", {class: "leise klein"}, x.zeit ? `Letzte Werte ${vor(x.zeit)}` : "Der Helfer meldet sich nicht"),
        x.zustand === "gestört" && knopf("Entfernen", () => frage(`${x.name} entfernen?`, "RUSH vergisst den Host. Läuft der Helfer dort noch, erscheint er von selbst wieder.", "Entfernen", async () => { await api("hosts/entfernen", {host: x.name}); hinweis("Entfernt"); await danach() }), {art: "blass gefahr"}), zusatz(x)),
      h("div", {class: "messwerte"}, messwert(x, "cpu", "Prozessor", x.cpu), x.ram && messwert(x, "ram", "Arbeitsspeicher", x.ram.prozent, `von ${groesse(x.ram.gb)}`),
        Object.entries(x.platten || {}).map(([n, p]) => messwert(x, "platte/" + n, `Festplatte ${n}`, p.prozent, `${groesse(p.frei_gb)} frei`))),
      docker && h("p", {class: "klein", style: "color:var(--schlecht)"}, docker.grund || "Docker antwortet nicht"),
      container.length > 0 && h("details", {open: offen.has(x.name), ontoggle: ev => ev.target.open ? offen.add(x.name) : offen.delete(x.name)},
        h("summary", {}, `${laufen} von ${mehrzahl(container.length, "Container läuft", "Containern laufen")}`, container.some(([n]) => schlecht(n)) && `, gestört: ${container.filter(([n]) => schlecht(n)).map(([n]) => n).join(", ")}`),
        h("ul", {class: "liste"}, container.map(([n, c]) => containerZeile(n, c, x, danach)))))
  }))
}

/** Einstellungen, Hosts und Container: der fertige Stack */
export function hostHelfer(mqtt, hosts, kopiere) {
  const wert = x => JSON.stringify(String(x)), name = h("input", {value: "", placeholder: "docker1", pattern: "[\\p{L}\\p{N}_\\-]+", autocomplete: "off", spellcheck: "false", oninput: () => setze(stack, text())})
  const text = () => `services:
  rush-host:
    image: ghcr.io/tedeler/rush:latest
    pull_policy: always
    container_name: rush-host
    command: python /app/host.py
    restart: unless-stopped
    init: true
    read_only: true
    cap_drop: [ALL]
    environment:
      HOST: ${wert(name.value.trim() || "docker1")}
      MQTT_HOST: ${wert(mqtt.host)}
      MQTT_PORT: ${mqtt.port}
      MQTT_TLS: ${wert(!mqtt.tls ? "nein" : mqtt.ungeprueft ? "ungeprueft" : "ja")}
${mqtt.nutzer ? `      MQTT_NUTZER: ${wert(mqtt.nutzer)}\n      MQTT_PASSWORT: "HIER DAS PASSWORT EINTRAGEN"\n` : ""}    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - /proc/stat:/host/stat:ro
      - /proc/meminfo:/host/meminfo:ro
      - /etc/hostname:/platten/System:ro
      # Weitere Festplatte: ein Ordner davon, dahinter ihr Name
      # - /mnt/daten:/platten/Daten:ro
`
  const stack = h("pre", {}, text())
  if (!mqtt.host) return h("p", {}, "Dafür zuerst den ", h("a", {href: "#einstellungen/mqtt"}, "MQTT-Broker"), " einrichten.")
  return h("div", {class: "formular"},
    hosts.length > 0 && h("p", {}, `Eingerichtet: ${hosts.map(x => x.name).join(", ")}. Mehr dazu unter `, h("a", {href: "#ueberwachung"}, "Überwachung"), "."),
    feld("Name des Hosts", name, "Unter diesem Namen erscheint er in RUSH. Für jeden Host ein eigener."),
    h("p", {}, "Auf jedem Docker-Host, auch auf dem von RUSH, als neuen Stack starten. Der Host erscheint danach von selbst unter „Überwachung“."),
    mqtt.nutzer && h("p", {}, "Das Passwort für den Broker steht nicht darin. Trage es im Stack selbst ein."),
    h("div", {class: "kasten"}, stack, h("div", {}, knopf("Kopieren", () => kopiere(text())))),
    h("p", {class: "leise"}, "Der Helfer fragt Docker nur ab, öffnet keinen Port und nimmt keine Befehle an. Umgebungsvariablen der Container sendet er nie. Der Zugang zu Docker selbst ließe aber mehr zu, deshalb gehört er nur auf eigene Hosts."),
    h("p", {class: "leise"}, "Gewarnt wird bei Festplatten über 85 %, beim Arbeitsspeicher über 90 % und wenn der Prozessor 15 Minuten ausgelastet ist. Sofort als Nachricht kommen Festplatten über 95 %, Arbeitsspeicher über 97 %, ein Host ohne Werte seit 3 Minuten und Container, die fünf Minuten aus sind, ständig neu starten oder ihre eigene Prüfung nicht bestehen."))
}
