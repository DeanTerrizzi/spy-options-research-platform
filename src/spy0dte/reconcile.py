"""Live against backtest: does the paper trader do what the backtest says it would?

Every night the scoreboard backtests each strategy on the day just recorded, from the same
quotes and bars the live paper trader traded on. The two should nearly agree: the same
engine, strategy, and simulated broker, with the same delays. When live keeps doing worse,
something the backtest doesn't capture is costing money (the live bot's own delays, a
restart, a gap in the data, or a bug), and every backtest-based grade and finding is too
rosy by that much.

Each strategy's live trades are matched one to one with its backtest trades opened within
`MATCH_WINDOW` of each other. A day is only compared when the paper trader ran the same
trading code as the backtest (its code fingerprint, noted at its start): otherwise the
differences would be code changes. Nor when its candles reached it late (`quality.
late_candles`: on 2026-10-12 and 13 they came 15 minutes late), since the live trades then
decided on old prices the backtest never saw; a day saved before that was found is marked
so. Each compared day is saved in `data/reconcile/`, so a later code change doesn't lose it.

    uv run spy0dte-reconcile
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

RECONCILE_DIR = "reconcile"
MATCH_WINDOW = timedelta(minutes=2)
DRIFT_DOLLARS = 25.0  # live this much worse in all, over at least `DRIFT_DAYS` days: flagged
DRIFT_DAYS = 3


@dataclass(frozen=True, slots=True)
class StrategyCheck:
    name: str
    live_pnl: float
    backtest_pnl: float
    live_trades: int
    backtest_trades: int
    matched: int  # trades in both
    matched_diff: float  # live minus backtest over the matched trades, in dollars
    only_live: list[str] = field(default_factory=list)  # opening times, New York
    only_backtest: list[str] = field(default_factory=list)

    @property
    def diff(self) -> float:
        return round(self.live_pnl - self.backtest_pnl, 2)


@dataclass(frozen=True, slots=True)
class DayCheck:
    day: date
    comparable: bool
    reason: str  # why not, when it isn't
    strategies: list[StrategyCheck]

    @property
    def live(self) -> float:
        return round(sum(s.live_pnl for s in self.strategies), 2)

    @property
    def backtest(self) -> float:
        return round(sum(s.backtest_pnl for s in self.strategies), 2)


def match(live: list[tuple[datetime, float]], backtest: list[tuple[datetime, float]]):
    """Pair trades (opened, pnl) opened within `MATCH_WINDOW`, nearest first. Returns the
    pairs, and the unmatched of each."""
    candidates = sorted(
        (abs(a[0] - b[0]), i, j)
        for i, a in enumerate(live)
        for j, b in enumerate(backtest)
        if abs(a[0] - b[0]) <= MATCH_WINDOW
    )
    used_live, used_back, pairs = set(), set(), []
    for _, i, j in candidates:
        if i in used_live or j in used_back:
            continue
        used_live.add(i)
        used_back.add(j)
        pairs.append((live[i], backtest[j]))
    only_live = [t for i, t in enumerate(live) if i not in used_live]
    only_back = [t for j, t in enumerate(backtest) if j not in used_back]
    return pairs, only_live, only_back


def compare_day(
    data_dir: Path, day: date, names: list[str], scores: dict, records: list
) -> DayCheck:
    """Each strategy's live paper trades on `day` against its backtest: `scores` is the
    scoreboard's day (name -> DayScore), `records` the backtest's trades (ml.TradeRecord)."""
    from spy0dte.models import ET
    from spy0dte.paper import FillLog
    from spy0dte.report import day_result

    checks = []
    for name in names:
        log = FillLog(data_dir / "paper" / name)
        if not log.path(day).exists() or name not in scores:
            continue
        result = day_result(log, day)
        live = [(t.opened, t.pnl) for t in result.trades]
        back = [(r.opened, r.pnl) for r in records if r.strategy == name and r.opened]
        pairs, only_live, only_back = match(live, back)
        clock = lambda ts: ts.astimezone(ET).strftime("%H:%M:%S")  # noqa: E731
        checks.append(
            StrategyCheck(
                name,
                round(result.net_pnl, 2),
                round(scores[name].pnl, 2),
                len(live),
                scores[name].trades,
                len(pairs),
                round(sum(a[1] - b[1] for a, b in pairs), 2),
                [clock(t[0]) for t in only_live],
                [clock(t[0]) for t in only_back],
            )  # fmt: skip
        )
    return DayCheck(day, True, "", checks)


# --- saving ---


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / RECONCILE_DIR / f"{day}.json"


def save(data_dir: Path, check: DayCheck) -> None:
    path = _path(data_dir, check.day)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "day": str(check.day), "comparable": check.comparable, "reason": check.reason,
        "strategies": [asdict(s) for s in check.strategies],
    }  # fmt: skip
    path.write_text(json.dumps(data))


def load_all(data_dir: Path) -> list[DayCheck]:
    out = []
    for path in sorted((data_dir / RECONCILE_DIR).glob("*.json")):
        d = json.loads(path.read_text())
        out.append(
            DayCheck(
                date.fromisoformat(d["day"]),
                d["comparable"],
                d["reason"],
                [StrategyCheck(**s) for s in d["strategies"]],
            )  # fmt: skip
        )
    return out


def update(data_dir: Path, days: list[date], table: dict, log=print) -> None:
    """After the nightly scoring: compare each finished day the paper trader traded, once,
    if it ran the code the backtest just used."""
    from spy0dte.ml import load_records
    from spy0dte.picker import load_trading_info
    from spy0dte.quality import late_candles
    from spy0dte.scoreboard import code_version

    version = code_version()
    for day in days:
        late = late_candles(data_dir, day)
        if _path(data_dir, day).exists():
            if late:
                _set_aside_late(data_dir, day, log)
                continue
            if not _was_late(data_dir, day):
                continue
            # Set aside as late by a check corrected since (2026-10-26: its 5-minute candles
            # were read as 4 minutes late): compared again
        if day not in table:
            continue
        info = load_trading_info(data_dir, day)
        if info is None:
            continue  # the paper trader didn't run that day (or before this was noted)
        if info.get("code") != version:
            reason = (
                "The trading code changed after the paper trader started, so the backtest "
                "ran newer code: differences could be the changes."
            )
            save(data_dir, DayCheck(day, False, reason, []))
            log(f"{day}: not compared ({reason})")
            continue
        records = load_records(data_dir, day, version) or []
        check = compare_day(data_dir, day, info["strategies"], table[day], records)
        if late:
            check = DayCheck(day, False, LATE_REASON, check.strategies)
        save(data_dir, check)
        log(f"{day}: live {check.live:+,.2f} against the backtest's {check.backtest:+,.2f}"
            + ("" if check.comparable else " (not counted: its candles came late)"))  # fmt: skip


LATE_REASON = (
    "The live bot's candles came late (the feed's live data was delayed), so its trades "
    "decided on old prices the backtest never saw: no test of either."
)


def _was_late(data_dir: Path, day: date) -> bool:
    """Whether a saved day was set aside because its candles were found late."""
    try:
        return json.loads(_path(data_dir, day).read_text()).get("reason") == LATE_REASON
    except (OSError, ValueError):
        return False


def _set_aside_late(data_dir: Path, day: date, log=print) -> None:
    """A day compared before its candles were found late is kept, but no longer counted."""
    path = _path(data_dir, day)
    saved = json.loads(path.read_text())
    if not saved.get("comparable"):
        return
    saved["comparable"], saved["reason"] = False, LATE_REASON
    path.write_text(json.dumps(saved))
    log(f"{day}: no longer counted against the backtest (its candles came late)")


# --- the summary ---


def summary(checks: list[DayCheck]) -> dict:
    """Totals over the compared days, and the strategies drifting: live worse than the
    backtest by `DRIFT_DOLLARS` in all, over at least `DRIFT_DAYS` days."""
    compared = [c for c in checks if c.comparable]
    by: dict[str, dict] = {}
    for c in compared:
        for s in c.strategies:
            empty = dict.fromkeys(
                ("days", "live", "backtest", "matched", "matched_diff", "live_trades",
                 "backtest_trades", "only_live", "only_backtest"),
                0,
            )  # fmt: skip
            row = by.setdefault(s.name, {"name": s.name, **empty})
            row["days"] += 1
            row["live"] += s.live_pnl
            row["backtest"] += s.backtest_pnl
            row["matched"] += s.matched
            row["matched_diff"] += s.matched_diff
            row["live_trades"] += s.live_trades
            row["backtest_trades"] += s.backtest_trades
            row["only_live"] += len(s.only_live)
            row["only_backtest"] += len(s.only_backtest)
    rows = []
    for row in by.values():
        row["diff"] = round(row["live"] - row["backtest"], 2)
        row["live"], row["backtest"] = round(row["live"], 2), round(row["backtest"], 2)
        row["matched_diff"] = round(row["matched_diff"], 2)
        row["drifting"] = row["days"] >= DRIFT_DAYS and row["diff"] <= -DRIFT_DOLLARS
        rows.append(row)
    rows.sort(key=lambda r: r["diff"])
    live = sum(r["live"] for r in rows)
    backtest = sum(r["backtest"] for r in rows)
    matched = sum(r["matched"] for r in rows)
    trades = sum(r["live_trades"] for r in rows) + sum(r["backtest_trades"] for r in rows)
    return {
        "days": [
            {
                "day": str(c.day),
                "comparable": c.comparable,
                "reason": c.reason,
                "live": c.live,
                "backtest": c.backtest,
            }
            for c in checks
        ],  # fmt: skip
        "compared_days": len(compared),
        "live": round(live, 2),
        "backtest": round(backtest, 2),
        "diff": round(live - backtest, 2),
        "matched": matched,
        "match_rate": round(2 * matched / trades, 3) if trades else None,
        "per_matched_trade": round(sum(r["matched_diff"] for r in rows) / matched, 2)
        if matched
        else None,
        "strategies": rows,
        "drifting": [r["name"] for r in rows if r["drifting"]],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Live paper trading against the backtest.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    checks = load_all(args.data)
    if not checks:
        print("Nothing compared yet: it's done each night for days the paper trader ran the "
              "backtest's code.")  # fmt: skip
        return
    s = summary(checks)
    for d in s["days"]:
        note = "" if d["comparable"] else f"  not compared: {d['reason']}"
        print(f"{d['day']}  live {d['live']:+10,.2f}  backtest {d['backtest']:+10,.2f}{note}")
    print(f"\nOver {s['compared_days']} compared days: live {s['live']:+,.2f}, backtest "
          f"{s['backtest']:+,.2f}, difference {s['diff']:+,.2f}.")  # fmt: skip
    if s["matched"]:
        print(f"{s['matched']} trades in both ({s['match_rate']:.0%} of all), live "
              f"{s['per_matched_trade']:+,.2f} a trade against the backtest.")  # fmt: skip
    print(f"\n{'Strategy':<32}{'Days':>5}{'Live':>11}{'Backtest':>11}{'Diff':>10}  Unmatched")
    for r in s["strategies"]:
        flag = "  DRIFTING" if r["drifting"] else ""
        unmatched = f"{r['only_live']} live, {r['only_backtest']} backtest"
        print(f"{r['name']:<32}{r['days']:>5}{r['live']:>+11,.2f}{r['backtest']:>+11,.2f}"
              f"{r['diff']:>+10,.2f}  {unmatched}{flag}")  # fmt: skip


if __name__ == "__main__":
    main()
