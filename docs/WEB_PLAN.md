> Update 2026-12-08: AimCoach moved into `deadlock-analyzer`; the `deadlock-aim` Worker is retired (docs/DEPLOY.md).

# Web version plan: ReplayCoach and AimCoach

Status: **decided 2026-12-07: Cloudflare + your PC** (section 0). Built: `cloud/` (Workers
`deadlock-analyzer` for ReplayCoach and `deadlock-aim` for AimCoach, D1) and
`deadlock-agent`; setup steps in [DEPLOY.md](DEPLOY.md). Sections 1-8 below are the
original comparison, kept for reference.

## 0. Decision: Cloudflare for the site, the PC for the heavy work

Kamil wants to stay on Cloudflare and use his own PC as the compute. Cloudflare Workers can't
run boon (native Python extension, minutes-long parses), so the work is split:

- **Cloudflare Workers `deadlock-analyzer` (ReplayCoach) and `deadlock-aim` (AimCoach)**,
  each its own site for now: the pages, a JSON API, a D1 database each (players, matches,
  reports, trends / aim sessions) and a cron every 15 minutes that finds new matches of
  tracked players on deadlock-api and queues them. (An R2 replay archive is built
  but off, since R2 needs billing.) Always on; costs nothing on the free tiers at this size.
- **PC agent (`uv run deadlock-agent`)**: pulls players, queued matches, UI commands and
  archived replays; runs the normal ReplayCoach pipeline; pushes reports, trends, aim
  sessions and the metric catalog back. Push model: the PC only makes outgoing requests, so
  no ports, tunnels or fixed IPs.
- **Downloads**: the PC downloads each replay straight from Valve, only while Deadlock is
  *not* running, and parsing pauses during games too. Valve keeps replays ~10 days
  (unverified), so the PC must run at least that often. A replay is about 200 MB compressed
  (measured: 217 MB for one ranked match, Dec 2026; zstd-compressed despite the `.dem.bz2` name). Valve's CDN delivered ~40 Mbit/s and can
  drop the connection near the end, so downloads resume with HTTP Range (about 45 s each). Parsing (CPU, minutes) is the real cost, which is why it waits for the game to close.
- **AimCoach** keeps recording locally (`uv run aimcoach`); the agent uploads each session's
  aim report.
- **Alternative considered**: a Cloudflare Tunnel to the PC's local dashboard. Simpler, but the
  site is down whenever the PC is off. The Docker/VPS setup (sections 2-3) stays in the repo
  as a fallback.

Goal: both analyzers run on a hosted site that anyone can use with their Steam account, instead
of `localhost`. Later, ReplayCoach, AimCoach and Top Matches become one website on one domain.

Items marked **(unverified)** could not be checked from the cloud build sandbox, which can't reach
deadlock-api.com, Valve's replay servers or the Cloudflare API. Prices were read from the
providers' pages on 2026-12-07 and change often.

---

## 1. What each tool needs from a server

| Need | ReplayCoach | AimCoach |
| --- | --- | --- |
| Input | Steam account id only (match history is public) | **Raw mouse input recorded on the player's Windows PC** plus the replay |
| Demo parsing (boon, Python 3.12, polars) | Yes, every match | Yes, every recorded match |
| Long-running work | Poller every 3 min per player, download + parse jobs | Download + parse + mouse/demo sync jobs |
| Local-only pieces today | Steam path / replay folder auto-detect (optional) | Raw Input capture, process watcher, Steam HTTP cache salts, Deadlock replay folder fallback, tray icon |

**ReplayCoach moves to a server almost as is.** Everything it needs comes from deadlock-api and
Valve, and the local-folder bits are optional fallbacks.

**AimCoach can't be a pure website.** Its core input is mouse movement captured by Windows Raw
Input on the player's own PC, and no browser can record that while Deadlock is in focus. The web
version is therefore split in two:

