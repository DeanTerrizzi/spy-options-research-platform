"""Reward : risk and trailing stops: which work better, and for which strategies?

Each strategy exits its own way: a stop past its setup (1R away, R being that distance), a
target some multiple of R away, a time limit, and for the day trades a trailing stop. Would
other targets have done better, and when does a trailing stop help? The exit lab
(research.py) asks that of the recorded days at real option prices, but those few weeks hold
few trades a strategy. This asks it of SPY's minute history (history.py, from 2023): every
entry each strategy made there, followed again to a small family of exits fixed before
looking (2026-10-25):

- a target 1, 1.5, 2 or 3 times the risk away, or none (out at the strategy's own time
  limit, or the 3:45 PM flatten);
- each with no trailing stop, a tight one (1R behind SPY's best price since the entry) and
  a loose one (1.5R, the day trades' own);
- the strategy's own stop and time limit throughout, and its own exits ("as is") beside them.

And longer or shorter holds (`HOLDS`, added the same day after the exit lab's recorded days
had held "no target, all day" among their best): a time limit of 30 minutes, an hour, two
hours, or none (all day, to the flatten), each with the strategy's own target or none, and
no target at its own time limit; its own stop and trailing stop throughout.

Entries are taken one at a time as the bot takes them (its cooldown and daily limit), the
stop before the target within a candle (the cautious order), as the candle test does. Each
trade is priced as the 0DTE option nearest SPY, by Black and Scholes, so time decay and the
option's curvature count, which a long hold pays for. Its volatility is VIX1D's open (what
the options market priced the day at) times what real at-the-money 0DTE options were priced
at, against it, at that time of day on the recorded days (`curve`: they cheapen into the
early afternoon and grow dear into the close, so one figure for the whole day would charge a
long hold the wrong decay). Less the round trip's costs and the candle test's drag. It's an
estimate, as the candle test's is, checked against the real trades of the recorded days
(`checked`).

Judged honestly:
- `walk`: each strategy's exit chosen from the days before only (the best total there,
  chosen again every `REFIT_DAYS`), then traded on the days after. Does choosing a
  reward : risk from the past beat each strategy's own exits on days it wasn't chosen from?
- `trailing`: by style and by family, each trailing stop against none at the same targets,
  by day, with the bar raised for every comparison (Bonferroni).
- `holds`: by style and by family, each time limit against the strategy's own exits, by
  day, the bar raised for every comparison too.
- each of those set against as many of the other's trades as it took (`fair`): a longer
  hold takes fewer trades, and while the average trade loses, fewer trades lose less, so a
  day's total alone would call that a gain (it called holding the scalps all day $328 a day
  better on 2026-10-26, when trade for trade it was 68 cents).
- the best exit over all the years is shown for each strategy, but marked as hindsight: with
  twenty-five to choose from, one always looks best by luck.

Beside them, the same exits on the recorded days at real option prices, from the exit lab's
grid (`recorded`). The walk's latest choice (`upcoming`) is kept with the summary, and from
2026-10-28, at the owner's asking, it trades: `choose_exits` keeps it for exits.py each
evening. The rest only measures.

Each day's results are kept in data/history/reward-risk/DAY.npz, stamped with the candle
test's version and the pricing (`stamp`), and the summary in data/history/reward-risk.json.

    uv run python -m spy0dte.reward_risk
"""

from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import json
import math
import statistics
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from spy0dte import history
from spy0dte.models import ET

METHOD = 3  # raise when the exits, the pricing or what's kept change: every day is redone
OWN = "own"  # the strategy's own target, trailing stop or time limit
TARGETS: tuple[float | None, ...] = (1.0, 1.5, 2.0, 3.0, None)  # reward : risk; None: none
TRAILS = (0.0, 1.0, 1.5)  # risks behind SPY's best price since the entry; 0: no trailing stop
HOLDS: tuple[int | None, ...] = (30, 60, 120, None)  # minutes; None: all day, to the flatten
# Each exit is (target, trailing stop, time limit): first the reward : risk family at the
# strategy's own time limit, then the time limits at its own target or none
EXITS = [(t, tr, OWN) for t in TARGETS for tr in TRAILS]
EXITS += [(None, OWN, OWN)] + [(t, OWN, h) for h in HOLDS for t in (OWN, None)]
# ...and the reward : risk alone (2026-11-07, the owner's): its own stop at 1R, the target, and
# nothing else but the close: no time limit, no trailing stop. From 2026-11-09 each strategy
# trades the one of these chosen from its own past (`CHOSEN_AMONG`, exits.py).
EXITS += [(t, 0.0, None) for t in TARGETS]
CHOSEN_AMONG = [EXITS.index((t, 0.0, None)) for t in TARGETS]
FALLBACK = EXITS.index((2.0, 0.0, None))  # the common 2:1, without enough trades to choose
AS_IS = len(EXITS)  # the column after them: the strategy's own exits
ALL_DAY = EXITS.index((None, OWN, None))  # no target, held to the flatten: the exit lab's hint
FOLDER = Path(history.HISTORY_DIR) / "reward-risk"
SUMMARY_FILE = Path(history.HISTORY_DIR) / "reward-risk.json"
YEAR_MINUTES = 252 * 390  # VIX1D's clock: trading days and the session's minutes (premium.py)
REFIT_DAYS = 21  # the walk chooses again this often
FIRST_TEST = 63  # tested days before the walk's first choice
MIN_TRADES = 20  # trades an exit needs in the days before to be chosen
GAIN, TRADES, WINS = range(3)  # kept for each exit: the option's gain before costs, trades,
PARTS = 3  # and the trades that won after the round trip's costs
SESSION = 390  # minutes: the exit lab's "to the flatten", for the nearest of its time limits
CHECKS = tuple(15 * k for k in range(1, 26))  # minutes after 9:30 the curve is measured at


