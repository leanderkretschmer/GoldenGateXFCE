#!/usr/bin/env python3
"""GoldenGateXFCE – Wallpaper-Fenster für sehr breite Mehrschirm-Sitzungen.

xfdesktop 4.20 zeichnet nichts mehr, wenn der Bildschirmverbund breiter/höher als 8192 px ist
(z. B. xrdp mit drei 5K-Monitoren, ohne RandR 1.5 → „ein“ Monitor). Dann übernimmt dieser Dienst:
er beendet xfdesktop und legt pro Monitor ein Hintergrundfenster an. Wird der Verbund wieder
kleiner, startet er xfdesktop neu und blendet sich aus.

Folgt dem Wallpaper aus goldengate_wall (Hell/Dunkel-Regler, Auto) über xfconf-Änderungen.
"""
import os
import subprocess
import sys

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import goldengate_wall as gw  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
LIMIT = 8192


def too_big():
    d = Gdk.Display.get_default()
    W = H = 0
    for i in range(d.get_n_monitors()):
        m = d.get_monitor(i)
        g, s = m.get_geometry(), m.get_scale_factor()
        W, H = max(W, (g.x + g.width) * s), max(H, (g.y + g.height) * s)
    return W > LIMIT or H > LIMIT


def screen_px():
    d = Gdk.Display.get_default()
    W = H = 0
    for i in range(d.get_n_monitors()):
        m = d.get_monitor(i)
        g, s = m.get_geometry(), m.get_scale_factor()
        W, H = max(W, (g.x + g.width) * s), max(H, (g.y + g.height) * s)
    return W, H