- **AimCoach Recorder** (small Windows tray app, what `aimcoach` already does minus the
  dashboard): watches for Deadlock, records the mouse, and uploads each session's recording
  (Parquet, `t_us,dx,dy`, a few MB) to the site with a per-user upload token.
- **Server side**: finds the matches in the session from match history, gets salts from
  deadlock-api (the Steam HTTP cache shortcut stays a recorder-only bonus that it can upload
  along with the session), downloads and parses the replay, runs the sync and shows the
  dashboard.

The recorder needs to ship as an `.exe` (PyInstaller). Without a code-signing certificate,
Windows SmartScreen will warn on first run; that's acceptable for a hobby tool, and signing can
come later.

About **https://deadlock-aim.kszostak1997.workers.dev showing the builds index**: the only
Wrangler config in the repo (`wrangler.jsonc` at the root) serves `top-matches/public`, so any
Worker built from this repo serves Top Matches whatever its name is. AimCoach can't run as a
static Worker at all (it needs Python and boon), so that Worker should be deleted for now
(milestone 0). AimCoach gets its URL when the server exists.

---

## 2. Where demo parsing runs (the decision)

Cloudflare Workers (including Python Workers) can't run boon's native Rust extension or a
minutes-long parse, so parsing needs a real container or VM. Three realistic options:

### Option A: one small VPS (recommended)

One Linux server runs Docker Compose with the existing FastAPI app, the job worker and the
database. Cloudflare sits in front (DNS + proxy, or a Cloudflare Tunnel so no ports are open).

- **Code change:** smallest. The SQLite job queue, poller and FastAPI app run unchanged; we add a
  Dockerfile, env-var settings, and multi-user tables.
- **Cost:** Hetzner Cloud 2 vCPU / 4 GB is about €6/month (CX23) or €6.50 (CAX11, Arm), with 20
  TB traffic included. Hetzner's own price list showed the cheap CX/CAX lines as sold out in
  some locations in late 2026; if so, CPX22 (2 vCPU / 4 GB) is about €20/month, or use another
  EU VPS (Netcup, OVH) at a similar €5 to €8. **(Availability unverified: check at order time.)**
- **Downsides:** Kamil owns OS updates (unattended-upgrades covers most of it), and one box is a
  single point of failure. Backups via Litestream to Cloudflare R2 (cheap, near-free at this size).
- **Arm note:** boon-deadlock publishes Linux wheels, but whether there's an `aarch64` wheel for
  0.19.0 is **(unverified)**. Pick x86 (CX23/CPX22) unless we confirm it.

### Option B: Cloudflare Containers + D1 + R2 + Queues

Parsing runs in a Cloudflare Container started on demand from a Worker; state lives in D1
(SQLite) and R2; polling runs from a Cron Trigger; jobs go through Cloudflare Queues.

- **Code change:** large. Containers have no persistent disk, so the SQLite queue, the background
  poller thread and the local database all have to be rewritten around D1/Queues, plus a
  Worker + Durable Object wrapper per container. Containers are still in public beta.
- **Cost:** Workers Paid $5/month includes 25 GiB-hours memory and 375 vCPU-minutes. A parse on
  `standard-1` (½ vCPU, 4 GiB) for ~2 minutes costs about $0.0025 past the included amount
  (≈ 180 such parses/month fit in the free memory allowance). Very cheap at low volume, scales to
  zero. Egress 1 TB/month included.
- **Upside:** everything in the one Cloudflare account that already hosts Top Matches, which
  makes the single-site merge trivial.

### Option C: Fly.io (or Railway)

Same Docker image as option A, run as a managed machine with a volume.

- **Code change:** same as A.
- **Cost:** shared-cpu-2x / 2 GB about $13.40/month, 4 GB about $25/month, plus $0.15/GB/month
  for the volume. Roughly 2 to 4 times Hetzner for the same box. No server maintenance.

### Recommendation

