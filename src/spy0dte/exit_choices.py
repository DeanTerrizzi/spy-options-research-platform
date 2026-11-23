"""Targets, stops and time stops, strategy by strategy, at real option prices
(docs/EXIT-CHOICES.md, its plan written first; 2026-11-13, at the owner's asking: a set gain
instead of the whole move, a stop of each strategy's own, and out of a trade that isn't working).

350 exits (`EXITS`, fixed before any day was replayed): ten targets (SPY ½ to 3 risks its way,
the option up 20% to 100%, or none), by seven stops (½ to 2 times the strategy's own distance in
SPY, or the option down 25% or 50% in place of it), by five time stops (none, or out 15, 30, 60
or 120 minutes in if the option's bid is no more than what was paid). Each is set against the exit
each strategy trades now, all 94 together, by day (`COMPARISONS`); and so is each strategy's own
choice among them, made every 21 trading days from its own trades before (`walk_choices`).

How (`record_day`): each day every strategy trades once through the bot's engine with no target
and its own stop (giveback.py's entries) at real option prices, and a recorder notes each trade.
Each is then followed through the day's own events under every exit (`follow`): SPY's target and
stop at each SPY price, the option's at each of its quotes, each sale at the first bid at least
250 ms after it's decided, less fees; past its own stop if the exit says so, up to the close's
flatten, a news pause or the strategy's daily loss limit. Its own exit must come out as the
engine's result (`mismatched`, counted each day). What another exit would change of the entries
(re-entries, overlaps, the loss limit) it can't see, so a finalist must also pass the full engine
(`with_exit`), on the same days against the same bar, before its one check.

Days, as giveback's: 2023-2024 to explore, 2025-01-01 to 2026-11-04 to check once (refused once
run), 2020-2022 not used. It only measures: no trade changes.

    uv run python -m spy0dte.exit_choices --explore [--processes N]
    uv run python -m spy0dte.exit_choices --explore-full   # the finalists, with the full engine
    uv run python -m spy0dte.exit_choices --check          # once
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
import statistics
import types
from concurrent.futures import ProcessPoolExecutor
from datetime import date, time
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from spy0dte import breakeven, giveback
from spy0dte.models import ET, Quote, Side

METHOD = 1  # raise when what's recorded or how an exit is followed changes
FOLDER = Path("research") / "exit-choices"
DAYS = FOLDER / "days"
EXPLORE_FILE = FOLDER / "explore.json"
FULL_FILE = FOLDER / "explore-full.json"
CHECK_FILE = FOLDER / "check.json"
EXPLORE = giveback.EXPLORE
CHECK = giveback.CHECK
AS_OF = date(2026, 11, 13)  # "as traded now": each strategy's exit in force this day
LEFT_OUT = ("lotto-breakout",)  # it exits on its option's own price already
MULTIPLIER = giveback.MULTIPLIER
LATENCY = 0.25  # seconds: the simulated broker fills on the first quote this long after
FAR = 1e9  # where an option stop puts the SPY stop: never reached

SPY, OPTION = "SPY", "option"
TARGETS: dict[str, tuple[str, float] | None] = {
    "0.5R": (SPY, 0.5), "1R": (SPY, 1.0), "1.5R": (SPY, 1.5), "2R": (SPY, 2.0), "3R": (SPY, 3.0),
    "+20%": (OPTION, 0.20), "+30%": (OPTION, 0.30), "+50%": (OPTION, 0.50),
    "+100%": (OPTION, 1.00), "none": None,
}  # fmt: skip
STOPS: dict[str, tuple[str, float]] = {
    "0.5x": (SPY, 0.5), "0.75x": (SPY, 0.75), "1x": (SPY, 1.0), "1.5x": (SPY, 1.5),
    "2x": (SPY, 2.0), "-25%": (OPTION, 0.25), "-50%": (OPTION, 0.50),
}  # fmt: skip
TIMES: dict[str, int | None] = {"none": None, "15 min": 15, "30 min": 30, "60 min": 60,
                                "120 min": 120}  # fmt: skip
NO_TARGET, OWN_STOP, NO_TIME = "none", "1x", "none"
EXITS: list[tuple[str, str, str]] = [(t, s, f) for t in TARGETS for s in STOPS for f in TIMES]
INDEX = {e: i for i, e in enumerate(EXITS)}
RECORDED = (NO_TARGET, OWN_STOP, NO_TIME)  # how each day is recorded: the engine's own result
NOW_TARGETS = {1.0: "1R", 1.5: "1.5R", 2.0: "2R", 3.0: "3R", None: NO_TARGET}

REFIT_DAYS = 21  # each strategy's choice is made again this often, as reward_risk.walk's
FIRST_CHOICE = 63  # days before the first choice; as traded now until then
MIN_TRADES = 20  # a strategy's trades before, for a choice to be made; as traded now without
WALKS = ("targets", "stops", "time stops", "all three")
COMPARISONS: list[tuple[str, str]] = (
    [("target", t) for t in TARGETS]
    + [("stop", s) for s in STOPS if s != OWN_STOP]
    + [("time", f) for f in TIMES if f != NO_TIME]
    + [("walk", w) for w in WALKS]
)
TRIED_HERE = len(COMPARISONS)  # 24
TRIED = breakeven.SOONER.tried + TRIED_HERE  # 98: giveback's 31 and break-even's 43 before
AS_NOW = "as traded now"
BIG_LOSS = 100.0  # dollars: a trade losing more is counted, described


def describe(exit: tuple[str, str, str]) -> str:
    """'SPY 2R target, own stop', 'option +30% target, option -25% stop, 30 min time stop'."""
    target, stop, time_ = exit
    aim = TARGETS[target]
    words = [
        "no target" if aim is None else f"{'SPY' if aim[0] == SPY else 'option'} {target} target"
    ]
    kind = "SPY" if STOPS[stop][0] == SPY else "option"
    words.append("own stop" if stop == OWN_STOP else f"{kind} {stop} stop")
    if time_ != NO_TIME:
        words.append(f"{time_} time stop")
    return ", ".join(words)


def key(comparison: tuple[str, str]) -> str:
    return f"{comparison[0]} | {comparison[1]}"


def column(comparison: tuple[str, str], now_target: str) -> int:
    """The exit a fixed comparison trades, for a strategy whose target is now `now_target`."""
    kind, which = comparison
    if kind == "target":
        return INDEX[(which, OWN_STOP, NO_TIME)]
    if kind == "stop":
        return INDEX[(now_target, which, NO_TIME)]
    if kind == "time":
        return INDEX[(now_target, OWN_STOP, which)]
    raise ValueError(f"{comparison} is chosen, not fixed")


def candidates(walk: str, now_target: str) -> list[int]:
    """The exits a strategy's own choice is made among."""
    if walk == "targets":
        return [INDEX[(t, OWN_STOP, NO_TIME)] for t in TARGETS]
    if walk == "stops":
        return [INDEX[(now_target, s, NO_TIME)] for s in STOPS]
    if walk == "time stops":
        return [INDEX[(now_target, OWN_STOP, f)] for f in TIMES]
    return list(range(len(EXITS)))


