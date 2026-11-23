"""The exit lab: how each strategy's entries would have done with other exits.

A strategy's entry and its exit are separate choices, and the exit (how far the target,
how tight the stop, how long to hold, whether to trail the stop) often decides whether it
makes money. Testing every exit with full backtests would take hours, so this works in
two steps, once per recorded day:

1. Signals: replay the day through each strategy that buys options, without trading,
   and note every entry it would have made (when the news pause and the cutoffs allow):
   the time, the direction, SPY's price, and its stop and target.
2. Exits: for each signal, buy the option the bot would have (the call or put nearest
   SPY with a tight spread, at the ask a quarter second later), then follow SPY's quotes
   and apply each exit in the grid: sell at the bid once SPY reaches the target, the
   stop (fixed, or trailing behind the best price), the time limit, or the 3:45 PM
   flatten. Fees as in backtests.

Signals are taken one at a time, as the bot would: while in a trade (and its cooldown)
it misses the signals that come, so a longer hold can mean fewer trades.

Targets are reward : risk ratios, measured against the stop: with the stop at half the
strategy's own distance and a 2 : 1 target, the target is 1x the original distance.

It's an estimate. The bot and the full backtest also fill only on real quotes over time,
and use a strategy's other rules (option-price exits, trading each level once a day). A
promising exit is worth confirming in the backtest lab (`fixed_target_r`, `stop_scale`,
`max_hold`, `trail_r`) before trusting it, and on days it wasn't chosen from.

    uv run spy0dte-research            # research the recorded days not done yet
    uv run spy0dte-research --redo     # all of them again
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from bisect import bisect_left, bisect_right
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

import numpy as np

from spy0dte.models import ET, Bar, Side, parse_option_symbol

RESEARCH_DIR = "research"
METHOD = 1  # bump when the method changes, so saved days are redone

TARGETS: tuple[float | None, ...] = (0.5, 1.0, 1.5, 2.0, 3.0, 5.0, None)  # None: no target
STOPS = (0.5, 0.75, 1.0, 1.5, 2.0)  # times the strategy's own stop distance
HOLDS: tuple[int | None, ...] = (5, 10, 20, 30, 60, None)  # minutes; None: to the flatten
TRAILS = (0.0, 0.5, 1.0, 1.5)  # risks behind the best price; 0: no trailing stop
LATENCY = 0.25  # seconds, as the simulated broker
MIN_TRADES = 5  # for a "best" exit to count, over the days it's chosen from


@dataclass(frozen=True, slots=True)
class Exit:
    target: float | None  # reward : risk; None: no target
    stop: float  # times the strategy's own stop distance
    hold: int | None  # minutes; None: until the flatten
    trail: float  # trailing stop, in risks behind the best price; 0: off

    def describe(self) -> str:
        target = f"{self.target:g} : 1 target" if self.target else "no target"
        hold = f"{self.hold} min" if self.hold else "all day"
        trail = f", trailing {self.trail:g}R" if self.trail else ""
        return f"{target}, {self.stop:g}x stop, {hold}{trail}"


GRID = [Exit(t, s, h, tr) for t in TARGETS for s in STOPS for h in HOLDS for tr in TRAILS]
AS_IS = len(GRID)  # the column after the grid: the strategy's own exits


@dataclass(frozen=True, slots=True)
class Signal:
    time: float  # epoch seconds, when the bot would send the order
    direction: int  # +1 call, -1 put
    spot: float  # SPY at the signal (the candle's close)
    stop: float
    target: float


@dataclass(frozen=True, slots=True)
class Rules:
    """The strategy's own settings that matter here."""

    hold_minutes: float
    trail_r: float
    cooldown_minutes: float
    max_trades: int
    strike_offset: int
    max_spread: float
    entry_slippage: float
    entry_timeout: float
    min_reward_to_cost: float
    est_delta: float
    est_fees: float


def rules_of(strategy) -> Rules:
    s = strategy.s
    return Rules(
        s.max_hold.total_seconds() / 60,
        s.trail_r,
        s.cooldown_candles * s.candle_minutes,
        s.max_trades_per_day,
        s.strike_offset,
        s.max_spread,
        s.entry_slippage,
        s.entry_timeout.total_seconds(),
        s.min_reward_to_cost,
        s.est_delta,
        s.est_fees_round_trip,
    )


