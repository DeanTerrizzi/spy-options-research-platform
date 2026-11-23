"""The report card: which strategies are earning their place.

With over a hundred strategies, some will look good (or bad) by luck alone, so each is
judged carefully, from every recorded day's backtest (the scoreboard):

- By its days, not its trades. Trades on the same day move together (one day's trend
  lifts or sinks them all), so a count of trades overstates what's known. Each strategy's
  sample is its P&L on every scored day, a day without trades counting as $0.
- Its average day comes with a range (Student's t): how far the true average could be from
  the one seen, given how much its days vary and how few there are.
- "Losing" means even the optimistic end of the range (95% one-sided) is a loss.
  "Promising" means even the cautious end is a gain after allowing for how many strategies
  are graded (a Bonferroni correction: 124 tries at 5% would pass about 6 by luck).
  In between is "unclear", and before `MIN_TRADES` trades over `MIN_DAYS` days, "too early".

Skipping the "losing" ones only helps if the grades hold up on days they weren't made
from, so `walk_forward` grades each past day from the days before it and checks what
skipping that day's losers did to its P&L. While most strategies lose, skipping any of them
saves money, so the check isn't whether skipping helped but whether it beat chance: whether
the strategies graded losing went on to do worse than the other graded ones (what skipping
as many of those at random would have saved, on average), by more than luck would explain.
When trading every strategy, the bot skips the losers only once that check has earned it
(`SKIP_MODES`, set in the app), and skipped strategies keep being graded every night, so
one can come back.

    uv run spy0dte-report-card
"""

from __future__ import annotations

import argparse
import functools
import json
import math
import statistics
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

from spy0dte.scoreboard import DayScore

MIN_TRADES = 20
MIN_DAYS = 8  # scored days
MIN_ACTIVE_DAYS = 5  # days it traded
CONFIDENCE = 0.95  # one-sided
MIN_HISTORY = 8  # days graded from before the first walk-forward test day
MIN_TEST_DAYS = 10  # test days before skipping losers is trusted
SETTINGS_FILE = "report-card.json"
SKIP_MODES = ("auto", "on", "off")  # auto: once the walk-forward check trusts it

Table = dict[date, dict[str, DayScore]]


@dataclass(frozen=True, slots=True)
class Grade:
    name: str
    verdict: str  # "promising", "unclear", "losing", or "too early"
    days: int  # scored days
    active_days: int  # days it traded
    trades: int
    pnl: float  # net, after fees, over all its days
    per_day: float
    low: float | None  # the cautious end of its average day's range
    high: float | None  # the optimistic end
    green_days: int
    explanation: str
    fees_per_day: float = 0.0  # its average day's fees: add back for its result before them


@functools.lru_cache(maxsize=4096)
def _t(confidence: float, df: int) -> float:
    from scipy.stats import t

    return float(t.ppf(confidence, df))


def low_end(values: Sequence[float], confidence: float = CONFIDENCE) -> float | None:
    """The cautious end (one-sided) of the range the true average of `values` could be in
    (Student's t), or None with fewer than two of them."""
    n = len(values)
    if n < 2:
        return None
    se = statistics.stdev(values) / math.sqrt(n)
    return statistics.fmean(values) - _t(confidence, n - 1) * se


