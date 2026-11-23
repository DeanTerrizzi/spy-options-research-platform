"""The bot in the Mac's menu bar: its state and the day's result at a glance.

A small item at the top of the screen, there from login without the app being open:

    SPY ● +$41      the bot's running; today's paper trades have made $41 so far
    SPY ○           off: the weekend, before 9:20 AM, after the close
    SPY ▲           it needs you: not running in market hours, no prices, stopped for today

Its menu says the same in words, with the day's trades, the first thing on the morning
checklist that needs attention, and the backup recorder, and it opens the app. Like the
app's server it only reads `data/` (never `.env`) and works everything out with the app's
own functions, so the two can't disagree.

    uv run spy0dte-menubar              # run it now (it stays until you quit it from its menu)
    uv run spy0dte-menubar install      # start it at every login, from now
    uv run spy0dte-menubar uninstall

Quit in its menu puts it away; it's back the next time the app is opened (`ensure`), or at
the next login.
"""

from __future__ import annotations

import argparse
import os
import plistlib
import subprocess
import sys
import time as clock
from datetime import UTC, datetime, time
from pathlib import Path

from spy0dte.app import APP_NAME, PROJECT
from spy0dte.models import ET

LABEL = "com.spy0dte.menubar"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
EVERY = 30.0  # seconds between looks
BOT_STARTS = time(9, 20)
GLYPHS = {"good": "●", "warning": "▲", "critical": "▲", "hollow": "○"}
PROBLEMS = ("bad", "warn")  # the checklist's levels worth a line in the menu


def bot_state(s: dict, now: datetime) -> tuple[str, str]:
    """The bot in a few words, and how it's doing ("good", "warning", "critical", or "hollow"
    for off), from the app's status: the same words as the app's sidebar."""
    local = now.astimezone(ET)
    if not s["installed"]:
        return "Service not installed", "critical"
    quiet = None
    if s.get("prices_at"):
        quiet = (now - datetime.fromisoformat(s["prices_at"])).total_seconds() / 60
    if s["running"] and s["market_hours"] and quiet is not None and quiet > 1:
        return f"No prices for {quiet:.0f} minutes: reconnecting", "warning"
    if s["running"]:
        return "Bot running", "good"
    if s["stopped_today"]:
        return "Stopped for today", "warning"
    if s.get("holiday"):  # (before "not running": on a holiday that's as it should be)
        return f"Bot off for {s['holiday']}", "hollow"
    if s["market_hours"] and not s["closed_today"]:
        return "Bot not running", "critical"
    if local.weekday() >= 5:
        return "Bot off for the weekend", "hollow"
    if local.time() < BOT_STARTS:
        return "Bot starts at 9:20 AM", "hollow"
    return "Bot done for today", "hollow"


def money(x: float, cents: bool = True) -> str:
    """Dollars with their sign, always (as the app shows profit and loss)."""
    sign = "+" if x > 0 else "−" if x < 0 else ""
    return f"{sign}${abs(x):,.2f}" if cents else f"{sign}${abs(x):,.0f}"


_day: tuple[tuple, dict] = ((), {})


def today(data_dir: Path, now: datetime) -> dict:
    """Today's paper trading so far: {"pnl" (closed trades, after fees), "trades",
    "strategies" (that traded), "open" (still holding)}. Worked out again only when a fill
    has been saved since."""
    global _day
    from spy0dte.report import day_result, strategy_logs

    day = now.astimezone(ET).date()
    logs = {n: log for n, log in strategy_logs(data_dir).items() if log.path(day).exists()}
    stamp = (
        str(data_dir),
        day,
        tuple((n, log.path(day).stat().st_mtime_ns) for n, log in logs.items()),
    )
    if _day[0] != stamp:
        results = [day_result(log, day) for log in logs.values()]
        _day = (stamp, {
            "pnl": round(sum(r.net_pnl for r in results), 2),
            "trades": sum(len(r.trades) for r in results),
            "strategies": sum(1 for r in results if r.trades),
            "open": sum(1 for r in results if r.still_open),
        })  # fmt: skip
    return _day[1]


