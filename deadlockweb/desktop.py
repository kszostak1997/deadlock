"""Deadlock Coach desktop app (Windows): one window for the site connection, aim tracking and
picking matches to download. Built into DeadlockCoach.exe by .github/workflows/windows-app.yml.

Run from source: ``uv run deadlock-desktop``. ``--self-test FILE`` imports everything the exe
needs, writes "ok" to FILE and exits (the build checks the exe with it).
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import queue
import sys
import threading
import webbrowser
from pathlib import Path

log = logging.getLogger("deadlock-desktop")

APP_NAME = "Deadlock Coach"
LOCAL_STATUS = {None: "", "pending": "queued", "metadata": "quick report, replay pending",
                "downloading": "downloading replay", "downloaded": "parsing",
                "parsed": "analysing", "analyzed": "analysed", "metadata_only": "quick report only",
                "error": "error (select to retry)"}


def _fmt_time(ts) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else ""


def _f(v, fmt="{:.2f}", suffix="") -> str:
    return "–" if v is None else fmt.format(v) + suffix


class QueueHandler(logging.Handler):
    def __init__(self, q: queue.Queue):
        super().__init__()
        self.q = q

    def emit(self, record):
        self.q.put(self.format(record))


class App:
    def __init__(self, core):
        import tkinter as tk
        from tkinter import ttk

        self.tk, self.ttk = tk, ttk
        self.core = core
        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.geometry("980x680")
        self.root.minsize(820, 560)
        try:
            ttk.Style().theme_use("vista" if sys.platform == "win32" else "clam")
        except tk.TclError:
            pass
        self.logq: queue.Queue = queue.Queue()
        h = QueueHandler(self.logq)
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s",
                                         "%H:%M:%S"))
        logging.getLogger().addHandler(h)

        top = ttk.Frame(self.root, padding=(10, 8))
        top.pack(fill="x")
        self.status_var = tk.StringVar(value="")
        ttk.Label(top, text=APP_NAME, font=("Segoe UI", 14, "bold")).pack(side="left")
        ttk.Button(top, text="Open website", command=self.open_site).pack(side="right")
        ttk.Label(top, textvariable=self.status_var).pack(side="right", padx=12)

        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.nb = nb
        self._build_connection(nb)
        self._build_aim(nb)
        self._build_matches(nb)
        self._build_log(nb)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(500, self.tick)
        # Start syncing straight away when a token is saved.
        if self.core.connection().get("token"):
            self.root.after(800, self.toggle_sync)

    # ---- helpers ----------------------------------------------------------------------------
    def run_bg(self, fn, done=None):
        """Run ``fn`` off the UI thread; ``done(result_or_exception)`` back on it."""
        def work():
            try:
                res = fn()
            except Exception as e:  # shown to the user
                log.exception("background task failed")
                res = e
            if done:
                self.root.after(0, lambda: done(res))
        threading.Thread(target=work, daemon=True).start()

    def info(self, text: str, error: bool = False) -> None:
        from tkinter import messagebox

        (messagebox.showerror if error else messagebox.showinfo)(APP_NAME, text)

    def open_site(self) -> None:
        webbrowser.open(self.core.connection()["url"])

    # ---- Connection tab ---------------------------------------------------------------------
    def _build_connection(self, nb):
        tk, ttk = self.tk, self.ttk
        f = ttk.Frame(nb, padding=16)
        nb.add(f, text="Website")
        cfg = self.core.connection()
        self.url_var = tk.StringVar(value=cfg["url"])
        self.token_var = tk.StringVar(value=cfg["token"])
        self.key_var = tk.StringVar(value=self.core.replay_settings().deadlock_api_key)
        r = 0
        ttk.Label(f, text="Connect this PC to your Cloudflare site. It downloads and analyses "
                          "replays here and sends the results there.",
                  wraplength=760).grid(row=r, column=0, columnspan=3, sticky="w", pady=(0, 12))
        for label, var, show in (("Site URL", self.url_var, ""),
                                 ("Agent token (AGENT_TOKEN)", self.token_var, "•"),
                                 ("deadlock-api key (optional)", self.key_var, "•")):
            r += 1
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=4)
            ttk.Entry(f, textvariable=var, width=70, show=show).grid(row=r, column=1,
                                                                     sticky="we", pady=4)
        r += 1
        bf = ttk.Frame(f)
        bf.grid(row=r, column=1, sticky="w", pady=10)
        ttk.Button(bf, text="Save", command=self.save_connection).pack(side="left")
        ttk.Button(bf, text="Test connection", command=self.test_connection).pack(
            side="left", padx=8)
        self.sync_btn = ttk.Button(bf, text="Start syncing", command=self.toggle_sync)
        self.sync_btn.pack(side="left")
        r += 1
        self.sync_var = tk.StringVar(value="Not syncing.")
        ttk.Label(f, textvariable=self.sync_var, wraplength=760).grid(row=r, column=1,
                                                                    sticky="w")
        r += 1
        ttk.Label(f, foreground="#777", wraplength=760, text=(
            "While syncing, the app checks the site every 30 s for new matches and commands, "
            "downloads and analyses replays (paused while Deadlock is running so the game "
            "isn't affected) and uploads match reports, aim sessions and your Performance "
            "page. Without a deadlock-api key Valve replay links are limited to about 3 per "
            "hour.")).grid(row=r, column=1, sticky="w", pady=(16, 0))
        f.columnconfigure(1, weight=1)

    def save_connection(self) -> None:
        self.core.save_connection(self.url_var.get(), self.token_var.get())
        self.core.save_api_key(self.key_var.get())
        self.sync_var.set("Saved.")

    def test_connection(self) -> None:
        self.save_connection()
        self.sync_var.set("Testing…")
        self.run_bg(self.core.test_connection,
                    lambda res: self.sync_var.set(str(res) if isinstance(res, Exception)
                                                  else res[1]))

    def toggle_sync(self) -> None:
        if self.core.syncing:
            self.core.stop_sync()
        else:
            try:
                self.core.start_sync()
            except ValueError as e:
                self.info(str(e), error=True)
        self.sync_btn.configure(text="Stop syncing" if self.core.syncing else "Start syncing")

    # ---- Aim tab ----------------------------------------------------------------------------
    def _build_aim(self, nb):
        tk, ttk = self.tk, self.ttk
        f = ttk.Frame(nb, padding=16)
        nb.add(f, text="Aim tracking")
        s = self.core.aim_settings()
        self.dpi_var = tk.StringVar(value=str(s.dpi))
        self.sens_var = tk.StringVar(value=str(s.deadlock_sensitivity or ""))
        self.pad_var = tk.StringVar(value=str(s.mousepad_width_cm))
        self.replays_var = tk.BooleanVar(value=s.match_replays)
        self.auto_var = tk.BooleanVar(value=False)
        setup = ttk.LabelFrame(f, text="Your setup", padding=10)
        setup.pack(fill="x")
        for i, (label, var, hint) in enumerate((
                ("Mouse DPI", self.dpi_var, "from your mouse software, e.g. 800"),
                ("In-game sensitivity", self.sens_var, "Deadlock Settings > Mouse, e.g. 1.2"),
                ("Mouse pad width (cm)", self.pad_var, "used for the reach checks"))):
            ttk.Label(setup, text=label).grid(row=i, column=0, sticky="w", pady=3)
            ttk.Entry(setup, textvariable=var, width=12).grid(row=i, column=1, sticky="w",
                                                              padx=8)
            ttk.Label(setup, text=hint, foreground="#777").grid(row=i, column=2, sticky="w")
        ttk.Checkbutton(setup, variable=self.replays_var, text=(
            "Also match aim to replays (measures sensitivity exactly; downloads each replay "
            "again)")).grid(row=3, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self.cm360_var = tk.StringVar()
        ttk.Label(setup, textvariable=self.cm360_var).grid(row=4, column=0, columnspan=2,
                                                           sticky="w", pady=(6, 0))
        ttk.Button(setup, text="Save setup", command=self.save_aim).grid(row=4, column=2,
                                                                         sticky="e")
        self._update_cm360()

        rec = ttk.LabelFrame(f, text="Recording", padding=10)
        rec.pack(fill="x", pady=10)
        ttk.Checkbutton(rec, variable=self.auto_var, command=self.toggle_auto,
                        text="Record automatically whenever Deadlock is running").pack(
            anchor="w")
        row = ttk.Frame(rec)
        row.pack(fill="x", pady=(8, 0))
        self.rec_btn = ttk.Button(row, text="Start aim tracking now",
                                  command=self.toggle_recording)
        self.rec_btn.pack(side="left")
        self.rec_var = tk.StringVar(value="Not recording.")
        ttk.Label(row, textvariable=self.rec_var).pack(side="left", padx=12)
        ttk.Label(rec, foreground="#777", wraplength=820, text=(
            "Only raw mouse movement and clicks are recorded (no keyboard, no screen). Each "
            "session is analysed when it ends: flick gain (over/undershoot), corrections, "
            "hold steadiness, and the physical side per direction: how far the mouse travels "
            "on the pad and whether flicks one way are cut short.")).pack(anchor="w",
                                                                      pady=(8, 0))

        cols = ("when", "status", "flicks", "gain", "cut_r", "cut_l")
        self.aim_tree = ttk.Treeview(f, columns=cols, show="headings", height=8)
        for c, label, w in (("when", "Started", 150), ("status", "Status", 90),
                            ("flicks", "Flicks", 70), ("gain", "Flick gain", 90),
                            ("cut_r", "Cut short right", 120), ("cut_l", "Cut short left", 120)):
            self.aim_tree.heading(c, text=label)
            self.aim_tree.column(c, width=w, anchor="w")
        self.aim_tree.pack(fill="both", expand=True)

    def _update_cm360(self) -> None:
        from aimcoach.analysis.motor import cm_per_360

        s = self.core.aim_settings()
        c = cm_per_360(s.deg_per_count or 0, s.dpi)
        self.cm360_var.set(f"= {c:.1f} cm per 360°" if c else
                           "Set DPI and sensitivity to see cm per 360°.")

    def save_aim(self) -> None:
        try:
            dpi = int(float(self.dpi_var.get()))
            sens = float(self.sens_var.get() or 0)
            pad = float(self.pad_var.get())
            if dpi <= 0 or sens < 0 or pad <= 0:
                raise ValueError
        except ValueError:
            self.info("DPI, sensitivity and pad width must be positive numbers.", error=True)
            return
        self.core.save_aim_settings(dpi=dpi, deadlock_sensitivity=sens,
                                    mousepad_width_cm=pad,
                                    match_replays=bool(self.replays_var.get()))
        self._update_cm360()

    def toggle_auto(self) -> None:
        try:
            self.core.set_auto_record(bool(self.auto_var.get()))
        except Exception as e:
            self.auto_var.set(False)
            self.info(f"Can't start aim tracking: {e}", error=True)

    def toggle_recording(self) -> None:
        try:
            if self.core.recording:
                self.core.stop_recording()
            else:
                self.save_aim()
                self.core.start_recording()
        except Exception as e:
            self.info(f"Can't record: {e}", error=True)

    # ---- Matches tab ------------------------------------------------------------------------
    def _build_matches(self, nb):
        tk, ttk = self.tk, self.ttk
        f = ttk.Frame(nb, padding=16)
        nb.add(f, text="Matches")
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Label(top, text="Player (Steam profile link, SteamID64 or SteamID3)").pack(
            side="left")
        self.player_var = tk.StringVar()
        self.player_box = ttk.Combobox(top, textvariable=self.player_var, width=44)
        self.player_box.pack(side="left", padx=8)
        ttk.Button(top, text="Load match history", command=self.load_history).pack(
            side="left")
        self._fill_players()
        cols = ("when", "hero", "result", "kda", "length", "status")
        self.hist = ttk.Treeview(f, columns=cols, show="headings", selectmode="extended",
                                 height=14)
        for c, label, w in (("when", "When", 150), ("hero", "Hero", 140),
                            ("result", "Result", 70), ("kda", "K/D/A", 80),
                            ("length", "Length", 70), ("status", "Here", 200)):
            self.hist.heading(c, text=label)
            self.hist.column(c, width=w, anchor="w")
        self.hist.pack(fill="both", expand=True, pady=8)
        b = ttk.Frame(f)
        b.pack(fill="x")
        ttk.Button(b, text="Download and analyse selected",
                   command=self.queue_selected).pack(side="left")
        self.hist_var = tk.StringVar(value="Select matches (Ctrl/Shift-click for several).")
        ttk.Label(b, textvariable=self.hist_var).pack(side="left", padx=12)
        self._history: dict[str, object] = {}
        self._hist_account: int | None = None

    def _fill_players(self) -> None:
        vals = [f"{p['name'] or 'player'} [{p['account_id']}]" for p in self.core.players()]
        local = self.core.local_account()
        if local and not any(str(local) in v for v in vals):
            vals.insert(0, f"this PC's Steam account [{local}]")
        self.player_box["values"] = vals
        if vals and not self.player_var.get():
            self.player_var.set(vals[0])

    def _account(self) -> int | None:
        from replaycoach.deadlock.api import parse_player_input

        text = self.player_var.get().strip()
        if text.endswith("]") and "[" in text:
            text = text[text.rindex("[") + 1:-1]
        return parse_player_input(text)

    def load_history(self) -> None:
        acct = self._account()
        if acct is None:
            self.info("Enter a Steam profile link, SteamID64 or SteamID3.", error=True)
            return
        self.hist_var.set("Loading match history from deadlock-api…")
        self._hist_account = acct

        def done(res):
            if isinstance(res, Exception):
                self.hist_var.set(f"Couldn't load history: {res}")
                return
            self._show_history(res)
            self.hist_var.set(f"{len(res)} matches. Select some and press Download.")
        self.run_bg(lambda: self.core.history(acct), done)

    def _hero_name(self, hid) -> str:
        import json

        try:
            heroes = json.loads((self.core.replay.home / "heroes.json").read_text("utf-8"))
            return heroes.get(str(hid)) or f"Hero {hid}"
        except (OSError, ValueError):
            return f"Hero {hid}" if hid else "?"

    def _show_history(self, rows) -> None:
        self.hist.delete(*self.hist.get_children())
        self._history = {}
        for r in rows:
            iid = str(r.match_id)
            self._history[iid] = r
            length = f"{int(r.duration_s // 60)}:{int(r.duration_s % 60):02d}" \
                if r.duration_s else ""
            self.hist.insert("", "end", iid=iid, values=(
                _fmt_time(r.start_time), self._hero_name(r.hero_id), r.result or "", r.kda,
                length, LOCAL_STATUS.get(r.local_status, r.local_status or "")))

    def queue_selected(self) -> None:
        sel = [self._history[i] for i in self.hist.selection() if i in self._history]
        if not sel or self._hist_account is None:
            self.info("Load a match history and select matches first.", error=True)
            return
        n = self.core.queue_matches(self._hist_account, sel)
        msg = f"Queued {n} match(es)."
        if not self.core.syncing:
            msg += " Start syncing on the Website tab to download and analyse them."
        self.hist_var.set(msg)
        for i in self.hist.selection():
            vals = list(self.hist.item(i, "values"))
            vals[-1] = "queued"
            self.hist.item(i, values=vals)

    # ---- Log tab ----------------------------------------------------------------------------
    def _build_log(self, nb):
        f = self.ttk.Frame(nb, padding=8)
        nb.add(f, text="Log")
        self.log_text = self.tk.Text(f, height=20, state="disabled", wrap="word")
        self.log_text.pack(fill="both", expand=True)

    # ---- refresh ----------------------------------------------------------------------------
    def tick(self) -> None:
        try:
            while True:
                line = self.logq.get_nowait()
                self.log_text.configure(state="normal")
                self.log_text.insert("end", line + "\n")
                self.log_text.see("end")
                self.log_text.configure(state="disabled")
        except queue.Empty:
            pass
        ok, text = self.core.sync_status
        if self.core.syncing:
            self.sync_var.set(("Syncing: " if ok else "Problem: ") + text)
        self.sync_btn.configure(text="Stop syncing" if self.core.syncing else "Start syncing")
        sid, n, secs = self.core.recording_info()
        if sid:
            self.rec_var.set(f"Recording session {sid}: {n} mouse events, "
                             f"{int(secs // 60)}:{int(secs % 60):02d}")
        else:
            self.rec_var.set("Not recording." + (" Waiting for Deadlock to start."
                                                 if self.core.auto_record else ""))
        self.rec_btn.configure(text="Stop aim tracking" if self.core.recording
                               else "Start aim tracking now")
        parts = ["syncing" if self.core.syncing else "not syncing"]
        if self.core.recording:
            parts.append("● recording aim")
        self.status_var.set(" · ".join(parts))
        if not getattr(self, "_aim_refresh", 0) % 10:
            self._refresh_aim_sessions()
        self._aim_refresh = getattr(self, "_aim_refresh", 0) + 1
        self.root.after(1000, self.tick)

    def _refresh_aim_sessions(self) -> None:
        self.aim_tree.delete(*self.aim_tree.get_children())
        for s in self.core.aim_sessions():
            self.aim_tree.insert("", "end", values=(
                _fmt_time(s["started_at"]), s["status"] or "", _f(s["flicks"], "{:.0f}"),
                _f(s["gain"]), _f(s["cut_right"], "{:.0f}", "%"),
                _f(s["cut_left"], "{:.0f}", "%")))

    def on_close(self) -> None:
        self.status_var.set("Stopping…")
        self.root.update_idletasks()
        try:
            self.core.shutdown()
        finally:
            self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()

    def snapshot_and_quit(self, prefix: Path) -> None:
        """Screenshot every tab, then close (the Windows build checks the window with it)."""
        from PIL import ImageGrab

        def shoot(i: int) -> None:
            tabs = self.nb.tabs()
            if i >= len(tabs):
                self.on_close()
                return
            self.nb.select(tabs[i])
            self.root.update()

            def grab():
                x, y = self.root.winfo_rootx(), self.root.winfo_rooty()
                w, h = self.root.winfo_width(), self.root.winfo_height()
                ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(f"{prefix}-{i}.png")
                shoot(i + 1)
            self.root.after(700, grab)
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(1500, lambda: shoot(0))


def self_test(out: Path) -> None:
    """Import everything the exe needs (PyInstaller misses lazy imports otherwise)."""
    import boon  # noqa: F401
    import numpy  # noqa: F401
    import polars  # noqa: F401
    import scipy.signal  # noqa: F401
    import zstandard  # noqa: F401

    import aimcoach.analysis.motor  # noqa: F401
    import aimcoach.app  # noqa: F401
    import aimcoach.jobs  # noqa: F401
    import replaycoach.analysis.plays as plays
    import replaycoach.jobs  # noqa: F401
    from deadlockweb import performance  # noqa: F401

    assert plays.RULES_PATH.exists(), plays.RULES_PATH
    if sys.platform == "win32":
        import aimcoach.capture.context_win  # noqa: F401
        import aimcoach.capture.raw_input_win  # noqa: F401
    import tkinter

    r = tkinter.Tk()
    r.destroy()
    out.write_text("ok", "utf-8")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="deadlock-desktop")
    p.add_argument("--home", help="ReplayCoach data folder")
    p.add_argument("--aim-home", help="AimCoach data folder")
    p.add_argument("--self-test", metavar="FILE")
    p.add_argument("--screenshot", metavar="PREFIX", help="screenshot each tab and exit")
    args = p.parse_args(argv)
    if args.self_test:
        try:
            self_test(Path(args.self_test))
        except Exception as e:
            Path(args.self_test).write_text(f"failed: {e!r}", "utf-8")
            sys.exit(1)
        return
    from aimcoach.paths import Paths as AimPaths
    from replaycoach.paths import Paths as ReplayPaths

    from .desktop_core import DesktopCore

    replay = (ReplayPaths(Path(args.home)) if args.home else ReplayPaths.default()).ensure()
    aim = (AimPaths(Path(args.aim_home)) if args.aim_home else AimPaths.default()).ensure()
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[logging.FileHandler(replay.logs / "desktop.log", "a", "utf-8")]
                        + ([logging.StreamHandler()] if sys.stderr else []))
    # Normal priority on purpose: the mouse recorder must keep up while the game runs. The
    # replay worker pauses while Deadlock is running instead.
    app = App(DesktopCore(replay, aim))
    if args.screenshot:
        app.snapshot_and_quit(Path(args.screenshot))
    app.run()


if __name__ == "__main__":
    main()
