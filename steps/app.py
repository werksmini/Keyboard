"""
Steps: a dead-simple step sequencer for the touchscreen.

    6 tracks (rows) x 16 steps (columns). Light a box, press play.

Drum rows toggle on and off. The bass and lead rows are painted with a note
from the palette at the bottom. Everything you change is saved to
~/.config/keyboard/steps-pattern.txt in the same text format as the
patterns in steps/patterns/.
"""

from __future__ import annotations

import math
import time
from pathlib import Path

import pygame

from piano import theme as T
from piano.settings import VOLUMES, Settings
from .audio import make_engine
from .pattern import LENGTH, OCTAVE_BASE, SCALE, SOUNDS, Pattern

PRESET_DIR = Path(__file__).parent / "patterns"
SAVE_PATH = Path.home() / ".config/keyboard/steps-pattern.txt"

TRACK_STYLE = {           # colour, shape: the same visual language as the piano
    "kick": (T.RED, "circle"), "snare": (T.YELLOW, "square"), "hat": (T.BLUE, "triangle"),
    "clap": (T.GREEN, "half"), "bass": (T.ORANGE, "diamond"), "lead": (T.VIOLET, "quarter"),
}
COUNT = ["1", "e", "&", "a", "2", "e", "&", "a", "3", "e", "&", "a", "4", "e", "&", "a"]
SWINGS = [("straight", 0.0), ("swing", 0.18), ("swing lots", 0.33)]

TOP_H = 88
PLAY_X, MINUS_X, PLUS_X, BPM_CX, BEATS_X, MENU_X, SWING_X = 296, 398, 574, 512, 664, 920, 1136
GRID_Y = 132
ROW_H = 76
HEAD_X, HEAD_W = 16, 190
STEP_X = 222
GROUP_GAP = 14
STEP_PITCH = (T.W - 16 - STEP_X - 3 * GROUP_GAP) / LENGTH
CELL_W, CELL_H = int(STEP_PITCH - 6), ROW_H - 6
BOTTOM_Y = GRID_Y + 6 * ROW_H + 12


