"""URL helpers shared by both dashboards so each works on its own (localhost, at /) and mounted
under a prefix of the combined website (``/aim``, ``/replay``; see ``deadlockweb``)."""

from __future__ import annotations

from starlette.requests import Request

# Where the other dashboard lives when each runs on its own on localhost.
LOCAL_SIBLINGS = {"/aim": "http://127.0.0.1:8765/", "/replay": "http://127.0.0.1:8766/"}


def _base(request: Request) -> str:
    """The prefix this app is mounted under ("" when it is the whole site)."""
    return str(request.scope.get("root_path", "")).rstrip("/")


def site_ctx(request: Request) -> dict:
    """Template globals: ``base`` for every link, and links to the sibling app and home."""
    base = _base(request)
    mounted = base != ""
    parent = base.rsplit("/", 1)[0] if mounted else ""
    return {
        "base": base,
        "mounted": mounted,
        "home_url": (parent + "/") if mounted else None,
        "aim_url": (parent + "/aim/") if mounted else LOCAL_SIBLINGS["/aim"],
        "replay_url": (parent + "/replay/") if mounted else LOCAL_SIBLINGS["/replay"],
    }
