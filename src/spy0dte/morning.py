"""The morning window: entries 9:45 to 11:00, and after it only on a trend day
(docs/MORNING-WINDOW.md).

The owner's idea (2026-11-07): trade when SPY's options are busiest, 9:45 to 11:00 AM, and
after 11 only on a clear trend day. Its rule was written down before any day was replayed
(docs/MORNING-WINDOW.md), and this follows it:

- The same strategies as the real-price replay's option buyers (dte.names), at the same-day
  options' real bid and ask by the minute, through the bot's own engine, limits, fees and fills,
  with the exits fixed as the bot's fallback from 2026-11-09 (`exits.RR_FALLBACK`).
- Three ways (`WAYS`): all day; the window (`WINDOW`, by the end of the strategy's candle);
  the window and, from 11:00, entries in the trend's direction on a trend day (`trend_of`).
  The window is this test's own wrapper around each strategy's entries (`gated`): the
  trading code isn't touched.
- Each way judged by day against leaving as many trades out at random (`summary`), since
  leaving out trades loses less whenever the average trade loses; the bar raised for the two
  ways tried (`TRIED`), and both halves of the days, by date, the same way.

Usage:
    uv run python -m spy0dte.morning              # 2023 to 2026-11-04, then the verdicts
    uv run python -m spy0dte.morning --holdout    # 2020-2022, once, only for what passed

It only measures: nothing trades on it.
"""

from __future__ import annotations

import argparse
import json
import types
from concurrent.futures import ProcessPoolExecutor
from datetime import date, time
from multiprocessing import get_context
from pathlib import Path

from spy0dte import dte, history, real_prices, thetadata
from spy0dte.models import ET

METHOD = 1  # raise when what's replayed, how it's judged or what's kept changes
WAYS = ("all", "window", "trend")
TRIED = len(WAYS) - 1  # each against skipping as many at random
WINDOW = (time(9, 45), time(11, 0))  # entries decided from 9:45 up to 11:00
DECIDED_AT = time(11, 0)  # a trend day is decided from the minutes ending by then
OPEN = time(9, 30)
SIDE_FROM = time(10, 1)  # every minute's close ending from here to 11:00 on the move's side
RANGE_DAYS = 14  # the usual daily range: high minus low over the days before
MOVE_SHARE = 0.5  # the move from the open, as a share of the usual range
FIRST_SPAN = dte.FIRST_SPAN
HOLDOUT = dte.HOLDOUT
FOLDER = Path("morning")
SUMMARY_FILE = FOLDER / "summary.json"
HOLDOUT_FILE = FOLDER / "holdout.json"


def usual_range(daily, day: date, days: int = RANGE_DAYS) -> float | None:
    """SPY's average high minus low over the `days` trading days before `day`, or None."""
    bars = [b for b in getattr(daily, "_bars", []) if b.day < day][-days:]
    if len(bars) < days:
        return None
    return sum(b.high - b.low for b in bars) / days


def trend_of(minutes: list, usual: float | None) -> int:
    """+1 for an up trend day, -1 for a down one, 0 otherwise, from SPY's minutes ending by
    11:00 (`DECIDED_AT`) only: the move from the 9:30 open to the 10:59 minute's close is at
    least `MOVE_SHARE` of the `usual` range, and every minute's close ending from 10:01 to
    11:00 is on the move's side of VWAP from 9:30."""
    if not usual:
        return 0
    known = [b for b in minutes if b.end.astimezone(ET).time() <= DECIDED_AT]
    if not known or known[0].start.astimezone(ET).time() != OPEN:
        return 0
    volume = weighted = 0.0
    sides = []
    for b in known:
        volume += b.volume
        weighted += (b.high + b.low + b.close) / 3 * b.volume
        if b.end.astimezone(ET).time() >= SIDE_FROM:
            if not volume:
                return 0
            sides.append(b.close - weighted / volume)
    if len(sides) != 60 or known[-1].end.astimezone(ET).time() != DECIDED_AT:
        return 0  # not a whole morning of minutes
    move = known[-1].close - known[0].open
    direction = (move > 0) - (move < 0)
    if abs(move) < MOVE_SHARE * usual or not direction:
        return 0
    return direction if all(side * direction > 0 for side in sides) else 0


