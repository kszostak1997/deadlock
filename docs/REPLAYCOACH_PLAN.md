# ReplayCoach plan

ReplayCoach is a Deadlock match analyzer. You enter a player once. After every match it pulls
the replay by itself, evaluates it, and shows the results in a local web dashboard. It is the
sibling of AimCoach (`kszostak1997/aim-coach`). It uses the same stack, layout and UX so the
two can become one website later. For now they ship separately.

## Decisions

- Same stack as AimCoach: Python 3.12 + uv, polars/numpy, boon-deadlock (pinned) for demos,
  FastAPI + Jinja2 + HTMX + vendored Plotly.js, SQLite with a durable job queue, settings.json.
- Both tools live in one repo (`kszostak1997/deadlock`, formerly `aim-coach`) as two packages,
  `aimcoach/` and `replaycoach/`, with one `pyproject.toml` and two commands. ReplayCoach
  reuses AimCoach's Steam, replay-fetch and job-queue code and its stylesheet directly. Same
  package layout: `deadlock/`, `analysis/`, `benchmark/`, `jobs.py`, `web/`, `paths.py`,
  `config.py`, `db.py`, `app.py`. A later merge puts both dashboards in one shell with one nav.
- No game process access, no overlays, no input (same anti-cheat rule as AimCoach). Only HTTP
  and files. deadlock-api's "ingest" tool is not used.
- Multi-player from day one: "tracked players" are rows in the DB. The local Steam account
  (loginusers.vdf) is offered as the default, but any SteamID64, SteamID3 or profile URL works.
  That keeps the hosted-website option open.

## Flow

1. **Input the user.** Players page: paste a Steam profile URL, SteamID64, SteamID3, or
   search a name (deadlock-api `/v1/players/steam-search`). One click adds the local account.
2. **Detect new matches.** A `poll_player` job runs every `poll_interval_s` (default 180 s)
   for each tracked player: `GET /v1/players/{id}/match-history` (stored history, cheap). New
   match ids are queued. A forced refresh (1/h without key) is used only when a game process
   exit was seen and nothing new appeared after 10 minutes. Tip in Settings: befriend the
   deadlock-api bot (or Patron) so their history refreshes from Steam quickly.
3. **Metadata first.** `fetch_metadata` gets `/v1/matches/{id}/metadata` (final stats, item
   purchases with times, deaths with positions, stat samples over time). This gives a quick
   "metadata-only" report even if the replay never appears.
4. **Replay.** `download_replay`: local replay folder → salts (`demo_url`) → Valve's replay
   CDN → `.dem`. Retry with backoff (5 min … 12 h); after that, the match stays metadata-only.
5. **Parse.** boon → Parquet per dataset under `matches/{id}/`.
6. **Analyze.** Every analyzer writes rows into `metrics` (match, account, metric id, value)
   and chart series into `matches/{id}/report.json`.
7. **Compare.** Each metric is placed against the pro baseline for the same hero (and game
   phase), producing a percentile, a category score and the "Pro gap" list.
8. **Show.** Matches list refreshes by itself (HTMX); the match report opens with a summary
   card, the top 3 things to fix, then one section per category.

## Data sources (checked 2026-12-07)

| Source | What we use | Notes |
| --- | --- | --- |
| deadlock-api.com `match-history` | new match detection | IP: 100 req/s stored, 1/h forced |
| `/v1/matches/{id}/salts` | `demo_url`, cluster, salt | 3/h from Steam without key, unlimited from DB |
| `/v1/matches/{id}/metadata` | final stats, items, deaths, stat samples | the metadata-only tier |
| `/v1/analytics/player-stats/metrics?account_ids=` | pro distributions of scoreboard stats | cheap baseline, cached 1 h |
| `/v1/matches/metadata?account_ids=` | find pro and league matches | private_lobby + ≥8 roster players = league game |
| boon-deadlock 0.19 | every per-tick metric | see datasets below |

API key header: `X-API-KEY` (from the OpenAPI spec). AimCoach sends `X-API-Key`; headers are
case-insensitive, so both work.

boon datasets used: `player_ticks` (position, souls, spent_souls, net worth, last_hits, denies,
in_combat, ultimate cooldown, upgrade_ids), `ability_ticks` (cooldown and charge changes for
every ability entity, including innate movement abilities and active items), `abilities` (cast
events), `item_purchases`, `ability_upgrades`, `kills`, `damage`, `troopers`, `neutrals`,
`zipline_nodes`, `objectives`, `urn`, `players`, `summary()["gold_sources"]`,
`teamfights()`.

## Metrics (v1)

Each metric has an id, unit, category, "higher is better" flag, phase split (lane 0–10 min,
mid 10–25, late 25+) and a one-line explanation shown in the UI. The catalog lives in
`analysis/catalog.py`.

**Economy and farming**
- Souls/min overall and per phase; net worth at 5/10/15/20/30 min.
- Soul sources: lane troopers, neutrals (jungle), heroes, objectives/boss, urn, breakables,
  denies.