# --- an exit traded by the bot itself (the full engine) ---


def settings_for(exit: tuple[str, str, str]) -> dict:
    """The strategy settings an exit takes. A target is in the strategy's own risks whatever the
    stop, so with a stop `s` times its own the ratio is the target over `s`."""
    from spy0dte.exits import NO_TARGET as UNREACHED

    target, stop, _ = exit
    aim, (kind, at) = TARGETS[target], STOPS[stop]
    scale = at if kind == SPY else 1.0
    ratio = aim[1] if aim is not None and aim[0] == SPY else UNREACHED
    out = {"fixed_target_r": ratio / scale, "stop_scale": scale, "trail_r": 0.0}
    if aim is not None and aim[0] == OPTION:
        out["premium_target"] = aim[1]
    if kind == OPTION:
        out["premium_stop"] = at
    return out


def _minute(ts: float) -> float:
    return ts - ts % 60


def with_exit(strategy, exit: tuple[str, str, str]):
    """`strategy` trading `exit` itself. An option stop in place of SPY's and the time stop are
    the research's own: the trading code has no such settings."""
    strategy.s = dataclasses.replace(strategy.s, **settings_for(exit))
    _, stop, time_ = exit
    if STOPS[stop][0] == OPTION:
        check = strategy._check_exit

        def no_spy_stop(self, ctx) -> None:
            pos = self._pos
            if pos is not None and pos.exit_id is None:
                pos.stop = pos.first_stop - pos.direction * FAR
            check(ctx)

        strategy._check_exit = types.MethodType(no_spy_stop, strategy)
    if (minutes := TIMES[time_]) is not None:
        premium = strategy._check_premium_exit
        looked: set = set()

        def timed(self, quote, ctx) -> None:
            premium(quote, ctx)
            pos = self._pos
            if (pos is None or pos.exit_id is not None or pos.paid <= 0 or pos.legs
                    or pos.opened in looked or self._closed(pos, ctx)):  # fmt: skip
                return
            if _minute(quote.ts.timestamp()) - _minute(pos.opened.timestamp()) < minutes * 60:
                return
            looked.add(pos.opened)  # looked at once
            if quote.bid <= pos.paid:
                pos.exit_reason = f"not ahead after {minutes} minutes"
                pos.exit_id = self._close(pos, ctx)

        strategy._check_premium_exit = types.MethodType(timed, strategy)
    return strategy


def buyers() -> list[str]:
    """breakeven.py's option buyers whose stop stays put, but those exiting on the option's
    price already."""
    return [n for n in breakeven.buyers() if n not in LEFT_OUT]


def maker(name: str, exit: tuple[str, str, str]):
    from spy0dte import exits

    make = exits.maker(name, {"target": None, "trail": 0.0, "hold": None})
    return lambda: with_exit(make(), exit)


def as_now(data_dir: Path) -> dict[str, str]:
    """Each strategy's target as it trades now (`AS_OF`): its walk-chosen ratio, else 2:1."""
    from spy0dte import exits

    found = exits.in_force(data_dir, AS_OF)
    out = {}
    for name in buyers():
        chosen = found.get(name) or exits.RR_FALLBACK
        out[name] = NOW_TARGETS[chosen.get("target")]
    return out


