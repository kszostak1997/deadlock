# Deploying the website (Cloudflare + your PC)

The site runs on Cloudflare; your PC does the heavy work.

```
 Cloudflare (always on)                          Your PC (when it's on)
 ┌────────────────────────────────────┐          ┌──────────────────────────────────┐
 │ Worker "deadlock-coach" (cloud/)    │  pull    │ deadlock-agent                    │
 │  pages + API                        │◄─────────│  mirrors players, queued matches  │
 │  cron every 15 min:                 │  replays │  downloads replays from R2        │
 │   - new matches from deadlock-api   │─────────►│  ReplayCoach worker: parse+analyse│
 │   - copy their replays into R2      │  push    │  (paused while Deadlock runs)     │
 │ D1: players, matches, reports, aim  │◄─────────│  pushes reports, trends, aim      │
 │ R2: replays waiting for the PC      │          │ AimCoach (uv run aimcoach)        │
 └────────────────────────────────────┘          └──────────────────────────────────┘
```

- The site, your reports and the match queue stay up when the PC is off.
- Replays are copied to R2 as soon as Valve publishes them, so they can't expire (Valve keeps
  them for roughly 10 days) while the PC is off. Once the PC has a replay, the R2 copy is
  deleted, so storage stays small.
- Nothing downloads or parses while Deadlock is running; the backlog is worked off after the
  game closes, at low CPU priority.

## 1. Cloudflare (once)

1. **Create the Worker from the repo.** Dashboard → Workers & Pages → Create → Import a
   repository → `kszostak1997/deadlock`.
   - Project name: `deadlock-coach` (must match `cloud/wrangler.jsonc`).
   - Root directory: `cloud`
   - Build command: leave empty. Deploy command: `npx wrangler deploy`.
   The first deploy creates the D1 database `deadlock-coach` and the R2 bucket
   `deadlock-demos` by itself (Wrangler's automatic provisioning). If it complains instead,
   create both by hand with those exact names (Storage & Databases → D1 / R2) and redeploy.
2. **Secrets.** Worker → Settings → Variables and secrets → Add, type **Secret**:
   - `AGENT_TOKEN`: a long random string (e.g. from a password manager). The PC uses it.
   - `SITE_PASSWORD`: a password for the site (the browser asks; any user name works).
     Recommended until there's Steam login, so strangers can't add players.
   - `DEADLOCK_API_KEY`: your deadlock-api key (optional but strongly recommended: without
     it the replay copy step only gets about one replay per 15 minutes).
3. **R2** must be enabled on the account once (R2 → "Enable"; it may ask for a payment
   method even for the free tier).
4. **Clean up** the Workers that only mirror Top Matches: `deadlock-aim` and
   `deadlock-analyzer` (Settings → Delete). Top Matches stays on `deadlock-builds`.

The site is then at `https://deadlock-coach.<your-subdomain>.workers.dev`. Add yourself on the
ReplayCoach page (paste your Steam profile link).

## 2. Your PC (once)

```
git pull
uv sync
uv run deadlock-agent setup https://deadlock-coach.<your-subdomain>.workers.dev <AGENT_TOKEN>
```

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
| Workers | 100k requests/day | Pages, the agent syncing every 30 s (~3k/day), cron 96/day |
| D1 | 5 GB, 5M rows read/day | Reports are tens of KB each |
| R2 | 10 GB-month, 1M writes, 10M reads/month, free egress | Replays only sit there until the PC takes them |

## Develop locally

```
cd cloud && npm install
printf 'AGENT_TOKEN=test-token\nSITE_PASSWORD=pw\n' > .dev.vars
npx wrangler dev --test-scheduled            # http://localhost:8787, cron at /__scheduled
uv run deadlock-agent --home /tmp/rc setup http://127.0.0.1:8787 test-token
uv run deadlock-agent --home /tmp/rc --once -v
node --test cloud/test/*.test.js && uv run pytest
```

## Alternative: one server running everything (Docker)

`Dockerfile` and `deploy/compose.yaml` still run the older all-Python site (`deadlock-web`:
`/replay`, `/aim`) on any Linux server, with Cloudflare Tunnel in front. Use it only if you
ever want the analysis to run without your PC. Settings: `SITE_PASSWORD`,
`DEADLOCK_API_KEY`, `SEED_PLAYERS`, `DEADLOCK_DATA`, `PORT`.

A Cloudflare Tunnel straight to `uv run replaycoach` on your PC would also work, but then the
site is down whenever the PC is off, which is why the Worker + agent setup is the default.
