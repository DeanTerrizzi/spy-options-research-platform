"""The app's local server: a small web API over what the bot records, and the dashboard.

It only reads `data/` (the background service does the trading and recording) and only
listens on this Mac (127.0.0.1). It never reads `.env`.

    GET /api/status              the service, the market, today's picks, data coverage
    GET /api/plan                the game plan for the next session (app/plan.py)
    GET /api/plan?day=...        a past day's game plan as it stood that morning
    GET /api/ml                  machine learning: progress, walk-forward, shadow opinions
    POST /api/ml/mode            run the model in "shadow" mode or turn it "on"
    GET /api/day?day=YYYY-MM-DD  each strategy's paper trades and P&L that day
    GET /api/chart?day=...       SPY's 1-minute candles, volume, VWAP, and the paper fills
    GET /api/markets?day=...     related markets and SPY's order flow that day (markets.py)
    GET /api/fear?day=...        the fear gauge at the close before a session, its seven parts
                                 and the readings before (fear.py; information only)
    GET /api/night?day=...       SPY's night before a session (8 PM to 4 AM, since 23-hour trading
                                 began 12/6/2026), its parts and the usual (night_study.py)
    GET /api/review?day=...      the day's review, made by the evening run (day_review.py), worded
    GET /api/timeframes?day=...  SPY on every timeframe, 1 minute to a year: its trend, its last
                                 bar's patterns, and how the next bar went after them before
    GET /api/trade-paths?day=...&strategy=NAME
                                 each of a strategy's trades that day, finished or open: what
                                 closing it would have got from entry to exit (app/replay.py)
    GET /api/replay?day=...&strategy=NAME&opened=ISO
                                 one paper trade replayed: its option's prices, what it
                                 made while open, and had it been held on (app/replay.py)
    GET /api/studies?day=...     indicators on SPY's candles (the bot's own code), for the chart
    GET /api/research?scope=...  the exit lab: other targets, stops, holds (all, style:X,
                                 family:X, or strategy:NAME)
    GET /api/reward-risk         other targets and trailing stops over the years of minutes
    GET /api/performance         the paper trading record: every statistic, all or one strategy,
                                 every day or (run=true) only since the trading code last changed
    GET /api/backup              the backup recorder: its last sync, each day compared and filled
    GET /api/safe-copy           the nightly safe copy off this disk: where, the last, any problem
    GET /api/quality             each recorded day's data quality: gaps, bad prices, stale options
    GET /api/costs?strategy=..   paper trading split into the idea (at the midpoint) and its costs
    GET /api/cost-ideas          the day trades re-tested two cheaper ways each night
    GET /api/real-prices         the strategies over the years at real option prices
                                 (real_prices.py, as the evening run kept it)
    GET /api/weekly?week=DAY     the week in review (weekly.py), the week of DAY (default: now)
    GET /api/reconcile           live paper trading against the backtest of the same days
    GET /api/portfolio?mode=..   what one real account following the bot would have made
                                 (portfolio.py: all, skip-losers, or picks; max_open)
    GET /api/conditions?scope=.. when trades have worked, by every fact at entry (all, style:X,
                                 family:X, or strategy:NAME)
    GET /api/times               every entry over the years of minutes by the half hour it went
                                 in (timeofday.py, as the evening run kept it)
    GET /api/storage             how much disk each kind of recorded data takes
    GET /api/strategies          the scoreboard (every strategy, every day) and the picks
    GET /api/swing               swing trades: the rules over SPY's years, the swing desk, the
                                 shares desk (shares_desk.py), the wider desk (wider_desk.py)
                                 and Treasuries at the month's end (month_end.py)
    GET /api/day-kinds           which strategies make money on big days, ordinary days, both or
                                 neither (day_kinds.py, as the evening run kept it)
    GET /api/calculator?amount=&span=&contracts=&grow=&only=&leave=&stop_after=&risk=&source=
                                 what a sum of money would have become trading the strategies
                                 chosen over the days chosen (app/calculator.py)
    GET /api/scanner?day=        the stock scanner's list: stocks with news of their own that day,
                                 their moves and options (scanner.py), and the days it has
    GET /api/news                the morning briefing, the calendar, headlines, sharp moves
    GET /api/strategy/NAME       what a strategy does, its settings, its day-by-day results
    POST /api/backtest           backtest one strategy over every recorded day, with options
    GET /api/custom              strategies built in the app, and what they can be built from
    POST /api/custom             save one (replacing `replace`, if given)
    POST /api/custom/backtest    backtest one being built, without saving it
    DELETE /api/custom/NAME      delete one
    POST /api/picks              choose the strategies to trade by hand (empty: automatic)
    POST /api/report-card        skip the strategies graded losing: "auto", "on", or "off"
    GET  /api/readiness          ready for real money? Each line of the bar and where it stands
    GET  /api/nightly            the evening run's record: each step, how long, what went wrong
    GET  /api/changes            what's new: every change to the bot, and which touched trading
    GET  /api/glossary           every term the app uses, in plain words
    GET  /api/guide              what to do when: each alert, email and warning, and its steps
    GET  /api/messages           everything the bot has told its owner lately, with its advice
    GET  /api/track              the machine's track record: each trading day, on four counts
    GET  /api/report?week=DAY    the week on one page, for printing: results, costs, changes
    POST /api/readiness          the owner's own limits: what to start with, the most to lose
    POST /api/service/stop       stop the paper trader for the rest of today
    POST /api/service/resume     let it start again today

Requests that change something must carry the header `X-SPY-Bot: 1`. The app's page sends
it; another website can't (browsers won't send custom headers across sites without
permission this server never gives), so a web page can't press these buttons for you.
"""

from __future__ import annotations

import csv
import inspect
import re
from dataclasses import asdict
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from spy0dte.models import ET

STATIC = Path(__file__).parent / "static"


def _money(x: float) -> float:
    return round(x, 2)


def _day_or_today(day: str | None) -> date:
    """The day a request names, or today; one that isn't a day is the asker's mistake (400)."""
    if not day:
        return datetime.now(ET).date()
    try:
        return date.fromisoformat(day)
    except ValueError:
        raise HTTPException(400, f"{day!r} isn't a day: it's written like 2026-10-02") from None


def _et_seconds(ts: datetime) -> int:
    """Seconds for the chart's clock: the charting library shows times as UTC, so shift
    them by New York's offset to make the axis read in New York time."""
    local = ts.astimezone(ET)
    return int(local.replace(tzinfo=UTC).timestamp())


_coverage: dict[tuple, tuple[float, object]] = {}


def _day_coverage(data_dir: Path, day: date):
    """The day's data coverage, recounted at most once a minute (counting reads the whole
    quotes file, 20+ MB by the close)."""
    import time as clock

    from spy0dte.coverage import day_coverage

    key = (str(data_dir), day)
    cached = _coverage.get(key)
    if cached is None or clock.monotonic() - cached[0] > 60:
        _coverage.clear()
        cached = _coverage[key] = (clock.monotonic(), day_coverage(data_dir, day))
    return cached[1]


def status(data_dir: Path, now: datetime, coverage: bool = True) -> dict:
    """The service and the day. `coverage` adds what data was recorded (for the Data page:
    slower during the day, as the files grow)."""
    from spy0dte.daily import PLIST, _running_pid, in_session
    from spy0dte.holidays import holiday, next_trading_day, previous_trading_day
    from spy0dte.picker import load_picks

    logs = data_dir / "logs"
    today = now.astimezone(ET).date()
    picks = load_picks(data_dir)
    log_path = logs / f"{today}.log"
    tail = log_path.read_text().splitlines()[-15:] if log_path.exists() else []
    quotes = data_dir / "quotes" / f"{today}.csv"
    closed = (logs / f".closed-{today}").exists()
    stopped = (logs / f".stopped-{today}").exists()
    return {
        "now": now.astimezone(ET).isoformat(),
        # The market's days off, which a clock alone doesn't know (holidays.py)
        "holiday": holiday(today),
        "next_session": str(next_trading_day(today)),
        "previous_session": str(previous_trading_day(today)),  # the Yesterday tab's day
        # when prices were last saved (every 5 seconds while the bot is connected)
        "prices_at": datetime.fromtimestamp(quotes.stat().st_mtime, UTC).isoformat()
        if quotes.exists()
        else None,
        "installed": PLIST.exists(),
        # The paper trader, that is: outside its hours the service also wakes for a few
        # seconds now and then (headlines, snapshots), which isn't the bot trading.
        "running": _running_pid(logs) is not None
        and in_session(now)
        and not closed
        and not stopped,
        "market_hours": in_session(now),
        "closed_today": closed,
        "stopped_today": stopped,
        "picks": asdict(picks) | {"through": str(picks.through)} if picks else None,
        "log": tail,
    } | ({"coverage": _coverage_of(data_dir, now)} if coverage else {})


def _coverage_of(data_dir: Path, now: datetime) -> dict:
    coverage = _day_coverage(data_dir, now.astimezone(ET).date())
    return {
        "summary": coverage.summary(),
        "problems": coverage.problems() if now.astimezone(ET).hour >= 16 else [],
        "spy_from": coverage.first_spy.astimezone(ET).isoformat() if coverage.first_spy else None,
        "spy_to": coverage.last_spy.astimezone(ET).isoformat() if coverage.last_spy else None,
        "quotes": coverage.quotes,
        "options": len(coverage.options),
        "indexes": len(coverage.indexes),
        "bars": coverage.bars,
        "option_stats": coverage.option_stats,
        "premarket": coverage.premarket,
        "headlines": coverage.headlines,
        "flow": coverage.flow,
        "market": coverage.market,
        "context": coverage.context,
    }


def open_legs(fills: list) -> dict[str, dict]:
    """The options still held after `fills`: {symbol: {"qty" (negative if sold), "price"
    (the average paid or received), "opened"}}."""
    legs: dict[str, dict] = {}
    for f in sorted(fills, key=lambda f: f.ts):
        signed = f.qty if f.side.value == "buy" else -f.qty
        leg = legs.get(f.symbol)
        if leg is None or leg["qty"] == 0:
            legs[f.symbol] = {"qty": signed, "price": f.price, "opened": f.ts}
            continue
        total = leg["qty"] + signed
        if (leg["qty"] > 0) == (signed > 0):  # adding to it
            leg["price"] = (leg["price"] * abs(leg["qty"]) + f.price * abs(signed)) / abs(total)
            leg["qty"] = total
        elif total and (total > 0) != (leg["qty"] > 0):  # through zero: a new position
            legs[f.symbol] = {"qty": total, "price": f.price, "opened": f.ts}
        else:
            leg["qty"] = total
    return {s: leg for s, leg in legs.items() if leg["qty"]}


