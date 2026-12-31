"""Verbindung zwischen dem Bot und der AFK App.

Als Briefkasten dient ein gesperrtes GitHub-Issue in diesem Repo:
- Im Text des Issues legt der Bot den aktuellen Stand für die App ab.
- Als Kommentare schickt die App ihre Aufträge. Jeder neue Kommentar startet den Bot.
Beides ist mit einem Schlüssel aus dem Secret APP_ZUGANG verschlüsselt. Ohne das Secret passiert hier gar nichts.
Ein Fehler in diesem Teil darf das Posten nie stören.
"""
import base64, contextlib, json, os, time, zlib
from urllib.parse import urlparse
import requests

MARKE = "afk-app"
VORSATZ = "afk1:"
HOECHSTENS = 60_000               # GitHub erlaubt 65.536 Zeichen je Issue
GUELTIG = 24 * 3600               # ältere Aufträge führt der Bot nicht mehr aus
PUSH_DIENSTE = ("web.push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com")

_s = {"schluessel": None, "fach": None, "github": None, "privat": None, "gesendet": None, "stumm": 0, "auftrag": None, "zustand": {}}


def _token():
    return os.environ.get("APP_ZUGANG", "").strip()


def aktiv():
    return bool(_s["fach"])


# ---------- Verschlüsselung ----------
def ableiten(zugang, zweck, laenge=32):
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return HKDF(SHA256(), laenge, b"afk-app-v1", zweck.encode()).derive(zugang.encode())


def packen(schluessel, art, daten):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    roh = zlib.compress(json.dumps(daten, ensure_ascii=False, separators=(",", ":")).encode(), 9)
    nonce = os.urandom(12)
    return VORSATZ + base64.b64encode(nonce + AESGCM(schluessel).encrypt(nonce, roh, art.encode())).decode()


def oeffnen(schluessel, art, text):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    roh = base64.b64decode(text.split(VORSATZ, 1)[1].split()[0])
    return json.loads(zlib.decompress(AESGCM(schluessel).decrypt(roh[:12], roh[12:], art.encode())))


# ---------- Briefkasten ----------
def start(github, zustand):
    """Verbindet mit dem Briefkasten und legt ihn beim ersten Mal an."""
    _s["zustand"] = zustand
    if len(_token()) < 40:
        return
    try:
        schluessel = ableiten(_token(), "daten")
        fach = github("GET", f"issues/{zustand['app_fach']}") if zustand.get("app_fach") else None
        if not fach:
            fach = github("POST", "issues", json={"title": "AFK App: Briefkasten", "labels": [MARKE], "body": "Wird eingerichtet."})
            if not fach:
                raise RuntimeError("Issues sind in diesem Repo ausgeschaltet")
            zustand["app_fach"] = fach["number"]
        if not fach.get("locked"):  # sonst könnten Fremde kommentieren
            github("PUT", f"issues/{fach['number']}/lock")
        try:
            privat = oeffnen(schluessel, "stand", fach.get("body") or "")["privat"]
        except Exception:  # erster Start oder neuer Zugang
            privat = {}
        for feld, leer in (("geraete", []), ("meldungen", []), ("quittungen", {}), ("whatsapp", []), ("gedreht", []), ("bericht", None)):
            privat.setdefault(feld, leer)
        _s.update(schluessel=schluessel, fach=fach["number"], github=github, privat=privat, gesendet=None)
    except Exception as fehler:
        print(f"App: nicht verbunden ({type(fehler).__name__}: {str(fehler)[:120] if isinstance(fehler, RuntimeError) else ''})")


def privat():
    return _s["privat"] or {}


