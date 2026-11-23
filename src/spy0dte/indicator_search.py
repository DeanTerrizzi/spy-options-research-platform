"""The indicator search (2026-11-06, The One, at the owner's asking: "the best indicator we can
come up with based on the data we have now, we can vary all the numbers a normal trader would
consider"): every common indicator rule on SPY's candles, traded with same-day options at their
real bid and ask by the minute (ThetaData's), across the settings a trader would try.

Fixed before any result was looked at:
- Signals (`signal_rules`): moving-average crossovers, RSI, Bollinger Bands, MACD, VWAP crosses,
  opening-range and channel breakouts, each as trend following and (where it means something)
  as buying the reversal, on 1- and 5-minute candles, with the usual lengths and thresholds.
  Indicators run on the candles in order across days, one candle at a time: nothing peeks.
- Around them (`Setup`): the hours (morning, all day, afternoon), 1 or 3 entries a day, with or
  without a trend filter (SPY on the trade's side of the day's VWAP), and the option: in, at or
  out of the money by $1-2.
- Exits (`EXITS`): a target of 25%, 50% or 100% of the premium or none; a stop of 25% or 50% or
  none; held 15, 30 or 60 minutes or until 3:45. All checked minute by minute on the bid.
- Fills: bought at the ask of the minute after the signal's candle ends, sold at the bid, a
  stop and target reached in the same minute counted as the stop; tastytrade's fees
  (the_one.fee). One contract a trade.

It searches the exploring years only (`search`); The One's rules decide the rest: the best is
written down as an idea before its single check, against a bar raised for every idea.

    uv run python -m spy0dte.indicator_search --build    # the exploring years' minutes, once
    uv run python -m spy0dte.indicator_search --search
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

import numpy as np

from spy0dte import history, the_one
from spy0dte.models import ET, parse_option_symbol

FOLDER = Path("the-one") / "search"
STRIKES = 20  # whole-dollar strikes kept either side of SPY's open
MINUTES = 390
LAST_ENTRY = 360  # the candle ending 3:31 PM: no entry after 3:30
FLAT = 375  # the quote at 3:45 PM: everything is out by then, as the bot is
OPEN_FEE = the_one.fee(True, False)
CLOSE_FEE = the_one.fee(False, True)

TARGETS = (0.25, 0.5, 1.0, None)
STOPS = (0.25, 0.5, None)
HOLDS = (15, 30, 60, None)
EXITS = list(itertools.product(TARGETS, STOPS, HOLDS))


# --- the days ---


def day_arrays(data_dir: Path, day: date, book_dir: Path | None = None):
    """One day's SPY candles and its same-day options' bid and ask by minute (calls and puts,
    `STRIKES` either side of the open), or None without both. The options' are ThetaData's,
    else the bot's own recording laid out as them (`the_one.option_minutes`), read from
    `book_dir` (the main data folder) when SPY's are from another."""
    rows = the_one.session_minutes(data_dir, day)
    found = the_one.option_minutes(book_dir or data_dir, day)
    if rows is None or found is None or history.early_close(day):
        return None
    symbols, stamps, table = found
    centre = round(rows[0][0])
    grid = np.full((2, 2 * STRIKES + 1, MINUTES + 1, 2), np.nan, dtype=np.float32)
    at = {int(s): i for i, s in enumerate(stamps)}
    start = datetime.combine(day, datetime.min.time().replace(hour=9, minute=30), tzinfo=ET)
    columns = [at.get(int(start.timestamp()) + 60 * m) for m in range(MINUTES + 1)]
    for k, symbol in enumerate(symbols):
        parsed = parse_option_symbol(symbol)
        if parsed is None or parsed[0] != day:
            continue
        offset = parsed[2] - centre
        if offset != int(offset) or abs(offset) > STRIKES:
            continue
        side = 0 if parsed[1] == "C" else 1
        for m, column in enumerate(columns):
            if column is None:
                continue
            bid, ask = table[k, column, 0], table[k, column, 1]
            if ask > 0:
                grid[side, int(offset) + STRIKES, m] = (max(bid, 0) / 100, ask / 100)
    return np.array(rows, dtype=np.float64), grid, centre


def days_of(data_dir: Path, wanted: list[date], book_dir: Path | None = None, log=None) -> Days:
    """`wanted` days that have what a trade needs, in order."""
    days, spy, quotes, centres = [], [], [], []
    for day in wanted:
        found = day_arrays(data_dir, day, book_dir)
        if found is None:
            continue
        days.append(str(day))
        spy.append(found[0])
        quotes.append(found[1])
        centres.append(found[2])
        if log and len(days) % 100 == 0:
            log(f"{len(days)} days built, through {day}.")
    return Days(days, np.stack(spy), np.stack(quotes), np.array(centres))


