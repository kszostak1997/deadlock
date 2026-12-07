"""The combined website: mounting, prefixed links, password, seeding."""

import base64

from fastapi.testclient import TestClient

from deadlockweb.app import create_site, seed_players
from deadlockweb.config import SiteConfig

KAMIL = "https://steamcommunity.com/profiles/76561198066352413"
KAMIL_ID = 76561198066352413 - 76561197960265728


def _client(tmp_path, **kw):
    cfg = SiteConfig(data_dir=tmp_path, run_workers=False, **kw)
    return cfg, TestClient(create_site(cfg))


def test_landing_and_health(tmp_path):
    _, c = _client(tmp_path)
    assert c.get("/healthz").json() == {"ok": True}
    r = c.get("/")
    assert r.status_code == 200
    assert 'href="/replay/"' in r.text and 'href="/aim/"' in r.text


def test_mounted_apps_use_prefixed_links(tmp_path):
    _, c = _client(tmp_path)
    r = c.get("/replay/players")
    assert r.status_code == 200
    assert 'href="/replay/matches"' in r.text
    assert 'href="/replay/static/shared/app.css"' in r.text
    assert 'href="/aim/"' in r.text  # sibling link stays on the site
    assert c.get("/replay/static/shared/app.css").status_code == 200
    r = c.get("/aim/matches")
    assert r.status_code == 200 and 'href="/aim/settings"' in r.text
    assert c.get("/aim/static/app.css").status_code == 200


def test_redirects_keep_prefix(tmp_path):
    _, c = _client(tmp_path)
    r = c.get("/replay/", follow_redirects=False)
    assert r.headers["location"] == "/replay/players"
    r = c.post("/replay/players", data={"text": KAMIL}, follow_redirects=False)
    assert r.headers["location"].startswith("/replay/players?msg=")
    r = c.get("/aim/", follow_redirects=False)
    assert r.headers["location"] == "/aim/matches"


def test_password(tmp_path):
    _, c = _client(tmp_path, site_password="s3cret")
    assert c.get("/healthz").status_code == 200
    assert c.get("/replay/players").status_code == 401
    good = base64.b64encode(b"any:s3cret").decode()
    bad = base64.b64encode(b"any:nope").decode()
    assert c.get("/", headers={"Authorization": f"Basic {bad}"}).status_code == 401
    assert c.get("/", headers={"Authorization": f"Basic {good}"}).status_code == 200


def test_seed_players_is_idempotent_and_respects_removal(tmp_path):
    from replaycoach.db import Database

    cfg, c = _client(tmp_path, seed_players=[KAMIL, "not an id"])
    paths = c.app.state.replay_paths
    assert seed_players(cfg, paths) == [KAMIL_ID]
    assert seed_players(cfg, paths) == [KAMIL_ID]
    db = Database(paths.db)
    assert [p["account_id"] for p in db.list_players()] == [KAMIL_ID]
    db.remove_player(KAMIL_ID)
    seed_players(cfg, paths)
    assert db.list_players() == []


def test_api_key_from_env(tmp_path, monkeypatch):
    from replaycoach.config import Settings

    monkeypatch.setenv("DEADLOCK_API_KEY", "k-123")
    assert Settings.load(tmp_path / "missing.json").deadlock_api_key == "k-123"