# --- the recorder ---


def _noting(strategy, found: list, facts: dict):
    """`strategy`, noting each trade it buys into `found`, and into `facts` the day's flatten,
    its news pauses and the last event the strategy was given (an earlier one: its loss limit)."""
    from spy0dte.risk import pause_windows
    from spy0dte.strategy import UNDERLYING, _Position

    on_quote, on_bar, on_fill = strategy.on_quote, strategy.on_bar, strategy.on_fill
    state: dict = {"trade": None, "close": None}

    def quote(self, q, ctx):
        on_quote(q, ctx)
        facts["last"] = ctx.now.timestamp()
        if "flatten" not in facts:
            guard = ctx.guard
            close = guard.close_at(q.ts.astimezone(ET).date())
            facts["flatten"] = (close - guard.limits.flatten_before_close).timestamp()
            facts["pauses"] = [(a.timestamp(), b.timestamp()) for a, b, _ in
                               pause_windows(guard.news_today(ctx.now), guard.limits)]  # fmt: skip
        trade, pos = state["trade"], strategy._pos
        if (q.symbol == UNDERLYING and trade is not None and trade["own_at"] is None
                and isinstance(pos, _Position) and pos.opened.timestamp() == trade["opened"]
                and pos.exit_id is not None):  # fmt: skip
            trade["own_at"] = q.ts.timestamp()  # its own exit, decided at this price

    def bar(self, b, ctx):
        pending = strategy._entry
        on_bar(b, ctx)
        facts["last"] = ctx.now.timestamp()
        if strategy._entry is not None and strategy._entry is not pending:
            state["close"] = b.close  # the candle's close: the entry its stop is measured from

    def fill(self, f, ctx):
        before = strategy._pos
        on_fill(f, ctx)
        pos = strategy._pos
        if isinstance(pos, _Position) and pos is not before:
            trade = {"opened": pos.opened.timestamp(), "symbol": pos.symbol,
                     "spread": bool(pos.legs), "way": pos.direction, "entry": state["close"],
                     "stop": pos.first_stop, "paid": pos.paid,
                     "qty": abs(ctx.position(pos.symbol)) or 1, "own_at": None}  # fmt: skip
            found.append(trade)
            state["trade"] = trade
        elif before is not None and pos is None:
            state["trade"] = None

    strategy.on_quote = types.MethodType(quote, strategy)
    strategy.on_bar = types.MethodType(bar, strategy)
    strategy.on_fill = types.MethodType(fill, strategy)
    return strategy


# --- following a trade under every exit ---


def prices(events: list, symbols: set[str]) -> dict:
    """The day's events as `follow` reads them: every event's time, SPY's price at each of its
    quotes, and each option's tradeable quotes (checked) and those with a bid (sold at)."""
    every, spy_t, spy_px = [], [], []
    opts: dict[str, tuple[list, list]] = {s: ([], []) for s in symbols}
    for e in events:
        ts = e.ts.timestamp()
        every.append(ts)
        if not isinstance(e, Quote) or not e.is_tradeable:
            continue
        if e.symbol == "SPY":
            spy_t.append(ts)
            spy_px.append(e.mid)
        elif e.symbol in opts:
            opts[e.symbol][0].append(ts)
            opts[e.symbol][1].append(e.bid)
    out = {"every": np.array(every), "spy": (np.array(spy_t), np.array(spy_px)), "options": {}}
    for symbol, (t, b) in opts.items():
        t, b = np.array(t), np.array(b)
        out["options"][symbol] = (t, b, t[b > 0], b[b > 0])
    return out


def ends(facts: dict, every: np.ndarray) -> dict:
    """When the engine would have sold whatever a strategy held (as `facts` and the day's events
    say): the close's flatten, each news pause's first event, and its loss limit, if hit."""

    def first_at(t: float) -> float:
        i = int(np.searchsorted(every, t, side="left"))
        return float(every[i]) if i < len(every) else math.inf

    flatten = first_at(facts["flatten"])
    pauses = []
    for start, stop in facts.get("pauses", []):
        p = first_at(start)
        if p < stop:
            pauses.append(p)
    i = int(np.searchsorted(every, facts["flatten"], side="left"))
    last_given = float(every[i - 1]) if i > 0 else -math.inf
    halt = facts["last"] if facts.get("last", last_given) < last_given else None
    return {"flatten": flatten, "pauses": sorted(pauses), "halt": halt}


def _first(hits: np.ndarray, times: np.ndarray) -> np.ndarray:
    """For each row of `hits`, the time of its first True; inf if none."""
    if hits.shape[-1] == 0:
        return np.full(hits.shape[:-1], math.inf)
    i = hits.argmax(axis=-1)
    found = np.take_along_axis(hits, i[..., None], axis=-1)[..., 0]
    return np.where(found, times[i], math.inf)


