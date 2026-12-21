"""
Visual language and themes.

Default theme "Bauhaus": flat colour, primary geometry, one geometric typeface
(Jost, a Futura-like open-source font), generous rounded corners. Every note
owns a colour AND a shape, so pre-readers can match notes without letters.
The note colours stay the same in every theme, because they are part of the
teaching.

Colours are module attributes (T.INK, T.CREAM, ...) that apply_theme()
swaps at runtime, so drawing code always looks them up when it draws.
"""

from __future__ import annotations

import math
import os
from functools import lru_cache

import pygame

W, H = 1600, 720          # Waveshare 10.4" QLED native resolution

# note / accent colours (same in every theme)
RED = (230, 59, 46)
ORANGE = (240, 138, 36)
YELLOW = (245, 196, 0)
GREEN = (47, 156, 103)
BLUE = (31, 95, 191)
VIOLET = (108, 74, 182)
PINK = (236, 127, 169)
LIGHT = (251, 248, 242)    # text on top of a note colour
DARK = (22, 22, 22)        # text on top of yellow

THEMES = {
    "bauhaus": dict(
        label="Bauhaus",
        CREAM=(242, 236, 224),      # app background
        PAPER=(251, 248, 242),      # stage surface
        PANEL=(233, 225, 210),      # quiet shapes on the stage
        INK=(22, 22, 22),           # text
        SOFT_INK=(90, 86, 80),      # secondary text
        CHARCOAL=(44, 44, 44),      # keyboard bed
        KEY_WHITE=(251, 248, 242), KEY_BLACK=(22, 22, 22), KEY_INK=(22, 22, 22),
        KEY_MARK=(58, 58, 58),
        ON_BG=(22, 22, 22), ON_FG=(251, 248, 242),        # selected button
        OFF_BG=(242, 236, 224), OFF_FG=(22, 22, 22), OFF_BORDER=4,
        SCOPE=(22, 22, 22), SCOPE_BG=None,
        RADIUS=1.0, UPPER=False,
    ),
    "night": dict(
        label="Night",
        CREAM=(16, 17, 22), PAPER=(28, 30, 38), PANEL=(48, 51, 63),
        INK=(240, 236, 228), SOFT_INK=(150, 146, 138), CHARCOAL=(6, 7, 9),
        KEY_WHITE=(56, 60, 74), KEY_BLACK=(24, 26, 32), KEY_INK=(240, 236, 228),
        KEY_MARK=(46, 49, 60),
        ON_BG=(240, 236, 228), ON_FG=(16, 17, 22),
        OFF_BG=(28, 30, 38), OFF_FG=(240, 236, 228), OFF_BORDER=3,
        SCOPE=(240, 236, 228), SCOPE_BG=None,
        RADIUS=1.0, UPPER=False,
    ),
    "synth": dict(
        label="Synth",
        CREAM=(26, 26, 28), PAPER=(40, 40, 43), PANEL=(60, 60, 64),
        INK=(232, 230, 225), SOFT_INK=(140, 138, 132), CHARCOAL=(10, 10, 11),
        KEY_WHITE=(238, 235, 228), KEY_BLACK=(20, 20, 20), KEY_INK=(30, 30, 30),
        KEY_MARK=(52, 52, 52),
        ON_BG=(255, 106, 0), ON_FG=(18, 18, 18),
        OFF_BG=(56, 56, 60), OFF_FG=(232, 230, 225), OFF_BORDER=0,
        SCOPE=(255, 176, 0), SCOPE_BG=(8, 8, 8),
        RADIUS=0.22, UPPER=True,
    ),
}

NAME = "bauhaus"


def apply_theme(name: str):
    global NAME
    if name not in THEMES:
        name = "bauhaus"
    NAME = name
    for k, v in THEMES[name].items():
        if k != "label":
            globals()[k] = v


apply_theme("bauhaus")


def R(px: int) -> int:
    """Corner radius for the current theme (the Synth theme is squarer)."""
    return max(3, int(px * RADIUS))


def label(s: str) -> str:
    return s.upper() if UPPER else s


# pitch class -> (colour, shape, letter, solfege)
NOTE_STYLE = {
    0: (RED, "circle", "C", "do"),
    2: (ORANGE, "square", "D", "re"),
    4: (YELLOW, "triangle", "E", "mi"),
    5: (GREEN, "half", "F", "fa"),
    7: (BLUE, "diamond", "G", "sol"),
    9: (VIOLET, "quarter", "A", "la"),
    11: (PINK, "ring", "B", "ti"),
}
SHARP_NAMES = {1: "C#", 3: "D#", 6: "F#", 8: "G#", 10: "A#"}

