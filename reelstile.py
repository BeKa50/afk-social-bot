"""Reels in wechselnden Stilen: Preisraten, Kopf gegen Bauch, Drei Gründe und Duell. Das dunkle Studio macht reel.py.
Jedes Reel ist eine Seite mit der Funktion zeige(sekunde). Der Bot nimmt sie Bild für Bild auf, im Browser läuft sie zur Probe ab.
Alle Schnitte liegen auf der Musik, Zeiten sind deshalb in Schlägen angegeben (26 Schläge, je nach Titel rund 16 Sekunden).
"""
import hashlib, html, re, shutil, subprocess
import haken
from stile import CSS, PASSEND, _daten, de, h1, lack, logo, nummer

SCHLAG, SCHLAEGE = .625, 26
NAMEN = {"preisraten": "Preisraten", "kopf": "Kopf gegen Bauch", "gruende": "Drei Gründe", "duell": "Duell", "studio": "Studio"}
TITELBILD = {"preisraten": 1500, "kopf": 3400, "gruende": 1700, "duell": 1900, "studio": 3400}   # Standbild für die Übersicht in Millisekunden
AUSSEN = ("front34", "front", "seite", "heck34")
e = html.escape


# ---------- Auswahl und Aufnahme ----------
def auswaehlen(v, fotos, zustand, runde=0, ohne=()):
    """Reel-Stile für ein einzelnes Auto, der passendste zuerst. Was zuletzt dran war, kommt nach hinten."""
    verlauf, gewichte = zustand.get("reel_verlauf", []), zustand.get("analyst", {}).get("gewichte", {})
    punkte = {}
    for stil, wert in {"studio": 1, "preisraten": gewichte.get("frage", 1), "kopf": gewichte.get("chat", 1), "gruende": 1}.items():
        if stil != "studio" and not {"front34", "seite", "heck34", "lenkrad"} <= set(fotos):
            continue
        if stil in ohne:
            continue
        zufall = int(hashlib.sha256(f"{nummer(v)}-{runde}-{stil}-{len(verlauf)}".encode()).hexdigest()[:6], 16) / 0xffffff
        punkte[stil] = wert * (.1 if stil in verlauf[-1:] else .4 if stil in verlauf[-3:] else 1) * (.85 + .3 * zufall)
    return sorted(punkte, key=punkte.get, reverse=True)


def aufnehmen(inhalt, datei, musik):  # musik = Name aus klang.STUECKE
    """Nimmt die Seite Bild für Bild auf und macht mit der Musik ein Video daraus."""
    from playwright.sync_api import sync_playwright
    programm = shutil.which("ffmpeg")
    if not programm:
        import imageio_ffmpeg
        programm = imageio_ffmpeg.get_ffmpeg_exe()
    import klang
    schlag = klang.schlag(musik)
    bilder = int(SCHLAEGE * schlag * 30)
    ein, aus = klang.ffmpeg(musik, bilder / 30)
    befehl = [programm, "-v", "error", "-y", "-f", "image2pipe", "-c:v", "mjpeg", "-r", "30", "-i", "-",
              *ein, "-map", "0:v", "-map", "1:a",
              "-vf", "scale=in_range=full:out_range=tv:in_color_matrix=bt601:out_color_matrix=bt709,format=yuv420p",
              "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-c:v", "libx264", "-preset", "fast", "-crf", "20",
              "-maxrate", "14M", "-bufsize", "20M", "-g", "60", "-flags", "+cgop", *aus, "-movflags", "+faststart", str(datei)]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 1920})
        page.set_content(inhalt, wait_until="networkidle", timeout=60000)
        page.wait_for_function("document.body.dataset.fertig === '1'", timeout=30000)
        if not page.evaluate("[...document.images].every(i => i.complete && i.naturalWidth)"):
            raise RuntimeError("Ein Foto konnte nicht geladen werden.")
        ff = subprocess.Popen(befehl, stdin=subprocess.PIPE)
        try:
            for n in range(bilder):
                page.evaluate("t => zeige(t)", n / 30 * SCHLAG / schlag)  # Bildwechsel auf den Takt des Titels
                ff.stdin.write(page.screenshot(type="jpeg", quality=93))
        finally:
            ff.stdin.close()
            fehler = ff.wait()
            browser.close()
    if fehler:
        raise RuntimeError("Das Video konnte nicht gespeichert werden.")
    return datei