def triggers(trade: dict, day: dict) -> np.ndarray:
    """When each exit (`EXITS`' order) decides to sell `trade`, as the engine would: inf if it
    doesn't. SPY's target and stop at SPY's quotes after the purchase, the option's target, stop
    and time stop at the option's quotes from the one it was bought on."""
    from spy0dte.exits import NO_TARGET as UNREACHED

    opened, way, entry, stop, paid = (trade[k] for k in ("opened", "way", "entry", "stop", "paid"))
    spy_t, spy_px = day["spy"]
    s0 = int(np.searchsorted(spy_t, opened, side="right"))
    st, sp = spy_t[s0:], spy_px[s0:]
    o_t, o_b = day["options"][trade["symbol"]][:2]
    o0 = int(np.searchsorted(o_t, opened, side="left"))
    ot, ob = o_t[o0:], o_b[o0:]
    change = ob / paid - 1

    target_at = np.full((len(TARGETS), len(STOPS)), math.inf)
    stop_at = np.full(len(STOPS), math.inf)
    for j, (kind, at) in enumerate(STOPS.values()):
        scale = at if kind == SPY else 1.0
        level = stop if scale == 1.0 else entry - (entry - stop) * scale  # as the strategy does
        risk = abs(entry - level)
        ratios = [(aim[1] if aim is not None and aim[0] == SPY else UNREACHED) / scale
                  for aim in TARGETS.values()]  # fmt: skip
        aims = np.array([entry + way * r * risk for r in ratios])
        target_at[:, j] = _first((sp[None, :] - aims[:, None]) * way >= 0, st)
        if kind == SPY:
            stop_at[j] = _first((sp - level) * way <= 0, st)
        else:
            stop_at[j] = _first(change <= -at, ot)
    for i, aim in enumerate(TARGETS.values()):
        if aim is not None and aim[0] == OPTION:
            target_at[i] = np.minimum(target_at[i], _first(change >= aim[1], ot))
    time_at = np.full(len(TIMES), math.inf)
    since = (ot - ot % 60) - _minute(opened)
    for k, minutes in enumerate(TIMES.values()):
        if minutes is None:
            continue
        due = np.flatnonzero(since >= minutes * 60)
        if due.size and ob[due[0]] <= paid:
            time_at[k] = ot[due[0]]
    every = np.minimum(np.minimum(target_at[:, :, None], stop_at[None, :, None]),
                       time_at[None, None, :])  # fmt: skip
    return every.reshape(-1)


def follow(trade: dict, day: dict, end: dict, fees) -> np.ndarray:
    """What each exit (`EXITS`' order) makes of `trade` after fees. Each sells at the bid of
    the first quote `LATENCY` after it decides, unless the engine sold first: a trade the engine
    closed itself (`own_at` None: the close, a news pause, the loss limit) keeps the engine's
    result after then; one closed by its own stop is followed on to the next of those."""
    from spy0dte.models import parse_option_symbol

    paid, qty = trade["paid"], trade["qty"]
    _, _, sell_t, sell_b = day["options"][trade["symbol"]]
    bought = fees(Side.BUY, qty, paid)
    cache: dict[float, float] = {}

    def made(price: float) -> float:
        if price not in cache:
            cache[price] = (price - paid) * MULTIPLIER * qty - bought - fees(Side.SELL, qty, price)
        return cache[price]

    def sold(at: float) -> tuple[float, float]:
        """When and for what a sale decided at `at` fills: at expiry, its value then."""
        i = int(np.searchsorted(sell_t, at + LATENCY, side="left"))
        if i < len(sell_t):
            return float(sell_t[i]), made(float(sell_b[i]))
        spot = float(day["spy"][1][-1])
        strike = parse_option_symbol(trade["symbol"])[2]
        value = max(0.0, (spot - strike) * trade["way"])
        return math.inf, (value - paid) * MULTIPLIER * qty - bought

    decided = triggers(trade, day)
    out = np.empty(len(EXITS))
    if trade["own_at"] is None:  # the engine sold it at `closed`, for `pnl`
        for i, at in enumerate(decided):
            when, pnl = sold(at) if at < math.inf else (math.inf, 0.0)
            out[i] = pnl if when < trade["closed"] - 1e-6 else trade["pnl"]
        return np.round(out, 2)
    opened = trade["opened"]
    stops = [end["flatten"], *(p for p in end["pauses"] if p > opened)]
    if end["halt"] is not None and end["halt"] >= opened:
        stops.append(end["halt"])
    last = min(stops)
    at_end = sold(last)[1]
    for i, at in enumerate(decided):
        out[i] = sold(at)[1] if at < last else at_end
    return np.round(out, 2)


def record_day(data_dir: Path, day: date, names: list[str], book_dir: Path | None = None):
    """Each trade of `day` (no target, its own stop) and what every exit makes of it; None if the
    day can't be replayed."""
    from spy0dte import history
    from spy0dte.backtest import FEE_MODELS
    from spy0dte.real_prices import _context, day_events

    built = day_events(data_dir, day, book_dir)
    if built is None:
        return None
    events, have_vix, source = built
    names = [n for n in names if have_vix or not history.reads_vix(n)]
    found = followed_day(events, names, lambda n: maker(n, RECORDED), _context(data_dir, day),
                         FEE_MODELS["tastytrade"].order_fees)  # fmt: skip
    spy = [e for e in events if getattr(e, "symbol", "") == "SPY" and hasattr(e, "high")]
    session = [b for b in spy if time(9, 30) <= b.start.astimezone(ET).time() < time(16)]
    move = ((max(b.high for b in session) - min(b.low for b in session)) / session[0].open
            if session else None)  # fmt: skip
    return found | {"day": str(day), "source": source, "move": move}


