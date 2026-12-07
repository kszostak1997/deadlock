"""Local dashboard (localhost only). FastAPI + Jinja2 + HTMX + vendored Plotly.js, sharing
AimCoach's stylesheet and vendor files so the two can merge into one site."""

from __future__ import annotations

import datetime as dt
import json
import time
from dataclasses import asdict, fields
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from aimcoach.deadlock import steam
from aimcoach.deadlock.parse import boon_version
from aimcoach.web.site import _base, site_ctx

from ..analysis.catalog import CATEGORIES, METRICS, by_category, fmt
from ..analysis.report import read_report
from ..benchmark.compare import focus_areas
from ..benchmark.roster import Pro, load_roster, save_roster
from ..config import Settings
from ..db import Database
from ..deadlock.api import ApiError, DeadlockApi, parse_player_input
from ..jobs import Pipeline, retry_match
from ..paths import Paths

HERE = Path(__file__).parent
AIMCOACH_STATIC = Path(__import__("aimcoach").__file__).parent / "web" / "static"

STATUS_LABELS = {
    "pending": "Waiting for match data",
    "metadata": "Quick report · replay pending",
    "downloading": "Downloading replay",
    "downloaded": "Parsing replay",
    "parsed": "Analysing",
    "analyzed": "Analysed",
    "metadata_only": "Quick report only",
    "error": "Error",
}


def _fmt_time(ts: float | None) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else ""


def _fmt_dur(s: float | None) -> str:
    return f"{int(s) // 60}:{int(s) % 60:02d}" if s else ""