def auftraege(zuletzt):
    """Neue Aufträge als (Nummer, Auftrag). Es zählen nur Kommentare des Repo-Besitzers, die sich entschlüsseln lassen."""
    if not aktiv():
        return []
    try:
        liste = _s["github"]("GET", f"issues/{_s['fach']}/comments", params={"per_page": 100}) or []
    except Exception as fehler:
        print(f"App: Aufträge nicht lesbar ({type(fehler).__name__})")
        return []
    besitzer = os.environ.get("GITHUB_REPOSITORY", "").split("/")[0].lower()
    neue = []
    for k in sorted(liste, key=lambda k: k["id"]):
        if k["id"] <= zuletzt:
            loeschen(k["id"])  # schon erledigt, nur das Löschen hatte nicht geklappt
            continue
        auftrag = None
        if k["user"]["login"].lower() == besitzer:
            try:
                auftrag = oeffnen(_s["schluessel"], "auftrag", k["body"])
                if not isinstance(auftrag, dict) or not auftrag.get("id") or abs(time.time() - auftrag["zeit"]) > GUELTIG:
                    auftrag = None
            except Exception:
                auftrag = None
        neue.append((k["id"], auftrag))
    return neue


def loeschen(nummer):
    try:
        _s["github"]("DELETE", f"issues/comments/{nummer}")
    except Exception:
        pass  # beim nächsten Mal wieder


def beginnen(auftrag):
    _s["auftrag"] = {"id": str(auftrag["id"])[:40], "wer": str(auftrag.get("wer") or "")[:30], "texte": []}
    _quittung("läuft", "")


def beenden(ergebnis="", ok=True):
    a = _s["auftrag"]
    if a:
        _quittung("fertig" if ok else "fehler", ergebnis or "\n".join(a["texte"]))
    _s["auftrag"] = None


def _quittung(stand, text):
    q = privat()["quittungen"]
    q[_s["auftrag"]["id"]] = {"stand": stand, "text": text[:600], "zeit": int(time.time())}
    for alt in sorted(q, key=lambda i: q[i]["zeit"])[:-30]:
        del q[alt]


def veroeffentlichen(stand):
    """Legt den Stand für die App ab, wenn sich etwas geändert hat."""
    if not aktiv():
        return
    try:
        p = privat()
        daten = {**stand, "push": oeffentlicher_schluessel(), "privat": p}
        abdruck = json.dumps(daten, sort_keys=True, ensure_ascii=False)
        if abdruck == _s["gesendet"]:
            return
        paket = packen(_s["schluessel"], "stand", {**daten, "zeit": int(time.time())})
        if len(paket) > HOECHSTENS:  # lieber ohne Fahrzeugliste als gar nicht
            paket = packen(_s["schluessel"], "stand", {**daten, "fahrzeuge": daten.get("fahrzeuge", [])[:40], "zeit": int(time.time())})
        _s["github"]("PATCH", f"issues/{_s['fach']}", json={
            "body": f"Hierüber sprechen der Bot und die AFK App miteinander. Bitte nicht löschen.\n\n{paket}"})
        _s["gesendet"] = abdruck
    except Exception as fehler:
        print(f"App: Stand nicht abgelegt ({type(fehler).__name__})")


# ---------- Meldungen ----------
@contextlib.contextmanager
def stumm():
    """Auskünfte, die jemand in Telegram abfragt, gehören nicht in die App."""
    _s["stumm"] += 1
    try:
        yield
    finally:
        _s["stumm"] -= 1


def notiz(text, titel="AFK App", ziel="start"):
    """Merkt eine Meldung für die App und schickt sie als Mitteilung aufs Handy."""
    if not aktiv() or _s["stumm"]:
        return
    melden(text, titel, ziel)


def melden(text, titel="AFK App", ziel="start"):
    if not aktiv():
        return
    try:
        a = _s["auftrag"]
        if a:
            a["texte"].append(text)
        liste = privat()["meldungen"]
        liste.insert(0, {"zeit": int(time.time()), "text": text[:600], "wer": a["wer"] if a else ""})
        del liste[25:]
        push(titel, text, ziel)
    except Exception as fehler:
        print(f"App: Meldung ({type(fehler).__name__})")


# ---------- Mitteilungen aufs Handy (Web Push, RFC 8291 und 8292) ----------
def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(t):
    return base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))


