"""Record live SPY and same-day SPY option quotes from tastytrade to CSV.

Each trading day goes to its own files: quotes in `data/quotes/YYYY-MM-DD.csv` and SPY's
5-second candles with volume in `data/bars/YYYY-MM-DD.csv`, the formats the backtest reads.
The volatility indexes (VIX, VIX1D, VIX9D) go into the quotes file too, with the bid and
ask both set to the index level, so backtests see them in time order.

It also saves, for research and machine learning:
- `data/options/YYYY-MM-DD.csv`: each recorded option's Greeks, implied volatility,
  volume, and open interest, once a minute (tastytrade's own figures),
- `data/daily/<SYMBOL>.csv`: daily history for SPY (about 3 months back, then growing)
  and for VIX and VIX1D (about 13 months), refreshed each morning, and
- `data/premarket/YYYY-MM-DD.csv`: SPY's 1-minute candles from 4:00 to 9:30 AM,
- `data/flow/YYYY-MM-DD.csv`: SPY's volume every 5 seconds, split into buying (traded
  at the ask), selling (at the bid), and neither: an estimate of order flow,
- `data/underlying/YYYY-MM-DD.csv`: SPY's option market once a minute: implied
  volatility, and the day's call and put volume and their ratio, and
- `data/context/YYYY-MM-DD.csv`: 1-minute candles for related markets (CONTEXT_SYMBOLS).
- `data/book/YYYY-MM-DD.csv`: SPY's best bid and ask with the shares waiting at each, once a
  second: the top line of the order book (`TopOfBook`; tastytrade's feed has no deeper levels).

Run it before the open and leave it running:

    uv run spy0dte-record

It signs in with the OAuth secret and refresh token in the `.env` file (see `.env.example`).
It also notes each day's open and close in `data/sessions.csv`, so backtests know about
early closes such as the day after Thanksgiving.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import csv
import logging
import math
import os
import signal
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from spy0dte.market import DailyBar, save_daily, save_half_hours
from spy0dte.models import ET, Bar, Quote
from spy0dte.swing_picks import (
    NEAR_EVERY,
    NEAR_STRIKES_EACH_SIDE,
    SWING_EVERY,
    SWING_STRIKES_EACH_SIDE,
    near_expiries,
    swing_expiries,
)

log = logging.getLogger("spy0dte.recorder")

UNDERLYING = "SPY"
# Exit codes, so whatever restarts a crashed bot (see daily.py) knows what happened.
# 0 means the trading day ended normally.
EXIT_CONFIG_ERROR = 2
EXIT_MARKET_CLOSED = 3
EXIT_ALREADY_RUNNING = 4
EXIT_STOPPED = 5  # stopped on purpose: Ctrl+C or a stop request
BAR_SECONDS = 5
# A streamed bar counts as final this long after it ends, since the feed keeps updating it.
BAR_GRACE = timedelta(seconds=5)
# Before the open, SPY's trade updates keep the time of yesterday's last regular-hours
# trade while the day's volume grows with pre-market trading: an update stamped this long
# before it arrives isn't counted as order flow (its volume is, as the day so far).
STALE_TRADE = timedelta(minutes=1)
# How late bars reach the strategy live: the grace period plus up to a second of polling.
# Backtests delay bars by the same amount so they can't act sooner than the live bot.
LIVE_BAR_DELAY = BAR_GRACE + timedelta(seconds=1)
# Volatility indexes, recorded as quotes with bid = ask = the index level. VIX1D is the
# market's expected move for today alone, the one that matters most for same-day options.
INDEXES = ("VIX", "VIX1D", "VIX9D")
# Related markets, recorded as 1-minute candles for research: tech, small caps, the Dow,
# the equal-weight S&P (breadth), long bonds, junk bonds (credit), tech and financials,
# chips, gold, and the dollar.
CONTEXT_SYMBOLS = ("QQQ", "IWM", "DIA", "RSP", "TLT", "HYG", "XLK", "XLF", "SMH", "GLD", "UUP")
# Daily history. tastytrade's daily SPY candles skip days now and then, so SPY's days are
# built from its 30-minute regular-hours candles instead, which are complete.
DAILY_INDEXES = ("VIX", "VIX1D", "VIX9D")
OPTION_SNAPSHOT_EVERY = timedelta(minutes=1)
# For research on swing trades, held for days: the options of the next weekly and two
# monthly expirations, the strikes nearest SPY, every five minutes in data/swing/. Nothing
# trades on them, and they never enter the quotes the bot trades from. Which ones is
# swing_picks.py's to say: not trading code, so changing it starts no new run.
PREMARKET_START, MARKET_OPEN = time(4, 0), time(9, 30)
# During market hours SPY quotes change many times a second. This long without one means
# the connection died quietly, e.g. while the Mac slept, so reconnect.
SILENCE_LIMIT = timedelta(seconds=90)


def occ_symbol(expiry: date, right: str, strike: float) -> str:
    """The standard option symbol, e.g. SPY260928C00650000 for the $650 call on 2026-09-28."""
    return f"{UNDERLYING}{expiry:%y%m%d}{right}{round(strike * 1000):08d}"


def pick_strikes(strikes: list[float], spot: float, count_each_side: int) -> list[float]:
    """The `count_each_side` strikes below the spot price and as many at or above it."""
    ordered = sorted(strikes)
    below = [k for k in ordered if k < spot][-count_each_side:]
    above = [k for k in ordered if k >= spot][:count_each_side]
    return below + above


# Strikes: when fewer than this many of the streamed strikes stand on one side of SPY, the
# feed streams the strikes nearest it again (from 2026-11-09: on 2026-11-05 SPY fell $31 below
# the morning's band, and every option bought after was the band's edge, far from the money).
FOLLOW_AT = 5


def strikes_to_add(listed: list[float], streamed: set[float], spot: float, count_each_side: int,
                   follow_at: int = FOLLOW_AT) -> list[float]:  # fmt: skip
    """The strikes to start streaming as SPY moves: none while `follow_at` streamed strikes
    stand on each side of it; otherwise the `count_each_side` nearest it on each side that
    aren't streamed yet (the ones streamed stay)."""
    below = sum(1 for k in streamed if k < spot)
    above = sum(1 for k in streamed if k >= spot)
    if below >= follow_at and above >= follow_at:
        return []
    return [k for k in pick_strikes(listed, spot, count_each_side) if k not in streamed]


