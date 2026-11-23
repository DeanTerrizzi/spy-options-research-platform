"""When during the day SPY moves, and when the strategies make or lose money.

    uv run spy0dte-hours                     # every strategy, on the recorded days
    uv run spy0dte-hours --strategy orb      # one strategy
    uv run spy0dte-hours --years             # every entry since 2023, judged

SPY's movement comes from the recorded 5-second bars: the average high-minus-low within
each half hour, across recorded days. Trades come from backtesting the strategies over
those days, grouped by the half hour they were entered in, so it shows which hours pay
and which cost. `spy0dte-compare --hours NAME` then tests strategies limited to the
promising hours, side by side with how they are now.

Over the years (`update`, nightly, and `summary`, the app's Conditions page; added
2026-11-04, at the owner's asking, and fixed then before any of it was looked at): the
recorded days are a few weeks, so this asks SPY's minute history from 2023 (history.py)
instead. Every entry the candle test kept for the strategies it can replay, taken as the bot
takes them, is followed to the strategy's own exits, and again with no target, held to the
3:45 PM flatten (`LENSES`: what most of them trade since 2026-10-28, exits.py), and priced as
the exit research prices a trade (reward_risk: the 0DTE option nearest SPY by Black and
Scholes at VIX1D's open times the time of day's curve, so the time decay and the curvature
that change through the day count), less the round trip's costs and the drag. Grouped by the
half hour the order went in (`SLOTS`, to 3:30 PM, when the bot stops opening trades), for
every strategy and by style, each half hour is judged:
- each of its trades against the average of the other trades of the same day (a good day
  lifts every half hour), counted trade by trade but judged by day (a day's trades move
  together: `_by_day`), allowing for luck across every half hour, style and lens compared at
  once (Bonferroni), and pointing the same way in the earlier and later half of the days:
  "better" or "worse";
- whether its trades made money after costs at all (the same, against zero);
- beside them, SPY's move the trade's way at the exit, in cents, before costs: whether the
  signals knew where SPY was going at that time of day, apart from the option's price.
The first run (2026-11-04) weighed each day's average alike, as conditions.py does; with
trades held all day one half hour's wins on a trend day then made every other half hour look
worse than its day, so each trade counts alike instead (`RUN_ONE` keeps what that run said).

It describes; it changes no trade. A finding is a lead to test with an hours setting
(`entry_windows`: `spy0dte-compare --hours`), judged on days it wasn't found on.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, time, timedelta
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from spy0dte.engine import Trade
from spy0dte.models import ET, Bar

MARKET_OPEN, MARKET_CLOSE = time(9, 30), time(16, 0)


def half_hour(ts: datetime) -> time:
    """The start of the half hour containing `ts`, New York time: 9:30, 10:00, ..."""
    local = ts.astimezone(ET)
    return time(local.hour, 0 if local.minute < 30 else 30)


def _label(start: time) -> str:
    end = (datetime.combine(date.min, start) + timedelta(minutes=30)).time()
    return f"{start:%H:%M}-{end:%H:%M}"


def movement_by_half_hour(bars_by_day: dict[date, list[Bar]]) -> dict[time, tuple[float, float]]:
    """Each half hour's average SPY range (dollars) and volume, over the recorded days."""
    ranges: dict[time, list[float]] = defaultdict(list)
    volumes: dict[time, list[float]] = defaultdict(list)
    for bars in bars_by_day.values():
        day: dict[time, list[Bar]] = defaultdict(list)
        for bar in bars:
            if MARKET_OPEN <= bar.start.astimezone(ET).time() < MARKET_CLOSE:
                day[half_hour(bar.start)].append(bar)
        for slot, inside in day.items():
            ranges[slot].append(max(b.high for b in inside) - min(b.low for b in inside))
            volumes[slot].append(sum(b.volume for b in inside))
    return {
        slot: (sum(ranges[slot]) / len(ranges[slot]), sum(volumes[slot]) / len(volumes[slot]))
        for slot in sorted(ranges)
    }


def trades_by_half_hour(trades: Iterable[Trade]) -> dict[time, list[float]]:
    """Trade results grouped by the half hour each trade was entered in."""
    groups: dict[time, list[float]] = defaultdict(list)
    for t in trades:
        groups[half_hour(t.opened)].append(t.pnl)
    return dict(sorted(groups.items()))


