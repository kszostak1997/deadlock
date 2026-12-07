"""ReplayCoach: analyzers on a synthetic match, the full pipeline with fakes, the benchmark,
and the dashboard pages."""

from __future__ import annotations

import bz2

import httpx
import pytest
from fastapi.testclient import TestClient

from aimcoach.deadlock.fetch import DEMO_MAGIC
from replaycoach.analysis.report import analyze_parsed
from replaycoach.benchmark import compare as cmp
from replaycoach.benchmark.roster import Pro, load_roster, save_roster
from replaycoach.config import Settings
from replaycoach.db import Database
from replaycoach.deadlock.api import DeadlockApi, RateLimited, parse_history, parse_player_input
from replaycoach.deadlock.parse import load_parsed, parse_demo
from replaycoach.jobs import Pipeline
from replaycoach.paths import Paths

from . import replay_fakes as F


@pytest.fixture
def rpaths(tmp_path, monkeypatch):
    monkeypatch.setenv("REPLAYCOACH_HOME", str(tmp_path / "rc"))
    return Paths(tmp_path / "rc").ensure()


@pytest.fixture
def parsed(tmp_path):
    return parse_demo(tmp_path / "x.dem", tmp_path / "out", demo_factory=F.FakeDemo,
                      name_lookup=F.names)


# ---- input parsing -----------------------------------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("https://steamcommunity.com/profiles/76561197960265839/", 111),
    ("76561197960265839", 111),
    ("[U:1:111]", 111),
    ("111", 111),
    ("https://statlocker.gg/profile/12345678", 12345678),
    ("some name", None),
])
def test_parse_player_input(text, expected):
    assert parse_player_input(text) == expected


def test_parse_history_result_and_mode():
    h = parse_history([{"match_id": 1, "start_time": 10, "match_duration_s": 1800,
                        "hero_id": 7, "player_team": 1, "match_result": 1, "match_mode": 2,
                        "player_kills": 5}])[0]
    assert h.result == "win" and h.match_mode == 2 and h.kills == 5


# ---- parse + analyzers -------------------------------------------------------------------------
def test_parse_roundtrip(parsed, tmp_path):
    again = load_parsed(tmp_path / "out")
    assert set(parsed.frames) == set(again.frames)
    assert again.names["abilities"][F.DASH] == "citadel_ability_dash"
    assert "neutral_deaths" in again.frames and again.meta["missing"] == []


def test_analyzers(parsed):
    ctx, res = analyze_parsed(parsed, F.ME)
    m = res.metrics
    assert ctx.hero_id == 7 and ctx.team == 2
    # Economy: 12 souls/s => 720/min; denies; lane opponent denied 10 in the first 10 min.
    assert m["souls_per_min_lane"] == pytest.approx(720, rel=0.02)
    assert m["denied_against"] == pytest.approx(10, abs=1)
    assert m["share_lane"] == pytest.approx(8000 / 14000 * 100, rel=0.01)
    assert m["camps_per_min"] == pytest.approx(3 / 10, rel=0.01)
    # Items: bought at 5:00, used twice, died at 12:00 with it ready.
    assert m["items_bought"] == 1 and m["active_items_owned"] == 1
    assert m["active_uses_per_10"] == pytest.approx(10 * 2 / 15, rel=0.01)
    assert m["died_with_active_ready"] == 1
    assert 0 < m["active_cd_eff"] < 25
    # Abilities: 10 s cooldown, cast every 20 s => about 50 % efficiency.
    assert 40 < m["ability_cd_eff"] < 60
    assert m["ult_casts"] == 1
    # Movement: dashes recognised by name, every other one chained into a jump.
    assert m["dashes_per_min"] == pytest.approx(3, rel=0.1)
    assert m["dash_jumps"] >= 25
    assert m["longest_chain"] == 2
    assert m["move_speed_ooc"] > 0
    # Combat: one death, alone (ally is far away).
    assert m["deaths"] == 1 and m["isolated_deaths"] == 1
    assert m["time_dead_pct"] == pytest.approx(30 / DUR_S * 100, rel=0.05)
    assert m["teamfight_presence"] == 50
    assert res.charts["net_worth"]["t"]


