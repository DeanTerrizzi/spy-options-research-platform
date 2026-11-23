"""Worth holding all day? At a set time, each open trade kept only if the day looks big, at real
option prices (docs/WORTH-HOLDING.md, its plan written first; 2026-11-14, at the owner's asking).

Fifteen rules (`RULES`, fixed before any day was replayed): at 11:00 AM, 12:30 PM or 2:00 PM,
every trade still open is looked at once and either kept to its own exit or sold at that
minute's bid. Five ways to decide: sell everything; keep it if the day is busy (SPY's range so
far at least the middle of the same range on the 20 trading days before); if the trade is ahead
(SPY half a risk its way); if the day is going its way (SPY's move from the open the trade's way
and at least half the range so far); or if busy and ahead. Each is set against two exits, as
traded now and no target (`BASES`), all strategies together, by day.

How: giveback.py's replay. Each day is traded once through the bot's engine with no target and
noted minute by minute; each exit and rule then follows the same trades (`follow`). A finalist
must also pass the full engine trading the rule itself (`with_rule`), re-entries and all, on the
same exploring days against the same bar (`TRIED`: these 30 and the 98 asked about exits of the
same days before), before its one check.

Days, as giveback's: 2023-2024 to explore, 2025-01-01 to 2026-11-04 to check once (`check`,
refused once run). Those checking days were looked at by the report card, so a rule that passes
is judged again forward before anything trades it. It only measures: no trade changes.

    uv run python -m spy0dte.worth_holding --explore [--processes N]
    uv run python -m spy0dte.worth_holding --explore-full   # the finalists, with the full engine
    uv run python -m spy0dte.worth_holding --check          # once
"""

from __future__ import annotations

import argparse
import functools
import json
import statistics
import types
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, time
from multiprocessing import get_context
from pathlib import Path

from spy0dte import giveback
from spy0dte.giveback import NONE, TARGETS
from spy0dte.models import ET

METHOD = 1  # raise when what's recorded or how a rule is followed changes
FOLDER = Path("research") / "worth-holding"
DAYS = FOLDER / "days"
FACTS_FILE = FOLDER / "facts.json"
EXPLORE_FILE = FOLDER / "explore.json"
FULL_FILE = FOLDER / "explore-full.json"
CHECK_FILE = FOLDER / "check.json"
EXPLORE = giveback.EXPLORE
CHECK = giveback.CHECK
AS_OF = date(2026, 11, 13)  # "as traded now": each strategy's exit in force this day

TIMES = {"11:00": time(11, 0), "12:30": time(12, 30), "2:00": time(14, 0)}
WAYS = ("sell everything", "keep if busy", "keep if ahead", "keep if going its way",
        "keep if busy and ahead")  # fmt: skip
RULES = tuple(f"{way} at {when}" for when in TIMES for way in WAYS)
USUAL_DAYS = 20  # the days before whose range by the same time is the usual one
AHEAD = 0.5  # in the trade's risks
ITS_WAY = 0.5  # the move from the open, as a share of the range so far
NOW, NO_TARGET = "as traded now", "no target"
BASES = (NOW, NO_TARGET)
COMPARISONS = [(base, rule) for base in BASES for rule in RULES]
TRIED_HERE = len(COMPARISONS)  # 30
TRIED = 98 + TRIED_HERE  # 128: giveback's 31, break-even's 43 and exit choices' 24 before


def parse(rule: str) -> tuple[str, time]:
    way, when = rule.rsplit(" at ", 1)
    return way, TIMES[when]


def columns() -> list[tuple[float | None, str]]:
    return [(t, r) for t in TARGETS for r in (NONE, *RULES)]


# --- what's known at each time ---


def _spy(data_dir: Path, day: date):
    """SPY's minutes on `day`, from the main folder or, before it, the fresh years'."""
    from spy0dte import fresh_years, history

    _, bars = history.spy_minutes(data_dir, day)
    if not history.usable(bars):
        _, bars = history.spy_minutes(data_dir / fresh_years.FOLDER, day)
    return history.session(bars) if history.usable(bars) else []


def so_far(bars: list, when: time) -> dict | None:
    """The day up to `when` from its candles ending by then: the open, high, low and last."""
    seen = [b for b in bars if b.end.astimezone(ET).time() <= when]
    if not seen:
        return None
    return {"open": seen[0].open, "high": max(b.high for b in seen),
            "low": min(b.low for b in seen), "last": seen[-1].close}  # fmt: skip