def _choose(before: np.ndarray, enough: np.ndarray) -> int:
    """Of the reward : risk exits held to the close (`CHOSEN_AMONG`), the one with the best total
    before, among those with enough trades; 2:1 without one (`FALLBACK`)."""
    ok = np.zeros(AS_IS + 1, dtype=bool)
    ok[CHOSEN_AMONG] = True
    ok &= enough
    return int(np.argmax(np.where(ok, before, -np.inf))) if ok.any() else FALLBACK


def label(c: int) -> str:
    """An exit's name: "2:1, trailing 1R", "no target, all day", "its own exits"."""
    if c == AS_IS:
        return "its own exits"
    target, trail, hold = EXITS[c]
    said = ("its own target" if target == OWN
            else f"{target:g}:1" if target is not None else "no target")  # fmt: skip
    if c in CHOSEN_AMONG:
        return said + ", held to the close"
    if trail not in (OWN, 0.0):
        said += f", trailing {trail:g}R"
    if hold != OWN:
        said += ", all day" if hold is None else f", out after {_minutes(hold)}"
    elif trail == OWN:  # (the time limits' own row: its trailing stop, if it has one, kept)
        said += ", its own time limit"
    return said


def _minutes(hold: int) -> str:
    return f"{hold} minutes" if hold < 60 else "an hour" if hold == 60 else f"{hold // 60} hours"


# --- following an entry ---


class After:
    """SPY after one entry, candle by candle, in dollars the trade's way."""

    def __init__(self, signal: list, ends: np.ndarray, prices: np.ndarray, flatten: float,
                 hold_minutes: float):  # fmt: skip
        t, way, spot, stop, target = signal
        first = bisect.bisect_right(ends, t)  # the candles that end after the order goes in
        self.ok = first < len(ends) and t < flatten and abs(spot - stop) > 0
        if not self.ok:
            return
        o, h, lo, c = (prices[first:, k] for k in range(4))
        self.time, self.way, self.spot = t, way, spot
        self.risk = abs(spot - stop)
        self.own_target = (target - spot) * way
        self.ends = ends[first:]
        self.opened = (o - spot) * way
        self.closed = (c - spot) * way
        self.worst = ((lo if way > 0 else h) - spot) * way
        self.top = ((h if way > 0 else lo) - spot) * way
        self.best = np.maximum.accumulate(np.maximum(self.top, 0.0))
        self._flat = self.ends >= flatten
        self._limits: dict[float | None, int] = {}
        self.limit = self.limit_for(hold_minutes)  # its own
        self._stops: dict[float, tuple[int, np.ndarray]] = {}

    def limit_for(self, hold_minutes: float | None) -> int:
        """The candle a time limit ends the trade in (None: none, out at the flatten), as the
        candle test's `follow` does: the candle ending nearest the limit."""
        if hold_minutes not in self._limits:
            late = self._flat
            if hold_minutes is not None:
                late = late | (self.ends >= self.time + hold_minutes * 60 - 30)
            self._limits[hold_minutes] = int(np.argmax(late)) if late.any() else len(self.ends) - 1
        return self._limits[hold_minutes]

    def _stop(self, trail: float) -> tuple[int, np.ndarray]:
        """Where the stop is at each candle, and the first candle it's hit in. As the candle
        test's `follow`: a trailing stop moves after each candle, from the best so far."""
        if trail not in self._stops:
            level = np.full(len(self.ends), -self.risk)
            if trail:
                level[1:] = np.maximum(-self.risk, self.best[:-1] - trail * self.risk)
            hit = self.worst <= level
            self._stops[trail] = (int(np.argmax(hit)) if hit.any() else len(self.ends), level)
        return self._stops[trail]

    def exit(
        self, target: float | None, trail: float, limit: int | None = None
    ) -> tuple[float, float]:
        """(SPY dollars the trade's way when out, when): a target in dollars (None: none), out
        by the candle `limit` (`limit_for`; by default its own time limit's)."""
        stop_at, level = self._stop(trail)
        aim = len(self.ends)
        if target is not None:
            reached = self.top >= target
            aim = int(np.argmax(reached)) if reached.any() else aim
        i = min(stop_at, aim, self.limit if limit is None else limit)
        if i == stop_at:  # the stop first when a candle holds both; a gap through it costs more
            return float(min(level[i], self.opened[i])), float(self.ends[i])
        if i == aim:
            return float(max(target, self.opened[i])), float(self.ends[i])
        return float(self.closed[i]), float(self.ends[i])


