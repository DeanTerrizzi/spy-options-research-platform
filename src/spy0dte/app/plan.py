"""The game plan for the next session, for the Today page: a readiness check of what the
bot needs, what the night and pre-market did, the levels to watch, the day's calendar, and
the strategies set to trade. Before the open it's today's plan; after the close, the next
trading day's. A day gone by (the Yesterday tab, or Today's page on a past day) gets its plan
as it stood that morning (`past_plan`). Read-only, like the rest of the app.

The levels are known by the open (yesterday's range and pivots, the pre-market range, the
expected move estimated from VIX1D), except the straddle's expected move, set at 9:45 as
the expected-move strategies measure it, and dealers' gamma, known a minute late.
"""

from __future__ import annotations

import csv
import math
import re
import shutil
import subprocess
import time as clock
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from spy0dte.models import ET

OPEN, CLOSE = time(9, 30), time(16, 0)
SNAPSHOTS_FROM = time(7, 0)  # the service's pre-market snapshots (daily.SNAPSHOT_FROM)
BOT_STARTS = time(9, 20)  # daily.SESSION_START
EXPECTED_MOVE_AT = time(9, 45)  # when the expected-move strategies price it (gamma.MEASURE_AT)
TRADING_DAYS = 252
# An at-the-money straddle costs about sqrt(2/pi) = 0.8 of a one-standard-deviation move,
# so an estimate from VIX1D before the open is scaled to match the straddle's price after.
STRADDLE_SHARE = math.sqrt(2 / math.pi)
MIN_FREE_BYTES = 5 * 1024**3
STALE_PRICES = timedelta(seconds=60)  # quotes are saved every 5 seconds while it runs
RECENT_DAYS = 10  # a strategy's recent record, as the picker judges it


def session_day(now: datetime) -> tuple[date, str]:
    """The day the plan is for, and where we are: "premarket" (a trading day before the
    open), "session" (open to close), or "next" (after the close, at a weekend, or on a
    market holiday: the next trading day's plan)."""
    from spy0dte.holidays import is_trading_day, next_trading_day

    local = now.astimezone(ET)
    if is_trading_day(local.date()) and local.time() < CLOSE:
        return local.date(), "premarket" if local.time() < OPEN else "session"
    return next_trading_day(local.date()), "next"


# --- levels ---


def _dated(folder: Path) -> list[date]:
    days = []
    for path in folder.glob("*.csv"):
        try:
            days.append(date.fromisoformat(path.stem))
        except ValueError:
            continue  # e.g. a backup
    return days


def prior_day(data_dir: Path, day: date) -> dict | None:
    """The last trading day before `day`: its open, high, low, and close, from the daily
    history if it has the day (complete), else from the bot's own candles."""
    from spy0dte.app.server import candles_of
    from spy0dte.market import load_daily

    daily = {b.day: b for b in load_daily(data_dir) if b.day < day}
    recorded = [d for d in _dated(data_dir / "bars") if d < day]
    candidates = set(daily) | set(recorded)
    if not candidates:
        return None
    last = max(candidates)
    if last in daily:
        b = daily[last]
        return {"day": str(last), "open": b.open, "high": b.high, "low": b.low, "close": b.close}
    candles = candles_of(data_dir, last)
    if not candles:
        return None
    first, final = candles[0].start.astimezone(ET), candles[-1].end.astimezone(ET)
    return {
        "day": str(last),
        "open": candles[0].open,
        "high": max(c.high for c in candles),
        "low": min(c.low for c in candles),
        "close": candles[-1].close,
        # the bot missed part of the day (e.g. the Mac slept): as far as it recorded
        "partial": first.time() > time(9, 31) or final.time() < time(15, 59),
    }


def premarket(data_dir: Path, day: date) -> dict | None:
    """SPY's pre-market range on `day` so far (from 4 AM)."""
    path = data_dir / "premarket" / f"{day}.csv"
    if not path.exists():
        return None
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return None
    return {
        "high": max(float(r["high"]) for r in rows),
        "low": min(float(r["low"]) for r in rows),
        "last": float(rows[-1]["close"]),
        "until": datetime.fromisoformat(rows[-1]["end"]).astimezone(ET).isoformat(),
    }


