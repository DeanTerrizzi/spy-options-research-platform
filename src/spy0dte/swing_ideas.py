"""Thirty swing trades (2026-11-14, the owner: "come up with maybe 30 new strategies that are
swing trades (trades held for days) that can possibly make money. Do extensive research";
docs/SWING-IDEAS.md, its rules and sources written before any was tested).

Thirty published rules (`RULES`), each deciding at the day's close, traded at that close two
ways: as an option (the call or put nearest the money, the first expiration at least 28 days
out, rolled at 7 days left, bought at ThetaData's closing ask and sold at its bid) and in shares
($10,000 of SPY, a cent worse each way). Each trade is set against the same trade entered on
every day of the period and held as long (`chance`), and judged allowing for all 60
(`reward_risk._judged`). Explored on 2020-2022, checked once on 2023-2026-11-06; the decades of
the S&P 500's closes are described for the rules that need only closes. It only measures.

    uv run python -m spy0dte.swing_ideas --explore | --check | --decades
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from bisect import bisect_left
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

from spy0dte.models import ET

METHOD = 1  # raise when what's tested or kept changes
FOLDER = Path("research") / "swing-ideas"
DAILY_FILE = FOLDER / "daily.csv"
QUOTES_FILE = FOLDER / "quotes.json"
EXPLORE_FILE = FOLDER / "explore.json"
CHECK_FILE = FOLDER / "check.json"
DECADES_FILE = FOLDER / "decades.json"
EXPLORE = (date(2020, 1, 2), date(2022, 12, 30))
CHECK = (date(2023, 1, 3), date(2026, 11, 6))
MIN_TRADES = 20
DAYS_OUT = 28  # calendar days: the first expiration at least this far out
ROLL_AT = 7  # calendar days left: sold, and the next one bought
SHARES_WORTH = 10_000.0
SLIP = 0.01  # a share trade a cent worse each way
WAYS = ("option", "shares")


# --- the days ---


@dataclass
class Daily:
    """Day by day, oldest first; nan where a series has no value."""

    day: list[date]
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    tlt: np.ndarray
    vix_open: np.ndarray
    vix: np.ndarray
    vix3m: np.ndarray
    put_call: np.ndarray
    fed: frozenset[date] = field(default_factory=frozenset)

    def __len__(self) -> int:
        return len(self.day)

    def index(self, d: date) -> int:
        return bisect_left(self.day, d)


def _session(path: Path) -> tuple[float, float, float, float] | None:
    """A day's regular hours (9:30 to 4:00, New York time) from a minute file."""
    o = h = lo = c = None
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            t = datetime.fromisoformat(row["start"]).astimezone(ET).time()
            if not (9 * 60 + 30 <= t.hour * 60 + t.minute < 16 * 60):
                continue
            hi_, lw, cl = float(row["high"]), float(row["low"]), float(row["close"])
            o = float(row["open"]) if o is None else o
            h = hi_ if h is None else max(h, hi_)
            lo = lw if lo is None else min(lo, lw)
            c = cl
    return None if o is None else (o, h, lo, c)


def _minute_files(data_dir: Path, symbol: str) -> dict[date, Path]:
    """Alpaca's minutes: 2016-2022 from the fresh years' folder, 2023 on from the main one."""
    out = {}
    for folder in (data_dir / "history" / "fresh" / "history" / "alpaca" / symbol,
                   data_dir / "history" / "alpaca" / symbol):  # fmt: skip
        for p in sorted(folder.glob("*.csv")):
            out[date.fromisoformat(p.stem)] = p
    return out


def _cboe(data_dir: Path, name: str) -> dict[date, tuple[float, float]]:
    """Cboe's daily file: each day's (open, close)."""
    out = {}
    path = data_dir / "history" / "cboe" / f"{name}.csv"
    if not path.exists():
        return out
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            try:
                day = datetime.strptime(row["DATE"], "%m/%d/%Y").date()
                close = float(row.get("CLOSE") or row.get(name))
                out[day] = (float(row.get("OPEN") or close), close)
            except (KeyError, TypeError, ValueError):
                continue
    return out


def build_daily(data_dir: Path, log=print) -> int:
    """SPY's and TLT's sessions from the minutes, and each day's put/call volume from the
    chain, kept in DAILY_FILE. Returns the days kept."""
    from spy0dte.thetadata import CHAIN_FOLDER

    spy, tlt = _minute_files(data_dir, "SPY"), _minute_files(data_dir, "TLT")
    rows = []
    for n, day in enumerate(sorted(spy), 1):
        s = _session(spy[day])
        if s is None:
            continue
        t = _session(tlt[day]) if day in tlt else None
        pc = ""
        chain = data_dir / CHAIN_FOLDER / f"{day}.npz"
        if chain.exists():
            z = np.load(chain)
            calls = np.char.find(z["symbols"].astype(str), "C", 9) == 9
            put_volume, call_volume = z["volume"][~calls].sum(), z["volume"][calls].sum()
            pc = f"{put_volume / call_volume:.4f}" if call_volume else ""
        rows.append([str(day), *(f"{v:.4f}" for v in s), f"{t[3]:.4f}" if t else "", pc])
        if n % 250 == 0:
            log(f"  {n} days")
    path = data_dir / DAILY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["day", "open", "high", "low", "close", "tlt", "put_call"])
        w.writerows(rows)
    return len(rows)


