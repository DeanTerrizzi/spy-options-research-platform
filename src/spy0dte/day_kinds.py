"""Big days and ordinary days: which strategies make money on SPY's biggest days, which on the
rest, which on both and which on neither (the app's page of that name; 2026-11-14, at the owner's
asking: a tab "that keeps growing as time goes on").

Every trading day since 2023, every replayable strategy, through the bot's own engine at real
option prices (once_a_day.py's replay, `record_day`). Through `SEEDED` each strategy trades the
exits it traded on that day (once_a_day's own days, read where they're kept); each day after
trades the exits in force that day, as the paper trader traded it. The evening run adds each new
day here, and replays again at most `NIGHTLY_MOST` days a night that were kept for older trading
code, so a change to the code is caught up over a few nights; the page says how many are left.

A day is big when SPY's high-to-low range, against its open, is in the biggest fifth of every day
kept (`BIG_SHARE`); the rest are ordinary. The line moves as days come, and it's known only after
the close: the page describes days gone, it never sorts a day ahead. A strategy does well on a kind
of day when its trades on those days made money in total, after fees; one with fewer than
`MIN_TRADES` trades on either kind isn't sorted yet. Each kind is also judged against luck, by day,
the bar raised for every strategy and both kinds (reward_risk._judged). The days after `SEEDED` are
kept apart as well (`fresh`): 2023 to 2026-11-13 have been looked at again and again, so a place
there is a description, and the record from here on is the honest test. It only measures.

    uv run python -m spy0dte.day_kinds          # what the evening run does
"""

from __future__ import annotations

import argparse
import json
import statistics
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, date, datetime
from multiprocessing import get_context
from pathlib import Path

from spy0dte import once_a_day

METHOD = 1  # raise when what's kept or how a strategy is sorted changes
FOLDER = Path("research") / "day-kinds"
DAYS = FOLDER / "days"
RANGES_FILE = FOLDER / "ranges.json"
SORTS_FILE = FOLDER / "sorts.json"  # each evening's sort, for when a strategy changed group
SUMMARY_FILE = FOLDER / "summary.json"
SINCE = date(2023, 1, 1)
SEEDED = once_a_day.AS_OF  # through here once_a_day's days; each one after is the evening's
BIG_SHARE = 0.2  # the biggest fifth of days by SPY's range are big
MIN_TRADES = 20  # trades on each kind of day before a strategy is sorted
NIGHTLY_MOST = 40  # days replayed in one evening, at most
BOTH, BIG, ORDINARY, NEITHER, FEW = "both", "big", "ordinary", "neither", "few"
GROUPS = (BOTH, BIG, ORDINARY, NEITHER, FEW)


def _read(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / DAYS / f"{day}.json"


def kept(data_dir: Path, day: date) -> dict | None:
    """The day as kept here, else once_a_day's own replay of it (through `SEEDED`), for whatever
    code it was kept; None if neither has it. A day through `SEEDED` counts here only if it says
    it traded `SEEDED`'s exits: from 2026-11-25 to 12-22 such days were replayed at the exits of
    their own day, which for the years before 2026-10-28 are the old scalping ones."""
    here = _read(_path(data_dir, day))
    if isinstance(here, dict) and (
        here.get("none")
        or ("trades" in here and (day > SEEDED or here.get("exits") == str(SEEDED)))
    ):
        return here
    found = _read(once_a_day._path(data_dir, day)) if day <= SEEDED else None
    if isinstance(found, dict) and ("trades" in found or found.get("none")):
        return found
    return None


def exits_day(day: date) -> date:
    """The day whose exits `day` is replayed at: `SEEDED` for every day up to it, as once_a_day.py
    replayed them, and each day after at its own."""
    return max(day, SEEDED)


def exits_for(data_dir: Path, day: date, names: list[str]) -> dict[str, dict | None]:
    """The exits each strategy trades `day` with: those in force on its `exits_day`."""
    from spy0dte import exits

    found = exits.in_force(data_dir, exits_day(day))
    return {n: found.get(n) for n in names}


def to_replay(data_dir: Path, days: list[date], current: str, most: int | None) -> list[date]:
    """The days never kept, then those kept for older code, `most` at most in all."""
    found = {d: kept(data_dir, d) for d in days}
    todo = [d for d in days if found[d] is None]
    todo += [d for d in days if found[d] is not None and found[d].get("version") != current]
    return todo if most is None else todo[:most]


def replay(data_dir: Path, todo: list[date], names: list[str], log=print,
           processes: int | None = None) -> list[str]:  # fmt: skip
    """Replays and keeps `todo`; the troubles, a line each."""
    from spy0dte.scoreboard import workers

    if not todo:
        return []
    current = once_a_day.version()
    log(f"Replaying {len(names)} strategies on {len(todo)} day{'s' * (len(todo) != 1)}...")
    (data_dir / DAYS).mkdir(parents=True, exist_ok=True)
    chosen = [exits_for(data_dir, d, names) for d in todo]
    n, troubles = len(todo), []
    with ProcessPoolExecutor(
        min(processes or workers(), n), mp_context=get_context("spawn")
    ) as pool:
        for day, found in pool.map(once_a_day._run, [data_dir] * n, todo, [names] * n, chosen):
            if found is not None and "error" in found:
                troubles.append(f"{day}: {found['error']}")
                log(f"  {day}: {found['error']}")
                continue
            kept_as = found or {"day": str(day), "none": True}  # can't be replayed: not again
            stamp = {"version": current, "exits": str(exits_day(day))}
            _path(data_dir, day).write_text(json.dumps(kept_as | stamp))
    return troubles


# --- how big each day was ---


def day_range(bars: list) -> float | None:
    """SPY's high-to-low range over the session, against its open."""
    if not bars:
        return None
    return round((max(b.high for b in bars) - min(b.low for b in bars)) / bars[0].open, 6)


def ranges(data_dir: Path, days: list[date]) -> dict[str, float]:
    from spy0dte import worth_holding

    path = data_dir / RANGES_FILE
    found = _read(path) or {}
    missing = [d for d in days if str(d) not in found]
    for day in missing:
        if (size := day_range(worth_holding._spy(data_dir, day))) is not None:
            found[str(day)] = size
    if missing:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(found))
    return found