def latest_quotes(path: Path, symbols: set[str], chunk: int = 1 << 20) -> dict[str, tuple]:
    """The latest (bid, ask, time) of each of `symbols` in a quotes file, read from its end,
    so it stays quick on a day's 20+ MB."""
    found: dict[str, tuple] = {}
    if not path.exists():
        return found
    size = path.stat().st_size
    read = min(chunk, size)
    while True:
        with open(path, "rb") as f:
            f.seek(size - read)
            lines = f.read(read).decode(errors="replace").splitlines()
        if read < size:
            lines = lines[1:]  # the first is likely cut
        for line in reversed(lines):
            parts = line.split(",")
            if len(parts) == 4 and parts[1] in symbols and parts[1] not in found:
                try:
                    found[parts[1]] = (float(parts[2]), float(parts[3]), parts[0])
                except ValueError:
                    continue
        if len(found) == len(symbols) or read >= size or read >= 8 * chunk:
            return found
        read = min(read * 4, size)


_straddles: dict[tuple[str, date], tuple[float, float] | None] = {}


def straddle_at(data_dir: Path, day: date, at: time = EXPECTED_MOVE_AT) -> tuple | None:
    """(price, SPY) of the at-the-money straddle at `at`: the call's and put's mids at the
    strike nearest SPY, from the recorded quotes, as the expected-move strategies price it.
    Computed once a day."""
    from spy0dte.premium import straddle

    key = (str(data_dir), day)
    if key not in _straddles:
        _straddles[key] = straddle(data_dir, day, at)
    return _straddles[key]


def expected_move(center: float | None, vix1d: float | None, straddle: float | None) -> dict:
    """The options market's expected move for the day, around `center`: the straddle's
    price once known, else estimated from VIX1D (what the straddle would cost)."""
    if straddle:
        move, source = straddle, "the at-the-money straddle at 9:45"
    elif vix1d and center:
        move = center * vix1d / 100 / math.sqrt(TRADING_DAYS) * STRADDLE_SHARE
        source = f"VIX1D {vix1d:.2f} (the straddle prices it from 9:45)"
    else:
        return {}
    out = {"move": round(move, 2), "source": source}
    if center:
        out |= {"center": center, "low": center - move, "high": center + move}
        out["pct"] = move / center * 100
    return out


# --- the day's calendar ---


def quarter_end(day: date) -> bool:
    """The last weekday of March, June, September, or December."""
    if day.month % 3:
        return False
    nxt = day + timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return nxt.month != day.month


def calendar_notes(day: date, events: list) -> list[dict]:
    from spy0dte.seasonality import is_fed_day, monthly_expiration, turn_of_month

    notes = []
    if is_fed_day(day, events):
        notes.append(
            {"name": "Fed decision day", "note": "Stocks have tended to drift up before the 2 PM "
             "announcement; expect a jumpy afternoon."}
        )  # fmt: skip
    if quarter_end(day):
        notes.append(
            {"name": "End of the quarter", "note": "Funds rebalance and dress up their books; "
             "the last hour can see big one-sided orders."}
        )  # fmt: skip
    if turn_of_month(day):
        notes.append(
            {"name": "Turn of the month", "note": "The last trading day of a month and the "
             "first three of the next have carried much of the market's gains."}
        )  # fmt: skip
    if monthly_expiration(day):
        notes.append(
            {"name": "Monthly options expiration", "note": "Open interest is at its largest: "
             "prices can pin to heavily held strikes."}
        )  # fmt: skip
    return notes


def events_of(data_dir: Path, day: date) -> tuple[list[dict], list, bool]:
    """The day's medium- and high-impact releases, with the bot's pause around each high one
    during market hours; all the saved events; and whether that week's calendar is saved."""
    from spy0dte.news import explain, load_events
    from spy0dte.risk import RiskLimits, pause_windows

    events = load_events(data_dir)
    monday = day - timedelta(days=day.weekday())
    loaded = any(monday <= e.day < monday + timedelta(days=5) for e in events)
    todays = [e for e in events if e.day == day]
    pauses = {e: (start, end) for start, end, e in pause_windows(todays, RiskLimits())}
    rows = []
    for e in sorted(todays, key=lambda e: e.when):
        if e.impact not in ("high", "medium"):
            continue
        row = {
            "time": e.local.isoformat(),
            "name": e.name,
            "impact": e.impact,
            "forecast": e.forecast,
            "previous": e.previous,
            "explain": explain(e.name),
            "before_open": e.local.time() < OPEN,
        }
        if e in pauses:  # as the bot pauses: one close to the next runs on to it
            row["pause_from"], row["pause_to"] = (t.astimezone(ET).isoformat() for t in pauses[e])
        rows.append(row)
    return rows, events, loaded


