"""Which entries to skip: rules from the day so far, judged against skipping as many trades at
random (docs/SKIP-ENTRIES.md, its plan written first; 2026-11-14, at the owner's asking).

Four rules (`RULES`, fixed before any was counted): skip a strategy's entries once one of its
trades has lost today, or two have; skip any entry while SPY's range so far is under the usual
range by the same minute (the middle of the 20 full trading days before); skip an entry against
SPY's move from the open so far. Each is counted on worth_holding.py's trades (the 100 option
buyers, 2023-2024, real option prices) as traded now and with no target (`BASES`).

Judged by day against skipping as many at random (`edge`): a rule's skipped trades against the
same number of the day's trades on average. A finalist must clear the bar allowing for 136 (these
8 and worth_holding's 128), both halves up; then the full engine, then one check on 2025-01-01 to
2026-11-04 (`check`, refused once run). It only measures: no trade changes.

    uv run python -m spy0dte.skip_entries --explore
    uv run python -m spy0dte.skip_entries --check   # once
"""

from __future__ import annotations

import argparse
import json
import statistics
from datetime import date, datetime, time, timedelta
from pathlib import Path

from spy0dte import worth_holding as wh
from spy0dte.giveback import NONE
from spy0dte.models import ET

METHOD = 1  # raise when a rule, the facts or how a trade's result is read change
FOLDER = Path("research") / "skip-entries"
MINUTES_FILE = FOLDER / "minutes.json"
EXPLORE_FILE = FOLDER / "explore.json"
FULL_FILE = FOLDER / "explore-full.json"
CHECK_FILE = FOLDER / "check.json"
EXPLORE, CHECK = wh.EXPLORE, wh.CHECK

AFTER_A_LOSS, AFTER_TWO, QUIET, AGAINST = ("after a loss", "after two losses",
                                           "on a quiet day so far", "against the day")  # fmt: skip
RULES = (AFTER_A_LOSS, AFTER_TWO, QUIET, AGAINST)
BASES = wh.BASES
COMPARISONS = [(base, rule) for base in BASES for rule in RULES]
TRIED = wh.TRIED + len(COMPARISONS)  # 136
OPEN = time(9, 30)
SESSION = 390  # minutes from 9:30 to 4:00


# --- SPY's day so far, minute by minute ---


def so_far(bars: list) -> dict[str, list]:
    """At each minute i after 9:30, from the candles ended by then: the range so far and the
    move from the open (None before the first candle has ended)."""
    ranges: list[float | None] = []
    moves: list[float | None] = []
    seen = sorted(bars, key=lambda b: b.end)
    k, high, low = 0, None, None
    first = seen[0].open if seen else None
    start = datetime.combine(seen[0].start.astimezone(ET).date(), OPEN, ET) if seen else None
    last = None
    for i in range(SESSION + 1):
        while k < len(seen) and seen[k].end <= start + timedelta(minutes=i):
            b = seen[k]
            high = b.high if high is None else max(high, b.high)
            low = b.low if low is None else min(low, b.low)
            last = b.close
            k += 1
        ranges.append(None if high is None else round(high - low, 4))
        moves.append(None if last is None else round(last - first, 4))
    return {"range": ranges, "move": moves}


def build_minutes(data_dir: Path, days: list[date]) -> dict[str, dict]:
    """Each of `days`' range and move so far by the minute, with the usual range at each minute:
    the middle of the same minute's range on the 20 full trading days before."""
    from spy0dte import fresh_years, history

    every = sorted({*history.history_days(data_dir),
                    *history.history_days(data_dir / fresh_years.FOLDER)})  # fmt: skip
    every = [d for d in every if not history.early_close(d)]
    start = max(0, next(i for i, d in enumerate(every) if d >= min(days)) - wh.USUAL_DAYS - 5)
    wanted, before, out = set(days), [], {}
    for day in every[start:]:
        if day > max(days):
            break
        bars = wh._spy(data_dir, day)
        if not bars:
            continue
        found = so_far(bars)
        if day in wanted:
            past = before[-wh.USUAL_DAYS :]
            found["usual"] = [
                statistics.median(r[i] for r in past)
                if len(past) == wh.USUAL_DAYS and all(r[i] is not None for r in past) else None
                for i in range(SESSION + 1)
            ]  # fmt: skip
            out[str(day)] = found
        before.append(found["range"])
    return out


def minutes(data_dir: Path, days: list[date]) -> dict[str, dict]:
    path = data_dir / MINUTES_FILE
    try:
        kept = json.loads(path.read_text())
    except (OSError, ValueError):
        kept = {}
    missing = [d for d in days if str(d) not in kept]
    if missing:
        kept |= build_minutes(data_dir, missing)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(kept))
    return kept


# --- a rule ---


def known_at(opened: str) -> int:
    """The minute (after 9:30) whose facts an entry at `opened` ("HH:MM") may use: the candles
    ended a full minute before its own minute."""
    hour, minute = map(int, opened.split(":"))
    return max(0, hour * 60 + minute - (OPEN.hour * 60 + OPEN.minute) - 1)


def skips(rule: str, opened: str, way: int, losses_before: int, day: dict | None) -> bool:
    """Whether `rule` skips an entry at `opened` going `way`, its strategy having lost
    `losses_before` trades already today. Without SPY's facts it can't tell: not skipped."""
    if rule == AFTER_A_LOSS:
        return losses_before >= 1
    if rule == AFTER_TWO:
        return losses_before >= 2
    if day is None:
        return False
    i = min(known_at(opened), SESSION)
    if rule == QUIET:
        now, usual = day["range"][i], day["usual"][i]
        return now is not None and usual is not None and now < usual
    if rule == AGAINST:
        move = day["move"][i]
        return move is not None and move * way < 0
    raise ValueError(f"no such rule: {rule!r}")


