"""Each strategy trading only once a day (docs/ONCE-A-DAY.md, 2026-11-13, the owner: "if every
strategy traded only once a day, would any of them make decent money?").

Every day is replayed once through the bot's own engine at real option prices (real_prices.py's
day), each strategy at its exits as it trades on `AS_OF`, and every trade is kept. Once a day, a
strategy trades its day's first trade and no more. That's what `max_trades_per_day` = 1 would
trade: the count rises only when an entry fills, and nothing after the first entry changes it.
A test holds that, and on every tenth day the strategies are run at 1 as well (`once_off`).
Judged as real_prices.py judges a strategy, allowing for the versions it judged on the same
days. It only measures: no trade changes.

The group (2026-11-14, after the explore, its rule written before its check): the strategies
that made money once a day and more than as they trade now on the exploring years (`GROUP_RULE`),
traded together once a day, judged once on the checking days (`group_check`).

    uv run python -m spy0dte.once_a_day --explore | --check | --group-check
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta
from multiprocessing import get_context
from pathlib import Path

from spy0dte.models import ET

METHOD = 1  # raise when what's replayed or kept changes
FOLDER = Path("research") / "once-a-day"
DAYS = FOLDER / "days"
EXPLORE_FILE = FOLDER / "explore.json"
CHECK_FILE = FOLDER / "check.json"
EXPLORE = (date(2023, 1, 1), date(2024, 12, 31))
CHECK = (date(2025, 1, 1), date(2026, 11, 4))
AS_OF = date(2026, 11, 13)  # the exits each strategy trades on this day
BEFORE = 434  # the strategy versions real_prices.py judged on these days (its summary, 2026-11-13)
CHECK_EVERY = 10  # the self-check: one day in this many is run at max_trades_per_day = 1 too
A_YEAR = 250  # trading days
GROUP_FILE = FOLDER / "group-check.json"
GROUP_RULE = "made money once a day, and more than as now, on the exploring years"
GROUP_TRIED = 2  # the group's two judgments: it makes money; it beats as they trade now


def _minute(ts: datetime) -> int:
    """Minutes after 9:30, New York time."""
    local = ts.astimezone(ET)
    return local.hour * 60 + local.minute - (9 * 60 + 30)


def _clock(minute: float) -> str:
    whole = int(round(minute)) + 9 * 60 + 30
    return f"{whole // 60}:{whole % 60:02d}"


def as_now(data_dir: Path, names: list[str]) -> dict[str, dict | None]:
    """Each strategy's exit on `AS_OF` (exits.in_force); None keeps its own."""
    from spy0dte import exits

    found = exits.in_force(data_dir, AS_OF)
    return {n: found.get(n) for n in names}


def _maker(name: str, chosen: dict, **more) -> Callable:
    from spy0dte import exits

    return exits.maker(name, chosen.get(name), **more)


# --- a day ---


def trades_of(events: list, makes: list[Callable], context: dict) -> list[list[tuple]]:
    """Each strategy's trades on the day, the full engine's, in the order they opened:
    (opened, closed) in minutes after 9:30 and the result after fees."""
    from spy0dte.backtest import FreshEachDay, run_many

    results = run_many(events, [FreshEachDay(m) for m in makes], **context)
    out = []
    for r in results:
        trades = sorted(r.trades, key=lambda t: t.opened)
        out.append([(_minute(t.opened), _minute(t.closed), round(t.pnl, 2)) for t in trades])
    return out


def once_off(events: list, makes_once: list[Callable], context: dict,
             found: list[list[tuple]]) -> int:  # fmt: skip
    """The strategies whose run at max_trades_per_day = 1 (`makes_once`) traded other than their
    first trade in `found`: 0 when the first trade is the once-a-day trade."""
    from spy0dte.backtest import FreshEachDay, run_many

    once = run_many(events, [FreshEachDay(m) for m in makes_once], **context)
    off = 0
    for r, trades in zip(once, found, strict=True):
        first = trades[:1]
        if len(r.trades) != len(first) or (first and abs(r.trades[0].pnl - first[0][2]) > 0.005):
            off += 1
    return off


