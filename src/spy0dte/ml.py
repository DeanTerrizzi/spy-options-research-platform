"""Machine learning that learns from past trades which setups tend to lose, and skips them.

The strategies keep finding setups; a model decides which to take. For every past trade it
knows the facts at entry (see features.py) and whether the trade made money after fees.
From that it estimates, for a new setup, the chance of winning and the expected profit,
and skips setups whose expected profit is negative. One model learns from every
strategy's trades at once, so each strategy benefits from the others' mistakes too.

It's judged walk-forward: to test any day, the model is trained only on the days before
it. While the average trade loses, skipping any trades loses less, so losing less proves
nothing: the test is whether the model picks better than chance. Each test day, the trades
it would take are compared with as many of that day's trades picked at random (on
average), and it's said to help only when, by day, even the cautious end of that edge is a
gain. The filtered strategies are also re-run on the day, exactly as it would have gone
live (skipping a trade can let a later one in).

Many strategies make the same trade (the same option, bought in the same minute), so each
copy counts as its share of one when the model learns (`bet_weights`): ten strategies on one
bet teach it once, not ten times over. And a model has to earn its say: before it's kept,
it's fitted to all but its latest training days and checked on those (`HOLD_OUT`), and only
if its chances forecast their wins better than the plain win rate, by more than luck, by
day, is it kept (`kept`); otherwise it steps aside and takes every trade.

Each version of its facts and model is a recipe (`RECIPE`); every one tried raises the bar
for calling it helpful (`TRIED`), and its days since the recipe was set are reported apart,
unseen by whoever set it (`RECIPE_SINCE`). Its live opinions are judged by opinions.py.

It runs by itself: each night's scoring (scoreboard.py) saves every strategy's trades with
their facts at entry (`data/ml/records/`); then `update` trains the model once there are
enough, runs the walk-forward test on any new day, and writes a summary for the app
(`data/ml/status.json`). The paper trader runs it in shadow mode: the model gives its
opinion on every entry (`data/ml/shadow/`) but blocks none, until you turn it on.

    uv run spy0dte-learn             # the same as the nightly update, with a report
    uv run spy0dte-paper --ml-filter # paper trade with the saved model vetting each entry
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import math
import pickle
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime
from multiprocessing import get_context
from pathlib import Path

from spy0dte.backtest import (
    FreshEachDay,
    load_day,
    recorded_days,
    run_many,
)
from spy0dte.features import FEATURES
from spy0dte.fees import FeeModel
from spy0dte.flows import OptionFlows
from spy0dte.headlines import HeadlineStore
from spy0dte.market import DailyHistory
from spy0dte.markets import Markets
from spy0dte.models import ET, Bar, Quote
from spy0dte.news import EconomicEvent
from spy0dte.strategy import OptionScalper

MODEL_PATH = Path("models") / "trade_filter.pkl"  # inside the data folder
RECORDS_DIR = Path("ml") / "records"  # each day's trades: facts at entry and results
WALK_DIR = Path("ml") / "walkforward"  # each test day's results, with and without the model
SHADOW_DIR = Path("ml") / "shadow"  # the model's opinion on each live entry
STATUS_PATH = Path("ml") / "status.json"  # the summary the app shows
MODE_PATH = Path("ml") / "mode.json"  # "shadow" (the default) or "on"
MIN_TRADES = 200  # the model weighs 32 facts per trade; fewer trades would be memorized
MIN_DAYS = 5
# What a saved test day holds. This file isn't in the scoreboard's code fingerprint, so
# raise this when the test changes, and the saved days are tested again.
WALK_FORMAT = 4  # 4: whether the model was kept that day, and how it was checked
# Raise when the facts or the model change: every test day is tested again, the bar for
# calling it helpful rises with the count (TRIED), and its live opinions are judged apart
# from the last recipe's (opinions.py). Recipe 1 learned from a trade copied by several
# strategies once for each copy; from recipe 2 the copies share one vote (bet_weights).
# Recipe 3 (2026-10-25): recipe 2's chances told nothing over 15 test days (trades it gave
# 10% won 37%, those it gave 86% won 38%) and its picks did worse than chance. So the third
# looks at each trade's style, not a column for every strategy (about 100 of them, on some
# 2,600 separate bets, were memorized), chooses how hard to hold back (`STRENGTHS`) on its
# latest training days held out from it, and steps aside unless what it learned held up there.
RECIPE = 3
RECIPE_SINCE = date(2026, 10, 25)  # test days after this were unseen when it was set
TRIED = RECIPE  # recipes tried on these days, each one more chance of a lucky look
STRENGTHS = (0.01, 0.1, 1.0)  # how hard it's held back (scikit-learn's C: smaller is harder)
HOLD_OUT = 0.3  # of the training days, the latest share it's checked on before it's kept
MIN_HOLD_OUT, MIN_FIT_DAYS = 3, 3  # days checked on, and days learned from first, at least
STYLES = ("scalp", "day", "spread")
CHANCE_BANDS = 5  # its chances, in fifths, when they're checked against what happened
# Before a verdict on the model: this many trades judged over this many test days. It's
# judged by day (a day's trades move together), so the days are what count.
TRUST_TRADES, TRUST_DAYS = 100, 10

DayEvents = Callable[[date], Iterable[Quote | Bar]]


@dataclass(frozen=True, slots=True)
class TradeRecord:
    day: date
    strategy: str
    features: dict[str, float]
    pnl: float  # dollars, after fees
    opened: datetime | None = None
    closed: datetime | None = None  # for the one-account simulation (portfolio.py)
    symbol: str = ""  # the option (a spread's legs joined with "/")

    @property
    def won(self) -> bool:
        return self.pnl > 0


def records_of(names: list[str], wrapped: list, results: list) -> list[TradeRecord]:
    """Each trade of a run of journaling strategies, with its facts at entry."""
    records = []
    for name, strategy, result in zip(names, wrapped, results, strict=True):
        trades = {(t.symbol, t.opened): t for t in result.trades}
        for entry in strategy.journal:
            trade = trades.get((entry.symbol, entry.opened))
            if trade is not None:
                day = trade.opened.astimezone(ET).date()
                records.append(
                    TradeRecord(
                        day,
                        name,
                        entry.features,
                        trade.pnl,
                        trade.opened,
                        trade.closed,
                        trade.symbol,
                    )  # fmt: skip
                )
    return records


# --- saved records (the scoreboard writes them) ---


def _records_path(data_dir: Path, day: date) -> Path:
    return data_dir / RECORDS_DIR / f"{day}.json"


def save_records(data_dir: Path, day: date, version: str, records: list[dict]) -> None:
    path = _records_path(data_dir, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"code": version, "records": records}))


def has_records(data_dir: Path, day: date, version: str) -> bool:
    path = _records_path(data_dir, day)
    if not path.exists():
        return False
    with open(path) as f:
        head = f.read(64)  # the stamp comes first; no need to read a day's trades
    return f'"code": "{version}"' in head


def load_records(data_dir: Path, day: date, version: str) -> list[TradeRecord] | None:
    """A day's trades saved for the current code, or None if they aren't."""
    path = _records_path(data_dir, day)
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    if data.get("code") != version:
        return None
    return [
        TradeRecord(
            day,
            r["strategy"],
            r["features"],
            r["pnl"],
            datetime.fromisoformat(r["opened"]),
            datetime.fromisoformat(r["closed"]) if r.get("closed") else None,
            r.get("symbol", ""),
        )  # fmt: skip
        for r in data["records"]
    ]


def collect_records(
    days: list[date],
    day_events: DayEvents,
    names: list[str],
    fees: FeeModel | None = None,
    closes: dict | None = None,
    news: Iterable[EconomicEvent] = (),
    headlines: HeadlineStore | None = None,
    daily: DailyHistory | None = None,
    briefings: dict | None = None,
    flows: OptionFlows | None = None,
    markets: Markets | None = None,
) -> list[TradeRecord]:
    """Run the strategies over the days and pair each entry's facts with its result."""
    from spy0dte.strategies import STRATEGIES

    wrapped = [FreshEachDay(STRATEGIES[name]) for name in names]
    events = itertools.chain.from_iterable(day_events(d) for d in days)
    results = run_many(
        events,
        wrapped,
        fees=fees,
        early_closes=closes,
        news=news,
        headlines=headlines,
        daily=daily,
        briefings=briefings,
        flows=flows,
        markets=markets,
    )
    return records_of(names, wrapped, results)