INSTRUMENT_STYLE = {
    "piano": (RED, "A bright wave that mellows as it fades — wavetable synthesis"),
    "organ": (BLUE, "Six sine waves stacked like organ pipes — additive synthesis"),
    "bell": (YELLOW, "One wave wobbling another — FM synthesis"),
    "robot": (None, "A pulse wave: squeeze it thinner for more buzz — wavetable synthesis"),
    "flute": (GREEN, "A soft wave with a gentle wobble (vibrato)"),
    "pluck": (ORANGE, "Noise in a tiny echo loop — Karplus-Strong string"),
    "sample": (VIOLET, "Real recordings played faster or slower — sampling"),
    "add": (VIOLET, "Add your own recorded sounds"),
}


def instrument_style(key: str):
    col, caption = INSTRUMENT_STYLE["sample" if key.startswith("lib:") else key]
    return (col or INK), caption


def note_style(midi: int):
    pc = midi % 12
    if pc in NOTE_STYLE:
        return NOTE_STYLE[pc]
    col, shape_, letter, sol = NOTE_STYLE[pc - 1]
    return col, shape_, SHARP_NAMES[pc], sol + "#"


def on_color(col):
    """Readable text colour on top of a note colour."""
    return DARK if col == YELLOW else LIGHT


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


# ------------------------------------------------------------------ fonts

_FONT_DIR = os.path.join(os.path.dirname(__file__), "assets", "fonts")


@lru_cache(maxsize=64)
def font(size: int, weight: int = 700) -> pygame.font.Font:
    path = os.path.join(_FONT_DIR, f"Jost-{weight}.ttf")
    try:
        return pygame.font.Font(path, size)
    except Exception:
        return pygame.font.SysFont("dejavusans", size, bold=weight >= 700)


def _fast(surf: pygame.Surface) -> pygame.Surface:
    """Convert to the screen's pixel format so blits are much faster."""
    try:
        return surf.convert_alpha()
    except pygame.error:      # no display yet (e.g. in tests)
        return surf


@lru_cache(maxsize=1024)
def _text(s: str, size: int, color, weight: int) -> pygame.Surface:
    return _fast(font(size, weight).render(s, True, color))


def text(s: str, size: int, color=None, weight: int = 700) -> pygame.Surface:
    return _text(s, size, color or INK, weight)


# ------------------------------------------------------------------ shapes

SS = 4  # supersampling factor for smooth edges


def _canvas(w, h, color):
    # Start fully transparent but already in the shape's colour. smoothscale
    # averages colour as well as alpha, so a transparent-black start would
    # leave a dark fringe on every edge.
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    surf.fill((*color[:3], 0))
    return surf