**Option A (one x86 VPS, Cloudflare in front).** It reuses nearly all of the existing code, costs
about €6 to €8/month, and has no execution-time limits for parsing or the benchmark backfill.
Option B is worth revisiting only if traffic grows enough that scale-to-zero matters; the
analyzers are pure functions over parsed tables, so moving the parse step into a container later
doesn't throw anything away.

**Sizing (unverified):** peak RAM and time for one boon parse of a 35-minute match haven't been
measured yet. Milestone 0 measures this on Kamil's PC. If a parse needs more than ~2.5 GB, go to
8 GB (CX33, ~€9).

---

## 3. Storage

| Data | Where (option A) | Keep for |
| --- | --- | --- |
| Users, tracked players, matches, metrics, benchmark samples, jobs | SQLite on the VPS (WAL mode), Litestream backup to R2 | forever |
| Downloaded `.dem` files | local disk, deleted after parse (`demo_retention_days`, set to 1 on the server) | ~1 day |
| Parsed per-match tables needed for re-analysis (optional) | Parquet in R2 | 30 days |
| AimCoach mouse recordings | Parquet in R2 | 30 days, user can delete |

SQLite is enough for one server and the expected scale (tens of users). Switch to Postgres only
when a second worker machine is needed; the DB layer is small (`db.py` ~300 lines per tool).

Demo size per match and the space boon needs while parsing are **(unverified)**; a 40 GB disk
with 1-day retention leaves plenty of headroom.

---

## 4. User identity

1. **Start without login:** paste a Steam profile link, SteamID or name (already built:
   `parse_player_input` + steam-search). Reports are public by account id, like stats sites.
   Rate-limit adding players per IP so the API budget can't be drained.