- Last hits/min in lane; lane trooper share (my last hits ÷ troopers that died near me).
- **Soul denies:** my denies, denies/min in lane, and souls *denied against me* (lane
  opponent's denies).
- Farming uptime: share of alive time with soul income; longest gap with no income while alive
  and not in combat ("idle time").
- Jungle route: neutral camps taken (camp = cluster of `neutrals` deaths near me), camps/min
  after laning, average walk time between camps, route drawn on the map.
- Unspent souls: average unspent while alive, souls held at death, time with > 3k unspent while
  standing in the shop zone (forgot to buy).

**Items**
- Purchase timings (first T2, T3, T4 item; every item's minute) and order versus pros on the
  same hero.
- Active item usage: activations per item, activations per 10 min, cooldown efficiency
  (activations ÷ possible activations while owned and alive), "died with X ready" count.
- Sell-backs (wasted souls).

**Abilities**
- Casts per ability per 10 min and cooldown efficiency.
- Ultimate: casts, average time held while ready, deaths with ultimate ready.
- Skill order versus the most common pro order for the hero.

**Movement**
- Innate movement uses from `ability_ticks` (names resolved with boon's ability catalog):
  dashes, air dashes, slides, jumps/double jumps, mantles, per minute.
- Tech chains detected by timing between uses: dash-jump, slide-jump, dash-slide, air dash
  after jump, chained slide-jumps (bhop-style chain length).
- Kinematic fallback when names can't be resolved: dash = horizontal speed spike, jump =
  vertical velocity onset, slide = low and fast on the ground.
- Zipline: time on ziplines (positions on zipline geometry at zipline speed), zipline trips.
- Rotation: average move speed while out of combat, path efficiency (straight-line ÷ walked
  distance) between farming stops, time from respawn to back in a lane or camp.

**Combat and survival**
- Hero damage/min, damage taken/min, kill participation, deaths, % of match dead.
- Isolated deaths (no ally within 25 m at death), deaths with souls unspent, deaths with ult
  ready, death positions on the map.
- Teamfight presence (from `teamfights()`), objective damage.

## Pro benchmark (Deadlock Night Shift)

Night Shift is a weekly NA and EU tournament (Qualifier Bo3 → Challenger Bo1 → Finals Bo3).
Liquipedia lists the player names per edition but no match ids or Steam ids. So:

1. **Roster** (`benchmark/pros.toml`): name, team, region, account ids. Seeded with player
   names from recent editions; account ids are added in the UI (with steam-search to help) or
   by editing the file. Each pro can carry several account ids (smurfs).
2. **Pro matches**: a `bench_poll` job reads each roster account's match history. A match with
   ≥ 8 roster players and `match_mode = private_lobby` is tagged *league*; the rest are the
   pros' public games (*pro pubs*), which are far more numerous and are the default baseline.
3. **Same analyzer**: `bench_analyze` downloads up to N recent replays per hero (default 20),
   runs exactly the user's analyzers, and stores one row per (match, pro, metric) in
   `bench_samples`. Re-built weekly; samples older than the current major patch are dropped.
4. **Cheap tier**: scoreboard stats (souls/min, denies, last hits, damage) also come from
   `/v1/analytics/player-stats/metrics?account_ids=…&hero_ids=…`, which needs no replays.
5. **Fallback**: when a hero has < 5 pro samples, compare against the top-100 leaderboard
   players on that hero instead, and say so on the report.

Comparison: for each metric, the user's value is placed in the pro distribution for the same
hero and phase → percentile (0–100), signed for "lower is better" metrics. Category score =
weighted mean percentile. **Pro gap** = the three metrics with the largest shortfall that the
user can act on (e.g. "Active item cooldown efficiency 31% vs pro median 64%"), each linked to
its chart. Trends show each metric across your last 20 games with the pro median as a band.

## Milestones

1. Scaffold, tracked players, poller, metadata + replay fetch, boon parse, analyzers for
   economy, denies, items, abilities, movement counts, combat; matches list and match report.
2. Pro roster, benchmark builder, percentiles, Pro gap, Benchmark page.
3. Map views (jungle route, rotations, deaths), Trends page, tech-chain detail, toasts.
4. Merge with AimCoach into one site (shared `deadlock/` package, one nav, one settings page).

## Verify early (unconfirmed, the build sandbox cannot reach the API or Valve's CDN)

- Ability names for innate movement abilities in boon's catalog (dash, slide, mantle, ...),
  and the `slot` values that mark them and active items.
- Whether `ability_ticks` emits a row on every dash charge use (charges) or only on cooldown.
- World units per metre (assumed 1 m ≈ 39.37 units, Source default) for distances/speeds.
- `steam_id` in boon frames: SteamID64 vs account id (both are matched, as in AimCoach).
- Metadata JSON shape (`match_info.players[].stats[]`, `items[]`, `death_details[]`).
