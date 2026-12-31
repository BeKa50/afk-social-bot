"""AFK Social Media Bot für GitHub Actions.
Jeder Lauf: 1) Antworten aus Telegram abarbeiten  2) verkaufte Fahrzeuge melden
3) geänderte Fahrzeuge oder das nächste Fahrzeug des Tages vorschlagen  4) kurz auf Antwort warten.
"""
import hashlib, html, json, os, re, subprocess, tempfile, time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import requests
import app_anbindung as app
import stile
import vergleich

API = ("https://api.x.aks-prod.audaris.net/v1/clients/1927/website-vehicles"
       "?website=62e12435396dabc9d706cf9f")
NEUE_FOTOS = 5                    # ab so vielen zusätzlichen Fotos im Inserat gibt es einen neuen Vorschlag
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
REEL_TAGE = [1, 3, 6]             # Di, Do und So ist der letzte Vorschlag des Tages ein Reel statt eines Bilderbeitrags
REEL_FOTOS = 25                   # Fahrzeuge mit weniger Fotos kommen an diesen Plätzen erst zuletzt dran
VERGLEICH_TAGE = [0, 2, 5]        # Mo, Mi und Sa ist der letzte Vorschlag des Tages ein Duell oder Vergleich mehrerer Autos
DUELL_REEL_TAGE = [5]             # an diesen Vergleichstagen kommt ein Duell als Reel
ABSTAND = 2                       # weniger Stunden dürfen nicht zwischen zwei Beiträgen liegen, sonst nehmen sie sich Reichweite
MAX_OFFEN = 4                     # so viele Vorschläge dürfen höchstens unbeantwortet sein
WARTEN = 15 * 60                  # so lange reagiert der Bot nach einem Vorschlag sofort (Sekunden)
PLANEN = "⏰ "                    # Beispiel: „⏰ Heute 19 Uhr · S.21085“
POSTEN, NUR_BEITRAG, ABLEHNEN = "✅ Sofort: Beitrag + Story", "Sofort: nur Beitrag", "❌ Ablehnen"
POSTEN_ALT = {"✅ Beitrag + Story": POSTEN, "Nur Beitrag": NUR_BEITRAG}  # Tasten, die noch im Handy liegen
LOESCHEN, ERLEDIGT = "🗑 Beitrag löschen", "👌 Erledigt"
MENUE, ZURUECK = "☰ Menü", "⬅️ Zur Freigabe"
BERICHT, DREHBUCH, FAHRZEUG = "📊 Bericht senden", "📝 Drehbücher", "🚗 Fahrzeug posten"
PLAN, OFFEN, KONTEN, HILFE = "📅 Plan", "📋 Was ist offen?", "👀 Konten", "❓ Hilfe"
HAUPTMENUE = [[BERICHT, DREHBUCH], [FAHRZEUG, PLAN], [OFFEN, KONTEN], [HILFE]]
BEFEHLE = {"menu": MENUE, "bericht": BERICHT, "drehbuch": DREHBUCH, "fahrzeug": FAHRZEUG,  # für die Menütaste von Telegram
           "plan": PLAN, "offen": OFFEN, "konten": KONTEN, "hilfe": HILFE}
MENUE_STAND = 1                   # erhöhen, wenn sich das Menü ändert, dann meldet der Bot es einmal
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
    if not env("TELEGRAM_TOKEN"):  # Telegram ist abgeschaltet, es läuft nur noch die App
        if methode == "getUpdates":
            time.sleep(daten.get("timeout") or 0)
            return []
        return {}
    url = f"https://api.telegram.org/bot{env('TELEGRAM_TOKEN')}/{methode}"
    try:
        return antwort(requests.post(url, data=daten, files=files, timeout=90), "Telegram")["result"]
    except requests.RequestException as fehler:  # kurze Netzstörung darf den Lauf und die App nicht abbrechen
        if methode != "getUpdates" and not app.aktiv():
            raise
        print(f"Telegram nicht erreichbar ({type(fehler).__name__}): {methode}")
        if methode == "getUpdates":
            time.sleep(min(daten.get("timeout") or 0, 5))
            return []
        return {}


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
    return tastatur(zeilen + [[MENUE]] if zeilen else HAUPTMENUE)


def tastatur(zeilen):
    return json.dumps({"keyboard": [[{"text": t} for t in z] for z in zeilen],
                       "resize_keyboard": True, "is_persistent": True})


def meldung(text, zustand=None, knoepfe=None, leise=False):
    if not leise:  # leise = nur für Telegram gedacht
        app.notiz(text)
    extra = {"reply_markup": tastatur(knoepfe) if knoepfe else tasten(zustand)} if knoepfe or zustand else {}
    return tg("sendMessage", chat_id=env("TELEGRAM_CHAT_ID"), text=text[:4096], **extra)


def merken(liste, nachricht):
    """Merkt eine Telegram-Nachricht zu einem Vorschlag, damit sie nach der Entscheidung verschwinden kann."""
    if nachricht and nachricht.get("message_id"):
        liste.append([nachricht["message_id"], nachricht.get("date") or int(time.time())])


def chat_aufraeumen(post, auch_whatsapp=False):
    """Löscht die Nachrichten zu einem Vorschlag. Nur aufrufen, wenn er freigegeben oder abgelehnt ist, und erst nach
    der Bestätigung: Mit der letzten Nachricht, die Tasten trägt, verschwinden sonst auch die Tasten.
    Telegram erlaubt das Löschen nur 48 Stunden lang."""
    alle = post.pop("nachrichten", []) + (post.pop("whatsapp", []) if auch_whatsapp else [])
    for nummer, gesendet in alle:
        if time.time() - gesendet < 47.5 * 3600:
            try:
                tg("deleteMessage", chat_id=env("TELEGRAM_CHAT_ID"), message_id=nummer)
            except (RuntimeError, requests.RequestException):
                pass  # schon von Hand gelöscht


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
    app_zeigen(zustand)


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


def ausstattung(d):
    """Die ersten drei Ausstattungen aus dem Fahrzeugtitel in Worten."""
    treffer = [(re.search(rf"\b(?:{muster})", d["extras"].upper()), klar) for muster, klar in AUSSTATTUNG]
    return [m.expand(klar) for m, klar in treffer if m][:3]


def kurztext(v, d, satz="", runde=0):
    """Zwei kurze Sätze mit genau einem Emoji. Der erste kommt vom Stil des Titelbilds oder passt zur Fahrzeugart."""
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
    satz = satz or saetze[(nummer + runde) % len(saetze)].format(a=f"{v['manufacturerName']} {v['modelName']}", km=d["km"], ps=d["ps"])
    extras = ausstattung(d)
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


def beitragstext(v, runde=0, link="", kurz=""):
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
        kurz or kurztext(v, d, runde=runde),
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


def vergleichstext(autos, kurz, links=()):
    """Beitragstext für mehrere Autos. Jedes Auto behält sein eigenes Finanzierungsbeispiel, Gleiches steht nur einmal da."""
    alle = [daten(v) for v in autos]
    def teile(f):
        return [("Laufzeit", f"Laufzeit {f['paybackPeriod']} Monate"), ("Soll", f"gebundener Sollzins p. a. {de(f['nominalPercentageRate'], 2)} %"),
                ("Eff", f"effektiver Jahreszins {de(f['annualPercentageRate'], 2)} %")]
    gemeinsam = [t for t in teile(alle[0]["fin"]) if all(t in teile(d["fin"]) for d in alle)]
    infos = {}
    for v, d in zip(autos, alle):
        infos.setdefault(d["fin"]["infoHTML"].strip(), []).append(v["internalNumber"])
    beispiele = []
    for v, d in zip(autos, alle):
        f = d["fin"]
        beispiele.append(f"{v['internalNumber']} {vergleich.modell(v)}: " + zeile(
            f"monatliche Rate {de(f['monthlyRate'], 2)} €", *[t for k, t in teile(f) if (k, t) not in gemeinsam],
            f"Anzahlung {de(f.get('initialPayment') or 0, 2)} €", f"Nettodarlehensbetrag {de(f['netCreditSum'], 2)} €",
            f"Schlussrate {de(f['finalPayment'], 2)} €" if f.get("finalPayment") else "", f"Gesamtbetrag {de(f['grossCreditSum'], 2)} €"))
    tags = ["afk_automobile", *[v["manufacturerName"] for v in autos], *[v["modelName"] for v in autos], "Straubing"]
    tags = ["".join(c for c in t if c.isalnum() or c == "_") for t in tags]
    return "\n\n".join([
        kurz,
        *[block(f"▸ {d['name']}, Nr. {v['internalNumber']}", zeile(d["ez"], d["km"], d["ps"], d["getriebe"]),
                f"Barpreis: {eur(v['price'])}, {d['steuer']}", d["wltp"], links[i] if links else "")
          for i, (v, d) in enumerate(zip(autos, alle))],
        "Infos und Probefahrt: www.afkonline.de",
        " ".join(dict.fromkeys("#" + t for t in tags if t)),
        block("² Finanzierungsbeispiele" + (", jeweils " + zeile(*[t for _, t in gemeinsam]) if gemeinsam else "") + ":", *beispiele),
        block(*[(f"{', '.join(nrn)}: " if len(infos) > 1 else "") + info for info, nrn in infos.items()],
              "Achtung! Kreditaufnahme kostet Geld.")])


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


def statusseite(v, nr):
    inhalt = statusbild(v, daten(v), html.escape(v["images"][nr]["full"]))
    return f'<!doctype html><meta charset="utf-8"><style>{CSS}body{{height:1920px}}</style><body>{inhalt}<script>{PASSEND}</script></body>'


def foto_laden(adresse):
    r = requests.get(adresse, timeout=60)
    r.raise_for_status()
    return r.content


