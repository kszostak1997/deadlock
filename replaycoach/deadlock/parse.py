"""boon demo -> one Parquet file per dataset, plus meta.json and names.json.

Unlike AimCoach (which needs only view angles), the analyzers need many datasets. Each one is
optional: a dataset boon cannot read after a patch is recorded in ``meta["missing"]`` and the
analyzers that need it report "not available" instead of failing the whole match.

Layout of ``matches/{match_id}/``::

    meta.json           match id, tick rate, start/end ticks, boon version, missing datasets
    names.json          {"abilities": {id: name}, "heroes": {id: name}, "modifiers": {id: name}}
                        for ids in this demo
    player_ticks.parquet, players.parquet, kills.parquet, damage.parquet,
    abilities.parquet, ability_ticks.parquet, ability_upgrades.parquet,
    item_purchases.parquet, trooper_deaths.parquet, neutral_deaths.parquet,
    zipline_nodes.parquet, objectives.parquet, urn.parquet, gold_sources.parquet,
    teamfights.parquet, breakables.parquet, active_modifiers.parquet,
    stat_modifier_events.parquet, mid_boss.parquet, sinners_sacrifice.parquet
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl

from aimcoach.deadlock.parse import DemoParseError, _safe, boon_version, update_hint

log = logging.getLogger(__name__)

TICK_COLUMNS = [
    "tick", "steam_id", "hero_id", "x", "y", "z", "health", "max_health", "is_alive",
    "lifestate", "souls", "spent_souls", "gold_net_worth", "ap_net_worth", "last_hits",
    "denies", "kills", "deaths", "assists", "hero_damage", "objective_damage", "level",
    "in_combat_end_time", "in_combat_start_time", "in_item_shop", "in_regen_zone",
    "ultimate_cooldown_start", "ultimate_cooldown_end", "has_ultimate_trained",
]

# name -> loader(demo) returning a DataFrame. Event datasets go through demo.load().
EVENT_DATASETS = ["kills", "damage", "abilities", "ability_ticks", "ability_upgrades",
                  "item_purchases", "zipline_nodes", "objectives", "urn", "breakables",
                  "active_modifiers", "stat_modifier_events", "mid_boss", "sinners_sacrifice"]


@dataclass
class ParsedMatch:
    dir: Path
    meta: dict
    frames: dict[str, pl.DataFrame] = field(default_factory=dict)
    names: dict[str, dict[int, str]] = field(default_factory=dict)

    @property
    def tick_rate(self) -> float:
        return float(self.meta.get("tick_rate") or 64)

    def get(self, name: str) -> pl.DataFrame | None:
        return self.frames.get(name)


def _default_demo_factory(path: str) -> Any:
    from boon import Demo

    return Demo(path, preload=False)


def _last_row_per_entity(df: pl.DataFrame) -> pl.DataFrame:
    """troopers/neutrals are snapshots of every unit; keep each unit's last seen row, which is
    where and when it died (or the match ended)."""
    if df.is_empty() or "entity_id" not in df.columns:
        return df
    return df.sort("tick").group_by("entity_id").last()


def parse_demo(dem_path: Path, out_dir: Path,
               demo_factory: Callable[[str], Any] = _default_demo_factory,
               name_lookup: Callable[[], dict[str, dict[int, str]]] | None = None
               ) -> ParsedMatch:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        demo = demo_factory(str(dem_path))
        demo.load("player_ticks")
        ticks = demo.player_ticks
        players = demo.players
    except Exception as e:  # boon raises several types; all mean "cannot use this demo"
        raise DemoParseError(f"{_hint()} ({type(e).__name__}: {e})") from e

    missing = {"tick", "steam_id", "x", "y", "z"} - set(ticks.columns)
    if missing:
        raise DemoParseError(f"{_hint()} (player_ticks lacks columns {sorted(missing)})")
    frames: dict[str, pl.DataFrame] = {
        "player_ticks": ticks.select([c for c in TICK_COLUMNS if c in ticks.columns]),
        "players": players,
    }
    lost: list[str] = []

    def grab(name: str, fn: Callable[[], pl.DataFrame]) -> None:
        try:
            df = fn()
            if isinstance(df, pl.DataFrame):
                frames[name] = df
            else:
                lost.append(name)
        except Exception as e:
            log.warning("dataset %s unavailable: %s", name, e)
            lost.append(name)

    for name in EVENT_DATASETS:
        grab(name, lambda n=name: getattr(demo, n))  # properties load on first access
    grab("trooper_deaths", lambda: _last_row_per_entity(demo.troopers))
    grab("neutral_deaths", lambda: _last_row_per_entity(demo.neutrals))
    grab("gold_sources", lambda: demo.summary()["gold_sources"])
    grab("teamfights", lambda: demo.teamfights())

    meta = {
        "match_id": _safe(lambda: demo.match_id),
        "tick_rate": _safe(lambda: demo.tick_rate) or 64,
        "game_start_tick": _safe(lambda: demo.game_start_tick),
        "game_over_tick": _safe(lambda: demo.game_over_tick),
        "total_ticks": _safe(lambda: demo.total_ticks),
        "winning_team_num": _safe(lambda: demo.winning_team_num),
        "game_mode": _safe(lambda: demo.game_mode),
        "map_name": _safe(lambda: demo.map_name),
        "build": _safe(lambda: demo.build),
        "boon_version": boon_version(),
        "missing": lost,
        "source": str(dem_path),
    }
    for name, df in frames.items():
        _write(df, out_dir / f"{name}.parquet")
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2, default=str), "utf-8")

    names = _names(frames, name_lookup)
    (out_dir / "names.json").write_text(json.dumps(
        {k: {str(i): n for i, n in v.items()} for k, v in names.items()}, indent=1), "utf-8")
    return ParsedMatch(out_dir, meta, frames, names)


def _write(df: pl.DataFrame, path: Path) -> None:
    # Nested list columns of unknown inner type can fail to write; drop them rather than fail.
    try:
        df.write_parquet(path)
    except Exception:
        keep = [c for c, t in df.schema.items() if not isinstance(t, (pl.List, pl.Object))]
        df.select(keep).write_parquet(path)


def _boon_names() -> dict[str, dict[int, str]]:
    import boon

    out = {"abilities": boon.ability_names(), "heroes": boon.hero_names()}
    try:
        out["modifiers"] = boon.modifier_names()
    except Exception as e:  # older catalogs: play checks that need modifiers stay quiet
        log.warning("modifier names unavailable: %s", e)
    return out


def _names(frames: dict[str, pl.DataFrame],
           lookup: Callable[[], dict[str, dict[int, str]]] | None) -> dict[str, dict[int, str]]:
    """Ability/item/hero names for the ids in this demo only (the full catalog is large)."""
    try:
        catalog = (lookup or _boon_names)()
    except Exception as e:  # catalog download can fail offline; analyzers fall back
        log.warning("name catalog unavailable: %s", e)
        return {"abilities": {}, "heroes": {}}
    ids: set[int] = set()
    for name, col in (("ability_ticks", "ability_id"), ("item_purchases", "ability_id"),
                      ("ability_upgrades", "ability_id"), ("damage", "ability_id")):
        df = frames.get(name)
        if df is not None and col in df.columns:
            ids.update(int(v) for v in df[col].drop_nulls().unique().to_list())
    abil = catalog.get("abilities", {})
    mods = catalog.get("modifiers", {})
    mod_ids: set[int] = set()
    am = frames.get("active_modifiers")
    if am is not None and "modifier_id" in am.columns:
        mod_ids = {int(v) for v in am["modifier_id"].drop_nulls().unique().to_list()}
    return {"abilities": {i: abil[i] for i in ids if i in abil},
            "heroes": dict(catalog.get("heroes", {})),
            "modifiers": {i: mods[i] for i in mod_ids if i in mods}}


def load_parsed(out_dir: Path) -> ParsedMatch:
    out_dir = Path(out_dir)
    meta = json.loads((out_dir / "meta.json").read_text("utf-8"))
    frames = {p.stem: pl.read_parquet(p) for p in out_dir.glob("*.parquet")}
    names: dict[str, dict[int, str]] = {"abilities": {}, "heroes": {}}
    if (out_dir / "names.json").exists():
        raw = json.loads((out_dir / "names.json").read_text("utf-8"))
        names = {k: {int(i): n for i, n in v.items()} for k, v in raw.items()}
    return ParsedMatch(out_dir, meta, frames, names)


def _hint() -> str:
    return update_hint().replace("Mouse-only stats are", "The quick report from match data is")
