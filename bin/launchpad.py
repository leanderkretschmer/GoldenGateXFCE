#!/usr/bin/env python3
"""Launchpad für XFCE: alle Programme als Vollbild-Raster über dem weichgezeichneten Wallpaper.

Läuft als unsichtbarer Hintergrunddienst und wird nur ein-/ausgeblendet (schnell):
  launchpad.py            Dienst starten und sofort anzeigen (bzw. umschalten, falls er schon läuft)
  launchpad.py --daemon   Dienst unsichtbar starten (Autostart)
  launchpad-toggle        schnelles Umschalten per Signal (SIGUSR1), ohne Python-Start

Bedienung: Klick auf App startet · Klick daneben / Esc schließt · Mausrad, Touchpad oder
Ziehen nach links/rechts blättert · ←/→ blättert · Tippen sucht · Enter startet den ersten Treffer.
Test ohne Fenster: LAUNCHPAD_TEST_PNG=/pfad.png [LAUNCHPAD_TEST_QUERY=text] launchpad.py
"""
import hashlib
import os
import re
import signal
import subprocess
import sys
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GdkX11, Gio, GLib, Gtk, Pango  # noqa: E402

APP_ID = "de.goldengate.Launchpad"
COLS, ROWS = 7, 5
ICON = 80                     # logische Pixel
DRAG_PAGE = 90                # Pixel Ziehen für einen Seitenwechsel
SCROLL_COOLDOWN = 0.35        # s zwischen zwei Seitenwechseln per Rad/Touchpad
TEST_PNG = os.environ.get("LAUNCHPAD_TEST_PNG")
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "goldengate")

CSS = b"""
.lp-search {
  background: rgba(255,255,255,0.16);
  border: 1px solid rgba(255,255,255,0.18);
  border-radius: 10px; box-shadow: none;
  color: #ffffff; caret-color: #ffffff;
  font-family: "Inter"; font-size: 14px;
  padding: 4px 10px; min-height: 26px;
}
.lp-search image { color: rgba(255,255,255,0.7); }
.lp-app, .lp-app:hover, .lp-app:focus, .lp-app:active {
  background: transparent; background-image: none;
  border: none; box-shadow: none; outline: none; padding: 4px;
}
.lp-app:active image { opacity: 0.6; }
.lp-app.lp-first label { text-decoration: underline; }
.lp-label {
  color: #ffffff; font-family: "Inter"; font-size: 13px;
  text-shadow: 0 1px 3px rgba(0,0,0,0.6);
}
.lp-dot, .lp-dot:hover {
  background: rgba(255,255,255,0.35); border: none; box-shadow: none;
  border-radius: 99px; min-width: 9px; min-height: 9px; padding: 0; margin: 0 5px;
}
.lp-dot.active { background: #ffffff; }
.lp-empty { color: rgba(255,255,255,0.7); font-family: "Inter"; font-size: 18px; }
"""


def current_wallpaper():
    try:
        out = subprocess.run(["xfconf-query", "-c", "xfce4-desktop", "-l", "-v"],
                             capture_output=True, text=True, timeout=2).stdout
        for line in out.splitlines():
            if "/workspace0/last-image" in line:
                path = line.split(None, 1)[1].strip()
                if os.path.isfile(path):
                    return path
    except Exception:
        pass
    return None