# --- sorted ---


def group_of(ordinary: dict, big: dict, least: int = MIN_TRADES) -> str:
    if ordinary["trades"] < least or big["trades"] < least:
        return FEW
    up_ordinary, up_big = ordinary["pnl"] > 0, big["pnl"] > 0
    return (
        BOTH if up_ordinary and up_big else BIG if up_big else ORDINARY if up_ordinary else NEITHER
    )


def _part(per_day: list[float], trades: list[float], tried: int) -> dict:
    """A strategy on one kind of day: its days' results (0 for a day it ran without trading)
    and its trades'."""
    from spy0dte.reward_risk import _judged

    judged = _judged(per_day, tried) if len(per_day) > 1 else {"verdict": "unclear"}
    return {
        "days": len(per_day),
        "trades": len(trades),
        "pnl": round(sum(trades), 2),
        "per_trade": round(statistics.fmean(trades), 2) if trades else None,
        "won": round(sum(t > 0 for t in trades) / len(trades), 3) if trades else None,
        "luck": judged["verdict"],  # helps / hurts: beyond luck either way
        "low": judged.get("low"),
        "high": judged.get("high"),
    }


def sort(days: list[dict], sizes: dict[str, float], names: list[str],
         styles: dict[str, str] | None = None) -> dict:  # fmt: skip
    """Every strategy's results on big days and on the rest, over every kept day and over the
    days after `SEEDED`, and its group on each."""
    days = [d for d in days if "trades" in d and d["day"] in sizes]
    ordered = sorted(sizes[d["day"]] for d in days)
    cut = ordered[min(len(ordered) - 1, int(len(ordered) * (1 - BIG_SHARE)))] if ordered else None
    tried = 2 * len(names)
    every: dict[str, dict] = {n: {} for n in names}  # name -> day -> [trade results]
    for d in days:
        for k in d["names"]:
            if k in every:
                every[k][d["day"]] = []
        for k, _opened, _closed, pnl in d["trades"]:
            name = d["names"][k]
            if name in every:
                every[name][d["day"]].append(pnl)
    big_day = {d["day"]: sizes[d["day"]] >= cut for d in days}
    fresh_from = str(SEEDED)
    rows = []
    for name in names:
        mine = every[name]
        if not mine:
            continue

        def part(keep, mine=mine) -> dict:
            chosen = [day for day in mine if keep(day)]
            return _part([sum(mine[d]) for d in chosen], [t for d in chosen for t in mine[d]],
                         tried)  # fmt: skip

        row = {"name": name, "style": (styles or {}).get(name)}
        row["ordinary"] = part(lambda day: not big_day[day])
        row["big"] = part(lambda day: big_day[day])
        row["group"] = group_of(row["ordinary"], row["big"])
        row["fresh"] = {"ordinary": part(lambda day: not big_day[day] and day > fresh_from),
                        "big": part(lambda day: big_day[day] and day > fresh_from)}  # fmt: skip
        row["fresh"]["group"] = group_of(row["fresh"]["ordinary"], row["fresh"]["big"])
        years: dict[str, dict] = {}
        for day, results in mine.items():
            year = years.setdefault(day[:4], {"ordinary": 0.0, "big": 0.0})
            year["big" if big_day[day] else "ordinary"] += sum(results)
        row["years"] = {y: {k: round(v, 2) for k, v in years[y].items()} for y in sorted(years)}
        rows.append(row)
    by_year: dict[str, dict] = {}
    for d in days:
        year = by_year.setdefault(d["day"][:4], {"big": 0, "ordinary": 0})
        year["big" if big_day[d["day"]] else "ordinary"] += 1
    fresh = [d["day"] for d in days if d["day"] > fresh_from]
    return {
        "days": len(days),
        "big_days": sum(big_day.values()),
        "ordinary_days": len(days) - sum(big_day.values()),
        "first": days[0]["day"] if days else None,
        "through": days[-1]["day"] if days else None,
        "cut": cut,
        "tried": tried,
        "by_year": by_year,
        "sizes": [[d["day"], sizes[d["day"]]] for d in days],
        "fresh": {
            "after": fresh_from,
            "days": len(fresh),
            "big_days": sum(big_day[d] for d in fresh),
        },  # fmt: skip
        "counts": {g: sum(r["group"] == g for r in rows) for g in GROUPS},
        "fresh_counts": {g: sum(r["fresh"]["group"] == g for r in rows) for g in GROUPS},
        "strategies": rows,
    }


