"""Run Deadlock Coach from source with the official Python 3.12 (no .exe, no uv).

    py -3.12 run.py setup      install the libraries (once, and after an update)
    py -3.12 run.py            open the desktop app
    py -3.12 run.py update     download the latest version from GitHub, then run setup
    py -3.12 run.py agent ...  the command-line agent (deadlock-agent), e.g. `agent --once -v`
    py -3.12 run.py aimcoach   AimCoach without the window (records while Deadlock runs)

Steps for Windows: docs/WINDOWS.md.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ZIP_URL = "https://github.com/kszostak1997/deadlock/archive/refs/heads/main.zip"
KEEP = {".venv", ".git"}


def check_python() -> None:
    if sys.version_info[:2] != (3, 12):
        sys.exit(f"Needs Python 3.12 (this is {sys.version.split()[0]}). Install 3.12 from "
                 "python.org and start it with: py -3.12 run.py")


def setup() -> None:
    req = HERE / "requirements.txt"
    print("Installing libraries (a few minutes the first time)…")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--user", "--upgrade",
                           "--disable-pip-version-check", "-r", str(req)])
    print("\nDone. Start the app with:  py -3.12 run.py")


def update() -> None:
    import urllib.request

    print(f"Downloading {ZIP_URL} …")
    with urllib.request.urlopen(ZIP_URL, timeout=120) as r:
        data = r.read()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        root = z.namelist()[0].split("/")[0]
        for name in z.namelist():
            rel = name[len(root) + 1:]
            if not rel or rel.split("/")[0] in KEEP:
                continue
            dest = HERE / rel
            if name.endswith("/"):
                dest.mkdir(parents=True, exist_ok=True)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(name) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
    print("Updated.")
    setup()


def main() -> None:
    check_python()
    sys.path.insert(0, str(HERE))
    args = sys.argv[1:]
    cmd = args[0] if args else "app"
    if cmd == "setup":
        return setup()
    if cmd == "update":
        return update()
    try:
        import boon  # noqa: F401
        import httpx  # noqa: F401
        import polars  # noqa: F401
    except ImportError as e:
        sys.exit(f"Missing library ({e.name}). Run first:  py -3.12 run.py setup")
    if cmd == "agent":
        from deadlockweb.agent import main as agent_main

        return agent_main(args[1:])
    if cmd == "aimcoach":
        from aimcoach.app import main as aim_main

        return aim_main(args[1:])
    from deadlockweb.desktop import main as desktop_main

    desktop_main(args[1:] if cmd == "app" else args)


if __name__ == "__main__":
    main()
