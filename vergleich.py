"""Beiträge mit mehreren Autos: meist Duelle zu zweit, ab und zu drei oder vier zu einem Thema.
Hier entstehen Auswahl, Sprüche und Bilder. Vorschlagen, Posten und Prüfen macht bot.py.
"""
import html, re
from datetime import date
from itertools import combinations
from stile import aussen, de, doppelbild, einzelbild, fuss, h1, lack, logo, nummer, seite_bauen

SPERRE = 60          # so viele Tage kommt dieselbe Zusammenstellung nicht noch einmal
GRENZEN = (10000, 15000, 20000, 25000, 30000)
KLASSEN = [("OFFROAD", "SUV", "SUVs"), ("ESTATECAR", "Kombi", "Kombis"), ("VAN", "Van", "Vans"), ("LIMOUSINE", "Kompakter", "Kompakte")]
TOENE = [(r"schwarz|black", "Schwarz", "#111"), (r"weiß|weiss|white", "Weiß", "#e9eaec"), (r"silber|silver", "Silber", "#7d848b"),
         (r"grau|gr[ae]y", "Grau", "#4a5058")]
HINWEIS = "² Beispiele im Beitragstext. <b>Achtung! Kreditaufnahme kostet Geld.</b>"

# Je Anlass: (Überschrift im Bild, erster Satz im Beitragstext). {n} = Anzahl, {x} = Preisgrenze, {k} = Klasse, {a}/{b} = Autos
SPRUECHE = {
    "gleich": [("Gleiches Modell.|Welcher wird’s?", "👯 Zweimal {a}, aber welcher wird’s? Schreib es in die Kommentare."),
               ("Zwillinge.|Fast.", "👯 Zwillinge, fast: zweimal {a}. Welchen nimmst du?")],
    "klasse": [("Du hast|die Wahl.", "🤔 {a} oder {b}? Du hast die Wahl, schreib sie in die Kommentare."),
               ("Einer muss|es werden.", "🤔 Einer muss es werden: {a} oder {b}?"),
               ("Welcher steht|vor deiner Tür?", "🏡 Welcher steht bald vor deiner Tür: {a} oder {b}?")],
    "form": [("{ka}|oder {kb}?", "🤔 {ka} oder {kb}? {a} gegen {b}, was passt besser zu dir?"),
             ("Kopf oder Bauch?|Entscheide du.", "🤔 Kopf oder Bauch: {a} oder {b}?")],
    "preis": [("Fast gleicher Preis.|Welcher?", "💶 Fast gleicher Preis, ganz anderes Auto: {a} oder {b}?"),
              ("Gleiches Geld.|Anderes Auto.", "💶 Gleiches Geld, anderes Auto: {a} oder {b}?")],
    "unter": [("{n} unter {x} €|Welchen nimmst du?", "💶 {n} Autos unter {x} €. Welchen nimmst du?"),
              ("Unter {x} €.|Du hast die Wahl.", "💶 Alle unter {x} €, du hast die Wahl. Welcher wird es?")],
    "gruppe": [("{n} {k}.|Welcher ist deiner?", "🙋 {n} {k}, eine Entscheidung. Welcher ist deiner?"),
               ("Nur einer darf mit.|Welcher wird es?", "🙋 {n} {k}, aber nur einer darf mit. Welcher?")],
}
DUELLE = ("gleich", "klasse", "form", "preis")
NAMEN = {"duell": "Duell", "karten": "Karten", "liste": "Liste"}


# ---------- Auswahl ----------
def modell(v):
    return f"{v['manufacturerName']} {v['modelName']}"


def klasse(v):
    art = " ".join(v.get("categories") or [])
    return next(((ein, viele) for muster, ein, viele in KLASSEN if muster in art), None)


def ton(v):
    """(Farbname, Farbwert), auch für Schwarz, Weiß und Grau."""
    name = (v.get("exteriorColorName") or "").lower()
    return lack(v) or next(((wort, wert) for muster, wort, wert in TOENE if re.search(muster, name)), None)


