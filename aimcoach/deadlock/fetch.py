"""Replay auto-fetch building blocks (files + HTTP only).

Flow (driven by aimcoach.jobs):
1. session ends -> wait ``fetch_delay_s`` (replays are not available right away)
2. account id from loginusers.vdf -> match history -> matches overlapping the session
3. salts: Steam's HTTP cache first, then the API
4. download .dem.bz2 from Valve -> decompress -> parse -> sync
5. fallback: Deadlock's own replay folder (polled by ReplayFolderWatcher)
"""

from __future__ import annotations

import base64
import bz2
import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import httpx

from . import DEADLOCK_APP_ID
from .api import USER_AGENT, HistoryMatch, NotFound, ServerError

log = logging.getLogger(__name__)

DEMO_MAGIC = b"PBDEMS2\x00"
# Average Deadlock match is ~30-40 min; used when history gives no duration.
DEFAULT_MATCH_LEN_S = 45 * 60


# ---- 3. which matches belong to a session ----------------------------------------------------
def matches_in_session(history: Iterable[HistoryMatch], session_start: float,
                       session_end: float, slack_s: float = 300) -> list[HistoryMatch]:
    out = []
    for m in history:
        start = m.start_time
        end = m.end_time or start + DEFAULT_MATCH_LEN_S
        if start <= session_end + slack_s and end >= session_start - slack_s:
            out.append(m)
    return sorted(out, key=lambda m: m.start_time)


# ---- 4. salts from Steam's HTTP cache --------------------------------------------------------
_URL_RE = re.compile(
    rb"replay(\d+)\.valve\.net/" + str(DEADLOCK_APP_ID).encode() + rb"/(\d+)_(\d+)\.dem\.bz2"
)


@dataclass(frozen=True)
class CachedSalt:
    match_id: int
    cluster_id: int
    replay_salt: int
    source: Path

    @property
    def url(self) -> str:
        return (f"http://replay{self.cluster_id}.valve.net/{DEADLOCK_APP_ID}/"
                f"{self.match_id}_{self.replay_salt}.dem.bz2")


def steam_cache_dirs(steam_path: Path | None) -> list[Path]:
    """Candidate cache locations. UNVERIFIED which one (if any) holds replay URLs; all are
    scanned read-only. Steam's own CEF cache and its HTTP cache are the usual suspects."""
    dirs: list[Path] = []
    if steam_path:
        dirs += [steam_path / "appcache" / "httpcache", steam_path / "config" / "htmlcache",
                 steam_path / "htmlcache"]
    if la := os.environ.get("LOCALAPPDATA"):
        dirs += [Path(la) / "Steam" / "htmlcache"]
    return [d for d in dirs if d.is_dir()]


def scan_steam_cache(dirs: Iterable[Path], *, max_age_days: float = 14,
                     max_file_bytes: int = 64 << 20, max_files: int = 50_000
                     ) -> dict[int, CachedSalt]:
    found: dict[int, CachedSalt] = {}
    cutoff = time.time() - max_age_days * 86400
    n = 0
    for d in dirs:
        for root, _, files in os.walk(d):
            for name in files:
                n += 1
                if n > max_files:
                    return found
                p = Path(root) / name
                try:
                    st = p.stat()
                    if st.st_mtime < cutoff or st.st_size > max_file_bytes:
                        continue
                    data = p.read_bytes()
                except OSError:
                    continue
                for m in _URL_RE.finditer(data):
                    cs = CachedSalt(int(m.group(2)), int(m.group(1)), int(m.group(3)), p)
                    found[cs.match_id] = cs
    return found


# ---- 6. download + decompress ----------------------------------------------------------------
_BZ2, _GZIP, _ZSTD = b"BZh", b"\x1f\x8b", b"\x28\xb5\x2f\xfd"


def _bz2_stream(fi, fo) -> tuple[int, Exception | None]:
    """Multi-stream bzip2 decode. Returns (compressed bytes consumed, error or None) instead
    of raising, so a damaged tail can be reported precisely (and salvaged by the caller)."""
    dec = bz2.BZ2Decompressor()
    consumed = 0
    while True:
        block = dec.unused_data if dec.eof and dec.unused_data else fi.read(1 << 20)
        if dec.eof:
            if not block:
                return consumed, None
            if not block.startswith(_BZ2):  # trailing padding after the last stream
                return consumed, None
            dec = bz2.BZ2Decompressor()
        elif not block:
            return consumed, EOFError("compressed data ended before the end-of-stream marker")
        try:
            fo.write(dec.decompress(block))
        except OSError as e:
            return consumed, e
        consumed += len(block) - len(dec.unused_data)


