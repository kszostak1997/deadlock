"""Mouse-only motor analysis of one recorded session.

Definitions are in docs/ANALYSIS_CRITERIA.md (AimCoach part). In short:

* The mouse stream is binned to 1 ms and turned into view angle with ``deg_per_count``.
* A *movement* is a run of view speed > ``V_ON`` (short dips merged).
* A *flick* is a fast movement (peak >= ``FLICK_PEAK``, amplitude >= ``FLICK_MIN_DEG``) that
  starts from rest (>= ``REST_MS`` still). Smaller movements starting within ``CHAIN_MS`` of
  the previous one ending are its *corrections*.
* With no replay the target is unknown, so it is inferred as where the view comes to rest:
  required = primary + corrections. Gain g = (primary . required) / |required|^2;
  g > 1 overshoot, g < 1 undershoot. This is the "mouse-only" estimate from docs/PLAN.md:
  it needs more samples and gets lower confidence than the replay-based one.
* Physical side: with the mouse DPI the same flicks are measured in centimetres on the pad,
  per direction (right / left / up / down). A flick is *cut short* when it undershoots
  (gain < ``CUT_SHORT_GAIN``) and the first correction continues the same way. One side cut
  short much more often than the other, or long flicks to one side stopping early while short
  ones land, points to a physical limit (arm, pad edge, grip) rather than sensitivity.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np
import polars as pl

LEFT_DOWN, LEFT_UP = 0x0001, 0x0002

V_ON = 40.0             # deg/s: above this the view is moving
MERGE_MS = 15           # dips shorter than this don't end a movement
SMOOTH_MS = 8
FLICK_PEAK = 150.0      # deg/s
FLICK_MIN_DEG = 2.0
FLICK_MAX_MS = 450
REST_MS = 100
CHAIN_MS = 250
CORR_MAX_FRAC = 0.6     # a correction is smaller than this share of the primary
AMP_BINS = (("small", 0.0, 8.0), ("mid", 8.0, 25.0), ("large", 25.0, 1e9))
HOLD_WIN_MS = 50
PAD_WIN_MS = 3000
MIN_FLICKS_RULE = 60    # mouse-only sensitivity rule needs this many flicks
GAIN_OK = (0.97, 1.03)
MAX_CHANGE = 0.08
JITTER_LIMIT_DEG = 0.25  # ~25% of a head's angular width at ~15 m (assumed)
CUT_SHORT_GAIN = 0.9
LARGE_DEG = 25.0
MIN_DIR_FLICKS = 5
SIDE_GAP_PCT = 15.0     # cut-short share one side vs the other that counts as lopsided
REACH_DROP = 0.08       # long flicks this much shorter than short ones on the same side
DIRECTIONS = ("right", "left", "up", "down")


@dataclass
class Flick:
    t_ms: int              # primary start, ms from the first event
    amp_deg: float         # |primary|
    req_deg: float         # |required| (primary + corrections)
    gain: float
    dir_err_deg: float     # angle between primary and required
    n_corr: int
    first_corr: str        # "none" | "over" | "under"
    settle_ms: int         # primary end -> last correction end
    peak_dps: float
    dx_deg: float          # signed horizontal component of required (+ = right)
    dy_deg: float          # signed vertical component of required (+ = down, mouse pulled back)

    @property
    def direction(self) -> str:
        if abs(self.dx_deg) >= abs(self.dy_deg):
            return "right" if self.dx_deg > 0 else "left"
        return "down" if self.dy_deg > 0 else "up"

    @property
    def cut_short(self) -> bool:
        return self.first_corr == "under" and self.gain < CUT_SHORT_GAIN


def bin_mouse(mouse: pl.DataFrame, deg_per_count: float, look: np.ndarray | None = None):
    """1 ms bins of view change in degrees: (t0_us, dxdeg, dydeg, left_held)."""
    t = mouse["t_us"].to_numpy().astype(np.int64)
    if t.size == 0:
        return 0, np.zeros(0), np.zeros(0), np.zeros(0, bool)
    t0 = int(t[0])
    idx = (t - t0) // 1000
    n = int(idx[-1]) + 1
    dx = np.bincount(idx, weights=mouse["dx"].to_numpy().astype(float), minlength=n)
    dy = np.bincount(idx, weights=mouse["dy"].to_numpy().astype(float), minlength=n)
    held = np.zeros(n, bool)
    if "buttons" in mouse.columns:
        b = mouse["buttons"].to_numpy().astype(np.int64)
        state, last = False, 0
        for i, flags in zip(idx[b != 0], b[b != 0], strict=False):
            if state:
                held[last:i] = True
            if flags & LEFT_DOWN:
                state, last = True, int(i)
            if flags & LEFT_UP:
                state = False
        if state:
            held[last:] = True
    if look is not None:
        dx, dy = dx * look[:n], dy * look[:n]
    return t0, dx * deg_per_count, dy * deg_per_count, held


def movements(dx: np.ndarray, dy: np.ndarray) -> list[tuple[int, int]]:
    """(start, end) ms of movements, end exclusive."""
    k = np.ones(SMOOTH_MS) / SMOOTH_MS
    speed = np.hypot(np.convolve(dx, k, "same"), np.convolve(dy, k, "same")) * 1000.0
    on = np.concatenate([[False], speed > V_ON, [False]])
    edges = np.flatnonzero(on[1:] != on[:-1])
    runs = list(zip(edges[::2].tolist(), edges[1::2].tolist(), strict=False))
    merged: list[list[int]] = []
    for s, e in runs:
        if merged and s - merged[-1][1] < MERGE_MS:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    return [(s, e) for s, e in merged if e - s >= 5]


def find_flicks(dx: np.ndarray, dy: np.ndarray) -> list[Flick]:
    segs = movements(dx, dy)
    k = np.ones(SMOOTH_MS) / SMOOTH_MS
    speed = np.hypot(np.convolve(dx, k, "same"), np.convolve(dy, k, "same")) * 1000.0
    cx, cy = np.concatenate([[0], np.cumsum(dx)]), np.concatenate([[0], np.cumsum(dy)])

    def vec(s: int, e: int) -> np.ndarray:
        return np.array([cx[e] - cx[s], cy[e] - cy[s]])

    out: list[Flick] = []
    i = 0
    while i < len(segs):
        s, e = segs[i]
        prev_end = segs[i - 1][1] if i else -10**9
        p = vec(s, e)
        amp = float(np.hypot(*p))
        peak = float(speed[s:e].max()) if e > s else 0.0
        if (s - prev_end < REST_MS or peak < FLICK_PEAK or amp < FLICK_MIN_DEG
                or e - s > FLICK_MAX_MS):
            i += 1
            continue
        corr, j, last_end = [], i + 1, e
        while j < len(segs) and segs[j][0] - last_end <= CHAIN_MS:
            c = vec(*segs[j])
            if np.hypot(*c) >= CORR_MAX_FRAC * amp:
                break
            corr.append(c)
            last_end = segs[j][1]
            j += 1
        req = p + (np.sum(corr, axis=0) if corr else 0)
        rn = float(np.hypot(*req))
        if rn < 0.5 * FLICK_MIN_DEG:
            i = j
            continue
        gain = float(p @ req) / (rn * rn)
        cosang = float(np.clip(p @ req / (amp * rn), -1, 1))
        first = "none" if not corr else ("over" if corr[0] @ p < 0 else "under")
        out.append(Flick(t_ms=int(s), amp_deg=amp, req_deg=rn, gain=gain,
                         dir_err_deg=math.degrees(math.acos(cosang)), n_corr=len(corr),
                         first_corr=first, settle_ms=int(last_end - e), peak_dps=peak,
                         dx_deg=float(req[0]), dy_deg=float(req[1])))
        i = j
    return out


def _median(v) -> float | None:
    v = [x for x in v if x is not None and np.isfinite(x)]
    return float(np.median(v)) if v else None


def bootstrap_ci(v: list[float], n: int = 400, seed: int = 0) -> tuple[float, float] | None:
    if len(v) < 10:
        return None
    a = np.asarray(v)
    rng = np.random.default_rng(seed)
    meds = np.median(a[rng.integers(0, a.size, (n, a.size))], axis=1)
    lo, hi = np.percentile(meds, [2.5, 97.5])
    return float(lo), float(hi)


def jitter(dx: np.ndarray, dy: np.ndarray, held: np.ndarray,
           segs: list[tuple[int, int]]) -> tuple[float | None, float]:
    """RMS of view drift per 50 ms while firing and not making a movement.
    Returns (jitter_deg, firing seconds)."""
    moving = np.zeros(dx.size, bool)
    for s, e in segs:
        moving[max(0, s - 20):e + 20] = True
    still = held & ~moving
    n = dx.size // HOLD_WIN_MS
    if n == 0:
        return None, 0.0
    w = HOLD_WIN_MS
    ok = still[: n * w].reshape(n, w).all(axis=1)
    if ok.sum() < 20:
        return None, float(held.sum()) / 1000
    bx = dx[: n * w].reshape(n, w).sum(axis=1)[ok]
    by = dy[: n * w].reshape(n, w).sum(axis=1)[ok]
    return float(np.sqrt(np.mean(bx ** 2 + by ** 2))), float(held.sum()) / 1000


def pad_range(dx_counts: np.ndarray, dpi: int) -> float | None:
    """p95 over 3 s windows of the horizontal range the mouse covered, in cm."""
    if dpi <= 0 or dx_counts.size < PAD_WIN_MS:
        return None
    x = np.cumsum(dx_counts) / dpi * 2.54
    n = x.size // PAD_WIN_MS
    w = x[: n * PAD_WIN_MS].reshape(n, PAD_WIN_MS)
    rng = w.max(axis=1) - w.min(axis=1)
    rng = rng[rng > 0.5]
    return float(np.percentile(rng, 95)) if rng.size else None


def analyze(mouse: pl.DataFrame, deg_per_count: float, *, dpi: int = 800,
            pad_width_cm: float = 45.0, look: np.ndarray | None = None,
            dpc_source: str = "settings") -> dict:
    """Everything the session report shows. ``look``: optional per-ms mask of mouse-look time
    (cursor hidden while the game has focus)."""
    t0, dx, dy, held = bin_mouse(mouse, deg_per_count, look)
    look_min = (float(look[: dx.size].sum()) if look is not None else dx.size) / 60000
    flicks = find_flicks(dx, dy)
    segs = movements(dx, dy)
    gains = [f.gain for f in flicks]
    m: dict[str, float | None] = {}
    n = len(flicks)
    m["flicks"] = float(n)
    m["flicks_per_min"] = n / look_min if look_min > 0 else None
    m["flick_gain"] = _median(gains)
    ci = bootstrap_ci(gains)
    m["flick_gain_lo"], m["flick_gain_hi"] = ci if ci else (None, None)
    if n:
        m["overshoot_pct"] = 100 * sum(f.first_corr == "over" for f in flicks) / n
        m["undershoot_pct"] = 100 * sum(f.first_corr == "under" for f in flicks) / n
        m["clean_pct"] = 100 * sum(f.first_corr == "none" for f in flicks) / n
        m["corrections_per_flick"] = float(np.mean([f.n_corr for f in flicks]))
        m["settle_ms"] = _median([f.settle_ms for f in flicks if f.n_corr])
        m["flick_peak_dps"] = _median([f.peak_dps for f in flicks])
        m["dir_error_deg"] = _median([f.dir_err_deg for f in flicks])
        for name, a, b in AMP_BINS:
            g = [f.gain for f in flicks if a <= f.req_deg < b]
            m[f"gain_{name}"] = _median(g) if len(g) >= 5 else None
        right = [f.gain for f in flicks if f.dx_deg > 0 and abs(f.dx_deg) > abs(f.dy_deg)]
        left = [f.gain for f in flicks if f.dx_deg < 0 and abs(f.dx_deg) > abs(f.dy_deg)]
        m["gain_lr_diff"] = (_median(right) - _median(left)) if len(right) >= 5 and \
            len(left) >= 5 else None
        vert = [f for f in flicks if abs(f.dy_deg) > abs(f.dx_deg)]
        m["vertical_flick_pct"] = 100 * len(vert) / n
        first = [f.gain for f in flicks if f.t_ms < 5 * 60000]
        last = [f.gain for f in flicks if f.t_ms > dx.size - 10 * 60000]
        m["gain_first_5min"] = _median(first) if len(first) >= 10 else None
        m["gain_last_10min"] = _median(last) if len(last) >= 10 and \
            dx.size > 20 * 60000 else None
        m.update(physical(flicks, deg_per_count, dpi))
    j, fire_s = jitter(dx, dy, held, segs)
    m["hold_jitter_deg"] = j
    m["firing_s"] = fire_s
    counts = dx / deg_per_count if deg_per_count else dx
    m["pad_range_p95_cm"] = pad_range(counts, dpi)
    m["cm_per_360"] = cm_per_360(deg_per_count, dpi)
    recs = recommend(m, pad_width_cm)
    return {"metrics": m, "recommendations": recs, "deg_per_count": deg_per_count,
            "dpc_source": dpc_source, "look_minutes": look_min, "dpi": dpi,
            "directions": direction_table(m),
            "flicks": [asdict(f) for f in flicks[:2000]],
            "charts": {"gain_vs_amp": {"amp": [round(f.req_deg, 2) for f in flicks],
                                       "gain": [round(f.gain, 3) for f in flicks]}}}


def cm_per_360(deg_per_count: float, dpi: int) -> float | None:
    if not deg_per_count or dpi <= 0:
        return None
    return 360.0 / deg_per_count / dpi * 2.54


def physical(flicks: list[Flick], deg_per_count: float, dpi: int) -> dict[str, float | None]:
    """Per-direction gain, cut-short share and reach on the pad (cm)."""
    cm_per_deg = (2.54 / deg_per_count / dpi) if deg_per_count and dpi > 0 else None
    out: dict[str, float | None] = {}
    travel = [f.amp_deg * cm_per_deg for f in flicks] if cm_per_deg else []
    out["flick_travel_cm"] = _median(travel)
    for d in DIRECTIONS:
        fs = [f for f in flicks if f.direction == d]
        enough = len(fs) >= MIN_DIR_FLICKS
        out[f"n_{d}"] = float(len(fs))
        out[f"gain_{d}"] = _median([f.gain for f in fs]) if enough else None
        out[f"cut_short_{d}_pct"] = 100 * sum(f.cut_short for f in fs) / len(fs) if enough \
            else None
        large = [f.gain for f in fs if f.req_deg >= LARGE_DEG]
        small = [f.gain for f in fs if f.req_deg < LARGE_DEG]
        out[f"gain_large_{d}"] = _median(large) if len(large) >= MIN_DIR_FLICKS else None
        out[f"gain_small_{d}"] = _median(small) if len(small) >= MIN_DIR_FLICKS else None
        out[f"reach_{d}_cm"] = (float(np.percentile([f.amp_deg * cm_per_deg for f in fs], 95))
                                if enough and cm_per_deg else None)
    return out


def direction_table(m: dict) -> list[dict]:
    return [{"direction": d, "flicks": int(m.get(f"n_{d}") or 0), "gain": m.get(f"gain_{d}"),
             "gain_large": m.get(f"gain_large_{d}"), "cut_short_pct": m.get(f"cut_short_{d}_pct"),
             "reach_cm": m.get(f"reach_{d}_cm")} for d in DIRECTIONS]


def cut_short_findings(m: dict) -> list[dict]:
    """Directions where flicks are physically cut short. Shared with the Performance page."""
    out = []
    for a, b in (("right", "left"), ("left", "right"), ("up", "down"), ("down", "up")):
        ca, cb = m.get(f"cut_short_{a}_pct"), m.get(f"cut_short_{b}_pct")
        if ca is not None and cb is not None and ca - cb >= SIDE_GAP_PCT:
            out.append({"direction": a, "kind": "lopsided", "pct": ca, "other_pct": cb})
            continue
        gl, gs = m.get(f"gain_large_{a}"), m.get(f"gain_small_{a}")
        if gl is not None and gs is not None and gs - gl >= REACH_DROP and gl < CUT_SHORT_GAIN:
            out.append({"direction": a, "kind": "reach", "gain_large": gl, "gain_small": gs,
                        "reach_cm": m.get(f"reach_{a}_cm")})
    return out


def recommend(m: dict, pad_width_cm: float) -> list[dict]:
    """docs/PLAN.md recommendation rules that mouse-only data can support."""
    recs: list[dict] = []
    n = int(m.get("flicks") or 0)
    g, lo, hi = m.get("flick_gain"), m.get("flick_gain_lo"), m.get("flick_gain_hi")
    if g and lo is not None and n >= MIN_FLICKS_RULE and (hi < GAIN_OK[0] or lo > GAIN_OK[1]):
        change = max(-MAX_CHANGE, min(MAX_CHANGE, -0.5 * math.log(g)))
        what = "overshoot" if g > 1 else "undershoot"
        recs.append({"kind": "sensitivity", "change_pct": round(100 * change, 1),
                     "confidence": "low, mouse-only",
                     "why": f"Your flicks {what}: median gain {g:.2f} "
                            f"(95% CI {lo:.2f}-{hi:.2f}, {n} flicks). "
                            f"Try {100 * change:+.1f}% sensitivity, then compare next session."})
    gs, gl = m.get("gain_small"), m.get("gain_large")
    if gs and gl and gs > 1.03 and gl < 0.97:
        recs.append({"kind": "technique", "why":
                     "Range effect: you overshoot short flicks and undershoot long ones. That's "
                     "normal human behaviour, so it's a technique point, not a sensitivity "
                     "change: slow the end of short flicks, commit fully on long ones."})
    j = m.get("hold_jitter_deg")
    if j and j > JITTER_LIMIT_DEG and (m.get("corrections_per_flick") or 0) > 1.0:
        recs.append({"kind": "sensitivity", "change_pct": -5.0, "confidence": "low",
                     "why": f"Shaky holds while firing ({j:.2f}° per 50 ms) plus many "
                            "corrections: about -5% sensitivity steadies them."})
    for f in cut_short_findings(m):
        d = f["direction"]
        if f["kind"] == "lopsided":
            why = (f"{f['pct']:.0f}% of your flicks to the {d} are cut short (stop early, then "
                   f"you push on), against {f['other_pct']:.0f}% the other way. That's physical, "
                   f"not sensitivity: check there is room for your arm and mouse on the {d}, "
                   "the cable or pad edge isn't catching, and practise full-length flicks that "
                   "way.")
        else:
            reach = f" (about {f['reach_cm']:.0f} cm on the pad)" if f.get("reach_cm") else ""
            why = (f"Short flicks to the {d} land (gain {f['gain_small']:.2f}) but long ones "
                   f"stop early (gain {f['gain_large']:.2f}){reach}: you run out of reach that "
                   "way. Move the pad or keyboard to free that side, aim more from the "
                   "shoulder, or raise sensitivity a little.")
        recs.append({"kind": "physical", "direction": d, "why": why})
    lr = m.get("gain_lr_diff")
    if lr is not None and abs(lr) > 0.08 and not any(r["kind"] == "physical" for r in recs):
        side = "right" if lr > 0 else "left"
        recs.append({"kind": "technique", "why":
                     f"Flicks to the {side} travel {abs(lr) * 100:.0f}% further than the "
                     "other way. Check mouse grip and arm position; practise that side."})
    pr = m.get("pad_range_p95_cm")
    if pr and pr > 0.8 * pad_width_cm / 2:
        recs.append({"kind": "setup", "why":
                     f"Big sweeps use {pr:.0f} cm of your {pad_width_cm:.0f} cm pad: you're "
                     "probably lifting mid-fight. Raise sensitivity a little or aim more "
                     "from the arm."})
    if g and GAIN_OK[0] - 0.03 <= g <= GAIN_OK[1] + 0.03 and n >= 20 and \
            not any(r["kind"] == "sensitivity" for r in recs) and \
            ((m.get("clean_pct") or 100) < 50 or (m.get("corrections_per_flick") or 0) > 1.0):
        recs.append({"kind": "training", "why":
                     f"Your sensitivity looks right (median gain {g:.2f}) but only "
                     f"{m.get('clean_pct') or 0:.0f}% of flicks land without a correction. "
                     "That's polish, not settings: 10-15 minutes of Aim Lab before playing "
                     "(Gridshot and Sixshot for flicks, Microshot for the final adjustment)."})
    if m.get("gain_first_5min") and m.get("flick_gain") and \
            abs(m["gain_first_5min"] - m["flick_gain"]) > 0.06:
        recs.append({"kind": "technique", "why": "Your first 5 minutes aim differently from "
                     "the rest: a short warm-up before queueing should help."})
    return recs


def look_mask_from_context(context: pl.DataFrame | None, t0_us: int, n_ms: int):
    """Per-ms mask of mouse-look time from the recorder's context samples (forward filled)."""
    if context is None or context.is_empty() or "t_us" not in context.columns:
        return None
    ctx = context.sort("t_us")
    look = (ctx["cursor_hidden"].fill_null(True) | ctx["cursor_clipped"].fill_null(False))
    look = look.to_numpy().astype(bool)
    idx = np.clip((ctx["t_us"].to_numpy().astype(np.int64) - t0_us) // 1000, 0, n_ms)
    mask = np.ones(n_ms, bool)
    for k in range(len(idx)):
        end = idx[k + 1] if k + 1 < len(idx) else n_ms
        mask[idx[k]:end] = look[k]
    return mask
