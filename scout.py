"""Reichweiten-Scout: Einmal pro Woche per Telegram, welche Reels in der Autohaus-Branche gerade ungewöhnlich viel
Reichweite machen, wie die eigenen Beiträge laufen und welche drei Reels das Team als Nächstes drehen kann.
Alles kommt aus der offiziellen Instagram-Schnittstelle. Es wird nur gelesen, nie gepostet.
"""
import re, time
from datetime import datetime, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo
import requests

# Startliste. Danach sortiert der Scout nach Reichweite: schwache Konten fliegen raus, gute aus Erwähnungen kommen dazu.
START = ["autolandalthoff", "autohaus_bleuel", "autohaus_arnold.korbach", "autohauskuehl", "autohauspirna"]
ICH = "afk_automobile"
TAGE = 60                 # so weit schaut der Scout bei anderen Konten zurück
MIN_AUFRUFE = 10_000      # ab hier zählt ein fremdes Reel als Reichweite
SCHWACH = 4               # nach so vielen Wochen ohne solches Reel fliegt ein Konto raus
MINDESTENS, HOECHSTENS = 5, 25   # so viele Konten bleiben mindestens und höchstens auf der Liste
NEUE_PRO_LAUF = 8         # so viele erwähnte Konten werden je Bericht geprüft
ZEITLIMIT = 300           # Sekunden, danach wird mit dem Gefundenen berichtet
BRANCHE = re.compile(r"auto|kfz|car|werkstatt|garage|motors", re.I)
FELDER = "id,caption,like_count,comments_count,view_count,media_product_type,timestamp,permalink"

ZAHLEN = {}               # die Werte des letzten Berichts für die App, wird nicht gespeichert

# Worum es in einem Reel geht, erkannt am Text darunter
THEMEN = {
    "werkstatt": r"werkstatt|mechanik|mechatronik|reparatur|service|reifen|tüv|\bhu\b|ölwechsel",
    "kunde": r"kund|probefahrt|übergabe|abholung|auslieferung",
    "team": r"chef|kolleg|azubi|team|montag|feierabend|mitarbeiter|pause|büro",
    "wissen": r"tipp|wusstest|fehler|erklär|bedeutet|warum|achte",
}
# (Thema, Titel, Einblendung am Anfang, Ablauf). Alles mit dem Handy in unter einer Viertelstunde drehbar.
IDEEN = [
    ("werkstatt", "Das Geräusch ist weg", "Kunde: „Jetzt macht er es natürlich nicht.“",
     "Kollege fährt mit ernster Miene Probe, völlige Stille. Kunde steigt ein: Es klappert sofort. Blick in die Kamera."),
    ("team", "Verkauf fragt Werkstatt", "Wenn der Verkauf fragt: „Wird der heute noch fertig?“",
     "Verkäufer steckt den Kopf durch die Tür. Alle in der Werkstatt schauen langsam gleichzeitig hoch. Schnitt."),
    ("kunde", "Nur mal schauen", "„Ich will nur mal schauen.“",
     "Kunde winkt beim Reinkommen ab. Schnitt: Er sitzt im Auto und stellt den Sitz ein. Schnitt: Schlüsselübergabe."),
    ("wissen", "Reifen in 10 Sekunden", "Diese vier Ziffern am Reifen kennt fast niemand",
     "Nah auf die DOT-Nummer: Die ersten zwei Ziffern sind die Woche, die letzten zwei das Jahr. Am Ende fragen, wie alt die eigenen sind."),
    ("team", "Der erste Kaffee", "Mechaniker vor und nach dem ersten Kaffee",
     "Vorher: Er sucht den Schlüssel, der in seiner Hand liegt. Nachher: gleiche Szene, alles sitzt, flotte Schritte."),
    ("werkstatt", "Fundstück der Woche", "Das haben wir heute unter einem Sitz gefunden",
     "Spannung aufbauen, Hand greift unter den Sitz, nacheinander harmlose Dinge herausholen. Kennzeichen und Namen nicht zeigen."),
    ("kunde", "Probefahrt-Gesicht", "Das Gesicht beim ersten Gasgeben",
     "Handy fest am Armaturenbrett, Beifahrer aus dem Team tut cool. Auto beschleunigt, Miene entgleist."),
    ("wissen", "Warnleuchten-Quiz", "Gelb oder rot: Darfst du noch weiterfahren?",
     "Drei Leuchten zeigen, je zwei Sekunden Zeit zum Raten, dann die Lösung einblenden. Rot heißt anhalten."),
    ("team", "Azubi, Geselle, Meister", "Eine Schraube fällt runter: Azubi, Geselle, Meister",
     "Azubi sucht überall. Geselle leuchtet gezielt. Meister hält wortlos die Hand hin und fängt sie."),
    ("werkstatt", "Vorher, nachher", "Zustand bei Ankunft. Und drei Stunden später.",
     "Schmutzigste Felge oder Fußmatte nah filmen, Hand vor die Linse, Hand weg: sauber. Gleicher Bildausschnitt."),
    ("kunde", "Zu viele Ausstattungen", "Verkäufer erklärt „nur kurz“ die Ausstattung",
     "Verkäufer redet, draußen wird es dunkel, der Kunde hat plötzlich eine Decke. Zeitraffer oder drei Schnitte."),
    ("wissen", "Gebrauchtwagen-Blick", "Darauf schauen wir bei einem Gebrauchten zuerst",
     "Drei Stellen in schnellen Schnitten: Reifenbild, Spaltmaße, Serviceheft. Je ein kurzer Satz dazu."),
    ("team", "Chef kommt", "Chef da. Chef weg. Chef wieder da.",
     "Eigene Fassung mit eurem Team: Beim ersten Bild arbeiten alle vorbildlich, danach kommt das, was nur bei euch passiert."),
    ("werkstatt", "Der Spezialschlüssel", "Der 10er ist schon wieder weg",
     "Alle durchsuchen die Werkstatt, immer absurdere Orte. Schluss: Er steckt beim Suchenden in der Brusttasche."),
    ("kunde", "Die erste Frage", "Was Kunden fragen und was sie wissen wollen",
     "„Hat der viel Platz?“ Schnitt: Kinderwagen, Hund und Oma stehen neben dem Kofferraum. Alles passt hinein."),
]