def grade(name: str, days: list[DayScore], strategies: int) -> Grade:
    """One strategy's grade from its scored days; `strategies` is how many are graded."""
    pnls = [d.pnl for d in days]
    trades = sum(d.trades for d in days)
    active = sum(1 for d in days if d.trades)
    total = sum(pnls)
    n = len(pnls)
    per_day = total / n if n else 0.0
    green = sum(1 for p in pnls if p > 0)
    fees = sum(d.fees for d in days) / n if n else 0.0
    base = dict(
        name=name, days=n, active_days=active, trades=trades, pnl=round(total, 2),
        per_day=round(per_day, 2), green_days=green, fees_per_day=round(fees, 2),
    )  # fmt: skip
    if trades < MIN_TRADES or n < MIN_DAYS or active < MIN_ACTIVE_DAYS:
        return Grade(
            **base, verdict="too early", low=None, high=None,
            explanation=f"{_count(trades, 'trade')} on {_count(n, 'day')} so far; a verdict "
            f"needs {MIN_TRADES} trades over {MIN_DAYS} days, on {MIN_ACTIVE_DAYS} of which it "
            "traded.",
        )  # fmt: skip
    se = statistics.stdev(pnls) / math.sqrt(n)
    high = per_day + _t(CONFIDENCE, n - 1) * se
    low = per_day - _t(1 - (1 - CONFIDENCE) / max(strategies, 1), n - 1) * se
    seen = f"{_money(per_day)} a day on average over {_count(n, 'day')} ({_count(trades, 'trade')})"
    if high < 0:
        verdict = "losing"
        why = f"Even the optimistic end of its range, {_money(high)} a day, is a loss."
    elif low > 0:
        verdict = "promising"
        why = (
            f"Even the cautious end, {_money(low)} a day, allowing for {strategies} strategies "
            "tried, is a gain."
        )
    else:
        verdict = "unclear"
        why = (
            f"The true average could be anywhere from {_money(low)} to {_money(high)} a day: "
            "not enough yet to tell skill from luck."
        )
    costs = ""
    if fees and per_day < 0 < per_day + fees:
        costs = (
            f" Before fees it made {_money(per_day + fees)} a day: its costs, not its entries,"
            " are what lose (try it with midpoint entries in the backtest lab)."
        )
    return Grade(
        **base, verdict=verdict, low=round(low, 2), high=round(high, 2),
        explanation=f"{seen}. {why}{costs}",
    )  # fmt: skip


def grades(table: Table, names: list[str] | None = None) -> dict[str, Grade]:
    """Every strategy's grade (those in `names`, if given) from the scored days."""
    found = sorted({n for scores in table.values() for n in scores})
    names = [n for n in (names or found) if n in found]
    return {
        n: grade(n, [table[d][n] for d in sorted(table) if n in table[d]], len(names))
        for n in names
    }


@dataclass(frozen=True, slots=True)
class TestDay:
    day: date
    skipped: int  # strategies graded "losing" from the days before
    everything: float  # that day's P&L with every strategy
    without: float  # ...without the skipped ones
    chance: float  # ...without as many of the graded strategies picked at random, on average

    @property
    def edge(self) -> float:
        """What skipping the losers added beyond skipping as many at random."""
        return self.without - self.chance


@dataclass(frozen=True, slots=True)
class WalkForward:
    days: list[TestDay]

    @property
    def acted(self) -> list[TestDay]:
        """The test days that had a strategy to skip."""
        return [d for d in self.days if d.skipped]

    @property
    def change(self) -> float:
        """What skipping the losers added (or cost) over the test days, in dollars."""
        return sum(d.without - d.everything for d in self.days)

    @property
    def chance(self) -> float:
        """What skipping as many graded strategies at random would have added, on average."""
        return sum(d.chance - d.everything for d in self.days)

    @property
    def edge(self) -> float:
        """What the grades added beyond chance."""
        return sum(d.edge for d in self.days)

    @property
    def helped(self) -> int:
        """Days skipping the losers beat skipping at random."""
        return sum(1 for d in self.days if d.edge > 0)

    @property
    def hurt(self) -> int:
        return sum(1 for d in self.days if d.edge < 0)

    @property
    def trusted(self) -> bool:
        """Enough days with something to skip, on which skipping the losers beat skipping at
        random by more than luck would: even the cautious end of its average day's edge over
        chance is a gain."""
        acted = self.acted
        if len(acted) < MIN_TEST_DAYS:
            return False
        low = low_end([d.edge for d in acted])
        return low is not None and low > 0

    def summary(self) -> str:
        if not self.days:
            return (
                f"Not tested yet: the first test needs {MIN_HISTORY} days before it to grade from."
            )
        acted = self.acted
        if not acted:
            return (
                f"On {_count(len(self.days), 'test day')}, no strategy had been graded losing "
                "yet, so there was nothing to skip."
            )
        result = (
            f"On {_count(len(acted), 'test day')}, skipping the strategies graded losing (from "
            f"the days before each only) changed P&L by {_money(self.change)}. Skipping as many "
            f"at random would have changed it by {_money(self.chance)}, so the grades added "
            f"{_money(self.edge)} beyond chance: better than chance on {self.helped}, worse on "
            f"{self.hurt}."
        )
        if len(acted) < MIN_TEST_DAYS:
            return f"{result} It needs {MIN_TEST_DAYS} such days before it's trusted."
        verdict = "Trusted." if self.trusted else "Not trusted: that much could be luck."
        return f"{result} {verdict}"


