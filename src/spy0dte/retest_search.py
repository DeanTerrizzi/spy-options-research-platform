"""The break-and-retest search (2026-11-07, The One, at the owner's asking: "see if we can come
up with a break and retest strategy that will be profitable over the years ... run different
scenarios on how it works and experiment with different times to take profit and cut
losses"): SPY breaks a level, comes back to test it from the other side, holds, and the trade
goes the break's way, with same-day options at their real bid and ask by the minute
(ThetaData's, as indicator_search.py has them).

Fixed before any result was looked at:
- Levels (`LEVELS`): the opening range's high and low after 5, 15, 30 or 60 minutes, and the
  day before's high and low (the daily history, never the day itself). A break up trades calls,
  a break down puts; each level's side at most once a day.
- How it works (`Pattern`): on 1- or 5-minute candles, a break is a close beyond the level (by
  nothing or by 0.05% of it); a retest is a candle reaching back to the level (to it, or within
  0.05% of it) within 15, 30 or 60 minutes of the break; the entry is that candle's close if it
  closes on the break's side ("touch"), or the first candle after it closing the break's way
  and on its side ("turn"). A close 0.05% back through the level first ends the break, and a
  later close beyond it is a new one.
- Around it (`Setup`): with or without SPY on the trade's side of the day's VWAP; at most 1 or
  2 entries a day; the option $2 in the money, at it, or $2 out of it. Entries from the candle
  ending 9:45 to the one ending 3:31.
- Exits (`EXITS`), as the bot exits, in SPY's terms: the stop just past the retest's extreme
  ($0.05 past it, or 0.1% of SPY further), the risk being from the entry to it; a target of 1,
  1.5, 2 or 3 times the risk or none; held 30, 60 or 120 minutes or to 3:45 PM. A stop and a
  target reached within the same minute count as the stop.
- Fills: bought at the ask at the entry candle's end; sold at the lower of the bids either side
  of the minute a stop or target is reached (at the bid when time is up or at 3:45); tastytrade's
  fees (the_one.fee). One contract a trade.

It searches the exploring years only (`search`, 2023-2024: the_one.EXPLORE); The One's rules
decide the rest: the best is written down as an idea before its single check on the checking
years, against a bar raised for every idea.

    uv run python -m spy0dte.retest_search
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

import numpy as np

from spy0dte import history, the_one
from spy0dte import indicator_search as search

FILE = search.FOLDER / "retest-found.json"
FIRST_ENTRY = 14  # the candle ending 9:45
LAST_ENTRY = search.LAST_ENTRY
FLAT = search.FLAT
FAIL = 0.0005  # a close this far back through the level ends the break
MIN_RISK = 0.10  # dollars of SPY: a stop closer than this isn't a trade
LEVELS = ("or5", "or15", "or30", "or60", "day-before")


@dataclass(frozen=True)
class Pattern:
    level: str
    tf: int  # candle minutes
    margin: float  # how far beyond the level a break closes, as a share of it
    near: float  # how close a retest comes, as a share of the level
    window: int  # minutes after the break the retest must come within
    entry: str  # "touch" or "turn"


@dataclass(frozen=True)
class Setup:
    with_vwap: bool
    most: int
    strike: int


PATTERNS = [Pattern(*p) for p in itertools.product(LEVELS, (1, 5), (0.0, 0.0005), (0.0, 0.0005),
                                                    (15, 30, 60), ("touch", "turn"))]  # fmt: skip
SETUPS = [Setup(*s) for s in itertools.product((False, True), (1, 2), (2, 0, -2))]
STOPS = ("retest", "wider")
TARGETS = (1.0, 1.5, 2.0, 3.0, None)
HOLDS = (30, 60, 120, None)
EXITS = list(itertools.product(STOPS, TARGETS, HOLDS))


def levels(d: search.Days, before: dict[str, tuple[float, float]], level: str):
    """Each day's (high, low, the first minute index it's known after), or None."""
    out = []
    for day in range(len(d.days)):
        if level == "day-before":
            found = before.get(d.days[day])
            out.append(None if found is None else (found[0], found[1], 0))
            continue
        n = int(level[2:])
        out.append((float(d.spy[day, :n, 1].max()), float(d.spy[day, :n, 2].min()), n))
    return out


def day_before(data_dir: Path, days: list[str]) -> dict[str, tuple[float, float]]:
    """Each day's previous trading day's high and low, from the daily history (never the day)."""
    bars = sorted(history._daily(data_dir)._bars, key=lambda b: b.day)
    out, i = {}, 0
    for day in sorted(days):
        wanted = date.fromisoformat(day)
        while i < len(bars) and bars[i].day < wanted:
            i += 1
        if i:
            out[day] = (bars[i - 1].high, bars[i - 1].low)
    return out


def finds(d: search.Days, p: Pattern, known: list) -> list[tuple[int, int, int, float]]:
    """(day, minute index of the entry candle's last minute, side, the retest's extreme) of
    every entry the pattern makes, each level's side at most once a day."""
    out = []
    for day in range(len(d.days)):
        found = known[day]
        if found is None:
            continue
        high, low, ready = found
        bars = d.spy[day]
        for side, level in ((1, high), (-1, low)):
            broke = touched = None  # minute indexes
            armed = False  # a break counts only from inside the level (not a gap past it)
            extreme = 0.0
            first = max(ready, 0) + p.tf - 1
            first += (-(first + 1)) % p.tf  # the first whole candle after the level is known
            for end in range(first, min(LAST_ENTRY, search.MINUTES - 1) + 1, p.tf):
                start = end - p.tf + 1
                close = float(bars[end, 3])
                hi, lo = (
                    float(bars[start : end + 1, 1].max()),
                    float(bars[start : end + 1, 2].min()),
                )
                beyond = (close - level) * side
                if broke is None:
                    if beyond <= 0:
                        armed = True
                    elif armed and beyond > p.margin * level:
                        broke, armed = end, False
                    continue
                if beyond < -FAIL * level:  # back through it: the break is over
                    broke = touched = None
                    armed = True
                    continue
                reach = lo if side > 0 else hi
                if touched is None:
                    if end - broke > p.window:  # no retest in time: wait to be inside again
                        broke = None
                        continue
                    if (reach - level) * side > p.near * level:
                        continue
                    touched, extreme = end, reach
                    if p.entry == "turn" or beyond <= 0:
                        continue
                else:
                    extreme = min(extreme, reach) if side > 0 else max(extreme, reach)
                    turned = (close - float(bars[start, 0])) * side > 0
                    if not (turned and beyond > 0):
                        if end - broke > p.window + 30:  # a retest that never turns
                            broke = touched = None
                        continue
                if end < FIRST_ENTRY:  # too early to trade: this break is spent
                    broke = touched = None
                    continue
                out.append((day, end, side, extreme))
                break
    out.sort(key=lambda x: (x[0], x[1]))
    return out