def load_daily(data_dir: Path) -> Daily:
    from spy0dte.trend_why import EVENTS

    days, cols = [], {k: [] for k in ("open", "high", "low", "close", "tlt", "put_call")}
    with open(data_dir / DAILY_FILE, newline="") as f:
        for row in csv.DictReader(f):
            days.append(date.fromisoformat(row["day"]))
            for k in cols:
                cols[k].append(float(row[k]) if row[k] else math.nan)
    vix, vix3m = _cboe(data_dir, "VIX"), _cboe(data_dir, "VIX3M")
    nan = (math.nan, math.nan)
    return Daily(
        days, *(np.array(cols[k]) for k in ("open", "high", "low", "close", "tlt")),
        np.array([vix.get(d, nan)[0] for d in days]), np.array([vix.get(d, nan)[1] for d in days]),
        np.array([vix3m.get(d, nan)[1] for d in days]), np.array(cols["put_call"]),
        frozenset(EVENTS["fed"]),
    )  # fmt: skip


def spx_daily(data_dir: Path) -> Daily:
    """The S&P 500's closes since 1975 (Cboe's), with VIX's: for the decades' description."""
    spx, vix = _cboe(data_dir, "SPX"), _cboe(data_dir, "VIX")
    days = sorted(spx)
    close = np.array([spx[d][1] for d in days])
    blank = np.full(len(days), math.nan)
    nan = (math.nan, math.nan)
    return Daily(days, blank, blank, blank, close, blank,
                 np.array([vix.get(d, nan)[0] for d in days]),
                 np.array([vix.get(d, nan)[1] for d in days]), blank, blank)  # fmt: skip


# --- indicators, each value from closes up to its own day ---


def sma(x: np.ndarray, n: int) -> np.ndarray:
    """The simple average of the last `n` values; nan where any of them is missing."""
    out = np.full(len(x), math.nan)
    if len(x) >= n:
        missing = np.isnan(x)
        c = np.cumsum(np.insert(np.where(missing, 0.0, x), 0, 0.0))
        gaps = np.cumsum(np.insert(missing, 0, False))
        whole = (gaps[n:] - gaps[:-n]) == 0
        out[n - 1 :] = np.where(whole, (c[n:] - c[:-n]) / n, math.nan)
    return out


def ema(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), math.nan)
    k, value = 2 / (n + 1), math.nan
    for i, v in enumerate(x):
        if math.isnan(v):
            continue
        value = v if math.isnan(value) else value + k * (v - value)
        out[i] = value
    return out


def rsi(x: np.ndarray, n: int) -> np.ndarray:
    """Wilder's RSI."""
    out = np.full(len(x), math.nan)
    gain = loss = 0.0
    for i in range(1, len(x)):
        d = x[i] - x[i - 1]
        if math.isnan(d):
            continue
        g, lo = max(d, 0.0), max(-d, 0.0)
        if i <= n:
            gain, loss = gain + g / n, loss + lo / n
            if i < n:
                continue
        else:
            gain, loss = (gain * (n - 1) + g) / n, (loss * (n - 1) + lo) / n
        out[i] = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)
    return out


def rolling_std(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), math.nan)
    for i in range(n - 1, len(x)):
        out[i] = float(np.std(x[i - n + 1 : i + 1]))  # Bollinger's: the population's
    return out


def adx(h: np.ndarray, lo: np.ndarray, c: np.ndarray, n: int = 14):
    """Wilder's ADX, +DI and -DI."""
    size = len(c)
    plus, minus, out = (np.full(size, math.nan) for _ in range(3))
    tr_s = p_s = m_s = 0.0
    dx_values: list[float] = []
    adx_value = math.nan
    for i in range(1, size):
        up, down = h[i] - h[i - 1], lo[i - 1] - lo[i]
        pdm = up if up > down and up > 0 else 0.0
        mdm = down if down > up and down > 0 else 0.0
        tr = max(h[i] - lo[i], abs(h[i] - c[i - 1]), abs(lo[i] - c[i - 1]))
        if math.isnan(tr):
            continue
        if i <= n:
            tr_s, p_s, m_s = tr_s + tr, p_s + pdm, m_s + mdm
            if i < n:
                continue
        else:
            tr_s, p_s, m_s = tr_s - tr_s / n + tr, p_s - p_s / n + pdm, m_s - m_s / n + mdm
        if tr_s == 0:
            continue
        plus[i], minus[i] = 100 * p_s / tr_s, 100 * m_s / tr_s
        total = plus[i] + minus[i]
        dx = 0.0 if total == 0 else 100 * abs(plus[i] - minus[i]) / total
        if math.isnan(adx_value):
            dx_values.append(dx)
            if len(dx_values) == n:
                adx_value = statistics.fmean(dx_values)
        else:
            adx_value = (adx_value * (n - 1) + dx) / n
        out[i] = adx_value
    return out, plus, minus


