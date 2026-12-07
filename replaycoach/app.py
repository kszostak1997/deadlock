"""ReplayCoach entry point.

``replaycoach run`` (default): job worker (polls tracked players, fetches, parses, analyses,
builds the pro benchmark) + localhost dashboard on http://127.0.0.1:8766.

Other commands:
    replaycoach web                      dashboard only
    replaycoach add-player ID_OR_URL     track a player (SteamID64/SteamID3/profile URL)
    replaycoach import-demo FILE.dem --player ID   analyse a demo you already have
    replaycoach work                     run queued jobs now, then exit
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from pathlib import Path

from .config import Settings
from .db import Database
from .deadlock.api import parse_player_input
from .jobs import Pipeline, Worker
from .paths import Paths

log = logging.getLogger("replaycoach")


def _settings_loader(paths: Paths):
    return lambda: Settings.load(paths.settings)


def cmd_run(paths: Paths, args) -> None:
    import uvicorn

    from .web.server import create_app

    db = Database(paths.db)
    settings = _settings_loader(paths)
    from deadlockweb.agent import game_running

    worker = Worker(Pipeline(db, paths, settings),
                    pause_when=lambda: settings().pause_while_playing and game_running())
    worker.start()
    try:
        uvicorn.run(create_app(paths), host="127.0.0.1", port=args.port or settings().web_port,
                    log_level="warning")
    finally:
        worker.stop()


def cmd_web(paths: Paths, args) -> None:
    import uvicorn

    from .web.server import create_app

    uvicorn.run(create_app(paths), host="127.0.0.1",
                port=args.port or Settings.load(paths.settings).web_port)


def cmd_add_player(paths: Paths, args) -> None:
    acct = parse_player_input(args.player)
    if acct is None:
        sys.exit("not a Steam id or profile link; use the Players page to search by name")
    db = Database(paths.db)
    db.add_player(acct, args.name or "")
    db.enqueue("poll_player", {"account_id": acct}, dedupe_key=f"poll:{acct}")
    print(f"tracking {acct}")


def cmd_import_demo(paths: Paths, args) -> None:
    from aimcoach.deadlock.fetch import import_local_replay

    src = Path(args.file)
    m = re.match(r"(\d+)", src.name)
    if not m:
        sys.exit("demo file name must start with the match id, e.g. 12345678.dem")
    mid = int(m.group(1))
    acct = parse_player_input(args.player)
    if acct is None:
        sys.exit("--player must be a SteamID64, SteamID3 or profile link")
    db = Database(paths.db)
    db.add_player(acct)
    db.upsert_match(mid, acct, status="downloaded")
    import_local_replay(src, paths.demos / f"{mid}.dem")
    db.enqueue("parse_demo", {"match_id": mid}, dedupe_key=f"parse:{mid}")
    print(f"queued match {mid}; run `replaycoach work` to analyse it now")


def cmd_work(paths: Paths, args) -> None:
    db = Database(paths.db)
    db.recover_running()
    n = Pipeline(db, paths, _settings_loader(paths)).run_pending()
    print(f"ran {n} job(s)")
    for j in db.list_jobs(10):
        print(f"  {j['kind']:<16} {j['status']:<7} {(j['last_error'] or '')[:100]}")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="replaycoach")
    p.add_argument("--home", help="data folder (default %%LOCALAPPDATA%%\\ReplayCoach)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("run")
    r.add_argument("--port", type=int)
    w = sub.add_parser("web")
    w.add_argument("--port", type=int)
    ap = sub.add_parser("add-player")
    ap.add_argument("player")
    ap.add_argument("--name")
    idm = sub.add_parser("import-demo")
    idm.add_argument("file")
    idm.add_argument("--player", required=True)
    sub.add_parser("work")
    p.set_defaults(port=None)
    args = p.parse_args(argv)
    paths = (Paths(Path(args.home)) if args.home else Paths.default()).ensure()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(paths.logs / "replaycoach.log")],
    )
    {"run": cmd_run, None: cmd_run, "web": cmd_web, "add-player": cmd_add_player,
     "import-demo": cmd_import_demo, "work": cmd_work}[args.cmd](paths, args)


if __name__ == "__main__":
    main()