def create_app(paths: Paths | None = None) -> FastAPI:
    paths = (paths or Paths.default()).ensure()
    db = Database(paths.db)
    app = FastAPI(title="ReplayCoach", docs_url=None, redoc_url=None)
    app.mount("/static/shared", StaticFiles(directory=AIMCOACH_STATIC), name="shared")
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")

    def settings() -> Settings:
        return Settings.load(paths.settings)

    pipeline = Pipeline(db, paths, settings)

    def hero_names() -> dict[int, str]:
        try:
            raw = json.loads((paths.home / "heroes.json").read_text("utf-8"))
            return {int(k): v for k, v in raw.items()}
        except (OSError, ValueError):
            return {}

    env = templates.env
    env.filters["time"] = _fmt_time
    env.filters["dur"] = _fmt_dur
    env.filters["json"] = lambda v: json.dumps(v)
    env.globals.update(status_label=lambda s: STATUS_LABELS.get(s, s), fmt=fmt,
                       METRICS=METRICS, CATEGORIES=CATEGORIES,
                       hero=lambda h: hero_names().get(int(h), f"Hero {h}") if h else "?")

    def render(request: Request, name: str, **ctx):
        return templates.TemplateResponse(request, name, {"page": name.split(".")[0],
                                                          **site_ctx(request), **ctx})

    def api() -> DeadlockApi:
        return pipeline.api()

    @app.get("/")
    def index(request: Request):
        target = "/matches" if db.list_players() else "/players"
        return RedirectResponse(_base(request) + target, 307)

    # ---- players ---------------------------------------------------------------------------
    @app.get("/players", response_class=HTMLResponse)
    def players(request: Request, q: str = "", msg: str = ""):
        local = None
        sp = steam.find_steam_path(settings().steam_path)
        if sp:
            try:
                local = steam.current_account(sp)
            except OSError:
                local = None
        results, error = [], ""
        if q and parse_player_input(q) is None:
            try:
                results = api().steam_search(q)
            except ApiError as e:
                error = f"Search failed: {e}"
        return render(request, "players.html", players=[dict(p) for p in db.list_players()],
                      local=local, q=q, results=results, error=error, msg=msg)

    @app.post("/players")
    def add_player(request: Request, text: str = Form(""), name: str = Form("")):
        acct = parse_player_input(text)
        if acct is None:
            return RedirectResponse(_base(request) + f"/players?q={text}", 303)
        db.add_player(acct, name)
        db.enqueue("poll_player", {"account_id": acct}, dedupe_key=f"poll:{acct}")
        msg = f"Added {name or acct}. Recent matches are on their way."
        return RedirectResponse(_base(request) + f"/players?msg={msg}", 303)

    @app.post("/players/{account_id}/remove")
    def remove_player(request: Request, account_id: int):
        db.remove_player(account_id)
        return RedirectResponse(_base(request) + "/players", 303)

    @app.post("/players/{account_id}/poll")
    def poll_now(request: Request, account_id: int):
        db.enqueue("poll_player", {"account_id": account_id}, dedupe_key=f"poll:{account_id}")
        return RedirectResponse(_base(request) + "/matches", 303)

    # ---- matches ---------------------------------------------------------------------------
    def _rows(account_id: int | None):
        return [dict(r) for r in db.list_matches(account_id)]

    @app.get("/matches", response_class=HTMLResponse)
    def matches(request: Request, player: int | None = None):
        return render(request, "matches.html", matches=_rows(player), player=player,
                      players=[dict(p) for p in db.list_players()])

    @app.get("/matches/rows", response_class=HTMLResponse)
    def match_rows(request: Request, player: int | None = None):
        return render(request, "_match_rows.html", matches=_rows(player))

    @app.post("/matches/{match_id}/retry", response_class=HTMLResponse)
    def retry(request: Request, match_id: int):
        retry_match(db, paths, match_id)
        return render(request, "_match_rows.html", matches=_rows(None))

    @app.get("/matches/{match_id}/{account_id}", response_class=HTMLResponse)
    def report(request: Request, match_id: int, account_id: int, rescore: bool = False):
        row = db.get_match(match_id, account_id)
        rep = (pipeline.rescore(match_id, account_id) if rescore else None) or \
            read_report(pipeline.report_path(match_id, account_id))
        return render(request, "report.html", m=dict(row) if row else {"match_id": match_id},
                      rep=rep, account_id=account_id, groups=by_category())

    # ---- trends ----------------------------------------------------------------------------
    @app.get("/trends", response_class=HTMLResponse)
    def trends(request: Request, player: int | None = None, metric: str = "souls_per_min"):
        plist = [dict(p) for p in db.list_players()]
        if player is None and plist:
            player = plist[0]["account_id"]
        hist = [dict(r) for r in db.metric_history(player, metric)] if player else []
        hist.reverse()
        bench = db.bench_values(metric)
        median = sorted(bench)[len(bench) // 2] if bench else None
        since = time.time() - max(settings().bench_max_age_days, 1) * 86400 * 3
        focus = focus_areas(db, player, min_start_time=since) if player else []
        return render(request, "trends.html", players=plist, player=player, metric=metric,
                      hist=hist, pro_median=median, groups=by_category(), focus=focus)

    # ---- benchmark -------------------------------------------------------------------------
    @app.get("/benchmark", response_class=HTMLResponse)
    def benchmark(request: Request, q: str = "", who: str = ""):
        roster = load_roster(paths.roster)
        results, error = [], ""
        if q:
            try:
                results = api().steam_search(q)
            except ApiError as e:
                error = f"Search failed: {e}"
        counts = [dict(r) for r in db.bench_counts()]
        status = {}
        for b in db.bench_matches():
            status[b["status"]] = status.get(b["status"], 0) + 1
        return render(request, "benchmark.html", roster=roster, results=results, q=q,
                      who=who, error=error, counts=counts, status=status,
                      roster_path=str(paths.roster))

    @app.post("/benchmark/ids")
    def set_ids(request: Request, name: str = Form(...), ids: str = Form("")):
        roster = load_roster(paths.roster)
        parsed = [parse_player_input(x) for x in ids.replace(";", ",").split(",") if x.strip()]
        for p in roster:
            if p.name == name:
                p.account_ids = [i for i in parsed if i]
                break
        else:
            roster.append(Pro(name=name, account_ids=[i for i in parsed if i]))
        save_roster(paths.roster, roster)
        return RedirectResponse(_base(request) + "/benchmark", 303)

    @app.post("/benchmark/refresh")
    def bench_refresh(request: Request):
        db.enqueue("bench_poll", {}, dedupe_key="bench_poll")
        return RedirectResponse(_base(request) + "/benchmark", 303)

    # ---- jobs and settings -----------------------------------------------------------------
    @app.get("/jobs", response_class=HTMLResponse)
    def jobs(request: Request):
        return render(request, "jobs.html", jobs=[dict(j) for j in db.list_jobs(100)])

    @app.get("/settings", response_class=HTMLResponse)
    def settings_page(request: Request, saved: bool = False):
        return render(request, "settings.html", s=settings(), saved=saved,
                      boon=boon_version(), home=str(paths.home))

    @app.post("/settings")
    async def save_settings(request: Request):
        form = await request.form()
        cur = asdict(settings())
        for f in fields(Settings):
            if f.type in ("bool", bool):
                cur[f.name] = form.get(f.name) == "on"
            elif f.name in form:
                raw = str(form[f.name]).strip()
                if f.type in ("int", int):
                    cur[f.name] = int(float(raw or 0))
                elif f.type in ("float", float):
                    cur[f.name] = float(raw or 0)
                else:
                    cur[f.name] = raw
        Settings(**cur).save(paths.settings)
        return RedirectResponse(_base(request) + "/settings?saved=1", 303)

    return app
