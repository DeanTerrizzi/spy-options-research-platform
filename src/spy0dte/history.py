"""SPY's minute candles from before the bot's recordings, and a test of each strategy's
entries on them.

The bot has full recordings (every quote of SPY and its options) only since it started.
But whether a strategy's entries are right about where SPY goes next doesn't need option
prices: it needs SPY's candles, and those are free from the same tastytrade feed the bot
trades on: 8,000 candles a request, which is about 21 days of regular-hours minutes (11
for VIX, which is quoted most of the night too). Saved nightly, they add up: a day more
each day, from about four weeks before the first fetch. Years of them are free from Alpaca
(alpaca.markets: a paper-trading account, which needs only an email address, gets every
exchange's trades back to 2016, all but the latest 15 minutes). So this

- keeps `data/history/SYMBOL/YYYY-MM-DD.csv` (SPY and the VIX family, by the minute, from
  tastytrade) and, once Alpaca's keys are in `.env` (`uv run spy0dte-history
  --alpaca-keys` asks for them), `data/history/alpaca/SPY/` from 2023 on, fetched
  nightly: `update`. A day is replayed from Alpaca's candles if it has them, else
  tastytrade's, else the bot's own recording;
- replays each of those days through every strategy that decides from candles alone,
  without trading, noting each entry it would make (as the exit lab does), and follows SPY
  from each entry to the strategy's own exit (its target, its stop, its time limit, the
  3:45 PM flatten), a minute at a time, one trade at a time: `test_day`;
- sums up what SPY did for each strategy's entries, by day: `summary`.

What it measures is an entry's edge in SPY's own terms: how far SPY went the trade's way
by the exit. An option bought on the signal makes about its delta times that, less the
costs. Time decay and the option's curvature (gamma) roughly cancel when options are
fairly priced, so they're left out. With the bot's measured costs of about $2.24 a round
trip and a delta of 0.5, an entry has to be right by about 4.5 cents of SPY on average
just to break even. The estimate is graded as the report card grades: by day, with a
range, allowing for how many strategies are tried.

What it can't see: each option's actual price (its spread at that moment, how fast time
decay ran against the move), which entries' limit orders would have filled (the ones that
don't are mostly the ones SPY ran away with, the winners), the news pauses before the
bot's calendar began, and anything a strategy reads besides candles. So:

- Strategies that sell spreads or read option prices, option flows, other markets, order
  flow, or headlines are left out (`left_out`), and so is any whose entries on the
  recorded days differ when replayed from candles alone (`fidelity`, `note_drift`).
- On the recorded days, where both are known, `calibration` sets this estimate beside the
  exit lab's result from real option quotes, and what the estimate overstates there, per
  trade (`drag`), is taken off every trade's estimate.
- Within a candle the stop is assumed to come before the target: the cautious order.

And Alpaca's candles aren't quite the bot's: it counts every exchange's trades, tastytrade's
feed about half of them, so volume differs minute by minute and a price is a cent off here
and there. On the days that have both, the two give the same result on average, but a
strategy that reads volume enters at other moments. `alike` measures that for each
strategy, and one with under half its entries in common is marked: its row is about a near
relative of what the bot trades.

    uv run spy0dte-history                # fetch what's new, test the new days, and report
    uv run spy0dte-history --no-fetch     # only test and report
    uv run spy0dte-history --alpaca-keys  # set up the years of history from Alpaca
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import functools
import getpass
import hashlib
import json
import math
import os
import tempfile
import time as clock
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from collections.abc import Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from multiprocessing import get_context
from pathlib import Path

from spy0dte.models import ET, Bar, Quote
from spy0dte.research import Rules, Signal, recorder, rules_of
from spy0dte.scoreboard import DayScore

HISTORY_DIR = "history"
SIGNALS_DIR = Path(HISTORY_DIR) / "signals"  # each tested day's entries and how they went
STATE_FILE = Path(HISTORY_DIR) / "state.json"
SUMMARY_FILE = Path(HISTORY_DIR) / "summary.json"  # the summary as last worked out, for the app
INDEXES = ("VIX", "VIX1D", "VIX9D")
SYMBOLS = ("SPY", *INDEXES)
FIRST_FETCH = timedelta(days=400)  # asked for the first time; the feed gives what it has
FETCH_LIMIT = 360  # seconds: a fetch that hangs is given up on, and tried again the next night
ALPACA = "alpaca"  # its folder inside the history: fetchable again, so not in the safe copy
ALPACA_URL = "https://data.alpaca.markets/v2/stocks/bars"
ALPACA_KEYS = ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY")  # in .env, under Alpaca's own names
ALPACA_FROM = date(2023, 1, 3)  # the first fetch starts here: SPY options have expired daily since
ALPACA_LATEST = timedelta(minutes=16)  # the free plan gives all but the latest 15 minutes
ALPACA_PAGE = 10_000  # candles a request, the most it gives
KEEP_FROM, KEEP_UNTIL = time(9, 0), time(16, 15)  # the minutes kept of each day
REPLAY_FROM = time(9, 20)  # the bot starts then: its indicators see those candles too
OPEN, CLOSE = time(9, 30), time(16, 0)
FULL_DAY = 385  # of a session's 390 minutes: a day counted in the daily history
EARLY_CLOSE = time(13, 0)  # on the few half days a year (`early_close`)
HALF_DAY = 205  # of the 210 minutes of a day that closes at 1 PM: counted there too
FLAT_BY = time(15, 45)  # the bot is out of every trade by then: later minutes don't matter
NEEDED = 370  # of the 375 minutes from the open to then: with fewer, a day isn't tested
METHOD = 4  # raise when the test's method changes, so the saved days are tested again
# A round trip's spread and fees, measured on the bot's own trades (costs.py): about a cent
# of spread ($1 a contract) and $1.24 of fees.
COST = 2.24
ASSUMED_SPREAD = 0.01  # for the strategies' own cost check, in place of the option's quote
MATCH_SECONDS = 30  # entries this close, the same way, count as the same entry
MIN_FIDELITY = 0.9  # of a strategy's entries on recorded days must match, or it's left out
MIN_ENTRIES = 5  # ...judged once it has made this many there
MIN_ALIKE = 0.5  # of its entries on another source's candles must be the bot's, or it's marked
ALIKE_ENTRIES = 20  # ...judged once it has made this many on the days that have both
# Strategies in these modules read more than candles by design.
DATA_MODULES = {
    "gamma": "reads the options' open interest",
    "option_activity": "reads the options' volume and prices",
    "cross_market": "reads other markets",
    "order_flow": "reads SPY's order flow",
    "shocks": "reads the headlines",
}
OTHER_VOTES = {"breadth": "reads other markets", "flow": "reads SPY's order flow"}


# --- the saved minutes ---


def _file(data_dir: Path, symbol: str, day: date, source: str = "") -> Path:
    return data_dir / HISTORY_DIR / source / symbol / f"{day}.csv"


def load_minutes(data_dir: Path, symbol: str, day: date, source: str = "") -> list[Bar]:
    """A day's saved minutes from one source: tastytrade's feed, or `ALPACA`."""
    from spy0dte.backtest import load_bars_csv

    path = _file(data_dir, symbol, day, source)
    return list(load_bars_csv(path, symbol)) if path.exists() else []


def save_minutes(data_dir: Path, symbol: str, bars: Iterable[Bar], source: str = "") -> list[date]:
    """Merge minute candles into a source's saved days (a minute fetched again replaces the
    saved one). Returns the days touched."""
    by_day: dict[date, dict[datetime, Bar]] = defaultdict(dict)
    for b in bars:
        local = b.start.astimezone(ET)
        if local.weekday() < 5 and KEEP_FROM <= local.time() < KEEP_UNTIL:
            by_day[local.date()][b.start] = b
    for day, new in by_day.items():
        merged = {b.start: b for b in load_minutes(data_dir, symbol, day, source)} | new
        path = _file(data_dir, symbol, day, source)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, scratch = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["start", "end", "open", "high", "low", "close", "volume"])
            for b in sorted(merged.values(), key=lambda b: b.start):
                start, end = b.start.astimezone(UTC), b.end.astimezone(UTC)
                writer.writerow(
                    [start.isoformat(), end.isoformat(), b.open, b.high, b.low, b.close, b.volume]
                )
        os.replace(scratch, path)
    return sorted(by_day)


def saved_days(data_dir: Path, symbol: str = "SPY", source: str = "") -> list[date]:
    folder = data_dir / HISTORY_DIR / source / symbol
    return sorted(date.fromisoformat(p.stem) for p in folder.glob("*.csv") if _is_day(p.stem))


def history_days(data_dir: Path) -> list[date]:
    """Every day with SPY minutes saved, from either source."""
    return sorted({*saved_days(data_dir), *saved_days(data_dir, source=ALPACA)})


def session(bars: list[Bar]) -> list[Bar]:
    return [b for b in bars if OPEN <= b.start.astimezone(ET).time() < CLOSE]


def early_close(day: date) -> bool:
    """Whether the market closes at 1 PM on `day`, by the exchange's standing rule: July 3
    (when July 4 is a weekday), the day after Thanksgiving, and Christmas Eve. The live bot
    learns each day's hours from tastytrade; a history of candles has only this (a source
    with trades outside regular hours has candles all afternoon on those days too)."""
    if day.weekday() >= 5:
        return False
    if (day.month, day.day) == (12, 24):
        return True
    if (day.month, day.day) == (7, 3):
        return day.weekday() <= 3  # on a Friday it's the holiday itself, observed
    return day.month == 11 and day.weekday() == 4 and 23 <= day.day <= 29


def usable(bars: list[Bar]) -> bool:
    """Whether a day's SPY minutes cover the hours the bot trades (a half day, or a day
    with a long gap, is left out of the test)."""
    covered = sum(OPEN <= b.start.astimezone(ET).time() < FLAT_BY for b in bars)
    return covered >= NEEDED and not early_close(bars[0].start.astimezone(ET).date())


def own_minutes(data_dir: Path, day: date) -> list[Bar]:
    """SPY's minute candles on a day the bot recorded, from its own 5-second bars, each minute
    those bars fall in (the last too: the recording's final 5-second bar isn't always saved, and
    a candle builder waiting for it never finished 3:59, found 2026-11-30)."""
    from spy0dte.backtest import load_bars_csv

    path = data_dir / "bars" / f"{day}.csv"
    if not path.exists():
        return []
    minute = timedelta(minutes=1)
    grouped: dict[datetime, Bar] = {}
    for b in load_bars_csv(path):
        start = b.start - timedelta(seconds=b.start.second, microseconds=b.start.microsecond)
        c = grouped.get(start)
        grouped[start] = (
            Bar(b.symbol, start, start + minute, b.open, b.high, b.low, b.close, b.volume)
            if c is None
            else Bar(c.symbol, start, c.end, c.open, max(c.high, b.high), min(c.low, b.low),
                     b.close, c.volume + b.volume)
        )  # fmt: skip
    return [grouped[k] for k in sorted(grouped)]


def own_levels(data_dir: Path, day: date) -> dict[str, list[Bar]]:
    """The VIX family's level at the end of each minute on a recorded day, from the bot's
    own quotes, shaped like minute candles."""
    path = data_dir / "quotes" / f"{day}.csv"
    levels: dict[str, dict[datetime, float]] = {s: {} for s in INDEXES}
    if not path.exists():
        return {s: [] for s in INDEXES}
    with open(path, newline="") as f:
        reader = csv.reader(f)
        next(reader, None)
        for row in reader:
            if len(row) == 4 and row[1] in levels:
                ts = datetime.fromisoformat(row[0])
                levels[row[1]][ts.replace(second=0, microsecond=0)] = float(row[2])
    minute = timedelta(minutes=1)
    return {
        s: [Bar(s, t, t + minute, v, v, v, v, 0.0) for t, v in sorted(found.items())]
        for s, found in levels.items()
    }


def spy_minutes(data_dir: Path, day: date) -> tuple[str, list[Bar]]:
    """SPY's minutes on a day and where they're from: the first source that covers the
    hours the bot trades, of Alpaca's (the long history, once it's set up), tastytrade's
    feed, and the bot's own recording. If none does, the one with the most."""
    sources = (
        ("alpaca", lambda: load_minutes(data_dir, "SPY", day, ALPACA)),
        ("tastytrade", lambda: load_minutes(data_dir, "SPY", day)),
        ("recording", lambda: own_minutes(data_dir, day)),
    )
    best: tuple[str, list[Bar]] = ("none", [])
    for name, load in sources:
        bars = load()
        if usable(bars):
            return name, bars
        if len(session(bars)) > len(session(best[1])):
            best = (name, bars)
    return best