def researchable() -> list[str]:
    """The strategies that buy options (credit spreads have their own kind of exits)."""
    from spy0dte.strategies import STRATEGIES

    return [n for n in STRATEGIES if STRATEGIES[n]().s.style != "spread"]


# --- step 1: signals ---


def recorder(name: str, found: dict[str, list[Signal]], also=None):
    """A factory making strategy `name` so that it notes each entry in `found[name]` (when
    the news pause and the cutoffs allow one) instead of making it. `also`, if given, is
    called with each entry noted, for what else is worth keeping about the moment:
    `also(name, strategy, setup, candle, snap, ctx)`."""
    from spy0dte.strategies import STRATEGIES

    def make():
        strategy = STRATEGIES[name]()

        def record(setup, candle, snap, ctx) -> None:
            if ctx.guard.entry_block(ctx.now) is None:
                found[name].append(
                    Signal(
                        ctx.now.timestamp(), setup.direction, candle.close, setup.stop, setup.target
                    )
                )
                if also is not None:
                    also(name, strategy, setup, candle, snap, ctx)

        strategy._enter = record  # note the entry instead of making it
        return strategy

    return make


def collect_signals(data_dir: Path, day: date, names: list[str]) -> dict[str, list[Signal]]:
    """Every entry each strategy would have made on `day`, without trading."""
    from spy0dte.backtest import FreshEachDay, early_closes, load_day, run_many
    from spy0dte.flows import load_flows
    from spy0dte.headlines import HeadlineStore, load_headlines
    from spy0dte.market import daily_history
    from spy0dte.markets import load_markets
    from spy0dte.news import load_events
    from spy0dte.overnight import load_briefings
    from spy0dte.strategies import STRATEGIES

    found: dict[str, list[Signal]] = {n: [] for n in names}

    # Signals come from SPY's candles (and the index levels): skip the option quotes, which
    # are most of the day's events, except for strategies that price options themselves.
    quoting = [n for n in names if getattr(STRATEGIES[n](), "needs_option_quotes", False)]
    for group, everything in ((quoting, True), ([n for n in names if n not in quoting], False)):
        if not group:
            continue
        events = (
            e
            for e in load_day(data_dir, day)
            if everything or isinstance(e, Bar) or parse_option_symbol(e.symbol) is None
        )
        run_many(
            events,
            [FreshEachDay(recorder(n, found)) for n in group],
            early_closes=early_closes(data_dir),
            news=load_events(data_dir),
            headlines=HeadlineStore(load_headlines(data_dir)),
            daily=daily_history(data_dir),
            briefings=load_briefings(data_dir),
            flows=load_flows(data_dir, [day]),
            markets=load_markets(data_dir, [day]),
        )
    return found


# --- step 2: exits ---