def outcomes(d: search.Days, chosen, strike: int) -> np.ndarray:
    """Each entry's result in dollars under every exit in EXITS (NaN where the option wasn't
    offered or the risk too small): entries by exits."""
    out = np.full((len(chosen), len(EXITS)), np.nan)
    fees = search.OPEN_FEE + search.CLOSE_FEE
    for i, (day, end, side, extreme) in enumerate(chosen):
        spot = float(d.spy[day, end, 3])
        k = round(spot) - side * strike - d.centres[day] + search.STRIKES
        if not 0 <= k <= 2 * search.STRIKES:
            continue
        q = d.quotes[day, 0 if side > 0 else 1, k]
        ask = q[end + 1, 1]
        if not ask > 0 or end + 1 >= FLAT:
            continue
        bids = q[:, 0].astype(np.float64).copy()
        for m in range(end + 1, FLAT + 1):  # carry the last bid over gaps
            if np.isnan(bids[m]):
                bids[m] = bids[m - 1] if m > end + 1 else 0.0
        later = d.spy[day, end + 1 : FLAT]  # the candles after the entry, to 3:44
        highs, lows = later[:, 1], later[:, 2]
        for s, stop_kind in enumerate(STOPS):
            stop = extreme - side * (0.05 + (0.001 * spot if stop_kind == "wider" else 0.0))
            risk = (spot - stop) * side
            if risk < MIN_RISK:
                continue
            hit = np.flatnonzero((lows <= stop) if side > 0 else (highs >= stop))
            stop_at = int(hit[0]) if len(hit) else None
            for t, target in enumerate(TARGETS):
                target_at = None
                if target is not None:
                    goal = spot + side * target * risk
                    hit = np.flatnonzero((highs >= goal) if side > 0 else (lows <= goal))
                    target_at = int(hit[0]) if len(hit) else None
                event = None  # (candle offset, price)
                if stop_at is not None and (target_at is None or stop_at <= target_at):
                    event = stop_at
                elif target_at is not None:
                    event = target_at
                for h, hold in enumerate(HOLDS):
                    out_at = FLAT if hold is None else min(FLAT, end + 1 + hold)
                    if event is not None and end + 2 + event <= out_at:
                        m = end + 1 + event  # the candle's own minute index
                        price = min(bids[m], bids[m + 1])
                    else:
                        price = bids[out_at]
                    j = (s * len(TARGETS) + t) * len(HOLDS) + h
                    out[i, j] = (price - ask) * 100 - fees
    return out


