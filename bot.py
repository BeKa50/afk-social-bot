"""AFK Social Media Bot für GitHub Actions.
Jeder Lauf: 1) Telegram-Freigaben abarbeiten  2) höchstens ein neues Fahrzeug vorschlagen.
"""
import html, json, os, subprocess, time
from pathlib import Path
import requests

API = ("https://api.x.aks-prod.audaris.net/v1/clients/1927/website-vehicles"
       "?website=62e12435396dabc9d706cf9f")
FOTOS = [1, 3, 5, 8, 10]          # 1 = Titelbild, bis 7 außen, ab 8 innen
IG = "https://graph.instagram.com/v26.0"
ZUSTAND = Path("zustand.json")
BILDER = Path("bilder")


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


def meldung(text, **extra):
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
def fahrzeuge():
    alle = []
    for skip in range(0, 2000, 100):
        j = requests.get(f"{API}&limit=100&skip={skip}", timeout=60).json()
        alle += j["data"]
        if not j["data"] or len(alle) >= j["total"]:
            break
    return [v for v in alle if v.get("deliveryDays") == 0 and v.get("isInStock")
            and not v.get("reservedUntil") and v.get("images")]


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
    f = v.get("financing") or {}
    pflicht = ("monthlyRate", "paybackPeriod", "netCreditSum", "nominalPercentageRate",
               "annualPercentageRate", "grossCreditSum", "infoHTML")
    return dict(
        name=f"{v['manufacturerName']} {v['modelName']} {teile[0] if teile else ''}".strip(),
        extras=" | ".join(teile[1:]),
        steuer=("differenzbesteuert nach § 25a UStG" if v.get("vatMode") == "DIFFERENTIAL"
                else "inkl. 19% MwSt."),
        wltp=wltp,
        upe=v["priceOriginal"] if (v.get("priceOriginal") or 0) > v["price"] * 1.02 else 0,
        fin=f if all(f.get(k) for k in pflicht) else None,
        ez="EZ " + ".".join(reversed(v["registration"].split("-"))) if v.get("registration") else "",
        km=de(v.get("mileage", 0)) + " km",
        ps=f"{round(v.get('enginePower', 0) * 1.35962)} PS",
        art={"USED": "Gebrauchtfahrzeug", "USED_ONEYEAR": "Jahreswagen",
             "ONEDAYREGISTRATION": "Tageszulassung", "NEW": "Neuwagen"}.get(v.get("usageState"), ""),
        getriebe={"AUTOMATIC": "Automatik", "MANUAL": "Schaltgetriebe"}.get(v.get("gearboxType"), ""),
        sprit={"PETROL": "Benzin", "PETROL_E10": "Benzin (E10)", "DIESEL": "Diesel"}.get(v.get("engineType"), ""),
    )


def block(*zeilen):
    return "\n".join(z for z in zeilen if z)


def texte(v):
    d = daten(v)
    f = d["fin"]
    finanz = ""
    if f:
        finanz = block(
            f"² Finanzierungsbeispiel, monatliche Rate: {de(f['monthlyRate'], 2)} €",
            f"Laufzeit: {f['paybackPeriod']} Monate",
            f"Anzahlung: {de(f.get('initialPayment') or 0, 2)} €",
            f"Nettodarlehensbetrag: {de(f['netCreditSum'], 2)} €",
            f"Gebundener Sollzins p. a.: {de(f['nominalPercentageRate'], 2)} %",
            f"Effektiver Jahreszins: {de(f['annualPercentageRate'], 2)} %",
            f"Schlussrate: {de(f['finalPayment'], 2)} €" if f.get("finalPayment") else "",
            f"Gesamtbetrag: {de(f['grossCreditSum'], 2)} €",
            f["infoHTML"].strip(),
            "Achtung! Kreditaufnahme kostet Geld.")
    tags = ["afk_automobile", v["manufacturerName"], v["modelName"], d["art"], "Straubing"]
    tags = ["".join(c for c in t if c.isalnum() or c == "_") for t in tags]
    cap = "\n\n".join(x for x in [
        block(d["name"], d["extras"]),
        block(" · ".join(x for x in [d["art"], d["ez"], d["km"]] if x),
              " · ".join(x for x in [d["ps"], d["getriebe"], d["sprit"], v.get("exteriorColorName")] if x),
              "Nr. " + v["internalNumber"]),
        d["wltp"],
        block(f"Barpreis: {eur(v['price'])}, {d['steuer']}", f"UPE: {eur(d['upe'])} ¹" if d["upe"] else ""),
        finanz,
        "¹ Ehemaliger Neupreis (Unverbindliche Preisempfehlung des Herstellers am Tag der Erstzulassung). "
        "Preisvorteil und Ersparnis errechnen sich gegenüber diesem Neupreis." if d["upe"] else "",
        " ".join(dict.fromkeys("#" + t for t in tags if t)),
    ] if x)
    wa = block(d["name"], " · ".join(x for x in [d["ez"], d["km"], d["ps"], d["getriebe"]] if x),
               f"Barpreis: {eur(v['price'])}, {d['steuer']}", d["wltp"],
               "Mehr auf www.afkonline.de/angebote/")
    return cap, wa


