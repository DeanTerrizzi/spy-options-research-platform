"""The search for Dean's Strategy (2026-11-07, the owner's; the strategy is deans.py): every
combination of two or three basic indicators, one trade a day from 9:45 to 11:00 AM, the same
risk every day at 1 : 2, at same-day options' real bid and ask by the minute (ThetaData's), on
the exploring years only (2023-2024, The One's `EXPLORE`).

Fixed before any result was looked at:
- **The indicators** (`GAUGES`), each with the settings a trader would try, on 1-, 3- and
  5-minute candles: EMA crossovers (3/8, 5/13, 9/21, 12/26, 20/50), price against an EMA (9,
  20, 50), RSI (7, 14), MACD (12/26/9, 8/17/9, 5/35/5), Bollinger Bands (20 at 2 and 1.5, 10
  at 2), the stochastic (14, 5), VWAP, ADX with its DI lines (7, 14), CCI (14, 20), and the
  30-minute trend every strategy keeps. Each read as states and events (deans.STATES,
  deans.EVENTS), by indicators.py's own code, started fresh each morning as the live bot does.
- **The combinations** (`rules`): a trigger (an event) with one or two confirmations (states)
  agreeing, or two or three states all agreeing at once (no trigger).
- **The trade:** the first entry on a candle closing from 9:45 up to 11:00, one a day; one
  contract `strike` dollars in the money (1, 0, -1, -2) whose spread is at most 5 cents
  (the bot's `max_spread`), bought at the ask of the minute the candle ends; out once its bid
  is `stop` dollars under what was paid (`STOPS`: $0.15 to $1.00, the same risk every day) or
  twice that over it, else at 3:45 PM, on the bid of each minute after; tastytrade's fees.
- **What's best** (the owner's: "the most green days per month"): the most days a month that
  made money after fees, among the versions that made money in all with at least
  `the_one.MIN_TRADES` trades; a tie goes to the one that made more. That one is written down
  as The One's next idea, unchanged, before its single check on 2025 to 2026-11-04.

    uv run python -m spy0dte.deans_search            # the exploring years (built once already)
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import multiprocessing
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from spy0dte import deans, history, the_one
from spy0dte import indicator_search as search
from spy0dte.models import ET, Bar

FILE = search.FOLDER / "deans-found.json"
FIRST, LAST = 14, 88  # the 1-minute candles ending 9:45 and 10:59
W = LAST - FIRST + 1
READ_TO = LAST + 1  # minutes read each morning (9:30 to 10:59)
TFS = (1, 3, 5)
GAUGES = {
    "ema": [(3, 8), (5, 13), (9, 21), (12, 26), (20, 50)],
    "price-ema": [(9,), (20,), (50,)],
    "rsi": [(7,), (14,)],
    "macd": [(12, 26, 9), (8, 17, 9), (5, 35, 5)],
    "bollinger": [(20, 2.0), (20, 1.5), (10, 2.0)],
    "stochastic": [(14,), (5,)],
    "vwap": [()],
    "adx": [(7,), (14,)],
    "cci": [(14,), (20,)],
}
STRIKES = (1, 0, -1, -2)  # dollars in the money
STOPS = (0.15, 0.25, 0.35, 0.50, 0.75, 1.00)  # dollars an option: the risk, every day
MAX_SPREAD = 0.05
KEEP = 500


def parts() -> tuple[list[deans.Part], list[deans.Part]]:
    """(states, events) tried."""
    states, events = [], []
    for name, settings in GAUGES.items():
        for tf, s in itertools.product(TFS, settings):
            if name != "vwap" or tf == 1:  # VWAP's side is the same on any candles
                for how in deans.STATES[name]:
                    if not (name == "bollinger" and how == "over-middle" and s == (20, 1.5)):
                        states.append(deans.Part(name, tf, s, how))  # (the 20's middle again)
            for how in deans.EVENTS[name]:
                events.append(deans.Part(name, tf, s, how))
    states.append(deans.Part("trend", 30, (), "trend"))
    return states, events


# --- the days ---


def bars_of(d: search.Days, i: int) -> list[Bar]:
    day = datetime.fromisoformat(d.days[i]).date()
    start = datetime.combine(day, datetime.min.time().replace(hour=9, minute=30), tzinfo=ET)
    out = []
    for m in range(READ_TO):
        o, h, low, c, v = (float(x) for x in d.spy[i, m])
        at = start + timedelta(minutes=m)
        out.append(Bar("SPY", at, at + timedelta(minutes=1), o, h, low, c, v))
    return out


def before_open(data_dir: Path, days: list[str]) -> list[list[Bar]]:
    """Each day's SPY minutes from 9:20 to the open: the bot starts at 9:20 and its indicators
    see those candles too (`history.REPLAY_FROM`), as the real-price replay feeds them."""
    out = []
    for day in days:
        _, bars = history.spy_minutes(data_dir, datetime.fromisoformat(day).date())
        out.append(
            [b for b in bars if history.REPLAY_FROM <= b.start.astimezone(ET).time() < history.OPEN]
        )
    return out


def readings(d: search.Days, daily, chosen: list[deans.Part],
             early: list[list[Bar]] | None = None) -> np.ndarray:  # fmt: skip
    """Each part's reading after each 1-minute candle in the window: parts by days by window
    minutes, from fresh indicators each morning, fed the minutes from 9:20 (`early`) as the
    bot is, and the trend seeded from the days before."""
    out = np.zeros((len(chosen), len(d.days), W), dtype=np.int8)
    for i, day in enumerate(d.days):
        gauges = {p.gauge: deans.Gauge(*p.gauge) for p in chosen}
        closes = daily.half_hour_closes(datetime.fromisoformat(day).date(), 40) if daily else []
        for g in gauges.values():
            g.seed(closes)
        for bar in early[i] if early else ():
            for g in gauges.values():
                g.update(bar)
        for m, bar in enumerate(bars_of(d, i)):
            for g in gauges.values():
                g.update(bar)
            if m >= FIRST:
                for j, p in enumerate(chosen):
                    out[j, i, m - FIRST] = gauges[p.gauge].read(p.how)
    return out


def trades(d: search.Days) -> tuple[np.ndarray, np.ndarray]:
    """(offered, pnl): whether each strike's option could be bought after each window candle
    (days, minutes, call/put, strike), and its result in dollars under each stop (days,
    minutes, call/put, strike, stop)."""
    offered = np.zeros((len(d.days), W, 2, len(STRIKES)), dtype=bool)
    pnl = np.zeros((len(d.days), W, 2, len(STRIKES), len(STOPS)))
    fees = search.OPEN_FEE + search.CLOSE_FEE
    minutes = np.arange(FIRST, LAST + 1)
    length = search.FLAT - (FIRST + 2) + 1
    steps = np.minimum(minutes[:, None] + 2 + np.arange(length)[None, :], search.FLAT)
    stops = np.array(STOPS)
    for i in range(len(d.days)):
        spot = d.spy[i, FIRST : LAST + 1, 3]
        for side, sign in ((0, 1), (1, -1)):
            q = d.quotes[i, side].astype(np.float64)  # strike, minute, (bid, ask)
            bids = np.round(q[:, :, 0], 2)
            for t in range(1, bids.shape[1]):  # a missing bid is the last one
                gap = np.isnan(bids[:, t])
                bids[gap, t] = bids[gap, t - 1]
            bids = np.nan_to_num(bids, nan=0.0)
            for s, strike in enumerate(STRIKES):
                k = np.round(spot).astype(int) - sign * strike - int(d.centres[i]) + search.STRIKES
                inside = (k >= 0) & (k <= 2 * search.STRIKES)
                k = np.clip(k, 0, 2 * search.STRIKES)
                bid0, ask = q[k, minutes + 1, 0], np.round(q[k, minutes + 1, 1], 2)
                ok = inside & (ask > 0) & (bid0 > 0) & (ask - bid0 <= MAX_SPREAD + 1e-9)
                offered[i, :, side, s] = ok
                path = bids[k[:, None], steps]  # minutes, steps
                low = (ask[:, None] - stops[None, :])[:, :, None]
                high = (ask[:, None] + 2 * stops[None, :])[:, :, None]
                down = path[:, None, :] <= low + 1e-9
                up = path[:, None, :] >= high - 1e-9
                first_down = np.where(down.any(2), down.argmax(2), length)
                first_up = np.where(up.any(2), up.argmax(2), length)
                at = np.minimum(np.minimum(first_down, first_up), length - 1)
                sold = np.take_along_axis(path, at, axis=1)  # minutes, stops
                pnl[i, :, side, s] = np.where(ok[:, None], (sold - ask[:, None]) * 100 - fees, 0)
    return offered, pnl


# --- the search ---

_G: dict = {}  # what the worker processes share (set before they start)


def _first(hits: np.ndarray, axis: int) -> np.ndarray:
    return np.where(hits.any(axis), hits.argmax(axis), W)


def _judge(up: np.ndarray, down: np.ndarray) -> dict:
    """Every rule in a batch (up, down: rules, days, minutes) under every strike and stop."""
    offered, pnl, months = _G["offered"], _G["pnl"], _G["months"]
    n_days = up.shape[1]
    fu = _first(up[..., None] & offered[None, :, :, 0, :], 2)  # rules, days, strikes
    fd = _first(down[..., None] & offered[None, :, :, 1, :], 2)
    side = (fd < fu).astype(int)
    m = np.minimum(fu, fd)
    traded = m < W
    days = np.arange(n_days)[None, :, None]
    strikes = np.arange(len(STRIKES))[None, None, :]
    got = pnl[days, np.minimum(m, W - 1), side, strikes]  # rules, days, strikes, stops
    got = np.where(traded[..., None], got, 0.0)
    half = n_days // 2
    return {
        "trades": traded.sum(1),  # rules, strikes
        "total": got.sum(1),  # rules, strikes, stops
        "green": (got > 0).sum(1),
        "first": got[:, :half].mean(1),
        "second": got[:, half:].mean(1),
        "sd": got.std(1, ddof=1),
        "months": months,
    }


def _batch(job: tuple) -> tuple[int, list[tuple]]:
    """A trigger (or none) and the confirmations fixed (`fixed`), with each one more of `more`
    (and, with a trigger, none more): how many rules were judged, and the versions that made
    money with enough trades."""
    trig, fixed, more = job
    UP, DOWN, signed = _G["UP"], _G["DOWN"], _G["signed"]
    base_up = np.ones(UP.shape[1:], dtype=bool) if trig is None else UP[trig].copy()
    base_down = np.ones(UP.shape[1:], dtype=bool) if trig is None else DOWN[trig].copy()
    for f in fixed:
        base_up &= UP[f]
        base_down &= DOWN[f]
    rows = ([None] if trig is not None else []) + list(more)
    if trig is None:  # no trigger: one of the states at least must say which way
        rows = [r for r in rows if any(signed[i] for i in (*fixed, r))]
    if not rows:
        return 0, []
    up = np.stack([base_up if r is None else base_up & UP[r] for r in rows])
    down = np.stack([base_down if r is None else base_down & DOWN[r] for r in rows])
    j = _judge(up, down)
    out = []
    n = up.shape[1]
    for i, r in enumerate(rows):
        confirms = tuple(fixed) + (() if r is None else (r,))
        for k in range(len(STRIKES)):
            count = int(j["trades"][i, k])
            if count < the_one.MIN_TRADES:
                continue
            for x in range(len(STOPS)):
                total = float(j["total"][i, k, x])
                if total <= 0:
                    continue
                out.append((trig, confirms, k, x, count, total, int(j["green"][i, k, x]),
                            float(j["first"][i, k, x]), float(j["second"][i, k, x]),
                            float(j["sd"][i, k, x]), n))  # fmt: skip
    return len(rows), out


def _start(shared: dict) -> None:
    _G.update(shared)


def jobs(n_states: int, events: list[int]) -> list[tuple]:
    """Each trigger with one or two confirmations; then two or three states with no trigger."""
    states = list(range(n_states))
    out = [(t, (a,), states[a + 1 :]) for t in events for a in states]
    out += [(None, (a,), states[a + 1 :]) for a in states]
    out += [(None, (a, b), states[b + 1 :]) for a, b in itertools.combinations(states, 2)]
    return out


def run(data_dir: Path, name: str = "explore", log=print, processes: int = 6) -> dict:
    """Search the kept days; keep the best by green days a month, and the counts."""
    from spy0dte.report_card import _t

    d = search.load(data_dir, name)
    daily = history._daily(data_dir)
    states, events = parts()
    log(f"{len(d.days)} days, {d.days[0]} to {d.days[-1]}: reading {len(states)} states and "
        f"{len(events)} events.")  # fmt: skip
    every = states + events
    found = readings(d, daily, every, before_open(data_dir, d.days))
    used = [i for i in range(len(every)) if found[i].any()]  # never ready in the window: out
    dropped = [every[i].label() for i in range(len(every)) if i not in used]
    states_used = [i for i in used if i < len(states)]
    events_used = [i for i in used if i >= len(states)]
    order = states_used + events_used
    found = found[order]
    chosen = [every[i] for i in order]
    unsigned = np.array([p.how in deans.UNSIGNED for p in chosen])
    UP = found == 1
    DOWN = np.where(unsigned[:, None, None], found == 1, found == -1)
    log(f"{len(dropped)} readings never ready in the window, left out. Pricing the trades.")
    offered, pnl = trades(d)
    months = len({day[:7] for day in d.days})
    shared = {"UP": UP, "DOWN": DOWN, "offered": offered, "pnl": pnl, "months": months,
              "signed": [not u for u in unsigned]}  # fmt: skip
    work = jobs(len(states_used), list(range(len(states_used), len(chosen))))
    rows: list[tuple] = []
    rules = made_money = 0
    ctx = multiprocessing.get_context("fork")
    with ctx.Pool(processes, initializer=_start, initargs=(shared,)) as pool:
        for n, (judged, batch) in enumerate(pool.imap_unordered(_batch, work, chunksize=8), 1):
            rules += judged
            made_money += len(batch)
            rows.extend(batch)
            if n % 1000 == 0:
                log(f"{n:,} of {len(work):,} groups searched, {rules:,} rules; "
                    f"{made_money:,} versions made money.")  # fmt: skip
            if len(rows) > 200_000:
                rows = _pruned(rows)
    versions = rules * len(STRIKES) * len(STOPS)
    rows = _pruned(rows)
    tried = the_one.TRIED + 1

    def described(r: tuple) -> dict:
        trig, confirms, k, x, count, total, green, h1, h2, sd, n = r
        rule = deans.Rule(None if trig is None else chosen[trig],
                          tuple(chosen[i] for i in confirms))  # fmt: skip
        mean = total / n
        low = mean - _t(1 - 0.05 / tried, n - 1) * sd / math.sqrt(n)
        return {
            "rule": rule.label(), "trigger": None if trig is None else _part(chosen[trig]),
            "confirms": [_part(chosen[i]) for i in confirms],
            "strike": STRIKES[k], "stop": STOPS[x], "trades": count,
            "green_days": green, "green_a_month": round(green / months, 2),
            "won": round(green / count, 3), "total": round(total, 2),
            "per_day": round(mean, 2), "low": round(low, 2), "halves": [round(h1, 2), round(h2, 2)],
        }  # fmt: skip

    by_total = sorted(rows, key=lambda r: -r[5])[:50]
    kept = {
        "days": len(d.days), "first": d.days[0], "last": d.days[-1], "months": months,
        "versions": versions, "made_money": made_money, "left_out": dropped,
        "best": [described(r) for r in rows[:KEEP]],
        "most_made": [described(r) for r in by_total],
    }  # fmt: skip
    (data_dir / FILE).write_text(json.dumps(kept, indent=1))
    return kept


def _pruned(rows: list[tuple]) -> list[tuple]:
    """The best `KEEP` by green days (then by what they made), and the 50 that made most."""
    best = sorted(rows, key=lambda r: (-r[6], -r[5]))[:KEEP]
    most = sorted(rows, key=lambda r: -r[5])[:50]
    return best + [r for r in most if r not in best]


def _part(p: deans.Part) -> dict:
    return {"name": p.name, "tf": p.tf, "settings": list(p.settings), "how": p.how}


def part_of(x: dict) -> deans.Part:
    return deans.Part(x["name"], x["tf"], tuple(x["settings"]), x["how"])


# --- one rule, for The One's check ---


def day_results(d: search.Days, daily, rule: deans.Rule, strike: int, stop: float,
                early: list[list[Bar]] | None = None) -> list[dict]:  # fmt: skip
    """`rule` on each kept day: its one trade's result, or no signal."""
    chosen = list(rule.parts())
    found = readings(d, daily, chosen, early)
    up = np.ones(found.shape[1:], dtype=bool)
    down = up.copy()
    for j, p in enumerate(chosen):
        unsigned = p.how in deans.UNSIGNED
        up &= found[j] == 1
        down &= found[j] == 1 if unsigned else found[j] == -1
    if rule.trigger is None and all(p.how in deans.UNSIGNED for p in rule.confirms):
        up[:] = down[:] = False
    offered, pnl = trades(d)
    k, x = STRIKES.index(strike), STOPS.index(stop)
    out = []
    for i, day in enumerate(d.days):
        fu = _first(up[i] & offered[i, :, 0, k], 0)
        fd = _first(down[i] & offered[i, :, 1, k], 0)
        m = min(fu, fd)
        if m == W:
            out.append({"day": day, "pnl": 0.0, "skipped": "no signal"})
            continue
        side = int(fd < fu)
        out.append({"day": day, "pnl": round(float(pnl[i, m, side, k, x]), 2), "trades": 1,
                    "side": "put" if side else "call",
                    "at": f"{9 + (31 + FIRST + m) // 60}:{(31 + FIRST + m) % 60:02d}"})  # fmt: skip
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    kept = run(args.data, log=lambda s: print(s, flush=True))
    print(f"{kept['versions']:,} versions, {kept['made_money']:,} made money.")
    for x in kept["best"][:20]:
        print(json.dumps(x))


if __name__ == "__main__":
    main()