def bet_weights(records: list[TradeRecord]) -> list[float]:
    """Each trade's share of its bet. The strategies often make the same trade (on the first
    days, 1,060 trades were 431 different bets), and ten strategies on one bet would
    otherwise teach the model the same lesson ten times, as if it were ten confirmations.
    A bet is the same option bought within the same minute; a trade without the option or
    the time to compare stands alone."""
    keys: list[tuple] = []
    for i, r in enumerate(records):
        if r.symbol and r.opened is not None:
            keys.append((r.symbol, r.opened.replace(second=0, microsecond=0)))
        else:
            keys.append(("alone", i))
    counts = Counter(keys)
    return [1 / counts[k] for k in keys]


class MLTradeFilter:
    """A logistic regression that estimates each setup's chance of winning.

    It takes a trade only if the expected profit is positive: the chance of winning times
    the strategy's typical win, plus the chance of losing times its typical loss. Unless
    what it learned didn't hold up on the days held out from it (`kept` is False): then it
    has no say, and takes every trade.
    """

    def __init__(self, min_expected_profit: float = 0.0) -> None:
        self.min_expected_profit = min_expected_profit
        self.strategies: list[str] = []
        self.trained_through: date | None = None
        self.trade_count = 0
        self.bets = 0.0  # the trades, each copy of a bet counted as its share of one
        self.recipe = RECIPE  # (a model saved before recipes were counted is recipe 1)
        self.styles: dict[str, str] = {}
        self.base_rate = 0.5  # the share of bets that won: its chance with nothing learned
        self.kept = False  # whether what it learned held up on days held out from it
        self.check: dict = {}  # how it was checked: the days held out, the strength, the result
        self.model = None

    def fit(self, records: list[TradeRecord]) -> MLTradeFilter:
        outcomes = [r.won for r in records]
        if len(set(outcomes)) < 2:
            raise ValueError("need both winning and losing trades to learn from")
        self.strategies = sorted({r.strategy for r in records})
        for s in self.strategies:
            self._style(s)
        weights = bet_weights(records)
        self.base_rate = sum(w for w, won in zip(weights, outcomes, strict=True) if won) / sum(
            weights
        )
        self._typical = self._typical_outcomes(records)
        self.trained_through = max(r.day for r in records)
        self.trade_count = len(records)
        self.bets = round(sum(weights), 1)
        self.recipe = RECIPE
        self.check = self._held_out(records, weights)
        self.kept = self.check["kept"]
        self.model = self._fitted(records, weights, self.check["strength"]) if self.kept else None
        return self

    def _fitted(self, records: list[TradeRecord], weights: list[float], strength: float):
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler

        model = make_pipeline(StandardScaler(), LogisticRegression(C=strength, max_iter=2000))
        model.fit(
            [self._row(r.strategy, r.features) for r in records],
            [r.won for r in records],
            standardscaler__sample_weight=weights,
            logisticregression__sample_weight=weights,
        )
        return model

    def _held_out(self, records: list[TradeRecord], weights: list[float]) -> dict:
        """Fit it to all but the latest training days at each strength, and score its chances
        on those days against the plain win rate (log loss, each bet's share): the strength
        that did best is kept only if even the cautious end of its improvement, by day, is a
        gain (as edge.py keeps a model)."""
        from spy0dte.report_card import low_end

        days = sorted({r.day for r in records})
        held = max(MIN_HOLD_OUT, round(len(days) * HOLD_OUT))
        found = {"held_out_days": held, "strength": None, "better": None, "low": None,
                 "kept": False}  # fmt: skip
        if len(days) - held < MIN_FIT_DAYS:
            return found | {"why": "too few days to check it on"}
        cut = days[-held]
        fit = [(r, w) for r, w in zip(records, weights, strict=True) if r.day < cut]
        late = [(r, w) for r, w in zip(records, weights, strict=True) if r.day >= cut]
        if len({r.won for r, _ in fit}) < 2:
            return found | {"why": "nothing to learn from before the days held out"}
        plain = sum(w for r, w in fit if r.won) / sum(w for _, w in fit)
        rows = [self._row(r.strategy, r.features) for r, _ in late]
        by_strength = {}
        for strength in STRENGTHS:
            model = self._fitted([r for r, _ in fit], [w for _, w in fit], strength)
            chances = model.predict_proba(rows)[:, 1]
            per_day: dict[date, list[float]] = defaultdict(lambda: [0.0, 0.0])
            for (r, w), q in zip(late, chances, strict=True):
                per_day[r.day][0] += w * (_log_loss(plain, r.won) - _log_loss(float(q), r.won))
                per_day[r.day][1] += w
            by_strength[strength] = [better / n for better, n in per_day.values() if n]
        best = max(STRENGTHS, key=lambda s: statistics.fmean(by_strength[s]))
        low = low_end(by_strength[best])
        return found | {
            "strength": best,
            "better": round(statistics.fmean(by_strength[best]), 4),  # log loss, a bet a day
            "low": None if low is None else round(low, 4),
            "kept": low is not None and low > 0,
        }

    def _style(self, strategy: str) -> str:
        """A strategy's style (scalp, day or spread), remembered; "" for one not known."""
        if strategy not in self.styles:
            from spy0dte.strategies import STRATEGIES

            maker = STRATEGIES.get(strategy)
            self.styles[strategy] = maker().s.style if maker else ""
        return self.styles[strategy]

    def win_chance(self, strategy: str, features: dict[str, float]) -> float:
        if not self.kept:
            return self.base_rate
        return float(self.model.predict_proba([self._row(strategy, features)])[0][1])

    def expected_profit(self, strategy: str, features: dict[str, float]) -> tuple[float, float]:
        """The chance of winning, and the expected profit in dollars."""
        p = self.win_chance(strategy, features)
        avg_win, avg_loss = self._typical.get(strategy, self._typical["*"])
        return p, p * avg_win + (1 - p) * avg_loss

    def takes(self, strategy: str, features: dict[str, float]) -> tuple[bool, float, float]:
        """Whether it would take the trade, with the chance and expected profit it gives:
        every trade, while what it learned hasn't held up."""
        p, expected = self.expected_profit(strategy, features)
        return (not self.kept or expected > self.min_expected_profit), p, expected

    def decide(
        self, strategy: str, features: dict[str, float], now: datetime | None = None
    ) -> tuple[bool, str]:
        take, p, expected = self.takes(strategy, features)
        if not self.kept:
            return True, "nothing it learned has held up yet, so it takes every trade"
        return take, f"win chance {p:.0%}, expected profit ${expected:+.2f}"

    def explain(self, top: int = 6) -> list[str]:
        """What the model learned, in plain English, strongest effects first."""
        if not self.kept:
            return []
        coefficients = self.model[-1].coef_[0][: len(FEATURES)]
        ranked = sorted(
            zip(FEATURES.items(), coefficients, strict=True), key=lambda item: -abs(item[1])
        )
        lines = []
        for (_, phrase), weight in ranked[:top]:
            lean = "win" if weight > 0 else "lose"
            lines.append(f"More likely to {lean} with {phrase} (strength {abs(weight):.2f})")
        return lines

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(pickle.dumps(self))

    @staticmethod
    def load(path: Path) -> MLTradeFilter:
        return pickle.loads(path.read_bytes())

    def _row(self, strategy: str, features: dict[str, float]) -> list[float]:
        style = self._style(strategy)
        return [features[f] for f in FEATURES] + [float(style == s) for s in STYLES]

    def _typical_outcomes(self, records: list[TradeRecord]) -> dict[str, tuple[float, float]]:
        """Each strategy's average win and loss, pulled toward the overall averages when it
        has few trades, so a lucky handful doesn't dominate."""

        def averages(rs: list[TradeRecord], prior: tuple[float, float], weight: float):
            wins = [r.pnl for r in rs if r.won]
            losses = [r.pnl for r in rs if not r.won]
            return (
                (sum(wins) + weight * prior[0]) / (len(wins) + weight),
                (sum(losses) + weight * prior[1]) / (len(losses) + weight),
            )

        overall = averages(records, (0.0, 0.0), 0.0) if records else (0.0, 0.0)
        typical = {"*": overall}
        for s in self.strategies:
            typical[s] = averages([r for r in records if r.strategy == s], overall, 5.0)
        return typical


