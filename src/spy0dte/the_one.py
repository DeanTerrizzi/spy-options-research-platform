"""The One: one strategy that makes money after fees at real prices (2026-11-06, at the owner's
asking: "create the One strategy ... that can net us a positive P/L including fees ... every day
doesn't have to be green but I want a profit overall").

How it's searched for, fixed on 2026-11-06 before any day of the checking years was looked at:
- The exploring years, 2023 and 2024 (`EXPLORE`): ThetaData's minute quotes (thetadata.py) and
  SPY's minutes, looked at as often as needed to find an idea (`explore`).
- The checking years, 2025-01-02 to 2026-11-04 (`CHECK`, ThetaData's last day): an idea is
  written down in `IDEAS` first, then looked at there once (`check`, which keeps what it found
  in CHECK_FILE and refuses a second look). Every idea written down raises the bar (`TRIED`).
- The years kept apart, 2020 to 2022 (`HOLDOUT`; same-day options only on Mondays, Wednesdays
  and Fridays then): once, only for an idea that passed the checking years (`holdout`).
- Forward: every day since (`FORWARD_FROM`), from the bot's own recordings, nightly (`forward`).
An idea held in SPY's shares (`Momentum`) needs only SPY's minutes, so its days are every day
that has them (`days_for`): in the years kept apart every trading day, from the fresh years'
folder (fresh_years.py).

An idea passes when the cautious end of its average day is above zero (one-sided 95%, allowing
for every idea written down: reward_risk._judged, the report card's rule), both halves of the
days average above zero, and it traded at least `MIN_TRADES` times. A day it didn't trade
counts as $0.

Prices are as pessimistic as the simulated broker's: sell at the bid and buy at the ask, at the
minute's real quote, and tastytrade's fees as charged (`fee`). Shares (no quotes over the years,
only candles) fill at the next minute's first trade a cent worse, and pay the fees on every sale
(`share_fee`; tastytrade charges no commission on shares). It only measures: nothing here
trades.

What the exploring years showed (the numbers are in docs/THE-ONE.md): buying same-day options
lost at every time of day, either way round, with SPY's move or against it. Selling earned what
buyers overpaid, most for calls just above SPY in the afternoon (in both years, though SPY rose
in both), less for puts and with far bigger losses; options far from SPY earn too little to pay
the fee. A call credit spread held to the close kept most of it; closing at 3:45, as the engine
does, gave half back; stops cost more than they saved; a credit under about $10 a spread didn't
pay its fees; and the last trading day of a month (when big buy orders meet the close) lost.
That idea (`AFTERNOON_CALLS`) passed its check and lost in every year kept apart.

In shares: the published intraday momentum rule (`INTRADAY_MOMENTUM`, below) made money in both
exploring years and in every quarter of them, and still did with fills a minute late, three
cents a share of slippage, or a look back of 10 or 20 days. Its signals traded with same-day
options kept little of it (at most $3.79 a trade, within luck): the options' cost eats it. The
last half hour's momentum (Gao, Han, Li and Zhou, 2018) lost on both years. The rule then lost
on the checking years, before costs too. In the other markets (`MARKETS`), the five that trade
every minute (gold, silver, natural gas, long and medium Treasuries) made money before costs in
2023-2024, but a cent a share each way cost more: together they lost, in every variation.

    uv run python -m spy0dte.the_one [--explore | --check | --holdout | --forward]
"""

from __future__ import annotations

import argparse
import bisect
import contextlib
import csv
import json
import math
import statistics
from dataclasses import asdict, dataclass
from datetime import date, datetime, time
from itertools import pairwise
from pathlib import Path

import numpy as np

from spy0dte import history, holidays, thetadata
from spy0dte.models import ET, parse_option_symbol

EXPLORE = (date(2023, 1, 1), date(2024, 12, 31))
CHECK = (date(2025, 1, 1), date(2026, 11, 4))
HOLDOUT = (date(2020, 1, 1), date(2022, 12, 31))
FORWARD_FROM = date(2026, 11, 5)
MIN_TRADES = 100
FOLDER = Path("the-one")
EXPLORE_FILE = FOLDER / "explore.json"
CHECK_FILE = FOLDER / "check.json"
HOLDOUT_FILE = FOLDER / "holdout.json"
FORWARD_FILE = FOLDER / "forward.json"

# tastytrade as charged: $1 a contract to open, bought or sold (at most $10 a leg), nothing to
# close; on every contract, clearing $0.10, the regulatory fee $0.02 and the audit trail's
# $0.0003; on every contract sold, FINRA's $0.00329. (fees.TASTYTRADE charges the $1 on buys
# only: right for the option buyers, $1 short for a sold option held to expiry.)
OPEN_COMMISSION = 1.00
PER_CONTRACT = 0.10 + 0.02 + 0.0003
PER_SOLD = 0.00329


def fee(opening: bool, sold: bool, contracts: int = 1) -> float:
    """One leg's fees in dollars."""
    commission = min(OPEN_COMMISSION * contracts, 10.0) if opening else 0.0
    return commission + (PER_CONTRACT + (PER_SOLD if sold else 0.0)) * contracts


# Shares at tastytrade: no commission. On every sale (a short sale too), the SEC's fee on its
# value (its highest rate of late, $27.80 a million) and FINRA's trading activity fee a share.
SEC_FEE = 27.80 / 1_000_000
TAF = 0.000166
TAF_MOST = 8.30


