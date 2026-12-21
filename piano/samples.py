"""
Sample libraries: play recorded sounds instead of synthesized ones.

Supported sources
  * Decent Samples libraries: .dslibrary (a zip), .dsbundle folders, or any
    folder / .zip containing .dspreset files plus their WAVs
  * A folder or .zip of WAV files. Note names in file names ("Piano_C4.wav",
    "A#3.wav", "60.wav") set the pitch; otherwise they become one-shot sounds
    laid out from middle C upwards (great for sound effects)
  * A single .wav, played across the whole keyboard

How it works (this is "sampling", the technique inside most digital pianos):
  - each recording ("zone") covers a range of keys and has a root note
  - to play a key, the zone is read back faster or slower:
        speed = 2 ** ((key - root) / 12) * (file_rate / 48000)
    one semitone up = 2^(1/12), about 6% faster
  - zones are stored as 16-bit mono .npy files so the audio process can load
    them in a moment, and trimmed so a big library still fits in a Pi's RAM

Imported libraries live in ~/.local/share/keyboard/libraries/<slug>/
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import struct
import time
import xml.etree.ElementTree as ET
import zipfile
from functools import lru_cache
from pathlib import Path

import numpy as np

from .synth import INSTRUMENTS, SR, Voice

LIB_DIR = Path(os.environ.get("KEYBOARD_LIBRARIES",
                              Path.home() / ".local/share/keyboard/libraries"))
INBOX = Path(__file__).resolve().parent.parent / "samples"     # ~/Keyboard/samples
KEY_LOW, KEY_HIGH = 36, 96        # the range the app can play (C2..C7)
MAX_SECONDS = 8.0                 # longer one-shot recordings are faded out here
TARGET_VEL = 100                  # touchscreens have no velocity; use this layer


# ------------------------------------------------------------------ helpers

NOTE_RE = re.compile(r"(?<![A-Za-z])([A-Ga-g])([#♯b]?)(-?\d)(?!\d)")
NOTE_INDEX = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def note_number(text) -> int | None:
    """'60', 'C4', 'c#3', 'Bb2' -> MIDI number (C4 = 60)."""
    if text is None:
        return None
    text = str(text).strip()
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    m = NOTE_RE.fullmatch(text)
    if not m:
        return None
    letter, acc, octave = m.groups()
    n = 12 * (int(octave) + 1) + NOTE_INDEX[letter.upper()]
    return n + (1 if acc in "#♯" and acc else 0) - (1 if acc == "b" else 0)


def note_in_filename(name: str) -> int | None:
    stem = Path(name).stem
    m = NOTE_RE.search(stem.replace("_", " ").replace("-", " - "))
    if m:
        return note_number("".join(m.groups()))
    m = re.search(r"(?<!\d)(\d{2,3})(?!\d)", stem)
    if m and 21 <= int(m.group(1)) <= 108:
        return int(m.group(1))
    return None


def parse_volume(v) -> float:
    """Decent Sampler volumes: '-6dB' or a plain linear number."""
    if v is None:
        return 1.0
    v = str(v).strip()
    if v.lower().endswith("db"):
        return 10 ** (float(v[:-2]) / 20)
    try:
        return float(v)
    except ValueError:
        return 1.0


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:40] or "library"


# ------------------------------------------------------------------ WAV reader

def read_wav(data: bytes):
    """
    Minimal WAV reader (PCM 8/16/24/32-bit, float 32/64, WAVE_FORMAT_EXTENSIBLE).
    Returns (mono float32 samples, sample rate, loop (start, end) or None).
    """
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a WAV file")
    pos, fmt, raw, loop = 12, None, None, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            tag, ch, sr, _, _, bits = struct.unpack("<HHIIHH", body[:16])
            if tag == 0xFFFE and len(body) >= 26:
                tag = struct.unpack("<H", body[24:26])[0]
            fmt = (tag, ch, sr, bits)
        elif cid == b"data":
            raw = body
        elif cid == b"smpl" and len(body) >= 36 + 24:
            if struct.unpack("<I", body[28:32])[0] > 0:
                start, end = struct.unpack("<II", body[36 + 8:36 + 16])
                loop = (start, end)
        pos += 8 + size + (size & 1)
    if not fmt or raw is None:
        raise ValueError("WAV has no fmt or data chunk")
    tag, ch, sr, bits = fmt
    width = bits // 8
    raw = raw[: len(raw) - len(raw) % (width * ch)]
    if tag == 3:
        x = np.frombuffer(raw, dtype="<f4" if bits == 32 else "<f8").astype(np.float32)
    elif tag == 1:
        if bits == 8:
            x = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128) / 128
        elif bits == 16:
            x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
        elif bits == 24:
            b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
            v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
            v = np.where(v >= 1 << 23, v - (1 << 24), v)
            x = v.astype(np.float32) / (1 << 23)
        elif bits == 32:
            x = np.frombuffer(raw, "<i4").astype(np.float32) / (1 << 31)
        else:
            raise ValueError(f"{bits}-bit PCM not supported")
    else:
        raise ValueError(f"WAV format {tag} not supported")
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, sr, loop


# ------------------------------------------------------------------ sources

class Source:
    """A folder or a zip, read the same way (paths relative, case-insensitive)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.zip = None
        if self.path.is_file() and zipfile.is_zipfile(self.path):
            self.zip = zipfile.ZipFile(self.path)
            self.names = [n for n in self.zip.namelist() if not n.endswith("/")]
        elif self.path.is_dir():
            self.names = [str(p.relative_to(self.path)).replace(os.sep, "/")
                          for p in self.path.rglob("*") if p.is_file()]
        else:
            self.names = [self.path.name]
        self.names = [n for n in self.names if "__MACOSX" not in n and not
                      Path(n).name.startswith("._")]
        self._lower = {n.lower(): n for n in self.names}

    def read(self, name: str) -> bytes:
        name = self._lower.get(name.lower(), name)
        if self.zip:
            return self.zip.read(name)
        if self.path.is_dir():
            return (self.path / name).read_bytes()
        return self.path.read_bytes()

    def resolve(self, base: str, rel: str) -> str:
        rel = rel.replace("\\", "/")
        joined = os.path.normpath(os.path.join(os.path.dirname(base), rel)).replace(os.sep, "/")
        return self._lower.get(joined.lower(), joined)


