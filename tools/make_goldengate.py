#!/usr/bin/env python3
"""Golden-Gate-inspiriertes Wallpaper (Dämmerung, Nebel, Brücke) – eigenes Rendering."""
import sys, math, random
from PIL import Image, ImageDraw, ImageFilter, ImageChops
W, H = 3456, 2168
S = 2                                   # Supersampling
w, h = W * S, H * S
out = sys.argv[1]
dark = len(sys.argv) > 2 and sys.argv[2] == 'dark'

def lerp(a, b, t): return tuple(int(x + (y - x) * t) for x, y in zip(a, b))
def grad(stops, t):
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        if t <= t1: return lerp(c0, c1, (t - t0) / (t1 - t0) if t1 > t0 else 0)
    return stops[-1][1]

horizon = int(h * 0.64)
sky = ([(0, (12, 18, 48)), (0.45, (52, 48, 110)), (0.75, (196, 92, 104)), (0.92, (246, 156, 92)), (1, (255, 196, 128))]
       if not dark else
       [(0, (6, 8, 22)), (0.5, (22, 24, 60)), (0.85, (90, 50, 90)), (1, (170, 90, 80))])
sea = [(0, (70, 50, 80)), (0.15, (30, 34, 66)), (1, (8, 12, 28))] if not dark else [(0, (40, 28, 50)), (1, (4, 6, 14))]

img = Image.new('RGB', (w, h))
d = ImageDraw.Draw(img)
for y in range(h):
    c = grad(sky, y / horizon) if y < horizon else grad(sea, (y - horizon) / (h - horizon))
    d.line([(0, y), (w, y)], fill=c)

# Sonne mit Glühen
sun = Image.new('L', (w, h), 0); sd = ImageDraw.Draw(sun)
sx, sy, sr = int(w * 0.62), horizon - int(h * 0.13), int(h * 0.05)
sd.ellipse([sx - sr * 5, sy - sr * 5, sx + sr * 5, sy + sr * 5], fill=60)
sun = sun.filter(ImageFilter.GaussianBlur(sr * 2.2))
sd = ImageDraw.Draw(sun); sd.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=235)
sun = sun.filter(ImageFilter.GaussianBlur(sr * 0.08))
img = Image.composite(Image.new('RGB', (w, h), (255, 214, 160)), img, sun)
d = ImageDraw.Draw(img)

# Hügel (Marin Headlands) im Hintergrund
def hills(base, amp, col, seed, rough):
    random.seed(seed); pts = [(0, h)]
    ph = [random.uniform(0, 6.28) for _ in range(4)]
    for x in range(0, w + 40, 40):
        t = x / w
        y = base - amp * (0.55 * math.sin(t * 3.1 + ph[0]) + 0.3 * math.sin(t * 7.3 + ph[1])
                          + 0.15 * math.sin(t * 17 + ph[2]) * rough + 0.6)
        pts.append((x, y))
    pts.append((w, h)); d.polygon(pts, fill=col)
hills(horizon + 10, h * 0.09, lerp((70, 50, 90), (20, 20, 40), 0.3 if not dark else 0.8), 3, 1)
hills(horizon + 30, h * 0.05, lerp((40, 30, 64), (10, 10, 24), 0.2 if not dark else 0.8), 7, 1.5)

# Brücke
col = (28, 16, 26) if dark else (52, 20, 26)      # dunkles International Orange im Gegenlicht
deck_y = horizon + int(h * 0.02)
tA, tB = int(w * 0.30), int(w * 0.78)              # Turm-x
top = int(h * 0.20)
tw = int(w * 0.016)

