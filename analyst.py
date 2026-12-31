"""Analyst: Schaut einmal am Tag, welche Art von Beitrag bei anderen Autohäusern, in anderen Branchen und bei euch selbst
besser läuft als üblich, und gewichtet danach die Stile aus stile.py. Es wird nur über die offizielle Schnittstelle gelesen.
Gemerkt werden nur Verhältnisse zum üblichen Wert eines Kontos, keine absoluten Zahlen.
"""
import re
from datetime import datetime
from math import log2
from statistics import median
import requests
import haken
import scout
import stile

MUSTER = {**stile.MUSTER, "vergleich": "vergleich"}
STILNAMEN = {**{s: x[0] for s, x in stile.STILE.items()}, "vergleich": "Duell und Vergleich"}

# Startliste für andere Branchen. Was die Schnittstelle zweimal nicht findet, fliegt von selbst raus.
ANDERE = ["sixt", "ikeadeutschland", "edeka", "bvg_weilwirdichlieben", "lidlde", "dm_deutschland", "hornbach_de", "obi_de"]
JE_LAUF = 8          # so viele Konten pro Tag, damit Instagram nicht zu oft gefragt wird
TAGE = 45            # so weit schaut er zurück
MINDESTENS = 5       # so viele Beiträge braucht ein Konto, damit „üblich“ etwas aussagt
VORSICHT = 8         # je höher, desto mehr Beiträge braucht es, bis sich ein Gewicht bewegt
FELDER = "id,caption,like_count,comments_count,media_product_type,timestamp,permalink"

ZEICHEN = {
    "frage": r"^[^\n]*\?", "pov": r"\bpov\b|wenn du |der moment|that moment|when you",
    "humor": r"[😂🤣😅😆🙃]|haha|niemand:|^[„\"“]", "preis": r"\d\s?(?:€|euro)|\bpreis|angebot|rabatt|monatlich|\bmtl",
    "zahl": r"^\W*\d|\d\s?(?:ps|km|%|prozent)\b", "alltag": r"montag|freitag|samstag|sonntag|wochenende|feierabend|familie|urlaub|alltag",
    "innen": r"innenraum|cockpit|interieur|\bsitz|lenkrad", "farbe": r"\bfarbe|orange|\bblau|\brot\b|\bgrün|\bgelb|\bbunt",
    "vergleich": r"\bvs\b|\bduell|\bvergleich|\bteam \w+ oder|welche[rns]? .*(?:oder|\?)|\w+ oder \w+\?",
    "optik": r"design|\blook\b|hingucker|schönheit|\bstyle",
}
NAMEN = {"frage": "Fragen an die Leser", "pov": "POV-Beiträge", "humor": "Humor und kleine Dialoge", "preis": "Preis im Mittelpunkt",
         "zahl": "Eine große Zahl", "alltag": "Szenen aus dem Alltag", "innen": "Blick in den Innenraum", "farbe": "Auffällige Farben",
         "optik": "Schöne Ansichten", "vergleich": "Duelle und Vergleiche"}


def muster(text):
    kopf = (text or "").strip()[:220]
    return [m for m, z in ZEICHEN.items() if re.search(z, kopf, re.I)]


def messen(beitraege, wert):
    """Vergleicht jeden Beitrag mit dem üblichen Wert des Kontos: ({Muster: [Anzahl, Summe]}, [(Faktor, Beitrag)])."""
    ergebnis, einzeln = {}, []
    for art in {b.get("media_product_type") for b in beitraege}:
        gruppe = [(b, wert(b)) for b in beitraege if b.get("media_product_type") == art and wert(b) is not None]
        if len(gruppe) < MINDESTENS:
            continue
        ueblich = max(median(w for _, w in gruppe), 1)
        for b, w in gruppe:
            faktor = min(max(w / ueblich, .2), 5)
            einzeln.append((faktor, b))
            for m in muster(b.get("caption")):
                n, summe = ergebnis.get(m, (0, 0))
                ergebnis[m] = [n + 1, round(summe + log2(faktor), 2)]
    return ergebnis, einzeln


def reaktionen(b):
    return None if b.get("like_count") is None else b["like_count"] + 3 * (b.get("comments_count") or 0)


def reif(beitraege):
    return [b for b in beitraege if b.get("timestamp") and 2 <= scout.alter_tage(b) <= TAGE]


def eigene(zustand, ig, ich):
    """Eigene Beiträge nach Aufrufen. Der Stil ist bekannt, also muss nichts am Text erraten werden."""
    bekannt = {m: "vergleich" if p.get("nrn") else p["stil"] for m, p in zustand["gepostet"].items() if p.get("stil")}
    beitraege = []
    for b in reif(ig("GET", f"{ich}/media", fields="id,caption,media_product_type,timestamp", limit=30)["data"])[:20]:
        try:
            zahlen = scout.werte(ig, b)
            beitraege.append({**b, "aufrufe": zahlen.get("views", 0)})
            haken.messen(zustand, b["id"], zahlen)
        except (RuntimeError, KeyError, IndexError):
            continue
    _, einzeln = messen(beitraege, lambda b: b["aufrufe"])
    summen = {}
    for faktor, b in einzeln:
        if stil := bekannt.get(b["id"]):
            n, summe = summen.get(stil, (0, 0))
            summen[stil] = [n + 1, round(summe + log2(faktor), 2)]
    return summen