REEL_CSS = """body{height:1920px}.logo{top:130px}
.szene{position:absolute;inset:0;overflow:hidden}
.ft{position:absolute;left:0;width:1080px;overflow:hidden}
.ft img{position:absolute;left:0;bottom:0;width:1080px}

.wahl{position:absolute;left:54px;width:840px;height:150px;border-radius:32px;background:#fff;color:#111;display:flex;align-items:center;gap:34px;padding:0 40px;font:800 86px/1 M,Arial;letter-spacing:-.045em}
.wahl b{font-size:44px;width:84px;height:84px;border-radius:50%;background:#111;color:#fff;display:grid;place-items:center;letter-spacing:0}
.leiste{position:absolute;left:0;right:0;padding:0 150px 0 54px}
.leiste .p{font:800 66px/1 M,Arial;letter-spacing:-.045em}.leiste .m{font:700 36px/1 M,Arial;letter-spacing:-.02em}
.leiste small,.pf{display:block;font:500 22px/1.45 M,Arial;white-space:nowrap}
.blase{max-width:800px;font-size:50px}
.wer{font:700 26px/1 M,Arial;margin:0 22px 10px;color:#6a6f76}
.riesig{position:absolute;font:800 460px/.8 M,Arial;letter-spacing:-.07em}
.wert{font:800 104px/1 M,Arial;letter-spacing:-.05em;white-space:nowrap}"""

# data-z="von,bis" in Schlägen, data-a = Auftritt, data-f = Kamerafahrt (x,y,Zoom am Anfang und Ende), data-n = laufende Zahl
SKRIPT = """const S = %s, weich = t => t * t * (3 - 2 * t), rein = t => 1 - (1 - Math.min(1, Math.max(0, t))) ** 3
const federn = t => t >= 1 ? 1 : 1 + 2.2 * (t - 1) ** 3 + 1.2 * (t - 1) ** 2
const de = n => Math.round(n).toLocaleString('de-DE')
const alle = [...document.querySelectorAll('[data-z]')].map(el => ({ el, z: el.dataset.z.split(',').map(Number), a: el.dataset.a }))
const fahrten = [...document.querySelectorAll('[data-f]')].map(el => ({ el, z: el.closest('[data-z]').dataset.z.split(',').map(Number), f: el.dataset.f.split(',').map(Number) }))
const zahlen = [...document.querySelectorAll('[data-n]')].map(el => ({ el, n: el.dataset.n.split(',').map(Number), e: el.dataset.e || '' }))
function zeige(sek) {
  const s = sek / S
  for (const { el, z, a } of alle) {
    const an = s >= z[0] - 1e-6 && s < z[1]
    el.style.visibility = an ? 'visible' : 'hidden'
    if (!an || !a) continue
    const t = (s - z[0]) / .7, k = rein(t)
    if (a === 'sofort') { el.style.transform = `scale(${1.04 - .04 * rein(t / 2)})`; continue }   // Einstieg und Auto sind schon im ersten Bild da
    if (a === 'vonrechts' || a === 'vonlinks') { el.style.transform = `translateX(${(1 - rein(t / 1.6)) * (a === 'vonrechts' ? 200 : -200)}px)`; continue }
    el.style.opacity = a === 'links' || a === 'rechts' || a === 'balken' ? 1 : Math.min(1, t * 2.5 + .15)
    el.style.transform = a === 'pop' ? `scale(${.55 + .45 * federn(Math.min(1, t))})` : a === 'hoch' ? `translateY(${(1 - k) * 70}px)`
      : a === 'links' ? `translateX(${(k - 1) * 1080}px)` : a === 'rechts' ? `translateX(${(1 - k) * 1080}px)`
      : a === 'balken' ? `scaleX(${1 - (s - z[0]) / (z[1] - z[0])})` : a === 'zoom' ? `scale(${1.12 - .12 * k})` : ''
  }
  for (const { el, z, f } of fahrten) {
    const t = Math.min(1, Math.max(0, (s - z[0]) / (z[1] - z[0]))), m = i => f[i] + (f[i + 3] - f[i]) * t
    el.style.transform = `translate(${m(0)}px,${m(1)}px) scale(${m(2)})`
  }
  for (const { el, n, e } of zahlen) el.textContent = de(n[0] + (n[1] - n[0]) * weich(Math.min(1, Math.max(0, (s - n[2]) / (n[3] - n[2]))))) + e
}""" % SCHLAG