def find_sources() -> list[dict]:
    """Things that can be imported: the samples folder and any USB drives."""
    roots = [("folder", INBOX)]
    for media in (Path("/media") / os.environ.get("USER", ""), Path("/media")):
        if media.is_dir():
            for d in sorted(media.iterdir()):
                if d.is_dir() and d != INBOX:
                    roots.append(("usb", d))
    found, seen = [], set()
    for where, root in roots:
        if not root.is_dir():
            continue
        try:
            entries = sorted(root.iterdir())
        except OSError:
            continue
        for p in entries:
            if p.name.startswith(".") or p in seen or p == LIB_DIR:
                continue
            ext = p.suffix.lower()
            ok = (p.is_file() and ext in (".dslibrary", ".zip", ".wav", ".dspreset")) or (
                p.is_dir() and (ext == ".dsbundle" or _has_audio(p)))
            if ok:
                seen.add(p)
                size = p.stat().st_size if p.is_file() else _dir_size(p)
                found.append({"path": str(p), "name": p.stem, "where": where, "bytes": size})
    return found


def _has_audio(d: Path) -> bool:
    try:
        return any(f.suffix.lower() in (".wav", ".dspreset") for f in d.rglob("*"))
    except OSError:
        return False


def _dir_size(d: Path) -> int:
    try:
        return sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
    except OSError:
        return 0


# ------------------------------------------------------------------ import

