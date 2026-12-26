"""Erzeugt die drei Musikstücke der Reels (selbst gemacht, lizenzfrei): python reel/musik.py
96 BPM, 26 Schläge, betonte Schläge liegen auf den Szenenwechseln."""
import subprocess
from pathlib import Path
import numpy as np

R, B, N = 48000, .625, 26
n = int(N * B * R)


def tt(d): return np.arange(int(d * R)) / R
def ton(k): return 440 * 2 ** ((k - 69) / 12)
def saw(f, d, ph=0): return sum(np.sin(2 * np.pi * f * k * tt(d) + ph * k) / k for k in range(1, 16))
def hoch(x, f): return x - tief(x, f)


def tief(x, f):
    q = np.fft.rfftfreq(len(x), 1 / R)
    return np.fft.irfft(np.fft.rfft(x) / (1 + (q / f) ** 4), len(x))


def stueck(nr, akkorde, folge, muster, zupf, dicht):
    rng = np.random.default_rng(nr)
    schlag, flaeche = np.zeros((2, n)), np.zeros((2, n))

    def add(z, t, x, v, pan=0.):
        i = int(t * R)
        x = x[:max(0, n - i)]
        z[0, i:i + len(x)] += v * x * (1 - pan)
        z[1, i:i + len(x)] += v * x * (1 + pan)
    t = tt(.6)
    kick = np.sin(2 * np.pi * (42 * t + 6 * (1 - np.exp(-t * 28)))) * np.exp(-t * 6) + .2 * np.exp(-t * 250)
    t = tt(2.6)
    boom = np.sin(2 * np.pi * (34 * t + 9 * (1 - np.exp(-t * 9)))) * np.exp(-t * 1.7)
    boom += .12 * tief(rng.standard_normal(len(t)), 900) * np.exp(-t * 4)
    t = tt(.3)
    snap = hoch(rng.standard_normal(len(t)), 1500) * np.exp(-t * 24) + .5 * np.sin(2 * np.pi * 190 * t) * np.exp(-t * 28)
    t = tt(.07)
    hat = hoch(rng.standard_normal(len(t)), 8000) * np.exp(-t * 60)
    for i, s in enumerate((0, 4, 8, 12, 16, 20, 24)):
        bass, ak = akkorde[folge[i]]
        d = (4 if s < 24 else 2) * B + .3
        e = np.minimum(1, tt(d) / .25) * np.minimum(1, (d - tt(d)) / .3)
        for j, k in enumerate(ak):
            for z, pan in ((.996, -.6), (1.004, .6)):
                add(flaeche, s * B, tief(saw(ton(k) * z, d, j), 500 if s < 4 else 900) * e, .022, pan)
        add(flaeche, s * B, (np.sin(2 * np.pi * ton(bass) * tt(d)) + .25 * np.sin(4 * np.pi * ton(bass) * tt(d))) * e, .20)
        if 4 <= s < 24:
            for h in range(16):
                if (h * 5) % 8 >= dicht:
                    continue
                x = tief(saw(ton(ak[(h * muster) % 4] + 12), .35), zupf) * np.exp(-tt(.35) * 11)
                for echo, v in ((0, 1), (.75, .35), (1.5, .15)):
                    add(flaeche, (s + h / 4 + echo) * B, x, .040 * v, .5 * (-1) ** h)
    for s, l, f, v in ((0, 4, 5000, .10), (14, 2, 7000, .09), (18, 2, 7000, .09)):
        x = rng.standard_normal(int(l * B * R))
        add(schlag, s * B, hoch(tief(x, f), 800) * np.linspace(0, 1, len(x)) ** 2.5, v)
    for s, v in ((0, .55), (4, .8), (16, .7), (20, .8)):
        add(schlag, s * B, boom, v)
    for b in range(4, 20):
        if b % 4 == 0:
            add(schlag, b * B, kick, .75)
        if b % 4 == 2:
            add(schlag, b * B, snap, .20)
            add(schlag, (b + .75) * B, kick, .5)
        for h in (0, .25, .5, .75):
            add(schlag, (b + h) * B, hat, .05 if h == .5 else .025, .3)
    for b in range(8, 16, 2):
        add(schlag, b * B, kick, .4)
    pump, T = np.ones(n), np.arange(n) / R
    for b in (4, 8, 12, 16, 20):
        i = int(b * B * R)
        pump[i:] *= 1 - .55 * np.exp(-(T[i:] - b * B) * 6)
    x = schlag + flaeche * pump
    hall = np.zeros_like(x)
    for d, v in ((.031, .25), (.047, .2), (.083, .15), (.131, .1)):
        k = int(d * R)
        hall[0, k:] += x[1, :-k] * v
        hall[1, k:] += x[0, :-k] * v
    x = np.tanh((x + .6 * hoch(hall[0], 300)) * 1.35)
    f = int(1.4 * R)
    x[:, -f:] *= np.linspace(1, 0, f) ** 1.5
    x *= .8 / abs(x).max()
    ziel = Path(__file__).parent / f"musik-{nr}.m4a"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f64le", "-ar", str(R), "-ac", "2", "-i", "-", "-c:a", "aac",
                    "-b:a", "192k", str(ziel)], input=x.T.astype("<f8").tobytes(), check=True)


if __name__ == "__main__":
    stueck(1, [(38, (57, 62, 65, 69)), (34, (58, 62, 65, 70)), (41, (57, 60, 65, 69)), (36, (55, 60, 64, 67))],
           (0, 1, 2, 3, 0, 1, 0), 3, 2600, 8)      # d-Moll
    stueck(2, [(33, (57, 60, 64, 69)), (41, (57, 60, 65, 69)), (36, (55, 60, 64, 67)), (43, (55, 59, 62, 67))],
           (0, 1, 2, 3, 0, 3, 0), 1, 1800, 5)      # a-Moll, luftiger
    stueck(3, [(40, (59, 64, 67, 71)), (36, (55, 60, 64, 67)), (43, (55, 59, 62, 67)), (38, (57, 62, 66, 69))],
           (0, 0, 1, 2, 3, 1, 0), 5, 3400, 6)      # e-Moll, heller