# --- the strategies set to trade ---


def strategies_for(data_dir: Path, day: date) -> dict:
    """What the bot will trade: those chosen by hand in the app, else the evening's picks
    (the paper trader decides for good at its start, as picker.morning_picks)."""
    from spy0dte.picker import load_manual, load_picks, load_trading, trades_everything
    from spy0dte.strategies import DEFAULT_STRATEGY, STRATEGIES

    manual = load_manual(data_dir)
    saved = load_picks(data_dir)
    everything = trades_everything(data_dir)
    if everything:
        from spy0dte.report_card import losers_to_skip

        skipped = losers_to_skip(data_dir, list(STRATEGIES))
        names, how = manual, "Every strategy, each in its own paper account (chosen in the app)"
        if skipped:
            how += f", except {len(skipped)} the report card grades losing"
    elif manual:
        names, how = manual, "Chosen by hand in the app"
    elif saved:
        names, how = saved.strategies, f"Picked automatically: {saved.reason}"
    else:
        names, how = [DEFAULT_STRATEGY], "The default: nothing picked yet"
    started = load_trading(data_dir, day)
    if started is not None:
        names = started  # what the running bot started with, whatever changed since
    rows = strategy_rows(data_dir, day, names)
    last_recorded = max((d for d in _dated(data_dir / "quotes") if d < day), default=None)
    stale = (
        not manual
        and saved is not None
        and saved.through is not None
        and last_recorded is not None
        and saved.through < last_recorded
    )
    return {
        "manual": bool(manual),
        "everything": everything,
        "how": how,
        "through": str(saved.through) if saved and saved.through else None,
        "stale": stale,
        "rows": rows,
    }


def strategy_rows(data_dir: Path, day: date, names: list[str]) -> list[dict]:
    """Each strategy with its record in the scoreboard's last days before `day`."""
    from spy0dte.app.server import _descriptions
    from spy0dte.scoreboard import load_saved
    from spy0dte.strategies import STRATEGIES, make_strategy

    table = load_saved(data_dir)
    recent = sorted(d for d in table if d < day)[-RECENT_DAYS:]
    descriptions = _descriptions(data_dir)
    rows = []
    for name in names:
        if name not in STRATEGIES:
            continue
        scores = [table[d][name] for d in recent if name in table[d]]
        trades = sum(s.trades for s in scores)
        rows.append(
            {
                "name": name,
                "style": make_strategy(name).s.style,
                "summary": descriptions.get(name, ""),
                "days": len(scores),
                "trades": trades,
                "win_rate": sum(s.wins for s in scores) / trades if trades else None,
                "pnl": round(sum(s.pnl for s in scores), 2),
            }
        )
    return rows


# --- readiness ---

_power: tuple[float, dict] = (0.0, {})


def power() -> dict:
    """Whether the Mac is plugged in, and its battery level (checked at most every 30 s)."""
    global _power
    if clock.monotonic() - _power[0] < 30:
        return _power[1]
    info: dict = {}
    try:
        out = subprocess.run(
            ["/usr/bin/pmset", "-g", "batt"], capture_output=True, text=True, timeout=5
        ).stdout
        info["plugged_in"] = "AC Power" in out
        if m := re.search(r"(\d+)%", out):
            info["battery"] = int(m.group(1))
    except (OSError, subprocess.SubprocessError):
        pass
    _power = (clock.monotonic(), info)
    return info


_woke: tuple[float, datetime | None] = (0.0, None)


