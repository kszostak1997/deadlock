# Deploying the websites (Cloudflare + your PC)

Two sites on Cloudflare, one per tool, and your PC doing the heavy work:

| Site | Worker | Code | URL |
| --- | --- | --- | --- |
| ReplayCoach | `deadlock-analyzer` | `cloud/analyzer` + `cloud/src/analyzer.js` | https://deadlock-analyzer.kszostak1997.workers.dev/ |
| AimCoach | `deadlock-aim` | `cloud/aim` + `cloud/src/aim.js` | https://deadlock-aim.kszostak1997.workers.dev/ |
| Top Matches | `deadlock-builds` | `top-matches/` (unchanged) | https://deadlock-builds.kszostak1997.workers.dev/ |

```
 Cloudflare (always on)                            Your PC (when it's on)
 ┌──────────────────────────────────────┐          ┌──────────────────────────────────┐
 │ deadlock-analyzer                     │  pull    │ deadlock-agent                    │
 │  pages + API, D1 "deadlock-analyzer"  │◄─────────│  mirrors players, queued matches  │
 │  cron every 15 min:                   │ replays  │  downloads replays from R2        │
 │   - new matches from deadlock-api     │─────────►│  ReplayCoach worker: parse+analyse│
 │   - copy their replays into R2        │  push    │  (paused while Deadlock runs)     │
 │  R2 "deadlock-demos"                  │◄─────────│  pushes reports and trends        │
 ├──────────────────────────────────────┤          │                                   │
 │ deadlock-aim                          │  push    │  pushes aim reports               │
 │  pages + API, D1 "deadlock-aim"       │◄─────────│ AimCoach (uv run aimcoach)        │
 └──────────────────────────────────────┘          └──────────────────────────────────┘
```

- The sites, your reports and the match queue stay up when the PC is off.
- Replays are copied to R2 as soon as Valve publishes them, so they can't expire (Valve keeps
  them for roughly 10 days) while the PC is off. Once the PC has a replay, the R2 copy is
  deleted, so storage stays small.
- Nothing downloads or parses while Deadlock is running; the backlog is worked off after the
  game closes, at low CPU priority.

## 1. Cloudflare (once)

You already have both Workers, connected to this repo. Change their build settings so each
deploys its own folder instead of the Top Matches copy.

**`deadlock-analyzer`** → Settings → Build → Build configuration:
- Root directory: `cloud/analyzer`
- Build command: *(empty)*
- Deploy command: `npx wrangler deploy`
- Production branch: `main`. Turn **off** "Builds for non-production branches" (that's
  what produced the red "Preview creation failed" checks).

**`deadlock-aim`** → the same, with root directory `cloud/aim`.

Then:
1. **R2**: open R2 in the dashboard once and enable it (it may ask for a payment method even
   for the free tier).
2. **Secrets** (Worker → Settings → Variables and secrets → Add → type **Secret**):

   | Secret | `deadlock-analyzer` | `deadlock-aim` |
   | --- | --- | --- |
   | `AGENT_TOKEN` (one long random string, the same on both) | required | required |
   | `SITE_PASSWORD` (browser asks for it; any user name) | recommended | recommended |
   | `DEADLOCK_API_KEY` | recommended (without it only ~1 replay is archived per 15 min) | – |

   Make the token on any machine: Linux/macOS `openssl rand -hex 32`, Windows PowerShell
   `-join ((1..32) | % { '{0:x2}' -f (Get-Random -Max 256) })`. All the Cloudflare steps are in
   the dashboard, so they work from any OS; only the agent below runs on the Windows gaming PC.

3. **Deploy**: Deployments → "Retry build" (or push anything to main). The first
   `deadlock-analyzer` deploy creates the D1 database `deadlock-analyzer` and the R2 bucket
   `deadlock-demos`; the first `deadlock-aim` deploy creates D1 `deadlock-aim` (Wrangler's
   automatic provisioning). If a deploy complains about a missing database or bucket instead,
   create it by hand with exactly that name (Storage & Databases → D1 / R2) and retry.

Then open the ReplayCoach site and paste your Steam profile link under Players.

## 2. Your PC (once)

```
git pull
uv sync
uv run deadlock-agent setup <AGENT_TOKEN>
```

`setup` uses the two URLs above; pass `--analyzer-url` / `--aim-url` to point elsewhere, or
`--aim-url ""` to skip AimCoach.

## 3. Your PC (each time you want it working)

```
uv run deadlock-agent          # sync + ReplayCoach job worker
uv run aimcoach                # only if you use AimCoach (records your mouse while you play)
```

Run `deadlock-agent` *instead of* `uv run replaycoach` (both would work the same job queue).
To keep using the local ReplayCoach dashboard too, run `uv run replaycoach` and
`uv run deadlock-agent --no-worker`. To start it with Windows, put the first command in a
shortcut in `shell:startup`.

Useful: `deadlock-agent --once -v` syncs once with details. `pause_while_playing` in
ReplayCoach's settings.json turns the game pause off.

## Costs and limits (free tiers)

| Service | Free | This site |
| --- | --- | --- |
| Workers | 100k requests/day | Pages, the agent syncing every 30 s (~6k/day for both sites), cron 96/day |
| D1 | 5 GB, 5M rows read/day | Reports are tens of KB each |
| R2 | 10 GB-month, 1M writes, 10M reads/month, free egress | Replays only sit there until the PC takes them |

## Develop locally

```
cd cloud && npm install
for s in analyzer aim; do printf 'AGENT_TOKEN=test-token\nSITE_PASSWORD=pw\n' > $s/.dev.vars; done
npx wrangler dev -c analyzer/wrangler.jsonc --port 8787 --inspector-port 9301 --test-scheduled
npx wrangler dev -c aim/wrangler.jsonc --port 8788 --inspector-port 9302      # second terminal
uv run deadlock-agent --home /tmp/rc setup test-token --analyzer-url http://127.0.0.1:8787 \
    --aim-url http://127.0.0.1:8788
uv run deadlock-agent --home /tmp/rc --once -v
npm test --prefix cloud && uv run pytest
```

Shared page files (`app.js`, `app.css`, Plotly) live in `cloud/shared/public`; after editing
them run `node cloud/sync-shared.mjs` (a test fails if a site's copy is out of date).
```

## Alternative: one server running everything (Docker)

`Dockerfile` and `deploy/compose.yaml` still run the older all-Python site (`deadlock-web`:
`/replay`, `/aim`) on any Linux server, with Cloudflare Tunnel in front. Use it only if you
ever want the analysis to run without your PC. Settings: `SITE_PASSWORD`,
`DEADLOCK_API_KEY`, `SEED_PLAYERS`, `DEADLOCK_DATA`, `PORT`.

A Cloudflare Tunnel straight to `uv run replaycoach` on your PC would also work, but then the
site is down whenever the PC is off, which is why the Worker + agent setup is the default.
