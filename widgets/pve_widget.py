#!/usr/bin/env python3
"""Proxmox VE desktop widgets – macOS style (frosted glass, continuous corners).

Cards: Server · Speicher (small) · Ressourcen (medium)
Data:  one read-only API call  GET /api2/json/cluster/resources

Config: ~/.config/pve-widget/config.ini
Usage:  pve_widget.py                  desktop widget
        pve_widget.py --test           print status to terminal
        pve_widget.py --preview a.png  render demo data on the current wallpaper
"""
import configparser
import math
import os
import subprocess
import sys
import threading
import time

import cairo
import gi
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402

CONFIG_PATH = os.environ.get("PVE_WIDGET_CONFIG", os.path.expanduser("~/.config/pve-widget/config.ini"))

# ----------------------------------------------------------------------------- layout
S = 170            # small widget edge (macOS: 170pt)
GAP = 16
M = 2 * S + GAP    # medium width
R = 22             # corner radius (continuous, extends 1.53*R)
PAD = 16
SH = 28            # margin around the stack for shadows
FONT, FONT_D = "Inter", "Inter Display"

def _hex(h, a=1.0):
    return (int(h[1:3], 16) / 255, int(h[3:5], 16) / 255, int(h[5:7], 16) / 255, a)


# Apple Human Interface Guidelines – system colours & label colours per appearance
THEMES = {
    "dark": {
        "blue": _hex("#0A84FF"), "green": _hex("#30D158"), "orange": _hex("#FF9F0A"),
        "red": _hex("#FF453A"), "purple": _hex("#BF5AF2"), "cyan": _hex("#64D2FF"),
        "teal": _hex("#40CBE0"), "indigo": _hex("#5E5CE6"), "gray": _hex("#8E8E93"),
        "label": _hex("#FFFFFF"), "label2": _hex("#EBEBF5", 0.60), "label3": _hex("#EBEBF5", 0.30),
        "fill": _hex("#787880", 0.36), "material": _hex("#1C1C1E"), "rim": (1, 1, 1, 0.10),
        "ring_track": 0.28, "saturate": 1.25,
    },
    "light": {
        "blue": _hex("#007AFF"), "green": _hex("#34C759"), "orange": _hex("#FF9500"),
        "red": _hex("#FF3B30"), "purple": _hex("#AF52DE"), "cyan": _hex("#32ADE6"),
        "teal": _hex("#30B0C7"), "indigo": _hex("#5856D6"), "gray": _hex("#8E8E93"),
        "label": _hex("#000000"), "label2": _hex("#3C3C43", 0.60), "label3": _hex("#3C3C43", 0.30),
        "fill": _hex("#787880", 0.20), "material": _hex("#F6F6F6"), "rim": (1, 1, 1, 0.50),
        "ring_track": 0.20, "saturate": 1.25,
    },
}
T = THEMES["dark"]


def set_theme(name):
    global T
    T = THEMES.get(name, THEMES["dark"])


# ----------------------------------------------------------------------------- config
def load_config():
    cp = configparser.ConfigParser()
    if not cp.read(CONFIG_PATH):
        sys.exit(f"Config fehlt: {CONFIG_PATH}")
    p = cp["proxmox"]
    w = cp["widget"] if cp.has_section("widget") else {}
    cfg = {
        "url": p.get("url").rstrip("/"),
        "token_id": p.get("token_id"),
        "token_secret": p.get("token_secret"),
        "verify_ssl": p.get("verify_ssl", "false"),
        "interval": int(w.get("interval", 10)),
        "x": int(w.get("x", -24)),
        "y": int(w.get("y", 36)),
        "theme": w.get("theme", "dark"),
        "glass": float(w.get("glass", 0.72)),
    }
    v = cfg["verify_ssl"].lower()
    if v in ("false", "0", "no"):
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        cfg["verify_ssl"] = False
    elif v in ("true", "1", "yes"):
        cfg["verify_ssl"] = True
    return cfg


