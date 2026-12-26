"""AFK Social Media Bot für GitHub Actions.
Jeder Lauf: 1) Antworten aus Telegram abarbeiten  2) verkaufte Fahrzeuge melden
3) geänderte Fahrzeuge oder das nächste Fahrzeug des Tages vorschlagen  4) kurz auf Antwort warten.
"""
import hashlib, html, json, os, re, subprocess, time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import requests

API = ("https://api.x.aks-prod.audaris.net/v1/clients/1927/website-vehicles"
       "?website=62e12435396dabc9d706cf9f")
NEUE_FOTOS = 5                    # ab so vielen zusätzlichen Fotos im Inserat gibt es einen neuen Vorschlag
FOTOS = [1, 3, 5, 8, 10]          # 1 = Titelbild, bis 7 außen, ab 8 innen
WEBSEITE = "https://www.afkonline.de"
POSTZEITEN = {12: 11, 19: 17}     # Uhrzeit, zu der geplante Beiträge online gehen: Stunde, ab der der Vorschlag kommt
# Redaktionsplan, Montag bis Sonntag: bevorzugte Postzeiten des Tages, die beste zuerst.
# Dienstag bis Donnerstag laufen laut Auswertungen am besten, Freitag und Samstag am schwächsten.
WOCHE = [[19, 12], [19, 12], [12, 19], [12, 19], [19], [19], [19]]
VIELE_NEUE = 5                    # ab so vielen noch nie geposteten Fahrzeugen gibt es Mo-Do zwei Vorschläge am Tag
PAUSE_OHNE_NEUE = [4, 5]          # sind alle Fahrzeuge schon gepostet, ist Freitag und Samstag Pause
FUER_ALTE = [(1, 12), (3, 19), (6, 19)]  # Di 12, Do 19 und So 19 Uhr gehören Fahrzeugen mit langer Standzeit
STANDZEIT = 30                    # erst so viele Tage nach dem Einstellen wird ein Fahrzeug erneut beworben
VORLAUF = 75 * 60                 # so lange vor einer Postzeit bleibt ein Lauf wach, weil GitHub nur etwa stündlich startet
WIEDERHOLEN = 14                  # so viele Tage liegen mindestens zwischen zwei Beiträgen zum selben Fahrzeug
TITELFOTOS = [1, 3, 5]            # wechselndes Titelfoto bei jeder Wiederholung
MAX_OFFEN = 4                     # so viele Vorschläge dürfen höchstens unbeantwortet sein
WARTEN = 15 * 60                  # so lange reagiert der Bot nach einem Vorschlag sofort (Sekunden)
PLANEN = "⏰ "                    # Beispiel: „⏰ Heute 19 Uhr · S.21085“
POSTEN, NUR_BEITRAG, ABLEHNEN = "✅ Sofort: Beitrag + Story", "Sofort: nur Beitrag", "❌ Ablehnen"
POSTEN_ALT = {"✅ Beitrag + Story": POSTEN, "Nur Beitrag": NUR_BEITRAG}  # Tasten, die noch im Handy liegen
LOESCHEN, ERLEDIGT = "🗑 Beitrag löschen", "👌 Erledigt"
ZUSTAND = Path("zustand.json")
BILDER = Path("bilder")


class Unvollstaendig(RuntimeError):
    """Mit den Daten dieses Fahrzeugs lässt sich gerade kein Beitrag bauen."""


def env(name):
    return os.environ.get(name, "").strip()


def antwort(r, dienst):
    daten = r.json()
    if not r.ok or "error" in daten:
        info = daten.get("error", {}).get("message") or daten.get("description") or r.status_code
        raise RuntimeError(f"{dienst}: {info}")
    return daten


def tg(methode, files=None, **daten):
    url = f"https://api.telegram.org/bot{env('TELEGRAM_TOKEN')}/{methode}"
    return antwort(requests.post(url, data=daten, files=files, timeout=90), "Telegram")["result"]


def jetzt():
    return datetime.now(ZoneInfo("Europe/Berlin"))


def planen_taste():
    stunde = next((h for h in POSTZEITEN if h > jetzt().hour), None)
    return f"{PLANEN}Heute {stunde} Uhr" if stunde else f"{PLANEN}Morgen {min(POSTZEITEN)} Uhr"


def tasten(zustand):
    """Tasten unter dem Telegram-Eingabefeld, passend zu allem, was gerade offen ist.
    Bewusst keine Knöpfe an der Nachricht: Solche Klicks verwirft Telegram nach 150 Sekunden,
    normale Nachrichten (die diese Tasten senden) bleiben 24 Stunden für den nächsten Lauf liegen."""
    zeilen = []
    for post in zustand["offen"].values():
        nr = post["nr"]
        if not post.get("geplant"):
            zeilen.append([f"{planen_taste()} · {nr}"])
        zeilen += [[f"{POSTEN} · {nr}"], [f"{NUR_BEITRAG} · {nr}", f"{ABLEHNEN} · {nr}"]]
    for nr in dict.fromkeys(p["nr"] for p in zustand["loeschen"].values()):
        zeilen.append(([f"{LOESCHEN} · {nr}"] if facebook_login() else []) + [f"{ERLEDIGT} · {nr}"])
    if not zeilen:
        return json.dumps({"remove_keyboard": True})
    return json.dumps({"keyboard": [[{"text": t} for t in z] for z in zeilen],
                       "resize_keyboard": True, "is_persistent": True})


def meldung(text, zustand=None):
    extra = {"reply_markup": tasten(zustand)} if zustand else {}
    tg("sendMessage", chat_id=env("TELEGRAM_CHAT_ID"), text=text[:4096], **extra)


def git(*args):
    subprocess.run(["git", *args], check=True)


def speichern(zustand):
    ZUSTAND.write_text(json.dumps(zustand, ensure_ascii=False, indent=1), encoding="utf-8")
    BILDER.mkdir(exist_ok=True)
    git("add", "zustand.json", "bilder")
    if subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode:
        git("commit", "-m", "Stand aktualisiert")
        git("pull", "--rebase")
        git("push")


# ---------- Fahrzeugdaten und Texte ----------
def alle_fahrzeuge():
    alle = []
    for skip in range(0, 5000, 100):
        r = requests.get(f"{API}&limit=100&skip={skip}", timeout=60)
        r.raise_for_status()
        j = r.json()
        alle += j["data"]
        if len(alle) >= j["total"]:
            break
        if not j["data"]:
            raise RuntimeError("Die Fahrzeugliste der Webseite ist unvollständig.")
    if not alle:  # sonst würden alle Fahrzeuge als verkauft gelten
        raise RuntimeError("Die Fahrzeugliste der Webseite ist leer.")
    return alle


