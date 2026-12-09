# Deadlock

Deadlock tools in one repo: one website (deadlock-analyzer) for match reports, aim and
Performance, a Windows desktop app that does the work on your PC, and Top Matches.

| App | Folder | What it is | Run / deploy |
| --- | --- | --- | --- |
| **AimCoach** | `aimcoach/` | Aim and sensitivity coach from your mouse input plus replays | `uv run aimcoach` → http://127.0.0.1:8765 |
| **ReplayCoach** | `replaycoach/` | Match replay analysis, benchmarked against Deadlock Night Shift pros | `uv run replaycoach` → http://127.0.0.1:8766 |
| **Website** | `cloud/` + `deadlockweb/agent.py` | Both coaches online in one Worker, `deadlock-analyzer` (matches, Performance, aim sessions), with your PC as the worker | [docs/DEPLOY.md](docs/DEPLOY.md) |
| **Desktop app** | `deadlockweb/desktop.py` | Windows app: connect to the site, aim tracking (DPI + sensitivity), pick matches to download | `py -3.12 run.py` ([Windows steps](docs/WINDOWS.md)), `uv run deadlock-desktop`, or the unsigned [DeadlockCoach.exe](https://github.com/kszostak1997/deadlock/releases/tag/desktop-latest) |
| **Top Matches** | `top-matches/` | Static site: each hero's best ranked games and the best heroes per stat | Cloudflare Pages, see [top-matches/README.md](top-matches/README.md) |

AimCoach and ReplayCoach share one Python project (`pyproject.toml`, `uv sync`) and the
Deadlock plumbing in `aimcoach/deadlock/`. Top Matches is a single HTML file with no build.
ReplayCoach plan: [docs/REPLAYCOACH_PLAN.md](docs/REPLAYCOACH_PLAN.md). Web version plan: [docs/WEB_PLAN.md](docs/WEB_PLAN.md). What every metric means: [docs/ANALYSIS_CRITERIA.md](docs/ANALYSIS_CRITERIA.md).

## ReplayCoach

```
uv sync
uv run replaycoach         # job worker + dashboard on http://127.0.0.1:8766
```

1. **Players** page: paste your Steam profile link (or SteamID, or search a name), or click
   "Add this PC's Steam account".
2. Play. Every few minutes ReplayCoach checks your match history; a new match gets a quick
   report from match data first, then the full replay analysis once Valve publishes the replay.
3. **Matches** → **Report**: pro score per category, the three biggest gaps to the pros, and
   every metric (economy, soul denies, items and actives, abilities, movement techs, combat)
   with the pro median and your percentile. On the website, **Performance** compares your recent
   games and aim sessions with the ones before (Aiming skill and In-game performance), with
   feedback and suggestions.
4. **Pro benchmark**: the Night Shift roster (from Liquipedia). Add each pro's SteamID3 once;
   their league games and recent public games are analysed with the same code.

A deadlock-api key (Settings) is strongly recommended: without one, replay links are limited to
about 3 per hour. Data lives in `%LOCALAPPDATA%\ReplayCoach\`. Other commands:
`replaycoach add-player ID`, `replaycoach import-demo 123.dem --player ID`, `replaycoach work`.

Not yet verified on a real replay (the build sandbox can't reach the API or Valve): boon's
internal names for movement abilities and items, whether `ability_ticks` reports every dash
charge, world units per metre, and the metadata JSON shape. See the plan's "Verify early".

# AimCoach

A Deadlock aim coach and sensitivity analyzer for Windows. It records your real matches
passively, fetches the replays by itself, and (from Milestone 2 on) turns repeated aim errors
into explained sensitivity or technique recommendations. It is not an aim trainer. The full
brief is in [docs/PLAN.md](docs/PLAN.md).

## Anti-cheat safety

AimCoach only listens to raw mouse input (Windows Raw Input, `RIDEV_INPUTSINK`, without
`NOLEGACY`/`CAPTUREMOUSE`), reads files and makes HTTP requests. It never opens, reads, hooks or
injects into the game process, never draws overlays and never sends input. It does not use
deadlock-api's "ingest" tool.

## Setup

```
uv sync
uv run aimcoach            # watcher + recorder + job worker + dashboard on http://127.0.0.1:8765
```

Data lives in `%LOCALAPPDATA%\AimCoach\` (on Linux `~/.local/share/aimcoach`; override with
`--home` or `AIMCOACH_HOME`).

Useful commands:

| Command | What it does |
| --- | --- |
| `aimcoach record --seconds 10` | Windows: record right now, to check Raw Input works |
| `aimcoach web` | dashboard only |
| `aimcoach import-recording FILE [--start-wall UNIX]` | make a session from a recorded mouse file (Parquet/CSV with `t_us,dx,dy`) |
| `aimcoach import-demo 123.dem [--session ID]` | queue a demo for parse and sync |
| `aimcoach work` | run queued jobs now and exit |

Tests: `uv run pytest`. Everything except `capture/*_win.py` runs on Linux; the recorded-file
backend (`aimcoach.capture.recorded`) stands in for live capture.

## Milestone 1 status

Pipeline: game starts → session recorded (mouse events with QPC µs timestamps, foreground/cursor
context at 10 Hz, wall-clock anchors every 10 s) → game exits → after `fetch_delay_s` a durable
job finds the session's matches in your match history → salts from Steam's HTTP cache or the API
→ `.dem.bz2` from Valve → boon → Parquet → sync (time offset + measured deg/count). Any step
that fails is retried with backoff (5 min … 12 h); a replay that never shows up marks the match
mouse-only. Rate limits wait without using up retries. A watcher on Deadlock's replay folder is
the fallback, and the only source when the privacy toggle is off.

### Verify early

| Item | Status |
| --- | --- |
| boon has Windows wheels | **Confirmed**: boon-deadlock 0.19.0 ships `cp312-win_amd64`. Pinned to `==0.19.0`. |
| Salts response shape / replay URL | **Not confirmed** (the API was not reachable from the build environment). The client accepts `demo_url`/`replay_url`, else builds `http://replay{cluster_id}.valve.net/1422450/{match_id}_{replay_salt}.dem.bz2`, and rejects anything else. |
| Match-history fields | **Not confirmed**. Expects `match_id`, `start_time`, optional `match_duration_s`/`duration_s`, `hero_id`. |
| API key transport | **Not confirmed**. Sent as an `X-API-Key` header. |
| Where Steam's HTTP cache stores replay URLs | **Not confirmed**. Scans `Steam/appcache/httpcache`, `Steam/config/htmlcache`, `Steam/htmlcache`, `%LOCALAPPDATA%/Steam/htmlcache` (files < 14 days, read-only). |
| Deadlock's replay folder | **Not confirmed**. Tries `<Deadlock>/game/citadel/replays` and `.../demos`; settable in Settings. |
| Demo tick rate and angle precision | Tick rate is read from each demo at runtime. Precision **not confirmed** (no real demo yet). |
| boon `steam_id` format in `player_ticks` | **Not confirmed** whether it is SteamID64 or the account id; both are matched. |
| Exe name | **Not confirmed**. Watches `deadlock.exe` and `project8.exe`; settable. |
| Deadlock yaw 0.044, FOV definition | Yaw is measured by sync on every replay (`deg_per_count` / your sens); FOV is Milestone 4. |
