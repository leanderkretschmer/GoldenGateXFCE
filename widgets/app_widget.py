#!/usr/bin/env python3
"""App-Ablage – Desktop-Widget im Stil der Proxmox-Widgets (Milchglas, kontinuierliche Ecken).

Sitzt direkt unter den Proxmox-Widgets. Klick startet eine App.
Apps hinzufügen: per Drag & Drop (.desktop-Dateien, z. B. aus dem Whisker-Menü oder Thunar)
oder per Rechtsklick → „App hinzufügen…“. Rechtsklick auf eine App → „Entfernen“.

Config: ~/.config/goldengate/app-widget.ini
Usage:  app_widget.py                  Desktop-Widget
        app_widget.py --preview a.png  Vorschau auf dem aktuellen Wallpaper rendern
"""
import configparser
import math
import os
import sys
import urllib.parse

import cairo
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

# Stil-Primitiven des Proxmox-Widgets wiederverwenden, damit alles exakt gleich aussieht
for _d in (os.path.dirname(os.path.abspath(__file__)), os.path.expanduser("~/.local/share/pve-widget")):
    if os.path.isfile(os.path.join(_d, "pve_widget.py")):
        sys.path.insert(0, _d)
        break
import pve_widget as pw  # noqa: E402

CONFIG = os.path.expanduser("~/.config/goldengate/app-widget.ini")
PVE_CONFIG = os.path.expanduser("~/.config/pve-widget/config.ini")

COLS = 5
ICON = 44
ROW_H = 76            # Icon + Name
HEAD = 44             # Kopfzeile


# ----------------------------------------------------------------------------- config
def load():
    cp = configparser.ConfigParser()
    cp.read(CONFIG)
    apps = [a for a in cp.get("apps", "list", fallback="").split(";") if a]
    pve = configparser.ConfigParser()
    has_pve = bool(pve.read(PVE_CONFIG))
    w = pve["widget"] if pve.has_section("widget") else {}
    # ohne Proxmox-Widget sitzt die Ablage selbst oben rechts
    below = 2 * pw.S + 2 * pw.GAP if has_pve else 0
    return {
        "apps": apps,
        "theme": w.get("theme", "dark"),
        "glass": float(w.get("glass", 0.72)),
        # gleiche Ausrichtung wie die Proxmox-Karten, direkt darunter (2 Reihen + Abstände)
        "x": cp.getint("widget", "x", fallback=int(w.get("x", -24))),
        "y": cp.getint("widget", "y", fallback=int(w.get("y", 36)) + below),
    }


def save(cfg):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    cp = configparser.ConfigParser()
    cp.read(CONFIG)
    if not cp.has_section("apps"):
        cp.add_section("apps")
    cp.set("apps", "list", ";".join(cfg["apps"]))
    with open(CONFIG, "w") as f:
        f.write("# Apps im Widget (Desktop-IDs, Reihenfolge = Anzeige)\n")
        cp.write(f)


def app_info(app_id):
    try:
        return Gio.DesktopAppInfo.new(app_id)
    except TypeError:
        return None


# ----------------------------------------------------------------------------- layout
def card_h(n):
    rows = max(1, math.ceil(n / COLS))
    return max(pw.S, HEAD + rows * ROW_H + pw.PAD - 4)


def card_rect(n):
    return (pw.SH, pw.SH, pw.M, card_h(n))


def layout_size(n):
    _, _, w, h = card_rect(n)
    return w + 2 * pw.SH, h + 2 * pw.SH


def tile_rects(n):
    x, y, w, _ = card_rect(n)
    cw = (w - 2 * pw.PAD) / COLS
    out = []
    for i in range(n):
        r, c = divmod(i, COLS)
        out.append((x + pw.PAD + c * cw, y + HEAD + r * ROW_H, cw, ROW_H))
    return out


# ----------------------------------------------------------------------------- drawing
def ic_grid(p, x, y, s, col):
    lw = s * 0.1
    for i in range(2):
        for j in range(2):
            p.rrect(x + s * (0.06 + j * 0.5), y + s * (0.06 + i * 0.5), s * 0.38, s * 0.38, s * 0.1)
            pw._stroke(p, col, lw)


pw.ICONS["grid"] = ic_grid


