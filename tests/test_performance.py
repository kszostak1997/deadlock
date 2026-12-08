"""Performance page: aiming skill and in-game performance, recent vs previous."""

from aimcoach.analysis import motor
from deadlockweb.performance import aim_performance, game_performance
from replaycoach.db import Database
from tests.aim_fakes import DPC, flicks_stream


def _sessions(gains, **kw):
    return [{"id": f"s{i}", "started_at": 1000.0 + i,
             "report": motor.analyze(flicks_stream(g, seed=i, **kw), DPC, dpi=800)}
            for i, g in enumerate(gains)]


def test_consistent_overshoot_suggests_lower_sensitivity():
    p = aim_performance(_sessions([1.12, 1.1, 1.14, 1.11]), dpi=800, sensitivity=1.2)
    sens = [s for s in p["suggestions"] if s["kind"] == "sensitivity"]
    assert sens and "lowering" in sens[0]["title"] and "from 1.20 to" in sens[0]["text"]
    assert any("overshoot consistently" in f for f in p["feedback"])
    assert p["cm_per_360"] > 0


def test_progression_detected():
    p = aim_performance(_sessions([1.15] * 5 + [1.0] * 5))
    gain = next(s for s in p["stats"] if s["id"] == "flick_gain")
    assert gain["trend"] == "improved" and p["verdict"] in ("progressing", "steady")
    assert not [s for s in p["suggestions"] if s["kind"] == "sensitivity"]


def test_right_side_cut_short_is_reported():
    p = aim_performance(_sessions([1.0, 1.0, 1.0], n=120, right_gain=0.8))
    assert any(s["kind"] == "physical" and "right" in s["title"] for s in p["suggestions"])


def test_no_sessions():
    assert aim_performance([])["verdict"] == "none"


def test_game_performance_improved_and_declined(tmp_path):
    db = Database(tmp_path / "rc.sqlite3")
    acct = 1
    db.add_player(acct, "me")
    for i in range(10):
        mid = 100 + i
        db.upsert_match(mid, acct, start_time=1000.0 + i, hero_id=7, result="win",
                        kills=5, deaths=2, assists=3, status="analyzed")
        newer = i >= 5
        db.save_metrics(mid, acct, 7, {"souls_per_min": 900 if newer else 700,
                                       "lane_deaths": 3 if newer else 1})
    p = game_performance(db, acct)
    by = {s["id"]: s for s in p["stats"]}
    assert by["souls_per_min"]["trend"] == "improved"
    assert by["lane_deaths"]["trend"] == "declined"
    kinds = {f["kind"] for f in p["feedback"]}
    assert {"improved", "declined"} <= kinds
    assert any("deaths before 10:00" in s["title"].lower() for s in p["suggestions"])


def test_game_performance_empty(tmp_path):
    db = Database(tmp_path / "rc.sqlite3")
    assert game_performance(db, 1)["verdict"] == "none"


def test_one_sided_undershoot_is_not_a_sensitivity_problem():
    p = aim_performance(_sessions([1.0] * 4, n=160, right_gain=0.75), sensitivity=1.0)
    assert not [s for s in p["suggestions"] if s["kind"] == "sensitivity"]
    assert any(s["kind"] == "physical" for s in p["suggestions"])
