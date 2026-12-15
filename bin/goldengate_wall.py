"""GoldenGateXFCE – Hell/Dunkel-Wallpaper.

Ein Wallpaper besteht aus einem hellen und einem dunklen Bild. Zwischen beiden wird stufenlos
überblendet: mix = 0 → hell, 100 → dunkel. Im Modus „auto“ folgt mix der Tageszeit,
im Modus „manual“ gilt der Wert aus der Steuerzentrale.

Konfiguration: ~/.config/goldengate/wallpaper.ini
    [wallpaper]
    light = /pfad/hell.jpg
    dark  = /pfad/dunkel.jpg
    mode  = auto | manual
    mix   = 0..100
"""
import base64
import configparser
import ctypes
import hashlib
import math
import os
import plistlib
import re
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "goldengate", "wallpaper.ini")
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "goldengate", "wallpaper")
STEP = 5  # Überblendung in 5-%-Schritten (21 Bilder im Cache)


# ----------------------------------------------------------------------------- Konfiguration
def load():
    cp = configparser.ConfigParser()
    cp.read(CONF)
    w = cp["wallpaper"] if cp.has_section("wallpaper") else {}
    light = os.path.expanduser(w.get("light", "")) or os.path.join(HERE, "wallpapers", "golden-gate.jpg")
    dark = os.path.expanduser(w.get("dark", "")) or os.path.join(HERE, "wallpapers", "golden-gate-night.jpg")
    try:
        mix = max(0, min(100, int(w.get("mix", "0"))))
    except ValueError:
        mix = 0
    return {"light": light, "dark": dark, "mode": w.get("mode", "auto"), "mix": mix}


def save(**kw):
    cp = configparser.ConfigParser()
    cp.read(CONF)
    if not cp.has_section("wallpaper"):
        cp.add_section("wallpaper")
    for k, v in kw.items():
        cp["wallpaper"][k] = str(v)
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    tmp = CONF + ".tmp"
    with open(tmp, "w") as f:
        cp.write(f)
    os.replace(tmp, CONF)


# ----------------------------------------------------------------------------- Tageszeit
def auto_mix(t=None):
    """Dunkelgrad nach Uhrzeit: 8–17 Uhr hell, 20–6 Uhr dunkel, dazwischen weich."""
    import time
    lt = time.localtime(t)
    h = lt.tm_hour + lt.tm_min / 60

    def smooth(a, b, x):  # 0→1 zwischen a und b, kosinusförmig
        x = min(1, max(0, (x - a) / (b - a)))
        return (1 - math.cos(math.pi * x)) / 2

    if h < 12:
        return round(100 * (1 - smooth(6, 8, h)))
    return round(100 * smooth(17, 20, h))


# ----------------------------------------------------------------------------- Rendering
def monitors(pos=False):
    """[(Name, Breite, Höhe)] bzw. mit pos=True [(Name, B, H, X, Y)] aller aktiven Ausgänge (physische Pixel)."""
    try:
        out = subprocess.run(["xrandr", "--current"], capture_output=True, text=True, timeout=5).stdout
        r = [(m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)))
             for m in re.finditer(r"^(\S+) connected (?:primary )?(\d+)x(\d+)\+(\d+)\+(\d+)", out, re.M)]
        return r if pos else [m[:3] for m in r]
    except (OSError, subprocess.TimeoutExpired):
        return []


def screen_size():
    """Größe, für die das Wallpaper gerendert wird: größter einzelner Monitor
    (xfdesktop zieht das Bild pro Monitor auf, nicht über den ganzen Bildschirmverbund)."""
    mons = monitors()
    if mons:
        _, w, h = max(mons, key=lambda m: m[1] * m[2])
        return w, h
    return 3840, 2160


def _key(cfg, size):
    st = [os.stat(p).st_mtime_ns for p in (cfg["light"], cfg["dark"])]
    return hashlib.sha1(repr((cfg["light"], cfg["dark"], st, size)).encode()).hexdigest()[:10]


