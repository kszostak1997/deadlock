"""Every metric ReplayCoach reports: label, unit, category, direction, explanation.

``better``: "high", "low" or None (descriptive only, not scored against pros).
``weight``: how much it counts in the category score (0 = shown, not scored).
``tip``: shown in the Pro gap list when the player is behind.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from .plays import CHECKS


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
    "lane": "Laning (0-10 min)",
    "economy": "Economy and farming",
    "items": "Items",
    "abilities": "Abilities",
    "movement": "Movement",
    "combat": "Combat and survival",
    "decisions": "Decision making (play checks)",
    "map": "Map pickups",
}

_M = [
    # ---- lane ------------------------------------------------------------------------------
    Metric("nw_lead_10", "Net worth lead over lane opponent at 10:00", "lane", "", weight=3,
           fmt="{:+.0f}", help="Your net worth minus your lane opponent's (average if two).",
           tip="You lose the lane economically: secure your orbs, deny theirs, and trade when "
               "their abilities are on cooldown."),
    Metric("lh_lead_10", "Last-hit lead at 10:00", "lane", "", weight=1, fmt="{:+.0f}"),
    Metric("lane_damage_share", "Lane trades won", "lane", "%", weight=2, fmt="{:.0f}",
           help="Hero damage you dealt to your lane opponents ÷ dealt + taken, 0-10 min.",
           tip="You take more than you give in lane. Trade when they last-hit, and back off "
               "when their key ability is up."),
    Metric("lane_hero_damage_per_min", "Hero damage per minute, laning", "lane", "/min",
           weight=1, fmt="{:.0f}"),
    Metric("lane_deaths", "Deaths before 10:00", "lane", "", better="low", weight=2,
           fmt="{:.0f}", tip="Dying in lane hands over the lane. Respect their kill pressure "
                             "and keep track of the enemy roamer."),
    # ---- economy ---------------------------------------------------------------------------
    Metric("souls_per_min", "Souls per minute", "economy", "/min", weight=3, fmt="{:.0f}",
           help="Net worth gained per minute over the whole match.",
           tip="Farm between fights: clear a camp or a wave on every rotation."),
    Metric("souls_per_min_lane", "Souls per minute, laning (0-10)", "lane", "/min",
           weight=2, fmt="{:.0f}", help="Net worth per minute in the first 10 minutes.",
           tip="Last-hit and secure orbs; take the jungle camp near your lane on waves' downtime."),
    Metric("souls_per_min_mid", "Souls per minute, mid game (10-25)", "economy", "/min",
           weight=2, fmt="{:.0f}", tip="After laning, keep a route: wave, camps, wave."),
    Metric("souls_per_min_late", "Souls per minute, late (25+)", "economy", "/min", fmt="{:.0f}"),
    Metric("souls_per_min_alive", "Souls per minute alive", "economy", "/min", weight=2,
           fmt="{:.0f}", help="Souls gained while alive ÷ minutes alive: farming speed with "
                              "deaths taken out.",
           tip="Your farming pace itself is slow: always be hitting a wave, camp or orb."),
    Metric("souls_per_100m", "Souls per 100 m travelled", "economy", "", weight=1,
           fmt="{:.0f}", help="Route efficiency: souls gained while alive ÷ distance walked.",
           tip="You walk a lot for little: link nearby camps and waves into one loop."),
    Metric("waves_per_min", "Waves cleared per minute (after laning)", "economy", "/min",
           weight=1, fmt="{:.2f}", help="Groups of 2+ enemy troopers killed near you.",
           tip="Catch side waves between camps; they're free souls and map pressure."),
    Metric("farm_stops_per_min", "Farm stops per minute (after laning)", "economy", "/min",
           weight=1, fmt="{:.2f}", help="Camps + waves per minute: how dense your route is."),
    Metric("nw_10", "Net worth at 10:00", "economy", "", weight=1, fmt="{:.0f}"),
    Metric("nw_20", "Net worth at 20:00", "economy", "", weight=1, fmt="{:.0f}"),
    Metric("nw_30", "Net worth at 30:00", "economy", "", weight=0, fmt="{:.0f}"),
    Metric("last_hits", "Last hits", "economy", "", weight=0, fmt="{:.0f}"),
    Metric("last_hits_per_min_lane", "Last hits per minute, laning", "lane", "/min",
           weight=1.5, fmt="{:.1f}", tip="Practice last-hitting troopers; it's the base of lane."),
    Metric("denies", "Soul denies", "economy", "", weight=0, fmt="{:.0f}"),
    Metric("denies_per_min_lane", "Denies per minute, laning", "lane", "/min", weight=1.5,
           fmt="{:.2f}", help="Orbs you shot before the enemy could secure them, first 10 min.",
           tip="Shoot enemy-side orbs after their troopers die: each deny is souls they lose."),
    Metric("denied_against", "Souls orbs denied against you (laning)", "lane", "",
           better="low", weight=1, fmt="{:.0f}",
           help="Denies by your lane opponent(s) in the first 10 minutes.",
           tip="Secure your orbs faster: stand closer to the dying trooper and shoot the orb."),
    Metric("lane_trooper_share", "Lane trooper share", "lane", "%", weight=1, fmt="{:.0f}",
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
    Metric("deaths_outnumbered", "Deaths while outnumbered", "combat", "", better="low",
           weight=1.5, fmt="{:.0f}",
           help="More living enemies than allies (you included) within 25 m when you died.",
           tip="You take fights you can't win. Check the minimap and wait for your team."),
    Metric("objective_damage_per_min", "Objective damage per minute", "combat", "/min",
           weight=1, fmt="{:.0f}"),
    Metric("teamfight_presence", "Teamfight presence", "combat", "%", weight=1, fmt="{:.0f}",
           help="Share of teamfights you took part in."),
]

# Definitions for metrics whose label alone doesn't say exactly how they're measured.
_HELP = {
    "lh_lead_10": "Your last hits minus your lane opponent's (average if two) at 10:00.",
    "lane_hero_damage_per_min": "Hero damage you dealt to your lane opponents per minute, "
                                "0-10 min.",
    "lane_deaths": "Times you died before 10:00.",
    "souls_per_min_mid": "Net worth gained per minute between 10:00 and 25:00.",
    "souls_per_min_late": "Net worth gained per minute after 25:00.",
    "nw_10": "Net worth (spent + unspent souls) at 10:00.",
    "nw_20": "Net worth at 20:00.",
    "nw_30": "Net worth at 30:00.",
    "last_hits": "Troopers and neutrals you last-hit, whole match.",
    "last_hits_per_min_lane": "Last hits per minute in the first 10 minutes.",
    "denies": "Enemy soul orbs you shot first, whole match.",
    "share_lane": "Share of your souls from lane troopers (game's own soul-source totals).",
    "share_jungle": "Share of your souls from neutral camps.",
    "share_heroes": "Share of your souls from hero kills and assists.",
    "share_objectives": "Share of your souls from objectives, bosses and team bonuses.",
    "share_other": "Share of your souls from the urn, crates and anything else.",
    "camps_per_min": "Neutral camps you cleared per minute after 10:00. A camp = neutral "
                     "deaths within 15 m of you, 12 s and 20 m of each other.",
    "avg_unspent": "Average souls in your pocket while alive.",
    "souls_lost_on_death": "Unspent souls you held at the moment of each death, averaged.",
    "shop_bank_s": "Seconds standing in a shop while holding 3,000+ unspent souls.",
    "items_bought": "Items purchased, whole match.",
    "items_sold": "Items sold back, whole match.",
    "first_t3_min": "Minute your first tier-3 item was completed.",
    "first_t4_min": "Minute your first tier-4 item was completed.",
    "active_items_owned": "Items with an active you owned at any point.",
    "active_uses_per_10": "Active item uses per 10 minutes of ownership, summed over "
                          "your active items.",
    "died_with_active_ready": "Deaths where an active item you owned was off cooldown.",
    "ability_casts_per_10": "Hero ability casts per 10 minutes of match time (movement "
                            "abilities and items not counted).",
    "ult_casts": "Ultimate casts.",
    "ult_ready_unused_s": "Average seconds your ultimate was off cooldown before you used it.",
    "died_with_ult_ready": "Deaths with your ultimate off cooldown.",
    "dashes_per_min": "Ground dashes per minute alive.",
    "air_dashes_per_min": "Dashes started in the air per minute alive.",
    "slides_per_min": "Slides per minute alive.",
    "jumps_per_min": "Jumps and wall jumps per minute alive.",
    "mantles_per_min": "Mantles (climbing ledges) per minute alive.",
    "zipline_pct": "Share of alive time riding ziplines (on a zipline path and moving fast).",
    "zipline_trips": "Separate zipline rides of 2 s or more.",
    "kills": "Hero kills.",
    "deaths": "Deaths.",
    "assists": "Assists.",
    "deaths_per_10": "Deaths per 10 minutes of match time.",
    "hero_damage_per_min": "Damage to enemy heroes per minute.",
    "kill_participation": "Your kills + assists ÷ your team's kills.",
    "time_dead_pct": "Share of the match spent waiting to respawn.",
    "objective_damage_per_min": "Damage to guardians, walkers, shrines and the patron per "
                                "minute.",
}
# ---- decisions: one summary score plus a count per play check ------------------------------
_M += [
    Metric("play_score", "Play score", "decisions", "", weight=3, fmt="{:.0f}",
           help="100 minus points for each bad play (3 minor, 6 major, 10 critical) plus 3 "
                "per good play, scaled to a 30-minute match, 0-100.",
           tip="Open the Plays timeline: each red line is a moment to rewatch."),
    Metric("bad_plays_per_10", "Bad plays per 10 min", "decisions", "/10min", better="low",
           weight=2, fmt="{:.1f}", help="Every bad play the checks found, per 10 minutes."),
    Metric("critical_plays_per_10", "Critical mistakes per 10 min", "decisions", "/10min",
           better="low", weight=2, fmt="{:.2f}",
           help="Bad plays of the highest severity (e.g. died low with a save ready).",
           tip="You die with the tool that would have saved you still up. Bind defensive "
               "items and save abilities where you can hit them mid-fight."),
    Metric("good_plays_per_10", "Good plays per 10 min", "decisions", "/10min", weight=1,
           fmt="{:.1f}", help="Multi-kills, clutch survivals, saves, objectives, urn deliveries."),
]
_KEY_CHECKS = {"died_save_ready", "died_defensive_ready", "lifeswap_bad_trade",
               "greedy_low_hp_death", "died_escape_ready"}
_M += [Metric(f"play_{c.id}", c.label, "decisions", "",
              better="low" if c.kind == "bad" else "high",
              weight=0.5 if c.id in _KEY_CHECKS else 0, fmt="{:.0f}",
              help=f"Times this happened in the match ({'bad' if c.kind == 'bad' else 'good'} "
                   f"play, severity {c.severity}).", tip=c.tip)
       for c in CHECKS.values()]
# ---- map pickups ---------------------------------------------------------------------------
_M += [
    Metric("crates_per_10", "Crates broken per 10 min alive", "map", "/10min", weight=1,
           fmt="{:.1f}", help="Crates, Tough Crates and other loot props broken within 5 m of "
                              "you, per 10 minutes alive.",
           tip="Crates on your farming route are free souls and powerups: break them as you "
               "pass, and learn the chest routes near your lane."),
    Metric("crates_broken", "Crates broken", "map", "", weight=0, fmt="{:.0f}"),
    Metric("snacks_per_10", "Healing Snacks per 10 min alive", "map", "/10min", weight=1,
           fmt="{:.1f}", help="Healing Snacks (bats) eaten per 10 minutes alive.",
           tip="Grab Healing Snacks on the way back to lane instead of walking to base."),
    Metric("snacks_eaten", "Healing Snacks eaten", "map", "", weight=0, fmt="{:.0f}"),
    Metric("powerups_taken", "Crate powerups taken", "map", "", weight=0.5, fmt="{:.0f}",
           help="Gun, spirit, movement, survival, soul and refresh powerups picked up."),
    Metric("permanent_buffs", "Permanent buffs collected", "map", "", weight=1, fmt="{:.0f}",
           help="Buff Containers (former golden statues) and other permanent stat pickups.",
           tip="Buff Containers give permanent stats: take the ones on your side every time "
               "they're up."),
    Metric("sinners_hits", "Sinner's Sacrifice hits", "map", "", weight=0, fmt="{:.0f}"),
]
_M = [replace(m, help=m.help or _HELP.get(m.id, "")) for m in _M]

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
