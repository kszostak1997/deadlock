# Analysis criteria

What ReplayCoach and AimCoach measure, exactly how, and how a result becomes advice. The code
is the source of truth for numbers (`replaycoach/analysis/catalog.py`,
`aimcoach/analysis/catalog.py`, `aimcoach/analysis/motor.py`); this document explains them.

Status words: **built** (in the code, tested on synthetic data), **next** (defined here, not
built yet), **verify** (depends on something the cloud sandbox couldn't check on a real replay).
Nothing has been run on a real Deadlock replay yet; the first real run is the "Verify" lists.

## Principles

1. **Compare like with like.** Every scored number is compared with pro games on the same
   hero when there are at least 5 samples, otherwise with all pro games (at least 8).
2. **Rates, not totals.** Totals depend on match length, so scored metrics are per minute,
   per 10 minutes, per alive minute or at a fixed time (10:00, 20:00).
3. **Phases.** Laning is 0-10 min, mid game 10-25, late 25+. Lane metrics only use 0-10.
4. **Alive time.** Farming, movement and casting rates divide by time alive, so dying a lot
   doesn't also make your farming look worse twice.
5. **Few, explained gaps.** A report shows every number, but the advice is at most three gaps,
   each with a concrete tip. Across games, a gap that repeats outranks one bad game.
6. **Mouse-only aim numbers are estimates.** Without a replay the aim target is inferred, so
   those results need more samples and carry lower confidence than replay-based ones.

---

# ReplayCoach

## Conventions (built)

| Term | Definition |
| --- | --- |
| Match time | Seconds since the game-start tick (`game_start_tick`), not since the demo began. |
| Net worth | `gold_net_worth`, or unspent + spent souls when missing. |
| Near me | Within 15 m of my position at that tick, while I'm alive. |
| In a fight | Within 5 s of hero-vs-hero damage that I dealt or took. |
| Camp | Neutral deaths near me, within 12 s and 20 m of each other. |
| Wave | 2+ enemy trooper deaths near me, within 8 s of each other. |
| Isolated death | No living ally within 25 m. |
| Outnumbered death | More living enemies than allies (me included) within 25 m. |
| Teleport | A position jump over 15 m in one tick (respawn, teleporter), never counted as walking. |
| Lane opponent | Enemy players with the same `start_lane` as me. |
| Units | 1 m = 39.37 world units (Source default). **verify** |

## Metrics (built)

Weight is how much the metric counts in its category score; 0 = shown but not scored.

### Laning (0-10 min)

| Metric | Definition | Better | Weight |
| --- | --- | --- | --- |
| Net worth lead over lane opponent at 10:00 *(new)*<br>`nw_lead_10` | Your net worth minus your lane opponent's (average if two). | higher | 3 |
| Last-hit lead at 10:00 *(new)*<br>`lh_lead_10` | Your last hits minus your lane opponent's (average if two) at 10:00. | higher | 1 |
| Lane trades won *(new)*<br>`lane_damage_share` | Hero damage you dealt to your lane opponents ÷ dealt + taken, 0-10 min. | higher | 2 |
| Hero damage per minute, laning *(new)*<br>`lane_hero_damage_per_min` | Hero damage you dealt to your lane opponents per minute, 0-10 min. | higher | 1 |
| Deaths before 10:00 *(new)*<br>`lane_deaths` | Times you died before 10:00. | lower | 2 |
| Souls per minute, laning (0-10)<br>`souls_per_min_lane` | Net worth per minute in the first 10 minutes. | higher | 2 |
| Last hits per minute, laning<br>`last_hits_per_min_lane` | Last hits per minute in the first 10 minutes. | higher | 1.5 |
| Denies per minute, laning<br>`denies_per_min_lane` | Orbs you shot before the enemy could secure them, first 10 min. | higher | 1.5 |
| Souls orbs denied against you (laning)<br>`denied_against` | Denies by your lane opponent(s) in the first 10 minutes. | lower | 1 |
| Lane trooper share<br>`lane_trooper_share` | Your last hits ÷ enemy troopers that died near you during laning. | higher | 1 |

### Economy and farming

| Metric | Definition | Better | Weight |
| --- | --- | --- | --- |
| Souls per minute<br>`souls_per_min` | Net worth gained per minute over the whole match. | higher | 3 |
| Souls per minute, mid game (10-25)<br>`souls_per_min_mid` | Net worth gained per minute between 10:00 and 25:00. | higher | 2 |
| Souls per minute, late (25+)<br>`souls_per_min_late` | Net worth gained per minute after 25:00. | higher | 1 |
| Souls per minute alive *(new)*<br>`souls_per_min_alive` | Souls gained while alive ÷ minutes alive: farming speed with deaths taken out. | higher | 2 |
| Souls per 100 m travelled *(new)*<br>`souls_per_100m` | Route efficiency: souls gained while alive ÷ distance walked. | higher | 1 |
| Waves cleared per minute (after laning) *(new)*<br>`waves_per_min` | Groups of 2+ enemy troopers killed near you. | higher | 1 |
| Farm stops per minute (after laning) *(new)*<br>`farm_stops_per_min` | Camps + waves per minute: how dense your route is. | higher | 1 |
| Net worth at 10:00<br>`nw_10` | Net worth (spent + unspent souls) at 10:00. | higher | 1 |
| Net worth at 20:00<br>`nw_20` | Net worth at 20:00. | higher | 1 |
| Net worth at 30:00<br>`nw_30` | Net worth at 30:00. | higher | 0 |
| Last hits<br>`last_hits` | Troopers and neutrals you last-hit, whole match. | higher | 0 |
| Soul denies<br>`denies` | Enemy soul orbs you shot first, whole match. | higher | 0 |
| Farming uptime<br>`farm_uptime` | Share of alive time with soul income in the surrounding 10 s. | higher | 1.5 |
| Idle time (alive, no income, no fight)<br>`idle_min` | Sum of gaps over 20 s with no souls and no fighting. | lower | 1.5 |
| Souls from lane troopers<br>`share_lane` | Share of your souls from lane troopers (game's own soul-source totals). | shown only | 0 |
| Souls from neutral camps<br>`share_jungle` | Share of your souls from neutral camps. | shown only | 0 |
| Souls from heroes<br>`share_heroes` | Share of your souls from hero kills and assists. | shown only | 0 |
| Souls from objectives and bosses<br>`share_objectives` | Share of your souls from objectives, bosses and team bonuses. | shown only | 0 |
| Souls from urn, crates and other<br>`share_other` | Share of your souls from the urn, crates and anything else. | shown only | 0 |
| Neutral camps cleared per minute (after laning)<br>`camps_per_min` | Neutral camps you cleared per minute after 10:00. A camp = neutral deaths within 15 m of you, 12 s and 20 m of each other. | higher | 1 |
| Walk time between camps<br>`camp_transit_s` | Average gap between consecutive camp clears (< 60 s). | lower | 0.5 |
| Average unspent souls (alive)<br>`avg_unspent` | Average souls in your pocket while alive. | lower | 1 |
| Unspent souls held at death (avg)<br>`souls_lost_on_death` | Unspent souls you held at the moment of each death, averaged. | lower | 1 |
| Seconds in shop holding 3k+ souls<br>`shop_bank_s` | Seconds standing in a shop while holding 3,000+ unspent souls. | lower | 0.5 |

### Items

| Metric | Definition | Better | Weight |
| --- | --- | --- | --- |
| Items bought<br>`items_bought` | Items purchased, whole match. | shown only | 0 |
| Items sold<br>`items_sold` | Items sold back, whole match. | lower | 0.3 |
| First tier-3 item<br>`first_t3_min` | Minute your first tier-3 item was completed. | lower | 1 |
| First tier-4 item<br>`first_t4_min` | Minute your first tier-4 item was completed. | lower | 1 |
| Active items owned<br>`active_items_owned` | Items with an active you owned at any point. | shown only | 0 |
| Active item uses per 10 min<br>`active_uses_per_10` | Active item uses per 10 minutes of ownership, summed over your active items. | higher | 2 |
| Active item cooldown efficiency<br>`active_cd_eff` | Uses ÷ the most uses possible while you owned the item and were alive. | higher | 2 |
| Deaths with an active item ready<br>`died_with_active_ready` | Deaths where an active item you owned was off cooldown. | lower | 1.5 |

### Abilities

| Metric | Definition | Better | Weight |
| --- | --- | --- | --- |
| Ability casts per 10 min<br>`ability_casts_per_10` | Hero ability casts per 10 minutes of match time (movement abilities and items not counted). | higher | 1.5 |
| Ability cooldown efficiency<br>`ability_cd_eff` | Casts ÷ the most casts possible while alive (non-ultimate). | higher | 2 |
| Ultimate casts<br>`ult_casts` | Ultimate casts. | shown only | 0 |
| Avg time ultimate sat ready<br>`ult_ready_unused_s` | Average seconds your ultimate was off cooldown before you used it. | lower | 1 |
| Deaths with ultimate ready<br>`died_with_ult_ready` | Deaths with your ultimate off cooldown. | lower | 1.5 |

### Movement

| Metric | Definition | Better | Weight |
| --- | --- | --- | --- |
| Dashes per minute<br>`dashes_per_min` | Ground dashes per minute alive. | higher | 1 |
| Air dashes per minute<br>`air_dashes_per_min` | Dashes started in the air per minute alive. | higher | 0.5 |
| Slides per minute<br>`slides_per_min` | Slides per minute alive. | higher | 0.5 |
| Jumps per minute<br>`jumps_per_min` | Jumps and wall jumps per minute alive. | higher | 0.3 |
| Mantles per minute<br>`mantles_per_min` | Mantles (climbing ledges) per minute alive. | shown only | 0 |
| Dash-jumps<br>`dash_jumps` | Jump within 0.4 s after a dash (carries dash speed into the air). | higher | 1 |
| Slide-jumps<br>`slide_jumps` | Jump within 0.4 s after starting a slide. | higher | 0.7 |
| Dash-slides<br>`dash_slides` | Slide within 0.4 s after a dash. | higher | 0.5 |
| Longest movement chain<br>`longest_chain` | Most movement techs chained with < 0.8 s between them. | higher | 0.5 |
| Movement techs per minute<br>`tech_per_min` | Dash-jumps + slide-jumps + dash-slides per minute. | higher | 1.5 |
| Time on ziplines<br>`zipline_pct` | Share of alive time riding ziplines (on a zipline path and moving fast). | shown only | 0 |
| Zipline trips<br>`zipline_trips` | Separate zipline rides of 2 s or more. | shown only | 0 |
| Move speed out of combat<br>`move_speed_ooc` | Average horizontal speed while alive and not fighting. | higher | 1.5 |
| Rotation path efficiency<br>`path_efficiency` | Straight-line ÷ walked distance between farm stops. | higher | 1 |
| Respawn to first action<br>`respawn_to_action_s` | From respawn to your first souls or hero damage. | lower | 1 |

### Combat and survival

| Metric | Definition | Better | Weight |
| --- | --- | --- | --- |
| Kills<br>`kills` | Hero kills. | shown only | 0 |
| Deaths<br>`deaths` | Deaths. | lower | 0 |
| Assists<br>`assists` | Assists. | shown only | 0 |
| Deaths per 10 min<br>`deaths_per_10` | Deaths per 10 minutes of match time. | lower | 2 |
| Hero damage per minute<br>`hero_damage_per_min` | Damage to enemy heroes per minute. | higher | 2 |
| Kill participation<br>`kill_participation` | Your kills + assists ÷ your team's kills. | higher | 1.5 |
| Time spent dead<br>`time_dead_pct` | Share of the match spent waiting to respawn. | lower | 1.5 |
| Isolated deaths<br>`isolated_deaths` | Deaths with no living ally within 25 m. | lower | 1.5 |
| Deaths while outnumbered *(new)*<br>`deaths_outnumbered` | More living enemies than allies (you included) within 25 m when you died. | lower | 1.5 |
| Objective damage per minute<br>`objective_damage_per_min` | Damage to guardians, walkers, shrines and the patron per minute. | higher | 1 |
| Teamfight presence<br>`teamfight_presence` | Share of teamfights you took part in. | higher | 1 |

## Scoring (built)

1. **Percentile vs pros.** For each scored metric: the share of pro samples (same hero when
   there are 5+, else all heroes with 8+) that your value beats; ties count half. For
   "lower is better" metrics it's flipped, so 100 always means better than every pro sample.
2. **Category score** = weight-averaged percentile of the category's metrics.
   **Overall** = mean of the category scores.
3. **Pro gap (one match):** scored metrics under the 35th percentile, ranked by
   (35 − percentile) × weight. The top three are shown with their tips.
4. **Focus areas (last 10 games, Trends page):** per metric, the median percentile over your
   analysed games (3+ games needed) and how many of them were a gap. Priority =
   (35 − median) × weight × share of games that were a gap. A weakness that shows up every
   game beats one bad game.
5. **Pro samples** come from the Night Shift roster (league games and recent pubs of each pro's
   accounts), analysed with exactly the same code. Pro games from the last 30 days are fetched,
   and samples older than 90 days are left out of comparisons, so old patches age out.

## Play checks (built)

Code: `replaycoach/analysis/plays.py`. Hero and item knowledge: `replaycoach/analysis/play_rules.toml`
(edit it without touching code). Each check emits timestamped plays shown on the report's
**Plays** timeline with a one-line explanation and a tip, and a count metric `play_<id>`.

Thresholds: low HP = under 35 % of max health, critical = under 12 %, a fight = hero damage
to or from you with gaps under 5 s.

| Check | Kind (severity) | Fires when |
| --- | --- | --- |
| `died_save_ready` | bad (3) | You died after being under 35 % HP in the last 10 s, and a "save" ability (Soul Exchange, Frozen Shelter, Shadow Transformation, Stone Form, Bloodletting…) was ready and unused. |
| `died_defensive_ready` | bad (3) | You died with a defensive item ready and unused for 10 s (Metal Skin, Debuff Remover, Ethereal Shift, Divine Barrier, Unstoppable, Return Fire, Spellshield…). |
| `died_escape_ready` | bad (2) | Died with an escape ready (Warp Stone, Majestic Leap, Phantom Strike, Smoke Bomb, Flight, Burrow…). |
| `died_heal_ready` | bad (2) | Died with a heal ready (Healing Rite, Healing Nova, Rescue Beam, Restorative Locket, Frozen Shelter…). |
| `died_ult_in_lost_fight` | bad (2) | A fight of 4 s+ that you died in (or 2+ allies did), with your ultimate ready from the start and never cast. |
| `greedy_low_hp_death` | bad (2) | 4 s+ under 35 % HP in the 10 s before dying, not at a regen zone, and not moving towards base. |
| `died_under_tower` | bad (2) | Died within 25 m of a standing enemy guardian/walker. |
| `died_holding_souls` | bad (1) | Died holding 3,000+ unspent souls. |
| `quick_redeath` | bad (1) | Died again within 45 s of respawning. |
| `repeat_killer` | bad (1) | The same enemy killed you 3+ times. |
| `urn_lost` | bad (2) | You dropped the urn (died carrying it). |
| `lifeswap_bad_trade` | bad (2) | A life-swap ultimate (Soul Exchange) cast while your HP share was higher: your HP fraction fell 15+ points in the second after the cast. |
| `ult_whiff` | bad (1) | A damage ultimate with no hero damage from you in the next 6 s (utility ultimates skipped). |
| `abilities_idle` | bad (1) | An ability ready, unused, alive and out of fights for 90 s+ (top 3 per match). |
| `defensive_unused_big_hit` | bad (1) | You lost 50 %+ HP in a fight you survived with a defensive item ready and unused. |
| `multi_kill` | good | 2+ kills within 8 s of each other. |
| `clutch_survival` | good | Survived a fight after dropping under 12 % HP. |
| `save_used_well` | good | Used a save ability or defensive item under 35 % HP and lived 8 s+. |
| `objective_taken` | good | An enemy objective died within 30 m of you. |
| `urn_delivered` | good | You delivered the urn. |

**Summary metrics (category "Decision making"):** `play_score` = 100 − (3 / 6 / 10 per minor /
major / critical bad play) + 3 per good play, penalties scaled to a 30-minute match, clamped
0-100. Also `bad_plays_per_10`, `critical_plays_per_10`, `good_plays_per_10`. All are compared
with pros on the same hero like every other metric.

**Map pickups (category "Map pickups"):** `crates_per_10` / `crates_broken` (breakable props
whose name has crate, box_multi, item_container, barrel, vase, jar… broken within 5 m of you),
`snacks_per_10` / `snacks_eaten` (Healing Snack modifier `citadel_pickup_health_float_in_world/regen`
applied to you), `powerups_taken` (crate powerups `*_powerup_pickup`), `permanent_buffs` (Buff
Container `*_permanent_pickup` modifiers, else permanent stat increases), `sinners_hits`.

New boon datasets parsed for this: `breakables`, `active_modifiers`, `stat_modifier_events`,
`mid_boss`, `sinners_sacrifice`; modifier names go to `names.json` → `modifiers`.

## Next criteria (defined, not built)

| Area | Criterion | Definition |
| --- | --- | --- |
| Items | Build overlap with pros | Share of your first 6 completed items that are in the pro top-10 most bought for that hero (from benchmark item purchases). |
| Items | Core item timing | Minute of each item the pros most often build first on that hero, vs the pro median minute. |
| Items | Sell-back waste | Souls lost to selling (cost − sell value) per match. |
| Abilities | Casts in fights | Share of ability casts inside fight windows vs on waves/camps; compared per hero, since some heroes farm with abilities. |
| Abilities | Ultimate value | Hero damage and kills within 5 s after each ultimate cast. |
| Combat | Damage taken per death | Hero damage taken between respawn and death: low values mean dying without a fight. |
| Combat | Trade efficiency | Hero damage dealt ÷ taken in every fight window, whole match. |
| Combat | Death positions | Deaths beyond your team's furthest standing guardian in that lane (overextending). Needs objective positions from the replay. |
| Objectives | Objective participation | Present (within 30 m) when your team kills a guardian, walker, shrine, mid boss or urn. |
| Map | Side of the map | Share of farm time on the same half of the map as most of your team after 10:00. |
| Benchmark | Rank baseline | Second baseline from deadlock-api's player-stats metrics for your rank tier, so the report can say "pro level" and "your rank" side by side. |
| Benchmark | Game state | Split pro samples by winning/losing at 20:00, and compare you with pros in the same state. |

## Verify on the first real replay

- boon's names for movement abilities (dash, air dash, slide, mantle, wall jump) and the
  `slot` values of item actives; whether `ability_ticks` reports every dash charge.
- `steam_id` in boon frames: SteamID64 or account id (both are matched).
- Cooldown times are game time = tick ÷ tick rate (the `game_time_offset` knob exists).
- World units per metre.
- `damage` frame: attacker/victim hero ids and `damage` per hit, so lane trades are right.
- `trooper_deaths`: `team_num` is the trooper's team, so "enemy trooper" is right.
- Metadata JSON shape for the quick report.
- Play checks: which internal ability is each hero's "save" or escape (rules marked (?) in
  `play_rules.toml`: Viscous Cube, Abrams Siphon Life, Dynamo Quantum Entanglement); whether a
  Healing Snack really applies `citadel_pickup_health_float_in_world/regen`; whether crates are
  broken by the player standing within 5 m (breakables have no attacker); `urn` "dropped" on
  death; health/max_health present in `player_ticks`.

---

# AimCoach

## Mouse-only analysis (built)

Runs on every recorded session right after it ends, and again once a replay is synced (with
the measured degrees per count). Shown on the session's **Aim report** page.

**Pipeline.**

1. Bin the raw mouse stream to 1 ms. View change in degrees = counts × degrees per count
   (measured by replay sync, else `yaw × sensitivity` from Settings, else sensitivity 1.0,
   labelled as assumed).
2. Keep only mouse-look time (cursor hidden or clipped while the game has focus), from the
   recorder's context samples.
3. View speed = 8 ms moving average, in degrees per second.

**Definitions.**

| Term | Rule |
| --- | --- |
| Movement | View speed above 40°/s; dips shorter than 15 ms don't end it. |
| Flick | A movement that starts after 100 ms+ of rest, peaks at 150°/s or more, covers 2°+ and lasts at most 450 ms. |
| Correction | A later movement starting within 250 ms of the previous one ending, smaller than 60% of the flick. |
| Required vector | Flick + all its corrections (where the aim came to rest). |
| Gain | (flick · required) ÷ \|required\|². 1 = landed first try; > 1 overshoot; < 1 undershoot. |
| Overshoot / undershoot | The first correction goes against / along the flick. |
| Settling time | End of the flick to end of the last correction. |
| Direction error | Angle between the flick and the required vector. |
| Hold jitter | RMS of view change per 50 ms block while holding fire, with no movement within 20 ms. |
| Pad travel | Horizontal range of the mouse in each 3 s window (cm = counts ÷ DPI × 2.54); 95th percentile. |
| Confidence interval | Bootstrap (400 resamples) of the median gain. |

**Metrics.**

#### Flicks

| Metric | Definition | Good |
| --- | --- | --- |
| Flicks found<br>`flicks` | Fast movements from rest (peak ≥ 150°/s, ≥ 2°). |  |
| Flicks per minute<br>`flicks_per_min` |  |  |
| Flick gain (median)<br>`flick_gain` | Primary movement ÷ where you came to rest. 1.00 = landed on it first try; above 1 overshoot, below 1 undershoot. | 0.97 to 1.03 |
| Flick gain, 95% low<br>`flick_gain_lo` |  |  |
| Flick gain, 95% high<br>`flick_gain_hi` |  |  |
| Flicks that overshoot<br>`overshoot_pct` | First correction goes back against the flick. |  |
| Flicks that undershoot<br>`undershoot_pct` | First correction continues the flick. |  |
| Clean flicks (no correction)<br>`clean_pct` |  |  |
| Corrections per flick<br>`corrections_per_flick` |  | under 1 |
| Settling time<br>`settle_ms` | From the end of the flick to the end of the last correction. |  |
| Flick peak speed<br>`flick_peak_dps` |  |  |
| Gain, short flicks (< 8°)<br>`gain_small` |  |  |
| Gain, medium flicks (8-25°)<br>`gain_mid` |  |  |
| Gain, long flicks (> 25°)<br>`gain_large` |  |  |

#### Precision and steadiness

| Metric | Definition | Good |
| --- | --- | --- |
| Flick direction error<br>`dir_error_deg` | Angle between the flick and where you ended up: curved or off-line flicks. |  |
| Right minus left gain<br>`gain_lr_diff` |  | within ±0.08 |
| Mostly vertical flicks<br>`vertical_flick_pct` |  |  |
| Hold jitter while firing<br>`hold_jitter_deg` | RMS view drift per 50 ms while holding fire and not flicking. | under 0.25° |
| Time holding fire<br>`firing_s` |  |  |

#### Setup and consistency

| Metric | Definition | Good |
| --- | --- | --- |
| Mouse travel, big sweeps (p95)<br>`pad_range_p95_cm` | Horizontal range covered in 3 s windows, 95th percentile. | under 80% of half your pad |
| Flick gain, first 5 minutes<br>`gain_first_5min` |  |  |
| Flick gain, last 10 minutes<br>`gain_last_10min` |  |  |

**Recommendation rules (built, mouse-only versions of docs/PLAN.md).**

| Rule | Trigger | Advice |
| --- | --- | --- |
| Sensitivity | 60+ flicks and the 95% CI of the median gain entirely outside 0.97-1.03 | Change sensitivity by clamp(−0.5 × ln g, ±8%); confidence "low, mouse-only". |
| Range effect | Short-flick gain > 1.03 and long-flick gain < 0.97 | Technique tip, not a sensitivity change. |
| Jitter | Hold jitter > 0.25° per 50 ms and > 1 correction per flick | About −5% sensitivity. 0.25° ≈ a quarter of a head's width at ~15 m (assumed). |
| Side asymmetry | Right minus left gain beyond ±0.08 | Grip/arm-position tip for the weaker side. |
| Pad space | Pad travel p95 > 80% of half the pad width | Raise sensitivity a little or aim more from the arm. |
| Warm-up | First-5-minutes gain differs from the session by > 0.06 | Warm up before queueing. |

Guardrails (from PLAN.md, **next**): one pending change at a time, A/B over the next matches,
then confirm or revert; mouse-only and replay estimates are never pooled, and the replay one
wins when they disagree.

## Replay-based engagement analysis (next, Milestone 2)

Needs a synced replay: the sync step already gives the time offset and the measured degrees
per count.

| Criterion | Definition |
| --- | --- |
| Camera ray | Pawn position + third-person shoulder offset (right, back, up), calibrated from your headshots: at damage ticks with `hitgroup_id == 1` from hitscan weapons the crosshair was on the head. |
| Aim point | Enemy position + per-hero head height (calibrated the same way). |
| Engagement | From the first frame an enemy is visible within 60° of the crosshair and under 50 m, to 1.5 s after the last damage between you. |
| True flick gain | g = 1 − (e1 · ê0) / \|e0\|, e0 = angular error to the real target at flick onset, e1 = error after the flick. Split by horizontal/vertical, direction, amplitude, distance and target speed. |
| Tracking gain and lag | While firing at a moving target: regression of your view's angular velocity on the target's (gain), cross-correlation peak (lag, ms) and RMS error. |
| Crosshair placement | Angular distance from crosshair to the enemy's head when the engagement starts; and how much of it is vertical. |
| Time to damage | From the engagement start to your first damage on that target. |
| Headshot rate | Headshot hits ÷ hits, by hero and range band (0-15, 15-30, 30+ m). |
| Accuracy (approx.) | Hits ÷ shots, shots from `ammo_fraction` drops. |
| Projectile heroes | Lead-adjust when bullet speed is known, otherwise skip tracking for that hero and say so in the report. |

Replay-based rules: tracking gain < 0.9 with low lag → small sensitivity increase; high lag →
predictive-tracking tip; flick bias b ≠ 0 with gain ≈ 1 → crosshair-placement tip.

## Verify on the first real session

- Degrees per count from sync vs the community yaw 0.044.
- Context sampling actually marks mouse-look time (cursor hidden/clipped) in Deadlock.
- Thresholds (40°/s movement, 150°/s flick) against real flicks: check the gain-vs-size chart
  in the Aim report and adjust if many flicks are missed or split.

## AimCoach: physical movement by direction (added 2026-12-08)

With the mouse DPI and in-game sensitivity (desktop app, Aim tracking tab) every flick is also
measured on the pad. Flicks are grouped by the dominant direction of where the aim came to
rest (right, left, up, down).

| Metric | Definition |
| --- | --- |
| `cm_per_360` | 360 / (yaw × sensitivity) / DPI × 2.54 |
| `flick_travel_cm` | median length of the primary movement on the pad |
| `gain_<dir>` | median flick gain for that direction (≥ 5 flicks) |
| `cut_short_<dir>_pct` | share of flicks that undershoot (gain < 0.9) and are followed by a push the same way |
| `gain_large_<dir>` / `gain_small_<dir>` | gain of flicks over / under 25° that way |
| `reach_<dir>_cm` | 95th percentile of primary length on the pad that way |

Findings (`motor.cut_short_findings`): **lopsided** when one side is cut short ≥ 15 points more
often than the opposite side; **reach** when long flicks one way have gain < 0.9 and ≥ 0.08 below
the short ones. Both point to a physical limit (arm room, pad edge, cable, grip), so the
Performance page suppresses the "raise sensitivity" suggestion when the undershoot comes from
one side only. Training suggestion (Aim Lab) when gain is within 0.95-1.05 but under 55% of
flicks land without a correction or there is more than one correction per flick.

## Performance page (deadlockweb/performance.py)

Recent = last 5 sessions / analysed games, previous = the 5 before; each stat is the median.
Aim stats are "improved" / "declined" beyond a per-stat noise band (flick gain by distance from
1.00). In-game stats compare median pro percentiles when the benchmark exists (8-point band),
else raw medians (8% band). Verdict: progressing / regressing when improvements outnumber
declines by 2 or more, else steady. Sensitivity change suggestion: median gain outside
0.97-1.03 in at least 60% of recent sessions and ≥ 60 flicks, change = −0.5·ln(gain), capped
at ±8%.
