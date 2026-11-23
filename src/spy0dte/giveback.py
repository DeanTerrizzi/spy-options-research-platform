"""Keeping what a trade has made: rules that protect a gain, at real option prices
(docs/GIVEBACK.md, its plan written first; 2026-11-12, at the owner's asking).

Since 2026-11-09 every strategy exits on its reward : risk alone (exits.py): its stop at 1R, a
target of 1, 1.5, 2 or 3R or none, and the 3:45 PM close. On paper many trades were well ahead
and ended losing. Here seven rules for keeping a gain (`RULES`, fixed before any was tried) are
each added to each of those exits and set against the same exit without them, by day.

How (`record_day`): each day, every option buyer the real-price replay can follow trades through
the bot's own engine, fills and fees with no target (stop or close), fed SPY's minute candles and
the options' real quotes (real_prices.day_events), and a recorder notes every trade at each
minute: SPY's price, the stop, SPY's best since entry and what selling would get (the minute's
bid, as the engine's sale fills). Each target and rule then follows the same entries (`follow`)
to where it would have gone out, at that minute's bid less fees. A rule only ever exits sooner.
The re-entries an earlier exit would allow aren't taken, and they change results a lot, either
way (`fidelity`), so a finalist must also pass with the full engine (`with_rule`), re-entries
and all, on the same exploring days and against the same bar, allowing for all 31 tried, since
they're the days it was picked on (`explore_full`).

Days, as The One's: 2023-2024 to explore, 2025-01-01 to 2026-11-04 to check once (`check`, only
the finalists that passed the full engine, refused once run), 2020-2022 not used (spent for 58 of
these strategies). It only measures: no trade changes.

    uv run python -m spy0dte.giveback --explore [--processes N]
    uv run python -m spy0dte.giveback --fidelity       # the shortcut against the full engine
    uv run python -m spy0dte.giveback --explore-full   # the finalists, with the full engine
    uv run python -m spy0dte.giveback --check          # once
"""

from __future__ import annotations

import argparse
import json
import statistics
import types
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, time
from multiprocessing import get_context
from pathlib import Path

from spy0dte.models import ET, Side

METHOD = 1  # raise when what's recorded or how a rule is followed changes
FOLDER = Path("research") / "giveback"
DAYS = FOLDER / "days"
EXPLORE_FILE = FOLDER / "explore.json"
FULL_FILE = FOLDER / "explore-full.json"
CHECK_FILE = FOLDER / "check.json"
FIDELITY_FILE = FOLDER / "fidelity.json"
EXPLORE = (date(2023, 1, 1), date(2024, 12, 31))
CHECK = (date(2025, 1, 1), date(2026, 11, 4))
FIDELITY_FROM = date(2026, 11, 5)  # judged by neither stage
MULTIPLIER = 100

TARGETS: tuple[float | None, ...] = (1.0, 1.5, 2.0, 3.0, None)  # the exits trading now
NONE = "as it is"
RULES = ("break-even at 1R", "trailing 1R", "trailing half R after 1R", "keep half of SPY's move",
         "keep half of the option's gain", "half off at 1R", "out at 3 PM")  # fmt: skip
ONE_R = 1.0  # where rules 1, 3, 4 and 6 start, in the trade's own risks
HALF = 0.5
OPTION_UP = 0.30  # rule 5 starts once the bid is this much over what was paid
LATE = time(15, 0)  # rule 7
SPY_RULES = RULES[:4]
FROM_1R = {RULES[0], RULES[2], RULES[3], RULES[5]}  # nothing to change on a 1:1 trade


def pairs() -> list[tuple[float | None, str]]:
    """Every (target, rule) judged: a rule that starts at 1R isn't, on a 1:1 trade."""
    return [(t, r) for t in TARGETS for r in RULES if not (t == 1.0 and r in FROM_1R)]


TRIED = len(pairs())  # 31


def label(target: float | None) -> str:
    return "no target" if target is None else f"{target:g}:1"