def option_gain(spot: float, way: int, move: float, opened: float, out: float,
                expires: float, level: float, ratios: list[float]) -> float:  # fmt: skip
    """Dollars a contract the 0DTE option nearest SPY gained before costs, bought at `opened`
    and sold at `out` (seconds): Black and Scholes on VIX1D's clock, at VIX1D's open (`level`,
    yearly) times the curve's ratio at each of those times of day."""
    from spy0dte.options import black_scholes

    right, strike = ("C" if way > 0 else "P"), round(spot)
    starts = expires - SESSION * 60  # 9:30

    def worth(price: float, when: float) -> float:
        vol = level * float(np.interp((when - starts) / 60, CHECKS, ratios))
        return black_scholes(price, strike, max(expires - when, 0) / 60 / YEAR_MINUTES, vol, right)

    return 100 * (worth(spot + way * move, out) - worth(spot, opened))


def day_results(
    data_dir: Path,
    day: date,
    level: float,
    ratios: list[float],
    columns: list[int] | None = None,
    each: Callable | None = None,
) -> tuple[list[str], np.ndarray] | None:
    """For each strategy the candle test tried on `day`, each exit's [gain before costs,
    trades, wins after costs], entries taken as the bot takes them. None without the day.
    Only the exits in `columns` are followed (EXITS' places, AS_IS for its own; every one by
    default), and `each(k, c, a, move, gain)` hears of every trade taken (timeofday.py)."""
    from spy0dte.research import rules_of
    from spy0dte.risk import RiskLimits
    from spy0dte.strategies import STRATEGIES

    saved = history.load_day(data_dir, day)
    if not saved or "entries" not in saved:
        return None
    bars = history.session(history.spy_minutes(data_dir, day)[1])
    if not bars:
        return None
    ends = np.array([b.end.timestamp() for b in bars])
    prices = np.array([[b.open, b.high, b.low, b.close] for b in bars])
    expires = datetime.combine(day, history.CLOSE, tzinfo=ET).timestamp()
    flatten = expires - RiskLimits().flatten_before_close.total_seconds()
    names = [n for n in saved["entries"] if n in STRATEGIES]
    out = np.zeros((len(names), AS_IS + 1, PARTS))
    for k, name in enumerate(names):
        rules = rules_of(STRATEGIES[name]())
        too_small = rules.min_reward_to_cost * (history.ASSUMED_SPREAD * 100 + rules.est_fees)
        paths = [a for s in saved["entries"][name]
                 if (a := After(s, ends, prices, flatten, rules.hold_minutes)).ok]  # fmt: skip
        for c in range(AS_IS + 1) if columns is None else columns:
            target_r, trail, hold = EXITS[c] if c < AS_IS else (OWN, OWN, OWN)
            trail = rules.trail_r if trail == OWN else trail
            hold = rules.hold_minutes if hold == OWN else hold
            followed = []
            for a in paths:
                target = a.own_target if target_r == OWN else (
                    None if target_r is None else target_r * a.risk)  # fmt: skip
                small = target is not None and target * rules.est_delta * 100 < too_small
                if rules.min_reward_to_cost and small:
                    continue  # the bot skips a target too small to pay its costs
                followed.append((a.time, a, *a.exit(target, trail, a.limit_for(hold))))
            free_at, taken = -math.inf, 0
            for t, a, move, left in sorted(followed, key=lambda f: f[0]):
                if t < free_at:
                    continue
                gain = option_gain(a.spot, a.way, move, t, left, expires, level, ratios)
                out[k, c] += (gain, 1, gain > history.COST)
                if each is not None:
                    each(k, c, a, move, gain)
                taken += 1
                free_at = left + rules.cooldown_minutes * 60
                if taken >= rules.max_trades:
                    break
    return names, out


# --- every day, kept ---


def day_curve(data_dir: Path, day: date, level: float) -> list[float | None]:
    """On a recorded day, the volatility the at-the-money 0DTE options were priced at (on
    VIX1D's clock: both legs at the strike nearest SPY, from their midpoints) at each of
    `CHECKS`, as a share of VIX1D's open (`level`, in points)."""
    from spy0dte.models import parse_option_symbol
    from spy0dte.options import implied_vol

    path = data_dir / "quotes" / f"{day}.csv"
    starts = datetime.combine(day, history.OPEN, tzinfo=ET).timestamp()
    expires = datetime.combine(day, history.CLOSE, tzinfo=ET).timestamp()
    marks = [starts + 60 * m for m in CHECKS]
    latest: dict[str, tuple[float, float]] = {}
    found: list[float | None] = []

    def measured(mark: float) -> float | None:
        if "SPY" not in latest:
            return None
        spot = sum(latest["SPY"]) / 2
        legs: dict[float, dict[str, float]] = {}
        for symbol, (bid, ask) in latest.items():
            parsed = parse_option_symbol(symbol)
            if parsed and parsed[0] == day and 0 < bid <= ask:
                legs.setdefault(parsed[2], {})[parsed[1]] = (bid + ask) / 2
        if not legs:
            return None
        strike = min(legs, key=lambda k: abs(k - spot))
        years = (expires - mark) / 60 / YEAR_MINUTES
        vols = [v for right, price in legs[strike].items()
                if (v := implied_vol(price, spot, strike, years, right))]  # fmt: skip
        return round(statistics.fmean(vols) / (level / 100), 4) if vols else None

    with open(path, newline="") as f:
        reader = csv.reader(f)
        next(reader, None)
        for row in reader:
            if len(row) != 4:
                continue
            ts = datetime.fromisoformat(row[0]).timestamp()
            while len(found) < len(marks) and ts > marks[len(found)]:
                found.append(measured(marks[len(found)]))
            if len(found) == len(marks):
                break
            latest[row[1]] = (float(row[2]), float(row[3]))
    while len(found) < len(marks):  # a recording that ended early
        found.append(measured(marks[len(found)]))
    return found