def position(data_dir: Path, day: date, fills: list, quotes: dict | None = None) -> dict | None:
    """An open position, valued at what closing it would get now: the bid for what's held,
    the ask for what's sold (before the exit's fees). `quotes`: the latest ones, if already
    read (with many strategies open, the quotes file is read once for all of them)."""
    from spy0dte.app.plan import latest_quotes
    from spy0dte.strategy import describe_option

    legs = open_legs(fills)
    if not legs:
        return None
    if quotes is None:
        quotes = latest_quotes(data_dir / "quotes" / f"{day}.csv", set(legs))
    quotes = {s: q for s, q in quotes.items() if s in legs}
    entry = sum(leg["price"] * leg["qty"] for leg in legs.values())
    marks = {}
    for symbol, leg in legs.items():
        if symbol in quotes:
            bid, ask, _ = quotes[symbol]
            marks[symbol] = bid if leg["qty"] > 0 else ask
    valued = len(marks) == len(legs)
    mark = sum(marks[s] * leg["qty"] for s, leg in legs.items()) if valued else None
    return {
        "option": " / ".join(
            ("sold " if leg["qty"] < 0 else "") + describe_option(s) for s, leg in legs.items()
        ),
        "contracts": max(abs(leg["qty"]) for leg in legs.values()),
        "opened": min(leg["opened"] for leg in legs.values()).astimezone(ET).isoformat(),
        "entry": _money(entry),  # per share: negative for a credit
        "mark": _money(mark) if valued else None,
        "pnl": _money((mark - entry) * 100) if valued else None,
        "quoted": max(q[2] for q in quotes.values()) if quotes else None,
    }


def day_report(data_dir: Path, day: date) -> dict:
    from spy0dte.app.plan import latest_quotes
    from spy0dte.report import day_result, strategy_logs
    from spy0dte.strategy import describe_option

    days = {
        name: fills for name, fills in strategy_logs(data_dir).items() if fills.path(day).exists()
    }
    results = {name: day_result(fills, day) for name, fills in days.items()}
    held = {name: days[name].load(day) for name, r in results.items() if r.still_open}
    symbols = {s for fills in held.values() for s in open_legs(fills)}
    quotes = latest_quotes(data_dir / "quotes" / f"{day}.csv", symbols) if symbols else {}
    strategies = []
    for name, r in results.items():
        strategies.append(
            {
                "name": name,
                "trades": len(r.trades),
                "wins": r.wins,
                "fees": _money(r.fees),
                "pnl": _money(r.net_pnl),
                "open": r.still_open,
                "position": position(data_dir, day, held[name], quotes) if name in held else None,
                "trade_list": [
                    {
                        "opened": t.opened.astimezone(ET).isoformat(),
                        "closed": t.closed.astimezone(ET).isoformat(),
                        "option": describe_option(t.symbol),
                        "minutes": round((t.closed - t.opened).total_seconds() / 60, 1),
                        "pnl": _money(t.pnl),
                    }
                    for t in r.trades
                ],
            }
        )
    return {"day": str(day), "strategies": strategies}


def _in_session(ts: datetime) -> bool:
    local = ts.astimezone(ET)
    return 9 * 60 + 30 <= local.hour * 60 + local.minute < 16 * 60


def candles_of(data_dir: Path, day: date, minutes: int = 1, session_only: bool = True) -> list:
    """The day's SPY candles of `minutes` each, from the recorded 5-second bars, including
    the one still forming. `session_only` drops those before 9:30 and from 4 PM."""
    from spy0dte.backtest import load_bars_csv
    from spy0dte.indicators import _floor
    from spy0dte.models import Bar

    path = data_dir / "bars" / f"{day}.csv"
    if not path.exists():
        return []
    size = timedelta(minutes=minutes)
    grouped: dict[datetime, Bar] = {}
    for b in load_bars_csv(path):
        if session_only and not _in_session(b.start):
            continue
        start = _floor(b.start, size)
        c = grouped.get(start)
        grouped[start] = (
            Bar("SPY", start, start + size, b.open, b.high, b.low, b.close, b.volume)
            if c is None
            else Bar(
                "SPY", start, c.end, c.open, max(c.high, b.high), min(c.low, b.low), b.close,
                c.volume + b.volume,
            )
        )  # fmt: skip
    return [grouped[k] for k in sorted(grouped)]


def premarket_candles(data_dir: Path, day: date) -> list:
    """SPY's 1-minute candles from 4 AM to the open: the saved pre-market minutes, plus any
    the bot built itself from 9:20."""
    from spy0dte.models import Bar

    found = {}
    path = data_dir / "premarket" / f"{day}.csv"
    if path.exists():
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                start = datetime.fromisoformat(r["start"])
                found[start] = Bar(
                    "SPY", start, datetime.fromisoformat(r["end"]), float(r["open"]),
                    float(r["high"]), float(r["low"]), float(r["close"]), float(r["volume"]),
                )  # fmt: skip
    for bar in candles_of(data_dir, day, session_only=False):
        if bar.start.astimezone(ET).time() < time(9, 30):
            found.setdefault(bar.start, bar)
    return [found[k] for k in sorted(found)]


def chart(data_dir: Path, day: date) -> dict:
    from spy0dte.app.plan import prior_day
    from spy0dte.report import strategy_logs
    from spy0dte.strategy import describe_option

    candles, volumes, vwap = [], [], []
    value = volume = 0.0
    bars, session = candles_of(data_dir, day), "regular"
    if not bars and (early := premarket_candles(data_dir, day)):
        bars, session = early, "premarket"  # before the open: the pre-market so far
    for bar in bars:
        t = _et_seconds(bar.start)
        o, h, low, c, v = bar.open, bar.high, bar.low, bar.close, bar.volume
        candles.append({"time": t, "open": o, "high": h, "low": low, "close": c})
        volumes.append({"time": t, "value": v})
        if session == "premarket":
            continue  # VWAP starts at the open
        value += (h + low + c) / 3 * v
        volume += v
        if volume:
            vwap.append({"time": t, "value": round(value / volume, 3)})
    markers = []
    for name, fills in strategy_logs(data_dir).items():
        seen = set()
        for f in fills.load(day):
            if f.order_id in seen:
                continue  # a spread's legs share an order: one marker
            seen.add(f.order_id)
            buy = f.side.value == "buy"
            markers.append(
                {
                    "time": _et_seconds(f.ts.replace(second=0, microsecond=0)),
                    "strategy": name,
                    "buy": buy,
                    "text": f"{name}: {'bought' if buy else 'sold'} {describe_option(f.symbol)}",
                }
            )
    markers.sort(key=lambda m: m["time"])
    prior = prior_day(data_dir, day)
    return {
        "day": str(day),
        "session": session,
        "prev_close": prior["close"] if prior else None,
        "candles": candles,
        "volume": volumes,
        "vwap": vwap,
        "markers": markers,
    }


STORAGE_NAMES = {
    "quotes": "Quotes",
    "bars": "5-second bars",
    "options": "Option snapshots",
    "flow": "Order flow",
    "underlying": "Option market",
    "context": "Related markets",
    "premarket": "Pre-market",
    "daily": "Daily history",
    "history": "Minute history",
    "headlines": "Headlines",
    "briefings": "Briefings",
    "paper": "Paper trades",
    "scoreboard": "Scoreboard",
    "logs": "Logs",
    "research": "Exit lab",
    "synthetic": "Synthetic test data",
    "moves": "Sharp moves",
    "ml": "Machine learning",
    "custom": "Your strategies",
    "backup": "Backup recorder",
    "reconcile": "Live against backtest",
    "weekly": "Weekly reviews",
    "quality": "Data quality checks",
    "costs": "Trading costs",
}


HOLD_BUCKETS = ((0, 2, "Under 2 min"), (2, 5, "2–5 min"), (5, 10, "5–10 min"),
                (10, 30, "10–30 min"), (30, 60, "30–60 min"), (60, 1e9, "1 hour+"))  # fmt: skip
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri")


def _group(trades: list[dict], key) -> dict:
    """Totals of `trades` grouped by `key(trade)`: trades, wins, P&L, profit factor."""
    groups: dict = {}
    for t in trades:
        g = groups.setdefault(
            key(t), {"trades": 0, "wins": 0, "pnl": 0.0, "won": 0.0, "lost": 0.0, "minutes": 0.0}
        )
        g["trades"] += 1
        g["wins"] += t["pnl"] > 0
        g["pnl"] += t["pnl"]
        g["won" if t["pnl"] > 0 else "lost"] += abs(t["pnl"])
        g["minutes"] += t["minutes"]
    for g in groups.values():
        g["pnl"], g["won"], g["lost"] = _money(g["pnl"]), _money(g["won"]), _money(g["lost"])
        g["win_rate"] = g["wins"] / g["trades"]
        g["profit_factor"] = round(g["won"] / g["lost"], 2) if g["lost"] else None
        g["minutes"] = round(g["minutes"] / g["trades"], 1)
    return groups


def performance(
    data_dir: Path, strategy: str | None = None, project: Path | None = None, run: bool = False
) -> dict:
    """The paper trading record (what the bot actually did, not backtests): every
    closed trade and the statistics traders judge a record by. `code_changes` are the days
    that began with different trading code from the day before (changes.py), each with its
    first point on the equity curve: results across one aren't one run. With `run`, only
    the days since the last of those: the run now on, under one trading code."""
    from spy0dte import changes
    from spy0dte.costs import paper_days
    from spy0dte.models import parse_option_symbol
    from spy0dte.report import day_result, strategy_logs
    from spy0dte.strategies import STRATEGIES, make_strategy
    from spy0dte.strategy import describe_option

    trades, names = [], []
    for name, fills in sorted(strategy_logs(data_dir).items()):
        names.append(name)
        if strategy and name != strategy:
            continue
        family = family_of(make_strategy(name)) if name in STRATEGIES else "Retired"
        for path in sorted((data_dir / "paper" / name).glob("*.csv")):
            try:
                day = date.fromisoformat(path.stem)
            except ValueError:
                continue
            for t in day_result(fills, day).trades:
                parsed = parse_option_symbol(t.symbol) if "/" not in t.symbol else None
                opened = t.opened.astimezone(ET)
                trades.append(
                    {
                        "strategy": name,
                        "family": family,
                        "day": str(day),
                        "opened": opened.isoformat(),
                        "closed": t.closed.astimezone(ET).isoformat(),
                        "close_time": _et_seconds(t.closed),
                        "hour": opened.hour,
                        "weekday": opened.weekday(),
                        "option": describe_option(t.symbol),
                        "direction": "spread"
                        if parsed is None
                        else "call"
                        if parsed[1] == "C"
                        else "put",
                        "minutes": round((t.closed - t.opened).total_seconds() / 60, 1),
                        "pnl": _money(t.pnl),
                    }
                )
    trades.sort(key=lambda t: t["closed"])
    # Where the trading code changed, over every day the bot paper traded (whatever
    # strategy is shown), and so where the run now on began
    every_day = paper_days(data_dir)
    turns = changes.marks(
        every_day, changes.stamps(data_dir), changes.commits(project or data_dir.parent)
    )
    since = turns[-1]["day"] if turns else (str(every_day[0]) if every_day else None)
    this_run = bool(run and turns)
    if this_run:
        trades = [t for t in trades if str(t["day"]) >= since]

    # The equity curve, trade by trade, and its worst drawdown
    equity, total, peak, drawdown, last = [], 0.0, 0.0, 0.0, 0
    first_of: dict[str, int] = {}  # each day's first point on the curve
    for t in trades:
        total += t["pnl"]
        peak = max(peak, total)
        drawdown = max(drawdown, peak - total)
        at = max(t["close_time"], last + 1)  # the chart needs rising times
        equity.append({"time": at, "value": _money(total)})
        first_of.setdefault(str(t["day"]), at)
        last = at
    # (a change is marked where the day shown has a trade to mark it on; not the run's own start)
    changed = [m for m in turns if m["day"] in first_of and not (this_run and m["day"] == since)]

    days = _group(trades, lambda t: t["day"])
    daily = [days[d]["pnl"] for d in sorted(days)]
    wins = [t["pnl"] for t in trades if t["pnl"] > 0]
    losses = [t["pnl"] for t in trades if t["pnl"] <= 0]
    n = len(trades)
    sharpe = None
    if len(daily) >= 5:
        mean = sum(daily) / len(daily)
        sd = (sum((x - mean) ** 2 for x in daily) / (len(daily) - 1)) ** 0.5
        sharpe = round(mean / sd * 252**0.5, 2) if sd else None
    by_hold = _group(
        trades, lambda t: next(label for lo, hi, label in HOLD_BUCKETS if lo <= t["minutes"] < hi)
    )
    return {
        "strategy": strategy,
        "strategies": names,
        "trades": n,
        "pnl": _money(total),
        "win_rate": len(wins) / n if n else None,
        "avg_win": _money(sum(wins) / len(wins)) if wins else None,
        "avg_loss": _money(sum(losses) / len(losses)) if losses else None,
        "profit_factor": round(sum(wins) / -sum(losses), 2) if losses and sum(losses) else None,
        "expectancy": _money(total / n) if n else None,
        "minutes": round(sum(t["minutes"] for t in trades) / n, 1) if n else None,
        "max_drawdown": _money(drawdown),
        "sharpe": sharpe,
        "days": [
            {"day": d, "pnl": days[d]["pnl"], "trades": days[d]["trades"]} for d in sorted(days)
        ],
        "equity": equity,
        "code_changes": [m | {"time": first_of[m["day"]]} for m in changed],
        "run": {
            "on": this_run,
            "since": since,
            "changes": len(turns),
            "days": sum(1 for d in every_day if since and str(d) >= since),
        },
        "by_hour": [
            {"hour": h, **g} for h, g in sorted(_group(trades, lambda t: t["hour"]).items())
        ],
        "by_weekday": [
            {"weekday": WEEKDAYS[w], **g}
            for w, g in sorted(_group(trades, lambda t: t["weekday"]).items())
        ],
        "by_hold": [
            {"bucket": label, **by_hold[label]} for _, _, label in HOLD_BUCKETS if label in by_hold
        ],
        "by_direction": [
            {"direction": k, **g}
            for k, g in sorted(_group(trades, lambda t: t["direction"]).items())
        ],
        "by_strategy": sorted(
            ({"name": k, **g} for k, g in _group(trades, lambda t: t["strategy"]).items()),
            key=lambda g: g["pnl"],
            reverse=True,
        ),
        "recent": trades[-60:][::-1],
    }


