"""Economy and farming: souls/min by phase, net worth checkpoints, last hits, denies (yours and
against you), soul sources, farming uptime and idle time, jungle route, unspent souls."""

from __future__ import annotations

import numpy as np
import polars as pl

from .context import LANE_END_S, PHASES, UNITS_PER_M, MatchContext, Result, resample_series

INCOME_WINDOW_S = 5.0
IDLE_GAP_S = 20.0
NEAR_M = 15.0          # a neutral/trooper died "near me"
CAMP_GAP_S = 12.0      # neutral deaths closer than this in time and space are one camp
CAMP_RADIUS_M = 20.0
SHOP_BANK_SOULS = 3000
TELEPORT_M = 15.0      # a jump this big in one tick is a respawn/teleport, not walking
WAVE_GAP_S = 8.0       # enemy trooper deaths closer than this (and near me) are one wave

SOURCE_GROUPS = {   # keyword in boon's gold source name -> group (first match wins)
    "jungle": ("neutral",),
    "lane": ("lane", "trooper", "creep"),
    "heroes": ("player", "hero", "assist", "kill"),
    "objectives": ("boss", "objective", "team_bonus", "walker", "guardian", "shrine",
                   "patron", "barrack"),
}


def analyze(ctx: MatchContext) -> Result:
    r = Result()
    t, nw, alive = ctx.my_t, ctx.net_worth, ctx.alive
    m = r.metrics
    m["souls_per_min"] = _last(nw) / ctx.minutes if _last(nw) is not None else None
    for phase, (a, b) in PHASES.items():
        b = min(b, ctx.duration_s)
        if b - a < 60:
            m[f"souls_per_min_{phase}"] = None
            continue
        va, vb = ctx.value_at("gold_net_worth", a), ctx.value_at("gold_net_worth", b)
        if va is None or vb is None:
            va, vb = _at(t, nw, a), _at(t, nw, b)
        m[f"souls_per_min_{phase}"] = (vb - va) / ((b - a) / 60) if None not in (va, vb) else None
    for minute in (10, 20, 30):
        m[f"nw_{minute}"] = _at(t, nw, minute * 60) if ctx.duration_s >= minute * 60 else None

    m["last_hits"] = _last(ctx.col("last_hits"))
    m["denies"] = _last(ctx.col("denies"))
    lane_s = min(LANE_END_S, ctx.duration_s)
    lh10, dn10 = ctx.value_at("last_hits", lane_s), ctx.value_at("denies", lane_s)
    m["last_hits_per_min_lane"] = lh10 / (lane_s / 60) if lh10 is not None else None
    m["denies_per_min_lane"] = dn10 / (lane_s / 60) if dn10 is not None else None
    m["denied_against"] = _denied_against(ctx, lane_s)
    m["lane_trooper_share"] = _lane_share(ctx, lh10, lane_s)

    # Farming uptime and idle time, from net worth increments while alive.
    inc_t = _income_times(t, nw)
    near_income = _near(t, inc_t, INCOME_WINDOW_S)
    fighting = ctx.in_fight(t)
    alive_n = max(1, int(alive.sum()))
    m["farm_uptime"] = 100 * float((near_income & alive).sum()) / alive_n
    m["idle_min"] = _idle_seconds(t, alive & ~near_income & ~fighting) / 60

    # Unspent souls.
    souls = ctx.col("souls")
    if not np.all(np.isnan(souls)):
        m["avg_unspent"] = float(np.nanmean(souls[alive])) if alive.any() else None
        held = [souls[max(i - 1, 0)] for i in _indices(ctx, ctx.death_ticks)]
        m["souls_lost_on_death"] = float(np.nanmean(held)) if held else 0.0
        shop = ctx.col("in_item_shop", 0) > 0
        dt = np.diff(t, append=t[-1]) if t.size else t
        m["shop_bank_s"] = float(dt[shop & (souls >= SHOP_BANK_SOULS) & alive].sum())

    # Farming while alive, and souls per distance travelled (route efficiency).
    if t.size > 1:
        d_nw = np.diff(_ffill(nw))
        gained = float(d_nw[(d_nw > 0) & alive[1:]].sum())
        alive_min = float(np.diff(t)[alive[1:]].sum()) / 60
        m["souls_per_min_alive"] = gained / alive_min if alive_min > 1 else None
        step = np.hypot(np.diff(ctx.pos[:, 0]), np.diff(ctx.pos[:, 1])) / UNITS_PER_M
        ok = alive[1:] & alive[:-1] & np.isfinite(step) & (step < TELEPORT_M)
        dist_100m = float(step[ok].sum()) / 100
        m["souls_per_100m"] = gained / dist_100m if dist_100m > 5 else None

    r.merge(_sources(ctx))
    jungle = _jungle(ctx)
    r.merge(jungle)
    r.merge(_waves_and_route(ctx, jungle.charts.get("camps")))
    r.charts["net_worth"] = resample_series(t, nw)
    if "souls" in ctx.me.columns:
        r.charts["unspent"] = resample_series(t, souls)
    return r


