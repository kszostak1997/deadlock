# Deadlock Coach on Windows, without the .exe

Windows 11 Smart App Control (Inteligentna kontrola aplikacji) blocks the unsigned
DeadlockCoach.exe, and also unsigned .bat/.cmd/.ps1 files. So run the app as Python source
with the official, signed Python. Everything below is typed by hand into a terminal.

## Once

1. **Install Python 3.12** from https://www.python.org/downloads/windows/ : pick the latest
   **3.12.x** "Windows installer (64-bit)" (not 3.13, a replay library has no 3.13 build yet).
   In the installer tick **"Add python.exe to PATH"** and click **Install Now**.
2. **Download the code**: https://github.com/kszostak1997/deadlock/archive/refs/heads/main.zip
   Right-click the zip → **Wyodrębnij wszystkie… (Extract All)** → extract to
   `C:\Users\<you>\` so you get the folder `C:\Users\<you>\deadlock-main`.
3. Open **Terminal** (Start → type `terminal`, or right-click Start → Terminal) and run:

   ```
   cd $HOME\deadlock-main
   py -3.12 run.py setup
   ```

   This installs the libraries (a few minutes, ~400 MB).

## Every time

```
cd $HOME\deadlock-main
py -3.12 run.py
```

The Deadlock Coach window opens (tabs: Website, Aim tracking, Matches, Log). Keep the
terminal open while it runs.

## Update to the latest version

```
cd $HOME\deadlock-main
py -3.12 run.py update
```

Your data and settings are not in this folder (they live in `%LOCALAPPDATA%\ReplayCoach` and
`%LOCALAPPDATA%\AimCoach`), so updating or deleting the folder loses nothing.

## Without the window

```
py -3.12 run.py agent setup <AGENT_TOKEN>   # once
py -3.12 run.py agent                       # sync + replay analysis
py -3.12 run.py aimcoach                    # aim recording while Deadlock runs
```

## If something goes wrong

- `py` not found: Python wasn't installed from python.org, or reopen the terminal.
- "Needs Python 3.12": install 3.12 next to your other Python; `py -3.12` picks it.
- Smart App Control still blocks a library file: send the message from the terminal / Log
  tab. (python.exe itself is signed by the Python Software Foundation; the libraries come from
  PyPI and are widely used, so they normally pass.)