def gewichten(a):
    """Ein Wert je Stil zwischen 0,6 und 1,7. Eigene Beiträge zählen dreifach, weil sie eure Leute zeigen."""
    gesamt = {}
    for werte in a["werte"].values():
        for m, (n, summe) in werte["m"].items():
            alt = gesamt.get(m, (0, 0))
            gesamt[m] = (alt[0] + n, alt[1] + summe)
    a["muster"] = {m: [n, round(2 ** (summe / n), 2)] for m, (n, summe) in gesamt.items() if n >= 5}
    a["gewichte"] = {}
    for stil, m in MUSTER.items():
        n, summe = gesamt.get(m, (0, 0))
        n_ich, summe_ich = a["eigene"].get(stil, (0, 0))
        a["gewichte"][stil] = round(min(1.7, max(.6, 2 ** ((summe + 3 * summe_ich) / (n + 3 * n_ich + VORSICHT)))), 2)


def lauf(zustand, ig, konto):
    """Einmal täglich. Meldet zurück, ob sich etwas geändert hat."""
    a = zustand.setdefault("analyst", {})
    for feld, leer in (("andere", {n: 0 for n in ANDERE}), ("werte", {}), ("eigene", {}), ("ideen", []), ("gewichte", {}), ("muster", {})):
        a.setdefault(feld, leer)
    heute = scout.heute()
    if not zustand.get("instagram_ok") or heute.hour < 9 or a.get("tag") == heute.date().isoformat():
        return False
    a["tag"] = heute.date().isoformat()   # vorab, damit ein Fehler nicht bei jedem Lauf wiederkommt
    ich = konto()["ig"]
    autos = scout.vorbereiten(zustand)["konten"]
    alle = [*autos, *a["andere"]]
    a["werte"] = {n: w for n, w in a["werte"].items() if n in alle}
    ideen, fehler = list(a["ideen"]), 0
    for name in sorted(alle, key=lambda n: a["werte"].get(n, {}).get("tag", ""))[:JE_LAUF]:
        try:
            felder = f"business_discovery.username({name}){{username,media.limit(30){{{FELDER}}}}}"
            beitraege = reif(ig("GET", ich, fields=felder)["business_discovery"].get("media", {}).get("data", []))
        except requests.RequestException:
            continue
        except (RuntimeError, KeyError):
            fehler += 1
            if fehler == 3 and not any(w.get("tag") == a["tag"] for w in a["werte"].values()):
                break   # vermutlich fehlt gerade der Zugriff, also nicht weiter anklopfen und nichts löschen
            a["werte"].setdefault(name, {"m": {}})["tag"] = ""
            if name in a["andere"]:
                a["andere"][name] += 1
                if a["andere"][name] >= 2:
                    del a["andere"][name], a["werte"][name]
            continue
        if name in a["andere"]:
            a["andere"][name] = 0
        werte, einzeln = messen(beitraege, reaktionen)
        a["werte"][name] = {"tag": a["tag"], "m": werte}
        ideen += [{"konto": name, "faktor": round(f, 1), "titel": scout.kurz(b.get("caption")), "link": b.get("permalink", ""),
                   "tag": b["timestamp"][:10], "neu": not muster(b.get("caption"))} for f, b in einzeln if f >= 2.5]
    frisch = [i for i in ideen if i["konto"] in alle and (heute.date() - datetime.fromisoformat(i["tag"]).date()).days <= TAGE]
    je_konto = {i["konto"]: i for i in sorted(frisch, key=lambda i: i["faktor"])}   # von jedem Konto nur der stärkste
    a["ideen"] = sorted(je_konto.values(), key=lambda i: i["faktor"], reverse=True)[:6]
    try:
        a["eigene"] = eigene(zustand, ig, ich)
    except (RuntimeError, KeyError, requests.RequestException) as f:
        print(f"Analyst: eigene Zahlen fehlen ({type(f).__name__})")
    gewichten(a)
    return True


def fuer_app(zustand):
    """Was die App unter „Zahlen“ zeigt."""
    a = zustand.get("analyst") or {}
    if not a.get("tag"):
        return None
    laeuft = sorted(((NAMEN[m], f, n) for m, (n, f) in a.get("muster", {}).items()), key=lambda x: x[1], reverse=True)
    g, einstieg = a.get("gewichte", {}), haken.beste(zustand)
    return {"tag": a["tag"], "konten": sum(bool(w.get("tag")) for w in a.get("werte", {}).values()),
            "muster": [{"name": n, "faktor": f, "anzahl": z} for n, f, z in laeuft],
            "oefter": [STILNAMEN[s] for s in sorted(g, key=g.get, reverse=True) if g[s] >= 1.08][:3] + ([f"Reels mit dem Einstieg „{einstieg}“"] if einstieg else []),
            "seltener": [STILNAMEN[s] for s in sorted(g, key=g.get) if g[s] <= .92][:3],
            "ideen": a.get("ideen", [])[:4]}
