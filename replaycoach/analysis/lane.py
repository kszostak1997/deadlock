"""Laning phase (0-10 min) head to head with the lane opponent(s): who won the lane.

nw_lead_10 / lh_lead_10: me minus the average lane opponent at 10:00.
lane_damage_share: hero damage I dealt to lane opponents ÷ (dealt + taken from them).
lane_deaths: my deaths before 10:00.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from .context import LANE_END_S, MatchContext, Result


def lane_opponents(ctx: MatchContext) -> pl.DataFrame:
    players = ctx.parsed.frames.get("players")
    if players is None or ctx.team is None or ctx.lane is None or \
            "start_lane" not in players.columns:
        return pl.DataFrame()
    return players.filter((pl.col("team_num") != ctx.team) & (pl.col("start_lane") == ctx.lane))


def analyze(ctx: MatchContext) -> Result:
    r = Result()
    m = r.metrics
    lane_s = min(LANE_END_S, ctx.duration_s)
    m["lane_deaths"] = float((ctx.t(ctx.death_ticks) < lane_s).sum())
    opp = lane_opponents(ctx)
    if opp.is_empty() or lane_s < 5 * 60:
        return r
    end_tick = ctx.start_tick + lane_s * ctx.tick_rate
    ids = [int(s) for s in opp["steam_id"].to_list()]
    o = ctx.others.filter(pl.col("steam_id").is_in(ids) & (pl.col("tick") <= end_tick))
    for col, key in (("gold_net_worth", "nw_lead_10"), ("last_hits", "lh_lead_10")):
        mine = ctx.value_at(col, lane_s)
        if mine is None or col not in o.columns or o.is_empty():
            m[key] = None
            continue
        theirs = o.sort("tick").group_by("steam_id").agg(pl.col(col).drop_nulls().last())
        vals = [v for v in theirs[col].to_list() if v is not None]
        m[key] = float(mine - np.mean(vals)) if vals else None

    dmg = ctx.parsed.frames.get("damage")
    opp_heroes = [int(h) for h in opp["hero_id"].to_list()] if "hero_id" in opp.columns else []
    if dmg is not None and not dmg.is_empty() and opp_heroes and ctx.hero_id is not None and \
            {"attacker_hero_id", "victim_hero_id", "damage", "tick"} <= set(dmg.columns):
        d = dmg.filter(pl.col("tick") <= end_tick)
        dealt = d.filter((pl.col("attacker_hero_id") == ctx.hero_id)
                         & pl.col("victim_hero_id").is_in(opp_heroes))["damage"].sum()
        taken = d.filter((pl.col("victim_hero_id") == ctx.hero_id)
                         & pl.col("attacker_hero_id").is_in(opp_heroes))["damage"].sum()
        tot = float(dealt or 0) + float(taken or 0)
        m["lane_damage_share"] = 100 * float(dealt or 0) / tot if tot > 0 else None
        m["lane_hero_damage_per_min"] = float(dealt or 0) / (lane_s / 60)
    r.charts["lane"] = {"opponents": [int(h) for h in opp_heroes]}
    return r