def _punkt(oeffentlich):
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    return oeffentlich.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def _push_schluessel():
    from cryptography.hazmat.primitives.asymmetric import ec
    ordnung = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
    return ec.derive_private_key(int.from_bytes(ableiten(_token(), "push", 48), "big") % (ordnung - 1) + 1, ec.SECP256R1())


def oeffentlicher_schluessel():
    return _b64(_punkt(_push_schluessel().public_key()))


def verschluesseln(abo, daten, eigener=None, salz=None):
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    geraet, geheim = _unb64(abo["keys"]["p256dh"]), _unb64(abo["keys"]["auth"])
    eigener, salz = eigener or ec.generate_private_key(ec.SECP256R1()), salz or os.urandom(16)
    punkt = _punkt(eigener.public_key())
    gemeinsam = eigener.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), geraet))
    ikm = HKDF(SHA256(), 32, geheim, b"WebPush: info\0" + geraet + punkt).derive(gemeinsam)
    schluessel = HKDF(SHA256(), 16, salz, b"Content-Encoding: aes128gcm\0").derive(ikm)
    nonce = HKDF(SHA256(), 12, salz, b"Content-Encoding: nonce\0").derive(ikm)
    return salz + (4096).to_bytes(4, "big") + bytes([len(punkt)]) + punkt + AESGCM(schluessel).encrypt(nonce, daten + b"\x02", None)


def ausweis(endpunkt):
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    from cryptography.hazmat.primitives.hashes import SHA256
    u, privater = urlparse(endpunkt), _push_schluessel()
    teile = [{"typ": "JWT", "alg": "ES256"},
             {"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600,
              "sub": f"https://github.com/{os.environ.get('GITHUB_REPOSITORY', '')}"}]
    kopf = ".".join(_b64(json.dumps(t, separators=(",", ":")).encode()) for t in teile)
    r, s = decode_dss_signature(privater.sign(kopf.encode(), ec.ECDSA(SHA256())))
    return f"vapid t={kopf}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={_b64(_punkt(privater.public_key()))}"


def abo_gueltig(abo):
    try:
        u = urlparse(abo["endpoint"])
        dienst = u.hostname in PUSH_DIENSTE or (u.hostname or "").endswith(".notify.windows.com")
        return (u.scheme == "https" and dienst and len(abo["endpoint"]) < 1000
                and len(_unb64(abo["keys"]["p256dh"])) == 65 and len(_unb64(abo["keys"]["auth"])) == 16)
    except Exception:
        return False


def geraet_merken(kennung, wer, abo):
    if not abo_gueltig(abo):
        return False
    liste = [g for g in privat()["geraete"] if g["id"] != kennung and g["abo"]["endpoint"] != abo["endpoint"]]
    abo = {"endpoint": abo["endpoint"], "keys": {k: abo["keys"][k] for k in ("p256dh", "auth")}}
    privat()["geraete"] = (liste + [{"id": kennung, "wer": wer, "abo": abo}])[-10:]
    return True


def wartend():
    """So viele Vorschläge warten auf eine Freigabe. Diese Zahl steht rot am App-Symbol."""
    return sum(not p.get("geplant") for p in (_s["zustand"].get("offen") or {}).values())


def push(titel, text, ziel="start", nur=None):
    """Schickt eine Mitteilung an alle angemeldeten Handys und vergisst Handys, die es nicht mehr gibt."""
    daten = json.dumps({"titel": titel, "text": text[:300], "ziel": ziel, "offen": wartend()}, ensure_ascii=False).encode()
    for g in list(privat()["geraete"]):
        if nur and g["id"] != nur:
            continue
        try:
            r = requests.post(g["abo"]["endpoint"], data=verschluesseln(g["abo"], daten), timeout=15, allow_redirects=False, headers={
                "Authorization": ausweis(g["abo"]["endpoint"]), "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream", "TTL": "86400", "Urgency": "high"})
            if r.status_code in (404, 410):
                privat()["geraete"].remove(g)
            elif not r.ok:
                print(f"App: Mitteilung abgelehnt ({r.status_code})")
        except Exception as fehler:
            print(f"App: Mitteilung nicht verschickt ({type(fehler).__name__})")