class DailyCsv:
    """Appends rows to one CSV per New York trading day in `directory`."""

    def __init__(self, directory: Path, header: list[str]) -> None:
        self.directory = directory
        self.header = header
        self.rows_written = 0
        self._day: date | None = None
        self._file = None
        self._csv = None

    def write(self, ts: datetime, row: list) -> None:
        self._open_for(ts.astimezone(ET).date())
        assert self._csv is not None
        self._csv.writerow(row)
        self.rows_written += 1

    def flush(self) -> None:
        if self._file:
            self._file.flush()

    def close(self) -> None:
        if self._file:
            self._file.close()
            self._file = self._csv = None

    def _open_for(self, day: date) -> None:
        if day == self._day:
            return
        self.close()
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{day:%Y-%m-%d}.csv"
        is_new = not path.exists() or path.stat().st_size == 0
        self._file = open(path, "a", newline="")  # noqa: SIM115 - stays open all day
        self._csv = csv.writer(self._file)
        if is_new:
            self._csv.writerow(self.header)
        self._day = day
        log.info("writing to %s", path)


class QuoteWriter(DailyCsv):
    """Writes quotes to `directory`, skipping empty and unchanged ones."""

    def __init__(self, directory: Path) -> None:
        super().__init__(directory, ["ts", "symbol", "bid", "ask"])
        self._last: dict[str, tuple[float, float]] = {}
        self._latest_ts: datetime | None = None

    def write_quote(self, quote: Quote) -> bool:
        """Write the quote if its bid or ask changed. Returns True if it was written."""
        if math.isnan(quote.bid) or math.isnan(quote.ask):
            return False
        if self._last.get(quote.symbol) == (quote.bid, quote.ask):
            return False
        self._last[quote.symbol] = (quote.bid, quote.ask)
        # Keep the file in time order: a quote stamped before the last one written (the
        # feed sends some with the time they last changed) is written as of that one.
        ts = quote.ts if self._latest_ts is None else max(quote.ts, self._latest_ts)
        if ts.astimezone(ET).date() == quote.ts.astimezone(ET).date():
            self._latest_ts = ts
        else:
            ts = quote.ts  # never push a quote into the next day's file
        self.write(ts, [ts.isoformat(), quote.symbol, quote.bid, quote.ask])
        return True


class BarWriter(DailyCsv):
    """Writes SPY's 5-second bars to `directory`, in the format `load_bars_csv` reads."""

    def __init__(self, directory: Path) -> None:
        super().__init__(directory, ["start", "end", "open", "high", "low", "close", "volume"])
        self._latest: dict[date, datetime | None] = {}

    def write_bar(self, bar: Bar) -> bool:
        """Write the bar unless the file already has it, e.g. after a restart. True if written."""
        day = bar.start.astimezone(ET).date()
        if day not in self._latest:
            self._latest[day] = self._latest_in_file(day)
        latest = self._latest[day]
        if latest is not None and bar.start <= latest:
            return False
        self._latest[day] = bar.start
        self.write(
            bar.start,
            [
                bar.start.isoformat(),
                bar.end.isoformat(),
                bar.open,
                bar.high,
                bar.low,
                bar.close,
                bar.volume,
            ],
        )
        return True

    def _latest_in_file(self, day: date) -> datetime | None:
        path = self.directory / f"{day:%Y-%m-%d}.csv"
        if not path.exists():
            return None
        with open(path, newline="") as f:
            starts = [datetime.fromisoformat(row["start"]) for row in csv.DictReader(f)]
        return max(starts, default=None)


class OptionStats:
    """The latest Greeks, volume, and open interest for each option, saved once a minute."""

    FIELDS = ["iv", "delta", "gamma", "theta", "vega", "theo", "volume", "open_interest"]
    EVERY = OPTION_SNAPSHOT_EVERY

    def __init__(self, directory: Path) -> None:
        self.csv = DailyCsv(directory, ["ts", "symbol", *self.FIELDS])
        self.latest: dict[str, dict[str, float]] = {}
        self._last_snapshot: datetime | None = None

    def update(self, symbol: str, **values: float | None) -> None:
        numbers = {k: float(v) for k, v in values.items() if v is not None}
        known = {k: v for k, v in numbers.items() if not math.isnan(v)}
        self.latest.setdefault(symbol, {}).update(known)

    def snapshot_if_due(self, now: datetime) -> None:
        if self._last_snapshot is None:
            self._last_snapshot = now  # give the figures a minute to arrive first
        elif now - self._last_snapshot >= self.EVERY:
            self.snapshot(now)

    def snapshot(self, now: datetime) -> None:
        self._last_snapshot = now
        for symbol in sorted(self.latest):
            values = self.latest[symbol]
            self.csv.write(
                now, [now.isoformat(), symbol, *(values.get(f, "") for f in self.FIELDS)]
            )
        self.csv.flush()

    def close(self) -> None:
        self.csv.close()