def paar(a, b):
    """(Anlass, wie gut das Duell ist) oder None."""
    abstand = abs(a["price"] - b["price"]) / max(a["price"], b["price"])
    ka, kb = klasse(a), klasse(b)
    bunt = .4 if ton(a) and ton(b) and ton(a) != ton(b) else 0
    if modell(a) == modell(b):
        # Zwei fast gleiche Autos sind kein Duell
        km = sorted((a.get("mileage", 0) + 1000, b.get("mileage", 0) + 1000))
        return ("gleich", .8 + bunt) if abstand < .35 and (bunt or km[1] / km[0] > 1.5) else None
    if ka and ka == kb and abstand <= .25:
        return "klasse", 1.4 - abstand * 2 + bunt
    if ka and kb and {ka[0], kb[0]} == {"SUV", "Kombi"} and abstand <= .2:
        return "form", 1.3 - abstand * 2 + bunt
    if abstand <= .06:
        return "preis", .9 + bunt
    return None


def verschieden(autos, hoechstens=4):
    """Von jedem Modell nur ein Auto, damit eine Gruppe nicht aus Drillingen besteht."""
    je_modell = {}
    for v in autos:
        je_modell.setdefault(modell(v), v)
    return list(je_modell.values())[:hoechstens]


def kandidaten(autos, verlauf, gesperrt=(), heute=None):
    """Alle möglichen Vergleiche, der beste zuerst: [{"art", "autos", "x", "k"}].
    verlauf = [{"nrn", "art", "tag"}] der letzten Vergleiche. Nach zwei Duellen darf eine größere Gruppe kommen."""
    heute = heute or date.today()
    alt = [(set(e["nrn"]), (heute - date.fromisoformat(e["tag"])).days) for e in verlauf]
    neu_zuerst = sorted(autos, key=lambda v: v.get("vehicleCreatedAt") or "", reverse=True)
    liste = []
    for a, b in combinations(neu_zuerst, 2):
        if p := paar(a, b):
            liste.append((p[1], {"art": p[0], "autos": sorted((a, b), key=lambda v: v["price"])}))
    gruppen = []
    for x in GRENZEN:
        gruppen.append(("unter", [v for v in neu_zuerst if x * .7 < v["price"] < x], {"x": de(x)}))
    for _, ein, viele in KLASSEN:
        gruppen.append(("gruppe", [v for v in neu_zuerst if (klasse(v) or [None])[0] == ein], {"k": viele}))
    letzte = [e["art"] in DUELLE for e in verlauf[-2:]]
    for art, passende, dazu in gruppen:
        # Wer zuletzt schon dabei war, kommt nach hinten
        passende.sort(key=lambda v: sum(v["internalNumber"] in nrn and tage < 30 for nrn, tage in alt))
        gewaehlt = verschieden(passende)
        if len(gewaehlt) >= 3:
            liste.append((2.6 if letzte == [True, True] else .3, {"art": art, "autos": sorted(gewaehlt, key=lambda v: v["price"]), **dazu}))
    ergebnis = []
    for wert, k in liste:
        nrn = {v["internalNumber"] for v in k["autos"]}
        if name(k) in gesperrt or any(nrn == n and tage < SPERRE for n, tage in alt):
            continue
        for n, tage in alt:
            wert *= .55 ** len(nrn & n) if tage < 14 else .85 ** len(nrn & n) if tage < 30 else 1
        if verlauf and verlauf[-1]["art"] == k["art"]:
            wert *= .7
        ergebnis.append((wert, name(k), k))
    return [k for _, _, k in sorted(ergebnis, key=lambda e: (-e[0], e[1]))]


def name(k):
    """Nummer des Beitrags, zum Beispiel „S.20990 + S.21035“."""
    return " + ".join(v["internalNumber"] for v in k["autos"])