# --- a rule's stop, and following a trade ---


def rule_stop(rule: str, best: float, entry: float, risk: float, way: int) -> float | None:
    """Where `rule` puts the stop, SPY's best since entry being `best`; None if not yet."""
    gained = (best - entry) * way
    if rule == "trailing 1R":
        return best - way * ONE_R * risk
    if rule not in SPY_RULES or gained < ONE_R * risk - 1e-9:
        return None
    if rule == "break-even at 1R":
        return entry
    if rule == "trailing half R after 1R":
        return best - way * HALF * risk
    return entry + way * HALF * gained  # keep half of SPY's move


def _tighter(a: float | None, b: float | None, way: int) -> float | None:
    if a is None or b is None:
        return b if a is None else a
    return a if (a - b) * way > 0 else b


def follow(trade: dict, target: float | None, rule: str, fees) -> float:
    """The trade's P&L after fees with `target` and `rule` (NONE for neither), from its
    minutes. `fees(side, qty, price)` is the fee model's. Rows: (unix seconds, SPY, the stop,
    SPY's best, what selling gets a share). It goes out at the first minute either says so,
    before its own exit, at that minute's price; else it's the engine's own result."""
    if rule == "half off at 1R":  # half at 1:1, half with the stop to the entry: per contract
        return HALF * follow(trade, 1.0, NONE, fees) + HALF * follow(
            trade, target, "break-even at 1R", fees)  # fmt: skip
    way, risk, entry, paid = trade["way"], trade["risk"], trade["entry"], trade["paid"]
    own_at = trade["own_at"]
    aim = None if target is None else entry + way * target * risk
    stop = None
    peak = None
    for at, spot, _own_stop, best, value in trade["rows"]:
        if at >= own_at:
            break
        if rule in SPY_RULES:
            stop = _tighter(stop, rule_stop(rule, best, entry, risk, way), way)
        out = aim is not None and (spot - aim) * way >= 0
        out = out or (stop is not None and (spot - stop) * way <= 0)
        out = out or (rule == "out at 3 PM" and datetime.fromtimestamp(at, ET).time() >= LATE)
        if not out and rule == "keep half of the option's gain" and value is not None:
            peak = value if peak is None else max(peak, value)
            out = peak >= paid * (1 + OPTION_UP) and value <= paid + HALF * (peak - paid)
        if out and value is not None and value > 0:
            return _sold(trade, value, fees)
    return trade["pnl"]


def _sold(trade: dict, value: float, fees) -> float:
    """Selling the trade at `value` a share: its P&L after the fees in and out."""
    qty, paid = trade["qty"], trade["paid"]
    return ((value - paid) * MULTIPLIER * qty - fees(Side.BUY, qty, paid)
            - fees(Side.SELL, qty, value))  # fmt: skip


# --- the recorder ---