def record_day(data_dir: Path, day: date, names: list[str], chosen: dict,
               self_check: bool | None = None) -> dict | None:  # fmt: skip
    """Every strategy's trades on `day` at its exits as now; None if the day can't be
    replayed. Strategies that read the VIX family sit out a day without its levels."""
    from spy0dte import history
    from spy0dte.real_prices import _context, day_events

    built = day_events(data_dir, day)
    if built is None:
        return None
    events, have_vix, source = built
    ran = [n for n in names if have_vix or not history.reads_vix(n)]
    context = _context(data_dir, day)
    found = trades_of(events, [_maker(n, chosen) for n in ran], context)
    out = {"day": str(day), "source": source, "vix": have_vix, "asked": list(names),
           "names": ran, "trades": [[k, *t] for k, ts in enumerate(found) for t in ts]}  # fmt: skip
    if day.toordinal() % CHECK_EVERY == 0 if self_check is None else self_check:
        once = [_maker(n, chosen, max_trades_per_day=1) for n in ran]
        out["checked"] = len(ran)
        out["mismatched"] = once_off(events, once, context, found)
    return out


# --- every day, kept ---


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-o{METHOD}"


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


def record(data_dir: Path, days: list[date], names: list[str], chosen: dict, log=print,
           processes: int = 6) -> int:  # fmt: skip
    """Replays and keeps every day of `days` not kept for this code and these strategies."""
    current = version()
    todo = [d for d in days if _load(_path(data_dir, d), current, names) is None]
    if not todo:
        return 0
    log(f"Replaying {len(names)} strategies on {len(todo)} days...")
    (data_dir / DAYS).mkdir(parents=True, exist_ok=True)
    args = ([data_dir] * len(todo), todo, [names] * len(todo), [chosen] * len(todo))
    done = 0
    with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
        for n, (day, found) in enumerate(pool.map(_run, *args), 1):
            if found is not None and "error" in found:
                log(f"  {day}: {found['error']}")
            elif found is not None:
                _path(data_dir, day).write_text(json.dumps(found | {"version": current}))
                done += 1
            if n % 25 == 0 or n == len(todo):
                log(f"  {n} of {len(todo)} days")
    return done


def kept_days(data_dir: Path, first: date, last: date, names: list[str]) -> list[dict]:
    from spy0dte.real_prices import days_to_replay

    current = version()
    out = []
    for day in days_to_replay(data_dir, first, last):
        if (kept := _load(_path(data_dir, day), current, names)) is not None:
            out.append(kept)
    return out


# --- judged ---


def _halves(values: list[float]) -> list[float | None]:
    half = len(values) // 2
    return [round(statistics.fmean(p), 2) if p else None for p in (values[:half], values[half:])]


def _strategy_row(name: str, firsts: list[tuple], alls: list[list[float]], tried: int,
                  days: int) -> dict:  # fmt: skip
    from spy0dte.reward_risk import _judged

    per_trade = [t[2] for t in firsts]
    row = {"name": name} | _judged(per_trade, tried)
    row["halves"] = _halves(per_trade)
    row["makes money"] = bool(row["verdict"] == "helps"
                              and all(h is not None and h > 0 for h in row["halves"]))  # fmt: skip
    net = sum(per_trade)
    best = sorted(per_trade, reverse=True)
    row |= {
        "trades": len(per_trade),
        "won": round(sum(p > 0 for p in per_trade) / len(per_trade), 3) if per_trade else None,
        "net": round(net, 2),
        "a_year": round(net * A_YEAR / days, 2) if days else None,
        "worst_trade": min(per_trade, default=None),
        "best_trade": max(per_trade, default=None),
        "best_five": round(sum(best[:5]), 2),
        "first_at": _clock(statistics.median(t[0] for t in firsts)) if firsts else None,
        "trades_as_now": sum(len(a) for a in alls),
        "net_as_now": round(sum(sum(a) for a in alls), 2),
    }
    return row