class SwingStats(OptionStats):
    """Longer-dated options for research on swing trades: each one's latest quote, Greeks,
    volume, and open interest, saved every five minutes in data/swing/."""

    FIELDS = ["bid", "ask", *OptionStats.FIELDS]
    EVERY = SWING_EVERY


class NearStats(OptionStats):
    """Options 1 to 7 days from expiry, for research on day trades in them (swing_picks.py):
    each one's latest bid and ask, saved once a minute in data/near/."""

    FIELDS = ["bid", "ask"]
    EVERY = NEAR_EVERY


class UnderlyingStats(OptionStats):
    """SPY's option market as a whole, saved once a minute: implied volatility (overall,
    front month, back month) and the day's call volume, put volume, and put/call ratio."""

    FIELDS = ["iv", "front_iv", "back_iv", "call_volume", "put_volume", "put_call_ratio"]


class OrderFlow:
    """SPY's volume added up every 5 seconds, split by who was in a hurry: volume that
    traded at or above the ask (buyers), at or below the bid (sellers), or in between
    (by which side of the midpoint), the Lee & Ready (1991) rule. It's built from the
    feed's trade updates, which can bundle several trades, so it's an estimate: `trades`
    counts updates and `largest` is the biggest update. A trade arriving after its 5
    seconds were saved gets a row of its own with the same start, so readers should add
    up rows by start."""

    FIELDS = ["start", "buy_volume", "sell_volume", "other_volume", "trades", "largest"]

    def __init__(self, directory: Path, seconds: int = BAR_SECONDS) -> None:
        self.csv = DailyCsv(directory, self.FIELDS)
        self.size = timedelta(seconds=seconds)
        self._buckets: dict[datetime, list[float]] = {}
        self._day_volume: float | None = None

    def add(self, ts: datetime, size: float, side: str) -> None:
        start = ts - timedelta(seconds=ts.second % self.size.seconds, microseconds=ts.microsecond)
        row = self._buckets.setdefault(start, [0.0, 0.0, 0.0, 0, 0.0])
        size, side = float(size), (side or "").upper()
        row[0 if side == "BUY" else 1 if side == "SELL" else 2] += size
        row[3] += 1
        row[4] = max(row[4], size)

    def add_trade(
        self,
        ts: datetime,
        price: float,
        day_volume: float,
        quote: tuple[float, float] | None,
        arrived: datetime | None = None,
    ) -> None:
        """A trade update: the day's volume so far and the latest trade's price, judged
        against SPY's quote at the time. `arrived`: when it came in, if it may be stale."""
        before, self._day_volume = self._day_volume, day_volume
        if before is None or day_volume <= before:
            return  # the first update (the day so far), or a new day's count
        if arrived is not None and ts < arrived - STALE_TRADE:
            return  # e.g. pre-market volume under yesterday's last trade
        side = ""
        if quote is not None:
            bid, ask = quote
            mid = (bid + ask) / 2
            if price >= ask or (bid < price < ask and price > mid):
                side = "BUY"
            elif price <= bid or (bid < price < ask and price < mid):
                side = "SELL"
        self.add(ts, day_volume - before, side)

    def flush(self, now: datetime, final: bool = False) -> None:
        """Save the buckets that are over (all of them when `final`)."""
        done = sorted(s for s in self._buckets if final or s + self.size + BAR_GRACE <= now)
        for start in done:
            bought, sold, other, trades, largest = self._buckets.pop(start)
            self.csv.write(start, [start.isoformat(), bought, sold, other, int(trades), largest])
        if done:
            self.csv.flush()

    def close(self) -> None:
        self.csv.close()


class TopOfBook:
    """SPY's best bid and ask with the shares waiting at each, once a second: the last quote of
    each second and how many quote updates came in it (2026-11-23, the owner asked about Level
    2; tastytrade's feed gives only this top line of the order book). Sizes are as the feed
    gives them. A second's row is known from the second after it. A quote stamped earlier than
    the second being kept (the feed sends some with the time they last changed) counts in it."""

    FIELDS = ["start", "bid", "bid_size", "ask", "ask_size", "updates"]

    def __init__(self, directory: Path) -> None:
        self.csv = DailyCsv(directory, self.FIELDS)
        self._second: datetime | None = None
        self._last: list[float] | None = None
        self._updates = 0

    def update(self, ts: datetime, bid, bid_size, ask, ask_size) -> None:
        if bid is None or ask is None:
            return
        second = ts.replace(microsecond=0)
        if self._second is not None and second < self._second:
            second = self._second
        if self._second is not None and second > self._second:
            self._write()
        if second != self._second:
            self._second, self._updates = second, 0
        self._last = [float(bid), _size(bid_size), float(ask), _size(ask_size)]
        self._updates += 1

    def _write(self) -> None:
        if self._second is not None and self._last is not None and self._updates:
            self.csv.write(self._second, [self._second.isoformat(), *self._last, self._updates])
            self._updates = 0

    def flush(self) -> None:
        self.csv.flush()

    def close(self) -> None:
        self._write()
        self.csv.close()


def _size(size) -> float:
    return math.nan if size is None else float(size)