def _log_loss(chance: float, won: bool) -> float:
    q = min(max(chance, 1e-6), 1 - 1e-6)
    return -math.log(q if won else 1 - q)


@dataclass(slots=True)
class WalkForward:
    test_days: list[date]
    before: dict[str, list[float]]  # each strategy's trade results without the filter
    after: dict[str, list[float]]  # ...and re-run with the filter


def walk_forward(
    days: list[date],
    day_events: DayEvents,
    names: list[str],
    records: list[TradeRecord],
    fees: FeeModel | None = None,
    closes: dict | None = None,
    min_trades: int = MIN_TRADES,
    min_days: int = MIN_DAYS,
    news: Iterable[EconomicEvent] = (),
    headlines: HeadlineStore | None = None,
    daily: DailyHistory | None = None,
    briefings: dict | None = None,
    flows: OptionFlows | None = None,
    markets: Markets | None = None,
) -> WalkForward:
    """Test the filter on each day using only a model trained on earlier days."""
    from spy0dte.strategies import STRATEGIES

    news = list(news)
    result = WalkForward([], {n: [] for n in names}, {n: [] for n in names})
    for day in days:
        train = [r for r in records if r.day < day]
        if len(train) < min_trades or len({r.day for r in train}) < min_days:
            continue
        try:
            model = MLTradeFilter().fit(train)
        except ValueError:
            continue

        def filtered(name: str, model: MLTradeFilter = model) -> Callable[[], OptionScalper]:
            def make() -> OptionScalper:
                strategy = STRATEGIES[name]()
                strategy.trade_filter = model
                return strategy

            return make

        runs = run_many(
            day_events(day),
            [FreshEachDay(filtered(n)) for n in names],
            fees=fees,
            early_closes=closes,
            news=news,
            headlines=headlines,
            daily=daily,
            briefings=briefings,
            flows=flows,
            markets=markets,
        )
        result.test_days.append(day)
        for name, run in zip(names, runs, strict=True):
            result.after[name] += [t.pnl for t in run.trades]
            result.before[name] += [r.pnl for r in records if r.day == day and r.strategy == name]
    return result