def test_lane_route_and_death_context(parsed):
    _, res = analyze_parsed(parsed, F.ME)
    m = res.metrics
    # Lane: opponent earns 14/s vs my 12/s => -1200 at 10:00; equal last hits; the only lane
    # hero damage is mine (100 at 3:19); no deaths before 10:00.
    assert m["nw_lead_10"] == pytest.approx(-1200, abs=20)
    assert m["lh_lead_10"] == pytest.approx(0, abs=1)
    assert m["lane_damage_share"] == 100
    assert m["lane_deaths"] == 0
    # Farming: 720/min while alive; ~1.27 m/s walking => ~945 souls per 100 m.
    assert m["souls_per_min_alive"] == pytest.approx(720, rel=0.02)
    assert m["souls_per_100m"] == pytest.approx(945, rel=0.05)
    # Route: three camps after 10:00, no waves (troopers only die in lane).
    assert m["farm_stops_per_min"] == pytest.approx(3 / 10, rel=0.01)
    assert m["waves_per_min"] == 0
    assert [s["kind"] for s in res.charts["route"]["stops"]] == ["camp"] * 3
    # Died alone, nobody near: isolated but not outnumbered.
    assert m["deaths_outnumbered"] == 0
    death = res.charts["deaths"]["rows"][0]
    assert death["enemies_near"] == 0 and death["outnumbered"] is False


DUR_S = F.DUR_S


def test_opponent_dash_not_counted(parsed):
    _, res = analyze_parsed(parsed, F.OPP)
    assert res.metrics["dashes_per_min"] == pytest.approx(1 / 20, rel=0.1)


# ---- pipeline ----------------------------------------------------------------------------------
class FakeApi(DeadlockApi):
    def __init__(self, history: dict[int, list[dict]]):
        super().__init__("https://api.test", enabled=True)
        self.hist = history
        self.calls: list[str] = []

    def _get(self, path, params=None):
        self.calls.append(path)
        if path.endswith("/match-history"):
            return self.hist.get(int(path.split("/")[3]), [])
        if path.endswith("/metadata"):
            return F.metadata()
        if path.endswith("/salts"):
            return {"match_id": 555, "demo_url": "http://replay1.valve.test/555.dem.bz2"}
        if path == "/v1/assets/items":
            return [{"id": F.METAL_SKIN, "name": "Metal Skin", "item_tier": 3, "cost": 3000,
                     "is_active_item": True}]
        if path == "/v1/assets/heroes":
            return [{"id": 7, "name": "Seven"}]
        raise AssertionError(path)


def _pipeline(rpaths, api) -> Pipeline:
    demo = bz2.compress(DEMO_MAGIC + b"\x00" * 64)
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=demo)))
    db = Database(rpaths.db)
    return Pipeline(db, rpaths, lambda: Settings(), http=http, demo_factory=F.FakeDemo,
                    name_lookup=F.names, api_override=api)


def test_pipeline_end_to_end(rpaths):
    import time

    now = time.time()
    hist = {F.ME: [{"match_id": 555, "start_time": now - 3600, "match_duration_s": DUR_S,
                    "hero_id": 7, "player_team": 0, "match_result": 0}],
            F.OPP: [{"match_id": 555, "start_time": now - 3600, "match_duration_s": DUR_S,
                     "hero_id": 9, "match_mode": 2}]}
    api = FakeApi(hist)
    pipe = _pipeline(rpaths, api)
    db = pipe.db
    # Opponent is a "pro" in the roster: the same replay becomes a benchmark sample.
    save_roster(rpaths.roster, [Pro("ProGuy", "NA", account_ids=[F.OPP])])
    db.add_player(F.ME, "me")
    db.enqueue("items_catalog", {})
    db.enqueue("bench_poll", {})
    db.enqueue("poll_players", {})
    pipe.run_pending()

    row = db.get_match(555, F.ME)
    assert row["status"] == "analyzed", [dict(j) for j in db.list_jobs()]
    assert row["result"] == "win" and row["hero_id"] == 7
    rep = pipe.rescore(555, F.ME)
    assert rep["tier"] == "replay" and rep["metrics"]["first_t3_min"] == pytest.approx(5)
    assert db.bench_matches("analyzed")[0]["kind"] == "league"
    assert db.bench_values("souls_per_min")
    # One pro sample is below the minimum, so no percentile yet.
    assert rep["compare"]["souls_per_min"]["scope"] == "none"
    assert (rpaths.home / "heroes.json").exists()