def followed_day(events: list, names: list[str], make, context: dict, fees) -> dict:
    """`names` traded through the engine on `events` (`make(name)` builds each), every trade
    followed under every exit."""
    from spy0dte.backtest import FreshEachDay, run_many

    noted: dict[str, list] = {n: [] for n in names}
    facts: dict[str, dict] = {n: {} for n in names}
    makers = [FreshEachDay(lambda n=n: _noting(make(n)(), noted[n], facts[n])) for n in names]
    results = run_many(events, makers, **context)
    symbols = {t["symbol"] for n in names for t in noted[n]}
    day = prices(events, symbols)
    who, minute, pnl, made = [], [], [], []
    mismatched = 0
    for k, (name, result) in enumerate(zip(names, results, strict=True)):
        if not facts[name]:
            continue
        end = ends(facts[name], day["every"])
        by_open = {round(t["opened"], 3): t for t in noted[name]}
        for engine_trade in result.trades:
            trade = by_open.get(round(engine_trade.opened.timestamp(), 3))
            if trade is None or trade["spread"] or trade["entry"] is None:
                continue
            trade["pnl"], trade["closed"] = engine_trade.pnl, engine_trade.closed.timestamp()
            row = follow(trade, day, end, fees)
            mismatched += abs(row[INDEX[RECORDED]] - engine_trade.pnl) > 0.011
            local = engine_trade.opened.astimezone(ET)
            who.append(k)
            minute.append(local.hour * 60 + local.minute - 570)
            pnl.append(engine_trade.pnl)
            made.append(row)
    return {
        "names": names, "who": np.array(who, dtype=np.int16),
        "minute": np.array(minute, dtype=np.int16), "pnl": np.array(pnl),
        "made": np.array(made).reshape(-1, len(EXITS)), "mismatched": int(mismatched),
    }  # fmt: skip


# --- every day, kept ---


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-x{METHOD}"


def _save(path: Path, found: dict) -> None:
    info = {k: found[k] for k in ("day", "source", "move", "names", "mismatched")}
    info["version"] = version()
    with path.open("wb") as f:
        np.savez_compressed(
            f, who=found["who"], minute=found["minute"], pnl=found["pnl"],
            made=found["made"].astype(np.float32), info=np.array(json.dumps(info)),
        )  # fmt: skip


def _load(path: Path, current: str) -> dict | None:
    try:
        with np.load(path, allow_pickle=False) as kept:
            info = json.loads(str(kept["info"]))
            if info.get("version") != current:
                return None
            return info | {k: kept[k] for k in ("who", "minute", "pnl", "made")}
    except (OSError, ValueError, KeyError):
        return None


def _run(data_dir: Path, day: date, names: list[str]):
    try:
        return day, record_day(data_dir, day, names)
    except Exception as e:  # one bad day mustn't stop the rest
        return day, {"error": f"{type(e).__name__}: {e}"}


def record(data_dir: Path, days: list[date], log=print, processes: int = 6) -> int:
    folder = data_dir / DAYS
    folder.mkdir(parents=True, exist_ok=True)
    current = version()
    todo = [d for d in days if _load(folder / f"{d}.npz", current) is None]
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
            _save(folder / f"{day}.npz", found)
            done += 1
            if n % 25 == 0 or n == len(todo):
                log(f"  {n} of {len(todo)} days")
    return done


def kept_days(data_dir: Path, first: date, last: date) -> list[dict]:
    current = version()
    out = []
    for path in sorted((data_dir / DAYS).glob("*.npz")):
        day = date.fromisoformat(path.stem)
        if first <= day <= last and (kept := _load(path, current)) is not None:
            out.append(kept)
    return out


# --- each strategy's own choice ---