def _zones_from_preset(src: Source, preset: str) -> tuple[list[dict], dict]:
    root = ET.fromstring(src.read(preset))
    groups = root.find("groups")
    if groups is None:
        return [], {}
    g_attr = dict(groups.attrib)
    zones = []
    for gi, group in enumerate(groups.findall("group")):
        ga = {**g_attr, **group.attrib}
        if str(ga.get("enabled", "true")).lower() == "false":
            continue
        for sample in group.findall("sample"):
            a = {**ga, **sample.attrib}
            if a.get("trigger", "attack").lower() != "attack" or "path" not in a:
                continue
            seq = a.get("seqPosition")
            if seq not in (None, "", "1", "0"):
                continue
            root_note = note_number(a.get("rootNote")) or note_in_filename(a["path"]) or 60
            zones.append({
                "path": src.resolve(preset, a["path"]),
                "root": root_note,
                "lo": note_number(a.get("loNote")) if a.get("loNote") else root_note,
                "hi": note_number(a.get("hiNote")) if a.get("hiNote") else root_note,
                "lovel": int(float(a.get("loVel", 0))), "hivel": int(float(a.get("hiVel", 127))),
                "start": int(float(a["start"])) if a.get("start") else None,
                "end": int(float(a["end"])) if a.get("end") else None,
                "tune": float(a.get("tuning", 0) or 0),
                "gain": parse_volume(groups.get("volume")) * parse_volume(group.get("volume"))
                * parse_volume(sample.get("volume")),
                "loop": str(a.get("loopEnabled", "false")).lower() == "true",
                "loop_start": a.get("loopStart"), "loop_end": a.get("loopEnd"),
                "keytrack": float(a.get("pitchKeyTrack", 1)) != 0,
                "group": gi,
            })
    env = {k: float(g_attr[k]) for k in ("attack", "release") if k in g_attr}
    return zones, env


