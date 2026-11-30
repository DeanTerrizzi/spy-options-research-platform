"""The strike ladder: which option to buy (docs/STRIKE-LADDER.md, its plan written first;
2026-11-30, the owner's "sure" to testing strikes in and out of the money).

The option buyers among the replayable strategies, each through the bot's own engine at real
option prices at its exits on `AS_OF`: as they are, and buying the option whose delta is nearest
0.30, 0.40, 0.60 or 0.70 (`TARGETS`) for the same entry. Delta is worked out as the credit
spreads work it out, from each option's own midpoint with the time left to the close
(`delta_of`). Only options within the strategy's own spread limit are looked at, and an entry with
none within `TOLERANCE` of the target is skipped (`pick`).

The picker is a research wrapper around the strategy's `_pick_option` (`with_delta`), so the
trading code isn't changed. Each delta is judged against as they are, by day, all the buyers
together, allowing for `TRIED`. It explores on `EXPLORE` and checks finalists once on `CHECK`
(refused once run; the explore then refuses too). The recorded days since cost_ideas.py began
measuring one strike in the money (`SEEN`) are described with the check, never judged. It only
measures.

    uv run python -m spy0dte.strike_ladder --explore | --check
"""

from __future__ import annotations

import argparse
import json
import statistics
import types
from concurrent.futures import ProcessPoolExecutor
from datetime import date, time
from multiprocessing import get_context
from pathlib import Path

from spy0dte.models import ET

METHOD = 1  # raise when what's replayed or kept changes
FOLDER = Path("research") / "strike-ladder"
DAYS = FOLDER / "days"
EXPLORE_FILE = FOLDER / "explore.json"
CHECK_FILE = FOLDER / "check.json"
AS_OF = date(2026, 11, 27)  # the exits each strategy trades on this day: as they trade now
TARGETS = (0.30, 0.40, 0.60, 0.70)  # the delta bought; as they are is about 0.50
TOLERANCE = 0.10  # the nearest delta must be this close to the target, or the entry is skipped
# The same question, another option for the same entry: these, the debit spreads' 3 widths,
# cost_ideas.py's 2 cheaper ways and the days-to-expiry test's 7 expirations
TRIED = len(TARGETS) + 3 + 2 + 7
EXPLORE = (date(2023, 1, 3), date(2024, 12, 31))
CHECK = (date(2025, 1, 2), date(2026, 9, 25))
SEEN = (date(2026, 9, 28), date(2026, 11, 25))  # cost_ideas' one strike in: described apart
BIG_SHARE = 0.2  # described: the biggest fifth of days by SPY's range
NOON = time(12, 0)  # described: trades opened before it, and after


def _key(target: float | None) -> str:
    return "as they are" if target is None else f"delta {target:.2f}"


# --- the picker ---


def delta_of(quote, spot: float, strike: float, years: float, right: str) -> float | None:
    """The option's delta (unsigned), from the volatility its own midpoint implies."""
    from spy0dte.options import greeks, implied_vol

    vol = implied_vol(quote.mid, spot, strike, years, right)
    if vol is None:
        return None
    return abs(greeks(spot, strike, years, vol, right).delta)


def _years(ctx) -> float:
    from spy0dte.options import SECONDS_PER_YEAR

    close_at = ctx.guard.close_at(ctx.now.astimezone(ET).date())
    return max((close_at - ctx.now).total_seconds(), 60) / SECONDS_PER_YEAR


def pick(strategy, right: str, spot: float, ctx, target: float) -> tuple[str, float, float] | None:
    """The option of `right` whose delta is nearest `target`, among those within the strategy's
    spread limit: (symbol, delta, ask). None if the nearest isn't within `TOLERANCE`."""
    years, best = _years(ctx), None
    for symbol, (r, strike) in sorted(strategy._options.items()):
        if r != right:
            continue
        q = ctx.quote(symbol)
        if not (q and q.is_tradeable and q.bid > 0 and q.ask - q.bid <= strategy.s.max_spread):
            continue
        delta = delta_of(q, spot, strike, years, right)
        if delta is not None and (best is None or abs(delta - target) < abs(best[1] - target)):
            best = (symbol, delta, q.ask)
    if best is None or abs(best[1] - target) > TOLERANCE:
        return None
    return best


