"""Days to expiry: the day trades bought as options 0 to 7 days out (docs/DAYS-TO-EXPIRY.md).

The owner's question (2026-11-07): do the day trades do better with options a few days from
expiry, which lose less to time decay? Its rule was written down before any price of those
options was looked at (docs/DAYS-TO-EXPIRY.md), and this follows it:

- The same trades: every strategy the real-price replay replays that buys options, its
  entries from SPY's minute candles, with the exits every strategy trades from 2026-11-09 fixed
  for the test: its own stop (1R), a 2:1 target and the close (`exits.RR_FALLBACK`).
- Priced as the expiration `k` calendar days out, for each `k` in `DAYS_OUT`, at the real bid
  and ask by the minute (ThetaData's: `thetadata.load_minutes` for the same day,
  `thetadata.load_near` for the rest), through the bot's own engine, limits, fees and fills as
  real_prices.py shows them. A strategy takes only options it sees as expiring that day, so
  each option further out is shown under a same-day symbol (`prices`); nothing else about it
  changes. The engine flattens at 3:45 PM; a position it couldn't sell would be valued at what
  it's worth at expiry, which for an option with days left is less than its price: never
  flattering.
- Judged by day against the same-day options on the same days, the bar raised for the seven
  numbers of days tried (`TRIED`), and both halves of the days, by date, the same way.

Usage:
    uv run python -m spy0dte.dte              # 2023 to 2026-11-04, then the verdicts
    uv run python -m spy0dte.dte --holdout    # 2020-2022, once, only for what passed

It only measures: nothing trades on it.
"""

from __future__ import annotations

import argparse
import json
import statistics
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from spy0dte import history, real_prices, thetadata

METHOD = 1  # raise when what's replayed, how it's priced or what's kept changes
DAYS_OUT = tuple(range(8))  # 0: the same day; 1 to 7 calendar days out
TRIED = len(DAYS_OUT) - 1  # each against the same day
FIRST_SPAN = (date(2023, 1, 1), date(2026, 11, 4))  # the minute history's years, first
HOLDOUT = (date(2020, 1, 1), date(2022, 12, 31))  # only for a number of days that passed
FOLDER = Path("dte")
SUMMARY_FILE = FOLDER / "summary.json"
HOLDOUT_FILE = FOLDER / "holdout.json"


def prices(book_dir: Path, day: date, days_out: int) -> list[tuple]:
    """(minute, symbol, bid, ask) of the options expiring `days_out` calendar days after `day`,
    in dollars, each symbol written as if it expired on `day`; [] without them."""
    found = (thetadata.load_minutes(book_dir, day) if days_out == 0
             else thetadata.load_near(book_dir, day))  # fmt: skip
    if not found:
        return []
    symbols, minutes, quotes = found
    expires = day + timedelta(days=days_out)
    stamps = minutes.tolist()
    out = []
    for i, symbol in enumerate(symbols):
        if thetadata._expiration(symbol) != expires:
            continue
        shown = f"SPY{day:%y%m%d}{symbol[9:]}"
        for j in np.flatnonzero(quotes[i, :, 1] > 0).tolist():
            out.append((int(stamps[j]), shown, int(quotes[i, j, 0]) / 100,
                        int(quotes[i, j, 1]) / 100))  # fmt: skip
    return out


def names(data_dir: Path | None = None) -> list[str]:
    """The strategies replayed: the real-price replay's, but for the credit spreads."""
    from spy0dte.strategies import STRATEGIES

    return [n for n in real_prices.replayable(data_dir) if STRATEGIES[n]().s.style != "spread"]


def replay_day(data_dir: Path, day: date, chosen: list[str], book_dir: Path | None = None):
    """Each number of days out's [trades, wins, net P&L, fees] for each strategy on `day`, for
    those quoted that day; None if none was. Strategies that read the VIX family sit out a day
    without its levels."""
    from spy0dte import exits
    from spy0dte.backtest import FreshEachDay, run_many

    out: dict[str, dict] = {}
    for k in DAYS_OUT:
        found = prices(book_dir or data_dir, day, k)
        built = real_prices.day_events(data_dir, day, book_dir, prices=found) if found else None
        if built is None:
            continue
        events, have_vix, _ = built
        these = [n for n in chosen if have_vix or not history.reads_vix(n)]
        made = [FreshEachDay(exits.maker(n, exits.RR_FALLBACK)) for n in these]
        results = run_many(events, made, **real_prices._context(data_dir, day))
        out[str(k)] = {
            n: [len(r.trades), sum(t.pnl > 0 for t in r.trades), round(r.net_pnl, 2),
                round(r.total_fees, 2)]
            for n, r in zip(these, results, strict=True)
        }  # fmt: skip
    return {"day": str(day), "results": out} if out else None


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-d{METHOD}"