class DayQuotes:
    """One day's quotes as arrays: SPY's midpoint, and each option's bid and ask."""

    def __init__(self, path: Path) -> None:
        spy_t: list[float] = []
        spy_mid: list[float] = []
        options: dict[str, tuple[list[float], list[float], list[float]]] = {}
        latest = -math.inf
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                t = datetime.fromisoformat(row["ts"]).timestamp()
                latest = t if t > latest else latest  # time never runs backwards
                bid, ask = float(row["bid"]), float(row["ask"])
                if ask <= 0 or bid < 0 or bid > ask:
                    continue  # empty or crossed: not tradeable
                symbol = row["symbol"]
                if symbol == "SPY":
                    spy_t.append(latest)
                    spy_mid.append((bid + ask) / 2)
                elif parse_option_symbol(symbol):
                    rows = options.setdefault(symbol, ([], [], []))
                    rows[0].append(latest)
                    rows[1].append(bid)
                    rows[2].append(ask)
        self.spy_t, self.spy_mid = np.array(spy_t), np.array(spy_mid)
        self.options = {
            s: (np.array(t), np.array(b), np.array(a)) for s, (t, b, a) in options.items()
        }
        self.strikes: dict[str, list[tuple[float, str]]] = {"C": [], "P": []}
        for symbol in options:
            _, right, strike = parse_option_symbol(symbol)
            self.strikes[right].append((strike, symbol))
        for right in self.strikes:
            self.strikes[right].sort()

    def spy_at(self, t: float) -> float | None:
        i = bisect_right(self.spy_t, t) - 1
        return float(self.spy_mid[i]) if i >= 0 else None

    def _latest(self, symbol: str, t: float) -> tuple[float, float] | None:
        times, bids, asks = self.options[symbol]
        i = bisect_right(times, t) - 1
        return (float(bids[i]), float(asks[i])) if i >= 0 else None

    def pick(self, right: str, spot: float, t: float, rules: Rules):
        """The option the bot would buy: (symbol, bid, ask), or None. As
        OptionScalper._pick_option."""
        mine = self.strikes[right]
        if not mine:
            return None
        if rules.strike_offset:
            nearest = min(range(len(mine)), key=lambda i: abs(mine[i][0] - spot))
            i = nearest + (-1 if right == "C" else 1) * rules.strike_offset
            candidates = [mine[i][1]] if 0 <= i < len(mine) else []
        else:
            candidates = [s for _, s in sorted((abs(k - spot), s) for k, s in mine)][:3]
        for symbol in candidates:
            q = self._latest(symbol, t)
            if q and q[0] > 0 and q[1] - q[0] <= rules.max_spread:
                return symbol, q[0], q[1]
        return None

    def buy(self, symbol: str, sent: float, limit: float, timeout: float):
        """(time, price) of a buy at `limit` sent at `sent`: the first quote from a
        quarter second later whose ask is at or under the limit, within the timeout."""
        times, _, asks = self.options[symbol]
        start, end = bisect_left(times, sent + LATENCY), bisect_right(times, sent + timeout)
        for i in range(start, end):
            if asks[i] <= limit + 1e-9:
                return float(times[i]), float(asks[i])
        return None

    def sell(self, symbol: str, sent: float) -> tuple[float, float]:
        """(time, price) of a sale sent at `sent`: the bid on the first quote from a
        quarter second later (or the day's last bid)."""
        times, bids, _ = self.options[symbol]
        i = min(bisect_left(times, sent + LATENCY), len(times) - 1)
        return float(times[i]), float(bids[i])

    def best_bid(self, symbol: str, start: float, end: float) -> float | None:
        times, bids, _ = self.options[symbol]
        i, j = bisect_left(times, start), bisect_right(times, end)
        return float(bids[i:j].max()) if j > i else None


def _fees(price: float, side: Side) -> float:
    from spy0dte.backtest import FEE_MODELS

    return FEE_MODELS["tastytrade"].order_fees(side, 1, price)


@dataclass(slots=True)
class Outcome:
    pnl: float
    exit_time: float
    minutes: float


