#!/usr/bin/env python3
"""Spotlight-artige Suche für XFCE: Apps, Rechner, Websuche.

Erneuter Aufruf schließt das Fenster wieder (Toggle). Esc oder Klick daneben schließt.
"""
import ast
import os
import operator
import re
import sys
import urllib.parse

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkX11, Gio, GLib, Gtk, Pango  # noqa: E402

APP_ID = "de.goldengate.Spotlight"
WIDTH = 680
MAX_ROWS = 8

CSS = b"""
window.spotlight { background: transparent; }
.sl-box {
  background: rgba(32, 32, 38, 0.97);
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 22px;
  box-shadow: 0 18px 50px rgba(0, 0, 0, 0.45), inset 0 1px rgba(255, 255, 255, 0.08);
  padding: 6px;
}
.sl-search { padding: 8px 10px 8px 14px; }
.sl-search image { color: rgba(255, 255, 255, 0.55); }
.sl-entry, .sl-entry:focus {
  background: transparent; border: none; box-shadow: none; outline: none;
  color: #ffffff; caret-color: #ffffff;
  font-family: "Inter"; font-size: 22px; font-weight: 300;
  padding: 4px 0; min-height: 0;
}
.sl-entry selection { background: rgba(10, 132, 255, 0.55); }
.sl-sep { background: rgba(255, 255, 255, 0.10); min-height: 1px; margin: 4px 8px 6px 8px; }
.sl-section {
  color: rgba(255, 255, 255, 0.45); font-family: "Inter"; font-size: 11px; font-weight: 600;
  padding: 6px 14px 4px 14px;
}
list.sl-list, list.sl-list row { background: transparent; }
list.sl-list row { border-radius: 12px; padding: 6px 10px; margin: 0 2px; outline: none; }
list.sl-list row:hover { background: transparent; }
list.sl-list row:selected { background: rgba(10, 132, 255, 0.92); }
.sl-title { color: #ffffff; font-family: "Inter"; font-size: 14px; font-weight: 500; }
.sl-sub { color: rgba(255, 255, 255, 0.55); font-family: "Inter"; font-size: 12px; }
list.sl-list row:selected .sl-sub { color: rgba(255, 255, 255, 0.85); }
.sl-hint { color: rgba(255, 255, 255, 0.40); font-family: "Inter"; font-size: 11px; padding: 6px 14px 4px 14px; }
"""

# ---------- Rechner (nur Arithmetik, kein eval) ----------
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
        ast.FloorDiv: operator.floordiv, ast.USub: operator.neg, ast.UAdd: operator.pos}


def _calc(node):
    if isinstance(node, ast.Expression):
        return _calc(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _calc(node.left), _calc(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("zu groß")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_calc(node.operand))
    raise ValueError("kein Rechenausdruck")


def calculate(text):
    t = text.strip().replace(",", ".").replace("×", "*").replace("÷", "/").replace("^", "**")
    if not re.fullmatch(r"[\d\s.+\-*/%()]+", t) or not re.search(r"\d\s*[-+*/%]", t):
        return None
    try:
        val = _calc(ast.parse(t, mode="eval"))
    except Exception:
        return None
    if isinstance(val, float):
        if val != val or val in (float("inf"), float("-inf")):
            return None
        val = round(val, 10)
        if val.is_integer():
            val = int(val)
    s = f"{val:,}".replace(",", " ") if isinstance(val, int) else str(val).replace(".", ",")
    return s


# ---------- App-Suche ----------
def score(app, q):
    name = (app.get_display_name() or "").lower()
    if not q:
        return None
    if name == q:
        return 0
    if name.startswith(q):
        return 1
    if any(w.startswith(q) for w in re.split(r"[\s\-_.()]+", name)):
        return 2
    if q in name:
        return 3
    extra = " ".join(filter(None, [
        app.get_description() or "", app.get_executable() or "", app.get_id() or "",
        " ".join(app.get_keywords() or []) if hasattr(app, "get_keywords") else "",
        app.get_generic_name() or "" if hasattr(app, "get_generic_name") else "",
    ])).lower()
    if q in extra:
        return 4
    # Fuzzy: alle Buchstaben in Reihenfolge im Namen
    it = iter(name)
    if len(q) >= 3 and all(c in it for c in q):
        return 5
    return None


class Row(Gtk.ListBoxRow):
    def __init__(self, kind, title, subtitle="", gicon=None, icon_name=None, payload=None):
        super().__init__()
        self.kind, self.payload = kind, payload
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        img = Gtk.Image.new_from_gicon(gicon, Gtk.IconSize.DND) if gicon else \
            Gtk.Image.new_from_icon_name(icon_name or "application-x-executable", Gtk.IconSize.DND)
        img.set_pixel_size(32)
        box.pack_start(img, False, False, 0)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, valign=Gtk.Align.CENTER)
        t = Gtk.Label(label=title, xalign=0, ellipsize=Pango.EllipsizeMode.END)
        t.get_style_context().add_class("sl-title")
        texts.pack_start(t, False, False, 0)
        if subtitle:
            s = Gtk.Label(label=subtitle, xalign=0, ellipsize=Pango.EllipsizeMode.END)
            s.get_style_context().add_class("sl-sub")
            texts.pack_start(s, False, False, 0)
        box.pack_start(texts, True, True, 0)
        self.add(box)


