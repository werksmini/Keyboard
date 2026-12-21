"""Saved preferences: ~/.config/keyboard/settings.json"""

from __future__ import annotations

import json
import os
from pathlib import Path

PATH = Path(os.environ.get("KEYBOARD_SETTINGS", Path.home() / ".config/keyboard/settings.json"))

DEFAULTS = {
    "theme": "bauhaus",
    "labels": "letters",        # letters | solfege | none
    "fade": "taught",           # off | taught (notes the piano plays to teach) | all
    "fade_len": 1,              # index into FADE_LENGTHS
    "confetti": True,
    "volume": 3,                # index into VOLUMES
    "instrument": "piano",
    "last_library": None,       # sample library shown in the header's 7th slot
    "echo_speed": 1,
    "receive": False,           # web upload page on the local network
    "knobs_on": {},             # instrument -> show its knobs on the play screen (default yes)
    "mods": {},                 # instrument -> {knob id: position 0..1}
}
FADE_LENGTHS = [("short", 0.8), ("medium", 1.6), ("long", 3.0)]
VOLUMES = [("quiet", 0.35), ("medium", 0.6), ("loud", 0.8), ("max", 1.0)]


class Settings(dict):
    def __init__(self):
        super().__init__(json.loads(json.dumps(DEFAULTS)))     # a deep copy
        try:
            self.update({k: v for k, v in json.loads(PATH.read_text()).items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass

    def set(self, key, value):
        self[key] = value
        self.save()

    def save(self):
        try:
            PATH.parent.mkdir(parents=True, exist_ok=True)
            PATH.write_text(json.dumps(dict(self), indent=1))
        except OSError:
            pass