def format_movement(movement: dict[time, tuple[float, float]], days: int) -> str:
    if not movement:
        return "No recorded bars yet."
    biggest = max(r for r, _ in movement.values()) or 1.0
    lines = [
        f"SPY's average movement in each half hour ({days} recorded days; the range is the "
        "high minus the low):",
        "",
        f"{'Time':<13}{'Range':>7}{'Volume':>14}",
    ]
    for slot, (rng, volume) in movement.items():
        bar = "█" * max(1, round(rng / biggest * 30))
        lines.append(f"{_label(slot):<13}{rng:>7.2f}{volume:>14,.0f}  {bar}")
    return "\n".join(lines)


def format_trades_by_time(groups: dict[time, list[float]]) -> str:
    if not groups:
        return "  No trades."
    lines = [f"  {'Entered':<13}{'Trades':>7}{'Win %':>7}{'Net P&L':>10}"]
    for slot, pnls in groups.items():
        wins = sum(p > 0 for p in pnls)
        lines.append(
            f"  {_label(slot):<13}{len(pnls):>7}{wins / len(pnls):>7.0%}{sum(pnls):>10,.2f}"
        )
    return "\n".join(lines)


# --- over the years ---

METHOD = 1  # raise when the half hours, the exits followed or what's kept change: all redone
FOLDER = Path("history") / "time-of-day"
SUMMARY_FILE = Path("history") / "time-of-day.json"
SLOT = 30  # minutes
LAST = 360  # minutes after 9:30: 3:30 PM, when the bot stops opening trades (risk.py)
SLOTS = tuple(range(0, LAST, SLOT))  # each half hour's start, in minutes after 9:30
LENSES = ("own", "all day")  # their own exits; no target, held to the flatten
SCOPES = ("all", "scalp", "day")
MIN_TRADES = 100  # in a half hour, to judge it
MIN_DAYS = 20  # days with trades both in it and in other half hours
DAY, NAME, LENS, MINUTE, GAIN, MOVE = range(6)  # a kept trade's columns


def slot_label(start: int) -> str:
    """'9:30', '10:00', ... '3:30' for a half hour starting `start` minutes after 9:30."""
    t = datetime.combine(date.min, MARKET_OPEN) + timedelta(minutes=start)
    return f"{t.hour % 12 or 12}:{t.minute:02d}"


def _columns() -> dict[int, int]:
    from spy0dte import reward_risk

    return {reward_risk.AS_IS: 0, reward_risk.ALL_DAY: 1}  # exit's place: lens


def day_rows(data_dir: Path, day: date, level: float, ratios: list[float]):
    """The strategies' names and every trade they'd have taken on `day` in each lens: [0,
    strategy, lens, minutes after 9:30 the order went in, the option's gain before costs, SPY
    dollars its way when out]. None without the day."""
    from spy0dte import reward_risk

    columns = _columns()
    opened = datetime.combine(day, MARKET_OPEN, tzinfo=ET).timestamp()
    rows = []

    def each(k, c, a, move, gain):
        rows.append((0.0, k, columns[c], (a.time - opened) / 60, gain, move))

    found = reward_risk.day_results(data_dir, day, level, ratios, list(columns), each)
    if found is None:
        return None
    return found[0], np.array(rows, dtype=float).reshape(-1, 6)


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / FOLDER / f"{day}.npz"


def _load_day(data_dir: Path, day: date, current: str):
    path = _path(data_dir, day)
    if not path.exists():
        return None
    try:
        with np.load(path) as f:
            if str(f["stamp"]) != current:
                return None
            return [str(n) for n in f["names"]], f["rows"]
    except (OSError, ValueError, KeyError):
        return None


def _run(data_dir: Path, day: date, level: float, ratios: list[float]):
    return day, day_rows(data_dir, day, level, ratios)


def _stamp(ratios: list[float]) -> str:
    from spy0dte import reward_risk

    return f"{reward_risk.stamp(ratios)}-t{METHOD}"