def _zones_from_wavs(wavs: list[str]) -> list[dict]:
    pitched = [(note_in_filename(w), w) for w in wavs]
    if len(wavs) == 1:
        root = pitched[0][0] or 60
        return [{"path": wavs[0], "root": root, "lo": 0, "hi": 127}]
    if sum(1 for n, _ in pitched if n is not None) >= max(2, len(wavs) // 2):
        zones = [{"path": w, "root": n, "lo": n, "hi": n} for n, w in pitched if n is not None]
        zones.sort(key=lambda z: z["root"])
        # stretch each zone halfway to its neighbours
        for i, z in enumerate(zones):
            z["lo"] = 0 if i == 0 else (zones[i - 1]["root"] + z["root"]) // 2 + 1
            z["hi"] = 127 if i == len(zones) - 1 else (z["root"] + zones[i + 1]["root"]) // 2
        return zones
    # no pitches: one-shot sound effects on consecutive keys from middle C
    out = []
    for i, w in enumerate(sorted(wavs)[: KEY_HIGH - 60 + 1]):
        n = 60 + i
        out.append({"path": w, "root": n, "lo": n, "hi": n, "keytrack": False})
    return out


def _pick_zones(zones: list[dict]) -> dict[int, int]:
    """For each playable key choose one zone (closest root, velocity ~100)."""
    def vel_ok(z):
        return z.get("lovel", 0) <= TARGET_VEL <= z.get("hivel", 127)

    note_map = {}
    for n in range(KEY_LOW, KEY_HIGH + 1):
        cands = [i for i, z in enumerate(zones) if z["lo"] <= n <= z["hi"]]
        if not cands:   # outside every range: borrow the nearest root
            cands = sorted(range(len(zones)), key=lambda i: abs(zones[i]["root"] - n))[:1]
        good = [i for i in cands if vel_ok(zones[i])] or sorted(
            cands, key=lambda i: -zones[i].get("hivel", 127))[:1]
        best = min(good, key=lambda i: (zones[i].get("group", 0), abs(zones[i]["root"] - n)))
        note_map[n] = best
    return note_map


def import_source(path, progress=lambda text, frac: None) -> list[str]:
    """Import everything playable in `path`. Returns the new library keys."""
    src = Source(Path(path))
    presets = [n for n in src.names if n.lower().endswith(".dspreset")]
    jobs = []     # (name, zones, env)
    if presets:
        for p in presets:
            zones, env = _zones_from_preset(src, p)
            if zones:
                jobs.append((Path(p).stem, zones, env))
    else:
        wavs = [n for n in src.names if n.lower().endswith(".wav")]
        if wavs:
            jobs.append((Path(path).stem, _zones_from_wavs(wavs), {}))
    if not jobs:
        raise ValueError("no .dspreset or .wav files found")

    keys = []
    for j, (name, zones, env) in enumerate(jobs):
        note_map = _pick_zones(zones)
        used = sorted(set(note_map.values()))
        slug = slugify(name)
        out = LIB_DIR / slug
        k = 2
        while out.exists():
            # importing the same file again replaces the old copy
            try:
                if json.loads((out / "meta.json").read_text()).get("source") == Path(path).name:
                    break
            except (OSError, ValueError):
                pass
            out = LIB_DIR / f"{slug}-{k}"
            k += 1
        tmp = out.with_name(out.name + ".partial")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        meta_zones, arrays, remap = [], [], {}
        for u_i, zi in enumerate(used):
            z = zones[zi]
            progress(f"{name}: sample {u_i + 1} of {len(used)}",
                     (j + (u_i + 1) / len(used)) / len(jobs))
            x, sr, wav_loop = read_wav(src.read(z["path"]))
            if z.get("start") is not None or z.get("end") is not None:
                x = x[z.get("start") or 0: z.get("end") or len(x)]
            loop = None
            if z.get("loop"):
                ls = int(float(z["loop_start"])) if z.get("loop_start") else (wav_loop or (0, 0))[0]
                le = int(float(z["loop_end"])) if z.get("loop_end") else (wav_loop or (0, len(x)))[1]
                if 0 <= ls < le <= len(x):
                    loop = (ls, le)
                    x = x[: le + 1]
            if loop is None and len(x) > MAX_SECONDS * sr:
                x = x[: int(MAX_SECONDS * sr)].copy()
                f = int(0.25 * sr)
                x[-f:] *= np.linspace(1, 0, f, dtype=np.float32)
            x = x * z.get("gain", 1.0)
            arrays.append(x)
            remap[zi] = u_i
            meta_zones.append({"file": f"zone{u_i}.npy", "root": z["root"], "sr": sr,
                               "tune": z.get("tune", 0.0), "loop": loop,
                               "keytrack": z.get("keytrack", True)})
        # normalise the whole library together (keeps the balance between zones)
        peak = max(float(np.abs(a).max()) for a in arrays) or 1.0
        for u_i, a in enumerate(arrays):
            np.save(tmp / f"zone{u_i}.npy", np.round(a * (0.9 / peak) * 32767).astype(np.int16))
        meta = {"name": name, "source": Path(path).name, "imported": time.strftime("%Y-%m-%d"),
                "zones": meta_zones, "map": {str(n): remap[zi] for n, zi in note_map.items()},
                "attack": env.get("attack", 0.003), "release": env.get("release", 0.4)}
        (tmp / "meta.json").write_text(json.dumps(meta, indent=1))
        if out.exists():
            shutil.rmtree(out)
            _load.cache_clear()
        tmp.rename(out)
        keys.append("lib:" + out.name)
    list_libraries.cache_clear()
    return keys


# ------------------------------------------------------------------ libraries

@lru_cache(maxsize=1)
def list_libraries() -> list[dict]:
    libs = []
    if LIB_DIR.is_dir():
        for d in sorted(LIB_DIR.iterdir()):
            m = d / "meta.json"
            if d.is_dir() and m.is_file():
                try:
                    meta = json.loads(m.read_text())
                except (OSError, ValueError):
                    continue
                size = sum(f.stat().st_size for f in d.glob("*.npy"))
                libs.append({"key": "lib:" + d.name, "name": meta.get("name", d.name),
                             "zones": len(meta.get("zones", [])), "bytes": size})
    return libs


def delete_library(key: str):
    shutil.rmtree(LIB_DIR / key.removeprefix("lib:"), ignore_errors=True)
    list_libraries.cache_clear()
    _load.cache_clear()


def library_name(key: str) -> str:
    for lib in list_libraries():
        if lib["key"] == key:
            return lib["name"]
    return key.removeprefix("lib:")


class SampleInstrument:
    osc = "sample"

    def __init__(self, key: str, meta: dict, arrays: list[np.ndarray]):
        self.key = key
        self.name = meta.get("name", key)
        self.attack = max(0.001, float(meta.get("attack", 0.003)))
        # Decent Sampler's release is the whole fade; our envelopes use a time
        # constant, which reaches -40 dB after about 5 of them.
        self.release = max(0.02, float(meta.get("release", 0.4)) / 5)
        self.zones = meta["zones"]
        self.arrays = arrays
        self.map = {int(k): v for k, v in meta["map"].items()}

    def voice(self, midi: int, velocity: float = 0.9):
        midi = max(KEY_LOW, min(KEY_HIGH, midi))
        zi = self.map[midi]
        return SampleVoice(self, self.zones[zi], self.arrays[zi], midi, velocity)


@lru_cache(maxsize=3)
def _load(key: str) -> SampleInstrument:
    d = LIB_DIR / key.removeprefix("lib:")
    meta = json.loads((d / "meta.json").read_text())
    arrays = [np.load(d / z["file"]) for z in meta["zones"]]
    return SampleInstrument(key, meta, arrays)


def resolve(key: str):
    """Instrument key -> built-in Instrument or loaded SampleInstrument."""
    if key in INSTRUMENTS:
        return INSTRUMENTS[key]
    if key.startswith("lib:"):
        try:
            return _load(key)
        except (OSError, ValueError, KeyError):
            pass
    return INSTRUMENTS["piano"]


def make_voice(inst, midi: int, velocity: float = 0.9):
    if isinstance(inst, SampleInstrument):
        return inst.voice(midi, velocity)
    return Voice(inst, midi, velocity)


class SampleVoice:
    """Plays one zone back at the speed that gives the wanted pitch."""

    def __init__(self, inst: SampleInstrument, zone: dict, data: np.ndarray,
                 midi: int, velocity: float):
        self.inst = inst
        self.midi = midi
        self.data = data
        self.vel = velocity
        semis = (midi - zone["root"] + zone.get("tune", 0.0)) if zone.get("keytrack", True) else 0
        self.step = 2.0 ** (semis / 12.0) * zone["sr"] / SR
        self.loop = zone.get("loop")
        self.pos = 0.0
        self.n = 0
        self.released_at = None
        self.release_level = 1.0
        self.rel_tau = inst.release
        self.done = False

    def fast_release(self):
        self.rel_tau = 0.01
        self.release()

    def release(self):
        if self.released_at is None:
            t = self.n / SR
            self.released_at = t
            self.release_level = min(1.0, t / self.inst.attack)

    def render(self, frames: int) -> np.ndarray:
        if frames <= 0:
            return np.zeros(0, np.float32)
        idx = self.pos + np.arange(frames) * self.step
        self.pos += frames * self.step
        data = self.data
        if self.loop:
            ls, le = self.loop
            over = idx >= le
            idx[over] = ls + (idx[over] - ls) % (le - ls)
            self.pos = ls + (self.pos - ls) % (le - ls) if self.pos >= le else self.pos
        last = len(data) - 2
        i = idx.astype(np.int64)
        valid = i <= last
        if not valid.any():
            self.done = True
            self.n += frames
            return np.zeros(frames, np.float32)
        ic = np.minimum(i, last)
        frac = (idx - ic).astype(np.float32)
        a = data[ic].astype(np.float32)
        b = data[ic + 1].astype(np.float32)
        sig = (a + (b - a) * frac) * (1 / 32767) * valid
        t = (self.n + np.arange(frames)) / SR
        env = np.minimum(1.0, t / self.inst.attack)
        if self.released_at is not None:
            after = t >= self.released_at
            rel = self.release_level * np.exp(-(t - self.released_at) / self.rel_tau)
            env = np.where(after, rel, env)
            if rel[-1] < 1e-3:
                self.done = True
        self.n += frames
        return (sig * env * self.vel).astype(np.float32)