def curve(data_dir: Path) -> dict:
    """At each of `CHECKS`, the middle of the recorded days' ratios (`day_curve`, each day
    kept beside the results, measured again when its quotes change). Before any recorded
    day, 1 throughout: VIX1D itself."""
    from spy0dte import premium

    index = premium.load_index(data_dir)
    folder = data_dir / FOLDER / "curve"
    by_day = {}
    for path in sorted((data_dir / "quotes").glob("*.csv")):
        try:
            day = date.fromisoformat(path.stem)
        except ValueError:
            continue
        if day not in index:
            continue
        info = path.stat()
        mark = f"{info.st_size}:{info.st_mtime_ns}"
        kept = folder / f"{day}.json"
        try:
            saved = json.loads(kept.read_text()) if kept.exists() else {}
        except ValueError:
            saved = {}
        if saved.get("quotes") != mark:
            saved = {"quotes": mark, "ratios": day_curve(data_dir, day, index[day].open)}
            folder.mkdir(parents=True, exist_ok=True)
            kept.write_text(json.dumps(saved))
        by_day[str(day)] = saved["ratios"]
    ratios = []
    for k in range(len(CHECKS)):
        seen = [r[k] for r in by_day.values() if r[k] is not None]
        ratios.append(round(statistics.median(seen), 2) if seen else 1.0)
    return {"days": len(by_day), "checks": list(CHECKS), "ratios": ratios}


def stamp(ratios: list[float]) -> str:
    """The candle test's version, this method, and the curve to the nearest 0.05 (it moves a
    little with each recorded day; each move of the stamp redoes every day)."""
    rounded = ",".join(f"{round(r * 20) / 20:.2f}" for r in ratios)
    return f"{history.version()}-r{METHOD}-{hashlib.sha1(rounded.encode()).hexdigest()[:8]}"


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / FOLDER / f"{day}.npz"


def load_day(data_dir: Path, day: date, current: str) -> tuple[list[str], np.ndarray] | None:
    path = _path(data_dir, day)
    if not path.exists():
        return None
    try:
        with np.load(path) as f:
            if str(f["stamp"]) != current:
                return None
            return [str(n) for n in f["names"]], f["results"]
    except (OSError, ValueError, KeyError):
        return None


def _run(data_dir: Path, day: date, level: float, ratios: list[float]) -> tuple[date, tuple | None]:
    return day, day_results(data_dir, day, level, ratios)


def update(data_dir: Path, log=print, processes: int | None = None) -> dict:
    """Follow the days not yet kept for this test and pricing, then keep the summary."""
    from spy0dte import premium
    from spy0dte.scoreboard import workers

    measured = curve(data_dir)
    ratios = [round(r * 20) / 20 for r in measured["ratios"]]  # as the stamp has them
    current = stamp(ratios)
    index = premium.load_index(data_dir)
    todo = [d for d in sorted(history.tested_days(data_dir))
            if d in index and load_day(data_dir, d, current) is None]  # fmt: skip
    if todo:
        log(f"Following every entry to {AS_IS} other exits on {len(todo)} days of minutes...")
        levels = [index[d].open / 100 for d in todo]
        processes = min(workers() if processes is None else processes, len(todo))
        n = len(todo)
        if processes > 1:
            with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
                done = list(pool.map(_run, [data_dir] * n, todo, levels, [ratios] * n,
                                     chunksize=8))  # fmt: skip
        else:
            done = [_run(data_dir, d, v, ratios) for d, v in zip(todo, levels, strict=True)]
        (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
        for day, found in done:
            if found is not None:
                names, results = found
                np.savez_compressed(_path(data_dir, day), names=np.array(names), results=results,
                                    stamp=np.array(current))  # fmt: skip
    found = summary(data_dir, current, measured)
    path = data_dir / SUMMARY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1))
    log(headline(found))
    return found


def load(data_dir: Path) -> dict | None:
    path = data_dir / SUMMARY_FILE
    try:
        return json.loads(path.read_text()) if path.exists() else None
    except ValueError:
        return None


# --- what it adds up to ---


def _ends(values: list[float], tried: int) -> tuple[float | None, float | None]:
    """The cautious and the optimistic ends of the average of `values`, allowing for
    `tried` comparisons."""
    from spy0dte.report_card import CONFIDENCE, low_end

    confidence = 1 - (1 - CONFIDENCE) / max(tried, 1)
    low = low_end(values, confidence)
    high = low_end([-v for v in values], confidence)
    return low, None if high is None else -high


def _judged(values: list[float], tried: int) -> dict:
    values = [float(v) for v in values]
    low, high = _ends(values, tried)
    verdict = ("helps" if low is not None and low > 0
               else "hurts" if high is not None and high < 0 else "unclear")  # fmt: skip
    return {
        "days": len(values),
        "per_day": round(statistics.fmean(values), 2) if values else None,
        "low": None if low is None else round(low, 2),
        "high": None if high is None else round(high, 2),
        "better": sum(v > 0 for v in values),
        "worse": sum(v < 0 for v in values),
        "verdict": verdict,
    }


