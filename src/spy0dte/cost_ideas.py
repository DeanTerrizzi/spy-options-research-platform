"""Cheaper ways to trade the day trades, re-tested every night.

Costs are most of what the bot's trades lose: on its paper record about $2.34 a trade (some
$1 of spread and $1.30 of fees) against $2.05 made at the midpoint. Two ways to pay less were
tried by hand on the recorded days, on 2026-10-17 and again on 2026-10-25:

- `mid`: buying at the midpoint between the bid and the ask instead of at the ask
  (`entry_at_mid`). A limit order there fills only if a seller comes down to it before the
  entry times out, so some entries are missed, and the missed ones are often the winners.
- `itm`: buying the option one strike in the money (`strike_offset`). It costs more, but
  moves more with SPY, against the same fees.

Both came out ahead, both within luck, and the second's hint went the other way on the days
after it was first seen. So rather than look again by hand, each night backtests the day
trades (the strategies of style "day") both ways on every scored day, and sets each against
the scoreboard's own result for the same strategies that day, paired by day.

The rule that judges them is fixed here, before the days it judges: a way `helps` once
`JUDGE_DAYS` days are in, if even the cautious end of its average day's difference is a gain,
allowing for the two ways tried; it `hurts` if even the optimistic end is a loss; otherwise
it's unclear. Days from `FRESH_FROM` on, which no one had seen when the ideas were chosen,
are reported apart. Switching a way on is the owner's call, and on 2026-10-29 they made it
ahead of the verdict for buying at the midpoint: the first evening it's judged, `decide`
switches it on for the day trades from the next trading day if it helps, and leaves it off
otherwise (exits.in_force carries it to live and every backtest). One strike in the money
stays a measurement.

Each day is kept in data/cost-ideas/DAY.json with the trading code's fingerprint, redone when
the code changes, as the scoreboard's days are; the summary in data/cost-ideas/summary.json.

    uv run python -m spy0dte.cost_ideas
"""

from __future__ import annotations

import argparse
import json
import statistics
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime
from multiprocessing import get_context
from pathlib import Path

from spy0dte.models import ET

FOLDER = "cost-ideas"
METHOD = 1  # raise when the ways tried or what's saved change: every day is redone
WAYS = {
    "mid": ("Buying at the midpoint", {"entry_at_mid": True}),
    "itm": ("One strike in the money", {"strike_offset": 1}),
}
STYLE = "day"
JUDGE_DAYS = 40  # scored days before a verdict
FRESH_FROM = date(2026, 10, 26)  # the first day no one had seen when the ideas were chosen


def names() -> list[str]:
    from spy0dte.strategies import STRATEGIES, style_of

    return [n for n in STRATEGIES if style_of(n) == STYLE]


def stamp() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-{METHOD}"


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / FOLDER / f"{day}.json"


def load_day(data_dir: Path, day: date, current: str | None = None) -> dict | None:
    """A day's results each way ({way: {strategy: [trades, pnl]}}), if kept for this code."""
    path = _path(data_dir, day)
    try:
        saved = json.loads(path.read_text()) if path.exists() else None
    except ValueError:
        return None
    if not saved or saved.get("stamp") != (current or stamp()):
        return None
    return saved["ways"]


def run_day(data_dir: Path, day: date) -> tuple[date, dict]:
    """Backtest the day trades over one recorded day, each way, in one replay of the day.
    Each with the exits it traded that day (exits.py), as the scoreboard's runs it's set
    against have them."""
    from spy0dte import exits
    from spy0dte.backtest import FreshEachDay, run_many
    from spy0dte.backtest import load_day as load_quotes
    from spy0dte.scoreboard import day_context

    chosen = exits.in_force(data_dir, day)
    keys = [(way, name) for way in WAYS for name in names()]
    strategies = [FreshEachDay(exits.maker(name, chosen.get(name), **WAYS[way][1]))
                  for way, name in keys]  # fmt: skip
    results = run_many(load_quotes(data_dir, day), strategies, **day_context(data_dir, day))
    found: dict[str, dict] = {way: {} for way in WAYS}
    for (way, name), r in zip(keys, results, strict=True):
        found[way][name] = [len(r.trades), round(r.net_pnl, 2)]
    return day, found