# Titel: (wer, Szenen mit Sekunden, Text unter dem Reel)
DREHBUECHER = {
    "Das Geräusch ist weg": ("Mechaniker und eine Person als Kunde", [
        "0–3 s: Kunde steht am Auto und macht das Geräusch mit dem Mund nach. Mechaniker nickt ernst.",
        "3–7 s: Beide fahren. Totenstille. Der Mechaniker schaut langsam zum Kunden.",
        "7–11 s: Mechaniker steigt aus, Tür zu. Sofort klappert es. Kunde zeigt wortlos aufs Auto."],
        "Jedes. Einzelne. Mal. 😅 Wer kennt es?"),
    "Verkauf fragt Werkstatt": ("Verkäufer und zwei bis drei Leute aus der Werkstatt", [
        "0–3 s: Verkäufer steckt den Kopf durch die Tür: „Wird der heute noch fertig?“",
        "3–7 s: Alle hören gleichzeitig auf zu arbeiten und drehen langsam den Kopf.",
        "7–10 s: Verkäufer geht rückwärts wieder raus und schließt leise die Tür."],
        "Schick das jemandem aus dem Verkauf. 👀"),
    "Nur mal schauen": ("Verkäufer und eine Person als Kunde", [
        "0–3 s: Kunde kommt rein, winkt ab: „Ich will nur mal schauen.“",
        "3–6 s: Schnitt. Er sitzt im Auto und stellt Sitz und Spiegel ein.",
        "6–8 s: Schnitt. Er telefoniert: „Schatz, setz dich mal kurz hin.“",
        "8–11 s: Schnitt. Schlüsselübergabe, breites Grinsen."],
        "Nur mal schauen ist ausdrücklich erlaubt. 😄"),
    "Reifen in 10 Sekunden": ("Eine Person aus der Werkstatt", [
        "0–2 s: Nah auf die Reifenflanke, Finger zeigt auf die vier Ziffern hinter „DOT“.",
        "2–7 s: „Die ersten zwei sind die Woche, die letzten zwei das Jahr.“ Beispiel mit dem echten Reifen vorlesen.",
        "7–10 s: In die Kamera: „Und wie alt sind deine?“"],
        "Schau heute mal nach und schreib uns die vier Ziffern in die Kommentare."),
    "Der erste Kaffee": ("Eine Person aus der Werkstatt", [
        "0–5 s: Einblendung „vorher“. Er sucht den Schlüssel überall, dabei hält er ihn in der Hand.",
        "5–6 s: Ein Schluck Kaffee, ganz nah.",
        "6–11 s: Einblendung „nachher“. Gleicher Platz, jeder Handgriff sitzt, schnelle Schnitte."],
        "Team Kaffee oder Team „geht auch ohne“? ☕"),
    "Fundstück der Woche": ("Eine Person aus der Aufbereitung", [
        "0–2 s: Hand verschwindet unter dem Sitz, gespanntes Gesicht.",
        "2–9 s: Nacheinander: Münze, Pommes, Kugelschreiber, einzelne Socke. Am besten eigene Requisiten nehmen.",
        "9–12 s: Letzter Griff, ungläubiger Blick, Bild friert ein, bevor man es sieht."],
        "Was war das Verrückteste, das du je unter einem Sitz gefunden hast?"),
    "Probefahrt-Gesicht": ("Fahrer und Beifahrer aus dem Team", [
        "Vorher: Handy fest montieren und Aufnahme im Stand starten. Nur auf freier Strecke, Tempolimit einhalten.",
        "0–4 s: Beifahrer schaut gelangweilt aus dem Fenster: „So viel schneller ist der auch nicht.“",
        "4–8 s: Das Auto beschleunigt, die Miene entgleist.",
        "8–10 s: Leise: „Noch mal.“"],
        "Wen würdest du auf den Beifahrersitz setzen?"),
    "Warnleuchten-Quiz": ("Eine Person, die kurz erklärt", [
        "0–3 s: Erste Leuchte nah zeigen, Frage einblenden: „Weiterfahren?“",
        "3–10 s: Zwei weitere Leuchten, dazwischen je zwei Sekunden zum Raten.",
        "10–14 s: Auflösung: Rot heißt sicher anhalten, Gelb heißt bald prüfen lassen."],
        "Wie viele hattest du richtig? Speichern für den Ernstfall."),
    "Azubi, Geselle, Meister": ("Drei Leute aus der Werkstatt", [
        "0–4 s: „Azubi“: Schraube fällt, er sucht auf allen vieren.",
        "4–7 s: „Geselle“: Taschenlampe an, ein Griff, gefunden.",
        "7–10 s: „Meister“: Er hält ohne hinzusehen die Hand hin und fängt sie."],
        "Markiere deinen Meister. 🔧"),
    "Vorher, nachher": ("Eine Person aus der Aufbereitung", [
        "0–3 s: Schmutzigste Stelle nah filmen, Einblendung „Ankunft“.",
        "3–4 s: Hand deckt die Linse ab.",
        "4–9 s: Hand weg, gleicher Bildausschnitt, alles sauber. Langsam darüberfahren."],
        "Von 1 bis 10: Wie sieht deins gerade aus?"),
    "Zu viele Ausstattungen": ("Verkäufer und eine Person als Kunde", [
        "0–3 s: Verkäufer: „Ich zeig Ihnen nur ganz kurz die Ausstattung.“",
        "3–8 s: Er redet weiter, mit jedem Schnitt wird es draußen dunkler.",
        "8–12 s: Der Kunde sitzt mit Decke und Kaffee da. Verkäufer: „Und jetzt zum Kofferraum.“"],
        "Wir fassen uns kurz. Versprochen. 😇"),
    "Gebrauchtwagen-Blick": ("Verkäufer oder Meister", [
        "0–2 s: „Darauf schauen wir bei einem Gebrauchten zuerst.“",
        "2–5 s: Reifen: ungleich abgefahren kann auf das Fahrwerk hinweisen.",
        "5–8 s: Spaltmaße: ungleich kann auf eine Reparatur hinweisen.",
        "8–12 s: Serviceheft: Passen Einträge und Kilometer zusammen?"],
        "Speichern, bevor du das nächste Auto anschaust."),
    "Chef kommt": ("Chef und das ganze Team", [
        "0–3 s: Chef im Bild, alle arbeiten wie im Lehrbuch.",
        "3–8 s: Chef geht. Jetzt kommt etwas, das nur bei euch passiert, zum Beispiel Bürostuhl-Rennen in der leeren Halle.",
        "8–10 s: Chef schaut wieder rein. Alle erstarren."],
        "Der Chef hat das Video selbst freigegeben. 😎"),
    "Der Spezialschlüssel": ("Zwei bis drei Leute aus der Werkstatt", [
        "0–2 s: „Wer hat den 10er?“",
        "2–8 s: Alle suchen an immer absurderen Orten: Kaffeemaschine, Kühlschrank, Blumentopf.",
        "8–11 s: Der Suchende beugt sich vor, der Schlüssel fällt ihm aus der Brusttasche."],
        "Wo ist deiner? 🔍"),
    "Die erste Frage": ("Verkäufer, dazu alles, was ihr auftreibt", [
        "0–3 s: Kunde: „Hat der viel Platz?“",
        "3–6 s: Schnitt: Neben dem Kofferraum stehen Kinderwagen, Koffer, Getränkekiste und ein Stoffhund.",
        "6–12 s: Im Zeitraffer verschwindet alles im Kofferraum. Klappe zu."],
        "Was müsste bei dir alles reinpassen?"),
}