def _fit(path, size):
    from PIL import Image
    W, H = size
    img = Image.open(path).convert("RGB")
    k = max(W / img.width, H / img.height)
    img = img.resize((math.ceil(img.width * k), math.ceil(img.height * k)), Image.LANCZOS)
    l, t = (img.width - W) // 2, (img.height - H) // 2
    return img.crop((l, t, l + W, t + H))


class WallPath(str):
    """Pfad des Monitorbildes; .span = Bild über alle Monitore (oder None bei nur einem Monitor)."""
    span = None


def render(cfg, mix, size=None):
    """Pfad eines Bildes mit Dunkelgrad *mix* (gerundet auf STEP), erzeugt bei Bedarf.

    Bei mehreren Monitoren wird zusätzlich ein Gesamtbild (je Monitor eine Kachel) erzeugt:
    Kann xfdesktop die Monitore nicht einzeln erkennen (z. B. xrdp ohne RandR 1.5 → „X11-1“),
    zieht es sonst ein 16:9-Bild über die ganze Breite auf – riesiger Puffer, schwarzer Hintergrund.
    """
    out = WallPath(_render_one(cfg, mix, size))
    mons = monitors(pos=True)
    if size is None and len(mons) > 1:
        out.span = _render_span(cfg, mix, out, mons)
    return out


def _render_span(cfg, mix, tile_path, mons):
    from PIL import Image
    W = max(m[3] + m[1] for m in mons)
    H = max(m[4] + m[2] for m in mons)
    lay = hashlib.sha1(repr(sorted(m[1:] for m in mons)).encode()).hexdigest()[:6]
    out = tile_path[:-len(".jpg")] + f"-span{lay}.jpg"
    if os.path.exists(out):
        return out
    tile = Image.open(tile_path)
    img = Image.new("RGB", (W, H))
    for _n, w, h, x, y in mons:
        t = tile if tile.size == (w, h) else _fit_img(tile, (w, h))
        img.paste(t, (x, y))
    tmp = out + ".tmp.jpg"
    img.save(tmp, quality=90)
    os.replace(tmp, out)
    return out


def _fit_img(img, size):
    from PIL import Image
    W, H = size
    k = max(W / img.width, H / img.height)
    img = img.resize((math.ceil(img.width * k), math.ceil(img.height * k)), Image.LANCZOS)
    l, t = (img.width - W) // 2, (img.height - H) // 2
    return img.crop((l, t, l + W, t + H))


def _render_one(cfg, mix, size=None):
    from PIL import Image
    size = size or screen_size()
    mix = int(round(mix / STEP) * STEP)
    key = _key(cfg, size)
    os.makedirs(CACHE, exist_ok=True)
    out = os.path.join(CACHE, f"{key}-{mix:03d}.jpg")
    if os.path.exists(out):
        return out
    _cleanup(key)
    base = {}
    for name in ("light", "dark"):
        p = os.path.join(CACHE, f"{key}-{name}.png")
        if not os.path.exists(p):
            _fit(cfg[name], size).save(p, compress_level=1)
        base[name] = Image.open(p)
    img = Image.blend(base["light"], base["dark"], mix / 100)
    tmp = out + ".tmp.jpg"
    img.save(tmp, quality=93)
    os.replace(tmp, out)
    return out


def _xfconf_bus():
    """Xfconf über D-Bus (kein Prozessstart pro Eigenschaft); None, wenn nicht verfügbar."""
    try:
        from gi.repository import Gio
        return Gio.DBusProxy.new_for_bus_sync(Gio.BusType.SESSION, Gio.DBusProxyFlags.NONE, None,
                                              "org.xfce.Xfconf", "/org/xfce/Xfconf", "org.xfce.Xfconf", None)
    except Exception:
        return None


_BUS = None


def _cleanup(key, keep=3):
    """Nur die zuletzt genutzten Sätze behalten (z. B. je RDP-Auflösung einen) – nie den aktuellen löschen."""
    sets = {}
    for f in os.listdir(CACHE):
        k = f.split("-", 1)[0]
        try:
            sets[k] = max(sets.get(k, 0), os.path.getmtime(os.path.join(CACHE, f)))
        except OSError:
            pass
    sets[key] = float("inf")
    old = sorted(sets, key=sets.get, reverse=True)[keep:]
    for f in os.listdir(CACHE):
        if f.split("-", 1)[0] in old:
            try:
                os.remove(os.path.join(CACHE, f))
            except OSError:
                pass