def outcomes(
    quotes: DayQuotes, signal: Signal, rules: Rules, flatten: float
) -> tuple[list[Outcome | None], dict] | None:
    """How one signal would have ended with each exit in GRID, then the strategy's own
    (AS_IS), and the path's stats; None if the bot couldn't have bought an option."""
    risk = abs(signal.spot - signal.stop)
    spot = quotes.spy_at(signal.time)
    if risk <= 0 or spot is None or signal.time >= flatten:
        return None
    right = "C" if signal.direction > 0 else "P"
    picked = quotes.pick(right, spot, signal.time, rules)
    if picked is None:
        return None
    symbol, bid, ask = picked
    filled = quotes.buy(symbol, signal.time, ask + rules.entry_slippage, rules.entry_timeout)
    if filled is None:
        return None
    opened, paid = filled
    first = bisect_left(quotes.spy_t, opened)
    last = min(bisect_left(quotes.spy_t, flatten), len(quotes.spy_t) - 1)
    if first > last:
        return None
    times = quotes.spy_t[first : last + 1]
    x = (quotes.spy_mid[first : last + 1] - signal.spot) * signal.direction / risk  # in risks
    high, low = np.maximum.accumulate(x), np.minimum.accumulate(x)
    n = len(x)

    def first_at_or_above(level: float) -> int:  # the target
        i = int(np.searchsorted(high, level, "left"))
        return i if i < n else n

    def first_at_or_below(level: float) -> int:  # a fixed stop (level < 0)
        i = int(np.searchsorted(-low, -level, "left"))
        return i if i < n else n

    def first_trailing(stop: float, trail: float) -> int:  # stop and trail in risks
        hit = x <= np.maximum(-stop, high - trail)
        return int(np.argmax(hit)) if hit.any() else n

    def at_minutes(minutes: float | None) -> int:
        if minutes is None:
            return n - 1
        return min(int(np.searchsorted(times, opened + minutes * 60, "left")), n - 1)

    costs = (ask - bid) * 100 + rules.est_fees
    exits: dict[int, tuple[float, float]] = {}  # index -> (sale time, price)

    def result(target: float | None, stop_scale: float, hold: float | None, trail: float):
        # the bot skips a trade whose target wouldn't cover its costs enough times
        if rules.min_reward_to_cost and target is not None:
            reward = target * risk * rules.est_delta * 100
            if reward < rules.min_reward_to_cost * costs:
                return None
        stop_at = (
            first_trailing(stop_scale, trail * stop_scale)
            if trail
            else first_at_or_below(-stop_scale)
        )
        target_at = first_at_or_above(target) if target is not None else n
        i = min(target_at, stop_at, at_minutes(hold), n - 1)
        if i not in exits:
            exits[i] = quotes.sell(symbol, float(times[i]))
        sold_at, price = exits[i]
        pnl = (price - paid) * 100 - _fees(paid, Side.BUY) - _fees(price, Side.SELL)
        return Outcome(round(pnl, 2), sold_at, (sold_at - opened) / 60)

    grid = [
        result(e.target * e.stop if e.target is not None else None, e.stop, e.hold, e.trail)
        for e in GRID
    ]
    own_target = (signal.target - signal.spot) * signal.direction / risk
    grid.append(result(own_target, 1.0, rules.hold_minutes, rules.trail_r))

    hour = min(at_minutes(60) + 1, n)
    best_i = int(np.argmax(x))
    best_bid = quotes.best_bid(symbol, opened, float(times[-1]))
    stats = {
        "time": datetime.fromtimestamp(signal.time, ET).strftime("%H:%M"),
        "direction": signal.direction,
        "mfe": round(float(high[-1]), 2),  # best move for it, in risks, by the flatten
        "mae": round(float(low[-1]), 2),  # worst move against it
        "mfe_hour": round(float(high[hour - 1]), 2),  # within the first hour
        "mae_hour": round(float(low[hour - 1]), 2),
        "minutes_to_best": round((float(times[best_i]) - opened) / 60, 1),
        "option_best": round(best_bid / paid - 1, 3) if best_bid and paid > 0 else None,
        "paid": paid,
        "at": signal.time,
    }
    return grid, stats


def evaluate(
    quotes: DayQuotes, signals: list[Signal], rules: Rules, flatten: float
) -> tuple[np.ndarray, list[dict]]:
    """Totals for each exit (GRID, then AS_IS) with signals taken one at a time: an
    array of [pnl, trades, wins, minutes] rows. And each signal's path stats."""
    results, stats = [], []
    for signal in sorted(signals, key=lambda s: s.time):
        out = outcomes(quotes, signal, rules, flatten)
        if out is not None:
            results.append((signal.time, out[0]))
            stats.append(out[1])
    totals = np.zeros((len(GRID) + 1, 4))
    for c in range(len(GRID) + 1):
        free_at, trades = -math.inf, 0
        for t, grid in results:
            o = grid[c]
            if o is None or t < free_at:
                continue
            totals[c] += (o.pnl, 1, o.pnl > 0, o.minutes)
            trades += 1
            free_at = o.exit_time + rules.cooldown_minutes * 60
            if trades >= rules.max_trades:
                break
    return totals, stats


# --- a whole day, saved ---


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / RESEARCH_DIR / f"{day}.npz"