def _recording(strategy, found: list):
    """`strategy`, noting each trade's minutes into `found` (see `follow`'s rows)."""
    from spy0dte.strategy import UNDERLYING, _Position

    on_quote, on_bar, on_fill = strategy.on_quote, strategy.on_bar, strategy.on_fill
    state: dict = {"trade": None, "row": None}

    def worth(trade: dict, ctx) -> float | None:
        quote = ctx.quote(trade["symbol"])
        return quote.bid if quote is not None and quote.is_tradeable else None

    def quote(self, q, ctx):
        on_quote(q, ctx)
        trade, pos = state["trade"], strategy._pos
        if q.symbol != UNDERLYING or trade is None or trade["own_at"] is not None:
            return
        if not isinstance(pos, _Position) or pos.opened != trade["opened"]:
            return
        state["row"] = [q.ts.timestamp(), strategy._spot, pos.stop, pos.best, None]
        trade["rows"].append(state["row"])
        if pos.exit_id is not None:
            trade["own_at"] = q.ts.timestamp()  # its own exit, decided at this minute

    def bar(self, b, ctx):
        row, trade = state["row"], state["trade"]
        if row is not None and row[4] is None and trade is not None:
            row[4] = worth(trade, ctx)  # the minute's quote, which a sale then fills at
        on_bar(b, ctx)

    def fill(self, f, ctx):
        before = strategy._pos
        on_fill(f, ctx)
        pos = strategy._pos
        if isinstance(pos, _Position) and pos is not before:
            trade = {"opened": pos.opened, "symbol": pos.symbol, "spread": bool(pos.legs),
                     "way": pos.direction, "risk": pos.risk,
                     "entry": pos.first_stop + pos.direction * pos.risk,
                     "paid": pos.paid, "qty": abs(ctx.position(pos.symbol)) or 1,
                     "rows": [], "own_at": None}  # fmt: skip
            found.append(trade)
            state["trade"], state["row"] = trade, None
        elif before is not None and pos is None and state["trade"] is not None:
            state["trade"], state["row"] = None, None

    strategy.on_quote = types.MethodType(quote, strategy)
    strategy.on_bar = types.MethodType(bar, strategy)
    strategy.on_fill = types.MethodType(fill, strategy)
    return strategy


def with_rule(strategy, rule: str):
    """`strategy` trading `rule` itself, for the full engine (the check, and `fidelity`). The
    research's own: the trading code has no such settings. "half off at 1R" is two runs."""
    if rule in SPY_RULES:
        trail = strategy._trail

        def moved(self, pos) -> None:
            trail(pos)
            if pos.risk <= 0:
                return
            entry = pos.first_stop + pos.direction * pos.risk
            new = rule_stop(rule, pos.best, entry, pos.risk, pos.direction)
            if new is not None and (new - pos.stop) * pos.direction > 0:
                pos.stop, pos.trailing = new, True

        strategy._trail = types.MethodType(moved, strategy)
    elif rule == "keep half of the option's gain":
        premium = strategy._check_premium_exit
        peaks: dict[int, float] = {}

        def kept(self, quote, ctx) -> None:
            premium(quote, ctx)
            pos = self._pos
            if pos is None or pos.exit_id is not None or pos.paid <= 0 or self._closed(pos, ctx):
                return
            from spy0dte.strategy import _spread_value

            value = quote.bid if not pos.legs else _spread_value(pos.legs, ctx)
            if value is None:
                return
            peak = peaks[id(pos)] = max(peaks.get(id(pos), value), value)
            if peak >= pos.paid * (1 + OPTION_UP) and value <= pos.paid + HALF * (peak - pos.paid):
                pos.exit_reason = "kept half the option's gain"
                pos.exit_id = self._close(pos, ctx)

        strategy._check_premium_exit = types.MethodType(kept, strategy)
    elif rule == "out at 3 PM":
        check = strategy._check_exit

        def late(self, ctx) -> None:
            pos = self._pos
            if (pos is not None and pos.exit_id is None and not self._closed(pos, ctx)
                    and ctx.now.astimezone(ET).time() >= LATE):  # fmt: skip
                pos.exit_reason = "out at 3 PM"
                pos.exit_id = self._close(pos, ctx)
                return
            check(ctx)

        strategy._check_exit = types.MethodType(late, strategy)
    elif rule != NONE:
        raise ValueError(f"no wrapper for {rule!r}")
    return strategy


# --- the strategies and a day ---


def buyers() -> list[str]:
    """The option buyers the real-price replay follows that trade a reward : risk now."""
    from spy0dte import exits
    from spy0dte.real_prices import replayable
    from spy0dte.strategies import STRATEGIES

    chosen = {"target": None, "trail": 0.0, "hold": None}
    return [n for n in replayable() if STRATEGIES[n]().s.style != "spread"
            and n not in exits.OWN_EXITS and exits.changes(n, chosen)]  # fmt: skip


