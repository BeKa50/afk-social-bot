"""Titelbilder und Folgebilder in wechselnden Stilen. Zu jedem Fahrzeug gibt es zwei passende Varianten zur Auswahl.
Grundlage ist der Auftritt der Webseite: Schwarz, Weiß, Montserrat. Farbe kommt nur vom Lack des Autos.
"""
import base64, hashlib, html, re
from pathlib import Path

HIER = Path(__file__).parent
DUNKEL = "#111"
INNEN = {"lenkrad": 360, "carplay": 360, "sitze": 230, "cockpit": 360}   # Ausschnitt der Innenfotos in den Folgebildern
FARBEN = [(r"orange", "Orange", "#c9550d"), (r"blau|blue|azul", "Blau", "#1c58c4"), (r"\brot\b|-rot\b|\bred\b|rosso", "Rot", "#b3121d"),
          (r"grün|green|verde", "Grün", "#2b6b46")]

# Name in der App und Sprüche. Je Spruch: (Zeilen im Bild, erster Satz im Beitragstext). {a} = Auto, {farbe} = Lackfarbe
STILE = {
    "farbe": ("Farbe", [
        ("Grau fahren|schon genug.", "🎨 Grau fahren schon genug: {a} in {farbe}."),
        ("Den findest du|auf jedem Parkplatz.", "👀 Nie wieder das Auto suchen: {a} in {farbe}."),
        ("Farbe|bekennen.", "🎨 Zeit, Farbe zu bekennen: {a} in {farbe}.")]),
    "zahl": ("Große Zahl", [("", "")]),  # Zahl und Text kommen vom Fahrzeug, siehe hauptzahl()
    "innen": ("Innenraum", [
        ("Setz dich|mal rein.", "🛋️ Setz dich mal rein: {a}."),
        ("Dein neuer|Lieblingsplatz.", "🛋️ Dein neuer Lieblingsplatz wartet: {a}."),
        ("Tür zu.|Alltag aus.", "🎧 Tür zu, Alltag aus: {a}.")]),
    "pov": ("POV", [
        ("POV: Montag, 7 Uhr.|Du freust dich trotzdem.", "😎 Montag, 7 Uhr, und du freust dich trotzdem: {a}."),
        ("POV: Du holst nur Semmeln.|Und nimmst den Umweg.", "🥨 Nur schnell Semmeln holen, aber mit Umweg: {a}."),
        ("POV: Erste Fahrt.|Alle wollen mit.", "🙋 Erste Fahrt und alle wollen mit: {a}.")]),
    "frage": ("Frage", [
        ("Was passt hier|alles rein?", "🧳 Was würdest du hier einladen? Schreib es in die Kommentare. {a}."),
        ("Wochenende.|Was muss mit?", "🏕️ Wochenende: Was muss bei dir unbedingt mit? {a}."),
        ("Wie viele Kisten|gehen da rein?", "📦 Schätz mal, wie viele Kisten hier reinpassen. {a}.")]),
    "chat": ("Chat", [
        ("Wir brauchen kein größeres Auto.|Kinderwagen. Hund. Wocheneinkauf.|Ok. Wann ist Probefahrt?", "💬 Manche Diskussionen sind schnell vorbei: {a}."),
        ("Ich will nur mal schauen.|Klar. Nur schauen.|Ich hab ihn reserviert.", "💬 Nur mal schauen, hat er gesagt: {a}."),
        ("Bin gleich da.|Das sagst du seit einer Stunde.|Ich fahr noch eine Runde.", "💬 Kurz weg, länger gefahren: {a}.")]),
    "woche": ("Woche", [
        ("Freitag: Büro.|Samstag: Baumarkt.|Sonntag: Bayerwald.", "🌲 Vom Büro bis in den Bayerwald: {a}."),
        ("Montag: Arbeit.|Mittwoch: Training.|Samstag: Seen.", "📅 Macht jede Woche mit: {a}."),
        ("Freitag: Büro.|Samstag: Stadtplatz.|Sonntag: Donau.", "📅 Passt zu deiner Woche: {a}.")]),
    "preis": ("Preis", [
        ("Klein im Preis.|Laut im Lack.", "💶 Klein im Preis, laut im Lack: {a}."),
        ("Viel Auto.|Fairer Preis.", "💶 Viel Auto, fairer Preis: {a}."),
        ("Erst rechnen.|Dann grinsen.", "💶 Erst rechnen, dann grinsen: {a}.")]),
    "seite": ("Seitenblick", [
        ("Auch von der|Seite schön.", "✨ Auch von der Seite schön: {a}."),
        ("Schokoladenseite?|Beide.", "🍫 Schokoladenseite? Beide: {a}."),
        ("Steht dir|gut.", "✨ Der würde dir gut stehen: {a}.")]),
}
# Wonach der Analyst bei anderen Konten sucht, um einen Stil öfter oder seltener vorzuschlagen
MUSTER = {"farbe": "farbe", "zahl": "zahl", "innen": "innen", "pov": "pov", "frage": "frage", "chat": "humor",
          "woche": "alltag", "preis": "preis", "seite": "optik"}


