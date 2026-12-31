"""Einstiege (Hooks) der Reels: der Text, der ab dem ersten Bild zu sehen ist.
Jeder Einstieg hat einen festen Namen. Der Bot merkt sich, womit ein Reel angefangen hat, und nimmt Einstiege öfter,
bei denen eure Leute länger zuschauen. Es stehen nur Aussagen drin, die zum jeweiligen Auto stimmen.
"""
import hashlib, re
from math import log2
from statistics import median
from stile import de, nummer

VORSICHT = 3        # so viele gedachte Durchschnitts-Reels zählen mit, damit ein einzelner Ausreißer nichts entscheidet
MINDESTENS = 4      # so viele gemessene Reels einer Art braucht es, bevor überhaupt verglichen wird
MIN_AUFRUFE = 30    # darunter sagt die Wiedergabezeit nichts aus


def werte(v, d):
    """Was über das Auto gesagt werden darf. Fehlt etwas, fällt der Einstieg weg."""
    ps, km = round(v.get("enginePower", 0) * 1.35962), v.get("mileage", 0)
    return {"a": v["modelName"], "ps": ps, "km": de(km), "grenze": de(max(5000, round(v["price"] / 5000) * 5000)),
            "stark": ps >= 140, "wenig": 0 < km < 15000, "gebraucht": km >= 1000, "rate": bool(d["fin"]),
            "platz": bool(re.search("OFFROAD|VAN|ESTATECAR", " ".join(v.get("categories") or [])))}


# Je Reel-Art: Name: (Text, Bedingung aus werte()). „|“ trennt Zeilen, beim Streitgespräch die Sprechblasen (Bauch, Kopf, Bauch).
EINSTIEGE = {
    "preisraten": {
        "schaetz": ("Schätz mal.|Was kostet der?", ""),
        "ps": ("{ps} PS.|Was kostet der?", "stark"),
        "km": ("Erst {km} km.|Was kostet der?", "wenig"),
        "grenze": ("Unter {grenze} €?|Oder drüber?", ""),
        "wetten": ("Wetten, du|liegst daneben?", ""),
        "googeln": ("Nicht googeln.|Was kostet der?", ""),
        "bauch": ("Erster Gedanke:|Was kostet der?", "")},
    "kopf": {
        "will": ("Den will ich.|Wir haben schon ein Auto.|Aber nicht so eins.", ""),
        "schauen": ("Schau mal. Nur schauen.|Das sagst du jedes Mal.|Diesmal wirklich.", ""),
        "kofferraum": ("Mehr Kofferraum wäre gut.|Weniger Zeug auch.|Zu spät. Schau mal.", "platz"),
        "semmeln": ("{ps} PS!|Wofür denn?|Zum Semmelnholen.", "stark"),
        "gesehen": ("Ich hab da was gesehen.|Nein.|Rate wenigstens mal.", ""),
        "nichts": ("Sag jetzt nichts.|Ich sag doch gar nichts.|Aber du rechnest schon.", ""),
        "uns": ("Der wär doch was für uns.|Für uns oder für dich?|Okay. Für mich.", ""),
        "nachts": ("Nur kurz Autos schauen.|Es ist halb eins.|Ja, da hab ich Ruhe.", "")},
    "gruende": {
        "fuer": ("3 Gründe|für diesen {a}.", ""),
        "dafuer": ("{a}?|3 Gründe dafür.", ""),
        "neuwagen": ("Du brauchst|keinen Neuwagen.", "gebraucht"),
        "warte": ("Warte auf|Grund Nr. 3.", "rate"),
        "ausrede": ("Ausrede gesucht?|Hier sind 3.", ""),
        "schwach": ("3 Gründe,|schwach zu werden.", ""),
        "nurschauen": ("„Ich schau nur.“|Bis Grund Nr. 3.", "")},
    "studio": {
        "licht": ("Erkennst du ihn|am Licht?", ""),
        "ruhe": ("Kurz Ruhe bitte.|Er kommt.", ""),
        "kalt": ("Und der soll dich|kaltlassen?", ""),
        "ps": ("{ps} PS.|Noch Fragen?", "stark"),
        "km": ("Erst {km} km.|Schau genau hin.", "wenig"),
        "dunkel": ("Licht aus.|Bühne frei.", "")},
    "duell": {
        "einer": ("Nur einer|darf mit.", ""),
        "behalten": ("Du darfst nur|einen behalten.", ""),
        "beide": ("Sag jetzt nicht:|beide.", ""),
        "preis": ("Fast gleicher Preis.|Welcher?", "preis"),
        "modell": ("Gleiches Modell.|Welcher?", "modell"),
        "seite": ("Auf welcher Seite|stehst du?", "")},
}