# ---------- Texte ----------
def spruch(k, runde):
    """(Überschrift, erster Satz im Beitragstext)"""
    autos, saetze = k["autos"], SPRUECHE[k["art"]]
    a, b = autos[0], autos[1]
    werte = dict(n=len(autos), x=k.get("x", ""), k=k.get("k", ""), a=modell(a), b=modell(b),
                 ka=(klasse(a) or ["Der eine"])[0], kb=(klasse(b) or ["der andere"])[0])
    return tuple(t.format(**werte) for t in saetze[(sum(map(nummer, autos)) + runde) % len(saetze)])


def teams(autos, runde=0):
    """[(Name, Farbwert)] für ein Duell: nach Lack, wenn er sich unterscheidet, sonst nach Modell."""
    toene, modelle = [ton(v) for v in autos], [v["modelName"] for v in autos]
    farben = [t[1] if t else None for t in toene]
    if None in farben or len(set(farben)) < 2:
        farben = ["#111", "#4a5058"]
    if len(set(modelle)) == 2 and (runde % 2 or None in toene or toene[0] == toene[1]):
        return list(zip(modelle, farben))
    if None in toene or toene[0] == toene[1]:
        return [("A", farben[0]), ("B", farben[1])]
    return [(t[0], f) for t, f in zip(toene, farben)]


def varianten(k, runde=0):
    """Zwei Fassungen zur Auswahl: [(Stil, Überschrift, erster Satz)]"""
    if len(k["autos"]) == 2:
        x, y = (t for t, _ in teams(k["autos"], runde))
        return [("duell", "", f"🥊 Team {x} oder Team {y}? Schreib es in die Kommentare."), ("karten", *spruch(k, runde))]
    zweite = "karten" if len(k["autos"]) == 3 else "liste"
    return [("liste", *spruch(k, runde)), (zweite, *spruch(k, runde + 1))]


# ---------- Bilder ----------
def foto(v, i, weiss, stil):
    ecke = "clip-path:polygon(39% 0,100% 0,100% 100%,0 100%,0 25.8%,39% 25.8%);" if i in weiss else ""
    return f'<img class="a" src="{html.escape(v["images"][i]["full"])}" style="{ecke}{stil}">'


def ez(d):
    return re.sub(r"^EZ \d\d\.(\d\d)\.(\d{4})$", r"\1/\2", d["ez"])


def rate(d):
    return f'mtl. ca. {de(d["fin"]["monthlyRate"])},- € ²'


def pflicht(d):
    """Verbrauch und Steuer, eine Angabe je Zeile."""
    steuer = d["steuer"].replace("differenzbesteuert nach", "diff.-best.")
    return "".join(f'<span class="eng">{html.escape(t)}</span>' for t in (*d["wltp"].split(" · "), f"Preis {steuer}"))


def auf(farbe):
    """Schriftfarbe auf einer Lackfarbe."""
    return "#111" if farbe == "#e9eaec" else "#fff"


def grosse_rate(d, groesse):
    return (f'<span style="display:block;font:700 {max(26, groesse // 3)}px/1.3 M">mtl. ca.</span>'
            f'<b class="eng" style="font:800 {groesse}px/1 M;letter-spacing:-.05em">{de(d["fin"]["monthlyRate"])},- € <span style="font-size:.5em">²</span></b>')