def _rank_top(x: np.ndarray, i: int, window: int, share: float) -> bool:
    """Whether x[i] is in the top `share` of the `window` values up to and including it."""
    past = x[max(0, i - window + 1) : i + 1]
    past = past[~np.isnan(past)]
    if len(past) < window * 0.9 or math.isnan(x[i]):
        return False
    return x[i] >= np.quantile(past, 1 - share)


# --- the rules ---


@dataclass(frozen=True)
class Trade:
    entry: int  # day indexes: bought (or sold short) at this day's close
    exit: int  # and closed at this day's close
    side: int  # +1 long, -1 short


class Book:
    """The indicators every rule reads, computed once."""

    def __init__(self, d: Daily) -> None:
        c = d.close
        self.d = d
        self.sma5, self.sma10, self.sma20 = sma(c, 5), sma(c, 10), sma(c, 20)
        self.sma50, self.sma200 = sma(c, 50), sma(c, 200)
        self.rsi2, self.rsi4, self.rsi21 = rsi(c, 2), rsi(c, 4), rsi(c, 21)
        sd = rolling_std(c, 20)
        self.lower, self.upper = self.sma20 - 2 * sd, self.sma20 + 2 * sd
        width = self.upper - self.lower
        with np.errstate(invalid="ignore", divide="ignore"):
            self.pct_b = (c - self.lower) / width
            self.ibs = (c - d.low) / (d.high - d.low)
        macd = ema(c, 12) - ema(c, 26)
        self.macd, self.signal = macd, ema(macd, 9)
        self.adx, self.plus_di, self.minus_di = adx(d.high, d.low, c, 14)
        self.vix_sma10 = sma(d.vix, 10)
        self.vix_rsi2 = rsi(d.vix, 2)
        with np.errstate(invalid="ignore", divide="ignore"):
            ret = np.diff(np.log(c), prepend=math.nan)
        self.ret5 = np.full(len(c), math.nan)
        self.ret5[5:] = c[5:] / c[:-5] - 1
        rv = np.full(len(c), math.nan)
        for i in range(20, len(c)):
            rv[i] = float(np.std(ret[i - 19 : i + 1], ddof=1)) * math.sqrt(252) * 100
        self.rv20 = rv
        self.vrp = d.vix**2 - rv**2
        self.pc10 = sma(d.put_call, 10)
        self.month_end = [i + 1 == len(d.day) or d.day[i + 1].month != d.day[i].month
                          for i in range(len(d.day))]  # fmt: skip


def _scan(b: Book, first: int, last: int, enter: Callable[[int], int],
          leave: Callable[[int, Trade], bool]) -> list[Trade]:  # fmt: skip
    """One position at a time: `enter(i)` says at day i's close whether to buy (+1), sell short
    (-1) or neither (0); `leave(i, open)` at each later close whether to close. Still open on
    `last`, it's closed there."""
    trades, held = [], None
    for i in range(first, last + 1):
        if held is not None:
            if i == last or leave(i, held):
                trades.append(Trade(held.entry, i, held.side))
                held = None
            continue
        if i < last and (side := enter(i)):
            held = Trade(i, -1, side)
    return trades


def _ok(*values) -> bool:
    return not any(v is None or (isinstance(v, float) and math.isnan(v)) for v in values)


