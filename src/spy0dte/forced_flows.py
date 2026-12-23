"""Forced flows: trades someone has to make at a known time, whatever the price
(docs/FORCED-FLOWS.md, its plan written first; 2026-12-22, the owner: "extensive research on this
bot ... possibly find an edge"). Two published rules, exactly as written, each checked once on the
days after its paper's own data:

- `rebalancing` (Harvey, Mazzoleni and Melone, "The Unintended Consequences of Rebalancing", 2026
  version): funds that hold 60% stocks and 40% bonds sell stocks after they've outrun bonds and buy
  them after they've lagged. `positions` is their front-running rule: the average of minus the
  Threshold signal over 1.5% and the Calendar signal's sign round the end of a month, held long
  SPY against short IEF (or the other way) from one 3:56 PM to the next.
- `month-end` (Hartley and Schwarz, "Predictable End-of-Month Treasury Returns", 2019): the 10-year
  Treasury (IEF) held for a month's last three trading days.

`replicate` runs the first on its paper's own days, from the S&P 500's closes and the 10-year yield,
settles which reading of the paper's appendix is right from its table of the signals themselves, and
the check refuses to run unless the result comes near the paper's numbers. `explore` asks at what
time of the next day the rebalancing move comes. `check` runs once and keeps what it found. It only
measures: nothing here trades.

    uv run python -m spy0dte.forced_flows --fetch      # SPY, IEF and TLT's prices (Alpaca)
    uv run python -m spy0dte.forced_flows --replicate | --explore | --check
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import urllib.parse
from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import numpy as np

from spy0dte import history, holidays
from spy0dte.models import ET
from spy0dte.the_one import share_fee

FOLDER = Path("research") / "forced-flows"
FUNDS = ("SPY", "IEF", "TLT")
FETCH_FROM = {"SPY": date(2016, 1, 4), "IEF": date(2018, 12, 3), "TLT": date(2018, 12, 3)}
DECIDE, FILL = time(15, 55), time(15, 56)
HALF_DECIDE, HALF_FILL = time(12, 55), time(12, 56)
PARTS = ("overnight", "first hour", "middle", "last part")

PAPER = (date(1997, 9, 10), date(2023, 3, 17))  # the rebalancing paper's own days
CHECK = (date(2023, 3, 20), date(2026, 12, 22))
EXPLORE = (date(2016, 1, 4), date(2023, 3, 17))  # for the time of day only
MONTHS = ((2019, 1), (2026, 11))  # the month-end check's, after its paper's data

TARGET = 0.60
DELTAS = tuple(k / 1000 for k in range(26))  # 0% to 2.5% by 0.1%
THRESHOLD_SCALE = 0.015
LAST_DAYS = 5  # trading days at a month's end when the calendar part is on
REVERSAL_BACK = 4  # on a new month's first day: the sign it had this many trading days before
HOLD = 3  # trading days the month-end rule holds Treasuries
STAKE = 25_000.0  # dollars of account a position is a share of
MONTH_STAKE = 10_000.0
SLIP = 0.01
BORROW = 0.005  # a year, on what's held short
IDEAS = 2  # judged in this study
Z = statistics.NormalDist().inv_cdf(1 - 0.05 / IDEAS)
Z_PARTS = statistics.NormalDist().inv_cdf(1 - 0.05 / len(PARTS))  # exploring them, and checking
SHARPE_NEAR = (0.8, 1.4)
PAPER_THRESHOLD, PAPER_THRESHOLD_SE = -0.3685, 0.1103  # their Table 4, 1997-2023
PAPER_CALENDAR, PAPER_CALENDAR_SE = -0.2569, 0.0670
PAPER_SIGNALS = {"threshold": (0.61, 0.08), "calendar": (0.91, 0.16)}  # their Table C.1: the
# correlation of a day's signal with the day before's, and its standard deviation a year
CORPORATE = "https://data.alpaca.markets/v1/corporate-actions"
IMPLIED_LEAST = 0.03  # dollars: under it a "dividend" worked out from closes is their rounding


# --- the data ---


@dataclass(frozen=True)
class Day:
    """A fund's day at the prices the rules use. `dividend` is what it went ex that morning."""

    day: date
    open: float
    hour: float  # 10:30
    late: float  # 3:30 PM (12:30 on a half day)
    decide: float  # the last trade by 3:55 PM
    fill: float  # the first at or after 3:56
    dividend: float = 0.0