def research_day(data_dir: Path, day: date, names: list[str]) -> tuple[np.ndarray, dict, dict]:
    """[strategy, exit, (pnl, trades, wins, minutes)] for `names` on `day`, each strategy's
    signal stats, and every entry it would have sent, as [time, direction, SPY, stop,
    target, whether an option could be bought] (an entry whose limit order wouldn't fill has
    no result here, but it's a signal all the same)."""
    from spy0dte.backtest import early_closes
    from spy0dte.recorder import REGULAR_CLOSE
    from spy0dte.risk import RiskLimits
    from spy0dte.strategies import STRATEGIES

    signals = collect_signals(data_dir, day, names)
    quotes = DayQuotes(data_dir / "quotes" / f"{day}.csv")
    close = datetime.combine(day, early_closes(data_dir).get(day, REGULAR_CLOSE), tzinfo=ET)
    flatten = (close - RiskLimits().flatten_before_close).timestamp()
    table = np.zeros((len(names), len(GRID) + 1, 4))
    stats, entries = {}, {}
    for i, name in enumerate(names):
        table[i], stats[name] = evaluate(
            quotes, signals[name], rules_of(STRATEGIES[name]()), flatten
        )
        bought = {s["at"] for s in stats[name]}
        entries[name] = [
            [s.time, s.direction, s.spot, s.stop, s.target, s.time in bought]
            for s in sorted(signals[name], key=lambda s: s.time)
        ]
    return table, stats, entries


def run_day(data_dir: Path, day: date, names: list[str]) -> tuple[np.ndarray, dict, dict]:
    """research_day, split across processes like the scoreboard."""
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context

    from spy0dte.scoreboard import workers

    processes = workers()
    if processes <= 1 or len(names) < 2 * processes:
        return research_day(data_dir, day, names)
    shares = [names[i::processes] for i in range(processes)]
    table = np.zeros((len(names), len(GRID) + 1, 4))
    stats: dict = {}
    entries: dict = {}
    with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
        parts = pool.map(research_day, [data_dir] * processes, [day] * processes, shares)
        for share, (part, part_stats, part_entries) in zip(shares, parts, strict=True):
            for j, name in enumerate(share):
                table[names.index(name)] = part[j]
            stats |= part_stats
            entries |= part_entries
    return table, stats, entries


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-m{METHOD}"


def load_day(data_dir: Path, day: date) -> tuple[list[str], np.ndarray, dict] | None:
    """A saved day's research for the current code, or None."""
    path = _path(data_dir, day)
    if not path.exists():
        return None
    with np.load(path, allow_pickle=False) as saved:
        meta = json.loads(str(saved["meta"]))
        if meta["version"] != version():
            return None
        return meta["names"], saved["table"], meta["stats"]


def load_entries(data_dir: Path, day: date) -> dict[str, list[tuple[Signal, bool]]] | None:
    """Every entry each strategy would have sent on a saved day, with whether an option
    could be bought; None if the day isn't saved for the current code."""
    path = _path(data_dir, day)
    if not path.exists():
        return None
    with np.load(path, allow_pickle=False) as saved:
        meta = json.loads(str(saved["meta"]))
    if meta["version"] != version() or "entries" not in meta:
        return None
    return {
        name: [(Signal(*row[:5]), bool(row[5])) for row in rows]
        for name, rows in meta["entries"].items()
    }


def update(data_dir: Path, days: list[date], redo: bool = False, log=print) -> int:
    """Research the finished days not done yet (all of them with `redo`). Returns how
    many were done."""
    from spy0dte.scoreboard import finished

    names = researchable()
    done = 0
    for day in days:
        if not finished(day, datetime.now(ET)):
            continue
        saved = None if redo else load_day(data_dir, day)
        # (a day saved before every entry was kept is done again, to add them)
        if saved is not None and saved[0] == names and load_entries(data_dir, day) is not None:
            continue
        log(f"Researching exits for {len(names)} strategies on {day}...")
        table, stats, entries = run_day(data_dir, day, names)
        path = _path(data_dir, day)
        path.parent.mkdir(parents=True, exist_ok=True)
        meta = {"version": version(), "names": names, "stats": stats, "entries": entries}
        np.savez_compressed(path, table=table, meta=np.array(json.dumps(meta)))
        done += 1
    return done


