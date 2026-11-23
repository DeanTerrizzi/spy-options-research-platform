"""Moving the stop to break-even, for the strategies whose stop stays put (docs/BREAKEVEN.md, its
plan written first; 2026-11-13, at the owner's asking).

Seven rules (`RULES`, fixed before any was tried): the stop to SPY's entry price once SPY has gone
½, 1 or 2 risks the trade's way; out at the option's own break-even (what was paid plus the fees
in and out) once its bid has been 25%, 50% or 100% over what was paid; and a stop that trails 1R
behind SPY's best and stops at the entry. Each is added to each reward : risk exit trading now and
set against the same exit without it, by day, at real option prices.

It reuses giveback.py's machinery: each day replayed once with no target through the bot's engine
with a recorder, then each target and rule following the same trades minute by minute (`follow`),
at the minute's bid less fees; a finalist must pass the full engine trading the rule itself
(`with_rule`), re-entries and all, on the same exploring days against the same bar (`TRIED`: these
33 and giveback's 31, the same question of the same days), before its one check.

Days, as giveback's: 2023-2024 to explore, 2025-01-01 to 2026-11-04 to check once (`check`,
refused once run), 2020-2022 not used. It only measures: no trade changes.

    uv run python -m spy0dte.breakeven --explore [--processes N]
    uv run python -m spy0dte.breakeven --explore-full   # the finalists, with the full engine
    uv run python -m spy0dte.breakeven --check          # once

A second round (`SOONER`, the owner's follow-up the same morning): the stop to the entry once SPY
has gone a quarter or a tenth of a risk, with its own files and a bar raised to 74. `--sooner` with
any of the above runs that round.
"""

from __future__ import annotations

import argparse
import json
import statistics
import types
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date
from multiprocessing import get_context
from pathlib import Path

from spy0dte import giveback
from spy0dte.giveback import MULTIPLIER, NONE, TARGETS, _key, label
from spy0dte.models import Side

METHOD = 1  # raise when what's recorded or how a rule is followed changes
FOLDER = Path("research") / "breakeven"
DAYS = FOLDER / "days"
EXPLORE_FILE = FOLDER / "explore.json"
FULL_FILE = FOLDER / "explore-full.json"
CHECK_FILE = FOLDER / "check.json"
EXPLORE = giveback.EXPLORE
CHECK = giveback.CHECK

FIRST_SPY = {"break-even at half R": 0.5, "break-even at 1R": 1.0, "break-even at 2R": 2.0}
SOONER_AT = {"break-even at a quarter R": 0.25, "break-even at a tenth R": 0.1}  # the 2nd round
SPY_AT = FIRST_SPY | SOONER_AT
OPTION_UP = {"option break-even after +25%": 0.25, "option break-even after +50%": 0.50,
             "option break-even after +100%": 1.00}  # fmt: skip
TRAIL_TO_EVEN = "trailing 1R up to break-even"
RULES = (*FIRST_SPY, *OPTION_UP, TRAIL_TO_EVEN)
FROM_1R = {"break-even at 1R", "break-even at 2R"}  # nothing to change on a 1:1 trade


@dataclass(frozen=True)
class Round:
    """A set of rules fixed before it ran, with its own files and its bar: `tried`, every
    comparison asked of the exploring days so far, its own included."""

    rules: tuple[str, ...]
    folder: Path
    before: int  # the comparisons asked of the same days before this round

    def pairs(self) -> list[tuple[float | None, str]]:
        """Every (target, rule) judged: one that starts at 1R or later isn't, on a 1:1 trade."""
        return [(t, r) for t in TARGETS for r in self.rules if not (t == 1.0 and r in FROM_1R)]

    def columns(self) -> list[tuple[float | None, str]]:
        return [(t, r) for t in TARGETS for r in (NONE, *self.rules)]

    @property
    def tried(self) -> int:
        return self.before + len(self.pairs())


FIRST = Round(RULES, FOLDER, giveback.TRIED)  # 64: giveback's 31 asked the same of the same days
SOONER = Round(tuple(SOONER_AT), FOLDER / "sooner", FIRST.tried)  # 74


def pairs() -> list[tuple[float | None, str]]:
    return FIRST.pairs()


def columns() -> list[tuple[float | None, str]]:
    return FIRST.columns()


