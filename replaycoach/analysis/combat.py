"""Combat and survival: K/D/A, deaths per 10, hero and objective damage, kill participation,
time dead, isolated deaths, teamfight presence, death map."""

from __future__ import annotations

import numpy as np
import polars as pl

from .context import UNITS_PER_M, MatchContext, Result

ISOLATED_M = 25.0


def analyze(ctx: MatchContext) -> Result:
    r = Result()
    m = r.metrics
    for k in ("kills", "deaths", "assists"):
        v = ctx.col(k)
        v = v[~np.isnan(v)]
        m[k] = float(v[-1]) if v.size else None
    if m.get("deaths") is None:
        m["deaths"] = float(len(ctx.death_ticks))
    m["deaths_per_10"] = 10 * m["deaths"] / ctx.minutes
    for col, key in (("hero_damage", "hero_damage_per_min"),
                     ("objective_damage", "objective_damage_per_min")):
        v = ctx.col(col)
        v = v[~np.isnan(v)]
        m[key] = float(v[-1]) / ctx.minutes if v.size else None

    t = ctx.my_t
    dt = np.diff(t, append=t[-1]) if t.size else t
    m["time_dead_pct"] = 100 * float(dt[~ctx.alive].sum()) / ctx.duration_s

    m["kill_participation"] = _kill_participation(ctx, m.get("kills"), m.get("assists"))
    deaths = _deaths(ctx)
    m["isolated_deaths"] = float(sum(d["isolated"] for d in deaths)) if deaths else 0.0
    m["deaths_outnumbered"] = float(sum(d["outnumbered"] for d in deaths)) if deaths else 0.0
    r.charts["deaths"] = {"rows": deaths}
    m["teamfight_presence"] = _teamfights(ctx)
    return r


def _team_ids(ctx: MatchContext, team: int | None) -> list[int]:
    players = ctx.parsed.frames.get("players")
    if players is None or team is None:
        return []
    return [int(s) for s in players.filter(pl.col("team_num") == team)["steam_id"].to_list()]


def _enemy_team(ctx: MatchContext) -> int | None:
    players = ctx.parsed.frames.get("players")
    if players is None or ctx.team is None:
        return None
    teams = [int(t) for t in players["team_num"].unique().to_list() if t is not None]
    other = [t for t in teams if t != ctx.team]
    return other[0] if other else None


def _team_heroes(ctx: MatchContext, team: int | None) -> set[int]:
    players = ctx.parsed.frames.get("players")
    if players is None or team is None or "hero_id" not in players.columns:
        return set()
    return set(int(h) for h in players.filter(pl.col("team_num") == team)["hero_id"].to_list())


def _kill_participation(ctx: MatchContext, kills, assists) -> float | None:
    kf = ctx.parsed.frames.get("kills")
    allies = _team_heroes(ctx, ctx.team)
    if kf is None or kf.is_empty() or not allies or kills is None:
        return None
    team_kills = kf.filter(pl.col("attacker_hero_id").is_in(list(allies))).height
    return min(100.0, 100 * (kills + (assists or 0)) / team_kills) if team_kills else None


def _near_count(frame: pl.DataFrame | None, dtick: int, p: np.ndarray) -> int | None:
    """Living players of ``frame`` within ISOLATED_M of ``p`` at the death tick."""
    if frame is None or frame.height == 0:
        return None
    near = frame.filter((pl.col("tick") >= dtick - 2) & (pl.col("tick") <= dtick))
    if "is_alive" in near.columns:
        near = near.filter(pl.col("is_alive"))
    if near.height == 0:
        return 0
    near = near.group_by("steam_id").agg(pl.col("x").last(), pl.col("y").last())
    d = np.hypot(near["x"].to_numpy() - p[0], near["y"].to_numpy() - p[1]) / UNITS_PER_M
    return int((d <= ISOLATED_M).sum())


def _deaths(ctx: MatchContext) -> list[dict]:
    allies = [s for s in _team_ids(ctx, ctx.team) if s != ctx.steam_id]
    others = ctx.others.filter(pl.col("steam_id").is_in(allies)) if allies else None
    enemy_ids = [s for s in _team_ids(ctx, _enemy_team(ctx)) if s != ctx.steam_id]
    enemies = ctx.others.filter(pl.col("steam_id").is_in(enemy_ids)) if enemy_ids else None
    rows = []
    ticks = ctx.me["tick"].to_numpy()
    for dtick in ctx.death_ticks:
        i = max(0, int(np.searchsorted(ticks, dtick)) - 1)
        p = ctx.pos[i]
        isolated = None
        if others is not None and others.height:
            near = others.filter((pl.col("tick") >= dtick - 2) & (pl.col("tick") <= dtick))
            if "is_alive" in near.columns:
                near = near.filter(pl.col("is_alive"))
            if near.height:
                d = np.hypot(near["x"].to_numpy() - p[0], near["y"].to_numpy() - p[1]) / UNITS_PER_M
                isolated = bool(d.min() > ISOLATED_M)
            else:
                isolated = True
        n_enemies = _near_count(enemies, int(dtick), p)
        n_allies = _near_count(others, int(dtick), p)
        outnumbered = n_enemies is not None and n_enemies > (n_allies or 0) + 1
        rows.append({"t": round(float(ctx.t(dtick)) / 60, 2), "x": float(p[0]),
                     "y": float(p[1]), "isolated": bool(isolated), "enemies_near": n_enemies,
                     "allies_near": n_allies, "outnumbered": bool(outnumbered)})
    return rows


def _teamfights(ctx: MatchContext) -> float | None:
    tf = ctx.parsed.frames.get("teamfights")
    if tf is None or tf.is_empty() or "participants" not in tf.columns:
        return None
    n = in_ = 0
    for parts in tf["participants"].to_list():
        n += 1
        vals = set(int(x) for x in (parts or []))
        in_ += ctx.hero_id in vals or ctx.steam_id in vals
    return 100 * in_ / n if n else None