def titel(stil, zeilen, k, daten, fotos, runde=0, voll=False):
    """(HTML, Klasse) des Titelbilds. daten und fotos in der Reihenfolge der Autos, fotos = [(Ansichten, weiße Fotos)].
    Im Beitrag steht vorn nur das Nötigste, die Angaben zum Auto kommen auf den nächsten Bildern. voll = alles auf einem Bild,
    für Story und WhatsApp, weil dort kein Text und kein zweites Bild dabei ist."""
    autos, e = k["autos"], html.escape
    blick = "front34b" if runde % 2 else "front34"
    def vorn(i, stil_):
        f, weiss = fotos[i]
        return foto(autos[i], f.get(blick, f["front34"]), weiss, stil_)
    if stil == "duell" and not voll:
        inhalt = ""
        for i, (d, (team, farbe)) in enumerate(zip(daten, teams(autos, runde))):
            inhalt += (f'<div class="f" style="top:{i * 645}px;height:645px">{vorn(i, "width:740px;right:-20px;left:auto;bottom:0")}'
                       f'<div class="a" style="left:0;top:0;bottom:0;width:372px;background:{farbe};color:{auf(farbe)}">'
                       f'<p class="a" style="left:48px;right:20px;top:{56 if i else 170}px;font:800 100px/.98 M;letter-spacing:-.05em">Team<span class="eng">{e(team)}</span></p>'
                       f'<div class="a" style="left:48px;right:16px;bottom:{64 if i else 44}px">{grosse_rate(d, 78)}</div></div></div>')
        return (inhalt + logo(teams(autos, runde)[0][1] != "#e9eaec") + '<div class="a" style="left:0;right:0;top:643px;height:4px;background:#fff"></div>'
                f'<small class="a" style="left:0;right:0;bottom:0;height:60px;background:#111;color:#fff;padding:14px 48px;font-size:22px">{HINWEIS}</small>'), ""
    if stil == "karten" and not voll:
        n = len(autos)
        breite, abstand = (490, 20) if n == 2 else (324, 14)
        bild_h = breite * 3 // 4
        inhalt = logo() + h1(zeilen, "top:150px;font-size:104px")
        for i, (v, d) in enumerate(zip(autos, daten)):
            inhalt += (f'<div class="a" style="left:{40 + i * (breite + abstand)}px;top:{430 if n == 2 else 480}px;width:{breite}px;background:#fff;color:#111;border-radius:22px;overflow:hidden">'
                       f'<div style="position:relative;height:{bild_h}px">{vorn(i, f"width:{breite}px;left:0;bottom:0")}</div>'
                       f'<div style="padding:{34 if n == 2 else 24}px 26px {44 if n == 2 else 34}px"><p class="eng" style="font:800 {44 if n == 2 else 31}px/1.2 M;letter-spacing:-.035em;margin-bottom:{30 if n == 2 else 20}px">{e(modell(v))}</p>'
                       f'{grosse_rate(d, 100 if n == 2 else 68)}</div></div>')
        return inhalt + f'<small class="a" style="left:54px;bottom:44px;font-size:22px">{HINWEIS}</small>', "nacht"
    if stil == "duell":
        inhalt = ""
        for i, (v, d, (team, farbe)) in enumerate(zip(autos, daten, teams(autos, runde))):
            schrift = "#111" if farbe == "#e9eaec" else "#fff"
            inhalt += (f'<div class="f" style="top:{i * 645}px;height:645px">{vorn(i, "width:740px;right:-20px;left:auto;bottom:0")}'
                       f'<div class="a" style="left:0;top:0;bottom:0;width:372px;background:{farbe};color:{schrift}">'
                       f'<p class="a" style="left:48px;right:20px;top:{44 if i else 150}px;font:800 96px/.98 M;letter-spacing:-.05em">Team<span class="eng">{e(team)}</span></p>'
                       f'<div class="a" style="left:48px;right:18px;bottom:24px;font-size:21px;line-height:1.36"><b class="eng" style="font-weight:800;font-size:54px;line-height:1;letter-spacing:-.05em">{de(v["price"])},- €</b>'
                       f'<b class="eng" style="font-size:27px;line-height:1.6">{rate(d)}</b><span class="eng">{e(d["name"])}</span><span class="eng">EZ {ez(d)} · {d["km"]}</span>{pflicht(d)}</div></div></div>')
        hell = teams(autos, runde)[0][1] != "#e9eaec"
        return (inhalt + logo(hell) + '<div class="a" style="left:0;right:0;top:643px;height:4px;background:#fff"></div>'
                f'<small class="a" style="left:0;right:0;bottom:0;height:60px;background:#111;color:#fff;padding:14px 48px;font-size:22px">{HINWEIS}</small>'), ""
    if stil == "karten":
        n = len(autos)
        breite, bild_h, zahl = {2: (490, 268, 3)}.get(n, (324, 236, 4))
        inhalt = logo() + h1(zeilen, "top:140px;font-size:92px")
        for i, (v, d) in enumerate(zip(autos, daten)):
            fakten = [(d["km"], "gelaufen"), (d["ps"], "Leistung"), (ez(d), "Erstzulassung"), (d["getriebe"] or d["sprit"], "Getriebe" if d["getriebe"] else "Kraftstoff")][:zahl]
            b = breite + 28
            gr = 1.15 if n == 2 else 1
            inhalt += (f'<div class="a" style="left:{40 + i * (breite + (20 if n == 2 else 14))}px;top:372px;width:{breite}px;height:890px;background:#fff;color:#111;border-radius:22px;overflow:hidden">'
                       f'<div class="a" style="left:0;top:0;width:{breite}px;height:{bild_h}px;overflow:hidden">{vorn(i, f"width:{b}px;left:-14px;bottom:0")}</div>'
                       f'<div class="a" style="left:24px;right:20px;top:{bild_h + 20}px"><p class="eng" style="font:800 {34 * gr:.0f}px/1.2 M;letter-spacing:-.035em">{e(modell(v))}</p>'
                       f'<p class="eng" style="font-size:{23 * gr:.0f}px">{e(v["title"].split("|")[0].strip())}</p>'
                       + "".join(f'<p style="border-top:2px solid #ddd;margin-top:9px;padding-top:9px;font:800 {32 * gr:.0f}px/1.1 M;letter-spacing:-.03em"><span class="eng">{e(x)}</span>'
                                 f'<span style="display:block;font:500 20px/1.3 M;letter-spacing:0">{y}</span></p>' for x, y in fakten if x)
                       + f'<p style="border-top:2px solid #111;margin-top:12px;padding-top:14px;font:800 {46 * gr:.0f}px/1 M;letter-spacing:-.05em">{de(v["price"])},- €</p>'
                       f'<p style="font:700 {24 * gr:.0f}px/1.55 M">{rate(d)}</p><p style="font-size:{19 * gr:.0f}px;line-height:1.3">{pflicht(d)}</p></div></div>')
        return inhalt + f'<small class="a" style="left:54px;bottom:30px;font-size:22px">{HINWEIS}</small>', "nacht"
    n = len(autos)
    kopf, h = (316, 318) if n == 3 else (290, 244)
    # In der Liste ist die zweite Zeile der Überschrift eine kleine Unterzeile
    erste, _, zweite = zeilen.partition("|")
    inhalt = (logo() + h1(erste, "top:128px;font-size:96px") + f'<p class="a" style="left:58px;top:232px;font-size:34px">{e(zweite)}</p>')
    bild_b = 510 if n == 3 else 400
    for i, (v, d) in enumerate(zip(autos, daten)):
        farbe = (ton(v) or (None, "#111"))[1]
        links = bild_b - 26
        inhalt += (f'<div class="a" style="left:0;top:{kopf + i * h}px;width:1080px;height:{h}px;border-top:8px solid {farbe}">'
                   f'<div class="a" style="left:0;top:0;width:{links - 34}px;height:{h - 8}px;overflow:hidden">{vorn(i, f"width:{links - 34}px;left:0;bottom:0")}</div>'
                   + (f'<div class="a" style="left:{links}px;right:40px;top:{52 if n == 3 else 28}px"><p class="eng" style="font:800 {48 if n == 3 else 42}px/1.2 M;letter-spacing:-.035em;margin-bottom:{18 if n == 3 else 8}px">{e(modell(v))}</p>'
                      f'{grosse_rate(d, 84 if n == 3 else 76)}</div></div>' if not voll else
                   f'<div class="a" style="left:{links}px;right:40px;top:{26 if n == 3 else 12}px"><p class="eng" style="font:800 37px/1.2 M;letter-spacing:-.03em">{e(d["name"])}</p>'
                   f'<p class="eng" style="font-size:25px">EZ {ez(d)} · {d["km"]} · {d["ps"]}</p>'
                   f'<div class="r" style="margin:{"16px 0 12px" if n == 3 else "8px 0 6px"}"><b style="font:800 62px/1 M;letter-spacing:-.05em">{de(v["price"])},- €</b><b style="font:700 27px M">{rate(d)}</b></div>'
                   f'<p class="eng" style="font-size:21px">{e(" · ".join(d["wltp"].split(" · ")[:2]))}</p><p class="eng" style="font-size:21px">{e(d["wltp"].split(" · ")[2])} · Preis {e(d["steuer"])}</p></div></div>'))
    return inhalt + f'<small class="a" style="left:54px;bottom:{28 if n == 3 else 22}px;font-size:22px">{HINWEIS}</small>', ""