def seite(inhalt, stil=""):
    schrift = f"@font-face{{font-family:M;src:url({_daten('reel/Montserrat.ttf', 'font/ttf')});font-weight:100 900}}"
    return (f'<!doctype html><meta charset="utf-8"><style>{schrift}{CSS}{REEL_CSS}</style><body style="{stil}">{inhalt}</body>'
            f"<script>{SKRIPT}\ndocument.fonts.ready.then(() => {{ {PASSEND}; zeige(0); document.body.dataset.fertig = 1 }})</script>")


# ---------- Bausteine ----------
def aussen(v, i, weiss, oben, hoehe, von, bis, auftritt="", fahrt="0,0,1,0,0,1.06", unten=0):
    """Außenfoto in voller Breite. Das Logo im Foto wird auf weißem Grund ausgeschnitten.
    unten = so viel Boden fällt unter dem Auto weg, damit bei wenig Höhe das Dach nicht angeschnitten wird."""
    ecke = "clip-path:polygon(420px 0,100% 0,100% 100%,0 100%,0 208px,420px 208px);" if i in weiss else ""
    return (f'<div class="ft" data-z="{von},{bis}" data-a="{auftritt}" style="top:{oben}px;height:{hoehe}px;background:#fff">'
            f'<img src="{e(v["images"][i]["full"])}" data-f="{fahrt}" style="{ecke}bottom:-{unten}px;transform-origin:50% 100%"></div>')


def innen(v, i, oben, von, bis, auftritt="hoch", breite=1080, stil=""):
    """Detailfoto im ganzen 4:3-Format, damit Lenkrad und Bildschirm nie abgeschnitten sind."""
    return (f'<div class="ft" data-z="{von},{bis}" data-a="{auftritt}" style="top:{oben}px;width:{breite}px;height:{breite * 3 // 4}px;{stil}">'
            f'<img src="{e(v["images"][i]["full"])}" style="width:{breite}px"></div>')


def titel(zeilen, von, bis, stil, auftritt="hoch"):
    return f'<div data-z="{von},{bis}" data-a="{auftritt}" class="szene" style="overflow:visible">{h1(zeilen, stil)}</div>'


def rate(d):
    return f'mtl. ca. {de(d["fin"]["monthlyRate"])},- € ²' if d["fin"] else ""


def pflicht(d):
    """Verbrauch und Kredithinweis. Preis und Rate stehen nie ohne diese Zeilen."""
    zeilen = [d["wltp"], f"Preis {d['steuer']}"] + (["² Beispiel im Beitragstext. <b>Achtung! Kreditaufnahme kostet Geld.</b>"] if d["fin"] else [])
    return "".join(f'<span class="pf">{z}</span>' for z in zeilen if z)


def leiste(v, d, oben, von, bis, stil=""):
    """Preis und Rate, die während des Reels stehen bleiben. Rechts bleibt Platz für die Knöpfe von Instagram."""
    return (f'<div class="leiste" data-z="{von},{bis}" data-a="{"hoch" if von else ""}" style="top:{oben}px;{stil}"><div class="r" style="justify-content:flex-start;margin-bottom:14px">'
            f'<span class="p">{de(v["price"])},- €</span><span class="m">{rate(d)}</span></div>{pflicht(d)}</div>')