def judge(days: list[dict], names: list[str], tried: int) -> dict:
    """Each strategy's first trade of each day, judged as real_prices.py judges a strategy;
    and, described, all of them together against as they trade now and against a trade of
    the same day at random."""
    from spy0dte.reward_risk import _judged

    firsts: dict[str, list[tuple]] = {n: [] for n in names}
    alls: dict[str, list[list[float]]] = {n: [] for n in names}
    once_day, now_day, random_day = [], [], []
    for d in days:
        by: dict[str, list[tuple]] = {}
        for k, opened, closed, pnl in d["trades"]:
            by.setdefault(d["names"][k], []).append((opened, closed, pnl))
        once = now = against = 0.0
        for name, trades in by.items():
            if name not in firsts:
                continue
            firsts[name].append(trades[0])
            alls[name].append([t[2] for t in trades])
            once += trades[0][2]
            now += sum(t[2] for t in trades)
            against += trades[0][2] - statistics.fmean(t[2] for t in trades)
        once_day.append(once)
        now_day.append(now)
        random_day.append(against)
    rows = [_strategy_row(n, firsts[n], alls[n], tried, len(days)) for n in names]
    rows.sort(key=lambda r: -(r["net"] or 0))
    together = {
        "trades": sum(r["trades"] for r in rows),
        "trades_as_now": sum(r["trades_as_now"] for r in rows),
        "net": round(sum(once_day), 2),
        "net_as_now": round(sum(now_day), 2),
        "once": _judged(once_day, tried) | {"halves": _halves(once_day)},
        "worst_day": round(min(once_day, default=0.0), 2),
        "worst_day_as_now": round(min(now_day, default=0.0), 2),
        "against_as_now": _judged([a - b for a, b in zip(once_day, now_day, strict=True)], tried)
        | {"halves": _halves([a - b for a, b in zip(once_day, now_day, strict=True)])},
        "against_random": _judged(random_day, tried) | {"halves": _halves(random_day)},
    }
    checked = [d for d in days if "checked" in d]
    return {
        "days": len(days),
        "first": days[0]["day"] if days else None,
        "last": days[-1]["day"] if days else None,
        "tried": tried,
        "self_check": {
            "days": len(checked),
            "strategy_days": sum(d["checked"] for d in checked),
            "mismatched": sum(d["mismatched"] for d in checked),
        },  # fmt: skip
        "together": together,
        "strategies": rows,
        "finalists": [r["name"] for r in rows if r["makes money"]],
    }


def explore(data_dir: Path, log=print, processes: int = 6) -> dict:
    from spy0dte.real_prices import days_to_replay, replayable

    names = replayable(data_dir)
    chosen = as_now(data_dir, names)
    record(data_dir, days_to_replay(data_dir, *EXPLORE), names, chosen, log, processes)
    found = judge(kept_days(data_dir, *EXPLORE, names), names, BEFORE + len(names))
    found |= {"names": names, "exits": chosen, "method": METHOD}
    (data_dir / EXPLORE_FILE).write_text(json.dumps(found, indent=1))
    return found


def check(data_dir: Path, log=print, processes: int = 6) -> dict:
    """The finalists, once, on the checking days, by the same rule allowing for the finalists;
    the bot's own recorded days after them described. Refused once run: a check is never
    redone."""
    from spy0dte.real_prices import days_to_replay

    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run ({path}); it's never run again.")
    if not (data_dir / EXPLORE_FILE).exists():
        raise SystemExit("Nothing has been explored yet: --explore first.")
    explored = json.loads((data_dir / EXPLORE_FILE).read_text())
    finalists = list(explored["finalists"])
    found: dict = {"finalists": finalists, "method": METHOD, "passed": []}
    if finalists:
        chosen = explored["exits"]
        after = CHECK[1] + timedelta(days=1)
        for span in (CHECK, (after, date.today())):
            record(data_dir, days_to_replay(data_dir, *span), finalists, chosen, log, processes)
        checked = judge(kept_days(data_dir, *CHECK, finalists), finalists, len(finalists))
        forward = judge(kept_days(data_dir, after, date.today(), finalists), finalists,
                        len(finalists))  # fmt: skip
        found |= {"checked": checked, "forward (described)": forward,
                  "passed": checked["finalists"]}  # fmt: skip
    path.write_text(json.dumps(found, indent=1))
    return found