def decompress_bz2(src: Path, dst: Path) -> Path:
    """Turn a downloaded replay into a .dem. Valve names them .dem.bz2 but serves zstd
    (seen Dec 2026), so the format is sniffed from the first bytes: zstd, bzip2, gzip or an
    uncompressed demo."""
    tmp = dst.with_suffix(dst.suffix + ".part")
    with open(src, "rb") as f:
        head = f.read(16)
    size = src.stat().st_size
    if head.startswith(DEMO_MAGIC):
        shutil.copyfile(src, tmp)
    elif head.startswith(_GZIP):
        import gzip

        with gzip.open(src, "rb") as fi, open(tmp, "wb") as fo:
            shutil.copyfileobj(fi, fo, 1 << 20)
    elif head.startswith(_ZSTD):  # what Valve actually serves for Deadlock (Dec 2026)
        import zstandard

        # Streaming read: handles several frames, frames without a content size and big
        # windows (up to 2 GiB) without loading the ~200 MB file into memory.
        dctx = zstandard.ZstdDecompressor(max_window_size=1 << 31)
        try:
            with open(src, "rb") as fi, open(tmp, "wb") as fo:
                with dctx.stream_reader(fi, read_across_frames=True) as r:
                    shutil.copyfileobj(r, fo, 1 << 20)
        except zstandard.ZstdError as e:
            raise ValueError(f"zstd data broken ({tmp.stat().st_size} bytes decompressed): "
                             f"{e}") from e
    elif head.startswith(_BZ2):
        with open(src, "rb") as fi, open(tmp, "wb") as fo:
            consumed, err = _bz2_stream(fi, fo)
        if err is not None:
            out = tmp.stat().st_size
            raise ValueError(f"bzip2 data broken at byte {consumed} of {size} "
                             f"({out} bytes decompressed): {err}")
    else:
        tmp.unlink(missing_ok=True)
        raise ValueError(f"unknown replay format, first bytes {head.hex(' ')} "
                         f"({size} bytes)")
    check_demo(tmp)
    tmp.replace(dst)
    return dst


def check_demo(path: Path) -> None:
    with open(path, "rb") as f:
        head = f.read(8)
    if head != DEMO_MAGIC:
        raise ValueError(f"{path.name} is not a Source 2 demo (header {head!r})")


DOWNLOAD_ATTEMPTS = 8
_CONTENT_RANGE = re.compile(r"bytes\s+(\d+)-\d+/(\d+)")
_GOOG_MD5 = re.compile(r"md5=([A-Za-z0-9+/=]+)")