class HistoryCollector:
    """Daily history and SPY's pre-market 1-minute candles, saved as they arrive.

    Takes daily candles for the indexes, and SPY's 30-minute regular-hours candles, which
    it adds up into days.
    """

    def __init__(self, data_dir: Path, today: date) -> None:
        self.data_dir, self.today = data_dir, today
        self.daily: dict[str, dict[date, DailyBar]] = {}
        self.spy_halves: dict[date, dict[datetime, Bar]] = {}  # 30-minute candles by day
        self.premarket: dict[datetime, Bar] = {}
        self.context: dict[tuple[str, datetime], Bar] = {}  # related markets, today
        self._dirty = False
        self._last_flush: datetime | None = None

    def add(self, symbol: str, interval: str, bar: Bar) -> None:
        if interval == "30m" and symbol == UNDERLYING:
            day = bar.start.astimezone(ET).date()
            if day < self.today:
                self.spy_halves.setdefault(day, {})[bar.start] = bar
                self._dirty = True
        elif interval == "d" and symbol != UNDERLYING:
            day = bar.start.astimezone(UTC).date()  # daily candles are stamped at midnight UTC
            if day < self.today:  # today's isn't finished
                self.daily.setdefault(symbol, {})[day] = DailyBar(
                    day, bar.open, bar.high, bar.low, bar.close, bar.volume
                )
                self._dirty = True
        elif interval == "m" and symbol == UNDERLYING:
            local = bar.start.astimezone(ET)
            if local.date() == self.today and PREMARKET_START <= local.time() < MARKET_OPEN:
                self.premarket[bar.start] = bar
                self._dirty = True
        elif interval == "m" and symbol in CONTEXT_SYMBOLS:
            if bar.start.astimezone(ET).date() == self.today:
                self.context[(symbol, bar.start)] = bar  # the latest version of each candle
                self._dirty = True

    def flush(self, now: datetime | None = None) -> None:
        """Save what's new; with `now`, at most every 10 seconds (history arrives in bursts)."""
        if not self._dirty:
            return
        if now is not None and self._last_flush and now - self._last_flush < timedelta(seconds=10):
            return
        self._dirty, self._last_flush = False, now
        if self.spy_halves:
            self.daily[UNDERLYING] = {
                day: _add_up(day, list(halves.values())) for day, halves in self.spy_halves.items()
            }
            save_half_hours(
                self.data_dir, [b for halves in self.spy_halves.values() for b in halves.values()]
            )
        for symbol, bars in self.daily.items():
            save_daily(self.data_dir, symbol, list(bars.values()))
        if self.context:
            path = self.data_dir / "context" / f"{self.today}.csv"
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(
                    ["symbol", "start", "end", "open", "high", "low", "close", "volume"]
                )
                for (symbol, _), b in sorted(
                    self.context.items(), key=lambda kv: (kv[0][1], kv[0][0])
                ):
                    writer.writerow(
                        [symbol, b.start.isoformat(), b.end.isoformat(), b.open, b.high, b.low,
                         b.close, b.volume]
                    )  # fmt: skip
        if self.premarket:
            path = self.data_dir / "premarket" / f"{self.today}.csv"
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["start", "end", "open", "high", "low", "close", "volume"])
                for b in sorted(self.premarket.values(), key=lambda b: b.start):
                    writer.writerow(
                        [b.start.isoformat(), b.end.isoformat(), b.open, b.high, b.low,
                         b.close, b.volume]
                    )  # fmt: skip


_extras_failed: set[str] = set()


@contextlib.contextmanager
def extras_guard(what: str):
    """The extras (index levels, option stats, history) must never stop the price feed:
    log the first failure of each kind and carry on."""
    try:
        yield
    except Exception as e:  # noqa: BLE001
        if what not in _extras_failed:
            _extras_failed.add(what)
            log.warning(
                "Couldn't record %s (%s: %s); carrying on without it.", what, type(e).__name__, e
            )


def _add_up(day: date, bars: list[Bar]) -> DailyBar:
    bars = sorted(bars, key=lambda b: b.start)
    return DailyBar(
        day,
        bars[0].open,
        max(b.high for b in bars),
        min(b.low for b in bars),
        bars[-1].close,
        sum(b.volume for b in bars),
    )


def candle_symbol(event_symbol: str) -> tuple[str, str]:
    """ "SPY{=5s,tho=true}" -> ("SPY", "5s"); "SPY{=m}" -> ("SPY", "m")."""
    base, _, rest = event_symbol.partition("{=")
    return base, rest.split(",")[0].rstrip("}")


class CandleCollector:
    """Holds streaming candles until they are final, then releases them in time order.

    The data feed sends the current candle over and over as it changes, and may send
    today's earlier candles out of order, so a candle only counts once its period is over.
    """

    def __init__(self, seconds: int = BAR_SECONDS, grace: timedelta = BAR_GRACE):
        self.size = timedelta(seconds=seconds)
        self.grace = grace
        self._pending: dict[datetime, Bar] = {}
        self._released: set[datetime] = set()

    def add(self, bar: Bar) -> None:
        if bar.start not in self._released:
            self._pending[bar.start] = bar

    def completed(self, now: datetime) -> list[Bar]:
        """Bars that are now final, stamped with `now` as the moment they became available."""
        done = sorted(s for s in self._pending if s + self.size + self.grace <= now)
        self._released.update(done)
        return [replace(self._pending.pop(s), available=now) for s in done]


def load_env(path: Path = Path(".env")) -> None:
    """Read KEY=value lines into the environment, without overriding what is already set."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def _ms_to_datetime(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, UTC)


REGULAR_CLOSE = time(16, 0)


async def todays_hours(session, today: date) -> tuple[datetime, datetime] | None:
    """Today's regular-hours open and close in New York time, or None on a market holiday."""
    from tastytrade.market_sessions import ExchangeType, get_market_sessions

    [current] = await get_market_sessions(session, [ExchangeType.NYSE])
    for s in (current, current.next_session, current.previous_session):
        if s is None or s.open_at is None or s.close_at is None:
            continue
        if s.open_at.astimezone(ET).date() == today:
            return s.open_at.astimezone(ET), s.close_at.astimezone(ET)
    return None