_analyses: dict[tuple, dict] = {}
_weeks: dict[tuple, dict] = {}


def conditions(data_dir: Path, scope: str) -> dict:
    """When trades have worked, by every fact at entry (conditions.py), for `scope`: "all",
    "style:scalp", "family:Oscillators", or "strategy:vwap-trend"."""
    from spy0dte.conditions import analyze, load_all
    from spy0dte.strategies import STRATEGIES, make_strategy

    kind, _, value = scope.partition(":")
    if scope == "all":
        chosen = set(STRATEGIES)
    elif kind == "strategy":
        if value not in STRATEGIES:
            raise HTTPException(404, f"no strategy called {value}")
        chosen = {value}
    elif kind == "style":
        chosen = {n for n in STRATEGIES if make_strategy(n).s.style == value}
    elif kind == "family":
        chosen = {n for n in STRATEGIES if family_of(make_strategy(n)) == value}
    else:
        raise HTTPException(400, f"unknown scope {scope}")
    records = load_all(data_dir)
    key = (scope, id(records), len(records))
    if key not in _analyses:
        if len(_analyses) > 64:
            _analyses.clear()
        _analyses[key] = analyze([r for r in records if r.strategy in chosen])
    return _analyses[key] | {"scope": scope}


def research(data_dir: Path, scope: str) -> dict:
    """The exit lab's results for `scope`: "all" (every strategy that buys options),
    "style:scalp", "family:Oscillators", or "strategy:vwap-trend"."""
    from spy0dte.research import researchable, summary
    from spy0dte.strategies import make_strategy

    names = researchable()
    kind, _, value = scope.partition(":")
    if kind == "strategy":
        if value not in names:
            raise HTTPException(404, f"no strategy called {value} in the exit lab")
        chosen = [value]
    elif kind == "style":
        chosen = [n for n in names if make_strategy(n).s.style == value]
    elif kind == "family":
        chosen = [n for n in names if family_of(make_strategy(n)) == value]
    elif scope == "all":
        chosen = names
    else:
        raise HTTPException(400, f"unknown scope {scope}")
    return summary(data_dir, chosen) | {"scope": scope, "names": chosen}


def storage(data_dir: Path) -> dict:
    """Disk used by each folder in `data/`, biggest first."""
    rows = []
    for folder in sorted(p for p in data_dir.iterdir() if p.is_dir()) if data_dir.exists() else []:
        files = [f for f in folder.rglob("*") if f.is_file()]
        rows.append(
            {
                "name": STORAGE_NAMES.get(folder.name, folder.name),
                "folder": folder.name,
                "bytes": sum(f.stat().st_size for f in files),
                "files": len(files),
            }
        )
    rows.sort(key=lambda r: r["bytes"], reverse=True)
    return {"total": sum(r["bytes"] for r in rows), "folders": rows}


# --- related markets and order flow, for Today ---

# The ones the panel shows, with what each stands for (markets.py has them all).
MARKET_NAMES = {
    "QQQ": "Big tech", "RSP": "Average stock", "IWM": "Small companies",
    "TLT": "Treasuries", "HYG": "Riskier bonds", "UUP": "Dollar",
}  # fmt: skip