def _md5_b64(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return base64.b64encode(h.digest()).decode()


def _fetch_bz2(url: str, bz: Path, client: httpx.Client, attempts: int,
               sleep: Callable[[float], None]) -> None:
    """Stream ``url`` into ``bz``, resuming with HTTP Range after a dropped connection.

    Valve's replay CDN serves ~200 MB files and sometimes closes the connection before the end,
    so a partial ``.part`` file is kept (also across job retries) and continued, not restarted.
    A sidecar ``.part.json`` remembers the URL and ETag the bytes came from; a resume is only
    trusted when they match, and the finished file is checked against the size and (when the
    server sends one, as Valve's Google storage does) the MD5.
    """
    meta_path = bz.with_suffix(bz.suffix + ".json")
    meta: dict = {}
    if bz.exists():
        try:
            meta = json.loads(meta_path.read_text())
        except (OSError, ValueError):
            meta = {}
        if meta.get("url") != url:  # unknown origin: don't append to it
            bz.unlink()
            meta = {}
    total: int | None = meta.get("total")
    md5: str | None = meta.get("md5")
    last: Exception | None = None

    def restart() -> None:
        bz.unlink(missing_ok=True)
        meta_path.unlink(missing_ok=True)

    for attempt in range(attempts):
        have = bz.stat().st_size if bz.exists() else 0
        if not (total is not None and have >= total):
            headers = {"User-Agent": USER_AGENT}
            if have:
                headers["Range"] = f"bytes={have}-"
                if meta.get("etag"):
                    headers["If-Range"] = meta["etag"]  # changed file -> full 200 response
            try:
                with client.stream("GET", url, headers=headers) as r:
                    if r.status_code == 404:
                        raise NotFound(f"replay not on Valve's server (yet or anymore): {url}")
                    if r.status_code == 416 and have:  # nothing left: we have all of it
                        pass
                    elif r.status_code >= 400:
                        raise ServerError(f"HTTP {r.status_code} downloading {url}")
                    else:
                        mode = "wb"
                        if r.status_code == 206:
                            m = _CONTENT_RANGE.search(r.headers.get("content-range", ""))
                            if not m or int(m.group(1)) != have:
                                raise ServerError(f"bad Content-Range "
                                                  f"{r.headers.get('content-range')!r} for {have}")
                            total, mode = int(m.group(2)), "ab"
                        else:  # 200: full body (Range ignored or file changed)
                            cl = r.headers.get("content-length")
                            total = int(cl) if cl and cl.isdigit() else None
                        goog = ",".join(r.headers.get_list("x-goog-hash"))
                        if m5 := _GOOG_MD5.search(goog):
                            md5 = m5.group(1)
                        meta = {"url": url, "etag": r.headers.get("etag"), "total": total,
                                "md5": md5}
                        meta_path.write_text(json.dumps(meta))
                        with open(bz, mode) as f:
                            for chunk in r.iter_bytes():  # unbuffered: nothing lost on a cut
                                f.write(chunk)
            except httpx.TransportError as e:
                last = e
            except ServerError as e:
                if "Content-Range" not in str(e):
                    raise
                last = e
                restart()
                total = md5 = None
                meta = {}
        size = bz.stat().st_size if bz.exists() else 0
        if size and (total is None or size == total):
            if md5 and _md5_b64(bz) != md5:
                last = ServerError("replay download corrupt (MD5 mismatch), starting over")
                restart()
                total = md5 = None
                meta = {}
            else:
                meta_path.unlink(missing_ok=True)
                return
        elif total is not None and size > total:
            last = ServerError(f"replay download too long ({size} > {total}), starting over")
            restart()
            total = md5 = None
            meta = {}
        elif last is None:
            last = ServerError(f"replay download stopped at {size} of {total} bytes")
        log.info("replay download interrupted at %d/%s bytes (%s), retrying (%d/%d)",
                 size, total or "?", last, attempt + 1, attempts)
        sleep(min(2 ** attempt, 30))
    raise ServerError(f"network error downloading replay: {last}")


def download_replay(url: str, dest_dem: Path, client: httpx.Client | None = None, *,
                    attempts: int = DOWNLOAD_ATTEMPTS,
                    sleep: Callable[[float], None] = time.sleep) -> Path:
    """Download a .dem.bz2 (resumable, verified) and decompress it to ``dest_dem``.

    If the compressed file still turns out corrupt it is deleted and downloaded once more from
    scratch, so a bad partial file can never block a match.
    """
    dest_dem.parent.mkdir(parents=True, exist_ok=True)
    bz = dest_dem.with_suffix(".dem.bz2.part")
    own = client is None
    client = client or httpx.Client(timeout=120, follow_redirects=True)
    try:
        for fresh in (False, True):
            try:
                _fetch_bz2(url, bz, client, attempts, sleep)
            except NotFound:
                bz.unlink(missing_ok=True)
                raise
            try:
                dem = decompress_bz2(bz, dest_dem)
            except (OSError, EOFError, ValueError) as e:
                if bz.exists():  # keep the start of the broken file for inspection
                    with open(bz, "rb") as fi:
                        bz.with_suffix(".bad").write_bytes(fi.read(1 << 20))
                    bz.unlink()
                dest_dem.with_suffix(dest_dem.suffix + ".part").unlink(missing_ok=True)
                if fresh:
                    raise ServerError(f"replay is corrupt after a fresh download: {e}") from e
                log.warning("replay %s did not decompress (%s); downloading it again", url, e)
                continue
            bz.unlink(missing_ok=True)
            return dem
        raise AssertionError("unreachable")
    finally:
        if own:
            client.close()


# ---- 7. local replay folder ------------------------------------------------------------------
_LOCAL_RE = re.compile(r"^(\d{6,})[^\\/]*\.dem(\.bz2)?$", re.IGNORECASE)


def find_local_replays(folders: Iterable[Path]) -> dict[int, Path]:
    out: dict[int, Path] = {}
    for d in folders:
        if not d.is_dir():
            continue
        for p in d.iterdir():
            m = _LOCAL_RE.match(p.name)
            if m and p.is_file():
                mid = int(m.group(1))
                if mid not in out or p.suffix == ".dem":
                    out[mid] = p
    return out


def import_local_replay(src: Path, dest_dem: Path) -> Path:
    dest_dem.parent.mkdir(parents=True, exist_ok=True)
    if src.suffix.lower() == ".bz2":
        return decompress_bz2(src, dest_dem)
    check_demo(src)
    shutil.copyfile(src, dest_dem)
    return dest_dem


class ReplayFolderWatcher:
    """Polls replay folders and reports demos it has not seen before."""

    def __init__(self, folders: Callable[[], list[Path]], on_new: Callable[[int, Path], None],
                 interval_s: float = 30):
        self.folders = folders
        self.on_new = on_new
        self.interval_s = interval_s
        self.seen: dict[int, float] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._primed = False

    def poll(self) -> list[int]:
        new = []
        for mid, p in find_local_replays(self.folders()).items():
            try:
                mtime = p.stat().st_mtime
            except OSError:
                continue
            if self.seen.get(mid) != mtime:
                self.seen[mid] = mtime
                new.append(mid)
                self.on_new(mid, p)
        return new

    def run(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll()
            except Exception:
                log.exception("replay folder poll failed")
            self._stop.wait(self.interval_s)

    def start(self) -> None:
        self._thread = threading.Thread(target=self.run, name="aimcoach-replays", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()


# ---- disk hygiene ----------------------------------------------------------------------------
def cleanup_demos(demos_dir: Path, keep_days: float = 7, now: float | None = None) -> list[Path]:
    """Delete raw .dem files older than ``keep_days``; parsed Parquet is kept."""
    now = time.time() if now is None else now
    removed = []
    if not demos_dir.is_dir():
        return removed
    for p in demos_dir.glob("*.dem*"):
        try:
            if now - p.stat().st_mtime > keep_days * 86400:
                p.unlink()
                removed.append(p)
        except OSError:
            pass
    return removed