def summary(data_dir: Path, now: datetime | None = None) -> dict:
    """What the menu bar shows: {"title", "level", "pnl" (None without trades today),
    "lines"}, the lines being the menu's, top to bottom."""
    from spy0dte import backup
    from spy0dte.app.plan import checklist, woke
    from spy0dte.app.server import status

    now = now or datetime.now(UTC)
    words, level = bot_state(status(data_dir, now, coverage=False), now)
    day = today(data_dir, now)
    lines = [words]
    if day["trades"] or day["open"]:
        holding = f", {day['open']} still holding" if day["open"] else ""
        by = f"{day['strategies']} strateg{'y' if day['strategies'] == 1 else 'ies'}"
        lines.append(
            f"Today: {money(day['pnl'])} after fees · {day['trades']} "
            f"trade{'' if day['trades'] == 1 else 's'} by {by}{holding}"
        )
    else:
        lines.append("No paper trades today")
    wrong = [c for c in checklist(data_dir, now) if c["level"] in PROBLEMS]
    if wrong:
        more = f" (and {len(wrong) - 1} more)" if len(wrong) > 1 else ""
        lines.append(f"{wrong[0]['label']}: {wrong[0]['detail']}{more}")
    else:
        lines.append("Checklist: all set")
    pi = backup.health(data_dir, now, woke())
    if pi is not None:
        lines.append(f"Backup recorder: {pi['detail'][0].lower()}{pi['detail'][1:]}")
    pnl = day["pnl"] if day["trades"] else None
    title = f"SPY {GLYPHS[level]}" + (f" {money(pnl, cents=False)}" if pnl is not None else "")
    return {"title": title, "level": level, "pnl": pnl, "lines": lines}


# --- the item itself (AppKit) ---


def build(data_dir: Path):
    """Put the item in the menu bar, showing the latest, with a timer to keep it so (once
    this program's event loop runs). Returns it."""
    import AppKit
    import objc
    from Foundation import NSObject, NSTimer

    colors = {
        "good": AppKit.NSColor.systemGreenColor(),
        "warning": AppKit.NSColor.systemOrangeColor(),
        "critical": AppKit.NSColor.systemRedColor(),
        "hollow": AppKit.NSColor.secondaryLabelColor(),
    }

    class Item(NSObject):
        @objc.python_method  # (ours, not one of the Mac's own messages; so is draw)
        def start(self):
            bar = AppKit.NSStatusBar.systemStatusBar()
            self.item = bar.statusItemWithLength_(AppKit.NSVariableStatusItemLength)
            self.menu = AppKit.NSMenu.alloc().init()
            self.menu.setAutoenablesItems_(False)
            self.item.setMenu_(self.menu)
            self.refresh_(None)
            NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                EVERY, self, "refresh:", None, True
            )

        def refresh_(self, _timer):
            try:
                s = summary(data_dir)
            except Exception as e:  # noqa: BLE001 - a bad look mustn't take the item down
                s = {"title": "SPY ?", "level": "hollow", "pnl": None,
                     "lines": [f"Couldn't read the bot's data: {e!r}"]}  # fmt: skip
            self.draw(s)

        @objc.python_method
        def draw(self, s):
            font = AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(
                AppKit.NSFont.systemFontSize(), AppKit.NSFontWeightRegular
            )
            title = AppKit.NSMutableAttributedString.alloc().initWithString_attributes_(
                s["title"], {AppKit.NSFontAttributeName: font}
            )
            mark = s["title"].index(" ") + 1  # the state's mark, in its color
            title.addAttribute_value_range_(
                AppKit.NSForegroundColorAttributeName, colors[s["level"]], (mark, 1)
            )
            if s["pnl"]:  # the day's result: blue up, red down, as everywhere in the app
                tone = AppKit.NSColor.systemBlueColor() if s["pnl"] > 0 else colors["critical"]
                start = mark + 2
                title.addAttribute_value_range_(
                    AppKit.NSForegroundColorAttributeName, tone, (start, len(s["title"]) - start)
                )
            self.item.button().setAttributedTitle_(title)
            self.item.button().setToolTip_(s["lines"][0])
            self.menu.removeAllItems()
            for line in s["lines"]:
                said = self.menu.addItemWithTitle_action_keyEquivalent_(line, None, "")
                said.setEnabled_(False)
            self.menu.addItem_(AppKit.NSMenuItem.separatorItem())
            for words, action in ((f"Open {APP_NAME}", "open:"), ("Quit", "quit:")):
                does = self.menu.addItemWithTitle_action_keyEquivalent_(words, action, "")
                does.setTarget_(self)

        def open_(self, _sender):
            open_app()

        def quit_(self, _sender):
            AppKit.NSApp.terminate_(None)

    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)  # no Dock icon
    item = Item.alloc().init()
    item.start()
    return item