SESSIONS_FILE = "sessions.csv"


def save_session(data_dir: Path, open_at: datetime, close_at: datetime) -> None:
    """Note a day's hours in `data_dir/sessions.csv`, for backtests of early-close days."""
    path = data_dir / SESSIONS_FILE
    day = f"{open_at:%Y-%m-%d}"
    rows = load_sessions(data_dir)
    rows[date.fromisoformat(day)] = (open_at.time(), close_at.time())
    data_dir.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["date", "open", "close"])
        for d in sorted(rows):
            o, c = rows[d]
            writer.writerow([d.isoformat(), o.strftime("%H:%M"), c.strftime("%H:%M")])


def load_sessions(data_dir: Path) -> dict[date, tuple[time, time]]:
    """Each recorded day's New York open and close times."""
    path = data_dir / SESSIONS_FILE
    if not path.exists():
        return {}
    with open(path, newline="") as f:
        return {
            date.fromisoformat(r["date"]): (
                time.fromisoformat(r["open"]),
                time.fromisoformat(r["close"]),
            )
            for r in csv.DictReader(f)
        }


class LiveFeed:
    """Streams SPY quotes, same-day SPY option quotes, and SPY 5-second bars from tastytrade.

    Use it as `async with LiveFeed(15) as feed: async for event in feed.events(): ...`.
    The first events are today's earlier bars, back to the open, so indicators start warm.
    """

    def __init__(self, strikes_each_side: int, data_dir: Path | None = None) -> None:
        self.strikes_each_side = strikes_each_side
        self.data_dir = data_dir  # where to save the extras; None saves none
        self.spot = math.nan
        self._stack = contextlib.AsyncExitStack()
        self._extras: set[str] = set()  # the research feeds that subscribed fine
        self._swing: dict[str, str] = {}  # longer-dated options, streamer symbol: ours
        self._near: dict[str, str] = {}  # options 1 to 7 days out, streamer symbol: ours
        self._spy_quote: tuple[float, float] | None = None  # the latest (bid, ask)
        self._todays: list = []  # today's same-day options, as listed
        self._listed: list[float] = []  # and their strikes
        self._streamed: set[float] = set()  # the strikes streamed so far

    async def __aenter__(self) -> LiveFeed:
        from tastytrade import DXLinkStreamer, Session
        from tastytrade.dxfeed import Candle, Greeks, Summary, Trade, Underlying
        from tastytrade.dxfeed import Quote as TTQuote
        from tastytrade.instruments import get_option_chain

        if not (os.environ.get("TT_SECRET") and os.environ.get("TT_REFRESH")):
            log.error("Missing TT_SECRET or TT_REFRESH. Put them in .env (see .env.example).")
            raise SystemExit(EXIT_CONFIG_ERROR)
        self._quote_cls, self._candle_cls = TTQuote, Candle
        self._trade_cls, self._greeks_cls, self._summary_cls = Trade, Greeks, Summary
        self._underlying_cls = Underlying
        today = datetime.now(ET).date()
        self.today = today
        session = await self._stack.enter_async_context(Session())
        self._streamer = await self._stack.enter_async_context(DXLinkStreamer(session))

        hours = await todays_hours(session, today)
        if hours is None or datetime.now(ET) >= hours[1]:
            await self._stack.aclose()
            log.info("The market is closed for the rest of today (%s).", today)
            raise SystemExit(EXIT_MARKET_CLOSED)
        self.open_at, self.close_at = hours
        if self.close_at.time() != REGULAR_CLOSE:
            log.info("Early close today: the market closes at %s ET.", f"{self.close_at:%H:%M}")

        chain = await get_option_chain(session, UNDERLYING)
        todays = [o for o in chain.get(today, []) if o.root_symbol == UNDERLYING]
        if not todays:
            await self._stack.aclose()
            log.info("No SPY options expire today (%s): the market is closed.", today)
            raise SystemExit(EXIT_MARKET_CLOSED)

        await self._streamer.subscribe(TTQuote, [UNDERLYING])
        self.spot = await self._first_spy_price()
        all_strikes = sorted({float(o.strike_price) for o in todays})
        strikes = pick_strikes(all_strikes, self.spot, self.strikes_each_side)
        self._todays, self._listed, self._streamed = todays, all_strikes, set(strikes)
        chosen = [o for o in todays if float(o.strike_price) in strikes]
        self._symbols = {UNDERLYING: UNDERLYING}
        for o in chosen:
            strike = float(o.strike_price)
            self._symbols[o.streamer_symbol] = occ_symbol(today, o.option_type.value, strike)
        log.info(
            "SPY at %.2f: streaming %d options, strikes %s-%s",
            self.spot,
            len(chosen),
            strikes[0],
            strikes[-1],
        )
        option_symbols = [o.streamer_symbol for o in chosen]
        await self._streamer.subscribe(TTQuote, option_symbols)
        await self._streamer.subscribe_candle(
            [UNDERLYING], f"{BAR_SECONDS}s", start_time=self.open_at
        )
        await self._streamer.subscribe(Trade, [UNDERLYING, *INDEXES, *option_symbols])
        if self.data_dir is not None:
            await self._streamer.subscribe(Greeks, option_symbols)
            await self._streamer.subscribe(Summary, option_symbols)
            history_start = datetime.now(UTC) - timedelta(days=400)
            await self._streamer.subscribe_candle(
                list(DAILY_INDEXES), "1d", start_time=history_start
            )
            await self._streamer.subscribe_candle([UNDERLYING], "30m", start_time=history_start)
            premarket = datetime.combine(today, PREMARKET_START, tzinfo=ET)
            await self._streamer.subscribe_candle(
                [UNDERLYING], "1m", start_time=premarket, extended_trading_hours=True
            )
            # For research only: none of these may stop the price feed.
            with extras_guard("related markets"):
                await self._streamer.subscribe_candle(
                    list(CONTEXT_SYMBOLS), "1m", start_time=self.open_at
                )
            with extras_guard("the option market summary"):
                await self._streamer.subscribe(Underlying, [UNDERLYING])
                self._extras.add("underlying")
            with extras_guard("longer-dated options"):
                self._swing = self._swing_symbols(chain, today)
                if self._swing:
                    symbols = list(self._swing)
                    for kind in (TTQuote, Greeks, Summary, Trade):
                        await self._streamer.subscribe(kind, symbols)
                    expiring = sorted({s[3:9] for s in self._swing.values()})
                    days = ", ".join(f"20{e[:2]}-{e[2:4]}-{e[4:]}" for e in expiring)
                    log.info("For swing research: %d options, expiring %s", len(symbols), days)
            with extras_guard("the options a few days out"):
                self._near = self._near_symbols(chain, today)
                if self._near:
                    await self._streamer.subscribe(TTQuote, list(self._near))
                    log.info("For research on options a few days out: %d options",
                             len(self._near))  # fmt: skip
        return self

    def _near_symbols(self, chain: dict, today: date) -> dict[str, str]:
        """The options 1 to 7 days out to record: streamer symbol to our symbol."""
        found: dict[str, str] = {}
        for expiry in near_expiries(chain, today):
            options = [o for o in chain[expiry] if o.root_symbol == UNDERLYING]
            listed = sorted({float(o.strike_price) for o in options})
            strikes = set(pick_strikes(listed, self.spot, NEAR_STRIKES_EACH_SIDE))
            for o in options:
                if float(o.strike_price) in strikes:
                    strike = float(o.strike_price)
                    found[o.streamer_symbol] = occ_symbol(expiry, o.option_type.value, strike)
        return found

    def _swing_symbols(self, chain: dict, today: date) -> dict[str, str]:
        """The longer-dated options to record: streamer symbol to our symbol."""
        found: dict[str, str] = {}
        for expiry in swing_expiries(chain, today):
            options = [o for o in chain[expiry] if o.root_symbol == UNDERLYING]
            listed = sorted({float(o.strike_price) for o in options})
            strikes = set(pick_strikes(listed, self.spot, SWING_STRIKES_EACH_SIDE))
            for o in options:
                if float(o.strike_price) in strikes:
                    strike = float(o.strike_price)
                    found[o.streamer_symbol] = occ_symbol(expiry, o.option_type.value, strike)
        return found

    async def __aexit__(self, *exc) -> None:
        await self._stack.aclose()

    async def _follow_spy(self) -> None:
        """Stream the same-day options nearest SPY once it nears the edge of the streamed
        strikes (`strikes_to_add`), as the morning's were: quotes and trades, and Greeks and
        open interest when recording."""
        if self._spy_quote is None:
            return
        spot = sum(self._spy_quote) / 2
        new = strikes_to_add(self._listed, self._streamed, spot, self.strikes_each_side)
        if not new:
            return
        self._streamed.update(new)  # first: a subscription that fails isn't asked every second
        chosen = [o for o in self._todays if float(o.strike_price) in set(new)]
        for o in chosen:
            strike = float(o.strike_price)
            self._symbols[o.streamer_symbol] = occ_symbol(self.today, o.option_type.value, strike)
        symbols = [o.streamer_symbol for o in chosen]
        kinds = [self._quote_cls, self._trade_cls]
        if self.data_dir is not None:
            kinds += [self._greeks_cls, self._summary_cls]
        for kind in kinds:
            await self._streamer.subscribe(kind, symbols)
        log.info("SPY at %.2f: added %d options, strikes %s-%s", spot, len(chosen), new[0], new[-1])

    async def events(self) -> AsyncIterator[Quote | Bar]:
        """Quotes and completed bars as they arrive, until today's close."""
        queue: asyncio.Queue[Quote | Bar] = asyncio.Queue()
        candles = CandleCollector()
        stats = OptionStats(self.data_dir / "options") if self.data_dir else None
        history = HistoryCollector(self.data_dir, self.today) if self.data_dir else None
        flow = OrderFlow(self.data_dir / "flow") if self.data_dir else None
        book = TopOfBook(self.data_dir / "book") if self.data_dir else None
        market = UnderlyingStats(self.data_dir / "underlying") if self.data_dir else None
        swing = SwingStats(self.data_dir / "swing") if self.data_dir and self._swing else None
        near = NearStats(self.data_dir / "near") if self.data_dir and self._near else None

        async def quotes() -> None:
            async for q in self._streamer.listen(self._quote_cls):
                if q.event_symbol in self._swing or q.event_symbol in self._near:
                    if swing is not None and q.event_symbol in self._swing:
                        with extras_guard("longer-dated options"):
                            swing.update(self._swing[q.event_symbol], bid=q.bid_price,
                                         ask=q.ask_price)  # fmt: skip
                    if near is not None and q.event_symbol in self._near:
                        with extras_guard("the options a few days out"):
                            near.update(self._near[q.event_symbol], bid=q.bid_price,
                                        ask=q.ask_price)  # fmt: skip
                    continue  # never among the options the bot trades
                symbol = self._symbols.get(q.event_symbol)
                if symbol is None or q.bid_price is None or q.ask_price is None:
                    continue
                ms = max(q.bid_time or 0, q.ask_time or 0, q.event_time or 0)
                ts = _ms_to_datetime(ms) if ms else datetime.now(UTC)
                if symbol == UNDERLYING:
                    self._spy_quote = (float(q.bid_price), float(q.ask_price))
                    if book is not None:
                        with extras_guard("SPY's top of the book"):
                            book.update(ts, q.bid_price, q.bid_size, q.ask_price, q.ask_size)
                await queue.put(Quote(symbol, ts, float(q.bid_price), float(q.ask_price)))

        async def bars() -> None:
            async for c in self._streamer.listen(self._candle_cls):
                symbol, interval = candle_symbol(c.event_symbol)
                is_bar = interval == f"{BAR_SECONDS}s" and symbol == UNDERLYING
                if not c.open or (is_bar and c.volume is None):
                    continue  # an empty placeholder (indexes have no volume at all)
                start = _ms_to_datetime(c.time)
                bar = Bar(
                    symbol,
                    start,
                    start + (candles.size if interval == f"{BAR_SECONDS}s" else timedelta(0)),
                    float(c.open),
                    float(c.high),
                    float(c.low),
                    float(c.close),
                    float(c.volume or 0),
                )
                if is_bar:
                    candles.add(bar)
                elif history is not None:
                    if interval == "m":
                        bar = replace(bar, end=start + timedelta(minutes=1))
                    with extras_guard("history"):
                        history.add(symbol, interval, bar)

        async def trades() -> None:
            async for t in self._streamer.listen(self._trade_cls):
                with extras_guard("trades"):
                    if t.event_symbol in INDEXES:
                        if t.price:
                            # Stamped on arrival: before the open, an index's latest trade
                            # can be yesterday's, and the level is what's known now.
                            ts = datetime.now(UTC)
                            price = float(t.price)
                            queue.put_nowait(Quote(t.event_symbol, ts, price, price))
                    elif t.event_symbol == UNDERLYING:
                        if flow is not None and t.price and t.day_volume is not None:
                            ts = _ms_to_datetime(t.time) if t.time else datetime.now(UTC)
                            price, volume = float(t.price), float(t.day_volume)
                            flow.add_trade(ts, price, volume, self._spy_quote, datetime.now(UTC))
                    elif stats and (symbol := self._symbols.get(t.event_symbol)):
                        stats.update(symbol, volume=t.day_volume)
                    elif swing is not None and (symbol := self._swing.get(t.event_symbol)):
                        swing.update(symbol, volume=t.day_volume)

        async def greeks() -> None:
            async for g in self._streamer.listen(self._greeks_cls):
                if stats and (symbol := self._symbols.get(g.event_symbol)):
                    with extras_guard("greeks"):
                        stats.update(
                            symbol,
                            iv=g.volatility,
                            delta=g.delta,
                            gamma=g.gamma,
                            theta=g.theta,
                            vega=g.vega,
                            theo=g.price,
                        )
                elif swing is not None and (symbol := self._swing.get(g.event_symbol)):
                    with extras_guard("longer-dated options"):
                        swing.update(symbol, iv=g.volatility, delta=g.delta, gamma=g.gamma,
                                     theta=g.theta, vega=g.vega, theo=g.price)  # fmt: skip

        async def summaries() -> None:
            async for m in self._streamer.listen(self._summary_cls):
                if stats and (symbol := self._symbols.get(m.event_symbol)):
                    with extras_guard("summaries"):
                        stats.update(symbol, open_interest=m.open_interest)
                elif swing is not None and (symbol := self._swing.get(m.event_symbol)):
                    with extras_guard("longer-dated options"):
                        swing.update(symbol, open_interest=m.open_interest)

        async def underlyings() -> None:
            with extras_guard("the option market summary"):
                async for u in self._streamer.listen(self._underlying_cls):
                    with extras_guard("the option market summary"):
                        if market:
                            market.update(
                                UNDERLYING,
                                iv=u.volatility,
                                front_iv=u.front_volatility,
                                back_iv=u.back_volatility,
                                call_volume=u.call_volume,
                                put_volume=u.put_volume,
                                put_call_ratio=u.put_call_ratio,
                            )

        bar_task = asyncio.create_task(bars())
        await asyncio.sleep(3)  # let today's earlier candles arrive
        for bar in candles.completed(datetime.now(UTC)):
            yield bar
        tasks = [bar_task, asyncio.create_task(quotes()), asyncio.create_task(trades())]
        if self.data_dir is not None:
            tasks += [asyncio.create_task(greeks()), asyncio.create_task(summaries())]
            if "underlying" in self._extras:
                tasks.append(asyncio.create_task(underlyings()))
        last_quote = datetime.now(ET)  # wall-clock time, which keeps counting during sleep
        try:
            while datetime.now(ET) < self.close_at:
                for task in tasks:
                    if task.done():
                        task.result()  # re-raise a crash in a listener
                event = None
                with contextlib.suppress(TimeoutError):
                    event = await asyncio.wait_for(queue.get(), timeout=1)
                now = datetime.now(ET)
                if event is not None:
                    if isinstance(event, Quote):
                        last_quote = now
                    yield event
                elif now >= self.open_at and now - last_quote > SILENCE_LIMIT:
                    raise ConnectionError(f"no quotes for {(now - last_quote).seconds}s")
                for bar in candles.completed(datetime.now(UTC)):
                    yield bar
                with extras_guard("the strikes near SPY"):
                    await self._follow_spy()
                if stats is not None and history is not None:
                    with extras_guard("saving"):
                        stats.snapshot_if_due(datetime.now(UTC))
                        history.flush(datetime.now(UTC))
                    with extras_guard("saving the order flow"):
                        flow.flush(datetime.now(UTC))
                        market.snapshot_if_due(datetime.now(UTC))
                    with extras_guard("SPY's top of the book"):
                        book.flush()
                if swing is not None:
                    with extras_guard("longer-dated options"):
                        swing.snapshot_if_due(datetime.now(UTC))
                if near is not None:
                    with extras_guard("the options a few days out"):
                        near.snapshot_if_due(datetime.now(UTC))
        finally:
            for task in tasks:
                task.cancel()
            if stats is not None and history is not None:
                with extras_guard("saving"):
                    history.flush()
                    stats.snapshot(datetime.now(UTC))  # the day's final figures
                    stats.close()
                with extras_guard("SPY's top of the book"):
                    book.close()
                with extras_guard("saving the order flow"):
                    flow.flush(datetime.now(UTC), final=True)
                    flow.close()
                    if market.latest:
                        market.snapshot(datetime.now(UTC))
                    market.close()
            if swing is not None:
                with extras_guard("longer-dated options"):
                    if swing.latest:
                        swing.snapshot(datetime.now(UTC))  # the day's last figures
                    swing.close()
            if near is not None:
                with extras_guard("the options a few days out"):
                    if near.latest:
                        near.snapshot(datetime.now(UTC))
                    near.close()

    async def _first_spy_price(self) -> float:
        async with asyncio.timeout(30):
            async for q in self._streamer.listen(self._quote_cls):
                if q.event_symbol == UNDERLYING and q.bid_price and q.ask_price:
                    return float(q.mid_price)
        raise AssertionError("unreachable")