def format_walk_forward(wf: WalkForward) -> str:
    def stats(pnls: list[float]) -> str:
        wins = sum(p > 0 for p in pnls)
        rate = f"{wins / len(pnls):.0%}" if pnls else "-"
        return f"{len(pnls):>6}{rate:>6}{sum(pnls):>10,.2f}"

    width = max(len("Strategy"), *(len(n) for n in wf.before)) + 2
    lines = [
        f"{'':<{width}}{'--- without ML ---':>22}   {'---- with ML ----':>22}",
        f"{'Strategy':<{width}}{'Trades':>6}{'Win':>6}{'Net P&L':>10}   "
        f"{'Trades':>6}{'Win':>6}{'Net P&L':>10}",
    ]
    for name in sorted(wf.before, key=lambda n: -sum(wf.after[n])):
        lines.append(f"{name:<{width}}{stats(wf.before[name])}   {stats(wf.after[name])}")
    everything_before = [p for ps in wf.before.values() for p in ps]
    everything_after = [p for ps in wf.after.values() for p in ps]
    lines.append(f"{'ALL':<{width}}{stats(everything_before)}   {stats(everything_after)}")
    return "\n".join(lines)


# --- the nightly update: walk-forward, training, and the app's summary ---


def _filtered_run(data_dir: Path, day: date, names: list[str], blob: bytes) -> dict:
    """The day re-run with the model vetting each entry (in a worker process), each strategy
    with the exits it traded that day (exits.py), as the scoreboard's run it's set against."""
    from spy0dte import exits
    from spy0dte.backtest import FreshEachDay, run_many
    from spy0dte.scoreboard import day_context

    model = pickle.loads(blob)
    chosen = exits.in_force(data_dir, day)

    def vetted(name: str) -> Callable[[], OptionScalper]:
        def make() -> OptionScalper:
            strategy = exits.maker(name, chosen.get(name))()
            strategy.trade_filter = model
            return strategy

        return make

    runs = run_many(
        load_day(data_dir, day),
        [FreshEachDay(vetted(n)) for n in names],
        **day_context(data_dir, day),
    )
    return {n: [round(t.pnl, 2) for t in r.trades] for n, r in zip(names, runs, strict=True)}