def _rules() -> dict[str, Callable[[Book, int, int], list[Trade]]]:
    def above(b, i):
        return _ok(b.sma200[i]) and b.d.close[i] > b.sma200[i]

    def held_for(n):
        return lambda i, t: i - t.entry >= n

    def three_day_high_low(b, f, la):
        d = b.d

        def enter(i):
            if i < 3 or not above(b, i) or not _ok(b.sma5[i], d.high[i]) or d.close[i] >= b.sma5[i]:
                return 0
            lower = all(d.high[k] < d.high[k - 1] and d.low[k] < d.low[k - 1]
                        for k in (i, i - 1, i - 2))  # fmt: skip
            return 1 if lower else 0

        return _scan(b, f, la, enter, lambda i, t: d.close[i] > b.sma5[i])

    def rsi_25_75(b, f, la):
        return _scan(b, f, la, lambda i: int(above(b, i) and b.rsi4[i] < 25),
                     lambda i, t: b.rsi4[i] > 55)  # fmt: skip

    def r3(b, f, la):
        def enter(i):
            if i < 3 or not above(b, i) or not _ok(b.rsi2[i - 3]):
                return 0
            r = b.rsi2
            falling = r[i] < r[i - 1] < r[i - 2] < r[i - 3]
            return int(falling and r[i - 2] < 60 and r[i] < 10)

        return _scan(b, f, la, enter, lambda i, t: b.rsi2[i] > 70)

    def percent_b(b, f, la):
        def enter(i):
            return int(i >= 2 and above(b, i) and all(_ok(b.pct_b[k]) and b.pct_b[k] < 0.2
                                                      for k in (i, i - 1, i - 2)))  # fmt: skip

        return _scan(b, f, la, enter, lambda i, t: b.pct_b[i] > 0.8)

    def multiple_days_down(b, f, la):
        c = b.d.close

        def enter(i):
            if i < 5 or not above(b, i) or c[i] >= b.sma5[i]:
                return 0
            return int(sum(c[k] < c[k - 1] for k in range(i - 4, i + 1)) >= 4)

        return _scan(b, f, la, enter, lambda i, t: c[i] > b.sma5[i])

    def cumulative_rsi(b, f, la):
        return _scan(b, f, la,
                     lambda i: int(i >= 1 and above(b, i) and b.rsi2[i] + b.rsi2[i - 1] < 35),
                     lambda i, t: b.rsi2[i] > 65)  # fmt: skip

    def vix_stretch(b, f, la):
        v = b.d.vix

        def enter(i):
            return int(i >= 2 and above(b, i) and all(
                _ok(v[k], b.vix_sma10[k]) and v[k] >= 1.05 * b.vix_sma10[k]
                for k in (i, i - 1, i - 2)))  # fmt: skip

        return _scan(b, f, la, enter, lambda i, t: b.rsi2[i] > 65)

    def vix_rsi(b, f, la):
        d = b.d

        def enter(i):
            return int(i >= 1 and above(b, i) and _ok(b.vix_rsi2[i], d.vix_open[i], d.vix[i - 1])
                       and b.vix_rsi2[i] > 90 and d.vix_open[i] > d.vix[i - 1]
                       and b.rsi2[i] < 30)  # fmt: skip

        return _scan(b, f, la, enter, lambda i, t: b.rsi2[i] > 65)

    def rsi2_short(b, f, la):
        c = b.d.close

        def enter(i):
            return -1 if _ok(b.sma200[i]) and c[i] < b.sma200[i] and b.rsi2[i] > 90 else 0

        return _scan(b, f, la, enter, lambda i, t: c[i] < b.sma5[i])

    def ibs_rsi(b, f, la):
        c = b.d.close
        return _scan(b, f, la,
                     lambda i: int(_ok(b.ibs[i], b.rsi21[i]) and b.ibs[i] < 0.25
                                   and b.rsi21[i] < 45),
                     lambda i, t: c[i] > c[i - 1])  # fmt: skip

    def down_three(b, f, la):
        c = b.d.close
        return _scan(b, f, la,
                     lambda i: int(i >= 3 and c[i] < c[i - 1] < c[i - 2] < c[i - 3]),
                     lambda i, t: c[i] > c[i - 1])  # fmt: skip

    def turnaround_tuesday(b, f, la):
        c, days = b.d.close, b.d.day

        def enter(i):
            monday = days[i].weekday() == 0 and i >= 1 and days[i - 1].weekday() == 4
            return int(monday and c[i] <= c[i - 1] * 0.99)

        return _scan(b, f, la, enter, held_for(1))

    def bad_week(b, f, la):
        def enter(i):
            past = b.ret5[max(0, i - 251) : i + 1]
            past = past[~np.isnan(past)]
            if len(past) < 200 or math.isnan(b.ret5[i]):
                return 0
            return int(b.ret5[i] <= np.quantile(past, 0.2))

        return _scan(b, f, la, enter, held_for(5))

    def bollinger_lower(b, f, la):
        c = b.d.close
        return _scan(b, f, la, lambda i: int(_ok(b.lower[i]) and c[i] < b.lower[i]),
                     lambda i, t: c[i] > b.sma20[i])  # fmt: skip

    def golden_cross(b, f, la):
        return _scan(b, f, la, lambda i: int(_ok(b.sma200[i]) and b.sma50[i] > b.sma200[i]),
                     lambda i, t: b.sma50[i] < b.sma200[i])  # fmt: skip

    def monthly(b, f, la, want: Callable[[int], int]):
        """Decided at each month's last close for the next month."""
        trades, held = [], None
        for i in range(f, la + 1):
            if held is not None and (i == la or (b.month_end[i] and want(i) != held.side)):
                trades.append(Trade(held.entry, i, held.side))
                held = None
            if held is None and i < la and b.month_end[i] and (side := want(i)):
                held = Trade(i, -1, side)
        return trades

    def month_closes(b, i, n):
        """The last `n` month-end closes up to day i, oldest first."""
        out, k = [], i
        while k >= 0 and len(out) < n:
            if b.month_end[k]:
                out.append(b.d.close[k])
            k -= 1
        return out[::-1]

    def faber(b, f, la):
        def want(i):
            closes = month_closes(b, i, 10)
            return int(len(closes) == 10 and b.d.close[i] > statistics.fmean(closes))

        return monthly(b, f, la, want)

    def year_back(b, i):
        """The day index about 12 months before day i."""
        target = b.d.day[i] - timedelta(days=365)
        k = b.d.index(target)
        return k if 0 <= k < i else None

    def tsmom(b, f, la):
        def want(i):
            k = year_back(b, i)
            if k is None:
                return 0
            return 1 if b.d.close[i] > b.d.close[k] else -1

        return monthly(b, f, la, want)

    def new_high(b, f, la):
        c = b.d.close
        return _scan(b, f, la, lambda i: int(i >= 252 and c[i] >= np.max(c[i - 251 : i + 1])),
                     held_for(20))  # fmt: skip

    def macd_trend(b, f, la):
        m, s = b.macd, b.signal
        return _scan(b, f, la,
                     lambda i: int(i >= 1 and above(b, i) and m[i - 1] <= s[i - 1] and m[i] > s[i]),
                     lambda i, t: m[i] < s[i])  # fmt: skip

    def turtle(b, f, la):
        c = b.d.close

        def enter(i):
            if i < 56:
                return 0
            if c[i] > np.max(c[i - 55 : i]):
                return 1
            return -1 if c[i] < np.min(c[i - 55 : i]) else 0

        def leave(i, t):
            if t.side > 0:
                return c[i] < np.min(c[i - 20 : i])
            return c[i] > np.max(c[i - 20 : i])

        return _scan(b, f, la, enter, leave)

    def dual(b, f, la):
        def want(i):
            k = year_back(b, i)
            t = b.d.tlt
            if k is None or not _ok(t[i], t[k]):
                return 0
            spy = b.d.close[i] / b.d.close[k] - 1
            return int(spy > 0 and spy > t[i] / t[k] - 1)

        return monthly(b, f, la, want)

    def adx_trend(b, f, la):
        return _scan(b, f, la,
                     lambda i: int(_ok(b.adx[i]) and b.adx[i] > 25
                                   and b.plus_di[i] > b.minus_di[i]),
                     lambda i, t: b.plus_di[i] < b.minus_di[i])  # fmt: skip

    def fed_days(b):
        return sorted(b.d.index(x) for x in b.d.fed if b.d.index(x) < len(b.d)
                      and b.d.day[b.d.index(x)] == x)  # fmt: skip

    def fomc_drift(b, f, la):
        decisions = set(fed_days(b))
        return _scan(b, f, la, lambda i: int(i + 1 in decisions), held_for(1))

    def fomc_cycle(b, f, la):
        decisions = fed_days(b)
        hold = set()  # the days whose return is held (close before to close)
        for k, day0 in enumerate(decisions):
            resets = decisions[k + 1] - 1 if k + 1 < len(decisions) else len(b.d)
            for lo_, hi_ in ((-1, 3), (9, 13), (19, 23), (29, 33)):
                hold.update(j for j in range(day0 + lo_, day0 + hi_ + 1) if 0 <= j < resets
                            or j == day0 - 1)  # fmt: skip
        return _scan(b, f, la, lambda i: int(i + 1 in hold), lambda i, t: i + 1 not in hold)

    def santa(b, f, la):
        days = b.d.day

        def enter(i):
            if days[i].month != 12:
                return 0
            left = [k for k in range(i + 1, min(i + 8, len(days))) if days[k].year == days[i].year]
            return int(len(left) == 5)

        def leave(i, t):
            return (
                days[i].month == 1
                and sum(1 for k in range(t.entry + 1, i + 1) if days[k].year == days[i].year) >= 2
            )

        return _scan(b, f, la, enter, leave)

    def halloween(b, f, la):
        days = b.d.day
        return _scan(b, f, la, lambda i: int(b.month_end[i] and days[i].month == 10),
                     lambda i, t: b.month_end[i] and days[i].month == 4)  # fmt: skip

    def vix_contango(b, f, la):
        v, v3 = b.d.vix, b.d.vix3m
        return _scan(b, f, la, lambda i: int(_ok(v[i], v3[i]) and v[i] < v3[i]),
                     lambda i, t: not (v[i] < v3[i]))  # fmt: skip

    def low_volatility(b, f, la):
        def want(i):
            if not b.month_end[i]:
                return 0
            ends = [k for k in range(i, max(-1, i - 320), -1) if b.month_end[k]][:14]
            if len(ends) < 14:
                return 0
            vols = []
            for a, z in pairwise_months(ends):
                r = np.diff(np.log(b.d.close[a : z + 1]))
                vols.append(float(np.std(r, ddof=1)))
            return int(vols[0] < statistics.median(vols[1:]))

        return monthly(b, f, la, want)

    def pairwise_months(ends):
        """Each month as (its first day's index - 1, its last day's index), newest first."""
        return [(ends[k + 1], ends[k]) for k in range(len(ends) - 1)]

    def put_call_high(b, f, la):
        return _scan(b, f, la, lambda i: int(_rank_top(b.pc10, i, 252, 0.10)), held_for(20))

    def vrp_high(b, f, la):
        return _scan(b, f, la, lambda i: int(_rank_top(b.vrp, i, 252, 0.20)), held_for(21))

    return {
        "three-day-high-low": three_day_high_low, "rsi-25-75": rsi_25_75, "r3": r3,
        "percent-b": percent_b, "multiple-days-down": multiple_days_down,
        "cumulative-rsi": cumulative_rsi, "vix-stretch": vix_stretch, "vix-rsi": vix_rsi,
        "rsi2-short": rsi2_short, "ibs-rsi": ibs_rsi, "down-three": down_three,
        "turnaround-tuesday": turnaround_tuesday, "bad-week": bad_week,
        "bollinger-lower": bollinger_lower, "golden-cross": golden_cross,
        "faber-10-month": faber, "tsmom-12": tsmom, "new-high": new_high,
        "macd-trend": macd_trend, "turtle-55": turtle, "dual-momentum": dual,
        "adx-trend": adx_trend, "fomc-drift": fomc_drift, "fomc-cycle": fomc_cycle,
        "santa-claus": santa, "halloween": halloween, "vix-contango": vix_contango,
        "low-volatility": low_volatility, "put-call-high": put_call_high, "vrp-high": vrp_high,
    }  # fmt: skip