def de(n, stellen=0):
    return f"{n:,.{stellen}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def nummer(v):
    return int("".join(c for c in v["internalNumber"] if c.isdigit()) or 0)


def lack(v):
    """(Farbname, Farbwert) oder None bei Weiß, Schwarz, Grau und Silber."""
    name = (v.get("exteriorColorName") or "").lower()
    return next(((wort, wert) for muster, wort, wert in FARBEN if re.search(muster, name)), None)


# ---------- Fotos ----------
def fotos_ordnen(v, laden):
    """Welches Foto zeigt was? {"front34": 0, "kofferraum": 25, ...}, dazu ob das Studio dahinter rein weiß ist.
    laden(adresse) liefert die Bytes eines Fotos. Ohne sichere Erkennung zählt nur das erste Foto."""
    weiss = []
    try:
        import cv2
        import numpy as np
        fotos = []
        for b in v["images"]:
            im = cv2.imdecode(np.frombuffer(laden(b["card"]), np.uint8), cv2.IMREAD_COLOR)
            fotos.append(cv2.resize(im, (1200, 900), interpolation=cv2.INTER_AREA))
        weiss = [i for i, f in enumerate(fotos) if float(f[20:110, 700:1160].mean()) > 253]
        import reel
        erkannt = {str(k): [int(i) for i in w] for k, w in reel.ansichten(fotos).items() if len(w)}
    except Exception as fehler:
        print(f"Stile: Fotos nicht erkannt ({type(fehler).__name__})")
        return {"front34": 0}, weiss
    erkannt.pop("rest", None)
    ergebnis = {k: w[0] for k, w in erkannt.items()}
    ergebnis["front34"] = min(erkannt.get("front34") or [0])
    if len(erkannt.get("front34") or []) > 1:
        ergebnis["front34b"] = max(erkannt["front34"][:2])
    # Der Blick durch die Fahrertür liegt in vollständigen Inseraten immer drei Plätze vor dem Kofferraum
    if ergebnis.get("kofferraum") == 25 and ergebnis.get("lenkrad") == 9:
        ergebnis["sitze"] = 22
    return ergebnis, weiss