def test_metadata_only_report(rpaths):
    api = FakeApi({})
    pipe = _pipeline(rpaths, api)
    pipe.db.add_player(F.ME)
    pipe.db.upsert_match(555, F.ME, status="pending")
    pipe.fetch_metadata({"match_id": 555})
    rep = pipe.rescore(555, F.ME)
    assert rep["tier"] == "metadata"
    assert rep["metrics"]["souls_per_min_lane"] == pytest.approx(720, rel=0.05)
    assert pipe.db.get_match(555, F.ME)["kills"] == 3


# ---- benchmark comparison ----------------------------------------------------------------------
def test_compare_percentiles(rpaths):
    db = Database(rpaths.db)
    for i in range(10):
        db.save_bench_samples(i, 900 + i, 7, "pub", None,
                              {"souls_per_min": 600 + 20 * i, "deaths_per_10": 1 + 0.2 * i,
                               "active_cd_eff": 50 + i})
    comp = cmp.compare(db, {"souls_per_min": 700, "deaths_per_10": 0.5, "active_cd_eff": 10},
                       hero_id=7)
    assert comp["souls_per_min"].percentile == pytest.approx(55)  # ties count half
    assert comp["deaths_per_10"].percentile == 100        # lower is better
    gap = cmp.pro_gap(comp)
    assert gap[0]["metric"] == "active_cd_eff"
    scores = cmp.category_scores(comp)
    assert scores["combat"] == 100 and scores["items"] == 0


def test_focus_areas_prefer_consistent_gaps(rpaths):
    db = Database(rpaths.db)
    for i in range(10):
        db.save_bench_samples(i, 900 + i, 7, "pub", None,
                              {"souls_per_min": 600 + 20 * i, "deaths_per_10": 1 + 0.2 * i,
                               "active_cd_eff": 50 + i})
    db.add_player(F.ME)
    for g in range(4):
        mid = 1000 + g
        db.upsert_match(mid, F.ME, status="analyzed", start_time=float(g), hero_id=7)
        # Farming is always below the pros; deaths are fine; one bad active-item game.
        db.save_metrics(mid, F.ME, 7, {"souls_per_min": 550, "deaths_per_10": 0.5,
                                       "active_cd_eff": 10 if g == 0 else 80})
    focus = cmp.focus_areas(db, F.ME)
    assert [f["metric"] for f in focus] == ["souls_per_min"]
    assert focus[0]["games"] == 4 and focus[0]["gap_games"] == 4


def test_roster_roundtrip(rpaths):
    pros = load_roster(rpaths.roster)
    assert len(pros) > 30 and all(not p.account_ids for p in pros)
    pros[0].account_ids = [1, 2]
    save_roster(rpaths.roster, pros)
    assert load_roster(rpaths.roster)[0].account_ids == [1, 2]


# ---- web ---------------------------------------------------------------------------------------
def test_pages_render(rpaths):
    from replaycoach.web.server import create_app

    pipe = _pipeline(rpaths, FakeApi({}))
    pipe.db.add_player(F.ME, "me")
    pipe.db.upsert_match(555, F.ME, status="downloaded", start_time=1.0)
    (rpaths.demos / "555.dem").write_bytes(DEMO_MAGIC)
    pipe.db.enqueue("parse_demo", {"match_id": 555})
    pipe.run_pending()
    c = TestClient(create_app(rpaths))
    for url in ("/matches", "/matches/rows", "/matches/555/111", "/trends", "/benchmark",
                "/players", "/jobs", "/settings", "/trends?metric=dashes_per_min"):
        r = c.get(url)
        assert r.status_code == 200, (url, r.text[:500])
    page = c.get("/matches/555/111").text
    assert "Dashes per minute" in page
    assert "Died with a defensive item ready" in page and "Plays" in page
    r = c.post("/players", data={"text": "76561197960265839"}, follow_redirects=False)
    assert r.status_code == 303


