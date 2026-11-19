#!/usr/bin/env python3
"""easy-server dashboard: draws system status on the phone screen.

Pages (volume keys switch, power key blanks):
  0 overview  - clock, battery, temperatures, Wi-Fi, memory/disk
  1 details   - temperature history chart, network and system details
  2 blank     - black screen with a dim clock

Usage:
  easy_dashboard.py                 run on the phone (framebuffer + keys)
  easy_dashboard.py --png OUT --page N [--fake]   render one frame to PNG
"""

import argparse
import fcntl
import glob
import json
import math
import os
import select
import struct
import subprocess
import threading
import time
from collections import deque
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 2340          # logical size (phone portrait)
SS = 2                      # supersampling factor for smooth edges
MARGIN = 56
CONTENT_W = W - 2 * MARGIN
REFRESH_S = 5
HISTORY_S = 2 * 3600        # chart window
HISTORY_FILE = "/var/lib/easy-dashboard/history.json"

FONT_DIRS = ["/usr/share/fonts", os.path.join(os.path.dirname(__file__), "../work/fonts")]

# Dark theme. Surfaces and ink from the dataviz reference palette (dark mode);
# status colours are reserved for state and always ship with a label.
C = {
    "bg":        (17, 17, 16),
    "card":      (26, 26, 25),
    "card_edge": (38, 38, 36),
    "track":     (44, 44, 42),
    "grid":      (40, 40, 38),
    "text":      (240, 239, 236),
    "text2":     (195, 194, 183),
    "muted":     (139, 138, 131),
    "series1":   (57, 135, 229),   # blue
    "series2":   (217, 89, 38),    # orange
    "good":      (12, 163, 12),
    "warning":   (250, 178, 25),
    "critical":  (208, 59, 59),
    "dim":       (58, 58, 56),
}

IT_DAYS = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
IT_MONTHS = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio",
             "agosto", "settembre", "ottobre", "novembre", "dicembre"]


# --------------------------------------------------------------------------- fonts

class Fonts:
    """Inter / Inter Display / JetBrains Mono faces, looked up by name."""

    def __init__(self):
        self._faces = {}
        self._index()
        self._cache = {}

    def _index(self):
        for d in FONT_DIRS:
            for path in glob.glob(os.path.join(d, "**", "*.tt[cf]"), recursive=True):
                if "Inter" not in path and "JetBrains" not in path:
                    continue
                i = 0
                while True:
                    try:
                        f = ImageFont.truetype(path, 10, index=i)
                    except OSError:
                        break
                    self._faces.setdefault(f.getname(), (path, i))
                    i += 1
                    if not path.endswith(".ttc"):
                        break

    def get(self, family, style, size):
        key = (family, style, size)
        if key not in self._cache:
            path, idx = self._faces.get((family, style)) or self._faces[(family, "Regular")]
            self._cache[key] = ImageFont.truetype(path, size * SS, index=idx)
        return self._cache[key]


# --------------------------------------------------------------------------- data

def _read(path, cast=str, default=None):
    try:
        with open(path) as f:
            return cast(f.read().strip())
    except (OSError, ValueError):
        return default


# Li-ion open-circuit voltage -> state of charge (4.4 V cell). While charging
# the voltage reads high, so the UI calls this an estimate.
OCV = [(3.40, 0), (3.60, 5), (3.70, 15), (3.75, 25), (3.80, 35), (3.85, 45),
       (3.90, 55), (3.98, 65), (4.06, 75), (4.15, 85), (4.25, 93), (4.35, 98), (4.40, 100)]


def battery_percent(volts):
    if volts is None:
        return None
    if volts <= OCV[0][0]:
        return 0
    for (v0, p0), (v1, p1) in zip(OCV, OCV[1:]):
        if volts <= v1:
            return round(p0 + (p1 - p0) * (volts - v0) / (v1 - v0))
    return 100