def blurred_background(w, h, scale):
    """Wallpaper weichgezeichnet + abgedunkelt; Ergebnis wird als JPEG zwischengespeichert."""
    path = current_wallpaper()
    sw, sh = w * scale, h * scale
    key = f"{path}|{os.path.getmtime(path) if path else 0}|{sw}x{sh}"
    cfile = os.path.join(CACHE, "launchpad-bg-" + hashlib.sha1(key.encode()).hexdigest()[:16] + ".jpg")
    try:
        if os.path.isfile(cfile):
            return GdkPixbuf.Pixbuf.new_from_file(cfile)
        from PIL import Image, ImageEnhance, ImageFilter
        img = Image.open(path).convert("RGB") if path else Image.new("RGB", (sw, sh), (30, 30, 40))
        img.draft("RGB", (sw // 4, sh // 4))   # JPEG direkt verkleinert dekodieren
        r = max(sw / img.width, sh / img.height)
        small_w, small_h = max(1, sw // 10), max(1, sh // 10)
        rs = max(small_w / img.width, small_h / img.height)
        img = img.resize((int(img.width * rs) + 1, int(img.height * rs) + 1))
        x0, y0 = (img.width - small_w) // 2, (img.height - small_h) // 2
        img = img.crop((x0, y0, x0 + small_w, y0 + small_h)).filter(ImageFilter.GaussianBlur(6))
        img = ImageEnhance.Brightness(img.resize((sw, sh), Image.BILINEAR)).enhance(0.62)
        os.makedirs(CACHE, exist_ok=True)
        for old in os.listdir(CACHE):
            if old.startswith("launchpad-bg-"):
                try:
                    os.remove(os.path.join(CACHE, old))
                except OSError:
                    pass
        img.save(cfile, quality=88)
        del r
        return GdkPixbuf.Pixbuf.new_from_file(cfile)
    except Exception as e:
        print(f"Hintergrund: {e}", file=sys.stderr)
        return None


def score(app, q):
    name = (app.get_display_name() or "").lower()
    if name.startswith(q):
        return 0
    if any(w.startswith(q) for w in re.split(r"[\s\-_.()]+", name)):
        return 1
    if q in name:
        return 2
    extra = " ".join(filter(None, [app.get_description() or "", app.get_executable() or "",
                                   " ".join(app.get_keywords() or [])])).lower()
    return 3 if q in extra else None


class Launchpad(Gtk.Application):
    def __init__(self, daemon=False):
        super().__init__(application_id=None if TEST_PNG else APP_ID,
                         flags=Gio.ApplicationFlags.NON_UNIQUE if TEST_PNG else Gio.ApplicationFlags.FLAGS_NONE)
        self.start_hidden = daemon
        self.win = None
        self.page = 0
        self.npages = 1
        self.last_scroll = 0.0
        self.drag = None
        self.bg = None
        self.apps_dirty = True

    def do_activate(self):
        if self.win is None:
            self.hold()                       # Dienst bleibt auch ohne sichtbares Fenster aktiv
            self.build()
            if not self.start_hidden or TEST_PNG:
                self.show()
            return
        self.toggle()

    # ---------- Aufbau (einmalig) ----------
    def build(self):
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self.monitor = Gio.AppInfoMonitor.get()
        self.monitor.connect("changed", lambda *_a: setattr(self, "apps_dirty", True))

        if TEST_PNG:
            w = self.win = Gtk.OffscreenWindow()
        else:
            w = self.win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
            self.add_window(w)
            w.set_title("Launchpad")
            w.set_decorated(False)
            w.set_skip_taskbar_hint(True)
            w.set_skip_pager_hint(True)
            w.set_keep_above(True)
            w.connect("delete-event", lambda *_a: (self.hide(), True)[1])
            w.connect("focus-out-event", lambda *_a: GLib.timeout_add(150, self._maybe_hide))
        w.set_app_paintable(True)
        w.connect("draw", self.on_draw)
        w.connect("key-press-event", self.on_key)

        # Ein EventBox über allem fängt Klicks ins Leere, Rad/Touchpad und Ziehen
        root = Gtk.EventBox(visible_window=False, above_child=False)
        root.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK |
                        Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                        Gdk.EventMask.POINTER_MOTION_MASK)
        root.connect("scroll-event", self.on_scroll)
        w.add(root)
        self.dragg = Gtk.GestureDrag.new(w)
        self.dragg.set_button(1)
        self.dragg.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.dragg.connect("drag-begin", self.on_drag_begin)
        self.dragg.connect("drag-update", self.on_drag_update)
        self.dragg.connect("drag-end", self.on_drag_end)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.add(vbox)

        self.entry = Gtk.SearchEntry(placeholder_text="Suchen")
        self.entry.get_style_context().add_class("lp-search")
        self.entry.set_size_request(240, -1)
        self.entry.set_halign(Gtk.Align.CENTER)
        self.entry.connect("search-changed", lambda _e: self.populate())
        self.entry.connect("activate", self.on_activate_first)
        vbox.pack_start(self.entry, False, False, 0)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT,
                               transition_duration=220, vexpand=True)
        vbox.pack_start(self.stack, True, True, 0)

        self.dots = Gtk.Box(halign=Gtk.Align.CENTER)
        self.dots.set_margin_top(10)
        vbox.pack_start(self.dots, False, False, 0)
        self.vbox = vbox
        self.layout()
        self.populate()
        vbox.show_all()
        # Hintergrund vorab berechnen, damit das erste Öffnen schon schnell ist
        threading.Thread(target=self._load_bg, daemon=True).start()

        if TEST_PNG:
            w.show_all()
            GLib.timeout_add(1500, self.save_test)

    def layout(self):
        disp = Gdk.Display.get_default()
        mon = disp.get_primary_monitor() or disp.get_monitor(0)
        self.geo, self.scale = mon.get_geometry(), mon.get_scale_factor()
        self.sw, self.sh = self.geo.width, self.geo.height
        self.win.set_default_size(self.sw, self.sh)
        self.win.set_size_request(self.sw, self.sh)
        self.entry.set_margin_top(int(self.sh * 0.05))
        self.stack.set_margin_start(int(self.sw * 0.10))
        self.stack.set_margin_end(int(self.sw * 0.10))
        self.stack.set_margin_top(int(self.sh * 0.05))
        self.dots.set_margin_bottom(int(self.sh * 0.06))

    def _load_bg(self):
        pb = blurred_background(self.sw, self.sh, self.scale)
        GLib.idle_add(self._set_bg, pb)

    def _set_bg(self, pb):
        self.bg = pb
        if self.win:
            self.win.queue_draw()
        return False

    def make_tile(self, app, first=False):
        btn = Gtk.Button(halign=Gtk.Align.CENTER, valign=Gtk.Align.START)   # nur Icon+Name klickbar
        btn.get_style_context().add_class("lp-app")
        if first:
            btn.get_style_context().add_class("lp-first")
        btn.set_relief(Gtk.ReliefStyle.NONE)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        gicon = app.get_icon()
        img = Gtk.Image.new_from_gicon(gicon, Gtk.IconSize.DIALOG) if gicon else \
            Gtk.Image.new_from_icon_name("application-x-executable", Gtk.IconSize.DIALOG)
        img.set_pixel_size(ICON)
        box.pack_start(img, False, False, 0)
        lbl = Gtk.Label(label=app.get_display_name(), ellipsize=Pango.EllipsizeMode.END,
                        max_width_chars=16, justify=Gtk.Justification.CENTER)
        lbl.get_style_context().add_class("lp-label")
        box.pack_start(lbl, False, False, 0)
        btn.add(box)
        btn.set_tooltip_text(app.get_description() or app.get_display_name())
        btn.connect("clicked", lambda _b: self.launch(app))
        # Bewegungen während des Drückens nicht verwerfen, damit Ziehen auf einer App blättert
        btn.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.BUTTON_MOTION_MASK)
        return btn

    def populate(self):
        if self.apps_dirty:
            self.apps = sorted((a for a in Gio.AppInfo.get_all() if a.should_show()),
                               key=lambda a: (a.get_display_name() or "").lower())
            self.apps_dirty = False
        q = self.entry.get_text().strip().lower()
        if q:
            hits = [(s, a) for a in self.apps if (s := score(a, q)) is not None]
            hits.sort(key=lambda x: (x[0], len(x[1].get_display_name() or "")))
            apps = [a for _s, a in hits]
        else:
            apps = self.apps
        self.visible_apps = apps

        for c in self.stack.get_children():
            self.stack.remove(c)
        for c in self.dots.get_children():
            self.dots.remove(c)

        per = COLS * ROWS
        pages = [apps[i:i + per] for i in range(0, len(apps), per)] or [[]]
        for pi, chunk in enumerate(pages):
            if chunk:
                grid = Gtk.Grid(column_homogeneous=True, row_homogeneous=True,
                                row_spacing=int(self.sh * 0.02), valign=Gtk.Align.START)
                for i, app in enumerate(chunk):
                    grid.attach(self.make_tile(app, first=bool(q) and pi == 0 and i == 0), i % COLS, i // COLS, 1, 1)
                for i in range(len(chunk), per):
                    grid.attach(Gtk.Box(), i % COLS, i // COLS, 1, 1)
            else:
                grid = Gtk.Label(label="Keine Treffer")
                grid.get_style_context().add_class("lp-empty")
            self.stack.add_named(grid, str(pi))
        self.npages = len(pages)
        if self.npages > 1:
            for pi in range(self.npages):
                d = Gtk.Button()
                d.get_style_context().add_class("lp-dot")
                d.connect("clicked", lambda _b, n=pi: self.goto(n))
                self.dots.pack_start(d, False, False, 0)
        self.stack.show_all()
        self.dots.show_all()
        self.page = 0
        self.goto(0, animate=False)

    # ---------- Ein-/Ausblenden ----------
    def show(self):
        if self.apps_dirty or self.entry.get_text():
            self.entry.set_text("")
            self.populate()
        else:
            self.goto(0, animate=False)
        self.layout()
        if self.bg is None or self._bg_outdated():
            threading.Thread(target=self._load_bg, daemon=True).start()
        if TEST_PNG:
            return
        self.win.move(self.geo.x, self.geo.y)
        self.win.show_all()
        self.win.fullscreen()
        GLib.idle_add(self.grab)

    def _bg_outdated(self):
        return self.bg is not None and (self.bg.get_width() != self.sw * self.scale or
                                        self.bg.get_height() != self.sh * self.scale)

    def hide(self):
        if self.win and not TEST_PNG:
            self.win.hide()
        self.drag = None

    def toggle(self):
        if self.win.get_visible():
            self.hide()
        else:
            self.show()
        return True

    def grab(self):
        gw = self.win.get_window()
        if gw is None:
            return False
        ts = GdkX11.x11_get_server_time(gw) if isinstance(gw, GdkX11.X11Window) else Gdk.CURRENT_TIME
        self.win.present_with_time(ts)
        gw.focus(ts)
        self.entry.grab_focus()
        return False

    def _maybe_hide(self):
        if self.win and self.win.get_visible() and not self.win.is_active():
            self.hide()
        return False

    # ---------- Navigation ----------
    def goto(self, n, animate=True):
        n = max(0, min(n, self.npages - 1))
        if not animate or n == self.page:
            self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
        else:
            self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT if n > self.page
                                           else Gtk.StackTransitionType.SLIDE_RIGHT)
        self.page = n
        self.stack.set_visible_child_name(str(n))
        for i, d in enumerate(self.dots.get_children()):
            ctx = d.get_style_context()
            (ctx.add_class if i == n else ctx.remove_class)("active")

    def flip(self, step):
        now = time.monotonic()
        if now - self.last_scroll < SCROLL_COOLDOWN:
            return
        self.last_scroll = now
        self.goto(self.page + step)

    def on_scroll(self, _w, ev):
        d = ev.direction
        if d in (Gdk.ScrollDirection.DOWN, Gdk.ScrollDirection.RIGHT):
            self.flip(1)
        elif d in (Gdk.ScrollDirection.UP, Gdk.ScrollDirection.LEFT):
            self.flip(-1)
        elif d == Gdk.ScrollDirection.SMOOTH:
            _ok, dx, dy = ev.get_scroll_deltas()
            v = dx if abs(dx) > abs(dy) else dy
            if abs(v) >= 0.3:
                self.flip(1 if v > 0 else -1)
        return True

    # Ziehen blättert (egal wo es beginnt), Klick ohne Bewegung ins Leere schließt.
    # Die Geste sitzt im Capture-Modus am Fenster und sieht alle Ereignisse zuerst.
    def on_drag_begin(self, g, _x, _y):
        ev = g.get_last_event(g.get_current_sequence())
        w = Gtk.get_event_widget(ev) if ev else None
        on_widget = False
        while w is not None:
            if isinstance(w, (Gtk.Button, Gtk.Entry)):
                on_widget = True
                break
            w = w.get_parent()
        self.drag = {"start_page": self.page, "claimed": False, "on_widget": on_widget}

    def on_drag_update(self, g, ox, oy):
        d = self.drag
        if not d:
            return
        if not d["claimed"] and abs(ox) > 12 and abs(ox) > abs(oy):
            g.set_state(Gtk.EventSequenceState.CLAIMED)    # verhindert, dass die App startet
            d["claimed"] = True
        if d["claimed"]:
            target = d["start_page"] + int(-ox / DRAG_PAGE)
            if target != self.page:
                self.goto(target)

    def on_drag_end(self, _g, ox, oy):
        d, self.drag = self.drag, None
        if d and not d["claimed"] and not d["on_widget"] and abs(ox) < 12 and abs(oy) < 12:
            self.hide()

    def on_key(self, _w, ev):
        k = ev.keyval
        if k == Gdk.KEY_Escape:
            if self.entry.get_text():
                self.entry.set_text("")
            else:
                self.hide()
            return True
        if k in (Gdk.KEY_Right, Gdk.KEY_Page_Down) and not self.entry.get_text():
            self.goto(self.page + 1); return True
        if k in (Gdk.KEY_Left, Gdk.KEY_Page_Up) and not self.entry.get_text():
            self.goto(self.page - 1); return True
        if not self.entry.has_focus() and Gdk.keyval_to_unicode(k):
            self.entry.grab_focus_without_selecting()
        return False

    def on_activate_first(self, _e):
        if self.entry.get_text().strip() and self.visible_apps:
            self.launch(self.visible_apps[0])

    def on_draw(self, _w, cr):
        if self.bg:
            cr.save()
            sx = (self.sw * self.scale) / self.bg.get_width()
            sy = (self.sh * self.scale) / self.bg.get_height()
            cr.scale(sx / self.scale, sy / self.scale)
            Gdk.cairo_set_source_pixbuf(cr, self.bg, 0, 0)
            cr.paint()
            cr.restore()
        else:
            cr.set_source_rgb(0.12, 0.12, 0.16)
            cr.paint()
        return False

    def launch(self, app):
        if self.drag and self.drag.get("claimed"):
            return                       # war ein Wischen, kein Klick
        self.hide()
        try:
            app.launch([], Gdk.Display.get_default().get_app_launch_context())
        except GLib.Error as e:
            print(f"Start fehlgeschlagen: {e.message}", file=sys.stderr)

    def save_test(self):
        if self.bg is None:
            return True                  # warten, bis der Hintergrund fertig ist
        if os.environ.get("LAUNCHPAD_TEST_QUERY"):
            self.entry.set_text(os.environ["LAUNCHPAD_TEST_QUERY"])
            self.populate()
            os.environ.pop("LAUNCHPAD_TEST_QUERY")
            return True
        pb = self.win.get_pixbuf()
        if pb:
            pb.savev(TEST_PNG, "png", [], [])
        self.release()
        self.quit()
        return False


def main():
    GLib.set_prgname("launchpad")
    daemon = "--daemon" in sys.argv[1:]
    app = Launchpad(daemon=daemon)
    if not TEST_PNG:
        # SIGUSR1 = umschalten (für launchpad-toggle, ohne neuen Python-Prozess)
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGUSR1,
                             lambda: app.win is not None and app.toggle())
    return app.run(sys.argv[:1])


if __name__ == "__main__":
    sys.exit(main())