def maker(name: str, target: float | None, rule: str = NONE, found: list | None = None):
    from spy0dte import exits

    make = exits.maker(name, {"target": target, "trail": 0.0, "hold": None})

    def built():
        strategy = with_rule(make(), rule)
        return _recording(strategy, found) if found is not None else strategy

    return built


def record_day(data_dir: Path, day: date, names: list[str], book_dir: Path | None = None,
               how=None, cols: list | None = None):  # fmt: skip
    """Each trade of `day` with no target, and what every target and rule would have made of
    it; None if the day can't be replayed. `how` and `cols` are another study's `follow` and
    columns (breakeven.py's)."""
    from spy0dte import history
    from spy0dte.backtest import FEE_MODELS, FreshEachDay, run_many
    from spy0dte.real_prices import _context, day_events

    built = day_events(data_dir, day, book_dir)
    if built is None:
        return None
    events, have_vix, source = built
    names = [n for n in names if have_vix or not history.reads_vix(n)]
    noted: dict[str, list] = {n: [] for n in names}
    results = run_many(events, [FreshEachDay(maker(n, None, found=noted[n])) for n in names],
                       **_context(data_dir, day))  # fmt: skip
    fees = FEE_MODELS["tastytrade"].order_fees
    spy = [e for e in events if getattr(e, "symbol", "") == "SPY" and hasattr(e, "high")]
    session = [b for b in spy if time(9, 30) <= b.start.astimezone(ET).time() < time(16)]
    move = ((max(b.high for b in session) - min(b.low for b in session)) / session[0].open
            if session else None)  # fmt: skip
    trades = []
    for name, result in zip(names, results, strict=True):
        trades += [[name, *row] for row in followed(noted[name], result.trades, fees, how, cols)]
    return {"day": str(day), "source": source, "move": move, "trades": trades}


def followed(noted: list[dict], engine_trades: list, fees, how=None,
             cols: list | None = None) -> list[list]:  # fmt: skip
    """For each of a strategy's trades as the engine closed them: [its entry's time, its way,
    what each target and rule makes of it (`columns`' order), its best moment after fees]."""
    how, cols = how or follow, cols or columns()
    by_open = {round(t["opened"].timestamp(), 3): t for t in noted}
    out = []
    for engine_trade in engine_trades:
        trade = by_open.get(round(engine_trade.opened.timestamp(), 3))
        if trade is None or trade["spread"]:
            continue  # the buyers trade single options; a debit spread isn't followed
        trade["pnl"] = engine_trade.pnl
        closed = engine_trade.closed.timestamp()
        trade["own_at"] = min(trade["own_at"] or closed, closed)
        made = [round(how(trade, t, r, fees), 2) for t, r in cols]
        worths = [_sold(trade, v[4], fees) for v in trade["rows"]
                  if v[4] is not None and v[4] > 0 and v[0] < trade["own_at"]]  # fmt: skip
        out.append([engine_trade.opened.astimezone(ET).strftime("%H:%M"), trade["way"], made,
                    round(max(worths), 2) if worths else None])  # fmt: skip
    return out


def _runs_of(target: float | None, rule: str) -> list[tuple[float | None, str]]:
    """The full engine's runs a (target, rule) takes: half off at 1R is two halves."""
    if rule == "half off at 1R":
        return [(1.0, NONE), (target, "break-even at 1R")]
    return [(target, rule)]


def engine_day(data_dir: Path, day: date, names: list[str], wanted: list[tuple], make=None):
    """Each (target, rule) in `wanted` traded by the full engine on `day`, re-entries and all:
    {key: [trades, P&L after fees]}, all `names` together; None if the day can't be replayed.
    `make` is another study's `maker` (breakeven.py's)."""
    from spy0dte import history
    from spy0dte.backtest import FreshEachDay, run_many
    from spy0dte.real_prices import _context, day_events

    built = day_events(data_dir, day)
    if built is None:
        return None
    events, have_vix, _ = built
    names = [n for n in names if have_vix or not history.reads_vix(n)]
    runs = sorted({run for w in wanted for run in _runs_of(*w)}, key=str)
    make = make or maker
    makers = [FreshEachDay(make(n, target, rule)) for target, rule in runs for n in names]
    results = iter(run_many(events, makers, **_context(data_dir, day)))
    each = {}
    for run in runs:
        rs = [next(results) for _ in names]
        each[run] = (sum(len(r.trades) for r in rs), sum(r.net_pnl for r in rs))
    out = {}
    for target, rule in wanted:
        parts = [each[run] for run in _runs_of(target, rule)]
        trades = statistics.fmean(p[0] for p in parts)
        out[_key(target, rule)] = [trades, round(statistics.fmean(p[1] for p in parts), 2)]
    return {"day": str(day), "runs": out}