RULES = _rules()
TRIED = len(RULES) * len(WAYS)
# Rules that need more than closes (and VIX): not described on the decades.
NEEDS_MORE = ("three-day-high-low", "ibs-rsi", "adx-trend", "dual-momentum", "fomc-drift",
              "fomc-cycle", "vix-contango", "put-call-high")  # fmt: skip


# --- the options' prices ---


def _expiry(symbol: str) -> date:
    return date(2000 + int(symbol[3:5]), int(symbol[5:7]), int(symbol[7:9]))


def _strike(symbol: str) -> float:
    return int(symbol[10:]) / 1000


def chosen(symbols: list[str], day: date, spot: float, right: str) -> str | None:
    """The option a trade buys: `right` at the strike nearest `spot`, in the first expiration at
    least `DAYS_OUT` days after `day`."""
    expiries = sorted({_expiry(s) for s in symbols if s[9] == right})
    later = [e for e in expiries if (e - day).days >= DAYS_OUT]
    if not later:
        return None
    tag = later[0].strftime("%y%m%d")
    mine = [s for s in symbols if s[3:9] == tag and s[9] == right]
    return min(mine, key=lambda s: (abs(_strike(s) - spot), _strike(s))) if mine else None


def build_quotes(data_dir: Path, d: Daily, log=print) -> int:
    """Every option a trade could buy (each day's chosen call and put) and its closing bid and
    ask on every day it's quoted, from the chain: QUOTES_FILE."""
    from spy0dte.thetadata import CHAIN_FOLDER

    folder = data_dir / CHAIN_FOLDER
    days = [x for x in d.day if (folder / f"{x}.npz").exists()]
    picks: dict[str, dict[str, str]] = {}
    for n, day in enumerate(days, 1):
        z = np.load(folder / f"{day}.npz")
        ok = (z["bid"] > 0) & (z["ask"] > 0)
        symbols = [str(s) for s in z["symbols"][ok]]
        spot = d.close[d.index(day)]
        picks[str(day)] = {r: chosen(symbols, day, spot, r) for r in ("C", "P")}
        if n % 250 == 0:
            log(f"  chosen on {n} of {len(days)} days")
    wanted = {s for p in picks.values() for s in p.values() if s}
    quotes: dict[str, dict[str, list[float]]] = {s: {} for s in wanted}
    for n, day in enumerate(days, 1):
        z = np.load(folder / f"{day}.npz")
        symbols = z["symbols"].astype(str)
        for k in np.nonzero(np.isin(symbols, list(wanted)))[0]:
            bid, ask = float(z["bid"][k]), float(z["ask"][k])
            if ask > 0:
                quotes[str(symbols[k])][str(day)] = [round(bid, 2), round(ask, 2)]
        if n % 250 == 0:
            log(f"  quoted on {n} of {len(days)} days")
    path = data_dir / QUOTES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"picks": picks, "quotes": quotes}))
    return len(wanted)


