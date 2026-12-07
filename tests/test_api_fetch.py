import bz2
import os
import time

import httpx
import pytest

from aimcoach.deadlock import fetch
from aimcoach.deadlock.api import (
    ApiDisabled,
    DeadlockApi,
    HistoryMatch,
    InvalidResponse,
    NotFound,
    RateLimited,
    RateLimiter,
    ServerError,
    parse_history,
    parse_salts,
)


def _api(handler, **kw):
    return DeadlockApi("https://api.test", client=httpx.Client(
        transport=httpx.MockTransport(handler)), **kw)


def test_history_validation_shapes():
    items = [{"match_id": 1, "start_time": 100, "match_duration_s": 30, "hero_id": 4}]
    assert parse_history(items)[0] == HistoryMatch(1, 100.0, 30, 4)
    assert parse_history({"matches": items})[0].match_id == 1
    with pytest.raises(InvalidResponse):
        parse_history([{"start_time": 1}])
    with pytest.raises(InvalidResponse):
        parse_history("nope")


def test_salts_validation_and_url():
    s = parse_salts({"match_id": 9, "cluster_id": 271, "replay_salt": 55, "metadata_salt": 1}, 9)
    assert s.replay_url() == "http://replay271.valve.net/1422450/9_55.dem.bz2"
    s = parse_salts({"match_id": 9, "demo_url": "https://x/9.dem.bz2"}, 9)
    assert s.replay_url() == "https://x/9.dem.bz2"
    with pytest.raises(InvalidResponse):
        parse_salts({"match_id": 8, "cluster_id": 1, "replay_salt": 2}, 9)
    with pytest.raises(InvalidResponse):
        parse_salts({"match_id": 9}, 9)


def test_http_errors_map_to_exceptions():
    codes = iter([404, 502, 429])

    def handler(req):
        return httpx.Response(next(codes), headers={"Retry-After": "120"})

    api = _api(handler, limiter=RateLimiter({}))
    with pytest.raises(NotFound):
        api.salts(1)
    with pytest.raises(ServerError):
        api.salts(1)
    with pytest.raises(RateLimited) as e:
        api.salts(1)
    assert e.value.retry_after_s == 120


def test_privacy_toggle_sends_nothing():
    def handler(req):
        raise AssertionError("no request may be sent")

    with pytest.raises(ApiDisabled):
        _api(handler, enabled=False).match_history(123)


def test_rate_limiter_and_key_header():
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"match_id": 1, "cluster_id": 1, "replay_salt": 2})

    clock = [1000.0]
    api = _api(handler, api_key="k", limiter=RateLimiter({"salts": 3}, clock=lambda: clock[0]))
    for _ in range(3):
        api.salts(1)
    with pytest.raises(RateLimited):
        api.salts(1)
    clock[0] += 3601
    api.salts(1)
    assert seen[0].headers["X-API-Key"] == "k"
    assert "123" not in str(seen[0].url)


def test_matches_in_session():
    h = [HistoryMatch(1, 1000, 1800, 1), HistoryMatch(2, 5000, 1800, 1),
         HistoryMatch(3, 9000, None, 1)]
    got = fetch.matches_in_session(h, 900, 7000)
    assert [m.match_id for m in got] == [1, 2]


def test_scan_steam_cache(tmp_path):
    d = tmp_path / "httpcache" / "ab"
    d.mkdir(parents=True)
    (d / "f_000001").write_bytes(
        b"\x00junk GET http://replay183.valve.net/1422450/38123456_987654321.dem.bz2 \x00"
        b"http://replay183.valve.net/1422450/38123456_111.meta.bz2")
    old = d / "old"
    old.write_bytes(b"replay1.valve.net/1422450/1_2.dem.bz2")
    os.utime(old, (time.time() - 30 * 86400,) * 2)
    found = fetch.scan_steam_cache([tmp_path / "httpcache"])
    assert set(found) == {38123456}
    assert found[38123456].url.endswith("/38123456_987654321.dem.bz2")


def test_local_replays_and_decompress(tmp_path):
    (tmp_path / "38000001.dem.bz2").write_bytes(bz2.compress(fetch.DEMO_MAGIC + b"x"))
    (tmp_path / "notes.txt").write_text("x")
    found = fetch.find_local_replays([tmp_path])
    assert list(found) == [38000001]
    out = fetch.import_local_replay(found[38000001], tmp_path / "out" / "38000001.dem")
    assert out.read_bytes().startswith(fetch.DEMO_MAGIC)
    (tmp_path / "bad.dem").write_bytes(b"nope")
    with pytest.raises(ValueError):
        fetch.check_demo(tmp_path / "bad.dem")


