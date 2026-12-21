"""
The studio's look: dark, quiet, Swiss.

Inter (an open-source Helvetica-style face), a near-black ground, hairline
rules, and the same family of colours as the piano, turned down: each
module keeps one muted accent so you can tell them apart at a glance.
"""

from __future__ import annotations

import os
from functools import lru_cache

import pygame

from piano import theme as T

W, H = T.W, T.H

BG = (17, 17, 18)
PANEL = (28, 28, 30)
PANEL2 = (40, 40, 43)
LINE = (56, 56, 60)
TEXT = (236, 234, 229)
SOFT = (150, 148, 143)
DIM = (96, 95, 92)
KEY_WHITE = (224, 222, 217)
KEY_BLACK = (30, 30, 32)

ACCENT = {
    "red": (214, 94, 76), "orange": (219, 142, 72), "yellow": (222, 188, 88),
    "green": (116, 168, 130), "blue": (102, 142, 206), "violet": (150, 128, 198),
}
LAYER_COLORS = ["red", "yellow", "green", "blue"]

_FONTS = os.path.join(os.path.dirname(__file__), "assets", "fonts")


@lru_cache(maxsize=32)
def font(size: int, weight: int = 500):
    try:
        return pygame.font.Font(os.path.join(_FONTS, f"Inter-{weight}.ttf"), size)
    except Exception:
        return pygame.font.SysFont("helvetica,arial,dejavusans", size, bold=weight >= 600)


@lru_cache(maxsize=1024)
def text(s: str, size: int = 16, color=TEXT, weight: int = 500):
    return T._fast(font(size, weight).render(s, True, color))


def fit(s: str, size: int, max_w: int, weight=500) -> str:
    f = font(size, weight)
    if f.size(s)[0] <= max_w:
        return s
    while s and f.size(s + "…")[0] > max_w:
        s = s[:-1]
    return s + "…"


def box(w, h, color, radius=10, border=0, border_color=LINE):
    return T.rounded(int(w), int(h), color, radius, border, border_color)


def knob(size, value, color, enabled=True):
    arc = color if enabled else DIM
    body = PANEL2 if enabled else PANEL
    return T.knob(size, int(round(max(0, min(1, value)) * 100)), body, LINE, arc,
                  TEXT if enabled else DIM, "studio")


def shape(kind, size, color):
    return T.shape(kind, size, color)


def tri(size, color, direction="right"):
    img = T.shape("play", size, color)
    angle = {"right": 0, "down": -90, "left": 180, "up": 90}[direction]
    return pygame.transform.rotate(img, angle) if angle else img
