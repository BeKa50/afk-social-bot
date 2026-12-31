"""Studio-Reel aus den Inseratsfotos: Das Auto wird freigestellt, steht in einem dunklen Studio und die Kamera
bewegt sich mit echter Raumtiefe. Am Auto selbst wird nichts erfunden, alle Bildpunkte stammen aus den Fotos.
Test auf dem eigenen Rechner: python reel.py S.21014 [Bildnummern ...]
"""
import hashlib, os, re, shutil, subprocess, tempfile
from multiprocessing import get_context
from pathlib import Path
import cv2
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont

HIER = Path(__file__).parent / "reel"
MODELLE = Path(os.environ.get("REEL_MODELLE") or Path(tempfile.gettempdir()) / "reel-modelle")
FREISTELLEN = ("https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-epoch_244.onnx",
               "58f621f00f5d756097615970a88a791584600dcf7c45b18a0a6267535a1ebd3c")
TIEFE = ("https://github.com/fabio-sim/Depth-Anything-ONNX/releases/download/v2.0.0/depth_anything_v2_vits.onnx",
         "d2b11a11c1d4a12b47608fa65a17ee9a4c605b55ee1730c8e3b526304f2562be")
W, H, FPS = 1080, 1920, 30
SCHLAG = .625                     # Sekunden pro Schlag, reel_erzeugen passt sie an den Titel an, alle Schnitte liegen auf der Musik
SCHLAEGE = 26
BILDER = int(SCHLAEGE * SCHLAG * FPS)
TITELBILD_MS = 2300               # Standbild für die Übersicht: das ganze Auto mit Name
PX, PY, CW, CH = 300, 350, 1800, 1900  # Rand um das 1200 x 900 große Foto
yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
SZENEN, STIL = [], {}             # wird vor dem Rendern gefüllt und an die Prozesse vererbt


class ZuWenigFotos(RuntimeError):
    """Für ein Reel fehlen wichtige Ansichten."""


