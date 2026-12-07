"""Play checks: timestamped good and bad plays, the way a coach would point at moments in a VOD.

Each check looks for one kind of moment (e.g. "died low on HP with Soul Exchange ready") and
emits a ``Play`` with the match time, a one-line explanation and a severity. The report lists
them on a timeline; every check's count also becomes a metric (``play_<id>``) so the pro
benchmark can compare "how often does this happen to pros on the same hero".

Hero- and item-specific knowledge lives in ``play_rules.toml``. The thresholds below are
starting points; see docs/ANALYSIS_CRITERIA.md ("Play checks").
"""

from __future__ import annotations

import tomllib
from dataclasses import asdict, dataclass, field
from functools import cache
from pathlib import Path

import numpy as np
import polars as pl

from .context import UNITS_PER_M, MatchContext, Result
from .uses import Uses, ready_at

RULES_PATH = Path(__file__).with_name("play_rules.toml")

LOW_HP = 0.35            # "low" = below 35 % of max health
CRITICAL_HP = 0.12
FIGHT_GAP_S = 5.0        # hero damage closer than this belongs to one fight
NEAR_M = 25.0
PICKUP_M = 6.0
CRATE_M = 5.0
TOWER_M = 25.0
SOULS_HELD = 3000
QUICK_DEATH_S = 45.0
IDLE_READY_S = 90.0      # an ability ready and unused this long outside fights
PLAY_SCORE_PENALTY = {1: 3, 2: 6, 3: 10}
PLAY_SCORE_BONUS = 3


@dataclass(frozen=True)
class Check:
    id: str
    label: str
    kind: str            # bad | good
    severity: int        # 1 minor, 2 major, 3 critical (good plays: 1)
    tip: str = ""


CHECKS: dict[str, Check] = {c.id: c for c in [
    # ---- dying with tools left ---------------------------------------------------------------
    Check("died_save_ready", "Died low on HP with a life-saving ability ready", "bad", 3,
          "Abilities like Soul Exchange, Frozen Shelter or Shadow Transformation exist to stop "
          "this death. Use them when you drop under a third of your health."),
    Check("died_escape_ready", "Died with an escape ready", "bad", 2,
          "When a fight turns, use your escape (Warp Stone, Majestic Leap, your movement "
          "ability) before you are stunned or bursted."),
    Check("died_defensive_ready", "Died with a defensive item ready", "bad", 3,
          "Metal Skin, Debuff Remover, Ethereal Shift and the like only help if you press "
          "them. Bind them to keys you can hit mid-fight."),
    Check("died_heal_ready", "Died with a heal ready", "bad", 2,
          "Heal before the burst, not after: you can't cast it once you're dead."),
    Check("died_ult_in_lost_fight", "Lost a fight with your ultimate never used", "bad", 2,
          "A fight you lose with your ultimate up is a fight you could have won. Commit it."),
    # ---- risky positioning -------------------------------------------------------------------
    Check("greedy_low_hp_death", "Stayed in at low HP and died", "bad", 2,
          "You were under a third of your health for several seconds and didn't back off. "
          "Retreat, eat a Healing Snack or heal at a vent before re-engaging."),
    Check("died_under_tower", "Died under an enemy guardian or walker", "bad", 2,
          "Don't chase into enemy objectives unless your team is with you."),
    Check("died_holding_souls", "Died with 3,000+ unspent souls", "bad", 1,
          "Spend souls before risky plays: unspent souls are lost power and some are lost "
          "on death."),
    Check("quick_redeath", "Died again soon after respawning", "bad", 1,
          "Coming straight back into the same fight alone usually feeds a second kill."),
    Check("repeat_killer", "Killed 3+ times by the same enemy", "bad", 1,
          "One enemy keeps winning the duel. Avoid them alone, or build against them."),
    Check("urn_lost", "Died carrying the urn", "bad", 2,
          "Clear the delivery route or wait for your team before carrying the urn."),
    # ---- using your kit ----------------------------------------------------------------------
    Check("lifeswap_bad_trade", "Life-swap ultimate gave health away", "bad", 2,
          "Swap only when your health share is lower than your target's, otherwise you heal "
          "them."),
    Check("ult_whiff", "Ultimate cast without hitting a hero", "bad", 1,
          "A damage ultimate that hits nobody is a long cooldown wasted. Wait for a target "
          "or a team fight."),
    Check("abilities_idle", "Abilities sat ready for a long time", "bad", 1,
          "Use abilities on waves and camps between fights: an ability on cooldown is "
          "farming, an ability sitting ready is wasted."),
    Check("defensive_unused_big_hit", "Took a big hit with a defensive item ready", "bad", 1,
          "You lost half your health in a fight without using your defensive item."),
    # ---- good plays --------------------------------------------------------------------------
    Check("multi_kill", "Multi-kill", "good", 1),
    Check("clutch_survival", "Survived a fight at very low HP", "good", 1),
    Check("save_used_well", "Used a life-saving ability or item and survived", "good", 1),
    Check("objective_taken", "Helped take an enemy objective", "good", 1),
    Check("urn_delivered", "Delivered the urn", "good", 1),
]}