def day_trades(kept: dict, base: str, now: dict[str, float | None]) -> list[tuple]:
    """A day's trades as (strategy, opened, way, P&L at `base`, losses its strategy had before
    it), in the order they opened."""
    index = {c: i for i, c in enumerate(wh.columns())}
    out, losses = [], {}
    for name, opened, way, made, _best in sorted(kept["trades"], key=lambda t: (t[0], t[1])):
        pnl = made[index[(wh._base_target(base, name, now), NONE)]]
        out.append((name, opened, way, pnl, losses.get(name, 0)))
        if pnl < 0:
            losses[name] = losses.get(name, 0) + 1
    return out


def edge(trades: list[tuple], skipped: list[bool]) -> tuple[float, float]:
    """A day's (edge over skipping as many at random, saving against the trades as they are)."""
    if not trades:
        return 0.0, 0.0
    average = statistics.fmean(t[3] for t in trades)
    lost = sum(t[3] for t, s in zip(trades, skipped, strict=True) if s)
    count = sum(skipped)
    return count * average - lost, -lost


# --- judged ---


def judge(days: list[dict], by_minute: dict[str, dict], now: dict, tried: int = TRIED) -> dict:
    from spy0dte.reward_risk import _judged

    moves = sorted(d["move"] for d in days if d["move"] is not None)
    big = moves[int(len(moves) * 0.8)] if moves else None
    out = []
    for base, rule in COMPARISONS:
        edges, saved, skipped_pnl, kept_pnl = [], [], [], []
        for d in days:
            trades = day_trades(d, base, now)
            facts = by_minute.get(d["day"])
            flags = [skips(rule, t[1], t[2], t[4], facts) for t in trades]
            e, s = edge(trades, flags)
            edges.append(e)
            saved.append(s)
            for t, f in zip(trades, flags, strict=True):
                (skipped_pnl if f else kept_pnl).append(t[3])
        found = _judged(edges, tried)
        half = len(edges) // 2
        halves = [statistics.fmean(p) if p else 0.0 for p in (edges[:half], edges[half:])]
        found["halves"] = [round(h, 2) for h in halves]
        found["finalist"] = bool(found["low"] is not None and found["low"] > 0
                                 and all(h > 0 for h in halves))  # fmt: skip
        found["skipped"] = len(skipped_pnl)
        found["kept"] = len(kept_pnl)
        found["skipped_average"] = round(statistics.fmean(skipped_pnl), 2) if skipped_pnl else None
        found["kept_average"] = round(statistics.fmean(kept_pnl), 2) if kept_pnl else None
        found["saved"] = round(sum(saved), 2)
        if big is not None:
            on_big = [e for e, d in zip(edges, days, strict=True) if (d["move"] or 0) >= big]
            rest = [e for e, d in zip(edges, days, strict=True) if (d["move"] or 0) < big]
            found["big_days"] = round(statistics.fmean(on_big), 2) if on_big else None
            found["other_days"] = round(statistics.fmean(rest), 2) if rest else None
        out.append({"base": base, "rule": rule, **found})
    return {"days": len(days), "first": days[0]["day"] if days else None,
            "last": days[-1]["day"] if days else None, "tried": tried,
            "comparisons": out}  # fmt: skip


def explore(data_dir: Path) -> dict:
    days = wh.kept_days(data_dir, *EXPLORE)
    if not days:
        raise SystemExit("No days of worth_holding.py's replay: run its --explore first.")
    by_minute = minutes(data_dir, [date.fromisoformat(d["day"]) for d in days])
    found = judge(days, by_minute, wh.now_targets(data_dir)) | {"method": METHOD}
    (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
    (data_dir / EXPLORE_FILE).write_text(json.dumps(found, indent=1))
    return found


def check(data_dir: Path) -> dict:
    """The finalists that passed the full engine, once, on the checking days. Refused once run.
    A finalist's full-engine run is written when there is one (docs/SKIP-ENTRIES.md)."""
    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run ({path}); it's never run again.")
    explored = json.loads((data_dir / EXPLORE_FILE).read_text())
    finalists = [f"{c['base']} | {c['rule']}" for c in explored["comparisons"] if c["finalist"]]
    if finalists:
        raise SystemExit(f"Finalists {finalists} need the full engine first (not written yet).")
    found = {"finalists": [], "passed": [], "method": METHOD}
    (data_dir / FULL_FILE).write_text(json.dumps(found, indent=1))
    path.write_text(json.dumps(found, indent=1))
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.explore:
        found = explore(args.data)
        for c in found["comparisons"]:
            print(f"{c['base']:>14} {c['rule']:22} {c['per_day']:>8} [{c['low']}, {c['high']}] "
                  f"{c['halves']} skipped {c['skipped']} avg {c['skipped_average']} kept "
                  f"{c['kept_average']} saved {c['saved']} big {c.get('big_days')} rest "
                  f"{c.get('other_days')} {'FINALIST' if c['finalist'] else ''}")  # fmt: skip
    if args.check:
        print(json.dumps(check(args.data), indent=1))


if __name__ == "__main__":
    main()