def share_fee(value: float, shares: int) -> float:
    """The fees on one sale of `shares` shares worth `value` dollars."""
    return SEC_FEE * value + min(TAF * shares, TAF_MOST)


@dataclass(frozen=True)
class Idea:
    """A credit spread on calls above SPY, sold in the afternoon and held to the close: sell
    the call `away` expected moves above SPY (the expected move: the at-the-money straddle's
    midpoint), buy the one `width` dollars above it. At `check_at`, buy both back if SPY is
    within `band` of the sold strike or past it; otherwise both expire."""

    name: str
    written: date  # the day it was written down, before its check
    entry: time = time(14, 45)
    away: float = 0.5
    width: float = 5.0
    min_credit: float = 0.15  # a share ($15 a spread): less doesn't pay its fees
    check_at: time = time(15, 58)
    band: float = 0.50
    skip_month_end: bool = True


@dataclass(frozen=True)
class Momentum:
    """SPY's intraday momentum, held in shares, as published: Zarattini, Aziz and Barbon,
    "Beat the Market: An Effective Intraday Momentum Strategy for S&P500 ETF (SPY)" (2024), with
    the current band and VWAP as its trailing stop and its size set by SPY's volatility.

    Every full trading day (not half days):
    1. The noise area: for each minute of the session, the average over the `lookback` full
       days before of how far SPY was from that day's open at that minute (|price / open - 1|).
       Its top is the higher of today's open and yesterday's close, times one plus that
       average; its bottom the lower of the two, times one minus it.
    2. VWAP from today's minutes (each minute's (high + low + close) / 3, weighed by volume).
    3. On the hour and half hour, from `first` to `last` (the candle ending then): long if SPY
       is above both the top and VWAP, short if below both the bottom and VWAP, and otherwise
       out. A change fills at the next minute's first trade, `slip` worse.
    4. Out at the close (the last minute's close, `slip` worse).
    5. Shares for the day: `account` times the lesser of `max_leverage` and `target` over SPY's
       daily volatility (the standard deviation of the `lookback` daily returns before), over
       today's open. A fixed account, not a growing one, so every day counts alike.
    The paper's costs were $0.0035 a share and a tenth of a cent of slippage; here a cent a
    share on every fill and the fees on every sale (`share_fee`).

    In several markets (`symbols`), each gets an equal share of the account and is sized and
    traded on its own; a day's result is their sum."""

    name: str
    written: date  # the day it was written down, before its check
    lookback: int = 14
    first: time = time(10, 0)
    last: time = time(15, 30)
    every: int = 30  # minutes between looks
    account: float = 25_000.0  # the least a day trader's account may hold
    target: float = 0.02  # the day's volatility aimed at, of the account
    max_leverage: float = 4.0
    slip: float = 0.01  # dollars a share against us on every fill
    symbols: tuple[str, ...] = ("SPY",)  # more than one: each its equal share of the account


@dataclass(frozen=True)
class Indicator:
    """A rule found by the indicator search (indicator_search.py), traded with same-day
    options at their real bid and ask by the minute: buy a call on the rule's buy signal, a put
    on its sell signal, `strike` dollars in the money, in `hours`, at most `most` a day, only on
    SPY's side of the day's VWAP if `with_vwap`; out at `target` (a share of the premium
    gained), `stop` (lost), after `hold` minutes, or at 3:45 PM, on the bid."""

    name: str
    written: date
    rule: str
    settings: tuple  # (name, value) pairs
    hours: str
    most: int
    with_vwap: bool
    strike: int
    target: float | None
    stop: float | None
    hold: int | None


@dataclass(frozen=True)
class Retest:
    """A break and retest found by its search (retest_search.py), traded with same-day options
    at their real bid and ask by the minute: SPY closes past `level` (by `margin` of it), comes
    back to it (within `near`) within `window` minutes, and the entry goes the break's way (on
    the retest candle, or the first after it closing that way: `entry`), on `tf`-minute candles,
    at most `most` a day, only on SPY's side of VWAP if `with_vwap`, `strike` dollars in the
    money; out at the stop past the retest (`stop`), `target` times the risk, after `hold`
    minutes, or at 3:45 PM, on the bid."""

    name: str
    written: date
    level: str
    tf: int
    margin: float
    near: float
    window: int
    entry: str
    with_vwap: bool
    most: int
    strike: int
    stop: str
    target: float | None
    hold: int | None


@dataclass(frozen=True)
class Deans:
    """Dean's Strategy, as its search found it (deans_search.py, deans.py): one trade a day on
    a candle closing from 9:45 to 11:00 AM when `rule`'s indicators agree, one contract
    `strike` dollars in the money, out once its bid is `stop` dollars under what was paid or
    twice that over it, else at 3:45 PM."""

    name: str
    written: date
    rule: dict  # {"trigger": part or None, "confirms": [parts]}, as deans_search keeps them
    strike: int
    stop: float

    def __hash__(self) -> int:
        return hash((self.name, self.written))


@dataclass(frozen=True)
class Selling:
    """Selling premium, as its search found it (sell_search.py): one credit spread of SPY's
    monthly options sold every trading day (`sale`: far_options.Sale's settings), at
    ThetaData's end-of-day bid and ask, marked at the midpoint each day."""

    name: str
    written: date
    sale: tuple  # (setting, value) pairs of far_options.Sale