TRIED_HERE = len(pairs())  # 33
TRIED = FIRST.tried  # 64


# --- a rule's stop, and following a trade ---


def spy_stop(rule: str, best: float, entry: float, risk: float, way: int) -> float | None:
    """Where a SPY rule puts the stop, SPY's best since entry being `best`; None if not yet."""
    if rule in SPY_AT:
        return entry if (best - entry) * way >= SPY_AT[rule] * risk - 1e-9 else None
    if rule == TRAIL_TO_EVEN:
        trailed = best - way * risk
        return entry if (trailed - entry) * way > 0 else trailed
    return None


def even_price(paid: float, qty: int, fees) -> float:
    """The bid a share at which selling makes nothing: what was paid plus the fees in and out."""
    return paid + (fees(Side.BUY, qty, paid) + fees(Side.SELL, qty, paid)) / (MULTIPLIER * qty)


def follow(trade: dict, target: float | None, rule: str, fees) -> float:
    """The trade's P&L after fees with `target` and `rule` (NONE for neither), from its minutes
    (giveback.follow's rows). It goes out at the first minute either says so, before its own
    exit, at that minute's bid; else it's the engine's own result."""
    way, risk, entry, paid = trade["way"], trade["risk"], trade["entry"], trade["paid"]
    aim = None if target is None else entry + way * target * risk
    even = even_price(paid, trade["qty"], fees)
    stop = peak = None
    for at, spot, _own_stop, best, value in trade["rows"]:
        if at >= trade["own_at"]:
            break
        stop = giveback._tighter(stop, spy_stop(rule, best, entry, risk, way), way)
        out = aim is not None and (spot - aim) * way >= 0
        out = out or (stop is not None and (spot - stop) * way <= 0)
        if not out and rule in OPTION_UP and value is not None:
            peak = value if peak is None else max(peak, value)
            out = peak >= paid * (1 + OPTION_UP[rule]) and value <= even
        if out and value is not None and value > 0:
            return giveback._sold(trade, value, fees)
    return trade["pnl"]


def with_rule(strategy, rule: str):
    """`strategy` trading `rule` itself, for the full engine. The research's own: the trading
    code has no such settings."""
    if rule in SPY_AT or rule == TRAIL_TO_EVEN:
        trail = strategy._trail

        def moved(self, pos) -> None:
            trail(pos)
            if pos.risk <= 0:
                return
            entry = pos.first_stop + pos.direction * pos.risk
            new = spy_stop(rule, pos.best, entry, pos.risk, pos.direction)
            if new is not None and (new - pos.stop) * pos.direction > 0:
                pos.stop, pos.trailing = new, True

        strategy._trail = types.MethodType(moved, strategy)
    elif rule in OPTION_UP:
        from spy0dte.backtest import FEE_MODELS

        premium = strategy._check_premium_exit
        fees = FEE_MODELS["tastytrade"].order_fees
        peaks: dict[int, float] = {}

        def even(self, quote, ctx) -> None:
            premium(quote, ctx)
            pos = self._pos
            if pos is None or pos.exit_id is not None or pos.paid <= 0 or pos.legs:
                return
            if self._closed(pos, ctx):
                return
            value = quote.bid
            peak = peaks[id(pos)] = max(peaks.get(id(pos), value), value)
            qty = abs(ctx.position(pos.symbol)) or 1
            if peak >= pos.paid * (1 + OPTION_UP[rule]) and value <= even_price(pos.paid, qty,
                                                                                 fees):  # fmt: skip
                pos.exit_reason = "back to break-even"
                pos.exit_id = self._close(pos, ctx)

        strategy._check_premium_exit = types.MethodType(even, strategy)
    elif rule != NONE:
        raise ValueError(f"no wrapper for {rule!r}")
    return strategy


# --- the strategies and a day ---


def buyers() -> list[str]:
    """giveback's option buyers whose stop stays where it started."""
    from spy0dte import exits
    from spy0dte.strategies import STRATEGIES

    return [n for n in giveback.buyers() if not exits.own_stops(STRATEGIES[n]())]


def maker(name: str, target: float | None, rule: str = NONE):
    from spy0dte import exits

    make = exits.maker(name, {"target": target, "trail": 0.0, "hold": None})
    return lambda: with_rule(make(), rule)


