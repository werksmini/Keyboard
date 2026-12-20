"""
Visual language: "Bauhaus kids modern".

Flat colour, primary geometry, one geometric typeface (Jost, a Futura-like
open-source font), generous rounded corners, no gradients. Every note owns a
colour AND a shape, so pre-readers can match notes without letters.
"""

from __future__ import annotations

import os
from functools import lru_cache

import pygame

W, H = 1600, 720          # Waveshare 10.4" QLED native resolution

CREAM = (242, 236, 224)
PAPER = (251, 248, 242)
PANEL = (233, 225, 210)
INK = (22, 22, 22)
CHARCOAL = (44, 44, 44)
SOFT_INK = (90, 86, 80)

RED = (230, 59, 46)
ORANGE = (240, 138, 36)
YELLOW = (245, 196, 0)
GREEN = (47, 156, 103)
BLUE = (31, 95, 191)
VIOLET = (108, 74, 182)
PINK = (236, 127, 169)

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
    "robot": (INK, "A square wave: only the odd harmonics — wavetable synthesis"),
    "flute": (GREEN, "A soft wave with a gentle wobble (vibrato)"),
    "pluck": (ORANGE, "Noise in a tiny echo loop — Karplus-Strong string"),
}


def note_style(midi: int):
    pc = midi % 12
    if pc in NOTE_STYLE:
        return NOTE_STYLE[pc]
    col, shape, letter, sol = NOTE_STYLE[pc - 1]
    return col, shape, SHARP_NAMES[pc], sol + "#"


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


@lru_cache(maxsize=512)
def text(s: str, size: int, color=INK, weight: int = 700) -> pygame.Surface:
    return _fast(font(size, weight).render(s, True, color))


# ------------------------------------------------------------------ shapes

SS = 4  # supersampling factor for smooth edges


@lru_cache(maxsize=512)
def shape(kind: str, size: int, color, bg=None) -> pygame.Surface:
    """A crisp, anti-aliased geometric shape, cached. size = bounding box."""
    s = size * SS
    surf = pygame.Surface((s, s), pygame.SRCALPHA)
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
    return _fast(pygame.transform.smoothscale(surf, (size, size)))


@lru_cache(maxsize=2048)
def rotated(kind: str, size: int, color, angle: int) -> pygame.Surface:
    """Rotated shape, cached in 15 degree steps (rotating every frame is slow on a Pi)."""
    return pygame.transform.rotate(shape(kind, size, color), angle)


@lru_cache(maxsize=256)
def rounded(w: int, h: int, color, radius: int, border: int = 0,
            border_color=INK, corners=(1, 1, 1, 1)) -> pygame.Surface:
    """Smooth rounded rectangle (supersampled), cached."""
    surf = pygame.Surface((w * SS, h * SS), pygame.SRCALPHA)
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


# ------------------------------------------------------------ instrument icons

@lru_cache(maxsize=32)
def instrument_icon(key: str, size: int, active: bool) -> pygame.Surface:
    color, _ = INSTRUMENT_STYLE[key]
    s = size * SS
    surf = pygame.Surface((s, s), pygame.SRCALPHA)
    fg = PAPER
    if active:
        pygame.draw.circle(surf, color, (s // 2, s // 2), s // 2)
    else:
        pygame.draw.circle(surf, color, (s // 2, s // 2), s // 2, width=int(s * 0.07))
        fg = color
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
        eye = color if active else PAPER
        pygame.draw.rect(surf, eye, (u * 3.7, u * 4, u * 0.9, u * 0.9))
        pygame.draw.rect(surf, eye, (u * 5.4, u * 4, u * 0.9, u * 0.9))
        pygame.draw.rect(surf, eye, (u * 3.8, u * 5.6, u * 2.4, u * 0.5))
    elif key == "flute":
        pygame.draw.rect(surf, fg, (u * 2, u * 4.4, u * 6, u * 1.2), border_radius=int(u * 0.6))
        for i in range(3):
            pygame.draw.circle(surf, color if active else PAPER, (u * (4 + i * 1.3), u * 5), u * 0.3)
    elif key == "pluck":
        pygame.draw.circle(surf, fg, (u * 4.3, u * 6), u * 2)
        pygame.draw.line(surf, fg, (u * 5, u * 5.3), (u * 7.3, u * 2.6), int(u * 0.9))
        pygame.draw.circle(surf, color if active else PAPER, (u * 4.3, u * 6), u * 0.6)
    return _fast(pygame.transform.smoothscale(surf, (size, size)))