def gated(strategy, way: str, trend: int):
    """`strategy`, but entering only as `way` lets it: the window from 9:45 up to 11:00 by its
    candle's end, and for "trend" from 11:00 in the `trend`'s direction on a trend day."""
    if way == "all":
        return strategy
    enter = strategy._enter

    def entering(self, setup, candle, snap, ctx) -> None:
        local = candle.end.astimezone(ET).time()
        if WINDOW[0] <= local < WINDOW[1] or (
            way == "trend" and trend and local >= DECIDED_AT and setup.direction == trend
        ):
            enter(setup, candle, snap, ctx)

    strategy._enter = types.MethodType(entering, strategy)
    return strategy


def replay_day(data_dir: Path, day: date, chosen: list[str], book_dir: Path | None = None):
    """Each way's [trades, wins, net P&L, fees] for each strategy on `day`, and the day's trend;
    None if it can't be replayed. Strategies that read the VIX family sit out a day without
    its levels."""
    from spy0dte import exits
    from spy0dte.backtest import FreshEachDay, run_many

    found = dte.prices(book_dir or data_dir, day, 0)
    built = real_prices.day_events(data_dir, day, book_dir, prices=found) if found else None
    if built is None:
        return None
    events, have_vix, _ = built
    context = real_prices._context(data_dir, day)
    minutes = history.session(history.spy_minutes(data_dir, day)[1])
    trend = trend_of(minutes, usual_range(context["daily"], day))
    these = [n for n in chosen if have_vix or not history.reads_vix(n)]

    def maker(name: str, way: str):
        make = exits.maker(name, exits.RR_FALLBACK)
        return lambda: gated(make(), way, trend)

    pairs = [(n, w) for w in WAYS for n in these]
    results = run_many(events, [FreshEachDay(maker(n, w)) for n, w in pairs], **context)
    out: dict[str, dict] = {w: {} for w in WAYS}
    for (n, w), r in zip(pairs, results, strict=True):
        out[w][n] = [len(r.trades), sum(t.pnl > 0 for t in r.trades), round(r.net_pnl, 2),
                     round(r.total_fees, 2)]  # fmt: skip
    return {"day": str(day), "trend": trend, "results": out}


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-m{METHOD}"


def _run(data_dir: Path, day: date, chosen: list[str], book_dir: Path | None):
    try:
        return day, replay_day(data_dir, day, chosen, book_dir)
    except Exception as e:  # one bad day mustn't stop the rest; it's tried again next time
        return day, {"error": f"{type(e).__name__}: {e}"}


def days_in(data_dir: Path, span: tuple[date, date], book_dir: Path | None = None) -> list[date]:
    """The minute history's whole days in `span` with the same-day options' prices kept."""
    book = book_dir or data_dir
    return [d for d in history.history_days(data_dir) if span[0] <= d <= span[1]
            and not history.early_close(d)
            and (book / thetadata.FOLDER / f"{d}.npz").exists()]  # fmt: skip


def replay(data_dir: Path, folder: Path, days: list[date], book_dir: Path | None = None,
           log=print, processes: int | None = None) -> int:  # fmt: skip
    """Replay the days not yet kept for this code, in parallel; returns how many were kept."""
    from spy0dte.scoreboard import workers

    current = version()
    done_before = dte._kept(folder, current)
    todo = [d for d in days if d not in done_before]
    if not todo:
        return 0
    chosen = dte.names(data_dir if book_dir is None else None)
    log(f"Replaying {len(chosen)} strategies three ways on {len(todo)} days...")
    folder.mkdir(parents=True, exist_ok=True)
    processes = max(1, min(workers() if processes is None else processes, len(todo)))
    args = ([data_dir] * len(todo), todo, [chosen] * len(todo), [book_dir] * len(todo))
    if processes > 1:
        with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
            finished = list(pool.map(_run, *args, chunksize=4))
    else:
        finished = list(map(_run, *args))
    kept = 0
    for day, found in finished:
        if found is None:
            continue
        if "error" in found:
            log(f"  {day}: {found['error']}")
            continue
        found["version"] = current
        (folder / f"{day}.json").write_text(json.dumps(found))
        kept += 1
    return kept


def _passes(judged: dict) -> bool:
    return judged["verdict"] == "helps" and all(h is not None and h > 0 for h in judged["halves"])


