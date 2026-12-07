"""Every metric ReplayCoach reports: label, unit, category, direction, explanation.

``better``: "high", "low" or None (descriptive only, not scored against pros).
``weight``: how much it counts in the category score (0 = shown, not scored).
``tip``: shown in the Pro gap list when the player is behind.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Metric:
    id: str
    label: str
    category: str
    unit: str = ""
    better: str | None = "high"
    weight: float = 1.0
    fmt: str = "{:.1f}"
    help: str = ""
    tip: str = ""


CATEGORIES = {
    "economy": "Economy and farming",
    "items": "Items",
    "abilities": "Abilities",
    "movement": "Movement",
    "combat": "Combat and survival",
}

_M = [
    # ---- economy ---------------------------------------------------------------------------
    Metric("souls_per_min", "Souls per minute", "economy", "/min", weight=3, fmt="{:.0f}",
           help="Net worth gained per minute over the whole match.",
           tip="Farm between fights: clear a camp or a wave on every rotation."),
    Metric("souls_per_min_lane", "Souls per minute, laning (0-10)", "economy", "/min",
           weight=2, fmt="{:.0f}", help="Net worth per minute in the first 10 minutes.",
           tip="Last-hit and secure orbs; take the jungle camp near your lane on waves' downtime."),
    Metric("souls_per_min_mid", "Souls per minute, mid game (10-25)", "economy", "/min",
           weight=2, fmt="{:.0f}", tip="After laning, keep a route: wave, camps, wave."),
    Metric("souls_per_min_late", "Souls per minute, late (25+)", "economy", "/min", fmt="{:.0f}"),
    Metric("nw_10", "Net worth at 10:00", "economy", "", weight=1, fmt="{:.0f}"),
    Metric("nw_20", "Net worth at 20:00", "economy", "", weight=1, fmt="{:.0f}"),
    Metric("nw_30", "Net worth at 30:00", "economy", "", weight=0, fmt="{:.0f}"),
    Metric("last_hits", "Last hits", "economy", "", weight=0, fmt="{:.0f}"),
    Metric("last_hits_per_min_lane", "Last hits per minute, laning", "economy", "/min",
           weight=1.5, fmt="{:.1f}", tip="Practice last-hitting troopers; it's the base of lane."),
    Metric("denies", "Soul denies", "economy", "", weight=0, fmt="{:.0f}"),
    Metric("denies_per_min_lane", "Denies per minute, laning", "economy", "/min", weight=1.5,
           fmt="{:.2f}", help="Orbs you shot before the enemy could secure them, first 10 min.",
           tip="Shoot enemy-side orbs after their troopers die: each deny is souls they lose."),
    Metric("denied_against", "Souls orbs denied against you (laning)", "economy", "",
           better="low", weight=1, fmt="{:.0f}",
           help="Denies by your lane opponent(s) in the first 10 minutes.",
           tip="Secure your orbs faster: stand closer to the dying trooper and shoot the orb."),
    Metric("lane_trooper_share", "Lane trooper share", "economy", "%", weight=1, fmt="{:.0f}",
           help="Your last hits ÷ enemy troopers that died near you during laning."),
    Metric("farm_uptime", "Farming uptime", "economy", "%", weight=1.5, fmt="{:.0f}",
           help="Share of alive time with soul income in the surrounding 10 s.",
           tip="Less walking around empty-handed: path through camps and waves."),
    Metric("idle_min", "Idle time (alive, no income, no fight)", "economy", "min", better="low",
           weight=1.5, fmt="{:.1f}", help="Sum of gaps over 20 s with no souls and no fighting.",
           tip="Long empty stretches: always have the next camp or wave in mind."),
    Metric("share_lane", "Souls from lane troopers", "economy", "%", better=None, weight=0,
           fmt="{:.0f}"),
    Metric("share_jungle", "Souls from neutral camps", "economy", "%", better=None, weight=0,
           fmt="{:.0f}"),
    Metric("share_heroes", "Souls from heroes", "economy", "%", better=None, weight=0,
           fmt="{:.0f}"),
    Metric("share_objectives", "Souls from objectives and bosses", "economy", "%", better=None,
           weight=0, fmt="{:.0f}"),
    Metric("share_other", "Souls from urn, crates and other", "economy", "%", better=None,
           weight=0, fmt="{:.0f}"),
    Metric("camps_per_min", "Neutral camps cleared per minute (after laning)", "economy",
           "/min", weight=1, fmt="{:.2f}", tip="Weave camps into rotations after 10:00."),
    Metric("camp_transit_s", "Walk time between camps", "economy", "s", better="low",
           weight=0.5, fmt="{:.0f}", help="Average gap between consecutive camp clears (< 60 s).",
           tip="Plan a tighter jungle route; use ziplines and dashes between camps."),
    Metric("avg_unspent", "Average unspent souls (alive)", "economy", "", better="low",
           weight=1, fmt="{:.0f}",
           tip="Spend souls when you pass a shop; unspent souls are power you don't have."),
    Metric("souls_lost_on_death", "Unspent souls held at death (avg)", "economy", "",
           better="low", weight=1, fmt="{:.0f}", tip="Buy before risky plays."),
    Metric("shop_bank_s", "Seconds in shop holding 3k+ souls", "economy", "s", better="low",
           weight=0.5, fmt="{:.0f}"),
    # ---- items -----------------------------------------------------------------------------
    Metric("items_bought", "Items bought", "items", "", better=None, weight=0, fmt="{:.0f}"),
    Metric("items_sold", "Items sold", "items", "", better="low", weight=0.3, fmt="{:.0f}"),
    Metric("first_t3_min", "First tier-3 item", "items", "min", better="low", weight=1,
           fmt="{:.1f}", tip="Faster farm or a tighter build gets your first T3 online sooner."),
    Metric("first_t4_min", "First tier-4 item", "items", "min", better="low", weight=1,
           fmt="{:.1f}"),
    Metric("active_items_owned", "Active items owned", "items", "", better=None, weight=0,
           fmt="{:.0f}"),
    Metric("active_uses_per_10", "Active item uses per 10 min", "items", "/10min", weight=2,
           fmt="{:.1f}", tip="Use your actives in every fight; they do nothing on cooldown-ready."),
    Metric("active_cd_eff", "Active item cooldown efficiency", "items", "%", weight=2,
           fmt="{:.0f}",
           help="Uses ÷ the most uses possible while you owned the item and were alive.",
           tip="You're sitting on active items. Bind them to keys you can reach mid-fight."),
    Metric("died_with_active_ready", "Deaths with an active item ready", "items", "",
           better="low", weight=1.5, fmt="{:.0f}",
           tip="You died with an active item unused. Pop defensives (e.g. Metal Skin, "
               "Debuff Remover) earlier."),
    # ---- abilities -------------------------------------------------------------------------
    Metric("ability_casts_per_10", "Ability casts per 10 min", "abilities", "/10min",
           weight=1.5, fmt="{:.1f}"),
    Metric("ability_cd_eff", "Ability cooldown efficiency", "abilities", "%", weight=2,
           fmt="{:.0f}", help="Casts ÷ the most casts possible while alive (non-ultimate).",
           tip="Your abilities sit ready too long. Use them on waves and camps between fights."),
    Metric("ult_casts", "Ultimate casts", "abilities", "", better=None, weight=0, fmt="{:.0f}"),
    Metric("ult_ready_unused_s", "Avg time ultimate sat ready", "abilities", "s", better="low",
           weight=1, fmt="{:.0f}"),
    Metric("died_with_ult_ready", "Deaths with ultimate ready", "abilities", "", better="low",
           weight=1.5, fmt="{:.0f}",
           tip="You died with your ultimate up. Commit it earlier in fights."),
    # ---- movement --------------------------------------------------------------------------
    Metric("dashes_per_min", "Dashes per minute", "movement", "/min", weight=1, fmt="{:.1f}",
           tip="Dash more: it's free speed between camps and dodges in fights."),
    Metric("air_dashes_per_min", "Air dashes per minute", "movement", "/min", weight=0.5,
           fmt="{:.1f}"),
    Metric("slides_per_min", "Slides per minute", "movement", "/min", weight=0.5, fmt="{:.1f}"),
    Metric("jumps_per_min", "Jumps per minute", "movement", "/min", weight=0.3, fmt="{:.1f}"),
    Metric("mantles_per_min", "Mantles per minute", "movement", "/min", better=None, weight=0,
           fmt="{:.1f}"),
    Metric("dash_jumps", "Dash-jumps", "movement", "", weight=1, fmt="{:.0f}",
           help="Jump within 0.4 s after a dash (carries dash speed into the air).",
           tip="Practice dash-jump: dash, then jump right away to keep the speed."),
    Metric("slide_jumps", "Slide-jumps", "movement", "", weight=0.7, fmt="{:.0f}",
           help="Jump within 0.4 s after starting a slide."),
    Metric("dash_slides", "Dash-slides", "movement", "", weight=0.5, fmt="{:.0f}",
           help="Slide within 0.4 s after a dash."),
    Metric("longest_chain", "Longest movement chain", "movement", "moves", weight=0.5,
           fmt="{:.0f}", help="Most movement techs chained with < 0.8 s between them."),
    Metric("tech_per_min", "Movement techs per minute", "movement", "/min", weight=1.5,
           fmt="{:.1f}", help="Dash-jumps + slide-jumps + dash-slides per minute."),
    Metric("zipline_pct", "Time on ziplines", "movement", "%", better=None, weight=0,
           fmt="{:.1f}"),
    Metric("zipline_trips", "Zipline trips", "movement", "", better=None, weight=0, fmt="{:.0f}"),
    Metric("move_speed_ooc", "Move speed out of combat", "movement", "m/s", weight=1.5,
           fmt="{:.2f}", help="Average horizontal speed while alive and not fighting.",
           tip="Rotate faster: sprint, dash and zipline instead of walking."),
    Metric("path_efficiency", "Rotation path efficiency", "movement", "%", weight=1,
           fmt="{:.0f}", help="Straight-line ÷ walked distance between farm stops."),
    Metric("respawn_to_action_s", "Respawn to first action", "movement", "s", better="low",
           weight=1, fmt="{:.0f}", help="From respawn to your first souls or hero damage.",
           tip="After respawning, take the zipline straight to a wave or camp."),
    # ---- combat ----------------------------------------------------------------------------
    Metric("kills", "Kills", "combat", "", better=None, weight=0, fmt="{:.0f}"),
    Metric("deaths", "Deaths", "combat", "", better="low", weight=0, fmt="{:.0f}"),
    Metric("assists", "Assists", "combat", "", better=None, weight=0, fmt="{:.0f}"),
    Metric("deaths_per_10", "Deaths per 10 min", "combat", "/10min", better="low", weight=2,
           fmt="{:.1f}", tip="Die less: every death costs souls, map control and tempo."),
    Metric("hero_damage_per_min", "Hero damage per minute", "combat", "/min", weight=2,
           fmt="{:.0f}"),
    Metric("kill_participation", "Kill participation", "combat", "%", weight=1.5, fmt="{:.0f}"),
    Metric("time_dead_pct", "Time spent dead", "combat", "%", better="low", weight=1.5,
           fmt="{:.1f}"),
    Metric("isolated_deaths", "Isolated deaths", "combat", "", better="low", weight=1.5,
           fmt="{:.0f}", help="Deaths with no living ally within 25 m.",
           tip="You get caught alone. Farm the side of the map your team is on."),
    Metric("objective_damage_per_min", "Objective damage per minute", "combat", "/min",
           weight=1, fmt="{:.0f}"),
    Metric("teamfight_presence", "Teamfight presence", "combat", "%", weight=1, fmt="{:.0f}",
           help="Share of teamfights you took part in."),
]

METRICS: dict[str, Metric] = {m.id: m for m in _M}


def by_category() -> dict[str, list[Metric]]:
    out: dict[str, list[Metric]] = {k: [] for k in CATEGORIES}
    for m in _M:
        out[m.category].append(m)
    return out


def fmt(metric_id: str, value: float | None) -> str:
    if value is None:
        return "–"
    m = METRICS.get(metric_id)
    s = (m.fmt if m else "{:.2f}").format(value)
    return f"{s}{'%' if m and m.unit == '%' else ''}"