def _key(target: float | None, rule: str) -> str:
    return f"{label(target)} | {rule}"


def _engine_run(data_dir: Path, day: date, names: list[str], wanted: list[tuple], make=None):
    try:
        return day, engine_day(data_dir, day, names, wanted, make)
    except Exception as e:
        return day, {"error": f"{type(e).__name__}: {e}"}


def _engine_days(data_dir: Path, days: list[date], wanted: list[tuple], log, processes: int,
                 names: list[str] | None = None, make=None) -> list[dict]:  # fmt: skip
    names = names or buyers()
    out = []
    args = ([data_dir] * len(days), days, [names] * len(days), [wanted] * len(days),
            [make] * len(days))  # fmt: skip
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


FIDELITY_PAIRS = [(None, NONE), (2.0, NONE), *((None, r) for r in RULES), (2.0, "trailing 1R")]


def fidelity(data_dir: Path, log=print, processes: int = 6) -> dict:
    """The shortcut (`follow` on the trades with no target) against the full engine, on the days
    from `FIDELITY_FROM`, which neither stage judges: each (target, rule)'s P&L, and its
    difference from the same target as it is, by day."""
    from spy0dte.real_prices import days_to_replay

    days = days_to_replay(data_dir, FIDELITY_FROM)
    record(data_dir, days, log, processes)
    fast = {d["day"]: d for d in kept_days(data_dir, FIDELITY_FROM, date.max)}
    full = _engine_days(data_dir, days, FIDELITY_PAIRS, log, processes)
    index = {c: i for i, c in enumerate(columns())}
    rows = []
    for target, rule in FIDELITY_PAIRS:
        key, base = _key(target, rule), _key(target, NONE)
        for d in full:
            kept = fast.get(d["day"])
            if kept is None:
                continue
            quick = sum(t[3][index[(target, rule)]] for t in kept["trades"])
            quick_base = sum(t[3][index[(target, NONE)]] for t in kept["trades"])
            rows.append({"pair": key, "day": d["day"], "fast": round(quick, 2),
                         "full": d["runs"][key][1], "fast_trades": len(kept["trades"]),
                         "full_trades": d["runs"][key][0],
                         "fast_change": round(quick - quick_base, 2),
                         "full_change": round(d["runs"][key][1] - d["runs"][base][1], 2),
                         })  # fmt: skip
    found = {"days": len(full), "rows": rows, "method": METHOD}
    (data_dir / FIDELITY_FILE).write_text(json.dumps(found, indent=1))
    return found


def check(data_dir: Path, log=print, processes: int = 6) -> dict:
    """The explore's finalists, once, on the checking days with the full engine (docs/GIVEBACK.md).
    Refused once run: a check is never redone."""
    from spy0dte.real_prices import days_to_replay

    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run ({path}); it's never run again.")
    if not (data_dir / FULL_FILE).exists():
        raise SystemExit(
            "The finalists haven't been through the full engine: --explore-full first."
        )
    passed = set(json.loads((data_dir / FULL_FILE).read_text())["passed"])
    wanted = [w for w in _finalists(data_dir) if _key(*w) in passed]
    found = {"finalists": [_key(*w) for w in wanted], "method": METHOD, "passed": []}
    if wanted:
        base = sorted({(t, NONE) for t, _ in wanted}, key=str)
        days = _engine_days(data_dir, days_to_replay(data_dir, *CHECK), wanted + base, log,
                            processes)  # fmt: skip
        found |= _check_judged(days, wanted)
    path.write_text(json.dumps(found, indent=1))
    return found