def baujahr(d):
    return re.sub(r"^EZ \d\d\.(\d\d)\.(\d{4})$", r"EZ \1/\2", d["ez"])


def schluss(v, d, fotos, weiss, von, aufruf, zahl_von=None):
    """Letzte Szene: Preis, Rate, Pflichtangaben und Anschrift."""
    bis = SCHLAEGE + 1
    preis = f'<span data-n="{zahl_von},{v["price"]},{von},{von + 2}" data-e=",- €"></span>' if zahl_von else f"{de(v['price'])},- €"
    fakten = " · ".join(x for x in (baujahr(d), d["km"], d["ps"]) if x)
    return (f'<div class="szene" data-z="{von},{bis}" style="background:#fff;color:#111">{logo()}'
            + titel(aufruf, von, bis, "top:236px;font-size:84px;line-height:1.1")
            + f'<div class="a" data-z="{von},{bis}" data-a="pop" style="left:54px;top:452px;transform-origin:0 50%"><p style="font:800 168px/1 M;letter-spacing:-.06em;white-space:nowrap">{preis}</p></div>'
            + f'<p class="a" data-z="{von + (2 if zahl_von else 1)},{bis}" data-a="hoch" style="left:60px;top:636px;font:700 62px/1 M;letter-spacing:-.03em">{rate(d)}</p>'
            + aussen(v, fotos.get("seite", fotos["front34"]), weiss, 730, 570, von, bis, "rechts")
            + f'<div class="a" style="left:0;right:0;top:1300px;bottom:0;background:#111;color:#fff;padding:34px 150px 0 54px">'
            f'<p class="eng" style="font:800 46px/1.2 M;letter-spacing:-.03em">{e(d["name"])}</p><p style="margin:2px 0 12px">{e(fakten)}</p>{pflicht(d)}'
            f'<p style="font-weight:700;margin-top:14px">Straubing · www.afkonline.de</p></div></div>')


# Welches Foto zeigt die Ausstattung? Das erste vorhandene zählt.
ZEIGT = {"Rückfahrkamera": ("kamera", "heck34"), "Apple CarPlay": ("carplay", "lenkrad"), "Anhängerkupplung": ("heck34",), "Einparkhilfe": ("heck34",),
         "Flügeltüren": ("heck34",), "7 Sitze": ("sitze",), "Sitzheizung": ("sitze",), "adaptives LED-Licht": ("front", "front34"), "Bi-Xenon-Licht": ("front", "front34")}


def ausstattung_zeigen(extras, fotos):
    """(Foto, Ausstattung): am liebsten eine, die auf ihrem Foto wirklich zu sehen ist."""
    for nur_bestes in (True, False):
        for x in extras:
            for k in ZEIGT.get(x, ("lenkrad",))[:1 if nur_bestes else None]:
                if k in fotos:
                    return k, x
    return "lenkrad", extras[0] if extras else ""


# ---------- Die Stile ----------
def tipps(v):
    """Drei Preise zur Auswahl und die Stelle des richtigen. Falsche Preise enden wie echte auf 490 oder 990."""
    n, p = nummer(v), v["price"]
    faktoren = [(1.14, 1.29), (.87, 1.16), (1.12, 1.24)][n % 3]
    falsch = [round(p * f / 500) * 500 - 10 for f in faktoren]
    preise = sorted(falsch)
    preise.insert(n % 3 if n % 3 != 1 else 1, p)
    return preise, preise.index(p)


def einstieg_oder(art, v, d, runde, einstieg):
    """Ohne Vorgabe der Reihe nach einen der Einstiege, die zum Auto stimmen."""
    texte = list(haken.moeglich(art, haken.werte(v, d)).values())
    return einstieg or texte[(nummer(v) + runde) % len(texte)]