def walk_forward(table: Table, names: list[str] | None = None) -> WalkForward:
    """Grade each day from the days before it only, and see what skipping its losers did,
    next to what skipping as many of the graded strategies at random would have done."""
    days = sorted(table)
    tests = []
    for i, day in enumerate(days):
        if i < MIN_HISTORY:
            continue
        earlier = {d: table[d] for d in days[:i]}
        today = {n: s for n, s in table[day].items() if names is None or n in names}
        graded = {
            g.name: g.verdict
            for g in grades(earlier, names).values()
            if g.verdict != "too early" and g.name in today
        }
        losers = [n for n, verdict in graded.items() if verdict == "losing"]
        everything = sum(s.pnl for s in today.values())
        without = everything - sum(today[n].pnl for n in losers)
        # A graded strategy's average day today: what skipping one at random gives up
        typical = sum(today[n].pnl for n in graded) / len(graded) if graded else 0.0
        chance = everything - len(losers) * typical
        tests.append(
            TestDay(day, len(losers), round(everything, 2), round(without, 2), round(chance, 2))
        )
    return WalkForward(tests)


# --- skipping the losers ---


def skip_mode(data_dir: Path) -> str:
    path = data_dir / SETTINGS_FILE
    try:
        mode = json.loads(path.read_text()).get("skip_losers", "auto")
    except (OSError, ValueError):
        mode = "auto"
    return mode if mode in SKIP_MODES else "auto"


def save_skip_mode(data_dir: Path, mode: str) -> None:
    if mode not in SKIP_MODES:
        raise ValueError(f"skip_losers must be one of {SKIP_MODES}")
    (data_dir / SETTINGS_FILE).write_text(json.dumps({"skip_losers": mode}))


_skips: dict[tuple, list[str]] = {}


def losers_to_skip(data_dir: Path, names: list[str]) -> list[str]:
    """Of `names`, the strategies to leave out when trading every strategy: those graded
    losing, if skipping is on, or on "auto" and trusted by the walk-forward check. Worked
    out again only when the scores or the setting change (the app asks often)."""
    from spy0dte.scoreboard import SCOREBOARD_DIR, code_version, load_saved

    mode = skip_mode(data_dir)
    if mode == "off":
        return []
    folder = data_dir / SCOREBOARD_DIR
    stamps = tuple(sorted((p.name, p.stat().st_mtime) for p in folder.glob("*.json")))
    key = (str(data_dir), mode, tuple(names), stamps, code_version())
    if key not in _skips:
        table = load_saved(data_dir)
        if mode == "auto" and not walk_forward(table, names).trusted:
            _skips[key] = []
        else:
            losing = grades(table, names).values()
            _skips[key] = sorted(g.name for g in losing if g.verdict == "losing")
    return _skips[key]


# --- the command ---


def _money(x: float) -> str:
    return f"{'−' if x < 0 else '+'}${abs(x):,.2f}"


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


ORDER = {"promising": 0, "unclear": 1, "losing": 2, "too early": 3}


def format_report(found: dict[str, Grade], wf: WalkForward, mode: str) -> str:
    lines = [f"{'Strategy':<34}{'Grade':<11}{'Days':>5}{'Trades':>7}{'Per day':>10}  Range"]
    for g in sorted(found.values(), key=lambda g: (ORDER[g.verdict], -g.per_day)):
        span = f"{_money(g.low)} to {_money(g.high)}" if g.low is not None else ""
        lines.append(
            f"{g.name:<34}{g.verdict:<11}{g.days:>5}{g.trades:>7}{_money(g.per_day):>10}  {span}"
        )
    counts = {v: sum(1 for g in found.values() if g.verdict == v) for v in ORDER}
    lines += [
        "",
        ", ".join(f"{n} {v}" for v, n in counts.items()),
        f"Skipping losers ({mode}): {wf.summary()}",
    ]
    return "\n".join(lines)


def main() -> None:
    from spy0dte.scoreboard import load_saved
    from spy0dte.strategies import STRATEGIES

    parser = argparse.ArgumentParser(description="Grade every strategy on its recorded days.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--json", action="store_true", help="print the grades as JSON")
    args = parser.parse_args()
    table = load_saved(args.data)
    names = list(STRATEGIES)
    found = grades(table, names)
    if args.json:
        print(json.dumps({n: asdict(g) for n, g in found.items()}, indent=1))
        return
    if not table:
        print("No scored days for the current code yet: the service scores them after the close.")
        return
    print(format_report(found, walk_forward(table, names), skip_mode(args.data)))


if __name__ == "__main__":
    main()
