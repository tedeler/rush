"""Der Tagesbericht als gestaltete E-Mail.

Mailprogramme können weniger als ein Browser: Tabellen statt Flexbox, Farben direkt am Element, keine Bilder und keine
Schrift aus dem Netz. Der Stilblock im Kopf ist nur eine Zugabe für dunkle Darstellung und schmale Bildschirme.
Alle Texte stammen aus Protokoll und Geräten und kommen deshalb nur über escape() hinein.
"""
import re
from html import escape
from typing import NamedTuple

TINTE, LEISE, LINIE, LEISTE = "#10272b", "#526a6d", "#d3dfdd", "#0e3b43"
RAND = f"border-top:1px solid {LINIE};padding:9px"
GUT, ACHTUNG, SCHLECHT = "#0b6b57", "#8a5300", "#b3261e"
# {Ton: (Farbe, Fläche)}
TOENE = {"gut": (GUT, "#e4f2ee"), "achtung": (ACHTUNG, "#fdf1dc"), "schlecht": (SCHLECHT, "#fbe9e7")}
ZEICHEN = {"gut": ("✓", GUT, "gut"), "schlecht": ("!", SCHLECHT, "schlecht"), "unklar": ("–", LEISE, "leise")}
HOECHSTENS = 25          # Zeilen je Liste. Gmail schneidet Mails über 102 KB ab.

STIL = """
:root{color-scheme:light dark;supported-color-schemes:light dark}
@media (max-width:480px){
.aussen{padding:0!important}.karte{border-radius:0!important}
.innen{padding-left:18px!important;padding-right:18px!important}.name{width:105px!important}}
@media (prefers-color-scheme:dark){
.aussen{background:#071113!important}.karte{background:#0b1719!important}.karte,.karte a.titel{color:#e8f0ef!important}
.leise{color:#9db3b4!important}.linie{border-color:#24434a!important}
.gut{color:#5fd0b1!important}.achtung{color:#f3bd63!important}.schlecht{color:#ff9d94!important}
.feld-gut{background:#0f2c27!important}.feld-achtung{background:#33240a!important}.feld-schlecht{background:#3a1613!important}}
"""


class Punkt(NamedTuple):
    """Eine Zeile unter „Zustand“"""
    name: str
    text: str
    zustand: str         # gut, schlecht oder unklar wie in lage.py


class Zeile(NamedTuple):
    """Ein Eintrag in einer Liste, rechts steht eine kurze Angabe"""
    titel: str
    text: str = ""
    rechts: str = ""
    ziel: str = ""       # Adresse, zu der der Titel führt


