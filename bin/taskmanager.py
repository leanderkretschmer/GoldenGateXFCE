#!/usr/bin/env python3
"""Aktivitätsanzeige für GoldenGateXFCE – Apple-Look, Ansichten wie im Windows-Task-Manager.

Reiter „Prozesse“ (sortierbare Liste, Suche, Task beenden) und „Leistung“
(CPU, Arbeitsspeicher, Datenträger, Netzwerk, NVIDIA-GPUs mit 60-s-Verlauf).
Test ohne Fenster: TASKMGR_TEST_PNG=/pfad.png [TASKMGR_TEST_VIEW=cpu|mem|disk:sda|net:eth0|gpu:0|procs] [TASKMGR_TEST_SCALE=2]
"""
import collections
import math
import os
import signal
import subprocess
import sys
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, GObject, Gtk, Pango  # noqa: E402
import psutil  # noqa: E402

TEST_PNG = os.environ.get("TASKMGR_TEST_PNG")
HIST = 60

# Dunkle Referenzpalette, feste Reihenfolge (validiert gegen #191919)
COL = {"cpu": "#338ced", "mem": "#e76624", "disk": "#00a888", "net": "#d28e05", "gpu": "#e24d8b"}
SURFACE = (0x1c / 255, 0x1c / 255, 0x21 / 255)
TEXT = (0.94, 0.94, 0.94)
TEXT2 = (0.61, 0.61, 0.63)
GRID = (1, 1, 1, 0.07)

CSS = b"""
window.tm { background: #141418; }
.tm-toolbar { padding: 10px 14px; background: #1b1b20; border-bottom: 1px solid rgba(255,255,255,0.06); }
.tm-title { font-family: "Inter"; font-weight: 600; font-size: 14px; color: #efefef; }
.tm-seg { background: rgba(255,255,255,0.07); border-radius: 9px; padding: 2px; }
.tm-seg button { background: transparent; border: none; box-shadow: none; border-radius: 7px;
  padding: 3px 16px; color: rgba(255,255,255,0.75); font-family: "Inter"; font-size: 12px; min-height: 0; }
.tm-seg button:checked { background: rgba(255,255,255,0.16); color: #ffffff; }
.tm-search { background: rgba(255,255,255,0.07); border: none; border-radius: 8px; box-shadow: none;
  color: #fff; font-family: "Inter"; font-size: 12px; min-height: 26px; }
.tm-side { background: #18181c; border-right: 1px solid rgba(255,255,255,0.06); padding: 8px; }
.tm-side row { border-radius: 10px; padding: 6px 8px; margin-bottom: 2px; background: transparent; }
.tm-side row:selected { background: rgba(255,255,255,0.10); }
.tm-side row:hover { background: transparent; }
.tm-side row:selected:hover { background: rgba(255,255,255,0.10); }
.tm-sname { font-family: "Inter"; font-size: 13px; font-weight: 600; color: #efefef; }
.tm-sval { font-family: "Inter"; font-size: 11px; color: #9c9c9c; }
.tm-main { padding: 22px 26px; }
.tm-h1 { font-family: "Inter"; font-size: 24px; font-weight: 600; color: #efefef; }
.tm-model { font-family: "Inter"; font-size: 13px; color: #9c9c9c; }
.tm-cap { font-family: "Inter"; font-size: 11px; color: #9c9c9c; }
.tm-card { background: #1c1c21; border-radius: 14px; border: 1px solid rgba(255,255,255,0.06); padding: 12px; }
.tm-k { font-family: "Inter"; font-size: 11px; color: #9c9c9c; }
.tm-v { font-family: "Inter"; font-size: 17px; font-weight: 500; color: #efefef; }
.tm-v2 { font-family: "Inter"; font-size: 13px; color: #efefef; }
.tm-legend { font-family: "Inter"; font-size: 11px; color: #c8c8c8; }
treeview.tm-procs { background: #141418; color: #e8e8e8; font-family: "Inter"; font-size: 12px; }
treeview.tm-procs:selected { background: #0a84ff; color: #ffffff; }
treeview.tm-procs header button { background: #1b1b20; color: #9c9c9c; border: none;
  border-bottom: 1px solid rgba(255,255,255,0.06); font-family: "Inter"; font-size: 11px; padding: 6px 8px; }
.tm-end { background: rgba(255,69,58,0.16); color: #ff6961; border: none; border-radius: 8px; box-shadow: none;
  font-family: "Inter"; font-size: 12px; padding: 3px 12px; }
.tm-end:disabled { background: rgba(255,255,255,0.05); color: rgba(255,255,255,0.3); }
.tm-status { font-family: "Inter"; font-size: 11px; color: #9c9c9c; padding: 6px 14px; background: #1b1b20;
  border-top: 1px solid rgba(255,255,255,0.06); }
"""


# ---------------------------------------------------------------- Hilfen
def rgb(hexs, a=1.0):
    h = hexs.lstrip("#")
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


def fmt_bytes(n, rate=False):
    units = ["B", "KB", "MB", "GB", "TB"]
    f = float(n)
    i = 0
    while f >= 1024 and i < len(units) - 1:
        f /= 1024
        i += 1
    s = f"{f:.0f}" if f >= 100 or i == 0 else f"{f:.1f}"
    return s.replace(".", ",") + f" {units[i]}" + ("/s" if rate else "")


