"""Música chiptune procedural (sin derechos de autor) y efectos de sonido.

Cada video recibe una pista distinta (semilla): tempo, tonalidad, progresión y melodía
cambian. Si hay pistas en assets/music/ (p. ej. de la YouTube Audio Library), se usan esas.
"""
from __future__ import annotations

import random
from pathlib import Path

import numpy as np

from .voice import SR, write_wav

PROGRESSIONS = [[0, 4, 5, 3], [0, 5, 3, 4], [5, 3, 0, 4], [0, 3, 4, 3], [0, 5, 1, 4]]
MAJOR = [0, 2, 4, 5, 7, 9, 11]
MINOR = [0, 2, 3, 5, 7, 8, 10]


def midi_hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def _env(n: int, a: float = 0.005, r: float = 0.05) -> np.ndarray:
    e = np.ones(n, dtype=np.float32)
    na, nr = min(n, int(SR * a)), min(n, int(SR * r))
    if na:
        e[:na] = np.linspace(0, 1, na)
    if nr:
        e[-nr:] *= np.linspace(1, 0, nr)
    return e


def square(freq: float, n: int, duty: float = 0.5) -> np.ndarray:
    t = np.arange(n) / SR
    return np.where((t * freq) % 1.0 < duty, 1.0, -1.0).astype(np.float32)


def triangle(freq: float, n: int) -> np.ndarray:
    t = np.arange(n) / SR
    return (2 * np.abs(2 * ((t * freq) % 1.0) - 1) - 1).astype(np.float32)


