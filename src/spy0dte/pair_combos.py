"""Every pair of indicators (docs/PAIR-COMBOS.md, its plan written first; 2026-11-14, the owner:
"combine a 2 indicator combination for every combination possible and run it from 2023 to 2026
and see if we can find anything that makes any decent money").

Each pair of the confluence votes the years can feed (`USED`: confluence.INDICATORS less order
flow, breadth and VIX, which the minute history doesn't have) is a confluence strategy: a call
the moment both start agreeing up, a put when both start agreeing down, the stop past the latest
swing, entries until 2 PM (confluence.py, unchanged). Each trades two exits (`EXITS`, fixed
before looking): 2:1, what the bot trades for a strategy with no ratio of its own
(exits.RR_FALLBACK), and no target, held to its stop or the close. 190 pairs, 380 versions.

Every day is replayed through the bot's own engine at real option prices (real_prices.py's day,
once_a_day.py's `trades_of`), all versions in their own accounts. Judged as real_prices.py judges
a strategy, by day: the cautious end of its average day above zero, the bar allowing for `TRIED`,
and both halves up (`finalists`). Explored on 2023-2024; the finalists checked once on 2025-01-01
to 2026-11-04 at the bar for their number (`check`, refused once run), every version described
there too, as the owner asked for 2023 to 2026. It only measures: no trade changes.

    uv run python -m spy0dte.pair_combos --explore
    uv run python -m spy0dte.pair_combos --check   # once
"""

from __future__ import annotations

import argparse
import dataclasses
import itertools
import json
import statistics
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context
from pathlib import Path

from spy0dte import exits
from spy0dte.confluence import INDICATORS

METHOD = 1  # raise when what's replayed or kept changes
FOLDER = Path("research") / "pair-combos"
DAYS = FOLDER / "days"
EXPLORE_FILE = FOLDER / "explore.json"
CHECK_FILE = FOLDER / "check.json"
EXPLORE = (date(2023, 1, 1), date(2024, 12, 31))
CHECK = (date(2025, 1, 1), date(2026, 11, 4))
AFTER = (date(2026, 11, 5), date(2026, 11, 13))  # the days after the check, described
NOT_IN_THE_YEARS = ("flow", "breadth", "vix")  # data the minute history doesn't have
USED = tuple(i for i in INDICATORS if i not in NOT_IN_THE_YEARS)
PAIRS = list(itertools.combinations(USED, 2))
EXITS = {"2:1": exits.RR_FALLBACK, "no target": {"target": None, "trail": 0.0, "hold": None}}
BEFORE = 550  # strategies judged on these days already (once_a_day.py's bar: 434 and its 116)
TRIED = BEFORE + len(PAIRS) * len(EXITS)  # 930


def name_of(pair: tuple[str, str], exit_name: str) -> str:
    return f"{pair[0]}+{pair[1]} {exit_name}"


def versions() -> list[tuple[str, tuple[str, str], str]]:
    return [(name_of(p, e), p, e) for p in PAIRS for e in EXITS]


def maker(pair: tuple[str, str], exit_name: str) -> Callable:
    from spy0dte.confluence import Confluence, ConfluenceSettings, combo_name

    settings = exits.settings_of(EXITS[exit_name])

    def make():
        s = dataclasses.replace(ConfluenceSettings(indicators=pair), **settings)
        return Confluence(s, f"{combo_name(pair)}-{exit_name.replace(' ', '-').replace(':', 'to')}")

    return make


# --- a day, every version ---


def record_day(data_dir: Path, day: date) -> dict | None:
    from spy0dte.once_a_day import trades_of
    from spy0dte.real_prices import _context, day_events

    built = day_events(data_dir, day)
    if built is None:
        return None
    events, _vix, source = built
    found = trades_of(events, [maker(p, e) for _, p, e in versions()], _context(data_dir, day))
    return {"day": str(day), "source": source, "names": [n for n, _, _ in versions()],
            "trades": [[k, *t] for k, ts in enumerate(found) for t in ts]}  # fmt: skip


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-p{METHOD}"


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / DAYS / f"{day}.json"


def _load(path: Path, current: str) -> dict | None:
    try:
        kept = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return kept if kept.get("version") == current else None


def _run(data_dir: Path, day: date):
    try:
        return day, record_day(data_dir, day)
    except Exception as e:  # one bad day mustn't stop the rest
        return day, {"error": f"{type(e).__name__}: {e}"}


def record(data_dir: Path, days: list[date], log=print, processes: int = 6) -> int:
    current = version()
    todo = [d for d in days if _load(_path(data_dir, d), current) is None]
    if not todo:
        return 0
    log(f"Replaying {len(versions())} versions on {len(todo)} days...")
    (data_dir / DAYS).mkdir(parents=True, exist_ok=True)
    done = 0
    with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
        for n, (day, found) in enumerate(pool.map(_run, [data_dir] * len(todo), todo), 1):
            if found is not None and "error" in found:
                log(f"  {day}: {found['error']}")
            elif found is not None:
                _path(data_dir, day).write_text(json.dumps(found | {"version": current}))
                done += 1
            if n % 25 == 0 or n == len(todo):
                log(f"  {n} of {len(todo)} days")
    return done


def kept_days(data_dir: Path, first: date, last: date) -> list[dict]:
    from spy0dte.real_prices import days_to_replay

    current = version()
    return [k for d in days_to_replay(data_dir, first, last)
            if (k := _load(_path(data_dir, d), current)) is not None]  # fmt: skip