# ---------- Bilder ----------
def seite(v, nr, story=False):
    d = daten(v)
    e = html.escape
    hoehe = 1920 if story else 1350
    foto = e(v["images"][nr - 1]["full"])
    if nr != 1:
        inhalt = f'<img src="{foto}" style="width:1080px;height:{hoehe}px;object-fit:contain">'
    else:
        f = None if story else d["fin"]
        upe = 0 if story else d["upe"]
        rate = (f'<div style="position:absolute;left:40px;bottom:20px;background:#000;color:#fff;font:bold 36px Arial;'
                f'padding:16px 22px">mtl. ca. {de(f["monthlyRate"])},- € ²</div>') if f else ""
        warnung = '<div style="font:bold 32px Arial;margin-bottom:16px">Achtung! Kreditaufnahme kostet Geld.</div>' if f else ""
        streich = (f'<div style="font:38px Arial;color:#555;margin-top:14px"><s style="text-decoration-color:#d00">{eur(upe)} ¹</s>'
                   f'<span style="background:#000;color:#fff;font:bold 34px Arial;padding:4px 14px;margin-left:16px">'
                   f'-{round((1 - v["price"] / upe) * 100)}%</span></div>') if upe else ""
        inhalt = f"""<div style="height:{180 if story else 0}px"></div>
<div style="position:relative;height:810px"><img src="{foto}" style="width:1080px;height:810px;object-fit:cover">{rate}</div>
<div style="padding:20px 50px">{warnung}<div style="font:bold 48px Arial">{e(d['name'])}</div>{streich}
<div style="font:bold 88px Arial;margin-top:12px">{eur(v['price'])}</div>
<div style="font:30px Arial;color:#444">{d['steuer']}</div>
<div style="font:26px Arial;margin-top:22px">{d['wltp']}</div></div>"""
    return (f'<!doctype html><meta charset="utf-8"><body style="margin:0;width:1080px;height:{hoehe}px;'
            f'background:#fff;overflow:hidden">{inhalt}</body>'), hoehe


def bilder_erzeugen(v):
    from playwright.sync_api import sync_playwright
    BILDER.mkdir(exist_ok=True)
    stamm = "".join(c for c in v["internalNumber"] if c.isalnum()) + f"-{int(time.time())}"
    auftraege = [(n, False) for n in FOTOS if n <= len(v["images"])] + [(1, True)]
    dateien = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for nr, story in auftraege:
            inhalt, hoehe = seite(v, nr, story)
            page = browser.new_page(viewport={"width": 1080, "height": hoehe})
            page.set_content(inhalt, wait_until="networkidle", timeout=60000)
            if not page.evaluate("[...document.images].every(i => i.complete && i.naturalWidth)"):
                raise RuntimeError(f"Foto {nr} konnte nicht geladen werden.")
            datei = BILDER / f"{stamm}-{'status' if story else nr}.jpg"
            page.screenshot(path=str(datei), type="jpeg", quality=92)
            page.close()
            dateien.append(datei.as_posix())
        browser.close()
    return dateien