def update(data_dir: Path, log=print, processes: int | None = None) -> dict:
    """Follow the days not yet kept for this test and pricing, then keep the summary."""
    from spy0dte import history, premium, reward_risk
    from spy0dte.scoreboard import workers

    ratios = [round(r * 20) / 20 for r in reward_risk.curve(data_dir)["ratios"]]
    current = _stamp(ratios)
    index = premium.load_index(data_dir)
    todo = [d for d in sorted(history.tested_days(data_dir))
            if d in index and _load_day(data_dir, d, current) is None]  # fmt: skip
    if todo:
        log(f"Sorting every entry by the time of day on {len(todo)} days of minutes...")
        levels = [index[d].open / 100 for d in todo]
        n = len(todo)
        processes = min(workers() if processes is None else processes, n)
        if processes > 1:
            with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
                done = list(pool.map(_run, [data_dir] * n, todo, levels, [ratios] * n,
                                     chunksize=8))  # fmt: skip
        else:
            done = [_run(data_dir, d, v, ratios) for d, v in zip(todo, levels, strict=True)]
        (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
        for day, found in done:
            if found is not None:
                names, rows = found
                np.savez_compressed(_path(data_dir, day), names=np.array(names), rows=rows,
                                    stamp=np.array(current))  # fmt: skip
    found = summary(data_dir, current)
    path = data_dir / SUMMARY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1))
    log(found["said"])
    return found


def load(data_dir: Path) -> dict | None:
    """The summary as the evening run last kept it."""
    path = data_dir / SUMMARY_FILE
    try:
        return json.loads(path.read_text()) if path.exists() else None
    except ValueError:
        return None


def _gather(data_dir: Path, current: str) -> tuple[list[date], list[str], np.ndarray]:
    """Every kept day's trades, with the day's place and the strategy's in one list of names."""
    from spy0dte.strategies import STRATEGIES

    days, names, parts = [], [], []
    where: dict[str, int] = {}
    for path in sorted((data_dir / FOLDER).glob("*.npz")):
        try:
            day = date.fromisoformat(path.stem)
        except ValueError:
            continue
        found = _load_day(data_dir, day, current)
        if found is None:
            continue
        day_names, rows = found
        rows = rows.copy()
        keep = np.ones(len(rows), dtype=bool)
        for i, name in enumerate(day_names):
            mine = rows[:, NAME] == i
            if name not in STRATEGIES:
                keep &= ~mine
                continue
            rows[mine, NAME] = where.setdefault(name, len(where))
        rows[:, DAY] = len(days)
        days.append(day)
        parts.append(rows[keep])
    names = sorted(where, key=where.get)
    return days, names, np.concatenate(parts) if parts else np.zeros((0, 6))


def _by_day(sums: list[float], counts: list[float], k: int) -> tuple[float, float, float, bool]:
    """A trade's average from each day's sum and number of trades (the days in time order),
    the range of it allowing for luck across `k` comparisons, judged by day (a day's trades
    move together, so each day's are taken as one: the ratio's error by the delta method), and
    whether it pointed the same way in the earlier and the later half of the days."""
    from scipy.stats import t

    from spy0dte.conditions import CONFIDENCE

    s, n = np.array(sums, dtype=float), np.array(counts, dtype=float)
    est = s.sum() / n.sum()
    days = len(s)
    errors = s - est * n
    se = np.sqrt(days / (days - 1) * (errors**2).sum()) / n.sum() if days > 1 else 0.0
    crit = float(t.ppf(1 - (1 - CONFIDENCE) / 2 / k, max(days - 1, 1)))
    half = days // 2
    first, second = s[:half].sum() / n[:half].sum(), s[half:].sum() / n[half:].sum()
    return (
        float(est),
        float(est - crit * se),
        float(est + crit * se),
        bool((first > 0) == (second > 0) == (est > 0)),
    )


def _judged(per_day: dict[int, tuple[float, float, float, float]], k: int) -> dict:
    """One half hour's days, each (its trades' total, their number, the others' total, their
    number), judged: each trade against the day's other trades, and on its own."""
    days = sorted(per_day)
    both = [d for d in days if per_day[d][1] and per_day[d][3]]
    mine = [d for d in days if per_day[d][1]]
    trades = sum(per_day[d][1] for d in mine)
    out = dict.fromkeys(("vs", "low", "high", "held", "made", "made_low", "made_high"))
    out |= {"verdict": "too few", "made_verdict": "too few"}
    if trades >= MIN_TRADES and len(both) >= MIN_DAYS:
        against = [per_day[d][0] - per_day[d][1] * per_day[d][2] / per_day[d][3] for d in both]
        diff, low, high, held = _by_day(against, [per_day[d][1] for d in both], k)
        verdict = "better" if low > 0 else "worse" if high < 0 else "no clear difference"
        made, made_low, made_high, _ = _by_day(
            [per_day[d][0] for d in mine], [per_day[d][1] for d in mine], k
        )
        made_verdict = ("made money" if made_low > 0 else "lost money" if made_high < 0
                        else "no clear result")  # fmt: skip
        out = {"vs": round(diff, 2), "low": round(low, 2), "high": round(high, 2), "held": held,
               "verdict": verdict, "made": round(made, 2), "made_low": round(made_low, 2),
               "made_high": round(made_high, 2), "made_verdict": made_verdict}  # fmt: skip
    return out