def levels_of(data_dir: Path, day: date) -> dict[str, list[Bar]]:
    """The VIX family's minutes on a day: the saved history, or for what it lacks on a
    recorded day, the bot's own quotes."""
    indexes = {s: load_minutes(data_dir, s, day) for s in INDEXES}
    if not all(indexes.values()) and (data_dir / "quotes" / f"{day}.csv").exists():
        levels = own_levels(data_dir, day)
        indexes = {s: indexes[s] or levels[s] for s in INDEXES}
    return indexes


def minutes_of(data_dir: Path, day: date) -> tuple[list[Bar], dict[str, list[Bar]]]:
    """A day's SPY minutes (from the best source that has them) and the VIX family's."""
    return spy_minutes(data_dir, day)[1], levels_of(data_dir, day)


QUIET_FROM = 100  # whole days the history needs before a day's move is set against them


def day_range(bars: list[Bar]) -> float | None:
    """How far SPY went from its low to its high in the session, as a share of its open."""
    bars = session(bars)
    if not bars:
        return None
    return (max(b.high for b in bars) - min(b.low for b in bars)) / bars[0].open


def how_quiet(data_dir: Path, day: date) -> tuple[float, float, date] | None:
    """SPY's move on `day` (`day_range`), the share of the history's whole days before it
    that moved more, and the first of those days; None unless `day` is whole and
    `QUIET_FROM` days come before it. It only describes: the strategies that buy options need
    SPY to move (on 2026-10-29, the 76 with exits chosen from the minute history had made
    money together on 3 in 100 of the quietest fifth of days since 2023, either way)."""
    moved = day_range(bars) if usable(bars := spy_minutes(data_dir, day)[1]) else None
    if moved is None:
        return None
    before = []
    for earlier in history_days(data_dir):
        if earlier < day and usable(bars := spy_minutes(data_dir, earlier)[1]):
            before.append((earlier, day_range(bars)))
    if len(before) < QUIET_FROM:
        return None
    return moved, sum(r > moved for _, r in before) / len(before), before[0][0]


def _stamps(data_dir: Path, day: date) -> list:
    """What a day's test was made from: each file it could read, as [changed at, size] (or
    None). When any changes (a fuller fetch, another source, a gap filled), it's redone."""
    files = [_file(data_dir, "SPY", day, ALPACA), data_dir / "bars" / f"{day}.csv",
             *(_file(data_dir, symbol, day) for symbol in SYMBOLS)]  # fmt: skip
    return [[f.stat().st_mtime_ns, f.stat().st_size] if f.exists() else None for f in files]