def run(data_dir: Path) -> None:
    """Show the item and keep it up to date until it's quit from its menu."""
    from PyObjCTools import AppHelper

    item = build(data_dir)  # noqa: F841 - kept alive for as long as the loop runs
    AppHelper.runEventLoop()


def open_app() -> None:
    """Open the dashboard: the installed app if there is one, else straight from the code."""
    installed = Path.home() / "Applications" / f"{APP_NAME}.app"
    if installed.exists():
        subprocess.Popen(["/usr/bin/open", str(installed)])
    else:
        subprocess.Popen([sys.executable, "-m", "spy0dte.app"], cwd=PROJECT)


# --- at every login ---


def agent(project: Path) -> dict:
    """The login item's definition (a launchd agent): run this from the project's own
    Python at login, and again if it crashes, but not after it's quit from its menu."""
    logs = project / "data" / "logs"
    return {
        "Label": LABEL,
        "ProgramArguments": [sys.executable, "-m", "spy0dte.app.menubar", "run"],
        "WorkingDirectory": str(project),
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "LimitLoadToSessionType": "Aqua",  # only where there's a menu bar to be in
        "ProcessType": "Interactive",
        "StandardOutPath": str(logs / "menubar.log"),
        "StandardErrorPath": str(logs / "menubar.log"),
    }


def _unload() -> None:
    """Stop the item if it's loaded, and wait until it's really gone: started again while
    the old one is still leaving, it fails to load."""
    target = f"gui/{os.getuid()}/{LABEL}"
    subprocess.run(["launchctl", "bootout", target], capture_output=True)
    for _ in range(40):
        if subprocess.run(["launchctl", "print", target], capture_output=True).returncode:
            return
        clock.sleep(0.25)


def install(project: Path = PROJECT) -> None:
    (project / "data" / "logs").mkdir(parents=True, exist_ok=True)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    _unload()
    with open(PLIST, "wb") as f:
        plistlib.dump(agent(project), f)
    subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(PLIST)], check=True)
    print("Installed. Look at the top right of your screen for SPY and a dot: it's there")
    print("from now on, and after every login. Click it for the details, or to quit it.")


def ensure(run=subprocess.run) -> bool:
    """Bring the item back if it's installed and isn't running (it was quit from its menu):
    the app does this each time it opens. Returns whether it's installed; never raises."""
    if not PLIST.exists():
        return False
    domain = f"gui/{os.getuid()}"
    try:
        shown = run(["launchctl", "print", f"{domain}/{LABEL}"],
                    capture_output=True, text=True, timeout=10)  # fmt: skip
        if shown.returncode:  # installed, but not loaded in this login
            run(["launchctl", "bootstrap", domain, str(PLIST)], capture_output=True, timeout=10)
        elif "state = running" not in shown.stdout:
            run(["launchctl", "kickstart", f"{domain}/{LABEL}"], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass
    return True


def uninstall() -> None:
    _unload()
    PLIST.unlink(missing_ok=True)
    print("Removed: the menu-bar item is gone and won't start at login.")


def main() -> None:
    parser = argparse.ArgumentParser(description="The bot's state and day, in the menu bar.")
    parser.add_argument("command", nargs="?", choices=["run", "install", "uninstall", "show"],
                        default="run", help="show: print what it would show, and exit")  # fmt: skip
    parser.add_argument("--data", type=Path, default=PROJECT / "data")
    args = parser.parse_args()
    if args.command == "install":
        install()
    elif args.command == "uninstall":
        uninstall()
    elif args.command == "show":
        s = summary(args.data)
        print(s["title"])
        print("\n".join(f"  {line}" for line in s["lines"]))
    else:
        run(args.data)


if __name__ == "__main__":
    main()