def _finalists(data_dir: Path) -> list[tuple]:
    """The shortcut's finalists on the exploring days."""
    explored = json.loads((data_dir / EXPLORE_FILE).read_text())
    targets = {label(t): t for t in TARGETS}
    return [(targets[c["target"]], c["rule"]) for c in explored["comparisons"] if c["finalist"]]


def explore_full(data_dir: Path, log=print, processes: int = 6) -> dict:
    """The shortcut's finalists through the full engine, re-entries and all, on the exploring
    days, against the bar they were picked by: allowing for every comparison tried (`TRIED`)."""
    from spy0dte.real_prices import days_to_replay

    wanted = _finalists(data_dir)
    found = {"finalists": [_key(*w) for w in wanted], "method": METHOD, "passed": []}
    if wanted:
        base = sorted({(t, NONE) for t, _ in wanted}, key=str)
        days = _engine_days(data_dir, days_to_replay(data_dir, *EXPLORE), wanted + base, log,
                            processes)  # fmt: skip
        found |= _check_judged(days, wanted, TRIED) | {"days_kept": days}
    (data_dir / FULL_FILE).write_text(json.dumps(found, indent=1))
    return found


def _check_judged(days: list[dict], wanted: list[tuple], tried: int | None = None) -> dict:
    """Each wanted rule against its target as it is, by day; `tried` the comparisons the bar
    allows for (the check's own finalists unless said)."""
    from spy0dte.reward_risk import _judged

    out = []
    for target, rule in wanted:
        key, base = _key(target, rule), _key(target, NONE)
        diffs = [d["runs"][key][1] - d["runs"][base][1] for d in days]
        found = _judged(diffs, tried or len(wanted))
        half = len(diffs) // 2
        halves = [statistics.fmean(p) if p else 0.0 for p in (diffs[:half], diffs[half:])]
        found |= {"pair": key, "halves": [round(h, 2) for h in halves],
                  "trades": sum(d["runs"][key][0] for d in days),
                  "trades_as_is": sum(d["runs"][base][0] for d in days),
                  "net": round(sum(d["runs"][key][1] for d in days), 2),
                  "net_as_is": round(sum(d["runs"][base][1] for d in days), 2)}  # fmt: skip
        found["passed"] = bool(found["low"] is not None and found["low"] > 0
                               and all(h > 0 for h in halves))  # fmt: skip
        out.append(found)
    return {"days": len(days), "first": days[0]["day"] if days else None,
            "last": days[-1]["day"] if days else None, "checked": out,
            "passed": [c["pair"] for c in out if c["passed"]]}  # fmt: skip


# --- every day, kept ---


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-g{METHOD}"


def columns() -> list[tuple[float | None, str]]:
    return [(t, r) for t in TARGETS for r in (NONE, *RULES)]


def _run(data_dir: Path, day: date, names: list[str]):
    try:
        return day, record_day(data_dir, day, names)
    except Exception as e:  # one bad day mustn't stop the rest
        return day, {"error": f"{type(e).__name__}: {e}"}


def record(data_dir: Path, days: list[date], log=print, processes: int = 6) -> int:
    folder = data_dir / DAYS
    folder.mkdir(parents=True, exist_ok=True)
    current = version()
    todo = [d for d in days if _load(folder / f"{d}.json", current) is None]
    if not todo:
        return 0
    names = buyers()
    log(f"Recording {len(names)} strategies' trades on {len(todo)} days...")
    done = 0
    args = ([data_dir] * len(todo), todo, [names] * len(todo))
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