def testable_days(data_dir: Path) -> list[date]:
    """Every day there are minutes for, from the history or the bot's own recording."""
    recorded = [date.fromisoformat(p.stem) for p in (data_dir / "bars").glob("*.csv")
                if _is_day(p.stem)]  # fmt: skip
    return sorted({*history_days(data_dir), *recorded})


def _is_day(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


# --- fetching ---


async def fetch(
    symbols: tuple[str, ...],
    since: datetime,
    extended: bool = False,
    quiet: float = 6.0,
    limit: float = 240.0,
) -> dict[str, list[Bar]]:
    """Minute candles since `since` from tastytrade, for as far back as its feed gives them:
    8,000 candles a symbol (`extended`: SPY's candles outside regular hours too, which
    then reach back 9 days instead of 21; entries replay the same without them).
    History arrives in bursts, then the minute being made keeps updating: it's over after
    `quiet` seconds without a minute not seen before (or `limit` in all)."""
    import logging

    from tastytrade import DXLinkStreamer, Session
    from tastytrade.dxfeed import Candle

    from spy0dte.recorder import candle_symbol, load_env

    load_env()
    logging.getLogger("tastytrade").setLevel(logging.WARNING)  # it logs every message
    found: dict[str, dict[datetime, Bar]] = {s: {} for s in symbols}
    heard = clock.monotonic()
    async with Session() as session_, DXLinkStreamer(session_) as streamer:
        stocks = [s for s in symbols if s not in INDEXES]
        if stocks:
            await streamer.subscribe_candle(
                stocks, "1m", start_time=since, extended_trading_hours=extended
            )
        if indexes := [s for s in symbols if s in INDEXES]:
            await streamer.subscribe_candle(indexes, "1m", start_time=since)

        async def listen() -> None:
            nonlocal heard
            async for c in streamer.listen(Candle):
                if not c.open or not c.close:
                    continue
                symbol, _ = candle_symbol(c.event_symbol)
                if symbol in found and (bar := candle_bar(symbol, c)) is not None:
                    if bar.start not in found[symbol]:
                        heard = clock.monotonic()
                    found[symbol][bar.start] = bar

        began = heard = clock.monotonic()  # connecting doesn't count as quiet
        task = asyncio.create_task(listen())
        while clock.monotonic() - heard < quiet and clock.monotonic() - began < limit:
            await asyncio.sleep(0.5)
        task.cancel()
    return {s: sorted(bars.values(), key=lambda b: b.start) for s, bars in found.items()}


def candle_bar(symbol: str, c) -> Bar | None:
    """A feed candle as a minute bar; None if its prices aren't numbers."""
    start = datetime.fromtimestamp(c.time / 1000, UTC)
    try:
        prices = [float(c.open), float(c.high), float(c.low), float(c.close)]
        volume = float(c.volume) if c.volume is not None else 0.0
    except (TypeError, ValueError):
        return None
    if any(math.isnan(p) or p <= 0 for p in prices):
        return None
    return Bar(symbol, start, start + timedelta(minutes=1), *prices,
               0.0 if math.isnan(volume) else volume)  # fmt: skip


def load_state(data_dir: Path) -> dict:
    path = data_dir / STATE_FILE
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _save_state(data_dir: Path, state: dict) -> None:
    path = data_dir / STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1))


def update(data_dir: Path, now: datetime | None = None, log=print) -> dict:
    """Fetch the minutes not saved yet from each source and save them. A source that can't
    be reached is said so and left for the next night, which catches up."""
    now = now or datetime.now(UTC)
    for name, fetch_from in (("tastytrade", _update_feed), ("Alpaca", _update_alpaca)):
        try:
            fetch_from(data_dir, now, log)
        except Exception as e:  # noqa: BLE001 - the other source, and the test, go on
            log(f"Couldn't fetch minute candles from {name} ({type(e).__name__}: {e}).")
    days = history_days(data_dir)
    state = load_state(data_dir) | {
        "updated_at": now.astimezone(UTC).isoformat(),
        "days": len(days),
        "first": str(days[0]) if days else None,
        "last": str(days[-1]) if days else None,
    }
    _save_state(data_dir, state)
    return state


def _update_feed(data_dir: Path, now: datetime, log) -> None:
    """From tastytrade: the first time, as far back as its feed gives; then from the last
    saved day on (which may have been fetched before it was over)."""
    days = saved_days(data_dir)
    since = datetime.combine(days[-1], time(0), tzinfo=ET) if days else now - FIRST_FETCH
    found = asyncio.run(asyncio.wait_for(fetch(SYMBOLS, since), FETCH_LIMIT))
    touched = {s: save_minutes(data_dir, s, bars) for s, bars in found.items()}
    days = saved_days(data_dir)
    _save_state(
        data_dir,
        load_state(data_dir) | {"symbols": {s: len(saved_days(data_dir, s)) for s in SYMBOLS}},
    )
    got = ", ".join(f"{s} {len(touched[s])}" for s in SYMBOLS)
    span = f"{days[0]} to {days[-1]}" if days else "none"
    log(f"Minute candles from tastytrade: fetched days ({got}); saved: {len(days)}, {span}.")


# --- Alpaca: years of SPY's minutes ---


