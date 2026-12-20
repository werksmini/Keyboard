"""
The app: layout, input (multi-touch, mouse, computer keyboard) and the three
modes - PLAY, LEARN and ECHO.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass

import pygame

from . import theme as T
from .engines import make_engine
from .songs import SONGS
from .synth import INSTRUMENTS, midi_to_freq

HANDLE_H = 24          # the strip at the very top holding the show/hide tab
HEADER_H = 76          # the row of mode / instrument / octave buttons
STAGE_H = 196
ECHO_SPEEDS = [("slow", 0.75), ("medium", 0.5), ("fast", 0.32)]   # seconds per note
WHITE_PCS = [0, 2, 4, 5, 7, 9, 11]
BLACK_AFTER = {0: 1, 2: 3, 5: 6, 7: 8, 9: 10}     # white pc -> black pc above it
N_WHITE = 15                                      # two octaves + top C
OCTAVES = [48, 60, 72]                            # C3, C4, C5 as left-most key
COMPUTER_KEYS = "awsedftgyhujkolp;'"              # a=C w=C# s=D ... like a DAW


@dataclass
class Key:
    midi: int
    rect: pygame.Rect      # what is drawn
    black: bool
    hit: pygame.Rect       # what responds to touch (white keys include the gaps)


@dataclass
class Particle:
    x: float
    y: float
    vx: float
    vy: float
    size: int
    color: tuple
    shape: str
    born: float
    life: float
    spin: float


class Button:
    def __init__(self, rect, action, kind="pill"):
        self.rect = pygame.Rect(rect)
        self.action = action
        self.kind = kind


class App:
    def __init__(self, engine="auto", fullscreen=True, instrument="piano", headless=False,
                 audio=None, audio_debug=False):
        pygame.init()
        flags = pygame.SCALED
        if fullscreen:
            flags |= pygame.FULLSCREEN
        self.screen = pygame.display.set_mode((T.W, T.H), flags, vsync=0 if headless else 1)
        pygame.display.set_caption("Keyboard")
        pygame.mouse.set_visible(not fullscreen)
        self.clock = pygame.time.Clock()
        self.screen.fill(T.CREAM)
        msg = T.text("warming up the piano…", 44, T.INK, 800)
        self.screen.blit(msg, msg.get_rect(center=(T.W // 2, T.H // 2)))
        pygame.display.flip()
        self.engine = make_engine(engine, instrument, **(audio or {}))
        self.audio_debug = audio_debug
        self._dbg_at = 0.0
        self.frame_ms = 0.0
        self.engine.note_on(72, 0.6)      # start-up chime: if you hear this, audio works
        self._chime_off = True
        self.instrument = instrument
        self.mode = "play"
        self.base = 60
        self.labels = "letters"        # letters | solfege | none
        self.pressed: dict[int, int] = {}       # midi -> number of pointers holding it
        self.pointers: dict = {}                # pointer id -> midi or Button
        self.lit: dict[int, float] = {}          # keys lit by demo/echo playback
        self.flash: dict[int, float] = {}        # midi -> time of last press (for glow)
        self.particles: list[Particle] = []
        self.schedule: list[tuple[float, str, int]] = []
        self.last_note: int | None = None
        self.logo_down: float | None = None
        self.show_hud = False
        self.headless = headless
        self.header_visible = True
        self.ptr_pos: dict = {}                  # pointer id -> last position (for swipes)
        self.running = True
        self.t0 = time.perf_counter()

        # learn mode state
        self.song_i = 0
        self.song_pos = 0
        self.song_done_at: float | None = None
        self.wrong_at = 0.0
        self.demo_playing = False

        # echo mode state
        self.echo_state = "idle"     # idle | listen | turn | good | oops
        self.echo_phrase: list[int] = []
        self.echo_input: list[int] = []
        self.echo_level = 0
        self.echo_best = 0
        self.echo_fails = 0
        self.echo_state_at = 0.0
        self.echo_speed = 1                      # index into ECHO_SPEEDS

        self._layout()
        self._build_header()

    # ------------------------------------------------------------- layout
    def _layout(self):
        """Place the stage and keyboard; they move up when the header is hidden."""
        top = HANDLE_H + (HEADER_H + 6 if self.header_visible else 6)
        self.stage = pygame.Rect(16, top, T.W - 32, STAGE_H)
        kb_top = self.stage.bottom + 10
        self.kb = pygame.Rect(16, kb_top, T.W - 32, T.H - kb_top - 14)
        self.handle_rect = pygame.Rect(T.W // 2 - 120, 0, 240, HANDLE_H + 6)
        self._build_keys()
        self.bg = self._static_background()
        self._kb_key = None

    def toggle_header(self):
        self.release_all()
        self.header_visible = not self.header_visible
        self._layout()

    def _build_keys(self):
        self.keys: list[Key] = []
        ww = self.kb.w / N_WHITE
        whites = []
        midi = self.base
        for i in range(N_WHITE):
            pc = WHITE_PCS[i % 7]
            m = self.base + 12 * (i // 7) + pc
            r = pygame.Rect(round(self.kb.x + i * ww + 3), self.kb.y + 6, round(ww - 6), self.kb.h - 12)
            hit = pygame.Rect(round(self.kb.x + i * ww), self.kb.y, round(ww) + 1, self.kb.h)
            whites.append(Key(m, r, False, hit))
        blacks = []
        bw = int(ww * 0.58)
        bh = int(self.kb.h * 0.58)
        for i in range(N_WHITE - 1):
            pc = WHITE_PCS[i % 7]
            if pc in BLACK_AFTER:
                m = self.base + 12 * (i // 7) + BLACK_AFTER[pc]
                cx = self.kb.x + (i + 1) * ww
                r = pygame.Rect(int(cx - bw / 2), self.kb.y + 6, bw, bh)
                blacks.append(Key(m, r, True, r.inflate(6, 6)))
        self.keys = blacks + whites     # blacks first so hit-testing prefers them
        self.white_w = round(ww - 6)
        del midi

    def _build_header(self):
        self.buttons: list[Button] = []
        y = HANDLE_H
        self.logo_rect = pygame.Rect(16, y + 4, 370, 68)
        x = 410
        for mode in ("play", "learn", "echo"):
            self.buttons.append(Button((x, y + 8, 150, 60), ("mode", mode)))
            x += 162
        x = 916
        for key in INSTRUMENTS:
            self.buttons.append(Button((x, y + 6, 64, 64), ("inst", key), "icon"))
            x += 74
        self.buttons.append(Button((1388, y + 8, 60, 60), ("oct", -1), "round"))
        self.buttons.append(Button((1520, y + 8, 60, 60), ("oct", +1), "round"))
        # stage buttons are rebuilt per mode in _stage_buttons()

    def _stage_buttons(self) -> list[Button]:
        b = []
        if self.mode == "learn":
            x = self.stage.x + 20
            for i, _song in enumerate(SONGS):
                b.append(Button((x, self.stage.y + 14, 212, 44), ("song", i), "chip"))
                x += 222
            b.append(Button((self.stage.right - 110, self.stage.y + 14, 90, 44), ("demo", 0), "chip"))
        elif self.mode == "echo":
            b.append(Button((self.stage.x + 28, self.stage.y + 40, 120, 120), ("echo_go", 0), "go"))
            x = self.stage.right - 30 - 3 * 88
            for i in range(len(ECHO_SPEEDS)):
                b.append(Button((x + i * 88, self.stage.bottom - 72, 84, 52), ("echo_speed", i), "seg"))
        return b

    def _static_background(self) -> pygame.Surface:
        bg = pygame.Surface((T.W, T.H))
        bg.fill(T.CREAM)
        bg.blit(T.rounded(self.stage.w, self.stage.h, T.PAPER, 26), self.stage.topleft)
        bg.blit(T.rounded(self.kb.w, self.kb.h, T.CHARCOAL, 26), self.kb.topleft)
        return bg.convert()

    # ------------------------------------------------------------- helpers
    @property
    def now(self):
        return time.perf_counter() - self.t0

    def key_at(self, pos) -> Key | None:
        for k in self.keys:          # black keys come first in the list
            if k.hit.collidepoint(pos):
                return k
        return None

    def button_at(self, pos) -> Button | None:
        header = self.buttons if self.header_visible else []
        for b in header + self._stage_buttons():
            if b.rect.collidepoint(pos):
                return b
        return None

    def note_label(self, midi):
        col, shp, letter, sol = T.note_style(midi)
        if self.labels == "letters":
            return letter
        if self.labels == "solfege":
            return sol
        return ""

    # ------------------------------------------------------------- notes
    def press(self, midi: int, user=True):
        first = self.pressed.get(midi, 0) == 0
        self.pressed[midi] = self.pressed.get(midi, 0) + 1
        if first:
            self.engine.note_on(midi, 0.85)
        self.flash[midi] = self.now
        self.last_note = midi
        self._spawn(midi)
        if user:
            self._on_user_note(midi)

    def release(self, midi: int):
        n = self.pressed.get(midi, 0) - 1
        if n <= 0:
            self.pressed.pop(midi, None)
            self.engine.note_off(midi)
        else:
            self.pressed[midi] = n

    def release_all(self):
        for m in list(self.pressed):
            self.engine.note_off(m)
        self.pressed.clear()
        self.pointers = {k: v for k, v in self.pointers.items() if not isinstance(v, int)}

    def set_base(self, base):
        if base == self.base:
            return
        self.release_all()
        self.base = base
        self._build_keys()

    def _spawn(self, midi):
        k = next((k for k in self.keys if k.midi == midi), None)
        if not k:
            return
        col, shp, *_ = T.note_style(midi)
        for _ in range(2):
            self.particles.append(Particle(
                x=k.rect.centerx + random.uniform(-20, 20), y=self.kb.y - 4,
                vx=random.uniform(-40, 40), vy=random.uniform(-260, -170),
                size=random.choice((26, 34, 42)), color=col, shape=shp,
                born=self.now, life=random.uniform(0.7, 1.1), spin=random.uniform(-90, 90)))
        if len(self.particles) > 50:
            self.particles = self.particles[-50:]

    # ------------------------------------------------------------- modes
    def set_mode(self, mode):
        self.release_all()
        self.schedule.clear()
        self.lit.clear()
        self.demo_playing = False
        self.mode = mode
        if mode == "learn":
            self.start_song(self.song_i)
        elif mode == "echo":
            self.echo_state = "idle"
            self.echo_level = 0
            self.set_base(60)

    def start_song(self, i):
        self.schedule.clear()
        self.lit.clear()
        self.demo_playing = False
        self.song_i = i
        self.song_pos = 0
        self.song_done_at = None
        low = min(m for m, _ in SONGS[i]["notes"])
        self.set_base(48 if low < 60 else 60)

    def song_target(self) -> int | None:
        notes = SONGS[self.song_i]["notes"]
        if self.song_done_at is None and self.song_pos < len(notes):
            return notes[self.song_pos][0]
        return None

    def play_sequence(self, notes, beat=0.42, gap=0.06, start_delay=0.35):
        t = self.now + start_delay
        for midi, beats in notes:
            dur = beats * beat
            self.schedule.append((t, "on", midi))
            self.schedule.append((t + dur - gap, "off", midi))
            t += dur
        return t

    def _on_user_note(self, midi):
        if self.mode == "learn" and not self.demo_playing:
            target = self.song_target()
            if target is None:
                return
            if midi == target:
                self.song_pos += 1
                if self.song_pos >= len(SONGS[self.song_i]["notes"]):
                    self.song_done_at = self.now
                    self._celebrate()
            else:
                self.wrong_at = self.now
        elif self.mode == "echo" and self.echo_state == "turn":
            self.echo_input.append(midi)
            i = len(self.echo_input) - 1
            if self.echo_phrase[i] != midi:
                self.echo_fails += 1
                self._echo_set("oops")
            elif len(self.echo_input) == len(self.echo_phrase):
                self.echo_level += 1
                self.echo_best = max(self.echo_best, self.echo_level)
                self.echo_fails = 0
                self._echo_set("good")
                self._celebrate(small=True)

    def _echo_pool(self):
        b = self.base
        return [b, b + 2, b + 4, b + 7, b + 9, b + 12]     # C major pentatonic + top C

    def _echo_set(self, state):
        self.echo_state = state
        self.echo_state_at = self.now

    def echo_new_round(self, grow=True):
        pool = self._echo_pool()
        if not self.echo_phrase or self.echo_state == "idle":
            self.echo_phrase = [random.choice(pool) for _ in range(3)]
        elif grow:
            nxt = random.choice([p for p in pool if p != self.echo_phrase[-1]])
            self.echo_phrase.append(nxt)
        self.echo_input = []
        beat = ECHO_SPEEDS[self.echo_speed][1]
        end = self.play_sequence([(m, 1) for m in self.echo_phrase], beat=beat,
                                 gap=min(0.06, beat * 0.15))
        self._echo_set("listen")
        self.schedule.append((end + 0.1, "echo_turn", 0))

    def _celebrate(self, small=False):
        colors = [T.RED, T.YELLOW, T.BLUE, T.GREEN, T.ORANGE, T.VIOLET, T.PINK]
        shapes = ["circle", "square", "triangle", "half", "diamond", "quarter", "ring"]
        for _ in range(12 if small else 30):
            self.particles.append(Particle(
                x=random.uniform(self.stage.x + 200, self.stage.right - 100), y=self.stage.bottom + 10,
                vx=random.uniform(-120, 120), vy=random.uniform(-520, -260),
                size=random.choice((22, 30, 40, 52)), color=random.choice(colors),
                shape=random.choice(shapes), born=self.now,
                life=random.uniform(1.0, 1.8), spin=random.uniform(-200, 200)))

    # ------------------------------------------------------------- input
    def pointer_down(self, pid, pos):
        self.ptr_pos[pid] = pos
        if self.handle_rect.collidepoint(pos):
            self.pointers[pid] = "handle"
            self.toggle_header()
            return
        if self.header_visible and self.logo_rect.collidepoint(pos):
            self.logo_down = self.now
            self.pointers[pid] = "logo"
            return
        b = self.button_at(pos)
        if b:
            self.pointers[pid] = b
            self.do(b.action)
            return
        k = self.key_at(pos)
        if k:
            self.pointers[pid] = k.midi
            self.press(k.midi)
        else:
            self.pointers[pid] = "slide"     # may slide onto the keys later

    def pointer_move(self, pid, pos):
        cur = self.pointers.get(pid)
        if not (isinstance(cur, int) or cur == "slide"):
            return
        prev = self.ptr_pos.get(pid, pos)
        self.ptr_pos[pid] = pos
        held = cur if isinstance(cur, int) else None
        # Walk the path in small steps so a fast swipe still plays every key it
        # crosses, not just the ones the finger happened to be on when sampled.
        dx, dy = pos[0] - prev[0], pos[1] - prev[1]
        steps = max(1, min(40, int(math.hypot(dx, dy) / (self.white_w / 3))))
        for i in range(1, steps + 1):
            p = (prev[0] + dx * i / steps, prev[1] + dy * i / steps)
            k = self.key_at(p)
            m = k.midi if k else None
            if m != held:
                if held is not None:
                    self.release(held)
                if m is not None:
                    self.press(m)
                held = m
        self.pointers[pid] = held if held is not None else "slide"

    def pointer_up(self, pid, pos):
        self.ptr_pos.pop(pid, None)
        cur = self.pointers.pop(pid, None)
        if cur == "logo":
            held = self.now - (self.logo_down or self.now)
            self.logo_down = None
            if held < 2.5:
                order = ["letters", "solfege", "none"]
                self.labels = order[(order.index(self.labels) + 1) % 3]
        elif isinstance(cur, int):
            self.release(cur)

    def do(self, action):
        kind, val = action
        if kind == "mode":
            self.set_mode(val)
        elif kind == "inst":
            self.release_all()
            self.instrument = val
            self.engine.set_instrument(val)
        elif kind == "oct":
            i = OCTAVES.index(self.base) if self.base in OCTAVES else 1
            self.set_base(OCTAVES[max(0, min(len(OCTAVES) - 1, i + val))])
        elif kind == "song":
            self.start_song(val)
        elif kind == "demo":
            if self.demo_playing:
                self.start_song(self.song_i)
            else:
                self.song_pos = 0
                self.song_done_at = None
                self.demo_playing = True
                end = self.play_sequence(SONGS[self.song_i]["notes"])
                self.schedule.append((end + 0.2, "demo_end", 0))
        elif kind == "echo_speed":
            self.echo_speed = val
        elif kind == "echo_go":
            if self.echo_state in ("idle", "good", "oops"):
                self.echo_level = 0 if self.echo_state == "idle" else self.echo_level
                self.echo_new_round(grow=False)

    def handle(self, e):
        if e.type == pygame.QUIT:
            self.running = False
        elif e.type == pygame.KEYDOWN:
            if e.key == pygame.K_ESCAPE:
                self.running = False
            elif e.key == pygame.K_F3:
                self.show_hud = not self.show_hud
            elif e.key == pygame.K_TAB:
                self.toggle_header()
            elif e.unicode and e.unicode in COMPUTER_KEYS and ("kb", e.key) not in self.pointers:
                m = self.base + COMPUTER_KEYS.index(e.unicode)
                self.pointers[("kb", e.key)] = m
                self.press(m)
            elif e.key in (pygame.K_z, pygame.K_x):
                self.do(("oct", -1 if e.key == pygame.K_z else 1))
        elif e.type == pygame.KEYUP:
            m = self.pointers.pop(("kb", e.key), None)
            if isinstance(m, int):
                self.release(m)
        elif e.type == pygame.FINGERDOWN:
            self.pointer_down(("f", e.finger_id), (e.x * T.W, e.y * T.H))
        elif e.type == pygame.FINGERMOTION:
            self.pointer_move(("f", e.finger_id), (e.x * T.W, e.y * T.H))
        elif e.type == pygame.FINGERUP:
            self.pointer_up(("f", e.finger_id), (e.x * T.W, e.y * T.H))
        # Touchscreens also emit fake mouse events; skip those (touch=True).
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1 and not getattr(e, "touch", False):
            self.pointer_down("mouse", e.pos)
        elif e.type == pygame.MOUSEMOTION and e.buttons[0] and not getattr(e, "touch", False):
            self.pointer_move("mouse", e.pos)
        elif e.type == pygame.MOUSEBUTTONUP and e.button == 1 and not getattr(e, "touch", False):
            self.pointer_up("mouse", e.pos)

    # ------------------------------------------------------------- update
    def update(self, dt):
        now = self.now
        if self._chime_off and now > 0.4:
            self.engine.note_off(72)
            self._chime_off = False
        if self.audio_debug and now - self._dbg_at > 2.0:
            self._dbg_at = now
            e = self.engine
            if hasattr(e, "callbacks"):
                print(f"[audio] blocks {e.callbacks}  peak {e.peak:.2f}  xruns {e.xruns}  "
                      f"synth load {e.cpu * 100:.0f}%  frame {self.frame_ms:.0f} ms  "
                      f"notes held {sorted(self.pressed)}", flush=True)
                e.peak = 0.0
            else:
                print(f"[audio] engine {e.name}  notes held {sorted(self.pressed)}", flush=True)
        due = [s for s in self.schedule if s[0] <= now]
        self.schedule = [s for s in self.schedule if s[0] > now]
        for _, what, midi in sorted(due):
            if what == "on":
                self.lit[midi] = now
                self.press(midi, user=False)
            elif what == "off":
                self.lit.pop(midi, None)
                self.release(midi)
            elif what == "demo_end":
                self.demo_playing = False
                self.song_pos = 0
            elif what == "echo_turn":
                self._echo_set("turn")
        if self.mode == "echo" and self.echo_state == "good" and now - self.echo_state_at > 1.1:
            self.echo_new_round(grow=True)
        if self.mode == "echo" and self.echo_state == "oops" and now - self.echo_state_at > 1.3:
            if self.echo_fails >= 2:
                self.echo_phrase = []
                self.echo_level = 0
                self.echo_fails = 0
                self.echo_state = "idle"
            self.echo_new_round(grow=False)
        if self.mode == "learn" and self.song_done_at and now - self.song_done_at > 3.0:
            self.start_song(self.song_i)
        if self.logo_down is not None and now - self.logo_down > 3.0:   # hidden exit
            self.running = False
        alive = []
        for p in self.particles:
            p.x += p.vx * dt
            p.y += p.vy * dt
            p.vy += 380 * dt
            if now - p.born < p.life:
                alive.append(p)
        self.particles = alive

    # ------------------------------------------------------------- drawing
    def draw(self):
        s = self.screen
        s.blit(self.bg, (0, 0))
        self.draw_handle(s)
        if self.header_visible:
            self.draw_header(s)
        {"play": self.draw_play, "learn": self.draw_learn, "echo": self.draw_echo}[self.mode](s)
        self.draw_keys(s)
        self.draw_particles(s)
        if self.engine.name == "null" and not self.headless:   # make a silent fallback obvious
            t = T.text("no sound — see keyboard.log", 22, T.PAPER, 700)
            r = pygame.Rect(0, 0, t.get_width() + 32, 36)
            r.midbottom = (T.W // 2, T.H - 4)
            s.blit(T.rounded(r.w, r.h, T.RED, 18), r)
            s.blit(t, t.get_rect(center=r.center))
        if self.show_hud:
            self.draw_hud(s)

    def draw_handle(self, s):
        r = pygame.Rect(0, 0, 112, 20)
        r.midtop = (T.W // 2, 2)
        s.blit(T.rounded(r.w, r.h, T.PANEL, 10), r)
        tri = T.shape("triangle", 14, T.SOFT_INK)
        if not self.header_visible:
            tri = pygame.transform.rotate(tri, 180)
        s.blit(tri, tri.get_rect(center=r.center))

    def draw_header(self, s):
        # logo: red circle, yellow square, blue triangle + wordmark
        x, y = self.logo_rect.x + 6, self.logo_rect.y + 10
        s.blit(T.shape("circle", 48, T.RED), (x, y))
        s.blit(T.shape("square", 48, T.YELLOW), (x + 54, y))
        s.blit(T.shape("triangle", 48, T.BLUE), (x + 108, y - 2))
        s.blit(T.text("keyboard", 44, T.INK, 800), (x + 168, y - 9))
        for b in self.buttons:
            kind, val = b.action
            if kind == "mode":
                active = self.mode == val
                bg = T.INK if active else T.CREAM
                fg = T.PAPER if active else T.INK
                s.blit(T.rounded(b.rect.w, b.rect.h, bg, 30, 0 if active else 4), b.rect)
                icon = {"play": ("circle", T.RED), "learn": ("square", T.YELLOW),
                        "echo": ("triangle", T.BLUE)}[val]
                s.blit(T.shape(icon[0], 26, icon[1]), (b.rect.x + 20, b.rect.centery - 13))
                label = T.text(val, 32, fg, 700)
                s.blit(label, (b.rect.x + 58, b.rect.centery - label.get_height() // 2 - 2))
            elif kind == "inst":
                s.blit(T.instrument_icon(val, 64, self.instrument == val), b.rect)
            elif kind == "oct":
                s.blit(T.shape("circle", 60, T.INK), b.rect)
                sym = "−" if val < 0 else "+"
                t = T.text(sym, 44, T.PAPER, 700)
                s.blit(t, t.get_rect(center=(b.rect.centerx, b.rect.centery - 3)))
        oct_label = T.text(f"C{self.base // 12 - 1}", 34, T.INK, 800)
        s.blit(oct_label, oct_label.get_rect(center=(1484, HANDLE_H + 37)))

    def _scope(self, s, rect, color=T.INK, width=4):
        data = self.engine.scope(2048)
        # find an upward zero crossing so the wave stands still (like a real scope)
        start = 0
        for i in range(1, 1024):
            if data[i - 1] <= 0 < data[i]:
                start = i
                break
        # show about three cycles of the lowest sounding note
        notes = list(self.pressed) or ([self.last_note] if self.last_note else [])
        span = 1024
        if notes:
            span = int(max(240, min(1024, 3 * 48000 / midi_to_freq(min(notes)))))
        win = data[start:start + span]
        if len(win) < 2:
            return
        n = 220
        step = max(1, len(win) // n)
        pts = []
        gain = rect.h * 0.45 / max(0.25, float(abs(win).max()) if len(win) else 1)
        for j in range(0, len(win), step):
            pts.append((rect.x + rect.w * j / len(win), float(rect.centery - win[j] * gain)))
        if len(pts) > 1:
            pygame.draw.lines(s, color, False, pts, width)

    def draw_play(self, s):
        card = pygame.Rect(self.stage.x + 16, self.stage.y + 16, 300, self.stage.h - 32)
        m = self.last_note
        if m is not None:
            col, shp, letter, sol = T.note_style(m)
            age = self.now - self.flash.get(m, -9)
            pop = 1.0 + 0.12 * max(0.0, 1 - age * 5)
            s.blit(T.rounded(card.w, card.h, col, 22), card)
            size = int(110 * pop)
            ink = T.INK if col == T.YELLOW else T.PAPER
            s.blit(T.shape(shp, size, ink), (card.x + 22 + (110 - size) // 2, card.centery - size // 2))
            name = letter if self.labels != "solfege" else sol
            s.blit(T.text(name, 84, ink, 800), (card.x + 150, card.y + 8))
            hz = midi_to_freq(m)
            s.blit(T.text(f"{hz:.0f} Hz", 30, ink, 700), (card.x + 152, card.bottom - 52))
        else:
            s.blit(T.rounded(card.w, card.h, T.PANEL, 22), card)
            t = T.text("tap a key!", 40, T.SOFT_INK, 700)
            s.blit(t, t.get_rect(center=card.center))
        scope = pygame.Rect(card.right + 36, self.stage.y + 46, self.stage.right - card.right - 70, self.stage.h - 70)
        pygame.draw.line(s, T.PANEL, (scope.x, scope.centery), (scope.right, scope.centery), 2)
        self._scope(s, scope, T.INK, 5)
        col, caption = T.INSTRUMENT_STYLE[self.instrument]
        s.blit(T.text(INSTRUMENTS[self.instrument].name.upper(), 24, T.INK, 800), (scope.x, self.stage.y + 14))
        s.blit(T.text(caption, 22, T.SOFT_INK, 500), (scope.x + 130, self.stage.y + 16))
        if m is not None:
            hz = midi_to_freq(m)
            t = T.text(f"this wave wiggles {hz:.0f} times every second", 22, T.SOFT_INK, 500)
            s.blit(t, (scope.right - t.get_width(), self.stage.bottom - 32))

    def draw_learn(self, s):
        for b in self._stage_buttons():
            kind, val = b.action
            if kind == "song":
                active = val == self.song_i
                song = SONGS[val]
                bg = T.INK if active else T.CREAM
                fg = T.PAPER if active else T.INK
                s.blit(T.rounded(b.rect.w, b.rect.h, bg, 24, 0 if active else 3), b.rect)
                cols = [T.RED, T.ORANGE, T.YELLOW, T.GREEN, T.BLUE, T.VIOLET]
                s.blit(T.shape(song["shape"], 22, cols[val % 6]), (b.rect.x + 14, b.rect.centery - 11))
                title = song["title"]
                t = T.text(title, 22, fg, 700)
                s.blit(t, (b.rect.x + 46, b.rect.centery - t.get_height() // 2 - 1))
            elif kind == "demo":
                bg = T.INK if self.demo_playing else T.RED
                s.blit(T.rounded(b.rect.w, b.rect.h, bg, 24), b.rect)
                if self.demo_playing:
                    pygame.draw.rect(s, T.PAPER, (b.rect.centerx - 10, b.rect.centery - 10, 20, 20))
                else:
                    s.blit(T.shape("play", 26, T.PAPER), (b.rect.centerx - 11, b.rect.centery - 13))

        notes = SONGS[self.song_i]["notes"]
        strip = pygame.Rect(self.stage.x + 20, self.stage.y + 64, self.stage.w - 40, self.stage.h - 84)
        if self.song_done_at is not None:
            t = T.text("yay! you did it!", 72, T.INK, 800)
            s.blit(t, t.get_rect(center=strip.center))
            return
        pos = self.song_pos
        if self.demo_playing:
            t = T.text("listen…", 60, T.SOFT_INK, 800)
            s.blit(t, t.get_rect(center=strip.center))
            return
        slot = 92
        visible = strip.w // slot
        first = max(0, min(pos - 2, len(notes) - visible))
        bounce = abs(math.sin(self.now * 5)) * 10
        shake = 8 * math.sin(self.now * 60) if self.now - self.wrong_at < 0.3 else 0
        for i in range(first, min(len(notes), first + visible)):
            midi, beats = notes[i]
            col, shp, letter, sol = T.note_style(midi)
            cx = strip.x + (i - first) * slot + slot // 2
            if i < pos:
                s.blit(T.shape(shp, 40, T.mix(col, T.PAPER, 0.55)), (cx - 20, strip.centery - 20))
            elif i == pos:
                size = 76
                y = strip.centery - size // 2 - 8 - bounce * 0.6
                s.blit(T.shape(shp, size, col), (cx - size // 2 + shake, y))
                lbl = self.note_label(midi)
                if lbl:
                    t = T.text(lbl, 24, T.INK, 800)
                    s.blit(t, t.get_rect(center=(cx, strip.bottom - 6)))
            else:
                s.blit(T.shape(shp, 54, col), (cx - 27, strip.centery - 27))
        # progress bar
        frac = pos / len(notes)
        bar = pygame.Rect(strip.x, self.stage.bottom - 12, strip.w, 6)
        pygame.draw.rect(s, T.PANEL, bar, border_radius=3)
        pygame.draw.rect(s, T.INK, (bar.x, bar.y, int(bar.w * frac), 6), border_radius=3)

    def draw_echo(self, s):
        for b in self._stage_buttons():
            kind, val = b.action
            if kind == "echo_go":
                can = self.echo_state in ("idle", "good", "oops")
                col = T.BLUE if can else T.PANEL
                s.blit(T.shape("circle", b.rect.w, col), b.rect)
                s.blit(T.shape("play", 54, T.PAPER), (b.rect.centerx - 22, b.rect.centery - 27))
            elif kind == "echo_speed":
                # speed shown as 1, 2 or 3 little play-triangles
                active = val == self.echo_speed
                first, last = val == 0, val == len(ECHO_SPEEDS) - 1
                corners = (first, last, last, first)
                bg = T.INK if active else T.CREAM
                s.blit(T.rounded(b.rect.w, b.rect.h, bg, 26, 0 if active else 3,
                                 corners=corners), b.rect)
                fg = T.PAPER if active else T.INK
                n = val + 1
                w = 16 * n + 2 * (n - 1)
                x0 = b.rect.centerx - w // 2
                for j in range(n):
                    s.blit(T.shape("play", 18, fg), (x0 + j * 18, b.rect.centery - 9))
        speed = T.text("speed", 20, T.SOFT_INK, 700)
        s.blit(speed, (self.stage.right - 30 - 3 * 88, self.stage.bottom - 98))
        msg = {
            "idle": ("press play, then copy me!", T.INK),
            "listen": ("listen…", T.SOFT_INK),
            "turn": ("your turn!", T.BLUE),
            "good": ("great ear!", T.GREEN),
            "oops": ("oops — listen again", T.RED),
        }[self.echo_state]
        t = T.text(msg[0], 60, msg[1], 800)
        s.blit(t, (self.stage.x + 180, self.stage.y + 26))
        # one dot per note in the phrase: filled when you've played it
        x = self.stage.x + 184
        y = self.stage.y + 140
        for i, m in enumerate(self.echo_phrase):
            col, shp, *_ = T.note_style(m)
            if self.echo_state == "turn" and i >= len(self.echo_input):
                s.blit(T.shape("ring", 40, T.PANEL), (x, y - 20))
            elif self.echo_state == "listen" and m in self.lit and i == self._lit_index():
                s.blit(T.shape(shp, 48, col), (x - 4, y - 24))
            else:
                s.blit(T.shape(shp, 40, col if self.echo_state != "listen" else T.PANEL), (x, y - 20))
            x += 56
        lvl = T.text(f"level {self.echo_level + 1}", 34, T.INK, 800)
        s.blit(lvl, (self.stage.right - lvl.get_width() - 30, self.stage.y + 30))
        if self.echo_best:
            best = T.text(f"best {self.echo_best}", 24, T.SOFT_INK, 700)
            s.blit(best, (self.stage.right - best.get_width() - 30, self.stage.y + 76))

    def _lit_index(self):
        played = len([1 for (_, w, _) in self.schedule if w == "on"])
        return len(self.echo_phrase) - played - 1

    def _draw_key(self, s, k: Key, down: bool, target: bool, pulse: float):
        col, shp, letter, sol = T.note_style(k.midi)
        r = k.rect.move(0, 4 if down else 0)
        if not k.black:
            if down:
                face = col
            elif target:
                face = T.mix(T.PAPER, col, 0.25 + 0.35 * pulse)
            else:
                face = T.PAPER
            s.blit(T.rounded(r.w, r.h, face, 16, corners=(0, 0, 1, 1)), r)
            ink = T.INK if (not down or col == T.YELLOW) else T.PAPER
            sz = int(self.white_w * 0.46)
            glyph = col if not down else (T.INK if col == T.YELLOW else T.PAPER)
            s.blit(T.shape(shp, sz, glyph), (r.centerx - sz // 2, r.bottom - sz - 66))
            lbl = self.note_label(k.midi)
            if lbl:
                t = T.text(lbl, 34 if len(lbl) < 3 else 28, ink, 700)
                s.blit(t, t.get_rect(center=(r.centerx, r.bottom - 36)))
            if k.midi == 60:   # middle C marker
                pygame.draw.circle(s, ink if down else T.mix(T.SOFT_INK, T.PAPER, 0.4),
                                   (r.centerx, r.bottom - sz - 86), 5)
            if target:
                tri = pygame.transform.rotate(T.shape("triangle", 30, col), 180)
                s.blit(tri, (r.centerx - 15, r.y - 2 + 6 * pulse))
        else:
            face = T.mix(T.INK, col, 0.85) if down else T.INK
            if target:
                face = T.mix(T.INK, col, 0.3 + 0.4 * pulse)
            s.blit(T.rounded(r.w, r.h, face, 10, corners=(0, 0, 1, 1)), r)
            if not down:
                pygame.draw.rect(s, (58, 58, 58), (r.x + 8, r.bottom - 20, r.w - 16, 8),
                                 border_radius=4)

    def _resting_keyboard(self) -> pygame.Surface:
        """All keys at rest, drawn once per (octave, label style) and reused."""
        cache_key = (self.base, self.labels)
        if getattr(self, "_kb_key", None) != cache_key:
            surf = self.bg.copy()
            for k in reversed(self.keys):          # whites first, blacks on top
                self._draw_key(surf, k, False, False, 0.0)
            self._kb_surf = surf.subsurface(self.kb).copy()
            self._kb_key = cache_key
        return self._kb_surf

    def draw_keys(self, s):
        target = self.song_target() if self.mode == "learn" and not self.demo_playing else None
        pulse = 0.5 + 0.5 * math.sin(self.now * 6)
        s.blit(self._resting_keyboard(), self.kb.topleft)
        live = [k for k in self.keys if k.midi in self.pressed or k.midi == target]
        if not live:
            return
        # Redraw only keys that changed; a lit white key needs the blacks redrawn on top.
        for k in live:
            if not k.black:
                pygame.draw.rect(s, T.CHARCOAL, k.rect.inflate(6, 0).clip(self.kb.inflate(0, -12)))
                self._draw_key(s, k, k.midi in self.pressed, k.midi == target, pulse)
        for k in self.keys:
            if k.black:
                self._draw_key(s, k, k.midi in self.pressed, k.midi == target, pulse)

    def draw_particles(self, s):
        now = self.now
        for p in self.particles:
            age = (now - p.born) / p.life
            angle = int(p.spin * (now - p.born)) // 15 * 15 % 360
            surf = T.rotated(p.shape, p.size, p.color, angle)
            alpha = int(255 * max(0.0, 1 - age ** 2))
            if alpha < 250:
                surf = surf.copy()
                surf.set_alpha(alpha)
            s.blit(surf, surf.get_rect(center=(p.x, p.y)))

    def draw_hud(self, s):
        info = f"{self.clock.get_fps():.0f} fps · engine {self.engine.name}"
        cpu = getattr(self.engine, "cpu", None)
        if cpu is not None:
            info += f" · audio {cpu * 100:.0f}% · xruns {getattr(self.engine, 'xruns', 0)}"
        t = T.text(info, 20, T.PAPER, 500)
        pygame.draw.rect(s, T.INK, (0, T.H - 28, t.get_width() + 20, 28))
        s.blit(t, (10, T.H - 26))

    # ------------------------------------------------------------- loop
    def step(self, dt=1 / 60):
        t = time.perf_counter()
        for e in pygame.event.get():
            self.handle(e)
        self.update(dt)
        self.draw()
        ms = (time.perf_counter() - t) * 1000
        self.frame_ms = 0.9 * getattr(self, "frame_ms", ms) + 0.1 * ms

    def run(self):
        try:
            while self.running:
                dt = self.clock.tick(60) / 1000
                self.step(dt)
                pygame.display.flip()
        finally:
            self.engine.close()
            pygame.quit()