def build_facts(data_dir: Path, days: list[date]) -> dict[str, dict]:
    """Each of `days`' facts at each time, with the usual range by then: the middle of the same
    range on the `USUAL_DAYS` full trading days before."""
    from spy0dte import fresh_years, history

    every = sorted({*history.history_days(data_dir),
                    *history.history_days(data_dir / fresh_years.FOLDER)})  # fmt: skip
    first = min(days)
    every = [d for d in every if not history.early_close(d)]
    start = max(0, next(i for i, d in enumerate(every) if d >= first) - USUAL_DAYS - 5)
    wanted = set(days)
    ranges: list[tuple[date, dict]] = []
    out = {}
    for day in every[start:]:
        if day > max(days):
            break
        bars = _spy(data_dir, day)
        if not bars:
            continue
        facts = {name: so_far(bars, when) for name, when in TIMES.items()}
        if day in wanted:
            before = ranges[-USUAL_DAYS:]
            for name in TIMES:
                past = [r[name] for _, r in before if r.get(name) is not None]
                if facts[name] is not None:
                    facts[name]["usual"] = (statistics.median(past) if len(past) == USUAL_DAYS
                                            else None)  # fmt: skip
            out[str(day)] = facts
        ranges.append((day, {n: (f["high"] - f["low"]) if f else None for n, f in facts.items()}))
    return out


def keeps(way: str, facts: dict | None, spot: float, entry: float, risk: float, side: int) -> bool:
    """Whether `way` keeps a trade open at its time. Without the day's facts it can't tell, so
    the trade is kept, as it is."""
    if way == "sell everything":
        return False
    if facts is None:
        return True
    so_far_range = facts["high"] - facts["low"]
    usual = facts.get("usual")
    busy = usual is None or so_far_range >= usual
    ahead = risk > 0 and (spot - entry) * side >= AHEAD * risk - 1e-9
    if way == "keep if busy":
        return busy
    if way == "keep if ahead":
        return ahead
    if way == "keep if going its way":
        move = facts["last"] - facts["open"]
        return move * side > 0 and abs(move) >= ITS_WAY * so_far_range - 1e-9
    if way == "keep if busy and ahead":
        return busy and ahead
    raise ValueError(f"no such way: {way!r}")


# --- following a trade ---


def _at(day: datetime, when: time) -> datetime:
    return datetime.combine(day.astimezone(ET).date(), when, ET)


def follow(trade: dict, target: float | None, rule: str, fees, day_facts: dict) -> float:
    """The trade's P&L after fees with `target` and `rule` (NONE for none), from its minutes
    (giveback.follow's rows). A trade open at the rule's time is decided once, at the first
    minute at or after it; one it sells goes out at that minute's bid."""
    if rule == NONE:
        return giveback.follow(trade, target, NONE, fees)
    way, when = parse(rule)
    side, risk, entry = trade["way"], trade["risk"], trade["entry"]
    aim = None if target is None else entry + side * target * risk
    decided = None if trade["opened"] < _at(trade["opened"], when) else True
    facts = day_facts.get(_name_of(when))
    for at, spot, _own_stop, _best, value in trade["rows"]:
        if at >= trade["own_at"]:
            break
        if decided is None and datetime.fromtimestamp(at, ET).time() >= when:
            decided = keeps(way, facts, spot, entry, risk, side)
        out = (aim is not None and (spot - aim) * side >= 0) or decided is False
        if out and value is not None and value > 0:
            return giveback._sold(trade, value, fees)
    return trade["pnl"]


def _name_of(when: time) -> str:
    return next(name for name, t in TIMES.items() if t == when)