def record_day(data_dir: Path, day: date, names: list[str], book_dir: Path | None = None,
               cols: list | None = None):  # fmt: skip
    return giveback.record_day(data_dir, day, names, book_dir, how=follow, cols=cols or columns())


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-b{METHOD}"


def _run(data_dir: Path, day: date, names: list[str], cols: list):
    try:
        return day, record_day(data_dir, day, names, cols=cols)
    except Exception as e:  # one bad day mustn't stop the rest
        return day, {"error": f"{type(e).__name__}: {e}"}


def record(data_dir: Path, days: list[date], log=print, processes: int = 6, rnd: Round = FIRST
           ) -> int:  # fmt: skip
    folder = data_dir / rnd.folder / "days"
    folder.mkdir(parents=True, exist_ok=True)
    current = version()
    todo = [d for d in days if _load(folder / f"{d}.json", current) is None]
    if not todo:
        return 0
    names = buyers()
    log(f"Recording {len(names)} strategies' trades on {len(todo)} days...")
    done = 0
    args = ([data_dir] * len(todo), todo, [names] * len(todo), [rnd.columns()] * len(todo))
    with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
        for n, (day, found) in enumerate(pool.map(_run, *args, chunksize=2), 1):
            if found is None:
                continue
            if "error" in found:
                log(f"  {day}: {found['error']}")
                continue
            found["version"] = current
            (folder / f"{day}.json").write_text(json.dumps(found))
            done += 1
            if n % 25 == 0 or n == len(todo):
                log(f"  {n} of {len(todo)} days")
    return done


def _load(path: Path, current: str) -> dict | None:
    try:
        kept = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return kept if kept.get("version") == current else None


def kept_days(data_dir: Path, first: date, last: date, rnd: Round = FIRST) -> list[dict]:
    current = version()
    out = []
    for path in sorted((data_dir / rnd.folder / "days").glob("*.json")):
        day = date.fromisoformat(path.stem)
        if first <= day <= last and (kept := _load(path, current)) is not None:
            out.append(kept)
    return out


# --- judged ---


def judge(days: list[dict], rnd: Round = FIRST) -> dict:
    """Each (target, rule) against the same target as it is, by day, all strategies together;
    and, described, the trades each rule took out sooner."""
    from spy0dte.reward_risk import _judged

    index = {c: i for i, c in enumerate(rnd.columns())}
    tried = rnd.tried
    moves = sorted(d["move"] for d in days if d["move"] is not None)
    big = moves[int(len(moves) * 0.8)] if moves else None
    trades = sum(len(d["trades"]) for d in days)
    out = []
    for target, rule in rnd.pairs():
        base, with_it = index[(target, NONE)], index[(target, rule)]
        diffs = [sum(t[3][with_it] - t[3][base] for t in d["trades"]) for d in days]
        found = _judged(diffs, tried)
        half = len(diffs) // 2
        halves = [statistics.fmean(p) if p else 0.0 for p in (diffs[:half], diffs[half:])]
        found["halves"] = [round(h, 2) for h in halves]
        found["finalist"] = bool(found["low"] is not None and found["low"] > 0
                                 and all(h > 0 for h in halves))  # fmt: skip
        as_is = sum(t[3][base] for d in days for t in d["trades"])
        found["per_trade_as_is"] = round(as_is / trades, 2) if trades else None
        found["per_trade"] = round((as_is + sum(diffs)) / trades, 2) if trades else None
        changed = [(t[3][with_it], t[3][base]) for d in days for t in d["trades"]
                   if abs(t[3][with_it] - t[3][base]) > 0.005]  # fmt: skip
        found["changed"] = len(changed)
        found["changed_with"] = (
            round(statistics.fmean(c[0] for c in changed), 2) if changed else None
        )
        found["changed_as_is"] = (
            round(statistics.fmean(c[1] for c in changed), 2) if changed else None
        )
        if big is not None:
            on_big = [v for v, d in zip(diffs, days, strict=True) if (d["move"] or 0) >= big]
            rest = [v for v, d in zip(diffs, days, strict=True) if (d["move"] or 0) < big]
            found["big_days"] = round(statistics.fmean(on_big), 2) if on_big else None
            found["other_days"] = round(statistics.fmean(rest), 2) if rest else None
        out.append({"target": label(target), "rule": rule, **found})
    return {"days": len(days), "trades": trades, "strategies": len(buyers()),
            "first": days[0]["day"] if days else None, "last": days[-1]["day"] if days else None,
            "tried": tried, "comparisons": out}  # fmt: skip