AFTERNOON_CALLS = Idea("afternoon-calls", date(2026, 11, 6))
INTRADAY_MOMENTUM = Momentum("intraday-momentum", date(2026, 11, 6))
# The best of 67,248 versions on the exploring years (2026-11-06): t 3.40, $6.44 a day, 164
# trades; 9.7% of the versions made money, and the best of that many can look this good by luck.
EMA_MORNING = Indicator("ema-morning", date(2026, 11, 6), "ema-cross",
                        (("tf", 5), ("fast", 20), ("slow", 50)), "morning", 3, True, 2,
                        1.0, 0.5, 30)  # fmt: skip
# The best of 114,900 break-and-retest versions on the exploring years (2026-11-07): t 1.92,
# $7.81 a day, 363 trades; 4.9% of the versions made money, and the best of that many can look
# this good by luck.
OPENING_RETEST = Retest("opening-retest", date(2026, 11, 7), "or15", 5, 0.0005, 0.0005, 60,
                        "turn", True, 1, 0, "retest", None, None)  # fmt: skip
# Dean's Strategy (the owner's, 2026-11-07): the most green days a month of 6,914,280
# versions on the exploring years, one trade a day from 9:45 to 11:00 at 1 : 2 in dollars: 9.08
# green days a month, $14.80 a day, 497 trades; 13.7% of the versions made money.
DEANS_STRATEGY = Deans("deans-strategy", date(2026, 11, 7), {
    "trigger": {"name": "stochastic", "tf": 1, "settings": [14], "how": "cross"},
    "confirms": [{"name": "ema", "tf": 1, "settings": [20, 50], "how": "above"},
                 {"name": "rsi", "tf": 5, "settings": [7], "how": "over-50"}],
}, 1, 1.0)  # fmt: skip
# Selling premium (2026-11-07, the owner's choice): the best cautious end of 96 versions on the
# exploring years, which was still below zero ($-8.31 a day): $9.00 a day, $4,453 on $12,367 at
# most tied up, where holding SPY with as much made $6,662. 40 of the 96 made money.
PUT_SPREADS = Selling("put-spreads", date(2026, 11, 7), (
    ("right", "P"), ("delta", 0.10), ("width", 5.0), ("days", 45), ("soonest", 30),
    ("latest", 60), ("take", 0.5), ("exit_days", None), ("stop", None), ("min_credit", 0.10),
))  # fmt: skip
IDEAS: dict[str, Idea | Momentum | Indicator | Retest | Deans | Selling] = {
    i.name: i
    for i in (
        AFTERNOON_CALLS,
        INTRADAY_MOMENTUM,
        EMA_MORNING,
        OPENING_RETEST,
        DEANS_STRATEGY,
        PUT_SPREADS,
    )
}
TRIED = len(IDEAS)  # each idea is judged allowing for every one written down by its check


@dataclass
class Day:
    """What a day's trade needs: SPY at each minute (the close of the candle ending then), at
    4 PM, and the same-day options' bid and ask by minute, keyed (right, strike)."""

    day: date
    spy: dict[time, float]
    settle: float
    quotes: dict[tuple[str, float], dict[time, tuple[float, float]]]


def _spy(data_dir: Path, day: date) -> dict[time, float]:
    """SPY at each minute of `day`'s session, from the minute history's first choice or, if it
    stops short of the 4 PM close (Alpaca's copy of 2026-11-05 ends at 3:56), tastytrade's
    candles or the bot's own recording."""
    for load in (lambda: history.spy_minutes(data_dir, day)[1],
                 lambda: history.load_minutes(data_dir, "SPY", day),
                 lambda: history.own_minutes(data_dir, day)):  # fmt: skip
        spy = {b.end.astimezone(ET).time(): b.close for b in history.session(load())}
        if history.CLOSE in spy:
            return spy
    return {}


ALIVE = 60  # seconds: a recorded quote stands while SPY was quoted this long before