class AlpacaError(Exception):
    """Alpaca answered with an error: its HTTP status and what it said."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"{status}: {message}" if status else message)
        self.status = status


def alpaca_keys() -> tuple[str, str] | None:
    """The Alpaca key ID and secret from the bot's `.env`, or None if they aren't there."""
    from spy0dte.recorder import load_env

    load_env()
    key, secret = (os.environ.get(name, "").strip() for name in ALPACA_KEYS)
    return (key, secret) if key and secret else None


def _alpaca_get(url: str, keys: tuple[str, str]) -> dict:
    headers = {"APCA-API-KEY-ID": keys[0], "APCA-API-SECRET-KEY": keys[1],
               "Accept": "application/json"}  # fmt: skip
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        try:
            message = json.loads(body).get("message", body)
        except (ValueError, AttributeError):
            message = body
        raise AlpacaError(e.code, message or e.reason) from None


def alpaca_bar(symbol: str, row: dict, length: timedelta = timedelta(minutes=1)) -> Bar | None:
    """One of Alpaca's candles ("t" is its start; `length` long) as a bar; None if it's
    malformed."""
    try:
        start = datetime.fromisoformat(row["t"].replace("Z", "+00:00"))
        prices = [float(row[k]) for k in ("o", "h", "l", "c")]
        volume = float(row.get("v") or 0)
    except (KeyError, TypeError, ValueError):
        return None
    if any(math.isnan(x) or x <= 0 for x in prices):
        return None
    return Bar(symbol, start, start + length, *prices, volume)


def alpaca_pages(
    symbol: str,
    start: datetime,
    end: datetime,
    keys: tuple[str, str],
    get=_alpaca_get,
    wait=clock.sleep,
    limit: int = ALPACA_PAGE,
    minutes: int = 1,
    adjustment: str = "raw",
) -> Iterator[list[Bar]]:
    """A symbol's candles (each `minutes` long) from `start` to `end` from Alpaca, oldest
    first, a page (up to 10,000 candles) at a time: every exchange's trades ("sip"), prices
    as traded (or, with `adjustment` "split", adjusted for splits since)."""

    def stamp(t: datetime) -> str:
        return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    length = timedelta(minutes=minutes)
    query = {"symbols": symbol, "timeframe": f"{minutes}Min", "start": stamp(start),
             "end": stamp(end), "limit": limit, "adjustment": adjustment, "feed": "sip",
             "sort": "asc"}  # fmt: skip
    while True:
        url = f"{ALPACA_URL}?{urllib.parse.urlencode(query)}"
        for tries in range(5):
            try:
                data = get(url, keys)
                break
            except AlpacaError as e:
                if e.status != 429 or tries == 4:
                    raise
                wait(20)  # too many requests (200 a minute on the free plan): pause, go on
        rows = (data.get("bars") or {}).get(symbol) or []
        yield [bar for row in rows if (bar := alpaca_bar(symbol, row, length)) is not None]
        token = data.get("next_page_token")
        if not token:
            return
        query["page_token"] = token


def _update_alpaca(data_dir: Path, now: datetime, log) -> None:
    """From Alpaca, if its keys are set up: SPY's minutes from 2023 the first time, then
    from the last day fetched on. Progress is noted after every page, so a fetch that's cut
    off carries on from there the next time."""
    keys = alpaca_keys()
    if keys is None:
        return
    done = load_state(data_dir).get("alpaca", {})
    first = date.fromisoformat(done["through"]) if done.get("through") else ALPACA_FROM
    start, end = datetime.combine(first, time(0), tzinfo=ET), now - ALPACA_LATEST
    if start >= end:
        return
    _check_alignment(data_dir, keys, now)
    touched: set[date] = set()
    for bars in alpaca_pages("SPY", start, end, keys):
        if not bars:
            continue
        touched |= set(save_minutes(data_dir, "SPY", bars, ALPACA))
        through = bars[-1].start.astimezone(ET).date()
        _save_state(data_dir, load_state(data_dir) | {"alpaca": {"through": str(through)}})
    days = saved_days(data_dir, source=ALPACA)
    span = f"{days[0]} to {days[-1]}" if days else "none"
    log(f"Minute candles from Alpaca: fetched {len(touched)} days; saved: {len(days)}, {span}.")


def lined_up(mine: list[Bar], theirs: list[Bar]) -> bool | None:
    """Whether two sources' minute candles of the same day are stamped alike: their closes
    agree better minute for minute than when one is shifted a minute either way. None when
    they share too few minutes to tell."""
    ours = {b.start: b.close for b in mine}
    pairs = sorted((b.start, b.close) for b in theirs if b.start in ours)
    if len(pairs) < 100:
        return None

    def apart(shift: int) -> float:
        found = [
            abs(ours[t] - pairs[i + shift][1])
            for i, (t, _) in enumerate(pairs)
            if 0 <= i + shift < len(pairs)
        ]
        return sum(found) / len(found)

    return apart(0) < min(apart(1), apart(-1))


def _check_alignment(data_dir: Path, keys: tuple[str, str], now: datetime) -> None:
    """Before taking years of Alpaca's candles: its minutes of a day tastytrade's feed also
    gave must be stamped alike. A minute's shift would show the strategies each candle a
    minute early, and make every entry look better than it could have been."""
    today = now.astimezone(ET).date()
    for day in reversed([d for d in saved_days(data_dir) if d < today]):
        mine = session(load_minutes(data_dir, "SPY", day))
        if len(mine) < FULL_DAY:
            continue
        start, end = (datetime.combine(day, t, tzinfo=ET) for t in (OPEN, CLOSE))
        theirs = [b for page in alpaca_pages("SPY", start, end, keys) for b in page]
        alike = lined_up(mine, theirs)
        if alike is False:
            raise AlpacaError(0, f"its candles of {day} don't line up with tastytrade's: not used")
        if alike:
            return


def save_keys(env_file: Path, values: dict[str, str]) -> None:
    """Put NAME=value lines in the bot's `.env`, replacing those names' lines and leaving
    every other line as it is. Only the Mac's owner can read the file."""
    lines = env_file.read_text().splitlines() if env_file.exists() else []
    kept = [line for line in lines if line.split("=", 1)[0].strip() not in values]
    fd, scratch = tempfile.mkstemp(dir=env_file.parent, prefix=".env-")
    with os.fdopen(fd, "w") as f:
        f.write("\n".join([*kept, *(f"{name}={value}" for name, value in values.items())]) + "\n")
    os.chmod(scratch, 0o600)
    os.replace(scratch, env_file)


def setup_alpaca(env_file: Path = Path(".env"), ask=input, ask_hidden=getpass.getpass,
                 get=_alpaca_get, log=print, now: datetime | None = None) -> bool:  # fmt: skip
    """Ask for the Alpaca keys, try them on a few of last week's candles, and save them in
    the bot's `.env` only if they work. They're never shown or logged."""
    log("Paste each key from Alpaca's page and press Return.")
    try:
        key = ask("API key ID: ").strip()
        secret = ask_hidden("Secret key (it stays hidden as you paste it): ").strip()
    except (EOFError, KeyboardInterrupt):
        key = secret = ""
    if not key or not secret:
        log("Nothing was saved: both the key ID and the secret are needed.")
        return False
    now = now or datetime.now(UTC)
    try:
        pages = alpaca_pages("SPY", now - timedelta(days=7), now - timedelta(days=1),
                             (key, secret), get=get, limit=5)  # fmt: skip
        bars = next(pages, [])
    except AlpacaError as e:
        why = "it didn't accept those keys" if e.status in (401, 403) else f"it said: {e}"
        log(f"Nothing was saved: Alpaca was reached, but {why}. Check them and try again.")
        return False
    except OSError as e:
        log(f"Nothing was saved: Alpaca couldn't be reached ({e}). Try again in a minute.")
        return False
    if not bars:
        log("Nothing was saved: Alpaca took the keys but sent no candles. Try again later.")
        return False
    save_keys(env_file, dict(zip(ALPACA_KEYS, (key, secret), strict=True)))
    log(
        f"The keys work (SPY was {bars[-1].close:.2f} at the last candle it sent) and are "
        f"saved in {env_file}.\nTonight's run fetches SPY's minute candles since "
        f"{ALPACA_FROM:%B %Y} and tests every entry on them; or run it now with:\n"
        "    uv run spy0dte-history"
    )
    return True


# --- which strategies it can replay ---


def left_out(name: str) -> str | None:
    """Why a strategy's entries can't be replayed from candles, or None if they can."""
    from spy0dte.strategies import STRATEGIES

    strategy = STRATEGIES[name]()
    s = strategy.s
    if s.style == "spread":
        return "sells spreads: its result isn't SPY's move"
    if getattr(strategy, "needs_option_quotes", False):
        return "prices options itself"
    module = type(strategy).__module__.rsplit(".", 1)[-1]
    if module in DATA_MODULES:
        return DATA_MODULES[module]
    if getattr(s, "mood_filter", 0) or type(strategy).__name__ == "NewsMood":
        return "reads the headlines"
    if getattr(s, "breadth_filter", False):
        return "reads other markets"
    for vote in getattr(s, "indicators", ()):
        if vote in OTHER_VOTES:
            return OTHER_VOTES[vote]
    return None


def reads_vix(name: str) -> bool:
    """Whether a strategy needs the VIX family's levels during the day."""
    from spy0dte.strategies import STRATEGIES

    s = STRATEGIES[name]().s
    return bool(
        getattr(s, "vix_filter", 0)
        or getattr(s, "vix_term_range", None)
        or "vix" in getattr(s, "indicators", ())
    )


def testable(data_dir: Path | None = None) -> list[str]:
    """The strategies to test: those that decide from candles alone and, on the recorded
    days, enter the same from candles as from the full recording."""
    from spy0dte.strategies import STRATEGIES

    drifted = set(load_state(data_dir).get("drifted", {})) if data_dir else set()
    return [n for n in STRATEGIES if left_out(n) is None and n not in drifted]