def tower(cx):
    leg = int(tw * 0.38)
    for sgn in (-1, 1):
        x0 = cx + sgn * tw // 2
        d.polygon([(x0 - leg // 2, top), (x0 + leg // 2, top),
                   (x0 + leg // 2 + sgn * 6 * S, h * 0.80), (x0 - leg // 2 + sgn * 6 * S, h * 0.80)], fill=col)
    # Art-Deco-Querriegel, nach unten größer werdende Felder
    ys = [top + int((deck_y - top) * f) for f in (0.0, 0.17, 0.36, 0.58)]
    for y in ys:
        d.rectangle([cx - tw // 2, y, cx + tw // 2, y + int(h * 0.012)], fill=col)
    d.rectangle([cx - tw // 2 - 4 * S, top - int(h * 0.01), cx + tw // 2 + 4 * S, top], fill=col)
    d.rectangle([cx - tw // 2, deck_y - int(h * 0.06), cx + tw // 2, deck_y], fill=col)

def cable(x0, y0, x1, y1, sag, steps=300):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        pts.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t + sag * 4 * t * (1 - t)))
    return pts

cab_top = top + int(h * 0.005)
spans = [cable(-w * 0.10, deck_y - h * 0.02, tA, cab_top, -h * 0.02 + h * 0.06),
         cable(tA, cab_top, tB, cab_top, (deck_y - cab_top) * 0.92),
         cable(tB, cab_top, w * 1.12, deck_y - h * 0.01, h * 0.05)]
# Hänger
for sp in spans:
    for i, (x, y) in enumerate(sp):
        if i % 6 == 0 and y < deck_y - 4 * S:
            d.line([(x, y), (x, deck_y)], fill=col, width=max(1, S))
for sp in spans:
    d.line(sp, fill=col, width=int(5 * S))
tower(tA); tower(tB)
# Fahrbahn mit Fachwerk
d.rectangle([0, deck_y, w, deck_y + int(h * 0.016)], fill=col)
truss_y2 = deck_y + int(h * 0.016)
for x in range(0, w, int(18 * S)):
    d.line([(x, deck_y), (x + 9 * S, truss_y2)], fill=lerp(col, (0, 0, 0), 0.3), width=S)
# Lichter auf der Brücke
for x in range(int(12 * S), w, int(46 * S)):
    d.ellipse([x - 2 * S, deck_y - 2 * S, x + 2 * S, deck_y + 2 * S], fill=(255, 205, 140))
for cx in (tA, tB):
    d.ellipse([cx - 5 * S, top - int(h * 0.02) - 5 * S, cx + 5 * S, top - int(h * 0.02) + 5 * S], fill=(255, 70, 60))

# Nebelbänke
fog = Image.new('L', (w, h), 0); fd = ImageDraw.Draw(fog)
random.seed(11)
for _ in range(70):
    x = random.uniform(-0.1, 1.1) * w; y = deck_y + random.uniform(-0.02, 0.07) * h
    rx = random.uniform(0.06, 0.18) * w; ry = random.uniform(0.012, 0.035) * h
    fd.ellipse([x - rx, y - ry, x + rx, y + ry], fill=random.randint(40, 110))
fog = fog.filter(ImageFilter.GaussianBlur(h * 0.02))
fogc = (230, 200, 210) if not dark else (110, 100, 130)
img = Image.composite(Image.new('RGB', (w, h), fogc), img, fog.point(lambda v: int(v * (0.75 if not dark else 0.5))))

# Wasser-Reflexion der Sonne
refl = Image.new('L', (w, h), 0); rd = ImageDraw.Draw(refl)
random.seed(5)
for i in range(260):
    y = horizon + int(h * 0.06) + int((h - horizon) * (i / 260) ** 1.4 * 0.9)
    half = int(sr * (0.6 + 2.5 * i / 260) * random.uniform(0.4, 1.2))
    rd.line([(sx - half, y), (sx + half, y)], fill=random.randint(40, 150), width=S)
refl = refl.filter(ImageFilter.GaussianBlur(S * 1.2))
img = Image.composite(Image.new('RGB', (w, h), (255, 190, 140)), img, refl)

# Vignette
vig = Image.new('L', (w // 8, h // 8), 0); vd = ImageDraw.Draw(vig)
vd.ellipse([-w // 40, -h // 30, w // 8 + w // 40, h // 8 + h // 30], fill=255)
vig = vig.filter(ImageFilter.GaussianBlur(w // 80)).resize((w, h))
img = Image.composite(img, Image.new('RGB', (w, h), (0, 0, 0)), vig.point(lambda v: 90 + v * 165 // 255))

img = img.resize((W, H), Image.LANCZOS)
noise = Image.effect_noise((W, H), 8).convert('RGB')
img = Image.blend(img, noise, 0.018)
img.save(out, quality=94)