def fmt_bits(bps):
    units = ["bit/s", "Kbit/s", "Mbit/s", "Gbit/s"]
    f = float(bps) * 8
    i = 0
    while f >= 1000 and i < len(units) - 1:
        f /= 1000
        i += 1
    return (f"{f:.0f}" if f >= 100 or i == 0 else f"{f:.1f}").replace(".", ",") + " " + units[i]


def fmt_dur(sec):
    sec = int(sec)
    d, sec = divmod(sec, 86400)
    h, sec = divmod(sec, 3600)
    m, s = divmod(sec, 60)
    return f"{d}:{h:02d}:{m:02d}:{s:02d}"


def nice_max(v):
    if v <= 0:
        return 1.0
    e = 10 ** math.floor(math.log10(v))
    for m in (1, 2, 5, 10):
        if v <= m * e:
            return m * e
    return 10 * e


def cpu_model():
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return "Prozessor"


def disk_model(name):
    try:
        with open(f"/sys/block/{name}/device/model") as f:
            return f.read().strip()
    except OSError:
        return ""


# ---------------------------------------------------------------- Datenquellen
class Sampler:
    """Sammelt jede Sekunde alle Messwerte; hält 60 s Verlauf je Reihe."""

    def __init__(self):
        self.h = collections.defaultdict(lambda: collections.deque([0.0] * HIST, maxlen=HIST))
        self.info = {}
        self.t_last = time.monotonic()
        psutil.cpu_percent(percpu=True)
        self.disks = [d for d in psutil.disk_io_counters(perdisk=True)
                      if os.path.exists(f"/sys/block/{d}/device") and not d.startswith(("sr", "loop", "ram", "fd"))]
        self.nics = [n for n, st in psutil.net_if_stats().items() if n != "lo" and st.isup]
        self.d_last = psutil.disk_io_counters(perdisk=True)
        self.n_last = psutil.net_io_counters(pernic=True)
        self.gpus = {}
        self.gpu_proc = None
        self._start_gpu()

    # NVIDIA: ein dauerhafter nvidia-smi-Prozess liefert jede Sekunde eine Zeile je GPU
    GPU_Q = "index,name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit,fan.speed,clocks.gr,driver_version"

    def _start_gpu(self):
        try:
            self.gpu_proc = subprocess.Popen(
                ["nvidia-smi", f"--query-gpu={self.GPU_Q}", "--format=csv,noheader,nounits", "-lms", "1000"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        except (OSError, FileNotFoundError):
            self.gpu_proc = None
            return
        os.set_blocking(self.gpu_proc.stdout.fileno(), False)
        # erste Zeilen synchron abwarten, damit die GPU-Liste beim Start feststeht
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline and not self.gpus:
            self._read_gpu()
            time.sleep(0.05)

    def _read_gpu(self):
        if not self.gpu_proc:
            return
        try:
            data = self.gpu_proc.stdout.read()
        except (OSError, TypeError):
            data = None
        if not data:
            return
        for line in data.splitlines():
            f = [x.strip() for x in line.split(",")]
            if len(f) < 11:
                continue

            def num(x):
                try:
                    return float(x)
                except ValueError:
                    return None
            idx = f[0]
            self.gpus[idx] = {"name": f[1], "util": num(f[2]) or 0.0, "mem_used": num(f[3]) or 0.0,
                              "mem_total": num(f[4]) or 0.0, "temp": num(f[5]), "power": num(f[6]),
                              "power_limit": num(f[7]), "fan": num(f[8]), "clock": num(f[9]), "driver": f[10]}

    def tick(self):
        now = time.monotonic()
        dt = max(now - self.t_last, 0.2)
        self.t_last = now

        per = psutil.cpu_percent(percpu=True)
        self.info["cpu_per"] = per
        tot = sum(per) / len(per)
        self.h["cpu"].append(tot)
        for i, p in enumerate(per):
            self.h[f"core{i}"].append(p)
        fr = psutil.cpu_freq()
        self.info["cpu_freq"] = fr.current if fr else None
        self.info["load"] = os.getloadavg()

        vm, sw = psutil.virtual_memory(), psutil.swap_memory()
        self.info["vm"], self.info["swap"] = vm, sw
        self.h["mem"].append((vm.total - vm.available) / vm.total * 100)

        dio = psutil.disk_io_counters(perdisk=True)
        for d in self.disks:
            a, b = self.d_last.get(d), dio.get(d)
            if not (a and b):
                continue
            r = (b.read_bytes - a.read_bytes) / dt
            w = (b.write_bytes - a.write_bytes) / dt
            busy = getattr(b, "busy_time", 0) - getattr(a, "busy_time", 0)
            act = max(0.0, min(100.0, busy / (dt * 1000) * 100))
            self.h[f"disk:{d}"].append(act)
            self.h[f"disk:{d}:r"].append(r)
            self.h[f"disk:{d}:w"].append(w)
        self.d_last = dio

        nio = psutil.net_io_counters(pernic=True)
        for n in self.nics:
            a, b = self.n_last.get(n), nio.get(n)
            if not (a and b):
                continue
            self.h[f"net:{n}:r"].append((b.bytes_recv - a.bytes_recv) / dt)
            self.h[f"net:{n}:s"].append((b.bytes_sent - a.bytes_sent) / dt)
        self.n_last = nio

        self._read_gpu()
        for idx, g in self.gpus.items():
            self.h[f"gpu:{idx}"].append(g["util"])
            self.h[f"gpu:{idx}:mem"].append(g["mem_used"] / g["mem_total"] * 100 if g["mem_total"] else 0)

    def close(self):
        if self.gpu_proc:
            self.gpu_proc.terminate()


# ---------------------------------------------------------------- Diagramm
class Chart(Gtk.DrawingArea):
    """Liniendiagramm mit Fläche, ruhigem Raster und Hover-Fadenkreuz.

    series: Liste von (key, label, farbe, gestrichelt)
    mode: "pct" (0–100 %), "rate" (Bytes/s, autoskaliert), "abs" (feste Obergrenze ymax)
    """

    def __init__(self, sampler, series, mode="pct", ymax=None, unit_fmt=None, height=220, compact=False):
        super().__init__()
        self.s, self.series, self.mode, self.ymax = sampler, series, mode, ymax
        self.unit_fmt = unit_fmt
        self.compact = compact
        self.hover_x = None
        self.set_size_request(-1 if not compact else 60, height)
        if not compact:
            self.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
            self.connect("motion-notify-event", self._motion)
            self.connect("leave-notify-event", self._leave)
        self.connect("draw", self._draw)

    def _motion(self, _w, ev):
        self.hover_x = ev.x
        self.queue_draw()

    def _leave(self, *_a):
        self.hover_x = None
        self.queue_draw()

    def _top(self):
        if self.mode == "pct":
            return 100.0
        if self.mode == "abs":
            return self.ymax or 1.0
        mx = max((max(self.s.h[k]) for k, *_ in self.series), default=0)
        return nice_max(max(mx, 1024))

    def _draw(self, w, cr):
        W, H = w.get_allocated_width(), w.get_allocated_height()
        pad_t = 4 if self.compact else 22
        pad_b = 2 if self.compact else 20
        x0, x1, y0, y1 = 1, W - 1, pad_t, H - pad_b
        top = self._top()

        # Fläche
        cr.set_source_rgb(*SURFACE)
        self._rrect(cr, 0, 0, W, H, 6 if self.compact else 10)
        cr.fill()

        # Raster (zurückhaltend)
        cr.set_line_width(1)
        cr.set_source_rgba(*GRID)
        rows = 2 if self.compact else 4
        cols = 0 if self.compact else 6
        for i in range(1, rows):
            y = round(y0 + (y1 - y0) * i / rows) + 0.5
            cr.move_to(x0, y); cr.line_to(x1, y)
        for i in range(1, cols):
            x = round(x0 + (x1 - x0) * i / cols) + 0.5
            cr.move_to(x, y0); cr.line_to(x, y1)
        cr.stroke()
        cr.rectangle(x0 + 0.5, y0 + 0.5, x1 - x0 - 1, y1 - y0 - 1)
        cr.set_source_rgba(1, 1, 1, 0.10)
        cr.stroke()

        def pts(key):
            data = list(self.s.h[key])
            n = len(data)
            return [(x0 + (x1 - x0) * i / (n - 1), y1 - (y1 - y0) * min(v, top) / top) for i, v in enumerate(data)]

        for idx, (key, _label, color, dashed) in enumerate(self.series):
            p = pts(key)
            if idx == 0:   # nur die Hauptreihe bekommt eine Fläche
                cr.move_to(p[0][0], y1)
                for x, y in p:
                    cr.line_to(x, y)
                cr.line_to(p[-1][0], y1)
                cr.close_path()
                cr.set_source_rgba(*rgb(color, 0.16))
                cr.fill()
            cr.set_line_width(1.5 if self.compact else 2)
            cr.set_line_join(1)
            cr.set_dash([5, 4] if dashed else [])
            for i, (x, y) in enumerate(p):
                (cr.move_to if i == 0 else cr.line_to)(x, y)
            cr.set_source_rgba(*rgb(color))
            cr.stroke()
            cr.set_dash([])

        if self.compact:
            return

        # Achsenbeschriftung
        cr.select_font_face("Inter")
        cr.set_font_size(11)
        cr.set_source_rgb(*TEXT2)
        top_lbl = "100 %" if self.mode == "pct" else (self.unit_fmt(top) if self.unit_fmt else f"{top:.0f}")
        ext = cr.text_extents(top_lbl)
        cr.move_to(x1 - ext.width - 2, y0 - 7); cr.show_text(top_lbl)
        cr.move_to(x0 + 2, y1 + 14); cr.show_text("60 Sekunden")
        cr.move_to(x1 - cr.text_extents("0").width - 2, y1 + 14); cr.show_text("0")

        # Hover: Fadenkreuz + Werte
        if self.hover_x is not None and x0 <= self.hover_x <= x1:
            i = round((self.hover_x - x0) / (x1 - x0) * (HIST - 1))
            x = x0 + (x1 - x0) * i / (HIST - 1)
            cr.set_source_rgba(1, 1, 1, 0.35)
            cr.set_line_width(1)
            cr.move_to(round(x) + 0.5, y0); cr.line_to(round(x) + 0.5, y1)
            cr.stroke()
            lines = [f"vor {HIST - 1 - i} s" if i < HIST - 1 else "jetzt"]
            for key, label, color, _d in self.series:
                v = list(self.s.h[key])[i]
                y = y1 - (y1 - y0) * min(v, top) / top
                cr.arc(x, y, 5, 0, 2 * math.pi)          # 2-px-Ring in Flächenfarbe
                cr.set_source_rgb(*SURFACE); cr.fill()
                cr.arc(x, y, 3.5, 0, 2 * math.pi)
                cr.set_source_rgba(*rgb(color)); cr.fill()
                val = f"{v:.0f} %" if self.mode == "pct" else (self.unit_fmt(v) if self.unit_fmt else f"{v:.0f}")
                lines.append(f"{label}: {val}" if label else val)
            cr.set_font_size(12)
            tw = max(cr.text_extents(t).x_advance for t in lines) + 20
            th = 18 * len(lines) + 10
            tx = x + 12 if x + 12 + tw < x1 else x - 12 - tw
            ty = y0 + 8
            self._rrect(cr, tx, ty, tw, th, 8)
            cr.set_source_rgba(0.10, 0.10, 0.12, 0.96); cr.fill_preserve()
            cr.set_source_rgba(1, 1, 1, 0.12); cr.set_line_width(1); cr.stroke()
            for j, t in enumerate(lines):
                cr.set_source_rgb(*(TEXT2 if j == 0 else TEXT))
                cr.move_to(tx + 10, ty + 20 + 18 * j); cr.show_text(t)

    @staticmethod
    def _rrect(cr, x, y, w, h, r):
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()


# ---------------------------------------------------------------- Leistungs-Seiten
def stat(grid, col, row, key, value_lbl, big=True):
    k = Gtk.Label(label=key, xalign=0); k.get_style_context().add_class("tm-k")
    value_lbl.set_xalign(0)
    value_lbl.get_style_context().add_class("tm-v" if big else "tm-v2")
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
    box.pack_start(k, False, False, 0); box.pack_start(value_lbl, False, False, 0)
    grid.attach(box, col, row, 1, 1)


class PerfPage(Gtk.Box):
    def __init__(self, title, model, chart, caption, legend=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.get_style_context().add_class("tm-main")
        head = Gtk.Box(spacing=12)
        t = Gtk.Label(label=title, xalign=0); t.get_style_context().add_class("tm-h1")
        m = Gtk.Label(label=model, xalign=1, ellipsize=Pango.EllipsizeMode.END)
        m.get_style_context().add_class("tm-model")
        head.pack_start(t, False, False, 0); head.pack_end(m, True, True, 0)
        self.pack_start(head, False, False, 0)
        capbox = Gtk.Box(spacing=14)
        c = Gtk.Label(label=caption, xalign=0); c.get_style_context().add_class("tm-cap")
        capbox.pack_start(c, False, False, 0)
        for label, color, dashed in (legend or []):
            capbox.pack_end(self._legend(label, color, dashed), False, False, 0)
        self.pack_start(capbox, False, False, 0)
        self.chart = chart
        self.pack_start(chart, False, False, 0)
        self.grid = Gtk.Grid(column_spacing=34, row_spacing=12)
        self.grid.set_margin_top(10)

    def _legend(self, label, color, dashed):
        box = Gtk.Box(spacing=6)
        da = Gtk.DrawingArea(); da.set_size_request(22, 12)

        def draw(_w, cr):
            cr.set_source_rgba(*rgb(color)); cr.set_line_width(2)
            cr.set_dash([4, 3] if dashed else [])
            cr.move_to(1, 6); cr.line_to(21, 6); cr.stroke()
        da.connect("draw", draw)
        lbl = Gtk.Label(label=label); lbl.get_style_context().add_class("tm-legend")
        box.pack_start(da, False, False, 0); box.pack_start(lbl, False, False, 0)
        return box

    def finish(self, extra=None):
        if extra is not None:
            self.pack_start(extra, False, False, 0)
        self.pack_start(self.grid, False, False, 0)

    def refresh(self):
        self.chart.queue_draw()


class CpuPage(PerfPage):
    def __init__(self, s):
        super().__init__("CPU", cpu_model(), Chart(s, [("cpu", "CPU", COL["cpu"], False)]), "% Auslastung")
        self.s = s
        self.v = {k: Gtk.Label() for k in ("util", "speed", "procs", "threads", "up", "load", "cores")}
        stat(self.grid, 0, 0, "Auslastung", self.v["util"])
        stat(self.grid, 1, 0, "Geschwindigkeit", self.v["speed"])
        stat(self.grid, 2, 0, "Betriebszeit", self.v["up"])
        stat(self.grid, 0, 1, "Prozesse", self.v["procs"])
        stat(self.grid, 1, 1, "Threads", self.v["threads"])
        stat(self.grid, 2, 1, "Last (1/5/15 min)", self.v["load"])
        stat(self.grid, 3, 0, "Logische Prozessoren", self.v["cores"])
        # Kacheln je logischem Prozessor (wie „Logische Prozessoren“ im Windows-Task-Manager)
        n = psutil.cpu_count()
        self.cores = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=10,
                                 min_children_per_line=5, column_spacing=6, row_spacing=6, homogeneous=True)
        self.core_charts = []
        for i in range(n):
            ch = Chart(s, [(f"core{i}", "", COL["cpu"], False)], compact=True, height=46)
            self.core_charts.append(ch)
            self.cores.add(ch)
        self.finish(self.cores)

    def refresh(self):
        super().refresh()
        for ch in self.core_charts:
            ch.queue_draw()
        i = self.s.info
        self.v["util"].set_text(f"{self.s.h['cpu'][-1]:.0f} %")
        f = i.get("cpu_freq")
        self.v["speed"].set_text(f"{f / 1000:.2f} GHz".replace(".", ",") if f else "–")
        self.v["up"].set_text(fmt_dur(time.time() - psutil.boot_time()))
        self.v["procs"].set_text(str(i.get("nprocs", len(psutil.pids()))))
        self.v["threads"].set_text(str(i.get("nthreads", "–")))
        l1, l5, l15 = i["load"]
        self.v["load"].set_text(f"{l1:.2f}  {l5:.2f}  {l15:.2f}".replace(".", ","))
        self.v["cores"].set_text(str(psutil.cpu_count()))


class MemPage(PerfPage):
    def __init__(self, s):
        total = psutil.virtual_memory().total
        super().__init__("Arbeitsspeicher", f"{fmt_bytes(total)} gesamt",
                         Chart(s, [("mem", "Belegt", COL["mem"], False)]), "Speicherauslastung")
        self.s = s
        self.v = {k: Gtk.Label() for k in ("used", "avail", "cached", "buffers", "swap", "pct")}
        stat(self.grid, 0, 0, "In Verwendung", self.v["used"])
        stat(self.grid, 1, 0, "Verfügbar", self.v["avail"])
        stat(self.grid, 2, 0, "Auslastung", self.v["pct"])
        stat(self.grid, 0, 1, "Im Cache", self.v["cached"])
        stat(self.grid, 1, 1, "Puffer", self.v["buffers"])
        stat(self.grid, 2, 1, "Auslagerung (Swap)", self.v["swap"])
        self.finish()

    def refresh(self):
        super().refresh()
        vm, sw = self.s.info["vm"], self.s.info["swap"]
        self.v["used"].set_text(fmt_bytes(vm.total - vm.available))
        self.v["avail"].set_text(fmt_bytes(vm.available))
        self.v["pct"].set_text(f"{self.s.h['mem'][-1]:.0f} %")
        self.v["cached"].set_text(fmt_bytes(getattr(vm, "cached", 0)))
        self.v["buffers"].set_text(fmt_bytes(getattr(vm, "buffers", 0)))
        self.v["swap"].set_text(f"{fmt_bytes(sw.used)} / {fmt_bytes(sw.total)}" if sw.total else "keine")


class DiskPage(PerfPage):
    def __init__(self, s, d):
        size = ""
        try:
            with open(f"/sys/block/{d}/size") as f:
                size = fmt_bytes(int(f.read()) * 512)
        except OSError:
            pass
        rd = ("disk:" + d + ":r", "Lesen", COL["disk"], False)
        wr = ("disk:" + d + ":w", "Schreiben", COL["disk"], True)
        super().__init__(f"Datenträger ({d})", " · ".join(filter(None, [disk_model(d), size])),
                         Chart(s, [rd, wr], mode="rate", unit_fmt=lambda v: fmt_bytes(v, True)),
                         "Übertragungsrate", legend=[("Schreiben", COL["disk"], True), ("Lesen", COL["disk"], False)])
        self.s, self.d = s, d
        self.v = {k: Gtk.Label() for k in ("act", "r", "w", "root")}
        stat(self.grid, 0, 0, "Aktive Zeit", self.v["act"])
        stat(self.grid, 1, 0, "Lesegeschwindigkeit", self.v["r"])
        stat(self.grid, 2, 0, "Schreibgeschwindigkeit", self.v["w"])
        stat(self.grid, 0, 1, "Belegung /", self.v["root"])
        self.finish()

    def refresh(self):
        super().refresh()
        h = self.s.h
        self.v["act"].set_text(f"{h['disk:' + self.d][-1]:.0f} %")
        self.v["r"].set_text(fmt_bytes(h[f"disk:{self.d}:r"][-1], True))
        self.v["w"].set_text(fmt_bytes(h[f"disk:{self.d}:w"][-1], True))
        u = psutil.disk_usage("/")
        self.v["root"].set_text(f"{fmt_bytes(u.used)} / {fmt_bytes(u.total)}")


class NetPage(PerfPage):
    def __init__(self, s, n):
        rx = (f"net:{n}:r", "Empfangen", COL["net"], False)
        tx = (f"net:{n}:s", "Senden", COL["net"], True)
        st = psutil.net_if_stats().get(n)
        speed = f"{st.speed} Mbit/s" if st and st.speed else ""
        super().__init__(f"Netzwerk ({n})", speed,
                         Chart(s, [rx, tx], mode="rate", unit_fmt=fmt_bits),
                         "Durchsatz", legend=[("Senden", COL["net"], True), ("Empfangen", COL["net"], False)])
        self.s, self.n = s, n
        self.v = {k: Gtk.Label() for k in ("rx", "tx", "ip4", "ip6", "tot")}
        stat(self.grid, 0, 0, "Empfangen", self.v["rx"])
        stat(self.grid, 1, 0, "Senden", self.v["tx"])
        stat(self.grid, 2, 0, "Gesamt seit Start", self.v["tot"])
        stat(self.grid, 0, 1, "IPv4-Adresse", self.v["ip4"], big=False)
        stat(self.grid, 1, 1, "IPv6-Adresse", self.v["ip6"], big=False)
        self.finish()

    def refresh(self):
        super().refresh()
        h = self.s.h
        self.v["rx"].set_text(fmt_bits(h[f"net:{self.n}:r"][-1]))
        self.v["tx"].set_text(fmt_bits(h[f"net:{self.n}:s"][-1]))
        c = psutil.net_io_counters(pernic=True).get(self.n)
        if c:
            self.v["tot"].set_text(f"↓ {fmt_bytes(c.bytes_recv)}   ↑ {fmt_bytes(c.bytes_sent)}")
        addrs = psutil.net_if_addrs().get(self.n, [])
        import socket
        v4 = [a.address for a in addrs if a.family == socket.AF_INET]
        v6 = [a.address.split("%")[0] for a in addrs if a.family == socket.AF_INET6]
        self.v["ip4"].set_text(", ".join(v4) or "–")
        self.v["ip6"].set_text(v6[0] if v6 else "–")


class GpuPage(PerfPage):
    def __init__(self, s, idx):
        g = s.gpus[idx]
        super().__init__(f"GPU {idx}", g["name"], Chart(s, [(f"gpu:{idx}", "GPU", COL["gpu"], False)]),
                         "% GPU-Auslastung")
        self.s, self.idx = s, idx
        self.memchart = Chart(s, [(f"gpu:{idx}:mem", "Speicher", COL["gpu"], False)], height=110)
        memcap = Gtk.Label(label="Dedizierter GPU-Speicher", xalign=0)
        memcap.get_style_context().add_class("tm-cap")
        memcap.set_margin_top(6)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.pack_start(memcap, False, False, 0); box.pack_start(self.memchart, False, False, 0)
        self.v = {k: Gtk.Label() for k in ("util", "mem", "temp", "power", "fan", "clock", "driver")}
        stat(self.grid, 0, 0, "Auslastung", self.v["util"])
        stat(self.grid, 1, 0, "GPU-Speicher", self.v["mem"])
        stat(self.grid, 2, 0, "Temperatur", self.v["temp"])
        stat(self.grid, 0, 1, "Leistungsaufnahme", self.v["power"])
        stat(self.grid, 1, 1, "Lüfter", self.v["fan"])
        stat(self.grid, 2, 1, "Grafiktakt", self.v["clock"])
        stat(self.grid, 3, 0, "Treiber", self.v["driver"], big=False)
        self.finish(box)

    def refresh(self):
        super().refresh()
        self.memchart.queue_draw()
        g = self.s.gpus.get(self.idx)
        if not g:
            return

        def n(v, unit, d=0):
            return "–" if v is None else (f"{v:.{d}f}".replace(".", ",") + unit)
        self.v["util"].set_text(n(g["util"], " %"))
        self.v["mem"].set_text(f"{g['mem_used'] / 1024:.1f} / {g['mem_total'] / 1024:.1f} GB".replace(".", ","))
        self.v["temp"].set_text(n(g["temp"], " °C"))
        self.v["power"].set_text(f"{n(g['power'], ' W')} / {n(g['power_limit'], ' W')}")
        self.v["fan"].set_text(n(g["fan"], " %"))
        self.v["clock"].set_text(n(g["clock"], " MHz"))
        self.v["driver"].set_text(g["driver"])


class SideRow(Gtk.ListBoxRow):
    def __init__(self, s, key, title, series, value_fn, mode="pct", unit_fmt=None):
        super().__init__()
        self.key, self.value_fn = key, value_fn
        box = Gtk.Box(spacing=10)
        self.spark = Chart(s, series, mode=mode, unit_fmt=unit_fmt, compact=True, height=40)
        self.spark.set_size_request(64, 40)
        box.pack_start(self.spark, False, False, 0)
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        t = Gtk.Label(label=title, xalign=0, ellipsize=Pango.EllipsizeMode.END)
        t.get_style_context().add_class("tm-sname")
        self.val = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.val.get_style_context().add_class("tm-sval")
        tb.pack_start(t, False, False, 0); tb.pack_start(self.val, False, False, 0)
        box.pack_start(tb, True, True, 0)
        self.add(box)

    def refresh(self):
        self.spark.queue_draw()
        self.val.set_text(self.value_fn())


# ---------------------------------------------------------------- Prozesse
class ProcView(Gtk.Box):
    COLS = ["Name", "CPU", "Arbeitsspeicher", "GPU-Speicher", "Threads", "PID", "Benutzer"]

    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.ncpu = psutil.cpu_count() or 1
        self.filter = ""
        self.gpu_mem = {}
        # name, cpu(float), mem(int), gpu(int), threads, pid, user, cpu_txt, mem_txt, gpu_txt
        self.store = Gtk.ListStore(str, float, GObject.TYPE_INT64, GObject.TYPE_INT64, int, int, str, str, str, str)
        self.rows = {}
        self.tv = Gtk.TreeView(model=self.store)
        self.tv.get_style_context().add_class("tm-procs")
        self.tv.set_enable_search(False)
        self.tv.set_rubber_banding(False)
        spec = [(0, 0, 0.0, True), (7, 1, 1.0, False), (8, 2, 1.0, False), (9, 3, 1.0, False),
                (4, 4, 1.0, False), (5, 5, 1.0, False), (6, 6, 0.0, False)]
        for title, (txt_col, sort_col, xalign, expand) in zip(self.COLS, spec):
            r = Gtk.CellRendererText(xalign=xalign)
            r.set_padding(8, 3)
            c = Gtk.TreeViewColumn(title, r, text=txt_col)
            c.set_sort_column_id(sort_col)
            c.set_resizable(True)
            c.set_expand(expand)
            if xalign:
                c.set_alignment(1.0)
            self.tv.append_column(c)
        self.store.set_sort_column_id(1, Gtk.SortType.DESCENDING)
        self.tv.get_selection().connect("changed", lambda *_a: self.win.update_end_btn())
        sw = Gtk.ScrolledWindow()
        sw.add(self.tv)
        self.pack_start(sw, True, True, 0)
        for p in psutil.process_iter():
            try:
                p.cpu_percent(None)
            except psutil.Error:
                pass

    def selected_pid(self):
        m, it = self.tv.get_selection().get_selected()
        return (m[it][5], m[it][0]) if it else (None, None)

    def poll_gpu_mem(self):
        try:
            out = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory",
                                  "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3).stdout
            gm = {}
            for line in out.splitlines():
                pid, mem = [x.strip() for x in line.split(",")[:2]]
                gm[int(pid)] = gm.get(int(pid), 0) + int(float(mem)) * 1024 * 1024
            self.gpu_mem = gm
        except Exception:
            self.gpu_mem = {}

    def refresh(self):
        seen, nthreads = set(), 0
        for p in psutil.process_iter(["pid", "name", "username", "memory_info", "num_threads", "cpu_percent"]):
            i = p.info
            pid = i["pid"]
            nthreads += i["num_threads"] or 0
            name = i["name"] or "?"
            if self.filter and self.filter not in name.lower() and self.filter != str(pid):
                continue
            seen.add(pid)
            cpu = (i["cpu_percent"] or 0.0) / self.ncpu
            mem = i["memory_info"].rss if i["memory_info"] else 0
            gpu = self.gpu_mem.get(pid, 0)
            vals = [name, cpu, mem, gpu, i["num_threads"] or 0, pid, i["username"] or "",
                    f"{cpu:.1f} %".replace(".", ","), fmt_bytes(mem) if mem else "–", fmt_bytes(gpu) if gpu else ""]
            ref = self.rows.get(pid)
            if ref and ref.valid():
                self.store.set(self.store.get_iter(ref.get_path()), list(range(10)), vals)
            else:
                it = self.store.append(vals)
                self.rows[pid] = Gtk.TreeRowReference.new(self.store, self.store.get_path(it))
        for pid in [p for p in self.rows if p not in seen]:
            ref = self.rows.pop(pid)
            if ref.valid():
                self.store.remove(self.store.get_iter(ref.get_path()))
        return len(psutil.pids()), nthreads


# ---------------------------------------------------------------- Fenster
class TaskManager(Gtk.Window):
    def __init__(self, offscreen=False):
        super().__init__()
        self.s = Sampler()
        self.set_title("Aktivitätsanzeige")
        self.set_default_size(1180, 780)
        self.set_icon_name("utilities-system-monitor")
        self.get_style_context().add_class("tm")

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(root)

        # Werkzeugleiste: Titel | Segment-Umschalter | Suche + Beenden
        tb = Gtk.Box(spacing=12); tb.get_style_context().add_class("tm-toolbar")
        title = Gtk.Label(label="Aktivitätsanzeige"); title.get_style_context().add_class("tm-title")
        tb.pack_start(title, False, False, 0)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=150)
        seg = Gtk.StackSwitcher(stack=self.stack, halign=Gtk.Align.CENTER)
        seg.get_style_context().add_class("tm-seg")
        tb.set_center_widget(seg)
        self.search = Gtk.SearchEntry(placeholder_text="Prozess suchen")
        self.search.get_style_context().add_class("tm-search")
        self.search.set_size_request(200, -1)
        self.search.connect("search-changed", self.on_search)
        self.end_btn = Gtk.Button(label="Task beenden")
        self.end_btn.get_style_context().add_class("tm-end")
        self.end_btn.connect("clicked", self.on_end)
        tb.pack_end(self.end_btn, False, False, 0)
        tb.pack_end(self.search, False, False, 0)
        root.pack_start(tb, False, False, 0)
        root.pack_start(self.stack, True, True, 0)

        # Prozesse
        self.procs = ProcView(self)
        self.stack.add_titled(self.procs, "procs", "Prozesse")

        # Leistung: Seitenleiste + Detailseite
        perf = Gtk.Box()
        side_sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        side_sw.set_size_request(250, -1)
        self.side = Gtk.ListBox(selection_mode=Gtk.SelectionMode.BROWSE)
        self.side.get_style_context().add_class("tm-side")
        side_sw.add(self.side)
        perf.pack_start(side_sw, False, False, 0)
        self.pages = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120)
        page_sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        page_sw.add(self.pages)
        perf.pack_start(page_sw, True, True, 0)
        self.stack.add_titled(perf, "perf", "Leistung")

        s = self.s
        self.page_objs, self.side_rows = {}, []

        def add(key, title, page, series, value_fn, mode="pct", unit_fmt=None):
            self.pages.add_named(page, key)
            self.page_objs[key] = page
            row = SideRow(s, key, title, series, value_fn, mode, unit_fmt)
            self.side.add(row)
            self.side_rows.append(row)

        add("cpu", "CPU", CpuPage(s), [("cpu", "", COL["cpu"], False)],
            lambda: f"{s.h['cpu'][-1]:.0f} %" + (f"  {s.info['cpu_freq'] / 1000:.2f} GHz".replace(".", ",")
                                                  if s.info.get("cpu_freq") else ""))
        add("mem", "Arbeitsspeicher", MemPage(s), [("mem", "", COL["mem"], False)],
            lambda: f"{fmt_bytes(s.info['vm'].total - s.info['vm'].available)} / {fmt_bytes(s.info['vm'].total)}"
                    f"  ({s.h['mem'][-1]:.0f} %)")
        for d in s.disks:
            add(f"disk:{d}", f"Datenträger ({d})", DiskPage(s, d), [(f"disk:{d}", "", COL["disk"], False)],
                lambda d=d: f"{s.h['disk:' + d][-1]:.0f} % aktiv")
        for n in s.nics:
            add(f"net:{n}", f"Netzwerk ({n})", NetPage(s, n),
                [(f"net:{n}:r", "", COL["net"], False), (f"net:{n}:s", "", COL["net"], True)],
                lambda n=n: f"↓ {fmt_bits(s.h[f'net:{n}:r'][-1])}  ↑ {fmt_bits(s.h[f'net:{n}:s'][-1])}",
                mode="rate", unit_fmt=fmt_bits)
        for idx, g in sorted(s.gpus.items()):
            add(f"gpu:{idx}", f"GPU {idx}", GpuPage(s, idx), [(f"gpu:{idx}", "", COL["gpu"], False)],
                lambda idx=idx: f"{s.gpus[idx]['util']:.0f} %  ·  {s.gpus[idx]['temp']:.0f} °C"
                if s.gpus[idx]["temp"] is not None else f"{s.gpus[idx]['util']:.0f} %")
        self.side.connect("row-selected", lambda _l, r: r and self.pages.set_visible_child_name(r.key))
        self.side.select_row(self.side_rows[0])

        self.status = Gtk.Label(xalign=0); self.status.get_style_context().add_class("tm-status")
        root.pack_end(self.status, False, False, 0)

        self.stack.connect("notify::visible-child-name", lambda *_a: self.update_end_btn())
        self.connect("destroy", lambda *_a: self.s.close())
        self._n = 0
        self.tick()
        GLib.timeout_add(1000, self.tick)

    def tick(self):
        self.s.tick()
        on_procs = self.stack.get_visible_child_name() == "procs"
        if self._n % 2 == 0 or not self.s.info.get("nprocs"):
            if on_procs and self._n % 4 == 0:
                self.procs.poll_gpu_mem()
            np, nt = self.procs.refresh() if (on_procs or self._n % 6 == 0) else \
                (self.s.info.get("nprocs", 0), self.s.info.get("nthreads", 0))
            self.s.info["nprocs"], self.s.info["nthreads"] = np, nt
        self._n += 1
        for r in self.side_rows:
            r.refresh()
        cur = self.pages.get_visible_child_name()
        if cur in self.page_objs:
            self.page_objs[cur].refresh()
        vm = self.s.info["vm"]
        gpu = ""
        if self.s.gpus:
            gpu = "   GPU " + "  ".join(f"{g['util']:.0f} %" for _i, g in sorted(self.s.gpus.items()))
        self.status.set_text(f"Prozesse {self.s.info.get('nprocs', '–')}   CPU {self.s.h['cpu'][-1]:.0f} %   "
                             f"Arbeitsspeicher {(vm.total - vm.available) / vm.total * 100:.0f} %{gpu}")
        return True

    def on_search(self, e):
        self.procs.filter = e.get_text().strip().lower()
        self.stack.set_visible_child_name("procs")
        self.procs.refresh()

    def update_end_btn(self):
        pid, _n = self.procs.selected_pid()
        self.end_btn.set_sensitive(self.stack.get_visible_child_name() == "procs" and pid is not None)

    def on_end(self, _b):
        pid, name = self.procs.selected_pid()
        if pid is None:
            return
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.WARNING,
                              buttons=Gtk.ButtonsType.NONE, text=f"„{name}“ beenden?")
        d.format_secondary_text(f"PID {pid}. Nicht gespeicherte Daten dieses Programms gehen verloren.")
        d.add_buttons("Abbrechen", Gtk.ResponseType.CANCEL, "Beenden", Gtk.ResponseType.ACCEPT,
                      "Sofort beenden", Gtk.ResponseType.YES)
        resp = d.run()
        d.destroy()
        if resp not in (Gtk.ResponseType.ACCEPT, Gtk.ResponseType.YES):
            return
        try:
            os.kill(pid, signal.SIGKILL if resp == Gtk.ResponseType.YES else signal.SIGTERM)
        except PermissionError:
            self._error(f"Keine Berechtigung, „{name}“ (PID {pid}) zu beenden.")
        except ProcessLookupError:
            pass

    def _error(self, msg):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.ERROR,
                              buttons=Gtk.ButtonsType.OK, text=msg)
        d.run(); d.destroy()