def chosen_for(d: search.Days, entries, setup: Setup, vw: np.ndarray) -> list[int]:
    """Indexes into `entries` the setup takes: on VWAP's side if asked, at most `most` a day."""
    out, taken = [], {}
    for i, (day, end, side, _) in enumerate(entries):
        if setup.with_vwap and (d.spy[day, end, 3] - vw[day, end]) * side <= 0:
            continue
        if taken.get(day, 0) >= setup.most:
            continue
        taken[day] = taken.get(day, 0) + 1
        out.append(i)
    return out


def search_all(data_dir: Path, name: str = "explore", log=print) -> dict:
    """Every pattern, setup and exit on the kept exploring days; kept, best first."""
    d = search.load(data_dir, name)
    vw = search.vwap(d)
    before = day_before(data_dir, d.days)
    tried = the_one.TRIED + 1
    n_days, half = len(d.days), len(d.days) // 2
    known = {lv: levels(d, before, lv) for lv in LEVELS}
    found = []
    for n, p in enumerate(PATTERNS, 1):
        entries = finds(d, p, known[p.level])
        if len(entries) < the_one.MIN_TRADES:
            continue
        results = {k: outcomes(d, entries, k) for k in {s.strike for s in SETUPS}}
        for setup in SETUPS:
            picked = chosen_for(d, entries, setup, vw)
            rows = results[setup.strike][picked]
            at = np.array([entries[i][0] for i in picked], dtype=np.int64)
            by_day = np.zeros((n_days, len(EXITS)))
            np.add.at(by_day, at, np.nan_to_num(rows))
            counts = (~np.isnan(rows)).sum(axis=0)
            for j, exit_ in enumerate(EXITS):
                daily, traded = by_day[:, j], int(counts[j])
                if traded < the_one.MIN_TRADES:
                    continue
                mean, sd = daily.mean(), daily.std(ddof=1)
                low = mean - search._t(tried, n_days) * sd / math.sqrt(n_days)
                found.append({
                    "pattern": asdict(p), "setup": asdict(setup),
                    "exit": {"stop": exit_[0], "target": exit_[1], "hold": exit_[2]},
                    "trades": traded, "per_day": round(float(mean), 2),
                    "per_trade": round(float(daily.sum() / traded), 2),
                    "t": round(float(mean / (sd / math.sqrt(n_days))), 2) if sd else 0.0,
                    "low": round(float(low), 2), "total": round(float(daily.sum()), 2),
                    "halves": [round(float(daily[:half].mean()), 2),
                               round(float(daily[half:].mean()), 2)],
                })  # fmt: skip
        if n % 20 == 0:
            log(f"{n} of {len(PATTERNS)} patterns searched.")
    found.sort(key=lambda x: -x["t"])
    made = sum(x["total"] > 0 for x in found)
    kept = {"days": n_days, "first": d.days[0], "last": d.days[-1], "versions": len(found),
            "made_money": made, "tried": tried, "found": found[:500],
            "worst": sorted(found, key=lambda x: x["t"])[:20]}  # fmt: skip
    (data_dir / FILE).write_text(json.dumps(kept, indent=1))
    return kept


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    kept = search_all(args.data, log=lambda s: print(s, flush=True))
    print(f"{kept['versions']} versions on {kept['days']} days ({kept['first']} to "
          f"{kept['last']}); {kept['made_money']} made money.")  # fmt: skip
    for x in kept["found"][:15]:
        print(json.dumps(x))


if __name__ == "__main__":
    main()