2. **Add "Sign in through Steam"** (Steam OpenID 2.0; no API key needed, just a return URL on the
   site's domain) before anything personal: AimCoach uploads, per-user settings, and "my
   players" lists. The session cookie is set on the shared domain so the merged site has one
   login.

A Steam Web API key (free, from steamcommunity.com/dev/apikey, needs a domain name) is optional,
only for showing names and avatars.

---

## 5. Auto-ingest flow and deadlock-api limits

Server flow, same as today's local ReplayCoach:

```
cron every 3 min ─► poll_player (match-history) ─► fetch_metadata ─► quick report
                                                 └► salts ─► download .dem.bz2 from Valve
                                                     ─► parse (boon) ─► analyze ─► full report
```

- **One server-side deadlock-api key** shared by all users, stored as an env secret, never in
  the repo or the browser.
- **Rate limits (unverified):** the code assumes about 60 salts/hour and 300 history
  calls/hour with a key, and 3 salts/hour without one. Salts are the bottleneck: one per match
  analyzed. At 60/hour that's ~1,400 matches/day, which is plenty for now. Confirm the real
  limits and terms for a hosted multi-user app with the deadlock-api maintainers (their Discord)
  before launch, and ask for a higher limit if needed. Their $1.50/month Patreon tier only
  prioritizes fetching for personal Steam accounts, so it doesn't replace a proper key.
- **Back off by activity:** poll players who played in the last 24 h every 3 min, others every
  30 min, and stop polling players nobody has viewed in 14 days. Keeps API use proportional to
  real users.
- **Replay availability:** Valve's replays are fetched after the match ends and expire after some
  time **(unverified how long)**; the job retries with backoff, as it does today.
- **Benchmark (pro baseline):** runs once on the server for everyone instead of on each PC, a
  big win of hosting. Same salts budget, so run it at night.

---

## 6. How this fits the later single-site merge

Buy one domain and put it on Cloudflare. Then:

- `/` and the Top Matches pages: the existing `deadlock-builds` Worker's static assets.
- `/replay/*`, `/aim/*`, `/auth/*`, `/api/*`: routed to the VPS (Worker route that proxies to
  the origin, or a Cloudflare Tunnel hostname behind the same Worker).
- One FastAPI app that mounts the ReplayCoach and AimCoach routers under those prefixes, sharing
  templates, the Steam login and the `aimcoach/deadlock/` plumbing.

So building ReplayCoach and AimCoach web under URL prefixes from day one makes the merge mostly
a DNS and routing change, not a rewrite.

---

## 7. Milestones

Each milestone ends with something usable. **Kamil** marks steps only Kamil can do.

### M0: Measure and tidy (about a day, mostly on Kamil's PC)
- **Kamil:** run `uv run replaycoach` on one real match and send the log; this also closes the
  "Verify early" list in REPLAYCOACH_PLAN.md. A small script (Claude writes it) prints peak RAM,
  parse time and demo size, which decides the server size.
- **Kamil:** delete the `deadlock-aim` Worker in the Cloudflare dashboard (it only mirrors Top
  Matches).
- **Kamil:** get a deadlock-api key and ask the maintainers about limits for a hosted app.

### M1: Server-ready app (Claude, no accounts needed)
- Dockerfile (Python 3.12 slim, `uv sync --no-dev`), settings from env vars, data dir `/data`,
  listen on `0.0.0.0`, `/healthz`.
- Move Windows-only deps (`pystray`, `pillow`, `psutil`) into an optional `recorder` extra.
- Mount both apps under `/replay` and `/aim` in one FastAPI app.
- Docker Compose with app + worker + Litestream; CI builds the image and runs the tests.

### M2: Multi-user ReplayCoach (Claude)
- Users table, public report pages by account id, polling tiers from section 5, per-IP limits on
  adding players, an admin page with queue and API budget.
- Steam OpenID login and "my players".

### M3: Go live with ReplayCoach
- **Kamil:** create a Hetzner account (needs a payment method; Hetzner sometimes asks for ID
  verification on new accounts), order an x86 server with 4 GB (or 8 GB per M0), Ubuntu 24.04.
- **Kamil:** buy a domain (Cloudflare Registrar, ~$10/year) and add it to Cloudflare.
- **Kamil:** create an R2 bucket + access key for backups, and add the server's SSH key and
  secrets to the repo's GitHub Actions secrets (deadlock-api key, R2 key, session secret).
- Claude: deploy script / GitHub Action (build image, ssh, `docker compose up -d`), Cloudflare
  Tunnel or DNS config, and a runbook in `docs/DEPLOY.md`.
- Launch at `replay.<domain>` or `<domain>/replay`.

### M4: AimCoach web
- Recorder-only mode of `aimcoach` + upload with a per-user token from the website (requires
  Steam login from M2).
- Server pipeline: session upload ─► match lookup ─► salts ─► download ─► parse ─► sync ─►
  dashboard.
- PyInstaller build of the recorder in GitHub Actions, downloadable from the site.
- **Kamil:** test the recorder on Windows with real matches (the cloud can't).

### M5: One website
- Top Matches, ReplayCoach and AimCoach under one domain and navigation, shared login and
  styling, per section 6.

---

## 8. Running costs (option A)

| Item | Monthly |
| --- | --- |
| VPS (Hetzner CX23, or CPX22 if CX is sold out) | €6 (or €20) |
| Domain | ~€1 (≈ $10/year) |
| Cloudflare (DNS, Worker for Top Matches, R2 backups under 10 GB) | €0 (free tiers) |
| deadlock-api key | €0 to a donation **(unverified)** |
| **Total** | **≈ €7 to €21** |

## Sources

- Cloudflare Containers pricing: https://developers.cloudflare.com/containers/platform/pricing/
- Cloudflare Containers limits: https://developers.cloudflare.com/containers/platform-details/limits
- Hetzner 2026 prices and availability: https://agentdeals.dev/hetzner-pricing-2026 ,
  https://docs.hetzner.com/general/infrastructure-and-availability/price-adjustment/
- Fly.io pricing: https://docs.fly.io/about/pricing
- deadlock-api: https://deadlock-api.com/