def titelbild(*args):
    return seite_bauen(*titel(*args))


def statusbild(*args):
    """Dasselbe Bild im Hochformat für Story und WhatsApp."""
    inhalt, klasse_ = titel(*args, voll=True)
    return seite_bauen('<p class="a" style="left:0;right:0;top:150px;text-align:center;color:#fff;font:800 76px/1 M;letter-spacing:-.045em">Was sagst du?</p>'
                       f'<div class="a {klasse_}" style="left:0;top:285px;width:1080px;height:1350px;overflow:hidden;{"" if klasse_ else "background:#fff"}">{inhalt}</div>'
                       '<p class="a" style="left:0;right:0;top:1690px;text-align:center;color:#fff;font:700 40px/1 M">www.afkonline.de</p>',
                       stil="height:1920px;background:#111")


def folgebilder(k, daten, extras, fotos, runde=0):
    """Je Auto eine Seite mit allen Angaben, beim Duell dazu der Innenraum. Zum Schluss beide von hinten, nur mit dem Team.
    Welches Auto gemeint ist, zeigt die Reihenfolge, deshalb steht das Team nicht auf jedem Bild."""
    seiten, duell, namen = [], len(k["autos"]) == 2, teams(k["autos"], runde) if len(k["autos"]) == 2 else []
    for n, (v, d, x, (f, weiss)) in enumerate(zip(k["autos"], daten, extras, fotos)):
        i = f.get("front34" if runde % 2 else "front34b", f["front34"])
        zeilen = "|".join(x[:3] or [y for y in (d["ps"], d["getriebe"]) if y])
        farbe = (lack(v) or (None, "#111"))[1]
        seiten.append(seite_bauen(logo() + h1(zeilen, f"top:160px;font-size:88px;color:{farbe}") + aussen(v, i, weiss, 470, 640)
                                  + fuss(v, d, f"background:{farbe};color:#fff")))
        innen = [f[s] for s in ("lenkrad", "carplay", "sitze", "cockpit") if s in f][:2]
        if duell and len(innen) == 2:
            seiten.append(doppelbild(v, *innen, namen[n][1], bool(n)))
        elif duell and innen:
            seiten.append(einzelbild(v, innen[0], "Platz|nehmen."))
    if duell and all("heck34" in f for f, _ in fotos):
        seiten.append(finale(k, fotos, namen))
    return seiten


def finale(k, fotos, namen):
    """Letztes Bild: beide Autos von hinten in der Mitte, die Teams außen."""
    inhalt = ""
    for i, (v, (f, weiss), (team, farbe)) in enumerate(zip(k["autos"], fotos, namen)):
        inhalt += (f'<div class="a" style="left:0;right:0;top:{1230 if i else 0}px;height:120px;background:{farbe};color:{auf(farbe)};padding:0 54px;text-align:{"right" if i else "left"}">'
                   f'<p class="eng" style="font:800 92px/114px M;letter-spacing:-.05em">Team {html.escape(team)}</p></div>'
                   + aussen(v, f["heck34"], weiss, 677 if i else 120, 553, 80))
    return seite_bauen(inhalt)