@dataclass
class Play:
    t: float              # match seconds
    check: str
    kind: str
    severity: int
    title: str
    detail: str = ""
    tip: str = ""

    def row(self) -> dict:
        d = asdict(self)
        d["t"] = round(self.t / 60, 2)
        return d


@dataclass
class _Tool:
    """Something the player can press: an ability, the ultimate or an item."""

    name: str
    kinds: set[str]
    ability_id: int | None = None       # None = the ultimate, read from player_ticks
    uses_t: np.ndarray = field(default_factory=lambda: np.array([]))
    cds: list = field(default_factory=list)
    owned: tuple[float, float] = (0.0, 1e9)


# ---- rules -------------------------------------------------------------------------------------
@cache
def load_rules(path: Path = RULES_PATH) -> dict:
    return tomllib.loads(path.read_text("utf-8"))


def _match(name: str, keys: list[str]) -> bool:
    n = (name or "").lower()
    return bool(n) and any(k.lower() in n for k in keys)


def hero_name(ctx: MatchContext) -> str:
    if ctx.hero_id is None:
        return ""
    return ctx.parsed.names.get("heroes", {}).get(int(ctx.hero_id), "") or ""


def _hero_rules(ctx: MatchContext, rules: dict) -> list[dict]:
    hn = hero_name(ctx)
    return [r for r in rules.get("hero", []) if _match(hn, r.get("hero", []))]