def apply(path):
    """Bild für alle Monitore und Arbeitsflächen in xfdesktop setzen (sichtbare Arbeitsfläche zuerst)."""
    global _BUS
    try:
        from gi.repository import GLib
        if _BUS is None:
            _BUS = _xfconf_bus()
        if _BUS is not None:
            props = _BUS.call_sync("GetAllProperties", GLib.Variant("(ss)", ("xfce4-desktop", "/backdrop")),
                                   0, 2000, None).unpack()[0]
            cur = _current_workspace()
            keys = {k for k in props if k.endswith("/last-image")}
            names = [m[0] for m in monitors()]
            span = getattr(path, "span", None)
            # auch Monitore ohne bisherigen Eintrag (z. B. neu per RDP hinzugekommen) versorgen
            for name in names + (["X11-1"] if span else []):
                for ws in range(_workspace_count()):
                    keys.add(f"/backdrop/screen0/monitor{name}/workspace{ws}/last-image")
            keys = sorted(keys, key=lambda k: (f"/workspace{cur}/" not in k, k))
            for k in keys:
                mon = k.split("/")[3][len("monitor"):]
                want = str(span) if span and mon not in names else str(path)  # Ersatzmonitor → Gesamtbild
                if props.get(k) != want:
                    _BUS.call_sync("SetProperty", GLib.Variant("(ssv)", ("xfce4-desktop", k, GLib.Variant("s", want))),
                                   0, 2000, None)
                style = k[:-len("last-image")] + "image-style"
                if props.get(style) != 5:
                    _BUS.call_sync("SetProperty", GLib.Variant("(ssv)", ("xfce4-desktop", style, GLib.Variant("i", 5))),
                                   0, 2000, None)
            return
    except Exception:
        _BUS = None
    props = subprocess.run(["xfconf-query", "-c", "xfce4-desktop", "-l"], capture_output=True, text=True).stdout
    for p in props.split():
        if p.endswith("/last-image"):
            subprocess.run(["xfconf-query", "-c", "xfce4-desktop", "-p", p, "-s", str(path)])
        elif p.endswith("/image-style"):
            subprocess.run(["xfconf-query", "-c", "xfce4-desktop", "-p", p, "-s", "5"])


def _workspace_count():
    try:
        out = subprocess.run(["xfconf-query", "-c", "xfwm4", "-p", "/general/workspace_count"],
                             capture_output=True, text=True, timeout=2).stdout
        return max(1, int(out.strip()))
    except Exception:
        return 1


def _current_workspace():
    try:
        out = subprocess.run(["xprop", "-root", "_NET_CURRENT_DESKTOP"], capture_output=True, text=True, timeout=1).stdout
        return int(out.rsplit("=", 1)[1])
    except Exception:
        return 0


def current():
    """Aktuell wirksamer Dunkelgrad (manuell oder nach Uhrzeit)."""
    cfg = load()
    return cfg, (cfg["mix"] if cfg["mode"] == "manual" else auto_mix())


# ----------------------------------------------------------------------------- HEIC-Import
class _HeifError(ctypes.Structure):
    _fields_ = [("code", ctypes.c_int), ("subcode", ctypes.c_int), ("message", ctypes.c_char_p)]