def _at(day: date, t: time) -> datetime:
    return datetime.combine(day, t, tzinfo=ET)


def day_of(day: date, bars: Sequence) -> Day | None:
    """A session's prices from its minute candles, or None if a price it needs isn't there."""
    half = history.early_close(day)
    end = time(13, 0) if half else time(16, 0)
    here = sorted((b for b in bars if _at(day, time(9, 30)) <= b.start.astimezone(ET)
                   < _at(day, end)), key=lambda b: b.start)  # fmt: skip
    if not here:
        return None
    starts = [b.start.astimezone(ET) for b in here]

    def first(t: time) -> float | None:
        k = bisect_left(starts, _at(day, t))
        return here[k].open if k < len(here) else None

    decide_at = _at(day, HALF_DECIDE if half else DECIDE)
    before = [b for b in here if b.end.astimezone(ET) <= decide_at]
    fill = first(HALF_FILL if half else FILL)
    hour, late = first(time(10, 30)), first(time(12, 30) if half else time(15, 30))
    if not before or fill is None or hour is None or late is None:
        return None
    return Day(day, here[0].open, hour, late, before[-1].close, fill)


def _path(data_dir: Path, symbol: str) -> Path:
    return data_dir / FOLDER / f"{symbol}.csv"


def _daily(symbol: str, adjustment: str, first: date, keys, get) -> dict[date, float]:
    """A fund's daily closes from Alpaca, `adjustment` "raw" or "dividend"."""
    out: dict[date, float] = {}
    end = datetime.now(UTC) - history.ALPACA_LATEST
    query = {"symbols": symbol, "timeframe": "1Day", "start": f"{first}T00:00:00Z",
             "limit": 10000, "adjustment": adjustment, "feed": "sip", "sort": "asc",
             "end": end.strftime("%Y-%m-%dT%H:%M:%SZ")}  # fmt: skip
    while True:
        data = get(f"{history.ALPACA_URL}?{urllib.parse.urlencode(query)}", keys)
        for b in (data.get("bars") or {}).get(symbol, []):
            out[date.fromisoformat(b["t"][:10])] = float(b["c"])
        if not (token := data.get("next_page_token")):
            return out
        query["page_token"] = token


def implied(raw: dict[date, float], adjusted: dict[date, float]) -> dict[date, float]:
    """What a fund paid on each day it went ex, worked out from its closes as traded and as
    adjusted for dividends."""
    out, days = {}, sorted(set(raw) & set(adjusted))
    for before, day in zip(days, days[1:], strict=False):
        ratio = (adjusted[before] / raw[before]) / (adjusted[day] / raw[day])
        paid = raw[before] * (1 - ratio)
        if paid >= IMPLIED_LEAST:
            out[day] = round(paid, 4)
    return out


def listed(symbol: str, first: date, keys, get) -> dict[date, float]:
    """A fund's cash dividends by the day it went ex, from Alpaca's records."""
    out: dict[date, float] = {}
    query = {"symbols": symbol, "types": "cash_dividend", "limit": 1000,
             "start": str(first), "end": str(datetime.now(ET).date())}  # fmt: skip
    while True:
        data = get(f"{CORPORATE}?{urllib.parse.urlencode(query)}", keys)
        for r in (data.get("corporate_actions") or {}).get("cash_dividends", []):
            day = date.fromisoformat(r["ex_date"])
            out[day] = round(out.get(day, 0.0) + float(r["rate"]), 6)
        if not (token := data.get("next_page_token")):
            return out
        query["page_token"] = token