# ---- helpers ---------------------------------------------------------------------------------
def _last(a: np.ndarray) -> float | None:
    a = a[~np.isnan(a)]
    return float(a[-1]) if a.size else None


def _at(t: np.ndarray, v: np.ndarray, at_s: float) -> float | None:
    i = int(np.searchsorted(t, at_s, side="right")) - 1
    if i < 0:
        return 0.0
    w = v[: i + 1]
    w = w[~np.isnan(w)]
    return float(w[-1]) if w.size else None


def _income_times(t: np.ndarray, nw: np.ndarray) -> np.ndarray:
    if t.size < 2:
        return np.array([])
    filled = _ffill(nw)
    d = np.diff(filled)
    return t[1:][d > 0]


def _ffill(a: np.ndarray) -> np.ndarray:
    a = a.copy()
    mask = np.isnan(a)
    if mask.all():
        return np.zeros_like(a)
    idx = np.where(~mask, np.arange(a.size), 0)
    np.maximum.accumulate(idx, out=idx)
    a = a[idx]
    a[np.isnan(a)] = 0
    return a


def _near(t: np.ndarray, events: np.ndarray, w: float) -> np.ndarray:
    if events.size == 0:
        return np.zeros(t.shape, bool)
    events = np.sort(events)
    i = np.searchsorted(events, t)
    prev = np.where(i > 0, events[np.maximum(i - 1, 0)], -1e9)
    nxt = np.where(i < events.size, events[np.minimum(i, events.size - 1)], 1e9)
    return (t - prev <= w) | (nxt - t <= w)


def _idle_seconds(t: np.ndarray, idle: np.ndarray) -> float:
    """Sum of idle runs longer than IDLE_GAP_S."""
    total, start = 0.0, None
    for i in range(t.size):
        if idle[i] and start is None:
            start = t[i]
        elif not idle[i] and start is not None:
            if t[i] - start >= IDLE_GAP_S:
                total += t[i] - start
            start = None
    if start is not None and t.size and t[-1] - start >= IDLE_GAP_S:
        total += t[-1] - start
    return total


def _indices(ctx: MatchContext, ticks: np.ndarray) -> list[int]:
    all_ticks = ctx.me["tick"].to_numpy()
    return [int(np.searchsorted(all_ticks, tk)) for tk in ticks]


def _lane_opponents(ctx: MatchContext) -> list[int]:
    players = ctx.parsed.frames.get("players")
    if players is None or ctx.team is None or "start_lane" not in players.columns:
        return []
    opp = players.filter((pl.col("team_num") != ctx.team) & (pl.col("start_lane") == ctx.lane))
    return [int(s) for s in opp["steam_id"].to_list()]


def _denied_against(ctx: MatchContext, lane_s: float) -> float | None:
    opp = _lane_opponents(ctx)
    if not opp or "denies" not in ctx.others.columns:
        return None
    end_tick = ctx.start_tick + lane_s * ctx.tick_rate
    d = (ctx.others.filter(pl.col("steam_id").is_in(opp) & (pl.col("tick") <= end_tick))
         .group_by("steam_id").agg(pl.col("denies").max()))
    return float(d["denies"].sum()) if d.height else None


def _lane_share(ctx: MatchContext, lh10: float | None, lane_s: float) -> float | None:
    td = ctx.parsed.frames.get("trooper_deaths")
    if lh10 is None or td is None or td.is_empty() or ctx.team is None:
        return None
    end_tick = ctx.start_tick + lane_s * ctx.tick_rate
    enemy = td.filter((pl.col("team_num") != ctx.team) & (pl.col("tick") <= end_tick))
    if enemy.is_empty():
        return None
    near = _count_near_me(ctx, enemy, NEAR_M)
    return min(100.0, 100 * lh10 / near) if near else None


def _count_near_me(ctx: MatchContext, ev: pl.DataFrame, radius_m: float) -> int:
    """Events (tick, x, y, z) within radius of where I was at that tick, while alive."""
    ticks = ctx.me["tick"].to_numpy()
    idx = np.clip(np.searchsorted(ticks, ev["tick"].to_numpy()), 0, ticks.size - 1)
    me = ctx.pos[idx]
    ep = np.column_stack([ev["x"].to_numpy(), ev["y"].to_numpy(), ev["z"].to_numpy()])
    dist = np.linalg.norm(me - ep, axis=1) / UNITS_PER_M
    return int(((dist <= radius_m) & ctx.alive[idx]).sum())


def _sources(ctx: MatchContext) -> Result:
    r = Result()
    gs = ctx.parsed.frames.get("gold_sources")
    if gs is None or gs.is_empty() or "steam_id" not in gs.columns:
        return r
    mine = gs.filter(pl.col("steam_id") == ctx.steam_id)
    if mine.is_empty():
        return r
    # Snapshots are cumulative per source: take each source's last snapshot.
    last = mine.sort("snapshot_time_s").group_by("source_name").last()
    totals = {"lane": 0.0, "jungle": 0.0, "heroes": 0.0, "objectives": 0.0, "other": 0.0}
    for name, gold in zip(last["source_name"].to_list(), last["gold"].to_list(), strict=False):
        group = "other"
        low = (name or "").lower()
        for g, keys in SOURCE_GROUPS.items():
            if any(k in low for k in keys):
                group = g
                break
        totals[group] += float(gold or 0)
    total = sum(totals.values())
    if total <= 0:
        return r
    for g, v in totals.items():
        r.metrics[f"share_{g}"] = 100 * v / total
    r.charts["soul_sources"] = {"labels": list(totals),
                                "values": [round(v) for v in totals.values()]}
    return r


