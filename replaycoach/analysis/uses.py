"""Turn boon's ``ability_ticks`` (change-only cooldown/charge rows for every ability entity a
player owns, items and innate movement included) into a table of *uses*.

A use is a row where a new cooldown started (``cooldown_start`` moved forward) or a charge was
spent (``remaining_charges`` went down).

Each ability id is classified by its catalog name (boon's ``ability_names()``):
- ``item``: name starts with ``upgrade_`` (Deadlock's internal item prefix) or the id was
  bought in the shop.
- ``movement``: dash / air dash / slide / jump / mantle / wall jump (``MOVEMENT_KEYS``).
- ``ignore``: melee, weapon, reload, ping, sprint and similar non-decisions.
- ``ability``: everything else the hero casts (signature abilities).
UNVERIFIED: the exact internal names; ``classify`` is the single place to adjust them.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

from .context import MatchContext

MOVEMENT_KEYS = [  # order matters: first match wins
    ("air_dash", ("air_dash", "airdash", "dash_air")),
    ("dash", ("dash",)),
    ("slide", ("slide",)),
    ("wall_jump", ("wall_jump", "walljump")),
    ("mantle", ("mantle", "climb", "vault")),
    ("jump", ("jump",)),
]
IGNORE_KEYS = ("melee", "weapon", "primary", "reload", "ping", "interact", "sprint", "parry",
               "zipline", "zip_line", "rope", "spectat", "teleport_home", "use")


@dataclass
class Uses:
    table: pl.DataFrame          # ability_id, kind, sub, t (match s), cd (cooldown s or null)
    owned_from: dict[int, float]  # ability_id -> match second it became usable

    def of(self, kind: str) -> pl.DataFrame:
        return self.table.filter(pl.col("kind") == kind)


def classify(name: str, ability_id: int, bought: set[int]) -> tuple[str, str]:
    n = (name or "").lower()
    if ability_id in bought or n.startswith("upgrade_"):
        return "item", n
    for sub, keys in MOVEMENT_KEYS:
        if any(k in n for k in keys):
            return "movement", sub
    if any(k in n for k in IGNORE_KEYS):
        return "ignore", n
    if not n:
        return "unknown", ""
    return "ability", n


def bought_items(ctx: MatchContext) -> pl.DataFrame:
    ip = ctx.parsed.frames.get("item_purchases")
    if ip is None or ip.is_empty():
        return pl.DataFrame(schema={"tick": pl.Int64, "ability_id": pl.Int64, "change": pl.Utf8})
    who = (pl.col("steam_id") == ctx.steam_id) if "steam_id" in ip.columns else \
        (pl.col("hero_id") == ctx.hero_id)
    return ip.filter(who).sort("tick")


def find_uses(ctx: MatchContext) -> Uses:
    at = ctx.parsed.frames.get("ability_ticks")
    empty = pl.DataFrame(schema={"ability_id": pl.Int64, "kind": pl.Utf8, "sub": pl.Utf8,
                                 "t": pl.Float64, "cd": pl.Float64})
    if at is None or at.is_empty() or ctx.hero_id is None:
        return Uses(empty, {})
    mine = at.filter(pl.col("hero_id") == ctx.hero_id).sort("tick")
    bought = set(int(x) for x in bought_items(ctx)["ability_id"].to_list())
    rows: list[tuple] = []
    owned_from: dict[int, float] = {}
    for (aid,), g in mine.group_by(["ability_id"], maintain_order=True):
        aid = int(aid)
        kind, sub = classify(ctx.ability_name(aid), aid, bought)
        t = ctx.t(g["tick"].to_numpy())
        owned_from[aid] = float(t[0])
        cs = _arr(g, "cooldown_start")
        ce = _arr(g, "cooldown_end")
        ch = _arr(g, "remaining_charges")
        prev_cs, prev_ch = np.nan, np.nan
        for i in range(len(t)):
            new_cd = (not np.isnan(cs[i]) and cs[i] > 0
                      and (np.isnan(prev_cs) or cs[i] > prev_cs + 0.05))
            spent = not np.isnan(ch[i]) and not np.isnan(prev_ch) and ch[i] < prev_ch
            if (new_cd and i > 0) or spent or (new_cd and i == 0 and t[i] > 1):
                cd = ce[i] - cs[i] if new_cd and not np.isnan(ce[i]) else np.nan
                rows.append((aid, kind, sub, float(t[i]),
                             None if np.isnan(cd) or cd <= 0 else float(cd)))
            if not np.isnan(cs[i]):
                prev_cs = cs[i]
            if not np.isnan(ch[i]):
                prev_ch = ch[i]
    if not rows:
        return Uses(empty, owned_from)
    return Uses(pl.DataFrame(rows, schema=empty.schema, orient="row"), owned_from)


def _arr(df: pl.DataFrame, col: str) -> np.ndarray:
    if col not in df.columns:
        return np.full(df.height, np.nan)
    return df[col].cast(pl.Float64).fill_null(np.nan).to_numpy()


def alive_seconds_between(ctx: MatchContext, a: float, b: float) -> float:
    t = ctx.my_t
    if t.size < 2 or b <= a:
        return 0.0
    dt = np.diff(t, append=t[-1])
    sel = (t >= a) & (t < b) & ctx.alive
    return float(dt[sel].sum())


def cooldown_efficiency(ctx: MatchContext, uses: pl.DataFrame, owned: dict[int, tuple[float, float]]
                        ) -> tuple[float | None, list[dict]]:
    """Uses ÷ (alive owned time ÷ cooldown + 1) per ability, and the time-weighted total."""
    per: list[dict] = []
    num = den = 0.0
    for aid, (a, b) in owned.items():
        u = uses.filter(pl.col("ability_id") == aid)
        cds = [c for c in u["cd"].to_list() if c]
        if not cds:
            continue
        cd = float(np.median(cds))
        possible = alive_seconds_between(ctx, a, b) / cd + 1
        n = u.height
        per.append({"ability_id": aid, "name": ctx.ability_name(aid), "uses": n,
                    "cooldown_s": round(cd, 1), "efficiency": round(100 * min(1, n / possible))})
        num += min(n, possible)
        den += possible
    return (100 * num / den if den else None), per


def ready_at(uses_t: np.ndarray, cds: list[float | None], owned_from: float, t_s: float
             ) -> bool:
    """Was the ability ready (owned, off cooldown) at match second ``t_s``?"""
    if t_s < owned_from:
        return False
    before = [(u, c) for u, c in zip(uses_t, cds, strict=False) if u <= t_s]
    if not before:
        return True
    u, c = before[-1]
    if c is None:
        known = [x for x in cds if x]
        c = float(np.median(known)) if known else 0.0
    return t_s >= u + c
