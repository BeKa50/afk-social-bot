"""Musik für die Reels: Ausschnitte aus Titeln von Mixkit, vom Nutzer ausgesucht.
Lizenz „Stock Music Free License“ (https://mixkit.co/license/#musicFree): gewerbliche Nutzung in Beiträgen und Online-Werbung erlaubt.
Nicht erlaubt: Radio, Fernsehen, CDs, Videospiele, die Titel als eigene auszugeben oder sie anderen zum Herunterladen anzubieten.
Das Repo ist öffentlich, deshalb liegt hier keine Musik: Der Bot holt je Reel den einen Titel direkt bei Mixkit.
"""
import tempfile
from pathlib import Path

ERSATZ = Path(__file__).parent / "reel" / "musik-1.m4a"   # falls Mixkit einmal nicht erreichbar ist
# Name: (Nummer bei Mixkit, Titel, Interpret, Beginn der starken Stelle in Sekunden, Sekunden je Schlag im Reel)
# Bei den schnellen Titeln zählt ein Schlag im Reel 1,25 Schläge der Musik, damit die Texte lesbar bleiben. Alle vier Schläge trifft beides zusammen.
STUECKE = {
    "sonne": (131, "Sun in Your Eyes", "Alejandro Magaña (A. M.)", 15.07, 60 / 100),
    "dazwischen": (928, "You're Somewhere in Between", "Michael Ramir C.", 53.551, 75 / 120.25),
    "pop": (701, "Pop 08", "Grigoriy Nuzhny", 65.491, 75 / 120.25),
    "nacht": (132, "Hazy After Hours", "Alejandro Magaña (A. M.)", 13.404, 75 / 121),
    "stay": (776, "Stay", "Mauro Urbina", 13.762, 75 / 118),
    "stolz": (1117, "Proud of You", "Michael Ramir C.", 77.62, 60 / 93.25),
    "weiter": (1091, "Carry On", "Michael Ramir C.", 55.41, 60 / 96.25)}
PASST = {"preisraten": ["stay", "dazwischen", "sonne"], "kopf": ["dazwischen", "stay", "stolz"], "gruende": ["sonne", "stay", "nacht", "weiter"],
         "duell": ["weiter", "stolz", "sonne", "dazwischen"], "studio": ["nacht", "pop", "sonne", "weiter"]}


def waehlen(stil, zustand):
    """Der passende Titel, der am längsten nicht dran war."""
    verlauf = zustand.get("musik_verlauf", [])
    zuletzt = {name: n for n, name in enumerate(verlauf)}
    name = min(PASST[stil], key=lambda x: zuletzt.get(x, -1))
    zustand["musik_verlauf"] = (verlauf + [name])[-12:]
    return name


def schlag(name):
    """Sekunden je Schlag im Reel, danach richten sich die Bildwechsel."""
    return STUECKE[name][4]


def holen(name):
    """(Datei, Beginn): lädt den Titel, notfalls das Ersatzstück aus dem Repo."""
    nummer, ab = STUECKE[name][0], STUECKE[name][3]
    try:
        import requests
        r = requests.get(f"https://assets.mixkit.co/music/{nummer}/{nummer}.mp3", timeout=60)
        r.raise_for_status()
        if len(r.content) < 500000:
            raise ValueError("Datei unvollständig")
        datei = Path(tempfile.gettempdir()) / f"musik-{nummer}.mp3"
        datei.write_bytes(r.content)
        return datei, ab
    except Exception as fehler:
        print(f"Musik {name} nicht geladen, nehme das Ersatzstück: {type(fehler).__name__}")
        return ERSATZ, 0


def ffmpeg(name, dauer):
    """(Eingabe, Ausgabe) für ffmpeg: genau ab der starken Stelle, gleich laut wie die anderen, am Ende ausgeblendet."""
    datei, ab = holen(name)
    kette = (f"atrim=start={ab}:duration={dauer:.3f},asetpts=PTS-STARTPTS,loudnorm=I=-14:TP=-1.5:LRA=11,"
             f"afade=t=in:d=0.03,afade=t=out:st={dauer - 1.2:.3f}:d=1.2,aresample=48000,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,alimiter=limit=0.84:level=disabled")
    return ["-i", str(datei)], ["-af", kette, "-c:a", "aac", "-b:a", "192k"]
