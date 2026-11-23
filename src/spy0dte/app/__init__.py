"""The SPY 0DTE Bot app: a dashboard in a native Mac window.

    uv run spy0dte-app              # opens the app
    uv run spy0dte-app --browser    # or in your web browser instead
    uv run spy0dte-app --install    # put "SPY Bot" in your Applications folder
    uv run spy0dte-app --check      # lay every page out in the window's engine, unseen

It shows what the background service records and trades; closing it doesn't affect the
service. The window is a WebKit view (pywebview) around a small local server
(`server.py`) that only this Mac can reach.
"""

from __future__ import annotations

import argparse
import plistlib
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

APP_NAME = "SPY Bot"
HERE = Path(__file__).parent
PROJECT = HERE.parents[2]  # src/spy0dte/app -> the project folder
SIZE, SMALLEST = (1320, 880), (1040, 680)  # the window when first opened, and at its smallest
# The page's own port. A web view keeps what a page remembers (its chart studies, each
# list's choice) per address, port included: on a new port every time, the app forgot them
# every time it was opened.
PORT = 48620


def install(applications: Path | None = None) -> Path:
    """Make a double-clickable "SPY Bot" app that opens this dashboard. It runs the
    project's own code from this folder, so it stays up to date as the code changes."""
    applications = applications or Path.home() / "Applications"
    uv = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
    app = applications / f"{APP_NAME}.app"
    contents = app / "Contents"
    (contents / "MacOS").mkdir(parents=True, exist_ok=True)
    (contents / "Resources").mkdir(parents=True, exist_ok=True)
    shutil.copy(HERE / "icon.icns", contents / "Resources" / "icon.icns")
    with open(contents / "Info.plist", "wb") as f:
        plistlib.dump(
            {
                "CFBundleName": APP_NAME,
                "CFBundleDisplayName": APP_NAME,
                "CFBundleIdentifier": "com.spy0dte.app",
                "CFBundleExecutable": APP_NAME,
                "CFBundleIconFile": "icon",
                "CFBundlePackageType": "APPL",
                "CFBundleShortVersionString": "1.0",
                "LSMinimumSystemVersion": "12.0",
                "NSHighResolutionCapable": True,
            },
            f,
        )
    launcher = contents / "MacOS" / APP_NAME
    launcher.write_text(
        "#!/bin/zsh\n"
        "# Opens the SPY 0DTE Bot dashboard. Made by `uv run spy0dte-app --install`.\n"
        f'cd "{PROJECT}" || exit 1\n'
        "mkdir -p data/logs\n"
        f'"{uv}" sync --quiet >> data/logs/app.log 2>&1  # pick up new packages, if any\n'
        "# Run Python in place of this script, so macOS sees one app with one Dock icon.\n"
        "exec .venv/bin/python -m spy0dte.app >> data/logs/app.log 2>&1\n"
    )
    launcher.chmod(0o755)
    lsregister = Path(
        "/System/Library/Frameworks/CoreServices.framework/Frameworks/"
        "LaunchServices.framework/Support/lsregister"
    )
    if lsregister.exists():
        subprocess.run([str(lsregister), "-f", str(app)], capture_output=True)
    return app


def _look_like_an_app() -> None:
    """Show the app's own name and icon in the Dock and menu bar instead of Python's."""
    try:
        from AppKit import NSApplication, NSImage
        from Foundation import NSBundle

        info = NSBundle.mainBundle().infoDictionary()
        if info is not None:
            info["CFBundleName"] = APP_NAME
            info["CFBundleShortVersionString"] = "1.0"  # for About SPY Bot
        icon = NSImage.alloc().initWithContentsOfFile_(str(HERE / "icon.png"))
        if icon is not None:
            NSApplication.sharedApplication().setApplicationIconImage_(icon)
    except Exception:  # noqa: BLE001 - cosmetic; never stop the app over it
        pass


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _port(wanted: int = PORT) -> int:
    """The app's own port, or any free one while something else has it (a second copy of
    the app, say): that copy starts without the remembered choices, and works the same."""
    with socket.socket() as s:
        # (so the port of a copy that quit a moment ago counts as free, as the server sees it)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", wanted))
        except OSError:
            return _free_port()
    return wanted


def main() -> None:
    import uvicorn

    from spy0dte.app.server import create_app

    parser = argparse.ArgumentParser(description="The SPY 0DTE Bot app.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--browser", action="store_true", help="open in a web browser instead")
    parser.add_argument("--port", type=int, default=0, help=f"another port (default: {PORT})")
    parser.add_argument(
        "--install", action="store_true", help=f'put "{APP_NAME}" in your Applications folder'
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="lay every page out in the window's own engine, off the screen, and list what's wrong",
    )
    parser.add_argument("--only", nargs="*", default=[], help="with --check: only these pages")
    args = parser.parse_args()
    if args.install:
        app = install()
        print(f"Installed {app}. Open it from Launchpad, Spotlight, or the Applications folder,")
        print("and drag it to the Dock to keep it there.")
        return

    if not args.check:
        try:  # the menu-bar item, if it's installed and was quit: opening the app brings it back
            from spy0dte.app import menubar

            menubar.ensure()
        except Exception:  # noqa: BLE001, S110 - never stop the app over it
            pass
    port = args.port or (_free_port() if args.check else _port())  # (the app may be open)
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(args.data.resolve()), host="127.0.0.1", port=port, log_level="warning"
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    url = f"http://127.0.0.1:{port}/"
    if args.check:
        from spy0dte.app.check import Unavailable, check

        try:
            found = check(url, (SIZE, SMALLEST), only=tuple(args.only))
        except Unavailable as e:
            print(f"Couldn't check: {e}.")
            sys.exit(2)
        for line in found:
            print(f"  - {line}")
        print(
            f"{len(found)} to look at."
            if found
            else "Every page fits, the stylesheet is understood, and no script failed."
        )
        sys.exit(1 if found else 0)
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  dashboard at {url}", flush=True)

    if args.browser:
        webbrowser.open(url)
        print(f"The app is at {url} (press Ctrl+C to stop).")
        try:
            thread.join()
        except KeyboardInterrupt:
            server.should_exit = True
        return

    import webview

    from spy0dte.app.window import Bridge, open_when_loaded

    _look_like_an_app()
    bridge = Bridge()
    window = webview.create_window(
        APP_NAME,
        f"{url}?app=1",  # tells the page it's in the Mac window
        js_api=bridge,
        width=SIZE[0],
        height=SIZE[1],
        min_size=SMALLEST,
        hidden=True,  # until the page has loaded (see open_when_loaded)
        text_select=True,  # the page decides what can be selected
    )
    open_when_loaded(window, bridge)
    webview.start(private_mode=False)  # so the page remembers choices, like its studies
    server.should_exit = True
