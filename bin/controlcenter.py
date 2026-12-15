#!/usr/bin/env python3
"""GoldenGateXFCE – Kontrollzentrum (Menüleiste oben rechts).

Netzwerk, Schnellaktionen sowie Regler für Helligkeit, Lautstärke und Wallpaper hell ↔ dunkel.
Läuft als Dienst (öffnet sofort); controlcenter-toggle bzw. SIGUSR1 blendet ein/aus.

Helligkeit: echte Hintergrundbeleuchtung (/sys/class/backlight, falls beschreibbar), sonst
eine klick-durchlässige Abdunklung über dem ganzen Bildschirm (funktioniert auch per xrdp).

Test ohne Fenster: CC_TEST_PNG=/pfad.png controlcenter.py
"""
import configparser
import math
import os
import re
import signal
import subprocess
import sys
import threading

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402
import cairo  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import goldengate_wall as gw  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "goldengate", "controlcenter.ini")
TEST_PNG = os.environ.get("CC_TEST_PNG")
WIDTH = 330
RADIUS = 24

CSS = b"""
.cc { color: #fff; font-family: Inter, sans-serif; }
.cc label { color: #fff; }
.cc .dim { color: rgba(255,255,255,0.62); font-size: 11px; }
.cc .title { font-weight: 600; font-size: 12.5px; }
.cc .tile { background: rgba(255,255,255,0.09); border-radius: 18px; padding: 10px 12px;
            border: 1px solid rgba(255,255,255,0.08); }
.cc button.round { min-width: 34px; min-height: 34px; padding: 0; border-radius: 999px; border: none;
                   background: rgba(255,255,255,0.16); box-shadow: none; color: #fff; }
.cc button.round:hover { background: rgba(255,255,255,0.26); }
.cc button.round.on { background: #0a84ff; }
.cc button.round image { color: #fff; }
.cc button.flat { background: transparent; border: none; box-shadow: none; padding: 0; }
.cc button.action { background: rgba(255,255,255,0.09); border: 1px solid rgba(255,255,255,0.08);
                    border-radius: 16px; padding: 8px 4px 7px; box-shadow: none; color: #fff; }
.cc button.action:hover { background: rgba(255,255,255,0.16); }
.cc button.action label { font-size: 10.5px; color: rgba(255,255,255,0.85); }
.cc button.pill { min-height: 0; padding: 2px 10px; border-radius: 999px; border: none; box-shadow: none;
                  background: rgba(255,255,255,0.14); color: #fff; font-size: 10.5px; font-weight: 600; }
.cc button.pill.on { background: #0a84ff; }
.cc scale { padding: 0; margin: 0; min-height: 26px; }
.cc scale trough { min-height: 26px; border-radius: 13px; background: rgba(255,255,255,0.14);
                   border: none; box-shadow: none; }
.cc scale highlight { min-height: 26px; border-radius: 13px; background: rgba(255,255,255,0.94);
                      border: none; box-shadow: none; }
.cc scale slider { min-width: 26px; min-height: 26px; margin: 0; border-radius: 13px; border: none;
                   background: #fff; box-shadow: 0 1px 4px rgba(0,0,0,0.35); }
.cc .inslider { color: rgba(60,60,67,0.85); }
.cc .inslider.low { color: rgba(255,255,255,0.75); }
"""


# ----------------------------------------------------------------------------- Einstellungen
def cfg_get(key, default):
    cp = configparser.ConfigParser()
    cp.read(CONF)
    return cp.get("cc", key, fallback=str(default))


def cfg_set(key, value):
    cp = configparser.ConfigParser()
    cp.read(CONF)
    if not cp.has_section("cc"):
        cp.add_section("cc")
    cp["cc"][key] = str(value)
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    with open(CONF, "w") as f:
        cp.write(f)


