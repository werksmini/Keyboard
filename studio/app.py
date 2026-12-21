"""
Studio: a quiet place to make ambient music on the Pi's touchscreen.

    source  ──►  pedalboard (filter → cloud → tape → reverb, drag to reorder)
                 └──►  looper (4 layers)  ──►  out  (and to a WAV file)

Play the keyboard at the bottom. HOLD latches notes so drones keep sounding.
Everything you set is saved to ~/.config/keyboard/studio.json.
"""

from __future__ import annotations

import json
import math
import time
from datetime import datetime
from pathlib import Path

import pygame

from piano import theme as T
from . import look as L
from . import sources as S
from .engine import (FIRST_LEN, LAYER0, LOOP_LEN, LOOP_POS, PEAK_L, PEAK_R, REC_FRAMES, SCOPE0,
                     SCOPE_N, SR, make_engine)
from .fx import DEFAULT_ORDER, PEDALS
from .looper import LAYERS

STATE_PATH = Path.home() / ".config/keyboard/studio.json"
RECORD_DIR = Path.home() / "Music/Studio"

TOP_H = 58
BOARD = pygame.Rect(16, 66, L.W - 32, 236)
LOOPS = pygame.Rect(16, 314, L.W - 32, 128)
KEYS = pygame.Rect(16, 454, L.W - 32, L.H - 454 - 12)
SOURCE_W = 336
GAP = 22
N_WHITE = 15
WHITE_PCS = [0, 2, 4, 5, 7, 9, 11]
BLACK_AFTER = {0: 1, 2: 3, 5: 6, 7: 8, 9: 10}
OCTAVES = [36, 48, 60, 72]
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
KNOB = 58