def _drag(data_dir: Path) -> float:
    """The candle test's drag (what its estimate overstates a trade), never below zero."""
    path = data_dir / history.SUMMARY_FILE
    try:
        return max(0.0, float(json.loads(path.read_text())["content"]["drag"]))
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0


def summary(data_dir: Path, current: str | None = None, measured: dict | None = None) -> dict:
    """Every kept day added up: by style, by strategy, the walk, and trailing stops."""
    from spy0dte.app.server import family_of
    from spy0dte.strategies import STRATEGIES

    measured = measured or curve(data_dir)
    current = current or stamp([round(r * 20) / 20 for r in measured["ratios"]])
    kept = {}
    for path in sorted((data_dir / FOLDER).glob("*.npz")):
        try:
            day = date.fromisoformat(path.stem)
        except ValueError:
            continue
        if (found := load_day(data_dir, day, current)) is not None:
            kept[day] = found
    days = sorted(kept)
    names = sorted({n for d in days for n in kept[d][0] if n in STRATEGIES})
    per_trade_cost = history.COST + _drag(data_dir)
    # net[d, s, c]: each day's result for each strategy and exit, after costs and drag
    net = np.zeros((len(days), len(names), AS_IS + 1))
    trades = np.zeros_like(net)
    wins = np.zeros_like(net)
    where = {n: i for i, n in enumerate(names)}
    for i, day in enumerate(days):
        day_names, results = kept[day]
        for j, name in enumerate(day_names):
            if name in where:
                k = where[name]
                net[i, k] = results[j, :, GAIN] - per_trade_cost * results[j, :, TRADES]
                trades[i, k] = results[j, :, TRADES]
                wins[i, k] = results[j, :, WINS]
    styles = {n: STRATEGIES[n]().s.style for n in names}
    families = {n: family_of(STRATEGIES[n]()) for n in names}

    def per_trade(group: list[int], c: int) -> float | None:
        n = trades[:, group, c].sum()
        return round(float(net[:, group, c].sum() / n), 2) if n else None

    # Trailing stops against none at the same targets, by day, for a group of strategies
    groups = {f"style:{s}": [where[n] for n in names if styles[n] == s] for s in ("scalp", "day")}
    groups |= {f"family:{f}": [where[n] for n in names if families[n] == f]
               for f in sorted(set(families.values()))}  # fmt: skip
    groups = {g: members for g, members in groups.items() if members}
    tried = len(groups) * (len(TRAILS) - 1)

    def fair(members: list[int], c: int, base: int) -> np.ndarray:
        """Each day, exit `c` against exit `base` for these strategies, each set against as
        many of `base`'s trades that day as `c` took: an exit that holds longer trades less,
        and fewer trades lose less while the average trade loses (report_card.low_end's
        rule). Until 2026-10-26 the trailing stops and time limits were set against all of
        them, which flattered holding all day."""
        mine, theirs = net[:, members, c], net[:, members, base]
        took, took_then = trades[:, members, c], trades[:, members, base]
        as_many = np.divide(theirs * took, took_then, out=np.zeros_like(theirs),
                            where=took_then > 0)  # fmt: skip
        return (mine - as_many).sum(axis=1)

    def trailing(members: list[int], tried: int) -> list[dict]:
        found = []
        for trail in TRAILS[1:]:
            pairs = [(EXITS.index((t, trail, OWN)), EXITS.index((t, 0.0, OWN))) for t in TARGETS]
            daily = sum(fair(members, on, off) for on, off in pairs) / len(pairs)
            found.append({"trail": trail, **_judged([float(v) for v in daily], tried)})
        return found

    # Each time limit against the strategy's own exits, by day, for a group of strategies
    timed = [c for c, (_, trail, hold) in enumerate(EXITS) if trail == OWN]
    tried_holds = len(groups) * len(timed)

    def holds(members: list[int], tried: int) -> list[dict]:
        return [{"exit": c, "label": label(c), "per_trade": per_trade(members, c),
                 **_judged([float(v) for v in fair(members, c, AS_IS)], tried)}
                for c in timed]  # fmt: skip

    by_group = []
    for g, members in groups.items():
        kind, name = g.split(":", 1)
        by_group.append({
            "kind": kind, "name": name, "strategies": len(members),
            "trades": int(trades[:, members, AS_IS].sum()),
            "as_is": per_trade(members, AS_IS),
            "cells": [per_trade(members, c) for c in range(AS_IS)],  # in EXITS' order
            "trailing": trailing(members, tried),
            "holds": holds(members, tried_holds),
        })  # fmt: skip

    # The walk: each strategy's exit chosen from the days before (among the reward : risk exits
    # held to the close, as exits.py trades them from 2026-11-09), traded on the days after.
    # Fewer trades lose less while the average trade loses, so it's also set against as many
    # of the strategy's own trades as the chosen exit took ("fair": its own exits' result
    # that day scaled to the chosen exit's trades), as report_card.low_end's rule asks.
    walk_daily = np.zeros(len(days))
    fair_daily = np.zeros(len(days))
    tested = np.zeros(len(days), dtype=bool)
    walk_trades = [0, 0]  # chosen, its own
    rows = []
    for k, name in enumerate(names):
        chosen_total = as_is_total = 0.0
        diffs = []
        for start in range(FIRST_TEST, len(days), REFIT_DAYS):
            before = net[:start, k].sum(axis=0)
            enough = trades[:start, k].sum(axis=0) >= MIN_TRADES
            choice = _choose(before, enough)
            for i in range(start, min(start + REFIT_DAYS, len(days))):
                diff = net[i, k, choice] - net[i, k, AS_IS]
                own_n, chosen_n = trades[i, k, AS_IS], trades[i, k, choice]
                as_many = net[i, k, AS_IS] * chosen_n / own_n if own_n else 0.0
                walk_daily[i] += diff
                fair_daily[i] += net[i, k, choice] - as_many
                walk_trades[0] += int(chosen_n)
                walk_trades[1] += int(own_n)
                tested[i] = True
                diffs.append(diff)
                chosen_total += net[i, k, choice]
                as_is_total += net[i, k, AS_IS]
        total = net[:, k].sum(axis=0)
        enough = trades[:, k].sum(axis=0) >= MIN_TRADES
        best = int(np.argmax(np.where(enough, total, -np.inf))) if enough.any() else None
        n_own = trades[:, k, AS_IS].sum()
        rows.append({
            "name": name, "style": styles[name], "family": families[name],
            "trades": int(n_own),
            "own": {"per_trade": round(float(total[AS_IS] / n_own), 2) if n_own else None,
                    "total": round(float(total[AS_IS]), 2)},
            "best": None if best is None else {
                "exit": best, "label": label(best),
                "per_trade": round(float(total[best] / trades[:, k, best].sum()), 2),
                "total": round(float(total[best]), 2)},
            "walk": {"chosen": round(chosen_total, 2), "as_is": round(as_is_total, 2),
                     **_judged(diffs, len(names))},
            "trailing": trailing([k], len(names) * (len(TRAILS) - 1)),
            "all_day": holds([k], len(names))[timed.index(ALL_DAY)],
        })  # fmt: skip
    rows.sort(key=lambda r: -r["trades"])
    walk = _judged([float(v) for v, t in zip(walk_daily, tested, strict=True) if t], 1)
    walk["fair"] = _judged([float(v) for v, t in zip(fair_daily, tested, strict=True) if t], 1)
    walk["trades"], walk["trades_own"] = walk_trades
    years: dict[str, list[float]] = {}
    for i, day in enumerate(days):
        if tested[i]:
            years.setdefault(str(day.year), []).append(float(walk_daily[i]))
    walk["years"] = {y: round(statistics.fmean(v), 2) for y, v in sorted(years.items())}
    walk["chosen"] = round(sum(r["walk"]["chosen"] for r in rows), 2)
    walk["as_is"] = round(sum(r["walk"]["as_is"] for r in rows), 2)
    found = {
        "next": upcoming(names, days, net, trades),
        "made": datetime.now(ET).isoformat(),
        "days": len(days),
        "first": str(days[0]) if days else None,
        "last": str(days[-1]) if days else None,
        "strategies": len(names),
        "curve": measured,
        "costs": round(per_trade_cost, 2),
        "exits": [
            {"target": t, "trail": tr, "hold": h, "label": label(c)}
            for c, (t, tr, h) in enumerate(EXITS)
        ],  # fmt: skip
        "targets": list(TARGETS),
        "trails": list(TRAILS),
        "holds": list(HOLDS),
        "all_day": ALL_DAY,
        "groups": by_group,
        "tried": tried,
        "tried_holds": tried_holds,
        "walk": walk,
        "rows": rows,
        "recorded": recorded(data_dir, names),
        "checked": checked(data_dir, kept, names, per_trade_cost),
    }
    found["said"] = verdict(found)
    return found