def explore(data_dir: Path, log=print, processes: int = 6, rnd: Round = FIRST) -> dict:
    from spy0dte.real_prices import days_to_replay

    (data_dir / rnd.folder).mkdir(parents=True, exist_ok=True)
    record(data_dir, days_to_replay(data_dir, *EXPLORE), log, processes, rnd)
    found = judge(kept_days(data_dir, *EXPLORE, rnd), rnd) | {"method": METHOD}
    (data_dir / rnd.folder / EXPLORE_FILE.name).write_text(json.dumps(found, indent=1))
    return found


def _finalists(data_dir: Path, rnd: Round = FIRST) -> list[tuple]:
    explored = json.loads((data_dir / rnd.folder / EXPLORE_FILE.name).read_text())
    targets = {label(t): t for t in TARGETS}
    return [(targets[c["target"]], c["rule"]) for c in explored["comparisons"] if c["finalist"]]


def _engine(data_dir: Path, span: tuple[date, date], wanted: list[tuple], log, processes):
    from spy0dte.real_prices import days_to_replay

    base = sorted({(t, NONE) for t, _ in wanted}, key=str)
    return giveback._engine_days(data_dir, days_to_replay(data_dir, *span), wanted + base, log,
                                 processes, buyers(), maker)  # fmt: skip


def explore_full(data_dir: Path, log=print, processes: int = 6, rnd: Round = FIRST) -> dict:
    """The shortcut's finalists through the full engine, re-entries and all, on the exploring
    days, against the bar they were picked by (the round's `tried`)."""
    wanted = _finalists(data_dir, rnd)
    found = {"finalists": [_key(*w) for w in wanted], "method": METHOD, "passed": []}
    if wanted:
        days = _engine(data_dir, EXPLORE, wanted, log, processes)
        found |= giveback._check_judged(days, wanted, rnd.tried) | {"days_kept": days}
    (data_dir / rnd.folder / FULL_FILE.name).write_text(json.dumps(found, indent=1))
    return found


def check(data_dir: Path, log=print, processes: int = 6, rnd: Round = FIRST) -> dict:
    """The finalists that passed the full engine, once, on the checking days with the full
    engine (docs/BREAKEVEN.md). Refused once run: a check is never redone."""
    path = data_dir / rnd.folder / CHECK_FILE.name
    full = data_dir / rnd.folder / FULL_FILE.name
    if path.exists():
        raise SystemExit(f"The check has run ({path}); it's never run again.")
    if not full.exists():
        raise SystemExit(
            "The finalists haven't been through the full engine: --explore-full first."
        )
    passed = set(json.loads(full.read_text())["passed"])
    wanted = [w for w in _finalists(data_dir, rnd) if _key(*w) in passed]
    found = {"finalists": [_key(*w) for w in wanted], "method": METHOD, "passed": []}
    if wanted:
        found |= giveback._check_judged(_engine(data_dir, CHECK, wanted, log, processes), wanted)
    path.write_text(json.dumps(found, indent=1))
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--explore-full", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--sooner", action="store_true", help="the second round's rules")
    parser.add_argument("--processes", type=int, default=6)
    args = parser.parse_args()
    rnd = SOONER if args.sooner else FIRST
    if args.explore:
        found = explore(args.data, processes=args.processes, rnd=rnd)
        for c in found["comparisons"]:
            print(
                f"{c['target']:>10} {c['rule']:32} {c['per_day']:>9} [{c['low']}, {c['high']}]"
                f" {c['verdict']:8} {'FINALIST' if c['finalist'] else ''}"
            )
    if args.explore_full:
        found = explore_full(args.data, processes=args.processes, rnd=rnd)
        print(json.dumps({k: v for k, v in found.items() if k != "days_kept"}, indent=1))
    if args.check:
        print(json.dumps(check(args.data, processes=args.processes, rnd=rnd), indent=1))


if __name__ == "__main__":
    main()