def filtered_day(
    data_dir: Path, day: date, names: list[str], model: MLTradeFilter, processes: int | None = None
) -> dict[str, list[float]]:
    """Each strategy's trade results on `day` with the model vetting its entries, split
    across processes like the scoreboard's runs."""
    from spy0dte.scoreboard import workers

    processes = workers() if processes is None else processes
    blob = pickle.dumps(model)
    if processes <= 1 or len(names) < 2 * processes:
        return _filtered_run(data_dir, day, names, blob)
    shares = [names[i::processes] for i in range(processes)]
    results: dict[str, list[float]] = {}
    with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
        n = processes
        for part in pool.map(_filtered_run, [data_dir] * n, [day] * n, shares, [blob] * n):
            results |= part
    return results


def walk_forward_day(
    data_dir: Path, day: date, records: list[TradeRecord], version: str, log=print
) -> dict | None:
    """Test the model on one day, trained only on the days before it: each strategy's trades
    without it and re-run with it. Saved, so each day is tested once per code version."""
    train = [r for r in records if r.day < day]
    trained_on = sorted({str(r.day) for r in train})
    if len(train) < MIN_TRADES or len(trained_on) < MIN_DAYS:
        return None
    path = data_dir / WALK_DIR / f"{day}.json"
    if path.exists():
        saved = json.loads(path.read_text())
        same = saved.get("code") == version and saved.get("trained_on") == trained_on
        if same and saved.get("format") == WALK_FORMAT and saved.get("recipe") == RECIPE:
            return saved
    try:
        model = MLTradeFilter().fit(train)
    except ValueError:
        return None
    names = list(dict.fromkeys(r.strategy for r in records))
    today = [r for r in records if r.day == day]
    before = {n: [round(r.pnl, 2) for r in today if r.strategy == n] for n in names}
    if model.kept:
        log(f"Testing the model on {day}, trained on the {len(trained_on)} days before it...")
        after = filtered_day(data_dir, day, names, model)
    else:
        after = before  # it stepped aside: every trade taken, just as they were
    data = {
        "code": version,
        "format": WALK_FORMAT,
        "recipe": RECIPE,
        "day": str(day),
        "trained_on": trained_on,
        "kept": model.kept,
        "check": model.check,
        "before": {n: v for n, v in before.items() if v},
        "after": {n: v for n, v in after.items() if v},
        **picks(model, today),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return data


def picks(model: MLTradeFilter, records: list[TradeRecord]) -> dict:
    """The model's call on each of a day's trades as they happened (nothing re-run): the
    results of the ones it would take, and of the ones it would skip; and for each trade,
    the chance it gave and the result (`chances`)."""
    taken: list[float] = []
    skipped: list[float] = []
    chances: list[list[float]] = []
    for r in records:
        try:
            take, p, _ = model.takes(r.strategy, r.features)
        except Exception:  # noqa: BLE001 - no opinion: taken, as it would be live
            taken.append(round(r.pnl, 2))
            continue
        (taken if take else skipped).append(round(r.pnl, 2))
        chances.append([round(p, 4), round(r.pnl, 2)])
    return {"taken": taken, "skipped": skipped, "chances": chances}


def chance_check(said: Iterable[tuple[float, float]], bands: int = CHANCE_BANDS) -> dict:
    """Whether the model's chances meant what they said. `said` holds each trade's chance
    of winning, as the model gave it, and the trade's result. Returns the share that won
    overall (`rate`), in each band of chances (`bands`), and `skill`: its chances scored
    against just saying the overall share for every trade (the Brier score), above 0 when
    they told something and at or below 0 when they told nothing."""
    said = list(said)
    n = len(said)
    won = [pnl > 0 for _, pnl in said]
    rate = sum(won) / n if n else None
    skill = None
    if n and 0 < rate < 1:
        brier = sum((p - w) ** 2 for (p, _), w in zip(said, won, strict=True)) / n
        skill = round(1 - brier / (rate * (1 - rate)), 3)
    out = []
    for i in range(bands):
        low, high = i / bands, (i + 1) / bands
        inside = [
            (p, pnl, w)
            for (p, pnl), w in zip(said, won, strict=True)
            if low <= p < high or (high == 1 and p >= 1)
        ]
        k = len(inside)
        out.append(
            {"from": low, "to": high, "trades": k,
             "said": round(sum(p for p, _, _ in inside) / k, 3) if k else None,
             "won": round(sum(w for _, _, w in inside) / k, 3) if k else None,
             "per_trade": round(sum(pnl for _, pnl, _ in inside) / k, 2) if k else None}
        )  # fmt: skip
    return {
        "trades": n,
        "rate": None if rate is None else round(rate, 3),
        "skill": skill,
        "bands": out,
    }


def _totals(pnls: list[float]) -> dict:
    return {"trades": len(pnls), "wins": sum(p > 0 for p in pnls), "pnl": round(sum(pnls), 2)}


def _dollars(x: float) -> str:
    return f"{'−' if x < 0 else '+'}${abs(x):,.2f}"


def summarize_walk_forward(tests: list[dict]) -> dict:
    """The walk-forward test in all.

    `taken` and `skipped` are the model's picks among the test days' trades as they
    happened; `chance` is what as many of each day's trades, picked at random, would have
    made on average; `edge` is the picks' result beyond that. It `helps` when, by day, even
    the cautious end of the average edge is a gain (the report card's test), and the
    verdict is `trusted` once there are enough test days to say either way. `before` and
    `after` are the strategies' trades without the model and re-run with it, overall and
    by strategy. The cautious end allows for every recipe tried (`TRIED`), and the days
    since this recipe was set, which nobody had seen when they set it, are kept apart in
    `forward` (judged against the plain bar).
    """
    from spy0dte.report_card import CONFIDENCE, low_end

    names = sorted({n for t in tests for n in (*t["before"], *t["after"])})
    by = []
    for n in names:
        before = [p for t in tests for p in t["before"].get(n, [])]
        after = [p for t in tests for p in t["after"].get(n, [])]
        by.append({"name": n, "before": _totals(before), "after": _totals(after)})
    by.sort(key=lambda s: s["after"]["pnl"] - s["before"]["pnl"], reverse=True)
    days = []
    for t in tests:
        trades = len(t["taken"]) + len(t["skipped"])
        made = sum(t["taken"])
        chance = (made + sum(t["skipped"])) * len(t["taken"]) / trades if trades else 0.0
        days.append(
            {"day": t["day"], "trades": trades, "taken": len(t["taken"]), "pnl": round(made, 2),
             "chance": round(chance, 2), "edge": round(made - chance, 2)}
        )  # fmt: skip
    edges = [d["edge"] for d in days]
    low = low_end(edges, 1 - (1 - CONFIDENCE) / TRIED)
    ahead = [d["edge"] for d in days if d["day"] > str(RECIPE_SINCE)]
    low_ahead = low_end(ahead)
    taken = _totals([p for t in tests for p in t["taken"]])
    skipped = _totals([p for t in tests for p in t["skipped"]])
    summary = {
        "test_days": [t["day"] for t in tests],
        "before": _totals([p for t in tests for v in t["before"].values() for p in v]),
        "after": _totals([p for t in tests for v in t["after"].values() for p in v]),
        "by_strategy": by,
        "taken": taken,
        "skipped": skipped,
        "chance": round(sum(d["chance"] for d in days), 2),
        "edge": round(sum(edges), 2),
        "edge_low": None if low is None else round(low, 2),  # a day's, at its cautious end
        "better_days": sum(e > 0 for e in edges),
        "worse_days": sum(e < 0 for e in edges),
        "days": days,
        "helps": low is not None and low > 0,
        "trusted": len(tests) >= TRUST_DAYS and taken["trades"] + skipped["trades"] >= TRUST_TRADES,
        "profitable": taken["pnl"] > 0,
        "recipe": RECIPE,
        "tried": TRIED,
        "kept_days": sum(1 for t in tests if t.get("kept", True)),
        "chances": chance_check(c for t in tests for c in t.get("chances", [])),
        "forward": {
            "since": str(RECIPE_SINCE),
            "days": len(ahead),
            "edge": round(sum(ahead), 2),
            "edge_low": None if low_ahead is None else round(low_ahead, 2),
            "better_days": sum(e > 0 for e in ahead),
            "worse_days": sum(e < 0 for e in ahead),
        },
    }
    summary["verdict"] = _verdict(summary)
    return summary


def _verdict(wf: dict) -> str:
    """The walk-forward test's result in a sentence or two, for the app and the report."""
    n = len(wf["test_days"])
    if not n:
        return ""
    days = f"{n} test day{'' if n == 1 else 's'}"
    tally = (
        f"its picks made {_dollars(wf['taken']['pnl'])}; as many trades picked at random "
        f"would have made {_dollars(wf['chance'])} on average"
    )
    kept = wf.get("kept_days", n)
    if not kept:
        return (
            f"On none of the {days} did what it learned hold up on the days held out before "
            "it, so it stepped aside each time and took every trade: no harm, and no help."
        )
    aside = "" if kept == n else f" (it stepped aside on {n - kept} of them, taking every trade)"
    tally += aside
    if not wf["trusted"]:
        return f"Too early to judge ({days}; it's judged after {TRUST_DAYS}). So far {tally}."
    if not wf["helps"]:
        return (
            f"Over {days} {tally}. A difference of {_dollars(wf['edge'])} could be luck: it "
            "hasn't shown it picks better than chance. Keep it in shadow mode."
        )
    proven = (
        f"Over {days} {tally}: {_dollars(wf['edge'])} better, on {wf['better_days']} of the "
        "days, which is more than luck would explain."
    )
    if wf["profitable"]:
        return f"{proven} The trades it takes made money, so it's worth turning on."
    each = wf["taken"]["pnl"] / wf["taken"]["trades"] if wf["taken"]["trades"] else 0.0
    return (
        f"{proven} But the trades it takes still lost {_dollars(each)} each on average: "
        "turning it on would lose less, not make money."
    )


def update(data_dir: Path, days: list[date], log=print) -> dict:
    """The nightly step, after the scoreboard: gather the saved trades, test the model on
    any new day, train it on everything once there's enough, and summarize for the app."""
    from spy0dte.scoreboard import code_version

    version = code_version()
    records: list[TradeRecord] = []
    have: list[date] = []
    for day in days:
        found = load_records(data_dir, day, version)
        if found is not None:
            records += found
            have.append(day)
    status: dict = {
        "updated_at": datetime.now(UTC).isoformat(),
        "days": [str(d) for d in have],
        "trades": len(records),
        "wins": sum(r.won for r in records),
        "strategies": len({r.strategy for r in records}),
        "min_trades": MIN_TRADES,
        "min_days": MIN_DAYS,
        "trust_trades": TRUST_TRADES,
        "trust_days": TRUST_DAYS,
        "features": len(FEATURES),
        "recipe": RECIPE,
        "tried": TRIED,
        "recipe_since": str(RECIPE_SINCE),
    }
    if len(records) >= MIN_TRADES and len(have) >= MIN_DAYS:
        tests = [t for d in have if (t := walk_forward_day(data_dir, d, records, version, log))]
        status["walk_forward"] = summarize_walk_forward(tests)
        model = MLTradeFilter().fit(records)
        model.save(data_dir / MODEL_PATH)
        status["model"] = {
            "trained_through": str(model.trained_through),
            "trades": model.trade_count,
            "bets": model.bets,
            "recipe": model.recipe,
            "kept": model.kept,
            "check": model.check,
            "base_rate": round(model.base_rate, 4),
            "rules": model.explain(8),
        }
        held = "kept" if model.kept else "nothing held up on the days held out, so it steps aside"
        log(
            f"Trained the model (recipe {RECIPE}) on {model.trade_count} trades through "
            f"{model.trained_through}, {model.bets:,.0f} separate bets: {held}."
        )
    else:
        log(
            f"Machine learning: {len(records)} trades over {len(have)} days so far; it trains "
            f"once there are {MIN_TRADES} over {MIN_DAYS} days."
        )
    status["mode"] = load_mode(data_dir)
    path = data_dir / STATUS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(status, indent=1))
    return status