def preisraten(v, d, extras, fotos, weiss, runde=0, einstieg=None):
    farbe = (lack(v) or (None, "#111"))[1]
    vorn, preise = fotos["front34"], tipps(v)[0]
    fakt = [(4, 7, "|".join(x + "." for x in (baujahr(d), d["km"]) if x), "seite", "rechts"),
            (7, 10, "|".join(x + "." for x in (d["ps"], d["getriebe"]) if x), "heck34", "links")]
    szenen = titel(einstieg_oder("preisraten", v, d, runde, einstieg), 0, 4, "top:270px;font-size:150px", "sofort")
    szenen += aussen(v, vorn, weiss, 640, 810, 0, 4, "vonrechts")
    for von, bis, text, k, woher in fakt:
        szenen += titel(text, von, bis, "top:270px;font-size:150px") + aussen(v, fotos.get(k, vorn), weiss, 640, 810, von, bis, woher)
    k, dabei = ausstattung_zeigen(extras, fotos)
    szenen += titel("Mit dabei:|" + (dabei or d["sprit"]), 10, 12, "top:270px;font-size:120px")
    szenen += aussen(v, fotos[k], weiss, 640, 810, 10, 12, "rechts") if k in AUSSEN else innen(v, fotos.get(k, vorn), 640, 10, 12, "rechts")
    szenen += titel("A, B oder C?", 12, 17, "top:240px;font-size:130px")
    for i, p in enumerate(preise):
        szenen += (f'<div class="wahl" data-z="{12.5 + i * .5},17" data-a="pop" style="top:{420 + i * 176}px;transform-origin:0 50%">'
                   f'<b>{"ABC"[i]}</b>{de(p)},- €</div>')
    szenen += '<div class="a" data-z="14,17" data-a="balken" style="left:54px;width:840px;top:962px;height:16px;border-radius:8px;background:#fff;transform-origin:0 50%"></div>'
    szenen += aussen(v, vorn, weiss, 1020, 560, 12, 17, "", "0,0,1,0,0,1.03", 60)
    szenen += f'<p class="a eng" data-z="0,17" style="left:54px;right:150px;top:1610px;font:700 40px/1.2 M;letter-spacing:-.02em">{e(d["name"])}</p>'
    return seite(logo(True) + szenen + schluss(v, d, fotos, weiss, 17, "Richtig getippt?|Schreib’s in die Kommentare.", max(preise) * 1.12),
                 f"background:{farbe};color:#fff")


def verbrauch(v):
    w = (v.get("wltp") or {}).get("consumptionAverage")
    return f"{str(w).replace('.', ',')} Liter, WLTP kombiniert." if w is not None else ""


def kopf(v, d, extras, fotos, weiss, runde=0, einstieg=None):
    """Ein Streitgespräch zwischen Kopf und Bauch. Alles Sachliche darin kommt aus den Fahrzeugdaten."""
    farbe = (lack(v) or (None, "#111"))[1]
    anfang = einstieg_oder("kopf", v, d, runde, einstieg).split("|")
    teile = [[(0, 1, anfang[0]), (2, 0, anfang[1]), (4, 1, anfang[2])],
             [(6, 0, "Und was kann der?"), (8, 1, " und ".join(extras[:2]) + "." if extras else f"{d['ps']}, {d['getriebe']}."), (10, 1, "Setz dich mal rein.")],
             [(12, 0, "Verbrauch?"), (13.5, 1, verbrauch(v) or d["sprit"]), (15, 0, "Und was kostet der Spaß?"),
              (16.5, 1, f"{rate(d)}" if d["fin"] else f"{de(v['price'])},- €")]]
    grenzen, szenen = [0, 6, 12, 19], ""
    bilder = [aussen(v, fotos["front34"], weiss, 760, 660, 0, 6, "vonrechts"),
              innen(v, fotos.get("lenkrad", fotos["front34"]), 766, 6, 12, "pop", 880, "left:146px;border-radius:36px;transform-origin:100% 0"),
              aussen(v, fotos.get("heck34", fotos["front34"]), weiss, 910, 510, 12, 19, "links", "0,0,1,0,0,1.03", 90)]
    for n, zeilen in enumerate(teile):
        blasen = ""
        for i, (von, bauch, text) in enumerate(zeilen):
            wer = not i or zeilen[i - 1][1] != bauch
            blasen += (f'<div data-z="{von},{grenzen[n + 1]}" data-a="{"pop" if von else "sofort"}" style="align-self:flex-{"end" if bauch else "start"};transform-origin:{100 if bauch else 0}% 100%">'
                       + (f'<p class="wer" style="text-align:{"right" if bauch else "left"}">{"Bauch" if bauch else "Kopf"}</p>' if wer else "")
                       + f'<div class="blase" style="{"" if n else "font-size:60px;max-width:880px;"}background:{farbe if bauch else "#e6e7e9"};color:{"#fff" if bauch else "#111"};'
                       f'border-bottom-{"right" if bauch else "left"}-radius:10px">{e(text)}</div></div>')
        szenen += f'<div class="a" style="left:54px;right:54px;top:{230}px;display:flex;flex-direction:column;gap:20px">{blasen}</div>' + bilder[n]
    szenen += (f'<div class="szene" data-z="19,21" style="background:#111;color:#fff">{logo(True)}<div class="a" data-z="19,21" data-a="pop" style="left:54px;top:700px;transform-origin:0 100%">'
               '<p class="wer" style="color:#aeb3b9">Kopf</p><div class="blase" style="background:#e6e7e9;color:#111;font-size:92px;max-width:900px;border-bottom-left-radius:10px">Okay. Wann fahren wir Probe?</div></div></div>')
    return seite(logo() + szenen + leiste(v, d, 1450, 0, 19) + schluss(v, d, fotos, weiss, 21, "Hör auf|dein Bauchgefühl."))