def aufnehmen(nr, auftraege):
    """Macht aus HTML-Seiten Bilder. auftraege = [(HTML, Dateiname, Höhe)]"""
    from playwright.sync_api import sync_playwright
    BILDER.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for inhalt, datei, hoehe in auftraege:
            page = browser.new_page(viewport={"width": 1080, "height": hoehe})
            page.set_content(inhalt, wait_until="networkidle", timeout=60000)
            if "document.body.dataset.fertig" in inhalt:
                page.wait_for_function("document.body.dataset.fertig === '1'", timeout=30000)
            if not page.evaluate("[...document.images].every(i => i.complete && i.naturalWidth)"):
                raise Unvollstaendig(f"{nr}: Ein Foto konnte nicht geladen werden.")
            page.screenshot(path=datei, type="jpeg", quality=92)
            page.close()
        browser.close()


def bilder_erzeugen(v, zustand, runde=0, ohne=(), nur_titel=False):
    """Zwei Titelbilder zur Auswahl, vier Folgebilder und das Bild für Story und WhatsApp: (varianten, folgebilder, status)."""
    d, nr = daten(v), v["internalNumber"]
    stamm = (BILDER / ("".join(c for c in nr if c.isalnum()) + f"-{int(time.time())}")).as_posix()
    fotos, weiss = stile.fotos_ordnen(v, foto_laden)
    varianten, auftraege = [], []
    for stil, spruch in stile.auswaehlen(v, d, fotos, zustand, runde, ohne):
        datei = f"{stamm}-{stil}.jpg"
        auftraege.append((stile.titelbild(stil, spruch, v, d, fotos, weiss), datei, 1350))
        varianten.append({"stil": stil, "name": stile.STILE[stil][0], "bild": datei, "text": kurztext(v, d, stile.satz(stil, spruch, v, d))})
    folge, status = [], None
    if not nur_titel:
        for n, seite in enumerate(stile.folgebilder(v, d, ausstattung(d), fotos, weiss, runde, [x["stil"] for x in varianten]), 2):
            folge.append(f"{stamm}-{n}.jpg")
            auftraege.append((seite, folge[-1], 1350))
        status = f"{stamm}-status.jpg"
        auftraege.append((statusseite(v, fotos["front34"]), status, 1920))
    aufnehmen(nr, auftraege)
    return varianten, folge, status


def bildstamm(nr):
    return (BILDER / ("".join(c for c in nr if c.isalnum()) + f"-{int(time.time())}")).as_posix()


def vergleich_bilder(k, runde=0, nur_titel=False):
    """Wie bilder_erzeugen, nur für mehrere Autos."""
    autos, stamm = k["autos"], bildstamm(vergleich.name(k))
    alle = [daten(v) for v in autos]
    fotos = [stile.fotos_ordnen(v, foto_laden) for v in autos]
    varianten, auftraege, folge, status = [], [], [], None
    for i, (stil, zeilen, satz) in enumerate(vergleich.varianten(k, runde)):
        datei = f"{stamm}-{stil}{i}.jpg"
        auftraege.append((vergleich.titelbild(stil, zeilen, k, alle, fotos, runde), datei, 1350))
        varianten.append({"stil": stil, "name": vergleich.NAMEN[stil], "bild": datei, "text": satz})
        if not i and not nur_titel:
            status = f"{stamm}-status.jpg"
            auftraege.append((vergleich.statusbild(stil, zeilen, k, alle, fotos, runde), status, 1920))
    if not nur_titel:
        for n, seite in enumerate(vergleich.folgebilder(k, alle, [ausstattung(d) for d in alle], fotos, runde), 2):
            folge.append(f"{stamm}-{n}.jpg")
            auftraege.append((seite, folge[-1], 1350))
    aufnehmen(vergleich.name(k), auftraege)
    return varianten, folge, status


def variante_waehlen(post, nummer):
    """Tauscht Titelbild und ersten Absatz. Ein von Hand geänderter Text bleibt, solange die Variante dieselbe ist."""
    varianten = post.get("varianten") or []
    if nummer is None or not 0 <= nummer < len(varianten) or nummer == post.get("wahl", 0):
        return
    post["wahl"] = nummer
    post["bilder"][0] = varianten[nummer]["bild"]
    text_setzen(post, varianten[nummer]["text"])


def text_setzen(post, text):
    """Ersetzt nur den Werbetext oben. Preis, Verbrauch und Finanzierung sind Pflichtangaben und bleiben unverändert."""
    neu = {f: text + "\n\n" + post[f].partition("\n\n")[2] for f in ("cap", "fb_text")}
    if len(neu["cap"]) > 2200:
        raise RuntimeError("Der Text ist zu lang für Instagram.")
    post.update(neu)
    if post.get("varianten"):
        post["varianten"][post.get("wahl", 0)]["text"] = text


def neue_varianten(post, zustand):
    """Zwei andere Titelbilder zum selben Vorschlag."""
    if post.get("video") or not post.get("varianten"):
        raise RuntimeError("Andere Titelbilder gibt es nur für Beiträge mit Bildern.")
    aktuell = verfuegbare()
    if not unveraendert(post, aktuell):
        raise RuntimeError(f"{post['nr']} ist inzwischen geändert oder nicht mehr verfügbar.")
    if post.get("nrn"):
        post["runde"] = post.get("runde", 0) + 1
        k = post["vergleich"] | {"autos": [aktuell[nr] for nr in post["nrn"]]}
        varianten, folge, status = vergleich_bilder(k, post["runde"])  # hier alle Bilder, damit sie zusammenpassen
        post.update(varianten=varianten, wahl=0, bilder=[varianten[0]["bild"], *folge], status=status)
        text_setzen(post, varianten[0]["text"])
        return
    v = aktuell[post["nr"]]
    gesehen = post.setdefault("gesehen", [x["stil"] for x in post["varianten"]])
    varianten, _, _ = bilder_erzeugen(v, zustand, post.get("runde", 0), gesehen, nur_titel=True)
    if len(varianten) < 2:  # alle einmal gezeigt, also von vorn, nur nicht dieselben zwei noch einmal
        gesehen[:] = [x["stil"] for x in post["varianten"]]
        varianten, _, _ = bilder_erzeugen(v, zustand, post.get("runde", 0) + 1, gesehen, nur_titel=True)
    if not varianten:
        raise RuntimeError("Für dieses Fahrzeug gibt es keine weiteren Stile.")
    gesehen += [x["stil"] for x in varianten]
    post.update(varianten=varianten, wahl=0)
    post["bilder"][0] = varianten[0]["bild"]
    text_setzen(post, varianten[0]["text"])

# ---------- Reels ----------
def github(methode, pfad, server="api", **werte):
    r = requests.request(methode, f"https://{server}.github.com/repos/{env('GITHUB_REPOSITORY')}/{pfad}", timeout=300,
                         headers={"Authorization": f"Bearer {env('GITHUB_TOKEN')}"} | werte.pop("kopf", {}), **werte)
    if r.status_code == 404:
        return None
    if not r.ok:
        raise RuntimeError(f"GitHub: {r.status_code}")
    return r.json() if r.content else {}


def video_ablegen(datei):
    """Legt das Video bis zur Freigabe bei GitHub als Anhang ab, damit das Verzeichnis selbst klein bleibt."""
    ablage = github("GET", "releases/tags/reels") or github("POST", "releases", json={
        "tag_name": "reels", "name": "Reels", "body": "Zwischenablage für Reels, wird automatisch geleert.", "prerelease": True})
    adresse = github("POST", f"releases/{ablage['id']}/assets", "uploads", params={"name": datei.name},
                     data=datei.read_bytes(), kopf={"Content-Type": "video/mp4"})["browser_download_url"]
    try:  # die App neu veröffentlichen, damit das Reel dort abspielbar ist
        github("POST", "actions/workflows/app.yml/dispatches", json={"ref": env("GITHUB_REF_NAME")})
    except (RuntimeError, requests.RequestException) as fehler:
        print(f"App: Reel nicht bereitgestellt ({type(fehler).__name__})")
    return adresse


def video_laden(url):
    r = requests.get(url, timeout=300)
    if not r.ok:
        raise RuntimeError(f"Das Reel ist nicht mehr abgelegt ({r.status_code})")
    return r.content


def videos_aufraeumen(zustand):
    """Löscht abgelegte Reels, die weder zu einem offenen Vorschlag noch ins Archiv gehören."""
    gebraucht = {p.get("video") for p in [*zustand["offen"].values(), *archiv(zustand).values(), *zustand["facebook_offen"].values()]}
    try:
        for a in (github("GET", "releases/tags/reels") or {}).get("assets", []):
            if a["browser_download_url"] not in gebraucht:
                github("DELETE", f"releases/assets/{a['id']}")
    except (RuntimeError, requests.RequestException):
        pass  # beim nächsten Lauf wieder


def reel_datei(nr):
    return Path(tempfile.mkdtemp()) / f"{''.join(c for c in nr if c.isalnum())}-{int(time.time())}.mp4"


def reel_bauen(v, zustand, runde=0, ohne=()):
    """Fertiges Reel als (Datei, Adresse, Stil, Einstieg) oder None, wenn es für dieses Fahrzeug nicht geht. Klappt ein Stil nicht, kommt der nächste."""
    nr, grund = v["internalNumber"], "kein passender Stil"
    try:
        import haken
        import klang
        import reelstile  # erst hier, damit ein Fehler im Videoteil nie die normalen Beiträge stört
        d = daten(v)
        fotos, weiss = stile.fotos_ordnen(v, foto_laden)
        wahl = reelstile.auswaehlen(v, fotos, zustand, runde, ohne)
        for stil in dict.fromkeys(wahl[:2] + [s for s in wahl if s == "studio"]):  # Studio braucht keinen Browser und bleibt als Reserve
            try:
                datei = reel_datei(nr)
                musik = klang.waehlen(stil, zustand)
                einstieg, text = haken.waehlen(stil, [v], haken.werte(v, d), zustand, runde)
                if stil == "studio":
                    import reel
                    reel.reel_erzeugen(v, d, ausstattung(d), datei, runde, musik, text)
                else:
                    reelstile.aufnehmen(getattr(reelstile, stil)(v, d, ausstattung(d), fotos, weiss, runde, text), datei, musik)
                adresse = video_ablegen(datei)
                zustand["reel_verlauf"] = (zustand.get("reel_verlauf", []) + [stil])[-8:]
                haken.merken(zustand, stil, einstieg)
                return datei, adresse, stil, einstieg
            except Exception as fehler:
                print(f"Reel {nr}, Stil {stil}: {fehler!r}")
                grund = grund_text(fehler)
    except Exception as fehler:
        print(f"Reel {nr}: {fehler!r}")
        grund = grund_text(fehler)
    if not ohne:
        meldung(f"🎬 Für {nr} konnte ich kein Reel bauen: {grund}\nHier kommt der normale Beitrag mit Bildern.")