# ----------------------------------------------------------------------------- data
def fetch(cfg):
    import requests
    r = requests.get(
        f"{cfg['url']}/api2/json/cluster/resources",
        headers={"Authorization": f"PVEAPIToken={cfg['token_id']}={cfg['token_secret']}"},
        verify=cfg["verify_ssl"], timeout=8)
    r.raise_for_status()
    d = parse(r.json()["data"])
    if d["nodes"] and not any(n.get("maxcpu") for n in d["nodes"]):
        raise PermissionError("Keine Rechte")   # token lacks Sys.Audit -> no metrics
    return d


def parse(res):
    nodes = sorted((x for x in res if x["type"] == "node"), key=lambda x: x["node"])
    seen, storage = set(), []
    for s in sorted((x for x in res if x["type"] == "storage"), key=lambda x: -(x.get("maxdisk") or 0)):
        key = s["storage"] if s.get("shared") else (s["node"], s["storage"])
        if key in seen or not s.get("maxdisk") or s.get("status") not in (None, "available"):
            continue
        seen.add(key)
        storage.append(s)
    return {"nodes": nodes, "storage": storage}


DEMO = parse([
    {"type": "node", "node": "pve", "status": "online", "cpu": 0.23, "maxcpu": 16, "mem": 20e9,
     "maxmem": 64e9, "disk": 30e9, "maxdisk": 100e9, "uptime": 400000},
    {"type": "storage", "storage": "local-lvm", "node": "pve", "disk": 80e9, "maxdisk": 100e9, "status": "available"},
    {"type": "storage", "storage": "local", "node": "pve", "disk": 12e9, "maxdisk": 60e9, "status": "available"},
    {"type": "storage", "storage": "nas", "node": "pve", "disk": 2e12, "maxdisk": 2.1e12, "shared": 1, "status": "available"},
])


def human(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if n < 1000:
            return f"{n:.0f} {unit}" if n >= 100 or unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} EB"


def uptime(sec):
    sec = int(sec or 0)
    d, h, m = sec // 86400, sec % 86400 // 3600, sec % 3600 // 60
    return f"{d}T {h}h" if d else f"{h}h {m}m"


def frac(a, b):
    return max(0.0, min(1.0, (a or 0) / b)) if b else 0.0


# ----------------------------------------------------------------------------- wallpaper backdrop (frosted glass)
def current_wallpaper():
    try:
        out = subprocess.run(["xfconf-query", "-c", "xfce4-desktop", "-l", "-v"],
                             capture_output=True, text=True, timeout=3).stdout
    except Exception:
        return None
    for line in out.splitlines():
        k, _, v = line.partition(" ")
        v = v.strip()
        if k.endswith("/workspace0/last-image") and os.path.isfile(v):
            return v
    return None


def pil_to_surface(img, scale):
    img = img.convert("RGBA")
    buf = bytearray(img.tobytes("raw", "BGRA"))
    tmp = cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, img.width, img.height, img.width * 4)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, img.width, img.height)   # own copy of the pixels
    cr = cairo.Context(surf); cr.set_source_surface(tmp, 0, 0); cr.paint()
    del cr, tmp
    surf.set_device_scale(scale, scale)
    return surf