class Collector:
    """Reads the phone's sensors and system state."""

    def __init__(self):
        self.adc = None
        for d in glob.glob("/sys/bus/iio/devices/iio:device*"):
            if "pmic@2" in (_read(d + "/name") or ""):
                self.adc = d
        self.usb = next(iter(glob.glob("/sys/class/power_supply/*typec*")), None)
        self.zones = {}
        for z in glob.glob("/sys/class/thermal/thermal_zone*"):
            self.zones[_read(z + "/type")] = z + "/temp"
        self._cpu_prev = None

    def _adc(self, name):
        if not self.adc:
            return None
        v = _read(f"{self.adc}/in_{name}_input", int)
        return None if v is None else v / 1e6

    def _zone(self, name):
        v = _read(self.zones.get(name, "/nonexistent"), int)
        return None if v is None else v / 1000

    def _wifi(self):
        info = {"ssid": None, "signal": None, "bitrate": None, "freq": None,
                "ip": None, "mac": _read("/sys/class/net/wlan0/address"), "gateway": None}
        try:
            out = subprocess.run(["iw", "dev", "wlan0", "link"], capture_output=True,
                                 text=True, timeout=3).stdout
            for line in out.splitlines():
                line = line.strip()
                if line.startswith("SSID:"):
                    info["ssid"] = line[5:].strip()
                elif line.startswith("signal:"):
                    info["signal"] = int(float(line.split()[1]))
                elif line.startswith("tx bitrate:"):
                    info["bitrate"] = float(line.split()[2])
                elif line.startswith("freq:"):
                    info["freq"] = int(float(line.split()[1]))
            out = subprocess.run(["ip", "-4", "-o", "addr", "show", "wlan0"],
                                 capture_output=True, text=True, timeout=3).stdout
            if "inet " in out:
                info["ip"] = out.split("inet ")[1].split("/")[0]
            out = subprocess.run(["ip", "-4", "route", "show", "default"],
                                 capture_output=True, text=True, timeout=3).stdout
            if out.startswith("default via"):
                info["gateway"] = out.split()[2]
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            pass
        return info

    def _cpu_percent(self):
        line = _read("/proc/stat", str, "").splitlines()[0].split()[1:]
        vals = list(map(int, line))
        idle, total = vals[3] + vals[4], sum(vals)
        prev, self._cpu_prev = self._cpu_prev, (idle, total)
        if not prev or total == prev[1]:
            return None
        return 100 * (1 - (idle - prev[0]) / (total - prev[1]))

    def sample(self):
        mem = {}
        for line in (_read("/proc/meminfo", str, "") or "").splitlines():
            k, v = line.split(":", 1)
            mem[k] = int(v.split()[0]) * 1024
        st = os.statvfs("/")
        vbat = self._adc("voltage_vbat_sns")
        usb_online = _read(self.usb + "/online", int, 0) == 1 if self.usb else False
        return {
            "time": time.time(),
            "vbat": vbat,
            "battery": battery_percent(vbat),
            "usb_online": usb_online,
            "usb_v": self._adc("voltage_usb_in_v_div_16"),
            "t_board": self._zone("pm6125-thermal"),
            "t_charger": self._zone("pmi632-thermal"),
            "load": float((_read("/proc/loadavg") or "0").split()[0]),
            "cpu": self._cpu_percent(),
            "cores": os.cpu_count(),
            "mem_used": mem.get("MemTotal", 0) - mem.get("MemAvailable", 0),
            "mem_total": mem.get("MemTotal", 0),
            "disk_used": (st.f_blocks - st.f_bavail) * st.f_frsize,
            "disk_total": st.f_blocks * st.f_frsize,
            "uptime": _read("/proc/uptime", lambda s: float(s.split()[0]), 0),
            "wifi": self._wifi(),
            "kernel": os.uname().release,
            "os": (_read("/etc/os-release", str, "") or "").split('PRETTY_NAME="')[-1].split('"')[0],
            "modem": _read("/sys/class/remoteproc/remoteproc0/state"),
            "hostname": os.uname().nodename,
        }