def import_heic(path, outdir):
    """Dynamisches macOS-Wallpaper (.heic) zerlegen → (hell.jpg, dunkel.jpg).

    Nutzt libheif (Paket libheif1 + libheif-plugin-libde265). Welche Bilder hell/dunkel sind,
    steht in den XMP-Metadaten (apple_desktop:apr bzw. :h24/:solar → l/d); sonst entscheidet die Helligkeit.
    """
    from PIL import Image, ImageStat
    lib = ctypes.CDLL("libheif.so.1")
    lib.heif_context_alloc.restype = ctypes.c_void_p
    lib.heif_context_read_from_file.restype = _HeifError
    lib.heif_context_read_from_file.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]
    lib.heif_context_get_number_of_top_level_images.argtypes = [ctypes.c_void_p]
    lib.heif_context_get_list_of_top_level_image_IDs.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_int]
    lib.heif_context_get_image_handle.restype = _HeifError
    lib.heif_context_get_image_handle.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
    lib.heif_image_handle_get_number_of_metadata_blocks.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    lib.heif_image_handle_get_list_of_metadata_block_IDs.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_int]
    lib.heif_image_handle_get_metadata_size.restype = ctypes.c_size_t
    lib.heif_image_handle_get_metadata_size.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    lib.heif_image_handle_get_metadata.restype = _HeifError
    lib.heif_image_handle_get_metadata.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
    lib.heif_decode_image.restype = _HeifError
    lib.heif_decode_image.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    lib.heif_image_get_plane_readonly.restype = ctypes.POINTER(ctypes.c_uint8)
    lib.heif_image_get_plane_readonly.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
    lib.heif_image_get_width.argtypes = lib.heif_image_get_height.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.heif_image_release.argtypes = lib.heif_image_handle_release.argtypes = [ctypes.c_void_p]
    lib.heif_context_free.argtypes = [ctypes.c_void_p]

    def check(e, what):
        if e.code:
            raise RuntimeError(f"{what}: {e.message.decode(errors='replace') if e.message else e.code}")

    ctx = lib.heif_context_alloc()
    try:
        check(lib.heif_context_read_from_file(ctx, os.fsencode(path), None), "HEIC lesen")
        n = lib.heif_context_get_number_of_top_level_images(ctx)
        ids = (ctypes.c_uint32 * n)()
        lib.heif_context_get_list_of_top_level_image_IDs(ctx, ids, n)
        frames, xmp = [], b""
        for i in range(n):
            h = ctypes.c_void_p()
            check(lib.heif_context_get_image_handle(ctx, ids[i], ctypes.byref(h)), "Bild öffnen")
            mc = lib.heif_image_handle_get_number_of_metadata_blocks(h, None)
            if mc:
                mids = (ctypes.c_uint32 * mc)()
                lib.heif_image_handle_get_list_of_metadata_block_IDs(h, None, mids, mc)
                for m in mids:
                    sz = lib.heif_image_handle_get_metadata_size(h, m)
                    buf = ctypes.create_string_buffer(sz)
                    if not lib.heif_image_handle_get_metadata(h, m, buf).code:
                        xmp += buf.raw
            img = ctypes.c_void_p()
            check(lib.heif_decode_image(h, ctypes.byref(img), 1, 10, None), "Bild dekodieren")  # RGB, interleaved
            stride = ctypes.c_int()
            data = lib.heif_image_get_plane_readonly(img, 10, ctypes.byref(stride))
            w, hh = lib.heif_image_get_width(img, 10), lib.heif_image_get_height(img, 10)
            raw = ctypes.string_at(data, stride.value * hh)
            frames.append(Image.frombuffer("RGB", (w, hh), raw, "raw", "RGB", stride.value, 1).copy())
            lib.heif_image_release(img)
            lib.heif_image_handle_release(h)
    finally:
        lib.heif_context_free(ctx)
    if not frames:
        raise RuntimeError("keine Bilder in der Datei")

    li = di = None
    m = re.search(rb"apple_desktop:(apr|h24|solar)>([^<]+)<", xmp) or \
        re.search(rb'apple_desktop:(apr|h24|solar)="([^"]+)"', xmp)
    if m:
        try:
            pl = plistlib.loads(base64.b64decode(m.group(2)))
            ap = pl.get("ap", pl)
            li, di = ap.get("l"), ap.get("d")
        except Exception:
            pass
    if li is None or di is None or max(li, di) >= len(frames):
        lum = [ImageStat.Stat(f.convert("L").resize((64, 64))).mean[0] for f in frames]
        li, di = lum.index(max(lum)), lum.index(min(lum))

    os.makedirs(outdir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(path))[0]
    out = []
    for name, idx in (("light", li), ("dark", di)):
        p = os.path.join(outdir, f"{stem}-{name}.jpg")
        frames[idx].save(p, quality=95)
        out.append(p)
    return tuple(out)