def _run(data_dir: Path, day: date, chosen: list[str], book_dir: Path | None):
    try:
        return day, replay_day(data_dir, day, chosen, book_dir)
    except Exception as e:  # one bad day mustn't stop the rest; it's tried again next time
        return day, {"error": f"{type(e).__name__}: {e}"}


def days_in(data_dir: Path, span: tuple[date, date], book_dir: Path | None = None) -> list[date]:
    """The minute history's whole days in `span` with the same-day and the near options'
    prices both kept."""
    book = book_dir or data_dir
    return [d for d in history.history_days(data_dir) if span[0] <= d <= span[1]
            and not history.early_close(d)
            and (book / thetadata.FOLDER / f"{d}.npz").exists()
            and (book / thetadata.NEAR_FOLDER / f"{d}.npz").exists()]  # fmt: skip


def _kept(folder: Path, current: str) -> dict[date, dict]:
    out = {}
    for path in sorted(folder.glob("*.json")) if folder.exists() else ():
        try:
            day = date.fromisoformat(path.stem)
            found = json.loads(path.read_text())
        except (ValueError, OSError):
            continue
        if found.get("version") == current:
            out[day] = found
    return out


def replay(data_dir: Path, folder: Path, days: list[date], book_dir: Path | None = None,
           log=print, processes: int | None = None) -> int:  # fmt: skip
    """Replay the days not yet kept for this code, in parallel; returns how many were kept."""
    from spy0dte.scoreboard import workers

    current = version()
    done_before = _kept(folder, current)
    todo = [d for d in days if d not in done_before]
    if not todo:
        return 0
    chosen = names(data_dir if book_dir is None else None)
    log(f"Replaying {len(chosen)} strategies as options 0 to {DAYS_OUT[-1]} days out on "
        f"{len(todo)} days...")  # fmt: skip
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


def _halves(values: list[float]) -> list[float | None]:
    half = len(values) // 2
    return [round(statistics.fmean(p), 2) if p else None for p in (values[:half], values[half:])]


def summary(folder: Path, current: str) -> dict:
    """For each number of days out: its result a day and a trade, and by day against the same
    day's options on the same days, judged as the rule says (`TRIED`, both halves)."""
    from spy0dte.reward_risk import _judged

    kept = _kept(folder, current)
    days = sorted(kept)

    def total(day: date, k: int) -> tuple[float, int] | None:
        found = kept[day]["results"].get(str(k))
        if found is None:
            return None
        return sum(r[2] for r in found.values()), sum(r[0] for r in found.values())

    rows = []
    for k in DAYS_OUT:
        own, against, trades = [], [], 0
        for day in days:
            mine = total(day, k)
            if mine is None:
                continue
            own.append(mine[0])
            trades += mine[1]
            same = total(day, 0)
            if k and same is not None:
                against.append(mine[0] - same[0])
        row = {"days_out": k, "days": len(own), "trades": trades,
               "per_trade": round(sum(own) / trades, 2) if trades else None,
               "own": _judged(own, TRIED) | {"halves": _halves(own)}}  # fmt: skip
        row["makes_money"] = row["own"]["verdict"] == "helps" and all(
            h is not None and h > 0 for h in row["own"]["halves"])  # fmt: skip
        if k:
            row["against_same_day"] = _judged(against, TRIED) | {"halves": _halves(against)}
            judged = row["against_same_day"]
            row["better"] = judged["verdict"] == "helps" and all(
                h is not None and h > 0 for h in judged["halves"])  # fmt: skip
        rows.append(row)
    passed = [r["days_out"] for r in rows if r.get("better")]
    found = {"version": current, "days": len(days), "first": str(days[0]) if days else None,
             "last": str(days[-1]) if days else None, "tried": TRIED, "rows": rows,
             "passed": passed}  # fmt: skip
    found["said"] = said(found)
    return found


def said(found: dict) -> str:
    if not found["days"]:
        return "Days to expiry: no day replayed yet."
    parts = []
    for r in found["rows"]:
        if not r["days"]:
            continue
        name = "the same day" if r["days_out"] == 0 else f"{r['days_out']} days out"
        a_day = r["own"]["per_day"]
        text = f"{name}: {r['trades']} trades on {r['days']} days, ${a_day:,.2f} a day"
        if r["days_out"] and r["against_same_day"]["per_day"] is not None:
            j = r["against_same_day"]
            text += (f", ${j['per_day']:,.2f} a day against the same day's options "
                     f"({'better' if r['better'] else 'not better'} by the rule)")  # fmt: skip
        parts.append(text)
    head = (f"Days to expiry, {found['first']} to {found['last']} ({found['days']} days): "
            if found["first"] else "")  # fmt: skip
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
    """2020-2022, once, judged only for the numbers of days out that passed the first span."""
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
    parser = argparse.ArgumentParser(description="The day trades as options 0 to 7 days out.")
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