# ---------- Vorschlagen und Veröffentlichen ----------
def vorschlagen(v, zustand):
    nr = v["internalNumber"]
    if not daten(v)["wltp"] and v.get("mileage", 0) < 10000:
        raise RuntimeError(f"{nr}: WLTP-Werte fehlen.")
    cap, wa = texte(v)
    if len(cap) > 2200:
        raise RuntimeError(f"{nr}: Text zu lang.")
    dateien = bilder_erzeugen(v)
    for datei in dateien:
        with open(datei, "rb") as f:
            tg("sendPhoto", chat_id=env("TELEGRAM_CHAT_ID"), files={"photo": f})
    meldung(cap)
    meldung("Für den WhatsApp-Status (letztes Bild):\n\n" + wa)
    kennung = str(int(time.time()))
    zustand["offen"][kennung] = {"nr": nr, "cap": cap, "bilder": dateien[:-1]}
    meldung(f"Fahrzeug {nr} posten? (Antwort dauert bis zu 30 Minuten)", reply_markup=json.dumps(
        {"inline_keyboard": [[{"text": "✅ Freigeben", "callback_data": "ok:" + kennung},
                              {"text": "❌ Ablehnen", "callback_data": "no:" + kennung}]]}))


def ig(methode, pfad, **werte):
    werte["access_token"] = env("INSTAGRAM_TOKEN")
    ziel = {"params": werte} if methode == "GET" else {"data": werte}
    return antwort(requests.request(methode, f"{IG}/{pfad}", timeout=90, **ziel), "Instagram")


def warte(container):
    for _ in range(30):
        status = ig("GET", container, fields="status_code")["status_code"]
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            break
        time.sleep(5)
    raise RuntimeError("Instagram konnte ein Bild nicht verarbeiten.")


def veroeffentlichen(post):
    basis = f"https://raw.githubusercontent.com/{env('GITHUB_REPOSITORY')}/{env('GITHUB_REF_NAME')}/"
    ich = ig("GET", "me", fields="user_id")["user_id"]
    teile = []
    for datei in post["bilder"]:
        teil = ig("POST", f"{ich}/media", image_url=basis + datei, is_carousel_item="true")["id"]
        warte(teil)
        teile.append(teil)
    container = ig("POST", f"{ich}/media", media_type="CAROUSEL", children=",".join(teile), caption=post["cap"])["id"]
    warte(container)
    ig("POST", f"{ich}/media_publish", creation_id=container)


def freigaben(zustand):
    for u in tg("getUpdates", offset=zustand["offset"], timeout=0,
                allowed_updates=json.dumps(["callback_query"])):
        zustand["offset"] = u["update_id"] + 1
        q = u.get("callback_query")
        if not q or str(q["from"]["id"]) != env("TELEGRAM_CHAT_ID"):
            continue
        aktion, _, kennung = q.get("data", "").partition(":")
        post = zustand["offen"].pop(kennung, None)
        if not post:
            continue
        speichern(zustand)  # zuerst merken, damit nichts doppelt gepostet wird
        if aktion != "ok":
            meldung(f"{post['nr']} abgelehnt.")
            continue
        try:
            veroeffentlichen(post)
            meldung(f"{post['nr']} ist online. ✅")
        except Exception as fehler:
            grund = str(fehler) if isinstance(fehler, RuntimeError) else type(fehler).__name__
            meldung(f"{post['nr']} nicht gepostet: {grund}\nBitte auf Instagram prüfen und "
                    "bei Bedarf manuell neu starten.")


def main():
    zustand = json.loads(ZUSTAND.read_text(encoding="utf-8")) if ZUSTAND.exists() else {}
    zustand.setdefault("offset", 0)
    zustand.setdefault("offen", {})
    freigaben(zustand)
    sofort = fahrzeuge()
    wunsch = env("FAHRZEUGNUMMER").upper()
    auswahl = None
    if wunsch:
        auswahl = next((v for v in sofort if v["internalNumber"].upper() == wunsch), None)
        if not auswahl:
            meldung(f"{wunsch} ist nicht als sofort lieferbar online.")
    elif "bekannt" not in zustand:  # erster Lauf: Bestand nur merken
        zustand["bekannt"] = [v["internalNumber"] for v in sofort]
        meldung(f"Bot ist eingerichtet. {len(sofort)} Fahrzeuge gemerkt.")
    else:
        neu = [v for v in sofort if v["internalNumber"] not in zustand["bekannt"]]
        auswahl = min(neu, key=lambda v: v.get("vehicleCreatedAt", ""), default=None)
    if auswahl:
        bekannt = zustand.setdefault("bekannt", [v["internalNumber"] for v in sofort])
        if auswahl["internalNumber"] not in bekannt:
            bekannt.append(auswahl["internalNumber"])
        try:
            vorschlagen(auswahl, zustand)
        except RuntimeError as fehler:
            meldung(str(fehler))
    speichern(zustand)


if __name__ == "__main__":
    main()