def _abschnitt(titel: str, inhalt: str) -> str:
    return (f'<tr><td class="innen" style="padding:26px 32px 0"><h2 style="margin:0 0 6px;font-size:17px;line-height:24px">{titel}</h2>'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{inhalt}</table></td></tr>')


def _zustand(punkte: list[Punkt]) -> str:
    teile = []
    for p in punkte:
        zeichen, farbe, klasse = ZEICHEN[p.zustand]
        wert = f' class="schlecht" style="color:{SCHLECHT};font-weight:600"' if p.zustand == "schlecht" else ""
        teile.append(
            f'<tr valign="top"><td class="linie {klasse}" width="24" style="{RAND} 0;color:{farbe};'
            f'font-weight:700">{zeichen}</td><td class="linie leise name" width="150" style="{RAND} 12px 9px 0;'
            f'color:{LEISE}">{escape(p.name)}</td><td class="linie" style="{RAND} 0;'
            f'word-break:break-word"><span{wert}>{escape(p.text)}</span></td></tr>')
    return "".join(teile)


def _liste(zeilen: list[Zeile]) -> str:
    teile = []
    for z in zeilen[:HOECHSTENS]:
        titel = escape(z.titel)
        if z.ziel:
            titel = f'<a class="titel" href="{escape(z.ziel)}" style="color:{TINTE}">{titel}</a>'
        text = f'<div class="leise" style="color:{LEISE};font-size:13px">{escape(z.text)}</div>' if z.text else ""
        teile.append(f'<tr valign="top"><td class="linie" style="{RAND} 12px 9px 0;word-break:break-word">'
                     f'{titel}{text}</td><td class="linie leise" align="right" style="{RAND} 0;'
                     f'color:{LEISE};font-size:13px;white-space:nowrap">{escape(z.rechts)}</td></tr>')
    if len(zeilen) > HOECHSTENS:
        teile.append(f'<tr><td class="linie leise" colspan="2" style="{RAND} 0;color:{LEISE}">'
                     f'und {len(zeilen) - HOECHSTENS} weitere, siehe Protokoll</td></tr>')
    return "".join(teile)


def _probleme(zeilen: list[Zeile]) -> str:
    farbe, flaeche = TOENE["schlecht"]
    teile = []
    for z in zeilen[:HOECHSTENS]:
        titel = escape(z.titel)
        if z.ziel:
            titel = f'<a class="schlecht" href="{escape(z.ziel)}" style="color:{farbe}">{titel}</a>'
        text = f'<div style="padding-top:2px">{escape(z.text)}</div>' if z.text else ""
        seit = f'<div class="leise" style="color:{LEISE};font-size:13px;padding-top:2px">{escape(z.rechts)}</div>' if z.rechts else ""
        teile.append(f'<tr><td style="padding:4px 0"><table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
                     f'<td class="feld-schlecht" bgcolor="{flaeche}" style="background:{flaeche};border-radius:8px;padding:12px 16px;'
                     f'word-break:break-word"><b class="schlecht" style="color:{farbe}">{titel}</b>{text}{seit}'
                     '</td></tr></table></td></tr>')
    if len(zeilen) > HOECHSTENS:
        teile.append(f'<tr><td class="leise" style="padding:4px 0;color:{LEISE}">und {len(zeilen) - HOECHSTENS} weitere</td></tr>')
    return "".join(teile)


def gestalte(ueberschrift: str, ton: str, zeitraum: str, probleme: list[Zeile], zustand: list[Punkt],
             listen: list[tuple[str, list[Zeile]]], adresse: str) -> str:
    """Die ganze Mail als HTML. ton: gut, achtung oder schlecht, listen: (Titel, Zeilen), leere fallen weg"""
    farbe, flaeche = TOENE[ton]
    kopf = re.sub(r"(\d) ", r"\1&nbsp;", escape(ueberschrift))      # „2 Warnungen“ nie am Zeilenende trennen
    teile = [_abschnitt("Das braucht Aufmerksamkeit", _probleme(probleme)) if probleme else "",
             _abschnitt("Zustand", _zustand(zustand)),
             *(_abschnitt(escape(titel), _liste(zeilen)) for titel, zeilen in listen if zeilen)]
    if adresse:
        teile.append('<tr><td class="innen" style="padding:28px 32px 0"><table role="presentation" cellpadding="0" cellspacing="0"><tr>'
                     f'<td bgcolor="{LEISTE}" style="background:{LEISTE};border-radius:8px"><a href="{escape(adresse)}" '
                     'style="display:inline-block;padding:11px 20px;color:#ffffff;text-decoration:none;'
                     'font-weight:600">RUSH öffnen</a></td></tr></table></td></tr>')
    return f"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark"><title>Tagesbericht</title><style>{STIL}</style></head>
<body style="margin:0;padding:0">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
<td class="aussen" align="center" bgcolor="#eef3f2" style="background:#eef3f2;padding:24px 12px">
<table role="presentation" class="karte" width="100%" cellpadding="0" cellspacing="0" bgcolor="#ffffff" style="max-width:600px;\
background:#ffffff;border-radius:12px;overflow:hidden;color:{TINTE};text-align:left;font:15px/22px Figtree,-apple-system,'Segoe UI',\
Roboto,Helvetica,Arial,sans-serif">
<tr><td class="innen" bgcolor="{LEISTE}" style="background:{LEISTE};padding:16px 32px;color:#ffffff"><b style="font-size:17px">RUSH</b>\
<span style="color:#a5c3c4">&nbsp; Tagesbericht</span></td></tr>
<tr><td class="innen feld-{ton}" bgcolor="{flaeche}" style="background:{flaeche};padding:22px 32px">\
<h1 class="{ton}" style="margin:0;font-size:26px;line-height:32px;color:{farbe}">{kopf}</h1>\
<div class="leise" style="color:{LEISE};padding-top:4px">{escape(zeitraum)}</div></td></tr>
{"\n".join(filter(None, teile))}
<tr><td style="padding:16px;font-size:16px;line-height:16px">&nbsp;</td></tr>
</table></td></tr></table></body></html>
"""