def judge(days: list[dict], tried: int, wanted: list[tuple] | None = None) -> dict:
    """Each (target, rule) against the same target as it is, by day, all buyers together."""
    from spy0dte.reward_risk import _judged

    cols = columns()
    index = {c: i for i, c in enumerate(cols)}
    moves = sorted(d["move"] for d in days if d["move"] is not None)
    big = moves[int(len(moves) * 0.8)] if moves else None
    out = []
    for target, rule in wanted or pairs():
        base, with_it = index[(target, NONE)], index[(target, rule)]
        diffs = [sum(t[3][with_it] - t[3][base] for t in d["trades"]) for d in days]
        trades = sum(len(d["trades"]) for d in days)
        found = _judged(diffs, tried)
        half = len(diffs) // 2
        halves = [statistics.fmean(p) if p else 0.0 for p in (diffs[:half], diffs[half:])]
        found["halves"] = [round(h, 2) for h in halves]
        found["finalist"] = bool(found["low"] is not None and found["low"] > 0
                                 and all(h > 0 for h in halves))  # fmt: skip
        as_is = sum(t[3][base] for d in days for t in d["trades"])
        found["per_trade_as_is"] = round(as_is / trades, 2) if trades else None
        found["per_trade"] = round(as_is / trades + sum(diffs) / trades, 2) if trades else None
        if big is not None:
            on_big = [v for v, d in zip(diffs, days, strict=True) if (d["move"] or 0) >= big]
            rest = [v for v, d in zip(diffs, days, strict=True) if (d["move"] or 0) < big]
            found["big_days"] = round(statistics.fmean(on_big), 2) if on_big else None
            found["other_days"] = round(statistics.fmean(rest), 2) if rest else None
        out.append({"target": label(target), "rule": rule, **found})
    return {"days": len(days), "trades": sum(len(d["trades"]) for d in days),
            "first": days[0]["day"] if days else None, "last": days[-1]["day"] if days else None,
            "tried": tried, "comparisons": out}  # fmt: skip


def given_back(days: list[dict]) -> dict:
    """How much the trades gave back with no target: their best moment against how they ended."""
    index = {c: i for i, c in enumerate(columns())}[(None, NONE)]
    rows = [(t[3][index], t[4]) for d in days for t in d["trades"] if t[4] is not None]
    ahead = [(end, best) for end, best in rows if best >= 25]
    return {"trades": len(rows), "ahead_25": len(ahead),
            "ahead_then_lost": sum(end < 0 for end, _ in ahead),
            "given_back": round(sum(best - end for end, best in ahead), 2),
            "net": round(sum(end for end, _ in rows), 2)}  # fmt: skip


def explore(data_dir: Path, log=print, processes: int = 6) -> dict:
    from spy0dte.real_prices import days_to_replay

    days = days_to_replay(data_dir, EXPLORE[0], EXPLORE[1])
    record(data_dir, days, log, processes)
    kept = kept_days(data_dir, *EXPLORE)
    found = judge(kept, TRIED) | {"given_back": given_back(kept), "method": METHOD}
    (data_dir / EXPLORE_FILE).write_text(json.dumps(found, indent=1))
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--fidelity", action="store_true")
    parser.add_argument("--explore-full", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--processes", type=int, default=6)
    args = parser.parse_args()
    if args.fidelity:
        found = fidelity(args.data, processes=args.processes)
        for row in found["rows"]:
            print(row)
    if args.explore_full:
        found = explore_full(args.data, processes=args.processes)
        print(json.dumps({k: v for k, v in found.items() if k != "days_kept"}, indent=1))
    if args.check:
        print(json.dumps(check(args.data, processes=args.processes), indent=1))
    if args.explore:
        found = explore(args.data, processes=args.processes)
        for c in found["comparisons"]:
            print(
                f"{c['target']:>10} {c['rule']:32} {c['per_day']:>9} [{c['low']}, {c['high']}]"
                f" {c['verdict']:8} {'FINALIST' if c['finalist'] else ''}"
            )


if __name__ == "__main__":
    main()