def chiptune(duration: float, seed: int) -> np.ndarray:
    rng = random.Random(seed)
    bpm = rng.choice([100, 105, 110, 115, 120, 124, 128])
    beat = 60 / bpm
    root = rng.choice([57, 58, 60, 62, 64])
    scale = MAJOR if rng.random() < 0.7 else MINOR
    prog = rng.choice(PROGRESSIONS)
    total = int(SR * (duration + 1))
    out = np.zeros(total, dtype=np.float32)

    def add(sig: np.ndarray, start: float, gain: float):
        i = int(start * SR)
        if i >= total:
            return
        j = min(total, i + len(sig))
        out[i:j] += sig[: j - i] * gain

    def chord(deg: int) -> list[int]:
        return [root + scale[(deg + k) % 7] + 12 * ((deg + k) // 7) for k in (0, 2, 4)]

    bar = 4 * beat
    n_bars = int(duration / bar) + 2
    penta = [0, 2, 4, 7, 9] if scale is MAJOR else [0, 3, 5, 7, 10]
    motif = []
    pos = rng.randrange(5)
    for _ in range(8):  # motivo de 2 compases en corcheas
        pos = max(0, min(9, pos + rng.choice([-2, -1, 0, 1, 1, 2])))
        motif.append(None if rng.random() < 0.25 else pos)
    style = rng.choice(["arp", "arp", "pad"])
    for b in range(n_bars):
        t0 = b * bar
        ch = chord(prog[b % len(prog)])
        # bajo
        for k, off in enumerate([0, 0, 7, 0, 0, 0, 7, 12]):
            n = int(SR * beat / 2 * 0.9)
            add(square(midi_hz(ch[0] - 24 + off), n, 0.5) * _env(n, 0.003, 0.04), t0 + k * beat / 2, 0.11)
        # arpegio o acordes
        if style == "arp":
            for k in range(16):
                n = int(SR * beat / 4 * 0.8)
                note = ch[k % 3] + (12 if (k // 3) % 2 else 0)
                add(square(midi_hz(note), n, 0.25) * _env(n, 0.002, 0.03), t0 + k * beat / 4, 0.045)
        else:
            n = int(SR * bar * 0.95)
            for note in ch:
                add(triangle(midi_hz(note), n) * _env(n, 0.05, 0.3), t0, 0.05)
        # melodía (a partir del compás 2, con variación cada 4 compases)
        if b >= 1:
            var = b // 4
            for k in range(8):
                deg = motif[(k + var) % 8]
                if deg is None:
                    continue
                note = root + 12 + penta[deg % 5] + 12 * (deg // 5)
                n = int(SR * beat / 2 * 0.85)
                add(triangle(midi_hz(note), n) * _env(n, 0.004, 0.06), t0 + k * beat / 2, 0.12)
        # batería
        for k in range(4):
            tb = t0 + k * beat
            if k in (0, 2):
                n = int(SR * 0.14)
                f = np.linspace(120, 42, n)
                kick = np.sin(2 * np.pi * np.cumsum(f) / SR).astype(np.float32) * np.linspace(1, 0, n)
                add(kick, tb, 0.35)
            else:
                n = int(SR * 0.11)
                noise = np.random.default_rng(rng.randrange(1 << 30)).uniform(-1, 1, n).astype(np.float32)
                add(noise * np.linspace(1, 0, n) ** 2, tb, 0.12)
            for h in (0, 0.5):
                n = int(SR * 0.025)
                hat = np.diff(np.random.default_rng(seed + b * 8 + k).uniform(-1, 1, n + 1)).astype(np.float32)
                add(hat * np.linspace(1, 0, n), tb + h * beat, 0.05)
    out = out[: int(SR * duration)]
    out = np.tanh(out * 1.4) / 1.4
    fade = min(len(out), int(SR * 1.2))
    out[-fade:] *= np.linspace(1, 0, fade)
    peak = np.abs(out).max() or 1
    return (out / peak * 0.8).astype(np.float32)


# ------------------------------------------------------------------ efectos
def sfx_whoosh(seed: int = 0) -> np.ndarray:
    n = int(SR * 0.35)
    noise = np.random.default_rng(seed).uniform(-1, 1, n).astype(np.float32)
    k = np.linspace(40, 2, n).astype(int)
    cs = np.cumsum(np.insert(noise, 0, 0))
    idx = np.arange(n)
    lo = np.maximum(0, idx - k)
    smooth = (cs[idx + 1] - cs[lo]) / (idx + 1 - lo)
    env = np.sin(np.linspace(0, np.pi, n)) ** 2
    return (smooth * env * 2.5).astype(np.float32)


def sfx_pop() -> np.ndarray:
    n = int(SR * 0.09)
    f = np.linspace(900, 250, n)
    return (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.linspace(1, 0, n) ** 1.5).astype(np.float32)


def sfx_ding() -> np.ndarray:
    n = int(SR * 0.6)
    t = np.arange(n) / SR
    s = np.sin(2 * np.pi * 1318.5 * t) + 0.6 * np.sin(2 * np.pi * 1975.5 * t)
    return (s * np.exp(-t * 6) * 0.5).astype(np.float32)


def sfx_boing() -> np.ndarray:
    n = int(SR * 0.4)
    t = np.arange(n) / SR
    f = 260 + 120 * np.sin(2 * np.pi * 14 * t) * np.exp(-t * 4)
    return (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 5)).astype(np.float32)


SFX = {"whoosh": sfx_whoosh, "pop": sfx_pop, "ding": sfx_ding, "boing": sfx_boing}


def build_sfx(events: list[tuple[float, str]], duration: float, path: Path) -> Path:
    out = np.zeros(int(SR * (duration + 0.5)), dtype=np.float32)
    for i, (t, name) in enumerate(events):
        fn = SFX.get(name)
        if not fn:
            continue
        sig = fn(i) if name == "whoosh" else fn()
        a = int(max(0, t) * SR)
        b = min(len(out), a + len(sig))
        out[a:b] += sig[: b - a] * 0.35
    write_wav(path, out[: int(SR * duration)])
    return path


def music_track(cfg_music: dict, root: Path, duration: float, seed: int, path: Path) -> tuple[Path, str]:
    src = cfg_music.get("source", "auto")
    folder = root / "assets" / "music"
    files = sorted(p for p in folder.glob("*") if p.suffix.lower() in (".mp3", ".wav", ".ogg", ".m4a"))
    if src in ("auto", "folder") and files:
        choice = random.Random(seed).choice(files)
        return choice, f"archivo:{choice.name}"
    write_wav(path, chiptune(duration, seed))
    return path, "chiptune"