def with_delta(strategy, target: float | None):
    """`strategy`, buying the option nearest `target`'s delta, or (None) the one it picks itself.
    Either way each pick is noted in `strategy._ladder`: (delta, ask), or None for an entry
    skipped for want of an option."""
    if not hasattr(strategy, "_pick_option"):
        return strategy
    own = strategy._pick_option
    strategy._ladder = []

    def chosen(self, right: str, spot: float, ctx):
        if target is None:
            symbol = own(right, spot, ctx)
            if symbol is not None:
                q = ctx.quote(symbol)
                delta = delta_of(q, spot, self._options[symbol][1], _years(ctx), right)
                self._ladder.append((delta, q.ask))
            else:
                self._ladder.append(None)
            return symbol
        found = pick(self, right, spot, ctx, target)
        self._ladder.append(found[1:] if found else None)
        return found[0] if found else None

    strategy._pick_option = types.MethodType(chosen, strategy)
    return strategy


# --- replayed ---


def buyers(data_dir: Path) -> tuple[list[str], dict]:
    """The replayable option buyers and each one's exits on `AS_OF`."""
    from spy0dte.debit_spreads import buyers as option_buyers

    names, _ = option_buyers(data_dir)
    from spy0dte import exits

    found = exits.in_force(data_dir, AS_OF)
    return names, {n: found.get(n) for n in names}


def _row(trades: list) -> list:
    """[trades, total, trades won, total won, total lost, total opened before noon, after]."""
    pnls = [round(t.pnl, 2) for t in trades]
    morning = [round(t.pnl, 2) for t in trades if t.opened.astimezone(ET).time() < NOON]
    won = [p for p in pnls if p > 0]
    return [len(pnls), round(sum(pnls), 2), len(won), round(sum(won), 2),
            round(sum(p for p in pnls if p <= 0), 2), round(sum(morning), 2),
            round(sum(pnls) - sum(morning), 2)]  # fmt: skip


def record_day(data_dir: Path, day: date, names: list[str], chosen: dict,
               targets: tuple = (None, *TARGETS)) -> dict | None:  # fmt: skip
    """Each strategy on `day` at each target: `_row`'s numbers after fees, and the picks made
    ([picked, their deltas summed, their asks summed, skipped]). None if it can't be replayed."""
    from spy0dte import exits, history
    from spy0dte.backtest import FreshEachDay, run_many
    from spy0dte.real_prices import _context, day_events

    built = day_events(data_dir, day)
    if built is None:
        return None
    events, have_vix, source = built
    ran = [n for n in names if have_vix or not history.reads_vix(n)]
    context = _context(data_dir, day)
    runs, picks = {}, {}
    for target in targets:

        def make(name: str, target=target):
            base = exits.maker(name, chosen.get(name))
            return lambda: with_delta(base(), target)

        wrapped = [FreshEachDay(make(n)) for n in ran]
        results = run_many(events, wrapped, **context)
        runs[_key(target)] = [_row(r.trades) for r in results]
        noted = [p for w in wrapped for p in getattr(w.inner, "_ladder", [])]
        made = [p for p in noted if p is not None and p[0] is not None]
        picks[_key(target)] = [len(made), round(sum(p[0] for p in made), 4),
                               round(sum(p[1] for p in made), 2), noted.count(None)]  # fmt: skip
    spy = history.spy_minutes(data_dir, day)[1]
    return {"day": str(day), "source": source, "vix": have_vix, "asked": list(names),
            "names": ran, "range": history.day_range(spy), "runs": runs,
            "picks": picks}  # fmt: skip


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-l{METHOD}"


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


def _run(data_dir: Path, day: date, names: list[str], chosen: dict, targets: tuple):
    try:
        return day, record_day(data_dir, day, names, chosen, targets)
    except Exception as e:  # one bad day mustn't stop the rest
        return day, {"error": f"{type(e).__name__}: {e}"}


def replay(data_dir: Path, span: tuple[date, date], log=print, processes: int = 6,
           targets: tuple = (None, *TARGETS)) -> list[dict]:  # fmt: skip
    """Replays every day of `span` not kept for this code; returns all of them, kept."""
    from spy0dte.real_prices import days_to_replay

    names, chosen = buyers(data_dir)
    current = version()
    days = days_to_replay(data_dir, *span)
    todo = [d for d in days if _load(_path(data_dir, d), current, names) is None]
    if todo:
        log(
            f"Replaying {len(names)} option buyers at {len(targets)} strikes on {len(todo)} days..."
        )
        (data_dir / DAYS).mkdir(parents=True, exist_ok=True)
        n = len(todo)
        args = ([data_dir] * n, todo, [names] * n, [chosen] * n, [targets] * n)
        with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
            for k, (day, found) in enumerate(pool.map(_run, *args), 1):
                if found is not None and "error" in found:
                    log(f"  {day}: {found['error']}")
                elif found is not None:
                    _path(data_dir, day).write_text(json.dumps(found | {"version": current}))
                if k % 25 == 0 or k == n:
                    log(f"  {k} of {n} days")
    out = []
    for day in days:
        if (kept := _load(_path(data_dir, day), current, names)) is not None:
            out.append(kept)
    return out


# --- judged ---