# ---------- Fotos auswählen ----------
def merkmale(im):
    im = cv2.resize(im, (128, 96), interpolation=cv2.INTER_AREA)
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    staerke, winkel = cv2.cartToPolar(cv2.Sobel(g, 5, 1, 0), cv2.Sobel(g, 5, 0, 1))
    winkel = ((winkel % np.pi) / np.pi * 9).astype(int) % 9
    h = np.stack([cv2.resize(staerke * (winkel == i), (16, 12), interpolation=cv2.INTER_AREA) for i in range(9)])
    h = h / (cv2.blur(h.sum(0), (3, 3)) + 20)
    farbe = cv2.cvtColor(cv2.resize(im, (12, 9), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV)
    return np.concatenate([h.ravel(), farbe.astype(np.float32)[..., 1:].ravel() / 255 * .5])


def buntheit(im):
    """Viele verschiedene kräftige Farben in der Bildmitte, typisch für die CarPlay-Übersicht."""
    h = cv2.cvtColor(cv2.resize(im, (200, 150), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV)[25:115, 25:180]
    kraeftig = (h[..., 1] > 110) & (h[..., 2] > 110)
    anteile = np.bincount(h[..., 0][kraeftig] // 15, minlength=12) / kraeftig.size
    return float(np.minimum(anteile, .02).sum() * 50)


def ansichten(fotos):
    """Ordnet die Fotos ihren Ansichten zu, die sichersten zuerst: {"front": [1], "felge": [28], ...}"""
    modell = np.load(HIER / "auswahl.npz")
    namen = list(modell["K"])
    werte = np.stack([merkmale(f) for f in fotos]) @ modell["W"].T + modell["b"]
    werte[:, namen.index("carplay")] += [buntheit(f) / 4 - .6 for f in fotos]
    beste = werte.argmax(1)
    ergebnis = {}
    for k, name in enumerate(namen):
        treffer = [i for i in np.argsort(-werte[:, k]) if werte[i, k] > -.35 and (beste[i] == k or name == "carplay")]
        if name == "carplay":
            treffer = [i for i in treffer if werte[i, k] > 0]
        ergebnis[name] = treffer
    return ergebnis


def bildschirm(im):
    """Was der Bildschirm in der Bildmitte zeigt: Farben und feine Kanten je Feld."""
    k = cv2.cvtColor(cv2.resize(im, (160, 120), interpolation=cv2.INTER_AREA)[20:100, 25:140], cv2.COLOR_BGR2HSV).astype(np.float32)
    h, s, v = k[..., 0], k[..., 1] / 255, k[..., 2] / 255
    klassen = [(s < .3) & (v > .45), (s >= .3) & (v > .45) & (h < 22), (s > .35) & (v > .4) & (h >= 22) & (h < 40),
               (s > .35) & (v > .35) & (h >= 40) & (h < 85), (s > .4) & (v > .35) & (h >= 85) & (h < 130), v < .2]
    g = cv2.cvtColor(cv2.resize(im, (160, 120)), cv2.COLOR_BGR2GRAY)[20:100, 25:140].astype(np.float32)
    fein = np.minimum(np.abs(cv2.Laplacian(g, cv2.CV_32F)), 60) / 60
    return np.concatenate([cv2.resize(x.astype(np.float32), (6, 4), interpolation=cv2.INTER_AREA).ravel() for x in klassen]
                          + [cv2.resize(fein, (6, 4), interpolation=cv2.INTER_AREA).ravel() * 2])


def kamerafoto(fotos):
    """Nummer des Fotos, auf dem der Bildschirm die Rückfahrkamera zeigt, oder None, wenn es nicht eindeutig ist."""
    if len(fotos) < 24:
        return None
    m = np.load(HIER / "kamera.npz")
    werte = np.stack([np.concatenate([merkmale(f), bildschirm(f)]) for f in fotos[11:24]]) @ m["w"].astype(np.float32) + float(m["b"])
    erster, zweiter = np.argsort(-werte)[:2]
    return 11 + int(erster) if werte[erster] - werte[zweiter] >= .25 else None


# ---------- Modelle ----------
def modell(quelle):
    import onnxruntime
    url, pruefsumme = quelle
    datei = MODELLE / url.rsplit("/", 1)[1]
    if not datei.exists():
        MODELLE.mkdir(parents=True, exist_ok=True)
        teil, summe = datei.with_suffix(".teil"), hashlib.sha256()
        with requests.get(url, stream=True, timeout=120) as r, open(teil, "wb") as f:
            r.raise_for_status()
            for stueck in r.iter_content(1 << 20):
                f.write(stueck)
                summe.update(stueck)
        if summe.hexdigest() != pruefsumme:
            teil.unlink()
            raise RuntimeError(f"{datei.name} ist beschädigt oder wurde ausgetauscht.")
        teil.rename(datei)
    einstellungen = onnxruntime.SessionOptions()
    einstellungen.enable_cpu_mem_arena = einstellungen.enable_mem_pattern = False  # sonst reicht der Speicher nicht
    return onnxruntime.InferenceSession(str(datei), einstellungen, providers=["CPUExecutionProvider"])


def rechnen(netz, im, groesse):
    x = cv2.resize(im, (groesse, groesse), interpolation=cv2.INTER_AREA)[:, :, ::-1] / 255.
    x = ((x - [.485, .456, .406]) / [.229, .224, .225]).astype(np.float32).transpose(2, 0, 1)[None]
    y = netz.run(None, {netz.get_inputs()[0].name: x})[-1].squeeze()
    if groesse == 1024 and (y.min() < -.01 or y.max() > 1.01):
        y = 1 / (1 + np.exp(-y))
    if groesse != 1024:
        y = (y - y.min()) / (np.ptp(y) + 1e-6)
    return cv2.resize(y, im.shape[1::-1], interpolation=cv2.INTER_CUBIC).astype(np.float32)


# ---------- Auto im dunklen Studio ----------
def weich(t):
    return t * t * (3 - 2 * t)


def rein(t):
    return 1 - (1 - min(1, max(0, t))) ** 3


def linear(a):
    return (a.astype(np.float32) / 255) ** 2.2


def holen(a, x, y, art=1, rand=0):
    return cv2.remap(a, x.astype(np.float32), y.astype(np.float32), art, borderMode=rand)


def auto_ebenen(im, maske, tiefe, schraeg, ruecklicht):
    """Zerlegt ein Außenfoto in Auto, Tiefe, Spiegelung, Schatten und Rücklichter."""
    m = np.clip(maske * 255, 0, 255).astype(np.uint8)
    n, teile, werte, _ = cv2.connectedComponentsWithStats((m > 100).astype(np.uint8))
    if n < 2:
        raise ZuWenigFotos("Das Auto konnte nicht freigestellt werden.")
    gross = 1 + int(werte[1:, 4].argmax())
    if werte[gross, 4] < .08 * m.size:
        raise ZuWenigFotos("Das Auto konnte nicht freigestellt werden.")
    m[cv2.dilate((teile == gross).astype(np.uint8), np.ones((5, 5), np.uint8)) == 0] = 0
    m = cv2.GaussianBlur(cv2.erode(m, np.ones((3, 3), np.uint8)), (3, 3), 0)
    innen = cv2.erode((m > 200).astype(np.uint8), np.ones((5, 5), np.uint8))
    # Farbe und Tiefe vom Auto nach außen fortsetzen, damit am Rand nichts vom hellen Hintergrund bleibt
    _, nr = cv2.distanceTransformWithLabels(1 - innen, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    ys, xs = np.nonzero(innen)
    zu = np.zeros(nr.max() + 1, int)
    zu[nr[ys, xs]] = np.arange(len(ys))
    zu = zu[nr]
    tiefe = cv2.GaussianBlur(tiefe[ys[zu], xs[zu]], (0, 0), 3)
    im = np.where((m < 250)[..., None], im[ys[zu], xs[zu]], im)
    tiefe = (tiefe - np.median(tiefe[innen > 0])) / (np.ptp(tiefe[innen > 0]) + 1e-6)
    # Standlinie: untere Hülle der Reifen
    sp = np.nonzero((m > 128).any(0))[0]
    unten = np.array([np.nonzero(m[:, x] > 128)[0].max() for x in sp])
    huelle = cv2.convexHull(np.stack([sp, unten], 1).astype(np.int32))[:, 0]
    huelle = huelle[np.argsort(huelle[:, 0])]
    a, b = huelle[0], huelle[-1]
    huelle = np.array([p for p in huelle if p[1] >= a[1] + (b[1] - a[1]) * (p[0] - a[0]) / (b[0] - a[0]) - 1])
    hoch = np.maximum(huelle[:, 1], huelle[:, 1].max() - (90 if schraeg else 25))
    h, b = im.shape[:2]
    linie = np.interp(np.arange(b), huelle[:, 0], hoch).astype(np.float32)
    if schraeg:
        linie = cv2.GaussianBlur(linie[None], (0, 0), 25)[0]
    farbe, alpha = np.zeros((CH, CW, 3), np.uint8), np.zeros((CH, CW), np.uint8)
    platz = (slice(PY, PY + h), slice(PX, PX + b))
    farbe[platz], alpha[platz] = im, m
    tiefe = cv2.copyMakeBorder(tiefe, PY, CH - h - PY, PX, CW - b - PX, cv2.BORDER_REPLICATE)
    linie = np.interp(np.arange(CW) - PX, np.arange(b), linie).astype(np.float32) + PY
    gy, gx = np.mgrid[0:CH, 0:CW].astype(np.float32)
    spiegel, spiegel_a = holen(farbe, gx, 2 * linie - gy), holen(alpha, gx, 2 * linie - gy).astype(np.float32) / 255
    abstand = gy - linie
    w = np.clip(abstand / 160, 0, 1)
    spiegel = (spiegel * (1 - w[..., None]) + cv2.GaussianBlur(spiegel, (0, 0), 9) * w[..., None]).astype(np.uint8)
    spiegel_a = (spiegel_a * (1 - w) + cv2.GaussianBlur(spiegel_a, (0, 0), 9) * w)
    spiegel_a *= np.exp(-np.maximum(abstand, 0) / 210) * (abstand > -2)
    schatten, x0, x1 = np.zeros((CH, CW), np.float32), sp[0] + PX, sp[-1] + PX
    for breite, staerke in ((9, 1.), (24, 1.), (60, .7)):
        z = np.zeros((CH, CW), np.float32)
        z[:, x0 + 12:x1 - 12] = ((abstand > -60) & (abstand < breite * .7))[:, x0 + 12:x1 - 12]
        schatten = np.maximum(schatten, cv2.GaussianBlur(z, (0, 0), breite) * staerke)
    # Rücklichter leuchten, aber nur, wenn das Auto nicht selbst rot oder orange ist
    bgr = im.astype(int)
    dunkler = np.maximum(bgr[..., 1], bgr[..., 0])
    rot = ((bgr[..., 2] > 95) & (bgr[..., 2] > 1.9 * dunkler)
           & (bgr[..., 1] < 1.4 * bgr[..., 0] + 15)).astype(np.uint8) * 255 & m
    rot = cv2.morphologyEx(rot, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    if not ruecklicht or (rot > 0).sum() > .06 * (m > 128).sum():
        rot[:] = 0
    glut = np.zeros((CH, CW), np.uint8)
    glut[platz] = cv2.GaussianBlur(rot, (0, 0), 1.5)
    zeilen = np.nonzero((m > 128).any(1))[0]
    helligkeit = float(np.percentile(linear(im).mean(-1)[m > 200], 65))
    return dict(farbe=farbe, alpha=alpha, tiefe=cv2.GaussianBlur(tiefe, (0, 0), 2), spiegel=spiegel,
                spiegel_a=(spiegel_a * 255).astype(np.uint8), schatten=(np.clip(schatten, 0, 1) * 255).astype(np.uint8),
                glut=glut, cx=(x0 + x1) / 2, cy=PY + (zeilen[0] + zeilen[-1]) / 2, breite=float(x1 - x0),
                hoehe=float(np.ptp(zeilen)), oben=PY + zeilen[0], unten=float(linie.max()), hell=helligkeit,
                passt=min(1.0, 940 / float(x1 - x0)))


def studio(s, fx, fy, zoom, seitlich, licht, an, strahl, mitte=1010):
    """fx, fy = Blickpunkt im Foto, seitlich = Kamera links/rechts, licht = Ort des Lichtstreifens (0 bis 1)"""
    zoom *= s["passt"]
    sx, sy = fx + (xx - W / 2) / zoom, fy + (yy - mitte) / zoom
    for _ in range(3):
        d = holen(s["tiefe"], sx, sy, 1, cv2.BORDER_REPLICATE)
        z = zoom * (1 + .05 * d)
        sx, sy = fx + (xx - W / 2) / z + seitlich * d * 46, fy + (yy - mitte) / z
    a, sp_a, sch, glut = (holen(s[k], sx, sy).astype(np.float32) / 255 for k in ("alpha", "spiegel_a", "schatten", "glut"))
    farbe, spiegel = linear(holen(s["farbe"], sx, sy, 2)), linear(holen(s["spiegel"], sx, sy, 2))
    u, v = (sx - s["cx"]) / s["breite"] + .5, (sy - s["oben"]) / s["hoehe"]
    band = np.exp(-((u + .28 * (v - .5) + .35 - 1.7 * licht) / .13) ** 2)
    # Dunkle Autos bekommen mehr Licht und eine hellere Wand, sonst verschwinden sie im Studio
    mehr = float(np.clip((.40 / max(s["hell"], .01)) ** .55, 1, 3.2))
    wandlicht = 1 + (mehr - 1) * .75
    lampe = ((.012 + an * .62 * np.clip(1.32 - 1.05 * v, .14, 1.35) + strahl * 1.15 * band) * mehr)[..., None]
    ton = np.array(STIL["ton"], np.float32)
    horizont = mitte + (s["unten"] - fy) * zoom - 150 * zoom
    boden = np.clip((yy - horizont) / (70 * zoom), 0, 1)
    x = xx - W / 2
    wand = (np.exp(-((yy - horizont) / (430 * zoom)) ** 2) * np.exp(-((x - seitlich * 60) / (620 * zoom)) ** 2)
            * (1 - boden) * .050 * wandlicht)
    see = np.exp(-((yy - horizont - 190 * zoom) / (230 * zoom)) ** 2) * np.exp(-((x - seitlich * 20) / (560 * zoom)) ** 2)
    ly = min(horizont - s["hoehe"] * zoom - 330, 330)
    leuchte = np.exp(-np.abs((yy - ly) / 22) ** 4) * np.clip((430 - np.abs(x - seitlich * 90)) / 26, 0, 1)
    schein = np.exp(-((yy - ly) / 150) ** 2) * np.exp(-((x - seitlich * 90) / 480) ** 2)
    raum = ((wand + see * boden * .12) * (an * .95 + .05 + strahl * .3) + (leuchte * .85 + schein * .05) * an)
    raum = raum[..., None] * np.array(STIL["raum"], np.float32) * (1 - .93 * sch * boden)[..., None]
    raum += spiegel * lampe * ton * (sp_a * .40 * boden)[..., None]
    auto = np.maximum(farbe * lampe * ton, (glut * a)[..., None] * farbe * 1.5)
    bild = raum * (1 - a[..., None]) + auto * a[..., None]
    klein = cv2.resize(glut * a, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
    bild[..., 2] += cv2.resize(cv2.GaussianBlur(klein, (0, 0), 9) + cv2.GaussianBlur(klein, (0, 0), 30), (W, H)) * .28
    return bild


# ---------- Detailaufnahmen ----------
def detail_ebenen(im, tiefe):
    scharf = cv2.addWeighted(im, 1.6, cv2.GaussianBlur(im, (0, 0), .8), -.6, 0)
    return dict(farbe=scharf, tiefe=cv2.GaussianBlur(tiefe, (0, 0), 4))


def nah(s, fx, fy, zoom, seitlich, hoch, scharf, licht):
    """Nahaufnahme mit Raumtiefe: Was weit vor oder hinter dem Punkt „scharf“ liegt, wird leicht unscharf."""
    ganz = zoom < H / 900             # das Foto füllt die Höhe nicht: oben und unten weich ins Dunkle auslaufen lassen
    x0, y0 = fx + (xx - W / 2) / zoom, fy + (yy - (880 if ganz else H / 2)) / zoom
    ebene, sx, sy = float(s["tiefe"][scharf[1], scharf[0]]), x0, y0
    for _ in range(3):
        d = holen(s["tiefe"], sx, sy, 1, cv2.BORDER_REPLICATE) - ebene
        sx, sy = x0 + seitlich * d * 70, y0 + hoch * d * 70
    c = holen(s["farbe"], sx, sy, 2, cv2.BORDER_REFLECT_101)
    unscharf = cv2.resize(cv2.GaussianBlur(cv2.resize(c, (W // 4, H // 4), interpolation=cv2.INTER_AREA), (0, 0), 3.2), (W, H))
    w = np.clip((np.abs(d) - .16) / .3, 0, 1)[..., None]
    c = linear(c * (1 - w) + unscharf * w)
    if ganz:
        kante = np.clip(np.minimum(y0 - 4, 896 - y0) / 60, 0, 1)
        kante = (kante * kante * (3 - 2 * kante))[..., None]
        grund = cv2.GaussianBlur(cv2.resize(s["farbe"], (27, 48), interpolation=cv2.INTER_AREA), (0, 0), 5)
        c = c * kante + linear(cv2.resize(grund, (W, H), interpolation=cv2.INTER_CUBIC)) * .22 * (1 - kante)
    x = xx - W / 2
    rand = np.clip(1.08 - .75 * ((x / 760) ** 2 + ((yy - H * .47) / 1150) ** 2), .06, 1)
    streif = np.exp(-((x / W + .25 * (yy - H / 2) / H + 1 - 2.2 * licht) / .28) ** 2)
    textplatz = 1 - .72 * np.exp(-((yy - 1490) / 190) ** 2) * np.exp(-(x / 620) ** 4)
    return c * ((.62 + .55 * streif) * rand * textplatz)[..., None] * np.array(STIL["ton"], np.float32)


# ---------- Text ----------
def schrift(name, groesse):
    return ImageFont.truetype(str(HIER / f"{name}.otf"), groesse)


def textbild(*zeilen, logo=0):
    """Zeilen als (Text, Größe, Schrift, Grundlinie, Sperrung). Zu lange Zeilen werden kleiner gesetzt."""
    s = Image.new("L", (W, H))
    d = ImageDraw.Draw(s)
    for text, groesse, name, y, sperrung in zeilen:
        if not text:
            continue
        def breite(g):
            return sum(schrift(name, g).getlength(c) for c in text) + sperrung * (len(text) - 1)
        while breite(groesse) > 960 and groesse > 20:
            groesse -= 1
        f = schrift(name, groesse)
        if sperrung:
            x = (W - breite(groesse)) / 2
            for c in text:
                d.text((x, y), c, font=f, fill=255, anchor="ls")
                x += f.getlength(c) + sperrung
        else:
            d.text((W / 2, y), text, font=f, fill=255, anchor="ms")
    if logo:
        l = Image.open(HIER / "logo.png").convert("L")
        l = l.resize((430, int(l.height * 430 / l.width)))
        s.paste(l, ((W - 430) // 2, logo))
    return np.asarray(s).astype(np.float32) / 255


# ---------- Szenen ----------
def szene(i, schlag):
    """Bild einer Szene ohne Text, dazu der Text und wie weit er eingeblendet ist."""
    s = SZENEN[i]
    t = (schlag - s["von"]) / (s["bis"] - s["von"])
    sek = (schlag - s["von"]) * SCHLAG
    e, r = s["ebenen"], s.get("richtung", 1)
    if s["art"] == "auftritt":       # nah am Scheinwerfer oder Rücklicht, dann zurück aufs ganze Auto
        k = weich(min(1, t * 1.12))
        bild = studio(e, e["cx"] - r * (1 - k) * e["breite"] * .30, e["cy"] - (1 - k) * 10, 2.7 * (s["ziel"] / 2.7) ** k,
                      r * (-.9 + 1.1 * k), min(1, .16 + t * 1.25), .10 + .85 * weich(min(1, max(0, (t - .22) / .55))), 1.7)
        return bild, s["text"], rein((sek + .12) / .3)   # der Einstieg steht ab dem ersten Bild
    if s["art"] == "vorbei":         # ruhige Fahrt am Auto entlang
        return (studio(e, e["cx"], e["cy"], .94 + .10 * t, r * (2 * t - 1), .05 + .95 * t,
                       .45 + .5 * weich(min(1, t * 2)), .7), s["text"], rein((sek - .2) / .5))
    if s["art"] == "zurueck":
        k = weich(min(1, t * 1.1))
        return (studio(e, e["cx"] + r * (1 - k) * e["breite"] * .22, e["cy"] - (1 - k) * 20, 1.9 * (1 / 1.9) ** k,
                       r * (1 - 2 * t), 1 - .95 * t, .10 + .85 * weich(min(1, t * 1.5)), .8), s["text"], rein((sek - 1.1) / .5))
    if s["art"] == "schluss":
        return (studio(e, e["cx"], e["cy"], .90 + .06 * t, -.8 + 1.6 * t, min(1, t * 1.6),
                       .5 + .45 * weich(min(1, t * 2)), .7), s["text"], rein((sek - .25) / .6))
    # Lenkrad, Bildschirm und Cockpit immer ganz zeigen: Bei Zoom .9 füllt das Foto genau die Breite
    fahrt = {"felge": (590 + 20 * t, 460, 1.25 + .1 * t, -1 + 2 * t, .3, (600, 450)),
             "lenkrad": (600, 450, .90 + .02 * t, .6 - 1.2 * t, 0, (540, 480)),
             "carplay": (600, 450, .90 + .02 * t, -.6 + 1.2 * t, 0, (600, 420)),
             "cockpit": (600, 450, .90 + .02 * t, -.6 + 1.2 * t, 0, (600, 420))}[s["art"]]
    return nah(e, *fahrt, t), s["text"], rein((sek - .1) / .35)


def bild(n):
    schlag = n / FPS / SCHLAG
    i = max(j for j, s in enumerate(SZENEN) if s["von"] <= schlag + 1e-6)
    o, text, k = szene(i, schlag)
    seit = (schlag - SZENEN[i]["von"]) * SCHLAG * FPS
    if i and seit < 5:                # kurze Überblendung
        alt, _, _ = szene(i - 1, SZENEN[i]["von"] - 1e-3)
        o = alt * (1 - (seit + 1) / 6) + o * (seit + 1) / 6
    if i == 0:
        o = o * min(1, (n + 3) / 8)
    o = np.clip(o, 0, None)
    o = np.clip(o / (1 + .18 * o) * 1.12, 0, 1) ** (1 / 2.2)
    o = o + .048 * np.sin(2 * np.pi * (o - .5))
    if k > 0:
        o = o * (1 - text[..., None] * k) + text[..., None] * k * .97
    korn = np.random.default_rng(n).standard_normal((H // 2, W // 2)).astype(np.float32)  # gegen Streifen im Schwarz
    o += cv2.resize(korn, (W, H))[..., None] * .010
    if n > BILDER - 14:
        o *= max(0, (BILDER - n) / 14)
    return (np.clip(o, 0, 1) * 255 + .5).astype(np.uint8)


def klartext(v):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", (v.get("descriptionHTML") or "") + " " + (v.get("title") or "")))


def schlusstext(v, d):
    """Letzte Szene: Preis, Monatsrate mit Kredithinweis, Eckdaten und Anschrift."""
    from reelstile import rate
    M, D = "Inter-Medium", "InterDisplay-SemiBold"
    ez = re.sub(r"EZ \d\d\.(\d\d\.\d{4})", lambda m: "EZ " + m[1].replace(".", "/"), d["ez"])
    preis = f"{v['price']:,.0f}".replace(",", ".") + ",- €"
    fakten = "  ·  ".join(x for x in (ez, d["km"], d["ps"]) if x)
    if d["fin"]:                      # die Rate steht nie ohne den Kredithinweis
        zeilen = [(preis, 170, D, 540, 0), (rate(d), 68, D, 640, 0), (f"Preis {d['steuer']}", 36, M, 705, 0), (fakten, 46, M, 1325, 0),
                  (d["wltp"], 31, M, 1385, 0),
                  ("² Beispiel im Beitragstext. Achtung! Kreditaufnahme kostet Geld.", 31, M, 1435 if d["wltp"] else 1385, 0)]
    else:
        zeilen = [(preis, 170, D, 560, 0), (d["steuer"], 36, M, 625, 0), (fakten, 46, M, 1345, 0), (d["wltp"], 31, M, 1410, 0)]
    return textbild(*zeilen, ("Straubing  ·  www.afkonline.de", 40, M, 1745, 0), logo=1500)


def vorbereiten(v, d, extras, runde=0, einstieg=None):
    """Wählt die Fotos, berechnet Freistellung und Tiefe und stellt die Szenen zusammen."""
    fotos = []
    for b in v["images"]:
        r = requests.get(b["full"], timeout=60)
        r.raise_for_status()
        im = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
        if im is None:
            raise ZuWenigFotos("Ein Foto lässt sich nicht lesen.")
        fotos.append(cv2.resize(im, (1200, 900), interpolation=cv2.INTER_AREA) if im.shape[:2] != (900, 1200) else im)
    a = ansichten(fotos)
    art = [k for k in ("felge", "lenkrad", "carplay", "cockpit") if a[k]]
    if not (a["front34"] and a["heck34"] and a["front"] and a["seite"]) or len(art) < 2:
        raise ZuWenigFotos("Für ein Reel fehlen noch Fotos.")
    nummer = int("".join(c for c in v["internalNumber"] if c.isdigit()) or 0) + runde
    schraeg = a["front34"][:2]
    wahl = {"front": a["front"][0], "front34": min(schraeg) if runde % 2 == 0 else max(schraeg),
            "heck34": a["heck34"][runde % min(2, len(a["heck34"]))], "seite": a["seite"][0]} | {k: a[k][0] for k in art}
    netz = modell(TIEFE)
    tiefen = {k: rechnen(netz, fotos[i], 518) for k, i in wahl.items()}
    netz = modell(FREISTELLEN)
    ebenen = {k: auto_ebenen(fotos[wahl[k]], rechnen(netz, fotos[wahl[k]], 1024), tiefen[k], k.endswith("34"),
                             k in ("heck34", "seite"))
              for k in ("front", "front34", "heck34", "seite")}
    del netz
    ebenen |= {k: detail_ebenen(fotos[wahl[k]], tiefen[k]) for k in art}

    text = klartext(v)
    M, SB, D = "Inter-Medium", "Inter-SemiBold", "InterDisplay-SemiBold"
    motor = re.search(r"\b\d\.\d (?:DI )?[A-Za-z]+(?: Turbo)?(?: DSG| S-TRONIC)?", v.get("title") or "")
    motor = motor[0] if motor else d["sprit"]
    getriebe = "" if re.search("DSG|S-TRONIC", motor) else d["getriebe"]
    zeile = lambda *t: "  ·  ".join(x for x in t if x)
    name = (v["manufacturerName"].upper(), 50, M, 400, 26), (v["modelName"], 130, D, 530, 0)
    if einstieg:                      # erst neugierig machen, der Name kommt mit dem ganzen Auto
        titel = textbild(*((z, 118, D, 470 + 130 * i, 0) for i, z in enumerate(einstieg.split("|"))))
        technik = textbild(*name, (zeile(motor, d["ps"], getriebe), 50, M, 625, 0))
    else:
        titel, technik = textbild(*name), textbild((zeile(motor, d["ps"], getriebe), 50, M, 560, 0))
    hand = zeile("1. Hand" if re.search(r"\b1\. ?Hand\b", text, re.I) else "",
                 "Unfallfrei" if re.search(r"\bunfallfrei\b", text, re.I) else "") or d["km"]
    label = {"felge": hand,
             "lenkrad": "Lenkradheizung" if re.search(r"Lenkradheizung|Lenkrad heizbar|LNKRD", text, re.I) else d["getriebe"],
             "carplay": "Apple CarPlay" if re.search(r"car ?play", text, re.I) else "",
             "cockpit": "Digitales Cockpit" if re.search(r"(digital|virtual|digitales) cockpit|Kombiinstrument digital", text, re.I)
             else d["km"]}
    gezeigt = [label[k] for k in art]   # nichts doppelt nennen
    mit = textbild((zeile(*[e for e in extras if e not in gezeigt][:2]), 46, M, 560, 0))
    ende = schlusstext(v, d)
    erste, zweite = (("front", "heck34") if nummer % 2 == 0 else ("heck34", "front"))
    # Blickrichtung: Beim Heck auf der Seite beginnen, die näher an der Kamera ist
    def seite(k):
        e = ebenen[k]
        t = e["tiefe"][:, int(e["cx"] - e["breite"] * .3)], e["tiefe"][:, int(e["cx"] + e["breite"] * .3)]
        return 1 if t[0].mean() > t[1].mean() else -1
    dauer = {4: [2, 2, 2, 2], 3: [3, 3, 2], 2: [4, 4]}[len(art)]
    plan = [dict(art="auftritt", laenge=4, foto=erste, text=titel, ziel=1.18 if erste == "front" else 1.0,
                 richtung=1 if erste == "front" else seite(erste)),
            dict(art="vorbei", laenge=4, foto="front34", text=technik)]
    plan += [dict(art=k, laenge=l, foto=k, text=textbild((label[k], 60, SB, 1500, 0))) for k, l in zip(art, dauer)]
    plan += [dict(art="zurueck", laenge=4, foto=zweite, text=mit, richtung=-seite(zweite)),
             dict(art="schluss", laenge=6, foto="seite", text=ende)]
    SZENEN.clear()
    von = 0
    for s in plan:
        SZENEN.append(s | {"von": von, "bis": von + s["laenge"], "ebenen": ebenen[s["foto"]]})
        von += s["laenge"]
    STIL.clear()
    STIL.update([dict(ton=[1.04, 1, .95], raum=[1.12, 1, .93]), dict(ton=[.99, 1, 1.0], raum=[.93, 1, 1.08]),
                 dict(ton=[1.02, 1, .98], raum=[1, 1, 1])][nummer % 3])
    return wahl


def reel_erzeugen(v, d, extras, datei, runde=0, musik=None, einstieg=None):
    """Baut das fertige Video. d = daten(v) aus bot.py, extras = Ausstattung in Worten."""
    global SCHLAG, BILDER
    import klang
    musik = musik or "nacht"
    SCHLAG = klang.schlag(musik)      # Bildwechsel auf den Takt des Titels
    BILDER = int(SCHLAEGE * SCHLAG * FPS)
    ein, aus = klang.ffmpeg(musik, BILDER / FPS)
    vorbereiten(v, d, extras, runde, einstieg)
    programm = shutil.which("ffmpeg")
    if not programm:
        import imageio_ffmpeg
        programm = imageio_ffmpeg.get_ffmpeg_exe()
    befehl = [programm, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
              *ein, "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "fast",
              "-crf", "20", "-maxrate", "14M", "-bufsize", "20M", "-g", "60", "-flags", "+cgop", "-pix_fmt", "yuv420p", *aus,
              "-movflags", "+faststart", str(datei)]
    ff = subprocess.Popen(befehl, stdin=subprocess.PIPE)
    cv2.setNumThreads(1)
    try:
        with get_context("fork").Pool(os.cpu_count()) as p:
            for b in p.imap(bild, range(BILDER), 2):
                ff.stdin.write(b.tobytes())
    finally:
        ff.stdin.close()
        fehler = ff.wait()
    if fehler:
        raise RuntimeError("Das Video konnte nicht gespeichert werden.")
    return datei


if __name__ == "__main__":
    import sys
    import bot
    auto = next(v for v in bot.alle_fahrzeuge() if v["internalNumber"] == sys.argv[1])
    if len(sys.argv) > 2:             # nur einzelne Bilder als Kontrolle
        print(vorbereiten(auto, bot.daten(auto), bot.ausstattung(bot.daten(auto))))
        cv2.imwrite(f"{sys.argv[1]}.jpg", np.hstack([cv2.resize(bild(int(n)), (270, 480), interpolation=cv2.INTER_AREA)
                                                    for n in sys.argv[2:]]))
    else:
        reel_erzeugen(auto, bot.daten(auto), bot.ausstattung(bot.daten(auto)), f"{sys.argv[1]}.mp4")
