# Deploying the website (Cloudflare + your PC)

One site on Cloudflare for both tools (matches, Performance, aim sessions), and your PC doing
the heavy work through the Deadlock Coach desktop app:

| Site | Worker | Code | URL |
| --- | --- | --- | --- |
| Deadlock Coach (ReplayCoach + AimCoach) | `deadlock-analyzer` | `cloud/analyzer` + `cloud/src/analyzer.js` | https://deadlock-analyzer.kszostak1997.workers.dev/ |
| Top Matches | `deadlock-builds` | `top-matches/` (unchanged) | https://deadlock-builds.kszostak1997.workers.dev/ |

```
 Cloudflare (always on)                            Your PC (when it's on)
 ┌──────────────────────────────────────┐          ┌──────────────────────────────────┐
 │ deadlock-analyzer                     │  pull    │ DeadlockCoach.exe (or             │
 │  pages + API, D1 "deadlock-analyzer"  │◄─────────│   uv run deadlock-agent)          │
 │  cron every 15 min:                   │          │  mirrors players, queued matches  │
 │   - queue new matches from            │          │  downloads replays from Valve     │
 │     deadlock-api                      │  push    │  parse + analyse (paused in game) │
 │                                       │◄─────────│  records aim while you play       │
 │                                       │          │  pushes reports, aim sessions,    │
 │                                       │          │  Performance                      │
 └──────────────────────────────────────┘          └──────────────────────────────────┘
```

- The sites, your reports and the match queue stay up when the PC is off.
- The PC downloads each replay straight from Valve when it next runs. Valve keeps replays for
  roughly 10 days (unverified), so the PC needs to run at least that often. An R2 archive that
  removes this limit is built in but off, because R2 needs billing enabled (see the end).
- Nothing downloads or parses while Deadlock is running; the backlog is worked off after the
  game closes, at low CPU priority.

## 1. Cloudflare (once)

You already have the Worker, connected to this repo. Change its build settings so it deploys
its own folder instead of the Top Matches copy.

**`deadlock-analyzer`** → Settings → Build → Build configuration:
- Root directory: `cloud/analyzer`
- Build command: *(empty)*
- Deploy command: `npx wrangler deploy`
- Production branch: `main`. Turn **off** "Builds for non-production branches" (that's
  what produced the red "Preview creation failed" checks).

The separate `deadlock-aim` Worker is retired (aim is part of deadlock-analyzer now):
delete it in Workers & Pages → `deadlock-aim` → Settings → Delete, and its D1 database
`deadlock-aim` under Storage & Databases → D1.

Then:
1. **Secrets** (Worker → Settings → Variables and secrets → Add → type **Secret**):

   | Secret | `deadlock-analyzer` |
   | --- | --- |
   | `AGENT_TOKEN` (one long random string) | required |
   | `SITE_PASSWORD` (browser asks for it; any user name) | recommended |
   | `DEADLOCK_API_KEY` | optional (higher deadlock-api rate limits) |

   Make the token on any machine: Linux/macOS `openssl rand -hex 32`, Windows PowerShell
   `-join ((1..32) | % { '{0:x2}' -f (Get-Random -Max 256) })`. All the Cloudflare steps are in
   the dashboard, so they work from any OS; only the agent below runs on the Windows gaming PC.

2. **Deploy**: Deployments → "Retry build" (or push anything to main). The first
   `deadlock-analyzer` deploy creates the D1 database `deadlock-analyzer` (Wrangler's
   automatic provisioning). If a deploy complains about a missing database or bucket instead,
   create it by hand with exactly that name (Storage & Databases → D1) and retry.

Then open the site and paste your Steam profile link under Players.

## 2. Your PC: the desktop app

**Smart App Control blocks the .exe?** Run it as a Python script instead: [docs/WINDOWS.md](WINDOWS.md)
(`py -3.12 run.py setup` once, then `py -3.12 run.py`).

Download **DeadlockCoach.exe** from the
[desktop-latest release](https://github.com/kszostak1997/deadlock/releases/tag/desktop-latest)
(rebuilt by GitHub Actions on every push to main; Windows SmartScreen warns because it isn't
signed: More info → Run anyway). No Python needed.

- **Website** tab: site URL (pre-filled) and the `AGENT_TOKEN`, optionally a deadlock-api key.
  Test connection, then Start syncing (starts by itself next time).
- **Aim tracking** tab: mouse DPI, in-game sensitivity and pad width (shows cm/360°). Tick
  "Record automatically whenever Deadlock is running", or press Start aim tracking now.
- **Matches** tab: load a player's match history, select matches, Download and analyse.
- **Log** tab: what it's doing.

Data stays in `%LOCALAPPDATA%\ReplayCoach` and `%LOCALAPPDATA%\AimCoach`, the same folders the
command-line tools use.

From source instead: `uv run deadlock-desktop`, or without a window:

```
uv run deadlock-agent setup <AGENT_TOKEN>
uv run deadlock-agent          # sync + ReplayCoach job worker
uv run aimcoach                # records your mouse while you play
```

Run the app or `deadlock-agent` *instead of* `uv run replaycoach` (both would work the same job queue).
To keep using the local ReplayCoach dashboard too, run `uv run replaycoach` and
`uv run deadlock-agent --no-worker`. To start it with Windows, put the first command in a
shortcut in `shell:startup`.

Useful: `deadlock-agent --once -v` syncs once with details. `pause_while_playing` in
ReplayCoach's settings.json turns the game pause off.

## Costs and limits (free tiers)

| Service | Free | This site |
| --- | --- | --- |
| Workers | 100k requests/day | Pages, the agent syncing every 30 s (~3k/day), cron 96/day |
| D1 | 5 GB, 5M rows read/day | Reports are tens of KB each |
| R2 (off) | 10 GB-month, needs billing enabled | Optional replay archive: enable R2, uncomment `r2_buckets` in `cloud/analyzer/wrangler.jsonc`, push |

## Develop locally

```
cd cloud && npm install
printf 'AGENT_TOKEN=test-token\nSITE_PASSWORD=pw\n' > analyzer/.dev.vars
npx wrangler dev -c analyzer/wrangler.jsonc --port 8787 --test-scheduled
uv run deadlock-agent --home /tmp/rc setup test-token --analyzer-url http://127.0.0.1:8787
uv run deadlock-agent --home /tmp/rc --once -v
npm test --prefix cloud && uv run pytest
```
```

## Alternative: one server running everything (Docker)

`Dockerfile` and `deploy/compose.yaml` still run the older all-Python site (`deadlock-web`:
`/replay`, `/aim`) on any Linux server, with Cloudflare Tunnel in front. Use it only if you
ever want the analysis to run without your PC. Settings: `SITE_PASSWORD`,
`DEADLOCK_API_KEY`, `SEED_PLAYERS`, `DEADLOCK_DATA`, `PORT`.

A Cloudflare Tunnel straight to `uv run replaycoach` on your PC would also work, but then the
site is down whenever the PC is off, which is why the Worker + agent setup is the default.
