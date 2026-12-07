"""One FastAPI app for the hosted site.

    /           landing page linking the tools (and Top Matches, still a Cloudflare Worker)
    /replay/    ReplayCoach dashboard (replaycoach.web.server)
    /aim/       AimCoach dashboard (aimcoach.web.server)
    /healthz    liveness for Docker / the load balancer

``deadlock-web`` runs the site plus both job workers in one process. Both dashboards still run
on their own on localhost (``uv run replaycoach`` / ``uv run aimcoach``).
"""

from __future__ import annotations

import base64
import hmac
import logging

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response

from aimcoach.paths import Paths as AimPaths
from aimcoach.web.server import create_app as create_aim_app
from replaycoach.paths import Paths as ReplayPaths
from replaycoach.web.server import create_app as create_replay_app

from .config import SiteConfig

log = logging.getLogger("deadlockweb")

LANDING = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Deadlock coaching tools</title>
<link rel="stylesheet" href="/aim/static/app.css">
<style>
 main {{ max-width: 760px; margin: 48px auto; }}
 .tools {{ display: grid; gap: 14px; }}
 .tool {{ display: block; padding: 18px 20px; border: 1px solid var(--line, #333);
         border-radius: 10px; text-decoration: none; color: inherit; }}
 .tool strong {{ font-size: 17px; }}
 .tool p {{ margin: 6px 0 0; color: var(--muted, #999); }}
</style></head>
<body><main>
<h1>Deadlock coaching tools</h1>
<div class="tools">
 <a class="tool" href="/replay/"><strong>ReplayCoach</strong>
  <p>Every match you play, analysed from the replay and scored against Night Shift pros:
  farming, denies, items, abilities, movement tech and fights.</p></a>
 <a class="tool" href="/aim/"><strong>AimCoach</strong>
  <p>Aim and sensitivity coaching from your real matches (needs the Windows recorder).</p></a>
 <a class="tool" href="{top}"><strong>Top Matches</strong>
  <p>Each hero's best ranked games and builds.</p></a>
</div>
</main></body></html>
"""


def create_site(cfg: SiteConfig | None = None) -> FastAPI:
    cfg = cfg or SiteConfig.from_env()
    replay_paths = ReplayPaths(cfg.replay_home).ensure()
    aim_paths = AimPaths(cfg.aim_home).ensure()

    app = FastAPI(title="Deadlock coaching tools", docs_url=None, redoc_url=None)
    app.state.cfg = cfg
    app.state.replay_paths = replay_paths
    app.state.aim_paths = aim_paths

    if cfg.site_password:
        @app.middleware("http")
        async def basic_auth(request: Request, call_next):
            if request.url.path == "/healthz" or _authorized(request, cfg.site_password):
                return await call_next(request)
            return Response(status_code=401,
                            headers={"WWW-Authenticate": 'Basic realm="deadlock"'})

    @app.get("/healthz")
    def healthz():
        return JSONResponse({"ok": True})

    @app.get("/", response_class=HTMLResponse)
    def landing():
        return HTMLResponse(LANDING.format(top=cfg.top_matches_url))

    @app.get("/robots.txt", response_class=PlainTextResponse)
    def robots():
        return "User-agent: *\nDisallow: /\n"

    app.mount("/replay", create_replay_app(replay_paths))
    app.mount("/aim", create_aim_app(aim_paths))
    return app


def _authorized(request: Request, password: str) -> bool:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("basic "):
        return False
    try:
        _, _, given = base64.b64decode(header[6:]).decode("utf-8").partition(":")
    except (ValueError, UnicodeDecodeError):
        return False
    return hmac.compare_digest(given.encode(), password.encode())


def seed_players(cfg: SiteConfig, paths: ReplayPaths) -> list[int]:
    """Track the players listed in SEED_PLAYERS (idempotent)."""
    from replaycoach.db import Database
    from replaycoach.deadlock.api import parse_player_input

    db = Database(paths.db)
    added = []
    for raw in cfg.seed_players:
        acct = parse_player_input(raw)
        if acct is None:
            log.warning("SEED_PLAYERS: %r is not a Steam id or profile link", raw)
            continue
        if not any(p["account_id"] == acct for p in db.list_players(active_only=False)):
            db.add_player(acct)
            db.enqueue("poll_player", {"account_id": acct}, dedupe_key=f"poll:{acct}")
        added.append(acct)
    return added


def main(argv: list[str] | None = None) -> None:
    import uvicorn

    from aimcoach.config import Settings as AimSettings
    from aimcoach.db import Database as AimDb
    from aimcoach.jobs import Pipeline as AimPipeline
    from aimcoach.jobs import Worker as AimWorker
    from replaycoach.config import Settings as ReplaySettings
    from replaycoach.db import Database as ReplayDb
    from replaycoach.jobs import Pipeline as ReplayPipeline
    from replaycoach.jobs import Worker as ReplayWorker

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = SiteConfig.from_env()
    if not cfg.site_password:
        log.warning("SITE_PASSWORD is not set: the whole site, including Settings, is public")
    app = create_site(cfg)
    rp, ap = app.state.replay_paths, app.state.aim_paths
    seed_players(cfg, rp)

    workers = []
    if cfg.run_workers:
        workers = [
            ReplayWorker(ReplayPipeline(ReplayDb(rp.db), rp,
                                        lambda: ReplaySettings.load(rp.settings))),
            AimWorker(AimPipeline(AimDb(ap.db), ap, lambda: AimSettings.load(ap.settings))),
        ]
        for w in workers:
            w.start()
    try:
        uvicorn.run(app, host=cfg.host, port=cfg.port, proxy_headers=True,
                    forwarded_allow_ips="*", log_level="info")
    finally:
        for w in workers:
            w.stop()


if __name__ == "__main__":
    main()