def run(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def spawn(cmd):
    try:
        subprocess.Popen(cmd, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


# ----------------------------------------------------------------------------- System
class Audio:
    @staticmethod
    def get():
        out = run("pactl", "get-sink-volume", "@DEFAULT_SINK@")
        m = re.search(r"(\d+)%", out)
        m2 = run("pactl", "get-sink-mute", "@DEFAULT_SINK@").lower()
        mute = "yes" in m2 or "ja" in m2
        return (int(m.group(1)) if m else 50), mute

    @staticmethod
    def set(v):
        spawn(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{int(v)}%"])

    @staticmethod
    def mute(on):
        spawn(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if on else "0"])


def backlight():
    base = "/sys/class/backlight"
    try:
        for d in sorted(os.listdir(base)):
            p = os.path.join(base, d)
            if os.access(os.path.join(p, "brightness"), os.W_OK):
                return p
    except OSError:
        pass
    return None


def network():
    """(Schnittstelle, IPv4, drahtlos?) der Default-Route."""
    iface = None
    try:
        with open("/proc/net/route") as f:
            for line in f.readlines()[1:]:
                p = line.split()
                if p[1] == "00000000":
                    iface = p[0]
                    break
    except OSError:
        pass
    if not iface:
        return None, None, False
    ip = None
    try:
        import psutil
        import socket
        for a in psutil.net_if_addrs().get(iface, []):
            if a.family == socket.AF_INET:
                ip = a.address
    except Exception:
        pass
    return iface, ip, os.path.isdir(f"/sys/class/net/{iface}/wireless")


def wallpaper_daemon_pid():
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                args = f.read().split(b"\0")
        except OSError:
            continue
        if len(args) >= 2 and any(a.endswith(b"goldengate/dynamic-wallpaper") for a in args[:3]) \
                and not any(a.startswith(b"--") for a in args[1:] if a):
            return int(pid)
    return None


# ----------------------------------------------------------------------------- Abdunklung
class Dimmer(Gtk.Window):
    """Klick-durchlässige, schwarze Ebene über allem (Software-Helligkeit)."""

    def __init__(self):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.alpha = 0.0
        scr = self.get_screen()
        vis = scr.get_rgba_visual()
        if vis:
            self.set_visual(vis)
        self.set_app_paintable(True)
        self.connect("draw", self.on_draw)
        self.connect("realize", lambda w: w.input_shape_combine_region(cairo.Region()))
        self.fit()
        scr = Gdk.Screen.get_default()  # Live-Resize: Abdunklung auf neue Größe ziehen
        for sig in ("size-changed", "monitors-changed"):
            scr.connect(sig, lambda *_: GLib.timeout_add(250, lambda: self.fit() or False))

    def fit(self):
        g = Gdk.Display.get_default().get_monitor(0).get_geometry()
        for i in range(1, Gdk.Display.get_default().get_n_monitors()):
            g = g.union(Gdk.Display.get_default().get_monitor(i).get_geometry())
        self.move(g.x, g.y)
        self.resize(g.width, g.height)

    def on_draw(self, w, cr):
        # deckend schwarz zeichnen; die Stärke regelt der Compositor über die Fenster-Deckkraft,
        # so muss beim Ziehen nichts neu gezeichnet werden
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 1)
        cr.paint()
        return True

    def set_level(self, brightness):
        # 100 % → keine Abdunklung, 10 % → 76 % schwarz (nie ganz schwarz)
        self.alpha = (100 - brightness) / 100 * 0.85
        if self.alpha <= 0.001:
            self.hide()
            return
        self.set_opacity(self.alpha)
        if not self.get_visible():
            self.fit()
            self.show()


# ----------------------------------------------------------------------------- UI-Bausteine
def icon(name, size=16):
    im = Gtk.Image.new_from_icon_name(name, Gtk.IconSize.MENU)
    im.set_pixel_size(size)
    return im


def label(text, cls=None, xalign=0):
    l = Gtk.Label(label=text, xalign=xalign)
    l.set_ellipsize(3)
    if cls:
        for c in cls.split():
            l.get_style_context().add_class(c)
    return l


def slider(icon_name, on_change):
    """macOS-artiger Regler: dicke Leiste, Symbol innen links. Gibt (widget, scale, image) zurück."""
    adj = Gtk.Adjustment(value=50, lower=0, upper=100, step_increment=5, page_increment=10)
    sc = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
    sc.set_draw_value(False)
    sc.set_hexpand(True)
    sc.connect("value-changed", on_change)
    im = icon(icon_name, 14)
    im.get_style_context().add_class("inslider")
    im.set_halign(Gtk.Align.START)
    im.set_valign(Gtk.Align.CENTER)
    im.set_margin_start(8)
    ov = Gtk.Overlay()
    ov.add(sc)
    ov.add_overlay(im)
    ov.set_overlay_pass_through(im, True)
    return ov, sc, im


class ControlCenter(Gtk.Window):
    def __init__(self, app, offscreen=False):
        super().__init__(type=Gtk.WindowType.TOPLEVEL if offscreen else Gtk.WindowType.POPUP)
        self.app = app
        self.frost = None
        self.busy = False  # Werte werden gerade programmatisch gesetzt
        self.wp_timer = None
        self.wp_lock = threading.Lock()
        self.wp_target = None
        vis = self.get_screen().get_rgba_visual()
        if vis:
            self.set_visual(vis)
        self.set_app_paintable(True)
        self.get_style_context().add_class("cc")
        self.set_size_request(WIDTH, -1)
        self.connect("draw", self.on_draw)
        self.connect("key-press-event", self.on_key)
        self.connect("button-press-event", self.on_button)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.KEY_PRESS_MASK)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(14); box.set_margin_bottom(14); box.set_margin_start(14); box.set_margin_end(14)
        self.add(box)

        # --- Netzwerk
        net = Gtk.Box(spacing=10)
        net.get_style_context().add_class("tile")
        self.net_btn = Gtk.Button()
        self.net_btn.get_style_context().add_class("round")
        self.net_icon = icon("network-wired-symbolic", 16)
        self.net_btn.add(self.net_icon)
        self.net_btn.set_valign(Gtk.Align.CENTER)
        self.net_btn.connect("clicked", lambda *_: self.launch(["nm-connection-editor"]))
        nv = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        nv.set_valign(Gtk.Align.CENTER)
        self.net_title = label("Netzwerk", "title")
        self.net_sub = label("–", "dim")
        nv.pack_start(self.net_title, False, False, 0)
        nv.pack_start(self.net_sub, False, False, 0)
        net.pack_start(self.net_btn, False, False, 0)
        net.pack_start(nv, True, True, 0)
        box.pack_start(net, False, False, 0)

        # --- Schnellaktionen
        acts = Gtk.Grid(column_spacing=8, column_homogeneous=True)
        for i, (ic, txt, cmd) in enumerate([
            ("camera-photo-symbolic", "Foto", ["xfce4-screenshooter"]),
            ("system-lock-screen-symbolic", "Sperren", ["xflock4"]),
            ("utilities-system-monitor-symbolic", "Aktivität", ["python3", "-I", os.path.join(HERE, "taskmanager.py")]),
            ("preferences-system-symbolic", "System", ["xfce4-settings-manager"]),
        ]):
            b = Gtk.Button()
            b.get_style_context().add_class("action")
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            v.pack_start(icon(ic, 18), False, False, 0)
            v.pack_start(label(txt, xalign=0.5), False, False, 0)
            b.add(v)
            b.connect("clicked", lambda _b, c=cmd: self.launch(c))
            acts.attach(b, i, 0, 1, 1)
        box.pack_start(acts, False, False, 0)

        # --- Anzeige
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        t.get_style_context().add_class("tile")
        t.pack_start(label("Anzeige", "title"), False, False, 0)
        w, self.bright, self.bright_icon = slider("display-brightness-symbolic", self.on_bright)
        self.bright.get_adjustment().set_lower(10)
        t.pack_start(w, False, False, 0)
        box.pack_start(t, False, False, 0)

        # --- Ton
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        t.get_style_context().add_class("tile")
        h = Gtk.Box(spacing=6)
        h.pack_start(label("Ton", "title"), True, True, 0)
        self.mute_btn = Gtk.Button(label="Stumm")
        self.mute_btn.get_style_context().add_class("pill")
        self.mute_btn.connect("clicked", self.on_mute)
        h.pack_end(self.mute_btn, False, False, 0)
        t.pack_start(h, False, False, 0)
        w, self.vol, self.vol_icon = slider("audio-volume-high-symbolic", self.on_vol)
        t.pack_start(w, False, False, 0)
        box.pack_start(t, False, False, 0)

        # --- Hintergrund hell ↔ dunkel
        t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        t.get_style_context().add_class("tile")
        h = Gtk.Box(spacing=6)
        h.pack_start(label("Hintergrund", "title"), True, True, 0)
        self.wp_state = label("", "dim", 1)
        h.pack_start(self.wp_state, False, False, 0)
        self.auto_btn = Gtk.Button(label="Auto")
        self.auto_btn.get_style_context().add_class("pill")
        self.auto_btn.set_tooltip_text("Hell/Dunkel nach Tageszeit")
        self.auto_btn.connect("clicked", self.on_auto)
        h.pack_end(self.auto_btn, False, False, 0)
        t.pack_start(h, False, False, 0)
        row = Gtk.Box(spacing=8)
        row.pack_start(icon("weather-clear-symbolic", 15), False, False, 0)
        adj = Gtk.Adjustment(value=0, lower=0, upper=100, step_increment=5, page_increment=10)
        self.wp = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
        self.wp.set_draw_value(False)
        self.wp.set_hexpand(True)
        self.wp.connect("value-changed", self.on_wp)
        row.pack_start(self.wp, True, True, 0)
        row.pack_start(icon("weather-clear-night-symbolic", 15), False, False, 0)
        t.pack_start(row, False, False, 0)
        box.pack_start(t, False, False, 0)

        box.show_all()

    # ------------------------------------------------------------------ Anzeige/Werte
    def refresh(self):
        self.busy = True
        iface, ip, wifi = network()
        if iface:
            self.net_title.set_text("WLAN" if wifi else "Ethernet")
            self.net_sub.set_text(f"{iface} · {ip}" if ip else f"{iface} · verbunden")
            self.net_icon.set_from_icon_name("network-wireless-symbolic" if wifi else "network-wired-symbolic", Gtk.IconSize.MENU)
            self.net_btn.get_style_context().add_class("on")
        else:
            self.net_title.set_text("Netzwerk")
            self.net_sub.set_text("Nicht verbunden")
            self.net_btn.get_style_context().remove_class("on")
        self.bright.set_value(self.app.brightness)
        vol, mute = Audio.get()
        self.vol.set_value(vol)
        self.set_mute_ui(mute)
        cfg, mix = gw.current()
        self.wp.set_value(mix)
        self.set_auto_ui(cfg["mode"] != "manual")
        self.update_icons()
        self.busy = False

    def update_icons(self):
        for sc, im in ((self.bright, self.bright_icon), (self.vol, self.vol_icon)):
            ctx = im.get_style_context()
            (ctx.add_class if sc.get_value() < 12 else ctx.remove_class)("low")
        v = self.vol.get_value()
        name = "audio-volume-muted-symbolic" if self.muted or v == 0 else \
            "audio-volume-low-symbolic" if v < 34 else \
            "audio-volume-medium-symbolic" if v < 67 else "audio-volume-high-symbolic"
        self.vol_icon.set_from_icon_name(name, Gtk.IconSize.MENU)
        mix = int(self.wp.get_value())
        self.wp_state.set_text("Hell" if mix < 15 else "Dunkel" if mix > 85 else f"{mix} % dunkel")

    def set_mute_ui(self, mute):
        self.muted = mute
        ctx = self.mute_btn.get_style_context()
        (ctx.add_class if mute else ctx.remove_class)("on")

    def set_auto_ui(self, auto):
        ctx = self.auto_btn.get_style_context()
        (ctx.add_class if auto else ctx.remove_class)("on")

    # ------------------------------------------------------------------ Handler
    def on_bright(self, sc):
        if self.busy:
            return
        self.app.set_brightness(int(sc.get_value()))
        self.update_icons()

    def on_vol(self, sc):
        if self.busy:
            return
        Audio.set(sc.get_value())
        if self.muted and sc.get_value() > 0:
            Audio.mute(False)
            self.set_mute_ui(False)
        self.update_icons()

    def on_mute(self, *_):
        self.set_mute_ui(not self.muted)
        Audio.mute(self.muted)
        self.update_icons()

    def on_wp(self, sc):
        self.update_icons()
        if self.busy:
            return
        mix = int(round(sc.get_value() / gw.STEP) * gw.STEP)
        gw.save(mode="manual", mix=mix)
        self.set_auto_ui(False)
        self.app.show_wallpaper(mix)

    def on_auto(self, *_):
        gw.save(mode="auto")
        self.set_auto_ui(True)
        self.busy = True
        self.wp.set_value(gw.auto_mix())
        self.busy = False
        self.update_icons()
        self.app.show_wallpaper(int(round(gw.auto_mix() / gw.STEP) * gw.STEP))
        pid = wallpaper_daemon_pid()
        if pid:
            try:
                os.kill(pid, signal.SIGUSR1)
            except OSError:
                pass

    def launch(self, cmd):
        self.app.hide_cc()
        spawn(cmd)

    def on_key(self, w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.app.hide_cc()
            return True
        return False

    def on_button(self, w, ev):
        a = self.get_allocation()
        if not (0 <= ev.x < a.width and 0 <= ev.y < a.height) or ev.window != self.get_window():
            # Klick außerhalb (dank Grab landen alle Klicks hier)
            if ev.window != self.get_window() and self.is_inside(ev):
                return False
            self.app.hide_cc()
            return True
        return False

    def is_inside(self, ev):
        x, y = ev.get_root_coords()
        wx, wy = self.get_window().get_origin()[1:]
        a = self.get_allocation()
        return wx <= x < wx + a.width and wy <= y < wy + a.height

    # ------------------------------------------------------------------ Glas
    def make_frost(self, x, y, w, h):
        """Weichgezeichneter Ausschnitt des aktuellen Wallpapers unter dem Fenster."""
        try:
            from PIL import Image, ImageEnhance, ImageFilter
            path = gw.render(*gw.current())  # Monitorbild (aus dem Cache)
            s = self.get_scale_factor()
            sw, sh = gw.screen_size()
            img = Image.open(path).convert("RGB")
            if img.size != (sw, sh):
                k = max(sw / img.width, sh / img.height)
                img = img.resize((math.ceil(img.width * k), math.ceil(img.height * k)))
                l, t = (img.width - sw) // 2, (img.height - sh) // 2
                img = img.crop((l, t, l + sw, t + sh))
            pad = 40 * s
            box = (x * s - pad, y * s - pad, (x + w) * s + pad, (y + h) * s + pad)
            crop = img.crop(box)
            small = crop.resize((max(1, crop.width // 4), max(1, crop.height // 4)), Image.BILINEAR)
            small = small.filter(ImageFilter.GaussianBlur(10))
            small = ImageEnhance.Color(small).enhance(1.5)
            crop = small.resize(crop.size, Image.BICUBIC).crop((pad, pad, pad + w * s, pad + h * s))
            data = GLib.Bytes.new(crop.tobytes())
            pb = GdkPixbuf.Pixbuf.new_from_bytes(data, GdkPixbuf.Colorspace.RGB, False, 8,
                                                 crop.width, crop.height, crop.width * 3)
            surf = Gdk.cairo_surface_create_from_pixbuf(pb, s, None)
            self.frost = surf
        except Exception as e:
            print("frost:", e, file=sys.stderr)
            self.frost = None

    def on_draw(self, w, cr):
        a = self.get_allocation()
        W, H, r = a.width, a.height, RADIUS
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        def rr(x, y, ww, hh, rad):
            cr.new_sub_path()
            cr.arc(x + ww - rad, y + rad, rad, -math.pi / 2, 0)
            cr.arc(x + ww - rad, y + hh - rad, rad, 0, math.pi / 2)
            cr.arc(x + rad, y + hh - rad, rad, math.pi / 2, math.pi)
            cr.arc(x + rad, y + rad, rad, math.pi, 1.5 * math.pi)
            cr.close_path()

        rr(0, 0, W, H, r)
        cr.save()
        cr.clip()
        if self.frost:
            cr.set_source_surface(self.frost, 0, 0)
            cr.paint()
            cr.set_source_rgba(0.11, 0.11, 0.13, 0.50)
        else:
            cr.set_source_rgba(0.13, 0.13, 0.15, 0.93)
        cr.paint()
        # Liquid-Glass-Glanz: heller Verlauf oben
        g = cairo.LinearGradient(0, 0, 0, H)
        g.add_color_stop_rgba(0, 1, 1, 1, 0.10)
        g.add_color_stop_rgba(0.35, 1, 1, 1, 0.0)
        cr.set_source(g)
        cr.paint()
        cr.restore()
        # Rand: oben heller (Lichtkante), unten dezent
        rr(0.5, 0.5, W - 1, H - 1, r - 0.5)
        g = cairo.LinearGradient(0, 0, 0, H)
        g.add_color_stop_rgba(0, 1, 1, 1, 0.42)
        g.add_color_stop_rgba(0.5, 1, 1, 1, 0.12)
        g.add_color_stop_rgba(1, 1, 1, 1, 0.22)
        cr.set_source(g)
        cr.set_line_width(1)
        cr.stroke()
        return False


# ----------------------------------------------------------------------------- Anwendung
class App(Gtk.Application):
    def __init__(self, daemon):
        super().__init__(application_id=None if TEST_PNG else "org.goldengate.ControlCenter",
                         flags=Gio.ApplicationFlags.NON_UNIQUE if TEST_PNG else Gio.ApplicationFlags.FLAGS_NONE)
        self.daemon = daemon
        self.cc = None
        self.dimmer = None
        self.first = True
        self.brightness = int(cfg_get("brightness", 100))
        self.bl = backlight()
        self.wp_pending = None
        self.wp_running = False

    def do_startup(self):
        Gtk.Application.do_startup(self)
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 2)
        self.hold()
        if TEST_PNG:
            return
        self.dimmer = Dimmer()
        if not self.bl:
            self.dimmer.set_level(self.brightness)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, self.on_signal)
        # Wallpaper-Zwischenstufen im Hintergrund vorbereiten, damit der Regler flüssig ist
        threading.Thread(target=self.precache, daemon=True).start()

    def precache(self):
        try:
            os.nice(10)
            cfg = gw.load()
            for m in range(0, 101, gw.STEP):
                gw.render(cfg, m)
        except Exception as e:
            print("precache:", e, file=sys.stderr)

    def do_activate(self):
        if TEST_PNG:
            return self.test_render()
        if self.daemon and self.first:
            self.first = False
            return
        self.first = False
        self.toggle()

    def on_signal(self):
        self.toggle()
        return True

    # ------------------------------------------------------------------ Fenster
    def toggle(self):
        if self.cc and self.cc.get_visible():
            self.hide_cc()
        else:
            self.show_cc()

    def show_cc(self):
        if not self.cc:
            self.cc = ControlCenter(self)
            self.add_window(self.cc)
        self.cc.refresh()
        w, h = WIDTH, self.cc.get_preferred_height()[1]
        disp = Gdk.Display.get_default()
        seat = disp.get_default_seat()
        _, px, py = seat.get_pointer().get_position()
        mon = disp.get_monitor_at_point(px, py).get_geometry()
        top = int(run("xfconf-query", "-c", "xfce4-panel", "-p", "/panels/panel-1/size").strip() or 26)
        x = min(max(px - w // 2, mon.x + 8), mon.x + mon.width - w - 8)
        y = mon.y + top + 6
        self.cc.make_frost(x - mon.x, y - mon.y, w, h)
        self.cc.move(x, y)
        self.cc.resize(w, h)
        if self.dimmer and self.dimmer.get_visible():
            self.dimmer.get_window().raise_()
        self.cc.show()
        self.cc.get_window().raise_()
        GLib.timeout_add(30, self.grab)

    def grab(self):
        if not (self.cc and self.cc.get_visible()):
            return False
        seat = Gdk.Display.get_default().get_default_seat()
        st = seat.grab(self.cc.get_window(), Gdk.SeatCapabilities.ALL, True, None, None, None)
        if st != Gdk.GrabStatus.SUCCESS:
            GLib.timeout_add(60, self.grab)  # z. B. Panel-Menü hält noch den Grab
        return False

    def hide_cc(self):
        if self.cc:
            Gdk.Display.get_default().get_default_seat().ungrab()
            self.cc.hide()

    # ------------------------------------------------------------------ Aktionen
    def set_brightness(self, v):
        """Wert merken; angewendet wird höchstens einmal pro Frame, gespeichert erst nach dem Ziehen."""
        self.brightness = v
        if not getattr(self, "_bright_tick", None):
            self._bright_tick = GLib.timeout_add(16, self._apply_brightness)
        if getattr(self, "_bright_save", None):
            GLib.source_remove(self._bright_save)
        self._bright_save = GLib.timeout_add(600, self._save_brightness)

    def _apply_brightness(self):
        self._bright_tick = None
        v = self.brightness
        if self.bl:
            try:
                mx = int(open(os.path.join(self.bl, "max_brightness")).read())
                with open(os.path.join(self.bl, "brightness"), "w") as f:
                    f.write(str(max(1, round(mx * v / 100))))
            except OSError:
                pass
        elif self.dimmer:
            was = self.dimmer.get_visible()
            self.dimmer.set_level(v)
            if not was and self.dimmer.get_visible() and self.cc and self.cc.get_visible():
                self.cc.get_window().raise_()
        return False

    def _save_brightness(self):
        self._bright_save = None
        cfg_set("brightness", self.brightness)
        return False

    def show_wallpaper(self, mix):
        """Überblendung rendern (Thread) und setzen; nur der letzte Wunsch zählt."""
        self.wp_pending = mix
        if self.wp_running:
            return
        self.wp_running = True

        def work():
            while self.wp_pending is not None:
                m, self.wp_pending = self.wp_pending, None
                try:
                    p = gw.render(gw.load(), m)
                    GLib.idle_add(self._apply_wp, p)
                except Exception as e:
                    print("wallpaper:", e, file=sys.stderr)
            self.wp_running = False
        threading.Thread(target=work, daemon=True).start()

    def _apply_wp(self, path):
        if self.wp_pending is None:  # nur anwenden, wenn kein neuerer Wunsch wartet
            gw.apply(path)
        return False

    # ------------------------------------------------------------------ Test
    def test_render(self):
        cc = ControlCenter(self, offscreen=True)
        cc.refresh()
        off = Gtk.OffscreenWindow()
        vis = off.get_screen().get_rgba_visual()
        if vis:
            off.set_visual(vis)
        child = cc.get_child()
        cc.remove(child)
        frame = Gtk.EventBox()
        frame.set_visible_window(False)
        frame.add(child)
        frame.get_style_context().add_class("cc")
        off.get_style_context().add_class("cc")
        off.set_app_paintable(True)
        cc.make_frost(int(os.environ.get("CC_TEST_X", 3456 // 2 - WIDTH - 20)), 32, WIDTH,
                      child.get_preferred_height()[1] + 28)
        off.connect("draw", lambda w, cr: ControlCenter.on_draw.__get__(_Proxy(w, cc.frost))(w, cr))
        off.add(frame)
        off.set_size_request(WIDTH, -1)
        off.show_all()

        def snap():
            a = off.get_allocation()
            s = int(os.environ.get("CC_TEST_SCALE", "2"))
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, a.width * s, a.height * s)
            surf.set_device_scale(s, s)
            off.draw(cairo.Context(surf))
            surf.write_to_png(TEST_PNG)
            self.release()
            self.quit()
            return False
        GLib.timeout_add(600, snap)


class _Proxy:
    """Minimaler Ersatz für ControlCenter beim Offscreen-Test (on_draw braucht nur allocation/frost)."""

    def __init__(self, w, frost):
        self.w, self.frost = w, frost

    def get_allocation(self):
        return self.w.get_allocation()


def main():
    GLib.set_prgname("controlcenter")
    daemon = "--daemon" in sys.argv[1:]
    app = App(daemon)
    return app.run(sys.argv[:1])


if __name__ == "__main__":
    sys.exit(main())
