"""The chosen exits against each strategy's own, on every live day (2026-12-22, the owner's "do
... 7": are the exits chosen from each strategy's past paying off live?).

For each recorded day from `FIRST` (2026-10-28, the first day chosen exits traded), the
scoreboard's own backtest of the day sets the two arms side by side:
- **chosen:** the exits in force that day, as the live bot traded them, from the scoreboard's
  saved results for today's code;
- **own:** the same day replayed with each strategy's own exits (`exits.maker(name, None)`).

Only the strategies the bot traded that day (`picker.load_trading`) whose chosen exit differs from
their own (`exits.changes`) are compared. Both arms run today's code on the same recording, so the
difference is the exits alone. Each day's own-exit replay is kept in data/research/exits-live/
with the code version, so a day isn't replayed twice for the same code.

It describes the live days: the exits are chosen walk-forward from each strategy's past
(reward_risk.py), judged on years, and switching is the owner's call. A day's size is known only
after its close, so the big days split (`BIG_SHARE`) is hindsight. It changes no exit.

    uv run python -m spy0dte.exits_live      # replays what's missing, then prints the summary
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime
from multiprocessing import get_context
from pathlib import Path

from spy0dte.models import ET

FOLDER = Path("research") / "exits-live"
SUMMARY = FOLDER / "summary.json"
FIRST = date(2026, 10, 28)  # the first day the chosen exits traded
REGIME = date(2026, 11, 9)  # from here every strategy is a day trade on reward : risk exits
BIG_SHARE = 0.2  # described: the biggest fifth of the live days by SPY's range


def live_days(data_dir: Path, now: datetime | None = None) -> list[date]:
    from spy0dte.backtest import recorded_days
    from spy0dte.scoreboard import finished

    now = now or datetime.now(ET)
    return [d for d in recorded_days(data_dir) if d >= FIRST and finished(d, now)]


def compared(data_dir: Path, day: date) -> list[str]:
    """The strategies traded that day whose chosen exit differs from their own."""
    from spy0dte import exits
    from spy0dte.picker import load_trading
    from spy0dte.strategies import STRATEGIES

    chosen = exits.in_force(data_dir, day)
    names = [n for n in (load_trading(data_dir, day) or []) if n in STRATEGIES]
    return [n for n in names if chosen.get(n) is not None and exits.changes(n, chosen[n])]


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / FOLDER / f"{day}.json"


def own_day(data_dir: Path, day: date, names: list[str] | None = None) -> dict:
    """`day` replayed with each compared strategy's own exits (or `names`' only):
    {name: [trades, won, net]}."""
    from spy0dte import exits
    from spy0dte.backtest import FreshEachDay, load_day, run_many
    from spy0dte.scoreboard import day_context

    names = compared(data_dir, day) if names is None else names
    if not names:
        return {}
    wrapped = [FreshEachDay(exits.maker(n, None)) for n in names]
    results = run_many(load_day(data_dir, day), wrapped, **day_context(data_dir, day))
    return {n: [len(r.trades), sum(t.pnl > 0 for t in r.trades), round(r.net_pnl, 2)]
            for n, r in zip(names, results, strict=True)}  # fmt: skip


def own_of(data_dir: Path, day: date, processes: int = 3) -> dict:
    """`day`'s own-exit replay for today's code: the one kept, else replayed (the strategies
    shared among `processes`) and kept. Each strategy trades in its own account, so sharing
    them out changes no result."""
    from spy0dte.scoreboard import code_version

    version = code_version()
    try:
        kept = json.loads(_path(data_dir, day).read_text())
        if kept.get("version") == version:
            return kept["own"]
    except (OSError, ValueError):
        pass
    names = compared(data_dir, day)
    shares = [s for s in (names[i::processes] for i in range(max(processes, 1))) if s]
    own: dict = {}
    if len(shares) > 1:
        with ProcessPoolExecutor(len(shares), mp_context=get_context("spawn")) as pool:
            for part in pool.map(own_day, [data_dir] * len(shares), [day] * len(shares), shares):
                own |= part
    elif shares:
        own = own_day(data_dir, day, shares[0])
    _path(data_dir, day).parent.mkdir(parents=True, exist_ok=True)
    _path(data_dir, day).write_text(json.dumps({"day": str(day), "version": version, "own": own}))
    return own


def _replay(data_dir: Path, day: date, version: str):
    try:
        own = own_day(data_dir, day)
    except Exception as e:  # one bad day mustn't stop the rest
        return day, {"error": f"{type(e).__name__}: {e}"}
    return day, {"day": str(day), "version": version, "own": own}


def range_of(data_dir: Path, day: date) -> float | None:
    from spy0dte.app.server import candles_of

    bars = candles_of(data_dir, day)
    if not bars:
        return None
    low = min(b.low for b in bars)
    return (max(b.high for b in bars) - low) / low


def gather(data_dir: Path, log=print, processes: int = 3) -> list[dict]:
    """Every live day with both arms: replays the days not kept for today's code first."""
    from spy0dte.scoreboard import _load, code_version

    version = code_version()
    days = live_days(data_dir)
    todo = []
    for d in days:
        try:
            kept = json.loads(_path(data_dir, d).read_text())
        except (OSError, ValueError):
            kept = None
        if not kept or kept.get("version") != version:
            todo.append(d)
    if todo:
        log(f"Replaying {len(todo)} live days with each strategy's own exits...")
        (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
        n = len(todo)
        with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
            for k, (day, found) in enumerate(pool.map(_replay, [data_dir] * n, todo,
                                                      [version] * n), 1):  # fmt: skip
                if "error" in found:
                    log(f"  {day}: {found['error']}")
                else:
                    _path(data_dir, day).write_text(json.dumps(found))
                log(f"  {k} of {n} days")
    out = []
    for d in days:
        try:
            kept = json.loads(_path(data_dir, d).read_text())
        except (OSError, ValueError):
            continue
        scored = _load(data_dir, d, version)
        if kept.get("version") != version or scored is None:
            continue
        chosen = {n: [scored[n].trades, scored[n].wins, scored[n].pnl]
                  for n in kept["own"] if n in scored}  # fmt: skip
        out.append({"day": str(d), "own": kept["own"], "chosen": chosen,
                    "range": range_of(data_dir, d)})  # fmt: skip
    return out


def _arm(days: list[dict], arm: str) -> dict:
    rows = [r for d in days for n, r in d[arm].items() if n in d["chosen"]]
    trades = sum(r[0] for r in rows)
    return {"trades": trades, "won": sum(r[1] for r in rows),
            "net": round(sum(r[2] for r in rows), 2)}  # fmt: skip


def _total(d: dict, arm: str) -> float:
    return sum(r[2] for n, r in d[arm].items() if n in d["chosen"])


def summarize(days: list[dict]) -> dict:
    """Both arms over the live days, by day, by stretch, on the big days and the rest, and by
    strategy; with the by-day difference's range (`reward_risk._judged`, allowing for one)."""
    from spy0dte.reward_risk import _judged

    def stretch(part: list[dict]) -> dict | None:
        if not part:
            return None
        diffs = [_total(d, "chosen") - _total(d, "own") for d in part]
        found = _judged(diffs, 1)
        return {"days": len(part), "chosen": _arm(part, "chosen"), "own": _arm(part, "own"),
                "chosen_minus_own_a_day": found["per_day"], "low": found["low"],
                "high": found["high"], "days_chosen_better": sum(x > 0 for x in diffs)}  # fmt: skip

    ranges = sorted(d["range"] for d in days if d.get("range") is not None)
    cut = ranges[int(len(ranges) * (1 - BIG_SHARE))] if ranges else None
    big = [d for d in days if cut is not None and (d.get("range") or 0) >= cut]
    rest = [d for d in days if d not in big]
    per: dict[str, float] = {}
    for d in days:
        for n, r in d["chosen"].items():
            per[n] = per.get(n, 0.0) + r[2] - d["own"][n][2]
    return {
        "made": datetime.now(ET).isoformat(timespec="seconds"),
        "all": stretch(days),
        "before_11_09": stretch([d for d in days if d["day"] < str(REGIME)]),
        "from_11_09": stretch([d for d in days if d["day"] >= str(REGIME)]),
        "big_days": stretch(big), "other_days": stretch(rest),
        "big_cut": round(cut, 4) if cut else None,
        "by_day": [{"day": d["day"], "chosen": round(_total(d, "chosen"), 2),
                    "own": round(_total(d, "own"), 2),
                    "range": round(d["range"], 4) if d.get("range") else None} for d in days],
        "strategies_chosen_better": sum(v > 0 for v in per.values()),
        "strategies_own_better": sum(v < 0 for v in per.values()),
        "by_strategy": {n: round(v, 2) for n, v in sorted(per.items(), key=lambda kv: kv[1])},
    }  # fmt: skip


def words(s: dict) -> str:
    lines = []
    for key, label in (("all", "Every live day"), ("before_11_09", "10/28 to 11/6"),
                       ("from_11_09", "From 11/9 (reward : risk)"),
                       ("big_days", "The biggest fifth of days (hindsight)"),
                       ("other_days", "The other days")):  # fmt: skip
        x = s.get(key)
        if x:
            lines.append(
                f"{label}: {x['days']} days; chosen {x['chosen']['net']:+,.0f} "
                f"({x['chosen']['trades']} trades), own {x['own']['net']:+,.0f} "
                f"({x['own']['trades']} trades); chosen − own {x['chosen_minus_own_a_day']:+,.0f} "
                f"a day [{x['low']}, {x['high']}], chosen better on {x['days_chosen_better']} days"
            )
    lines.append(f"Strategies: chosen better for {s['strategies_chosen_better']}, own better for "
                 f"{s['strategies_own_better']}")  # fmt: skip
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Chosen exits against own exits, every live day")
    parser.add_argument("--processes", type=int, default=3)
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()

    def log(s: str) -> None:
        print(s, flush=True)

    days = gather(args.data, log, args.processes)
    s = summarize(days)
    (args.data / SUMMARY).write_text(json.dumps(s, indent=1))
    print(words(s))


if __name__ == "__main__":
    main()