def make_backdrop(path, sw, sh, scale):
    """Return (sharp, frosted) cairo surfaces of the wallpaper as xfdesktop draws it (zoom/fill)."""
    from PIL import Image, ImageEnhance, ImageFilter
    W, H = int(sw * scale), int(sh * scale)
    img = Image.open(path).convert("RGB")
    k = max(W / img.width, H / img.height)
    img = img.resize((math.ceil(img.width * k), math.ceil(img.height * k)), Image.LANCZOS)
    l, t = (img.width - W) // 2, (img.height - H) // 2
    img = img.crop((l, t, l + W, t + H))
    small = img.resize((W // 6, H // 6), Image.BILINEAR).filter(ImageFilter.GaussianBlur(9))
    small = ImageEnhance.Color(small).enhance(T["saturate"])
    frost = small.resize((W, H), Image.BICUBIC)
    return pil_to_surface(img, scale), pil_to_surface(frost, scale)


# ----------------------------------------------------------------------------- primitives
# Apple continuous-corner curve (reverse-engineered UIBezierPath, per corner, in units of r).
# (a, b): a = distance back along the incoming edge, b = distance along the outgoing edge.
_CORNER = [
    ("L", (1.52866483, 0.0)),
    ("C", (1.08849323, 0.0), (0.86840689, 0.0), (0.66993427, 0.06549600)),
    ("L", (0.63149399, 0.07491100)),
    ("C", (0.37282392, 0.16905899), (0.16905899, 0.37282392), (0.07491100, 0.63149399)),
    ("L", (0.06549600, 0.66993427)),
    ("C", (0.0, 0.86840689), (0.0, 1.08849323), (0.0, 1.52866483)),
]


def squircle(cr, x, y, w, h, r):
    """Rounded rect with Apple-style continuous corners."""
    r = min(r, w / 2 / 1.52866483, h / 2 / 1.52866483)
    corners = [((x + w, y), (1, 0), (0, 1)), ((x + w, y + h), (0, 1), (-1, 0)),
               ((x, y + h), (-1, 0), (0, -1)), ((x, y), (0, -1), (1, 0))]
    cr.new_sub_path()
    first = True
    for (cx, cy), din, dout in corners:
        def P(ab):
            a, b = ab
            return (cx - a * r * din[0] + b * r * dout[0], cy - a * r * din[1] + b * r * dout[1])
        for seg in _CORNER:
            if seg[0] == "L":
                (cr.move_to if first else cr.line_to)(*P(seg[1])); first = False
            else:
                cr.curve_to(*P(seg[1]), *P(seg[2]), *P(seg[3]))
    cr.close_path()


class Painter:
    def __init__(self, cr, frost=None, origin=(0, 0), glass=0.72):
        self.cr, self.frost, self.origin, self.glass = cr, frost, origin, glass

    def rgba(self, c, a=None):
        a = (c[3] if len(c) == 4 else 1.0) if a is None else a
        self.cr.set_source_rgba(c[0], c[1], c[2], a)

    def rrect(self, x, y, w, h, r):
        cr = self.cr
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
        cr.close_path()

    def card(self, x, y, w, h):
        """Apple widget material: blurred backdrop + system-gray material layer + hairline rim."""
        cr = self.cr
        cr.save()
        squircle(cr, x, y, w, h, R)
        cr.clip()
        if self.frost is not None:
            cr.set_source_surface(self.frost, -self.origin[0], -self.origin[1])
            cr.get_source().set_extend(cairo.EXTEND_PAD)
            cr.paint()
            self.rgba(T["material"], self.glass)
        else:
            self.rgba(T["material"], 0.92)
        cr.paint()
        cr.restore()
        squircle(cr, x + 0.5, y + 0.5, w - 1, h - 1, R - 0.5)
        self.rgba(T["rim"]); cr.set_line_width(1); cr.stroke()

    def text(self, s, x, y, size=11, weight="Medium", color=None, family=FONT, align="l",
             width=None, tnum=False):
        cr = self.cr
        lay = PangoCairo.create_layout(cr)
        lay.set_font_description(Pango.FontDescription(f"{family} {weight} {size}px"))
        if tnum:
            lay.set_attributes(Pango.AttrList.from_string('0 -1 font-features "tnum=1"'))
        lay.set_text(s, -1)
        if width:
            lay.set_width(int(width * Pango.SCALE)); lay.set_ellipsize(Pango.EllipsizeMode.END)
        tw, th = lay.get_pixel_size()
        x -= tw if align == "r" else tw / 2 if align == "c" else 0
        self.rgba(color or T["label"])
        cr.move_to(x, y); PangoCairo.show_layout(cr, lay); cr.new_path()
        return tw, th

    def dot(self, x, y, r, color):
        self.rgba(color); self.cr.new_sub_path(); self.cr.arc(x, y, r, 0, 2 * math.pi); self.cr.fill()

    def bar(self, x, y, w, f, color, h=6):
        self.rrect(x, y, w, h, h / 2); self.rgba(T["fill"]); self.cr.fill()
        if f > 0:
            self.rrect(x, y, max(h, w * f), h, h / 2); self.rgba(color); self.cr.fill()

    def ring(self, cx, cy, r, f, color, lw=8):
        cr = self.cr
        cr.set_line_width(lw); cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.new_sub_path(); cr.arc(cx, cy, r, 0, 2 * math.pi)
        self.rgba(color, T["ring_track"]); cr.stroke()
        if f > 0.005:
            cr.new_sub_path(); cr.arc(cx, cy, r, -math.pi / 2, -math.pi / 2 + 2 * math.pi * f)
            self.rgba(color); cr.stroke()
        cr.set_line_cap(cairo.LINE_CAP_BUTT)



# ----------------------------------------------------------------------------- line icons (SF-Symbols-ish)
def _stroke(p, col, lw):
    cr = p.cr
    p.rgba(col); cr.set_line_width(lw)
    cr.set_line_join(cairo.LINE_JOIN_ROUND); cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.stroke()
    cr.set_line_cap(cairo.LINE_CAP_BUTT)


def ic_server(p, x, y, s, col):
    lw = s * 0.11
    for i in range(2):
        yy = y + s * (0.08 + i * 0.48)
        p.rrect(x + lw / 2, yy, s - lw, s * 0.38, s * 0.1); _stroke(p, col, lw)
        p.dot(x + s * 0.25, yy + s * 0.19, s * 0.065, col)


def ic_cpu(p, x, y, s, col):
    lw = s * 0.09
    p.rrect(x + s * .2, y + s * .2, s * .6, s * .6, s * .1); _stroke(p, col, lw)
    p.rrect(x + s * .37, y + s * .37, s * .26, s * .26, s * .04); p.rgba(col); p.cr.fill()
    for k in (0.37, 0.63):
        for (a, b, c2, d) in ((k, .03, k, .17), (k, .83, k, .97), (.03, k, .17, k), (.83, k, .97, k)):
            p.cr.move_to(x + s * a, y + s * b); p.cr.line_to(x + s * c2, y + s * d)
    _stroke(p, col, lw)


def ic_memory(p, x, y, s, col):
    lw = s * 0.09
    p.rrect(x + s * .04, y + s * .24, s * .92, s * .42, s * .07); _stroke(p, col, lw)
    for i in range(3):
        p.rrect(x + s * (.18 + i * .24), y + s * .35, s * .16, s * .2, s * .03); p.rgba(col); p.cr.fill()
    for i in range(5):
        xx = x + s * (.16 + i * .17)
        p.cr.move_to(xx, y + s * .68); p.cr.line_to(xx, y + s * .8)
    _stroke(p, col, lw)


def ic_disk(p, x, y, s, col):
    lw = s * 0.09
    cx, rx, ry = x + s / 2, s * .4, s * .13
    cr = p.cr

    def ell(cy, half=False):
        cr.save(); cr.translate(cx, cy); cr.scale(rx, ry)
        cr.new_sub_path(); cr.arc(0, 0, 1, 0, math.pi if half else 2 * math.pi)
        cr.restore()
    ell(y + s * .2); _stroke(p, col, lw)
    ell(y + s * .5, True); _stroke(p, col, lw)
    ell(y + s * .8, True); _stroke(p, col, lw)
    cr.move_to(cx - rx, y + s * .2); cr.line_to(cx - rx, y + s * .8)
    cr.move_to(cx + rx, y + s * .2); cr.line_to(cx + rx, y + s * .8)
    _stroke(p, col, lw)


def ic_clock(p, x, y, s, col):
    lw = s * 0.11
    p.cr.new_sub_path(); p.cr.arc(x + s / 2, y + s / 2, s * .42, 0, 2 * math.pi); _stroke(p, col, lw)
    p.cr.move_to(x + s / 2, y + s * .26); p.cr.line_to(x + s / 2, y + s / 2); p.cr.line_to(x + s * .67, y + s * .6)
    _stroke(p, col, lw)


def ic_offline(p, x, y, s, col):
    lw = s * 0.09
    for r in (.44, .29):
        p.cr.new_sub_path(); p.cr.arc(x + s / 2, y + s * .8, s * r, -math.pi * .8, -math.pi * .2)
        _stroke(p, col, lw)
    p.dot(x + s / 2, y + s * .78, s * .07, col)
    p.cr.move_to(x + s * .14, y + s * .14); p.cr.line_to(x + s * .86, y + s * .86); _stroke(p, col, lw)


ICONS = {"server": ic_server, "cpu": ic_cpu, "memory": ic_memory, "disk": ic_disk,
         "clock": ic_clock, "offline": ic_offline}


# ----------------------------------------------------------------------------- cards
def level(f, base):
    return T["red"] if f >= .9 else T["orange"] if f >= .75 else base


def header(p, x, y, icon, title, color):
    """Apple-style widget header: small tinted symbol + tinted title (like Calendar/Reminders)."""
    ICONS[icon](p, x + PAD, y + PAD + 1, 14, color)
    p.text(title, x + PAD + 20, y + PAD - 1, 13, "SemiBold", color)


def card_server(p, x, y, data, err):
    p.card(x, y, S, S)
    nodes = data["nodes"] if data else []
    online = [n for n in nodes if n.get("status") == "online"]
    ok = bool(nodes) and not err and len(online) == len(nodes)
    title = "Proxmox" if err or not nodes else nodes[0]["node"] if len(nodes) == 1 else "Cluster"
    header(p, x, y, "server", "Proxmox", T["orange"])
    col = T["green"] if ok else T["red"]
    p.dot(x + S - PAD - 4, y + PAD + 8, 4, col)

    p.text(title, x + PAD, y + 44, 20, "SemiBold", width=S - 2 * PAD)
    if err or not nodes:
        p.text("Token ohne Rechte" if err == "Keine Rechte" else "Keine Verbindung",
               x + PAD, y + 70, 12, "Medium", T["label2"])
        ICONS["offline"](p, x + PAD, y + S - PAD - 30, 30, T["label3"])
        return
    cores = sum(n.get("maxcpu", 0) for n in online)
    st = f"{len(online)}/{len(nodes)} online" if len(nodes) > 1 else ("Online" if ok else "Offline")
    p.text(f"{st} · {cores} Kerne", x + PAD, y + 70, 12, "Medium", T["label2"])
    up = max((n.get("uptime", 0) for n in online), default=0)
    p.text("Laufzeit", x + PAD, y + S - PAD - 50, 12, "Medium", T["label2"])
    p.text(uptime(up), x + PAD - 1, y + S - PAD - 35, 30, "SemiBold", family=FONT_D, tnum=True)


def card_storage(p, x, y, data, err):
    p.card(x, y, S, S)
    header(p, x, y, "disk", "Speicher", T["cyan"])
    items = (data["storage"] if data else [])[:3]
    if err or not items:
        p.text("Keine Daten", x + PAD, y + 44, 12, "Medium", T["label2"])
        return
    top = y + 50
    step = (S - PAD - top + y) / 3
    for i, s in enumerate(items):
        yy = top + i * step
        f = frac(s.get("disk"), s["maxdisk"])
        p.text(s["storage"], x + PAD, yy, 12, "Medium", width=S - 2 * PAD - 38)
        p.text(f"{f*100:.0f}%", x + S - PAD, yy, 12, "Medium", T["label2"], align="r", tnum=True)
        p.bar(x + PAD, yy + 19, S - 2 * PAD, f, level(f, T["cyan"]))


def card_resources(p, x, y, data, err):
    p.card(x, y, M, S)
    nodes = [n for n in (data["nodes"] if data else []) if n.get("status") == "online"]
    cores = sum(n.get("maxcpu", 0) for n in nodes)
    cpu = sum(n.get("cpu", 0) * n.get("maxcpu", 0) for n in nodes) / cores if cores else 0
    mem, maxmem = sum(n.get("mem", 0) for n in nodes), sum(n.get("maxmem", 0) for n in nodes)
    dsk, maxdsk = sum(n.get("disk", 0) for n in nodes), sum(n.get("maxdisk", 0) for n in nodes)
    rings = [("CPU", cpu, "cpu", T["blue"], f"{cores} Kerne"),
             ("RAM", frac(mem, maxmem), "memory", T["indigo"], f"{human(mem)}"),
             ("Disk", frac(dsk, maxdsk), "disk", T["teal"], f"{human(dsk)}")]
    cw = (M - 2 * PAD) / 3
    for i, (name, f, icon, col, sub) in enumerate(rings):
        cx, cy = x + PAD + cw * i + cw / 2, y + 66
        col = T["gray"] if err or not nodes else level(f, col)
        p.ring(cx, cy, 36, 0 if err else f, col)
        ICONS[icon](p, cx - 10, cy - 22, 20, col)
        p.text("—" if err or not nodes else f"{f*100:.0f}%", cx, cy + 2, 15, "SemiBold", align="c", tnum=True)
        p.text(name, cx, y + S - PAD - 34, 13, "SemiBold", align="c")
        p.text("" if err or not nodes else sub, cx, y + S - PAD - 16, 11, "Medium", T["label2"], align="c")


# ----------------------------------------------------------------------------- composition
def card_rects(data, cfg):
    x0, y0 = SH, SH
    return [("server", x0, y0, S, S), ("storage", x0 + S + GAP, y0, S, S),
            ("res", x0, y0 + S + GAP, M, S)]


def layout_size(data, cfg):
    _, _, y, _, h = card_rects(data, cfg)[-1]
    return M + 2 * SH, y + h + SH


def shadow_surface(rects, w, h, scale):
    from PIL import Image, ImageFilter
    W, H = int(w * scale), int(h * scale)
    surf = cairo.ImageSurface(cairo.FORMAT_A8, W, H)
    cr = cairo.Context(surf); cr.scale(scale, scale)
    for _, x, y, cw, ch in rects:
        squircle(cr, x + 2, y + 8, cw - 4, ch - 4, R)
    cr.set_source_rgba(0, 0, 0, 1); cr.fill()
    surf.flush()
    img = Image.frombuffer("L", (surf.get_stride(), H), bytes(surf.get_data()), "raw", "L", 0, 1).crop((0, 0, W, H))
    img = img.filter(ImageFilter.GaussianBlur(14 * scale)).point(lambda v: int(v * 0.22))
    black = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    black.putalpha(img)
    return pil_to_surface(black, scale)


def paint(cr, data, err, cfg, frost=None, origin=(0, 0), shadow=None):
    if shadow is not None:
        cr.set_source_surface(shadow, 0, 0); cr.paint()
    p = Painter(cr, frost, origin, cfg.get("glass", 0.72))
    for kind, x, y, w, h in card_rects(data, cfg):
        if kind == "server":
            card_server(p, x, y, data, err)
        elif kind == "storage":
            card_storage(p, x, y, data, err)
        else:
            card_resources(p, x, y, data, err)


# ----------------------------------------------------------------------------- modes
def preview(path, cfg, err=None, screen=(1728, 1084), scale=2):
    data = None if err else DEMO
    w, h = layout_size(data, cfg)
    ox, oy = screen[0] - w - 24 + SH, 36 - SH
    wp = current_wallpaper()
    sharp, frost = make_backdrop(wp, *screen, scale) if wp else (None, None)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(w * scale), int(h * scale))
    surf.set_device_scale(scale, scale)
    cr = cairo.Context(surf)
    if sharp:
        cr.set_source_surface(sharp, -ox, -oy); cr.get_source().set_extend(cairo.EXTEND_PAD); cr.paint()
    paint(cr, data, err, cfg, frost, (ox, oy), shadow_surface(card_rects(data, cfg), w, h, scale))
    surf.write_to_png(path)


def test_mode(cfg):
    d = fetch(cfg)
    for n in d["nodes"]:
        print(f"[{n['status']:7}] {n['node']:12} CPU {n.get('cpu', 0)*100:5.1f}%  "
              f"RAM {human(n.get('mem'))}/{human(n.get('maxmem'))}  up {uptime(n.get('uptime'))}")
    for s in d["storage"]:
        print(f"{s['storage']:15} {human(s.get('disk'))}/{human(s.get('maxdisk'))}")


def run_widget(cfg):
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    class Widget(Gtk.Window):
        def __init__(self):
            super().__init__(title="Proxmox Widget")
            self.data, self.err = None, None
            self.frost, self.shadow, self.wp_key, self.shadow_key = None, None, None, None
            self.pos = (0, 0)
            self.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
            self.set_decorated(False)
            self.set_skip_taskbar_hint(True)
            self.set_skip_pager_hint(True)
            self.set_keep_below(True)
            self.set_accept_focus(False)
            self.stick()
            self.set_app_paintable(True)
            vis = self.get_screen().get_rgba_visual()
            if vis:
                self.set_visual(vis)
            self.area = Gtk.DrawingArea()
            self.area.connect("draw", self.on_draw)
            self.add(self.area)
            self.connect("destroy", Gtk.main_quit)
            self.relayout()
            self.show_all()
            self.refresh()
            GLib.timeout_add_seconds(cfg["interval"], self.refresh)
            scr = Gdk.Screen.get_default()  # Live-Resize: sofort neu positionieren
            for sig in ("size-changed", "monitors-changed"):
                scr.connect(sig, lambda *_: GLib.timeout_add(250, lambda: (self.update_backdrop(), self.relayout()) and False))

        def monitor(self):
            d = self.get_display()
            return d.get_primary_monitor() or d.get_monitor(0)

        def update_backdrop(self):
            mon = self.monitor()
            g = mon.get_geometry()
            wp = current_wallpaper()
            key = (wp, os.path.getmtime(wp) if wp else 0, g.width, g.height, mon.get_scale_factor())
            if key != self.wp_key:
                self.wp_key = key
                try:
                    self.frost = make_backdrop(wp, g.width, g.height, mon.get_scale_factor())[1] if wp else None
                except Exception as e:
                    print("Wallpaper:", e, file=sys.stderr); self.frost = None
                self.area.queue_draw()

        def relayout(self):
            w, h = layout_size(self.data, cfg)
            mon = self.monitor()
            g, r = mon.get_geometry(), mon.get_workarea()
            x = cfg["x"] + SH if cfg["x"] >= 0 else r.x + r.width - w + cfg["x"] + SH
            y = cfg["y"] - SH if cfg["y"] >= 0 else r.y + r.height - h + cfg["y"] + SH
            self.pos = (x - g.x, y - g.y)
            key = (w, h, mon.get_scale_factor())
            if key != self.shadow_key:
                self.shadow_key = key
                self.shadow = shadow_surface(card_rects(self.data, cfg), w, h, mon.get_scale_factor())
            self.area.set_size_request(w, h)
            self.resize(w, h)
            self.move(x, y)

        def on_draw(self, _w, cr):
            cr.set_operator(cairo.OPERATOR_SOURCE); cr.set_source_rgba(0, 0, 0, 0); cr.paint()
            cr.set_operator(cairo.OPERATOR_OVER)
            paint(cr, self.data, self.err, cfg, self.frost, self.pos, self.shadow)

        def refresh(self):
            self.update_backdrop()
            threading.Thread(target=self._work, daemon=True).start()
            return True

        def _work(self):
            try:
                d, e = fetch(cfg), None
            except Exception as ex:
                d, e = None, str(ex)
            GLib.idle_add(self._apply, d, e)

        def _apply(self, d, e):
            self.data, self.err = d, e
            if e:
                print(time.strftime("%H:%M:%S"), "Fehler:", e, file=sys.stderr)
            self.relayout()
            self.area.queue_draw()
            return False

    Widget()
    Gtk.main()


if __name__ == "__main__":
    if "--preview" in sys.argv:
        out = sys.argv[sys.argv.index("--preview") + 1]
        cfg = {"theme": "light" if "--light" in sys.argv else "dark", "glass": 0.72}
        set_theme(cfg["theme"])
        preview(out, cfg, err="offline" if "--offline" in sys.argv else None)
    else:
        c = load_config()
        set_theme(c["theme"])
        test_mode(c) if "--test" in sys.argv else run_widget(c)