# --- one day's replay ---


def day_events(spy: list[Bar], indexes: dict[str, list[Bar]]) -> list[Quote | Bar]:
    """A day as the bot would have received it: SPY's minute candles from 9:20, each a few
    seconds after it ends as live, with SPY's price and the indexes' levels as a quote at
    each minute's end."""
    from spy0dte.recorder import LIVE_BAR_DELAY

    events: list[Quote | Bar] = []
    for b in spy:
        if REPLAY_FROM <= b.start.astimezone(ET).time() < CLOSE:
            events.append(replace(b, available=b.end + LIVE_BAR_DELAY))
            events.append(Quote("SPY", b.end, b.close, b.close))
    for symbol, bars in indexes.items():
        events += [Quote(symbol, b.end, b.close, b.close) for b in bars
                   if b.start.astimezone(ET).time() < CLOSE]  # fmt: skip
    events.sort(key=lambda e: e.ts)
    return events


@functools.lru_cache(maxsize=2)
def _daily(data_dir: Path):
    """SPY's past days for the strategies that look back: the saved daily history, and the
    days and half hours built from the saved minutes."""
    from spy0dte.market import DailyBar, DailyHistory, load_daily, load_half_hours, minutes_from

    days = {b.day: b for b in load_daily(data_dir)}
    halves = {b.start: b for b in load_half_hours(data_dir)}
    half = timedelta(minutes=30)
    for day in history_days(data_dir):
        minutes = session(spy_minutes(data_dir, day)[1])
        if early_close(day):  # a half day: its session ends at 1 PM, whatever trades after
            minutes = [b for b in minutes if b.start.astimezone(ET).time() < EARLY_CLOSE]
        whole = len(minutes) >= (HALF_DAY if early_close(day) else FULL_DAY)
        if not whole or minutes[0].start.astimezone(ET).time() != OPEN:
            continue
        days.setdefault(day, DailyBar(
            day, minutes[0].open, max(b.high for b in minutes), min(b.low for b in minutes),
            minutes[-1].close, sum(b.volume for b in minutes),
        ))  # fmt: skip
        groups: dict[datetime, list[Bar]] = defaultdict(list)
        for b in minutes:
            local = b.start.astimezone(ET)
            groups[local.replace(minute=local.minute // 30 * 30)].append(b)
        for start, group in groups.items():
            halves.setdefault(start, Bar(
                "SPY", start, start + half, group[0].open, max(b.high for b in group),
                min(b.low for b in group), group[-1].close, sum(b.volume for b in group),
            ))  # fmt: skip
    found = DailyHistory(list(days.values()), list(halves.values()))
    found.set_minutes(minutes_from(data_dir))
    return found


def collect(
    data_dir: Path, events: list[Quote | Bar], names: list[str], also=None
) -> dict[str, list[Signal]]:
    """Every entry each strategy would make over the events, without trading. `also` is
    told of each as it's noted (`research.recorder`)."""
    from spy0dte.backtest import FreshEachDay, run_many
    from spy0dte.news import load_events

    found: dict[str, list[Signal]] = {n: [] for n in names}
    run_many(
        events,
        [FreshEachDay(recorder(n, found, also)) for n in names],
        news=load_events(data_dir),
        daily=_daily(data_dir),
    )
    return found


@dataclass(frozen=True, slots=True)
class Followed:
    """One entry followed to its exit, in SPY's terms."""

    time: float  # when the bot would have sent the order, epoch seconds
    direction: int
    risk: float  # SPY dollars from the entry to the stop
    move: float  # SPY dollars the trade's way by the exit (negative: against it)
    minutes: float
    reason: str  # "target", "stop", "time", or "close"
    exit_time: float


def follow(signal: Signal, bars: list[Bar], rules: Rules, flatten: float) -> Followed | None:
    """Follow SPY from an entry to the strategy's own exit, by the minute. None if the bot
    wouldn't have taken it (no room to the stop, past the flatten, a target too small for
    its costs)."""
    risk = abs(signal.spot - signal.stop)
    if risk <= 0 or signal.time >= flatten:
        return None
    way = signal.direction
    target = (signal.target - signal.spot) * way
    if rules.min_reward_to_cost:
        costs = ASSUMED_SPREAD * 100 + rules.est_fees
        if target * rules.est_delta * 100 < rules.min_reward_to_cost * costs:
            return None
    stop, best = -risk, 0.0
    deadline = signal.time + rules.hold_minutes * 60

    def out(move: float, reason: str, bar: Bar) -> Followed:
        end = bar.end.timestamp()
        return Followed(signal.time, way, risk, move, (end - signal.time) / 60, reason, end)

    last = None
    for bar in bars:
        if bar.end.timestamp() <= signal.time:
            continue  # the entry's own candle, and those before it
        last = bar
        opened = (bar.open - signal.spot) * way
        worst = ((bar.low if way > 0 else bar.high) - signal.spot) * way
        top = ((bar.high if way > 0 else bar.low) - signal.spot) * way
        if worst <= stop:  # the stop first: the cautious order when a candle holds both
            return out(min(stop, opened), "stop", bar)  # a gap through it costs more
        if top >= target:
            return out(max(target, opened), "target", bar)
        best = max(best, top)
        if rules.trail_r:
            stop = max(stop, best - rules.trail_r * risk)
        end = bar.end.timestamp()
        if end >= flatten:
            return out((bar.close - signal.spot) * way, "close", bar)
        if end >= deadline - 30:  # the candle ending nearest the time limit
            return out((bar.close - signal.spot) * way, "time", bar)
    return out((last.close - signal.spot) * way, "close", last) if last else None


def take(signals: list[Signal], bars: list[Bar], rules: Rules, flatten: float) -> list[Followed]:
    """The entries the bot would have taken, one at a time: while in a trade and its
    cooldown it misses the ones that come, and it stops at its daily limit."""
    return chosen([follow(s, bars, rules, flatten) for s in signals], rules)


def chosen(outcomes: list[Followed | None], rules: Rules) -> list[Followed]:
    """As `take`, of entries already followed each on its own (None for one the bot
    wouldn't have taken)."""
    taken: list[Followed] = []
    free_at = -math.inf
    for followed in sorted((f for f in outcomes if f is not None), key=lambda f: f.time):
        if followed.time < free_at:
            continue
        taken.append(followed)
        free_at = followed.exit_time + rules.cooldown_minutes * 60
        if len(taken) >= rules.max_trades:
            break
    return taken


def test_day(data_dir: Path, day: date, names: list[str]) -> dict | None:
    """Each strategy's entries on `day` and how SPY went for them; None if the day's
    minutes don't cover the session. Strategies that read the VIX family are left out of a
    day without its levels."""
    from spy0dte import edge
    from spy0dte.risk import RiskLimits
    from spy0dte.strategies import STRATEGIES

    source, spy = spy_minutes(data_dir, day)
    if not usable(spy):
        return None
    indexes = levels_of(data_dir, day)
    bars = session(spy)
    have_vix = all(len(indexes[s]) >= NEEDED // 2 for s in INDEXES)
    everyone = names
    names = [n for n in names if have_vix or not reads_vix(n)]
    note = edge.Noter(data_dir, day)  # each entry's facts, for the search for an edge
    found = collect(data_dir, day_events(spy, indexes), names, note)
    close = datetime.combine(day, CLOSE, tzinfo=ET)
    flatten = (close - RiskLimits().flatten_before_close).timestamp()
    trades = {}
    signals = {}
    for name in names:
        rules = rules_of(STRATEGIES[name]())
        outcomes = [follow(s, bars, rules, flatten) for s in found[name]]  # each on its own
        note.kept(name, outcomes)
        signals[name] = _entries(found[name])
        trades[name] = [
            [
                _stamp(t.time),
                t.direction,
                round(t.risk, 4),
                round(t.move, 4),
                round(t.minutes, 1),
                t.reason,
            ]  # fmt: skip
            for t in chosen(outcomes, rules)
        ]
    result = {"day": str(day), "source": source, "vix": have_vix, "trades": trades,
              "rows": note.table(),
              "entries": {n: _full(found[n]) for n in names}}  # fmt: skip
    # On a day that also has candles nearer the bot's, every entry from both. From the bot's
    # own recording ("own"): a source's saved candles are revised a little after the fact
    # (late trades), so only the bot's own show whether a strategy reads something candles
    # don't hold (`fidelity`). Before the recordings, from tastytrade's ("feed"): the feed
    # the bot trades on. Either shows how alike the day's source is to the bot's candles
    # (`alike`).
    recorded = own_minutes(data_dir, day)
    if usable(recorded):
        own = collect(data_dir, day_events(recorded, own_levels(data_dir, day)), everyone)
        result["signals"] = signals
        result["own"] = {n: _entries(own[n]) for n in everyone}
    elif source == ALPACA and usable(feed := load_minutes(data_dir, "SPY", day)):
        same_feed = collect(data_dir, day_events(feed, indexes), names)
        result["signals"] = signals
        result["feed"] = {n: _entries(same_feed[n]) for n in names}
    return result


def _entries(signals: list[Signal]) -> list[list]:
    return [[_stamp(s.time), s.direction] for s in signals]


def _full(signals: list[Signal]) -> list[list]:
    """Every entry whole, so other exits can follow it (reward_risk.py): [seconds, direction,
    SPY, stop, target]. Added 2026-10-25 without raising METHOD (what's tested didn't change,
    and edge.py's forecasts are keyed on it); every saved day was tested again that day."""
    return [[round(s.time, 1), s.direction, round(s.spot, 4), round(s.stop, 4), round(s.target, 4)]
            for s in signals]  # fmt: skip


def _stamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, ET).isoformat(timespec="seconds")


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-h{METHOD}"


def _signals_path(data_dir: Path, day: date) -> Path:
    return data_dir / SIGNALS_DIR / f"{day}.json"


def load_day(data_dir: Path, day: date) -> dict | None:
    """A day's saved test for the current code, or None."""
    path = _signals_path(data_dir, day)
    if not path.exists():
        return None
    saved = json.loads(path.read_text())
    return saved if saved.get("version") == version() else None


def _tested(data_dir: Path, day: date, names: list[str]) -> tuple[date, dict | None]:
    return day, test_day(data_dir, day, names)


def test(data_dir: Path, redo: bool = False, log=print) -> int:
    """Test every day with minutes that isn't tested yet for the current code and its
    current files (all of them with `redo`), several days at a time across processes.
    Returns how many were tested."""
    from spy0dte import edge
    from spy0dte.daily import in_session
    from spy0dte.scoreboard import finished, workers

    now = datetime.now(ET)
    names = testable(data_dir)
    todo = []
    for day in testable_days(data_dir):
        if not finished(day, now):
            continue
        saved = None if redo else load_day(data_dir, day)
        # Again for strategies it hasn't seen (fewer need nothing new), or new minutes
        fresh = saved is not None and set(names) <= set(saved["names"])
        if not fresh or saved.get("stamps") != _stamps(data_dir, day):
            todo.append(day)
    if not todo:
        return 0
    log(f"Testing {len(names)} strategies' entries on {len(todo)} days of minute candles...")
    stamp = version()
    done = 0

    def keep(day: date, result: dict | None) -> None:
        nonlocal done
        saved = result or {"day": str(day), "skipped": "its minutes don't cover the session"}
        edge.save_rows(data_dir, day, saved.pop("rows", None), stamp)  # the entries' table
        saved |= {"version": stamp, "names": names, "stamps": _stamps(data_dir, day)}
        path = _signals_path(data_dir, day)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(saved))
        done += result is not None

    # While the bot trades, leave it most of the Mac
    processes = min(2 if in_session(now) else workers(), len(todo))
    if processes <= 1:
        for day in todo:
            keep(*_tested(data_dir, day, names))
    else:
        with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
            n = len(todo)
            for day, result in pool.map(_tested, [data_dir] * n, todo, [names] * n):
                keep(day, result)
    return done


# --- what it adds up to ---


_tested_days: dict[tuple, dict[date, dict]] = {}


def tested_days(data_dir: Path) -> dict[date, dict]:
    """Every tested day's saved result for the current code (read again only when the
    files change: with years of days, the summary and its checks each ask)."""
    files = sorted(p for p in (data_dir / SIGNALS_DIR).glob("*.json") if _is_day(p.stem))
    key = (str(data_dir), version(), tuple((p.name, p.stat().st_mtime_ns) for p in files))
    if key not in _tested_days:
        out = {}
        for path in files:
            saved = load_day(data_dir, date.fromisoformat(path.stem))
            if saved and "trades" in saved:
                out[date.fromisoformat(path.stem)] = saved
        _tested_days.clear()
        _tested_days[key] = out
    return _tested_days[key]


def estimate(move: float, delta: float, drag: float = 0.0) -> float:
    """About what an option bought on the entry made, in dollars a contract: its delta
    times SPY's move the trade's way, less a round trip's costs, and less `drag`: what
    that overstates, as measured on the recorded days (`calibration`)."""
    return delta * 100 * move - COST - drag


def day_scores(data_dir: Path, drag: float | None = None) -> dict[date, dict[str, DayScore]]:
    """Every tested day as the scoreboard scores a recorded one: each strategy still tested,
    with its trades that day and their estimated result (less `drag`: what `calibration`
    measures, if not given). So what reads the scoreboard's days (the report card's grades,
    the picker's rule) can read years of these."""
    from spy0dte.strategies import STRATEGIES

    if drag is None:
        drag = calibration(data_dir)["drag"]
    current = set(testable(data_dir))
    deltas: dict[str, float] = {}
    table: dict[date, dict[str, DayScore]] = {}
    for day, saved in tested_days(data_dir).items():
        table[day] = {}
        for name, trades in saved["trades"].items():
            if name not in current:
                continue  # left out since, or no longer a strategy
            if name not in deltas:
                deltas[name] = rules_of(STRATEGIES[name]()).est_delta
            made = [estimate(t[3], deltas[name], drag) for t in trades]
            table[day][name] = DayScore(
                len(made), sum(m > 0 for m in made), round(sum(made), 2),
                (COST + drag) * len(made), 0.0,
            )  # fmt: skip
    return table


def summary(data_dir: Path) -> dict:
    """Each tested strategy over every tested day: its trades, how far SPY went its way,
    about what that's worth in an option after costs, and the report card's grade of that."""
    from spy0dte import report_card as rc
    from spy0dte.strategies import STRATEGIES

    days = tested_days(data_dir)
    checked = calibration(data_dir)
    drag = checked["drag"]
    table = day_scores(data_dir, drag)
    names = sorted({n for scores in table.values() for n in scores})
    moves: dict[str, list[float]] = {n: [] for n in names}
    years: dict[str, dict[int, list[float]]] = {n: defaultdict(list) for n in names}
    deltas = {n: rules_of(STRATEGIES[n]()).est_delta for n in names}
    for day, scores in table.items():
        for name, score in scores.items():
            moves[name] += [t[3] for t in days[day]["trades"][name]]
            years[name][day.year].append(score.pnl)
    grades = rc.grades(table, names)
    same = {n: c for n, c in alike(data_dir).items() if n in deltas}
    rows = []
    for name, g in grades.items():
        ms = moves[name]
        c = same.get(name)
        share = c["share"] if c and max(c["candles"], c["bot"]) >= ALIKE_ENTRIES else None
        rows.append(
            {
                "name": name,
                "days": g.days,
                "active_days": g.active_days,
                "trades": g.trades,
                "right": sum(m > 0 for m in ms) / len(ms) if ms else None,
                "move": sum(ms) / len(ms) if ms else None,  # SPY dollars a trade, its way
                "needs": (COST + drag) / (deltas[name] * 100),  # ...and what it needs
                "per_trade": g.pnl / g.trades if g.trades else None,
                "per_day": g.per_day,
                "low": g.low,
                "high": g.high,
                "verdict": g.verdict,
                # Its average day in each year: an edge that's real shows in most of them
                "years": {
                    str(y): round(sum(v) / len(v), 2) for y, v in sorted(years[name].items())
                },
                "alike": share,  # of its entries on these candles, the share that are the bot's
                "relative": share is not None and share < MIN_ALIKE,
            }
        )
    rows.sort(key=lambda r: (rc.ORDER[r["verdict"]], -(r["per_day"] or 0)))
    most = sum(max(c["candles"], c["bot"]) for c in same.values())
    return {
        "days": [str(d) for d in days],
        "first": str(min(days)) if days else None,
        "last": str(max(days)) if days else None,
        "strategies": rows,
        "counts": {v: sum(r["verdict"] == v for r in rows) for v in rc.ORDER},
        "cost": COST,
        "drag": drag,
        "calibration": checked,
        "alike": {
            "days": max((c["days"] for c in same.values()), default=0),
            "share": sum(c["matched"] for c in same.values()) / most if most else None,
            "relatives": sum(r["relative"] for r in rows),
        },
    }


def made_from(data_dir: Path, *more: str) -> str:
    """A fingerprint of all the summary is worked out from: the tested days, the exit lab's
    days and the quality checks it's set against, the strategies left out since, the
    strategies there are, and the code that works it out (with `more`: the files of other
    code, for what else is worked out from the same days)."""
    from spy0dte import quality, report_card, research
    from spy0dte.strategies import STRATEGIES

    digest = hashlib.sha256(version().encode())
    folders = ((SIGNALS_DIR, "*.json"), (research.RESEARCH_DIR, "*.npz"),
               (quality.QUALITY_DIR, "*.json"))  # fmt: skip
    for folder, pattern in folders:
        for f in sorted((data_dir / folder).glob(pattern)):
            digest.update(f"{folder}/{f.name}:{f.stat().st_mtime_ns}:{f.stat().st_size}".encode())
    drifted = load_state(data_dir).get("drifted", {})
    digest.update(json.dumps([sorted(drifted), sorted(STRATEGIES)]).encode())
    for module in (__file__, report_card.__file__, research.__file__, *more):
        digest.update(Path(module).read_bytes())
    return digest.hexdigest()[:16]


def keep(path: Path, stamp: str, content: dict) -> None:
    """Save something worked out from the tested days, stamped with what it's made from."""
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps({"made_from": stamp, "content": content}))
    os.replace(scratch, path)