def upcoming(
    names: list[str], days: list[date], net: np.ndarray, trades: np.ndarray
) -> dict | None:
    """The walk's choice for the days after the last kept one, as it chooses: each strategy's
    exit with the best total over every day before the block those days fall in (it chooses
    again every `REFIT_DAYS`), among the reward : risk exits held to the close with `MIN_TRADES`
    trades there (`_choose`). exits.py trades it. None before the walk's first choice."""
    if len(days) < FIRST_TEST:
        return None
    start = FIRST_TEST + (len(days) - FIRST_TEST) // REFIT_DAYS * REFIT_DAYS
    chosen = {}
    for k, name in enumerate(names):
        before, took = net[:start, k].sum(axis=0), trades[:start, k].sum(axis=0)
        c = _choose(before, took >= MIN_TRADES)
        target, trail, hold = EXITS[c] if c < AS_IS else (OWN, OWN, OWN)
        a_trade = [round(float(before[i] / took[i]), 2) if took[i] else None for i in (c, AS_IS)]
        chosen[name] = {"label": label(c), "target": target, "trail": trail, "hold": hold,
                        "per_trade": a_trade[0], "own_per_trade": a_trade[1]}  # fmt: skip
    return {"first": str(days[0]), "last": str(days[start - 1]), "days": start, "exits": chosen}