def _jungle(ctx: MatchContext) -> Result:
    """Camp clears = clusters of neutral deaths near me; the route is their order."""
    r = Result()
    nd = ctx.parsed.frames.get("neutral_deaths")
    if nd is None or nd.is_empty() or not {"tick", "x", "y", "z"} <= set(nd.columns):
        return r
    nd = nd.sort("tick")
    ticks = ctx.me["tick"].to_numpy()
    idx = np.clip(np.searchsorted(ticks, nd["tick"].to_numpy()), 0, ticks.size - 1)
    ep = np.column_stack([nd["x"].to_numpy(), nd["y"].to_numpy(), nd["z"].to_numpy()])
    dist = np.linalg.norm(ctx.pos[idx] - ep, axis=1) / UNITS_PER_M
    mine = (dist <= NEAR_M) & ctx.alive[idx]
    et = ctx.t(nd["tick"].to_numpy())[mine]
    ep = ep[mine]
    camps: list[dict] = []
    for ti, p in zip(et, ep, strict=False):
        if camps and ti - camps[-1]["t_end"] <= CAMP_GAP_S and \
                np.linalg.norm(p - camps[-1]["pos"]) / UNITS_PER_M <= CAMP_RADIUS_M:
            camps[-1]["t_end"] = ti
            camps[-1]["n"] += 1
        else:
            camps.append({"t": ti, "t_end": ti, "pos": p, "n": 1})
    after = [c for c in camps if c["t"] >= LANE_END_S]
    mid_minutes = max(0.0, ctx.duration_s - LANE_END_S) / 60
    r.metrics["camps_per_min"] = len(after) / mid_minutes if mid_minutes >= 2 else None
    gaps = [b["t"] - a["t_end"] for a, b in zip(camps, camps[1:], strict=False)
            if 0 < b["t"] - a["t_end"] < 60]
    r.metrics["camp_transit_s"] = float(np.mean(gaps)) if gaps else None
    r.charts["camps"] = {"t": [round(c["t"] / 60, 2) for c in camps],
                         "x": [float(c["pos"][0]) for c in camps],
                         "y": [float(c["pos"][1]) for c in camps],
                         "n": [c["n"] for c in camps]}
    return r


def _waves_and_route(ctx: MatchContext, camps: dict | None) -> Result:
    """Waves cleared after laning (enemy trooper deaths near me, clustered in time) and the
    farming route: camps and waves in the order I took them."""
    r = Result()
    td = ctx.parsed.frames.get("trooper_deaths")
    waves: list[dict] = []
    if td is not None and not td.is_empty() and ctx.team is not None and \
            {"tick", "x", "y", "z", "team_num"} <= set(td.columns):
        enemy = td.filter(pl.col("team_num") != ctx.team).sort("tick")
        ticks = ctx.me["tick"].to_numpy()
        idx = np.clip(np.searchsorted(ticks, enemy["tick"].to_numpy()), 0, ticks.size - 1)
        ep = np.column_stack([enemy["x"].to_numpy(), enemy["y"].to_numpy(),
                              enemy["z"].to_numpy()])
        near = (np.linalg.norm(ctx.pos[idx] - ep, axis=1) / UNITS_PER_M <= NEAR_M) & \
            ctx.alive[idx]
        for ti, p in zip(ctx.t(enemy["tick"].to_numpy())[near], ep[near], strict=False):
            if waves and ti - waves[-1]["t_end"] <= WAVE_GAP_S:
                waves[-1]["t_end"] = ti
                waves[-1]["n"] += 1
            else:
                waves.append({"t": ti, "t_end": ti, "x": float(p[0]), "y": float(p[1]), "n": 1})
    after = [w for w in waves if w["t"] >= LANE_END_S and w["n"] >= 2]
    mid_minutes = max(0.0, ctx.duration_s - LANE_END_S) / 60
    if mid_minutes >= 2:
        r.metrics["waves_per_min"] = len(after) / mid_minutes if td is not None else None
        n_camps = sum(1 for t in (camps or {}).get("t", []) if t * 60 >= LANE_END_S)
        r.metrics["farm_stops_per_min"] = (len(after) + n_camps) / mid_minutes
    stops = [{"t": round(w["t"] / 60, 2), "kind": "wave", "x": w["x"], "y": w["y"],
              "n": w["n"]} for w in after]
    if camps:
        stops += [{"t": t, "kind": "camp", "x": x, "y": y, "n": n} for t, x, y, n in
                  zip(camps["t"], camps["x"], camps["y"], camps["n"], strict=False)
                  if t * 60 >= LANE_END_S]
    stops.sort(key=lambda s: s["t"])
    r.charts["route"] = {"stops": stops}
    return r