# ---------- Auswahl ----------
def hauptzahl(v, d):
    """(Zahl, Einheit, Zeile darunter, erster Satz im Beitragstext) oder None, wenn nichts heraussticht."""
    km, ps = v.get("mileage", 0), round(v.get("enginePower", 0) * 1.35962)
    if 0 < km < 1000:
        return de(km), "km", "Eingefahren wird er von dir.", f"✨ Erst {de(km)} km gelaufen: {{a}}."
    if d["upe"] and round((1 - v["price"] / d["upe"]) * 100) >= 20:
        p = round((1 - v["price"] / d["upe"]) * 100)
        return f"-{p}", "%", f"Ehemaliger Neupreis: {de(d['upe'])},- € ¹", f"💶 {p} % unter dem ehemaligen Neupreis ¹: {{a}}."
    if ps >= 190:
        return str(ps), "PS", "Der Rest ist Grinsen.", f"🔥 {ps} PS, der Rest ist Grinsen: {{a}}."
    if 1000 <= km < 15000:
        return de(km), "km", "Fast noch neu.", f"✨ Erst {de(km)} km gelaufen: {{a}}."
    return None


def passt(stil, v, d, fotos):
    """Wie gut ein Stil zum Fahrzeug passt. 0 = geht nicht."""
    art = " ".join(v.get("categories") or [])
    platz = bool(re.search("OFFROAD|VAN|ESTATECAR", art))
    if stil == "farbe":
        return 1.5 if lack(v) else 0
    if stil == "zahl":
        return 1.4 if hauptzahl(v, d) else 0
    if stil == "innen":
        return 1 if "sitze" in fotos else 0
    if stil == "pov":
        return 1 if "lenkrad" in fotos else 0
    if stil == "frage":
        return (1.3 if platz else .6) if "kofferraum" in fotos else 0
    if stil == "preis":
        return 1.2 if v["price"] < 20000 else .6
    if stil == "seite":
        return .9 if "seite" in fotos else 0
    return 1.1 if platz else .8


def sprueche(stil, v):
    """Die Sprüche, die zu diesem Fahrzeug passen."""
    alle = list(range(len(STILE[stil][1])))
    platz = re.search("OFFROAD|VAN|ESTATECAR", " ".join(v.get("categories") or []))
    if stil == "preis" and not lack(v):
        return alle[1:]
    if stil == "chat" and not platz:
        return alle[1:]
    if stil == "woche" and not platz:
        return alle[1:]
    return alle


def auswaehlen(v, d, fotos, zustand, runde=0, ohne=(), anzahl=2):
    """Die passendsten Stile: Fahrzeug, Erkenntnisse des Analysten, eigene Auswahl und Abwechslung zählen zusammen."""
    verlauf = zustand.get("stil_verlauf", [])
    gewichte = zustand.get("analyst", {}).get("gewichte", {})
    punkte = {}
    for stil in STILE:
        wert = passt(stil, v, d, fotos)
        if not wert or stil in ohne:
            continue
        gezeigt, genommen = zustand.get("stil_wahl", {}).get(stil, [0, 0])
        wert *= gewichte.get(stil, 1) * (.7 + .6 * (genommen + 2) / (gezeigt + 4))
        wert *= .15 if stil in verlauf[-2:] else .6 if stil in verlauf[-5:] else 1
        zufall = int(hashlib.sha256(f"{nummer(v)}-{runde}-{stil}-{len(verlauf)}".encode()).hexdigest()[:6], 16) / 0xffffff
        punkte[stil] = wert * (.85 + .3 * zufall)
    beste = sorted(punkte, key=punkte.get, reverse=True)[:anzahl]
    return [(s, sprueche(s, v)[(nummer(v) + runde + len(verlauf)) % len(sprueche(s, v))]) for s in beste]


def satz(stil, spruch, v, d):
    """Der erste Satz im Beitragstext."""
    text = hauptzahl(v, d)[3] if stil == "zahl" else STILE[stil][1][spruch][1]
    farbe = lack(v)
    return text.format(a=f"{v['manufacturerName']} {v['modelName']}", farbe=farbe[0] if farbe else "")


# ---------- Bilder ----------
def _daten(datei, art):
    return f"data:{art};base64," + base64.b64encode((HIER / datei).read_bytes()).decode()


