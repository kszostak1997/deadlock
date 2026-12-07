"""Run every analyzer for one player and write ``report.json`` next to the parsed match."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from ..deadlock.parse import ParsedMatch
from . import abilities, combat, economy, items, lane, metadata, movement, plays
from .context import MatchContext, Result
from .uses import find_uses

log = logging.getLogger(__name__)

ANALYZERS = ("lane", "economy", "items", "abilities", "movement", "combat", "plays")


def analyze_parsed(parsed: ParsedMatch, account_id: int,
                   items_catalog: dict[int, dict] | None = None) -> tuple[MatchContext, Result]:
    ctx = MatchContext(parsed, account_id, items_catalog=items_catalog or {})
    uses = find_uses(ctx)
    out = Result()
    steps = {
        "lane": lambda: lane.analyze(ctx),
        "economy": lambda: economy.analyze(ctx),
        "items": lambda: items.analyze(ctx, uses),
        "abilities": lambda: abilities.analyze(ctx, uses),
        "movement": lambda: movement.analyze(ctx, uses),
        "combat": lambda: combat.analyze(ctx),
        "plays": lambda: plays.analyze(ctx, uses),
    }
    for name in ANALYZERS:
        try:
            out.merge(steps[name]())
        except Exception as e:  # one broken analyzer must not sink the report
            log.exception("analyzer %s failed", name)
            out.notes.append(f"The {name} analysis failed on this replay ({type(e).__name__}).")
    missing = parsed.meta.get("missing") or []
    if missing:
        out.notes.append("Not in this replay (parser): " + ", ".join(missing))
    return ctx, out


def analyze_metadata(meta: dict, account_id: int,
                     items_catalog: dict[int, dict] | None = None) -> Result:
    return metadata.analyze(meta, account_id, items_catalog)


def write_report(path: Path, result: Result, tier: str, extra: dict | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"tier": tier, "metrics": result.metrics, "charts": result.charts,
            "notes": result.notes, **(extra or {})}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(body, default=_jsonable), "utf-8")
    tmp.replace(path)


def read_report(path: Path) -> dict | None:
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return None


def _jsonable(o):
    try:
        return float(o)
    except (TypeError, ValueError):
        return str(o)