def icon_surface(info, size, scale):
    gicon = info.get_icon() if info else None
    theme = Gtk.IconTheme.get_default()
    ii = None
    if gicon:
        ii = theme.lookup_by_gicon_for_scale(gicon, size, scale, Gtk.IconLookupFlags.FORCE_SIZE)
    if ii is None:
        ii = theme.lookup_icon_for_scale("application-x-executable", size, scale, Gtk.IconLookupFlags.FORCE_SIZE)
    try:
        return ii.load_surface(None) if ii else None
    except GLib.Error:
        return None


def paint(cr, cfg, icons, frost=None, origin=(0, 0), shadow=None, pressed=None, drop=False):
    T = pw.T
    if shadow is not None:
        cr.set_source_surface(shadow, 0, 0); cr.paint()
    p = pw.Painter(cr, frost, origin, cfg.get("glass", 0.72))
    apps = cfg["apps"]
    x, y, w, h = card_rect(len(apps))
    p.card(x, y, w, h)
    pw.header(p, x, y, "grid", "Apps", T["blue"])
    if drop:   # Ablage-Hinweis beim Ziehen über das Widget
        pw.squircle(cr, x + 3, y + 3, w - 6, h - 6, pw.R - 3)
        p.rgba(T["blue"], 0.9); cr.set_line_width(2); cr.set_dash([6, 5]); cr.stroke(); cr.set_dash([])
    if not apps:
        p.text("Apps hierher ziehen", x + w / 2, y + h / 2 - 4, 13, "SemiBold", T["label2"], align="c")
        p.text("oder Rechtsklick → App hinzufügen", x + w / 2, y + h / 2 + 15, 11, "Medium", T["label3"], align="c")
        return
    for i, (tx, ty, tw, _th) in enumerate(tile_rects(len(apps))):
        info = app_info(apps[i])
        surf = icons.get(apps[i])
        ix, iy = tx + (tw - ICON) / 2, ty + 2
        if surf is not None:
            cr.save()
            cr.set_source_surface(surf, ix, iy)
            cr.paint_with_alpha(0.55 if pressed == i else 1.0)
            cr.restore()
        name = info.get_display_name() if info else apps[i].removesuffix(".desktop")
        p.text(name, tx + tw / 2, ty + ICON + 8, 11, "Medium", T["label"], align="c", width=tw - 6)


# ----------------------------------------------------------------------------- Vorschau
def preview(path, cfg, screen=(1728, 1084), scale=2):
    n = len(cfg["apps"])
    w, h = layout_size(n)
    ox, oy = screen[0] - w + cfg["x"] + pw.SH, cfg["y"] - pw.SH
    wp = pw.current_wallpaper()
    sharp, frost = pw.make_backdrop(wp, *screen, scale) if wp else (None, None)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(w * scale), int(h * scale))
    surf.set_device_scale(scale, scale)
    cr = cairo.Context(surf)
    if sharp:
        cr.set_source_surface(sharp, -ox, -oy); cr.get_source().set_extend(cairo.EXTEND_PAD); cr.paint()
    icons = {a: icon_surface(app_info(a), ICON, scale) for a in cfg["apps"]}
    for s in icons.values():
        if s is not None:
            s.set_device_scale(scale, scale)
    x, y, cw, ch = card_rect(n)
    paint(cr, cfg, icons, frost, (ox, oy), pw.shadow_surface([("apps", x, y, cw, ch)], w, h, scale))
    surf.write_to_png(path)