def load_status(data_dir: Path) -> dict | None:
    path = data_dir / STATUS_PATH
    return json.loads(path.read_text()) if path.exists() else None


# --- running it live: shadow mode, or on ---


def load_mode(data_dir: Path) -> str:
    """ "shadow" (the model's opinions are saved, never acted on) or "on" (it vets entries)."""
    path = data_dir / MODE_PATH
    mode = json.loads(path.read_text()).get("mode") if path.exists() else None
    return mode if mode in ("shadow", "on") else "shadow"


def save_mode(data_dir: Path, mode: str) -> None:
    if mode not in ("shadow", "on"):
        raise ValueError(f"unknown mode {mode!r}")
    path = data_dir / MODE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"mode": mode, "set_at": datetime.now(UTC).isoformat()}))


SHADOW_HEADER = ["ts", "strategy", "take", "win_chance", "expected", "recipe"]


class ShadowFilter:
    """Asks the model about every live entry and writes its answer down, but takes every
    trade: how it would have done is judged later against the trades' real results."""

    def __init__(self, model: MLTradeFilter, data_dir: Path) -> None:
        self.model = model
        self.data_dir = data_dir

    def decide(
        self, strategy: str, features: dict[str, float], now: datetime | None = None
    ) -> tuple[bool, str]:
        try:
            take, p, expected = self.model.takes(strategy, features)
        except Exception as e:  # noqa: BLE001 - a model must never stop a trade
            return True, f"no opinion ({type(e).__name__}); taken"
        now = now or datetime.now(UTC)  # the market's time, as the strategy saw it
        try:
            path = self.data_dir / SHADOW_DIR / f"{now.astimezone(ET).date()}.csv"
            path.parent.mkdir(parents=True, exist_ok=True)
            new = not path.exists()
            if not new:  # a day's file started before recipes were noted keeps its columns
                with open(path) as f:
                    new_columns = f.readline().rstrip().endswith(",recipe")
            with open(path, "a", newline="") as f:
                writer = csv.writer(f)
                if new:
                    writer.writerow(SHADOW_HEADER)
                row = [now.isoformat(), strategy, int(take), round(p, 4), round(expected, 2)]
                recipe = getattr(self.model, "recipe", 1)
                writer.writerow([*row, recipe] if new or new_columns else row)
        except OSError:
            pass
        verdict = "take" if take else "skip"
        return (
            True,
            f"shadow mode, taken anyway: it would {verdict} this "
            f"({p:.0%} win chance, expected ${expected:+.2f})",
        )