def test_download_replay(tmp_path):
    payload = bz2.compress(fetch.DEMO_MAGIC + b"abc")
    client = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, content=payload) if "ok" in str(r.url)
        else httpx.Response(404)))
    out = fetch.download_replay("http://h/ok.dem.bz2", tmp_path / "1.dem", client)
    assert out.read_bytes() == fetch.DEMO_MAGIC + b"abc"
    with pytest.raises(NotFound):
        fetch.download_replay("http://h/missing.dem.bz2", tmp_path / "2.dem", client)
    assert not list(tmp_path.glob("*.part"))


def test_cleanup_demos(tmp_path):
    new, old = tmp_path / "1.dem", tmp_path / "2.dem"
    new.write_bytes(b"x")
    old.write_bytes(b"x")
    os.utime(old, (time.time() - 8 * 86400,) * 2)
    assert fetch.cleanup_demos(tmp_path, 7) == [old]
    assert new.exists()


def test_replay_folder_watcher(tmp_path):
    seen = []
    w = fetch.ReplayFolderWatcher(lambda: [tmp_path], lambda m, p: seen.append(m))
    w.poll()
    (tmp_path / "38000002.dem").write_bytes(fetch.DEMO_MAGIC)
    assert w.poll() == [38000002]
    assert w.poll() == []


class _CutStream(httpx.SyncByteStream):
    """Sends ``data`` then drops the connection, like Valve's CDN did."""

    def __init__(self, data: bytes, cut: bool):
        self.data, self.cut = data, cut

    def __iter__(self):
        yield self.data
        if self.cut:
            raise httpx.RemoteProtocolError("peer closed connection")


