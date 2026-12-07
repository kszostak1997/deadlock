"""Everything an analyzer needs about one player in one parsed match.

Times: boon frames use ticks. ``t(tick)`` turns a tick into match seconds (0 = game start).
Cooldown fields (``cooldown_start``/``cooldown_end``) are in server game time; we assume game
time = tick / tick_rate (Source's curtime). UNVERIFIED on a real demo; ``game_time_offset``
is where a fix would go.

Units: positions are Source world units. ``UNITS_PER_M`` converts; Source's convention is
1 unit = 1 inch (39.37 per metre). UNVERIFIED for Deadlock.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property

import numpy as np
import polars as pl

from aimcoach.deadlock.steam import steamid3_to_64

from ..deadlock.parse import ParsedMatch

UNITS_PER_M = 39.37
LANE_END_S = 10 * 60
MID_END_S = 25 * 60
PHASES = {"lane": (0, LANE_END_S), "mid": (LANE_END_S, MID_END_S), "late": (MID_END_S, 1e9)}


class PlayerNotFound(Exception):
    pass


@dataclass
class Result:
    """What an analyzer returns: metric values, chart series and short notes for the UI."""

    metrics: dict[str, float | None] = field(default_factory=dict)
    charts: dict[str, dict] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def merge(self, other: Result) -> Result:
        self.metrics.update(other.metrics)
        self.charts.update(other.charts)
        self.notes.extend(other.notes)
        return self


@dataclass
class MatchContext:
    parsed: ParsedMatch
    account_id: int
    items_catalog: dict[int, dict] = field(default_factory=dict)
    game_time_offset: float = 0.0

    def __post_init__(self) -> None:
        pt = self.parsed.frames["player_ticks"]
        ids = [int(self.account_id), steamid3_to_64(self.account_id)]
        self.me = pt.filter(pl.col("steam_id").is_in(ids)).sort("tick")
        if self.me.height == 0:
            raise PlayerNotFound(f"account {self.account_id} is not in this demo")
        self.steam_id = int(self.me["steam_id"][0])
        heroes = self.me["hero_id"].drop_nulls()
        self.hero_id = int(heroes.mode()[0]) if heroes.len() else None
        players = self.parsed.frames.get("players")
        self.team: int | None = None
        self.lane: int | None = None
        if players is not None and "steam_id" in players.columns:
            row = players.filter(pl.col("steam_id") == self.steam_id)
            if row.height:
                self.team = _get(row, "team_num")
                self.lane = _get(row, "start_lane")
        self.others = pt.filter(pl.col("steam_id") != self.steam_id)

    # ---- time ------------------------------------------------------------------------------
    @property
    def tick_rate(self) -> float:
        return self.parsed.tick_rate

    @property
    def start_tick(self) -> int:
        return int(self.parsed.meta.get("game_start_tick") or int(self.me["tick"].min()))

    @property
    def end_tick(self) -> int:
        return int(self.parsed.meta.get("game_over_tick") or int(self.me["tick"].max()))

    @property
    def duration_s(self) -> float:
        return max(1.0, (self.end_tick - self.start_tick) / self.tick_rate)

    @property
    def minutes(self) -> float:
        return self.duration_s / 60

    def t(self, tick):
        """Tick(s) -> match seconds."""
        return (np.asarray(tick, dtype=float) - self.start_tick) / self.tick_rate

    def game_time_to_t(self, game_time):
        return (np.asarray(game_time, dtype=float) - self.game_time_offset) - \
            self.start_tick / self.tick_rate

    # ---- my per-tick arrays ----------------------------------------------------------------
    @cached_property
    def my_t(self) -> np.ndarray:
        return self.t(self.me["tick"].to_numpy())

    @cached_property
    def alive(self) -> np.ndarray:
        if "is_alive" in self.me.columns:
            return self.me["is_alive"].fill_null(True).to_numpy().astype(bool)
        if "health" in self.me.columns:
            return (self.me["health"].fill_null(1).to_numpy() > 0)
        return np.ones(self.me.height, bool)

    def col(self, name: str, default: float = np.nan) -> np.ndarray:
        if name in self.me.columns:
            return self.me[name].cast(pl.Float64).fill_null(np.nan).to_numpy()
        return np.full(self.me.height, default)

    @cached_property
    def pos(self) -> np.ndarray:
        return np.column_stack([self.col("x"), self.col("y"), self.col("z")])

    def value_at(self, name: str, t_s: float) -> float | None:
        """Last value of a cumulative column at match second ``t_s`` (None past the end)."""
        if t_s > self.duration_s + 1 or name not in self.me.columns:
            return None
        i = int(np.searchsorted(self.my_t, t_s, side="right")) - 1
        if i < 0:
            return 0.0
        v = self.col(name)[: i + 1]
        v = v[~np.isnan(v)]
        return float(v[-1]) if v.size else None

    @cached_property
    def death_ticks(self) -> np.ndarray:
        a = self.alive
        idx = np.nonzero(a[:-1] & ~a[1:])[0] + 1
        return self.me["tick"].to_numpy()[idx]

    @cached_property
    def respawn_ticks(self) -> np.ndarray:
        a = self.alive
        idx = np.nonzero(~a[:-1] & a[1:])[0] + 1
        return self.me["tick"].to_numpy()[idx]

    @cached_property
    def net_worth(self) -> np.ndarray:
        if "gold_net_worth" in self.me.columns:
            return self.col("gold_net_worth")
        return self.col("souls") + np.nan_to_num(self.col("spent_souls"))

    # ---- names -----------------------------------------------------------------------------
    def ability_name(self, ability_id: int) -> str:
        return self.parsed.names.get("abilities", {}).get(int(ability_id), "")

    def item_info(self, ability_id: int) -> dict:
        return self.items_catalog.get(int(ability_id), {})

    # ---- combat windows --------------------------------------------------------------------
    @cached_property
    def hero_fight_t(self) -> np.ndarray:
        """Match seconds of hero-vs-hero damage involving me (dealt or taken)."""
        dmg = self.parsed.frames.get("damage")
        if dmg is None or self.hero_id is None or dmg.is_empty():
            return np.array([])
        need = {"tick", "attacker_hero_id", "victim_hero_id"}
        if not need <= set(dmg.columns):
            return np.array([])
        d = dmg.filter(
            ((pl.col("attacker_hero_id") == self.hero_id) & (pl.col("victim_hero_id") > 0)
             & (pl.col("victim_hero_id") != self.hero_id))
            | ((pl.col("victim_hero_id") == self.hero_id) & (pl.col("attacker_hero_id") > 0)
               & (pl.col("attacker_hero_id") != self.hero_id)))
        return np.sort(self.t(d["tick"].to_numpy()))

    def in_fight(self, t_s: np.ndarray, window_s: float = 5.0) -> np.ndarray:
        f = self.hero_fight_t
        if f.size == 0:
            return np.zeros(np.shape(t_s), bool)
        i = np.searchsorted(f, t_s)
        prev = np.where(i > 0, f[np.maximum(i - 1, 0)], -1e9)
        nxt = np.where(i < f.size, f[np.minimum(i, f.size - 1)], 1e9)
        return (t_s - prev <= window_s) | (nxt - t_s <= window_s)


def _get(df: pl.DataFrame, col: str):
    if col not in df.columns or df.height == 0:
        return None
    v = df[col][0]
    return int(v) if v is not None else None


def phase_of(t_s: float) -> str:
    for name, (a, b) in PHASES.items():
        if a <= t_s < b:
            return name
    return "late"


def per_min(x: float | None, minutes: float) -> float | None:
    if x is None or minutes <= 0:
        return None
    return float(x) / minutes


def resample_series(t: np.ndarray, v: np.ndarray, step_s: float = 30.0) -> dict:
    """Chart helper: last value per ``step_s`` bucket."""
    if t.size == 0:
        return {"t": [], "v": []}
    grid = np.arange(0, float(np.nanmax(t)) + step_s, step_s)
    i = np.clip(np.searchsorted(t, grid, side="right") - 1, 0, t.size - 1)
    vals = v[i]
    return {"t": (grid / 60).round(2).tolist(),
            "v": [None if np.isnan(x) else round(float(x), 2) for x in vals]}