def summary(data_dir: Path, current: str | None = None) -> dict:
    """Every kept day's trades by the half hour they went in: for each lens, every strategy
    and each style, each half hour's trades, average after costs, SPY's move their way and the
    judgments (`_judged`)."""
    from spy0dte import history, reward_risk
    from spy0dte.strategies import STRATEGIES

    if current is None:
        ratios = [round(r * 20) / 20 for r in reward_risk.curve(data_dir)["ratios"]]
        current = _stamp(ratios)
    days, names, rows = _gather(data_dir, current)
    cost = history.COST + reward_risk._drag(data_dir)
    styles = np.array([STRATEGIES[n]().s.style for n in names] or [""])
    net = rows[:, GAIN] - cost
    slot = np.minimum((rows[:, MINUTE] // SLOT).astype(int), len(SLOTS) - 1)
    style = styles[rows[:, NAME].astype(int)] if len(rows) else np.array([])
    day = rows[:, DAY].astype(int)
    D, S = len(days), len(SLOTS)
    groups = {}
    for lens_i, lens in enumerate(LENSES):
        for scope in SCOPES:
            mask = rows[:, LENS] == lens_i
            if scope != "all":
                mask &= style == scope
            # totals[d, s] and counts[d, s]: each day's trades in each half hour
            totals = np.zeros((D, S))
            counts = np.zeros((D, S))
            moves = np.zeros(S)
            wins = np.zeros(S)
            np.add.at(totals, (day[mask], slot[mask]), net[mask])
            np.add.at(counts, (day[mask], slot[mask]), 1)
            np.add.at(moves, slot[mask], rows[mask, MOVE])
            np.add.at(wins, slot[mask], net[mask] > 0)
            groups[(lens, scope)] = (totals, counts, moves, wins)
    testable = sum(
        1
        for totals, counts, _, _ in groups.values()
        for s in range(S)
        if counts[:, s].sum() >= MIN_TRADES
        and ((counts[:, s] > 0) & (counts.sum(axis=1) - counts[:, s] > 0)).sum() >= MIN_DAYS
    )
    k = max(testable, 1)
    out = {lens: {} for lens in LENSES}
    for (lens, scope), (totals, counts, moves, wins) in groups.items():
        day_total, day_count = totals.sum(axis=1), counts.sum(axis=1)
        trades = int(counts.sum())
        slots = []
        for s in range(S):
            n = int(counts[:, s].sum())
            per_day = {d: (totals[d, s], counts[d, s], day_total[d] - totals[d, s],
                           day_count[d] - counts[d, s])
                       for d in range(D) if counts[d, s] or day_count[d]}  # fmt: skip
            slots.append({
                "slot": slot_label(SLOTS[s]), "until": slot_label(SLOTS[s] + SLOT), "trades": n,
                "per_trade": round(float(totals[:, s].sum() / n), 2) if n else None,
                "win_rate": round(float(wins[s] / n), 3) if n else None,
                "move": round(float(moves[s] / n * 100), 2) if n else None,  # cents its way
                **_judged(per_day, k),
            })  # fmt: skip
        out[lens][scope] = {
            "trades": trades,
            "per_trade": round(float(totals.sum() / trades), 2) if trades else None,
            "slots": slots,
        }
        out[lens][scope]["said"] = verdict(out[lens][scope])
    found = {
        "days": len(days),
        "first": str(days[0]) if days else None,
        "last": str(days[-1]) if days else None,
        "strategies": len(names),
        "cost": round(cost, 2),
        "comparisons": k,
        "min": {"trades": MIN_TRADES, "days": MIN_DAYS},
        "lenses": out,
        "run_one": RUN_ONE,
    }
    found["said"] = (
        f"Over {len(days)} days of minutes, {len(names)} strategies with their own exits: "
        + out["own"]["all"]["said"]
        if days
        else "No days of minutes sorted by the time of day yet."
    )
    return found


# What the first run said (2026-11-04), weighing each day's average alike: kept, since a
# difference that changes with how it's counted is too small to lean on.
RUN_ONE = (
    "On November 4, 2026 a first count that weighed each day alike found only 12:30 worse "
    "(−$1.88 a trade against the day's other trades), with their own exits."
)


def verdict(group: dict) -> str:
    """What one group's half hours say, in a sentence."""
    slots = [s for s in group["slots"] if s["trades"]]
    if not slots:
        return "no trades yet."
    paid = [f"{s['slot']}–{s['until']}" for s in slots if s["made_verdict"] == "made money"]
    clear = [s for s in slots if s["verdict"] in ("better", "worse") and s["held"]]
    said = (f"trades entered at {', '.join(paid)} made money after costs; " if paid
            else "no half hour's trades made money after costs; ")  # fmt: skip
    if clear:
        said += "against the other trades of the same days, " + "; ".join(
            f"{s['slot']}–{s['until']} did {s['verdict']} ({_signed(s['vs'])} a trade)"
            for s in clear
        )
        return said + ", in both halves of the days."
    return said + "no half hour did better or worse than the rest of its days beyond luck."


def _signed(x: float) -> str:
    return f"{'−' if x < 0 else '+'}${abs(x):,.2f}"


def format_years(found: dict) -> str:
    lines = [found["said"], ""]
    for lens, title in (("own", "Their own exits"), ("all day", "No target, held all day")):
        for scope in SCOPES:
            g = found["lenses"][lens][scope]
            if not g["trades"]:
                continue
            lines.append(f"{title}, {scope}: {g['trades']:,} trades, "
                         f"{_signed(g['per_trade'])} a trade")  # fmt: skip
            lines.append(f"  {'Entered':<8}{'Trades':>8}{'A trade':>10}{'SPY its way':>13}"
                         f"{'Vs the day':>12}  Judged")  # fmt: skip
            for s in g["slots"]:
                if not s["trades"]:
                    continue
                vs = _signed(s["vs"]) if s["vs"] is not None else "-"
                held = "" if s["held"] is None else ("" if s["held"] else ", flipped")
                lines.append(f"  {s['slot']:<8}{s['trades']:>8,}{_signed(s['per_trade']):>10}"
                             f"{s['move']:>11.1f}¢{vs:>12}  {s['verdict']}{held}; "
                             f"{s['made_verdict']}")  # fmt: skip
            lines.append("")
    return "\n".join(lines)


def main() -> None:
    from spy0dte.backtest import (
        _common_args,
        _selected_days,
        backtest_strategies,
        load_bars_csv,
    )
    from spy0dte.strategies import STRATEGIES, STYLES, style_of

    parser = argparse.ArgumentParser(
        description="When SPY moves, and when the strategies make or lose money."
    )
    _common_args(parser)
    parser.add_argument("--strategy", choices=list(STRATEGIES), help="only this strategy")
    parser.add_argument("--years", action="store_true", help="every entry since 2023, judged")
    args = parser.parse_args()
    if args.years:
        print(format_years(update(args.data)))
        return
    days = _selected_days(args)

    bars_by_day = {}
    for day in days:
        path = args.data / "bars" / f"{day}.csv"
        if path.exists():
            bars_by_day[day] = list(load_bars_csv(path))
    print(format_movement(movement_by_half_hour(bars_by_day), len(bars_by_day)))

    names = [args.strategy] if args.strategy else list(STRATEGIES)
    print(f"\nBacktesting {len(names)} strategies over {len(days)} days...\n")
    results = backtest_strategies(names, args, days)
    print("Trades by the half hour they were entered in:\n")
    for style, title in STYLES.items():
        trades = [t for n, r in results.items() if style_of(n) == style for t in r.trades]
        if any(style_of(n) == style for n in names):
            print(f"{title}\n{format_trades_by_time(trades_by_half_hour(trades))}\n")
    print(
        "Judge hours on many trades; with only a few days recorded, one day's news or trend "
        "can dominate.\nTo test a strategy limited to certain hours: "
        "uv run spy0dte-compare --hours morning"
    )


if __name__ == "__main__":
    main()