def duell_werte(autos):
    a, b = autos
    return {"preis": abs(a["price"] - b["price"]) / max(a["price"], b["price"]) <= .06,
            "modell": (a["manufacturerName"], a["modelName"]) == (b["manufacturerName"], b["modelName"])}


def moeglich(art, w):
    """Alle Einstiege, die zu diesem Auto stimmen: {Name: Text}"""
    return {name: text.format(**w) for name, (text, wenn) in EINSTIEGE[art].items() if not wenn or w.get(wenn)}


def gewichte(zustand, art):
    """Ein Wert je Einstieg zwischen 0,6 und 1,6. Verglichen wird nur innerhalb derselben Reel-Art."""
    gemessen = [(n, s) for a, n, s in zustand.get("haken", {}).get("gemessen", {}).values() if a == art and s > 0]
    if len(gemessen) < MINDESTENS:
        return {}
    ueblich = median(s for _, s in gemessen)
    ergebnis = {}
    for name in {n for n, _ in gemessen}:
        x = [log2(s / ueblich) for n, s in gemessen if n == name]
        ergebnis[name] = round(min(1.6, max(.6, 2 ** (sum(x) / (len(x) + VORSICHT)))), 2)
    return ergebnis


def waehlen(art, autos, w, zustand, runde=0):
    """(Name, Text) für ein neues Reel. Gute Einstiege kommen öfter, zuletzt benutzte warten."""
    liste, g = moeglich(art, w), gewichte(zustand, art)
    zuletzt = [n for a, n in zustand.get("haken", {}).get("verlauf", []) if a == art]
    punkte = {}
    for name in liste:
        zufall = int(hashlib.sha256(f"{sum(map(nummer, autos))}-{runde}-{name}-{len(zuletzt)}-{zuletzt[-1:]}".encode()).hexdigest()[:6], 16) / 0xffffff
        gewicht = g.get(name, 1) ** 2 * (.001 if name in zuletzt[-1:] else .5 if name in zuletzt[-3:] else 1)
        punkte[name] = max(zufall, 1e-9) ** (1 / gewicht)   # gewichtetes Los: doppeltes Gewicht, doppelt so oft
    name = max(punkte, key=punkte.get)
    return name, liste[name]


def merken(zustand, art, name):
    h = zustand.setdefault("haken", {})
    h["verlauf"] = (h.get("verlauf", []) + [[art, name]])[-40:]


def messen(zustand, media_id, zahlen):
    """Durchschnittliche Wiedergabezeit eines geposteten Reels festhalten, auch wenn das Auto später verkauft ist."""
    haken, zeit = zustand["gepostet"].get(media_id, {}).get("haken"), zahlen.get("ig_reels_avg_watch_time") or 0
    if haken and zeit and zahlen.get("views", 0) >= MIN_AUFRUFE:
        g = zustand.setdefault("haken", {}).setdefault("gemessen", {})
        g.pop(media_id, None)
        g[media_id] = [*haken, round(zeit / 1000, 2)]
        for alt in list(g)[:-150]:
            del g[alt]


def beste(zustand):
    """Der Einstieg, bei dem eure Leute deutlich länger zuschauen als üblich, oder None."""
    alle = [(x, a, n) for a in EINSTIEGE for n, x in gewichte(zustand, a).items() if n in EINSTIEGE[a] and x >= 1.08]
    if alle:
        _, art, name = max(alle)
        return re.sub(r"\{\w+\}", "…", EINSTIEGE[art][name][0].split("|")[0] if art == "kopf" else EINSTIEGE[art][name][0].replace("|", " "))