def woke() -> datetime | None:
    """When this Mac last woke or started, if it can say (checked at most every 30 s): for a
    few minutes after, what should have arrived while it slept may still be on its way."""
    global _woke
    if _woke[0] and clock.monotonic() - _woke[0] < 30:
        return _woke[1]
    when = None
    try:
        report = subprocess.run(
            ["/usr/sbin/sysctl", "-n", "kern.waketime", "kern.boottime"],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
        when = woke_from(report)
    except (OSError, subprocess.SubprocessError):
        pass
    _woke = (clock.monotonic(), when)
    return when


def woke_from(report: str) -> datetime | None:
    """The later of the times in sysctl's `kern.waketime` and `kern.boottime` (a Mac that
    hasn't slept since it started reports its wake as 0)."""
    seconds = [int(s) for s in re.findall(r"sec = (\d+)", report)]
    return datetime.fromtimestamp(max(seconds), UTC) if seconds and max(seconds) else None


def _clock(t: datetime) -> str:
    return t.astimezone(ET).strftime("%I:%M %p").lstrip("0")


def _ago(then: datetime, now: datetime) -> str:
    seconds = max(0, (now - then).total_seconds())
    if seconds < 90:
        return f"{seconds:.0f} seconds ago"
    if seconds < 90 * 60:
        return f"{seconds / 60:.0f} minutes ago"
    return f"at {_clock(then)}"


def checks(data_dir: Path, now: datetime, day: date, phase: str, status: dict, picks: dict,
           briefing: dict | None, calendar_loaded: bool) -> list[dict]:  # fmt: skip
    """Each thing the bot needs, as {"label", "level" (ok, warn, bad, or wait), "detail"}."""
    out = []
    local = now.astimezone(ET)

    def add(label: str, level: str, detail: str) -> None:
        out.append({"label": label, "level": level, "detail": detail})

    # The service
    starts = datetime.combine(day, BOT_STARTS, tzinfo=ET)
    if not status["installed"]:
        add("Service", "bad", "Not installed. In Terminal: uv run spy0dte-daily install")
    elif status["stopped_today"] and phase != "next":
        add("Service", "warn", "Stopped for today. Resume it on the Data & service page.")
    elif status["running"]:
        add("Service", "ok", "Running the paper trader")
    elif phase == "session" and not status["closed_today"]:
        add("Service", "bad", "Not running during market hours. Check the Data & service page.")
    else:
        add("Service", "ok", f"Installed: starts the bot by itself at {_clock(starts)}")

    # The connection to tastytrade, and live prices
    quotes = data_dir / "quotes" / f"{day}.csv"
    if phase == "session" and status["running"]:
        if quotes.exists():
            saved = datetime.fromtimestamp(quotes.stat().st_mtime, UTC)
            if now - saved > STALE_PRICES:
                add("Live prices", "bad", f"None for {(now - saved).total_seconds() / 60:.0f} "
                    "minutes: the bot keeps reconnecting. Check the Wi-Fi.")  # fmt: skip
            else:
                add("Live prices", "ok", f"Streaming from tastytrade (saved {_ago(saved, now)})")
        else:
            add("Live prices", "wait", "Connecting to tastytrade")
    elif briefing and briefing.get("kind") == "final":
        add(
            "tastytrade",
            "ok",
            f"Connected at {_clock(datetime.fromisoformat(briefing['made_at']))}",
        )
    elif briefing and briefing.get("error"):
        tried = datetime.fromisoformat(briefing["tried_at"])
        add("tastytrade", "warn", f"Couldn't reach it at {_clock(tried)} ({briefing['error']}). "
            "Check the internet connection; it tries again every 15 minutes.")  # fmt: skip
    elif briefing:
        made = datetime.fromisoformat(briefing["made_at"])
        add("tastytrade", "ok", f"Reached at {_clock(made)}: the login and data work")
    elif phase == "premarket" and local.time() >= time(7, 20):
        add("tastytrade", "warn", "No pre-market check yet today (the Mac may have been asleep)")
    else:
        add("tastytrade", "wait", "Checked from 7 AM on the day, every 15 minutes")

    # The strategies
    names = [r["name"] for r in picks["rows"]]
    listed = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    if not names:
        add("Strategies", "bad", "None of the picked strategies exist any more")
    elif picks["stale"]:
        add(
            "Strategies",
            "warn",
            f"{listed}: last night's scoring hasn't run yet (it catches up when the Mac "
            "is awake after the close)",
        )
    elif picks.get("everything"):
        add("Strategies", "ok", f"Every strategy ({len(names)}), each in its own paper account")
    else:
        add(
            "Strategies",
            "ok",
            f"{listed} ({'chosen by hand' if picks['manual'] else 'picked automatically'})",
        )

    # The evening run that scored the day and made the picks: did every step work?
    from spy0dte import nightly

    last_run = nightly.check(data_dir, now)
    if last_run is not None:
        add("Evening run", last_run["level"], last_run["detail"])

    # The code that decides trades: the same as the last session ran? (Results across a
    # change aren't one run, and during a freeze it shouldn't change at all.)
    from spy0dte import changes

    code = changes.code_check(data_dir, data_dir.parent, local.date())
    if code is not None:
        add("Trading code", code["level"], code["detail"])

    # The economic calendar: the week's is fetched when the bot first starts that week
    # (Monday at 9:20, or the day after a holiday), so until then there's nothing wrong
    from spy0dte.holidays import is_trading_day, next_trading_day

    monday = day - timedelta(days=day.weekday())
    first = monday if is_trading_day(monday) else next_trading_day(monday)
    if calendar_loaded:
        add("News calendar", "ok", "This week's economic releases are loaded")
    elif local.date() < monday:
        add("News calendar", "wait", f"Next week's releases load {first:%A} morning")
    elif local < datetime.combine(first, BOT_STARTS, tzinfo=ET):
        when = "" if first == local.date() else f" on {first:%A}"
        add(
            "News calendar",
            "wait",
            f"This week's releases load when the bot starts{when}, at {BOT_STARTS:%-I:%M %p}",
        )
    else:
        add(
            "News calendar",
            "warn",
            "This week's releases haven't loaded; the bot won't pause around big news "
            "until they do",
        )

    # Headlines
    stamp = data_dir / "headlines" / ".last-collect"
    try:
        collected = datetime.fromisoformat(stamp.read_text().strip())
    except (OSError, ValueError):
        collected = None
    busy = local.weekday() < 5 and time(4, 0) <= local.time() < CLOSE
    if collected is None:
        add("Headlines", "warn", "None collected yet")
    elif now - collected > timedelta(minutes=20 if busy else 75):
        add(
            "Headlines",
            "warn",
            f"Last collected {_ago(collected, now)} (the Mac may have been asleep)",
        )
    else:
        add("Headlines", "ok", f"Collected {_ago(collected, now)}")

    # The backup recorder, if there is one: its last sign of life, as Syncthing brought it
    from spy0dte import backup

    pi = backup.health(data_dir, now, woke())
    if pi is not None:
        last = (
            f" (heard from it {_ago(datetime.fromisoformat(pi['heard']), now)})"
            if pi["heard"]
            else ""
        )
        add("Backup recorder", pi["level"], pi["detail"] + (last if pi["level"] == "ok" else ""))
        # ...and its machine, as it answered last evening: a line only when something's wrong
        machine = backup.device(data_dir, now)
        if machine and machine["fresh"] and machine["troubles"]:
            rest = len(machine["troubles"]) - 1
            more = f" (and {rest} more: the Data page has them)" if rest else ""
            add("Backup recorder's machine", "warn", machine["troubles"][0] + more)

    # Power: the bot stops when the Mac sleeps
    p = power()
    lid = "Keep the lid open: closing it puts the Mac to sleep, which stops the bot."
    if p.get("plugged_in"):
        add("Power", "ok", f"Plugged in. {lid}")
    elif "battery" in p:
        level = "wait" if phase == "next" else "warn"
        add("Power", level, f"On battery ({p['battery']}%): plug in for the trading day. {lid}")

    # Disk space
    free = shutil.disk_usage(data_dir if data_dir.exists() else Path.home()).free
    gigabytes = free / 1024**3
    if free < MIN_FREE_BYTES:
        add("Disk space", "warn", f"Only {gigabytes:.1f} GB free; a day's data takes about 100 MB")
    else:
        add("Disk space", "ok", f"{gigabytes:.0f} GB free")
    return out


# --- the plan ---


def _briefing(data_dir: Path, day: date) -> dict | None:
    """The day's briefing: the paper trader's (from 9:20), else the latest pre-market
    snapshot, with how its latest try went."""
    from dataclasses import asdict

    from spy0dte.overnight import load_briefings, load_early

    final = load_briefings(data_dir).get(day)
    if final:
        return asdict(final) | {"made_at": final.made_at.isoformat(), "label": final.label,
                                "term": final.term, "kind": "final"}  # fmt: skip
    early = load_early(data_dir, day)
    if not early:
        return None
    out = {"kind": "early", "tried_at": early.tried_at.isoformat(), "error": early.error}
    if early.briefing:
        b = early.briefing
        out |= asdict(b) | {"made_at": b.made_at.isoformat(), "label": b.label, "term": b.term}
    return out


_flows: dict[str, tuple[float, object]] = {}


def gamma(data_dir: Path, day: date, now: datetime, spot: float | None) -> dict | None:
    """Options dealers' positioning now (flows.py): net gamma, the flip, and the walls."""
    from spy0dte.flows import load_flows

    path = data_dir / "options" / f"{day}.csv"
    if spot is None or not path.exists():
        return None
    mtime = path.stat().st_mtime
    cached = _flows.get(str(path))
    if cached is None or cached[0] != mtime:
        cached = (mtime, load_flows(data_dir, [day]))
        _flows.clear()
        _flows[str(path)] = cached
    flows = cached[1]
    net = flows.gamma_exposure(now, spot)
    if net is None:
        return None
    put_wall, call_wall = flows.gamma_walls(now, spot)
    return {
        "net": round(net, 1),
        "flip": flows.gamma_flip(now, spot),
        "put_wall": put_wall,
        "call_wall": call_wall,
    }


def checklist(data_dir: Path, now: datetime) -> list[dict]:
    """The readiness checks alone, as `plan` gives them, for the menu bar: without the
    levels, the candles and the headlines' mood that the plan also works out."""
    from spy0dte.app.server import status

    day, phase = session_day(now)
    briefing = _briefing(data_dir, day) if phase != "next" else None
    picks = strategies_for(data_dir, day)
    s = status(data_dir, now, coverage=False)
    return checks(data_dir, now, day, phase, s, picks, briefing, events_of(data_dir, day)[2])


def _levels(prior: dict | None, pre: dict | None) -> dict:
    """The levels known by the open: the last trading day's range and pivots, and the
    pre-market's range."""
    from spy0dte.indicators import floor_pivots

    levels: dict = {}
    if prior:
        levels["prior"] = prior
        levels["pivots"] = {
            k: round(v, 2)
            for k, v in floor_pivots(prior["high"], prior["low"], prior["close"]).items()
            if k in ("P", "R1", "R2", "S1", "S2")
        }
    if pre:
        levels["premarket"] = pre
    return levels


def _news(data_dir: Path, day: date, now: datetime) -> tuple[dict | None, list[dict]]:
    """The headlines' mood since the close before `day`, as known at `now`, and the latest
    four that leaned either way."""
    from spy0dte.headlines import HeadlineStore, load_headlines, previous_close

    since = previous_close(day)
    store = HeadlineStore(load_headlines(data_dir, [since.date(), now.astimezone(ET).date()]))
    mood = store.mood(now, since, now + timedelta(seconds=1))
    scored = [h for h in store.known(now) if h.published >= since and h.score != 0]
    top = sorted(scored, key=lambda h: h.published, reverse=True)[:4]
    return (
        {"score": mood.score, "count": mood.count, "label": mood.label} if mood else None,
        [
            {
                "published": h.published.astimezone(ET).isoformat(),
                "title": h.title,
                "source": h.source,
                "score": h.score,
                "link": h.link,
            }
            for h in top
        ],
    )


def plan(data_dir: Path, now: datetime) -> dict:
    from spy0dte.app.server import candles_of, status
    from spy0dte.market import load_daily

    day, phase = session_day(now)
    local = now.astimezone(ET)
    briefing = _briefing(data_dir, day) if phase != "next" else None
    prior = prior_day(data_dir, day)
    pre = premarket(data_dir, day) if phase != "next" else None
    events, all_events, calendar_loaded = events_of(data_dir, day)
    picks = strategies_for(data_dir, day)

    # The latest SPY price and VIX1D, from the recorded quotes
    today_quotes = data_dir / "quotes" / f"{local.date()}.csv"
    latest = latest_quotes(today_quotes, {"SPY", "VIX1D"})
    spot = sum(latest["SPY"][:2]) / 2 if "SPY" in latest else None
    if spot is None and pre and phase == "premarket":
        spot = pre["last"]  # before the bot connects: the pre-market's latest
    session = candles_of(data_dir, day) if phase == "session" else []

    levels = _levels(prior, pre)

    # The expected move: around the open once the day has one, else the latest price
    straddle = None
    if phase == "session" and local.time() >= EXPECTED_MOVE_AT and today_quotes.exists():
        found = straddle_at(data_dir, day)
        straddle = found[0] if found else None
    vix1d = (briefing or {}).get("vix1d") or (latest["VIX1D"][0] if "VIX1D" in latest else None)
    if vix1d is None:  # e.g. at a weekend: its last close, which already looks a day ahead
        history = load_daily(data_dir, "VIX1D")
        vix1d = history[-1].close if history else None
    if session:
        center = session[0].open
    else:
        center = (pre or {}).get("last") or (briefing or {}).get("spy_last") or spot
        center = center or (prior or {}).get("close")
    move = expected_move(center, vix1d, straddle)
    if move:
        levels["expected"] = move

    mood, headlines = _news(data_dir, day, now)  # since the last close

    s = status(data_dir, now, coverage=False)
    return {
        "day": str(day),
        "phase": phase,
        "now": local.isoformat(),
        "briefing": briefing,
        "levels": levels,
        "spot": spot,
        "gamma": gamma(data_dir, day, now, spot) if phase != "next" else None,
        "events": events,
        "calendar": calendar_notes(day, all_events),
        "strategies": picks,
        "mood": mood,
        "headlines": headlines,
        "checks": checks(data_dir, now, day, phase, s, picks, briefing, calendar_loaded),
        "risk": _risk(),
        "coming": coming(data_dir, now),
        "forecast": day_forecast(data_dir, day),
        "events_odds": event_odds(data_dir, day),
    }


def past_plan(data_dir: Path, day: date) -> dict:
    """A day gone by's game plan as it stood that morning, for the Yesterday tab (and Today's
    page on any past day): its briefing and the headlines before the open, the levels known by
    the open, the straddle's expected move and dealers' gamma at 9:45, the calendar, the
    strategies the bot started with, and the morning's forecasts with what came. SPY's close
    stands where the live plan has its latest price. No checklist: that's about now."""
    from spy0dte.app.server import candles_of
    from spy0dte.market import load_daily
    from spy0dte.picker import load_trading

    briefing = _briefing(data_dir, day)
    prior = prior_day(data_dir, day)
    pre = premarket(data_dir, day)
    events, all_events, _ = events_of(data_dir, day)
    levels = _levels(prior, pre)
    session = candles_of(data_dir, day)
    found = straddle_at(data_dir, day)  # (price, SPY) at 9:45
    vix1d = (briefing or {}).get("vix1d")
    if vix1d is None:  # its close the day before, which looks a day ahead
        before = [b for b in load_daily(data_dir, "VIX1D") if b.day < day]
        vix1d = before[-1].close if before else None
    if session:
        center = session[0].open
    else:
        center = (pre or {}).get("last") or (briefing or {}).get("spy_last")
        center = center or (prior or {}).get("close")
    move = expected_move(center, vix1d, found[0] if found else None)
    if move:
        levels["expected"] = move

    started = load_trading(data_dir, day)  # (today's choice says nothing of that day's)
    picks = {"manual": False, "everything": False, "stale": False, "through": None,
             "rows": strategy_rows(data_dir, day, started or []),
             "how": "What the bot started with that morning" if started is not None
             else "The bot didn't note what it traded that day"}  # fmt: skip
    opened = datetime.combine(day, OPEN, tzinfo=ET)
    measured = datetime.combine(day, EXPECTED_MOVE_AT, tzinfo=ET)
    mood, headlines = _news(data_dir, day, opened)
    return {
        "day": str(day),
        "phase": "past",
        "now": datetime.combine(day, CLOSE, tzinfo=ET).isoformat(),
        "briefing": briefing,
        "levels": levels,
        "spot": session[-1].close if session else None,  # the close
        "gamma": gamma(data_dir, day, measured, found[1]) if found else None,
        "gamma_at": "9:45 AM",
        "events": events,
        "calendar": calendar_notes(day, all_events),
        "strategies": picks,
        "mood": mood,
        "headlines": headlines,
        "checks": [],
        "risk": _risk(),
        "coming": None,
        "forecast": day_forecast(data_dir, day),
        "events_odds": event_odds(data_dir, day),
    }


def coming(data_dir: Path, now: datetime) -> dict | None:
    """The next thing the app is waiting for, with its date (readiness.ahead), for a line
    on Today. None when nothing is, or it can't be worked out."""
    from spy0dte import readiness

    try:
        waiting = readiness.ahead(data_dir, now)["waiting"]
    except Exception:  # noqa: BLE001 - the plan works without it
        return None
    return waiting[0] if waiting else None


def event_odds(data_dir: Path, day: date) -> dict | None:
    """The day's event cards (event_odds.py: each release or news jolt with what its closest
    past matches did), the day's scheduled releases with their family's history, and how the
    cards have done (on the past, walk-forward, and live)."""
    import csv
    import json

    from spy0dte import event_odds as eo

    summary_path = data_dir / eo.SUMMARY
    if not summary_path.exists():
        return None
    summary = json.loads(summary_path.read_text())
    path = data_dir / eo.CARDS / f"{day}.json"
    cards = json.loads(path.read_text())["cards"] if path.exists() else []
    record_path = data_dir / eo.CARDS / "record.json"
    scheduled, seen = [], set()
    calendar = data_dir / "events.csv"
    if calendar.exists():
        with calendar.open() as f:
            for r in csv.DictReader(f):
                at = datetime.fromisoformat(r["when"]).astimezone(ET)
                family = eo.family_of_calendar(r["name"])
                if at.date() != day or family is None or (family, at) in seen:
                    continue
                seen.add((family, at))
                scheduled.append({"at": at.strftime("%H:%M"), "name": r["name"], "family": family,
                                  "history": summary["families"].get(family)})  # fmt: skip
    return {
        "cards": [{"event": c["event"], "card": c["card"], "told": c["told"],
                   "came": c.get("came")} for c in cards],
        "scheduled": scheduled,
        "how": summary.get("how_cards_did", {}),
        "record": json.loads(record_path.read_text()) if record_path.exists() else None,
    }  # fmt: skip


def day_forecast(data_dir: Path, day: date) -> dict | None:
    """The morning's day-type forecast for `day` (day_types.py, made about 9:12 AM), and the
    record of the forecasts made so far against what came (each filled in the evening after)."""
    import json

    folder = data_dir / "forecasts"
    if not folder.is_dir():
        return None
    made = sorted(folder.glob("2*.json"))  # the day-type forecasts (big-DAY.json: the flag)
    today = folder / f"{day}.json"
    out: dict = {"today": json.loads(today.read_text()) if today.exists() else None,
                 "big": big_flag(data_dir, day)}  # fmt: skip
    came = [json.loads(p.read_text()) for p in made]
    came = [f for f in came if "came" in f]
    right = sum(max(f["chances"], key=f["chances"].get) == f["came"]["type"] for f in came)
    sized = [f for f in came if f.get("size")]
    out["record"] = {
        "days": len(came),
        "likeliest_right": right,
        "size_closer": sum(abs(f["came"]["size"] - f["size"]) < abs(f["came"]["size"] - 1)
                           for f in sized),  # nearer what came than "a usual day" was
        "recent": [{"day": f["day"], "chances": f["chances"], "size": f["size"],
                    "came": f["came"]} for f in came[-10:]],
    }  # fmt: skip
    return out if out["today"] or came or out["big"] else None


def big_flag(data_dir: Path, day: date) -> dict | None:
    """The 9:45 big-day flag for `day` (big_days.py, made about 9:47 AM), its walk-forward
    record, and how the flags made live so far came out."""
    import json

    from spy0dte import big_days

    path = big_days.flag_path(data_dir, day)
    summary = data_dir / big_days.LIVE_SUMMARY
    forward = data_dir / big_days.FORWARD
    if not summary.exists():
        return None
    out = {"today": json.loads(path.read_text()) if path.exists() else None,
           "record": json.loads(summary.read_text())}  # fmt: skip
    kept = json.loads(forward.read_text()) if forward.exists() else {}
    live: dict[str, list[int]] = {}
    for f in kept.values():
        if "big" in f:
            box = live.setdefault(f["flag"], [0, 0])
            box[0] += 1
            box[1] += int(f["big"])
    out["live"] = live
    came = kept.get(str(day), {})
    if "big" in came:  # filled in the evening after: was the rest of the day big?
        out["came"] = {"big": came["big"], "rest_size": came.get("rest_size")}
    return out


def _risk() -> dict:
    """The risk limits each strategy trades under (each has its own paper account)."""
    from spy0dte.risk import REGULAR_CLOSE, RiskLimits

    limits = RiskLimits()
    close = datetime.combine(date.today(), REGULAR_CLOSE, tzinfo=ET)
    return {
        "max_daily_loss": limits.max_daily_loss,
        "max_open_contracts": limits.max_open_contracts,
        "last_entry": _clock(close - limits.stop_entries_before_close),
        "flat_by": _clock(close - limits.flatten_before_close),
    }