CSS = """*{box-sizing:border-box;margin:0}
body{width:1080px;height:1350px;overflow:hidden;position:relative;font:500 29px/1.35 M,Arial,sans-serif;color:#111;background:#fff}
h1{position:absolute;left:54px;right:54px;font:800 128px/.98 M,Arial;letter-spacing:-.045em}
h1 span,.eng{display:block;white-space:nowrap}
.a{position:absolute}
.logo{position:absolute;left:54px;top:46px;width:200px;filter:invert(1);mix-blend-mode:multiply}
.nacht{background:#111;color:#fff}.nacht .logo,.logo.hell{filter:none;mix-blend-mode:screen}
.fuss{position:absolute;left:0;right:0;bottom:0;height:240px;padding:26px 54px 0}
.r{display:flex;justify-content:space-between;align-items:baseline;white-space:nowrap;gap:24px}
.fuss .n{flex:1;min-width:0;font-weight:800;font-size:38px;letter-spacing:-.025em}
.fuss .p{font-weight:800;font-size:60px;letter-spacing:-.045em;line-height:1}
.fuss .m{font-weight:700;font-size:32px}.fuss small{display:block;font-size:22px;line-height:1.4;white-space:nowrap}
.f{position:absolute;left:0;width:1080px;overflow:hidden}.f img{position:absolute;width:1080px}
.blase{font:600 42px/1.22 M,Arial;letter-spacing:-.025em;padding:26px 36px;border-radius:44px;max-width:940px}
.pov{position:absolute;left:54px;background:#fff;color:#111;font:700 54px/1.3 M,Arial;letter-spacing:-.03em;padding:4px 24px;border-radius:14px;white-space:nowrap}"""
# Zeilen verkleinern, bis sie passen. In einer Überschrift bekommen alle Zeilen dieselbe Größe.
PASSEND = """document.querySelectorAll('.eng,h1').forEach(e => {
  let g = parseFloat(getComputedStyle(e).fontSize);
  const zu = () => e.tagName === 'H1' ? [...e.children].some(z => z.scrollWidth > e.clientWidth) : e.scrollWidth > e.clientWidth;
  while (zu() && g > 14) e.style.fontSize = (--g) + 'px'; })"""


def seite_bauen(inhalt, klasse="", stil=""):
    schrift = f"@font-face{{font-family:M;src:url({_daten('reel/Montserrat.ttf', 'font/ttf')});font-weight:100 900}}"
    return (f'<!doctype html><meta charset="utf-8"><style>{schrift}{CSS}</style><body class="{klasse}" style="{stil}">{inhalt}</body>'
            f"<script>document.fonts.ready.then(() => {{ {PASSEND}; document.body.dataset.fertig = 1 }})</script>")


def logo(hell=False):
    return f'<img class="logo{" hell" if hell else ""}" src="{_daten("reel/logo.png", "image/png")}">'


def h1(zeilen, stil):
    return f'<h1 style="{stil}">' + "".join(f"<span>{html.escape(z)}</span>" for z in zeilen.split("|")) + "</h1>"


def fuss(v, d, stil=""):
    """Name, Preis, Rate und Pflichtangaben. Die Rate steht nie ohne den Hinweis zur Kreditaufnahme."""
    e, f = html.escape, d["fin"]
    ez = re.sub(r"^EZ \d\d\.(\d\d)\.(\d{4})$", r"EZ \1/\2", d["ez"])
    fakten = " · ".join(x for x in (ez, d["km"], d["ps"], d["getriebe"] if not f else "") if x)
    klein = [" · ".join(x for x in (d["wltp"], f"Preis {d['steuer']}") if x)]
    if f:
        klein.append('² Beispiel im Beitragstext. <b>Achtung! Kreditaufnahme kostet Geld.</b>')
    return (f'<div class="fuss" style="{stil}"><div class="r"><span class="n eng">{e(d["name"])}</span><span class="p">{de(v["price"])},- €</span></div>'
            f'<div class="r" style="margin:6px 0 12px"><span>{e(fakten)}</span>'
            + (f'<span class="m">mtl. ca. {de(f["monthlyRate"])},- € ²</span>' if f else "") + "</div>"
            + f'<small class="eng">{e(klein[0])}</small>' + "".join(f"<small>{k}</small>" for k in klein[1:]) + "</div>")