@lru_cache(maxsize=1024)
def shape(kind: str, size: int, color) -> pygame.Surface:
    """A crisp, anti-aliased geometric shape, cached. size = bounding box."""
    s = size * SS
    surf = _canvas(s, s, color)
    c = color
    if kind == "circle":
        pygame.draw.circle(surf, c, (s // 2, s // 2), s // 2)
    elif kind == "square":
        m = s // 10
        pygame.draw.rect(surf, c, (m, m, s - 2 * m, s - 2 * m), border_radius=s // 10)
    elif kind == "triangle":
        pygame.draw.polygon(surf, c, [(s // 2, s * 0.04), (s * 0.98, s * 0.92), (s * 0.02, s * 0.92)])
    elif kind == "half":
        pygame.draw.circle(surf, c, (s // 2, int(s * 0.78)), s // 2, draw_top_left=True,
                           draw_top_right=True)
    elif kind == "diamond":
        pygame.draw.polygon(surf, c, [(s // 2, 0), (s, s // 2), (s // 2, s), (0, s // 2)])
    elif kind == "quarter":
        pygame.draw.circle(surf, c, (int(s * 0.08), int(s * 0.92)), int(s * 0.86),
                           draw_top_right=True)
    elif kind == "ring":
        pygame.draw.circle(surf, c, (s // 2, s // 2), s // 2, width=int(s * 0.17))
    elif kind == "play":
        pygame.draw.polygon(surf, c, [(s * 0.2, s * 0.08), (s * 0.95, s * 0.5), (s * 0.2, s * 0.92)])
    elif kind == "gear":
        cx = cy = s / 2
        pts = []
        for i in range(8):
            a = i * math.pi / 4
            for da, r in ((-0.26, 0.36), (-0.17, 0.5), (0.17, 0.5), (0.26, 0.36)):
                pts.append((cx + s * r * math.cos(a + da), cy + s * r * math.sin(a + da)))
        pygame.draw.polygon(surf, c, pts)
        pygame.draw.circle(surf, c, (s // 2, s // 2), int(s * 0.37))
        pygame.draw.circle(surf, (*c[:3], 0), (s // 2, s // 2), int(s * 0.15))
    return _fast(pygame.transform.smoothscale(surf, (size, size)))


@lru_cache(maxsize=2048)
def rotated(kind: str, size: int, color, angle: int) -> pygame.Surface:
    """Rotated shape, cached in 15 degree steps (rotating every frame is slow on a Pi)."""
    return pygame.transform.rotate(shape(kind, size, color), angle)


@lru_cache(maxsize=1024)
def rounded(w: int, h: int, color, radius: int, border: int = 0,
            border_color=None, corners=(1, 1, 1, 1)) -> pygame.Surface:
    """Smooth rounded rectangle (supersampled), cached."""
    border_color = border_color or INK
    surf = _canvas(w * SS, h * SS, border_color if border else color)
    r = radius * SS
    tl, tr, br, bl = [r if c else 0 for c in corners]
    if border:
        pygame.draw.rect(surf, border_color, surf.get_rect(), border_top_left_radius=tl,
                         border_top_right_radius=tr, border_bottom_right_radius=br,
                         border_bottom_left_radius=bl)
        inner = surf.get_rect().inflate(-2 * border * SS, -2 * border * SS)
        k = border * SS
        pygame.draw.rect(surf, color, inner, border_top_left_radius=max(0, tl - k),
                         border_top_right_radius=max(0, tr - k),
                         border_bottom_right_radius=max(0, br - k),
                         border_bottom_left_radius=max(0, bl - k))
    else:
        pygame.draw.rect(surf, color, surf.get_rect(), border_top_left_radius=tl,
                         border_top_right_radius=tr, border_bottom_right_radius=br,
                         border_bottom_left_radius=bl)
    return _fast(pygame.transform.smoothscale(surf, (w, h)))


def button(w, h, active, radius, corners=(1, 1, 1, 1)) -> pygame.Surface:
    """A themed button background (selected or not)."""
    if active:
        return rounded(w, h, ON_BG, R(radius), corners=corners)
    return rounded(w, h, OFF_BG, R(radius), OFF_BORDER, OFF_FG if OFF_BORDER else None,
                   corners=corners)


@lru_cache(maxsize=16)
def corner_masks(radius: int, rim: int, outside, rim_color):
    """
    Four corner pieces that re-cut a rounded frame after things were drawn
    over its corners: `outside` colour beyond the curve, a `rim` of
    `rim_color` just inside it, transparent in the middle.
    Returned as (top-left, top-right, bottom-right, bottom-left).
    """
    s = radius * SS
    surf = pygame.Surface((s, s), pygame.SRCALPHA)
    surf.fill((*outside, 255))
    pygame.draw.circle(surf, (*rim_color, 255), (s, s), s)
    pygame.draw.circle(surf, (*rim_color, 0), (s, s), max(0, s - rim * SS))
    tl = _fast(pygame.transform.smoothscale(surf, (radius, radius)))
    tr = pygame.transform.flip(tl, True, False)
    br = pygame.transform.flip(tl, True, True)
    bl = pygame.transform.flip(tl, False, True)
    return tl, tr, br, bl


def cut_corners(surf: pygame.Surface, rect: pygame.Rect, radius: int, rim: int, outside, rim_color):
    tl, tr, br, bl = corner_masks(radius, rim, tuple(outside), tuple(rim_color))
    surf.blit(tl, rect.topleft)
    surf.blit(tr, (rect.right - radius, rect.top))
    surf.blit(br, (rect.right - radius, rect.bottom - radius))
    surf.blit(bl, (rect.left, rect.bottom - radius))


# ------------------------------------------------------------ instrument icons

@lru_cache(maxsize=64)
def _instrument_icon(key: str, size: int, active: bool, theme: str) -> pygame.Surface:
    color, _ = instrument_style(key)
    s = size * SS
    surf = _canvas(s, s, color)
    fg = color
    if active:
        pygame.draw.circle(surf, color, (s // 2, s // 2), s // 2)
        fg = on_color(color) if color != INK else CREAM
    else:
        pygame.draw.circle(surf, color, (s // 2, s // 2), s // 2, width=int(s * 0.07))
    hole = color if active else CREAM
    u = s / 10
    if key == "piano":
        for i in range(3):
            pygame.draw.rect(surf, fg, (u * (2.6 + i * 1.7), u * 3, u * 1.35, u * 4.2),
                             border_radius=int(u * 0.3))
    elif key == "organ":
        for i, hgt in enumerate((3.2, 4.6, 3.8)):
            pygame.draw.rect(surf, fg, (u * (2.9 + i * 1.6), u * (7.2 - hgt), u * 1.1, u * hgt),
                             border_radius=int(u * 0.5))
    elif key == "bell":
        pygame.draw.polygon(surf, fg, [(u * 5, u * 2.4), (u * 7.4, u * 6.6), (u * 2.6, u * 6.6)])
        pygame.draw.circle(surf, fg, (u * 5, u * 7.4), u * 0.8)
    elif key == "robot":
        pygame.draw.rect(surf, fg, (u * 2.8, u * 2.8, u * 4.4, u * 4.4), border_radius=int(u * 0.6))
        pygame.draw.rect(surf, hole, (u * 3.7, u * 4, u * 0.9, u * 0.9))
        pygame.draw.rect(surf, hole, (u * 5.4, u * 4, u * 0.9, u * 0.9))
        pygame.draw.rect(surf, hole, (u * 3.8, u * 5.6, u * 2.4, u * 0.5))
    elif key == "flute":
        pygame.draw.rect(surf, fg, (u * 2, u * 4.4, u * 6, u * 1.2), border_radius=int(u * 0.6))
        for i in range(3):
            pygame.draw.circle(surf, hole, (u * (4 + i * 1.3), u * 5), u * 0.3)
    elif key == "pluck":
        pygame.draw.circle(surf, fg, (u * 4.3, u * 6), u * 2)
        pygame.draw.line(surf, fg, (u * 5, u * 5.3), (u * 7.3, u * 2.6), int(u * 0.9))
        pygame.draw.circle(surf, hole, (u * 4.3, u * 6), u * 0.6)
    elif key == "sample":       # a little recorded waveform
        for i, hh in enumerate([1.2, 2.8, 1.8, 3.6, 2.2, 1.0]):
            x = u * (2.3 + i * 1.0)
            pygame.draw.rect(surf, fg, (x, u * 5 - u * hh / 2, u * 0.6, u * hh),
                             border_radius=int(u * 0.3))
    elif key == "add":          # empty slot: a plus sign
        pygame.draw.rect(surf, fg, (u * 4.4, u * 2.8, u * 1.2, u * 4.4), border_radius=int(u * 0.4))
        pygame.draw.rect(surf, fg, (u * 2.8, u * 4.4, u * 4.4, u * 1.2), border_radius=int(u * 0.4))
    return _fast(pygame.transform.smoothscale(surf, (size, size)))


def instrument_icon(key: str, size: int, active: bool) -> pygame.Surface:
    if key.startswith("lib:"):
        key = "sample"
    return _instrument_icon(key, size, active, NAME)


@lru_cache(maxsize=1024)
def knob(size: int, step: int, color, track, arc, pointer, theme: str) -> pygame.Surface:
    """
    A knob drawn at one of 100 positions (step 0..100): a track ring with the
    value arc swept clockwise from 7 o'clock to 5 o'clock, and a coloured body
    with a pointer line. Cached, because drawing arcs every frame is slow.
    """
    s = size * SS
    surf = _canvas(s, s, track)
    c = s / 2
    r_out, ring = s * 0.5, s * 0.085
    start, sweep = math.radians(225), math.radians(270)    # 0 at 3 o'clock, counter-clockwise
    v = step / 100

    def arc_points(a0, a1, rad, n=60):
        return [(c + rad * math.cos(a0 + (a1 - a0) * i / n), c - rad * math.sin(a0 + (a1 - a0) * i / n))
                for i in range(n + 1)]

    def band(a0, a1, col):
        if abs(a1 - a0) < 1e-3:
            return
        outer = arc_points(a0, a1, r_out)
        inner = arc_points(a1, a0, r_out - ring)
        pygame.draw.polygon(surf, col, outer + inner)
        for a in (a0, a1):              # round the ends
            pygame.draw.circle(surf, col, (c + (r_out - ring / 2) * math.cos(a),
                                           c - (r_out - ring / 2) * math.sin(a)), ring / 2)

    band(start, start - sweep, track)
    band(start, start - sweep * v, arc)
    body = s * 0.34
    pygame.draw.circle(surf, color, (c, c), body)
    a = start - sweep * v
    pygame.draw.line(surf, pointer, (c + body * 0.25 * math.cos(a), c - body * 0.25 * math.sin(a)),
                     (c + body * 0.88 * math.cos(a), c - body * 0.88 * math.sin(a)), int(s * 0.05))
    return _fast(pygame.transform.smoothscale(surf, (size, size)))
