# Deploying the website

One Docker image (`Dockerfile`) runs the whole site: landing page at `/`, ReplayCoach at
`/replay`, AimCoach at `/aim`, both job workers, and `/healthz`. Data lives in the `/data`
volume (SQLite databases, parsed matches, reports). Top Matches stays on its own Cloudflare
Worker and is linked from the landing page.

## Try it locally

```
uv run deadlock-web                       # needs DEADLOCK_DATA=some/folder outside Docker
# or
docker build -t deadlock-web .
docker run --rm -p 8000:8000 -e SITE_PASSWORD=pw -v deadlock-data:/data deadlock-web
```

Open http://localhost:8000 (any user name, password `pw`).

## Environment

| Variable | Meaning |
| --- | --- |
| `SITE_PASSWORD` | Basic-auth password for the whole site. Set it until Steam login exists. |
| `DEADLOCK_API_KEY` | Server-side deadlock-api key. Overrides the key in either Settings page. |
| `SEED_PLAYERS` | Comma-separated Steam links/ids ReplayCoach tracks on boot. Removing one in the UI sticks. |
| `TOP_MATCHES_URL` | Link target for Top Matches on the landing page. |
| `DEADLOCK_DATA` | Data folder (`/data` in the image). |
| `PORT`, `HOST` | Listen address (default `0.0.0.0:8000`). |
| `RUN_WORKERS` | `0` to serve pages only (for a second web replica later). |

## On the VPS (Hetzner or any Linux box with Docker)

1. Install Docker: `curl -fsSL https://get.docker.com | sh`.
2. `git clone https://github.com/kszostak1997/deadlock && cd deadlock/deploy`
3. `cp .env.example .env` and fill it in.
4. `docker compose up -d --build` (site on 127.0.0.1:8000 of the server).
5. Public HTTPS: create a Cloudflare Tunnel in the dashboard, route your hostname to
   `http://web:8000`, put its token in `.env`, then `docker compose --profile tunnel up -d`.
6. Backups: create an R2 bucket and an S3 API token, fill the `R2_*` values, then
   `docker compose --profile backup up -d`.

Update: `git pull && docker compose up -d --build`.

The image build and a container run were tested in the cloud sandbox (pages, password,
player seeding). Fetching from deadlock-api and Valve was not, because the sandbox can't reach
them.