def group_names(explored: dict) -> list[str]:
    """`GROUP_RULE` on the exploring years' rows, less the strategies whose rules were chosen
    on those days (Dean's Strategy, the TradingView pairs)."""
    from spy0dte import exits

    chosen_there = set(exits.PAIRED_FORWARD) | {"deans-strategy"}
    return [r["name"] for r in explored["strategies"]
            if r["name"] not in chosen_there and r["net"] > 0
            and r["net"] > r["net_as_now"] + 0.005]  # fmt: skip


def _peak_to_trough(per_day: list[float]) -> float:
    equity = peak = drop = 0.0
    for p in per_day:
        equity += p
        peak = max(peak, equity)
        drop = max(drop, peak - equity)
    return round(drop, 2)


def judge_group(days: list[dict], names: list[str]) -> dict:
    """The group once a day, by day: it makes money if the cautious end of its average day is
    above zero, allowing for `GROUP_TRIED`, and both halves were up; and the same against as
    they trade now. Each strategy, a drawdown and each year are described."""
    found = judge(days, names, GROUP_TRIED)
    together = found["together"]
    once_day, now_day = [], []
    by_year: dict[str, list[float]] = {}
    for d in days:
        once = now = 0.0
        seen: set[str] = set()
        for k, _opened, _closed, pnl in d["trades"]:
            name = d["names"][k]
            if name not in names:
                continue
            now += pnl
            if name not in seen:
                seen.add(name)
                once += pnl
        once_day.append(once)
        now_day.append(now)
        by_year.setdefault(d["day"][:4], []).append(once)

    def passes(judged: dict) -> bool:
        return bool(judged["verdict"] == "helps"
                    and all(h is not None and h > 0 for h in judged["halves"]))  # fmt: skip

    found["group"] = {
        "makes money": passes(together["once"]),
        "beats as now": passes(together["against_as_now"]),
        "drawdown": _peak_to_trough(once_day),
        "drawdown_as_now": _peak_to_trough(now_day),
        "years": {y: round(sum(v), 2) for y, v in sorted(by_year.items())},
    }
    return found


def group_check(data_dir: Path, log=print, processes: int = 6) -> dict:
    """The group, once, on the checking days, at the exits the explore traded; the bot's own
    recorded days after them described. Refused once run: a check is never redone."""
    from spy0dte.real_prices import days_to_replay

    path = data_dir / GROUP_FILE
    if path.exists():
        raise SystemExit(f"The group's check has run ({path}); it's never run again.")
    if not (data_dir / EXPLORE_FILE).exists():
        raise SystemExit("Nothing has been explored yet: --explore first.")
    explored = json.loads((data_dir / EXPLORE_FILE).read_text())
    names = group_names(explored)
    chosen = explored["exits"]
    after = CHECK[1] + timedelta(days=1)
    for span in (CHECK, (after, date.today())):
        record(data_dir, days_to_replay(data_dir, *span), names, chosen, log, processes)
    checked = judge_group(kept_days(data_dir, *CHECK, names), names)
    forward = judge_group(kept_days(data_dir, after, date.today(), names), names)
    found = {"rule": GROUP_RULE, "names": names, "method": METHOD, "checked": checked,
             "forward (described)": forward}  # fmt: skip
    path.write_text(json.dumps(found, indent=1))
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--group-check", action="store_true")
    parser.add_argument("--processes", type=int, default=6)
    args = parser.parse_args()
    if args.explore:
        found = explore(args.data, processes=args.processes)
        print(f"{found['days']} days, self-check: {found['self_check']}")
        print(f"finalists: {found['finalists']}")
    if args.check:
        found = check(args.data, processes=args.processes)
        print(f"finalists: {found['finalists']}, passed: {found['passed']}")
    if args.group_check:
        found = group_check(args.data, processes=args.processes)
        print(f"{len(found['names'])} strategies, {found['checked']['days']} days: "
              f"{found['checked']['group']}")  # fmt: skip


if __name__ == "__main__":
    main()