def update(data_dir: Path, days: list[date], log=print, processes: int | None = None) -> dict:
    """Run each scored day not yet kept for this code, then keep and return the summary."""
    from spy0dte.scoreboard import load_saved, workers

    current = stamp()
    table = load_saved(data_dir)
    missing = [d for d in days if d in table and load_day(data_dir, d, current) is None]
    if missing:
        log(f"Trying the day trades two cheaper ways on {len(missing)} day(s)...")
        processes = min(workers() if processes is None else processes, len(missing))
        if processes > 1:
            with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
                done = list(pool.map(run_day, [data_dir] * len(missing), missing))
        else:
            done = [run_day(data_dir, d) for d in missing]
        folder = data_dir / FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        for day, ways in done:
            _path(data_dir, day).write_text(json.dumps({"stamp": current, "ways": ways}))
    found = summary(data_dir, table, current)
    (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
    (data_dir / FOLDER / "summary.json").write_text(json.dumps(found, indent=1))
    log(headline(found))
    return found


def _ends(diffs: list[float]) -> tuple[float | None, float | None]:
    """The cautious and the optimistic ends of the average day's difference, allowing for
    every way tried."""
    from spy0dte.report_card import CONFIDENCE, low_end

    confidence = 1 - (1 - CONFIDENCE) / len(WAYS)
    low = low_end(diffs, confidence)
    high = low_end([-x for x in diffs], confidence)
    return low, None if high is None else -high


def _compare(rows: list[tuple[date, float, float, int, int]]) -> dict:
    """Days of (day, the way's P&L, as now, its trades, trades as now), compared."""
    diffs = [mine - base for _, mine, base, _, _ in rows]
    low, high = _ends(diffs)
    return {
        "days": len(rows),
        "trades": sum(r[3] for r in rows),
        "trades_now": sum(r[4] for r in rows),
        "pnl": round(sum(r[1] for r in rows), 2),
        "pnl_now": round(sum(r[2] for r in rows), 2),
        "per_day": round(statistics.fmean(diffs), 2) if diffs else None,  # against as now
        "low": None if low is None else round(low, 2),
        "high": None if high is None else round(high, 2),
        "better": sum(x > 0 for x in diffs),
        "worse": sum(x < 0 for x in diffs),
    }


def verdict(found: dict) -> str:
    if found["days"] < JUDGE_DAYS:
        return "too early"
    if found["low"] is not None and found["low"] > 0:
        return "helps"
    if found["high"] is not None and found["high"] < 0:
        return "hurts"
    return "unclear"


def summary(data_dir: Path, table: dict | None = None, current: str | None = None) -> dict:
    """Each way against the scoreboard's own results for the same strategies, by day."""
    from spy0dte.scoreboard import load_saved

    table = load_saved(data_dir) if table is None else table
    current = current or stamp()
    listed = names()
    kept = {d: ways for d in sorted(table) if (ways := load_day(data_dir, d, current))}
    decided = decision(data_dir)
    on = date.fromisoformat(decided["since"]) if decided and decided.get("since") else None
    out = []
    for way, (label, settings) in WAYS.items():
        rows = []
        for day, ways in kept.items():
            if on and way == decided["way"] and day >= on:
                continue  # it's how they trade from then: nothing to set it against
            mine = ways.get(way, {})
            base = table[day]
            if not all(n in mine and n in base for n in listed):
                continue  # kept before a day trade was added: redone with the next code
            pnls = (sum(mine[n][1] for n in listed), sum(base[n].pnl for n in listed))
            trades = (sum(mine[n][0] for n in listed), sum(base[n].trades for n in listed))
            rows.append((day, *pnls, *trades))
        found = _compare(rows)
        out.append({
            "way": way,
            "label": label,
            "settings": settings,
            **found,
            "verdict": verdict(found),
            "fresh": _compare([r for r in rows if r[0] >= FRESH_FROM]),
        })  # fmt: skip
    return {
        "made": datetime.now(ET).isoformat(),
        "code": current,
        "strategies": len(listed),
        "judge_days": JUDGE_DAYS,
        "fresh_from": str(FRESH_FROM),
        "first": str(min(kept)) if kept else None,
        "last": str(max(kept)) if kept else None,
        "ways": out,
        "decision": decided,
    }


def load_summary(data_dir: Path) -> dict | None:
    path = data_dir / FOLDER / "summary.json"
    try:
        return json.loads(path.read_text()) if path.exists() else None
    except ValueError:
        return None


def _signed(x: float) -> str:
    return f"{'−' if x < 0 else '+'}${abs(x):,.2f}"


SAID = {
    "helps": "helps, beyond luck",
    "hurts": "hurts, beyond luck",
    "unclear": "within luck",
    "too early": "too early to judge",
}


def headline(found: dict) -> str:
    """The comparison in a sentence or two."""
    ways = [w for w in found["ways"] if w["days"]]
    if not ways:
        return "Cheaper ways to trade the day trades: no day tried yet."
    days = max(w["days"] for w in ways)
    said = []
    for w in ways:
        said.append(f"{w['label'].lower()} {_signed(w['per_day'])} a day ({SAID[w['verdict']]})")
    return (f"Cheaper ways to trade the day trades, over {days} day{'' if days == 1 else 's'} "
            f"against as they trade now: {'; '.join(said)}.")  # fmt: skip


# --- the owner's call, made ahead of the verdict ---

SWITCH = "mid"  # the way the owner asked (2026-10-29) to switch on for the day trades if it helps


def decision(data_dir: Path) -> dict | None:
    """What the way's first verdict decided (exits.SWITCHED), or None before it's judged."""
    from spy0dte.exits import SWITCHED

    try:
        return json.loads((data_dir / SWITCHED).read_text())
    except (OSError, ValueError):
        return None


def decide(data_dir: Path, found: dict, now: datetime) -> str | None:
    """The owner's call (2026-10-29), made before the verdict: the first evening buying at the
    midpoint is judged (`JUDGE_DAYS` days in), keep its verdict and, if it helps, switch it on
    for the day trades from the next trading day (exits.in_force carries it, live and in every
    backtest of those days); otherwise it stays off. Judged once only: a verdict looked at
    again every evening would say "helps" sooner or later by luck alone. Returns what to tell
    the owner, None when there's nothing to decide."""
    from spy0dte.exits import SWITCHED, first_open_day

    way = next((w for w in found.get("ways", []) if w["way"] == SWITCH), None)
    if decision(data_dir) is not None or way is None or way["verdict"] == "too early":
        return None
    kept = {
        "judged": str(now.astimezone(ET).date()),
        **{k: way[k] for k in ("way", "label", "verdict", "days", "per_day", "low", "high")},
    }
    if way["verdict"] == "helps":
        since = first_open_day(now)
        kept |= {"since": str(since), "settings": way["settings"], "strategies": names()}
        said = (
            f"{way['label']} helps the day trades beyond luck ({_signed(way['per_day'])} a "
            f"day over {way['days']} days), so as you asked it's switched on for them from "
            f"{since:%A, %B} {since.day}."
        )
    else:
        said = (
            f"{way['label']} was judged after {way['days']} days: {SAID[way['verdict']]} "
            f"({_signed(way['per_day'])} a day), so it stays off."
        )
    path = data_dir / SWITCHED
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(kept, indent=1))
    found["decision"] = kept  # the app's card says so from tonight
    (data_dir / FOLDER / "summary.json").write_text(json.dumps(found, indent=1))
    return said