def load_shadow(data_dir: Path, day: date) -> list[dict]:
    path = data_dir / SHADOW_DIR / f"{day}.csv"
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return [
            {
                "ts": datetime.fromisoformat(r["ts"]),
                "strategy": r["strategy"],
                "take": r["take"] == "1",
                "win_chance": float(r["win_chance"]),
                "expected": float(r["expected"]),
                "recipe": int(r.get("recipe") or 1),  # (before recipes were noted: the first)
            }
            for r in csv.DictReader(f)
        ]


def main() -> None:
    from spy0dte.scoreboard import finished, scores

    parser = argparse.ArgumentParser(
        description="Teach a model which setups lose, test it walk-forward, and save it."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()

    now = datetime.now(ET)
    days = [d for d in recorded_days(args.data) if finished(d, now)]
    scores(args.data, days, now)  # fills in any day's trades not saved yet
    status = update(args.data, days)
    print(f"\n{status['trades']} trades over {len(status['days'])} days to learn from.")
    if "model" not in status:
        print(
            f"Not enough data to learn from yet: it needs at least {MIN_TRADES} trades over "
            f"{MIN_DAYS} days.\nWith less, a model memorizes noise instead of finding real "
            "patterns. The bot keeps recording, and this runs by itself every night."
        )
        return
    wf = status["walk_forward"]
    if wf["test_days"]:
        print(
            f"\nWalk-forward test on {len(wf['test_days'])} days ({wf['test_days'][0]} to "
            f"{wf['test_days'][-1]}), each judged by a model trained only on the days before:"
        )
        rows = (
            ("every trade", wf["before"]),
            ("the model's picks", wf["taken"]),
            ("the ones it skips", wf["skipped"]),
            ("re-run with it on", wf["after"]),
        )
        for label, t in rows:
            rate = f"{t['wins'] / t['trades']:.0%}" if t["trades"] else "-"
            print(f"  {label:<18} {t['trades']:>6} trades  {rate:>4} won  ${t['pnl']:>10,.2f}")
        picked = wf["taken"]["trades"]
        print(f"  {'as many at random':<18} {picked:>6} trades{'':>11}${wf['chance']:>10,.2f}")
        print(f"\n{wf['verdict']}")
    else:
        print("\nNot enough days yet for a walk-forward test.")
    print(f"\nTrained on {status['model']['trades']} trades through "
          f"{status['model']['trained_through']}. What it learned:")  # fmt: skip
    for line in status["model"]["rules"]:
        print(f"  - {line}")
    print(
        "\nOnly trust it once its picks beat random picks by more than luck would explain."
        "\nIt runs in shadow mode in the paper trader until you turn it on in the app."
    )


if __name__ == "__main__":
    main()