def markets_today(data_dir: Path, day: date, now: datetime) -> dict:
    """How related markets and SPY's order flow have moved on `day` (to `now` if it's
    today), with a plain reading of them: is the move broad, are bonds cautious."""
    from spy0dte.markets import MARKETS_DELAY, load_markets

    markets = load_markets(data_dir, [day])
    end = min(now, datetime.combine(day, time(16, 0), tzinfo=ET)) + MARKETS_DELAY
    rows = []
    for symbol, name in MARKET_NAMES.items():
        bars = markets.bars(symbol, end)
        if not bars:
            continue
        step = max(1, len(bars) // 60)
        rows.append(
            {
                "symbol": symbol,
                "name": name,
                "last": bars[-1].close,
                "change": _money(100 * (bars[-1].close / bars[0].open - 1)),
                "spark": [b.close for b in bars[::step]] + ([bars[-1].close] if step > 1 else []),
            }
        )
    spy = candles_of(data_dir, day)
    spy_change = 100 * (spy[-1].close / spy[0].open - 1) if spy else None
    bought, sold = markets.flow(end)
    share = markets.buying_share(end, 30)
    return {
        "day": str(day),
        "spy": _money(spy_change) if spy_change is not None else None,
        "markets": rows,
        "flow": {
            "bought": round(bought),
            "sold": round(sold),
            "share_30": None if share is None else round(share, 3),
        },  # fmt: skip
        "reading": _market_reading(spy_change, {r["symbol"]: r["change"] for r in rows}, share),
    }


def _market_reading(spy: float | None, change: dict[str, float], share: float | None) -> list[str]:
    """A few plain sentences on the day so far."""
    out = []
    breadth = [change[s] for s in ("RSP", "IWM") if s in change]
    if spy is not None and abs(spy) >= 0.1 and len(breadth) == 2:
        way = "up" if spy > 0 else "down"
        if all(b * spy > 0 for b in breadth):
            out.append(f"Broad: the average stock and smaller companies are {way} with SPY.")
        elif all(b * spy < 0 for b in breadth):
            other = "down" if spy > 0 else "up"
            out.append(
                f"Narrow: SPY is {way} while the average stock and smaller companies are"
                f" {other}; a few giants are carrying it."
            )
    tlt, hyg = change.get("TLT"), change.get("HYG")
    if tlt is not None and hyg is not None:
        if tlt > 0 > hyg:
            out.append("Bonds are cautious: Treasuries up, riskier bonds down.")
        elif hyg > 0 > tlt:
            out.append("Bonds lean risk-on: riskier bonds up, Treasuries down.")
    if share is not None:
        if share >= 0.55:
            out.append(f"Buyers have been in a hurry: {share:.0%} of the last half hour's volume"
                       " traded at the ask.")  # fmt: skip
        elif share <= 0.45:
            out.append(f"Sellers have been in a hurry: {1 - share:.0%} of the last half hour's"
                       " volume traded at the bid.")  # fmt: skip
    return out


# --- studies: indicators drawn on the chart, computed by the bot's own code ---

STUDIES = (
    "ema", "bollinger", "vwap-bands", "keltner", "donchian", "supertrend", "psar", "ichimoku",
    "gamma", "rsi", "macd", "stochastic", "adx", "cci", "obv", "orderflow",
    "htf", "swings", "chop", "fisher", "vix",
)  # fmt: skip


def _series(label: str, times: list[int], values: list, role: str, **extra) -> dict:
    """A line (or dots, or bars) for the chart. `role` picks its look in the page: fast,
    slow, band, trend (colored by direction), dots, or histogram."""
    points = []
    for t, v in zip(times, values, strict=True):
        if isinstance(v, tuple):  # (value, direction)
            points.append({"time": t, "value": round(v[0], 3), "dir": v[1]})
        else:
            points.append({"time": t, "value": None if v is None else round(v, 3)})
    return {"label": label, "role": role, "pane": "price", "points": points} | extra


def _study(name: str, candles: list, times: list[int], data_dir: Path | None = None) -> list[dict]:
    from spy0dte import indicators as ind

    def track(indicator, feed=lambda c: c.close):
        return [indicator.update(feed(c)) for c in candles]

    def pick(values: list, i: int) -> list:
        return [None if v is None else v[i] for v in values]

    whole = lambda c: c  # noqa: E731 - feed whole candles
    if name == "ema":
        return [
            _series("EMA 9", times, track(ind.EMA(9)), "fast"),
            _series("EMA 21", times, track(ind.EMA(21)), "slow"),
        ]
    if name == "bollinger":
        v = track(ind.Bollinger())
        return [
            _series("BB upper", times, pick(v, 1), "band"),
            _series("BB middle", times, pick(v, 0), "slow"),
            _series("BB lower", times, pick(v, 2), "band"),
        ]
    if name == "keltner":
        v = track(ind.Keltner(), whole)
        return [
            _series("KC upper", times, pick(v, 1), "band"),
            _series("KC middle", times, pick(v, 0), "slow"),
            _series("KC lower", times, pick(v, 2), "band"),
        ]
    if name == "donchian":
        v = track(ind.Donchian(20), whole)
        return [
            _series("DC upper", times, pick(v, 0), "band"),
            _series("DC middle", times, pick(v, 2), "slow"),
            _series("DC lower", times, pick(v, 1), "band"),
        ]
    if name == "vwap-bands":
        vwap, rows = ind.VWAP(), []
        for c in candles:
            mid, std = vwap.update(c), vwap.std
            rows.append(None if mid is None or std is None else (mid, std))
        band = lambda k: [None if r is None else r[0] + k * r[1] for r in rows]  # noqa: E731
        return [_series(f"VWAP {k:+d}σ", times, band(k), "band") for k in (2, 1, -1, -2)]
    if name == "supertrend":
        return [_series("Supertrend", times, track(ind.Supertrend(), whole), "trend")]
    if name == "gamma":
        return _gamma_study(data_dir, candles, times)
    if name == "orderflow":
        return _flow_study(data_dir, candles, times)
    if name == "htf":
        return _htf_study(data_dir, candles, times)
    if name == "swings":
        swings, highs, lows = ind.SwingStructure(3), [None] * len(candles), [None] * len(candles)
        index = {c.start: i for i, c in enumerate(candles)}
        for c in candles:
            before = (swings.highs[-1:], swings.lows[-1:])
            swings.update(c)
            if swings.highs[-1:] != before[0]:
                start, price = swings.highs[-1]
                highs[index[start]] = price
            if swings.lows[-1:] != before[1]:
                start, price = swings.lows[-1]
                lows[index[start]] = price
        return [
            _series("Swing highs", times, highs, "dots", radius=3.5),
            _series("Swing lows", times, lows, "dots", radius=3.5),
        ]
    if name == "vix":
        return [_series("VIX", times, _vix_levels(data_dir, candles), "fast", pane="lower")]
    if name == "chop":
        return [
            _series(
                "Choppiness 14",
                times,
                track(ind.Choppiness(14), whole),
                "fast",
                levels=[38.2, 61.8],
                pane="lower",
            )  # fmt: skip
        ]
    if name == "fisher":
        v = track(ind.FisherTransform(9), whole)
        return [
            _series("Fisher", times, pick(v, 0), "fast", levels=[-1.5, 1.5], pane="lower"),
            _series("Trigger", times, pick(v, 1), "slow", pane="lower"),
        ]
    if name == "psar":
        return [_series("SAR", times, track(ind.ParabolicSAR(), whole), "dots")]
    if name == "ichimoku":
        v = track(ind.Ichimoku(), whole)
        return [
            _series("Tenkan", times, pick(v, 0), "fast"),
            _series("Kijun", times, pick(v, 1), "slow"),
            _series("Cloud A", times, pick(v, 2), "band"),
            _series("Cloud B", times, pick(v, 3), "band"),
        ]
    lower = {"pane": "lower"}
    if name == "rsi":
        return [_series("RSI 14", times, track(ind.RSI(14)), "fast", levels=[30, 70], **lower)]
    if name == "macd":
        v = track(ind.MACD())
        return [
            _series("MACD", times, pick(v, 0), "fast", **lower),
            _series("Signal", times, pick(v, 1), "slow", **lower),
            _series("Histogram", times, pick(v, 2), "histogram", **lower),
        ]
    if name == "adx":
        v = track(ind.ADX(), whole)
        return [
            _series("ADX", times, pick(v, 0), "fast", levels=[20, 25], **lower),
            _series("+DI", times, pick(v, 1), "up", **lower),
            _series("-DI", times, pick(v, 2), "down", **lower),
        ]
    if name == "cci":
        return [
            _series("CCI 20", times, track(ind.CCI(), whole), "fast", levels=[-100, 100], **lower)
        ]
    if name == "obv":
        obv = track(ind.OBV(), whole)
        average = ind.EMA(20)
        return [
            _series("OBV", times, obv, "fast", **lower),
            _series(
                "OBV EMA 20",
                times,
                [None if x is None else average.update(x) for x in obv],
                "slow",
                **lower,
            ),
        ]
    if name == "stochastic":
        v = track(ind.Stochastic(), whole)
        return [
            _series("%K", times, pick(v, 0), "fast", levels=[20, 80], **lower),
            _series("%D", times, pick(v, 1), "slow", **lower),
        ]
    raise HTTPException(400, f"no study called {name}")


def _gamma_study(data_dir: Path, candles: list, times: list[int]) -> list[dict]:
    """Options dealers' gamma flip and walls through the day (flows.py), as the bot knew
    them (a minute late), sampled every 5 minutes to keep it quick."""
    from spy0dte.flows import load_flows

    if not candles:
        return []
    flows = load_flows(data_dir, [candles[0].start.astimezone(ET).date()])
    flip, puts, calls = [], [], []
    latest = (None, None, None)
    for i, c in enumerate(candles):
        if i == 0 or c.start.astimezone(ET).minute % 5 == 0 or latest == (None, None, None):
            walls = flows.gamma_walls(c.end, c.close)
            latest = (flows.gamma_flip(c.end, c.close), *walls)
        flip.append(latest[0])
        puts.append(latest[1])
        calls.append(latest[2])
    return [
        _series("Gamma flip", times, flip, "slow"),
        _series("Put wall", times, puts, "up"),
        _series("Call wall", times, calls, "down"),
    ]


def _vix_levels(data_dir: Path, candles: list) -> list[float | None]:
    """VIX at each candle's end, as recorded (the feed saves it as a quote)."""
    from bisect import bisect_right

    from spy0dte.app.replay import _quotes

    if not candles:
        return []
    day = candles[0].start.astimezone(ET).date()
    quotes, _ = _quotes(data_dir / "quotes" / f"{day}.csv", {"VIX"}, candles[-1].end)
    times, values = quotes.get("VIX", ([], []))
    out = []
    for c in candles:
        i = bisect_right(times, c.end) - 1
        out.append(values[i][0] if i >= 0 else None)
    return out


def _htf_study(data_dir: Path, candles: list, times: list[int]) -> list[dict]:
    """The 30-minute trend strategies see (indicators.TrendTracker): the 30-minute candles'
    9 and 21 EMAs, started from earlier days' and updated as each 30 minutes ends."""
    from spy0dte import indicators as ind
    from spy0dte.market import DailyHistory, load_daily, load_half_hours

    if not candles:
        return []
    history = DailyHistory(load_daily(data_dir), load_half_hours(data_dir))
    tracker = ind.TrendTracker(30)
    tracker.seed(history.half_hour_closes(candles[0].start.astimezone(ET).date(), 40))
    fast, slow = [], []
    for c in candles:
        tracker.update(c)
        emas = tracker.emas
        fast.append(emas[0] if emas else None)
        slow.append(emas[1] if emas else None)
    return [
        _series("30-min EMA 9", times, fast, "fast"),
        _series("30-min EMA 21", times, slow, "slow"),
    ]


def _flow_study(data_dir: Path, candles: list, times: list[int]) -> list[dict]:
    """SPY's order flow (markets.py): the volume bought at the ask less that sold at the
    bid, added up from 9:31, and each candle's own, as it happened (like volume)."""
    from spy0dte.markets import MARKETS_DELAY, load_markets

    if not candles:
        return []
    markets = load_markets(data_dir, [candles[0].start.astimezone(ET).date()])
    total, each, before = [], [], 0.0
    for c in candles:
        bought, sold = markets.flow(c.end + MARKETS_DELAY)  # everything up to the candle's end
        net = bought - sold if bought or sold else None
        total.append(net)
        each.append(None if net is None else net - before)
        before = net if net is not None else before
    lower = {"pane": "lower"}
    return [
        _series("Net buying", times, total, "fast", levels=[0], **lower),
        _series("Each candle", times, each, "histogram", **lower),
    ]


def studies(data_dir: Path, day: date, names: list[str], minutes: int = 1) -> dict:
    """Each named study over the day's candles. They're computed from the first recorded
    candle (as the bot's indicators are), and shown from the 9:30 open."""
    unknown = [n for n in names if n not in STUDIES]
    if unknown:
        raise HTTPException(400, f"no study called {', '.join(unknown)}")
    candles = candles_of(data_dir, day, minutes, session_only=False)
    times = [_et_seconds(c.start) for c in candles]
    shown = [i for i, c in enumerate(candles) if _in_session(c.start)]
    out = {}
    for name in names:
        series = _study(name, candles, times, data_dir)
        for s in series:
            s["points"] = [s["points"][i] for i in shown]
        out[name] = series
    return {"day": str(day), "minutes": minutes, "studies": out}


# Strategy families, by the module their rules live in.
FAMILIES = {
    "strategy": "Trend pullbacks",
    "momentum": "Momentum",
    "orb": "Opening range",
    "reversion": "Mean reversion",
    "confluence": "Confluence",
    "daytrade": "Research day trades",
    "levels": "Price levels",
    "pivots": "Price levels",
    "shocks": "News and shocks",
    "calendar_trades": "Calendar",
    "spreads": "Credit spreads",
    "oscillators": "Oscillators",
    "trend_following": "Trend following",
    "volume_flow": "Volume",
    "patterns": "Candle patterns",
    "gamma": "Options positioning",
    "option_activity": "Options activity",
    "cross_market": "Related markets",
    "order_flow": "Order flow",
    "price_action": "Price action",
    "internet": "From the internet",
    "tradingview": "From TradingView",
    "deans": "Dean's Strategy",
}


_calculator_facts: dict[str, dict] = {}


def calculator_page(data_dir: Path, **asked) -> dict:
    """The Calculator page (app/calculator.py), each strategy with its family, style and
    description. A question it can't answer (a day that isn't one, no money) is a 400."""
    from spy0dte.app import calculator
    from spy0dte.strategies import STRATEGIES, make_strategy

    try:
        found = calculator.page(data_dir, **asked)
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    described = _descriptions(data_dir)
    for row in found.get("strategies", []):
        name = row["name"]
        if name not in _calculator_facts:
            if name in STRATEGIES:
                strategy = make_strategy(name)
                _calculator_facts[name] = {"family": family_of(strategy), "style": strategy.s.style}
            else:
                _calculator_facts[name] = {"family": "Retired", "style": None}
        row |= _calculator_facts[name] | {"description": described.get(name, "")}
    return found


def day_kinds_page(data_dir: Path) -> dict:
    """The Big & ordinary days page: day_kinds.py's summary as the evening run kept it, each
    strategy with its description, and the first day the fresh record counts."""
    from spy0dte import day_kinds, holidays

    found = day_kinds.load(data_dir)
    fresh_from = holidays.next_trading_day(day_kinds.SEEDED).isoformat()
    if found is None:
        return {"summary": None, "fresh_from": fresh_from}
    described = _descriptions(data_dir)
    for row in found["strategies"]:
        row["description"] = described.get(row["name"], "")
    return {"summary": found, "fresh_from": fresh_from}


def scanner_page(data_dir: Path, day: str | None = None) -> dict:
    """The Scanner page: the scanner's list for `day` (the latest it has, by default), the days
    it has, the kinds of news and the jolt sizes it goes by, and the research's verdict if it
    has one. Only reads what scanner.py and stock_news.py keep."""
    import json

    from spy0dte import scanner, stock_news

    folder = data_dir / scanner.LIST
    days = sorted((p.stem for p in folder.glob("*.json")), reverse=True) if folder.exists() else []
    chosen = day if day in days else (days[0] if days else None)
    found = None
    if chosen is not None:
        try:
            found = json.loads((folder / f"{chosen}.json").read_text())
        except (OSError, ValueError):
            found = None
    research = None
    try:
        explored = json.loads((data_dir / stock_news.EXPLORE_FILE).read_text())
        research = {"days": explored.get("days"), "finalists": explored.get("finalists", []),
                    "tried": explored.get("tried"),
                    "best": (explored.get("versions") or [None])[0]}  # fmt: skip
    except (OSError, ValueError, AttributeError):
        pass
    return {
        "days": days, "day": chosen, "list": found, "kinds": list(stock_news.KIND_NAMES),
        "jolt": stock_news.JOLT, "most": scanner.MOST, "research": research,
        "from": scanner.SCANNER_FROM_TEXT, "until": scanner.UNTIL.strftime("%H:%M"),
    }  # fmt: skip


def family_of(strategy) -> str:
    if strategy.name.startswith("my-"):
        return "My strategies"
    return FAMILIES.get(type(strategy).__module__.rsplit(".", 1)[-1], "Other")


def _grade(g) -> dict | None:
    if g is None:
        return None
    return {"verdict": g.verdict, "explanation": g.explanation, "per_day": g.per_day,
            "low": g.low, "high": g.high}  # fmt: skip


def report_card(data_dir: Path, table: dict, names: list[str], found: dict) -> dict:
    """The report card's summary for the app: each grade's count, the walk-forward check
    of skipping the losers, the setting, and what's being skipped now."""
    from spy0dte import report_card as rc

    wf = rc.walk_forward(table, names)
    return {
        "counts": {v: sum(1 for g in found.values() if g.verdict == v) for v in rc.ORDER},
        "check": wf.summary(),
        "test_days": len(wf.days),
        "trusted": wf.trusted,
        "change": _money(wf.change),
        "chance": _money(wf.chance),  # what skipping as many at random would have changed
        "edge": _money(wf.edge),  # ...so what the grades added beyond chance
        "mode": rc.skip_mode(data_dir),
        "skipping": rc.losers_to_skip(data_dir, names),
        "min": {"trades": rc.MIN_TRADES, "days": rc.MIN_DAYS, "test_days": rc.MIN_TEST_DAYS},
    }


_candles: dict[tuple, dict] = {}


def candle_test(data_dir: Path) -> dict:
    """The test of entries on minute candles (history.py), for the Strategies page: its
    days, how many strategies got each grade, what an option needs, how the estimate
    compared with real option prices, each tested strategy's row (with its result on the fresh
    years, fresh_years.py, once they're tested on the current code), and why each of the
    others is left out. Worked out again only when its files change (the app asks often)."""
    from spy0dte import fresh_years
    from spy0dte import history as h
    from spy0dte.strategies import STRATEGIES

    def stamps(folder: Path, pattern: str) -> tuple:
        return tuple(sorted((f.name, f.stat().st_mtime) for f in folder.glob(pattern)))

    state = data_dir / h.STATE_FILE
    fresh_file = data_dir / fresh_years.RESULT_FILE
    key = (
        str(data_dir),
        stamps(data_dir / h.SIGNALS_DIR, "*.json"),
        stamps(data_dir / "research", "*.npz"),
        state.stat().st_mtime if state.exists() else 0,
        fresh_file.stat().st_mtime if fresh_file.exists() else 0,
        tuple(STRATEGIES),
    )
    if key not in _candles:
        # As the nightly run kept it, if nothing has changed since: years of days take seconds
        s = h.load_summary(data_dir) or h.summary(data_dir)
        drifted = h.load_state(data_dir).get("drifted", {})
        why = {n: h.left_out(n) for n in STRATEGIES}
        why |= {n: "its entries change when replayed from candles alone" for n in drifted}
        checked = s["calibration"]
        fresh = fresh_years.load(data_dir)
        then = {r["name"]: r for r in fresh["strategies"]} if fresh else {}
        kept = ("per_trade", "per_day", "verdict", "years_up", "move", "tries", "holds")
        _candles.clear()
        _candles[key] = {
            "days": len(s["days"]),
            "first": s["first"],
            "last": s["last"],
            "counts": s["counts"],
            "cost": s["cost"],
            "drag": round(s["drag"], 2),
            "checked": {
                "days": len(checked["days"]),
                "estimate": checked["estimate"]["per_trade"],
                "real": checked["real"]["per_trade"],
                "correlation": checked["correlation"],
            },
            # How alike these candles' entries are to the bot's own candles', where both exist
            "alike": s["alike"],
            "strategies": {
                r["name"]: r
                | {"fresh": {k: then[r["name"]][k] for k in kept} if r["name"] in then else None}
                for r in s["strategies"]
            },
            "left_out": {n: reason for n, reason in why.items() if reason},
            # The years none was built on: what was tested, and what held up by the rule
            "fresh": {
                "first": fresh["first"],
                "last": fresh["last"],
                "days": fresh["days"],
                "tested": len(fresh["strategies"]),
                "holds": fresh["holds"],
                "counts": fresh["counts"],
                "rule_set": fresh["rule_set"],
            }
            if fresh and fresh["days"]
            else None,  # fmt: skip
        }
    return _candles[key]


def switching_account(data_dir: Path) -> dict | None:
    """The switching account's record (switching.py), as the evening run last kept it: None
    until it has."""
    from spy0dte import switching

    try:
        return switching.load(data_dir)
    except (OSError, ValueError, KeyError):  # a damaged file mustn't take the page down
        return None


def past_winners(data_dir: Path) -> dict | None:
    """Whether picking past winners would have worked over the minute history
    (winners.py), as the nightly run last kept it: None until it has, or once the tested
    days have changed. Never worked out here: over years of days that takes seconds."""
    from spy0dte import winners

    try:
        return winners.load(data_dir)
    except Exception:  # noqa: BLE001 - the page works without it
        return None


def overlap_map(data_dir: Path) -> dict | None:
    """How many separate ideas the strategies are (overlap.py): which of them end up in the
    same trades. None until there are backtested trades."""
    from spy0dte import overlap

    try:
        found = overlap.current(data_dir)
    except Exception:  # noqa: BLE001 - the page works without it
        return None
    return found if found["trades"] else None


def look_alikes(data_dir: Path, name: str) -> dict | None:
    """For a strategy's own page: which others make much the same trades (overlap.py).
    {"near": [{"name", "alike"}], "alone": whether it's like no other so far}; None if it
    hasn't traded enough to say."""
    found = overlap_map(data_dir)
    if found is None or name in found["thin"]:
        return None
    near = found.get("near", {}).get(name, [])
    placed = name in found["alone"] or any(name in g["members"] for g in found["groups"])
    return {"near": near, "alone": not near} if placed else None


def sellers_premium(data_dir: Path) -> dict | None:
    """Whether option sellers were paid over the minute history (premium.py), as the
    nightly run last kept it: None until it has, or once its files have changed."""
    from spy0dte import premium

    try:
        return premium.load(data_dir)
    except Exception:  # noqa: BLE001 - the page works without it
        return None


def strategies(data_dir: Path) -> dict:
    from spy0dte import report_card as rc
    from spy0dte.picker import load_manual, load_picks, trades_everything
    from spy0dte.scoreboard import load_saved
    from spy0dte.strategies import STRATEGIES, make_strategy

    table = load_saved(data_dir)
    descriptions = _descriptions(data_dir)
    found = rc.grades(table, list(STRATEGIES))
    ideas = {  # each strategy in a group of look-alikes: which one stands for it, and how many
        member: {"stands_for": g["stands_for"], "size": len(g["members"])}
        for g in (overlap_map(data_dir) or {}).get("groups", [])
        for member in g["members"]
    }
    try:
        candles = candle_test(data_dir)
    except Exception:  # noqa: BLE001 - the page works without it
        candles = None
    rows = []
    for name in STRATEGIES:
        days = [table[d][name] for d in sorted(table) if name in table[d]]
        trades = sum(s.trades for s in days)
        strategy = make_strategy(name)
        rows.append(
            {
                "name": name,
                "style": strategy.s.style,
                "family": family_of(strategy),
                "idea": ideas.get(name),
                "summary": descriptions.get(name, ""),
                "pnl": _money(sum(s.pnl for s in days)),
                "trades": trades,
                "win_rate": sum(s.wins for s in days) / trades if trades else None,
                "green_days": sum(s.pnl > 0 for s in days),
                "active_days": sum(s.trades > 0 for s in days),
                "daily": [_money(s.pnl) for s in days],
                "grade": _grade(found.get(name)),
                "candles": _candles_of(candles, name),
            }
        )
    picks = load_picks(data_dir)
    return {
        "days": [str(d) for d in sorted(table)],
        "rows": rows,
        "picks": asdict(picks) | {"through": str(picks.through)} if picks else None,
        "manual": load_manual(data_dir),
        "everything": trades_everything(data_dir),
        "report_card": report_card(data_dir, table, list(STRATEGIES), found),
        "candles": {k: v for k, v in candles.items() if k not in ("strategies", "left_out")}
        | {"left_out": len(candles["left_out"])}
        if candles
        else None,
        "winners": past_winners(data_dir),
        "switching": switching_account(data_dir),
        "premium": sellers_premium(data_dir),
        "overlap": overlap_map(data_dir),
    }


def _candles_of(candles: dict | None, name: str) -> dict | None:
    """A strategy's result in the candle test, or why it's left out of it."""
    if not candles:
        return None
    if name in candles["left_out"]:
        return {"left_out": candles["left_out"][name]}
    return candles["strategies"].get(name)


# --- one strategy ---

SETTING_NAMES = {
    "candle_minutes": "Candles (minutes)",
    "first_entry": "First entry",
    "last_entry": "Last entry",
    "max_hold": "Longest hold",
    "max_trades_per_day": "Trades a day, at most",
    "target_r": "Target (times the risk)",
    "trail_r": "Trailing stop (times the risk)",
    "short_delta": "Sold option's delta",
    "width": "Spread width ($)",
    "take_profit": "Take profit (share of credit)",
    "stop_loss": "Stop (times the credit)",
    "strike_offset": "Strikes in the money",
    "premium_target": "Option profit target",
    "premium_stop": "Option stop",
    "debit_width": "Debit spread width ($)",
    "vix_term_range": "VIX1D / VIX9D range",
}


def _describe_setting(value) -> str:
    if isinstance(value, time):
        return value.strftime("%-I:%M %p")
    if isinstance(value, timedelta):
        minutes = value.total_seconds() / 60
        return f"{minutes / 60:g} hours" if minutes >= 60 else f"{minutes:g} min"
    if isinstance(value, tuple):
        return " to ".join(f"{v:g}" for v in value)
    return f"{value:g}" if isinstance(value, float) else str(value)


INDICATOR_NAMES = {
    "vwap": "VWAP",
    "ema": "the EMAs",
    "rsi": "RSI",
    "macd": "MACD",
    "volume": "volume",
    "bollinger": "the Bollinger Bands",
    "pattern": "a candle pattern",
    "stoch": "the Stochastic",
    "cci": "CCI",
    "supertrend": "the Supertrend",
    "psar": "the Parabolic SAR",
    "adx": "ADX",
    "obv": "on-balance volume",
    "ichimoku": "the Ichimoku cloud",
    "heikin": "Heikin-Ashi candles",
    "cmf": "Chaikin money flow",
    "htf": "the 30-minute trend",
    "structure": "market structure",
    "fisher": "the Fisher Transform",
    "chop": "a trending market",
    "flow": "order flow",
    "breadth": "the average stock",
    "vix": "VIX",
}


def _describe_spec(spec) -> str:
    """A custom strategy's rules in a sentence."""
    from spy0dte.custom import VOTES

    names = [VOTES[i][0] for i in spec.indicators]
    agree = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    side = {1: "calls only", -1: "puts only"}.get(spec.direction, "calls or puts")
    target = "no target" if spec.target_r >= 100 else f"a {spec.target_r:g} : 1 target"
    return (
        f"Yours: enters ({side}) when {agree} {'agree' if len(names) > 1 else 'says so'}, "
        f"on {spec.candle_minutes}-minute candles; {target}, out within "
        f"{spec.max_hold_minutes:g} minutes."
    )


def _descriptions(data_dir: Path | None = None) -> dict[str, str]:
    """Each strategy's one-line description, from the list in strategies.py. The
    confluence combos are listed there as a family, so theirs come from their names."""
    import spy0dte.strategies as module

    text, found = module.__doc__ or "", {}
    for match in re.finditer(r"^- ([a-z0-9, <>-]+): (.+(?:\n  .+)*)", text, re.MULTILINE):
        description = " ".join(line.strip() for line in match.group(2).splitlines())
        description = re.sub(r"\s*\([a-z_]+\.py\)", "", description)
        description = description[:1].upper() + description[1:]
        for name in match.group(1).split(","):
            found[name.strip()] = description
    from spy0dte import custom

    for spec in custom.load(data_dir or custom.data_dir()):
        found[spec.name] = spec.description or _describe_spec(spec)
    for name in module.STRATEGIES:
        parts = name.split("-")[1:]
        if name.startswith("combo-") and all(p in INDICATOR_NAMES for p in parts):
            words = [INDICATOR_NAMES[p] for p in parts]
            listed = f"{', '.join(words[:-1])}{',' if len(words) > 2 else ''} and {words[-1]}"
            found[name] = f"Enters the moment {listed} all start agreeing on a direction."
    return found


def strategy_details(data_dir: Path, name: str) -> dict:
    from spy0dte.scoreboard import load_saved
    from spy0dte.strategies import STRATEGIES, make_strategy

    if name not in STRATEGIES:
        raise HTTPException(404, f"no strategy called {name}")
    from spy0dte import exits

    chosen = exits.in_force(data_dir, exits.first_open_day(datetime.now(UTC))).get(name)
    changes = exits.changes(name, chosen)
    cheaper = exits.cheaper(chosen)  # a cheaper way the cost ideas' verdict switched on
    strategy = make_strategy(name, **(changes | cheaper))  # as it trades next
    settings = strategy.s
    shown = [(k, label) for k, label in SETTING_NAMES.items()
             if not (k == "target_r" and "fixed_target_r" in changes)]  # fmt: skip
    exit_line = []
    if changes:
        from spy0dte.reward_risk import _signed

        then = (f" ({_signed(chosen['per_trade'])} a trade there, against "
                f"{_signed(chosen['own_per_trade'])} with its own)"
                if chosen.get("per_trade") is not None and chosen.get("own_per_trade") is not None
                else "")  # fmt: skip
        why = (f"chosen from its past{then}" if "per_trade" in chosen
               else "from Nov 9, 2026 every strategy exits on its reward : risk, held to the "
               "close; 2:1 where its past can't choose one")  # fmt: skip
        exit_line = [{"name": "Exits", "value": f"{chosen['label'][0].upper()}"
                      f"{chosen['label'][1:]}: {why}"}]  # fmt: skip
    if cheaper.get("entry_at_mid"):
        exit_line.append({"name": "Entries", "value": "Bought at the midpoint between the bid "
                          "and the ask: switched on by the cheaper ways' verdict"})  # fmt: skip
    # Its own explanation only: an inherited one would describe the machinery instead.
    own = type(strategy).__dict__.get("__doc__")
    doc = inspect.cleandoc(own) if own else ""
    from spy0dte import report_card as rc

    table = load_saved(data_dir)
    return {
        "name": name,
        "look_alikes": look_alikes(data_dir, name),
        "grade": _grade(rc.grades(table, list(STRATEGIES)).get(name)),
        "style": settings.style,
        "family": family_of(strategy),
        "summary": _descriptions(data_dir).get(name, ""),
        "about": doc.split("\n\n")[0].replace("\n", " ") if doc else "",
        "settings": exit_line
        + [
            {"name": label, "value": _describe_setting(getattr(settings, key))}
            for key, label in shown
            if hasattr(settings, key) and getattr(settings, key) not in (None, 0, 0.0, ())
        ],
        "daily": [
            {
                "day": str(d),
                "pnl": table[d][name].pnl,
                "trades": table[d][name].trades,
                "wins": table[d][name].wins,
            }
            for d in sorted(table)
            if name in table[d]
        ],
    }


class BacktestRequest(BaseModel):
    strategy: str
    risk: str | None = None
    trail_r: float | None = None
    hours: str | None = None
    regime: str | None = None
    debit_width: float | None = None
    entry_at_mid: bool | None = None
    breadth_filter: bool | None = None
    fixed_target_r: float | None = None  # reward : risk; 100 for no target
    stop_scale: float | None = None
    max_hold_minutes: float | None = None


def backtest(data_dir: Path, request: BacktestRequest) -> dict:
    from spy0dte.backtest import run_strategy
    from spy0dte.strategies import STRATEGIES

    if request.strategy not in STRATEGIES:
        raise HTTPException(404, f"no strategy called {request.strategy}")
    options = request.model_dump(exclude={"strategy", "max_hold_minutes"}, exclude_none=True)
    if request.max_hold_minutes is not None:
        options["max_hold"] = timedelta(minutes=request.max_hold_minutes)
    return _backtest_result(*run_strategy(data_dir, request.strategy, **options))


def _backtest_result(days: list, r) -> dict:
    from spy0dte.strategy import describe_option

    wins = [t.pnl for t in r.trades if t.pnl > 0]
    losses = [t.pnl for t in r.trades if t.pnl <= 0]
    equity, total, last = [], 0.0, 0
    for t in sorted(r.trades, key=lambda t: t.closed):
        total += t.pnl
        at = max(_et_seconds(t.closed), last + 1)  # the chart needs rising times
        equity.append({"time": at, "value": _money(total)})
        last = at
    return {
        "days": [str(d) for d in days],
        "net_pnl": _money(r.net_pnl),
        "fees": _money(r.total_fees),
        "trades": len(r.trades),
        "win_rate": len(wins) / len(r.trades) if r.trades else None,
        "avg_win": _money(sum(wins) / len(wins)) if wins else None,
        "avg_loss": _money(sum(losses) / len(losses)) if losses else None,
        "max_drawdown": _money(r.max_drawdown),
        "daily": [{"time": str(d), "value": _money(v)} for d, v in sorted(r.daily_pnl.items())],
        "equity": equity,
        "trade_list": [
            {
                "opened": t.opened.astimezone(ET).isoformat(),
                "option": describe_option(t.symbol),
                "minutes": round((t.closed - t.opened).total_seconds() / 60, 1),
                "pnl": _money(t.pnl),
            }
            for t in sorted(r.trades, key=lambda t: t.opened, reverse=True)
        ],
    }


def news(data_dir: Path, now: datetime) -> dict:
    from spy0dte.app.plan import _briefing
    from spy0dte.headlines import HeadlineStore, load_headlines
    from spy0dte.news import load_events

    today = now.astimezone(ET).date()
    # The bot's own from 9:20; before then the latest pre-market snapshot (for the app only)
    briefing = _briefing(data_dir, today)
    if briefing and "made_at" not in briefing:
        briefing = None  # the snapshot's latest try failed
    monday = today - timedelta(days=today.weekday())
    events = [
        {
            "when": e.local.isoformat(),
            "name": e.name,
            "impact": e.impact,
            "forecast": e.forecast,
            "previous": e.previous,
        }
        for e in load_events(data_dir)
        if monday <= e.day < monday + timedelta(days=7) and e.impact != "low"
    ]
    store = HeadlineStore(load_headlines(data_dir, [today - timedelta(days=1), today]))
    latest = sorted(store.known(now), key=lambda h: h.published, reverse=True)[:25]
    moves_path = data_dir / "moves" / f"{today}.csv"
    moves = []
    if moves_path.exists():
        with open(moves_path, newline="") as f:
            moves = [
                {
                    "end": r["end"],
                    "pct": float(r["pct"]),
                    "from": float(r["from"]),
                    "to": float(r["to"]),
                    "note": r["note"],
                    "reasons": [x for x in r["reasons"].split(" | ") if x],
                }
                for r in csv.DictReader(f)
            ]
    return {
        "briefing": briefing,
        "events": events,
        "headlines": [
            {
                "published": h.published.astimezone(ET).isoformat(),
                "source": h.source,
                "title": h.title,
                "score": h.score,
                "link": h.link,
            }
            for h in latest
        ],
        "moves": moves,
    }


# --- strategies built in the app ---


def custom_catalog(data_dir: Path) -> dict:
    from spy0dte.custom import VOTES, load
    from spy0dte.strategies import HOURS, REGIMES

    return {
        "votes": [{"id": k, "name": n, "meaning": m} for k, (n, m) in VOTES.items()],
        "hours": list(HOURS),
        "regimes": list(REGIMES),
        "strategies": [
            asdict(s) | {"summary": s.description or _describe_spec(s)} for s in load(data_dir)
        ],
    }


def _spec(body: dict):
    from spy0dte.custom import Spec

    known = {f for f in Spec.__dataclass_fields__}
    try:
        return Spec(**{k: v for k, v in body.items() if k in known})
    except TypeError as e:
        raise HTTPException(400, f"not a strategy: {e}") from e


def save_custom(data_dir: Path, body: dict) -> dict:
    from spy0dte.custom import check, load, save
    from spy0dte.strategies import STRATEGIES, reload_custom

    spec = _spec(body)
    replacing = body.get("replace")
    taken = set(STRATEGIES) - {replacing}
    if problems := check(spec, taken):
        raise HTTPException(400, " ".join(problems))
    specs = [s for s in load(data_dir) if s.name not in (replacing, spec.name)]
    save(data_dir, [*specs, spec])
    reload_custom(data_dir)
    return asdict(spec)


def delete_custom(data_dir: Path, name: str) -> dict:
    from spy0dte.custom import load, save
    from spy0dte.picker import load_manual, save_manual, trades_everything
    from spy0dte.strategies import reload_custom

    specs = load(data_dir)
    if name not in {s.name for s in specs}:
        raise HTTPException(404, f"no strategy of yours called {name}")
    save(data_dir, [s for s in specs if s.name != name])
    manual = [] if trades_everything(data_dir) else load_manual(data_dir)
    if name in manual:  # never leave the trader a strategy that no longer exists
        save_manual(data_dir, [n for n in manual if n != name])
    reload_custom(data_dir)
    return {"deleted": name}


def backtest_custom(data_dir: Path, body: dict) -> dict:
    from spy0dte.backtest import run_factory
    from spy0dte.custom import build, check

    spec = _spec(body | {"name": body.get("name") or "my-draft"})
    if problems := [p for p in check(spec) if "already" not in p]:
        raise HTTPException(400, " ".join(problems))
    return _backtest_result(*run_factory(data_dir, lambda: build(spec)))


class ModeRequest(BaseModel):
    mode: str


class FreshFiles(StaticFiles):
    """The page's own files, always checked for a newer copy. The app runs this folder's
    code, so after a change the window has to show it; left to itself, the web view goes on
    showing the files it kept from before, sometimes for hours."""

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"  # keep it, but ask each time
        return response


class SkipRequest(BaseModel):
    skip_losers: str


class LimitsRequest(BaseModel):
    starting_money: float
    max_loss: float


class PicksRequest(BaseModel):
    strategies: list[str] = []
    all: bool = False  # every strategy, including ones added later


HOSTS = ("127.0.0.1", "localhost", "testserver")  # (the last: the tests' own client)


TRACKED_DAYS = 30  # trading days in the track record
TRACK_ROWS = (
    ("mac", "This Mac's recording"),
    ("pi", "The backup recorder's"),
    ("evening", "The evening run"),
    ("data", "The day's data"),
)


def _clock_of(hhmm: str) -> str:
    return datetime.strptime(hhmm, "%H:%M").strftime("%I:%M %p").lstrip("0")


_theirs: dict[tuple, set[str]] = {}  # the backup recorder's SPY minutes of a day, read once


def _feeds_gaps(data_dir: Path, day: date, gaps: set[tuple[str, str]]) -> set[tuple[str, str]]:
    """Those of this Mac's `gaps` that the backup recorder has too, minute for minute, while
    it was recording SPY both before and after: prices the feed never sent, not ones this
    Mac missed. None without its recording, and never a gap that runs to the close (a
    recorder that also stopped there proves nothing)."""
    from spy0dte.backup import BACKUP_DIR, spy_minutes

    path = data_dir / BACKUP_DIR / "quotes" / f"{day}.csv"
    if not gaps or not path.exists():
        return set()
    key = (str(path), path.stat().st_mtime_ns)
    if key not in _theirs:
        _theirs[key] = {f"{t.astimezone(ET):%H:%M}" for t in spy_minutes(path)}
    theirs = _theirs[key]
    return {
        (a, b)
        for a, b in gaps
        if not any(a <= m <= b for m in theirs)
        and any(m < a for m in theirs)
        and any(m > b for m in theirs)
    }


def _spans(gaps: set[tuple[str, str]], last: str | None) -> str:
    """Gaps in words: "9:53 AM to 10:04 AM, 3:58 PM to the close" (two, then how many more)."""
    said = [
        f"{_clock_of(a)} to {'the close' if b == last else _clock_of(b)}" for a, b in sorted(gaps)
    ]
    return ", ".join(said[:2]) + (f" and {len(said) - 2} more" if len(said) > 2 else "")


def track_record(data_dir: Path, now: datetime | None = None) -> dict:
    """The machine's own record, a trading day at a time: did this Mac record the whole
    session, did the backup recorder, did the evening run finish, and how was the data
    graded. Each as {"level": "ok" / "warn" / "bad" / "none" (no record of it), "detail"}.
    It only gathers what the nightly checks already found (quality.py, backup.py,
    nightly.py), so it can't disagree with them; a day appears once its data is checked."""
    from spy0dte import backup, nightly
    from spy0dte.quality import summary as quality_summary

    now = now or datetime.now(ET)
    checked = sorted(quality_summary(data_dir), key=lambda r: r["day"])[-TRACKED_DAYS:]
    fills = backup.load_state(data_dir)
    first_backup = min(fills, default=None)  # the first day the recorder had one to compare
    days = []
    for r in checked:
        day = date.fromisoformat(r["day"])
        filled = fills.get(r["day"])

        # This Mac: the gaps the check found, and those the backup recorder had to fill
        gaps = {tuple(g) for g in r.get("spy_gaps", [])}
        for start, end in (filled or {}).get("mac_gaps", []):
            a, b = (datetime.fromisoformat(t).astimezone(ET) for t in (start, end))
            gaps.add((f"{a:%H:%M}", f"{b:%H:%M}"))
        last = (r.get("session") or [None, None, None])[2]  # the session's last minute
        # A gap the backup recorder has too was the feed's: this Mac recorded what came
        feeds = _feeds_gaps(data_dir, day, gaps)
        unsent = (f"; the feed sent no SPY prices {_spans(feeds, last)} (the backup recorder "
                  "has the same gap)") if feeds else ""  # fmt: skip
        if filled and filled["filled"].get("whole_day"):
            mac = ("bad", "Not recorded by this Mac: the backup recorder's day was used")
        elif gaps - feeds:
            mac = ("warn", f"Missed {_spans(gaps - feeds, last)}{unsent}")
        else:
            mac = ("ok", f"Recorded the whole session{unsent}")

        # The backup recorder: its day as it arrived, set against this Mac's
        if filled is None:
            before = first_backup is None or r["day"] < first_backup
            pi = ("none", "No backup recorder yet" if before else "Its day wasn't compared")
        else:
            falls = backup.short(data_dir, day, backup.fed_neither(data_dir, day))
            c = filled["compared"]
            if not c.get("pi_minutes"):
                pi = ("bad", "Nothing recorded by it")
            elif falls:
                pi = ("warn", f"Its recording {falls}")
            else:
                agree = f"; prices within ${c['max_diff']:.2f} of this Mac's" if c.get(
                    "max_diff") is not None else ""  # fmt: skip
                pi = ("ok", f"Recorded the whole session{agree}")

        # The evening run of that day
        run = nightly.load(data_dir, day)
        if run is None:
            evening = ("none", "No record kept of it")
        else:
            seen = nightly.described(run, now)
            wrong = seen["failed"] or seen["state"] == "stopped"
            level = "wait" if seen["state"] == "running" else "warn" if wrong else "ok"
            evening = (level, seen["headline"])

        grade = r.get("grade")
        trouble = next((p["text"] for p in r.get("problems", []) if p.get("level") != "ok"), "")
        if feeds and not gaps - feeds:  # (the check can't tell whose gap it was; this can)
            trouble = trouble.replace("(the Mac asleep or offline?)", "(the feed's own gap)")
        data = (
            {"good": "ok", "usable": "warn", "poor": "bad"}.get(grade, "none"),
            f"{str(grade or 'not graded').capitalize()}{f': {trouble}' if trouble else ''}",
        )
        cells = {"mac": mac, "pi": pi, "evening": evening, "data": data}
        days.append({"day": r["day"]} | {
            k: {"level": level, "detail": detail} for k, (level, detail) in cells.items()
        })  # fmt: skip

    def clean(d: dict) -> bool:  # nothing wrong on any count there's a record of
        return all(d[k]["level"] in ("ok", "none") for k, _ in TRACK_ROWS)

    streak = 0
    for d in reversed(days):
        if not clean(d):
            break
        streak += 1
    counts = {
        k: (sum(d[k]["level"] == "ok" for d in days), sum(d[k]["level"] != "none" for d in days))
        for k, _ in TRACK_ROWS
    }
    return {
        "days": days,
        "rows": [
            {"key": k, "label": label, "ok": counts[k][0], "of": counts[k][1]}
            for k, label in TRACK_ROWS
        ],  # fmt: skip
        "streak": streak,
    }


def week_review(data_dir: Path, monday: date) -> dict:
    """The weekly review (weekly.py) of the week starting `monday`, with its headline."""
    import time as clock

    from spy0dte.weekly import headline, review

    key = (str(data_dir), str(monday), int(clock.time() // 300))
    if key not in _weeks:
        _weeks.clear()
        r = review(data_dir, monday)
        _weeks[key] = r | {"headline": headline(r)}
    return _weeks[key]


def weekly_report(data_dir: Path, project: Path, week: date, now: datetime | None = None) -> dict:
    """The week of `week` on one page, for printing or keeping as a PDF: the review's
    numbers, each trading day (its trades, where the money went, how its data and this
    Mac's recording were), what changed in the bot's code, and where the bar for real money
    stands. Gathered from what's already worked out; nothing is judged again here."""
    from spy0dte import changes, holidays
    from spy0dte.costs import summary as costs_summary
    from spy0dte.readiness import summary as ready_summary
    from spy0dte.weekly import monday_of

    now = (now or datetime.now(ET)).astimezone(ET)
    monday = monday_of(week)
    friday = monday + timedelta(days=4)
    sessions = [d for d in (monday + timedelta(days=i) for i in range(5))
                if holidays.is_trading_day(d)]  # fmt: skip
    costs = {d["day"]: d for d in costs_summary(data_dir, None)["days"]}
    track = {d["day"]: d for d in track_record(data_dir, now)["days"]}
    days = []
    for d in sessions:
        cost, seen = costs.get(str(d)), track.get(str(d))
        days.append({
            "day": str(d),
            "trades": cost["trades"] if cost else None,
            "wins": cost["wins"] if cost else None,
            "mid": cost["mid"] if cost else None,
            "spread": cost["spread"] if cost else None,
            "fees": cost["fees"] if cost else None,
            "net": cost["net"] if cost else None,
            "data": seen["data"] if seen else None,
            "mac": seen["mac"] if seen else None,
        })  # fmt: skip
    since = datetime.combine(monday, time(0), tzinfo=ET)
    until = datetime.combine(friday + timedelta(days=3), time(0), tzinfo=ET)  # through Sunday
    changed = [
        {"at": c["at"], "title": c["title"], "trading": c["trading"]}
        for c in changes.commits(project)
        if since <= datetime.fromisoformat(c["at"]) < until
    ]
    ready = ready_summary(data_dir)
    closes = datetime.combine(sessions[-1] if sessions else friday, time(16, 5), tzinfo=ET)
    return {
        "week": str(monday),
        "ends": str(friday),
        "made_at": now.isoformat(),
        "over": now >= closes,  # the week's last session is done and scored
        "holidays": [
            {"day": str(d), "name": holidays.holiday(d)}
            for d in (monday + timedelta(days=i) for i in range(5))
            if holidays.holiday(d)
        ],  # fmt: skip
        "days": days,
        "review": week_review(data_dir, monday),
        "changes": changed,
        "readiness": {"headline": ready["headline"], "lines": ready["lines"]},
    }


def messages(data_dir: Path) -> dict:
    """Everything the bot has told its owner lately (`notify.sent`), the newest first, each
    with the Help entry that answers it ("help") and whether that's one to act on
    ("matters": not just news). "since": the first day any were kept, None if none yet."""
    from spy0dte.app import guide
    from spy0dte.notify import KEPT_DAYS, MESSAGES_DIR, sent

    found = sent(data_dir)
    for m in found:
        m["help"] = guide.for_message(m["title"], m["message"])
        advice = guide.entry(m["help"]) if m["help"] else None
        m["matters"] = bool(advice and advice["soon"] != "nothing")
    kept = sorted(p.stem for p in (data_dir / MESSAGES_DIR).glob("*.jsonl"))
    return {"messages": found, "since": kept[0] if kept else None, "days": KEPT_DAYS}


def _from_the_app(request: Request) -> None:
    if request.headers.get("x-spy-bot") != "1":
        raise HTTPException(403, "changes can only come from the app")


def create_app(data_dir: Path, project: Path | None = None) -> FastAPI:
    project = project or data_dir.parent
    from spy0dte.strategies import reload_custom

    reload_custom(data_dir)  # the strategies built in the app, from this data folder
    app = FastAPI(title="SPY 0DTE Bot", docs_url=None, redoc_url=None)
    # Only answer when asked for by this Mac's own name: a web page elsewhere that points
    # its own name at 127.0.0.1 would otherwise be talking to the app as if it were the app.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(HOSTS), www_redirect=False)
    changes = [Depends(_from_the_app)]

    @app.get("/api/status")
    def get_status(coverage: bool = True):
        return JSONResponse(status(data_dir, datetime.now(UTC), coverage))

    @app.get("/api/plan")
    def get_plan(day: str | None = None):
        from spy0dte.app.plan import past_plan, plan
        from spy0dte.holidays import is_trading_day

        now = datetime.now(UTC)
        if day:  # a day gone by: its plan as it stood that morning (Yesterday, past days)
            asked = _day_or_today(day)
            if asked >= now.astimezone(ET).date():
                raise HTTPException(400, f"{day} hasn't gone by: the plan without a day is today's")
            if not is_trading_day(asked):
                return JSONResponse(None)  # the market was shut: no plan
            return JSONResponse(past_plan(data_dir, asked))
        return JSONResponse(plan(data_dir, now))

    @app.get("/api/ml")
    def get_ml():
        from spy0dte.app.learning import learning

        return JSONResponse(learning(data_dir, datetime.now(UTC)))

    @app.post("/api/ml/mode", dependencies=changes)
    def post_ml_mode(request: ModeRequest):
        from spy0dte.ml import MODEL_PATH, save_mode

        if request.mode not in ("shadow", "on"):
            raise HTTPException(400, 'mode must be "shadow" or "on"')
        if request.mode == "on" and not (data_dir / MODEL_PATH).exists():
            raise HTTPException(400, "there's no model to turn on yet")
        save_mode(data_dir, request.mode)
        return JSONResponse({"mode": request.mode})

    @app.get("/api/day")
    def get_day(day: str | None = None):
        return JSONResponse(day_report(data_dir, _day_or_today(day)))

    @app.get("/api/chart")
    def get_chart(day: str | None = None):
        return JSONResponse(chart(data_dir, _day_or_today(day)))

    @app.get("/api/markets")
    def get_markets(day: str | None = None):
        return JSONResponse(markets_today(data_dir, _day_or_today(day), datetime.now(ET)))

    @app.get("/api/fear")
    def get_fear(day: str | None = None):
        from spy0dte import fear

        return fear.reading(data_dir, _day_or_today(day))

    @app.get("/api/night")
    def get_night(day: str | None = None):
        from spy0dte import night_study

        return night_study.reading(data_dir, _day_or_today(day))

    @app.get("/api/review")
    def get_review(day: str | None = None):
        from spy0dte import day_review

        return day_review.read(data_dir, _day_or_today(day))

    @app.get("/api/timeframes")
    def get_timeframes(day: str | None = None):
        from spy0dte import timeframes

        return timeframes.state(data_dir, _day_or_today(day), datetime.now(ET))

    @app.get("/api/trade-paths")
    def get_trade_paths(day: str, strategy: str):
        from spy0dte.app.replay import trade_paths

        try:
            found = trade_paths(data_dir, date.fromisoformat(day), strategy, datetime.now(ET))
        except ValueError:
            raise HTTPException(400, "bad day") from None
        if found is None:
            raise HTTPException(404, "no trades for that strategy on that day")
        return found

    @app.get("/api/replay")
    def get_replay(day: str, strategy: str, opened: str):
        from spy0dte.app.replay import replay

        try:
            when = datetime.fromisoformat(opened)
            if when.tzinfo is None:
                raise ValueError(opened)
            found = replay(data_dir, date.fromisoformat(day), strategy, when)
        except ValueError as e:
            raise HTTPException(400, "day and opened must be ISO dates and times") from e
        if found is None:
            raise HTTPException(404, "no such trade")
        return JSONResponse(found)

    @app.get("/api/backup")
    def get_backup():
        from spy0dte.app.plan import woke
        from spy0dte.backup import device, health, recorder
        from spy0dte.backup import status as backup_status

        found = backup_status(data_dir)
        found["health"] = health(data_dir, datetime.now(UTC), woke())  # how it's doing itself
        found["device"] = device(data_dir)  # and its machine: heat, power, room, its clock
        found["code"] = recorder(data_dir).get("code")  # how the evening's code update went
        return JSONResponse(found)

    @app.get("/api/readiness")
    def get_readiness():
        from spy0dte.readiness import summary as ready_summary

        return JSONResponse(ready_summary(data_dir))

    @app.post("/api/readiness", dependencies=changes)
    def post_readiness(request: LimitsRequest):
        from spy0dte.readiness import save_limits
        from spy0dte.readiness import summary as ready_summary

        try:
            save_limits(data_dir, request.starting_money, request.max_loss)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return JSONResponse(ready_summary(data_dir))

    @app.get("/api/nightly")
    def get_nightly():
        from spy0dte import nightly

        return JSONResponse({"runs": nightly.runs(data_dir, datetime.now(UTC))})

    @app.get("/api/changes")
    def get_changes():
        from spy0dte import changes

        return JSONResponse(changes.summary(data_dir, project))

    @app.get("/api/glossary")
    def get_glossary():
        from spy0dte.app.glossary import glossary

        return JSONResponse(glossary())

    @app.get("/api/guide")
    def get_guide():
        from spy0dte.app.guide import guide

        return JSONResponse(guide())

    @app.get("/api/messages")
    def get_messages():
        return JSONResponse(messages(data_dir))

    @app.get("/api/track")
    def get_track():
        return JSONResponse(track_record(data_dir))

    @app.get("/api/quality")
    def get_quality():
        from spy0dte.quality import summary as quality_summary

        return JSONResponse(quality_summary(data_dir))

    @app.get("/api/costs")
    def get_costs(strategy: str | None = None):
        from spy0dte.costs import summary as costs_summary

        return JSONResponse(costs_summary(data_dir, strategy or None))

    @app.get("/api/cost-ideas")
    def get_cost_ideas():
        from spy0dte.cost_ideas import load_summary

        return JSONResponse(load_summary(data_dir))

    @app.get("/api/real-prices")
    def get_real_prices():
        from spy0dte.real_prices import load

        return JSONResponse(load(data_dir))

    @app.get("/api/safe-copy")
    def get_safe_copy():
        from spy0dte.safe_copy import status as copy_status

        return JSONResponse(copy_status(data_dir))

    @app.get("/api/weekly")
    def get_weekly(week: str | None = None):
        from spy0dte.weekly import monday_of

        return JSONResponse(week_review(data_dir, monday_of(_day_or_today(week))))

    @app.get("/api/report")
    def get_report(week: str | None = None):
        return JSONResponse(weekly_report(data_dir, project, _day_or_today(week)))

    @app.get("/api/portfolio")
    def get_portfolio(mode: str = "all", max_open: int = 2):
        from spy0dte.portfolio import MODES, load, simulate
        from spy0dte.strategies import STRATEGIES

        if mode not in MODES or not 1 <= max_open <= 10:
            raise HTTPException(400, f"mode must be one of {list(MODES)}, max_open 1-10")
        table, records = load(data_dir)
        return JSONResponse(simulate(table, records, list(STRATEGIES), mode, max_open))

    @app.get("/api/reconcile")
    def get_reconcile():
        from spy0dte.reconcile import load_all, summary

        return JSONResponse(summary(load_all(data_dir)))

    @app.get("/api/conditions")
    def get_conditions(scope: str = "all"):
        return JSONResponse(conditions(data_dir, scope))

    @app.get("/api/performance")
    def get_performance(strategy: str | None = None, run: bool = False):
        return JSONResponse(performance(data_dir, strategy or None, project, run))

    @app.get("/api/reward-risk")
    def get_reward_risk():
        from spy0dte.reward_risk import load as load_reward_risk

        return JSONResponse(load_reward_risk(data_dir))

    @app.get("/api/research")
    def get_research(scope: str = "all"):
        return JSONResponse(research(data_dir, scope))

    @app.get("/api/times")
    def get_times():
        from spy0dte.timeofday import load as load_times

        return JSONResponse(load_times(data_dir))

    @app.get("/api/storage")
    def get_storage():
        return JSONResponse(storage(data_dir))

    @app.get("/api/studies")
    def get_studies(day: str | None = None, names: str = "", minutes: int = 1):
        chosen = [n for n in names.split(",") if n]
        if minutes not in (1, 5, 15):
            raise HTTPException(400, "minutes must be 1, 5, or 15")
        return JSONResponse(studies(data_dir, _day_or_today(day), chosen, minutes))

    @app.get("/api/strategies")
    def get_strategies():
        return JSONResponse(strategies(data_dir))

    @app.get("/api/swing")
    def get_swing():
        from spy0dte import month_end, shares_desk, swing, wider_desk

        return JSONResponse({"research": swing.load(data_dir), "desk": swing.load_forward(data_dir),
                             "shares": shares_desk.load(data_dir),
                             "wider": wider_desk.load(data_dir),
                             "month_end": month_end.load(data_dir)})  # fmt: skip

    @app.get("/api/day-kinds")
    def get_day_kinds():
        return JSONResponse(day_kinds_page(data_dir))

    @app.get("/api/calculator")
    def get_calculator(source: str = "replay", amount: float = 10_000, span: str = "1y",
                       first: str | None = None, last: str | None = None, contracts: int = 1,
                       grow: bool = False, only: str | None = None, leave: str | None = None,
                       stop_after: float | None = None, risk: float | None = None):  # fmt: skip
        def names(text: str | None) -> list[str] | None:
            return None if text is None else [n for n in text.split(",") if n]

        return JSONResponse(calculator_page(
            data_dir, source=source, amount=amount, span=span, first=first, last=last,
            contracts=contracts, grow=grow, only=names(only), leave=names(leave),
            stop_after=stop_after, risk=risk,
        ))  # fmt: skip

    @app.get("/api/scanner")
    def get_scanner(day: str | None = None):
        return JSONResponse(scanner_page(data_dir, day))

    @app.get("/api/news")
    def get_news():
        return JSONResponse(news(data_dir, datetime.now(UTC)))

    @app.get("/api/strategy/{name}")
    def get_strategy(name: str):
        return JSONResponse(strategy_details(data_dir, name))

    @app.post("/api/backtest", dependencies=changes)
    def post_backtest(request: BacktestRequest):
        return JSONResponse(backtest(data_dir, request))

    @app.get("/api/custom")
    def get_custom():
        return JSONResponse(custom_catalog(data_dir))

    @app.post("/api/custom", dependencies=changes)
    async def post_custom(request: Request):
        return JSONResponse(save_custom(data_dir, await request.json()))

    @app.post("/api/custom/backtest", dependencies=changes)
    async def post_custom_backtest(request: Request):
        return JSONResponse(backtest_custom(data_dir, await request.json()))

    @app.delete("/api/custom/{name}", dependencies=changes)
    def delete_custom_route(name: str):
        return JSONResponse(delete_custom(data_dir, name))

    @app.post("/api/report-card", dependencies=changes)
    def post_report_card(request: SkipRequest):
        from spy0dte.report_card import save_skip_mode

        try:
            save_skip_mode(data_dir, request.skip_losers)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return JSONResponse({"skip_losers": request.skip_losers})

    @app.post("/api/picks", dependencies=changes)
    def post_picks(request: PicksRequest):
        from spy0dte.picker import save_manual
        from spy0dte.strategies import STRATEGIES

        unknown = [n for n in request.strategies if n not in STRATEGIES]
        if unknown:
            raise HTTPException(400, f"unknown strategies: {', '.join(unknown)}")
        save_manual(data_dir, request.strategies, everything=request.all)
        return JSONResponse({"manual": list(STRATEGIES) if request.all else request.strategies,
                             "everything": request.all})  # fmt: skip

    @app.post("/api/service/stop", dependencies=changes)
    def post_stop():
        from spy0dte.daily import stop

        stop(project)
        return JSONResponse({"stopped": True})

    @app.post("/api/service/resume", dependencies=changes)
    def post_resume():
        today = datetime.now(ET).date()
        (data_dir / "logs" / f".stopped-{today}").unlink(missing_ok=True)
        return JSONResponse({"stopped": False})

    app.mount("/", FreshFiles(directory=STATIC, html=True), name="static")
    return app