class FakeCollector:
    """Plausible data for previews on the PC."""

    def sample(self):
        return {
            "time": time.time(), "vbat": 4.31, "battery": battery_percent(4.31),
            "usb_online": True, "usb_v": 4.78, "t_board": 35.3, "t_charger": 37.0,
            "load": 0.42, "cpu": 6.0, "cores": 8,
            "mem_used": 412 * 2**20, "mem_total": 3554 * 2**20,
            "disk_used": 1.3 * 2**30, "disk_total": 47.1 * 2**30,
            "uptime": 2 * 3600 + 14 * 60,
            "wifi": {"ssid": "TIM-80970900", "signal": -71, "bitrate": 19.5, "freq": 2427,
                     "ip": "192.168.1.17", "mac": "02:15:ed:af:df:01", "gateway": "192.168.1.1"},
            "kernel": "7.2.3-sm61x5", "os": "Nura edge", "modem": "running",
            "hostname": "easy-server",
        }


class History:
    """Rolling samples for the charts, persisted across restarts."""

    KEYS = ("vbat", "t_board", "t_charger")

    def __init__(self, path=None):
        self.path = path
        self.points = deque()
        self._last_save = 0
        if path:
            try:
                with open(path) as f:
                    self.points.extend(tuple(p) for p in json.load(f))
            except (OSError, ValueError):
                pass

    def add(self, s):
        self.points.append((s["time"],) + tuple(s[k] for k in self.KEYS))
        cutoff = s["time"] - HISTORY_S
        while self.points and self.points[0][0] < cutoff:
            self.points.popleft()
        if self.path and s["time"] - self._last_save > 60:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(list(self.points), f)
            os.replace(tmp, self.path)
            self._last_save = s["time"]

    def series(self, key):
        i = 1 + self.KEYS.index(key)
        return [(p[0], p[i]) for p in self.points if p[i] is not None]

    @staticmethod
    def fake(now):
        h = History()
        for k in range(0, HISTORY_S, 60):
            t = now - HISTORY_S + k
            x = k / HISTORY_S
            h.points.append((t, 4.24 + 0.07 * x + 0.004 * math.sin(k / 400),
                             33.8 + 1.5 * math.sin(k / 1500) + 0.3 * math.sin(k / 170),
                             35.5 + 1.6 * math.sin(k / 1300 + 1) + 0.4 * math.sin(k / 210)))
        return h


# --------------------------------------------------------------------------- drawing