def summary(folder: Path, current: str) -> dict:
    """Each way's result, and for the window and the trend days, by day: against leaving as
    many trades out at random (what it passes on), against all day, and on its own."""
    from spy0dte.reward_risk import _judged

    kept = dte._kept(folder, current)
    days = sorted(kept)

    def total(day: date, way: str) -> tuple[float, int]:
        found = kept[day]["results"].get(way, {})
        return sum(r[2] for r in found.values()), sum(r[0] for r in found.values())

    def judged(values: list[float]) -> dict:
        return _judged(values, TRIED) | {"halves": dte._halves(values)}

    rows = []
    for way in WAYS:
        own, at_random, against, trades = [], [], [], 0
        for day in days:
            mine, count = total(day, way)
            every, every_count = total(day, "all")
            own.append(mine)
            trades += count
            against.append(mine - every)
            at_random.append(mine - count * (every / every_count if every_count else 0.0))
        row = {"way": way, "days": len(days), "trades": trades,
               "per_trade": round(sum(own) / trades, 2) if trades else None,
               "own": judged(own)}  # fmt: skip
        row["makes_money"] = _passes(row["own"])
        if way != "all":
            row["against_random"] = judged(at_random)
            row["against_all_day"] = judged(against)
            row["better"] = _passes(row["against_random"])
        rows.append(row)
    trends = [kept[d].get("trend", 0) for d in days]
    found = {"version": current, "days": len(days), "first": str(days[0]) if days else None,
             "last": str(days[-1]) if days else None, "tried": TRIED, "rows": rows,
             "trend_days": {"up": trends.count(1), "down": trends.count(-1)},
             "passed": [r["way"] for r in rows if r.get("better")]}  # fmt: skip
    found["said"] = said(found)
    return found


NAMES = {"all": "all day", "window": "9:45 to 11:00", "trend": "9:45 to 11:00 and trend days"}


def said(found: dict) -> str:
    if not found["days"]:
        return "The morning window: no day replayed yet."
    parts = []
    for r in found["rows"]:
        text = f"{NAMES[r['way']]}: {r['trades']} trades, ${r['own']['per_day']:,.2f} a day"
        if r["per_trade"] is not None:
            text += f", ${r['per_trade']:,.2f} a trade"
        if r["way"] != "all":
            j = r["against_random"]
            text += (f", ${j['per_day']:,.2f} a day against leaving as many out at random "
                     f"({'better' if r['better'] else 'not better'} by the rule)")  # fmt: skip
        parts.append(text)
    t = found["trend_days"]
    head = (f"The morning window, {found['first']} to {found['last']} ({found['days']} days, "
            f"{t['up']} up and {t['down']} down trend days): ")  # fmt: skip
    return head + "; ".join(parts) + "."


def run(data_dir: Path, log=print, processes: int | None = None) -> dict:
    """The first span (`FIRST_SPAN`), replayed and judged, kept in `SUMMARY_FILE`."""
    folder = data_dir / FOLDER / "first"
    replay(data_dir, folder, days_in(data_dir, FIRST_SPAN), log=log, processes=processes)
    found = summary(folder, version())
    (data_dir / SUMMARY_FILE).write_text(json.dumps(found, indent=1))
    log(found["said"])
    return found


def holdout(data_dir: Path, log=print, processes: int | None = None) -> dict:
    """2020-2022, once, judged only for the ways that passed the first span."""
    from spy0dte import fresh_years

    first = json.loads((data_dir / SUMMARY_FILE).read_text())
    if not first.get("passed"):
        log("Nothing passed on 2023 on: the years kept apart stay unlooked at.")
        return {"passed": []}
    fresh = data_dir / fresh_years.FOLDER
    folder = data_dir / FOLDER / "holdout"
    replay(fresh, folder, days_in(fresh, HOLDOUT, data_dir), data_dir, log, processes)
    found = summary(folder, version())
    found["judged"] = first["passed"]
    (data_dir / HOLDOUT_FILE).write_text(json.dumps(found, indent=1))
    log(found["said"])
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description="The day trades only 9:45 to 11:00 AM.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--holdout", action="store_true", help="2020-2022, once, by hand")
    parser.add_argument("--processes", type=int)
    args = parser.parse_args()
    if args.holdout:
        holdout(args.data, processes=args.processes)
    else:
        run(args.data, processes=args.processes)


if __name__ == "__main__":
    main()