def main() -> None:
    parser = argparse.ArgumentParser(description="Re-test cheaper ways to trade the day trades.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    from spy0dte.scoreboard import load_saved

    found = update(args.data, sorted(load_saved(args.data)), log=lambda _: None)
    print(f"{found['strategies']} day trades, each way against the scoreboard's own results for "
          f"them, by day ({found['first']} to {found['last']}).\n")  # fmt: skip
    for w in found["ways"]:
        if not w["days"]:
            print(f"{w['label']}: no day yet\n")
            continue
        print(f"{w['label']}: {w['days']} days, {w['trades']} trades (as now {w['trades_now']}), "
              f"{_signed(w['pnl'])} (as now {_signed(w['pnl_now'])})")  # fmt: skip
        ends = "" if w["low"] is None else f" (range {_signed(w['low'])} to {_signed(w['high'])})"
        print(f"   a day against as now: {_signed(w['per_day'])}{ends}; better on {w['better']}, "
              f"worse on {w['worse']}: {w['verdict']}")  # fmt: skip
        f = w["fresh"]
        if f["days"]:
            days = f"{f['days']} day{'' if f['days'] == 1 else 's'}"
            print(f"   since {found['fresh_from']}: {days}, {_signed(f['per_day'])} a day, "
                  f"better on {f['better']}")  # fmt: skip
        print()
    print(headline(found))
    print(f"Judged once {found['judge_days']} days are in. It only measures; no trade changes.")


if __name__ == "__main__":
    main()