class Spotlight(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.win = None

    # zweiter Aufruf -> schließen (Toggle)
    def do_activate(self):
        if self.win:
            self.quit()
            return
        self.build()

    def build(self):
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self.apps = sorted((a for a in Gio.AppInfo.get_all() if a.should_show()),
                           key=lambda a: (a.get_display_name() or "").lower())

        w = self.win = Gtk.ApplicationWindow(application=self)
        w.set_title("Suche")
        w.get_style_context().add_class("spotlight")
        w.set_decorated(False)
        w.set_resizable(False)
        w.set_skip_taskbar_hint(True)
        w.set_skip_pager_hint(True)
        w.set_keep_above(True)
        w.set_type_hint(Gdk.WindowTypeHint.DIALOG)
        screen = w.get_screen()
        visual = screen.get_rgba_visual()
        if visual and screen.is_composited():
            w.set_visual(visual)
        w.set_app_paintable(True)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.set_margin_top(30); outer.set_margin_bottom(40)
        outer.set_margin_start(40); outer.set_margin_end(40)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.get_style_context().add_class("sl-box")
        box.set_size_request(WIDTH, -1)
        outer.pack_start(box, False, False, 0)
        w.add(outer)

        search = Gtk.Box(spacing=10)
        search.get_style_context().add_class("sl-search")
        icon = Gtk.Image.new_from_icon_name("system-search-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        icon.set_pixel_size(22)
        search.pack_start(icon, False, False, 0)
        self.entry = Gtk.Entry(placeholder_text="Spotlight-Suche")
        self.entry.get_style_context().add_class("sl-entry")
        self.entry.set_has_frame(False)
        search.pack_start(self.entry, True, True, 0)
        box.pack_start(search, False, False, 0)

        self.results = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        sep = Gtk.Box(); sep.get_style_context().add_class("sl-sep")
        self.results.pack_start(sep, False, False, 0)
        self.section = Gtk.Label(xalign=0); self.section.get_style_context().add_class("sl-section")
        self.results.pack_start(self.section, False, False, 0)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.BROWSE)
        self.list.get_style_context().add_class("sl-list")
        self.list.set_activate_on_single_click(True)
        self.list.connect("row-activated", lambda _l, r: self.launch_row(r))
        self.results.pack_start(self.list, False, False, 0)
        hint = Gtk.Label(label="↩ öffnen    ↑↓ auswählen    esc schließen", xalign=0)
        hint.get_style_context().add_class("sl-hint")
        self.results.pack_start(hint, False, False, 0)
        box.pack_start(self.results, False, False, 0)

        self.entry.connect("changed", self.on_changed)
        self.entry.connect("activate", lambda _e: self.launch_row(self.list.get_selected_row()))
        w.connect("key-press-event", self.on_key)
        w.connect("focus-out-event", self.on_focus_out)
        w.connect("draw", self.on_draw)

        w.show_all()
        self.results.hide()
        self.place()
        GLib.idle_add(self.grab)
        if os.environ.get("SPOTLIGHT_TEST_QUERY"):
            self.entry.set_text(os.environ["SPOTLIGHT_TEST_QUERY"])

    def on_draw(self, _w, cr):
        cr.set_source_rgba(0, 0, 0, 0)
        import cairo
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        return False

    def place(self):
        w = self.win
        disp = Gdk.Display.get_default()
        mon = disp.get_primary_monitor() or disp.get_monitor(0)
        geo = mon.get_geometry()
        ww, _ = w.get_size()
        w.move(geo.x + (geo.width - ww) // 2, geo.y + int(geo.height * 0.20))

    def grab(self):
        gw = self.win.get_window()
        ts = GdkX11.x11_get_server_time(gw) if isinstance(gw, GdkX11.X11Window) else Gdk.CURRENT_TIME
        self.win.present_with_time(ts)
        gw.focus(ts)
        self.entry.grab_focus()
        return False

    def on_focus_out(self, *_a):
        GLib.timeout_add(120, self._maybe_quit)

    def _maybe_quit(self):
        if self.win and not self.win.is_active():
            self.quit()
        return False

    def on_key(self, _w, ev):
        k = ev.keyval
        if k == Gdk.KEY_Escape:
            if self.entry.get_text():
                self.entry.set_text("")
            else:
                self.quit()
            return True
        if k in (Gdk.KEY_Down, Gdk.KEY_Up, Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            rows = self.list.get_children()
            if not rows:
                return True
            cur = self.list.get_selected_row()
            i = rows.index(cur) if cur in rows else -1
            step = -1 if k in (Gdk.KEY_Up, Gdk.KEY_ISO_Left_Tab) else 1
            nxt = rows[(i + step) % len(rows)]
            self.list.select_row(nxt)
            return True
        return False

    def on_changed(self, entry):
        q = entry.get_text().strip()
        for c in self.list.get_children():
            self.list.remove(c)
        if not q:
            self.results.hide()
            self.win.resize(1, 1)
            return
        rows, section = [], "Programme"
        calc = calculate(q)
        if calc is not None:
            rows.append(Row("calc", f"= {calc}", "Ergebnis kopieren", icon_name="accessories-calculator",
                            payload=calc.replace(" ", "")))
            section = "Rechner"
        ql = q.lower()
        hits = [(s, a) for a in self.apps if (s := score(a, ql)) is not None]
        if any(sc <= 3 for sc, _a in hits):
            hits = [h for h in hits if h[0] <= 4]
        hits.sort(key=lambda x: (x[0], len(x[1].get_display_name() or ""), (x[1].get_display_name() or "").lower()))
        for _s, a in hits[:MAX_ROWS - len(rows) - 1]:
            sub = a.get_description() or (a.get_generic_name() if hasattr(a, "get_generic_name") else "") or ""
            rows.append(Row("app", a.get_display_name(), sub, gicon=a.get_icon(), payload=a))
        if not hits and calc is None:
            section = "Keine Programme gefunden"
        rows.append(Row("web", f"„{q}“ im Web suchen", "DuckDuckGo im Standardbrowser",
                        icon_name="web-browser", payload=q))
        for r in rows:
            self.list.add(r)
        self.section.set_text(section)
        self.results.show_all()
        self.list.select_row(rows[0])
        self.win.resize(1, 1)

    def launch_row(self, row):
        if row is None:
            return
        try:
            if row.kind == "app":
                ctx = Gdk.Display.get_default().get_app_launch_context()
                row.payload.launch([], ctx)
            elif row.kind == "calc":
                cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
                cb.set_text(row.payload, -1)
                cb.store()
            elif row.kind == "web":
                url = "https://duckduckgo.com/?q=" + urllib.parse.quote(row.payload)
                Gio.AppInfo.launch_default_for_uri(url, None)
        except GLib.Error as e:
            print(f"Start fehlgeschlagen: {e.message}", file=sys.stderr)
        self.quit()


if __name__ == "__main__":
    GLib.set_prgname("spotlight")
    sys.exit(Spotlight().run(sys.argv))
