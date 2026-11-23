from datetime import date, timedelta

import pytest
from conftest import CALL, TRADING_DAY, at

from spy0dte.app import menubar
from spy0dte.models import Fill, Side
from spy0dte.paper import FillLog

SATURDAY = date(2026, 10, 3)
OFF = {"installed": True, "running": False, "market_hours": False, "closed_today": False,
       "stopped_today": False, "prices_at": None}  # fmt: skip


def test_the_bot_in_a_few_words_as_the_apps_sidebar_says_it():
    def state(now, **changes):
        return menubar.bot_state(OFF | changes, now)

    assert state(at(10, 0), installed=False) == ("Service not installed", "critical")
    running = {"running": True, "market_hours": True}
    assert state(at(10, 0), **running) == ("Bot running", "good")
    fresh = (at(10, 0) - timedelta(seconds=20)).isoformat()
    assert state(at(10, 0), **running, prices_at=fresh) == ("Bot running", "good")
    stale = (at(10, 0) - timedelta(minutes=3)).isoformat()
    assert state(at(10, 0), **running, prices_at=stale) == (
        "No prices for 3 minutes: reconnecting",
        "warning",
    )
    assert state(at(10, 0), market_hours=True, stopped_today=True)[1] == "warning"
    assert state(at(10, 0), market_hours=True) == ("Bot not running", "critical")
    assert state(at(14, 0), market_hours=True, closed_today=True)[0] == "Bot done for today"
    assert state(at(8, 0)) == ("Bot starts at 9:20 AM", "hollow")
    assert state(at(17, 0)) == ("Bot done for today", "hollow")
    assert state(at(12, 0, day=SATURDAY)) == ("Bot off for the weekend", "hollow")


def test_money_always_shows_its_sign():
    assert menubar.money(41.2) == "+$41.20" and menubar.money(-1520.5) == "−$1,520.50"
    assert menubar.money(-152.3, cents=False) == "−$152" and menubar.money(0) == "$0.00"


@pytest.fixture
def quiet(monkeypatch, tmp_path):
    """A data folder on a Mac whose service is installed, with nothing on its checklist."""
    from spy0dte import daily
    from spy0dte.app import plan

    installed = tmp_path / "service.plist"
    installed.touch()
    monkeypatch.setattr(daily, "PLIST", installed)
    monkeypatch.setattr(plan, "checklist", lambda data_dir, now: [])
    return tmp_path / "data"


def test_what_the_menu_bar_shows(quiet, monkeypatch):
    from spy0dte.app import plan

    off = menubar.summary(quiet, at(12, 0, day=SATURDAY))
    assert (off["title"], off["level"], off["pnl"]) == ("SPY ○", "hollow", None)
    assert off["lines"] == [
        "Bot off for the weekend",
        "No paper trades today",
        "Checklist: all set",
    ]
    # A day with trades: the result so far is in the title, with its sign
    for name, sold in (("orb", 1.28), ("fade", 0.50)):
        log = FillLog(quiet / "paper" / name)
        log.save(Fill("a", CALL, Side.BUY, 1, 1.04, 1.12, at(10, 0, 1)))
        log.save(Fill("b", CALL, Side.SELL, 1, sold, 0.12, at(10, 5, 1)))
    log.save(Fill("c", CALL, Side.BUY, 1, 0.40, 1.12, at(10, 30)))  # still held
    day = menubar.today(quiet, at(10, 31))
    assert day == {"pnl": -33.6, "trades": 2, "strategies": 2, "open": 1}
    assert menubar.today(quiet, at(10, 32)) is day  # no new fill: not worked out again
    s = menubar.summary(quiet, at(10, 31))
    assert s["title"] == "SPY ▲ −$34" and s["pnl"] == -33.6  # (the bot isn't running here)
    assert s["lines"][:2] == [
        "Bot not running",
        "Today: −$33.60 after fees · 2 trades by 2 strategies, 1 still holding",
    ]
    # The first thing on the checklist that needs attention, and how many more
    wrong = [
        {"label": "Service", "level": "ok", "detail": "Running"},
        {"label": "Power", "level": "warn", "detail": "On battery (40%)"},
        {"label": "Live prices", "level": "bad", "detail": "None for 4 minutes"},
        {"label": "tastytrade", "level": "wait", "detail": "Checked from 7 AM"},
    ]
    monkeypatch.setattr(plan, "checklist", lambda data_dir, now: wrong)
    assert menubar.summary(quiet, at(10, 31))["lines"][2] == "Power: On battery (40%) (and 1 more)"
    # With a backup recorder, how it's doing
    (quiet / "backup" / "pi").mkdir(parents=True)
    last = menubar.summary(quiet, at(10, 31))["lines"][-1]
    assert last == "Backup recorder: set up; nothing has arrived from it yet"


def test_the_checklist_alone_is_the_plans(tmp_path):
    from spy0dte.app import plan

    now = at(8, 0)
    alone = plan.checklist(tmp_path, now)
    assert alone == plan.plan(tmp_path, now)["checks"]
    assert {"Service", "Strategies", "Headlines"} <= {c["label"] for c in alone}


def test_the_login_item(tmp_path):
    made = menubar.agent(tmp_path)
    assert made["Label"] == "com.spy0dte.menubar" and made["RunAtLoad"]
    assert made["ProgramArguments"][1:] == ["-m", "spy0dte.app.menubar", "run"]
    assert made["KeepAlive"] == {"SuccessfulExit": False}  # back after a crash, not after Quit
    assert made["StandardOutPath"] == str(tmp_path / "data" / "logs" / "menubar.log")
    assert TRADING_DAY.weekday() == 0  # (the tests' day is a Monday)


def test_opening_the_app_brings_a_quit_item_back(tmp_path, monkeypatch):
    from types import SimpleNamespace

    asked = []

    def answering(code, out=""):
        def run(command, **how):
            asked.append(command[1])
            return SimpleNamespace(returncode=code if command[1] == "print" else 0, stdout=out)

        return run

    monkeypatch.setattr(menubar, "PLIST", tmp_path / "menubar.plist")
    assert not menubar.ensure(answering(0)) and asked == []  # not installed: nothing to do
    menubar.PLIST.touch()
    assert menubar.ensure(answering(0, "\tstate = running\n")) and asked == ["print"]
    asked.clear()
    menubar.ensure(answering(0, "\tstate = not running\n\tlast exit code = 0\n"))  # it was quit
    assert asked == ["print", "kickstart"]
    asked.clear()
    menubar.ensure(answering(113))  # installed, but not loaded in this login
    assert asked == ["print", "bootstrap"]

    def broken(command, **how):
        raise OSError("no launchctl")

    assert menubar.ensure(broken)  # it never stops the app from opening