def xfdesktop_size():
    """Größe des xfdesktop-Desktopfensters in physischen Pixeln (None, wenn keins da ist)."""
    try:
        out = subprocess.run(["xwininfo", "-root", "-tree"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in out.splitlines():
        if '("xfdesktop" "Xfdesktop")' in line and "+0+0" in line:
            try:
                w, h = line.split(")")[-1].split()[0].split("+")[0].split("x")
                w, h = int(w), int(h)
            except (IndexError, ValueError):
                continue
            if w > 100 and h > 100:
                return w, h
    return None


def spawn(cmd):
    try:
        subprocess.Popen(cmd, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


class Backdrop(Gtk.Window):
    def __init__(self, mon):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.mon = mon
        self.surf = None
        self.set_title("GoldenGate Hintergrund")
        self.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_below(True)
        self.set_accept_focus(False)
        self.stick()
        self.set_app_paintable(True)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("draw", self.on_draw)
        self.connect("button-press-event", self.on_press)
        self.connect("map-event", lambda *_: GLib.idle_add(self.to_bottom))
        self.place()

    def place(self):
        g = self.mon.get_geometry()
        self.move(g.x, g.y)
        self.set_size_request(g.width, g.height)
        self.resize(g.width, g.height)

    def to_bottom(self):
        if self.get_window():
            self.get_window().lower()  # unter die Widgets
        return False

    def load(self, path):
        try:
            s = self.mon.get_scale_factor()
            g = self.mon.get_geometry()
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, g.width * s, g.height * s, False)
            self.surf = Gdk.cairo_surface_create_from_pixbuf(pb, s, None)
        except GLib.Error as e:
            print("Hintergrund:", e.message, file=sys.stderr)
            self.surf = None
        self.queue_draw()

    def on_draw(self, _w, cr):
        if self.surf:
            cr.set_source_surface(self.surf, 0, 0)
        else:
            cr.set_source_rgb(0.08, 0.08, 0.1)
        cr.paint()
        return True

    def on_press(self, _w, ev):
        if ev.button != 3:
            return False
        m = Gtk.Menu()
        for label, cmd in (("Launchpad", [os.path.join(HERE, "launchpad-toggle")]),
                           ("Kontrollzentrum", [os.path.join(HERE, "controlcenter-toggle")]),
                           ("Terminal öffnen", ["xfce4-terminal"]),
                           ("Dateien (Finder)", ["thunar", os.path.expanduser("~")])):
            it = Gtk.MenuItem(label=label)
            it.connect("activate", lambda _i, c=cmd: spawn(c))
            m.append(it)
        m.show_all()
        m.attach_to_widget(self, None)
        m.popup_at_pointer(ev)
        return True


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.goldengate.DesktopBackground", flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.wins = []
        self.active = False
        self.bus = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.hold()
        # Live-Resize (RDP-Fenster ziehen): viele Ereignisse hintereinander → erst nach Ruhe reagieren
        self._debounce = None
        Gdk.Screen.get_default().connect("monitors-changed", self.on_resize)
        Gdk.Screen.get_default().connect("size-changed", self.on_resize)
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self.bus.signal_subscribe("org.xfce.Xfconf", "org.xfce.Xfconf", "PropertyChanged", "/org/xfce/Xfconf",
                                      None, Gio.DBusSignalFlags.NONE, self.on_prop)
        except GLib.Error:
            pass
        self.sync()
        GLib.timeout_add(4000, self.check_xfdesktop)

    def do_activate(self):
        pass

    def on_prop(self, _c, _s, _p, _i, _sig, params):
        channel, prop = params.unpack()[:2]
        if channel == "xfce4-desktop" and prop.endswith("/last-image") and self.active:
            GLib.idle_add(self.reload)

    def sync(self):
        """Je nach Bildschirmgröße selbst zeichnen oder xfdesktop überlassen."""
        if too_big():
            if not self.active:
                subprocess.run(["xfdesktop", "--quit"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.active = True
            self.rebuild()
        elif self.active:
            self.active = False
            for w in self.wins:
                w.destroy()
            self.wins = []
            spawn(["xfdesktop"])
        else:
            # RDP-Neuverbindung mit anderer Auflösung: xfdesktop (ohne RandR 1.5) behält die alte
            # Fenstergröße → schwarze Ränder. Prüfen und xfdesktop ggf. neu starten.
            GLib.timeout_add(300, self.check_xfdesktop)
        self.wake_wallpaper()
        return False

    def on_resize(self, *_):
        if self._debounce:
            GLib.source_remove(self._debounce)
        self._debounce = GLib.timeout_add(700, self._resized)

    def _resized(self):
        self._debounce = None
        self.sync()
        return False

    def check_xfdesktop(self, tries=[0]):
        scr = screen_px()
        size = xfdesktop_size()
        if size is None:  # (noch) kein Desktop-Fenster – evtl. startet es gerade
            tries[0] += 1
            if tries[0] <= 3:
                return True
            spawn(["xfdesktop"])
        elif size != scr:
            print(f"xfdesktop {size[0]}x{size[1]} ≠ Bildschirm {scr[0]}x{scr[1]} – Neustart", file=sys.stderr)
            # sofort neu starten – xfdesktop zieht das bisherige Bild selbst auf die neue Größe;
            # das passgenaue Bild rendert dynamic-wallpaper danach im Hintergrund.
            # Nur wenn die Datei fehlt, vorher rendern (sonst zeigt xfdesktop bloß die Farbe).
            cur = subprocess.run(["xfconf-query", "-c", "xfce4-desktop", "-p",
                                  "/backdrop/screen0/monitorX11-1/workspace0/last-image"],
                                 capture_output=True, text=True).stdout.strip()
            if cur and not os.path.isfile(cur):
                try:
                    gw.apply(gw.render(*gw.current()))
                except Exception as e:
                    print("Hintergrund:", e, file=sys.stderr)
            subprocess.run(["xfdesktop", "--quit"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            GLib.timeout_add(500, lambda: spawn(["xfdesktop"]) or False)
        tries[0] = 0
        return False

    def wake_wallpaper(self):
        """dynamic-wallpaper sofort neu rendern lassen (neue Auflösung)."""
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                args = open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0")
            except OSError:
                continue
            if any(a.endswith(b"goldengate/dynamic-wallpaper") for a in args[:3]) and \
                    not any(a.startswith(b"--") for a in args[1:] if a):
                try:
                    os.kill(int(pid), 10)  # SIGUSR1
                except OSError:
                    pass

    def rebuild(self):
        disp = Gdk.Display.get_default()
        mons = [disp.get_monitor(i) for i in range(disp.get_n_monitors())]
        # vorhandene Fenster weiterverwenden: neu gemappte Fenster lägen sonst über den Widgets
        while len(self.wins) > len(mons):
            self.wins.pop().destroy()
        for w, m in zip(self.wins, mons):
            w.mon = m
            w.place()
        for m in mons[len(self.wins):]:
            w = Backdrop(m)
            self.add_window(w)
            w.show_all()
            self.wins.append(w)
        self.reload()

    def reload(self):
        try:
            cfg, mix = gw.current()
            path = gw.render(cfg, mix, size=gw.screen_size())  # nur Monitorbild, kein Gesamtbild nötig
        except Exception as e:
            print("Hintergrund:", e, file=sys.stderr)
            return False
        # aktuell gesetztes Bild bevorzugen (Regler im Kontrollzentrum setzt es direkt)
        for w in self.wins:
            name = w.mon.get_model() or ""
            p = subprocess.run(["xfconf-query", "-c", "xfce4-desktop", "-p",
                                f"/backdrop/screen0/monitor{name}/workspace0/last-image"],
                               capture_output=True, text=True).stdout.strip()
            w.load(p if p and os.path.isfile(p) and "-span" not in p else path)
        return False


if __name__ == "__main__":
    sys.exit(App().run(sys.argv[:1]))