# --- reading it back ---


def saved_days(data_dir: Path) -> dict[date, tuple[list[str], np.ndarray, dict]]:
    out = {}
    for path in sorted((data_dir / RESEARCH_DIR).glob("*.npz")):
        day = date.fromisoformat(path.stem)
        if (saved := load_day(data_dir, day)) is not None:
            out[day] = saved
    return out


def summary(data_dir: Path, names: list[str]) -> dict:
    """The exit lab's results for a group of strategies, added up: every exit's totals,
    the best ones, and a walk-forward check of choosing the best from earlier days."""
    days = saved_days(data_dir)
    per_day = []  # [exit, 4] for the group, each day
    signal_stats = []
    for day, (saved_names, table, stats) in days.items():
        rows = [saved_names.index(n) for n in names if n in saved_names]
        per_day.append((day, table[rows].sum(axis=0) if rows else np.zeros((len(GRID) + 1, 4))))
        if len(names) == 1 and names[0] in stats:
            signal_stats += [s | {"day": str(day)} for s in stats[names[0]]]
    total = sum((t for _, t in per_day), np.zeros((len(GRID) + 1, 4)))

    def exit_row(c: int, totals: np.ndarray) -> dict:
        pnl, trades, wins, minutes = totals[c]
        return {
            "exit": asdict(GRID[c]) if c < len(GRID) else None,
            "describe": GRID[c].describe() if c < len(GRID) else "As is: its own exits",
            "pnl": round(float(pnl), 2),
            "trades": int(trades),
            "win_rate": float(wins / trades) if trades else None,
            "per_trade": round(float(pnl / trades), 2) if trades else None,
            "minutes": round(float(minutes / trades), 1) if trades else None,
        }

    ranked = [c for c in range(len(GRID)) if total[c][1] >= MIN_TRADES]
    ranked.sort(key=lambda c: total[c][0], reverse=True)

    # Walk forward: each day, use the exit that did best on the days before it.
    walk = {"days": 0, "chosen": 0.0, "as_is": 0.0}
    for i in range(1, len(per_day)):
        before = sum((t for _, t in per_day[:i]), np.zeros((len(GRID) + 1, 4)))
        options = [c for c in range(len(GRID)) if before[c][1] >= MIN_TRADES]
        chosen = max(options, key=lambda c: before[c][0]) if options else AS_IS
        walk["days"] += 1
        walk["chosen"] += float(per_day[i][1][chosen][0])
        walk["as_is"] += float(per_day[i][1][AS_IS][0])
    return {
        "days": [str(d) for d, _ in per_day],
        "strategies": len(names),
        "axes": {"targets": TARGETS, "stops": STOPS, "holds": HOLDS, "trails": TRAILS},
        # every exit's [pnl, trades, wins, minutes], in GRID order
        "grid": [[round(float(v), 2) for v in row] for row in total[: len(GRID)]],
        "as_is": exit_row(AS_IS, total),
        "best": [exit_row(c, total) for c in ranked[:10]],
        "walk_forward": walk | {k: round(walk[k], 2) for k in ("chosen", "as_is")},
        "signals": signal_stats[-3000:],
    }


def main() -> None:
    from spy0dte.backtest import recorded_days

    parser = argparse.ArgumentParser(description="Research other exits for every strategy.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--redo", action="store_true", help="redo the days already done")
    args = parser.parse_args()
    done = update(args.data, recorded_days(args.data), redo=args.redo)
    print(f"Researched {done} day{'s' * (done != 1)}.")
    names = researchable()
    s = summary(args.data, names)
    print(f"\nAll {len(names)} strategies that buy options, {len(s['days'])} days:")
    print(f"  as is:     {s['as_is']['pnl']:>10,.2f} over {s['as_is']['trades']} trades")
    for row in s["best"][:5]:
        print(f"  {row['describe']:<44} {row['pnl']:>10,.2f} over {row['trades']} trades")


if __name__ == "__main__":
    main()