def dividends(known: dict[date, float], worked_out: dict[date, float]) -> dict[date, float]:
    """The records' dividends, and the closes' for a day the records leave out."""
    return dict(sorted((worked_out | known).items()))


def _minutes(data_dir: Path, symbol: str, day: date) -> list:
    """The day's saved candles: the minute history's, or the fresh years'."""
    for root in (data_dir, data_dir / history.HISTORY_DIR / "fresh"):
        if bars := history.load_minutes(root, symbol, day, history.ALPACA):
            return bars
    return []


def fetch(data_dir: Path, keys=None, get=None, log=print) -> None:
    """Each fund's day at the prices the rules use, from the saved minutes, or Alpaca's for the
    days not saved, with its dividends."""
    _still_open(data_dir)
    keys = keys or history.alpaca_keys()
    if keys is None:
        raise SystemExit("No Alpaca keys: run  uv run spy0dte-history --alpaca-keys")
    get = get or history._alpaca_get
    (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
    for symbol in FUNDS:
        first = FETCH_FROM[symbol]
        raw = _daily(symbol, "raw", first, keys, get)
        paid = dividends(listed(symbol, first, keys, get),
                         implied(raw, _daily(symbol, "dividend", first, keys, get)))  # fmt: skip
        kept, missing = {}, []
        for day in sorted(raw):
            found = day_of(day, _minutes(data_dir, symbol, day))
            if found is None:
                missing.append(day)
            else:
                kept[day] = found
        for month in sorted({(d.year, d.month) for d in missing}):
            days = [d for d in missing if (d.year, d.month) == month]
            by_day: dict[date, list] = {}
            span = _at(days[0], time(9, 30)), _at(days[-1], time(16, 0))
            for bars in history.alpaca_pages(symbol, *span, keys, get=get):
                for b in bars:
                    by_day.setdefault(b.start.astimezone(ET).date(), []).append(b)
            for day in days:
                if (found := day_of(day, by_day.get(day, []))) is not None:
                    kept[day] = found
        with open(_path(data_dir, symbol), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["day", "open", "hour", "late", "decide", "fill", "dividend"])
            for day in sorted(kept):
                d = kept[day]
                w.writerow([day, d.open, d.hour, d.late, d.decide, d.fill, paid.get(day, 0.0)])
        log(f"{symbol}: {len(kept)} of {len(raw)} days, {len(paid)} dividends")


def load(data_dir: Path, symbol: str) -> dict[date, Day]:
    out = {}
    with open(_path(data_dir, symbol)) as f:
        for r in csv.DictReader(f):
            day = date.fromisoformat(r["day"])
            out[day] = Day(day, *(float(r[k]) for k in ("open", "hour", "late", "decide", "fill",
                                                         "dividend")))  # fmt: skip
    return out


def note_return(before: float, now: float, days: int) -> float:
    """A 10-year note's return over `days` days as its yield goes from `before` to `now`
    (percent): a note paying `before`, bought at par, priced at `now`, and its interest."""
    c, y, n = before / 200, now / 200, 20
    price = c * (1 - (1 + y) ** -n) / y + (1 + y) ** -n if y else 1 + c * n
    return price - 1 + before / 100 * days / 365


def bills(data_dir: Path) -> dict[date, float]:
    """The 3-month Treasury bill's yield (percent) by day."""
    from spy0dte.factors import _treasury

    return {d: v["y3m"] for d, v in _treasury(data_dir).items() if "y3m" in v}


def _latest(series: dict[date, float], days: list[date], day: date) -> float:
    k = bisect_left(days, day)
    return series[days[k - 1]] if k else 0.0


# --- the rebalancing rule ---


def signals(stocks: Sequence[float], bonds: Sequence[float], ends: Sequence[bool],
            late: bool = False) -> tuple[np.ndarray, np.ndarray]:  # fmt: skip
    """The Threshold and Calendar signals at each day's end, from the day's returns of stocks and
    bonds and whether it's a month's last trading day (the paper's appendix B). A portfolio that
    has drifted far enough, or reached a month's end, goes back to 60/40 before the next day's
    return, or with `late` (the other reading of the appendix) after it."""

    def drift(w, s: float, b: float):
        return w * (1 + s) / (w * (1 + s) + (1 - w) * (1 + b))

    threshold, calendar = np.zeros(len(stocks)), np.zeros(len(stocks))
    weights, monthly = np.full(len(DELTAS), TARGET), TARGET
    deltas = np.array(DELTAS)
    for i, (s, b) in enumerate(zip(stocks, bonds, strict=True)):
        drifted, moved = drift(weights, s, b), drift(monthly, s, b)
        threshold[i] = float(np.mean(drifted - TARGET))
        calendar[i] = moved - TARGET
        far = np.abs((weights if late else drifted) - TARGET) >= deltas
        weights = np.where(far, TARGET, drifted)
        over = (i > 0 and ends[i - 1]) if late else ends[i]
        monthly = TARGET if over else moved
    return threshold, calendar


def to_go(day: date) -> int:
    """How many trading days the month has left after `day` (0 on its last)."""
    later = day + timedelta(days=1)
    n = 0
    while later.month == day.month:
        n += holidays.is_trading_day(later)
        later += timedelta(days=1)
    return n


def positions(threshold: np.ndarray, calendar: np.ndarray, left: Sequence[int]) -> np.ndarray:
    """The position to hold over the day after each day, as the paper trades it. `left`: how
    many trading days each day's month has after it."""
    parts = np.zeros(len(calendar))
    for i, n in enumerate(left):
        if n < LAST_DAYS:
            parts[i] = np.sign(-calendar[i])
        elif i >= REVERSAL_BACK and left[i - 1] == 0:  # a new month's first trading day
            parts[i] = np.sign(calendar[i - REVERSAL_BACK])
    return (-threshold / THRESHOLD_SCALE + parts) / 2


# --- on the paper's own days ---


def _ols(y: np.ndarray, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Least squares with heteroskedasticity-consistent standard errors (HC1)."""
    inv = np.linalg.inv(x.T @ x)
    beta = inv @ x.T @ y
    e = y - x @ beta
    meat = (x * (e**2)[:, None]).T @ x
    cov = inv @ meat @ inv * len(y) / (len(y) - x.shape[1])
    return beta, np.sqrt(np.diag(cov))


def _momentum(excess: np.ndarray) -> np.ndarray:
    """The paper's momentum control: the average of its medium (the signs of 11 to 20 days'
    returns) and slow (21, 42, 63, 126 and 252 days') signals, at each day's end."""
    logs = np.concatenate([[0.0], np.cumsum(np.log1p(excess))])
    out = np.full(len(excess), np.nan)
    for i in range(251, len(excess)):

        def sign(n: int, i: int = i) -> float:
            return float(np.sign(logs[i + 1] - logs[i + 1 - n]))

        medium = statistics.fmean(sign(n) for n in range(11, 21))
        slow = statistics.fmean(sign(n) for n in (21, 42, 63, 126, 252))
        out[i] = (medium + slow) / 2
    return out


def _decades(data_dir: Path) -> tuple[list[date], np.ndarray, np.ndarray]:
    """The days both the S&P 500 closed and the 10-year's yield was published, with the day's
    return of each."""
    from spy0dte import factors

    spx = factors._cboe(data_dir / factors.SPX, "SPX")
    ten = {d: v["y10"] for d, v in factors._treasury(data_dir).items() if "y10" in v}
    days = sorted(set(spx) & set(ten))
    s = np.array([spx[b] / spx[a] - 1 for a, b in zip(days, days[1:], strict=False)])
    b = np.array([note_return(ten[x], ten[y], (y - x).days)
                  for x, y in zip(days, days[1:], strict=False)])  # fmt: skip
    return days[1:], s, b


def sharpe(values: Sequence[float]) -> float:
    return statistics.fmean(values) / statistics.stdev(values) * math.sqrt(252)


def like_theirs(threshold: np.ndarray, calendar: np.ndarray) -> dict:
    """A reading's signals set against the paper's table of them: each one's correlation with the
    day before's and its yearly standard deviation, and how far off they are in all."""
    out: dict = {"off": 0.0}
    for name, v in (("threshold", threshold), ("calendar", calendar)):
        again, spread = float(np.corrcoef(v[:-1], v[1:])[0, 1]), float(v.std()) * math.sqrt(252)
        theirs = PAPER_SIGNALS[name]
        out[name] = [round(again, 3), round(spread, 3)]
        out["off"] += abs(again - theirs[0]) + abs(spread - theirs[1]) / theirs[1]
    out["off"] = round(out["off"], 3)
    return out


def replicate(data_dir: Path) -> dict:
    """The rule and its regression on the paper's own days (kept in replicate.json)."""
    _still_open(data_dir)
    days, s, b = _decades(data_dir)
    left = _left(days)
    ends = [n == 0 for n in left]
    theirs = [i for i, d in enumerate(days) if PAPER[0] <= d <= PAPER[1]]
    readings = {late: signals(s, b, ends, late) for late in (False, True)}
    near = {late: like_theirs(t[theirs], c[theirs]) for late, (t, c) in readings.items()}
    late = near[True]["off"] < near[False]["off"]
    threshold, calendar = readings[late]
    held = positions(threshold, calendar, left)
    excess = s - b
    momentum = _momentum(excess)
    inside = [i for i in range(len(days) - 1) if PAPER[0] <= days[i] and days[i + 1] <= PAPER[1]]
    made = np.array([held[i] * excess[i + 1] for i in inside])
    use = [i for i in inside if math.isfinite(momentum[i])]
    week = np.array([left[i] < LAST_DAYS for i in use], dtype=float)
    x = np.column_stack([np.ones(len(use)), threshold[use], calendar[use], week,
                         calendar[use] * week, momentum[use], excess[use]])  # fmt: skip
    beta, se = _ols(excess[[i + 1 for i in use]], x)
    found = {
        "late": late, "readings": {"before": near[False], "after": near[True]},
        "days": len(made), "from": str(days[inside[0]]), "to": str(days[inside[-1] + 1]),
        "sharpe": round(sharpe(made), 2), "a_year": round(100 * float(made.mean()) * 252, 2),
        "volatility": round(100 * float(made.std()) * math.sqrt(252), 2),
        "threshold": [round(float(beta[1]), 4), round(float(se[1]), 4)],
        "calendar_last_week": [round(float(beta[4]), 4), round(float(se[4]), 4)],
        "momentum": [round(float(beta[5]), 5), round(float(se[5]), 5)],
    }  # fmt: skip
    found["matches"] = bool(
        SHARPE_NEAR[0] <= found["sharpe"] <= SHARPE_NEAR[1]
        and abs(beta[1] - PAPER_THRESHOLD) <= 2 * PAPER_THRESHOLD_SE
        and abs(beta[4] - PAPER_CALENDAR) <= 2 * PAPER_CALENDAR_SE
    )
    _keep(data_dir, "replicate.json", found)
    return found


def _left(days: Sequence[date]) -> list[int]:
    """How many of the series' own trading days each day's month has left after it; for the
    series' last month, the calendar's."""
    out = []
    by_month: dict[tuple[int, int], list[date]] = {}
    for d in days:
        by_month.setdefault((d.year, d.month), []).append(d)
    last = (days[-1].year, days[-1].month)
    for d in days:
        key = (d.year, d.month)
        out.append(to_go(d) if key == last else len(by_month[key]) - 1 - by_month[key].index(d))
    return out


def _late(data_dir: Path) -> bool:
    """Which reading of the paper's appendix `replicate` settled on."""
    found = _read(data_dir, "replicate.json")
    if found is None:
        raise SystemExit("Run --replicate first: it settles how the paper's appendix is read.")
    return found["late"]


# --- traded for real prices ---


def _returns(series: list[Day]) -> list[float]:
    """Each day's return from the 3:55 PM before to its own, with what it went ex."""
    return [0.0] + [(b.decide + b.dividend) / a.decide - 1
                    for a, b in zip(series, series[1:], strict=False)]  # fmt: skip


def held_shares(position: float, price: float) -> int:
    """Whole shares of `position` times the account (short when it's minus)."""
    return int(position * STAKE / price)


def book(series: list[Day], held: np.ndarray, rate) -> list[float]:
    """The dollars made from each day's 3:56 PM to the next one's, holding `held` of the account in
    a fund: price moves and dividends, less a cent a share and the fees on every change (counted
    on the day it's made), the cost of borrowing what's short, and bills' interest on what's long
    (nothing is counted for the cash a short sale brings in). `rate`: the bill's yield for a day."""
    out, before = [], 0
    for i in range(len(series) - 1):
        a, b = series[i], series[i + 1]
        shares = held_shares(float(held[i]), a.fill)
        change = shares - before
        cost = abs(change) * SLIP
        if change < 0:
            cost += share_fee(-change * a.fill, -change)
        nights = (b.day - a.day).days
        value = shares * a.fill
        carry = (-value * BORROW if value < 0 else value * rate(a.day) / 100) * nights / 365
        out.append(shares * (b.fill + b.dividend - a.fill) - cost - carry)
        before = shares
    if out and before:  # what's still held at the end is closed there
        last = series[-1].fill
        out[-1] -= abs(before) * SLIP + (share_fee(before * last, before) if before > 0 else 0.0)
    return out


def judged(values: Sequence[float], z: float = Z) -> dict:
    """The average, its cautious end, both halves, and whether it passes."""
    values = [float(v) for v in values]
    mean, se = statistics.fmean(values), statistics.stdev(values) / math.sqrt(len(values))
    half = len(values) // 2
    halves = [statistics.fmean(values[:half]), statistics.fmean(values[half:])]
    return {
        "n": len(values), "mean": round(mean, 4), "low": round(mean - z * se, 4),
        "t": round(mean / se, 2), "total": round(sum(values), 2),
        "halves": [round(h, 4) for h in halves], "up": sum(v > 0 for v in values),
        "passes": bool(mean - z * se > 0 and min(halves) > 0),
    }  # fmt: skip


def described(values: Sequence[float]) -> dict:
    """The same numbers for what's only described: no verdict on it."""
    return {k: v for k, v in judged(values).items() if k != "passes"}


def _fall(values: Sequence[float]) -> float:
    """The largest fall from a high of the running total."""
    run = np.concatenate([[0.0], np.cumsum(values)])
    return float((run - np.maximum.accumulate(run)).min())


def _rate(data_dir: Path):
    kept = bills(data_dir)
    days = sorted(kept)
    return lambda day: _latest(kept, days, day)


def rebalancing(data_dir: Path, span: tuple[date, date]) -> dict:
    """The rule traded in SPY and IEF at 3:56 PM over `span`: each day's dollars on `STAKE`."""
    spy, ief = load(data_dir, "SPY"), load(data_dir, "IEF")
    days = sorted(set(spy) & set(ief))
    s, b = [spy[d] for d in days], [ief[d] for d in days]
    left = _left(days)
    ends = [n == 0 for n in left]
    threshold, calendar = signals(_returns(s), _returns(b), ends, _late(data_dir))
    held = positions(threshold, calendar, left)
    parts = {
        "both": held,
        "threshold": -threshold / THRESHOLD_SCALE / 2,
        "calendar": held + threshold / THRESHOLD_SCALE / 2,
    }
    rate = _rate(data_dir)
    keep = [i for i in range(len(days) - 1) if span[0] <= days[i] and days[i + 1] <= span[1]]
    lo, hi = keep[0], keep[-1] + 2  # the days the position is held over, and the last one's end
    out: dict = {"days": [str(days[i + 1]) for i in keep]}
    for name, p in parts.items():
        stocks = book(s[lo:hi], p[lo:hi], rate)
        bonds = book(b[lo:hi], -p[lo:hi], rate)
        out[name] = {"stocks": stocks, "bonds": bonds,
                     "pair": [x + y for x, y in zip(stocks, bonds, strict=True)]}  # fmt: skip
    out["held"] = [round(float(held[i]), 4) for i in keep]
    out["before costs"] = [
        STAKE * float(held[i]) * ((s[i + 1].fill + s[i + 1].dividend) / s[i].fill
                                  - (b[i + 1].fill + b[i + 1].dividend) / b[i].fill)
        for i in keep]  # fmt: skip
    return out


def month_end(data_dir: Path, symbol: str, months=None, hold: int = HOLD) -> dict:
    """The fund held over each month's last `hold` trading days, and over the rest of it, in
    percent of the money, after costs and less bills' interest. `months`: the first and last."""
    first, last = months or MONTHS
    series = load(data_dir, symbol)
    days, rate = sorted(series), _rate(data_dir)
    by_month: dict[tuple[int, int], list[date]] = {}
    for d in days:
        by_month.setdefault((d.year, d.month), []).append(d)
    out: dict = {"months": [], "last": [], "rest": []}
    for key in sorted(by_month):
        if not first <= key <= last:
            continue
        end = days.index(by_month[key][-1])
        start = end - hold
        begin = end - len(by_month[key])  # the month before's last day
        if begin < 0:
            continue
        out["months"].append(f"{key[0]}-{key[1]:02d}")
        out["last"].append(_held(series, days[start : end + 1], rate))
        out["rest"].append(_held(series, days[begin : start + 1], rate))
    return out


def _held(series: dict[date, Day], days: list[date], rate) -> float:
    """One purchase held from the first day's 3:56 PM to the last's: percent of the money."""
    a, b = series[days[0]], series[days[-1]]
    shares = int(MONTH_STAKE // (a.fill + SLIP))
    paid = sum(series[d].dividend for d in days[1:])
    spent = shares * (a.fill + SLIP)
    got = shares * (b.fill - SLIP + paid) - share_fee(shares * (b.fill - SLIP), shares)
    interest = spent * rate(a.day) / 100 * (b.day - a.day).days / 365
    return 100 * (got - spent - interest) / spent


# --- when in the day ---


def by_part(data_dir: Path, span: tuple[date, date]) -> dict[str, list[float]]:
    """SPY's move in each part of the next day times the position held over it (percent), the
    position from SPY's 3:55 PM prices and the 10-year's yield (the Treasury's for each day is
    taken from the market about 3:30 PM, so it could be known by then). A day after one with no
    yield (stocks trade on two bond holidays a year) is left out: its night would hold a session."""
    from spy0dte import factors

    spy = load(data_dir, "SPY")
    ten = {d: v["y10"] for d, v in factors._treasury(data_dir).items() if "y10" in v}
    days = sorted(set(spy) & set(ten))
    s = _returns([spy[d] for d in days])
    b = [0.0] + [note_return(ten[x], ten[y], (y - x).days)
                 for x, y in zip(days, days[1:], strict=False)]  # fmt: skip
    left = _left(days)
    held = positions(*signals(s, b, [n == 0 for n in left], _late(data_dir)), left)
    following = dict(zip(sorted(spy), sorted(spy)[1:], strict=False))
    out: dict[str, list[float]] = {p: [] for p in PARTS}
    for i in range(len(days) - 1):
        if not (span[0] <= days[i] and days[i + 1] <= span[1]) or following[days[i]] != days[i + 1]:
            continue
        a, d = spy[days[i]], spy[days[i + 1]]
        moves = ((d.open + d.dividend) / a.fill - 1, d.hour / d.open - 1, d.late / d.hour - 1,
                 d.fill / d.late - 1)  # fmt: skip
        for p, m in zip(PARTS, moves, strict=True):
            out[p].append(100 * float(held[i]) * m)
    return out


# --- running it ---


def _keep(data_dir: Path, name: str, found: dict) -> None:
    path = data_dir / FOLDER / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1))


def _read(data_dir: Path, name: str) -> dict | None:
    path = data_dir / FOLDER / name
    return json.loads(path.read_text()) if path.exists() else None


def _still_open(data_dir: Path) -> None:
    if _read(data_dir, "check.json") is not None:
        raise SystemExit("The check has run: what it was made from stays as it was.")


def explore(data_dir: Path) -> dict:
    """The time of day, on the days before the paper's data ended (kept in explore.json)."""
    _still_open(data_dir)
    found = {p: judged(v, Z_PARTS) for p, v in by_part(data_dir, EXPLORE).items()}
    found["finalists"] = [p for p in PARTS if found[p]["low"] > 0]
    _keep(data_dir, "explore.json", found)
    return found


def check(data_dir: Path) -> dict:
    """Both ideas on the days after their papers' data, once (kept in check.json)."""
    if _read(data_dir, "check.json") is not None:
        raise SystemExit("Already checked: a check runs once (data/research/forced-flows).")
    same = _read(data_dir, "replicate.json")
    if same is None or not same["matches"]:
        raise SystemExit("The replication hasn't matched the paper: the check doesn't run.")
    times = _read(data_dir, "explore.json")
    if times is None:
        raise SystemExit("Run --explore first.")
    r = rebalancing(data_dir, CHECK)
    pair = r["both"]["pair"]
    years = sorted({d[:4] for d in r["days"]})

    def yearly(values: list[float]) -> dict[str, float]:
        return {y: round(sum(v for d, v in zip(r["days"], values, strict=True) if d[:4] == y), 2)
                for y in years}  # fmt: skip

    found: dict = {
        "run": str(datetime.now(ET).date()),
        "rebalancing": judged(pair) | {
            "from": r["days"][0], "to": r["days"][-1], "stake": STAKE, "years": yearly(pair),
            "sharpe": round(sharpe(pair), 2), "a_year": round(100 * 252 * statistics.fmean(pair)
                                                              / STAKE, 2),
            "worst_fall": round(_fall(pair), 2),
            "without_ten_best": round(sum(sorted(pair)[:-10]), 2),
            "held": round(statistics.fmean(abs(h) for h in r["held"]), 3),
        },
        "described": {},
    }  # fmt: skip
    for name in ("both", "threshold", "calendar"):
        for leg in ("pair", "stocks"):
            v = r[name][leg]
            found["described"][f"{name}, {leg}"] = described(v) | {
                "sharpe": round(sharpe(v), 2), "years": yearly(v)}  # fmt: skip
    gross = r["before costs"]
    found["described"]["before costs"] = described(gross) | {
        "sharpe": round(sharpe(gross), 2), "years": yearly(gross)}  # fmt: skip
    if finalists := times["finalists"]:
        parts = by_part(data_dir, CHECK)
        found["parts"] = {p: judged(parts[p], Z_PARTS) for p in finalists}
    for symbol in ("IEF", "TLT"):
        m = month_end(data_dir, symbol)
        by_year: dict[str, float] = {}
        for month, v in zip(m["months"], m["last"], strict=True):
            by_year[month[:4]] = round(by_year.get(month[:4], 0.0) + v, 2)
        beside = {"years": by_year, "rest_of_month": described(m["rest"])}
        if symbol == "IEF":
            found["month-end"] = judged(m["last"]) | beside
        else:
            found["described"]["month-end, TLT"] = described(m["last"]) | beside
    _keep(data_dir, "check.json", found)
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    for flag in ("fetch", "replicate", "explore", "check"):
        parser.add_argument(f"--{flag}", action="store_true")
    args = parser.parse_args()
    if args.fetch:
        from spy0dte import factors

        factors.fetch_spx(args.data)
        factors.fetch_treasury(args.data)
        fetch(args.data)
    for flag, run in (("replicate", replicate), ("explore", explore), ("check", check)):
        if getattr(args, flag):
            print(json.dumps(run(args.data), indent=1))


if __name__ == "__main__":
    main()