def kept(path: Path, stamp: str) -> dict | None:
    """What `keep` saved there, if it was made from what there is now."""
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return saved.get("content") if saved.get("made_from") == stamp else None


def save_summary(data_dir: Path) -> dict:
    """Work the summary out and keep it: over years of days that takes seconds, and the app
    shows it on every start. Returns it."""
    s = summary(data_dir)
    keep(data_dir / SUMMARY_FILE, made_from(data_dir), s)
    return s


def load_summary(data_dir: Path) -> dict | None:
    """The kept summary, if it's of the days, the checks and the code there are now."""
    return kept(data_dir / SUMMARY_FILE, made_from(data_dir))


# --- checks against the recorded days ---


def _matched(mine: list[tuple[float, int]], theirs: list[tuple[float, int]]) -> int:
    """How many entries appear in both lists: the same way, within MATCH_SECONDS."""
    left = sorted(theirs)
    matched = 0
    for t, way in sorted(mine):
        for i, (other, other_way) in enumerate(left):
            if other_way == way and abs(other - t) <= MATCH_SECONDS:
                del left[i]
                matched += 1
                break
    return matched


def _times(entries: list[list]) -> list[tuple[float, int]]:
    """Saved entries ([time, direction] each) as `_matched` takes them."""
    return [(datetime.fromisoformat(t).timestamp(), way) for t, way in entries]