# ---- helpers -----------------------------------------------------------------------------------
def _hp_frac(ctx: MatchContext) -> np.ndarray:
    hp = ctx.col("health")
    mx = ctx.col("max_health")
    if np.all(np.isnan(mx)):
        mx = np.full_like(hp, np.nanmax(hp) if not np.all(np.isnan(hp)) else 1.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        f = hp / np.where(mx > 0, mx, np.nan)
    return np.clip(np.nan_to_num(f, nan=1.0), 0, 1)


def _idx(ctx: MatchContext, t_s: float) -> int:
    return int(np.clip(np.searchsorted(ctx.my_t, t_s, side="right") - 1, 0, ctx.my_t.size - 1))


def _fights(ctx: MatchContext) -> list[tuple[float, float]]:
    f = ctx.hero_fight_t
    if f.size == 0:
        return []
    out, a, b = [], f[0], f[0]
    for x in f[1:]:
        if x - b > FIGHT_GAP_S:
            out.append((a - 1, b + 1))
            a = x
        b = x
    out.append((a - 1, b + 1))
    return out


def _ult(ctx: MatchContext) -> tuple[np.ndarray, np.ndarray]:
    """Ultimate cast times (match s) and per-tick readiness."""
    n = ctx.me.height
    if "ultimate_cooldown_start" not in ctx.me.columns:
        return np.array([]), np.zeros(n, bool)
    cs, ce = ctx.col("ultimate_cooldown_start"), ctx.col("ultimate_cooldown_end")
    prev = np.concatenate([[np.nan], cs[:-1]])
    cast = (cs > 0) & ~np.isnan(cs) & (np.isnan(prev) | (cs > prev + 0.05))
    cast[0] = False
    trained = ctx.col("has_ultimate_trained", 1) > 0
    now = ctx.me["tick"].to_numpy() / ctx.tick_rate + ctx.game_time_offset
    ready = trained & ctx.alive & (np.isnan(ce) | (now >= np.nan_to_num(ce)))
    return ctx.my_t[cast], ready


def _tools(ctx: MatchContext, uses: Uses, rules: dict, ult_ready: np.ndarray,
           ult_casts: np.ndarray) -> list[_Tool]:
    tools: list[_Tool] = []
    hero_rules = _hero_rules(ctx, rules)
    # Hero abilities from the rules.
    for r in hero_rules:
        kinds = set(r.get("kinds", []))
        if r.get("slot") == "ult":
            tools.append(_Tool(r.get("name") or "Ultimate", kinds, None, ult_casts))
            continue
        for aid in uses.owned_from:
            if _match(ctx.ability_name(aid), r.get("ability", [])):
                u = uses.table.filter(pl.col("ability_id") == aid)
                tools.append(_Tool(ctx.ability_name(aid), kinds, aid, u["t"].to_numpy(),
                                   u["cd"].to_list(), (uses.owned_from[aid], 1e9)))
    # Items, tagged by name.
    items = rules.get("items", {})
    item_uses = uses.of("item")
    for aid in set(int(x) for x in item_uses["ability_id"].to_list()) | {
            a for a in uses.owned_from if ctx.item_info(a).get("is_active")}:
        name = ctx.item_info(aid).get("name") or ctx.ability_name(aid)
        kinds = {k for k in ("defensive", "escape", "heal") if _match(name, items.get(k, []))
                 or _match(ctx.ability_name(aid), items.get(k, []))}
        if not kinds:
            continue
        u = item_uses.filter(pl.col("ability_id") == aid)
        tools.append(_Tool(name or str(aid), kinds, aid, u["t"].to_numpy(), u["cd"].to_list(),
                           (uses.owned_from.get(aid, 0.0), 1e9)))
    return tools


def _ready(ctx: MatchContext, tool: _Tool, t_s: float, ult_ready: np.ndarray) -> bool:
    if tool.ability_id is None:
        return bool(ult_ready[_idx(ctx, t_s)])
    return ready_at(tool.uses_t, tool.cds, tool.owned[0], t_s)


def _used_between(tool: _Tool, a: float, b: float) -> bool:
    return bool(((tool.uses_t >= a) & (tool.uses_t <= b)).any())


def _team_heroes(ctx: MatchContext, team: int | None) -> set[int]:
    players = ctx.parsed.frames.get("players")
    if players is None or team is None or "hero_id" not in players.columns:
        return set()
    return set(int(h) for h in players.filter(pl.col("team_num") == team)["hero_id"].to_list())


def _enemy_team(ctx: MatchContext) -> int | None:
    players = ctx.parsed.frames.get("players")
    if players is None or ctx.team is None:
        return None
    teams = [int(t) for t in players["team_num"].unique().to_list() if int(t) != ctx.team]
    return teams[0] if teams else None


# ---- the checks --------------------------------------------------------------------------------
def analyze(ctx: MatchContext, uses: Uses) -> Result:
    r = Result()
    rules = load_rules()
    plays: list[Play] = []
    hp = _hp_frac(ctx)
    t = ctx.my_t
    ult_casts, ult_ready = _ult(ctx)
    tools = _tools(ctx, uses, rules, ult_ready, ult_casts)
    fights = _fights(ctx)
    deaths_t = ctx.t(ctx.death_ticks)
    kills = ctx.parsed.frames.get("kills")
    allies = _team_heroes(ctx, ctx.team) - {ctx.hero_id}

    def add(check: str, at: float, detail: str = "") -> None:
        c = CHECKS[check]
        plays.append(Play(float(at), check, c.kind, c.severity, c.label, detail, c.tip))

    # Deaths with tools left, greedy deaths, souls held, quick re-deaths.
    souls = ctx.col("souls")
    in_regen = ctx.col("in_regen_zone", 0) > 0
    respawns = ctx.t(ctx.respawn_ticks)
    base = ctx.pos[int(np.argmax(ctx.alive))] if ctx.alive.any() else ctx.pos[0]
    for dt_ in deaths_t:
        before = _idx(ctx, dt_ - 0.3)
        window = (t >= dt_ - 10) & (t < dt_)
        low = window & (hp < LOW_HP)
        was_low = low.any()
        for kind, check in (("save", "died_save_ready"), ("escape", "died_escape_ready"),
                            ("defensive", "died_defensive_ready"), ("heal", "died_heal_ready")):
            ready = [tl.name for tl in tools if kind in tl.kinds
                     and _ready(ctx, tl, dt_ - 0.5, ult_ready)
                     and not _used_between(tl, dt_ - 10, dt_)]
            if ready and (kind != "save" or was_low):
                add(check, dt_, ", ".join(sorted(set(ready))) + " was ready.")
                break      # one "had tools left" play per death is enough
        dt_low = float(np.diff(t, append=t[-1])[low].sum())
        if dt_low >= 4 and not in_regen[window].any():
            i0 = int(np.argmax(low))
            d0 = np.linalg.norm(ctx.pos[i0, :2] - base[:2])
            d1 = np.linalg.norm(ctx.pos[before, :2] - base[:2])
            if d0 - d1 < 10 * UNITS_PER_M:       # didn't head home
                add("greedy_low_hp_death", dt_, f"Under {int(LOW_HP * 100)}% HP for "
                    f"{dt_low:.0f} s before dying.")
        if not np.isnan(souls[before]) and souls[before] >= SOULS_HELD:
            add("died_holding_souls", dt_, f"{souls[before]:,.0f} souls unspent.")
        prev_rs = respawns[respawns < dt_]
        if prev_rs.size and dt_ - prev_rs[-1] < QUICK_DEATH_S:
            add("quick_redeath", dt_, f"{dt_ - prev_rs[-1]:.0f} s after respawning.")
    plays.extend(_tower_deaths(ctx, deaths_t))
    plays.extend(_repeat_killer(ctx))
    plays.extend(_urn(ctx))

    # Fights: lost with ult up; big hits with a defensive ready; clutch survivals; multi-kills.
    for a, b in fights:
        in_w = (t >= a) & (t <= b)
        if not in_w.any():
            continue
        i_a = int(np.argmax(in_w))
        died = ((deaths_t >= a) & (deaths_t <= b + 2)).any()
        ally_deaths = 0
        if kills is not None and kills.height and allies:
            kt = ctx.t(kills["tick"].to_numpy())
            ally_deaths = int(((kt >= a) & (kt <= b + 2)
                               & np.isin(kills["victim_hero_id"].to_numpy(), list(allies))).sum())
        lost = died or ally_deaths >= 2
        ult_tool_used = ((ult_casts >= a) & (ult_casts <= b)).any()
        if lost and ult_ready[i_a] and not ult_tool_used and (b - a) >= 4:
            add("died_ult_in_lost_fight", b, "Your ultimate was ready from the start of the fight.")
        drop = float(hp[in_w].max() - hp[in_w].min())
        if not died and drop >= 0.5:
            ready = [tl.name for tl in tools if "defensive" in tl.kinds
                     and _ready(ctx, tl, a, ult_ready) and not _used_between(tl, a, b)]
            if ready:
                add("defensive_unused_big_hit", a, f"Lost {drop:.0%} HP; "
                    f"{', '.join(sorted(set(ready)))} unused.")
        if not died and hp[in_w].min() <= CRITICAL_HP:
            add("clutch_survival", b, f"Down to {hp[in_w].min():.0%} HP and lived.")

    for tl in tools:
        if "save" not in tl.kinds and "defensive" not in tl.kinds:
            continue
        for u in tl.uses_t:
            i = _idx(ctx, u)
            alive_after = not ((deaths_t > u) & (deaths_t <= u + 8)).any()
            if hp[i] < LOW_HP and alive_after:
                add("save_used_well", u, f"{tl.name} at {hp[i]:.0%} HP.")

    plays.extend(_lifeswap(ctx, tools, hp))
    plays.extend(_ult_whiffs(ctx, ult_casts, tools))
    plays.extend(_multi_kills(ctx))
    plays.extend(_objectives(ctx))
    plays.extend(_idle_abilities(ctx, uses))

    r.merge(_map_pickups(ctx, rules))
    _summarise(ctx, plays, r)
    r.charts["checks_active"] = {"hero": hero_name(ctx),
                                 "tools": sorted({f"{tl.name} ({', '.join(sorted(tl.kinds))})"
                                                  for tl in tools})}
    return r


def _tower_deaths(ctx: MatchContext, deaths_t: np.ndarray) -> list[Play]:
    ob = ctx.parsed.frames.get("objectives")
    enemy = _enemy_team(ctx)
    if ob is None or ob.is_empty() or enemy is None or not {"x", "y", "tick"} <= set(ob.columns):
        return []
    ob = ob.filter(pl.col("team_num") == enemy)
    if "health" in ob.columns:
        ob = ob.filter(pl.col("health") > 0)
    out = []
    c = CHECKS["died_under_tower"]
    for dtick, dt_ in zip(ctx.death_ticks, deaths_t, strict=False):
        alive_obj = ob.filter(pl.col("tick") <= dtick).sort("tick")
        if "entity_id" in alive_obj.columns:
            alive_obj = alive_obj.group_by("entity_id").last()
        if alive_obj.is_empty():
            continue
        if "health" in alive_obj.columns:
            alive_obj = alive_obj.filter(pl.col("health") > 0)
        p = ctx.pos[_idx(ctx, dt_ - 0.3)]
        d = np.hypot(alive_obj["x"].to_numpy() - p[0], alive_obj["y"].to_numpy() - p[1])
        if d.size and d.min() / UNITS_PER_M <= TOWER_M:
            out.append(Play(float(dt_), c.id, c.kind, c.severity, c.label, "", c.tip))
    return out


def _repeat_killer(ctx: MatchContext) -> list[Play]:
    kills = ctx.parsed.frames.get("kills")
    if kills is None or kills.is_empty() or ctx.hero_id is None:
        return []
    mine = kills.filter(pl.col("victim_hero_id") == ctx.hero_id)
    out = []
    c = CHECKS["repeat_killer"]
    names = ctx.parsed.names.get("heroes", {})
    for (killer,), g in mine.group_by(["attacker_hero_id"]):
        if killer and g.height >= 3:
            t_last = float(ctx.t(int(g["tick"].max())))
            who = names.get(int(killer), f"hero {killer}")
            out.append(Play(t_last, c.id, c.kind, c.severity, c.label,
                            f"{who} killed you {g.height} times.", c.tip))
    return out


def _urn(ctx: MatchContext) -> list[Play]:
    urn = ctx.parsed.frames.get("urn")
    if urn is None or urn.is_empty() or "event" not in urn.columns:
        return []
    mine = urn.filter(pl.col("hero_id") == ctx.hero_id)
    out = []
    for ev, check in (("dropped", "urn_lost"), ("returned", "urn_delivered")):
        c = CHECKS[check]
        for tk in mine.filter(pl.col("event") == ev)["tick"].to_list():
            out.append(Play(float(ctx.t(tk)), c.id, c.kind, c.severity, c.label, "", c.tip))
    return out


def _lifeswap(ctx: MatchContext, tools: list[_Tool], hp: np.ndarray) -> list[Play]:
    out = []
    c = CHECKS["lifeswap_bad_trade"]
    for tl in tools:
        if "lifeswap" not in tl.kinds:
            continue
        for u in tl.uses_t:
            i0, i1 = _idx(ctx, u - 0.2), _idx(ctx, u + 1.0)
            if hp[i1] < hp[i0] - 0.15:
                out.append(Play(float(u), c.id, c.kind, c.severity, c.label,
                                f"Your HP went {hp[i0]:.0%} → {hp[i1]:.0%}.", c.tip))
    return out


def _ult_whiffs(ctx: MatchContext, ult_casts: np.ndarray, tools: list[_Tool]) -> list[Play]:
    if any(tl.ability_id is None and "utility" in tl.kinds for tl in tools):
        return []
    dmg = ctx.parsed.frames.get("damage")
    if dmg is None or dmg.is_empty() or ctx.hero_id is None:
        return []
    mine = dmg.filter((pl.col("attacker_hero_id") == ctx.hero_id) & (pl.col("victim_hero_id") > 0)
                      & (pl.col("victim_hero_id") != ctx.hero_id))
    hit_t = np.sort(ctx.t(mine["tick"].to_numpy()))
    out = []
    c = CHECKS["ult_whiff"]
    for u in ult_casts:
        if not ((hit_t >= u) & (hit_t <= u + 6)).any():
            out.append(Play(float(u), c.id, c.kind, c.severity, c.label,
                            "No hero damage in the 6 s after the cast.", c.tip))
    return out


def _multi_kills(ctx: MatchContext) -> list[Play]:
    kills = ctx.parsed.frames.get("kills")
    if kills is None or kills.is_empty() or ctx.hero_id is None:
        return []
    kt = np.sort(ctx.t(kills.filter(pl.col("attacker_hero_id") == ctx.hero_id)["tick"].to_numpy()))
    out, i = [], 0
    c = CHECKS["multi_kill"]
    while i < kt.size:
        j = i
        while j + 1 < kt.size and kt[j + 1] - kt[j] <= 8:
            j += 1
        if j > i:
            n = j - i + 1
            word = {2: "Double", 3: "Triple", 4: "Quadra", 5: "Penta"}.get(n, "Hexa")
            out.append(Play(float(kt[j]), c.id, c.kind, c.severity, f"{word} kill",
                            f"{n} kills in {kt[j] - kt[i]:.0f} s.", ""))
        i = j + 1
    return out


def _objectives(ctx: MatchContext) -> list[Play]:
    ob = ctx.parsed.frames.get("objectives")
    enemy = _enemy_team(ctx)
    if ob is None or ob.is_empty() or enemy is None or "health" not in ob.columns:
        return []
    dead = (ob.filter((pl.col("team_num") == enemy) & (pl.col("health") <= 0)).sort("tick"))
    if "entity_id" in dead.columns:
        dead = dead.group_by("entity_id").first()
    out = []
    c = CHECKS["objective_taken"]
    for tk, x, y in zip(dead["tick"].to_list(), dead["x"].to_list(), dead["y"].to_list(),
                        strict=False):
        i = _idx(ctx, float(ctx.t(tk)))
        if ctx.alive[i] and np.hypot(ctx.pos[i, 0] - x, ctx.pos[i, 1] - y) / UNITS_PER_M <= 30:
            kind = ""
            if "objective_type" in dead.columns:
                kind = str(dead.filter(pl.col("tick") == tk)["objective_type"][0] or "")
            out.append(Play(float(ctx.t(tk)), c.id, c.kind, c.severity, c.label,
                            kind.replace("_", " ").title(), ""))
    return out


def _idle_abilities(ctx: MatchContext, uses: Uses) -> list[Play]:
    """Stretches where a hero ability sat ready (owned, off cooldown, me alive, no fight)."""
    ab = uses.of("ability")
    if ab.is_empty():
        return []
    out = []
    c = CHECKS["abilities_idle"]
    t = ctx.my_t
    step = max(1, int(ctx.tick_rate))           # 1 Hz is enough
    ts = t[::step]
    alive = ctx.alive[::step]
    fight = ctx.in_fight(ts)
    for (aid,), g in ab.group_by(["ability_id"]):
        cds = [x for x in g["cd"].to_list() if x]
        if not cds:
            continue
        cd = float(np.median(cds))
        ut = np.sort(g["t"].to_numpy())
        last_use = np.concatenate([[-1e9], ut])[np.searchsorted(ut, ts, side="right")]
        owned = uses.owned_from.get(int(aid), 0)
        ready = (ts >= owned + cd) & (ts - last_use >= cd) & alive & ~fight
        name = ctx.ability_name(int(aid)) or "An ability"
        run_start = None
        for k in range(ts.size):
            if ready[k] and run_start is None:
                run_start = ts[k]
            elif not ready[k] and run_start is not None:
                idle = float(ts[k] - run_start)
                if idle >= IDLE_READY_S:
                    out.append((idle, Play(float(run_start), c.id, c.kind, c.severity, c.label,
                                           f"{name} ready and unused for {idle:.0f} s.", c.tip)))
                run_start = None
    out.sort(key=lambda x: -x[0])
    return [p for _, p in out[:3]]


def _map_pickups(ctx: MatchContext, rules: dict) -> Result:
    """Crates broken, Healing Snacks eaten, Buff Container buffs, Sinner's Sacrifice."""
    r = Result()
    mp = rules.get("map", {})
    alive_min = max(0.1, float(np.diff(ctx.my_t, append=ctx.my_t[-1])[ctx.alive].sum()) / 60)
    br = ctx.parsed.frames.get("breakables")
    if br is not None and not br.is_empty() and "subclass_name" in br.columns:
        names = br["subclass_name"].cast(pl.Utf8).fill_null("").to_list()
        is_crate = np.array([_match(n, mp.get("crates", [])) and not
                             _match(n, mp.get("crates_exclude", [])) for n in names])
        crates = br.filter(pl.Series(is_crate)) if is_crate.any() else br.clear()
        n = _near_me(ctx, crates, CRATE_M)
        r.metrics["crates_per_10"] = 10 * n / alive_min
        r.metrics["crates_broken"] = float(n)
    am = ctx.parsed.frames.get("active_modifiers")
    mod_names = ctx.parsed.names.get("modifiers", {})
    if am is not None and not am.is_empty() and ctx.hero_id is not None and mod_names:
        mine = am.filter((pl.col("hero_id") == ctx.hero_id) & (pl.col("event") == "applied"))
        ids = [int(x) for x in mine["modifier_id"].to_list()]
        names = [mod_names.get(i, "") for i in ids]
        snack = sum(1 for n in names if _match(n, mp.get("snacks", [])))
        r.metrics["snacks_eaten"] = float(snack)
        r.metrics["snacks_per_10"] = 10 * snack / alive_min
        powerups = sum(1 for n in names if _match(n, mp.get("powerups", []))
                       and not _match(n, mp.get("powerups_exclude", [])))
        r.metrics["powerups_taken"] = float(powerups)
        buffs = sum(1 for n in names if _match(n, mp.get("buff_containers", [])))
        if buffs:
            r.metrics["permanent_buffs"] = float(buffs)
    sm = ctx.parsed.frames.get("stat_modifier_events")
    if sm is not None and not sm.is_empty() and ctx.hero_id is not None:
        mine = sm.filter((pl.col("hero_id") == ctx.hero_id) & (pl.col("amount") > 0))
        r.metrics.setdefault("permanent_buffs", float(mine["tick"].n_unique()))
    ss = ctx.parsed.frames.get("sinners_sacrifice")
    if ss is not None and not ss.is_empty() and ctx.hero_id is not None:
        mine = ss.filter((pl.col("event") == "hit") & (pl.col("attacker_hero_id") == ctx.hero_id))
        r.metrics["sinners_hits"] = float(mine.height)
    return r


def _near_me(ctx: MatchContext, ev: pl.DataFrame, radius_m: float) -> int:
    if ev.is_empty():
        return 0
    ticks = ctx.me["tick"].to_numpy()
    idx = np.clip(np.searchsorted(ticks, ev["tick"].to_numpy()), 0, ticks.size - 1)
    ep = np.column_stack([ev["x"].to_numpy(), ev["y"].to_numpy()])
    d = np.linalg.norm(ctx.pos[idx, :2] - ep, axis=1) / UNITS_PER_M
    return int(((d <= radius_m) & ctx.alive[idx]).sum())


def _summarise(ctx: MatchContext, plays: list[Play], r: Result) -> None:
    plays.sort(key=lambda p: p.t)
    bad = [p for p in plays if p.kind == "bad"]
    good = [p for p in plays if p.kind == "good"]
    per10 = 10 / ctx.minutes
    for cid in CHECKS:
        r.metrics[f"play_{cid}"] = float(sum(1 for p in plays if p.check == cid))
    r.metrics["bad_plays_per_10"] = len(bad) * per10
    r.metrics["critical_plays_per_10"] = sum(1 for p in bad if p.severity >= 3) * per10
    r.metrics["good_plays_per_10"] = len(good) * per10
    penalty = sum(PLAY_SCORE_PENALTY.get(p.severity, 3) for p in bad) * min(1.0, 30 / ctx.minutes)
    bonus = PLAY_SCORE_BONUS * len(good) * min(1.0, 30 / ctx.minutes)
    r.metrics["play_score"] = float(np.clip(100 - penalty + bonus, 0, 100))
    r.charts["plays"] = {"rows": [p.row() for p in plays]}