class Options:
    def __init__(self, data_dir: Path) -> None:
        kept = json.loads((data_dir / QUOTES_FILE).read_text())
        self.picks, self.quotes = kept["picks"], kept["quotes"]

    def pick(self, day: date, side: int) -> str | None:
        return (self.picks.get(str(day)) or {}).get("C" if side > 0 else "P")

    def quote(self, symbol: str, day: date) -> tuple[float, float] | None:
        q = self.quotes.get(symbol, {}).get(str(day))
        return None if q is None else (q[0], q[1])


def option_trade(o: Options, d: Daily, t: Trade) -> float | None:
    """One contract: bought at the entry close's ask, rolled at `ROLL_AT` days left, sold at the
    exit close's bid, after tastytrade's fees. None if the entry can't be bought."""
    from spy0dte.the_one import fee

    day = d.day[t.entry]
    symbol = o.pick(day, t.side)
    q = o.quote(symbol, day) if symbol else None
    if q is None or q[1] <= 0:
        return None
    pnl = -q[1] * 100 - fee(True, False)
    for i in range(t.entry + 1, t.exit + 1):
        now = d.day[i]
        last = i == t.exit
        if not last and (_expiry(symbol) - now).days > ROLL_AT:
            continue
        bid = _bid(o, d, symbol, i, t.exit)
        pnl += bid * 100 - fee(False, True)
        if last:
            return pnl
        symbol = o.pick(now, t.side)
        q = o.quote(symbol, now) if symbol else None
        if q is None or q[1] <= 0:
            return pnl  # nothing to roll into: out
        pnl += -q[1] * 100 - fee(True, False)
    return pnl


