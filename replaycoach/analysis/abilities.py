"""Abilities: casts per 10 min, cooldown efficiency, ultimate usage, deaths with ultimate ready,
skill order."""

from __future__ import annotations

import numpy as np
import polars as pl

from .context import MatchContext, Result
from .uses import Uses, cooldown_efficiency


def analyze(ctx: MatchContext, uses: Uses) -> Result:
    r = Result()
    ab = uses.of("ability")
    if ab.height:
        r.metrics["ability_casts_per_10"] = 10 * ab.height / ctx.minutes
        owned = {int(a): (uses.owned_from.get(int(a), 0.0), ctx.duration_s)
                 for a in ab["ability_id"].unique().to_list()}
        eff, per = cooldown_efficiency(ctx, ab, owned)
        r.metrics["ability_cd_eff"] = eff
        r.charts["abilities"] = {"rows": per}
    else:
        r.notes.append("Ability casts could not be read from this replay.")
    r.merge(_ultimate(ctx))
    r.merge(_skill_order(ctx))
    return r


def _ultimate(ctx: MatchContext) -> Result:
    """From player_ticks: ultimate_cooldown_start moving forward = a cast."""
    r = Result()
    if "ultimate_cooldown_start" not in ctx.me.columns:
        return r
    cs = ctx.col("ultimate_cooldown_start")
    ce = ctx.col("ultimate_cooldown_end")
    trained = ctx.col("has_ultimate_trained", 1) > 0
    t = ctx.my_t
    prev = np.concatenate([[np.nan], cs[:-1]])
    cast = (cs > 0) & ((np.isnan(prev)) | (cs > prev + 0.05)) & ~np.isnan(cs)
    cast[0] = False
    r.metrics["ult_casts"] = float(cast.sum())
    now_game = ctx.me["tick"].to_numpy() / ctx.tick_rate + ctx.game_time_offset
    ready = trained & ctx.alive & ((np.isnan(ce)) | (now_game >= np.nan_to_num(ce)))
    # Average length of "ready but unused" stretches.
    stretches, start = [], None
    for i in range(t.size):
        if ready[i] and start is None:
            start = t[i]
        elif not ready[i] and start is not None:
            stretches.append(t[i] - start)
            start = None
    r.metrics["ult_ready_unused_s"] = float(np.mean(stretches)) if stretches else None
    ticks = ctx.me["tick"].to_numpy()
    idx = [max(0, int(np.searchsorted(ticks, d)) - 1) for d in ctx.death_ticks]
    r.metrics["died_with_ult_ready"] = float(sum(bool(ready[i]) for i in idx))
    return r


def _skill_order(ctx: MatchContext) -> Result:
    r = Result()
    au = ctx.parsed.frames.get("ability_upgrades")
    if au is None or au.is_empty() or ctx.hero_id is None:
        return r
    mine = au.filter(pl.col("hero_id") == ctx.hero_id).sort("tick")
    r.charts["skill_order"] = {"steps": [
        {"t": round(float(ctx.t(tk)) / 60, 2), "id": int(a),
         "name": ctx.ability_name(int(a)) or str(a), "tier": int(tr) if tr is not None else None}
        for tk, a, tr in zip(mine["tick"].to_list(), mine["ability_id"].to_list(),
                             mine["tier"].to_list() if "tier" in mine.columns
                             else [None] * mine.height, strict=False)]}
    return r