def remember(data_dir: Path, found: dict) -> dict[str, dict]:
    """Keeps this evening's groups (a new entry only when a new day was sorted) and gives each
    strategy's group before its present one, and since when it's had this one."""
    path = data_dir / SORTS_FILE
    sorts = _read(path) or []
    now = {r["name"]: r["group"] for r in found["strategies"]}
    if found["through"] and (not sorts or sorts[-1]["through"] != found["through"]):
        sorts.append({"through": found["through"], "groups": now})
    elif sorts:
        sorts[-1]["groups"] = now  # the same day sorted again (older code replayed, say)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sorts))
    out = {}
    for name, group in now.items():
        since, was = sorts[0]["through"] if sorts else None, None
        for before, after in zip(sorts, sorts[1:], strict=False):
            if after["groups"].get(name) == group and before["groups"].get(name) != group:
                since, was = after["through"], before["groups"].get(name)
        if sorts and sorts[-1]["groups"].get(name) == group:
            out[name] = {"since": since, "was": was}
    return out


def update(data_dir: Path, log=print, processes: int | None = None,
           most: int | None = NIGHTLY_MOST) -> dict:  # fmt: skip
    """The evening step: replay the days not kept for today's code (`most` at most), sort every
    strategy again, and keep the summary for the app."""
    from spy0dte.real_prices import days_to_replay, replayable
    from spy0dte.strategies import STRATEGIES

    names = replayable(data_dir)
    days = days_to_replay(data_dir, SINCE)
    current = once_a_day.version()
    troubles = replay(data_dir, to_replay(data_dir, days, current, most), names, log, processes)
    found_days = [k for d in days if (k := kept(data_dir, d)) is not None]
    sizes = ranges(data_dir, [date.fromisoformat(k["day"]) for k in found_days if "trades" in k])
    styles = {n: STRATEGIES[n]().s.style for n in names if n in STRATEGIES}
    found = sort(found_days, sizes, names, styles)
    moved = remember(data_dir, found)
    for row in found["strategies"]:
        row |= moved.get(row["name"], {})
    found |= {
        "method": METHOD,
        "made": datetime.now(UTC).isoformat(timespec="seconds"),
        "min_trades": MIN_TRADES,
        "big_share": BIG_SHARE,
        "older_code": sum(k.get("version") != current for k in found_days),
        "nightly_most": NIGHTLY_MOST,
        "not_replayed": len(days) - len(found_days),
        "troubles": troubles,
    }
    found["said"] = said(found)
    path = data_dir / SUMMARY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found))
    log(found["said"])
    return found


def said(found: dict) -> str:
    c = found["counts"]
    out = (f"Big days and ordinary days: {found['days']} days ({found['big_days']} big). "
           f"{c[BOTH]} strategies made money on both, {c[BIG]} on big days only, {c[ORDINARY]} on "
           f"ordinary days only, {c[NEITHER]} on neither.")  # fmt: skip
    if found["fresh"]["days"]:
        out += f" {found['fresh']['days']} days since {found['fresh']['after']}."
    if found.get("older_code"):
        out += (f" {found['older_code']} days are still from older trading code, replayed again "
                f"{found['nightly_most']} a night.")  # fmt: skip
    return out


def load(data_dir: Path) -> dict | None:
    found = _read(data_dir / SUMMARY_FILE)
    return found if isinstance(found, dict) and found.get("method") == METHOD else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--most", type=int, default=NIGHTLY_MOST)
    args = parser.parse_args()
    update(args.data, most=args.most)


if __name__ == "__main__":
    main()