def _bid(o: Options, d: Daily, symbol: str, i: int, last: int) -> float:
    """The bid at day i's close; if the option wasn't quoted then, the next day's it was (up to
    three), else what it's worth at that close."""
    for k in range(i, min(i + 4, len(d))):
        q = o.quote(symbol, d.day[k])
        if q is not None:
            return q[0]
    spot = d.close[i]
    strike = _strike(symbol)
    return max(spot - strike, 0.0) if symbol[9] == "C" else max(strike - spot, 0.0)


def share_trade(d: Daily, t: Trade) -> float:
    """$10,000 of SPY at the entry close, a cent worse each way, fees on the sale."""
    from spy0dte.the_one import share_fee

    entry, exit_ = d.close[t.entry], d.close[t.exit]
    shares = SHARES_WORTH / entry
    gross = t.side * (exit_ - entry) * shares - 2 * SLIP * shares
    sold_at = exit_ if t.side > 0 else entry
    return gross - share_fee(sold_at * shares, int(shares))


# --- judged ---


class Chance:
    """The same trade entered on every day of a period and held as long: its average result,
    by way, side and days held."""

    def __init__(self, d: Daily, o: Options | None, first: int, last: int) -> None:
        self.d, self.o, self.first, self.last = d, o, first, last
        self._kept: dict[tuple, float | None] = {}

    def __call__(self, way: str, side: int, held: int) -> float | None:
        key = (way, side, held)
        if key not in self._kept:
            values = []
            for s in range(self.first, self.last - held + 1):
                t = Trade(s, s + held, side)
                v = option_trade(self.o, self.d, t) if way == "option" else share_trade(self.d, t)
                if v is not None:
                    values.append(v)
            self._kept[key] = statistics.fmean(values) if values else None
        return self._kept[key]


def judge_rule(name: str, way: str, trades: list[Trade], d: Daily, o: Options | None,
               chance: Chance, tried: int) -> dict:  # fmt: skip
    from spy0dte.reward_risk import _judged

    results, against, kept = [], [], []
    for t in trades:
        v = option_trade(o, d, t) if way == "option" else share_trade(d, t)
        base = chance(way, t.side, t.exit - t.entry)
        if v is None or base is None:
            continue
        results.append(v)
        against.append(v - base)
        kept.append(t)
    row: dict = {"rule": name, "way": way, "trades": len(results)}
    if not results:
        return row | {"passed": False}
    half = len(results) // 2
    halves = [sum(results[:half]), sum(results[half:])]
    beat = _judged(against, tried)
    years: dict[str, float] = {}
    for t, v in zip(kept, results, strict=True):
        years[str(d.day[t.entry].year)] = years.get(str(d.day[t.entry].year), 0.0) + v
    row |= {
        "total": round(sum(results), 2),
        "a_trade": round(statistics.fmean(results), 2),
        "won": round(sum(v > 0 for v in results) / len(results), 3),
        "worst": round(min(results), 2),
        "best": round(max(results), 2),
        "held_days": round(statistics.median(t.exit - t.entry for t in kept), 1),
        "longs": sum(t.side > 0 for t in kept),
        "halves": [round(h, 2) for h in halves],
        "against_chance": beat,
        "years": {y: round(v, 2) for y, v in sorted(years.items())},
    }
    row["passed"] = bool(beat["verdict"] == "helps" and min(halves) > 0
                         and len(results) >= MIN_TRADES)  # fmt: skip
    return row