def drehbuch_titel(zustand):
    """Alle Titel, die aus dem letzten Bericht zuerst."""
    letzte = vorbereiten(zustand)["ideen"][-3:]
    return [IDEEN[i][1] for i in [*letzte, *(i for i in range(len(IDEEN)) if i not in letzte)]]


def drehbuch(titel):
    if titel not in DREHBUECHER:
        return None
    einblendung = next(i[2] for i in IDEEN if i[1] == titel)
    wer, szenen, text = DREHBUECHER[titel]
    return (f"📝 {titel}\n\nWer: {wer}\nEinblendung ab Sekunde 0: {einblendung}\n\n" + "\n\n".join(szenen)
            + f"\n\nText unter dem Reel:\n{text}\n#afk_automobile #autohaus #straubing\n\n"
            "Handy hochkant, nah ran, keine fremden Kennzeichen. Nur Kollegen filmen, die einverstanden sind. "
            "Das fertige Video lädst du selbst bei Instagram hoch.")


def heute():
    return datetime.now(ZoneInfo("Europe/Berlin"))


def zahl(n):
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} Mio.".replace(".", ",", 1)
    return f"{int(n):,}".replace(",", ".")


def alter_tage(media):
    zeit = datetime.strptime(media["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
    return (datetime.now(timezone.utc) - zeit).total_seconds() / 86400


def kurz(text, laenge=70):
    zeile = next((z.strip() for z in (text or "").splitlines() if z.strip()), "ohne Text")
    return zeile if len(zeile) <= laenge else zeile[:laenge - 1].rstrip() + "…"


def thema(text):
    treffer = {t: len(re.findall(m, text or "", re.I)) for t, m in THEMEN.items()}
    bestes = max(treffer, key=treffer.get)
    return bestes if treffer[bestes] else None


def faellig(s):
    jetzt = heute()
    if s.get("sofort"):
        return True
    if jetzt.hour < 8 or s.get("zuletzt") == jetzt.date().isoformat():
        return False
    return not s.get("zuletzt") or jetzt.weekday() == 0 or \
        jetzt.date() - datetime.fromisoformat(s["zuletzt"]).date() >= timedelta(days=7)


# ---------- Andere Konten ----------
def abfragen(ig, ich, name):
    felder = f"business_discovery.username({name}){{username,name,biography,followers_count,media.limit(40){{{FELDER}}}}}"
    return ig("GET", ich, fields=felder)["business_discovery"]


def reels(k):
    """Reels der letzten Wochen mit Aufrufen. „faktor“ = Aufrufe im Verhältnis zu den Followern."""
    follower = k.get("followers_count") or 0
    gefunden = []
    for m in k.get("media", {}).get("data", []):
        if m.get("media_product_type") == "REELS" and m.get("view_count") and alter_tage(m) <= TAGE:
            gefunden.append({**m, "konto": k["username"], "follower": follower,
                             "faktor": m["view_count"] / max(follower, 500)})
    return gefunden


def branche(s, ig, ich):
    """Fragt alle Konten ab, pflegt die Liste und liefert (Reels, Hinweise, letzter Fehler)."""
    ende, alle, erwaehnt, hinweise = time.time() + ZEITLIMIT, [], [], []
    erreicht, ausfaelle, fehler = {}, [], None
    for name in list(s["konten"]):
        if time.time() > ende:
            break
        try:
            k = abfragen(ig, ich, name)
        except requests.RequestException as f:   # Netzstörung, sagt nichts über das Konto
            fehler = f
            continue
        except (RuntimeError, KeyError) as f:
            fehler = f
            ausfaelle.append(name)
            continue
        erreicht[name] = reels(k)
        alle += erreicht[name]
        for m in k.get("media", {}).get("data", []):
            erwaehnt += re.findall(r"@([A-Za-z0-9_.]{3,30})", m.get("caption") or "")
    if not erreicht:   # vermutlich fehlt eine Berechtigung, also an der Liste nichts ändern
        return alle, hinweise, fehler

    for name in ausfaelle:
        s["konten"][name] += 1
        if s["konten"][name] >= 2:
            del s["konten"][name]
            hinweise.append(f"➖ @{name} ist nicht abrufbar")
    for name, liste in erreicht.items():
        s["konten"][name] = 0 if any(m["view_count"] >= MIN_AUFRUFE for m in liste) else s["konten"][name] + 1
        if s["konten"][name] >= SCHWACH and len(s["konten"]) > MINDESTENS:
            del s["konten"][name]
            hinweise.append(f"➖ @{name} macht keine Reichweite mehr")

    neu = [n for n in dict.fromkeys(e.rstrip(".").lower() for e in erwaehnt)
           if n not in s["konten"] and n not in s["geprueft"] and n != ICH]
    for name in neu[:NEUE_PRO_LAUF]:
        if time.time() > ende or len(s["konten"]) >= HOECHSTENS:
            break
        try:
            k = abfragen(ig, ich, name)
        except requests.RequestException:
            continue
        except (RuntimeError, KeyError):   # privat, kein Firmenkonto oder gelöscht
            s["geprueft"].append(name)
            continue
        s["geprueft"].append(name)
        liste = reels(k)
        passt = BRANCHE.search(f"{name} {k.get('name', '')} {k.get('biography', '')}")
        if passt and k.get("followers_count", 0) <= 200_000 and any(m["view_count"] >= MIN_AUFRUFE for m in liste):
            s["konten"][name] = 0
            alle += liste
            hinweise.append(f"➕ @{name} neu dabei, macht Reichweite")
    s["geprueft"] = s["geprueft"][-300:]
    return alle, hinweise, None


def ausreisser(s, alle):
    """Die fünf stärksten Reels, höchstens zwei je Konto und möglichst keine aus früheren Berichten."""
    auswahl, je_konto = [], {}
    for m in sorted(alle, key=lambda m: m["faktor"], reverse=True):
        if m["view_count"] < MIN_AUFRUFE or m["id"] in s["gesehen"] or je_konto.get(m["konto"], 0) >= 2:
            continue
        je_konto[m["konto"]] = je_konto.get(m["konto"], 0) + 1
        auswahl.append(m)
        if len(auswahl) == 5:
            break
    s["gesehen"] = (s["gesehen"] + [m["id"] for m in auswahl])[-200:]
    return auswahl


# ---------- Eigene Zahlen ----------
def werte(ig, media):
    """Statistik zu einem eigenen Beitrag. Nach zwei Tagen sind die Zahlen verlässlich."""
    metriken = "views,reach,shares,saved,likes"
    if media.get("media_product_type") == "REELS":
        metriken += ",ig_reels_avg_watch_time"
    antwort = ig("GET", f"{media['id']}/insights", metric=metriken)["data"]
    return {d["name"]: d["values"][0]["value"] if d.get("values") else d.get("total_value", {}).get("value", 0)
            for d in antwort}


def eigene(s, ig, ich):
    zeilen, fehler, gemessen = [], None, []
    profil = ig("GET", ich, fields="followers_count")
    follower, vorher = profil.get("followers_count", 0), s.get("follower")
    s["follower"] = follower
    ZAHLEN.update(follower=follower, neu=follower - vorher if vorher is not None else None)
    zeilen.append(f"Follower: {zahl(follower)}" + (f" ({follower - vorher:+d} seit dem letzten Bericht)" if vorher is not None else ""))
    try:
        bis = int(time.time())
        for name, text in (("reach", "Erreichte Personen in 7 Tagen"), ("profile_links_taps", "Klicks auf Kontakt und Links")):
            d = ig("GET", f"{ich}/insights", metric=name, period="day", metric_type="total_value",
                   since=bis - 7 * 86400, until=bis)["data"]
            if d:
                ZAHLEN[name] = d[0].get("total_value", {}).get("value", 0)
                zeilen.append(f"{text}: {zahl(d[0].get('total_value', {}).get('value', 0))}")
    except (RuntimeError, KeyError) as f:
        fehler = f
    medien = ig("GET", f"{ich}/media", fields="id,caption,media_product_type,timestamp,permalink", limit=50)["data"]
    reif = [m for m in medien if 2 <= alter_tage(m) <= 30][:30]
    for m in reif:
        try:
            gemessen.append({**m, **werte(ig, m)})
        except (RuntimeError, KeyError, IndexError) as f:
            fehler = f
    if gemessen:
        gemessen.sort(key=lambda m: m.get("views", 0), reverse=True)
        ZAHLEN["weiter"] = sum(m.get("shares", 0) for m in gemessen)
        ZAHLEN["beitraege"] = [{"titel": kurz(m.get("caption"), 60), "aufrufe": m.get("views", 0), "link": m.get("permalink", "")}
                               for m in gemessen[:6]]
        gruppen = {"🚗 Fahrzeuge": [], "🙋 Team und andere": []}
        for m in gemessen:
            auto = re.search(r"Nr\. S\.\d+", m.get("caption") or "")
            gruppen["🚗 Fahrzeuge" if auto else "🙋 Team und andere"].append(m.get("views", 0))
        zeilen += [f"{g}: {len(w)} {'Beitrag' if len(w) == 1 else 'Beiträge'}, typisch {zahl(median(w))} Aufrufe" for g, w in gruppen.items() if w]
        b = gemessen[0]
        zeile = f"Bester Beitrag: {zahl(b.get('views', 0))} Aufrufe, {zahl(b.get('shares', 0))}x weitergeleitet"
        if b.get("ig_reels_avg_watch_time"):
            zeile += f", im Schnitt {b['ig_reels_avg_watch_time'] / 1000:.1f} s angesehen".replace(".", ",")
        zeilen.append(f"{zeile}\n{kurz(b.get('caption'))}\n{b.get('permalink', '')}")
    elif not reif:
        zeilen.append("Zu den einzelnen Beiträgen gibt es Zahlen, sobald sie zwei Tage online sind.")
    return zeilen, fehler


# ---------- Bericht ----------
def ideen(s, top):
    """Drei Drehideen, zuerst zu den Themen, die gerade Reichweite machen, ohne baldige Wiederholung."""
    gewicht = {}
    for m in top:
        if t := thema(m.get("caption")):
            gewicht[t] = gewicht.get(t, 0) + m["faktor"]
    frisch = [i for i in range(len(IDEEN)) if i not in s["ideen"]]
    if len(frisch) < 3:
        s["ideen"] = s["ideen"][-3:]
        frisch = [i for i in range(len(IDEEN)) if i not in s["ideen"]]
    wahl = []
    while len(wahl) < 3:   # verschiedene Themen, solange es geht
        benutzt = {IDEEN[i][0] for i in wahl}
        wahl.append(min((i for i in frisch if i not in wahl),
                        key=lambda i: (IDEEN[i][0] in benutzt, -gewicht.get(IDEEN[i][0], 0), i)))
    s["ideen"] += wahl
    return [f"{n}. {IDEEN[i][1]}\nEinblendung: {IDEEN[i][2]}\nAblauf: {IDEEN[i][3]}" for n, i in enumerate(wahl, 1)]


def rechte_hinweis(fehler):
    if not isinstance(fehler, RuntimeError):
        return f"Instagram hat nicht richtig geantwortet ({type(fehler).__name__}). Ich versuche es beim nächsten Bericht wieder."
    return (f"Instagram gibt diese Zahlen nicht heraus:\n{str(fehler)[:250]}\n"
            "Meist fehlt dem Token die Berechtigung „instagram_manage_insights“. Das Posten ist davon nicht betroffen.")


def bericht(s, ig, ich, facebook):
    teile = []
    ZAHLEN.clear()
    if facebook:
        alle, hinweise, fehler = branche(s, ig, ich)
        top = ausreisser(s, alle)
        ZAHLEN["branche"] = [{"konto": m["konto"], "aufrufe": m["view_count"], "faktor": round(m["faktor"]),
                              "titel": kurz(m.get("caption")), "link": m.get("permalink", "")} for m in top]
        text = "🔥 Das macht in der Branche gerade Reichweite\n"
        if fehler:
            text += rechte_hinweis(fehler)
        elif top:
            text += "\n\n".join(f"{n}. @{m['konto']}: {zahl(m['view_count'])} Aufrufe bei {zahl(m['follower'])} Followern "
                                f"({m['faktor']:.0f}-fach)\n{kurz(m.get('caption'))}\n{m.get('permalink', '')}"
                                for n, m in enumerate(top, 1))
        else:
            text += f"Kein neues Reel über {zahl(MIN_AUFRUFE)} Aufrufen gefunden."
        if hinweise:
            text += "\n\n" + "\n".join(hinweise)
        teile.append(text)
    else:
        top = []
        teile.append("🔥 Die Branche kann ich nur mit einem Token aus dem Facebook-Login beobachten.")
    try:
        zeilen, fehler = eigene(s, ig, ich)
        if fehler:
            zeilen.append("⚠️ " + rechte_hinweis(fehler))
    except (RuntimeError, KeyError, requests.RequestException) as f:
        zeilen = [rechte_hinweis(f)]
    teile.append("📊 So läuft es bei euch\n" + "\n".join(zeilen))
    teile.append("🎬 Drei Reels zum Selberdrehen\nHandy hochkant, höchstens 10 bis 15 Sekunden, die Einblendung steht ab der ersten Sekunde.\n\n"
                 + "\n\n".join(ideen(s, top)) + "\n\nDie ausführlichen Drehbücher findest du im Menü unter 📝.")
    return teile


def vorbereiten(zustand):
    s = zustand.setdefault("scout", {})
    s.setdefault("konten", {n: 0 for n in START})   # Name: Wochen in Folge ohne Reichweite
    for feld in ("geprueft", "gesehen", "ideen"):
        s.setdefault(feld, [])
    return s


def befehl(text, zustand):
    """„Scout“, „Konten“, „Konto @name“ und „Konto weg @name“. Liefert die Antwort oder None."""
    s = vorbereiten(zustand)
    if re.fullmatch(r"scout", text, re.I):
        s["sofort"] = True
        return "🔎 Ich schaue nach, was gerade Reichweite macht. Das dauert ein paar Minuten."
    if re.fullmatch(r"konten", text, re.I):
        return "Diese Konten beobachte ich:\n" + "\n".join(f"@{n}" for n in s["konten"])
    if m := re.fullmatch(r"konto\s+(weg\s+)?@?([a-z0-9_.]{2,30})", text, re.I):
        name = m[2].lower()
        if m[1]:
            s["geprueft"].append(name)   # sonst käme es über Erwähnungen gleich zurück
            return f"@{name} ist raus." if s["konten"].pop(name, None) is not None else f"@{name} war nicht auf der Liste."
        s["konten"][name] = 0
        return f"@{name} ist ab dem nächsten Bericht dabei."
    return None


def lauf(zustand, ig, konto, meldung, facebook):
    """Schickt den Bericht, wenn er dran ist. Meldet zurück, ob sich am Stand etwas geändert hat."""
    s = vorbereiten(zustand)
    if not zustand.get("instagram_ok") or not faellig(s):
        return False
    s.pop("sofort", None)
    s["zuletzt"] = heute().date().isoformat()   # vorab, damit ein Fehler nicht bei jedem Lauf wiederkommt
    for teil in bericht(s, ig, konto()["ig"], facebook):
        meldung(teil)
    return True