def build(data_dir: Path, span: tuple[date, date], name: str, log=print) -> Path:
    """Every day in `span` with SPY's whole session and ThetaData's minutes, kept in one file."""
    wanted = [d for d in history.history_days(data_dir) if span[0] <= d <= span[1]]
    d = days_of(data_dir, wanted, log=log)
    path = data_dir / FOLDER / f"{name}.npz"
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(path, days=np.array(d.days), spy=d.spy, quotes=d.quotes, centres=d.centres)
    log(f"{len(d.days)} days kept in {path}.")
    return path


@dataclass
class Days:
    days: list[str]
    spy: np.ndarray  # day, minute, (open, high, low, close, volume)
    quotes: np.ndarray  # day, call/put, strike, minute (quote time 9:30 + m), (bid, ask)
    centres: np.ndarray


def load(data_dir: Path, name: str) -> Days:
    with np.load(data_dir / FOLDER / f"{name}.npz") as f:
        return Days([str(d) for d in f["days"]], f["spy"], f["quotes"], f["centres"])


# --- indicators, one candle at a time across days ---


def candles(d: Days, minutes: int) -> tuple[np.ndarray, np.ndarray]:
    """`minutes`-long candles of every day in order: (close, the minute index each ends on,
    as day * MINUTES + minute of its last 1-minute candle)."""
    closes, ends = [], []
    for day in range(len(d.days)):
        for m in range(minutes - 1, MINUTES, minutes):
            closes.append(d.spy[day, m, 3])
            ends.append(day * MINUTES + m)
    return np.array(closes), np.array(ends)


def ema(x: np.ndarray, n: int) -> np.ndarray:
    out = np.empty_like(x)
    a = 2 / (n + 1)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = out[i - 1] + a * (x[i] - out[i - 1])
    return out


def rsi(x: np.ndarray, n: int) -> np.ndarray:
    change = np.diff(x, prepend=x[0])
    up, down = np.clip(change, 0, None), np.clip(-change, 0, None)
    out = np.full_like(x, 50.0)
    avg_up = avg_down = 0.0
    for i in range(1, len(x)):  # Wilder's smoothing
        avg_up += (up[i] - avg_up) / n
        avg_down += (down[i] - avg_down) / n
        out[i] = 100.0 if avg_down == 0 else 100 - 100 / (1 + avg_up / avg_down)
    return out


def rolling(x: np.ndarray, n: int, how) -> np.ndarray:
    out = np.full_like(x, np.nan)
    for i in range(n - 1, len(x)):
        out[i] = how(x[i - n + 1 : i + 1])
    return out