def with_rule(strategy, rule: str, facts_by_day: dict[str, dict]):
    """`strategy` trading `rule` itself, for the full engine. The research's own: the trading
    code has no such settings. It decides on the first candle ending at or after the time, as
    the shortcut's minute is valued."""
    if rule == NONE:
        return strategy
    from spy0dte.strategy import UNDERLYING

    way, when = parse(rule)
    on_bar = strategy.on_bar
    decided: set[int] = set()

    def bar(self, b, ctx) -> None:
        pos = self._pos
        if (b.symbol == UNDERLYING and pos is not None and id(pos) not in decided
                and b.end.astimezone(ET).time() >= when):  # fmt: skip
            decided.add(id(pos))
            if (pos.exit_id is None and not self._closed(pos, ctx) and self._spot is not None
                    and pos.opened < _at(b.end, when)):  # fmt: skip
                day = str(b.end.astimezone(ET).date())
                facts = facts_by_day.get(day, {}).get(_name_of(when))
                entry = pos.first_stop + pos.direction * pos.risk
                if not keeps(way, facts, self._spot, entry, pos.risk, pos.direction):
                    pos.exit_reason = rule
                    pos.exit_id = self._close(pos, ctx)
        on_bar(b, ctx)

    strategy.on_bar = types.MethodType(bar, strategy)
    return strategy


# --- the strategies and a day ---


def buyers() -> list[str]:
    return giveback.buyers()


def now_targets(data_dir: Path) -> dict[str, float | None]:
    """Each strategy's target as it trades now (`AS_OF`): its walk-chosen ratio, else 2:1."""
    from spy0dte import exits

    found = exits.in_force(data_dir, AS_OF)
    return {n: (found.get(n) or exits.RR_FALLBACK).get("target") for n in buyers()}


def record_day(data_dir: Path, day: date, names: list[str], day_facts: dict):
    def how(trade, target, rule, fees):
        return follow(trade, target, rule, fees, day_facts)

    return giveback.record_day(data_dir, day, names, how=how, cols=columns())


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-w{METHOD}"


def _run(data_dir: Path, day: date, names: list[str], day_facts: dict):
    try:
        return day, record_day(data_dir, day, names, day_facts)
    except Exception as e:  # one bad day mustn't stop the rest
        return day, {"error": f"{type(e).__name__}: {e}"}


def facts(data_dir: Path, days: list[date]) -> dict[str, dict]:
    """The facts for `days`, kept in `FACTS_FILE` with any already worked out."""
    path = data_dir / FACTS_FILE
    try:
        kept = json.loads(path.read_text())
    except (OSError, ValueError):
        kept = {}
    missing = [d for d in days if str(d) not in kept]
    if missing:
        kept |= build_facts(data_dir, missing)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(kept))
    return kept


def record(data_dir: Path, days: list[date], log=print, processes: int = 6) -> int:
    folder = data_dir / DAYS
    folder.mkdir(parents=True, exist_ok=True)
    current = version()
    todo = [d for d in days if _load(folder / f"{d}.json", current) is None]
    if not todo:
        return 0
    known = facts(data_dir, todo)
    names = buyers()
    log(f"Recording {len(names)} strategies' trades on {len(todo)} days...")
    done = 0
    args = ([data_dir] * len(todo), todo, [names] * len(todo),
            [known.get(str(d), {}) for d in todo])  # fmt: skip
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


def kept_days(data_dir: Path, first: date, last: date) -> list[dict]:
    current = version()
    out = []
    for path in sorted((data_dir / DAYS).glob("*.json")):
        day = date.fromisoformat(path.stem)
        if first <= day <= last and (kept := _load(path, current)) is not None:
            out.append(kept)
    return out


# --- judged ---


def _base_target(base: str, name: str, now: dict[str, float | None]) -> float | None:
    return now.get(name, 2.0) if base == NOW else None