def _total(d: dict, key: str) -> float:
    return sum(r[1] for r in d["runs"][key])


def _described(days: list[dict], key: str) -> dict:
    rows = [r for d in days for r in d["runs"][key]]
    trades, won = sum(r[0] for r in rows), sum(r[2] for r in rows)
    lost = trades - won
    made = [d["picks"][key] for d in days if key in d.get("picks", {})]
    picked, skipped = sum(p[0] for p in made), sum(p[3] for p in made)
    return {
        "trades": trades, "net": round(sum(r[1] for r in rows), 2),
        "per_trade": round(sum(r[1] for r in rows) / trades, 2) if trades else None,
        "won": round(won / trades, 3) if trades else None,
        "average_win": round(sum(r[3] for r in rows) / won, 2) if won else None,
        "average_loss": round(sum(r[4] for r in rows) / lost, 2) if lost else None,
        "morning": round(sum(r[5] for r in rows), 2),
        "afternoon": round(sum(r[6] for r in rows), 2),
        "average_delta": round(sum(p[1] for p in made) / picked, 3) if picked else None,
        "average_premium": round(sum(p[2] for p in made) / picked, 2) if picked else None,
        "picks": picked, "skipped_for_no_option": skipped,
    }  # fmt: skip


def judge(days: list[dict], targets: tuple = TARGETS) -> dict:
    """Each delta against as they are, by day, all the buyers together; each strategy, the big
    days, the morning and afternoon, and the trades and picks described."""
    from spy0dte.reward_risk import _judged

    base = _key(None)
    ranges = sorted(d["range"] for d in days if d.get("range") is not None)
    big = ranges[int(len(ranges) * (1 - BIG_SHARE))] if ranges else None
    out = {"days": len(days), "first": days[0]["day"] if days else None,
           "last": days[-1]["day"] if days else None, "tried": TRIED,
           "as_they_are": _described(days, base), "targets": []}  # fmt: skip
    for target in targets:
        key = _key(target)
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
            "target": target, "halves": [round(h, 2) for h in halves],
            "finalist": bool(found["low"] is not None and found["low"] > 0
                             and all(h > 0 for h in halves)),
            "big_days": round(statistics.fmean(on_big), 2) if on_big else None,
            "other_days": round(statistics.fmean(rest), 2) if rest else None,
            "described": _described(days, key),
            "strategies_better": sum(v > 0 for v in per_strategy.values()),
            "strategies_worse": sum(v < 0 for v in per_strategy.values()),
            "strategies": {n: round(v, 2) for n, v in sorted(per_strategy.items())},
        }  # fmt: skip
        out["targets"].append(found)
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
    """The explore's finalists, once, on `CHECK` at the same bar and sign; and on `SEEN`,
    described. With no finalist nothing is replayed: those days stay unspent."""
    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run already ({path}): it's never run again.")
    explored = json.loads((data_dir / EXPLORE_FILE).read_text())
    finalists = tuple(t["target"] for t in explored["targets"] if t["finalist"])
    result: dict = {"finalists": list(finalists), "passed": [], "version": version(),
                    "explored": explored.get("version")}  # fmt: skip
    if finalists:
        days = replay(data_dir, CHECK, log, processes, (None, *finalists))
        judged = judge(days, finalists)
        for t in judged["targets"]:
            was = next(x for x in explored["targets"] if x["target"] == t["target"])
            same = (t["per_day"] or 0) * (was["per_day"] or 0) > 0
            t["passed"] = bool(t["finalist"] and same)
            if t["passed"]:
                result["passed"].append(t["target"])
        result |= judged
        seen = replay(data_dir, SEEN, log, processes, (None, *finalists))
        result["seen_described"] = judge(seen, finalists) if seen else None
    path.write_text(json.dumps(result, indent=1))
    return result


def words(result: dict) -> str:
    if "days" not in result:
        return "No delta was a finalist, so the check ran with none: these days stay unspent."
    a = result.get("as_they_are") or {}
    lines = [f"{result.get('days')} days ({result.get('first')} to {result.get('last')}), "
             f"allowing for {result.get('tried')}. As they are: {a}"]  # fmt: skip
    for t in result.get("targets", []):
        mark = "  FINALIST" if t["finalist"] else ""
        if "passed" in t:
            mark = "  PASSED" if t["passed"] else "  failed"
        lines.append(
            f"  delta {t['target']:.2f}: {t['per_day']:+.2f} a day against as they are "
            f"[{t['low']}, {t['high']}] halves {t['halves']}; big {t['big_days']} rest "
            f"{t['other_days']}; strategies better {t['strategies_better']} worse "
            f"{t['strategies_worse']}{mark}\n      {t['described']}"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="The strike ladder: which option to buy")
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