async def live_events(
    strikes_each_side: int, data_dir: Path, on_connect=None
) -> AsyncIterator[Quote | Bar]:
    """Events from a `LiveFeed` until the close, reconnecting if the connection drops.

    `on_connect(feed)` is called after each connection, e.g. to learn today's close time.
    """
    delay = 5
    last_bar: datetime | None = None
    while True:
        try:
            async with LiveFeed(strikes_each_side, data_dir) as feed:
                save_session(data_dir, feed.open_at, feed.close_at)
                if on_connect:
                    on_connect(feed)
                async for event in feed.events():
                    delay = 5
                    if isinstance(event, Bar):
                        if last_bar is not None and event.start <= last_bar:
                            continue  # a reconnect replays the morning's bars; skip repeats
                        last_bar = event.start
                    yield event
            return
        except (SystemExit, KeyboardInterrupt, asyncio.CancelledError):
            raise
        except Exception as e:  # a dropped connection, a network error, a server hiccup
            log.warning(
                "Lost the tastytrade connection (%s: %s). Reconnecting in %ds.",
                type(e).__name__,
                e,
                delay,
            )
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)


class Recording:
    """Saves every quote and bar from a `LiveFeed` to the daily CSV files."""

    def __init__(self, out: Path) -> None:
        self.quotes = QuoteWriter(out / "quotes")
        self.bars = BarWriter(out / "bars")
        self._last_flush = datetime.now(UTC)

    def save(self, event: Quote | Bar) -> None:
        if isinstance(event, Bar):
            self.bars.write_bar(event)
        else:
            self.quotes.write_quote(event)
        now = datetime.now(UTC)
        if now - self._last_flush > timedelta(seconds=5):
            self.quotes.flush()
            self.bars.flush()
            self._last_flush = now

    def close(self) -> None:
        self.quotes.close()
        self.bars.close()
        log.info("saved %d quotes, %d bars", self.quotes.rows_written, self.bars.rows_written)