def aussen(v, i, weiss, oben, hoehe, unten=0):
    """Außenfoto in voller Breite. Das Logo im Foto wird auf weißem Grund ausgeschnitten, es steht schon oben im Bild."""
    ecke = "clip-path:polygon(420px 0,100% 0,100% 100%,0 100%,0 208px,420px 208px)" if i in weiss else ""
    return (f'<div class="f" style="top:{oben}px;height:{hoehe}px"><img src="{html.escape(v["images"][i]["full"])}" '
            f'style="bottom:{-unten}px;{ecke}"></div>')

def gross(v, i, links):
    """Innenfoto randlos, links = Ausschnitt in Bildpunkten."""
    return (f'<div class="f" style="top:0;height:1110px"><img src="{html.escape(v["images"][i]["full"])}" '
            f'style="width:auto;height:1110px;left:{-links}px"></div>')


def titelbild(stil, spruch, v, d, fotos, weiss):
    zeilen = STILE[stil][1][spruch][0]
    farbe = (lack(v) or (None, DUNKEL))[1]
    bunt = f"background:{farbe};color:#fff"
    vorn = fotos["front34"]
    if stil == "farbe":
        return seite_bauen(logo() + h1(zeilen, f"top:176px;color:{farbe}") + aussen(v, vorn, weiss, 470, 640) + fuss(v, d, bunt))
    if stil == "zahl":
        zahl, einheit, drunter, _ = hauptzahl(v, d)
        gr = {1: 470, 2: 470, 3: 400}.get(len(zahl), 270)
        return seite_bauen('<div class="a" style="inset:0 0 auto 0;height:650px;background:#111"></div>' + logo(True)
                           + f'<h1 style="top:{120 + (470 - gr) // 2}px;left:44px;font-size:{gr}px;line-height:.85;color:#fff;letter-spacing:-.07em">'
                           f'<span>{zahl}<i style="font-style:normal;font-size:{max(100, gr // 4)}px;letter-spacing:-.04em;margin-left:46px">{einheit}</i></span></h1>'
                           f'<p class="a eng" style="left:54px;right:54px;top:556px;color:#fff;font-weight:700;font-size:50px;line-height:1.1;letter-spacing:-.03em">{html.escape(drunter)}</p>'
                           + aussen(v, fotos.get("seite", vorn), weiss, 650, 460, 50 if "seite" in fotos else 0) + fuss(v, d))
    if stil == "innen":
        return seite_bauen(gross(v, fotos["sitze"], 190)
                           + '<div class="a" style="inset:0 0 240px 0;background:linear-gradient(#111b 0,#1110 26%,#1110 50%,#111 100%)"></div>'
                           + logo() + h1(zeilen, "top:830px;font-size:138px") + fuss(v, d), "nacht")
    if stil == "pov":
        a, b = map(html.escape, zeilen.split("|"))
        return seite_bauen(gross(v, fotos["lenkrad"], 200)
                           + '<div class="a" style="inset:0 0 240px 0;background:linear-gradient(#111b 0,#1110 45%,#1110 80%,#111 100%)"></div>'
                           + logo() + f'<p class="pov" style="top:170px">{a}</p><p class="pov" style="top:256px">{b}</p>' + fuss(v, d), "nacht")
    if stil == "frage":
        return seite_bauen(logo() + h1(zeilen, "top:142px;font-size:88px") + f'<div class="f" style="top:340px;height:770px"><img src="'
                           f'{html.escape(v["images"][fotos["kofferraum"]]["full"])}" style="top:-14px"></div>' + fuss(v, d))
    if stil == "chat":
        blasen = "".join(f'<div class="blase" style="align-self:flex-{"end" if i % 2 else "start"};background:{"#111" if i % 2 else "#e6e7e9"};'
                         f'color:{"#fff" if i % 2 else "#111"};border-bottom-{"right" if i % 2 else "left"}-radius:10px">{html.escape(z)}</div>'
                         for i, z in enumerate(zeilen.split("|")))
        return seite_bauen(logo() + f'<div class="a" style="left:54px;right:54px;top:170px;display:flex;flex-direction:column;gap:18px">{blasen}</div>'
                           + aussen(v, vorn, weiss, 610, 500) + fuss(v, d))
    if stil == "woche":
        return seite_bauen(logo() + h1(zeilen, "top:156px;font-size:76px;line-height:1.12")
                           + aussen(v, fotos.get("front34b", vorn), weiss, 440, 670) + fuss(v, d, "background:#111;color:#fff"))
    if stil == "preis":
        return seite_bauen(f'<div class="a" style="inset:0 0 auto 0;height:470px;background:{farbe}"></div>' + logo(True)
                           + h1(zeilen, "top:172px;color:#fff;font-size:112px") + aussen(v, fotos.get("front34b", vorn), weiss, 470, 640) + fuss(v, d))
    return seite_bauen(logo() + h1(zeilen, f"top:176px;color:{farbe};font-size:112px") + aussen(v, fotos["seite"], weiss, 470, 640) + fuss(v, d, bunt))