def hand(v):
    text = re.sub(r"<[^>]+>", " ", (v.get("descriptionHTML") or "") + " " + (v.get("title") or ""))
    return "Aus 1. Hand" if re.search(r"\b1\. ?Hand\b", text, re.I) else ""


def gruende(v, d, extras, fotos, weiss, runde=0, einstieg=None):
    vorn = fotos["front34"]
    k, dabei = ausstattung_zeigen(extras, fotos)
    punkte = [(k, dabei or d["getriebe"], next((x for x in extras if x != dabei), d["ps"])),
              ("sitze" if "sitze" in fotos and k != "sitze" else "heck34" if k != "heck34" else "seite", hand(v) or baujahr(d), f"Erst {d['km']}" if v.get("mileage", 0) < 40000 else d["km"]),
              ("kofferraum" if re.search("OFFROAD|VAN|ESTATECAR", " ".join(v.get("categories") or [])) and "kofferraum" in fotos else "heck34" if k != "heck34" else "front",
               "Platz für alles" if re.search("OFFROAD|VAN|ESTATECAR", " ".join(v.get("categories") or [])) else "Passt ins Budget",
               rate(d) or f"{de(v['price'])},- €")]
    szenen = (f'<div class="szene" data-z="0,4" style="background:#fff">{logo()}' + titel(einstieg_oder("gruende", v, d, runde, einstieg), 0, 4, "top:270px;font-size:150px", "sofort")
              + aussen(v, vorn, weiss, 640, 810, 0, 4, "vonrechts", "0,0,1.25,0,0,1") + "</div>")
    for i, (k, gross_, klein) in enumerate(punkte):
        von, bis = 4 + i * 5, 9 + i * 5
        bild = (aussen(v, fotos.get(k, vorn), weiss, 0, 1000, von, bis, "zoom") if k in AUSSEN or k not in fotos
                else logo(True) + innen(v, fotos[k], 210, von, bis, "rechts"))
        szenen += (f'<div class="szene" data-z="{von},{bis}" style="background:#111;color:#fff">{bild}'
                   f'<div class="riesig" data-z="{von},{bis}" data-a="links" style="left:54px;top:1090px;font-size:290px">{i + 1}</div>'
                   f'<div class="a" data-z="{von + .5},{bis}" data-a="hoch" style="left:276px;width:660px;top:1118px"><p class="eng" style="font:800 100px/1.05 M;letter-spacing:-.045em;white-space:nowrap">{e(gross_)}</p></div>'
                   f'<div class="a" data-z="{von + 1.5},{bis}" data-a="hoch" style="left:276px;width:660px;top:1240px"><p class="eng" style="font:600 60px/1.1 M;letter-spacing:-.03em;white-space:nowrap">{e(klein)}</p></div></div>')
    return seite(szenen + leiste(v, d, 1390, 4, 19, "color:#fff") + schluss(v, d, fotos, weiss, 19, "Grund Nr. 4?|Sag du’s uns."))