def _recorded_well(data_dir: Path, day: date) -> bool:
    """Whether the bot's recording of a day is whole enough to check against (quality.py)."""
    from spy0dte import quality

    checked = quality.load(data_dir, day)
    return checked is None or checked.get("grade") != "poor"


def fidelity(data_dir: Path) -> dict[str, dict]:
    """On the recorded days, each strategy's entries replayed from the bot's own candles
    alone against its entries in the exit lab's replay of the full recording: {"candles",
    "recording", "matched", "days", "share"}."""
    from spy0dte.research import load_entries

    counts: dict[str, dict] = {}
    for day, saved in tested_days(data_dir).items():
        entries = load_entries(data_dir, day) if _recorded_well(data_dir, day) else None
        if entries is None or "own" not in saved:
            continue
        for name, signals in saved["own"].items():
            if name not in entries:
                continue
            mine = _times(signals)
            theirs = [(s.time, s.direction) for s, _ in entries[name]]
            c = counts.setdefault(name, {"candles": 0, "recording": 0, "matched": 0, "days": 0})
            c["candles"] += len(mine)
            c["recording"] += len(theirs)
            c["matched"] += _matched(mine, theirs)
            c["days"] += 1
    for c in counts.values():
        most = max(c["candles"], c["recording"])
        c["share"] = c["matched"] / most if most else 1.0
    return counts


def note_drift(data_dir: Path, log=print) -> dict[str, str]:
    """Leave out, from now on, any strategy whose entries from candles don't match its
    entries from the full recording (it reads something candles don't hold). Returns those
    newly left out."""
    state = load_state(data_dir)
    drifted = dict(state.get("drifted", {}))
    new = {}
    for name, c in fidelity(data_dir).items():
        most = max(c["candles"], c["recording"])
        if name not in drifted and most >= MIN_ENTRIES and c["share"] < MIN_FIDELITY:
            new[name] = f"{c['matched']} of its {most} entries on {c['days']} recorded days matched"
    if new:
        _save_state(data_dir, state | {"drifted": drifted | new})
        for name, why in new.items():
            log(f"Left out of the history test from now on: {name} ({why}).")
    return new


def alike(data_dir: Path) -> dict[str, dict]:
    """How alike each strategy's entries are on the candles its days were tested on and on
    the bot's: on the days that have both (the recorded days; before them, the days
    tastytrade's feed still had), its entries from each and how many are the same:
    {"candles", "bot", "matched", "days", "share"}. Another source's candles are near the
    bot's, not the same, so a strategy can enter at other moments on them; one that mostly
    does is tested as a near relative of what the bot trades (`MIN_ALIKE`)."""
    counts: dict[str, dict] = {}
    for saved in tested_days(data_dir).values():
        bot = saved.get("own") or saved.get("feed")
        if not bot or saved["source"] == "recording":
            continue  # nothing nearer the bot's to set it against, or it is the bot's
        for name, signals in saved.get("signals", {}).items():
            if name not in bot:
                continue
            mine, theirs = _times(signals), _times(bot[name])
            c = counts.setdefault(name, {"candles": 0, "bot": 0, "matched": 0, "days": 0})
            c["candles"] += len(mine)
            c["bot"] += len(theirs)
            c["matched"] += _matched(mine, theirs)
            c["days"] += 1
    for c in counts.values():
        most = max(c["candles"], c["bot"])
        c["share"] = c["matched"] / most if most else 1.0
    return counts


