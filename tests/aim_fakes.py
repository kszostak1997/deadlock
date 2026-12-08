"""Synthetic mouse streams with known flick gain, for the motor analysis tests."""

from __future__ import annotations

import numpy as np
import polars as pl

DPC = 0.044  # deg per count (sens 1.0)


def _min_jerk(n: int) -> np.ndarray:
    tau = np.linspace(0, 1, n + 1)
    return 10 * tau**3 - 15 * tau**4 + 6 * tau**5


def flicks_stream(gain: float, n: int = 80, seed: int = 0, *, jitter_counts: float = 0.0,
                  fire: bool = False, right_gain: float | None = None,
                  long_right_gain: float | None = None) -> pl.DataFrame:
    """``n`` flicks, each: 400 ms rest, primary = gain x target over 120 ms, 60 ms pause, one
    correction to the target over 40 ms. Targets 12-40 deg, mostly horizontal.
    ``right_gain`` overrides the gain of flicks to the right; ``long_right_gain`` only of
    right flicks over 25 deg (a reach limit)."""
    rng = np.random.default_rng(seed)
    pos = [np.zeros(2)]
    held: list[bool] = []
    for _ in range(n):
        rest = 400
        hold = np.zeros((rest, 2))
        if jitter_counts:
            hold += rng.normal(0, jitter_counts, (rest, 2)) * DPC
        for k in range(rest):
            pos.append(pos[-1] + hold[k])
        held += [fire] * rest
        amp = rng.uniform(12, 40)
        ang = rng.normal(0, 0.25) + (0 if rng.random() < 0.5 else np.pi)
        target = amp * np.array([np.cos(ang), np.sin(ang)])
        start = pos[-1].copy()
        g = gain
        if target[0] > 0 and right_gain is not None:
            g = right_gain
        if target[0] > 0 and long_right_gain is not None and amp > 25:
            g = long_right_gain
        for seg_from, seg_to, ms in ((0, g, 120), (None, None, 60), (g, 1.0, 40)):
            if seg_from is None:
                pos += [pos[-1].copy() for _ in range(ms)]
                held += [False] * ms
                continue
            prof = _min_jerk(ms)[1:]
            for p in prof:
                pos.append(start + target * (seg_from + (seg_to - seg_from) * p))
            held += [False] * ms
    pos = np.asarray(pos[1:])
    counts = np.round(pos / DPC)
    d = np.diff(np.vstack([[0, 0], counts]), axis=0).astype(int)
    t_us = np.arange(len(d), dtype=np.int64) * 1000 + 1_000_000
    held_a = np.asarray(held)
    edges = np.diff(np.concatenate([[False], held_a]).astype(int))
    buttons = np.where(edges == 1, 0x1, np.where(edges == -1, 0x2, 0))
    keep = (d[:, 0] != 0) | (d[:, 1] != 0) | (buttons != 0)
    return pl.DataFrame({"t_us": t_us[keep], "dx": d[keep, 0], "dy": d[keep, 1],
                         "buttons": buttons[keep], "wheel": 0, "device": 0})