def runden_waehlen(autos):
    """Höchstens zwei Punkte je Auto, damit keins untergeht: [(Name, Wert A, Wert B, Einheit, Gewinner)]"""
    a, b = autos
    ps, wltp = [round(v.get("enginePower", 0) * 1.35962) for v in autos], [(v.get("wltp") or {}).get("consumptionAverage") or 0 for v in autos]
    alle = [("Preis", round(a["price"]), round(b["price"]), ",- €", a["price"] < b["price"]),
            ("Kilometer", a.get("mileage", 0), b.get("mileage", 0), " km", a.get("mileage", 0) < b.get("mileage", 0)),
            ("Leistung", *ps, " PS", ps[0] > ps[1]),
            ("Erstzulassung", (a.get("registration") or "")[:7], (b.get("registration") or "")[:7], "", (a.get("registration") or "") > (b.get("registration") or "")),
            ("Verbrauch, WLTP komb.", *wltp, " l/100km", wltp[0] < wltp[1])]
    gewaehlt, stand = [], [0, 0]
    for name, x, y, einheit, erster in alle:
        sieger = 0 if erster else 1
        if x and y and x != y and stand[sieger] < 2:
            stand[sieger] += 1
            gewaehlt.append((name, x, y, einheit, sieger))
    return gewaehlt, stand