def calibration(data_dir: Path) -> dict:
    """On the recorded days, the plain estimate (SPY's move times delta, less costs) beside
    the exit lab's result with the strategy's own exits, from real option quotes: each
    one's trades and dollars a trade, how closely they move together by strategy-day, and
    `drag`: how much a trade the estimate overstates (never less than nothing)."""
    from spy0dte.research import AS_IS
    from spy0dte.research import saved_days as lab_days
    from spy0dte.strategies import STRATEGIES

    lab = lab_days(data_dir)
    tested = tested_days(data_dir)
    days = [d for d in sorted(set(lab) & set(tested)) if _recorded_well(data_dir, d)]
    pairs = []
    est_trades = real_trades = 0
    for day in days:
        names, table, _ = lab[day]
        for i, name in enumerate(names):
            mine = tested[day]["trades"].get(name)
            if mine is None or name not in STRATEGIES:
                continue
            delta = rules_of(STRATEGIES[name]()).est_delta
            pairs.append((sum(estimate(t[3], delta) for t in mine), float(table[i][AS_IS][0])))
            est_trades += len(mine)
            real_trades += int(table[i][AS_IS][1])
    est, real = sum(e for e, _ in pairs), sum(r for _, r in pairs)
    est_each = est / est_trades if est_trades else None
    real_each = real / real_trades if real_trades else None
    out = {
        "days": [str(d) for d in days],
        "estimate": {"trades": est_trades, "pnl": round(est, 2), "per_trade": est_each},
        "real": {"trades": real_trades, "pnl": round(real, 2), "per_trade": real_each},
        "drag": max(0.0, est_each - real_each) if est_trades and real_trades else 0.0,
        "correlation": None,
    }
    active = [(e, r) for e, r in pairs if e or r]
    if len(active) >= 3:
        me, mr = sum(e for e, _ in active) / len(active), sum(r for _, r in active) / len(active)
        cov = sum((e - me) * (r - mr) for e, r in active)
        ve, vr = sum((e - me) ** 2 for e, _ in active), sum((r - mr) ** 2 for _, r in active)
        out["correlation"] = round(cov / math.sqrt(ve * vr), 2) if ve and vr else None
    return out


# --- the command ---


def _cents(x: float | None) -> str:
    return "" if x is None else f"{x * 100:+.1f}¢"


def headline(s: dict) -> str:
    """The test in a line, for the night's log."""
    if not s["days"]:
        return "No days of minute candles tested yet."
    grades = ", ".join(f"{n} {v}" for v, n in s["counts"].items())
    return (
        f"Entries tested on {len(s['days'])} days of minute candles ({s['first']} to "
        f"{s['last']}): {grades}."
    )


def format_summary(s: dict, top: int = 15) -> str:
    if not s["days"]:
        return "No days tested yet: it needs minute candles (fetched nightly, after the close)."
    rows = s["strategies"]
    needs = f"{rows[0]['needs'] * 100:.1f}¢" if rows else "a few cents"
    lines = [
        f"{len(s['days'])} days of minute candles, {s['first']} to {s['last']}. Each entry is "
        "followed to the strategy's own exit.",
        f"An option needs SPY to go its way by about {needs} a trade: ${s['cost']:.2f} of costs"
        + (f", and ${s['drag']:.2f} for what candles can't see (below)." if s["drag"] else "."),
        "",
        f"{'Strategy':<34}{'Grade':<11}{'Days':>5}{'Trades':>7}{'Right':>7}{'SPY move':>10}"
        f"{'Est/trade':>11}{'Est/day':>10}{'Alike':>7}",
    ]
    shown = rows if len(rows) <= 2 * top else [*rows[:top], None, *rows[-top:]]
    for r in shown:
        if r is None:
            lines.append(f"  ... {len(rows) - 2 * top} more ...")
            continue
        right = f"{r['right']:.0%}" if r["right"] is not None else ""
        per_trade = f"{r['per_trade']:+.2f}" if r["per_trade"] is not None else ""
        same = "" if r["alike"] is None else f"{r['alike']:.0%}" + "*" * r["relative"]
        lines.append(
            f"{r['name']:<34}{r['verdict']:<11}{r['days']:>5}{r['trades']:>7}{right:>7}"
            f"{_cents(r['move']):>10}{per_trade:>11}{r['per_day']:>+10.2f}{same:>7}"
        )
    lines += ["", ", ".join(f"{n} {v}" for v, n in s["counts"].items())]
    hopeful = [r for r in rows if r["verdict"] in ("promising", "unclear") and r["trades"]]
    spans = sorted({y for r in hopeful for y in r["years"]})
    if len(spans) > 1:
        lines += ["", "The ones not graded losing, by year (the estimate for an average day):",
                  f"{'Strategy':<34}" + "".join(f"{y:>9}" for y in spans)]  # fmt: skip
        for r in hopeful:
            each = (f"{r['years'][y]:+.2f}" if y in r["years"] else "" for y in spans)
            lines.append(f"{r['name']:<34}" + "".join(f"{x:>9}" for x in each))
    a = s["alike"]
    if a["share"] is not None:
        marked = (
            f" Marked *: under {MIN_ALIKE:.0%} are, so that row is about a near relative of "
            "the strategy the bot trades."
            if a["relatives"]
            else ""
        )
        lines += [
            "",
            f"Alike: on the {a['days']} days that also have the bot's candles (its own "
            f"recording, or tastytrade's before it), {a['share']:.0%} of the entries made on "
            "these candles are the bot's too. Sources count volume differently (Alpaca every "
            "exchange's trades, tastytrade's feed about half of them), so strategies that "
            f"read volume differ most.{marked}",
        ]
    c = s["calibration"]
    if c["estimate"]["trades"] and c["real"]["trades"]:
        together = "" if c["correlation"] is None else f" (correlation {c['correlation']:.2f})"
        lines += [
            "",
            f"Against real option quotes, on the {len(c['days'])} recorded days: the plain "
            f"estimate is ${c['estimate']['per_trade']:+.2f} a trade over "
            f"{c['estimate']['trades']} trades; the exit lab, from the options' own prices, "
            f"${c['real']['per_trade']:+.2f} over {c['real']['trades']}{together}. So "
            f"${s['drag']:.2f} is taken off every trade's estimate above.",
        ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Test every entry on weeks of minute candles.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--no-fetch", action="store_true", help="don't fetch new minutes first")
    parser.add_argument("--redo", action="store_true", help="test every day again")
    parser.add_argument("--all", action="store_true", help="list every strategy")
    parser.add_argument(
        "--alpaca-keys",
        action="store_true",
        help="set up years of history: asks for your Alpaca keys, tries them, and saves them",
    )
    args = parser.parse_args()
    if args.alpaca_keys:
        setup_alpaca()
        return
    if not args.no_fetch:
        try:
            update(args.data)
        except Exception as e:  # noqa: BLE001 - report on what's saved all the same
            print(f"Couldn't fetch new minutes ({type(e).__name__}: {e}).")
    test(args.data, redo=args.redo)
    note_drift(args.data)
    print(format_summary(save_summary(args.data), top=10**6 if args.all else 15))


if __name__ == "__main__":
    main()