def innenbild(v, i, links, zusatz=""):
    """Innenfoto über das ganze Bild, links = Ausschnitt in Bildpunkten."""
    return seite_bauen(f'<div class="f" style="top:0;height:1350px"><img src="{html.escape(v["images"][i]["full"])}" '
                       f'style="width:auto;height:1350px;left:-{links}px"></div>{zusatz}')


def folgebilder(v, d, extras, fotos, weiss, runde=0, titel=()):
    """Vier Bilder nach dem Titel, randlos statt mit schwarzen Balken und jedes Mal in anderer Reihenfolge.
    titel = Stile der Titelbilder, deren Foto soll sich nicht wiederholen."""
    schon = {{"innen": "sitze", "pov": "lenkrad", "frage": "kofferraum"}.get(s) for s in titel}
    def mit_text(k, zeilen):
        return seite_bauen(logo() + h1(zeilen, "top:176px;font-size:92px") + aussen(v, fotos[k], weiss, 540, 810))
    def innen(k):
        return innenbild(v, fotos[k], INNEN[k])
    antrieb = "|".join(x for x in (d["ps"], " · ".join(y for y in (d["getriebe"], d["sprit"]) if y)) if x)
    # Außen und innen abwechselnd, damit in jeder Auswahl beides vorkommt
    alle = {"heck34": lambda: mit_text("heck34", antrieb), "lenkrad": lambda: innen("lenkrad"), "carplay": lambda: innen("carplay"),
            "front": lambda: mit_text("front", "|".join(["Mit dabei:", *extras[:2]]) if extras else d["name"]), "sitze": lambda: innen("sitze"),
            "kofferraum": lambda: seite_bauen(logo() + h1("Und hinten|ist Platz.", "top:176px;font-size:92px") + '<div class="f" style="top:540px;'
                                              f'height:810px"><img src="{html.escape(v["images"][fotos["kofferraum"]]["full"])}"></div>')}
    seiten = [bauen for k, bauen in alle.items() if k in fotos and k not in schon]
    if len(seiten) < 4 and "cockpit" in fotos:
        seiten.append(lambda: innen("cockpit"))
    if len(seiten) < 2:   # nichts sicher erkannt, dann die ersten Fotos des Inserats
        fotos = {str(i): i for i in range(1, min(5, len(v["images"])))}
        seiten = [lambda k=k: mit_text(k, d["name"]) for k in fotos]
    start = (nummer(v) + runde) % len(seiten)
    return [bauen() for bauen in (seiten[start:] + seiten[:start])[:4]]