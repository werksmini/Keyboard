"""
The settings panel: an overlay with Look / Sound / Samples / About tabs.

Widgets are laid out and drawn in the same pass; every tappable area is
recorded in self.hits as (rect, action), and taps are matched against the
areas from the last frame.
"""

from __future__ import annotations

import time

import pygame

from . import mods as M
from . import samples
from . import theme as T
from .settings import FADE_LENGTHS, VOLUMES
from .synth import INSTRUMENTS

TABS = [("look", "Look"), ("sound", "Sound"), ("knobs", "Knobs"), ("samples", "Samples"),
        ("about", "About")]


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def fit(s: str, size: int, max_w: int, weight=700) -> str:
    f = T.font(size, weight)
    if f.size(s)[0] <= max_w:
        return s
    while s and f.size(s + "…")[0] > max_w:
        s = s[:-1]
    return s + "…"


class SettingsPanel:
    def __init__(self, app):
        self.app = app
        self.open = False
        self.tab = "look"
        self.hits: list[tuple[pygame.Rect, tuple]] = []
        self.rect = pygame.Rect(36, 30, T.W - 72, T.H - 60)
        self.found: list[dict] = []
        self.found_page = 0
        self.lib_page = 0
        self.confirm: tuple[str, float] | None = None     # (action key, time) awaiting 2nd tap

    # ------------------------------------------------------------ control
    def show(self, tab=None):
        self.open = True
        if tab:
            self.tab = tab
        self.rescan()

    def rescan(self):
        try:
            self.found = samples.find_sources()
        except OSError:
            self.found = []
        samples.list_libraries.cache_clear()

    def tap(self, pos) -> bool:
        for rect, action in reversed(self.hits):
            if rect.collidepoint(pos):
                self.do(action)
                return True
        return True       # the panel swallows every tap while it is open

    def do(self, action):
        app, st = self.app, self.app.settings
        kind, val = action
        if kind == "close":
            self.open = False
        elif kind == "tab":
            self.tab = val
            if val == "samples":
                self.rescan()
        elif kind == "quit":
            if self._confirmed("quit"):
                app.running = False
        elif kind == "set":
            app.apply_setting(*val)
        elif kind == "inst":
            app.select_instrument(val)
        elif kind == "import":
            app.start_import(val)
        elif kind == "use":
            app.select_instrument(val)
        elif kind == "delete":
            if self._confirmed("delete:" + val):
                app.delete_library(val)
        elif kind == "rescan":
            self.rescan()
        elif kind == "page":
            which, d = val
            setattr(self, which, max(0, getattr(self, which) + d))
        elif kind == "receive":
            app.set_receive(val)
        elif kind == "knobs_on":
            app.set_knobs_visible(*val)
        elif kind == "knobs_reset":
            app.reset_knobs(val)
        elif kind == "header":
            if app.header_visible != val:
                app.toggle_header()

    def _confirmed(self, key) -> bool:
        """Dangerous buttons need two taps within 3 seconds."""
        now = time.monotonic()
        if self.confirm and self.confirm[0] == key and now - self.confirm[1] < 3:
            self.confirm = None
            return True
        self.confirm = (key, now)
        return False

    def _asking(self, key) -> bool:
        return bool(self.confirm and self.confirm[0] == key and time.monotonic() - self.confirm[1] < 3)

    # ------------------------------------------------------------ widgets
    def _hit(self, rect, action):
        self.hits.append((pygame.Rect(rect), action))

    def button(self, s, rect, label, action, active=False, size=26, color=None, radius=26):
        rect = pygame.Rect(rect)
        if color:
            s.blit(T.rounded(rect.w, rect.h, color, T.R(radius)), rect)
            fg = T.on_color(color)
        else:
            s.blit(T.button(rect.w, rect.h, active, radius), rect)
            fg = T.ON_FG if active else T.OFF_FG
        text = T.label(label)
        while size > 14 and T.font(size, 700).size(text)[0] > rect.w - 28:
            size -= 1                    # shrink long labels (e.g. upper-case themes) to fit
        t = T.text(text, size, fg, 700)
        s.blit(t, t.get_rect(center=(rect.centerx, rect.centery - 1)))
        self._hit(rect, action)

    def segmented(self, s, x, y, options, selected, make_action, h=56, size=24, min_w=110):
        """A row of joined buttons; options = list of labels."""
        f = T.font(size, 700)
        widths = [max(min_w, f.size(T.label(o))[0] + 44) for o in options]
        for i, (opt, w) in enumerate(zip(options, widths)):
            first, last = i == 0, i == len(options) - 1
            r = pygame.Rect(x, y, w, h)
            s.blit(T.button(w, h, i == selected, 28, corners=(first, last, last, first)), r)
            fg = T.ON_FG if i == selected else T.OFF_FG
            t = T.text(T.label(opt), size, fg, 700)
            s.blit(t, t.get_rect(center=(r.centerx, r.centery - 1)))
            self._hit(r, make_action(i))
            x += w + 4
        return x

    def row_label(self, s, x, y, title, note=None):
        s.blit(T.text(title, 28, T.INK, 700), (x, y + 8))
        if note:
            s.blit(T.text(note, 18, T.SOFT_INK, 500), (x, y + 44))

    # ------------------------------------------------------------ drawing
    def draw(self, s):
        self.hits = []
        dim = pygame.Surface((T.W, T.H), pygame.SRCALPHA)
        dim.fill((*T.CREAM, 215))
        s.blit(dim, (0, 0))
        p = self.rect
        s.blit(T.rounded(p.w, p.h, T.PAPER, T.R(30), 4 if T.OFF_BORDER else 0, T.INK), p)
        self._hit(p, ("none", None))

        # left column: tabs, then the always-there close-program button
        nav_x, y = p.x + 28, p.y + 30
        s.blit(T.text(T.label("settings"), 40, T.INK, 800), (nav_x, y - 4))
        y += 76
        for key, name in TABS:
            self.button(s, (nav_x, y, 220, 60), name, ("tab", key), active=self.tab == key, size=28)
            y += 72
        asking = self._asking("quit")
        self.button(s, (nav_x, p.bottom - 92, 220, 64),
                    "tap again to quit" if asking else "close program", ("quit", None),
                    color=T.RED, size=22 if asking else 26)
        pygame.draw.line(s, T.PANEL, (p.x + 276, p.y + 28), (p.x + 276, p.bottom - 28), 3)

        # close (X) in the top-right corner
        cr = pygame.Rect(p.right - 84, p.y + 22, 60, 60)
        s.blit(T.shape("circle", 60, T.ON_BG), cr)
        c = cr.center
        for d in ((-1, -1), (1, -1)):
            pygame.draw.line(s, T.ON_FG, (c[0] - 12 * d[0], c[1] - 12 * d[1]),
                             (c[0] + 12 * d[0], c[1] + 12 * d[1]), 6)
        self._hit(cr.inflate(16, 16), ("close", None))

        area = pygame.Rect(p.x + 310, p.y + 30, p.right - p.x - 310 - 110, p.h - 60)
        getattr(self, "draw_" + self.tab)(s, area)

    # ------------------------------------------------------------ tabs
    def draw_look(self, s, a):
        st = self.app.settings
        x, y = a.x, a.y
        s.blit(T.text("Theme", 28, T.INK, 700), (x, y + 6))
        cx = x + 270
        for name, pal in T.THEMES.items():
            r = pygame.Rect(cx, y, 250, 150)
            self._theme_card(s, r, name, pal, st["theme"] == name)
            self._hit(r, ("set", ("theme", name)))
            cx += 270
        y += 178
        rows = [
            ("Key labels", "what's written on the keys",
             ["ABC", "do re mi", "shapes only"], ["letters", "solfege", "none"], "labels"),
            ("Key fade", "keys glow, then fade",
             ["off", "taught notes", "all keys"], ["off", "taught", "all"], "fade"),
            ("Fade time", None, [n for n, _ in FADE_LENGTHS], [0, 1, 2], "fade_len"),
            ("Confetti", "shapes that pop out of the keys", ["on", "off"], [True, False], "confetti"),
        ]
        for title, note, labels, values, key in rows:
            self.row_label(s, x, y, title, note)
            sel = values.index(st[key]) if st[key] in values else 0
            self.segmented(s, x + 270, y, labels, sel,
                           lambda i, key=key, values=values: ("set", (key, values[i])))
            y += 86

    def _theme_card(self, s, r, name, pal, active):
        s.blit(T.rounded(r.w, r.h, T.ON_BG if active else T.PANEL, T.R(20)), r)
        inner = r.inflate(-12, -12)
        s.blit(T.rounded(inner.w, inner.h - 34, pal["CREAM"], max(3, int(14 * pal["RADIUS"]))), inner)
        # mini stage + keyboard in that theme's colours
        stage = pygame.Rect(inner.x + 10, inner.y + 8, inner.w - 20, 26)
        pygame.draw.rect(s, pal["PAPER"], stage, border_radius=max(2, int(8 * pal["RADIUS"])))
        pygame.draw.line(s, pal["SCOPE"], (stage.x + 70, stage.centery),
                         (stage.right - 10, stage.centery), 2)
        pygame.draw.rect(s, T.RED, (stage.x + 6, stage.y + 5, 52, 16), border_radius=3)
        kb = pygame.Rect(inner.x + 10, stage.bottom + 6, inner.w - 20, inner.h - 34 - 50)
        pygame.draw.rect(s, pal["CHARCOAL"], kb, border_radius=max(2, int(8 * pal["RADIUS"])))
        n = 9
        ww = (kb.w - 4) / n
        for i in range(n):
            pygame.draw.rect(s, pal["KEY_WHITE"], (kb.x + 2 + i * ww + 1, kb.y + 2, ww - 2, kb.h - 4),
                             border_bottom_left_radius=2, border_bottom_right_radius=2)
        for i in (0, 1, 3, 4, 5, 7):
            pygame.draw.rect(s, pal["KEY_BLACK"], (kb.x + 2 + (i + 1) * ww - ww * 0.3, kb.y + 2,
                                                   ww * 0.6, kb.h * 0.55))
        t = T.text(pal["label"], 24, T.ON_FG if active else T.INK, 700)
        s.blit(t, t.get_rect(center=(r.centerx, r.bottom - 22)))

    def draw_sound(self, s, a):
        app, st = self.app, self.app.settings
        x, y = a.x, a.y
        s.blit(T.text("Instrument", 28, T.INK, 700), (x, y + 6))
        keys = list(INSTRUMENTS) + [lib["key"] for lib in samples.list_libraries()]
        tile_w, tile_h, per_row = 228, 92, 5
        tx0, ty = x, y + 56
        for i, key in enumerate(keys[:15]):
            r = pygame.Rect(tx0 + (i % per_row) * (tile_w + 10), ty + (i // per_row) * (tile_h + 10),
                            tile_w, tile_h)
            active = app.instrument == key
            s.blit(T.button(r.w, r.h, active, 22), r)
            s.blit(T.instrument_icon(key, 60, True), (r.x + 14, r.centery - 30))
            name = fit(app.instrument_name(key), 22, r.w - 96)
            s.blit(T.text(name, 22, T.ON_FG if active else T.OFF_FG, 700), (r.x + 86, r.centery - 15))
            self._hit(r, ("inst", key))
        rows = (min(len(keys), 15) + per_row - 1) // per_row
        y = ty + rows * (tile_h + 10) + 24
        self.row_label(s, x, y, "Volume", "the system volume sets the top limit")
        self.segmented(s, x + 270, y, [n for n, _ in VOLUMES], st["volume"],
                       lambda i: ("set", ("volume", i)))
        y += 96
        e = app.engine
        info = f"engine: {e.name}"
        if hasattr(e, "device_name"):
            info += f" · {e.device_name} · latency {e.latency * 1000:.0f} ms · dropouts {e.xruns}"
        s.blit(T.text(info, 20, T.SOFT_INK, 500), (x, y))

    def draw_knobs(self, s, a):
        app, st = self.app, self.app.settings
        x, y = a.x, a.y
        s.blit(T.text("Knobs on the play screen", 28, T.INK, 700), (x, y + 6))
        s.blit(T.text("Each instrument's knobs change its recipe. Drag a knob up or right to turn it up; "
                      "double-tap it to put it back.", 18, T.SOFT_INK, 500), (x, y + 44))
        y += 86
        for key, knobs in M.KNOBS.items():
            r = pygame.Rect(x, y, a.w, 68)
            s.blit(T.rounded(r.w, r.h, T.CREAM, T.R(18)), r)
            s.blit(T.instrument_icon(key, 48, True), (r.x + 10, r.y + 10))
            s.blit(T.text(app.instrument_name(key), 24, T.INK, 700), (r.x + 72, r.y + 6))
            names = " · ".join(k.label for k in knobs)
            s.blit(T.text(names, 17, T.SOFT_INK, 500), (r.x + 72, r.y + 38))
            on = st["knobs_on"].get(key, True)
            nx = self.segmented(s, r.right - 380, r.y + 8, ["show", "hide"], 0 if on else 1,
                                lambda i, key=key: ("knobs_on", (key, i == 0)), h=52, min_w=96)
            changed = any(abs(v - M.defaults(key).get(k, v)) > 0.005
                          for k, v in st["mods"].get(key, {}).items())
            if changed:
                self.button(s, (r.right - 160, r.y + 8, 146, 52), "reset", ("knobs_reset", key), size=22)
            else:
                t = T.text("as designed", 18, T.SOFT_INK, 500)
                s.blit(t, t.get_rect(center=(r.right - 87, r.centery)))
            y += 76

    def draw_samples(self, s, a):
        app = self.app
        col_w = (a.w - 40) // 2
        rows_per_page = 4
        # ---- left: things that can be imported
        x, y = a.x, a.y
        s.blit(T.text("Add sounds", 28, T.INK, 700), (x, y + 6))
        self.button(s, (x + col_w - 130, y, 130, 48), "look again", ("rescan", None), size=20)
        y += 64
        items = self.found
        self.found_page = min(self.found_page, max(0, (len(items) - 1) // rows_per_page))
        page = items[self.found_page * rows_per_page:(self.found_page + 1) * rows_per_page]
        if not items:
            for i, line in enumerate(["Nothing found yet. Put a Decent Samples",
                                      ".dslibrary, a .zip of WAVs or .wav files",
                                      "on a USB stick or in ~/Keyboard/samples,",
                                      "or send them from a computer (below)."]):
                s.blit(T.text(line, 21, T.SOFT_INK, 500), (x, y + i * 30))
        for item in page:
            self._source_row(s, pygame.Rect(x, y, col_w, 66), item)
            y += 76
        self._pager(s, x, a.y + 64 + rows_per_page * 76, col_w, len(items), rows_per_page, "found_page")

        # ---- right: installed libraries
        x, y = a.x + col_w + 40, a.y
        s.blit(T.text("Your sounds", 28, T.INK, 700), (x, y + 6))
        y += 64
        libs = samples.list_libraries()
        self.lib_page = min(self.lib_page, max(0, (len(libs) - 1) // rows_per_page))
        if not libs:
            s.blit(T.text("Imported sounds will appear here.", 21, T.SOFT_INK, 500), (x, y))
        for lib in libs[self.lib_page * rows_per_page:(self.lib_page + 1) * rows_per_page]:
            self._library_row(s, pygame.Rect(x, y, col_w, 66), lib)
            y += 76
        self._pager(s, x, a.y + 64 + rows_per_page * 76, col_w, len(libs), rows_per_page, "lib_page")

        # ---- bottom: status + receive from computer
        y = a.bottom - 128
        status = app.import_status
        if status.get("text"):
            s.blit(T.text(fit(status["text"], 22, a.w), 22, T.RED if status.get("error") else T.INK,
                          700), (a.x, y - 10))
            if status.get("busy"):
                bar = pygame.Rect(a.x, y + 22, a.w, 10)
                pygame.draw.rect(s, T.PANEL, bar, border_radius=5)
                pygame.draw.rect(s, T.ON_BG, (bar.x, bar.y, int(bar.w * status.get("frac", 0)), 10),
                                 border_radius=5)
        y += 46
        self.row_label(s, a.x, y, "Receive from a computer")
        on = app.settings["receive"]
        nx = self.segmented(s, a.x + 360, y, ["off", "on"], 1 if on else 0,
                            lambda i: ("receive", bool(i)), min_w=90)
        if on and app.upload_urls:
            s.blit(T.text("open in a browser:", 18, T.SOFT_INK, 500), (nx + 20, y + 2))
            s.blit(T.text("   ".join(app.upload_urls), 22, T.INK, 700), (nx + 20, y + 24))
        elif app.upload_error:
            s.blit(T.text(app.upload_error, 20, T.RED, 700), (nx + 20, y + 16))

    def _source_row(self, s, r, item):
        s.blit(T.rounded(r.w, r.h, T.CREAM, T.R(18)), r)
        where = {"usb": "USB stick", "folder": "samples folder"}.get(item["where"], item["where"])
        s.blit(T.text(fit(item["name"], 24, r.w - 170), 24, T.INK, 700), (r.x + 18, r.y + 6))
        s.blit(T.text(f"{where} · {human_size(item['bytes'])}", 18, T.SOFT_INK, 500), (r.x + 18, r.y + 38))
        busy = self.app.import_status.get("busy")
        if not busy:
            self.button(s, (r.right - 124, r.y + 9, 110, 48), "add", ("import", item["path"]), size=22)

    def _library_row(self, s, r, lib):
        app = self.app
        s.blit(T.rounded(r.w, r.h, T.CREAM, T.R(18)), r)
        s.blit(T.instrument_icon(lib["key"], 46, True), (r.x + 10, r.y + 10))
        s.blit(T.text(fit(lib["name"], 24, r.w - 330), 24, T.INK, 700), (r.x + 68, r.y + 6))
        s.blit(T.text(f"{lib['zones']} recordings · {human_size(lib['bytes'])}", 18, T.SOFT_INK, 500),
               (r.x + 68, r.y + 38))
        active = app.instrument == lib["key"]
        self.button(s, (r.right - 254, r.y + 9, 110, 48), "playing" if active else "use",
                    ("use", lib["key"]), active=active, size=22)
        asking = self._asking("delete:" + lib["key"])
        self.button(s, (r.right - 136, r.y + 9, 122, 48), "sure?" if asking else "delete",
                    ("delete", lib["key"]), size=22, color=T.RED if asking else None)

    def _pager(self, s, x, y, w, n, per, attr):
        pages = (n + per - 1) // per
        if pages <= 1:
            return
        cur = getattr(self, attr)
        t = T.text(f"{cur + 1} / {pages}", 20, T.SOFT_INK, 700)
        s.blit(t, (x + w // 2 - t.get_width() // 2, y + 10))
        if cur > 0:
            self.button(s, (x + w // 2 - 150, y, 90, 44), "back", ("page", (attr, -1)), size=22)
        if cur < pages - 1:
            self.button(s, (x + w // 2 + 60, y, 90, 44), "more", ("page", (attr, 1)), size=22)

    def draw_about(self, s, a):
        app = self.app
        x, y = a.x, a.y
        self.row_label(s, x, y, "Top bar", "hide it to make the keys bigger")
        self.segmented(s, x + 270, y, ["show", "hide"], 0 if app.header_visible else 1,
                       lambda i: ("header", i == 0))
        y += 110
        lines = [
            ("keyboard", 34, T.INK, 800),
            ("A learning piano for Raspberry Pi. Every sound is made live by a small synthesizer", 22, T.INK, 500),
            ("written in Python, or played from your own recorded sample libraries.", 22, T.INK, 500),
            ("", 12, T.INK, 500),
            ("Grown-up shortcuts: hold the logo for 3 seconds to quit · Esc quits · Tab hides the top bar", 20, T.SOFT_INK, 500),
            ("F3 shows audio stats · github.com/werksmini/Keyboard", 20, T.SOFT_INK, 500),
        ]
        for txt, size, col, w in lines:
            if txt:
                s.blit(T.text(txt, size, col, w), (x, y))
            y += size + 16