def test_replay_url_asked_once_and_rate_limit_shows_waiting(rpaths):
    api = FakeApi({})
    pipe = _pipeline(rpaths, api)
    pipe.db.add_player(F.ME)
    pipe.db.upsert_match(555, F.ME, status="metadata")
    assert pipe._replay_url(555) == pipe._replay_url(555)
    assert sum(c.endswith("/salts") for c in api.calls) == 1

    pipe.db.upsert_match(556, F.ME, status="metadata")
    api.limiter.limits["salts"] = 1  # already spent above
    with pytest.raises(RateLimited):
        pipe.download_replay({"match_id": 556})
    row = pipe.db.get_match(556, F.ME)
    assert row["status"] == "metadata" and "waiting for a replay link" in row["error"]


# ---- play checks -------------------------------------------------------------------------------
ITEMS = {F.METAL_SKIN: {"name": "Metal Skin", "is_active": True}}


def _plays(tmp_path, names=F.names):
    p = parse_demo(tmp_path / "x.dem", tmp_path / "out", demo_factory=F.FakeDemo,
                   name_lookup=names)
    p = load_parsed(tmp_path / "out")          # through names.json, like the real pipeline
    _, r = analyze_parsed(p, F.ME, ITEMS)
    return r, {row["check"]: row for row in r.charts["plays"]["rows"]}


def test_plays_generic_hero(tmp_path):
    r, rows = _plays(tmp_path)
    assert "died_defensive_ready" in rows and "Metal Skin" in rows["died_defensive_ready"]["detail"]
    assert rows["died_defensive_ready"]["t"] == 12.0
    assert "greedy_low_hp_death" in rows
    assert "multi_kill" in rows and rows["multi_kill"]["kind"] == "good"
    assert "urn_delivered" in rows
    assert "lifeswap_bad_trade" not in rows            # Seven has no life-swap ultimate
    assert r.metrics["play_died_defensive_ready"] == 1
    assert 0 <= r.metrics["play_score"] < 100
    assert r.metrics["critical_plays_per_10"] > 0


def test_plays_geist_soul_exchange(tmp_path):
    r, rows = _plays(tmp_path, F.geist_names)
    assert "Soul Exchange" in rows["died_save_ready"]["detail"]
    assert rows["lifeswap_bad_trade"]["t"] == 8.0
    assert "ult_whiff" not in rows                     # Soul Exchange isn't a damage ult
    assert r.charts["checks_active"]["hero"] == "Lady Geist"


def test_map_pickups(tmp_path):
    r, _ = _plays(tmp_path)
    assert r.metrics["crates_broken"] == 3             # far crate and bell don't count
    assert r.metrics["snacks_eaten"] == 2              # opponent's snack doesn't count
    assert r.metrics["permanent_buffs"] == 1
    assert r.metrics["powerups_taken"] == 1
    assert r.metrics["sinners_hits"] == 2


def test_play_metrics_in_catalog():
    from replaycoach.analysis.catalog import METRICS
    from replaycoach.analysis.plays import CHECKS

    assert all(f"play_{c}" in METRICS for c in CHECKS)
    assert METRICS["play_died_save_ready"].better == "low"
    assert METRICS["play_multi_kill"].better == "high"


def test_play_rules_parse():
    from replaycoach.analysis.plays import load_rules

    rules = load_rules()
    assert any("geist" in h["hero"] for h in rules["hero"])
    for h in rules["hero"]:
        assert set(h["kinds"]) <= {"save", "escape", "heal", "lifeswap", "utility"}, h