def choose_exits(data_dir: Path, now: datetime | None = None) -> str:
    """Keep the walk's latest choice (`upcoming`, from the kept summary) for the first day the
    bot hasn't started yet, if it changes what's in force there; say what's in force. Only the
    strategies whose exits it changes are kept (exits.changes)."""
    from collections import Counter

    from spy0dte import exits

    day = exits.first_open_day(now or datetime.now(ET))
    upcoming_ = (load(data_dir) or {}).get("next")
    if not upcoming_:
        return "nothing chosen yet: the walk needs more days of minutes"
    chosen = {n: e for n, e in upcoming_["exits"].items() if exits.changes(n, e)}

    def parts(found: dict) -> dict:  # the exits only (a cheaper way's settings alone isn't one)
        keys = ("target", "trail", "hold")
        return {n: [e.get(p) for p in keys] for n, e in found.items() if any(p in e for p in keys)}

    saved = (exits.latest(data_dir, day) or {}).get("exits", {})  # not the 2:1 others trade
    if parts(chosen) != parts(saved):
        made_from = {k: upcoming_[k] for k in ("first", "last", "days")}
        exits.save(data_dir, day, {"made": datetime.now(ET).isoformat(), "from": made_from,
                                   "exits": chosen})  # fmt: skip
    if not chosen:
        return "every strategy keeps its own exits"
    since = (exits.latest(data_dir, day) or {}).get("day", str(day))
    common = Counter(e["label"] for e in chosen.values()).most_common(3)
    who = "1 strategy trades" if len(chosen) == 1 else f"{len(chosen)} strategies trade"
    return (f"{who} exits chosen from the {upcoming_['days']} days to {upcoming_['last']}, in "
            f"force from {since}; most often "
            + ", ".join(f"{label} ({n})" for label, n in common))  # fmt: skip


def checked(data_dir: Path, kept: dict, names: list[str], per_trade_cost: float) -> dict:
    """On the recorded days, the estimate of each style's own exits against the scoreboard's
    real backtests of the same strategies: how far the estimate is off, a trade."""
    from spy0dte.scoreboard import load_saved
    from spy0dte.strategies import STRATEGIES

    table = load_saved(data_dir)
    out = {}
    for style in ("scalp", "day"):
        est = [0.0, 0]
        real = [0.0, 0]
        for day in sorted(set(table) & set(kept)):
            day_names, results = kept[day]
            for j, name in enumerate(day_names):
                if name in names and STRATEGIES[name]().s.style == style:
                    trades = results[j, AS_IS, TRADES]
                    est[0] += results[j, AS_IS, GAIN] - per_trade_cost * trades
                    est[1] += int(trades)
                    if name in table[day]:
                        real[0] += table[day][name].pnl
                        real[1] += table[day][name].trades
        out[style] = {
            "days": len(set(table) & set(kept)),
            "estimate": round(est[0] / est[1], 2) if est[1] else None,
            "estimate_trades": est[1],
            "real": round(real[0] / real[1], 2) if real[1] else None,
            "real_trades": real[1],
        }
    return out


def recorded(data_dir: Path, names: list[str]) -> dict:
    """The same exits on the recorded days at real option prices, from the exit lab's grid
    (each strategy's own stop and its time limit, the nearest the grid has), by style."""
    from spy0dte import research
    from spy0dte.strategies import STRATEGIES

    days = research.saved_days(data_dir)
    out: dict[str, dict] = {}

    def per(row: np.ndarray) -> float | None:  # dollars a trade
        return round(float(row[0] / row[1]), 2) if row[1] else None

    def column(c: int, rules) -> int | None:
        """The exit lab's column for an exit, if its grid has it: not a strategy's own target,
        nor a time limit or trailing stop it doesn't try."""
        target, trail, hold = EXITS[c]
        trail = rules.trail_r if trail == OWN else trail
        if hold == OWN:
            hold = min(research.HOLDS, key=lambda h: abs((h or SESSION) - rules.hold_minutes))
        exit_ = research.Exit(target, 1.0, hold, trail)
        if target == OWN or exit_ not in research.GRID:
            return None
        return research.GRID.index(exit_)

    for style in ("scalp", "day"):
        listed = [n for n in names if STRATEGIES[n]().s.style == style]
        totals = np.zeros((AS_IS + 1, 2))  # pnl, trades
        missing = np.zeros(AS_IS, dtype=bool)
        for saved_names, table, _ in days.values():
            for name in listed:
                if name not in saved_names:
                    continue
                rules = research.rules_of(STRATEGIES[name]())
                row = table[saved_names.index(name)]
                for c in range(AS_IS):
                    if (g := column(c, rules)) is None:
                        missing[c] = True
                    else:
                        totals[c] += row[g][:2]
                totals[AS_IS] += row[research.AS_IS][:2]
        out[style] = {
            "days": len(days),
            "trades": int(totals[AS_IS][1]),
            "cells": [None if missing[c] else per(totals[c]) for c in range(AS_IS)],
            "as_is": per(totals[AS_IS]),
        }  # fmt: skip
    return out


