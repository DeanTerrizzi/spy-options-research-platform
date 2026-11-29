"""Debit spreads instead of single options (docs/DEBIT-SPREADS.md, its plan written first;
2026-11-28, the owner's "sure" to the ideas from a ChatGPT review).

The option buyers among the replayable strategies, each through the bot's own engine at real
option prices at its exits on `AS_OF`: as they are, and with the trading code's own
`debit_width` at $1, $2 and $3 (`WIDTHS`): the same option bought and one that far further out
of the money sold against it, the legs filled together at natural prices. Each width is judged
against as they are, by day, all the buyers together (real_prices.py's rule for a variant),
allowing for `TRIED`. It explores on `EXPLORE` and checks finalists once on `CHECK` (refused once
run). It only measures.

    uv run python -m spy0dte.debit_spreads --explore | --check
"""

from __future__ import annotations

import argparse
import json
import statistics
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context
from pathlib import Path

METHOD = 1  # raise when what's replayed or kept changes
FOLDER = Path("research") / "debit-spreads"
DAYS = FOLDER / "days"
EXPLORE_FILE = FOLDER / "explore.json"
CHECK_FILE = FOLDER / "check.json"
AS_OF = date(2026, 11, 27)  # the exits each strategy trades on this day: as they trade now
WIDTHS = (1.0, 2.0, 3.0)  # dollars between the bought option and the one sold
AS_THEY_ARE = 0.0
TRIED = len(WIDTHS) + 2  # and cost_ideas.py's two cheaper ways to hold the same trade
EXPLORE = (date(2023, 1, 3), date(2024, 12, 31))
CHECK = (date(2025, 1, 2), date(2026, 11, 25))
BIG_SHARE = 0.2  # described: the biggest fifth of days by SPY's range


def _key(width: float) -> str:
    return "as they are" if width == AS_THEY_ARE else f"${width:g}"


def buyers(data_dir: Path) -> tuple[list[str], dict]:
    """The replayable option buyers and each one's exits on `AS_OF`."""
    from spy0dte import exits
    from spy0dte.real_prices import replayable
    from spy0dte.strategies import STRATEGIES

    names = sorted(n for n in replayable(data_dir) if STRATEGIES[n]().s.style != "spread")
    found = exits.in_force(data_dir, AS_OF)
    return names, {n: found.get(n) for n in names}


def record_day(data_dir: Path, day: date, names: list[str], chosen: dict,
               widths: tuple[float, ...] = (AS_THEY_ARE, *WIDTHS)) -> dict | None:  # fmt: skip
    """Each strategy on `day` at each width: [trades, total, trades won, total won, total lost],
    after fees. None if the day can't be replayed."""
    from spy0dte import exits, history
    from spy0dte.backtest import FreshEachDay, run_many
    from spy0dte.real_prices import _context, day_events

    built = day_events(data_dir, day)
    if built is None:
        return None
    events, have_vix, source = built
    ran = [n for n in names if have_vix or not history.reads_vix(n)]
    context = _context(data_dir, day)
    runs = {}
    for width in widths:
        makes = [exits.maker(n, chosen.get(n), debit_width=width) for n in ran]
        results = run_many(events, [FreshEachDay(m) for m in makes], **context)
        rows = []
        for r in results:
            pnls = [round(t.pnl, 2) for t in r.trades]
            won = [p for p in pnls if p > 0]
            rows.append([len(pnls), round(sum(pnls), 2), len(won), round(sum(won), 2),
                         round(sum(p for p in pnls if p <= 0), 2)])  # fmt: skip
        runs[_key(width)] = rows
    spy = history.spy_minutes(data_dir, day)[1]
    return {"day": str(day), "source": source, "vix": have_vix, "asked": list(names),
            "names": ran, "range": history.day_range(spy), "runs": runs}  # fmt: skip


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-d{METHOD}"


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / DAYS / f"{day}.json"


def _load(path: Path, current: str, names: list[str]) -> dict | None:
    try:
        kept = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if kept.get("version") != current or not set(names) <= set(kept.get("asked", ())):
        return None
    return kept


def _run(data_dir: Path, day: date, names: list[str], chosen: dict):
    try:
        return day, record_day(data_dir, day, names, chosen)
    except Exception as e:  # one bad day mustn't stop the rest
        return day, {"error": f"{type(e).__name__}: {e}"}


def days_in(data_dir: Path, span: tuple[date, date]) -> list[date]:
    from spy0dte.real_prices import days_to_replay

    return days_to_replay(data_dir, *span)


def replay(data_dir: Path, span: tuple[date, date], log=print, processes: int = 6) -> list[dict]:
    """Replays every day of `span` not kept for this code; returns all of them, kept."""
    names, chosen = buyers(data_dir)
    current = version()
    days = days_in(data_dir, span)
    todo = [d for d in days if _load(_path(data_dir, d), current, names) is None]
    if todo:
        log(f"Replaying {len(names)} option buyers at {len(WIDTHS) + 1} widths "
            f"on {len(todo)} days...")  # fmt: skip
        (data_dir / DAYS).mkdir(parents=True, exist_ok=True)
        args = ([data_dir] * len(todo), todo, [names] * len(todo), [chosen] * len(todo))
        with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
            for n, (day, found) in enumerate(pool.map(_run, *args), 1):
                if found is not None and "error" in found:
                    log(f"  {day}: {found['error']}")
                elif found is not None:
                    _path(data_dir, day).write_text(json.dumps(found | {"version": current}))
                if n % 25 == 0 or n == len(todo):
                    log(f"  {n} of {len(todo)} days")
    out = []
    for day in days:
        if (kept := _load(_path(data_dir, day), current, names)) is not None:
            out.append(kept)
    return out