def crosses(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """+1 where `a` crosses above `b` on this candle, -1 below, 0 otherwise."""
    above = a > b
    out = np.zeros(len(a), dtype=np.int8)
    out[1:][above[1:] & ~above[:-1]] = 1
    out[1:][~above[1:] & above[:-1]] = -1
    return out


def vwap(d: Days) -> np.ndarray:
    """Each day's VWAP at the end of each minute, day by minute."""
    typical = d.spy[:, :, 1:4].mean(axis=2)
    volume = d.spy[:, :, 4]
    return np.cumsum(typical * volume, axis=1) / np.maximum(np.cumsum(volume, axis=1), 1)


def signal_rules() -> list[tuple[str, dict]]:
    """Every rule tried, as (family, settings)."""
    rules = []
    for tf in (1, 5):
        for fast, slow in ((5, 13), (9, 21), (12, 26), (20, 50)):
            rules.append(("ema-cross", {"tf": tf, "fast": fast, "slow": slow}))
        for n, (lo, hi), mode in itertools.product(
            (7, 14), ((30, 70), (20, 80)), ("revert", "trend")
        ):
            rules.append(("rsi", {"tf": tf, "n": n, "lo": lo, "hi": hi, "mode": mode}))
        for k, mode in itertools.product((2.0, 2.5), ("revert", "breakout")):
            rules.append(("bollinger", {"tf": tf, "n": 20, "k": k, "mode": mode}))
        rules.append(("macd", {"tf": tf}))
        rules.append(("vwap-cross", {"tf": tf}))
        for n in (20, 60):
            rules.append(("channel", {"tf": tf, "n": n}))
    for n in (5, 15, 30):
        rules.append(("opening-range", {"n": n}))
    return rules


def signals(d: Days, family: str, s: dict, cache: dict) -> np.ndarray:
    """Each minute's signal, day by minute: +1 buy a call, -1 buy a put, 0 nothing, known when
    that minute's candle (or the longer candle ending then) closes."""
    out = np.zeros((len(d.days), MINUTES), dtype=np.int8)
    if family == "opening-range":
        n = s["n"]
        high = d.spy[:, :n, 1].max(axis=1)
        low = d.spy[:, :n, 2].min(axis=1)
        close = d.spy[:, :, 3]
        for day in range(len(d.days)):
            for m in range(n, MINUTES):
                if close[day, m] > high[day]:
                    out[day, m] = 1
                    break
                if close[day, m] < low[day]:
                    out[day, m] = -1
                    break
        return out
    if family == "vwap-cross" and s["tf"] == 1:
        flat = crosses(d.spy[:, :, 3].ravel(), vwap(d).ravel())
        return flat.reshape(out.shape)
    key = ("candles", s["tf"])
    if key not in cache:
        cache[key] = candles(d, s["tf"])
    close, ends = cache[key]
    if family == "ema-cross":
        sig = crosses(ema(close, s["fast"]), ema(close, s["slow"]))
    elif family == "rsi":
        r = cache.setdefault(("rsi", s["tf"], s["n"]), rsi(close, s["n"]))
        lo, hi = np.full_like(r, s["lo"]), np.full_like(r, s["hi"])
        if s["mode"] == "revert":
            sig = np.where(crosses(r, lo) == 1, 1, np.where(crosses(r, hi) == -1, -1, 0))
        else:
            sig = np.where(crosses(r, hi) == 1, 1, np.where(crosses(r, lo) == -1, -1, 0))
    elif family == "bollinger":
        mid = cache.setdefault(("mean", s["tf"], s["n"]), rolling(close, s["n"], np.mean))
        sd = cache.setdefault(("std", s["tf"], s["n"]), rolling(close, s["n"], np.std))
        upper, lower = mid + s["k"] * sd, mid - s["k"] * sd
        if s["mode"] == "revert":
            sig = np.where(
                crosses(close, lower) == 1, 1, np.where(crosses(close, upper) == -1, -1, 0)
            )
        else:
            sig = np.where(
                crosses(close, upper) == 1, 1, np.where(crosses(close, lower) == -1, -1, 0)
            )
    elif family == "macd":
        line = ema(close, 12) - ema(close, 26)
        sig = crosses(line, ema(line, 9))
    elif family == "vwap-cross":
        v = vwap(d).ravel()[ends]
        sig = crosses(close, v)
    elif family == "channel":
        high = np.concatenate([[np.nan], rolling(close, s["n"], np.max)[:-1]])
        low = np.concatenate([[np.nan], rolling(close, s["n"], np.min)[:-1]])
        with np.errstate(invalid="ignore"):
            sig = np.where(close > high, 1, np.where(close < low, -1, 0))
    else:
        raise ValueError(family)
    flat = out.ravel()
    flat[ends] = sig
    return flat.reshape(out.shape)


# --- trading them ---


@dataclass(frozen=True)
class Setup:
    """Around a signal: when it may enter, how often, the trend filter, and the option."""

    hours: str = "all"  # "morning" 9:45-11:30, "all" 9:45-3:30, "afternoon" 1:00-3:30
    most: int = 3  # entries a day
    with_vwap: bool = False  # only on the side of the day's VWAP SPY is on
    strike: int = 0  # dollars into the money (+) or out of it (-)


HOURS = {"morning": (14, 120), "all": (14, LAST_ENTRY), "afternoon": (209, LAST_ENTRY)}
SETUPS = [Setup(h, m, v, k) for h in HOURS for m in (1, 3) for v in (False, True)
          for k in (2, 0, -2)]  # fmt: skip


def entries(d: Days, sig: np.ndarray, setup: Setup, vw: np.ndarray) -> list[tuple[int, int, int]]:
    """(day, minute, side) of each entry the setup takes."""
    first, last = HOURS[setup.hours]
    out = []
    for day in range(len(d.days)):
        taken = 0
        for m in np.flatnonzero(sig[day, first : last + 1]) + first:
            side = int(sig[day, m])
            if setup.with_vwap and (d.spy[day, m, 3] - vw[day, m]) * side <= 0:
                continue
            out.append((day, int(m), side))
            taken += 1
            if taken == setup.most:
                break
    return out


def trade_paths(d: Days, chosen: list[tuple[int, int, int]], strike: int):
    """For each entry: the ask paid and the bids after it to 3:45 (a missing bid is the last
    one), or None where the option wasn't offered."""
    out = []
    for day, m, side in chosen:
        spot = d.spy[day, m, 3]
        k = round(spot) - side * strike - d.centres[day] + STRIKES
        if not 0 <= k <= 2 * STRIKES:
            out.append(None)
            continue
        q = d.quotes[day, 0 if side > 0 else 1, k]
        ask = q[m + 1, 1]
        if not ask > 0:
            out.append(None)
            continue
        bids = q[m + 2 : FLAT + 1, 0].astype(np.float64)
        if len(bids) == 0:
            out.append(None)
            continue
        for i in range(len(bids)):  # carry the last bid over gaps
            if np.isnan(bids[i]):
                bids[i] = bids[i - 1] if i else 0.0
        out.append((float(ask), bids))
    return out


def outcomes(paths) -> np.ndarray:
    """Each entry's result in dollars under every exit in EXITS: entries by exits."""
    out = np.zeros((len(paths), len(EXITS)))
    for i, p in enumerate(paths):
        if p is None:
            out[i] = np.nan
            continue
        ask, bids = p
        n = len(bids)
        last = n - 1
        for j, (target, stop, hold) in enumerate(EXITS):
            end = last if hold is None else min(last, hold - 1)
            exit_at = end
            if stop is not None:
                hit = np.flatnonzero(bids[: end + 1] <= ask * (1 - stop))
                if len(hit):
                    exit_at = min(exit_at, hit[0])
            if target is not None:
                hit = np.flatnonzero(bids[: exit_at + 1] >= ask * (1 + target))
                if len(hit) and hit[0] < exit_at:  # a stop the same minute comes first
                    exit_at = hit[0]
            out[i, j] = (bids[exit_at] - ask) * 100 - OPEN_FEE - CLOSE_FEE
    return out


def by_day(n_days: int, chosen, results: np.ndarray) -> np.ndarray:
    """Exits by days: each day's results added up ($0 a day it didn't trade)."""
    out = np.zeros((len(EXITS), n_days))
    for (day, _, _), row in zip(chosen, results, strict=True):
        if not np.isnan(row[0]):
            out[:, day] += row
    return out


def search(data_dir: Path, name: str = "explore", tried: int | None = None, log=print) -> list:
    """Every rule, setup and exit on the kept days, judged by The One's rule; kept, best first."""
    d = load(data_dir, name)
    vw = vwap(d)
    cache: dict = {}
    tried = tried or the_one.TRIED + 1
    found = []
    half = len(d.days) // 2
    for r, (family, settings) in enumerate(signal_rules()):
        sig = signals(d, family, settings, cache)
        for setup in SETUPS:
            chosen = entries(d, sig, setup, vw)
            if len(chosen) < the_one.MIN_TRADES:
                continue
            daily = by_day(len(d.days), chosen, outcomes(trade_paths(d, chosen, setup.strike)))
            for j, exit_ in enumerate(EXITS):
                values = daily[j]
                mean, sd = values.mean(), values.std(ddof=1)
                low = mean - _t(tried, len(values)) * sd / math.sqrt(len(values))
                found.append({
                    "rule": family, "settings": settings, "setup": asdict(setup),
                    "exit": {"target": exit_[0], "stop": exit_[1], "hold": exit_[2]},
                    "trades": len(chosen), "per_day": round(float(mean), 2),
                    "low": round(float(low), 2), "total": round(float(values.sum()), 2),
                    "halves": [round(float(values[:half].mean()), 2),
                               round(float(values[half:].mean()), 2)],
                })  # fmt: skip
        log(f"{r + 1} of {len(signal_rules())} rules searched ({family} {settings}).")
    found.sort(key=lambda x: -x["low"])
    path = data_dir / FOLDER / f"{name}-found.json"
    path.write_text(json.dumps({"days": len(d.days), "first": d.days[0], "last": d.days[-1],
                                "versions": len(found), "tried": tried,
                                "found": found[:500]}, indent=1))  # fmt: skip
    return found


def _t(tried: int, n: int) -> float:
    from spy0dte.report_card import _t as t_of

    return t_of(1 - 0.05 / tried, n - 1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--search", action="store_true")
    args = parser.parse_args()
    if args.build:
        build(args.data, the_one.EXPLORE, "explore", log=lambda s: print(s, flush=True))
    if args.search:
        found = search(args.data, log=lambda s: print(s, flush=True))
        for x in found[:15]:
            print(json.dumps(x))


if __name__ == "__main__":
    main()