def verdict(found: dict) -> str:
    """What it says, in a few sentences."""
    if not found["days"]:
        return "Not tested yet."
    w = found["walk"]
    said = []
    if w["days"]:
        choosing = "Choosing each strategy's exits from the months before"
        if w["verdict"] == "unclear":
            said.append(f"{choosing} came out {_signed(w['per_day'])} a day against its own "
                        "exits: within luck.")  # fmt: skip
        else:
            how = "beat" if w["verdict"] == "helps" else "did worse than"
            said.append(f"{choosing} {how} its own exits by ${abs(w['per_day']):,.2f} a day, "
                        "beyond luck.")  # fmt: skip
        fair = w.get("fair")
        if fair and fair["days"] and w["trades"] != w["trades_own"]:
            fewer = w["trades"] < w["trades_own"]
            share = abs(1 - w["trades"] / w["trades_own"]) if w["trades_own"] else 0
            luck = "beyond luck" if fair["verdict"] != "unclear" else "within luck"
            per_day = _signed(fair["per_day"])
            said.append(f"It made {share:.0%} {'fewer' if fewer else 'more'} trades; against "
                        f"as many of their own, {per_day} a day: {luck}.")  # fmt: skip
        if w.get("chosen") is not None:
            chosen, own = (_signed(w[k] / w["days"]) for k in ("chosen", "as_is"))
            if w["chosen"] < 0:
                said.append(f"Both lost: {chosen} a day with the chosen exits, {own} with their "
                            "own, so it lost less, not made money.")  # fmt: skip
            else:
                said.append(f"With the chosen exits they made {chosen} a day, against {own} "
                            "with their own.")  # fmt: skip
    word = {"helps": "helped", "hurts": "hurt", "unclear": "made no clear difference"}
    for g in found["groups"]:
        if g["kind"] != "style":
            continue
        kind = "scalps" if g["name"] == "scalp" else "day trades"
        parts = [f"a {t['trail']:g}R trailing stop {word[t['verdict']]}" for t in g["trailing"]]
        held = next(h for h in g["holds"] if h["exit"] == found["all_day"])
        parts.append(f"holding all day with no target {word[held['verdict']]} "
                     f"({_signed(held['per_trade'])} a trade, against {_signed(g['as_is'])} with "
                     "their own exits)")  # fmt: skip
        said.append(f"For the {kind}, trade for trade: {', '.join(parts[:-1])}, and {parts[-1]}.")
    return " ".join(said)


def _signed(x: float | None) -> str:
    return "–" if x is None else f"{'−' if x < 0 else '+'}${abs(x):,.2f}"


def headline(found: dict) -> str:
    if not found["days"]:
        return "Reward : risk and trailing stops: no day followed yet."
    return (f"Reward : risk and trailing stops over {found['days']} days of minutes: "
            f"{found['said']}")  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description="Which reward : risk, and trailing stops or not?")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    found = update(args.data, log=lambda _: None)
    c = found["curve"]
    hours = [(m, r) for m, r in zip(c["checks"], c["ratios"], strict=True) if m % 60 == 30]
    shape = ", ".join(f"{(10 + m // 60 - 1) % 12 + 1}:00 {r:.2f}" for m, r in hours)
    print(f"{found['strategies']} strategies over {found['days']} days ({found['first']} to "
          f"{found['last']}), ${found['costs']:.2f} of costs and drag a trade.")  # fmt: skip
    print(f"Options priced at VIX1D's open times, by the hour, as {c['days']} recorded days had "
          f"them: {shape}.")  # fmt: skip
    for style, k in found["checked"].items():
        print(f"   {style}s on the recorded days: estimate {_signed(k['estimate'])} a trade, real "
              f"{_signed(k['real'])} ({k['real_trades']} trades)")  # fmt: skip
    print()
    for g in found["groups"]:
        if g["kind"] != "style":
            continue
        print(f"{g['name']}s ({g['strategies']} strategies, {g['trades']:,} trades as they are, "
              f"{_signed(g['as_is'] or 0)} a trade):")  # fmt: skip
        head = "".join(f"{f'trail {t:g}R' if t else 'no trail':>12}" for t in TRAILS)
        print(f"   {'target':<10}{head}")
        for target in TARGETS:
            cells = [g["cells"][EXITS.index((target, t, OWN))] for t in TRAILS]
            name = f"{target:g}:1" if target is not None else "none"
            print(f"   {name:<10}" + "".join(f"{_signed(v) if v is not None else '–':>12}"
                                             for v in cells))  # fmt: skip
        for t in g["trailing"]:
            ends = f"range {_signed(t['low'])} to {_signed(t['high'])}"
            print(f"   trailing {t['trail']:g}R against none: {_signed(t['per_day'])} a day "
                  f"({ends}): {t['verdict']}")  # fmt: skip
        print("   time limits, against its own exits:")
        for h in g["holds"]:
            ends = f"range {_signed(h['low'])} to {_signed(h['high'])}"
            print(f"     {h['label']:<34} {_signed(h['per_trade']):>8} a trade; "
                  f"{_signed(h['per_day'])} a day ({ends}): {h['verdict']}")  # fmt: skip
        print()
    w = found["walk"]
    print(f"Chosen from the past ({w['days']} test days): {_signed(w['chosen'])} against its own "
          f"exits' {_signed(w['as_is'])}; {_signed(w['per_day'])} a day "
          f"(range {_signed(w['low'])} to {_signed(w['high'])}): {w['verdict']}")  # fmt: skip
    print("   by year:", ", ".join(f"{y} {_signed(v)}" for y, v in w["years"].items()))
    f = w["fair"]
    print(f"   {w['trades']:,} trades against its own exits' {w['trades_own']:,}; against as many "
          f"of its own trades: {_signed(f['per_day'])} a day (range {_signed(f['low'])} to "
          f"{_signed(f['high'])}): {f['verdict']}")  # fmt: skip
    print()
    print(found["said"])
    print("It only measures; no trade changes.")


if __name__ == "__main__":
    main()