def nur_export(v):
    """Fahrzeuge, die laut Beschreibung nur an Gewerbe/Export gehen, werden nicht beworben.
    Der Hinweis „NETTO EXPORT MÖGLICH“ zählt nicht dazu, diese Fahrzeuge sind für alle da."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", v.get("descriptionHTML") or ""))
    return bool(v.get("isExportOnly") or re.search(r"\ban\s+(Gewerbe|Händler|Export)", text, re.I))


def verfuegbar(v):
    return bool(v.get("deliveryDays") == 0 and v.get("isInStock") and not v.get("reservedUntil") and v.get("images")
                and not nur_export(v))


def de(n, stellen=0):
    return f"{n:,.{stellen}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def eur(n):
    return de(n) + ",- €"


def daten(v):
    teile = [t.strip() for t in v["title"].split("|") if t.strip()]
    w = v.get("wltp") or {}
    wltp = ""
    if w.get("consumptionAverage") is not None and w.get("emissionAverage") is not None and v.get("co2ClassCombined"):
        wltp = (f"WLTP komb.: {str(w['consumptionAverage']).replace('.', ',')} l/100km · "
                f"CO₂ komb.: {w['emissionAverage']} g/km · CO₂-Klasse: {v['co2ClassCombined']}")
    # priceOriginal ist mal der Neupreis, mal nur der frühere Angebotspreis. UPE nur, wenn es der Neupreis ist.
    alt = v.get("priceOriginal") or 0
    upe = alt if alt > v["price"] * 1.02 and abs(alt - (v.get("priceRetail") or 0)) < 1 else 0
    f = v.get("financing") or {}
    pflicht = ("monthlyRate", "paybackPeriod", "netCreditSum", "nominalPercentageRate",
               "annualPercentageRate", "grossCreditSum", "infoHTML")
    return dict(
        name=f"{v['manufacturerName']} {v['modelName']} {teile[0] if teile else ''}".strip(),
        extras=" | ".join(teile[1:]),
        steuer=("differenzbesteuert nach § 25a UStG" if v.get("vatMode") == "DIFFERENTIAL"
                else "inkl. 19% MwSt."),
        wltp=wltp,
        upe=upe,
        fin=f if all(f.get(k) for k in pflicht) else None,
        ez="EZ " + ".".join(reversed(v["registration"].split("-"))) if v.get("registration") else "",
        km=de(v.get("mileage", 0)) + " km",
        ps=f"{round(v.get('enginePower', 0) * 1.35962)} PS",
        art={"USED": "Gebrauchtfahrzeug", "USED_ONEYEAR": "Jahreswagen",
             "ONEDAYREGISTRATION": "Tageszulassung", "NEW": "Neuwagen"}.get(v.get("usageState"), ""),
        getriebe={"AUTOMATIC": "Automatik", "MANUAL": "Schaltgetriebe"}.get(v.get("gearboxType"), ""),
        sprit={"PETROL": "Benzin", "PETROL_E10": "Benzin (E10)", "DIESEL": "Diesel"}.get(v.get("engineType"), ""),
    )


def zeile(*teile):
    return " · ".join(t for t in teile if t)


def block(*zeilen):
    return "\n".join(z for z in zeilen if z)


# Kürzel aus dem Fahrzeugtitel, die im Beitragstext ausgeschrieben werden
AUSSTATTUNG = [
    (r"AHK|ANHÄNGERKUPPLUNG", "Anhängerkupplung"), (r"7-SITZER", "7 Sitze"), (r"HUD", "Head-up-Display"),
    (r"ACC", "Abstandstempomat"), (r"RFK|RF-KAM", "Rückfahrkamera"), (r"PDC", "Einparkhilfe"),
    (r"NAVI", "Navi"), (r"CARPLAY", "Apple CarPlay"), (r"LNKRD", "Lenkradheizung"), (r"SHZ", "Sitzheizung"),
    (r"WSS", "beheizbare Frontscheibe"), (r"ADAPTIV LED", "adaptives LED-Licht"), (r"BI-XENON", "Bi-Xenon-Licht"),
    (r"SOUND", "Soundsystem"), (r"PANO", "Panoramadach"), (r"FLÜGELTÜREN", "Flügeltüren"),
    (r"(\d)J-GARANTIE", r"\1 Jahre Garantie"),
]
# Einstiegssätze mit passendem Emoji. {a} = Auto, {km} = Kilometerstand, {ps} = Leistung
SPRUECHE = {
    "tageszulassung": ["✨ Tageszulassung mit nur {km} auf der Uhr: {a}.",
                       "🔑 Nur {km} gelaufen und sofort startklar: {a}.",
                       "🎉 Fast noch Neuwagenduft: {a} mit gerade mal {km}."],
    "sport": ["🔥 {ps} warten auf dich: {a}.", "🏁 Einsteigen, starten, grinsen: {a} mit {ps}."],
    "guenstig": ["💶 Kleiner Preis, sofort mobil: {a}.", "👍 Ehrliches Auto für kleines Geld: {a}."],
    "suv": ["🚙 Hoch sitzen, entspannt ankommen: {a}.", "🏔️ Bereit für Alltag und Abenteuer: {a}.",
            "🌲 Stadt, Land, Bayerischer Wald: {a}."],
    "kombi": ["🧳 Einpacken, einsteigen, losfahren: {a}.", "🐕 Platz für alles, was mitmuss: {a}.",
              "🛣️ Gemacht für die lange Strecke: {a}."],
    "van": ["👨‍👩‍👧‍👦 Platz für die ganze Familie: {a}.", "🏕️ Alle an Bord und los: {a}."],
    "kompakt": ["🏙️ Wendig in der Stadt, entspannt auf dem Land: {a}.", "😎 Kompakt, praktisch, sofort da: {a}.",
                "🚗 Dein neuer Begleiter für jeden Tag: {a}."],
}


def kurztext(v, d, runde=0):
    """Zwei kurze Sätze mit genau einem Emoji, passend zu Fahrzeugart und Ausstattung."""
    art = " ".join(v.get("categories") or [])
    if v.get("mileage", 0) < 1000:
        gruppe = "tageszulassung"
    elif v.get("enginePower", 0) >= 147:
        gruppe = "sport"
    elif v["price"] < 7000:
        gruppe = "guenstig"
    else:
        gruppe = next((g for k, g in (("OFFROAD", "suv"), ("VAN", "van"), ("ESTATECAR", "kombi")) if k in art), "kompakt")
    saetze = SPRUECHE[gruppe]
    nummer = int("".join(c for c in v["internalNumber"] if c.isdigit()) or 0)
    satz = saetze[(nummer + runde) % len(saetze)].format(a=f"{v['manufacturerName']} {v['modelName']}", km=d["km"], ps=d["ps"])
    extras = []
    for muster, klar in AUSSTATTUNG:
        m = re.search(rf"\b(?:{muster})", d["extras"].upper())
        if m:
            extras.append(m.expand(klar))
    extras = extras[:3]
    mit = " und ".join(filter(None, [", ".join(extras[:-1]), extras[-1]])) if extras else ""
    return satz + (f"\nMit dabei: {mit}." if mit else "")


def fahrzeuglink(v):
    """Direkter Link zum Fahrzeug aus der Sitemap der Webseite, dazu True, wenn er dort wirklich steht."""
    nr = v["internalNumber"]
    try:
        r = requests.get(WEBSEITE + "/sitemap.xml", timeout=60)
        r.raise_for_status()
        m = re.search(rf"<loc>\s*([^<\s]+/{re.escape(nr)}/?)\s*</loc>", r.text)
        if m:
            return html.unescape(m[1]), True
    except requests.RequestException:
        pass
    # Ganz neue Fahrzeuge stehen evtl. noch nicht in der Sitemap: Link nach demselben Muster bauen
    def teil(t):
        for a, b in zip("äöüÄÖÜß", ("ae", "oe", "ue", "Ae", "Oe", "Ue", "ss")):
            t = t.replace(a, b)
        return re.sub(r"[^A-Za-z0-9]+", "-", t).strip("-")
    marke = v["manufacturerName"]
    return f"{WEBSEITE}/angebote/{teil(marke)}/{teil(marke + ' ' + v['modelName'] + ' ' + v['title'])}/{nr}/", False


def beitragstext(v, runde=0, link=""):
    d = daten(v)
    f = d["fin"]
    finanz = ""
    if f:
        finanz = block(
            "² Finanzierungsbeispiel: " + zeile(
                f"monatliche Rate {de(f['monthlyRate'], 2)} €",
                f"Laufzeit {f['paybackPeriod']} Monate",
                f"Anzahlung {de(f.get('initialPayment') or 0, 2)} €",
                f"Nettodarlehensbetrag {de(f['netCreditSum'], 2)} €",
                f"gebundener Sollzins p. a. {de(f['nominalPercentageRate'], 2)} %",
                f"effektiver Jahreszins {de(f['annualPercentageRate'], 2)} %",
                f"Schlussrate {de(f['finalPayment'], 2)} €" if f.get("finalPayment") else "",
                f"Gesamtbetrag {de(f['grossCreditSum'], 2)} €"),
            f["infoHTML"].strip(),
            "Achtung! Kreditaufnahme kostet Geld.")
    tags = ["afk_automobile", v["manufacturerName"], v["modelName"], d["art"], "Straubing"]
    tags = ["".join(c for c in t if c.isalnum() or c == "_") for t in tags]
    return "\n\n".join(x for x in [
        kurztext(v, d, runde),
        block(zeile(d["ez"], d["km"], d["ps"], d["getriebe"]),
              f"Barpreis: {eur(v['price'])}, {d['steuer']}",
              f"UPE: {eur(d['upe'])} ¹" if d["upe"] else ""),
        f"Alle Infos, Bilder und Anfrage: {link}" if link
        else f"Infos und Probefahrt: www.afkonline.de, Nr. {v['internalNumber']}",
        " ".join(dict.fromkeys("#" + t for t in tags if t)),
        d["wltp"],
        "¹ Ehemaliger Neupreis (Unverbindliche Preisempfehlung des Herstellers am Tag der Erstzulassung). "
        "Preisvorteil und Ersparnis errechnen sich gegenüber diesem Neupreis." if d["upe"] else "",
        finanz,
    ] if x)


# ---------- Bilder ----------
DUNKEL = "#16181b"
CSS = f"""*{{box-sizing:border-box}}
body{{margin:0;width:1080px;overflow:hidden;background:{DUNKEL};color:#fff;
font-family:Arial,'Liberation Sans',sans-serif;display:flex;flex-direction:column}}
.foto{{position:relative;width:1080px;height:810px;flex:none}}
.foto img{{width:100%;height:100%;object-fit:contain;display:block}}
.feld{{flex:1;min-height:0;display:flex;flex-direction:column;justify-content:center;padding:0 50px}}
.name{{font-weight:bold;white-space:nowrap}}
.grau{{color:#c4c8cd}}
.rate{{position:absolute;left:0;bottom:36px;background:{DUNKEL};font:bold 42px Arial,'Liberation Sans';padding:18px 28px 18px 50px}}
.prozent{{background:#fff;color:{DUNKEL};font-weight:bold;padding:3px 14px;margin-left:16px}}
.werte{{display:grid;grid-template-columns:1fr 1fr;gap:22px 30px;margin:34px 0}}
.werte small{{display:block;font-size:26px;color:#9aa0a6;margin-bottom:4px}}
.werte b{{font-size:38px}}"""
# Lange Zeilen verkleinern, bis sie in die Breite passen
PASSEND = """document.querySelectorAll('.name').forEach(e => {
  let g = parseFloat(getComputedStyle(e).fontSize);
  while (e.scrollWidth > e.clientWidth && g > 24) e.style.fontSize = (--g) + 'px'; })"""


def titelbild(v, d, foto):
    e, f, upe = html.escape, d["fin"], d["upe"]
    rate = f'<div class="rate">mtl. ca. {de(f["monthlyRate"])},- € ²</div>' if f else ""
    warnung = '<div style="font-weight:bold;font-size:27px;margin-bottom:10px">Achtung! Kreditaufnahme kostet Geld.</div>' if f else ""
    streich = (f'<div class="grau" style="font-size:36px;margin-top:14px"><s style="text-decoration-color:#e33">{eur(upe)} ¹</s>'
               f'<span class="prozent">-{round((1 - v["price"] / upe) * 100)}%</span></div>') if upe else ""
    wltp = f'<div class="grau" style="font-size:25px;margin-top:14px">{e(d["wltp"])}</div>' if d["wltp"] else ""
    return f"""<div class="foto"><img src="{foto}">{rate}</div>
<div class="feld">{warnung}<div class="name" style="font-size:52px">{e(d['name'])}</div>
<div class="grau name" style="font-size:31px;font-weight:normal;margin-top:8px">{e(zeile(d['ez'], d['km'], d['ps'], d['getriebe']))}</div>
{streich}<div style="margin-top:8px"><b style="font-size:84px">{eur(v['price'])}</b>
<span class="grau" style="font-size:27px;margin-left:14px">{e(d['steuer'])}</span></div>{wltp}</div>"""


def fotobild(foto):
    """Nur das Foto: vollständig, ohne Text, auf demselben dunklen Grund wie das Titelbild."""
    return f'<img src="{foto}" style="width:1080px;height:1350px;object-fit:contain">'


def statusbild(v, d, foto):
    """WhatsApp-Status: Beschreibung steht im Bild. Oben und unten bleibt Platz für die WhatsApp-Bedienung."""
    e = html.escape
    felder = [("Erstzulassung", d["ez"].removeprefix("EZ ")), ("Kilometerstand", d["km"]), ("Leistung", d["ps"]),
              ("Getriebe", d["getriebe"]), ("Kraftstoff", d["sprit"]), ("Farbe", v.get("exteriorColorName") or "")]
    werte = "".join(f"<div><small>{n}</small><b>{e(w)}</b></div>" for n, w in felder if w)
    extras = f'<div class="grau name" style="font-weight:normal;font-size:34px;margin-top:10px">{e(d["extras"])}</div>' if d["extras"] else ""
    wltp = f'<div class="grau" style="font-size:26px;margin-top:20px">{e(d["wltp"])}</div>' if d["wltp"] else ""
    return f"""<div style="height:140px"></div>
<div class="foto"><img src="{foto}"></div>
<div class="feld" style="justify-content:flex-start;padding-top:36px"><div class="name" style="font-size:56px">{e(d['name'])}</div>{extras}
<div class="werte">{werte}</div>
<div><b style="font-size:92px">{eur(v['price'])}</b></div>
<div class="grau" style="font-size:28px">{e(d['steuer'])}</div>{wltp}</div>"""


def seite(v, nr, story=False, titel=False):
    d = daten(v)
    hoehe = 1920 if story else 1350
    foto = html.escape(v["images"][nr - 1]["full"])
    if story:
        inhalt = statusbild(v, d, foto)
    elif titel:
        inhalt = titelbild(v, d, foto)
    else:
        inhalt = fotobild(foto)
    return (f'<!doctype html><meta charset="utf-8"><style>{CSS}body{{height:{hoehe}px}}</style>'
            f'<body>{inhalt}<script>{PASSEND}</script></body>'), hoehe


def bilder_erzeugen(v, runde=0):
    from playwright.sync_api import sync_playwright
    BILDER.mkdir(exist_ok=True)
    stamm = "".join(c for c in v["internalNumber"] if c.isalnum()) + f"-{int(time.time())}"
    fotos = [n for n in FOTOS if n <= len(v["images"])]
    titelfotos = [n for n in TITELFOTOS if n in fotos]
    titel = titelfotos[runde % len(titelfotos)]
    fotos.sort(key=lambda n: n != titel)  # Titelfoto nach vorn, Rest bleibt in der Reihenfolge
    auftraege = [(n, False) for n in fotos] + [(titel, True)]
    dateien = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for nr, story in auftraege:
            inhalt, hoehe = seite(v, nr, story, titel=nr == titel)
            page = browser.new_page(viewport={"width": 1080, "height": hoehe})
            page.set_content(inhalt, wait_until="networkidle", timeout=60000)
            if not page.evaluate("[...document.images].every(i => i.complete && i.naturalWidth)"):
                raise Unvollstaendig(f"{v['internalNumber']}: Foto {nr} konnte nicht geladen werden.")
            datei = BILDER / f"{stamm}-{'status' if story else nr}.jpg"
            page.screenshot(path=str(datei), type="jpeg", quality=92)
            page.close()
            dateien.append(datei.as_posix())
        browser.close()
    return dateien


# ---------- Instagram ----------
def facebook_login():
    """Token aus dem Facebook-Login beginnen mit EA. Nur damit gehen Facebook-Beiträge und das Löschen."""
    return env("INSTAGRAM_TOKEN").startswith("EA")


def ig(methode, pfad, dateien=None, **werte):
    server = "graph.facebook.com" if facebook_login() else "graph.instagram.com"
    werte.setdefault("access_token", env("INSTAGRAM_TOKEN"))
    ziel = {"data": werte} if methode == "POST" else {"params": werte}
    return antwort(requests.request(methode, f"https://{server}/v26.0/{pfad}", timeout=90, files=dateien, **ziel),
                   "Meta" if facebook_login() else "Instagram")


def konto():
    """Instagram-Konto und, falls verbunden, die Facebook-Seite mit ihrem eigenen Token."""
    if not facebook_login():
        return {"ig": ig("GET", "me", fields="user_id")["user_id"]}
    felder = "id,name,access_token,instagram_business_account{id,username}"
    try:
        seiten = ig("GET", "me/accounts", fields=felder)["data"]
    except RuntimeError:  # das Token gehört direkt zur Seite statt zu einer Person
        seiten = [ig("GET", "me", fields="id,name,instagram_business_account{id,username}")]
    for s in seiten:
        if s.get("instagram_business_account", {}).get("username") == "afk_automobile":
            return {"ig": s["instagram_business_account"]["id"], "seite": s["id"], "name": s.get("name", ""),
                    "seitentoken": s.get("access_token") or env("INSTAGRAM_TOKEN")}
    raise RuntimeError("Instagram: afk_automobile ist mit keiner freigegebenen Facebook-Seite verbunden.")


def warte(container):
    for _ in range(30):
        status = ig("GET", container, fields="status_code")["status_code"]
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            break
        time.sleep(5)
    raise RuntimeError("Instagram konnte ein Bild nicht verarbeiten.")


def bild_url(datei):
    return f"https://raw.githubusercontent.com/{env('GITHUB_REPOSITORY')}/{env('GITHUB_REF_NAME')}/{datei}"


def beitrag_vorbereiten(ich, post):
    teile = []
    for datei in post["bilder"]:
        teil = ig("POST", f"{ich}/media", image_url=bild_url(datei), is_carousel_item="true")["id"]
        warte(teil)
        teile.append(teil)
    container = ig("POST", f"{ich}/media", media_type="CAROUSEL", children=",".join(teile), caption=post["cap"])["id"]
    warte(container)
    return container


def story_posten(ich, post):
    container = ig("POST", f"{ich}/media", media_type="STORIES", image_url=bild_url(post["status"]))["id"]
    warte(container)
    ig("POST", f"{ich}/media_publish", creation_id=container)


def facebook_posten(k, post):
    """Titelbild, zwei weitere Fotos und ein Innenfoto als ein Beitrag auf der Facebook-Seite.
    Die Bilder werden direkt hochgeladen, weil Facebook sie von GitHub nicht zuverlässig abholt."""
    fotos = [ig("POST", f"{k['seite']}/photos", published="false", access_token=k["seitentoken"],
                dateien={"source": (Path(b).name, Path(b).read_bytes(), "image/jpeg")})["id"]
             for b in post["bilder"][:4]]
    return ig("POST", f"{k['seite']}/feed", message=post.get("fb_text") or post["cap"], access_token=k["seitentoken"],
              attached_media=json.dumps([{"media_fbid": f} for f in fotos]))["id"]


def facebook_nachholen(zustand, aktuell):
    """Holt Facebook-Beiträge nach, die Meta abgelehnt hat (höchstens drei Versuche)."""
    for media_id, post in list(zustand["facebook_offen"].items()):
        nr, online = post["nr"], zustand["gepostet"].get(media_id)
        v = aktuell.get(nr)
        if not online or not v or stand(v) != online.get("stand"):  # verkauft, geändert oder ersetzt
            del zustand["facebook_offen"][media_id]
            continue
        try:
            k = konto()
            if not k.get("seite"):
                return
            online["facebook"] = facebook_posten(k, post)
        except RuntimeError as fehler:  # Meta hat eindeutig abgelehnt, ein neuer Versuch ist gefahrlos
            post["versuche"] = post.get("versuche", 0) + 1
            if post["versuche"] < 3:
                continue
            meldung(f"⚠️ {nr} konnte nicht auf Facebook gepostet werden: {grund_text(fehler)}")
        except Exception as fehler:  # Ausgang unklar, deshalb nicht wiederholen
            meldung(f"{nr}: Unklar, ob der Facebook-Beitrag online ist ({grund_text(fehler)}). Bitte dort nachsehen.")
        else:
            meldung(f"{nr} ist jetzt auch auf Facebook online. ✅\nhttps://www.facebook.com/{online['facebook']}")
        del zustand["facebook_offen"][media_id]
        speichern(zustand)


def instagram_pruefen(zustand):
    """Prüft die Verbindung und meldet nur, wenn sich etwas geändert hat."""
    vorher = zustand.get("instagram_ok", False)
    try:
        k = konto()
        verbunden = True
    except RuntimeError as fehler:
        verbunden, grund = False, str(fehler)
    except requests.RequestException:
        return  # nur eine Netzstörung
    zustand["instagram_ok"] = verbunden
    heute = heute_datum()
    if verbunden and not vorher:
        zustand["instagram_seit"] = heute
        dazu = f" Die Facebook-Seite „{k['name']}“ auch." if k.get("seite") else ""
        meldung(f"Instagram ist verbunden. ✅{dazu} Ab jetzt schlage ich dir regelmäßig "
                "Fahrzeuge aus dem Bestand vor.")
    elif vorher and not verbunden:
        meldung(f"⚠️ Instagram ist nicht mehr verbunden, das Token muss erneuert werden.\n{grund}")
    elif verbunden and not facebook_login():
        ablauf = datetime.fromisoformat(zustand.setdefault("instagram_seit", heute)) + timedelta(days=50)
        if heute >= ablauf.date().isoformat():
            meldung("⏰ Das Instagram-Token läuft in etwa 10 Tagen ab. Bitte bald ein neues bei GitHub eintragen.")
            zustand["instagram_seit"] = heute


# ---------- Vorschlagen ----------
def heute_datum():
    return jetzt().date().isoformat()


def stand(v):
    """Alle Angaben, bei deren Änderung ein neuer Beitrag vorgeschlagen wird."""
    d, f = daten(v), daten(v)["fin"]
    beschreibung = " ".join(re.sub(r"<[^>]+>", " ", v.get("descriptionHTML") or "").split())
    return {
        "Preis": eur(v["price"]),
        "UPE": eur(d["upe"]) if d["upe"] else "",
        "Finanzierung": (f"{de(f['monthlyRate'], 2)} € mtl., {f['paybackPeriod']} Monate, "
                         f"{de(f['annualPercentageRate'], 2)} % eff.") if f else "",
        "Bezeichnung": block(d["name"], d["extras"]).replace("\n", " | "),
        "Erstzulassung": d["ez"].removeprefix("EZ "),
        "Kilometerstand": d["km"], "Leistung": d["ps"], "Getriebe": d["getriebe"], "Kraftstoff": d["sprit"],
        "Farbe": v.get("exteriorColorName") or "", "Besteuerung": d["steuer"], "Verbrauch": d["wltp"],
        "Beschreibung": hashlib.sha256(beschreibung.encode()).hexdigest()[:12],
        "Ausstattung": hashlib.sha256(" ".join(sorted(
            a["audaris_id"] for a in v.get("equipment") or [] if a)).encode()).hexdigest()[:12],
    }


def unterschiede(alt, neu):
    return [f"{k} wurde geändert" if k in ("Beschreibung", "Ausstattung")
            else f"{k}: {alt.get(k) or 'ohne Angabe'} → {neu[k] or 'ohne Angabe'}"
            for k in neu if alt.get(k) != neu[k]]


def vorschlagen(v, zustand, hinweis="", runde=0, wiederholung=False):
    nr = v["internalNumber"]
    if not daten(v)["wltp"] and v.get("mileage", 0) < 10000:
        raise Unvollstaendig(f"{nr}: WLTP-Werte fehlen.")
    cap = beitragstext(v, runde)
    link, geprueft = fahrzeuglink(v)
    if len(cap) > 2200:
        raise Unvollstaendig(f"{nr}: Text zu lang.")
    dateien = bilder_erzeugen(v, runde)
    if hinweis:
        meldung(hinweis)
    for datei in dateien[:-1]:
        with open(datei, "rb") as f:
            tg("sendPhoto", chat_id=env("TELEGRAM_CHAT_ID"), files={"photo": f})
    meldung(cap)
    meldung("Für deinen WhatsApp-Kanal und Status, Bild und Link:" + ("" if geprueft else
            "\n⚠️ Das Fahrzeug steht noch nicht im Seitenverzeichnis der Webseite. Bitte den Link vorher kurz antippen."))
    with open(dateien[-1], "rb") as f:
        tg("sendPhoto", chat_id=env("TELEGRAM_CHAT_ID"), files={"photo": f}, caption=link)
    # Ein neuer Vorschlag ersetzt ältere, noch offene Vorschläge zum selben Fahrzeug
    zustand["offen"] = {k: p for k, p in zustand["offen"].items() if p["nr"] != nr}
    kennung = str(int(time.time()))
    zustand["offen"][kennung] = {"nr": nr, "cap": cap, "fb_text": beitragstext(v, runde, link),
                                "bilder": dateien[:-1],
                                "status": dateien[-1], "stand": stand(v), "fotos": len(v["images"]),
                                "runde": runde, "wiederholung": wiederholung}
    meldung(f"Fahrzeug {nr} posten? Mit ⏰ geht es zur besten Uhrzeit online, mit ✅ sofort.\n(In den nächsten {WARTEN // 60} Minuten "
            "reagiere ich sofort, danach beim nächsten Lauf, meist innerhalb einer Stunde.)", zustand)


def loeschen_anbieten(zustand, media_id, post, text):
    zustand["loeschen"][media_id] = {"nr": post["nr"], "link": post.get("link", ""), "facebook": post.get("facebook")}
    meldung(text + (" Soll ich ihn löschen?" if facebook_login() else " Bitte lösche ihn in Instagram.") +
            f"\n{post.get('link', '')}", zustand)


# ---------- Verkauft, geändert, nächstes Fahrzeug ----------
def verkauft_melden(alle, zustand):
    """Meldet gepostete oder vorgeschlagene Fahrzeuge, die zwei Läufe hintereinander nicht mehr verfügbar sind."""
    online = {v["internalNumber"]: v for v in alle}
    for kennung, post in [*zustand["offen"].items(), *zustand["gepostet"].items()]:
        nr = post["nr"]
        v = online.get(nr)
        if v and verfuegbar(v):
            post.pop("weg", None)
            continue
        if v and nur_export(v) and kennung in zustand["offen"]:  # sofort zurückziehen, Ersatz darf heute noch kommen
            del zustand["offen"][kennung]
            if zustand.get("tag", {}).get("datum") == heute_datum():
                zustand["tag"]["anzahl"] = max(0, zustand["tag"]["anzahl"] - 1)
            meldung(f"{nr} ist nur für Gewerbe/Export. Der Vorschlag ist zurückgezogen.", zustand)
            continue
        post["weg"] = post.get("weg", 0) + 1
        if post["weg"] != 2:
            continue
        grund = ("steht nicht mehr auf der Webseite und ist vermutlich verkauft" if not v else
                 "ist reserviert" if v.get("reservedUntil") else
                 "ist nur noch für Gewerbe/Export" if nur_export(v) else "ist nicht mehr sofort verfügbar")
        if kennung in zustand["offen"]:
            del zustand["offen"][kennung]
            meldung(f"{nr} {grund}. Der Vorschlag ist zurückgezogen.", zustand)
        else:
            loeschen_anbieten(zustand, kennung, post, f"🏁 {nr} {grund}.\n"
                             "Bitte auch im WhatsApp-Kanal löschen, das kann ich nicht.\nDer Beitrag ist noch online.")


def aenderung_vorschlagen(sofort, zustand):
    """Höchstens ein geändertes Fahrzeug pro Lauf, damit Telegram nicht überläuft."""
    for v in sofort:
        nr = v["internalNumber"]
        posts = [p for p in [*zustand["gepostet"].values(), *zustand["offen"].values()] if p["nr"] == nr and p.get("stand")]
        if not posts:
            continue
        neu = stand(v)
        anders = unterschiede(posts[-1]["stand"], neu)  # letzter bekannter Stand
        vorher, jetzt = posts[-1].get("fotos"), len(v["images"])
        if vorher is None:  # ältere Beiträge ohne gemerkte Fotozahl
            vorher = posts[-1]["fotos"] = jetzt
        if jetzt - vorher >= NEUE_FOTOS:
            anders.append(f"Fotos: {vorher} → {jetzt}")
        if not anders:
            continue
        try:
            vorschlagen(v, zustand, f"🔄 {nr} hat sich geändert:\n" + "\n".join(anders) + "\n\nHier ist der angepasste Beitrag:",
                        runde=posts[-1].get("runde", 0))
            return True
        except Unvollstaendig as fehler:
            meldung(f"🔄 {nr} hat sich geändert:\n" + "\n".join(anders) + f"\n\nKein neuer Vorschlag möglich. {fehler}")
            posts[-1]["stand"], posts[-1]["fotos"] = neu, len(v["images"])
    return False


def neue_fahrzeuge(sofort, zustand):
    """Noch nie gepostete Fahrzeuge, die neuesten zuerst."""
    erledigt = {p["nr"] for p in [*zustand["offen"].values(), *zustand["gepostet"].values()]} | set(zustand["abgelehnt"])
    return [v for v in sorted(sofort, key=lambda v: v.get("vehicleCreatedAt") or "", reverse=True)
            if v["internalNumber"] not in erledigt and zustand["zurueckgestellt"].get(v["internalNumber"]) != stand(v)]


def tage_seit(datum, tag):
    return (datetime.fromisoformat(tag) - datetime.fromisoformat((datum or "2000-01-01")[:10])).days


def reihenfolge(sofort, zustand, tag, zeit):
    """Fahrzeuge für einen Platz im Plan als Paare (Fahrzeug, letzter Beitrag oder None), das passendste zuerst.
    Normal kommen Neuzugänge zuerst. Die Plätze aus FUER_ALTE gehören Fahrzeugen mit langer Standzeit,
    damit sie auch bei vielen Neuzugängen drankommen."""
    aktuell = {v["internalNumber"]: v for v in sofort}
    offen = {p["nr"] for p in zustand["offen"].values()}
    neue = neue_fahrzeuge(sofort, zustand)
    alte = [aktuell[p["nr"]] | {"beitrag": p} for p in sorted(zustand["gepostet"].values(), key=lambda p: p["datum"])
            if p["nr"] in aktuell and p["nr"] not in offen and tage_seit(p["datum"], tag) >= WIEDERHOLEN
            and tage_seit(aktuell[p["nr"]].get("vehicleCreatedAt"), tag) >= STANDZEIT]
    alte = [(v, v.pop("beitrag")) for v in alte]
    paare = [(v, None) for v in neue]
    if (datetime.fromisoformat(tag).weekday(), zeit) in FUER_ALTE:
        lange = [(v, None) for v in reversed(neue) if tage_seit(v.get("vehicleCreatedAt"), tag) >= STANDZEIT]
        return lange + alte + [p for p in paare if p not in lange]
    return paare + alte


def postzeiten(wochentag, neue):
    """Postzeiten eines Tages, je nachdem wie viele Fahrzeuge noch nie gepostet wurden."""
    if not neue and wochentag in PAUSE_OHNE_NEUE:
        return []
    return sorted(WOCHE[wochentag][:2 if neue >= VIELE_NEUE else 1])


def tagesvorschlag(sofort, zustand):
    if not zustand.get("instagram_ok") or len(zustand["offen"]) >= MAX_OFFEN:
        return False
    neue = neue_fahrzeuge(sofort, zustand)
    if zustand.get("tag", {}).get("datum") != heute_datum():
        zustand["tag"] = {"datum": heute_datum(), "anzahl": 0}
    # Die Zeiten gelten für den ganzen Tag, auch wenn der erste Vorschlag die Zahl der neuen verringert
    zeiten = zustand["tag"].setdefault("zeiten", postzeiten(jetzt().weekday(), len(neue)))
    if zustand["tag"]["anzahl"] >= sum(jetzt().hour >= POSTZEITEN[z] for z in zeiten):
        return False
    for v, post in reihenfolge(sofort, zustand, heute_datum(), zeiten[zustand["tag"]["anzahl"]]):
        nr = v["internalNumber"]
        if not post:
            try:
                vorschlagen(v, zustand)
                zustand["tag"]["anzahl"] += 1
                return True
            except Unvollstaendig as fehler:  # erst wieder versuchen, wenn sich die Daten ändern
                zustand["zurueckgestellt"][nr] = stand(v)
                meldung(f"{fehler} Ich überspringe das Fahrzeug, bis sich die Daten ändern.")
                continue
        tage = tage_seit(post["datum"], heute_datum())
        try:
            vorschlagen(v, zustand, f"🔁 {nr} ist noch nicht verkauft, der letzte Beitrag ist {tage} Tage her. "
                        "Hier ist eine neue Variante:", runde=post.get("runde", 0) + 1, wiederholung=True)
            zustand["tag"]["anzahl"] += 1
            return True
        except Unvollstaendig as fehler:
            post["datum"] = heute_datum()
            meldung(f"{nr} konnte nicht erneut vorgeschlagen werden. {fehler}")
    return False


def wochenplan(sofort, zustand):
    """Montags eine Übersicht, was in dieser Woche voraussichtlich vorgeschlagen wird."""
    heute = datetime.fromisoformat(heute_datum())
    if heute.weekday() or jetzt().hour < 8 or zustand.get("wochenplan") == heute_datum() or not zustand.get("instagram_ok"):
        return
    zustand["wochenplan"] = heute_datum()
    dran, zeilen = set(), []
    anzahl_neue = rest = len(neue_fahrzeuge(sofort, zustand))
    for i, name in enumerate(("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")):
        tag = (heute + timedelta(days=i)).date().isoformat()
        for zeit in postzeiten(i, rest):
            v, post = next((p for p in reihenfolge(sofort, zustand, tag, zeit) if p[0]["internalNumber"] not in dran),
                           (None, None))
            if v:
                rest -= not post
                dran.add(v["internalNumber"])
                zeilen.append(f"{name} {zeit} Uhr {'🔁' if post else '🆕'} {daten(v)['name']} ({v['internalNumber']})")
    meldung(f"📅 Plan für diese Woche\nNoch nie gepostet: {anzahl_neue} von {len(sofort)} Fahrzeugen\n\n"
            + ("\n".join(zeilen) or "Diese Woche ist nichts dran.")
            + "\n\n🆕 erster Beitrag, 🔁 Wiederholung mit anderem Foto und Text. Neuzugänge rutschen nach vorn. "
            "Du bekommst jeden Vorschlag wie gewohnt zur Freigabe.")


# ---------- Antworten aus Telegram ----------
def planen(post, aktion, gesendet, zustand):
    """Merkt die Postzeit von der Taste. „Heute“ zählt ab dem Tippen, nicht ab dem Lauf, der es verarbeitet."""
    tag, stunde = re.fullmatch(r"(Heute|Morgen) (\d+) Uhr", aktion.removeprefix(PLANEN)).groups()
    ziel = datetime.fromtimestamp(gesendet, ZoneInfo("Europe/Berlin")).replace(hour=int(stunde), minute=0, second=0, microsecond=0)
    if tag == "Morgen":
        ziel += timedelta(days=1)
    post["geplant"] = ziel.isoformat()
    if ziel > jetzt():
        meldung(f"{post['nr']} geht {'heute' if ziel.date() == jetzt().date() else 'morgen'} um {stunde} Uhr online. ⏰\n"
                "Bis dahin kannst du ihn noch sofort posten oder ablehnen.", zustand)


def naechste_postzeit(zustand):
    zeiten = [datetime.fromisoformat(p["geplant"]) for p in zustand["offen"].values() if p.get("geplant")]
    return (min(zeiten) - jetzt()).total_seconds() if zeiten else None


def geplante_posten(zustand):
    for kennung, post in list(zustand["offen"].items()):
        if post.get("geplant") and datetime.fromisoformat(post["geplant"]) <= jetzt():
            del post["geplant"]  # bei einem Fehler bleibt der Vorschlag offen, aber ohne Termin
            freigeben(post, kennung, zustand, True)
            speichern(zustand)


def freigeben(post, kennung, zustand, mit_story):
    nr = post["nr"]
    if not zustand.get("instagram_ok"):
        meldung(f"Instagram ist noch nicht verbunden. {nr} bleibt offen, du kannst später noch einmal tippen.", zustand)
        return
    try:  # frisch abfragen, der Lauf kann schon über eine Stunde alt sein
        v = next((v for v in alle_fahrzeuge() if v["internalNumber"] == nr and verfuegbar(v)), None)
    except Exception as fehler:
        meldung(f"{nr} nicht gepostet, die Webseite antwortet nicht ({grund_text(fehler)}).\n"
                "Der Vorschlag bleibt offen, tippe später noch einmal.", zustand)
        return
    if not v or stand(v) != post.get("stand"):  # nie mit veraltetem Preis posten
        meldung(f"{nr} ist inzwischen geändert oder nicht mehr verfügbar und wurde nicht gepostet. Ich melde mich dazu.", zustand)
        return
    del zustand["offen"][kennung]
    speichern(zustand)  # zuerst merken, damit nichts doppelt gepostet wird
    try:
        k = konto()
        ich = k["ig"]
        container = beitrag_vorbereiten(ich, post)
    except Exception as fehler:  # hier ist noch nichts online
        zustand["offen"][kennung] = post
        meldung(f"{nr} nicht gepostet: {grund_text(fehler)}\nDer Vorschlag bleibt offen, tippe später noch einmal.", zustand)
        return
    try:
        media_id = ig("POST", f"{ich}/media_publish", creation_id=container)["id"]
    except Exception as fehler:
        meldung(f"{nr}: Unklar, ob der Beitrag online ist ({grund_text(fehler)}). Bitte auf Instagram nachsehen.", zustand)
        return
    try:
        link = ig("GET", media_id, fields="permalink").get("permalink", "")
    except Exception:
        link = ""
    alte = {m: p for m, p in zustand["gepostet"].items() if p["nr"] == nr}
    zustand["gepostet"] = {m: p for m, p in zustand["gepostet"].items() if p["nr"] != nr}
    zustand["gepostet"][media_id] = {"nr": nr, "link": link, "stand": post.get("stand"), "datum": heute_datum(),
                                      "fotos": post.get("fotos"),
                                      "runde": post.get("runde", 0)}
    story = ""
    if mit_story and post.get("status"):
        try:
            story_posten(ich, post)
            story = " Die Story auch."
        except Exception as fehler:
            story = f"\n⚠️ Die Story hat nicht geklappt: {grund_text(fehler)}"
    if k.get("seite"):
        try:
            zustand["gepostet"][media_id]["facebook"] = facebook_posten(k, post)
            story += " Auf Facebook auch."
        except Exception as fehler:
            story += f"\n⚠️ Facebook hat nicht geklappt: {grund_text(fehler)}"
            if isinstance(fehler, RuntimeError):
                zustand["facebook_offen"][media_id] = {f: post.get(f) for f in ("nr", "cap", "fb_text", "bilder")}
                story += "\nIch versuche es beim nächsten Lauf noch einmal."
    meldung(f"{nr} ist auf Instagram online. ✅{story}\n{link}".strip(), zustand)
    for alt_id, p in alte.items():
        loeschen_anbieten(zustand, alt_id, p, f"Der alte Beitrag zu {nr} ist noch online.")


def grund_text(fehler):
    return str(fehler) if isinstance(fehler, RuntimeError) else type(fehler).__name__


def ablehnen(post, kennung, zustand):
    nr = post["nr"]
    del zustand["offen"][kennung]
    schon_online = [p for p in zustand["gepostet"].values() if p["nr"] == nr]
    for p in schon_online:  # dieselbe Änderung nicht noch einmal vorschlagen
        p["stand"], p["fotos"] = post.get("stand"), post.get("fotos")
        if post.get("wiederholung"):  # erst nach der nächsten Frist wieder fragen
            p["datum"] = heute_datum()
    if not schon_online and zustand.get("instagram_ok"):  # vor dem Start zählt Ablehnen nur als Test
        zustand["abgelehnt"].append(nr)
    meldung(f"{nr} abgelehnt.", zustand)


def aufraeumen(nr, zustand, loeschen):
    """Beiträge zu verkauften oder ersetzten Fahrzeugen löschen oder abhaken."""
    for media_id in [m for m, p in zustand["loeschen"].items() if p["nr"] == nr]:
        if loeschen:
            try:
                eintrag = zustand["loeschen"][media_id]
                if eintrag.get("facebook"):
                    ig("DELETE", eintrag["facebook"], access_token=konto()["seitentoken"])
                    eintrag["facebook"] = None  # beim nächsten Versuch nicht noch einmal
                ig("DELETE", media_id)
            except Exception as fehler:
                meldung(f"Löschen hat nicht geklappt: {grund_text(fehler)}", zustand)
                continue
        del zustand["loeschen"][media_id]
        zustand["gepostet"].pop(media_id, None)
        meldung(f"Der Beitrag zu {nr} ist gelöscht. 🗑" if loeschen else f"{nr} ist abgehakt.", zustand)


def antwort_verarbeiten(text, gesendet, zustand):
    aktion, _, nr = text.partition(" · ")
    aktion = POSTEN_ALT.get(aktion, aktion)
    plan = re.fullmatch(re.escape(PLANEN) + r"(Heute|Morgen) \d+ Uhr", aktion)
    if aktion in (LOESCHEN, ERLEDIGT):
        aufraeumen(nr, zustand, aktion == LOESCHEN)
    elif plan or aktion in (POSTEN, NUR_BEITRAG, ABLEHNEN):
        kennung = next((k for k, p in zustand["offen"].items() if p["nr"] == nr), None)
        if not kennung:
            meldung(f"Zu {nr} gibt es keinen offenen Vorschlag mehr.", zustand)
        elif aktion == ABLEHNEN:
            ablehnen(zustand["offen"][kennung], kennung, zustand)
        elif plan:
            planen(zustand["offen"][kennung], aktion, gesendet, zustand)
        else:
            zustand["offen"][kennung].pop("geplant", None)
            freigeben(zustand["offen"][kennung], kennung, zustand, aktion == POSTEN)
    elif zustand["offen"] or zustand["loeschen"]:  # jede andere Nachricht holt weggedrückte Tasten zurück
        meldung("Hier sind die Tasten wieder. 👇", zustand)
    else:
        meldung("Gerade ist nichts offen. Der nächste Vorschlag kommt von allein.")


def antworten(zustand, warten=0):
    """Verarbeitet neue Nachrichten und meldet zurück, ob welche dabei waren."""
    geantwortet = False
    for u in tg("getUpdates", offset=zustand["offset"], timeout=warten,
                allowed_updates=json.dumps(["message", "callback_query"])):
        zustand["offset"] = u["update_id"] + 1
        if q := u.get("callback_query"):  # Knöpfe aus älteren Nachrichten
            try:
                tg("answerCallbackQuery", callback_query_id=q["id"], show_alert="true",
                   text="Dieser Knopf ist veraltet. Bitte die Tasten unter dem Eingabefeld benutzen.")
            except RuntimeError:
                pass
        m = u.get("message") or {}
        if str(m.get("from", {}).get("id")) == env("TELEGRAM_CHAT_ID") and m.get("text"):
            antwort_verarbeiten(m["text"].strip(), m.get("date") or time.time(), zustand)
            geantwortet = True
        speichern(zustand)
    return geantwortet


def auf_antwort_warten(zustand, wach):
    """Reagiert eine Zeit lang sofort und bleibt vor einer Postzeit wach, damit der Beitrag pünktlich kommt."""
    ende = time.time() + (WARTEN if wach else 0)
    while zustand["offen"]:
        geplante_posten(zustand)
        rest = naechste_postzeit(zustand)
        bald = rest is not None and rest <= VORLAUF
        if time.time() >= ende and not bald:
            break
        antworten(zustand, warten=max(1, min(50, int(rest) + 1)) if bald else 50)


def main():
    zustand = json.loads(ZUSTAND.read_text(encoding="utf-8")) if ZUSTAND.exists() else {}
    zustand.pop("bekannt", None)
    zustand.setdefault("offset", 0)
    zustand.setdefault("abgelehnt", [])
    for feld in ("offen", "gepostet", "loeschen", "zurueckgestellt", "facebook_offen"):
        zustand.setdefault(feld, {})
    instagram_pruefen(zustand)
    alle = alle_fahrzeuge()
    sofort = [v for v in alle if verfuegbar(v)]
    aktuell = {v["internalNumber"]: v for v in sofort}
    facebook_nachholen(zustand, aktuell)
    da = antworten(zustand)  # er ist gerade am Handy, also danach noch kurz auf Antworten warten
    wunsch = env("FAHRZEUGNUMMER").upper()
    if wunsch:
        neu = False
        v = next((v for v in sofort if v["internalNumber"].upper() == wunsch), None)
        if v:
            try:
                vorschlagen(v, zustand)
                neu = True
            except Unvollstaendig as fehler:
                meldung(str(fehler))
        else:
            meldung(f"{wunsch} ist nicht als sofort lieferbar online oder nur für Gewerbe/Export.")
    else:
        wochenplan(sofort, zustand)
        verkauft_melden(alle, zustand)
        neu = aenderung_vorschlagen(sofort, zustand) or tagesvorschlag(sofort, zustand)
    speichern(zustand)
    auf_antwort_warten(zustand, neu or da)
    speichern(zustand)


if __name__ == "__main__":
    main()