def duell_reel(k, zustand, runde=0):
    """Das Reel zu einem Duell als (Datei, Adresse, Stil, Einstieg) oder None."""
    nr = vergleich.name(k)
    try:
        import haken
        import klang
        import reelstile
        einstieg, text = haken.waehlen("duell", k["autos"], haken.duell_werte(k["autos"]), zustand, runde)
        fotos, weiss = zip(*(stile.fotos_ordnen(v, foto_laden) for v in k["autos"]))
        datei = reel_datei(nr)
        reelstile.aufnehmen(reelstile.duell(k["autos"], [daten(v) for v in k["autos"]], fotos, weiss, vergleich.teams(k["autos"], runde), runde, text),
                            datei, klang.waehlen("duell", zustand))
        adresse = video_ablegen(datei)
        haken.merken(zustand, "duell", einstieg)
        return datei, adresse, "duell", einstieg
    except Exception as fehler:
        print(f"Duell-Reel {nr}: {fehler!r}")


def reel_eintragen(post, video):
    import reelstile
    post.update(video=video[1], reelstil=video[2], haken=[video[2], video[3]], titel_ms=reelstile.TITELBILD[video[2]])


def reelstil_wechseln(post, zustand):
    """Ein Reel bekommt einen anderen Stil, ein Duell wechselt zwischen Bildern und Reel."""
    if post.get("nrn") and post.get("video"):
        for feld in ("video", "reelstil", "titel_ms", "haken"):
            post.pop(feld, None)
        return "Das Duell ist wieder ein Beitrag mit Bildern."
    aktuell = verfuegbare()
    if not unveraendert(post, aktuell):
        raise RuntimeError(f"{post['nr']} ist inzwischen geändert oder nicht mehr verfügbar.")
    if post.get("nrn"):
        if len(post["nrn"]) != 2:
            raise RuntimeError("Ein Reel gibt es nur für Duelle mit zwei Autos.")
        video = duell_reel(post["vergleich"] | {"autos": [aktuell[nr] for nr in post["nrn"]]}, zustand, post.get("runde", 0))
    elif not post.get("video"):
        raise RuntimeError("Das ist kein Reel.")
    else:
        gesehen = post.setdefault("reel_gesehen", [post.get("reelstil") or "studio"])
        v = aktuell[post["nr"]]
        video = reel_bauen(v, zustand, post.get("runde", 0), gesehen)
        if not video and len(gesehen) > 1:  # alle einmal gezeigt, also von vorn
            gesehen[:] = [post["reelstil"]]
            video = reel_bauen(v, zustand, post.get("runde", 0), gesehen)
        if video:
            gesehen.append(video[2])
    if not video:
        raise RuntimeError("Das hat gerade nicht geklappt. Der Vorschlag bleibt, wie er ist.")
    reel_eintragen(post, video)
    return "Das neue Reel ist da."


def reelwunsch(zustand):
    """Baut Reels, die per Nachricht wie „Reel S.21014“ gewünscht wurden."""
    gebaut = False
    while nr := zustand.pop("reelwunsch", None):
        speichern(zustand)
        v = next((v for v in alle_fahrzeuge() if v["internalNumber"] == nr and verfuegbar(v)), None)
        if not v:
            meldung(f"{nr} ist nicht als sofort lieferbar online oder nur für Gewerbe/Export.")
            continue
        # Eine neue Fassung zu einem schon freigegebenen Termin behält ihn, solange die Fahrzeugdaten gleich sind
        termin = next((p["geplant"] for p in zustand["offen"].values()
                       if p["nr"] == nr and p.get("geplant") and p.get("stand") == stand(v)), None)
        runden = [p.get("runde", 0) + 1 for p in zustand["gepostet"].values() if p["nr"] == nr]
        try:
            vorschlagen(v, zustand, runde=max(runden, default=0), als_reel=True, termin=termin)
            gebaut = True
        except Unvollstaendig as fehler:
            meldung(str(fehler))
        speichern(zustand)
    return gebaut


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


def warte(container, versuche=30):
    for _ in range(versuche):
        status = ig("GET", container, fields="status_code")["status_code"]
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            break
        time.sleep(5)
    raise RuntimeError("Instagram konnte ein Bild oder Video nicht verarbeiten.")


def bild_url(datei):
    return f"https://raw.githubusercontent.com/{env('GITHUB_REPOSITORY')}/{env('GITHUB_REF_NAME')}/{datei}"