class StudioApp:
    def __init__(self, engine="auto", fullscreen=True, headless=False, audio=None):
        pygame.init()
        flags = pygame.SCALED | (pygame.FULLSCREEN if fullscreen else 0)
        self.screen = pygame.display.set_mode((L.W, L.H), flags, vsync=0 if headless else 1)
        pygame.display.set_caption("Studio")
        pygame.mouse.set_visible(not fullscreen)
        self.screen.fill(L.BG)
        t = L.text("Studio — warming up", 28, L.SOFT, 500)
        self.screen.blit(t, t.get_rect(center=(L.W // 2, L.H // 2)))
        pygame.display.flip()
        self.headless = headless
        self.clock = pygame.time.Clock()
        self.engine = make_engine(engine, **(audio or {}))
        self.state = self._load_state()
        self.pointers: dict = {}
        self.held: dict[int, int] = {}       # midi -> fingers holding it
        self.latched: set[int] = set()
        self.menu = False
        self.drag = None                     # pedal being dragged: (key, grab offset x, current x)
        self.quit_ask = 0.0
        self.clear_ask: tuple[int, float] | None = None
        self.last_tap: tuple = (None, 0.0)
        self.running = True
        self.dirty = None
        self._send_everything()

    # ------------------------------------------------------------ state
    def _load_state(self) -> dict:
        st = {"instrument": "pad", "knobs": {}, "octave": 48, "hold": False, "volume": 0.9,
              "order": list(DEFAULT_ORDER), "pedals": {},
              "layers": [{"mute": False, "reverse": False, "half": False, "volume": 0.85}
                         for _ in range(LAYERS)]}
        try:
            saved = json.loads(STATE_PATH.read_text())
            st.update({k: v for k, v in saved.items() if k in st})
        except (OSError, ValueError):
            pass
        if sorted(st["order"]) != sorted(DEFAULT_ORDER):
            st["order"] = list(DEFAULT_ORDER)
        if st["instrument"] not in dict(S.all_sources()):
            st["instrument"] = "pad"
        for k, cls in PEDALS.items():
            ped = cls()
            if k in ("filter", "cloud"):
                ped.on = False
            st["pedals"].setdefault(k, ped.state())
        return st

    def save(self):
        try:
            STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            STATE_PATH.write_text(json.dumps(self.state, indent=1))
        except OSError:
            pass
        self.dirty = None

    def touched(self):
        self.dirty = time.monotonic()

    def _send_everything(self):
        st = self.state
        self.engine.send("inst", st["instrument"], self.knob_values())
        for k, ped in st["pedals"].items():
            self.engine.send("pedal", k, ped["p"], ped["c"], ped["on"])
        self.engine.send("order", st["order"])
        self.engine.send("vol", st["volume"])
        for i, layer in enumerate(st["layers"]):
            for what in ("mute", "reverse", "half", "volume"):
                self.engine.send("loop", what, i, layer[what])

    # ------------------------------------------------------------ source + knobs
    def knob_values(self, key=None) -> dict:
        key = key or self.state["instrument"]
        return {**S.default_knobs(key), **self.state["knobs"].get(key, {})}

    def set_instrument(self, key):
        self.release_all()
        self.state["instrument"] = key
        self.engine.send("inst", key, self.knob_values())
        self.touched()

    def source_knobs(self):
        """[(rect, knob)] for the current instrument's knobs."""
        knobs = S.knobs_for(self.state["instrument"])
        r = self.source_rect()
        if not knobs:
            return []
        slot = (r.w - 24) / max(4, len(knobs))
        return [(pygame.Rect(int(r.x + 12 + slot * i + (slot - KNOB) / 2), r.y + 62, KNOB, KNOB), k)
                for i, k in enumerate(knobs)]

    def source_rect(self):
        return pygame.Rect(BOARD.x, BOARD.y, SOURCE_W, BOARD.h)

    # ------------------------------------------------------------ pedals
    def pedal_w(self):
        return (BOARD.right - (BOARD.x + SOURCE_W + GAP) - 3 * GAP) / 4

    def pedal_rect(self, slot: int) -> pygame.Rect:
        w = self.pedal_w()
        x = BOARD.x + SOURCE_W + GAP + slot * (w + GAP)
        return pygame.Rect(int(x), BOARD.y, int(w), BOARD.h)

    def pedal_parts(self, key, rect):
        cls = PEDALS[key]
        n = len(cls.knobs)
        slot = (rect.w - 16) / 4
        x0 = rect.x + 8 + (rect.w - 16 - slot * n) / 2
        knobs = [(pygame.Rect(int(x0 + slot * i + (slot - KNOB) / 2), rect.y + 62, KNOB, KNOB), kid)
                 for i, (kid, _, _) in enumerate(cls.knobs)]
        foot = pygame.Rect(rect.right - 50, rect.y + 10, 38, 38)
        chips = []
        cx = rect.x + 12
        for cid, options in cls.chips:
            w = max(L.font(14, 600).size(o)[0] for o in options) + 30
            chips.append((pygame.Rect(cx, rect.bottom - 46, w, 34), cid))
            cx += w + 8
        head = pygame.Rect(rect.x, rect.y, rect.w - 56, 54)
        return knobs, foot, chips, head

    def set_pedal(self, key, params=None, chips=None, on=None, save=True):
        ped = self.state["pedals"][key]
        if params:
            ped["p"].update(params)
        if chips:
            ped["c"].update(chips)
        if on is not None:
            ped["on"] = on
        self.engine.send("pedal", key, params, chips, on)
        if save:
            self.touched()

    # ------------------------------------------------------------ looper
    def layer_rect(self, i):
        w = (LOOPS.w - 3 * 14) / 4
        return pygame.Rect(int(LOOPS.x + i * (w + 14)), LOOPS.y, int(w), LOOPS.h)

    def layer_parts(self, i):
        r = self.layer_rect(i)
        rec = pygame.Rect(r.x + 14, r.y + 14, 64, 64)
        chips = {}
        x = r.x + 14
        for name in ("mute", "reverse", "half", "clear"):
            w = L.font(14, 600).size(self._chip_label(name, i))[0] + 26
            chips[name] = pygame.Rect(x, r.bottom - 42, w, 30)
            x += w + 6
        vol = pygame.Rect(r.right - 60, r.y + 12, 46, 46)
        return rec, chips, vol

    def _chip_label(self, name, i):
        if name == "clear":
            ask = self.clear_ask and self.clear_ask[0] == i and time.monotonic() - self.clear_ask[1] < 2.5
            return "sure?" if ask else "clear"
        return {"mute": "mute", "reverse": "reverse", "half": "½ speed"}[name]

    def loop_info(self, i):
        sh = self.engine.shared
        b = LAYER0 + 4 * i
        return {"has": sh[b] > 0, "rec": sh[b + 1] > 0, "level": sh[b + 2]}

    # ------------------------------------------------------------ keyboard
    def keys(self):
        ww = KEYS.w / N_WHITE
        base = self.state["octave"]
        whites, blacks = [], []
        for i in range(N_WHITE):
            m = base + 12 * (i // 7) + WHITE_PCS[i % 7]
            r = pygame.Rect(round(KEYS.x + i * ww + 2), KEYS.y, round(ww - 4), KEYS.h)
            whites.append((m, r, False, pygame.Rect(round(KEYS.x + i * ww), KEYS.y, round(ww) + 1, KEYS.h)))
        bw, bh = int(ww * 0.56), int(KEYS.h * 0.6)
        for i in range(N_WHITE - 1):
            pc = WHITE_PCS[i % 7]
            if pc in BLACK_AFTER:
                m = base + 12 * (i // 7) + BLACK_AFTER[pc]
                cx = KEYS.x + (i + 1) * ww
                r = pygame.Rect(int(cx - bw / 2), KEYS.y, bw, bh)
                blacks.append((m, r, True, r.inflate(6, 4)))
        return blacks + whites

    def key_at(self, pos):
        for m, r, black, hit in self.keys():
            if hit.collidepoint(pos):
                return m
        return None

    def octave_buttons(self):
        out = []
        ww = KEYS.w / N_WHITE
        bw = int(ww * 0.56)
        if self.state["octave"] > OCTAVES[0]:
            left_c = (KEYS.x + KEYS.x + ww - bw / 2) / 2      # the part of the low C left of C#
            out.append((pygame.Rect(int(left_c - 19), KEYS.y + 14, 38, 38), -1))
        if self.state["octave"] < OCTAVES[-1]:
            out.append((pygame.Rect(int(KEYS.right - ww / 2 - 19), KEYS.y + 14, 38, 38), 1))
        return out

    def note_on(self, m):
        n = self.held.get(m, 0)
        self.held[m] = n + 1
        if n == 0:
            self.engine.send("on", m, 0.85)

    def note_off(self, m):
        n = self.held.get(m, 0) - 1
        if n <= 0:
            self.held.pop(m, None)
            if m not in self.latched:
                self.engine.send("off", m)
        else:
            self.held[m] = n

    def release_all(self):
        for m in list(self.held) + list(self.latched):
            self.engine.send("off", m)
        self.held.clear()
        self.latched.clear()

    # ------------------------------------------------------------ top bar
    def top_buttons(self):
        return {
            "hold": pygame.Rect(L.W - 518, 12, 104, 36),
            "rec": pygame.Rect(L.W - 402, 12, 132, 36),
            "quit": pygame.Rect(L.W - 56, 10, 40, 40),
        }

    def toggle_record(self):
        sh = self.engine.shared
        if sh[REC_FRAMES] >= 0:
            self.engine.send("record", None)
        else:
            RECORD_DIR.mkdir(parents=True, exist_ok=True)
            path = RECORD_DIR / f"studio-{datetime.now():%Y%m%d-%H%M%S}.wav"
            self.engine.send("record", str(path))
            self.last_recording = path
            sh[REC_FRAMES] = 0              # show it straight away (the audio process confirms)

    # ------------------------------------------------------------ input
    def pointer_down(self, pid, pos):
        now = time.monotonic()
        if self.menu:
            for r, key in self.menu_rows():
                if r.collidepoint(pos):
                    self.set_instrument(key)
            self.menu = False
            self.pointers[pid] = "menu"
            return
        tb = self.top_buttons()
        if tb["quit"].inflate(10, 10).collidepoint(pos):
            if now - self.quit_ask < 3:
                self.running = False
            self.quit_ask = now
            self.pointers[pid] = "x"
            return
        if tb["hold"].collidepoint(pos):
            self.state["hold"] = not self.state["hold"]
            if not self.state["hold"]:
                for m in list(self.latched):
                    self.latched.discard(m)
                    if m not in self.held:
                        self.engine.send("off", m)
            self.touched()
            self.pointers[pid] = "x"
            return
        if tb["rec"].collidepoint(pos):
            self.toggle_record()
            self.pointers[pid] = "x"
            return
        # source card
        src = self.source_rect()
        if pygame.Rect(src.x, src.y, src.w, 54).collidepoint(pos):
            self.menu = True
            self.pointers[pid] = "x"
            return
        for r, k in self.source_knobs():
            if r.inflate(16, 40).collidepoint(pos):
                return self._grab_knob(pid, pos, ("src", k.id), self.knob_values()[k.id])
        # pedals
        for slot, key in enumerate(self.state["order"]):
            rect = self.pedal_rect(slot)
            if not rect.collidepoint(pos):
                continue
            knobs, foot, chips, head = self.pedal_parts(key, rect)
            ped = self.state["pedals"][key]
            if foot.inflate(12, 12).collidepoint(pos):
                self.set_pedal(key, on=not ped["on"])
                self.pointers[pid] = "x"
                return
            for r, cid in chips:
                if r.collidepoint(pos):
                    n = len(dict(PEDALS[key].chips)[cid])
                    self.set_pedal(key, chips={cid: (ped["c"][cid] + 1) % n})
                    self.pointers[pid] = "x"
                    return
            for r, kid in knobs:
                if r.inflate(16, 40).collidepoint(pos):
                    return self._grab_knob(pid, pos, ("pedal", key, kid), ped["p"][kid])
            if head.collidepoint(pos):
                self.drag = [key, pos[0] - rect.x, rect.x]
                self.pointers[pid] = "drag"
                return
            self.pointers[pid] = "x"
            return
        # loops
        for i in range(LAYERS):
            if not self.layer_rect(i).collidepoint(pos):
                continue
            rec, chips, vol = self.layer_parts(i)
            layer = self.state["layers"][i]
            if rec.inflate(10, 10).collidepoint(pos):
                self.engine.send("loop", "rec", i, None)
            elif vol.inflate(10, 10).collidepoint(pos):
                return self._grab_knob(pid, pos, ("layer", i), layer["volume"])
            else:
                for name, r in chips.items():
                    if r.collidepoint(pos):
                        if name == "clear":
                            if self.clear_ask and self.clear_ask[0] == i and now - self.clear_ask[1] < 2.5:
                                self.engine.send("loop", "clear", i, None)
                                self.clear_ask = None
                            else:
                                self.clear_ask = (i, now)
                        else:
                            layer[name] = not layer[name]
                            self.engine.send("loop", name, i, layer[name])
                            self.touched()
            self.pointers[pid] = "x"
            return
        # keyboard
        for r, d in self.octave_buttons():
            if r.inflate(16, 16).collidepoint(pos):
                i = OCTAVES.index(self.state["octave"]) if self.state["octave"] in OCTAVES else 1
                self.release_all()
                self.state["octave"] = OCTAVES[max(0, min(len(OCTAVES) - 1, i + d))]
                self.touched()
                self.pointers[pid] = "x"
                return
        m = self.key_at(pos)
        if m is not None:
            if self.state["hold"]:
                if m in self.latched:               # tap a latched note to let it go
                    self.latched.discard(m)
                    if m not in self.held:
                        self.engine.send("off", m)
                    self.pointers[pid] = "x"
                    return
                self.latched.add(m)
            self.pointers[pid] = ("key", m)
            self.note_on(m)

    def _grab_knob(self, pid, pos, target, value):
        now = time.monotonic()
        if self.last_tap[0] == target and now - self.last_tap[1] < 0.35:      # double tap: reset
            self._set_knob(target, self._knob_default(target), save=True)
            self.last_tap = (None, 0)
            self.pointers[pid] = "x"
            return
        self.last_tap = (target, now)
        self.pointers[pid] = ("knob", target, value, pos)

    def _knob_default(self, target):
        if target[0] == "src":
            return S.default_knobs(self.state["instrument"])[target[1]]
        if target[0] == "pedal":
            return dict((k, d) for k, _, d in PEDALS[target[1]].knobs)[target[2]]
        return 0.85

    def _set_knob(self, target, v, save=False):
        v = round(max(0.0, min(1.0, v)), 4)
        if target[0] == "src":
            key = self.state["instrument"]
            self.state["knobs"].setdefault(key, {})[target[1]] = v
            self.engine.send("inst", key, self.knob_values())
        elif target[0] == "pedal":
            self.set_pedal(target[1], params={target[2]: v}, save=False)
        else:
            self.state["layers"][target[1]]["volume"] = v
            self.engine.send("loop", "volume", target[1], v)
        if save:
            self.touched()

    def pointer_move(self, pid, pos):
        p = self.pointers.get(pid)
        if isinstance(p, tuple) and p[0] == "knob":
            _, target, start, origin = p
            self._set_knob(target, start + ((pos[0] - origin[0]) - (pos[1] - origin[1])) / 200)
        elif p == "drag" and self.drag:
            self.drag[2] = pos[0] - self.drag[1]
        elif isinstance(p, tuple) and p[0] == "key" and not self.state["hold"]:
            m = self.key_at(pos)
            if m != p[1]:                       # slide across the keys
                self.note_off(p[1])
                if m is not None:
                    self.note_on(m)
                    self.pointers[pid] = ("key", m)
                else:
                    self.pointers[pid] = "x"

    def pointer_up(self, pid, pos):
        p = self.pointers.pop(pid, None)
        if isinstance(p, tuple) and p[0] == "knob":
            self.touched()
        elif isinstance(p, tuple) and p[0] == "key":
            if not self.state["hold"]:
                self.note_off(p[1])
            else:
                self.held[p[1]] = max(0, self.held.get(p[1], 1) - 1)
                if not self.held[p[1]]:
                    self.held.pop(p[1])
        elif p == "drag" and self.drag:
            key, _, x = self.drag
            order = [k for k in self.state["order"] if k != key]
            centers = [self.pedal_rect(i).centerx for i in range(4)]
            mid = x + self.pedal_w() / 2
            slot = min(range(4), key=lambda i: abs(centers[i] - mid))
            order.insert(slot, key)
            self.state["order"] = order
            self.engine.send("order", order)
            self.drag = None
            self.touched()

    def handle(self, e):
        if e.type == pygame.QUIT:
            self.running = False
        elif e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE:
            self.running = False
        elif e.type == pygame.FINGERDOWN:
            self.pointer_down(("f", e.finger_id), (e.x * L.W, e.y * L.H))
        elif e.type == pygame.FINGERMOTION:
            self.pointer_move(("f", e.finger_id), (e.x * L.W, e.y * L.H))
        elif e.type == pygame.FINGERUP:
            self.pointer_up(("f", e.finger_id), (e.x * L.W, e.y * L.H))
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1 and not getattr(e, "touch", False):
            self.pointer_down("mouse", e.pos)
        elif e.type == pygame.MOUSEMOTION and e.buttons[0] and not getattr(e, "touch", False):
            self.pointer_move("mouse", e.pos)
        elif e.type == pygame.MOUSEBUTTONUP and e.button == 1 and not getattr(e, "touch", False):
            self.pointer_up("mouse", e.pos)

    # ------------------------------------------------------------ drawing
    def draw(self):
        s = self.screen
        s.fill(L.BG)
        self.draw_top(s)
        self.draw_source(s)
        self.draw_pedals(s)
        self.draw_loops(s)
        self.draw_keys(s)
        if self.menu:
            self.draw_menu(s)

    def draw_top(self, s):
        s.blit(L.text("Studio", 26, L.TEXT, 600), (22, 13))
        s.blit(L.text("source  →  pedals  →  loops", 15, L.DIM, 500), (130, 22))
        sh = self.engine.shared
        tb = self.top_buttons()
        hold = self.state["hold"]
        r = tb["hold"]
        s.blit(L.box(r.w, r.h, L.ACCENT["red"] if hold else L.PANEL2, 18), r)
        t = L.text("hold" + (f"  {len(self.latched)}" if hold and self.latched else ""), 16,
                   L.BG if hold else L.TEXT, 600)
        s.blit(t, t.get_rect(center=r.center))
        r = tb["rec"]
        recording = sh[REC_FRAMES] >= 0
        s.blit(L.box(r.w, r.h, L.PANEL2, 18, 2 if recording else 0, L.ACCENT["red"]), r)
        blink = recording and int(time.monotonic() * 2) % 2 == 0
        pygame.draw.circle(s, L.ACCENT["red"] if (blink or not recording) else L.PANEL, (r.x + 20, r.centery), 7)
        label = "record" if not recording else "%d:%02d" % divmod(int(max(0, sh[REC_FRAMES]) / SR), 60)
        s.blit(L.text(label, 16, L.TEXT, 600), (r.x + 36, r.centery - 10))
        # output meter
        mx = L.W - 252
        for j, peak in enumerate((sh[PEAK_L], sh[PEAK_R])):
            bar = pygame.Rect(mx, 20 + j * 12, 120, 6)
            pygame.draw.rect(s, L.PANEL2, bar, border_radius=3)
            w = int(min(1.0, peak) * bar.w)
            col = L.ACCENT["green"] if peak < 0.7 else (L.ACCENT["yellow"] if peak < 0.95 else L.ACCENT["red"])
            pygame.draw.rect(s, col, (bar.x, bar.y, w, 6), border_radius=3)
        load = sh[2]                                     # share of each audio block's time used
        t = L.text(f"cpu {load * 100:.0f}%", 12, L.DIM if load < 0.6 else L.ACCENT["red"], 500)
        s.blit(t, (mx + 128, 22))
        q = tb["quit"]
        asking = time.monotonic() - self.quit_ask < 3
        pygame.draw.circle(s, L.ACCENT["red"] if asking else L.PANEL2, q.center, 20)
        for d in (-1, 1):
            pygame.draw.line(s, L.TEXT, (q.centerx - 7, q.centery - 7 * d), (q.centerx + 7, q.centery + 7 * d), 3)
        if asking:
            t = L.text("tap again to close", 14, L.ACCENT["red"], 600)
            s.blit(t, (q.x - t.get_width() - 10, q.centery - 9))
        pygame.draw.line(s, L.LINE, (16, TOP_H), (L.W - 16, TOP_H), 1)

    def _knob_label(self, s, rect, label, enabled=True, highlight=False):
        t = L.text(label, 13, L.TEXT if highlight else (L.SOFT if enabled else L.DIM), 500)
        s.blit(t, t.get_rect(midtop=(rect.centerx, rect.bottom + 6)))

    def _dragging(self, target):
        return any(isinstance(p, tuple) and p[0] == "knob" and p[1] == target for p in self.pointers.values())

    def draw_source(self, s):
        r = self.source_rect()
        key = self.state["instrument"]
        col = L.ACCENT["red"]
        s.blit(L.box(r.w, r.h, L.PANEL, 14), r)
        pygame.draw.circle(s, col, (r.x + 22, r.y + 27), 7)
        name = dict(S.all_sources()).get(key, key)
        s.blit(L.text(L.fit(name, 22, r.w - 110, 600), 22, L.TEXT, 600), (r.x + 38, r.y + 13))
        s.blit(L.tri(14, L.SOFT, "down"), (r.right - 34, r.y + 20))
        s.blit(L.text("source", 12, L.DIM, 500), (r.right - 90, r.y + 19))
        vals = self.knob_values()
        knobs = self.source_knobs()
        for kr, k in knobs:
            s.blit(L.knob(KNOB, vals[k.id], col), kr)
            self._knob_label(s, kr, k.label, highlight=self._dragging(("src", k.id)))
        if not knobs:
            t = L.text("a recorded sample library", 15, L.SOFT, 500)
            s.blit(t, (r.x + 22, r.y + 80))
        # live waveform of the output
        sc = self.engine.shared[SCOPE0:SCOPE0 + SCOPE_N]
        area = pygame.Rect(r.x + 16, r.bottom - 56, r.w - 32, 42)
        pygame.draw.line(s, L.LINE, (area.x, area.centery), (area.right, area.centery), 1)
        step = max(1, SCOPE_N // area.w)
        pts = [(area.x + i / step, area.centery - float(sc[i]) * area.h * 1.4)
               for i in range(0, SCOPE_N, step)][: area.w]
        if len(pts) > 1:
            pygame.draw.lines(s, L.SOFT, False, pts, 2)

    def draw_pedals(self, s):
        order = self.state["order"]
        # signal flow line under the cards
        y = BOARD.y + 27
        pygame.draw.line(s, L.LINE, (BOARD.x + SOURCE_W, y), (BOARD.right, y), 2)
        for slot, key in enumerate(order):
            rect = self.pedal_rect(slot)
            if self.drag and self.drag[0] == key:
                continue
            self._draw_pedal(s, key, rect)
        if self.drag:
            key, _, x = self.drag
            rect = self.pedal_rect(order.index(key))
            rect.x = int(x)
            rect.y -= 6
            self._draw_pedal(s, key, rect, lifted=True)

    def _draw_pedal(self, s, key, rect, lifted=False):
        cls = PEDALS[key]
        ped = self.state["pedals"][key]
        on = ped["on"]
        col = L.ACCENT[cls.color]
        s.blit(L.box(rect.w, rect.h, L.PANEL2 if lifted else L.PANEL, 14, 2 if lifted else 0, col), rect)
        knobs, foot, chips, head = self.pedal_parts(key, rect)
        if on:
            pygame.draw.circle(s, col, (rect.x + 22, rect.y + 27), 7)
        else:
            pygame.draw.circle(s, L.DIM, (rect.x + 22, rect.y + 27), 7, 2)
        s.blit(L.text(cls.name, 20, L.TEXT if on else L.SOFT, 600), (rect.x + 38, rect.y + 15))
        # footswitch: a ring with an LED
        pygame.draw.circle(s, L.LINE, foot.center, 19)
        pygame.draw.circle(s, L.PANEL2, foot.center, 15)
        pygame.draw.circle(s, col if on else L.BG, foot.center, 6)
        labels = {k: lab for k, lab, _ in cls.knobs}
        for kr, kid in knobs:
            s.blit(L.knob(KNOB, ped["p"][kid], col, on), kr)
            self._knob_label(s, kr, labels[kid], on, self._dragging(("pedal", key, kid)))
        for cr, cid in chips:
            options = dict(cls.chips)[cid]
            val = ped["c"][cid]
            active = val != 0
            s.blit(L.box(cr.w, cr.h, col if active and on else L.PANEL2, 16), cr)
            t = L.text(options[val], 14, L.BG if active and on else (L.TEXT if on else L.DIM), 600)
            s.blit(t, t.get_rect(center=cr.center))
        gx = foot.x - 22                                   # grip: drag the header to move the pedal
        for row in range(3):
            for colm in range(2):
                pygame.draw.circle(s, L.DIM, (gx + colm * 6, rect.y + 21 + row * 6), 2)

    def draw_loops(self, s):
        sh = self.engine.shared
        length = sh[LOOP_LEN]
        pos = sh[LOOP_POS]
        first = sh[FIRST_LEN]
        for i in range(LAYERS):
            r = self.layer_rect(i)
            col = L.ACCENT[L.LAYER_COLORS[i]]
            info = self.loop_info(i)
            layer = self.state["layers"][i]
            s.blit(L.box(r.w, r.h, L.PANEL, 14), r)
            rec, chips, vol = self.layer_parts(i)
            # the big button
            recording = info["rec"]
            if recording:
                pulse = 0.5 + 0.5 * math.sin(time.monotonic() * 6)
                pygame.draw.circle(s, T.mix(L.ACCENT["red"], L.PANEL, 0.35 * pulse), rec.center, 32)
                pygame.draw.circle(s, L.TEXT, rec.center, 9)
            elif info["has"]:
                pygame.draw.circle(s, L.PANEL2, rec.center, 32)
                pygame.draw.circle(s, col, rec.center, 32, 3)
                s.blit(L.tri(22, col), (rec.centerx - 8, rec.centery - 11))
            else:
                pygame.draw.circle(s, L.PANEL2, rec.center, 32)
                pygame.draw.circle(s, L.ACCENT["red"], rec.center, 9)
            # title + state
            title = f"Loop {i + 1}"
            s.blit(L.text(title, 16, L.TEXT, 600), (r.x + 92, r.y + 12))
            if recording and length == 0 and first >= 0:
                state = f"recording · {first / SR:.1f} s · tap to close the loop"
            elif recording:
                state = "adding · tap to stop"
            elif info["has"]:
                state = f"{length / SR:.1f} s" + (" · muted" if layer["mute"] else "")
            else:
                state = "tap ● to record" if length == 0 else "tap ● to add a layer"
            s.blit(L.text(L.fit(state, 13, r.w - 170), 13, L.SOFT, 500), (r.x + 92, r.y + 34))
            # loop position bar
            bar = pygame.Rect(r.x + 92, r.y + 58, r.w - 166, 8)
            pygame.draw.rect(s, L.PANEL2, bar, border_radius=4)
            if length and (info["has"] or recording):
                lv = min(1.0, info["level"] * 2)
                fill = T.mix(L.PANEL2, col, 0.35 + 0.65 * lv) if not layer["mute"] else L.LINE
                pygame.draw.rect(s, fill, bar, border_radius=4)
                p = (pos * (0.5 if layer["half"] else 1.0)) % 1.0
                if layer["reverse"]:
                    p = 1 - p
                x = bar.x + int(bar.w * p)
                pygame.draw.line(s, L.TEXT, (x, bar.y - 4), (x, bar.bottom + 4), 2)
            # chips
            for name, cr in chips.items():
                active = name != "clear" and layer[name]
                asking = name == "clear" and self._chip_label("clear", i) == "sure?"
                bgc = col if active else (L.ACCENT["red"] if asking else L.PANEL2)
                s.blit(L.box(cr.w, cr.h, bgc, 15), cr)
                t = L.text(self._chip_label(name, i), 14, L.BG if (active or asking) else L.TEXT, 600)
                s.blit(t, t.get_rect(center=cr.center))
            s.blit(L.knob(vol.w, layer["volume"], col), vol)
            t = L.text("level", 11, L.SOFT, 500)
            s.blit(t, t.get_rect(midtop=(vol.centerx, vol.bottom + 2)))

    def draw_keys(self, s):
        sounding = set(self.held) | self.latched
        col = L.ACCENT["red"]
        keys = self.keys()
        for m, r, black, _ in reversed(keys):          # whites, then blacks on top
            down = m in sounding
            if not black:
                s.blit(L.box(r.w, r.h, T.mix(L.KEY_WHITE, col, 0.45) if down else L.KEY_WHITE, 8), r)
                if m % 12 == 0:
                    t = L.text(f"C{m // 12 - 1}", 13, L.DIM, 600)
                    s.blit(t, t.get_rect(midbottom=(r.centerx, r.bottom - 10)))
                if m in self.latched:
                    pygame.draw.circle(s, col, (r.centerx, r.bottom - 38), 6)
            else:
                s.blit(L.box(r.w, r.h, T.mix(L.KEY_BLACK, col, 0.7) if down else L.KEY_BLACK, 6), r)
                if m in self.latched:
                    pygame.draw.circle(s, L.TEXT, (r.centerx, r.bottom - 18), 5)
        for r, d in self.octave_buttons():
            pygame.draw.circle(s, L.PANEL2, r.center, 19)
            img = L.tri(16, L.TEXT, "left" if d < 0 else "right")
            s.blit(img, img.get_rect(center=(r.centerx + (1 if d > 0 else -1), r.centery)))
            i = OCTAVES.index(self.state["octave"]) if self.state["octave"] in OCTAVES else 1
            t = L.text(f"C{OCTAVES[i + d] // 12 - 1}", 12, L.DIM, 600)
            s.blit(t, t.get_rect(midtop=(r.centerx, r.bottom + 4)))
        if self.state["hold"]:
            t = L.text("hold is on: tap a key to start it, tap again to stop it", 13, L.SOFT, 500)
            s.blit(t, t.get_rect(midbottom=(L.W // 2, KEYS.y - 2)))

    def menu_rows(self):
        items = S.all_sources()
        src = self.source_rect()
        cols = 2
        w = 250
        rows = []
        for i, (key, name) in enumerate(items):
            c, r = i % cols, i // cols
            rows.append((pygame.Rect(src.x + 10 + c * (w + 8), src.y + 58 + r * 50, w, 46), key))
        return rows

    def draw_menu(self, s):
        rows = self.menu_rows()
        box = rows[0][0].unionall([r for r, _ in rows]).inflate(20, 20)
        s.blit(L.box(box.w, box.h, L.PANEL2, 14, 1, L.LINE), box)
        names = dict(S.all_sources())
        for r, key in rows:
            active = key == self.state["instrument"]
            if active:
                s.blit(L.box(r.w, r.h, L.ACCENT["red"], 10), r)
            t = L.text(L.fit(names[key], 17, r.w - 24), 17, L.BG if active else L.TEXT, 600)
            s.blit(t, (r.x + 14, r.centery - 11))
            kind = "sample library" if key.startswith("lib:") else "synth"
            k = L.text(kind, 12, L.BG if active else L.DIM, 500)
            s.blit(k, (r.right - k.get_width() - 12, r.centery - 7))

    # ------------------------------------------------------------ loop
    def step(self):
        for e in pygame.event.get():
            self.handle(e)
        self.engine.poll()
        if self.dirty and time.monotonic() - self.dirty > 1.0:
            self.save()
        self.draw()

    def run(self):
        try:
            while self.running:
                self.clock.tick(60)
                self.step()
                pygame.display.flip()
        finally:
            self.release_all()
            if self.engine.shared[REC_FRAMES] >= 0:
                self.engine.send("record", None)
            self.save()
            self.engine.close()
            pygame.quit()