# ----------------------------------------------------------------------------- Widget
class Widget(Gtk.Window):
    def __init__(self, cfg):
        super().__init__(title="App-Ablage")
        self.cfg = cfg
        self.icons, self.frost, self.shadow = {}, None, None
        self.wp_key = self.shadow_key = None
        self.pos = (0, 0)
        self.pressed = None
        self.drop = False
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
        self.area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                             Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.area.connect("draw", self.on_draw)
        self.area.connect("button-press-event", self.on_press)
        self.area.connect("button-release-event", self.on_release)
        self.area.connect("motion-notify-event", self.on_motion)
        self.add(self.area)
        # Drag & Drop von .desktop-Dateien
        self.area.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY | Gdk.DragAction.LINK)
        self.area.drag_dest_add_uri_targets()
        self.area.drag_dest_add_text_targets()
        self.area.connect("drag-data-received", self.on_drop)
        self.area.connect("drag-motion", lambda *_a: self._set_drop(True) or False)
        self.area.connect("drag-leave", lambda *_a: self._set_drop(False))
        self.connect("destroy", Gtk.main_quit)
        Gio.AppInfoMonitor.get().connect("changed", lambda *_a: self.reload_icons())
        self.relayout()
        self.show_all()
        self.update_backdrop()
        GLib.timeout_add_seconds(10, self.tick)
        # Live-Resize (z. B. RDP-Fenster): sofort an den neuen Rand rücken
        scr = Gdk.Screen.get_default()
        for sig in ("size-changed", "monitors-changed"):
            scr.connect(sig, lambda *_: GLib.timeout_add(250, lambda: self.tick() and False))

    # ---------- Darstellung
    def monitor(self):
        d = self.get_display()
        return d.get_primary_monitor() or d.get_monitor(0)

    def tick(self):
        self.update_backdrop()
        self.relayout()
        return True

    def update_backdrop(self):
        mon = self.monitor()
        g = mon.get_geometry()
        wp = pw.current_wallpaper()
        key = (wp, os.path.getmtime(wp) if wp else 0, g.width, g.height, mon.get_scale_factor())
        if key != self.wp_key:
            self.wp_key = key
            try:
                self.frost = pw.make_backdrop(wp, g.width, g.height, mon.get_scale_factor())[1] if wp else None
            except Exception as e:
                print("Wallpaper:", e, file=sys.stderr)
                self.frost = None
            self.area.queue_draw()

    def reload_icons(self):
        scale = self.monitor().get_scale_factor()
        self.icons = {}
        for a in self.cfg["apps"]:
            s = icon_surface(app_info(a), ICON, scale)
            if s is not None:
                s.set_device_scale(scale, scale)
            self.icons[a] = s
        self.area.queue_draw()

    def relayout(self):
        n = len(self.cfg["apps"])
        w, h = layout_size(n)
        mon = self.monitor()
        g, r = mon.get_geometry(), mon.get_workarea()
        cx, cy = self.cfg["x"], self.cfg["y"]
        x = cx + pw.SH if cx >= 0 else r.x + r.width - w + cx + pw.SH
        y = cy - pw.SH if cy >= 0 else r.y + r.height - h + cy + pw.SH
        self.pos = (x - g.x, y - g.y)
        key = (n, mon.get_scale_factor())
        if key != self.shadow_key:
            self.shadow_key = key
            _x, _y, cw, ch = card_rect(n)
            self.shadow = pw.shadow_surface([("apps", _x, _y, cw, ch)], w, h, mon.get_scale_factor())
            self.reload_icons()
        self.area.set_size_request(w, h)
        self.resize(w, h)
        self.move(x, y)

    def on_draw(self, _w, cr):
        cr.set_operator(cairo.OPERATOR_SOURCE); cr.set_source_rgba(0, 0, 0, 0); cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        paint(cr, self.cfg, self.icons, self.frost, self.pos, self.shadow, self.pressed, self.drop)

    def _set_drop(self, v):
        if self.drop != v:
            self.drop = v
            self.area.queue_draw()

    # ---------- Bedienung
    def hit(self, x, y):
        for i, (tx, ty, tw, th) in enumerate(tile_rects(len(self.cfg["apps"]))):
            if tx <= x < tx + tw and ty <= y < ty + th:
                return i
        return None

    def in_card(self, x, y):
        cx, cy, cw, ch = card_rect(len(self.cfg["apps"]))
        return cx <= x < cx + cw and cy <= y < cy + ch

    def on_press(self, _w, ev):
        if ev.type != Gdk.EventType.BUTTON_PRESS or not self.in_card(ev.x, ev.y):
            return False
        i = self.hit(ev.x, ev.y)
        if ev.button == 1 and i is not None:
            self.pressed = i
            self.area.queue_draw()
        elif ev.button == 3:
            self.menu(ev, i)
        return True

    def on_motion(self, _w, ev):
        if self.pressed is not None and self.hit(ev.x, ev.y) != self.pressed:
            self.pressed = None
            self.area.queue_draw()
        return False

    def on_release(self, _w, ev):
        i, self.pressed = self.pressed, None
        self.area.queue_draw()
        if ev.button == 1 and i is not None and self.hit(ev.x, ev.y) == i:
            self.launch(self.cfg["apps"][i])
        return True

    def launch(self, app_id):
        info = app_info(app_id)
        if not info:
            return
        try:
            info.launch([], Gdk.Display.get_default().get_app_launch_context())
        except GLib.Error as e:
            print(f"Start fehlgeschlagen: {e.message}", file=sys.stderr)

    def menu(self, ev, i):
        m = Gtk.Menu()
        if i is not None:
            name = (app_info(self.cfg["apps"][i]) or Gio.DesktopAppInfo()).get_display_name() if app_info(self.cfg["apps"][i]) else self.cfg["apps"][i]
            it = Gtk.MenuItem(label=f"„{name}“ öffnen"); it.connect("activate", lambda *_a: self.launch(self.cfg["apps"][i])); m.append(it)
            if i > 0:
                it = Gtk.MenuItem(label="Nach links"); it.connect("activate", lambda *_a: self.move_app(i, -1)); m.append(it)
            if i < len(self.cfg["apps"]) - 1:
                it = Gtk.MenuItem(label="Nach rechts"); it.connect("activate", lambda *_a: self.move_app(i, 1)); m.append(it)
            it = Gtk.MenuItem(label="Entfernen"); it.connect("activate", lambda *_a: self.remove_app(i)); m.append(it)
            m.append(Gtk.SeparatorMenuItem())
        it = Gtk.MenuItem(label="App hinzufügen…"); it.connect("activate", lambda *_a: self.choose_app()); m.append(it)
        m.show_all()
        m.attach_to_widget(self.area, None)
        m.popup_at_pointer(ev)

    def add_app(self, app_id):
        if app_id and app_info(app_id) and app_id not in self.cfg["apps"]:
            self.cfg["apps"].append(app_id)
            save(self.cfg)
            self.shadow_key = None
            self.relayout()

    def remove_app(self, i):
        del self.cfg["apps"][i]
        save(self.cfg)
        self.shadow_key = None
        self.relayout()

    def move_app(self, i, d):
        a = self.cfg["apps"]
        a[i], a[i + d] = a[i + d], a[i]
        save(self.cfg)
        self.reload_icons()

    def choose_app(self):
        dlg = Gtk.AppChooserDialog.new_for_content_type(None, Gtk.DialogFlags.MODAL, "application/octet-stream")
        dlg.set_title("App zur Ablage hinzufügen")
        wdg = dlg.get_widget()
        wdg.set_show_all(True)
        wdg.set_show_default(False)
        wdg.set_show_recommended(False)
        wdg.set_show_fallback(False)
        wdg.set_show_other(True)
        dlg.set_heading("App auswählen")
        if dlg.run() == Gtk.ResponseType.OK:
            info = dlg.get_app_info()
            if info and info.get_id():
                self.add_app(info.get_id())
        dlg.destroy()

    def on_drop(self, _w, ctx, _x, _y, data, _info, time_):
        self._set_drop(False)
        uris = data.get_uris() or [u for u in (data.get_text() or "").split() if u]
        for u in uris:
            path = urllib.parse.unquote(urllib.parse.urlparse(u).path) if u.startswith("file:") else u
            if not path.endswith(".desktop"):
                continue
            base = os.path.basename(path)
            app_id = base if app_info(base) else None
            if app_id is None and os.path.isfile(path):
                # .desktop außerhalb der Suchpfade: Kopie in ~/.local/share/applications anlegen
                dest = os.path.expanduser(f"~/.local/share/applications/{base}")
                if not os.path.exists(dest):
                    with open(path) as src, open(dest, "w") as dst:
                        dst.write(src.read())
                app_id = base if app_info(base) else None
            self.add_app(app_id)
        Gtk.drag_finish(ctx, True, False, time_)


def main():
    cfg = load()
    pw.set_theme(cfg["theme"])
    if "--preview" in sys.argv:
        preview(sys.argv[sys.argv.index("--preview") + 1], cfg)
        return
    Widget(cfg)
    Gtk.main()


if __name__ == "__main__":
    main()