def run_period(data_dir: Path, span: tuple[date, date], names: list[str], log=print) -> dict:
    d = load_daily(data_dir)
    o = Options(data_dir)
    b = Book(d)
    first, last = d.index(span[0]), d.index(span[1] + timedelta(days=1)) - 1
    chance = Chance(d, o, first, last)
    rows = []
    for name in names:
        trades = RULES[name](b, first, last)
        for way in WAYS:
            rows.append(judge_rule(name, way, trades, d, o, chance, TRIED))
        log(f"  {name}: {len(trades)} trades")
    return {"first": str(d.day[first]), "last": str(d.day[last]), "tried": TRIED,
            "rules": rows, "passed": [[r["rule"], r["way"]] for r in rows if r["passed"]],
            "method": METHOD}  # fmt: skip


def explore(data_dir: Path, log=print) -> dict:
    if not (data_dir / DAILY_FILE).exists():
        log("Building SPY's days...")
        build_daily(data_dir, log)
    if not (data_dir / QUOTES_FILE).exists():
        log("Gathering the options' closing quotes...")
        build_quotes(data_dir, load_daily(data_dir), log)
    found = run_period(data_dir, EXPLORE, list(RULES), log)
    (data_dir / EXPLORE_FILE).write_text(json.dumps(found, indent=1))
    return found


def check(data_dir: Path, log=print) -> dict:
    """The rules and ways that passed the explore, once, on the checking days."""
    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run ({path}); it's never run again.")
    explored = json.loads((data_dir / EXPLORE_FILE).read_text())
    passed = explored["passed"]
    found: dict = {"checked": passed, "method": METHOD}
    if passed:
        names = sorted({r for r, _ in passed})
        ran = run_period(data_dir, CHECK, names, log)
        rows = [r for r in ran["rules"] if [r["rule"], r["way"]] in passed]
        found |= {"first": ran["first"], "last": ran["last"], "rules": rows,
                  "passed": [[r["rule"], r["way"]] for r in rows if r["passed"]]}  # fmt: skip
    path.write_text(json.dumps(found, indent=1))
    return found


def decades(data_dir: Path, log=print) -> dict:
    """Described: each rule that needs only closes (and VIX), on the S&P 500's closes since
    1975, by decade, before costs: the average trade in percent, and against chance."""
    d = spx_daily(data_dir)
    b = Book(d)
    out = {}
    for name, rule in RULES.items():
        if name in NEEDS_MORE:
            continue
        trades = rule(b, 0, len(d) - 1)
        moves = [t.side * (d.close[t.exit] / d.close[t.entry] - 1) * 100 for t in trades]
        drift = {}
        by: dict[str, list[float]] = {}
        for t, m in zip(trades, moves, strict=True):
            held = t.exit - t.entry
            if (t.side, held) not in drift:
                c = d.close
                drift[(t.side, held)] = (
                    statistics.fmean(t.side * (c[held:] / c[:-held] - 1) * 100) if held else 0.0
                )
            by.setdefault(f"{d.day[t.entry].year // 10 * 10}s", []).append(
                m - drift[(t.side, held)]
            )
        out[name] = {
            "trades": len(trades),
            "a_trade": round(statistics.fmean(moves), 3) if moves else None,
            "against_chance": round(statistics.fmean(
                [v for vs in by.values() for v in vs]), 3) if moves else None,
            "by_decade": {k: [len(v), round(statistics.fmean(v), 3)]
                          for k, v in sorted(by.items())},
        }  # fmt: skip
        log(f"  {name}: {len(trades)} trades")
    (data_dir / DECADES_FILE).write_text(json.dumps(out, indent=1))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--decades", action="store_true")
    args = parser.parse_args()
    if args.explore:
        found = explore(args.data)
        print(f"passed: {found['passed']}")
    if args.check:
        print(f"passed: {check(args.data).get('passed')}")
    if args.decades:
        decades(args.data)


if __name__ == "__main__":
    main()
