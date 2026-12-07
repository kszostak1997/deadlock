"""A synthetic 20-minute Deadlock match that looks like boon's output, for ReplayCoach tests.

Me (account ME, hero 7, team 2, lane 1) farms steadily, dashes every 20 s (a jump 0.2 s
later every other time), casts ability 200 every 20 s (10 s cooldown), buys an active item at
5:00 and uses it twice (60 s cooldown), and dies alone at 12:00 with that item ready.

For the play checks: I cast my ultimate at 8:00 and lose 40 % of my health in the next second
(a bad life-swap trade when the hero is Lady Geist), drop under a third of my health 6 s before
dying at 12:00 (ultimate and Metal Skin both ready), break crates, eat Healing Snacks, take a
Buff Container, hit Sinner's Sacrifice and get a double kill at 3:20.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from aimcoach.deadlock.steam import steamid3_to_64

ME, ALLY, OPP, OPP2 = 111, 222, 333, 444
HEROES = {ME: 7, ALLY: 8, OPP: 9, OPP2: 10}
TEAMS = {ME: 2, ALLY: 2, OPP: 3, OPP2: 3}
LANES = {ME: 1, ALLY: 4, OPP: 1, OPP2: 4}
TR = 32
START = 100 * TR          # game starts 100 s into the demo
DUR_S = 20 * 60
DEATH_S, RESPAWN_S = 12 * 60, 12 * 60 + 30
DASH, JUMP, FIREBALL, METAL_SKIN = 100, 101, 200, 300
NAMES = {DASH: "citadel_ability_dash", JUMP: "citadel_ability_jump",
         FIREBALL: "ability_test_fireball", METAL_SKIN: "upgrade_metal_skin"}
SNACK_MOD, BUFF_MOD, POWERUP_MOD, OTHER_MOD = 900, 901, 902, 903
MODIFIERS = {SNACK_MOD: "citadel_pickup_health_float_in_world/regen",
             BUFF_MOD: "cd_permanent_pickup/modifier_permanent_pickup",
             POWERUP_MOD: "gun_powerup_pickup", OTHER_MOD: "modifier_combat_status"}
ULT_S = 8 * 60


def _player(acct: int, ticks: np.ndarray, rng) -> pl.DataFrame:
    t = (ticks - START) / TR
    n = len(ticks)
    if acct == ME:
        x = 3000 * np.sin(t / 60)                      # slow loop around the map, ~1 m/s+
        y = 3000 * np.cos(t / 60)
        alive = ~((t >= DEATH_S) & (t < RESPAWN_S))
    else:
        off = {ALLY: 9000, OPP: 200, OPP2: -9000}[acct]
        x = np.full(n, off, float)
        y = np.full(n, off, float)
        alive = np.ones(n, bool)
    nw = np.floor(np.clip(t, 0, None) * (12 if acct == ME else 14)) + 500
    souls = np.where(t < 5 * 60, nw - 500, 400.0)      # spends at 5:00
    lh = np.floor(np.clip(t, 0, None) / 6)
    denies = np.floor(np.clip(t, 0, None) / (60 if acct == OPP else 120))
    ult_start = np.where(t >= ULT_S, (START / TR) + ULT_S, 0.0)
    health = np.full(n, 500.0)
    if acct == ME:
        health[(t >= ULT_S + 0.5) & (t < ULT_S + 20)] = 300       # life-swap gave HP away
        health[(t >= DEATH_S - 6) & (t < DEATH_S)] = 100          # low before the death
    health = np.where(alive, health, 0)
    return pl.DataFrame({
        "tick": ticks, "steam_id": np.full(n, steamid3_to_64(acct), dtype=np.uint64),
        "hero_id": HEROES[acct], "x": x, "y": y, "z": np.zeros(n),
        "health": health, "max_health": np.full(n, 500.0), "is_alive": alive,
        "souls": souls, "spent_souls": nw - souls, "gold_net_worth": nw,
        "last_hits": lh, "denies": denies, "kills": np.floor(t / 400), "deaths":
        (t >= DEATH_S).astype(float) if acct == ME else np.zeros(n),
        "assists": np.floor(t / 300), "hero_damage": np.clip(t, 0, None) * 20,
        "objective_damage": np.clip(t, 0, None) * 5, "in_item_shop": np.zeros(n, bool),
        "ultimate_cooldown_start": ult_start, "ultimate_cooldown_end": ult_start + 90,
        "has_ultimate_trained": t >= 6 * 60,
    })


def player_ticks() -> pl.DataFrame:
    rng = np.random.default_rng(0)
    ticks = np.arange(START, START + DUR_S * TR, dtype=np.int64)
    return pl.concat([_player(a, ticks, rng) for a in HEROES])


def ability_ticks() -> pl.DataFrame:
    rows = []
    gt = lambda s: START / TR + s  # noqa: E731  game time of match second s
    charges = 2
    for i, s in enumerate(range(30, DUR_S, 20)):
        if DEATH_S - 5 <= s < RESPAWN_S:
            continue
        charges = 1 if charges == 2 else 2
        rows.append((START + s * TR, 7, DASH, 10, gt(s), gt(s) + 4, charges, gt(s), gt(s) + 4))
        if i % 2 == 0:
            js = s + 0.2
            rows.append((START + int(js * TR), 7, JUMP, 11, gt(js), gt(js) + 0.5, None, None, None))
        cs = s + 3
        rows.append((START + cs * TR, 7, FIREBALL, 0, gt(cs), gt(cs) + 10, None, None, None))
    for s in (6 * 60, 9 * 60):
        rows.append((START + s * TR, 7, METAL_SKIN, 20, gt(s), gt(s) + 60, None, None, None))
    # Opponent dashes too (must not count as mine).
    rows.append((START + 50 * TR, 9, DASH, 10, gt(50), gt(54), 1, gt(50), gt(54)))
    return pl.DataFrame(rows, orient="row", schema={
        "tick": pl.Int64, "hero_id": pl.Int64, "ability_id": pl.Int64, "slot": pl.Int64,
        "cooldown_start": pl.Float64, "cooldown_end": pl.Float64,
        "remaining_charges": pl.Int64, "charge_recharge_start": pl.Float64,
        "charge_recharge_end": pl.Float64}).sort("tick")


def neutral_deaths() -> pl.DataFrame:
    """Three camps after 10:00, right where I am, each two neutrals 2 s apart."""
    rows = []
    for k, s in enumerate((11 * 60, 13 * 60, 14 * 60)):
        for j in range(2):
            tt = s + 2 * j
            x, y = 3000 * np.sin(tt / 60), 3000 * np.cos(tt / 60)
            rows.append((START + tt * TR, 0, 0, 300, x, y, 0.0, 1000 + 10 * k + j))
    return pl.DataFrame(rows, orient="row", schema=["tick", "team_num", "health", "max_health",
                                                    "x", "y", "z", "entity_id"])


def _my_pos(s: float) -> tuple[float, float]:
    return 3000 * np.sin(s / 60), 3000 * np.cos(s / 60)


def breakables() -> pl.DataFrame:
    """Three crates where I am, one far away, one bell (not a crate) where I am."""
    rows = []
    for s, name, far in ((130, "citadel_breakable_prop_wooden_crate", False),
                         (250, "citadel_breakable_prop_tough_crate", False),
                         (700, "citadel_breakable_item_container", False),
                         (710, "citadel_breakable_prop_wooden_crate", True),
                         (720, "citadel_breakable_bell_chinatown", False)):
        x, y = _my_pos(s)
        if far:
            x, y = x + 5000, y + 5000
        rows.append((START + s * TR, "broken", name, 0, x, y, 0.0))
    return pl.DataFrame(rows, orient="row", schema=["tick", "event", "subclass_name",
                                                    "team_num", "x", "y", "z"])


def active_modifiers() -> pl.DataFrame:
    rows = [(START + s * TR, 7, "applied", mod) for s, mod in (
        (160, SNACK_MOD), (360, SNACK_MOD), (420, BUFF_MOD), (430, POWERUP_MOD),
        (440, OTHER_MOD))]
    rows.append((START + 170 * TR, 7, "removed", SNACK_MOD))
    rows.append((START + 300 * TR, 9, "applied", SNACK_MOD))       # opponent's snack
    return pl.DataFrame(rows, orient="row", schema=["tick", "hero_id", "event", "modifier_id"])


class FakeDemo:
    def __init__(self, path: str = "", match_id: int = 555):
        self.match_id = match_id
        self.tick_rate = TR
        self.game_start_tick = START
        self.game_over_tick = START + DUR_S * TR
        self.total_ticks = self.game_over_tick
        self.map_name = "dl_test"
        self.build = 1
        self.game_mode = 1
        self.winning_team_num = 2
        self.player_ticks = player_ticks()
        self.players = pl.DataFrame({
            "steam_id": [steamid3_to_64(a) for a in HEROES], "hero_id": list(HEROES.values()),
            "team_num": [TEAMS[a] for a in HEROES], "start_lane": [LANES[a] for a in HEROES],
            "player_name": ["me", "ally", "opp", "opp2"]})
        self.kills = pl.DataFrame({"tick": [START + 200 * TR, START + 204 * TR,
                                            START + 400 * TR, START + DEATH_S * TR],
                                   "victim_hero_id": [9, 10, 10, 7],
                                   "attacker_hero_id": [7, 7, 8, 9]})
        self.damage = pl.DataFrame({
            "tick": [START + 199 * TR, START + DEATH_S * TR - 10],
            "damage": [100, 400], "attacker_hero_id": [7, 9], "victim_hero_id": [9, 7],
            "hitgroup_id": [1, 0], "ability_id": [0, 0]})
        self.abilities = pl.DataFrame({"tick": [], "hero_id": [], "ability": []})
        self.ability_ticks = ability_ticks()
        self.ability_upgrades = pl.DataFrame({"tick": [START + 60 * TR], "hero_id": [7],
                                              "ability_id": [FIREBALL], "tier": [1]})
        self.item_purchases = pl.DataFrame({
            "tick": [START + 300 * TR], "steam_id": [steamid3_to_64(ME)], "hero_id": [7],
            "ability_id": [METAL_SKIN], "change": ["purchased"]})
        self.zipline_nodes = pl.DataFrame()
        self.objectives = pl.DataFrame()
        self.urn = pl.DataFrame({
            "tick": [START + 15 * 60 * TR, START + 15 * 60 * TR + 40 * TR],
            "event": ["picked_up", "returned"], "hero_id": [7, 7], "team_num": [0, 0],
            "x": [0.0, 0.0], "y": [0.0, 0.0], "z": [0.0, 0.0]})
        self.breakables = breakables()
        self.active_modifiers = active_modifiers()
        self.stat_modifier_events = pl.DataFrame({
            "tick": [START + 7 * 60 * TR], "hero_id": [7], "stat_type": ["cooldown_reduction"],
            "amount": [2.0]})
        self.mid_boss = pl.DataFrame({"tick": [], "team_num": [], "event": []})
        self.sinners_sacrifice = pl.DataFrame({
            "tick": [START + 16 * 60 * TR, START + 16 * 60 * TR + TR, START + 16 * 60 * TR],
            "event": ["hit", "hit", "hit"], "attacker_hero_id": [7, 7, 9],
            "damage": [50, 50, 50], "health": [100, 50, 0], "max_health": [150] * 3,
            "team_num": [0] * 3, "x": [0.0] * 3, "y": [0.0] * 3, "z": [0.0] * 3})
        self.neutrals = neutral_deaths()
        self.troopers = pl.DataFrame({
            "tick": [START + s * TR for s in range(10, 600, 10)],
            "trooper_type": "trooper", "team_num": 3, "lane": 1, "health": 0, "max_health": 100,
            "x": [3000 * np.sin(s / 60) for s in range(10, 600, 10)],
            "y": [3000 * np.cos(s / 60) for s in range(10, 600, 10)], "z": 0.0,
            "entity_id": list(range(59))})

    def load(self, *names):
        pass

    def summary(self):
        sid = steamid3_to_64(ME)
        return {"gold_sources": pl.DataFrame({
            "snapshot_time_s": [600, 1200, 1200, 1200], "steam_id": [sid] * 4,
            "hero_id": [7] * 4,
            "source_id": [1, 1, 2, 3],
            "source_name": ["lane_creep", "lane_creep", "neutral_creep", "player"],
            "gold": [3000, 8000, 4000, 2000], "gold_orbs": [0] * 4, "kills": [0] * 4,
            "damage": [0] * 4})}

    def teamfights(self):
        return pl.DataFrame({"fight_id": [1, 2], "participants": [[7, 9], [8, 10]]})


def names(my_hero: str = "Seven") -> dict:
    return {"abilities": dict(NAMES), "modifiers": dict(MODIFIERS),
            "heroes": {7: my_hero, 8: "Eight", 9: "Nine", 10: "Ten"}}


def geist_names() -> dict:
    return names("Lady Geist")


def metadata(match_id: int = 555) -> dict:
    return {"match_info": {
        "match_id": match_id, "duration_s": DUR_S, "start_time": 1_700_000_000,
        "winning_team": 0,
        "players": [
            {"account_id": ME, "hero_id": 7, "team": 0, "kills": 3, "deaths": 1, "assists": 4,
             "net_worth": 14900, "last_hits": 200, "denies": 10,
             "stats": [{"time_stamp_s": s, "net_worth": 500 + 12 * s, "creep_kills": s // 6,
                        "denies": s // 120, "player_damage": 20 * s}
                       for s in range(0, DUR_S + 1, 180)],
             "items": [{"game_time_s": 300, "item_id": METAL_SKIN}],
             "death_details": [{"game_time_s": DEATH_S, "death_pos": {"x": 1, "y": 2, "z": 0}}]},
            {"account_id": OPP, "hero_id": 9, "team": 1, "kills": 1, "deaths": 2,
             "assists": 1, "net_worth": 17300}]}}