def judge(days: list[dict], now: dict[str, float | None], tried: int = TRIED) -> dict:
    """Each rule against the same exit without it, by day, all strategies together; and,
    described, what holding on made for the trades it kept and the ones it sold."""
    from spy0dte.reward_risk import _judged

    index = {c: i for i, c in enumerate(columns())}
    moves = sorted(d["move"] for d in days if d["move"] is not None)
    big = moves[int(len(moves) * 0.8)] if moves else None
    out = []
    for base, rule in COMPARISONS:
        way, when = parse(rule)
        sell_all = f"sell everything at {_name_of(when)}"
        diffs, kept_on, sold_on = [], [], []
        for d in days:
            total = 0.0
            for name, _opened, _side, made, _best in d["trades"]:
                target = _base_target(base, name, now)
                as_is, with_it = made[index[(target, NONE)]], made[index[(target, rule)]]
                total += with_it - as_is
                held_on = as_is - made[index[(target, sell_all)]]  # what holding past it made
                if abs(held_on) > 0.005:  # open at its time
                    (sold_on if abs(with_it - as_is) > 0.005 else kept_on).append(held_on)
            diffs.append(total)
        found = _judged(diffs, tried)
        half = len(diffs) // 2
        halves = [statistics.fmean(p) if p else 0.0 for p in (diffs[:half], diffs[half:])]
        found["halves"] = [round(h, 2) for h in halves]
        found["finalist"] = bool(found["low"] is not None and found["low"] > 0
                                 and all(h > 0 for h in halves))  # fmt: skip
        found["open_then"] = len(kept_on) + len(sold_on)
        found["sold"] = len(sold_on)
        found["held_on_kept"] = round(statistics.fmean(kept_on), 2) if kept_on else None
        found["held_on_sold"] = round(statistics.fmean(sold_on), 2) if sold_on else None
        if big is not None:
            on_big = [v for v, d in zip(diffs, days, strict=True) if (d["move"] or 0) >= big]
            rest = [v for v, d in zip(diffs, days, strict=True) if (d["move"] or 0) < big]
            found["big_days"] = round(statistics.fmean(on_big), 2) if on_big else None
            found["other_days"] = round(statistics.fmean(rest), 2) if rest else None
        out.append({"base": base, "rule": rule, **found})
    totals = {}
    for base in BASES:
        totals[base] = round(sum(
            t[3][index[(_base_target(base, t[0], now), NONE)]] for d in days for t in d["trades"]
        ), 2)  # fmt: skip
    return {"days": len(days), "trades": sum(len(d["trades"]) for d in days),
            "strategies": len(buyers()), "first": days[0]["day"] if days else None,
            "last": days[-1]["day"] if days else None, "tried": tried, "as_is": totals,
            "comparisons": out}  # fmt: skip


