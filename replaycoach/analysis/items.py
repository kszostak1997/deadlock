"""Items: purchase timings, sells, active item usage, cooldown efficiency and deaths with an
active item ready. Tiers and names come from the items catalog (deadlock-api assets) when it
is available; activations come from ``ability_ticks``."""

from __future__ import annotations

import numpy as np
import polars as pl

from .context import MatchContext, Result
from .uses import Uses, bought_items, cooldown_efficiency, ready_at

SOLD_WORDS = ("sell", "sold", "remove", "refund")


def analyze(ctx: MatchContext, uses: Uses) -> Result:
    r = Result()
    ip = bought_items(ctx)
    if ip.is_empty():
        r.notes.append("No item purchase data in this replay.")
        return r
    change = ip["change"].cast(pl.Utf8).str.to_lowercase() if "change" in ip.columns else \
        pl.Series([""] * ip.height)
    sold_mask = np.array([any(w in (c or "") for w in SOLD_WORDS) for c in change.to_list()])
    t = ctx.t(ip["tick"].to_numpy())
    ids = [int(x) for x in ip["ability_id"].to_list()]
    r.metrics["items_bought"] = float((~sold_mask).sum())
    r.metrics["items_sold"] = float(sold_mask.sum())

    timeline = []
    first_tier: dict[int, float] = {}
    owned: dict[int, tuple[float, float]] = {}
    for ti, aid, sold in zip(t, ids, sold_mask, strict=False):
        info = ctx.item_info(aid)
        tier = info.get("tier")
        if sold:
            if aid in owned:
                owned[aid] = (owned[aid][0], float(ti))
        else:
            owned[aid] = (float(ti), ctx.duration_s)
            if tier and tier not in first_tier:
                first_tier[int(tier)] = float(ti)
        timeline.append({"t": round(float(ti) / 60, 2), "id": aid, "sold": bool(sold),
                         "name": info.get("name") or ctx.ability_name(aid) or str(aid),
                         "tier": tier, "cost": info.get("cost")})
    r.metrics["first_t3_min"] = first_tier[3] / 60 if 3 in first_tier else None
    r.metrics["first_t4_min"] = first_tier[4] / 60 if 4 in first_tier else None
    r.charts["items"] = {"timeline": timeline}

    # Active items = bought items that were ever put on cooldown (or flagged active).
    item_uses = uses.of("item")
    used_ids = set(int(x) for x in item_uses["ability_id"].to_list())
    active_ids = {a for a in owned if a in used_ids or ctx.item_info(a).get("is_active")}
    r.metrics["active_items_owned"] = float(len(active_ids))
    if not active_ids:
        return r
    act = item_uses.filter(pl.col("ability_id").is_in(list(active_ids)))
    owned_minutes = sum(max(0.0, owned[a][1] - owned[a][0]) for a in active_ids) / 60
    r.metrics["active_uses_per_10"] = (10 * act.height / owned_minutes
                                       if owned_minutes >= 1 else None)
    eff, per = cooldown_efficiency(ctx, act, {a: owned[a] for a in active_ids})
    r.metrics["active_cd_eff"] = eff
    for p in per:
        info = ctx.item_info(p["ability_id"])
        p["name"] = info.get("name") or p["name"] or str(p["ability_id"])
    r.charts["active_items"] = {"rows": per}

    deaths_ready = 0
    for dt_ in ctx.t(ctx.death_ticks):
        for a in active_ids:
            u = act.filter(pl.col("ability_id") == a)
            if owned[a][0] <= dt_ <= owned[a][1] and ready_at(
                    u["t"].to_numpy(), u["cd"].to_list(), owned[a][0], float(dt_) - 0.5):
                deaths_ready += 1
                break
    r.metrics["died_with_active_ready"] = float(deaths_ready)
    return r