# --- judged ---


def _total(d: dict, key: str) -> float:
    return sum(r[1] for r in d["runs"][key])


def judge(days: list[dict], widths: tuple[float, ...] = WIDTHS) -> dict:
    """Each width against as they are, by day, all the buyers together; each strategy, the big
    days and the trades' wins and losses described."""
    from spy0dte.reward_risk import _judged

    base = _key(AS_THEY_ARE)
    ranges = sorted(d["range"] for d in days if d.get("range") is not None)
    big = ranges[int(len(ranges) * (1 - BIG_SHARE))] if ranges else None

    def described(key: str) -> dict:
        rows = [r for d in days for r in d["runs"][key]]
        trades, won = sum(r[0] for r in rows), sum(r[2] for r in rows)
        lost = trades - won
        return {
            "trades": trades, "net": round(sum(r[1] for r in rows), 2),
            "per_trade": round(sum(r[1] for r in rows) / trades, 2) if trades else None,
            "won": round(won / trades, 3) if trades else None,
            "average_win": round(sum(r[3] for r in rows) / won, 2) if won else None,
            "average_loss": round(sum(r[4] for r in rows) / lost, 2) if lost else None,
        }  # fmt: skip

    out = {"days": len(days), "first": days[0]["day"] if days else None,
           "last": days[-1]["day"] if days else None, "tried": TRIED,
           "as_they_are": described(base), "widths": []}  # fmt: skip
    for width in widths:
        key = _key(width)
        diffs = [_total(d, key) - _total(d, base) for d in days]
        found = _judged(diffs, TRIED)
        half = len(diffs) // 2
        halves = [statistics.fmean(p) if p else 0.0 for p in (diffs[:half], diffs[half:])]
        on_big = [x for x, d in zip(diffs, days, strict=True)
                  if big is not None and (d.get("range") or 0) >= big]  # fmt: skip
        rest = [x for x, d in zip(diffs, days, strict=True)
                if big is None or (d.get("range") or 0) < big]  # fmt: skip
        per_strategy: dict[str, float] = {}
        for d in days:
            for name, mine, theirs in zip(d["names"], d["runs"][key], d["runs"][base],
                                          strict=True):  # fmt: skip
                per_strategy[name] = per_strategy.get(name, 0.0) + mine[1] - theirs[1]
        found |= {
            "width": width, "halves": [round(h, 2) for h in halves],
            "finalist": bool(found["low"] is not None and found["low"] > 0
                             and all(h > 0 for h in halves)),
            "big_days": round(statistics.fmean(on_big), 2) if on_big else None,
            "other_days": round(statistics.fmean(rest), 2) if rest else None,
            "described": described(key),
            "strategies_better": sum(v > 0 for v in per_strategy.values()),
            "strategies_worse": sum(v < 0 for v in per_strategy.values()),
            "strategies": {n: round(v, 2) for n, v in sorted(per_strategy.items())},
        }  # fmt: skip
        out["widths"].append(found)
    return out


def explore(data_dir: Path, log=print, processes: int = 6) -> dict:
    if (data_dir / CHECK_FILE).exists():  # the check was made from this explore's finalists
        raise SystemExit("The check has run on this explore's finalists, so the explore is never "
                         "redone: a changed idea is a new study.")  # fmt: skip
    days = replay(data_dir, EXPLORE, log, processes)
    if not days:
        raise SystemExit("No days replayed.")
    result = judge(days) | {"version": version(), "as_of": str(AS_OF)}
    path = data_dir / EXPLORE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1))
    return result


def check(data_dir: Path, log=print, processes: int = 6) -> dict:
    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run already ({path}): it's never run again.")
    explored = json.loads((data_dir / EXPLORE_FILE).read_text())
    finalists = tuple(w["width"] for w in explored["widths"] if w["finalist"])
    result: dict = {"finalists": list(finalists), "passed": [], "version": version(),
                    "explored": explored.get("version")}  # fmt: skip
    if finalists:
        days = replay(data_dir, CHECK, log, processes)
        judged = judge(days, finalists)
        for w in judged["widths"]:
            was = next(x for x in explored["widths"] if x["width"] == w["width"])
            same = (w["per_day"] or 0) * (was["per_day"] or 0) > 0
            w["passed"] = bool(w["finalist"] and same)
            if w["passed"]:
                result["passed"].append(w["width"])
        result |= judged
    path.write_text(json.dumps(result, indent=1))
    return result


def words(result: dict) -> str:
    if "days" not in result:
        return "No width was a finalist, so the check ran with none: these days stay unspent."
    a = result.get("as_they_are") or {}
    lines = [f"{result.get('days')} days ({result.get('first')} to {result.get('last')}), "
             f"allowing for {result.get('tried')}. As they are: {a}"]  # fmt: skip
    for w in result.get("widths", []):
        mark = "  FINALIST" if w["finalist"] else ""
        if "passed" in w:
            mark = "  PASSED" if w["passed"] else "  failed"
        lines.append(
            f"  ${w['width']:g}: {w['per_day']:+.2f} a day against as they are "
            f"[{w['low']}, {w['high']}] halves {w['halves']}; big {w['big_days']} rest "
            f"{w['other_days']}; strategies better {w['strategies_better']} worse "
            f"{w['strategies_worse']}{mark}\n      {w['described']}"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Debit spreads instead of single options")
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--check", action="store_true", help="the finalists, once (never again)")
    parser.add_argument("--processes", type=int, default=6)
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()

    def log(s: str) -> None:
        print(s, flush=True)

    if args.explore:
        print(words(explore(args.data, log, args.processes)))
    if args.check:
        print(words(check(args.data, log, args.processes)))


if __name__ == "__main__":
    main()
