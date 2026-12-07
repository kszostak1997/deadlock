"""Movement: innate movement uses (dash, air dash, slide, jump, mantle), tech chains
(dash-jump, slide-jump, dash-slide, longest chain), zipline time, rotation speed and path
efficiency, respawn-to-action time.

Uses come from ``ability_ticks`` (see uses.py). If no movement ability could be recognised by
name, a kinematic fallback counts dashes as horizontal speed bursts and jumps as vertical
take-offs, and the report says so.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from .context import UNITS_PER_M, MatchContext, Result
from .uses import Uses

CHAIN_PAIR_S = 0.4      # dash -> jump within this = dash-jump
CHAIN_LINK_S = 0.8      # techs closer than this belong to one chain
ZIP_DIST_M = 1.5
ZIP_MIN_SPEED = 8.0     # m/s; ziplines are faster than running. UNVERIFIED value.
MOVING_SPEED = 1.0      # m/s
STOP_SPEED = 0.5


def analyze(ctx: MatchContext, uses: Uses) -> Result:
    r = Result()
    mv = uses.of("movement").sort("t")
    alive_min = max(0.1, _alive_seconds(ctx) / 60)
    if mv.height == 0:
        mv = _kinematic_uses(ctx)
        if mv.height:
            r.notes.append("Movement abilities weren't named in this replay's catalog; dashes "
                           "and jumps were estimated from your speed and height instead.")
    counts = {k: int((mv["sub"] == k).sum()) for k in
              ("dash", "air_dash", "slide", "jump", "wall_jump", "mantle")}
    r.metrics["dashes_per_min"] = counts["dash"] / alive_min
    r.metrics["air_dashes_per_min"] = counts["air_dash"] / alive_min
    r.metrics["slides_per_min"] = counts["slide"] / alive_min
    r.metrics["jumps_per_min"] = (counts["jump"] + counts["wall_jump"]) / alive_min
    r.metrics["mantles_per_min"] = counts["mantle"] / alive_min

    t = mv["t"].to_numpy()
    sub = mv["sub"].to_list()
    pairs = {"dash_jumps": 0, "slide_jumps": 0, "dash_slides": 0}
    for i in range(1, len(t)):
        if t[i] - t[i - 1] > CHAIN_PAIR_S:
            continue
        a, b = sub[i - 1], sub[i]
        if a in ("dash", "air_dash") and b in ("jump", "wall_jump"):
            pairs["dash_jumps"] += 1
        elif a == "slide" and b in ("jump", "wall_jump"):
            pairs["slide_jumps"] += 1
        elif a in ("dash", "air_dash") and b == "slide":
            pairs["dash_slides"] += 1
    r.metrics.update({k: float(v) for k, v in pairs.items()})
    r.metrics["tech_per_min"] = sum(pairs.values()) / alive_min
    longest, cur = (1 if len(t) else 0), 1
    for i in range(1, len(t)):
        cur = cur + 1 if t[i] - t[i - 1] <= CHAIN_LINK_S else 1
        longest = max(longest, cur)
    r.metrics["longest_chain"] = float(longest)
    r.charts["movement_uses"] = {"t": (t / 60).round(3).tolist(), "kind": sub}

    r.merge(_kinematics(ctx))
    return r


def _alive_seconds(ctx: MatchContext) -> float:
    t = ctx.my_t
    if t.size < 2:
        return 0.0
    return float(np.diff(t, append=t[-1])[ctx.alive].sum())


def _speeds(ctx: MatchContext) -> tuple[np.ndarray, np.ndarray]:
    """Horizontal and vertical speed in m/s per tick (0 across deaths/teleports)."""
    p, t = ctx.pos, ctx.my_t
    if t.size < 2:
        return np.zeros(t.size), np.zeros(t.size)
    dt = np.maximum(np.diff(t), 1e-3)
    d = np.diff(p, axis=0) / UNITS_PER_M
    h = np.hypot(d[:, 0], d[:, 1]) / dt
    v = d[:, 2] / dt
    bad = ~(ctx.alive[1:] & ctx.alive[:-1]) | (h > 60)   # respawn teleport, etc.
    h[bad] = 0
    v[bad] = 0
    return np.concatenate([[0], h]), np.concatenate([[0], v])


def _smooth(x: np.ndarray, n: int) -> np.ndarray:
    if n <= 1 or x.size < n:
        return x
    return np.convolve(x, np.ones(n) / n, mode="same")


def _kinematic_uses(ctx: MatchContext) -> pl.DataFrame:
    h, v = _speeds(ctx)
    n = max(1, int(ctx.tick_rate * 0.1))
    hs, vs = _smooth(h, n), _smooth(v, n)
    t = ctx.my_t
    rows = []
    base = np.median(hs[hs > MOVING_SPEED]) if (hs > MOVING_SPEED).any() else 0
    burst = (hs > max(1.6 * base, base + 4)) & (base > 0)
    for i in np.nonzero(burst[1:] & ~burst[:-1])[0] + 1:
        rows.append(("dash", float(t[i])))
    takeoff = vs > 4.0
    for i in np.nonzero(takeoff[1:] & ~takeoff[:-1])[0] + 1:
        rows.append(("jump", float(t[i])))
    rows.sort(key=lambda x: x[1])
    return pl.DataFrame({"ability_id": [0] * len(rows), "kind": ["movement"] * len(rows),
                         "sub": [r[0] for r in rows], "t": [r[1] for r in rows],
                         "cd": [None] * len(rows)},
                        schema={"ability_id": pl.Int64, "kind": pl.Utf8, "sub": pl.Utf8,
                                "t": pl.Float64, "cd": pl.Float64})


def _zip_segments(ctx: MatchContext) -> np.ndarray | None:
    zn = ctx.parsed.frames.get("zipline_nodes")
    if zn is None or zn.is_empty() or not {"node_handle", "x", "y", "z"} <= set(zn.columns):
        return None
    zn = zn.sort("tick").group_by("node_handle").last()
    cols = [zn[c].to_list() for c in ("node_handle", "x", "y", "z")]
    pos = {int(h): (x, y, z) for h, x, y, z in zip(*cols, strict=False)}
    segs = []
    if "connections" in zn.columns:
        for h, conns in zip(zn["node_handle"].to_list(), zn["connections"].to_list(), strict=False):
            for c in conns or []:
                if int(c) in pos:
                    segs.append((*pos[int(h)], *pos[int(c)]))
    return np.array(segs, dtype=float) if segs else None


def _dist_to_segments(p: np.ndarray, segs: np.ndarray) -> np.ndarray:
    """Minimum distance (units) from each point to any segment. Chunked to bound memory."""
    a, b = segs[:, :3], segs[:, 3:]
    ab = b - a
    ab2 = np.maximum((ab ** 2).sum(1), 1e-9)
    out = np.empty(len(p))
    for s in range(0, len(p), 4096):
        q = p[s:s + 4096, None, :]
        u = np.clip(((q - a) * ab).sum(2) / ab2, 0, 1)
        proj = a + u[..., None] * ab
        out[s:s + 4096] = np.sqrt(((q - proj) ** 2).sum(2)).min(1)
    return out


def _kinematics(ctx: MatchContext) -> Result:
    r = Result()
    t = ctx.my_t
    if t.size < 10:
        return r
    h, _ = _speeds(ctx)
    hs = _smooth(h, max(1, int(ctx.tick_rate * 0.25)))
    dt = np.diff(t, append=t[-1])
    alive = ctx.alive
    fighting = ctx.in_fight(t)

    on_zip = np.zeros(t.size, bool)
    segs = _zip_segments(ctx)
    if segs is not None:
        step = max(1, int(ctx.tick_rate / 8))       # 8 Hz is plenty for this
        idx = np.arange(0, t.size, step)
        near = _dist_to_segments(ctx.pos[idx], segs) / UNITS_PER_M <= ZIP_DIST_M
        z = np.zeros(t.size, bool)
        z[idx] = near
        on_zip = _hold(z, step) & (hs >= ZIP_MIN_SPEED) & alive
        alive_s = max(1.0, float(dt[alive].sum()))
        r.metrics["zipline_pct"] = 100 * float(dt[on_zip].sum()) / alive_s
        r.metrics["zipline_trips"] = float(_runs(on_zip, t, min_s=2.0))

    ooc = alive & ~fighting & ~on_zip
    r.metrics["move_speed_ooc"] = float(np.average(hs[ooc], weights=dt[ooc])) \
        if ooc.any() and dt[ooc].sum() > 0 else None

    # Path efficiency between stops (speed < STOP_SPEED for >= 2 s) while out of combat.
    stopped = (hs < STOP_SPEED) & alive
    effs = []
    last_stop_i = None
    walked = 0.0
    step_len = np.concatenate([[0], np.linalg.norm(np.diff(ctx.pos, axis=0), axis=1)])
    step_len[~alive] = 0
    for i in range(1, t.size):
        if stopped[i]:
            if last_stop_i is not None and walked / UNITS_PER_M > 30:
                straight = np.linalg.norm(ctx.pos[i] - ctx.pos[last_stop_i])
                effs.append(min(1.0, straight / max(walked, 1e-6)))
            last_stop_i, walked = i, 0.0
        elif ooc[i]:
            walked += step_len[i] if step_len[i] / UNITS_PER_M < 20 else 0
    r.metrics["path_efficiency"] = 100 * float(np.mean(effs)) if effs else None

    # Respawn -> first souls or hero damage.
    nw = np.nan_to_num(ctx.net_worth)
    fight_t = ctx.hero_fight_t
    waits = []
    for rt in ctx.t(ctx.respawn_ticks):
        i = int(np.searchsorted(t, rt))
        if i >= t.size:
            continue
        gain = np.nonzero(nw[i:] > nw[i])[0]
        t_gain = t[i + gain[0]] if gain.size else np.inf
        nxt = fight_t[np.searchsorted(fight_t, rt):]
        t_fight = nxt[0] if nxt.size else np.inf
        first = min(t_gain, t_fight)
        if np.isfinite(first) and first - rt < 180:
            waits.append(first - rt)
    r.metrics["respawn_to_action_s"] = float(np.mean(waits)) if waits else None
    r.charts["speed"] = {"t": (t[:: max(1, int(ctx.tick_rate))] / 60).round(2).tolist(),
                         "v": hs[:: max(1, int(ctx.tick_rate))].round(2).tolist()}
    step = max(1, int(ctx.tick_rate))
    r.charts["path"] = {"x": ctx.pos[::step, 0].round(0).tolist(),
                        "y": ctx.pos[::step, 1].round(0).tolist(),
                        "t": (t[::step] / 60).round(2).tolist()}
    return r


def _hold(mask: np.ndarray, n: int) -> np.ndarray:
    """Carry a sampled mask forward over the ``n - 1`` unsampled ticks after each sample."""
    out = mask.copy()
    for k in range(1, n):
        out[k:] |= mask[:-k]
    return out


def _runs(mask: np.ndarray, t: np.ndarray, min_s: float) -> int:
    n, start = 0, None
    for i in range(mask.size):
        if mask[i] and start is None:
            start = t[i]
        elif not mask[i] and start is not None:
            n += t[i] - start >= min_s
            start = None
    if start is not None and t[-1] - start >= min_s:
        n += 1
    return n