def main():
    GLib.set_prgname("taskmanager")
    prov = Gtk.CssProvider(); prov.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
    if TEST_PNG:
        tm = TaskManager()
        off = Gtk.OffscreenWindow()
        child = tm.get_child()
        tm.remove(child)
        off.add(child)
        off.get_style_context().add_class("tm")
        off.set_size_request(1180, 780)
        view = os.environ.get("TASKMGR_TEST_VIEW", "procs")
        off.show_all()
        if view == "procs":
            tm.stack.set_visible_child_name("procs")
        else:
            tm.stack.set_visible_child_name("perf")
            for r in tm.side_rows:
                if r.key == view:
                    tm.side.select_row(r)

        def snap():
            sc = int(os.environ.get("TASKMGR_TEST_SCALE", "1"))
            if sc > 1:  # scharf in HiDPI rendern statt Pixbuf in logischen Pixeln
                import cairo
                a = off.get_allocation()
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, a.width * sc, a.height * sc)
                surf.set_device_scale(sc, sc)
                off.draw(cairo.Context(surf))
                surf.write_to_png(TEST_PNG)
            else:
                pb = off.get_pixbuf()
                if pb:
                    pb.savev(TEST_PNG, "png", [], [])
            tm.s.close()
            Gtk.main_quit()
            return False
        GLib.timeout_add(int(os.environ.get("TASKMGR_TEST_WAIT", "4500")), snap)
        Gtk.main()
        return
    tm = TaskManager()
    tm.connect("destroy", Gtk.main_quit)
    tm.show_all()
    tm.update_end_btn()
    Gtk.main()


if __name__ == "__main__":
    main()