def totals_of(days: list[dict], names: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """Each day, each strategy's total under every exit, and its trades."""
    at = {n: k for k, n in enumerate(names)}
    totals = np.zeros((len(days), len(names), len(EXITS)))
    counts = np.zeros((len(days), len(names)), dtype=int)
    for d, day in enumerate(days):
        if not len(day["who"]):
            continue
        ks = np.array([at[day["names"][w]] for w in day["who"]])
        np.add.at(totals[d], ks, day["made"].astype(float))
        np.add.at(counts[d], ks, 1)
    return totals, counts


def walk_choices(totals: np.ndarray, counts: np.ndarray, among: list[list[int]],
                 now: np.ndarray) -> np.ndarray:  # fmt: skip
    """Each day, each strategy's exit: from `FIRST_CHOICE` on, chosen again every `REFIT_DAYS`
    among `among[k]` by the best total on the days before only (with `MIN_TRADES` before);
    as traded now (`now`) until then."""
    choice = np.tile(now, (totals.shape[0], 1))
    for start in range(FIRST_CHOICE, totals.shape[0], REFIT_DAYS):
        before = totals[:start].sum(axis=0)
        took = counts[:start].sum(axis=0)
        for k, options in enumerate(among):
            if took[k] >= MIN_TRADES:
                choice[start : start + REFIT_DAYS, k] = options[int(np.argmax(before[k, options]))]
    return choice


def _columns(comparison, names, now_targets, totals, counts) -> np.ndarray:
    """Each day, the exit each strategy trades under `comparison`."""
    now = np.array([INDEX[(now_targets[n], OWN_STOP, NO_TIME)] for n in names])
    kind, which = comparison
    if kind == "walk":
        among = [candidates(which, now_targets[n]) for n in names]
        return walk_choices(totals, counts, among, now)
    return np.tile([column(comparison, now_targets[n]) for n in names], (totals.shape[0], 1))


# --- judged ---


def _worst(values: list[float], share: float = 0.05) -> float | None:
    if not values:
        return None
    worst = sorted(values)[: max(1, math.ceil(len(values) * share))]
    return round(statistics.fmean(worst), 2)


def judge(days: list[dict], now_targets: dict[str, str], tried: int = TRIED) -> dict:
    """Each comparison against as traded now, all strategies together, by day; and described,
    what each does to the large losses. A choice made from a strategy's past is judged from its
    first choice on."""
    from spy0dte.reward_risk import _judged

    names = sorted(now_targets)
    totals, counts = totals_of(days, names)
    n_days = len(days)
    rows, ks = np.arange(n_days)[:, None], np.arange(len(names))[None, :]
    now_cols = np.array([INDEX[(now_targets[n], OWN_STOP, NO_TIME)] for n in names])
    now_daily = totals[rows, ks, now_cols[None, :]].sum(axis=1)
    moves = sorted(d["move"] for d in days if d.get("move") is not None)
    big = moves[int(len(moves) * 0.8)] if moves else None
    at = {n: k for k, n in enumerate(names)}
    out = []
    for comparison in COMPARISONS:
        cols = _columns(comparison, names, now_targets, totals, counts)
        daily = totals[rows, ks, cols].sum(axis=1)
        first = FIRST_CHOICE if comparison[0] == "walk" else 0
        judged_days = range(first, n_days)
        diffs = [float(daily[d] - now_daily[d]) for d in judged_days]
        found = _judged(diffs, tried)
        half = len(diffs) // 2
        halves = [statistics.fmean(p) if p else 0.0 for p in (diffs[:half], diffs[half:])]
        found["halves"] = [round(h, 2) for h in halves]
        found["finalist"] = bool(found["low"] is not None and found["low"] > 0
                                 and all(h > 0 for h in halves))  # fmt: skip
        with_it, now_it = [], []
        for d in judged_days:
            day = days[d]
            if not len(day["who"]):
                continue
            k_of = np.array([at[day["names"][w]] for w in day["who"]])
            made = day["made"].astype(float)
            idx = np.arange(len(k_of))
            with_it += made[idx, cols[d, k_of]].tolist()
            now_it += made[idx, now_cols[k_of]].tolist()
        days_with = [float(daily[d]) for d in judged_days]
        days_now = [float(now_daily[d]) for d in judged_days]
        found |= {
            "net": round(sum(with_it), 2), "net_as_now": round(sum(now_it), 2),
            "trades": len(with_it),
            "per_trade": round(statistics.fmean(with_it), 2) if with_it else None,
            "per_trade_as_now": round(statistics.fmean(now_it), 2) if now_it else None,
            "changed": sum(abs(a - b) > 0.005 for a, b in zip(with_it, now_it, strict=True)),
            "worst_day": round(min(days_with), 2) if days_with else None,
            "worst_day_as_now": round(min(days_now), 2) if days_now else None,
            "worst_5pct_days": _worst(days_with), "worst_5pct_days_as_now": _worst(days_now),
            "worst_trade": round(min(with_it), 2) if with_it else None,
            "worst_trade_as_now": round(min(now_it), 2) if now_it else None,
            "big_losses": sum(v < -BIG_LOSS for v in with_it),
            "big_losses_as_now": sum(v < -BIG_LOSS for v in now_it),
            "won": round(sum(v > 0 for v in with_it) / len(with_it), 3) if with_it else None,
            "won_as_now": round(sum(v > 0 for v in now_it) / len(now_it), 3) if now_it else None,
        }  # fmt: skip
        if big is not None:
            on_big = [v for v, d in zip(diffs, judged_days, strict=True)
                      if (days[d]["move"] or 0) >= big]  # fmt: skip
            rest = [v for v, d in zip(diffs, judged_days, strict=True)
                    if (days[d]["move"] or 0) < big]  # fmt: skip
            found["big_days"] = round(statistics.fmean(on_big), 2) if on_big else None
            found["other_days"] = round(statistics.fmean(rest), 2) if rest else None
        if comparison[0] == "walk":
            found["latest"] = {n: describe(EXITS[int(cols[-1, k])]) for k, n in enumerate(names)}
        out.append({"comparison": key(comparison), **found})
    return {"days": n_days, "trades": int(counts.sum()), "strategies": len(names),
            "first": days[0]["day"] if days else None, "last": days[-1]["day"] if days else None,
            "tried": tried, "mismatched": sum(d.get("mismatched", 0) for d in days),
            "comparisons": out, "strategy_rows": _by_strategy(names, now_targets, totals, counts),
            "every_exit": _every_exit(totals), "as_now": now_targets}  # fmt: skip


def _by_strategy(names, now_targets, totals, counts) -> list[dict]:
    """Described: each strategy as now, its own choices (from its past only), and the exit
    that did best over all the days, which is hindsight."""
    rows = []
    days = np.arange(totals.shape[0])
    walked = {w: _columns(("walk", w), names, now_targets, totals, counts) for w in WALKS}
    for k, name in enumerate(names):
        now = INDEX[(now_targets[name], OWN_STOP, NO_TIME)]
        total = totals[:, k].sum(axis=0)
        best = int(np.argmax(total))
        row = {
            "name": name,
            "target_now": now_targets[name],
            "trades": int(counts[:, k].sum()),
            "net_as_now": round(float(total[now]), 2),
            "hindsight": describe(EXITS[best]),
            "net_hindsight": round(float(total[best]), 2),
        }
        for walk, cols in walked.items():
            chosen = totals[days, k, cols[:, k]][FIRST_CHOICE:].sum()
            as_now = totals[FIRST_CHOICE:, k, now].sum()
            row[f"walk {walk}"] = round(float(chosen - as_now), 2)
        rows.append(row)
    return rows


def _every_exit(totals: np.ndarray) -> list[dict]:
    """Described, hindsight: every strategy at the same exit, the ten best and the ten worst."""
    each = totals.sum(axis=(0, 1))
    order = np.argsort(-each)
    pick = [*order[:10], *order[-10:]]
    return [{"exit": describe(EXITS[int(i)]), "net": round(float(each[i]), 2)} for i in pick]


def explore(data_dir: Path, log=print, processes: int = 6) -> dict:
    from spy0dte.real_prices import days_to_replay

    (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
    record(data_dir, days_to_replay(data_dir, *EXPLORE), log, processes)
    found = judge(kept_days(data_dir, *EXPLORE), as_now(data_dir)) | {"method": METHOD}
    (data_dir / EXPLORE_FILE).write_text(json.dumps(found, indent=1))
    return found


# --- the full engine: the finalists, then the check ---


def _plans(comparisons: list[tuple[str, str]], days: list[dict], judged_from: int,
           now_targets: dict[str, str]) -> list[dict]:  # fmt: skip
    """For each of `days` from `judged_from`, the exit each strategy trades under each
    comparison and as now, a choice made from the shortcut's days before."""
    names = sorted(now_targets)
    totals, counts = totals_of(days, names)
    cols = {key(c): _columns(c, names, now_targets, totals, counts) for c in comparisons}
    now = {n: (now_targets[n], OWN_STOP, NO_TIME) for n in names}
    out = []
    for d in range(judged_from, len(days)):
        plan = {AS_NOW: now}
        for c in comparisons:
            plan[key(c)] = {n: EXITS[int(cols[key(c)][d, k])] for k, n in enumerate(names)}
        out.append({"day": days[d]["day"], "plan": plan})
    return out


def engine_day(data_dir: Path, day: date, plan: dict[str, dict[str, tuple]]):
    """Each plan (strategy: exit) traded by the full engine on `day`, re-entries and all:
    {key: [trades, P&L after fees]}; None if the day can't be replayed."""
    from spy0dte import history
    from spy0dte.backtest import FreshEachDay, run_many
    from spy0dte.real_prices import _context, day_events

    built = day_events(data_dir, day)
    if built is None:
        return None
    events, have_vix, _ = built
    keys = list(plan)
    names = [n for n in plan[AS_NOW] if have_vix or not history.reads_vix(n)]
    makers = [FreshEachDay(maker(n, tuple(plan[k][n]))) for k in keys for n in names]
    results = iter(run_many(events, makers, **_context(data_dir, day)))
    runs = {}
    for k in keys:
        rs = [next(results) for _ in names]
        runs[k] = [sum(len(r.trades) for r in rs), round(sum(r.net_pnl for r in rs), 2)]
    return {"day": str(day), "runs": runs}


def _engine_run(data_dir: Path, day: date, plan: dict):
    try:
        return day, engine_day(data_dir, day, plan)
    except Exception as e:
        return day, {"error": f"{type(e).__name__}: {e}"}


def _engine_days(data_dir: Path, plans: list[dict], log, processes: int) -> list[dict]:
    out = []
    days = [date.fromisoformat(p["day"]) for p in plans]
    args = ([data_dir] * len(plans), days, [p["plan"] for p in plans])
    with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
        for n, (day, found) in enumerate(pool.map(_engine_run, *args), 1):
            if found is None:
                continue
            if "error" in found:
                log(f"  {day}: {found['error']}")
                continue
            out.append(found)
            if n % 25 == 0 or n == len(plans):
                log(f"  {n} of {len(plans)} days")
    return sorted(out, key=lambda d: d["day"])


def engine_judged(days: list[dict], wanted: list[str], tried: int) -> dict:
    """Each wanted comparison against as traded now, by day, from the full engine's runs."""
    from spy0dte.reward_risk import _judged

    out = []
    for k in wanted:
        diffs = [d["runs"][k][1] - d["runs"][AS_NOW][1] for d in days]
        found = _judged(diffs, tried)
        half = len(diffs) // 2
        halves = [statistics.fmean(p) if p else 0.0 for p in (diffs[:half], diffs[half:])]
        found |= {"comparison": k, "halves": [round(h, 2) for h in halves],
                  "trades": sum(d["runs"][k][0] for d in days),
                  "trades_as_now": sum(d["runs"][AS_NOW][0] for d in days),
                  "net": round(sum(d["runs"][k][1] for d in days), 2),
                  "net_as_now": round(sum(d["runs"][AS_NOW][1] for d in days), 2)}  # fmt: skip
        found["passed"] = bool(found["low"] is not None and found["low"] > 0
                               and all(h > 0 for h in halves))  # fmt: skip
        out.append(found)
    return {"days": len(days), "first": days[0]["day"] if days else None,
            "last": days[-1]["day"] if days else None, "checked": out,
            "passed": [c["comparison"] for c in out if c["passed"]]}  # fmt: skip


def _finalists(data_dir: Path) -> list[tuple[str, str]]:
    explored = json.loads((data_dir / EXPLORE_FILE).read_text())
    by_key = {key(c): c for c in COMPARISONS}
    return [by_key[c["comparison"]] for c in explored["comparisons"] if c["finalist"]]


def explore_full(data_dir: Path, log=print, processes: int = 6) -> dict:
    """The shortcut's finalists through the full engine on the exploring days, against the bar
    they were picked by (`TRIED`)."""
    from spy0dte.real_prices import days_to_replay

    wanted = _finalists(data_dir)
    found: dict = {"finalists": [key(c) for c in wanted], "method": METHOD, "passed": []}
    if wanted:
        record(data_dir, days_to_replay(data_dir, *EXPLORE), log, processes)
        days = kept_days(data_dir, *EXPLORE)
        now_targets = json.loads((data_dir / EXPLORE_FILE).read_text())["as_now"]
        fixed = [c for c in wanted if c[0] != "walk"]
        walks = [c for c in wanted if c[0] == "walk"]
        runs: dict[str, list] = {}
        for group, start in ((fixed, 0), (walks, FIRST_CHOICE)):
            if group:
                kept = _engine_days(data_dir, _plans(group, days, start, now_targets), log,
                                    processes)  # fmt: skip
                judged = engine_judged(kept, [key(c) for c in group], TRIED)
                runs[str(start)] = kept
                found["passed"] += judged["passed"]
                found.setdefault("checked", []).extend(judged["checked"])
        found["days_kept"] = runs
    (data_dir / FULL_FILE).write_text(json.dumps(found, indent=1))
    return found


def check(data_dir: Path, log=print, processes: int = 6) -> dict:
    """The finalists that passed the full engine, once, on the checking days with the full
    engine (docs/EXIT-CHOICES.md); a strategy's own choice made from the shortcut's record of
    every day before. Refused once run: a check is never redone."""
    from spy0dte.real_prices import days_to_replay

    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run ({path}); it's never run again.")
    if not (data_dir / FULL_FILE).exists():
        raise SystemExit(
            "The finalists haven't been through the full engine: --explore-full first."
        )
    passed = set(json.loads((data_dir / FULL_FILE).read_text())["passed"])
    wanted = [c for c in _finalists(data_dir) if key(c) in passed]
    found: dict = {"finalists": [key(c) for c in wanted], "method": METHOD, "passed": []}
    if wanted:
        for span in (EXPLORE, CHECK):  # the explore's days again only if the code has changed
            record(data_dir, days_to_replay(data_dir, *span), log, processes)
        explored = kept_days(data_dir, *EXPLORE)
        days = explored + kept_days(data_dir, *CHECK)
        now_targets = json.loads((data_dir / EXPLORE_FILE).read_text())["as_now"]
        kept = _engine_days(data_dir, _plans(wanted, days, len(explored), now_targets), log,
                            processes)  # fmt: skip
        found |= engine_judged(kept, [key(c) for c in wanted], len(wanted))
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
        print(f"{found['days']} days, {found['trades']} trades, shortcut off on "
              f"{found['mismatched']}")  # fmt: skip
        for c in found["comparisons"]:
            print(f"{c['comparison']:24} {c['per_day']:>9} [{c['low']}, {c['high']}] "
                  f"{c['verdict']:8} {'FINALIST' if c['finalist'] else ''}")  # fmt: skip
    if args.explore_full:
        found = explore_full(args.data, processes=args.processes)
        print(json.dumps({k: v for k, v in found.items() if k != "days_kept"}, indent=1))
    if args.check:
        print(json.dumps(check(args.data, processes=args.processes), indent=1))


if __name__ == "__main__":
    main()