def explore(data_dir: Path, log=print, processes: int = 6) -> dict:
    from spy0dte.real_prices import days_to_replay

    (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
    record(data_dir, days_to_replay(data_dir, *EXPLORE), log, processes)
    found = judge(kept_days(data_dir, *EXPLORE), now_targets(data_dir)) | {"method": METHOD}
    (data_dir / EXPLORE_FILE).write_text(json.dumps(found, indent=1))
    return found


# --- the full engine ---


def _key(base: str, rule: str) -> str:
    return f"{base} | {rule}"


@functools.lru_cache(maxsize=2)
def _facts_file(path: str) -> dict:
    return json.loads(Path(path).read_text())


def engine_day(data_dir: Path, day: date, names: list[str], wanted: list[tuple[str, str]]):
    """Each (base, rule) in `wanted` traded by the full engine on `day`, re-entries and all:
    {key: [trades, P&L after fees]}, all `names` together; None if the day can't be replayed."""
    from spy0dte import exits, history
    from spy0dte.backtest import FreshEachDay, run_many
    from spy0dte.real_prices import _context, day_events

    built = day_events(data_dir, day)
    if built is None:
        return None
    events, have_vix, _ = built
    names = [n for n in names if have_vix or not history.reads_vix(n)]
    now = now_targets(data_dir)
    by_day = _facts_file(str(data_dir / FACTS_FILE))

    def make(name: str, base: str, rule: str):
        chosen = {"target": _base_target(base, name, now), "trail": 0.0, "hold": None}
        built = exits.maker(name, chosen)
        return lambda: with_rule(built(), rule, by_day)

    makers = [FreshEachDay(make(n, b, r)) for b, r in wanted for n in names]
    results = iter(run_many(events, makers, **_context(data_dir, day)))
    out = {}
    for b, r in wanted:
        rs = [next(results) for _ in names]
        out[_key(b, r)] = [sum(len(x.trades) for x in rs), round(sum(x.net_pnl for x in rs), 2)]
    return {"day": str(day), "runs": out}


def _engine_run(data_dir: Path, day: date, names: list[str], wanted: list):
    try:
        return day, engine_day(data_dir, day, names, wanted)
    except Exception as e:
        return day, {"error": f"{type(e).__name__}: {e}"}


def _engine_days(data_dir: Path, span: tuple[date, date], wanted: list[tuple[str, str]], log,
                 processes: int) -> list[dict]:  # fmt: skip
    from spy0dte.real_prices import days_to_replay

    days = days_to_replay(data_dir, *span)
    facts(data_dir, days)
    runs = wanted + sorted({(b, NONE) for b, _ in wanted})
    names = buyers()
    out = []
    args = ([data_dir] * len(days), days, [names] * len(days), [runs] * len(days))
    with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
        for n, (day, found) in enumerate(pool.map(_engine_run, *args), 1):
            if found is None:
                continue
            if "error" in found:
                log(f"  {day}: {found['error']}")
                continue
            out.append(found)
            if n % 25 == 0 or n == len(days):
                log(f"  {n} of {len(days)} days")
    return sorted(out, key=lambda d: d["day"])


def engine_judged(days: list[dict], wanted: list[tuple[str, str]], tried: int) -> dict:
    from spy0dte.reward_risk import _judged

    out = []
    for base, rule in wanted:
        key, as_is = _key(base, rule), _key(base, NONE)
        diffs = [d["runs"][key][1] - d["runs"][as_is][1] for d in days]
        found = _judged(diffs, tried)
        half = len(diffs) // 2
        halves = [statistics.fmean(p) if p else 0.0 for p in (diffs[:half], diffs[half:])]
        found |= {"pair": key, "halves": [round(h, 2) for h in halves],
                  "trades": sum(d["runs"][key][0] for d in days),
                  "trades_as_is": sum(d["runs"][as_is][0] for d in days),
                  "net": round(sum(d["runs"][key][1] for d in days), 2),
                  "net_as_is": round(sum(d["runs"][as_is][1] for d in days), 2)}  # fmt: skip
        found["passed"] = bool(found["low"] is not None and found["low"] > 0
                               and all(h > 0 for h in halves))  # fmt: skip
        out.append(found)
    return {"days": len(days), "first": days[0]["day"] if days else None,
            "last": days[-1]["day"] if days else None, "checked": out,
            "passed": [c["pair"] for c in out if c["passed"]]}  # fmt: skip


def _finalists(data_dir: Path) -> list[tuple[str, str]]:
    explored = json.loads((data_dir / EXPLORE_FILE).read_text())
    return [(c["base"], c["rule"]) for c in explored["comparisons"] if c["finalist"]]


def explore_full(data_dir: Path, log=print, processes: int = 6) -> dict:
    """The shortcut's finalists through the full engine on the exploring days, against the bar
    they were picked by (`TRIED`)."""
    wanted = _finalists(data_dir)
    found = {"finalists": [_key(*w) for w in wanted], "method": METHOD, "passed": []}
    if wanted:
        days = _engine_days(data_dir, EXPLORE, wanted, log, processes)
        found |= engine_judged(days, wanted, TRIED) | {"days_kept": days}
    (data_dir / FULL_FILE).write_text(json.dumps(found, indent=1))
    return found


def check(data_dir: Path, log=print, processes: int = 6) -> dict:
    """The finalists that passed the full engine, once, on the checking days with the full
    engine. Refused once run: a check is never redone."""
    path, full = data_dir / CHECK_FILE, data_dir / FULL_FILE
    if path.exists():
        raise SystemExit(f"The check has run ({path}); it's never run again.")
    if not full.exists():
        raise SystemExit(
            "The finalists haven't been through the full engine: --explore-full first."
        )
    passed = set(json.loads(full.read_text())["passed"])
    wanted = [w for w in _finalists(data_dir) if _key(*w) in passed]
    found = {"finalists": [_key(*w) for w in wanted], "method": METHOD, "passed": []}
    if wanted:
        found |= engine_judged(_engine_days(data_dir, CHECK, wanted, log, processes), wanted,
                               len(wanted))  # fmt: skip
    path.write_text(json.dumps(found, indent=1))
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--explore-full", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--processes", type=int, default=6)
    args = parser.parse_args()
    if args.explore:
        found = explore(args.data, processes=args.processes)
        print(f"as it is: {found['as_is']}")
        for c in found["comparisons"]:
            print(f"{c['base']:>14} {c['rule']:34} {c['per_day']:>9} [{c['low']}, {c['high']}]"
                  f" kept {c['held_on_kept']} sold {c['held_on_sold']} ({c['sold']}/"
                  f"{c['open_then']}) {'FINALIST' if c['finalist'] else ''}")  # fmt: skip
    if args.explore_full:
        found = explore_full(args.data, processes=args.processes)
        print(json.dumps({k: v for k, v in found.items() if k != "days_kept"}, indent=1))
    if args.check:
        print(json.dumps(check(args.data, processes=args.processes), indent=1))


if __name__ == "__main__":
    main()