def fmt_bytes(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit in ("GB", "TB") else f"{n:.0f} {unit}"
        n /= 1024


def fmt_uptime(s):
    d, s = divmod(int(s), 86400)
    h, s = divmod(s, 3600)
    m = s // 60
    if d:
        return f"{d} g {h} h"
    if h:
        return f"{h} h {m} min"
    return f"{m} min"


def fmt_num(v, digits=1):
    return "—" if v is None else f"{v:.{digits}f}".replace(".", ",")


class Canvas:
    """Thin wrapper over ImageDraw working in logical pixels."""

    def __init__(self, fonts):
        self.f = fonts
        self.img = Image.new("RGB", (W * SS, H * SS), C["bg"])
        self.d = ImageDraw.Draw(self.img)

    @staticmethod
    def _s(*v):
        return [round(x * SS) for x in v]

    def rect(self, x, y, w, h, r, fill, outline=None):
        self.d.rounded_rectangle(self._s(x, y, x + w, y + h), radius=r * SS, fill=fill,
                                 outline=outline, width=SS if outline else 0)

    def card(self, x, y, w, h):
        self.rect(x, y, w, h, 36, C["card"], C["card_edge"])

    def text(self, x, y, s, font, fill, anchor="ls"):
        self.d.text(self._s(x, y), s, font=font, fill=fill, anchor=anchor)

    def width(self, s, font):
        return self.d.textlength(s, font=font) / SS

    def circle(self, cx, cy, r, fill):
        self.d.ellipse(self._s(cx - r, cy - r, cx + r, cy + r), fill=fill)

    def arc(self, cx, cy, r, start, end, color, width):
        box = self._s(cx - r, cy - r, cx + r, cy + r)
        self.d.arc(box, start, end, fill=color, width=round(width * SS))

    def ring(self, cx, cy, r, frac, color, width):
        """Progress ring from 12 o'clock, clockwise, with rounded caps."""
        self.arc(cx, cy, r, 0, 360, C["track"], width)
        if frac <= 0:
            return
        end = -90 + 360 * min(frac, 1)
        self.arc(cx, cy, r, -90, end, color, width)
        rc = r - width / 2
        for a in (-90, end):
            self.circle(cx + rc * math.cos(math.radians(a)),
                        cy + rc * math.sin(math.radians(a)), width / 2, color)

    def bar(self, x, y, w, h, frac, color):
        self.rect(x, y, w, h, h / 2, C["track"])
        if frac > 0:
            self.rect(x, y, max(h, w * min(frac, 1)), h, h / 2, color)

    def polyline(self, pts, color, width):
        self.d.line([tuple(self._s(px, py)) for px, py in pts], fill=color,
                    width=round(width * SS), joint="curve")
        for px, py in (pts[0], pts[-1]):
            self.circle(px, py, width / 2, color)

    def area(self, pts, base_y, color, alpha):
        layer = Image.new("RGBA", self.img.size, (0, 0, 0, 0))
        poly = [tuple(self._s(px, py)) for px, py in pts]
        poly += [tuple(self._s(pts[-1][0], base_y)), tuple(self._s(pts[0][0], base_y))]
        ImageDraw.Draw(layer).polygon(poly, fill=color + (alpha,))
        self.img.paste(layer, (0, 0), layer)

    def bolt(self, x, y, h, color):
        """Lightning glyph drawn as a polygon (the fonts have none)."""
        k = h / 24
        pts = [(13, 0), (3, 14), (11, 14), (9, 24), (21, 9), (13, 9), (15, 0)]
        self.d.polygon([tuple(self._s(x + px * k, y + py * k)) for px, py in pts], fill=color)

    def signal_bars(self, x, y, level, color):
        """Four Wi-Fi bars, `level` of them lit; x,y = bottom-left."""
        for i in range(4):
            bh = 14 + 10 * i
            self.rect(x + i * 18, y - bh, 11, bh, 3, color if i < level else C["track"])

    def frame(self):
        return self.img.resize((W, H), Image.LANCZOS)


def status_for_battery(pct):
    if pct is None:
        return C["muted"]
    if pct < 15:
        return C["critical"]
    if pct < 30:
        return C["warning"]
    return C["good"]


def wifi_level(dbm):
    if dbm is None:
        return 0
    return 4 if dbm >= -60 else 3 if dbm >= -70 else 2 if dbm >= -80 else 1


def sparkline(cv, x, y, w, h, series, color):
    """Single-series line with a faint area under it; returns (min, max)."""
    if len(series) < 2:
        cv.text(x, y + h / 2 + 10, "raccolta dati in corso…", cv.f.get("Inter", "Regular", 26),
                C["muted"])
        return None
    t0, t1 = series[0][0], series[-1][0]
    vals = [v for _, v in series]
    lo, hi = min(vals), max(vals)
    pad = max((hi - lo) * 0.15, 0.005)
    lo, hi = lo - pad, hi + pad
    pts = [(x + w * (t - t0) / max(t1 - t0, 1), y + h - h * (v - lo) / (hi - lo)) for t, v in series]
    cv.area(pts, y + h, color, 28)
    cv.polyline(pts, color, 3)
    cv.circle(pts[-1][0], pts[-1][1], 7, C["card"])
    cv.circle(pts[-1][0], pts[-1][1], 5, color)
    return min(vals), max(vals)


# --------------------------------------------------------------------------- pages

def header(cv, s, now, compact=False):
    f = cv.f
    cv.text(MARGIN, 120, s["hostname"], f.get("Inter", "SemiBold", 38), C["text2"])
    # status pill: dot + label, never colour alone
    online = bool(s["wifi"].get("ip"))
    label = "Online" if online else "Offline"
    lf = f.get("Inter", "Medium", 30)
    pw = cv.width(label, lf) + 74
    px = W - MARGIN - pw
    cv.rect(px, 78, pw, 58, 29, C["card"], C["card_edge"])
    cv.circle(px + 32, 107, 9, C["good"] if online else C["critical"])
    cv.text(px + 52, 118, label, lf, C["text"])
    if compact:
        cv.text(MARGIN, 250, now.strftime("%H:%M"), f.get("Inter Display", "Light", 120), C["text"])
        return 300
    cv.text(MARGIN - 8, 372, now.strftime("%H:%M"), f.get("Inter Display", "Light", 230), C["text"])
    date = f"{IT_DAYS[now.weekday()]} {now.day} {IT_MONTHS[now.month - 1]}"
    cv.text(MARGIN, 446, date, f.get("Inter", "Regular", 46), C["text2"])
    return 504


def page_overview(cv, s, hist, now):
    f = cv.f
    y = header(cv, s, now)
    label_f = f.get("Inter", "Medium", 32)
    small_f = f.get("Inter", "Regular", 30)

    # --- battery hero card
    ch = 700
    cv.card(MARGIN, y, CONTENT_W, ch)
    cv.text(MARGIN + 48, y + 80, "Batteria", label_f, C["text2"])
    pct = s["battery"]
    col = status_for_battery(pct)
    rcx, rcy, rr = MARGIN + 48 + 165, y + 120 + 165, 165
    cv.ring(rcx, rcy, rr, (pct or 0) / 100, col, 26)
    num = "—" if pct is None else str(pct)
    nf = f.get("Inter Display", "SemiBold", 112)
    uf = f.get("Inter Display", "Medium", 52)
    nw = cv.width(num, nf) + cv.width("%", uf) + 4
    cv.text(rcx - nw / 2, rcy + 30, num, nf, C["text"])
    cv.text(rcx - nw / 2 + cv.width(num, nf) + 4, rcy + 30, "%", uf, C["text2"])
    cv.text(rcx, rcy + 78, "stimata", f.get("Inter", "Regular", 28), C["muted"], anchor="ms")

    # state rows
    rx = rcx + rr + 64
    if s["usb_online"]:
        full = (s["vbat"] or 0) >= 4.35
        state, scol = ("Carica completa", C["good"]) if full else ("In carica", C["good"])
    else:
        state, scol = "A batteria", C["text"]
    rows = [("Stato", state), ("Tensione", f"{fmt_num(s['vbat'], 2)} V"),
            ("Ingresso USB", f"{fmt_num(s['usb_v'], 2)} V" if s["usb_online"] else "scollegato")]
    vf = f.get("Inter", "SemiBold", 44)
    ry = y + 150
    for i, (k, v) in enumerate(rows):
        cv.text(rx, ry, k, small_f, C["muted"])
        if i == 0 and s["usb_online"]:
            cv.bolt(rx, ry + 22, 40, scol)
            cv.text(rx + 46, ry + 60, v, vf, C["text"])
        else:
            cv.text(rx, ry + 60, v, vf, C["text"])
        ry += 118

    # voltage sparkline
    sy = y + ch - 166
    cv.d.line(cv._s(MARGIN + 48, sy - 34, MARGIN + CONTENT_W - 48, sy - 34), fill=C["grid"], width=SS)
    cv.text(MARGIN + 48, sy + 4, "Tensione · ultime 2 ore", f.get("Inter", "Regular", 26), C["muted"])
    rng = sparkline(cv, MARGIN + 48, sy + 24, CONTENT_W - 96, 80, hist.series("vbat"), C["series1"])
    if rng:
        t = f"{fmt_num(rng[0], 2)}–{fmt_num(rng[1], 2)} V"
        tf = f.get("Inter", "Regular", 26)
        cv.text(MARGIN + CONTENT_W - 48 - cv.width(t, tf), sy + 4, t, tf, C["muted"])
    y += ch + 24

    # --- three tiles
    tw = (CONTENT_W - 2 * 24) / 3
    th = 220
    tiles = [("Scheda", fmt_num(s["t_board"]), "°C", "PM6125"),
             ("Caricatore", fmt_num(s["t_charger"]), "°C", "PMI632"),
             ("CPU", fmt_num(s["cpu"], 0) if s["cpu"] is not None else "—", "%",
              f"carico {fmt_num(s['load'], 2)}")]
    for i, (k, v, u, sub) in enumerate(tiles):
        tx = MARGIN + i * (tw + 24)
        cv.card(tx, y, tw, th)
        cv.text(tx + 36, y + 66, k, small_f, C["text2"])
        vfnt = f.get("Inter Display", "SemiBold", 76)
        cv.text(tx + 36, y + 150, v, vfnt, C["text"])
        cv.text(tx + 36 + cv.width(v, vfnt) + 6, y + 150, u, f.get("Inter Display", "Medium", 36), C["text2"])
        cv.text(tx + 36, y + 192, sub, f.get("Inter", "Regular", 26), C["muted"])
    y += th + 24

    # --- Wi-Fi card
    wh = 240
    w = s["wifi"]
    cv.card(MARGIN, y, CONTENT_W, wh)
    cv.text(MARGIN + 48, y + 72, "Wi-Fi", label_f, C["text2"])
    cv.text(MARGIN + 48, y + 146, w.get("ssid") or "non connesso", f.get("Inter", "SemiBold", 50), C["text"])
    cv.text(MARGIN + 48, y + 206, w.get("ip") or "—", f.get("JetBrains Mono", "Medium", 36), C["text2"])
    lvl = wifi_level(w.get("signal"))
    bx = MARGIN + CONTENT_W - 48 - 65
    cv.signal_bars(bx, y + 110, lvl, C["text"])
    meta = f"{w['signal']} dBm" if w.get("signal") is not None else "—"
    mf = f.get("Inter", "Regular", 28)
    cv.text(MARGIN + CONTENT_W - 48 - cv.width(meta, mf), y + 160, meta, mf, C["muted"])
    if w.get("bitrate"):
        br = f"{fmt_num(w['bitrate'])} Mbit/s"
        cv.text(MARGIN + CONTENT_W - 48 - cv.width(br, mf), y + 204, br, mf, C["muted"])
    y += wh + 24

    # --- system card
    sh = 350
    cv.card(MARGIN, y, CONTENT_W, sh)
    cv.text(MARGIN + 48, y + 72, "Sistema", label_f, C["text2"])
    bars = [("Memoria", s["mem_used"], s["mem_total"]), ("Disco", s["disk_used"], s["disk_total"])]
    by = y + 140
    for k, used, tot in bars:
        frac = used / tot if tot else 0
        cv.text(MARGIN + 48, by, k, small_f, C["text"])
        val = f"{fmt_bytes(used)} / {fmt_bytes(tot)}"
        cv.text(MARGIN + CONTENT_W - 48 - cv.width(val, small_f), by, val, small_f, C["muted"])
        cv.bar(MARGIN + 48, by + 22, CONTENT_W - 96, 14,
               frac, C["warning"] if frac > 0.85 else C["series1"])
        by += 84
    cv.text(MARGIN + 48, by + 10, "Acceso da", small_f, C["text"])
    up = fmt_uptime(s["uptime"])
    cv.text(MARGIN + CONTENT_W - 48 - cv.width(up, small_f), by + 10, up, small_f, C["muted"])

    footer(cv, s, now, 0)


def page_details(cv, s, hist, now):
    f = cv.f
    y = header(cv, s, now, compact=True) + 20
    label_f = f.get("Inter", "Medium", 32)
    small_f = f.get("Inter", "Regular", 30)

    # --- temperature chart: two series, legend + direct labels, one axis
    ch = 760
    cv.card(MARGIN, y, CONTENT_W, ch)
    cv.text(MARGIN + 48, y + 80, "Temperature · ultime 2 ore", label_f, C["text2"])
    series = [("Scheda", hist.series("t_board"), C["series1"]),
              ("Caricatore", hist.series("t_charger"), C["series2"])]
    lx = MARGIN + 48
    for name, _, col in series:
        cv.rect(lx, y + 112, 28, 10, 5, col)
        cv.text(lx + 40, y + 126, name, f.get("Inter", "Regular", 28), C["text2"])
        lx += 40 + cv.width(name, f.get("Inter", "Regular", 28)) + 40
    px, py, pw, ph = MARGIN + 110, y + 180, CONTENT_W - 110 - 140, ch - 290
    allv = [v for _, ser, _ in series for _, v in ser]
    if allv and all(len(ser) > 1 for _, ser, _ in series):
        lo, hi = math.floor(min(allv) - 1), math.ceil(max(allv) + 1)
        t1 = max(ser[-1][0] for _, ser, _ in series)
        t0 = t1 - HISTORY_S
        af = f.get("Inter", "Regular", 26)
        for k in range(3):
            v = lo + (hi - lo) * k / 2
            gy = py + ph - ph * k / 2
            cv.d.line(cv._s(px, gy, px + pw, gy), fill=C["grid"], width=SS)
            cv.text(px - 20, gy + 9, f"{v:.0f}°", af, C["muted"], anchor="rs")
        for frac, lab in ((0, "−2 h"), (0.5, "−1 h"), (1, "ora")):
            cv.text(px + pw * frac, py + ph + 52, lab, af, C["muted"],
                    anchor="ls" if frac == 0 else "rs" if frac == 1 else "ms")
        for name, ser, col in series:
            pts = [(px + pw * (t - t0) / HISTORY_S, py + ph - ph * (v - lo) / (hi - lo)) for t, v in ser]
            cv.polyline(pts, col, 3)
            ex, ey = pts[-1]
            cv.circle(ex, ey, 8, C["card"])
            cv.circle(ex, ey, 6, col)
            cv.text(ex + 18, ey + 10, f"{fmt_num(ser[-1][1])}°", f.get("Inter", "SemiBold", 30), C["text"])
    else:
        cv.text(MARGIN + 48, py + ph / 2, "raccolta dati in corso…", small_f, C["muted"])
    y += ch + 24

    # --- detail lists
    w = s["wifi"]
    groups = [
        ("Rete", [("Rete", w.get("ssid") or "—"), ("Indirizzo", w.get("ip") or "—"),
                  ("Gateway", w.get("gateway") or "—"), ("MAC", w.get("mac") or "—"),
                  ("Frequenza", f"{w['freq']} MHz" if w.get("freq") else "—")]),
        ("Sistema", [("Sistema", s["os"] or "—"), ("Kernel", s["kernel"]),
                     ("Modem", {"running": "attivo"}.get(s["modem"], s["modem"] or "—")),
                     ("Core", str(s["cores"]))]),
    ]
    for title, rows in groups:
        gh = 110 + 66 * len(rows)
        cv.card(MARGIN, y, CONTENT_W, gh)
        cv.text(MARGIN + 48, y + 72, title, label_f, C["text2"])
        ry = y + 140
        mono = f.get("JetBrains Mono", "Regular", 30)
        for k, v in rows:
            cv.text(MARGIN + 48, ry, k, small_f, C["muted"])
            vf = mono if k in ("Indirizzo", "Gateway", "MAC", "Kernel") else small_f
            cv.text(MARGIN + CONTENT_W - 48 - cv.width(v, vf), ry, v, vf, C["text"])
            ry += 66
        y += gh + 24

    footer(cv, s, now, 1)


def page_blank(cv, s, hist, now):
    # drift the clock so nothing sits still on the panel
    m = now.hour * 60 + now.minute
    x = MARGIN + (m * 37) % (W - 2 * MARGIN - 360)
    y = 500 + (m * 53) % (H - 1000)
    cv.text(x, y, now.strftime("%H:%M"), cv.f.get("Inter Display", "ExtraLight", 130), C["dim"])


def footer(cv, s, now, page):
    f = cv.f
    ip = s["wifi"].get("ip")
    hint = f"ssh easy@{ip}" if ip else "nessuna rete"
    hf = f.get("JetBrains Mono", "Regular", 30)
    cv.text(W / 2, H - 120, hint, hf, C["muted"], anchor="ms")
    for i in range(2):
        cx = W / 2 - 14 + i * 28
        cv.circle(cx, H - 70, 6, C["text2"] if i == page else C["track"])


PAGES = [page_overview, page_details, page_blank]


def render(fonts, sample, hist, page, now=None):
    cv = Canvas(fonts)
    PAGES[page](cv, sample, hist, now or datetime.now())
    return cv.frame()


# --------------------------------------------------------------------------- output

KDSETMODE, KD_TEXT, KD_GRAPHICS = 0x4B3A, 0x00, 0x01


class Framebuffer:
    def __init__(self, dev="/dev/fb0", tty="/dev/tty1"):
        base = "/sys/class/graphics/" + os.path.basename(dev)
        self.stride = int(_read(base + "/stride"))
        self.fb = open(dev, "r+b", buffering=0)
        # stop the text console from drawing over us
        try:
            self.tty = os.open(tty, os.O_RDWR)
            fcntl.ioctl(self.tty, KDSETMODE, KD_GRAPHICS)
        except OSError:
            self.tty = None

    def show(self, img):
        raw = img.convert("RGB").tobytes("raw", "BGRX")
        row = W * 4
        if self.stride == row:
            buf = raw
        else:
            pad = b"\0" * (self.stride - row)
            buf = b"".join(raw[i:i + row] + pad for i in range(0, len(raw), row))
        self.fb.seek(0)
        self.fb.write(buf)

    def close(self):
        if self.tty is not None:
            fcntl.ioctl(self.tty, KDSETMODE, KD_TEXT)
            os.close(self.tty)


class Keys(threading.Thread):
    """Volume up/down switch pages, power toggles the blank page."""

    EVENT = struct.Struct("llHHi")
    KEY_VOLUMEDOWN, KEY_VOLUMEUP, KEY_POWER = 114, 115, 116

    def __init__(self, on_key):
        super().__init__(daemon=True)
        self.on_key = on_key
        self.fds = []
        for path in glob.glob("/dev/input/event*"):
            try:
                self.fds.append(os.open(path, os.O_RDONLY | os.O_NONBLOCK))
            except OSError:
                pass

    def run(self):
        while self.fds:
            ready, _, _ = select.select(self.fds, [], [])
            for fd in ready:
                try:
                    data = os.read(fd, self.EVENT.size * 16)
                except BlockingIOError:
                    continue
                for i in range(0, len(data) - self.EVENT.size + 1, self.EVENT.size):
                    _, _, etype, code, value = self.EVENT.unpack_from(data, i)
                    if etype == 1 and value == 1:   # EV_KEY, press
                        self.on_key(code)


def run_device():
    fonts = Fonts()
    collector = Collector()
    hist = History(HISTORY_FILE)
    fb = Framebuffer()
    state = {"page": 0, "last": 0}
    wake = threading.Event()

    def on_key(code):
        if code == Keys.KEY_POWER:
            state["page"] = 2 if state["page"] != 2 else state["last"]
        elif state["page"] != 2:
            step = 1 if code == Keys.KEY_VOLUMEDOWN else -1
            state["page"] = (state["page"] + step) % 2
            state["last"] = state["page"]
        else:
            state["page"] = state["last"]
        wake.set()

    Keys(on_key).start()
    try:
        while True:
            s = collector.sample()
            hist.add(s)
            fb.show(render(fonts, s, hist, state["page"]))
            wake.wait(REFRESH_S)
            wake.clear()
    finally:
        fb.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--png")
    ap.add_argument("--page", type=int, default=0)
    ap.add_argument("--fake", action="store_true")
    a = ap.parse_args()
    if not a.png:
        return run_device()
    now = datetime.now()
    if a.fake:
        sample, hist = FakeCollector().sample(), History.fake(time.time())
    else:
        c = Collector()
        c.sample()
        time.sleep(0.5)
        sample, hist = c.sample(), History(HISTORY_FILE)
    render(Fonts(), sample, hist, a.page, now).save(a.png)


if __name__ == "__main__":
    main()