def duell(autos, daten, fotos, weiss, namen, runde=0, einstieg=None):
    """Zwei Autos, bis zu vier Runden, am Ende entscheidet der Zuschauer. namen = [(Team, Farbe)] aus vergleich.teams."""
    runden, stand = runden_waehlen(autos)
    lang = {4: 3, 3: 4, 2: 5}.get(len(runden), 6)
    ende = 4 + lang * len(runden)
    von, bis = ende + 3, SCHLAEGE + 1
    grund, schrift, oben = ["#fff", "#111"], ["#111", "#fff"], [0, 960]
    foto = [(440, 520), (1220, 530)]
    szenen = ""
    for i, (v, d) in enumerate(zip(autos, daten)):
        woher = "rechts" if i else "links"
        szenen += (f'<div class="ft" data-z="0,{bis}" style="top:{oben[i]}px;height:960px;background:{grund[i]};color:{schrift[i]}"></div>'
                   f'<div class="szene" data-z="0,4" data-a="sofort" style="color:{schrift[i]};overflow:visible"><h1 style="top:{1084 if i else 270}px;font-size:124px;right:{54 if not i else 54}px"><span>Team {e(namen[i][0])}</span></h1></div>'
                   f'<div class="a" data-z="4,{von}" style="left:54px;right:54px;top:{1024 if i else 232}px;color:{schrift[i]}"><div class="r"><span style="font:800 54px/1.1 M;letter-spacing:-.035em">Team {e(namen[i][0])}</span>'
                   f'<span style="font:700 36px/1 M;letter-spacing:-.02em">{rate(d)}</span></div></div>')
        szenen += aussen(v, fotos[i]["front34"], weiss[i], *foto[i], 0, bis, "von" + woher, "0,0,1,0,0,1.02", 90)
    szenen += logo()
    szenen += (f'<div class="a" data-z="4,{von}" style="right:54px;top:176px;color:#111"><span class="pf">² Beispiele im Beitragstext. <b>Achtung! Kreditaufnahme kostet Geld.</b></span></div>')
    szenen += ('<div class="a" data-z="0,4" data-a="sofort" style="left:54px;right:54px;top:886px;background:#111;color:#fff;border:8px solid #fff;border-radius:44px;padding:26px 36px;text-align:center">'
               f'<p class="eng" style="font:800 84px/1.1 M;letter-spacing:-.045em">{e((einstieg or "Nur einer|darf mit.").replace("|", " "))}</p></div>')
    for n, (name, x, y, einheit, sieger) in enumerate(runden):
        ab, zu = 4 + lang * n, 4 + lang * (n + 1)
        szenen += f'<div class="a" data-z="{ab},{zu}" data-a="pop" style="left:54px;top:900px;background:#111;color:#fff;border:6px solid #fff;border-radius:50px;padding:14px 36px;font:700 44px/1.2 M;letter-spacing:-.02em;transform-origin:0 50%">Runde {n + 1}: {name}</div>'
        for i, w in enumerate((x, y)):
            if isinstance(w, str):
                zahl = f"{w[5:]}/{w[:4]}"
            elif isinstance(w, float):
                zahl = f"{str(w).replace('.', ',')}{einheit}"
            else:
                zahl = f'<span data-n="0,{w},{ab},{ab + 1.2}" data-e="{einheit}"></span>'
            szenen += f'<div class="a" data-z="{ab},{zu}" data-a="hoch" style="left:54px;top:{1094 if i else 304}px;color:{schrift[i]}"><p class="wert">{zahl}</p></div>'
            if i == sieger:
                szenen += (f'<div class="a" data-z="{ab + 1.5},{zu}" data-a="pop" style="right:54px;top:{1108 if i else 318}px;background:{schrift[i]};color:{grund[i]};'
                           'border-radius:44px;padding:16px 36px;font:800 44px/1.2 M;letter-spacing:-.02em">Punkt!</div>')
    # Hat ein Auto keinen Punkt, bleibt der Spielstand weg, sonst wirkt es wie der Verlierer
    mitte = (f'<span style="font-size:220px">{stand[0]} : {stand[1]}</span>' if all(stand) else "") + f'<span style="font-size:{64 if all(stand) else 84}px;letter-spacing:-.03em">Und wen nimmst du?</span>'
    szenen += (f'<div class="a" data-z="{ende},{von}" data-a="pop" style="left:110px;top:740px;width:860px;padding:50px 0;border-radius:60px;background:#111;color:#fff;border:12px solid #fff;'
               f'display:flex;flex-direction:column;align-items:center;gap:24px;font:800 90px/1 M;letter-spacing:-.05em">{mitte}</div>')
    karten = ""
    for i, (v, d) in enumerate(zip(autos, daten)):
        karten += (f'<div class="a" data-z="{von + .5 * i},{bis}" data-a="{"rechts" if i else "links"}" style="left:0;right:0;top:{500 + 490 * i}px;height:490px;background:{"#111" if i else "#e9eaec"};color:{schrift[i]};padding:40px 150px 0 54px">'
                   f'<p class="eng" style="font:700 40px/1.2 M;letter-spacing:-.02em">{e(d["name"])}</p><p style="font:800 124px/1.1 M;letter-spacing:-.055em">{de(v["price"])},- €</p>'
                   f'<p style="font:700 48px/1.2 M;letter-spacing:-.03em;margin-bottom:14px">{rate(d)}</p><p style="font-size:28px;margin-bottom:6px">{e(" · ".join(x for x in (baujahr(d), d["km"], d["ps"]) if x))}</p>'
                   f'<span class="pf">{d["wltp"]}</span><span class="pf">Preis {d["steuer"]}</span></div>')
    szenen += (f'<div class="szene" data-z="{von},{bis}" style="background:#fff">{logo()}' + titel(f"Team {namen[0][0]} oder|Team {namen[1][0]}?", von, bis, "top:240px;font-size:104px") + karten
               + '<div class="a" style="left:54px;top:1500px"><span class="pf">² Beispiele im Beitragstext. <b>Achtung! Kreditaufnahme kostet Geld.</b></span><p style="font-weight:700;margin-top:10px">Schreib dein Team in die Kommentare.</p><p>Straubing · www.afkonline.de</p></div></div>')
    return seite(szenen)