def _spy_quoted(data_dir: Path, day: date) -> np.ndarray:
    """When the bot recorded SPY's quote on `day`, in unix seconds, in order."""
    found = []
    with open(data_dir / "quotes" / f"{day}.csv", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("symbol") == "SPY":
                with contextlib.suppress(KeyError, TypeError, ValueError):
                    found.append(datetime.fromisoformat(row["ts"]).timestamp())
    return np.sort(np.array(found, dtype=np.float64))


def recorded_minutes(data_dir: Path, day: date) -> tuple[list[str], np.ndarray, np.ndarray] | None:
    """The bot's own recording of `day`'s same-day options laid out as ThetaData's kept
    minutes are (`thetadata.load_minutes`): at each minute of the session, each option's last
    quote recorded by a `LAG` after it, standing until it changed (the recorder writes only
    changes) while the feed was alive (SPY quoted within `ALIVE` seconds before); -1 where
    not. real_prices.book drops a quote unchanged for a minute, so a quiet option far from the
    money goes unpriced there; on 11 days both kept (2026-10-20 to 11-04), the bot's quotes
    unchanged for over a minute matched ThetaData's bid and ask exactly on 97.9% of 75,813
    minutes. None without a recording."""
    recorded = thetadata.recorded_same_day(data_dir, day)
    if not recorded:
        return None
    start = datetime.combine(day, time(9, 30), tzinfo=ET).timestamp()
    end = datetime.combine(day, history.CLOSE, tzinfo=ET).timestamp()
    minutes = np.arange(start, end + 1, 60).astype(np.int64)
    shown = minutes + thetadata.LAG
    spy = _spy_quoted(data_dir, day)
    last = np.searchsorted(spy, shown, side="right") - 1
    alive = (last >= 0) & (shown - spy[np.maximum(last, 0)] <= ALIVE)
    symbols = sorted(recorded)
    table = np.full((len(symbols), len(minutes), 4), -1, dtype=np.int32)
    for i, symbol in enumerate(symbols):
        times, quotes = recorded[symbol]
        order = np.argsort(np.array(times), kind="stable")  # the backup's rows come after
        times = np.array(times)[order]
        cents = np.round(np.array(quotes, dtype=np.float64)[order] * 100).astype(np.int32)
        k = np.searchsorted(times, shown, side="right") - 1
        ok = alive & (k >= 0)
        table[i, ok, :2] = cents[k[ok]]
    table[table[:, :, 1] <= 0] = -1  # an ask of nothing isn't a quote
    return symbols, minutes, table


def option_minutes(data_dir: Path, day: date) -> tuple[list[str], np.ndarray, np.ndarray] | None:
    """`day`'s same-day options by the minute: ThetaData's where kept, else the bot's own
    recording laid out the same way (`recorded_minutes`); None without either."""
    return thetadata.load_minutes(data_dir, day) or recorded_minutes(data_dir, day)


def load_day(data_dir: Path, day: date, book_dir: Path | None = None) -> Day | None:
    """`day` from SPY's minutes and the options' prices (ThetaData's, else the bot's own
    recording: `option_minutes`, from `book_dir`, the main data folder), or None without
    both."""
    spy = _spy(data_dir, day)
    settle = spy.get(history.CLOSE)
    if settle is None:
        return None
    found = option_minutes(book_dir or data_dir, day)
    if found is None:
        return None
    symbols, stamps, table = found
    at = [datetime.fromtimestamp(int(s), ET).time() for s in stamps.tolist()]
    quotes: dict[tuple[str, float], dict[time, tuple[float, float]]] = {}
    for i, symbol in enumerate(symbols):
        parsed = parse_option_symbol(symbol)
        if parsed is None or parsed[0] != day:
            continue
        for j in np.flatnonzero(table[i, :, 1] > 0).tolist():
            bid, ask = int(table[i, j, 0]), int(table[i, j, 1])
            quotes.setdefault((parsed[1], parsed[2]), {})[at[j]] = (max(bid, 0) / 100, ask / 100)
    return Day(day, spy, settle, quotes) if quotes else None


def month_end(day: date) -> bool:
    """The month's last trading day (known in advance: holidays.py)."""
    return holidays.next_trading_day(day).month != day.month


def _skipped(why: str) -> dict:
    return {"pnl": 0.0, "skipped": why}


def trade(d: Day, idea: Idea) -> dict:
    """The idea's trade on `d`: its result in dollars (`pnl`), or $0 and why it didn't trade."""
    if idea.skip_month_end and month_end(d.day):
        return _skipped("the month's last trading day")
    if history.early_close(d.day):
        return _skipped("a half day")
    spot, at = d.spy.get(idea.entry), idea.entry

    def quote(right: str, strike: float, when: time) -> tuple[float, float] | None:
        return d.quotes.get((right, strike), {}).get(when)

    if spot is None:
        return _skipped("no SPY price at the entry")
    whole = sorted({k for _, k in d.quotes if k == int(k)})
    both = [k for k in whole if quote("C", k, at) and quote("P", k, at)]
    if not both:
        return _skipped("no quotes at the entry")
    atm = min(both, key=lambda k: abs(k - spot))
    call, put = quote("C", atm, at), quote("P", atm, at)
    move = (call[0] + call[1]) / 2 + (put[0] + put[1]) / 2
    above = [k for k in whole if k >= spot + idea.away * move]
    if not above:
        return _skipped("no strike that far out")
    short, long = above[0], above[0] + idea.width
    sold, bought = quote("C", short, at), quote("C", long, at)
    if not sold or not bought or sold[0] <= 0 or bought[1] <= 0:
        return _skipped("the spread wasn't quoted")
    credit = round(sold[0] - bought[1], 2)
    if credit < idea.min_credit - 1e-9:
        return _skipped(f"a credit of ${credit * 100:.0f}, under ${idea.min_credit * 100:.0f}")
    fees = fee(True, True) + fee(True, False)

    def value(strike: float) -> float:
        return max(d.settle - strike, 0.0)

    near = d.spy.get(idea.check_at)
    if near is not None and near >= short - idea.band:
        how = "bought back"
        sold_then, bought_then = quote("C", short, idea.check_at), quote("C", long, idea.check_at)
        if sold_then and sold_then[1] > 0:
            paid = sold_then[1]
            fees += fee(False, False)
        else:
            paid = value(short)  # not offered: it's settled at expiry
        if bought_then and bought_then[0] > 0:
            got = bought_then[0]
            fees += fee(False, True)
        else:
            got = value(long)  # nobody bid: it expires
    else:
        how, paid, got = "expired", value(short), value(long)
    return {
        "pnl": round((credit - paid + got) * 100 - fees, 2),
        "short": short, "long": long, "spot": spot, "move": round(move, 2),
        "credit": credit, "how": how, "fees": round(fees, 2),
    }  # fmt: skip


GAPS = 10  # minutes a session may lack (each taken as the minute before it, with no volume)

# Markets other than the S&P 500, each through its most traded US fund (not leveraged or inverse,
# and trading since before 2016), fixed on 2026-11-06 before any of their days was looked at:
# gold, silver, crude oil, natural gas, long and 7-10 year Treasuries, the dollar, the euro and
# the yen. On the exploring days oil's fund and the currencies' had their whole session (at most
# `GAPS` minutes without a trade) on 91%, 3%, 0% and 0% of days, under the 95% asked beforehand.
MARKETS = ("GLD", "SLV", "USO", "UNG", "TLT", "IEF", "UUP", "FXE", "FXY")


def fetch_markets(data_dir: Path, symbols=MARKETS, first: date = history.ALPACA_FROM,
                  last: date | None = None, keys=None, get=None, log=print) -> dict:  # fmt: skip
    """Each of `symbols`' minutes from Alpaca (the owner's keys, as the minute history fetches
    SPY's), from `first` to `last`, split-adjusted, into the minute history's Alpaca folder
    beside SPY's (out of the safe copy: Alpaca has them again). A symbol whose days through
    `last` are already saved is skipped. Returns the days saved, by symbol."""
    keys = keys or history.alpaca_keys()
    if keys is None:
        log("No Alpaca keys: set them up with spy0dte-history --alpaca-keys.")
        return {}
    last = last or datetime.now(ET).date()
    done = {}
    for symbol in symbols:
        saved = history.saved_days(data_dir, symbol, history.ALPACA)
        start = max(first, saved[-1]) if saved else first
        if saved and start >= last:
            done[symbol] = len(saved)
            continue
        begin = datetime.combine(start, time(0), tzinfo=ET)
        end = min(datetime.combine(last, time(23, 59), tzinfo=ET),
                  datetime.now(ET) - history.ALPACA_LATEST)  # fmt: skip
        extra = {"get": get} if get else {}
        for bars in history.alpaca_pages(symbol, begin, end, keys, adjustment="split", **extra):
            if bars:
                history.save_minutes(data_dir, symbol, bars, history.ALPACA)
        done[symbol] = len(history.saved_days(data_dir, symbol, history.ALPACA))
        log(f"{symbol}: {done[symbol]} days saved.")
    return done


def session_minutes(data_dir: Path, day: date, symbol: str = "SPY") -> list[list[float]] | None:
    """`symbol`'s session on `day`, a [open, high, low, close, volume] for each minute from 9:30
    to the close (4 PM, 1 PM on a half day), from the first source that reaches the close with
    at most `GAPS` minutes missing: Alpaca's minutes, and for SPY tastytrade's and the bot's own
    recording after them."""
    end = history.EARLY_CLOSE if history.early_close(day) else history.CLOSE
    length = end.hour * 60 + end.minute - (9 * 60 + 30)
    loads = [lambda: history.load_minutes(data_dir, symbol, day, history.ALPACA)]
    if symbol == "SPY":
        loads += [lambda: history.load_minutes(data_dir, "SPY", day),
                  lambda: history.own_minutes(data_dir, day)]  # fmt: skip
    for load in loads:
        rows: list[list[float] | None] = [None] * length
        for b in history.session(load()):
            start = b.start.astimezone(ET)
            i = start.hour * 60 + start.minute - (9 * 60 + 30)
            if 0 <= i < length:
                rows[i] = [b.open, b.high, b.low, b.close, b.volume]
        if rows[0] is None or rows[-1] is None or rows.count(None) > GAPS:
            continue
        for i, row in enumerate(rows):
            if row is None:
                close = rows[i - 1][3]
                rows[i] = [close, close, close, close, 0.0]
        return rows  # type: ignore[return-value]
    return None


def momentum_day(idea: Momentum, day: date, rows: list[list[float]],
                 before: list[list[float]], closes: list[float],
                 account: float | None = None) -> dict:  # fmt: skip
    """`idea` in one market on one day: `rows` its minutes, `before` the moves from the open of
    the `lookback` full days before it, `closes` the closes of the days before it, `account`
    what it's sized from (the idea's whole account unless given)."""
    account = account or idea.account
    if history.early_close(day):
        return _skipped("a half day")
    opened, last_close = rows[0][0], closes[-1]
    sigma = [statistics.fmean(moves[i] for moves in before) for i in range(len(rows))]
    volatility = statistics.stdev(b / a - 1 for a, b in pairwise(closes[-idea.lookback - 1 :]))
    if volatility <= 0:
        return _skipped("SPY's closes didn't move")
    shares = int(account * min(idea.max_leverage, idea.target / volatility) // opened)
    top, bottom = max(opened, last_close), min(opened, last_close)
    start = idea.first.hour * 60 + idea.first.minute - (9 * 60 + 30) - 1  # the candle ending then
    stop = idea.last.hour * 60 + idea.last.minute - (9 * 60 + 30) - 1
    looks = set(range(start, stop + 1, idea.every))
    weighed = volume = 0.0
    held, entry, gross, fees, sides = 0, 0.0, 0.0, 0.0, []

    def close_out(price: float) -> None:
        nonlocal gross, fees
        out = price - idea.slip * held
        gross += held * (out - entry) * shares
        if held > 0:
            fees += share_fee(out * shares, shares)

    for i, (_, high, low, close, size) in enumerate(rows):
        weighed += (high + low + close) / 3 * size
        volume += size
        if i not in looks:
            continue
        vwap = weighed / volume if volume else close
        upper, lower = top * (1 + sigma[i]), bottom * (1 - sigma[i])
        want = 1 if close > max(upper, vwap) else -1 if close < min(lower, vwap) else 0
        if want == held:
            continue
        price = rows[i + 1][0]  # the next minute's first trade
        if held:
            close_out(price)
        if want:
            entry = price + idea.slip * want
            if want < 0:
                fees += share_fee(entry * shares, shares)
            sides.append("long" if want > 0 else "short")
        held = want
    if held:
        close_out(rows[-1][3])
    if not sides:
        return _skipped("SPY stayed in its noise area")
    return {"pnl": round(gross - fees, 2), "trades": len(sides), "sides": sides,
            "shares": shares, "fees": round(fees, 2)}  # fmt: skip


def _saved(data_dir: Path, symbol: str) -> list[date]:
    """The days with `symbol`'s minutes saved (SPY's from any of its sources)."""
    if symbol == "SPY":
        return history.history_days(data_dir)
    return history.saved_days(data_dir, symbol, history.ALPACA)


def _one_market(data_dir: Path, days: list[date], idea: Momentum, symbol: str,
                account: float) -> dict[date, dict]:  # fmt: skip
    """`idea` in one market on each of `days` that has its whole session and enough days
    before it, each from the days before it only."""
    saved = [d for d in _saved(data_dir, symbol) if d <= days[-1]]
    begin = max(0, bisect.bisect_left(saved, days[0]) - 2 * idea.lookback)
    wanted, before, closes, out = set(days), [], [], {}
    for day in saved[begin:]:
        rows = session_minutes(data_dir, day, symbol)
        if rows is None:
            continue
        if day in wanted and len(before) == idea.lookback and len(closes) > idea.lookback:
            out[day] = momentum_day(idea, day, rows, before, closes, account)
        closes.append(rows[-1][3])
        if not history.early_close(day):
            opened = rows[0][0]
            before = [*before, [abs(row[3] / opened - 1) for row in rows]][-idea.lookback :]
    return out


def run_momentum(data_dir: Path, days: list[date], idea: Momentum) -> list[dict]:
    """`idea` on each of `days` that one of its markets can be tested on, in order: in one
    market, that market's day; in several, their sum, with each market's result."""
    if not days:
        return []
    account = idea.account / len(idea.symbols)
    found = {s: _one_market(data_dir, days, idea, s, account) for s in idea.symbols}
    if len(idea.symbols) == 1:
        only = found[idea.symbols[0]]
        return [{"day": str(d)} | only[d] for d in days if d in only]
    out = []
    for day in days:
        each = {s: found[s][day] for s in idea.symbols if day in found[s]}
        if not each:
            continue
        traded = {s: r for s, r in each.items() if "skipped" not in r}
        if not traded:
            why = {r["skipped"] for r in each.values()}
            out.append(
                {"day": str(day)}
                | _skipped(
                    "a half day" if why == {"a half day"} else "no market left its noise area"
                )
            )
            continue
        out.append({
            "day": str(day), "pnl": round(sum(r["pnl"] for r in traded.values()), 2),
            "trades": sum(r["trades"] for r in traded.values()),
            "fees": round(sum(r["fees"] for r in traded.values()), 2),
            "markets": {s: r["pnl"] for s, r in traded.items()},
        })  # fmt: skip
    return out


def run_indicator(data_dir: Path, days: list[date], idea: Indicator,
                  book_dir: Path | None = None) -> list[dict]:  # fmt: skip
    """`idea` on each of `days` with option prices (`option_minutes`), its indicators warmed up
    on the 10 days before (whatever folder they're in) and judged only from the first asked."""
    from spy0dte import indicator_search as search

    if not days:
        return []
    saved = history.history_days(data_dir)
    before = [d for d in saved if d < days[0]][-10:]
    d = search.days_of(data_dir, before + list(days), book_dir)
    if not d.days:
        return []
    sig = search.signals(d, idea.rule, dict(idea.settings), {})
    setup = search.Setup(idea.hours, idea.most, idea.with_vwap, idea.strike)
    chosen = search.entries(d, sig, setup, search.vwap(d))
    exits = search.EXITS.index((idea.target, idea.stop, idea.hold))
    results = search.outcomes(search.trade_paths(d, chosen, idea.strike))[:, exits]
    by_day: dict[int, list[float]] = {}
    for (day, _, _), pnl in zip(chosen, results, strict=True):
        if not math.isnan(pnl):
            by_day.setdefault(day, []).append(float(pnl))
    wanted = {str(x) for x in days}
    out = []
    for i, day in enumerate(d.days):
        if day not in wanted:
            continue
        if i in by_day:
            out.append({"day": day, "pnl": round(sum(by_day[i]), 2), "trades": len(by_day[i])})
        else:
            out.append({"day": day, "pnl": 0.0, "skipped": "no signal"})
    return out


def run_retest(data_dir: Path, days: list[date], idea: Retest,
               book_dir: Path | None = None) -> list[dict]:  # fmt: skip
    """`idea` on each of `days` with option prices (`option_minutes`): the day before's high and
    low from the daily history, never the day itself."""
    from spy0dte import indicator_search as search
    from spy0dte import retest_search as rs

    d = search.days_of(data_dir, list(days), book_dir)
    if not d.days:
        return []
    pattern = rs.Pattern(idea.level, idea.tf, idea.margin, idea.near, idea.window, idea.entry)
    known = rs.levels(d, rs.day_before(data_dir, d.days), idea.level)
    entries = rs.finds(d, pattern, known)
    picked = rs.chosen_for(d, entries, rs.Setup(idea.with_vwap, idea.most, idea.strike),
                           search.vwap(d))  # fmt: skip
    chosen = [entries[i] for i in picked]
    j = rs.EXITS.index((idea.stop, idea.target, idea.hold))
    results = rs.outcomes(d, chosen, idea.strike)[:, j] if chosen else []
    by_day: dict[int, list[float]] = {}
    for (day, _, _, _), pnl in zip(chosen, results, strict=True):
        if not math.isnan(pnl):
            by_day.setdefault(day, []).append(float(pnl))
    out = []
    for i, day in enumerate(d.days):
        if i in by_day:
            out.append({"day": day, "pnl": round(sum(by_day[i]), 2), "trades": len(by_day[i])})
        else:
            out.append({"day": day, "pnl": 0.0, "skipped": "no signal"})
    return out


def run_deans(data_dir: Path, days: list[date], idea: Deans,
              book_dir: Path | None = None) -> list[dict]:  # fmt: skip
    """`idea` on each of `days` with option prices (`option_minutes`): its indicators fresh
    each morning, the 30-minute trend seeded from the days before (the daily history)."""
    from spy0dte import deans
    from spy0dte import deans_search as ds
    from spy0dte import indicator_search as search

    d = search.days_of(data_dir, list(days), book_dir)
    if not d.days:
        return []
    trigger = idea.rule.get("trigger")
    rule = deans.Rule(ds.part_of(trigger) if trigger else None,
                      tuple(ds.part_of(p) for p in idea.rule["confirms"]))  # fmt: skip
    return ds.day_results(
        d, history._daily(data_dir), rule, idea.strike, idea.stop, ds.before_open(data_dir, d.days)
    )


def run_selling(data_dir: Path, days: list[date], idea: Selling,
                book_dir: Path | None = None) -> list[dict]:  # fmt: skip
    """`idea` from the first of `days` to the last: the options' prices from `book_dir` (the
    main folder) when SPY's are from another (the fresh years')."""
    from spy0dte import far_options as fo

    if not days:
        return []
    sale = fo.Sale(**dict(idea.sale))
    return fo.run(book_dir or data_dir, sale, min(days), max(days),
                  spy_dir=data_dir if book_dir else None)  # fmt: skip


def days_for(idea: Idea | Momentum | Indicator | Retest, data_dir: Path, span: tuple[date, date],
             book_dir: Path | None = None) -> list[date]:  # fmt: skip
    """The days `idea` can be tested on in `span`: for shares, every day with SPY's minutes;
    for options, the days with their prices too (`days_in`)."""
    if isinstance(idea, Momentum | Selling):
        return [d for d in history.history_days(data_dir) if span[0] <= d <= span[1]]
    return days_in(data_dir, span, book_dir)


def days_in(data_dir: Path, span: tuple[date, date], book_dir: Path | None = None) -> list[date]:
    """The minute history's days in `span` with the options' prices: ThetaData's (in
    `book_dir`, the main data folder) or the bot's own recording."""
    prices = book_dir or data_dir
    return [
        d for d in history.history_days(data_dir) if span[0] <= d <= span[1]
        and ((prices / thetadata.FOLDER / f"{d}.npz").exists()
             or (prices / "quotes" / f"{d}.csv").exists())
    ]  # fmt: skip


def run(data_dir: Path, days: list[date], idea: Idea | Momentum,
        book_dir: Path | None = None) -> list[dict]:  # fmt: skip
    """The idea on each day that has the prices, in order."""
    if isinstance(idea, Momentum):
        return run_momentum(data_dir, days, idea)
    if isinstance(idea, Indicator):
        return run_indicator(data_dir, days, idea, book_dir)
    if isinstance(idea, Retest):
        return run_retest(data_dir, days, idea, book_dir)
    if isinstance(idea, Deans):
        return run_deans(data_dir, days, idea, book_dir)
    if isinstance(idea, Selling):
        return run_selling(data_dir, days, idea, book_dir)
    out = []
    for day in days:
        d = load_day(data_dir, day, book_dir)
        if d is not None:
            out.append({"day": str(day)} | trade(d, idea))
    return out


def judged(results: list[dict], tried: int) -> dict:
    """The days added up and judged by the rule above (reward_risk._judged's cautious end)."""
    from spy0dte.reward_risk import _judged

    values = [r["pnl"] for r in results]
    traded = [r for r in results if "skipped" not in r]
    if not values:
        return {"days": 0, "trades": 0, "passed": False}
    found = _judged(values, tried)
    half = len(values) // 2
    halves = [statistics.fmean(part) if part else 0.0 for part in (values[:half], values[half:])]
    total = peak = drawdown = 0.0
    for v in values:
        total += v
        peak = max(peak, total)
        drawdown = min(drawdown, total - peak)
    months: dict[str, float] = {}
    for r in results:
        months[r["day"][:7]] = months.get(r["day"][:7], 0.0) + r["pnl"]
    found.update(
        tried=tried, trades=len(traded), total=round(total, 2),
        halves=[round(h, 2) for h in halves],
        won=round(sum(r["pnl"] > 0 for r in traded) / len(traded), 3) if traded else None,
        worst=round(min(values), 2), best=round(max(values), 2),
        max_drawdown=round(drawdown, 2),
        green_months=sum(v > 0 for v in months.values()), months=len(months),
        green_days=sum(v > 0 for v in values),
        green_a_month=round(sum(v > 0 for v in values) / len(months), 2),
        first=results[0]["day"], last=results[-1]["day"],
    )  # fmt: skip
    found["passed"] = bool(
        found["verdict"] == "helps" and min(halves) > 0 and len(traded) >= MIN_TRADES
    )
    return found


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _keep(path: Path, found: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1))


def _record(idea: Idea | Momentum, results: list[dict], tried: int) -> dict:
    return {
        "idea": json.loads(json.dumps(asdict(idea), default=str)),  # as it reads back
        "run_at": datetime.now(ET).isoformat(timespec="seconds"),
        "judged": judged(results, tried),
        "days": results,
    }


def _each(data_dir: Path, span: tuple[date, date]) -> dict:
    """Every idea on `span`'s days, recorded."""
    return {
        name: _record(idea, run(data_dir, days_for(idea, data_dir, span), idea), TRIED)
        for name, idea in IDEAS.items()
    }


def explore(data_dir: Path, log=print) -> dict:
    """Every idea on the exploring years, as often as wanted."""
    found = _each(data_dir, EXPLORE)
    _keep(data_dir / EXPLORE_FILE, found)
    for name, record in found.items():
        log(said(name, record["judged"], "the exploring years"))
    return found


def check(data_dir: Path, log=print) -> dict:
    """Each idea not yet checked, on the checking years, once: what's kept is never redone."""
    path = data_dir / CHECK_FILE
    kept = _read(path)
    for name, idea in IDEAS.items():
        if name in kept:
            log(f"{name} was checked on {kept[name]['run_at'][:10]}; a check is never redone.")
            continue
        days = days_for(idea, data_dir, CHECK)
        kept[name] = _record(idea, run(data_dir, days, idea), TRIED)
        _keep(path, kept)
        log(said(name, kept[name]["judged"], "the checking years"))
    return kept


def holdout(data_dir: Path, log=print) -> dict:
    """Each idea that passed its check, on the years kept apart, once."""
    from spy0dte import fresh_years

    path = data_dir / HOLDOUT_FILE
    kept, checked = _read(path), _read(data_dir / CHECK_FILE)
    passed = [n for n in IDEAS if checked.get(n, {}).get("judged", {}).get("passed")]
    if not passed:
        log("No idea has passed the checking years: nothing goes to the years kept apart.")
        return kept
    fresh = data_dir / fresh_years.FOLDER
    for name in passed:
        if name in kept:
            log(f"{name} was run on the years kept apart on {kept[name]['run_at'][:10]}: once.")
            continue
        days = days_for(IDEAS[name], fresh, HOLDOUT, book_dir=data_dir)
        results = run(fresh, days, IDEAS[name], book_dir=data_dir)
        kept[name] = _record(IDEAS[name], results, len(passed))
        _keep(path, kept)
        log(said(name, kept[name]["judged"], "the years kept apart"))
    return kept


def forward(data_dir: Path, log=print, fetch=None) -> dict:
    """Every idea on every day since `FORWARD_FROM`, from the bot's own recordings (and the
    markets other than SPY an idea trades, fetched first: `fetch_markets`): a record, not a
    verdict (rebuilt nightly)."""
    others = sorted({s for i in IDEAS.values() if isinstance(i, Momentum) for s in i.symbols}
                    - {"SPY"})  # fmt: skip
    if others:
        (fetch or fetch_markets)(data_dir, tuple(others), FORWARD_FROM, log=log)
    found = _each(data_dir, (FORWARD_FROM, date.max))
    _keep(data_dir / FORWARD_FILE, found)
    for name, record in found.items():
        log(said(name, record["judged"], "the days since"))
    return found


def said(name: str, found: dict, where: str) -> str:
    if not found.get("days"):
        return f"{name}: no days on {where} yet."
    verdict = "passes" if found["passed"] else "doesn't pass"
    low = "" if found.get("low") is None else f" (cautious end ${found['low']:.2f})"
    return (
        f"{name} on {where} ({found['days']} days, {found['first']} to {found['last']}): "
        f"{found['trades']} trades, ${found['total']:,.0f} in all, ${found['per_day']:.2f} a "
        f"day{low}, halves ${found['halves'][0]:.2f} and ${found['halves'][1]:.2f}, worst day "
        f"${found['worst']:,.0f}, largest drawdown ${found['max_drawdown']:,.0f}, "
        f"{found['green_months']} of {found['months']} months green: {verdict}."
    )


def load(data_dir: Path) -> dict:
    """What's kept, for the app: each stage's judgment, by idea."""
    out = {}
    for stage, path in (("explore", EXPLORE_FILE), ("check", CHECK_FILE),
                        ("holdout", HOLDOUT_FILE), ("forward", FORWARD_FILE)):  # fmt: skip
        out[stage] = {name: record["judged"] for name, record in _read(data_dir / path).items()}
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    stage = parser.add_mutually_exclusive_group()
    stage.add_argument("--explore", action="store_true", help="the exploring years (2023-2024)")
    stage.add_argument("--check", action="store_true", help="the checking years, once per idea")
    stage.add_argument("--holdout", action="store_true", help="2020-2022, once, if it passed")
    stage.add_argument("--forward", action="store_true", help="every day since (the default)")
    args = parser.parse_args()
    if args.explore:
        explore(args.data)
    elif args.check:
        check(args.data)
    elif args.holdout:
        holdout(args.data)
    else:
        forward(args.data)


if __name__ == "__main__":
    main()