# --- judged ---


def _halves(values: list[float]) -> list[float | None]:
    half = len(values) // 2
    return [round(statistics.fmean(p), 2) if p else None for p in (values[:half], values[half:])]


def _sizes(data_dir: Path) -> tuple[dict[str, float], float | None]:
    """Each day's range (day_kinds.py's) and the line above which a day is big."""
    from spy0dte import day_kinds

    try:
        sizes = json.loads((data_dir / day_kinds.RANGES_FILE).read_text())
    except (OSError, ValueError):
        return {}, None
    ordered = sorted(sizes.values())
    return sizes, ordered[int(len(ordered) * (1 - day_kinds.BIG_SHARE))] if ordered else None


def judge(days: list[dict], tried: int, names: list[str] | None = None,
          sizes: dict[str, float] | None = None, cut: float | None = None) -> dict:  # fmt: skip
    """Each version by day as real_prices.py judges a strategy, with its trades described."""
    from spy0dte.reward_risk import _judged

    names = names or [n for n, _, _ in versions()]
    per_day = {n: [] for n in names}
    trades = {n: [] for n in names}
    years: dict[str, dict[str, float]] = {n: {} for n in names}
    big = {n: [0.0, 0.0] for n in names}  # ordinary, big
    for d in days:
        today = {n: 0.0 for n in names}
        for k, _opened, _closed, pnl in d["trades"]:
            name = d["names"][k]
            if name in today:
                today[name] += pnl
                trades[name].append(pnl)
        size = (sizes or {}).get(d["day"])
        for n in names:
            per_day[n].append(today[n])
            years[n][d["day"][:4]] = years[n].get(d["day"][:4], 0.0) + today[n]
            if size is not None and cut is not None:
                big[n][size >= cut] += today[n]
    rows = []
    for n in names:
        row = {"name": n} | _judged(per_day[n], tried)
        row["halves"] = _halves(per_day[n])
        up = all(h is not None and h > 0 for h in row["halves"])
        row["makes money"] = bool(row["verdict"] == "helps" and up)
        t = trades[n]
        row |= {
            "trades": len(t),
            "net": round(sum(t), 2),
            "per_trade": round(statistics.fmean(t), 2) if t else None,
            "won": round(sum(p > 0 for p in t) / len(t), 3) if t else None,
            "worst_day": round(min(per_day[n]), 2) if per_day[n] else None,
            "best_five_days": round(sum(sorted(per_day[n], reverse=True)[:5]), 2),
            "years": {y: round(v, 2) for y, v in sorted(years[n].items())},
            "ordinary_days": round(big[n][0], 2),
            "big_days": round(big[n][1], 2),
        }
        rows.append(row)
    rows.sort(key=lambda r: -r["net"])
    return {"days": len(days), "first": days[0]["day"] if days else None,
            "last": days[-1]["day"] if days else None, "tried": tried, "strategies": rows,
            "finalists": [r["name"] for r in rows if r["makes money"]]}  # fmt: skip


def explore(data_dir: Path, log=print, processes: int = 6) -> dict:
    from spy0dte.real_prices import days_to_replay

    record(data_dir, days_to_replay(data_dir, *EXPLORE), log, processes)
    sizes, cut = _sizes(data_dir)
    found = judge(kept_days(data_dir, *EXPLORE), TRIED, sizes=sizes, cut=cut)
    found |= {"method": METHOD, "pairs": len(PAIRS), "exits": list(EXITS), "used": list(USED)}
    (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
    (data_dir / EXPLORE_FILE).write_text(json.dumps(found, indent=1))
    return found


def check(data_dir: Path, log=print, processes: int = 6) -> dict:
    """The finalists once on the checking days, by the same rule at the bar for their number;
    every version described on those days and on the days after. Refused once run."""
    from spy0dte.real_prices import days_to_replay

    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run ({path}); it's never run again.")
    explored = json.loads((data_dir / EXPLORE_FILE).read_text())
    finalists = explored["finalists"]
    record(data_dir, days_to_replay(data_dir, CHECK[0], AFTER[1]), log, processes)
    sizes, cut = _sizes(data_dir)
    checked = kept_days(data_dir, *CHECK)
    found = {
        "method": METHOD,
        "finalists": finalists,
        "judged": judge(checked, max(1, len(finalists)), finalists, sizes, cut)
        if finalists
        else None,
        "described": judge(checked, TRIED, sizes=sizes, cut=cut),
        "after": judge(kept_days(data_dir, *AFTER), TRIED, sizes=sizes, cut=cut),
        "every_day": judge(kept_days(data_dir, EXPLORE[0], AFTER[1]), TRIED, sizes=sizes, cut=cut),
    }
    found["passed"] = found["judged"]["finalists"] if found["judged"] else []
    path.write_text(json.dumps(found, indent=1))
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--processes", type=int, default=6)
    args = parser.parse_args()
    if args.explore:
        found = explore(args.data, processes=args.processes)
        for r in found["strategies"][:25]:
            mark = "FINALIST" if r["makes money"] else ""
            print(f"{r['name']:32} {r['net']:>10} {r['trades']:>6} {r['per_trade']} "
                  f"[{r['low']}, {r['high']}] {r['halves']} {mark}")  # fmt: skip
        print("finalists:", found["finalists"])
    if args.check:
        found = check(args.data, processes=args.processes)
        print("finalists:", found["finalists"], "passed:", found["passed"])


if __name__ == "__main__":
    main()