async def record(strikes_each_side: int, out: Path) -> None:
    recording = Recording(out)
    try:
        async for event in live_events(strikes_each_side, out):
            recording.save(event)
    finally:
        recording.close()


def hold_live_lock(data_dir: Path):
    """Make sure only one live command writes to `data_dir`. Keep the returned file open."""
    import fcntl

    (data_dir / "logs").mkdir(parents=True, exist_ok=True)
    lock = open(data_dir / "logs" / "live.lock", "w")  # noqa: SIM115 - held until exit
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log.error(
            "Another copy is already running (probably the automatic service). "
            "Check with: uv run spy0dte-daily status"
        )
        raise SystemExit(EXIT_ALREADY_RUNNING) from None
    return lock


def run_async(main_coro) -> None:
    """Run a live command, turning common failures into plain messages."""
    load_env()
    import tastytrade  # noqa: F401 - it sets its own log level on import; override it after

    for noisy in ("tastytrade", "httpx2"):  # raw feed messages bury our own output
        logging.getLogger(noisy).setLevel(logging.WARNING)
    signal.signal(signal.SIGTERM, _stop)  # stop cleanly when the system asks, like Ctrl+C
    try:
        asyncio.run(main_coro)
    except KeyboardInterrupt:
        log.info("stopped")
        raise SystemExit(EXIT_STOPPED) from None
    except TimeoutError:
        raise SystemExit(
            "No SPY quote from tastytrade within 30 seconds. Is the market open?"
        ) from None


def _stop(signum, frame) -> None:
    raise KeyboardInterrupt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--strikes", type=int, default=15, help="strikes to record on each side of the SPY price"
    )
    parser.add_argument("--out", type=Path, default=Path("data"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    lock = hold_live_lock(args.out)  # noqa: F841 - released when the process exits
    run_async(record(args.strikes, args.out))


if __name__ == "__main__":
    main()
