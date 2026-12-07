"""The pro roster: ``pros.toml`` in the data folder (seeded from the bundled copy)."""

from __future__ import annotations

import shutil
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

BUNDLED = Path(__file__).with_name("pros.toml")


@dataclass
class Pro:
    name: str
    region: str = ""
    team: str = ""
    account_ids: list[int] = field(default_factory=list)


def ensure_roster(path: Path) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BUNDLED, path)
    return path


def load_roster(path: Path) -> list[Pro]:
    data = tomllib.loads(ensure_roster(path).read_text("utf-8"))
    out = []
    for p in data.get("pro", []):
        ids = [int(x) for x in p.get("account_ids", []) if str(x).strip().isdigit()]
        out.append(Pro(name=str(p.get("name", "?")), region=str(p.get("region", "")),
                       team=str(p.get("team", "")), account_ids=ids))
    return out


def save_roster(path: Path, pros: list[Pro]) -> None:
    lines = [ln for ln in BUNDLED.read_text("utf-8").splitlines() if ln.startswith("#")]
    for p in pros:
        lines += ["", "[[pro]]", f"name = {_q(p.name)}", f"region = {_q(p.region)}"]
        if p.team:
            lines.append(f"team = {_q(p.team)}")
        lines.append(f"account_ids = [{', '.join(str(i) for i in p.account_ids)}]")
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", "utf-8")
    tmp.replace(path)


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def roster_accounts(pros: list[Pro]) -> dict[int, Pro]:
    return {a: p for p in pros for a in p.account_ids}