def test_download_replay_resumes_after_cut(tmp_path):
    payload = bz2.compress(fetch.DEMO_MAGIC + bytes(range(256)) * 400)
    total = len(payload)
    ranges = []

    def handler(r):
        rng = r.headers.get("range")
        ranges.append(rng)
        start = int(rng.split("=")[1].rstrip("-")) if rng else 0
        end = min(start + total // 3, total)  # each response stops a third of the way
        part = payload[start:end]
        status = 206 if rng else 200
        headers = {"content-length": str(total - start)}
        if rng:
            headers["content-range"] = f"bytes {start}-{total - 1}/{total}"
        return httpx.Response(status, headers=headers, stream=_CutStream(part, end < total))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    out = fetch.download_replay("http://h/1.dem.bz2", tmp_path / "1.dem", client,
                                sleep=lambda s: None)
    assert out.read_bytes() == fetch.DEMO_MAGIC + bytes(range(256)) * 400
    assert ranges[0] is None and all(r.startswith("bytes=") for r in ranges[1:])
    assert len(ranges) >= 3
    assert not list(tmp_path.glob("*.part"))


def test_download_replay_keeps_part_when_giving_up(tmp_path):
    payload = bz2.compress(fetch.DEMO_MAGIC + b"x" * 5000)

    def handler(r):
        rng = r.headers.get("range")
        start = int(rng.split("=")[1].rstrip("-")) if rng else 0
        h = {"content-length": str(len(payload) - start)}
        if rng:
            h["content-range"] = f"bytes {start}-{len(payload) - 1}/{len(payload)}"
        return httpx.Response(206 if rng else 200, headers=h,
                              stream=_CutStream(payload[start:start + 10], True))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(fetch.ServerError):
        fetch.download_replay("http://h/1.dem.bz2", tmp_path / "1.dem", client, attempts=3,
                              sleep=lambda s: None)
    part = tmp_path / "1.dem.bz2.part"
    assert part.stat().st_size == 30  # kept for the next job retry, which resumes from here


def _range_server(payload: bytes, md5: str | None = None, cut_every: int | None = None):
    calls = []

    def handler(r):
        rng = r.headers.get("range")
        calls.append(rng)
        start = int(rng.split("=")[1].rstrip("-")) if rng else 0
        end = min(start + cut_every, len(payload)) if cut_every else len(payload)
        h = {"content-length": str(len(payload) - start), "etag": '"e1"'}
        if md5:
            h["x-goog-hash"] = f"crc32c=AAAA==,md5={md5}"
        if rng:
            h["content-range"] = f"bytes {start}-{len(payload) - 1}/{len(payload)}"
        return httpx.Response(206 if rng else 200, headers=h,
                              stream=_CutStream(payload[start:end], end < len(payload)))
    return handler, calls


def test_download_replay_ignores_part_of_unknown_origin(tmp_path):
    payload = bz2.compress(fetch.DEMO_MAGIC + b"y" * 3000)
    (tmp_path / "1.dem.bz2.part").write_bytes(b"garbage from an older version")
    handler, calls = _range_server(payload)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    out = fetch.download_replay("http://h/1.dem.bz2", tmp_path / "1.dem", client,
                                sleep=lambda s: None)
    assert out.read_bytes() == fetch.DEMO_MAGIC + b"y" * 3000
    assert calls == [None]
    assert not list(tmp_path.glob("*.part*"))


def test_download_replay_md5_mismatch_starts_over(tmp_path):
    import base64
    import hashlib

    payload = bz2.compress(fetch.DEMO_MAGIC + b"z" * 3000)
    good = base64.b64encode(hashlib.md5(payload).digest()).decode()
    bad = base64.b64encode(hashlib.md5(b"other").digest()).decode()
    # First a server whose MD5 never matches: gives up with an error and leaves no junk.
    handler, _ = _range_server(payload, md5=bad)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(fetch.ServerError):
        fetch.download_replay("http://h/1.dem.bz2", tmp_path / "1.dem", client, attempts=2,
                              sleep=lambda s: None)
    # A correct MD5 with cuts on the way passes.
    handler, calls = _range_server(payload, md5=good, cut_every=len(payload) // 3)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    out = fetch.download_replay("http://h/1.dem.bz2", tmp_path / "1.dem", client,
                                sleep=lambda s: None)
    assert out.read_bytes() == fetch.DEMO_MAGIC + b"z" * 3000
    assert len(calls) >= 3


def test_download_replay_redownloads_when_bz2_is_corrupt(tmp_path):
    good = bz2.compress(fetch.DEMO_MAGIC + b"q" * 3000)
    served = [b"BZh9" + b"\x00" * len(good), good]  # first body is corrupt, second is fine

    def handler(r):
        body = served.pop(0) if len(served) > 1 else served[0]
        return httpx.Response(200, content=body)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    out = fetch.download_replay("http://h/1.dem.bz2", tmp_path / "1.dem", client,
                                sleep=lambda s: None)
    assert out.read_bytes() == fetch.DEMO_MAGIC + b"q" * 3000


def test_decompress_sniffs_format(tmp_path):
    import gzip

    demo = fetch.DEMO_MAGIC + b"w" * 500
    import zstandard

    zc = zstandard.ZstdCompressor()
    two_frames = zc.compress(demo[:200]) + zstandard.ZstdCompressor(
        write_content_size=False).compress(demo[200:])
    cases = {"raw": demo, "gz": gzip.compress(demo), "bz": bz2.compress(demo) + bz2.compress(b""),
             "zst": zc.compress(demo), "zst2": two_frames,
             "bzpad": bz2.compress(demo) + b"\x00" * 100}
    for name, data in cases.items():
        src = tmp_path / f"{name}.in"
        src.write_bytes(data)
        assert fetch.decompress_bz2(src, tmp_path / f"{name}.dem").read_bytes() == demo, name
    src = tmp_path / "junk.in"
    src.write_bytes(b"\x01\x02\x03junk")
    with pytest.raises(ValueError, match="01 02 03"):
        fetch.decompress_bz2(src, tmp_path / "junk.dem")
    broken = bytearray(bz2.compress(demo * 50))
    broken[len(broken) // 2] ^= 0xFF
    src.write_bytes(bytes(broken))
    with pytest.raises(ValueError, match="bzip2 data broken"):
        fetch.decompress_bz2(src, tmp_path / "broken.dem")
    broken = bytearray(zstandard.ZstdCompressor(write_checksum=True).compress(demo * 50))
    broken[len(broken) // 2] ^= 0xFF
    src.write_bytes(bytes(broken))
    with pytest.raises(ValueError, match="zstd data broken"):
        fetch.decompress_bz2(src, tmp_path / "broken.dem")