def video_hochladen(ziel, video, token):
    """Lädt ein Video direkt zu Meta hoch. ziel ist die Adresse, die Meta dafür genannt hat."""
    antwort(requests.post(ziel, data=video, timeout=300, headers={
        "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(len(video))}), "Meta")


def video_container(ich, post, **werte):
    """Bereitet das Reel als Beitrag oder Story vor. Klappt das direkte Hochladen nicht, holt Meta es selbst ab.
    Instagram verlangt das KI-Label für echt wirkende Videos, die digital erzeugt oder verändert wurden."""
    werte["is_ai_generated"] = "true"
    try:
        neu = ig("POST", f"{ich}/media", upload_type="resumable", **werte)
        video_hochladen(neu["uri"], video_laden(post["video"]), env("INSTAGRAM_TOKEN"))
        warte(neu["id"], 60)
        return neu["id"]
    except (RuntimeError, KeyError):
        container = ig("POST", f"{ich}/media", video_url=post["video"], **werte)["id"]
        warte(container, 60)
        return container


def beitrag_vorbereiten(ich, post):
    if post.get("video"):
        return video_container(ich, post, media_type="REELS", caption=post["cap"], share_to_feed="true", thumb_offset=post.get("titel_ms", 2300))
    teile = []
    for datei in post["bilder"]:
        teil = ig("POST", f"{ich}/media", image_url=bild_url(datei), is_carousel_item="true")["id"]
        warte(teil)
        teile.append(teil)
    container = ig("POST", f"{ich}/media", media_type="CAROUSEL", children=",".join(teile), caption=post["cap"])["id"]
    warte(container)
    return container


def story_posten(ich, post):
    if post.get("video"):
        container = video_container(ich, post, media_type="STORIES")
    else:
        container = ig("POST", f"{ich}/media", media_type="STORIES", image_url=bild_url(post["status"]))["id"]
        warte(container)
    ig("POST", f"{ich}/media_publish", creation_id=container)


def facebook_posten(k, post):
    """Titelbild, zwei weitere Fotos und ein Innenfoto als ein Beitrag auf der Facebook-Seite.
    Die Bilder werden direkt hochgeladen, weil Facebook sie von GitHub nicht zuverlässig abholt."""
    if post.get("video"):
        pfad, token = f"{k['seite']}/video_reels", k["seitentoken"]
        neu = ig("POST", pfad, upload_phase="start", access_token=token)
        video_hochladen(neu["upload_url"], video_laden(post["video"]), token)
        ig("POST", pfad, upload_phase="finish", video_id=neu["video_id"], video_state="PUBLISHED", is_ai_generated="true",
           description=post.get("fb_text") or post["cap"], access_token=token)
        return neu["video_id"]
    fotos = [ig("POST", f"{k['seite']}/photos", published="false", access_token=k["seitentoken"],
                dateien={"source": (Path(b).name, Path(b).read_bytes(), "image/jpeg")})["id"]
             for b in post["bilder"][:4]]
    return ig("POST", f"{k['seite']}/feed", message=post.get("fb_text") or post["cap"], access_token=k["seitentoken"],
              attached_media=json.dumps([{"media_fbid": f} for f in fotos]))["id"]


def facebook_nachholen(zustand, aktuell):
    """Holt Facebook-Beiträge nach, die Meta abgelehnt hat (höchstens drei Versuche)."""
    for media_id, post in list(zustand["facebook_offen"].items()):
        nr, online = post["nr"], zustand["gepostet"].get(media_id)
        if not online or not unveraendert(online, aktuell):  # verkauft, geändert oder ersetzt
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


def vergleichsstand(autos):
    """Nur Angaben, die im Vergleich auch zu sehen sind. Eine neue Beschreibung macht ihn nicht ungültig."""
    sichtbar = ("Bezeichnung", "Preis", "Finanzierung", "Erstzulassung", "Kilometerstand", "Leistung", "Getriebe", "Besteuerung", "Verbrauch")
    return {"Bezeichnung": vergleichsname(autos), "Preis": f"ab {eur(min(v['price'] for v in autos))}",
            "Autos": {v["internalNumber"]: {f: w for f, w in stand(v).items() if f in sichtbar} for v in autos}}


def vergleichsname(autos):
    namen = [vergleich.modell(v) for v in autos]
    return (f"Duell: {' oder '.join(namen)}" if len(set(namen)) == 2 else f"Duell: zweimal {namen[0]}") if len(namen) == 2 else f"Vergleich: {', '.join(namen)}"


def verfuegbare():
    return {v["internalNumber"]: v for v in alle_fahrzeuge() if verfuegbar(v)}


def archiv(zustand):
    """Vorschläge, die jemand für später aufgehoben hat. Von allein postet der Bot daraus nichts."""
    return zustand.setdefault("archiv", {})


def unveraendert(post, aktuell):
    """Sind alle Autos eines Beitrags noch da und stimmen die Angaben noch?"""
    autos = [aktuell.get(nr) for nr in post.get("nrn") or [post["nr"]]]
    return all(autos) and (vergleichsstand(autos) if post.get("nrn") else stand(autos[0])) == post.get("stand")


def unterschiede(alt, neu):
    return [f"{k} wurde geändert" if k in ("Beschreibung", "Ausstattung")
            else f"{k}: {alt.get(k) or 'ohne Angabe'} → {neu[k] or 'ohne Angabe'}"
            for k in neu if alt.get(k) != neu[k]]


def vorschlagen(v, zustand, hinweis="", runde=0, wiederholung=False, als_reel=False, termin=None):
    nr = v["internalNumber"]
    if not daten(v)["wltp"] and v.get("mileage", 0) < 10000:
        raise Unvollstaendig(f"{nr}: WLTP-Werte fehlen.")
    link, geprueft = fahrzeuglink(v)
    if len(beitragstext(v, runde)) > 2050:  # die Sprüche der Stile sind etwas länger
        raise Unvollstaendig(f"{nr}: Text zu lang.")
    varianten, folge, status = bilder_erzeugen(v, zustand, runde)
    dateien = [varianten[0]["bild"], *folge, status]
    video = reel_bauen(v, zustand, runde) if als_reel else None
    if video:  # ein Reel hat sein eigenes Titelbild
        varianten = []
    kurz = varianten[0]["text"] if varianten else ""
    cap = beitragstext(v, runde, kurz=kurz)
    # Unbeantwortete ältere Fassungen verschwinden erst zusammen mit dieser hier
    vorige = [p for p in zustand["offen"].values() if p["nr"] == nr]
    nachrichten = [n for p in vorige for f in ("nachrichten", "whatsapp") for n in p.get(f, [])]
    whatsapp = []
    if hinweis:
        merken(nachrichten, meldung(hinweis))
    if video:
        with open(video[0], "rb") as f:
            merken(nachrichten, tg("sendVideo", chat_id=env("TELEGRAM_CHAT_ID"), files={"video": f}, width=1080, height=1920,
               supports_streaming="true", caption=f"🎬 Reel für {nr}, bitte einmal mit Ton ansehen."))
    for datei in [] if video else dateien[:-1]:
        with open(datei, "rb") as f:
            merken(nachrichten, tg("sendPhoto", chat_id=env("TELEGRAM_CHAT_ID"), files={"photo": f}))
    merken(nachrichten, meldung(cap, leise=True))
    merken(whatsapp, meldung("Für deinen WhatsApp-Kanal und Status, Bild und Link:" + ("" if geprueft else
            "\n⚠️ Das Fahrzeug steht noch nicht im Seitenverzeichnis der Webseite. Bitte den Link vorher kurz antippen."), leise=True))
    app_whatsapp(nr, daten(v)["name"], dateien[-1], link, geprueft)
    with open(dateien[-1], "rb") as f:
        merken(whatsapp, tg("sendPhoto", chat_id=env("TELEGRAM_CHAT_ID"), files={"photo": f}, caption=link))
    # Ein neuer Vorschlag ersetzt ältere, noch offene Vorschläge zum selben Fahrzeug
    zustand["offen"] = {k: p for k, p in zustand["offen"].items() if p["nr"] != nr}
    kennung = str(int(time.time()))
    zustand["offen"][kennung] = {"nr": nr, "cap": cap, "fb_text": beitragstext(v, runde, link, kurz),
                                "bilder": dateien[:-1],
                                "status": dateien[-1], "stand": stand(v), "fotos": len(v["images"]),
                                "runde": runde, "wiederholung": wiederholung,
                                "nachrichten": nachrichten, "whatsapp": whatsapp}
    if varianten:
        zustand["offen"][kennung].update(varianten=varianten, wahl=0)
        zustand["stil_verlauf"] = (zustand.get("stil_verlauf", []) + [varianten[0]["stil"]])[-8:]
    if video:
        reel_eintragen(zustand["offen"][kennung], video)
    if video and termin:
        zustand["offen"][kennung]["geplant"] = termin
        merken(nachrichten, meldung(f"Das ist die neue Fassung zu {nr}. Sie ersetzt die alte und geht wie von dir freigegeben am "
                f"{datetime.fromisoformat(termin):%d.%m. um %H Uhr} online. ⏰\nDu musst nichts mehr tun. "
                "Gefällt sie dir nicht, tippe auf Ablehnen.", zustand))
        return
    app.melden(f"{daten(v)['name']} wartet auf deine Freigabe.", "Neues Reel" if video else "Neuer Vorschlag")
    merken(nachrichten, meldung(f"{'Reel zu' if video else 'Fahrzeug'} {nr} posten? Mit ⏰ geht es zur besten Uhrzeit online, mit ✅ sofort.\n(In den nächsten {WARTEN // 60} Minuten "
            "reagiere ich sofort, danach beim nächsten Lauf, meist innerhalb einer Stunde.)", zustand, leise=True))


def vergleich_moeglich(sofort, zustand, verlauf=None, tag=None):
    """Mögliche Duelle und Vergleiche, der beste zuerst. Nur Autos mit Verbrauchswerten und Finanzierungsbeispiel."""
    autos = [v for v in sofort if daten(v)["wltp"] and daten(v)["fin"]]
    gesperrt = set(zustand["abgelehnt"]) | {p["nr"] for p in [*zustand["offen"].values(), *archiv(zustand).values(), *zustand["gepostet"].values()]}
    return vergleich.kandidaten(autos, zustand.get("vergleiche", []) if verlauf is None else verlauf, gesperrt,
                                datetime.fromisoformat(tag or heute_datum()).date())


def vergleich_dran(wochentag, zeiten, zeit, zustand):
    """Mo, Mi und Sa. Läuft so etwas laut Analyst schlecht, fällt der Montag weg."""
    tage = VERGLEICH_TAGE[1:] if zustand.get("analyst", {}).get("gewichte", {}).get("vergleich", 1) < .8 else VERGLEICH_TAGE
    return wochentag in tage and zeit == zeiten[-1]


def vergleich_vorschlagen(sofort, zustand, als_reel=False):
    """Schlägt den besten Vergleich vor und meldet zurück, ob es einen gab."""
    k = next(iter(vergleich_moeglich(sofort, zustand)), None)
    if not k:
        return False
    # Instagram erlaubt 2.200 Zeichen. Passt eine Gruppe nicht hinein, fällt das jeweils letzte Auto weg.
    while len(vergleichstext(k["autos"], "x" * 130)) > 2200:
        if len(k["autos"]) == 2:
            zustand["abgelehnt"].append(vergleich.name(k))
            return False
        k = k | {"autos": k["autos"][:-1]}
    vergleich_bauen(k, zustand, als_reel)
    return True


def vergleich_bauen(k, zustand, als_reel=False):
    autos, nr = k["autos"], vergleich.name(k)
    video = duell_reel(k, zustand) if als_reel and len(autos) == 2 else None  # klappt es nicht, kommt das Duell mit Bildern
    varianten, folge, status = vergleich_bilder(k)
    kurz, links = varianten[0]["text"], [fahrzeuglink(v)[0] for v in autos]
    cap, nachrichten, whatsapp = vergleichstext(autos, kurz), [], []
    for datei in [varianten[0]["bild"], *folge]:
        with open(datei, "rb") as f:
            merken(nachrichten, tg("sendPhoto", chat_id=env("TELEGRAM_CHAT_ID"), files={"photo": f}))
    merken(nachrichten, meldung(cap, leise=True))
    app_whatsapp(nr, vergleichsname(autos), status, WEBSEITE, True)
    with open(status, "rb") as f:
        merken(whatsapp, tg("sendPhoto", chat_id=env("TELEGRAM_CHAT_ID"), files={"photo": f}, caption=WEBSEITE))
    kennung = str(int(time.time()))
    zustand["offen"][kennung] = {"nr": nr, "nrn": [v["internalNumber"] for v in autos], "vergleich": {f: w for f, w in k.items() if f != "autos"},
                                "cap": cap, "fb_text": vergleichstext(autos, kurz, links), "bilder": [varianten[0]["bild"], *folge],
                                "status": status, "stand": vergleichsstand(autos), "runde": 0, "varianten": varianten, "wahl": 0,
                                "nachrichten": nachrichten, "whatsapp": whatsapp}
    if video:
        reel_eintragen(zustand["offen"][kennung], video)
    zustand["vergleiche"] = (zustand.get("vergleiche", []) + [
        {"nrn": [v["internalNumber"] for v in autos], "art": k["art"], "tag": heute_datum()}])[-20:]
    app.melden(f"{vergleichsname(autos)} wartet auf deine Freigabe.", "Neuer Vorschlag")
    merken(nachrichten, meldung(f"{vergleichsname(autos)} posten? Mit ⏰ geht es zur besten Uhrzeit online, mit ✅ sofort.", zustand, leise=True))


def aus_archiv(kennung, zustand):
    """Holt einen aufgehobenen Beitrag zurück. False heißt: Die Angaben waren veraltet, eine neue Fassung wartet auf Freigabe."""
    post = archiv(zustand)[kennung]
    nr, nrn = post["nr"], post.get("nrn")
    if any(p["nr"] == nr for p in zustand["offen"].values()):
        raise RuntimeError(f"Zu {nr} ist schon ein Vorschlag offen.")
    aktuell = verfuegbare()
    if fehlt := [n for n in nrn or [nr] if n not in aktuell]:
        raise RuntimeError(f"{' und '.join(fehlt)} ist gerade nicht verfügbar. Der Beitrag bleibt im Archiv.")
    autos = sorted((aktuell[n] for n in nrn or [nr]), key=lambda v: v["price"])
    neue_fotos = not nrn and len(autos[0]["images"]) - (post.get("fotos") or len(autos[0]["images"])) >= NEUE_FOTOS
    if unveraendert(post, aktuell) and not neue_fotos:
        zustand["offen"][kennung] = archiv(zustand).pop(kennung)
        return True
    if nrn:  # nach einer Preisänderung kann der Anlass falsch sein, zum Beispiel „unter 20.000 €“
        k = post["vergleich"] | {"autos": autos}
        if k["art"] in vergleich.DUELLE:
            k["art"] = (vergleich.paar(*autos) or [None])[0]
        elif k.get("x") and autos[-1]["price"] >= int(k["x"].replace(".", "")):
            k["art"] = None
        if not k["art"] or len(vergleichstext(autos, "x" * 130)) > 2200:
            raise RuntimeError("Die Preise haben sich geändert, die Autos passen so nicht mehr zusammen. Der Beitrag bleibt im Archiv.")
        vergleich_bauen(k, zustand, bool(post.get("video")))
    else:
        vorschlagen(autos[0], zustand, runde=post.get("runde", 0), wiederholung=post.get("wiederholung", False), als_reel=bool(post.get("video")))
    del archiv(zustand)[kennung]
    return False


def loeschen_anbieten(zustand, media_id, post, text):
    zustand["loeschen"][media_id] = {"nr": post["nr"], "link": post.get("link", ""), "facebook": post.get("facebook")}
    meldung(text + (" Soll ich ihn löschen?" if facebook_login() else " Bitte lösche ihn in Instagram.") +
            f"\n{post.get('link', '')}", zustand)


# ---------- Verkauft, geändert, nächstes Fahrzeug ----------
def vergleich_pruefen(kennung, post, aktuell, zustand):
    """Ein Vergleich gilt nur, solange alle Autos da sind und ihre Preise stimmen."""
    fehlt = [nr for nr in post["nrn"] if nr not in aktuell]
    if not fehlt and unveraendert(post, aktuell):
        post.pop("weg", None)
        return
    post["weg"] = post.get("weg", 0) + 1
    if post["weg"] != 2:
        return
    grund = f"{' und '.join(fehlt)} ist nicht mehr verfügbar" if fehlt else "Preis oder Angaben haben sich geändert"
    if kennung in zustand["offen"]:
        del zustand["offen"][kennung]
        meldung(f"{post['stand']['Bezeichnung']}: {grund}. Der Vorschlag ist zurückgezogen.", zustand)
    else:
        loeschen_anbieten(zustand, kennung, post, f"🏁 {post['stand']['Bezeichnung']}: {grund}.\nDer Beitrag ist noch online.")


def verkauft_melden(alle, zustand):
    """Meldet gepostete oder vorgeschlagene Fahrzeuge, die zwei Läufe hintereinander nicht mehr verfügbar sind."""
    online = {v["internalNumber"]: v for v in alle}
    for kennung, post in list(archiv(zustand).items()):  # nur reserviert zählt hier nicht, das Auto kann wiederkommen
        fehlt = [n for n in post.get("nrn") or [post["nr"]] if n not in online]
        post["weg"] = post.get("weg", 0) + 1 if fehlt else 0
        if post["weg"] >= 2:
            del archiv(zustand)[kennung]
            meldung(f"{' und '.join(fehlt)} steht nicht mehr auf der Webseite. Der aufgehobene Beitrag ist aus dem Archiv entfernt.", zustand)
    for kennung, post in [*zustand["offen"].items(), *zustand["gepostet"].items()]:
        nr = post["nr"]
        if post.get("nrn"):
            vergleich_pruefen(kennung, post, {n: v for n, v in online.items() if verfuegbar(v)}, zustand)
            continue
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
    erledigt = {p["nr"] for p in [*zustand["offen"].values(), *archiv(zustand).values(), *zustand["gepostet"].values()]} | set(zustand["abgelehnt"])
    return [v for v in sorted(sofort, key=lambda v: v.get("vehicleCreatedAt") or "", reverse=True)
            if v["internalNumber"] not in erledigt and zustand["zurueckgestellt"].get(v["internalNumber"]) != stand(v)]


def tage_seit(datum, tag):
    return (datetime.fromisoformat(tag) - datetime.fromisoformat((datum or "2000-01-01")[:10])).days


def reihenfolge(sofort, zustand, tag, zeit, als_reel=False):
    """Fahrzeuge für einen Platz im Plan als Paare (Fahrzeug, letzter Beitrag oder None), das passendste zuerst.
    Normal kommen Neuzugänge zuerst. Die Plätze aus FUER_ALTE gehören Fahrzeugen mit langer Standzeit,
    damit sie auch bei vielen Neuzugängen drankommen."""
    aktuell = {v["internalNumber"]: v for v in sofort}
    offen = {p["nr"] for p in [*zustand["offen"].values(), *archiv(zustand).values()]}
    neue = neue_fahrzeuge(sofort, zustand)
    alte = [aktuell[p["nr"]] | {"beitrag": p} for p in sorted(zustand["gepostet"].values(), key=lambda p: p["datum"])
            if p["nr"] in aktuell and p["nr"] not in offen and tage_seit(p["datum"], tag) >= WIEDERHOLEN
            and tage_seit(aktuell[p["nr"]].get("vehicleCreatedAt"), tag) >= STANDZEIT]
    alte = [(v, v.pop("beitrag")) for v in alte]
    if als_reel:  # sorted lässt die Reihenfolge sonst unverändert
        return sorted(reihenfolge(sofort, zustand, tag, zeit), key=lambda p: len(p[0]["images"]) < REEL_FOTOS)
    paare = [(v, None) for v in neue]
    if (datetime.fromisoformat(tag).weekday(), zeit) in FUER_ALTE:
        lange = [(v, None) for v in reversed(neue) if tage_seit(v.get("vehicleCreatedAt"), tag) >= STANDZEIT]
        return lange + alte + [p for p in paare if p not in lange]
    return paare + alte


def postzeiten(wochentag, neue):
    """Postzeiten eines Tages, je nachdem wie viele Fahrzeuge noch nie gepostet wurden."""
    if not neue and wochentag in PAUSE_OHNE_NEUE and wochentag not in VERGLEICH_TAGE:
        return []
    return sorted(WOCHE[wochentag][:2 if neue >= VIELE_NEUE else 1])


def reel_dran(wochentag, zeiten, zeit):
    return wochentag in REEL_TAGE and zeit == zeiten[-1]


def belegt(zustand, tag, stunde, ausser=None):
    """Der Beitrag, der an diesem Tag schon um diese Zeit online geht oder gegangen ist."""
    for kennung, p in zustand["offen"].items():
        if kennung != ausser and p.get("geplant"):
            wann = datetime.fromisoformat(p["geplant"])
            if wann.date().isoformat() == tag and abs(wann.hour - stunde) < ABSTAND:
                return p
    return next((p for p in zustand["gepostet"].values()
                 if p.get("datum") == tag and "stunde" in p and abs(p["stunde"] - stunde) < ABSTAND), None)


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
    zeit = zeiten[zustand["tag"]["anzahl"]]
    if belegt(zustand, heute_datum(), zeit):  # der Platz ist schon vergeben, das Fahrzeug kommt beim nächsten dran
        zustand["tag"]["anzahl"] += 1
        return False
    als_reel = reel_dran(jetzt().weekday(), zeiten, zeit)
    if vergleich_dran(jetzt().weekday(), zeiten, zeit, zustand) and vergleich_vorschlagen(sofort, zustand, jetzt().weekday() in DUELL_REEL_TAGE):
        zustand["tag"]["anzahl"] += 1
        return True
    for v, post in reihenfolge(sofort, zustand, heute_datum(), zeit, als_reel):
        nr = v["internalNumber"]
        if not post:
            try:
                vorschlagen(v, zustand, als_reel=als_reel)
                zustand["tag"]["anzahl"] += 1
                return True
            except Unvollstaendig as fehler:  # erst wieder versuchen, wenn sich die Daten ändern
                zustand["zurueckgestellt"][nr] = stand(v)
                meldung(f"{fehler} Ich überspringe das Fahrzeug, bis sich die Daten ändern.")
                continue
        tage = tage_seit(post["datum"], heute_datum())
        try:
            vorschlagen(v, zustand, f"🔁 {nr} ist noch nicht verkauft, der letzte Beitrag ist {tage} Tage her. "
                        "Hier ist eine neue Variante:", runde=post.get("runde", 0) + 1, wiederholung=True,
                        als_reel=als_reel)
            zustand["tag"]["anzahl"] += 1
            return True
        except Unvollstaendig as fehler:
            post["datum"] = heute_datum()
            meldung(f"{nr} konnte nicht erneut vorgeschlagen werden. {fehler}")
    return False


def wochenplan(sofort, zustand):
    """Montags eine Übersicht, was in dieser Woche voraussichtlich vorgeschlagen wird."""
    if jetzt().weekday() or jetzt().hour < 8 or zustand.get("wochenplan") == heute_datum() or not zustand.get("instagram_ok"):
        return
    zustand["wochenplan"] = heute_datum()
    meldung("📅 Plan für diese Woche\n" + plan_text(sofort, zustand), leise=True)


def plan_eintraege(sofort, zustand):
    """Was in den nächsten sieben Tagen voraussichtlich vorgeschlagen wird: (Tag, Stunde, als Reel, Fahrzeug oder Vergleich, letzter Beitrag)."""
    heute = datetime.fromisoformat(heute_datum())
    dran, eintraege, verlauf = set(), [], list(zustand.get("vergleiche", []))
    rest = len(neue_fahrzeuge(sofort, zustand))
    for i in range(7):
        tag = heute + timedelta(days=i)
        zeiten = postzeiten(tag.weekday(), rest)
        schon = 0
        if not i and zustand.get("tag", {}).get("datum") == heute_datum():
            zeiten, schon = zustand["tag"].get("zeiten", zeiten), zustand["tag"].get("anzahl", 0)
        for zeit in zeiten[schon:]:
            if not i and zeit <= jetzt().hour or belegt(zustand, tag.date().isoformat(), zeit):
                continue
            als_reel = reel_dran(tag.weekday(), zeiten, zeit)
            k = vergleich_dran(tag.weekday(), zeiten, zeit, zustand) and next(iter(vergleich_moeglich(sofort, zustand, verlauf, tag.date().isoformat())), None)
            if k:
                verlauf.append({"nrn": [v["internalNumber"] for v in k["autos"]], "art": k["art"], "tag": tag.date().isoformat()})
                eintraege.append((tag, zeit, tag.weekday() in DUELL_REEL_TAGE and len(k["autos"]) == 2, k, None))
                continue
            v, post = next((p for p in reihenfolge(sofort, zustand, tag.date().isoformat(), zeit, als_reel)
                            if p[0]["internalNumber"] not in dran), (None, None))
            if v:
                rest -= not post
                dran.add(v["internalNumber"])
                eintraege.append((tag, zeit, als_reel, v, post))
    return eintraege


def plan_name(v):
    """(Name, Nummer, Foto) eines Eintrags im Plan"""
    if "autos" in v:
        return vergleichsname(v["autos"]), vergleich.name(v), v["autos"][0]["images"][0]["card"]
    return daten(v)["name"], v["internalNumber"], v["images"][0]["card"]


def plan_text(sofort, zustand):
    anzahl_neue = len(neue_fahrzeuge(sofort, zustand))
    zeilen = [f"{('Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So')[tag.weekday()]} {zeit} Uhr {'🥊' if 'autos' in v else '🔁' if post else '🆕'}"
              f"{'🎬' if als_reel else ''} {plan_name(v)[0]} ({plan_name(v)[1]})"
              for tag, zeit, als_reel, v, post in plan_eintraege(sofort, zustand)]
    return (f"Noch nie gepostet: {anzahl_neue} von {len(sofort)} Fahrzeugen\n\n"
            + ("\n".join(zeilen) or "Es ist nichts dran.")
            + "\n\n🆕 erster Beitrag, 🔁 Wiederholung mit anderem Foto und Text, 🎬 als Reel, 🥊 Duell oder Vergleich. Neuzugänge rutschen nach vorn. "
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
        bestaetigt = meldung(f"{post['nr']} geht {'heute' if ziel.date() == jetzt().date() else 'morgen'} um {stunde} Uhr online. ⏰\n"
                "Bis dahin kannst du ihn noch sofort posten oder ablehnen.", zustand)
        chat_aufraeumen(post)
        merken(post.setdefault("nachrichten", []), bestaetigt)  # verschwindet, sobald der Beitrag online ist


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
        aktuell = verfuegbare()
    except Exception as fehler:
        meldung(f"{nr} nicht gepostet, die Webseite antwortet nicht ({grund_text(fehler)}).\n"
                "Der Vorschlag bleibt offen, tippe später noch einmal.", zustand)
        return
    if not unveraendert(post, aktuell):  # nie mit veraltetem Preis posten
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
    zustand["gepostet"][media_id] = {"nr": nr, "link": link, "stand": post.get("stand"), "datum": heute_datum(), "stunde": jetzt().hour,
                                      "fotos": post.get("fotos"),
                                      "runde": post.get("runde", 0)}
    if post.get("nrn"):
        zustand["gepostet"][media_id]["nrn"] = post["nrn"]
    if post.get("video") and post.get("haken"):  # womit das Reel anfing, für den Vergleich der Wiedergabezeit
        zustand["gepostet"][media_id]["haken"] = post["haken"]
    if post.get("varianten") and not post.get("video"):  # merken, was gefallen hat, für die nächste Auswahl und den Analysten
        stil = post["varianten"][post.get("wahl", 0)]["stil"]
        zustand["gepostet"][media_id]["stil"] = stil
        zustand["stil_verlauf"] = (zustand.get("stil_verlauf", []) + [stil])[-8:]
        for x in post["varianten"]:
            zahlen = zustand.setdefault("stil_wahl", {}).setdefault(x["stil"], [0, 0])
            zahlen[0] += 1
            zahlen[1] += x["stil"] == stil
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
                zustand["facebook_offen"][media_id] = {f: post.get(f) for f in ("nr", "cap", "fb_text", "bilder", "video")}
                story += "\nIch versuche es beim nächsten Lauf noch einmal."
    meldung(f"{nr} ist auf Instagram online. ✅{story}\n{link}".strip(), zustand)
    chat_aufraeumen(post)
    for alt_id, p in alte.items():
        loeschen_anbieten(zustand, alt_id, p, f"Der alte Beitrag zu {nr} ist noch online.")


def grund_text(fehler):
    return str(fehler) if isinstance(fehler, RuntimeError) else type(fehler).__name__


def ablehnen(post, kennung, zustand, aufheben=False):
    nr = post["nr"]
    del zustand["offen"][kennung]
    schon_online = [p for p in zustand["gepostet"].values() if p["nr"] == nr]
    for p in schon_online:  # dieselbe Änderung nicht noch einmal vorschlagen
        p["stand"], p["fotos"] = post.get("stand"), post.get("fotos")
        if post.get("wiederholung"):  # erst nach der nächsten Frist wieder fragen
            p["datum"] = heute_datum()
    if aufheben:
        post.pop("geplant", None)
        post["weg"] = 0
        archiv(zustand)[kennung] = post
    elif not schon_online and zustand.get("instagram_ok"):  # vor dem Start zählt Ablehnen nur als Test
        zustand["abgelehnt"].append(nr)
    meldung(f"{nr} liegt jetzt im Archiv. Du findest ihn in der App unter Plan." if aufheben else f"{nr} abgelehnt.", zustand)
    chat_aufraeumen(post, auch_whatsapp=True)


def aufraeumen(nr, zustand, loeschen, nur=None):
    """Beiträge zu verkauften oder ersetzten Fahrzeugen löschen oder abhaken. Mit nur geht es um genau einen Beitrag."""
    for media_id in [m for m, p in zustand["loeschen"].items() if p["nr"] == nr and nur in (None, m)]:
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


def scout_lauf(zustand):
    """Wöchentlicher Reichweiten-Bericht. Ein Fehler darin darf das Posten nie stören."""
    rest = naechste_postzeit(zustand)
    if rest is not None and rest < 15 * 60:
        return  # erst der geplante Beitrag, der Bericht kommt beim nächsten Mal
    try:
        import scout
        teile = []
        if scout.lauf(zustand, ig, konto, lambda t: (teile.append(t), meldung(t, leise=True)), facebook_login()):
            if app.aktiv():
                app.privat()["bericht"] = {"zeit": int(time.time()), "zahlen": scout.ZAHLEN, "texte": teile}
                app.melden("Der neue Reichweiten-Bericht ist da.", "Bericht", "zahlen")
            speichern(zustand)
    except Exception as fehler:
        print(f"Scout: {grund_text(fehler)}")  # ohne Adresse, darin stünde das Token
        try:
            meldung(f"🔎 Der Reichweiten-Bericht hat nicht geklappt: {grund_text(fehler)}")
        except Exception:
            pass


def analyst_lauf(zustand):
    """Tägliche Auswertung für die Stilwahl. Ein Fehler darin darf das Posten nie stören."""
    rest = naechste_postzeit(zustand)
    if not facebook_login() or rest is not None and rest < 15 * 60:
        return
    try:
        import analyst
        if analyst.lauf(zustand, ig, konto):
            speichern(zustand)
    except Exception as fehler:
        print(f"Analyst: {grund_text(fehler)}")


def scout_befehl(text, zustand):
    try:
        import scout
        return scout.befehl(text, zustand)
    except Exception as fehler:
        print(f"Scout: {grund_text(fehler)}")  # ohne Adresse, darin stünde das Token


HILFETEXT = """❓ Das kann ich

Von allein:
• Fahrzeuge aus dem Bestand vorschlagen, Neuzugänge zuerst
• Di, Do und So ein Reel aus den Fahrzeugfotos bauen
• nach deiner Freigabe auf Instagram, als Story und auf Facebook posten
• Bild und Link für WhatsApp mitschicken
• melden, wenn sich Preis, Fotos oder Ausstattung ändern
• melden, wenn ein gepostetes Fahrzeug verkauft ist, und den Beitrag löschen
• montags Wochenplan und Reichweiten-Bericht schicken

Mit den Menü-Tasten:
📊 Bericht über Branche und eigene Zahlen
📝 Drehbücher für Reels mit dem Team
🚗 Beitrag oder Reel zu einem Fahrzeug
📅 Plan der nächsten sieben Tage
📋 Offene Vorschläge und Termine
👀 Beobachtete Konten

Das kannst du auch schreiben:
Reel 21014 – Reel zu diesem Fahrzeug
Beitrag 21014 – Beitrag mit Bildern
Konto @name – Konto beobachten
Konto weg @name – nicht mehr beobachten

Freie Fragen verstehe ich nicht, nur diese Befehle. Ich starte tagsüber etwa alle 30 bis 60 Minuten. Nach deiner ersten Nachricht reagiere ich eine Viertelstunde lang sofort."""


def offen_text(zustand):
    zeilen = []
    for p in zustand["offen"].values():
        wann = f"geht am {datetime.fromisoformat(p['geplant']):%d.%m. um %H Uhr} online ⏰" if p.get("geplant") else "wartet auf deine Freigabe"
        zeilen.append(f"• {'Reel' if p.get('video') else 'Beitrag'} {p['nr']} {wann}")
    zeilen += [f"• {nr}: alter Beitrag noch online, löschen oder abhaken" for nr in dict.fromkeys(p["nr"] for p in zustand["loeschen"].values())]
    return "📋 Das ist offen\n" + "\n".join(zeilen) if zeilen else "📋 Gerade ist nichts offen. Der nächste Vorschlag kommt von allein."


def fahrzeug_auswahl():
    """Die neuesten Fahrzeuge mit je einer Taste für Beitrag und Reel."""
    autos = sorted((v for v in alle_fahrzeuge() if verfuegbar(v)), key=lambda v: v.get("vehicleCreatedAt") or "", reverse=True)[:10]
    text = "🚗 Welches Fahrzeug?\n\n" + "\n".join(f"{v['internalNumber']}: {daten(v)['name']}, {eur(v['price'])}" for v in autos)
    return (text + "\n\nEin anderes? Schreib zum Beispiel „Reel 21014“ oder „Beitrag 21014“.",
            [[f"📷 Beitrag {v['internalNumber']}", f"🎬 Reel {v['internalNumber']}"] for v in autos] + [[MENUE]])


def beitrag_auf_wunsch(nr, zustand):
    if any(p["nr"] == nr for p in zustand["offen"].values()):  # sonst ginge ein schon freigegebener Termin verloren
        meldung(f"Zu {nr} ist schon ein Vorschlag offen.", zustand)
        return
    v = next((v for v in alle_fahrzeuge() if v["internalNumber"] == nr and verfuegbar(v)), None)
    if not v:
        meldung(f"{nr} ist nicht als sofort lieferbar online oder nur für Gewerbe/Export.", zustand)
        return
    runden = [p.get("runde", 0) + 1 for p in zustand["gepostet"].values() if p["nr"] == nr]
    try:
        vorschlagen(v, zustand, runde=max(runden, default=0), wiederholung=bool(runden))
    except Unvollstaendig as fehler:
        meldung(str(fehler), zustand)


def menue_befehl(text, zustand):
    """Tasten aus dem Menü und die Befehle mit Schrägstrich. Meldet zurück, ob es einer war."""
    if text.startswith("/"):
        text = BEFEHLE.get(text[1:].split("@")[0].lower(), MENUE)
    if wunsch := re.fullmatch(r"(?:📷\s*)?beitrag\s+(?:s\.?\s*)?(\d{4,6})", text, re.I):
        beitrag_auf_wunsch(f"S.{wunsch[1]}", zustand)
    elif text == MENUE or text.lower() in ("menü", "menu"):
        offen = bool(zustand["offen"] or zustand["loeschen"])
        meldung("Was möchtest du tun?", knoepfe=HAUPTMENUE + ([[ZURUECK]] if offen else []))
    elif text == ZURUECK:
        meldung("Hier sind die Tasten zur Freigabe. 👇", zustand)
    elif text == BERICHT:
        meldung(scout_befehl("Scout", zustand) or "Der Bericht ist gerade nicht verfügbar.", zustand)
    elif text == KONTEN:
        meldung((scout_befehl("Konten", zustand) or "Die Liste ist gerade nicht verfügbar.")
                + "\n\nHinzufügen: „Konto @name“\nEntfernen: „Konto weg @name“", zustand)
    elif text == OFFEN:
        meldung(offen_text(zustand), zustand)
    elif text == HILFE or text.lower() == "hilfe":
        meldung(HILFETEXT, zustand)
    elif text == PLAN:
        meldung("📅 Die nächsten sieben Tage\n" + plan_text([v for v in alle_fahrzeuge() if verfuegbar(v)], zustand), zustand)
    elif text == FAHRZEUG:
        auswahl, knoepfe = fahrzeug_auswahl()
        meldung(auswahl, knoepfe=knoepfe)
    elif text == DREHBUCH:
        import scout
        titel = scout.drehbuch_titel(zustand)
        meldung("📝 Welches Drehbuch? Die drei aus dem letzten Bericht stehen oben.",
                knoepfe=[[f"📝 {x}" for x in titel[i:i + 2]] for i in range(0, len(titel), 2)] + [[MENUE]])
    elif text.startswith("📝 "):
        import scout
        meldung(scout.drehbuch(text[2:].strip()) or "Dieses Drehbuch kenne ich nicht mehr.")
    else:
        return False
    return True


def menue_vorstellen(zustand):
    """Richtet die Menütaste von Telegram ein und zeigt das Menü nach einer Änderung einmal."""
    if zustand.get("menue") == MENUE_STAND or jetzt().hour < 8:
        return
    try:
        tg("setMyCommands", commands=json.dumps([{"command": k, "description": re.sub(r"^\W+", "", b)} for k, b in BEFEHLE.items()]))
        meldung("Neu: Du kannst mich jetzt über Tasten bedienen. 👇\nTippe auf ❓ Hilfe, dann zeige ich dir alles, was ich kann."
                if not zustand["offen"] else "Neu: Du kannst mich jetzt über Tasten bedienen. Tippe unten auf „☰ Menü“. 👇", zustand)
        zustand["menue"] = MENUE_STAND
    except (RuntimeError, requests.RequestException) as fehler:
        print(f"Menü: {grund_text(fehler)}")


def antwort_verarbeiten(text, gesendet, zustand):
    aktion, _, nr = text.partition(" · ")
    aktion = POSTEN_ALT.get(aktion, aktion)
    if wunsch := re.fullmatch(r"(?:🎬\s*)?reel\s+(?:s\.?\s*)?(\d{4,6})", text, re.I):
        zustand["reelwunsch"] = f"S.{wunsch[1]}"
        meldung(f"🎬 Ich baue ein Reel zu S.{wunsch[1]}. Das dauert etwa zehn Minuten.")
        return
    try:
        with app.stumm():  # Auskünfte bleiben in Telegram, neue Vorschläge meldet die App trotzdem
            erledigt = menue_befehl(text, zustand)
        if erledigt:
            return
    except Exception as fehler:  # eine Auskunft darf den Lauf nie abbrechen
        print(f"Menü: {grund_text(fehler)}")
        meldung(f"Das hat gerade nicht geklappt: {grund_text(fehler)}\nBitte später noch einmal tippen.", zustand, leise=True)
        return
    if auskunft := scout_befehl(text, zustand):
        meldung(auskunft, leise=True)
        return
    plan = re.fullmatch(re.escape(PLANEN) + r"(Heute|Morgen) \d+ Uhr", aktion)
    if aktion in (LOESCHEN, ERLEDIGT):
        aufraeumen(nr, zustand, aktion == LOESCHEN)
    elif plan or aktion in (POSTEN, NUR_BEITRAG, ABLEHNEN):
        kennung = next((k for k, p in zustand["offen"].items() if p["nr"] == nr), None)
        if not kennung:
            meldung(f"Zu {nr} gibt es keinen offenen Vorschlag mehr.", zustand, leise=True)
        elif aktion == ABLEHNEN:
            ablehnen(zustand["offen"][kennung], kennung, zustand)
        elif plan:
            planen(zustand["offen"][kennung], aktion, gesendet, zustand)
        else:
            zustand["offen"][kennung].pop("geplant", None)
            freigeben(zustand["offen"][kennung], kennung, zustand, aktion == POSTEN)
    elif zustand["offen"] or zustand["loeschen"]:  # jede andere Nachricht holt weggedrückte Tasten zurück
        meldung("Hier sind die Tasten wieder. 👇", zustand, leise=True)
    else:
        meldung("Das habe ich nicht verstanden. Tippe auf eine der Tasten, unter ❓ Hilfe steht alles, was ich kann. 👇", zustand, leise=True)


# ---------- AFK App ----------
BESTAND = {"sofort": []}


def app_whatsapp(nr, name, bild, link, geprueft):
    if app.aktiv():
        alte = [w for w in app.privat()["whatsapp"] if w["nr"] != nr]
        app.privat()["whatsapp"] = [{"nr": nr, "name": name, "bild": bild, "link": link, "geprueft": geprueft}, *alte][:10]


def app_zeigen(zustand):
    """Legt alles ab, was die App anzeigt. Ein Fehler darin darf das Posten nie stören."""
    if not app.aktiv():
        return
    try:
        import analyst, scout
        sofort = BESTAND["sofort"]
        bilder = {v["internalNumber"]: v["images"][0]["card"] for v in sofort}

        def grund(nr, stand_):
            return {"nr": nr, "name": (stand_.get("Bezeichnung") or nr).split(" | ")[0], "preis": stand_.get("Preis", ""), "foto": bilder.get(nr.split(" + ")[0], "")}

        import reelstile

        def karte(kennung, p):
            text, _, rest = p["cap"].partition("\n\n")
            return grund(p["nr"], p.get("stand") or {}) | {
                "id": kennung, "text": text, "rest": rest, "bilder": p["bilder"], "video": p.get("video"), "geplant": p.get("geplant"),
                "varianten": [{f: x[f] for f in ("name", "bild", "text")} for x in (not p.get("video") and p.get("varianten")) or []],
                "wahl": p.get("wahl", 0), "reelstil": reelstile.NAMEN.get(p.get("reelstil"), ""), "duell": len(p.get("nrn") or []) == 2}

        offen = [karte(i, p) for i, p in zustand["offen"].items()]
        aufgehoben = [karte(i, p) | {"da": all(n in bilder for n in p.get("nrn") or [p["nr"]])} for i, p in archiv(zustand).items()]
        online = [grund(p["nr"], p.get("stand") or {}) | {"id": m, "link": p.get("link", ""), "datum": p.get("datum", ""),
                                                           "facebook": p.get("facebook") or ("folgt" if m in zustand["facebook_offen"] else "")}
                  for m, p in zustand["gepostet"].items() if m not in zustand["loeschen"]]
        s = scout.vorbereiten(zustand)
        app.veroeffentlichen({
            "repo": env("GITHUB_REPOSITORY"), "zweig": env("GITHUB_REF_NAME"),
            "verbunden": bool(zustand.get("instagram_ok")), "loeschbar": facebook_login(),
            "offen": offen, "archiv": aufgehoben, "online": online,
            "alte": [{"id": m, "nr": p["nr"], "link": p.get("link", "")} for m, p in zustand["loeschen"].items()],
            "plan": [{"tag": t.date().isoformat(), "stunde": z, "reel": r, "neu": not p, "vergleich": "autos" in v,
                      **dict(zip(("name", "nr", "foto"), plan_name(v)))} for t, z, r, v, p in plan_eintraege(sofort, zustand)],
            "fahrzeuge": [{"nr": v["internalNumber"], "name": daten(v)["name"], "preis": eur(v["price"]), "foto": v["images"][0]["card"]}
                          for v in sorted(sofort, key=lambda v: v.get("vehicleCreatedAt") or "", reverse=True)],
            "analyst": analyst.fuer_app(zustand),
            "konten": list(s["konten"]), "ideen": [scout.IDEEN[i][1] for i in s["ideen"][-3:]],
            "skripte": [{"titel": i[1], "hook": i[2], "wer": scout.DREHBUECHER[i[1]][0], "szenen": scout.DREHBUECHER[i[1]][1],
                         "text": scout.DREHBUECHER[i[1]][2], "beispiel": scout.beispiel(i[1])} for i in scout.IDEEN if i[1] in scout.DREHBUECHER]})
    except Exception as fehler:
        print(f"App: Stand nicht gebaut ({type(fehler).__name__})")


def app_auftrag(a, zustand):
    """Führt einen Auftrag aus der App aus. Meldet einen Text zurück oder None, wenn schon eine Meldung kam."""
    art, kennung, nr = a.get("art"), str(a.get("ziel") or ""), str(a.get("nr") or "")
    if kennung in archiv(zustand) and art in ("posten", "planen", "holen", "archiv_weg"):
        if art == "archiv_weg":
            nr = archiv(zustand).pop(kennung)["nr"]
            if nr not in zustand["abgelehnt"] and not any(p["nr"] == nr for p in zustand["gepostet"].values()):
                zustand["abgelehnt"].append(nr)
            return f"{nr} ist ganz abgelehnt."
        if not aus_archiv(kennung, zustand):
            return "Die Angaben haben sich inzwischen geändert. Die neue Fassung wartet bei deinen Vorschlägen auf Freigabe."
        if art == "holen":
            return "Der Beitrag steht wieder bei deinen Vorschlägen."
    if art in ("holen", "archiv_weg"):
        raise RuntimeError("Dieser Beitrag liegt nicht mehr im Archiv.")
    if art in ("posten", "planen", "ablehnen", "archivieren", "text", "raus", "stile", "reelstil"):
        post = zustand["offen"].get(kennung)
        if not post:
            raise RuntimeError("Diesen Vorschlag gibt es nicht mehr. Vielleicht hat ihn schon jemand erledigt.")
        if art in ("posten", "planen", "text"):
            variante_waehlen(post, a["variante"] if isinstance(a.get("variante"), int) else None)
        if art == "reelstil":
            return reelstil_wechseln(post, zustand)
        if art == "stile":
            neue_varianten(post, zustand)
            return "Zwei andere Titelbilder sind da."
        elif art == "posten":
            post.pop("geplant", None)
            freigeben(post, kennung, zustand, a.get("story") is not False)
            if kennung in zustand["offen"]:
                raise RuntimeError("Der Beitrag ist noch nicht online.")
        elif art in ("ablehnen", "archivieren"):
            ablehnen(post, kennung, zustand, aufheben=art == "archivieren")
        elif art == "raus":
            post.pop("geplant", None)
            meldung(f"{post['nr']} ist aus dem Plan genommen und wartet wieder auf Freigabe.", zustand)
        elif art == "planen":
            ziel = datetime.fromisoformat(f"{a.get('tag')}T{int(a.get('stunde')):02d}:00").replace(tzinfo=ZoneInfo("Europe/Berlin"))
            if not jetzt() < ziel < jetzt() + timedelta(days=15) or not 9 <= ziel.hour <= 20:
                raise RuntimeError("Dieser Zeitpunkt geht nicht. Möglich ist 9 bis 20 Uhr in den nächsten 14 Tagen.")
            post["geplant"] = ziel.isoformat()
            anderer = belegt(zustand, ziel.date().isoformat(), ziel.hour, kennung)
            meldung(f"{post['nr']} geht am {ziel:%d.%m. um %H Uhr} online. ⏰"
                    + (f"\nAchtung: Fast zur selben Zeit ist auch {anderer['nr']} dran." if anderer else ""), zustand)
        else:  # nur der Werbetext oben. Preis, Verbrauch und Finanzierung sind Pflichtangaben und bleiben unverändert.
            text = "\n".join(z.strip() for z in str(a.get("text") or "").splitlines() if z.strip())
            if not text:
                raise RuntimeError("Der Text ist leer.")
            text_setzen(post, text)
            return "Der Text ist übernommen."
    elif art == "fahrzeug":
        if not re.fullmatch(r"S\.\d{4,6}", nr):
            raise RuntimeError("Diese Fahrzeugnummer kenne ich nicht.")
        if not a.get("reel"):
            beitrag_auf_wunsch(nr, zustand)
        elif any(p["nr"] == nr and not p.get("video") and p.get("geplant") for p in zustand["offen"].values()):
            raise RuntimeError(f"Zu {nr} ist schon ein Beitrag geplant. Nimm ihn zuerst aus dem Plan.")
        else:
            zustand["reelwunsch"] = nr
            reelwunsch(zustand)
    elif art == "vergleich":
        if not vergleich_vorschlagen(list(verfuegbare().values()), zustand):
            raise RuntimeError("Gerade gibt der Bestand kein neues Duell her.")
    elif art in ("loeschen", "abhaken"):
        alt = kennung in zustand["loeschen"]
        post = zustand["loeschen"].get(kennung) or (art == "loeschen" and zustand["gepostet"].get(kennung))
        if not post:
            raise RuntimeError("Diesen Beitrag gibt es nicht mehr.")
        if art == "loeschen" and not facebook_login():
            raise RuntimeError("Löschen geht nur direkt in Instagram.")
        nr = post["nr"]
        if not alt:
            zustand["loeschen"][kennung] = {"nr": nr, "link": post.get("link", ""), "facebook": post.get("facebook")}
        aufraeumen(nr, zustand, art == "loeschen", kennung)
        if kennung in zustand["loeschen"]:
            raise RuntimeError("Der Beitrag ist noch online.")
        if not alt and nr not in zustand["abgelehnt"]:  # sonst schlägt der Bot ihn gleich wieder als neu vor
            zustand["abgelehnt"].append(nr)
    elif art == "bericht":
        scout_befehl("Scout", zustand)
        scout_lauf(zustand)
    elif art == "konto":
        name = str(a.get("name") or "").strip().lstrip("@")
        text = scout_befehl(f"Konto {'weg ' if a.get('weg') else ''}@{name}", zustand)
        if not text:
            raise RuntimeError("Das ist kein gültiger Instagram-Name.")
        return text
    elif art == "gedreht":
        titel, liste = str(a.get("titel"))[:80], app.privat()["gedreht"]
        if a.get("an") and titel not in liste:
            liste.append(titel)
        elif not a.get("an") and titel in liste:
            liste.remove(titel)
        return "Gemerkt."
    elif art == "geraet":
        if not app.geraet_merken(str(a.get("geraet"))[:40], str(a.get("wer") or "")[:30], a.get("abo")):
            raise RuntimeError("Dieses Handy konnte ich nicht für Mitteilungen anmelden.")
        app.push("AFK App", "Mitteilungen sind eingeschaltet.", nur=str(a.get("geraet"))[:40])
        return "Mitteilungen sind eingeschaltet."
    elif art == "geraet_weg":
        app.privat()["geraete"] = [g for g in app.privat()["geraete"] if g["id"] != a.get("geraet")]
        return "Das Handy bekommt keine Mitteilungen mehr."
    else:
        raise RuntimeError("Diesen Auftrag kenne ich nicht.")


def app_antworten(zustand):
    """Arbeitet Aufträge aus der App ab und meldet zurück, ob welche dabei waren."""
    geantwortet = False
    for nummer, a in app.auftraege(zustand.get("app_zuletzt", 0)):
        zustand["app_zuletzt"] = nummer
        if not a:
            speichern(zustand)
            app.loeschen(nummer)
            continue
        geantwortet = True
        app.beginnen(a)
        speichern(zustand)  # zuerst merken, damit nichts doppelt ausgeführt wird
        app.loeschen(nummer)
        try:
            app.beenden(app_auftrag(a, zustand) or "")
        except Exception as fehler:
            texte = (app._s["auftrag"] or {}).get("texte") or []
            app.beenden("\n".join([*texte, grund_text(fehler)]) if isinstance(fehler, RuntimeError)
                        else f"Das hat nicht geklappt ({type(fehler).__name__}).", ok=False)
        speichern(zustand)
    return geantwortet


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
            for p in zustand["offen"].values():  # die getippte Taste verschwindet mit dem Vorschlag
                if m["text"].strip().endswith(f" · {p['nr']}"):
                    merken(p.setdefault("nachrichten", []), m)
            antwort_verarbeiten(m["text"].strip(), m.get("date") or time.time(), zustand)
            geantwortet = True
        speichern(zustand)
    return geantwortet


def auf_antwort_warten(zustand, wach):
    """Reagiert eine Zeit lang sofort und bleibt vor einer Postzeit wach, damit der Beitrag pünktlich kommt."""
    ende = time.time() + (WARTEN if wach else 0)
    spaetestens = time.time() + 3 * WARTEN  # der Lauf darf höchstens 130 Minuten dauern
    while zustand["offen"] or time.time() < ende:
        geplante_posten(zustand)
        rest = naechste_postzeit(zustand)
        bald = rest is not None and rest <= VORLAUF
        if time.time() >= ende and not bald:
            break
        pause = 8 if app.aktiv() else 50  # die App soll nicht fast eine Minute warten müssen
        da = antworten(zustand, warten=max(1, min(pause, int(rest) + 1)) if bald else pause)
        if app_antworten(zustand) or da:
            ende = max(ende, min(time.time() + WARTEN, spaetestens))
        if reelwunsch(zustand):
            ende = time.time() + WARTEN
        scout_lauf(zustand)


def main():
    zustand = json.loads(ZUSTAND.read_text(encoding="utf-8")) if ZUSTAND.exists() else {}
    zustand.pop("bekannt", None)
    zustand.setdefault("offset", 0)
    zustand.setdefault("abgelehnt", [])
    for feld in ("offen", "gepostet", "loeschen", "zurueckgestellt", "facebook_offen"):
        zustand.setdefault(feld, {})
    fach = zustand.get("app_fach")
    app.start(github, zustand)
    if zustand.get("app_fach") != fach:  # neuer Briefkasten, sofort merken
        speichern(zustand)
    instagram_pruefen(zustand)
    alle = alle_fahrzeuge()
    sofort = BESTAND["sofort"] = [v for v in alle if verfuegbar(v)]
    aktuell = {v["internalNumber"]: v for v in sofort}
    facebook_nachholen(zustand, aktuell)
    menue_vorstellen(zustand)
    app_zeigen(zustand)
    da = antworten(zustand)  # er ist gerade am Handy, also danach noch kurz auf Antworten warten
    da = app_antworten(zustand) or da
    wunsch = env("FAHRZEUGNUMMER").upper()
    if wunsch.startswith("REEL "):
        zustand["reelwunsch"] = wunsch.removeprefix("REEL ").strip()
    if reelwunsch(zustand):
        neu = True
    elif wunsch and not wunsch.startswith("REEL "):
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
    scout_lauf(zustand)
    analyst_lauf(zustand)
    auf_antwort_warten(zustand, neu or da)
    videos_aufraeumen(zustand)
    speichern(zustand)


if __name__ == "__main__":
    main()