def step_x(i: int) -> int:
    return int(STEP_X + i * STEP_PITCH + (i // 4) * GROUP_GAP)


def load_presets() -> list[tuple[str, Path]]:
    out = []
    for f in sorted(PRESET_DIR.glob("*.txt")):
        try:
            out.append((Pattern.from_text(f.read_text()).title, f))
        except (OSError, ValueError):
            pass
    return out


class StepsApp:
    def __init__(self, engine="auto", fullscreen=True, headless=False, audio=None):
        self.settings = Settings()
        T.apply_theme(self.settings["theme"])
        pygame.init()
        flags = pygame.SCALED | (pygame.FULLSCREEN if fullscreen else 0)
        self.screen = pygame.display.set_mode((T.W, T.H), flags, vsync=0 if headless else 1)
        pygame.display.set_caption("Steps")
        pygame.mouse.set_visible(not fullscreen)
        self.screen.fill(T.CREAM)
        msg = T.text(T.label("warming up…"), 44, T.INK, 800)
        self.screen.blit(msg, msg.get_rect(center=(T.W // 2, T.H // 2)))
        pygame.display.flip()

        self.headless = headless
        self.clock = pygame.time.Clock()
        self.engine = make_engine(engine, **(audio or {}))
        self.engine.send("vol", VOLUMES[self.settings["volume"]][1])
        self.presets = load_presets()
        self.pattern = self._load_start_pattern()
        self.playing = False
        self.brush = 0                  # index into SCALE: which note the palette paints
        self.pointers: dict = {}        # pointer id -> ("paint", track, value) or button
        self.menu = False               # preset dropdown
        self.quit_ask = 0.0
        self.running = True
        self.dirty_at = None            # when the pattern last changed (for autosave)
        self.last_step = None
        self.step_flash = 0.0
        self.message = ""
        self._push()

    # ------------------------------------------------------------ pattern
    def _load_start_pattern(self) -> Pattern:
        try:
            return Pattern.from_text(SAVE_PATH.read_text())
        except OSError:
            pass
        if self.presets:
            return Pattern.from_text(self.presets[0][1].read_text())
        return Pattern()

    def _push(self):
        self.engine.send("pattern", self.pattern.to_dict())

    def changed(self):
        self._push()
        self.dirty_at = time.monotonic()

    def save(self):
        try:
            SAVE_PATH.parent.mkdir(parents=True, exist_ok=True)
            SAVE_PATH.write_text(self.pattern.to_text())
        except OSError:
            pass
        self.dirty_at = None

    def load_preset(self, path: Path | None):
        if path is None:
            self.pattern.clear()
            self.pattern.title = "my beat"
            self.message = "Cleared. Light some boxes!"
        else:
            self.pattern = Pattern.from_text(path.read_text())
            self.message = f"Loaded “{self.pattern.title}”. Press play to hear it."
        self.changed()

    def note_for(self, track_name: str, degree: int) -> int:
        return OCTAVE_BASE[track_name] + SCALE[degree]

    # ------------------------------------------------------------ layout
    def cell_rect(self, row: int, step: int) -> pygame.Rect:
        return pygame.Rect(step_x(step), GRID_Y + row * ROW_H, CELL_W, CELL_H)

    def cell_at(self, pos):
        x, y = pos
        if y < GRID_Y or y >= GRID_Y + 6 * ROW_H or x < STEP_X - 4:
            return None
        row = int((y - GRID_Y) // ROW_H)
        for i in range(LENGTH):
            if step_x(i) - 4 <= x < step_x(i) + CELL_W + 4:
                return row, i
        return None

    def buttons(self) -> list[tuple[pygame.Rect, tuple]]:
        b = [
            (pygame.Rect(PLAY_X, 8, 72, 72), ("play", None)),
            (pygame.Rect(MINUS_X, 18, 52, 52), ("tempo", -1)),
            (pygame.Rect(PLUS_X, 18, 52, 52), ("tempo", +1)),
            (pygame.Rect(MENU_X, 18, 196, 52), ("menu", None)),
            (pygame.Rect(SWING_X, 18, 196, 52), ("swing", None)),
            (pygame.Rect(T.W - 76, 14, 60, 60), ("quit", None)),
        ]
        for row, t in enumerate(self.pattern.tracks):
            r = pygame.Rect(HEAD_X, GRID_Y + row * ROW_H, HEAD_W, CELL_H)
            if t.kind == "synth":
                b.append((pygame.Rect(r.x + 64, r.bottom - 30, r.w - 72, 26), ("sound", row)))
            b.append((r, ("mute", row)))
        for i in range(len(SCALE)):
            b.append((pygame.Rect(130 + i * 84, BOTTOM_Y + 16, 72, 72), ("brush", i)))
        return b

    def menu_rows(self):
        items = [(title, path) for title, path in self.presets] + [("clear everything", None)]
        x, y = MENU_X, 78
        return [(pygame.Rect(x, y + i * 58, 360, 56), ("load", path), title)
                for i, (title, path) in enumerate(items)]

    # ------------------------------------------------------------ actions
    def do(self, action):
        kind, val = action
        p = self.pattern
        if kind == "play":
            self.playing = not self.playing
            self.engine.send("play" if self.playing else "stop")
            self.last_step = None
        elif kind == "tempo":
            p.bpm = max(60, min(180, p.bpm + val))
            self.changed()
        elif kind == "menu":
            self.menu = not self.menu
        elif kind == "swing":
            i = next((k for k, (_, v) in enumerate(SWINGS) if abs(v - p.swing) < 0.01), 0)
            p.swing = SWINGS[(i + 1) % len(SWINGS)][1]
            self.message = {0: "Straight: every step is the same length.",
                            1: "Swing: every 2nd step comes a little late. Feel the bounce?",
                            2: "Lots of swing: long-short, long-short, like a shuffle."}[
                (i + 1) % len(SWINGS)]
            self.changed()
        elif kind == "quit":
            if time.monotonic() - self.quit_ask < 3:
                self.running = False
            self.quit_ask = time.monotonic()
        elif kind == "mute":
            t = p.tracks[val]
            t.mute = not t.mute
            self.message = f"{t.name} {'muted: it stays in the pattern but is silent' if t.mute else 'back on'}"
            self.changed()
        elif kind == "sound":
            t = p.tracks[val]
            opts = SOUNDS[t.name]
            t.sound = opts[(opts.index(t.sound) + 1) % len(opts)]
            self.changed()
            self.engine.send("hit", val, self.note_for(t.name, self.brush))
        elif kind == "brush":
            self.brush = val
            row = 5
            self.engine.send("hit", row, self.note_for("lead", val))
        elif kind == "load":
            self.menu = False
            self.load_preset(val)

    # ------------------------------------------------------------ input
    def pointer_down(self, pid, pos):
        if self.menu:
            for r, action, _ in self.menu_rows():
                if r.collidepoint(pos):
                    self.do(action)
                    break
            self.menu = False
            self.pointers[pid] = "menu"
            return
        for r, action in self.buttons():
            if r.collidepoint(pos):
                self.pointers[pid] = "button"
                if action[0] == "tempo":       # hold to keep going
                    self.pointers[pid] = ("tempo", action[1], time.monotonic(), time.monotonic())
                self.do(action)
                return
        cell = self.cell_at(pos)
        if cell:
            row, step = cell
            t = self.pattern.tracks[row]
            cur = t.steps[step]
            if t.kind == "drum":
                value = None if cur else 1
            else:
                note = self.note_for(t.name, self.brush)
                value = None if cur == note else note
            self.pointers[pid] = ("paint", row, value)
            self._paint(row, step, value)

    def pointer_move(self, pid, pos):
        p = self.pointers.get(pid)
        if not (isinstance(p, tuple) and p[0] == "paint"):
            return
        cell = self.cell_at(pos)
        if cell and cell[0] == p[1]:          # paint along the same row only
            self._paint(p[1], cell[1], p[2])

    def pointer_up(self, pid, pos):
        self.pointers.pop(pid, None)

    def _tempo_repeat(self):
        """Holding − or +: after a moment it repeats by 1, then jumps by 5s."""
        now = time.monotonic()
        for pid, p in list(self.pointers.items()):
            if not (isinstance(p, tuple) and p[0] == "tempo"):
                continue
            _, d, t0, last = p
            held = now - t0
            if held < 0.45 or now - last < (0.07 if held < 1.6 else 0.12):
                continue
            bpm = self.pattern.bpm
            if held < 1.6:
                bpm += d
            else:            # fast: move to the next multiple of 5
                bpm = (bpm // 5 + (1 if d > 0 else (-1 if bpm % 5 == 0 else 0))) * 5
            self.pattern.bpm = max(60, min(180, bpm))
            self.pointers[pid] = ("tempo", d, t0, now)
            self.changed()

    def _paint(self, row, step, value):
        t = self.pattern.tracks[row]
        if t.steps[step] == value:
            return
        t.steps[step] = value
        if value is not None and not (self.playing and not t.mute):
            self.engine.send("hit", row, value)       # hear it while you build
        self.changed()

    def handle(self, e):
        if e.type == pygame.QUIT:
            self.running = False
        elif e.type == pygame.KEYDOWN:
            if e.key == pygame.K_ESCAPE:
                self.running = False
            elif e.key == pygame.K_SPACE:
                self.do(("play", None))
        elif e.type == pygame.FINGERDOWN:
            self.pointer_down(("f", e.finger_id), (e.x * T.W, e.y * T.H))
        elif e.type == pygame.FINGERMOTION:
            self.pointer_move(("f", e.finger_id), (e.x * T.W, e.y * T.H))
        elif e.type == pygame.FINGERUP:
            self.pointer_up(("f", e.finger_id), (e.x * T.W, e.y * T.H))
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1 and not getattr(e, "touch", False):
            self.pointer_down("mouse", e.pos)
        elif e.type == pygame.MOUSEMOTION and e.buttons[0] and not getattr(e, "touch", False):
            self.pointer_move("mouse", e.pos)
        elif e.type == pygame.MOUSEBUTTONUP and e.button == 1 and not getattr(e, "touch", False):
            self.pointer_up("mouse", e.pos)

    # ------------------------------------------------------------ update
    def update(self):
        if hasattr(self.engine, "poll"):
            self.engine.poll()
        self._tempo_repeat()
        if self.dirty_at and time.monotonic() - self.dirty_at > 1.0:
            self.save()
        step, age = self.engine.heard_step()
        if not self.playing:
            step = None
        if step != self.last_step and step is not None:
            self.step_flash = time.perf_counter() - age
        self.last_step = step

    # ------------------------------------------------------------ drawing
    def draw(self):
        s = self.screen
        s.fill(T.CREAM)
        self.draw_top(s)
        self.draw_grid(s)
        self.draw_bottom(s)
        if self.menu:
            self.draw_menu(s)

    def draw_top(self, s):
        x, y = 22, 22
        s.blit(T.shape("circle", 40, T.RED), (x, y))
        s.blit(T.shape("square", 40, T.YELLOW), (x + 46, y))
        s.blit(T.shape("triangle", 40, T.BLUE), (x + 92, y - 2))
        s.blit(T.text(T.label("steps"), 42 if not T.UPPER else 32, T.INK, 800), (x + 140, y - 9 if not T.UPPER else y - 1))
        p = self.pattern
        # play / stop
        pr = pygame.Rect(PLAY_X, 8, 72, 72)
        s.blit(T.shape("circle", 72, T.BLUE if not self.playing else T.INK
                       if not T.UPPER else T.ON_BG), pr)
        if self.playing:
            pygame.draw.rect(s, T.LIGHT, (pr.centerx - 13, pr.centery - 13, 26, 26), border_radius=3)
        else:
            s.blit(T.shape("play", 34, T.LIGHT), (pr.centerx - 14, pr.centery - 17))
        # tempo
        for r, sign in ((pygame.Rect(MINUS_X, 18, 52, 52), "−"), (pygame.Rect(PLUS_X, 18, 52, 52), "+")):
            s.blit(T.shape("circle", 52, T.ON_BG), r)
            t = T.text(sign, 38, T.ON_FG, 700)
            s.blit(t, t.get_rect(center=(r.centerx, r.centery - 3)))
        bpm = T.text(str(p.bpm), 44, T.INK, 800)
        s.blit(bpm, bpm.get_rect(center=(BPM_CX, 36)))
        lab = T.text(T.label("beats per minute"), 15, T.SOFT_INK, 700)
        s.blit(lab, lab.get_rect(center=(BPM_CX, 68)))
        # beat counter: which of the 4 beats is playing
        beat = self.last_step // 4 if self.last_step is not None else None
        for i in range(4):
            c = pygame.Rect(BEATS_X + i * 58, 22, 44, 44)
            on = beat == i
            s.blit(T.shape("circle", 44, T.RED if on and i == 0 else T.INK if on else T.PANEL), c)
            t = T.text(str(i + 1), 22, T.LIGHT if on else T.SOFT_INK, 800)
            s.blit(t, t.get_rect(center=c.center))
        # presets + swing
        mr = pygame.Rect(MENU_X, 18, 196, 52)
        s.blit(T.button(mr.w, mr.h, self.menu, 26), mr)
        fg = T.ON_FG if self.menu else T.OFF_FG
        t = T.text(T.label("starter beats"), 22, fg, 700)
        s.blit(t, t.get_rect(midleft=(mr.x + 22, mr.centery - 1)))
        tri = pygame.transform.rotate(T.shape("triangle", 14, fg), 0 if self.menu else 180)
        s.blit(tri, tri.get_rect(center=(mr.right - 24, mr.centery)))
        sr = pygame.Rect(SWING_X, 18, 196, 52)
        swing_i = next((k for k, (_, v) in enumerate(SWINGS) if abs(v - p.swing) < 0.01), None)
        s.blit(T.button(sr.w, sr.h, bool(p.swing), 26), sr)
        name = SWINGS[swing_i][0] if swing_i is not None else f"swing {p.swing:.2f}"
        t = T.text(T.label(name), 24, T.ON_FG if p.swing else T.OFF_FG, 700)
        s.blit(t, t.get_rect(center=sr.center))
        # quit (two taps)
        qr = pygame.Rect(T.W - 76, 14, 60, 60)
        asking = time.monotonic() - self.quit_ask < 3
        s.blit(T.shape("circle", 60, T.RED if asking else T.PANEL), qr)
        c = qr.center
        for d in (-1, 1):
            pygame.draw.line(s, T.LIGHT if asking else T.INK, (c[0] - 11, c[1] - 11 * d),
                             (c[0] + 11, c[1] + 11 * d), 5)
        if asking:
            t = T.text(T.label("tap again to close"), 20, T.RED, 700)
            s.blit(t, (qr.x - t.get_width() - 12, qr.centery - 12))

    def draw_grid(self, s):
        p = self.pattern
        now = time.perf_counter()
        cur = self.last_step
        pop = max(0.0, 1 - (now - self.step_flash) / 0.12) if cur is not None else 0
        panel = pygame.Rect(STEP_X - 10, GRID_Y - 50, T.W - 16 - STEP_X + 18, 6 * ROW_H + 52)
        s.blit(T.rounded(panel.w, panel.h, T.PAPER, T.R(22)), panel)
        # counting row: 1 e & a 2 e & a ...
        for i in range(LENGTH):
            x = step_x(i) + CELL_W // 2
            big = i % 4 == 0
            col = T.RED if (cur == i) else (T.INK if big else T.SOFT_INK)
            t = T.text(COUNT[i], 30 if big else 20, col, 800 if big else 500)
            s.blit(t, t.get_rect(center=(x, GRID_Y - 22)))
        # playhead column
        if cur is not None:
            r = pygame.Rect(step_x(cur) - 5, GRID_Y - 44, CELL_W + 10, 6 * ROW_H + 42)
            s.blit(T.rounded(r.w, r.h, T.mix(T.PAPER, T.YELLOW, 0.22), T.R(18), 4, T.INK), r)
            t = T.text(COUNT[cur], 30 if cur % 4 == 0 else 22, T.RED, 800)
            s.blit(t, t.get_rect(center=(step_x(cur) + CELL_W // 2, GRID_Y - 22)))
        for row, t in enumerate(p.tracks):
            col, shp = TRACK_STYLE[t.name]
            # track header
            hr = pygame.Rect(HEAD_X, GRID_Y + row * ROW_H, HEAD_W, CELL_H)
            s.blit(T.rounded(hr.w, hr.h, T.PANEL if t.mute else T.PAPER, T.R(16)), hr)
            s.blit(T.shape(shp, 40, T.PANEL if t.mute else col), (hr.x + 12, hr.centery - 20))
            name = T.text(T.label(t.name), 26, T.SOFT_INK if t.mute else T.INK, 800)
            s.blit(name, (hr.x + 64, hr.y + (6 if t.kind == "synth" else hr.h // 2 - 18)))
            if t.mute:
                m = T.text(T.label("muted"), 16, T.SOFT_INK, 700)
                s.blit(m, (hr.right - m.get_width() - 10, hr.y + 8))
            if t.kind == "synth":
                sr = pygame.Rect(hr.x + 64, hr.bottom - 30, hr.w - 72, 26)
                s.blit(T.rounded(sr.w, sr.h, T.CREAM, T.R(13)), sr)
                st = T.text(t.sound, 17, T.SOFT_INK, 700)
                s.blit(st, st.get_rect(center=(sr.centerx - 6, sr.centery - 1)))
                arrow = pygame.transform.rotate(T.shape("triangle", 10, T.SOFT_INK), -90)
                s.blit(arrow, arrow.get_rect(center=(sr.right - 14, sr.centery)))
            # cells
            for i, v in enumerate(t.steps):
                r = self.cell_rect(row, i)
                downbeat = i % 4 == 0
                if v is None:
                    face = T.mix(T.PANEL, T.INK, 0.07) if downbeat else T.PANEL
                    if cur == i:
                        face = T.mix(face, T.YELLOW, 0.25)
                    s.blit(T.rounded(r.w, r.h, face, T.R(14)), r)
                    continue
                if t.kind == "drum":
                    fill, glyph = col, shp
                    label = None
                else:
                    fill, glyph, label, _ = T.note_style(v)
                if t.mute:
                    fill = T.mix(fill, T.PANEL, 0.7)
                if cur == i and pop > 0 and not t.mute:
                    r = r.inflate(int(10 * pop), int(10 * pop))
                s.blit(T.rounded(r.w, r.h, fill, T.R(14)), r)
                ink = T.on_color(fill) if not t.mute else T.SOFT_INK
                gs = 30 if label else 34
                s.blit(T.shape(glyph, gs, ink), (r.centerx - gs // 2, r.centery - gs // 2 - (8 if label else 0)))
                if label:
                    lt = T.text(label, 18, ink, 800)
                    s.blit(lt, lt.get_rect(center=(r.centerx, r.bottom - 14)))

    def draw_bottom(self, s):
        y = BOTTOM_Y
        s.blit(T.text(T.label("notes"), 26, T.INK, 800), (22, y + 20))
        s.blit(T.text("for bass", 16, T.SOFT_INK, 500), (22, y + 54))
        s.blit(T.text("and lead", 16, T.SOFT_INK, 500), (22, y + 72))
        for i, semis in enumerate(SCALE):
            r = pygame.Rect(130 + i * 84, y + 16, 72, 72)
            col, shp, letter, _ = T.note_style(60 + semis)
            if i == self.brush:
                s.blit(T.rounded(r.w + 10, r.h + 10, T.INK, T.R(20)), r.move(-5, -5))
            s.blit(T.rounded(r.w, r.h, col, T.R(16)), r)
            ink = T.on_color(col)
            s.blit(T.shape(shp, 30, ink), (r.centerx - 15, r.y + 8))
            name = letter + ("'" if i == len(SCALE) - 1 else "")
            lt = T.text(name, 20, ink, 800)
            s.blit(lt, lt.get_rect(center=(r.centerx, r.bottom - 15)))
        # teaching line
        x = 660
        p = self.pattern
        ms = 60000 / p.bpm / 4
        if self.playing and self.last_step is not None:
            line1 = (f"step {self.last_step + 1} of 16  ·  beat {self.last_step // 4 + 1} of 4  ·  "
                     f"“{COUNT[self.last_step]}”")
            line2 = f"{p.bpm} beats per minute: a beat every {ms * 4:.0f} ms, a step every {ms:.0f} ms"
        else:
            line1 = self.message or "Tap boxes to light them, then press play (the blue circle)."
            line2 = "Drums: tap to switch on or off. Bass and lead: pick a note, then tap."
        s.blit(T.text(line1, 26, T.INK, 700), (x, y + 18))
        s.blit(T.text(line2, 20, T.SOFT_INK, 500), (x, y + 56))

    def draw_menu(self, s):
        rows = self.menu_rows()
        box = rows[0][0].unionall([r for r, *_ in rows]).inflate(16, 16)
        s.blit(T.rounded(box.w, box.h, T.PAPER, T.R(22), 3 if T.OFF_BORDER else 0, T.INK), box)
        for r, action, title in rows:
            active = action[1] is not None and title == self.pattern.title
            rr = r.inflate(-4, -6)
            if active:
                s.blit(T.rounded(rr.w, rr.h, T.ON_BG, T.R(16)), rr)
            col = T.ON_FG if active else (T.RED if action[1] is None else T.INK)
            t = T.text(title, 24, col, 700)
            s.blit(t, (rr.x + 18, rr.centery - t.get_height() // 2 - 1))

    # ------------------------------------------------------------ loop
    def step(self):
        for e in pygame.event.get():
            self.handle(e)
        self.update()
        self.draw()

    def run(self):
        try:
            while self.running:
                self.clock.tick(60)
                self.step()
                pygame.display.flip()
        finally:
            if self.dirty_at:
                self.save()
            self.engine.close()
            pygame.quit()
