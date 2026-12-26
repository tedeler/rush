/** Der Editor für Skripte, Tests und Tabellen. Die Hilfe beim Schreiben steht in code.js. */
import {EditorView, EditorState, HighlightStyle, acceptCompletion, basicSetup, indentUnit, indentWithTab, keymap, python, syntaxHighlighting, tags as t, yaml} from "./codemirror.js"
import {codehilfe} from "./code.js"

const FARBEN = HighlightStyle.define([
  {tag: [t.keyword, t.operatorKeyword, t.controlKeyword], color: "var(--code-wort)", fontWeight: "600"},
  {tag: [t.string, t.special(t.string)], color: "var(--code-text)"},
  {tag: [t.comment], color: "var(--leise)", fontStyle: "italic"},
  {tag: [t.number, t.bool, t.null], color: "var(--code-zahl)"},
  {tag: [t.definition(t.variableName), t.function(t.variableName), t.className, t.propertyName], color: "var(--code-name)"}])
const DEUTSCH = {
  Find: "Suchen", Replace: "Ersetzen", next: "weiter", previous: "zurück", all: "alle", "match case": "Groß/klein", replace: "ersetzen", "replace all": "alle ersetzen", close: "schließen", "by word": "ganzes Wort", regexp: "Regex",
  Completions: "Vorschläge", Diagnostics: "Hinweise", "No diagnostics": "Keine Hinweise"}

/** pfad: Damit gibt es Vorschläge, Parameter und Fehler zu diesem Skript oder Test. */
export function editor({eltern, inhalt, sprache, pfad, beiAenderung, beiSpeichern, nurLesen}) {
  const ansicht = new EditorView({parent: eltern, state: EditorState.create({doc: inhalt, extensions: [
    keymap.of([{key: "Mod-s", preventDefault: true, run: () => { beiSpeichern?.(); return true }}, {key: "Tab", run: acceptCompletion}]),
    basicSetup, keymap.of([indentWithTab]), indentUnit.of("    "),
    sprache === "yaml" ? yaml() : python(), syntaxHighlighting(FARBEN),
    pfad && !nurLesen ? codehilfe(pfad) : [],
    EditorState.readOnly.of(!!nurLesen), EditorState.phrases.of(DEUTSCH),
    EditorView.contentAttributes.of({"aria-label": "Quelltext"}),
    EditorView.updateListener.of(u => u.docChanged && beiAenderung?.(u.state.doc.toString()))]})})
  return {
    wert: () => ansicht.state.doc.toString(),
    setze: text => ansicht.dispatch({changes: {from: 0, to: ansicht.state.doc.length, insert: text}}),
    zeile(nr) {
      const zeile = ansicht.state.doc.line(Math.min(Math.max(1, nr), ansicht.state.doc.lines))
      ansicht.dispatch({selection: {anchor: zeile.from}, scrollIntoView: true}); ansicht.focus()
    },
    weg: () => ansicht.destroy()}
}
