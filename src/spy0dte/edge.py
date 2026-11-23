"""Is there an edge to learn? A model trained on the years of candles, and tested every
night on days it hasn't seen.

The candle test (`history.py`) says the average entry is a coin flip. That leaves a question
for a machine: are some entries better than others in a way that can be known when they're
made? This asks it of every entry on every tested day, and keeps asking:

- `Noter` keeps, as each day is replayed, the facts each entry was made with: the ones the
  live model uses that candles alone can tell (`ENTRY_FACTS`), what the options market
  priced for the day (VIX1D), and which strategy made it. With them goes how the entry went
  in the strategy's own terms: SPY's move by its exit, in stops ("R"). Each day's entries
  are a file in `data/history/learn/`.
- `train` fits a gradient-boosted model to the entries of the days before a day: what an
  entry like this one went on to make, on average. How long it trains is chosen on the
  last of those days, held out. If what it learns doesn't forecast those better than the
  plain average does, by more than luck, it keeps to the average, and says so.
- `update` walks forward: each block of `REFIT_DAYS` days is forecast by a model trained
  only on the days before the block, and the forecasts are kept in `data/history/edge/`.
  Each night the new day is forecast, and when a block is full the model is trained again.
  No day is ever forecast by a model that saw it.
- `summary` then trades the forecasts two ways, one entry at a time as the bot trades:
  every entry the model expected a profit on after costs, and its best 5%. Each is graded
  as the report card grades a strategy, and set against as many trades of the same kind
  (scalp or day trade) picked at random that day, allowing for the two ways tried.

It inherits the candle test's limits (an estimate from SPY's candles: it sees no option
price), and has one of its own: its facts and its model were chosen by someone who had
seen the candle test. So it can rule a hope out, and a find here has earned a test on real
option prices, not real money. It changes no trade.

    uv run spy0dte-edge
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import pickle
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np

from spy0dte import history
from spy0dte.features import FEATURES, MarketState, entry_features
from spy0dte.models import ET, Quote
from spy0dte.report_card import CONFIDENCE, MIN_TEST_DAYS, grade, low_end
from spy0dte.research import rules_of
from spy0dte.scoreboard import DayScore

LEARN_DIR = Path(history.HISTORY_DIR) / "learn"  # each tested day's entries: facts, outcomes
EDGE_DIR = Path(history.HISTORY_DIR) / "edge"  # the latest model, and each test day's forecasts
FORECASTS_DIR = EDGE_DIR / "forecasts"
MODEL_FILE = EDGE_DIR / "model.pkl"
EDGE_FILE = Path(history.HISTORY_DIR) / "edge.json"  # the check as last worked out, for the app
# Raise when the facts, the model, or its training change: every forecast is redone, and the
# bar for calling anything more than luck rises with it (`TRIED`). Recipe 1 had no facts
# about how entries had been going, and ranked "its best" in dollars, which mostly ranked
# them by the size of their stops.
RECIPE = 2
RECIPE_SINCE = date(2026, 10, 4)  # test days after this were unseen when the recipe was set
# The live model's facts (features.py) that candles, the daily history and the calendar tell.
# Left out: volume against its average, which the two feeds count differently.
ENTRY_FACTS = (
    "minutes_since_open", "volatility", "trend_strength", "vwap_distance", "rsi_momentum",
    "candle_strength", "day_move", "recent_move", "risk_atr", "reward_risk", "is_call", "gap",
    "prev_day", "trend_5d", "trend_20d", "prev_range", "turn_of_month", "monthly_expiration",
    "htf_trend", "choppiness",
)  # fmt: skip
DAY_FACTS = {
    "vix1d_open": "a bigger move priced for the day (VIX1D at the open)",
    "vix1d_prev": "a bigger move priced the evening before (VIX1D at the close before)",
    "move_used": "SPY having already used more of the day's priced move",
    "weekday": "later in the week",
    "day_trade": "a day trade rather than a scalp",
    "hold_minutes": "a strategy with a longer time limit",
}
FACTS = (*ENTRY_FACTS, *DAY_FACTS)  # what a day's table holds of each entry
# How entries have been going, worked out from the tables of the days before and from the
# entries already over by the moment of this one (`lately`): known at entry, never after.
LATELY_DAYS = 10
LATELY = {
    "strategy_lately": "the strategy's entries having gone better over the last 10 days",
    "everyone_lately": "every strategy's entries having gone better over the last 10 days",
    "everyone_today": "the entries already over today having gone better",
    "strategy_today": "the strategy's own entries already over today having gone better",
}
LEARNED = (*FACTS, *LATELY, "strategy")  # a model's columns: the strategy as a category, last
PHRASES = ({k: FEATURES[k] for k in ENTRY_FACTS} | DAY_FACTS | LATELY
           | {"strategy": "which strategy it is"})  # fmt: skip
FIRST_TRAIN = 250  # days of entries before the first forecast: about a year
REFIT_DAYS = 21  # the model is trained again each time this many more days are in: a month
HOLD_OUT = 0.15  # of the training days, the last, held out to choose how long to train
ROUNDS = 300  # the most trees a model is given
PARAMS = {"learning_rate": 0.05, "max_leaf_nodes": 15, "min_samples_leaf": 400,
          "l2_regularization": 1.0}  # fmt: skip
BEST_SHARE = 0.05  # "its best": the entries it forecast in the top 5%, as measured held out
LADDER = (-6.0, -4.0, -2.0, -1.0, 0.0, 1.0, 2.0)  # forecasts' rungs: dollars a trade, after costs
RULES = (
    ("expected", "When it expects a profit", "every entry it forecast to make money after costs"),
    ("best", "Its best 5%", "the entries it forecast to go furthest their way, in stops"),
)
TRIED = len(RULES) * RECIPE  # what's been tried on these days: each way, with each recipe


# --- each day's entries: the facts they were made with, and how they went ---


@dataclass(frozen=True, slots=True)
class Rows:
    """A tested day's entries, each followed on its own to its strategy's exit."""

    day: date
    names: list[str]  # the strategies that made them
    strategy: np.ndarray  # each entry's, as an index into `names`
    time: np.ndarray  # when the bot would have sent the order, epoch seconds
    exit: np.ndarray
    direction: np.ndarray
    risk: np.ndarray  # SPY dollars from the entry to the stop
    move: np.ndarray  # SPY dollars the trade's way by the exit
    facts: np.ndarray  # a row of FACTS each

    def __len__(self) -> int:
        return len(self.time)


_levels: dict[tuple, tuple] = {}


def day_levels(data_dir: Path, day: date) -> tuple[float, float]:
    """VIX1D at `day`'s open and at the close before (percent a year): from Cboe's daily
    file, or where it hasn't the day yet, from the feed's saved minutes. NaN if unknown."""
    from spy0dte import premium

    path = data_dir / premium.INDEX_FILE
    key = (str(path), path.stat().st_mtime_ns if path.exists() else 0)
    if key not in _levels:
        index = premium.load_index(data_dir)
        _levels.clear()
        _levels[key] = (index, sorted(index))
    index, listed = _levels[key]
    at_open = index[day].open if day in index else math.nan
    if math.isnan(at_open):
        minutes = history.session(history.load_minutes(data_dir, "VIX1D", day))
        at_open = minutes[0].open if minutes else math.nan
    i = bisect.bisect_left(listed, day)
    before = math.nan
    if i and (day - listed[i - 1]).days <= 5:
        before = index[listed[i - 1]].close
    else:
        saved = history.saved_days(data_dir, "VIX1D")
        j = bisect.bisect_left(saved, day)
        earlier = history.load_minutes(data_dir, "VIX1D", saved[j - 1]) if j else []
        before = earlier[-1].close if earlier and (day - saved[j - 1]).days <= 5 else math.nan
    return at_open, before


class Noter:
    """Keeps the facts of each entry as a day's replay notes it (`research.recorder`'s
    `also`), then how each went: the day's `table`."""

    def __init__(self, data_dir: Path, day: date) -> None:
        self.day = day
        self.at_open, self.before = day_levels(data_dir, day)
        self.facts: dict[str, list[list[float] | None]] = defaultdict(list)
        self.entries: list[tuple[str, history.Followed, list[float]]] = []
        self.failed: str | None = None  # why the day has no table, if a fact couldn't be had
        self._holds: dict[str, float] = {}

    def __call__(self, name, strategy, setup, candle, snap, ctx) -> None:
        try:
            self.facts[name].append(self._row(name, strategy, setup, candle, snap, ctx))
        except Exception as e:  # noqa: BLE001 - the candle test goes on without the table
            self.failed = f"{name}: {e!r}"
            self.facts[name].append(None)

    def _row(self, name, strategy, setup, candle, snap, ctx) -> list[float]:
        from spy0dte.options import expected_daily_move

        found = entry_features(
            setup.direction, setup.stop, setup.target, candle, strategy.recent,
            strategy._day_open or candle.open, snap.ema_fast, snap.ema_slow, snap.vwap, snap.rsi,
            snap.atr, Quote("", ctx.now, 0.0, 0.0), ctx.now, (), None,
            MarketState(
                daily=ctx.daily,
                htf_trend=strategy.htf.trend(candle.close),
                choppiness=strategy.chop.value,
            ),
        )  # fmt: skip
        if name not in self._holds:
            self._holds[name] = rules_of(strategy).hold_minutes
        high, low = strategy._day_high, strategy._day_low
        priced = expected_daily_move(candle.close, self.at_open)
        used = (
            (high - low) / priced if high is not None and low is not None and priced else math.nan
        )
        return [
            *(found[k] for k in ENTRY_FACTS),
            self.at_open,
            self.before,
            used,
            float(ctx.now.astimezone(ET).weekday()),
            float(strategy.s.style == "day"),
            self._holds[name],
        ]

    def kept(self, name: str, outcomes: list) -> None:
        """How each of `name`'s entries went, in the order they were noted (None for one the
        bot wouldn't have taken)."""
        facts = self.facts[name]
        if len(facts) != len(outcomes):  # an entry noted without its facts: no table today
            self.failed = f"{name}: facts for {len(facts)} of {len(outcomes)} entries"
            return
        for row, outcome in zip(facts, outcomes, strict=True):
            if row is not None and outcome is not None:
                self.entries.append((name, outcome, row))

    def table(self) -> dict | None:
        """The day's entries as arrays, ready to save; None if a fact couldn't be had."""
        if self.failed:
            return None
        names = sorted({name for name, _, _ in self.entries})
        at = {name: i for i, name in enumerate(names)}
        return {
            "names": names,
            "strategy": np.array([at[n] for n, _, _ in self.entries], dtype=np.int16),
            "time": np.array([o.time for _, o, _ in self.entries], dtype=np.float64),
            "exit": np.array([o.exit_time for _, o, _ in self.entries], dtype=np.float64),
            "direction": np.array([o.direction for _, o, _ in self.entries], dtype=np.int8),
            "risk": np.array([o.risk for _, o, _ in self.entries], dtype=np.float32),
            "move": np.array([o.move for _, o, _ in self.entries], dtype=np.float32),
            "facts": np.array([f for _, _, f in self.entries], dtype=np.float32).reshape(
                len(self.entries), len(FACTS)
            ),
        }


def _rows_path(data_dir: Path, day: date) -> Path:
    return data_dir / LEARN_DIR / f"{day}.npz"


def save_rows(data_dir: Path, day: date, table: dict | None, version: str) -> None:
    """Keep a tested day's table (or, without one, drop what was kept of that day)."""
    path = _rows_path(data_dir, day)
    if table is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = {"version": version, "day": str(day), "names": table["names"], "facts": list(FACTS)}
    arrays = {k: v for k, v in table.items() if k != "names"}
    scratch = path.with_suffix(".tmp.npz")
    np.savez_compressed(scratch, meta=json.dumps(meta), **arrays)
    scratch.replace(path)


def load_rows(data_dir: Path, day: date) -> Rows | None:
    """A day's saved entries, if they're of the current code and facts."""
    path = _rows_path(data_dir, day)
    if not path.exists():
        return None
    with np.load(path, allow_pickle=False) as saved:
        meta = json.loads(str(saved["meta"]))
        if meta["version"] != history.version() or meta["facts"] != list(FACTS):
            return None
        return Rows(day, meta["names"], *(saved[k] for k in (
            "strategy", "time", "exit", "direction", "risk", "move", "facts")))  # fmt: skip


def learn_days(data_dir: Path) -> list[date]:
    days = []
    for path in (data_dir / LEARN_DIR).glob("*.npz"):
        try:
            days.append(date.fromisoformat(path.name.split(".")[0]))
        except ValueError:
            continue
    return sorted(days)


# --- the model ---


@dataclass(slots=True)
class Model:
    """What an entry went on to make, in R, as learned from the entries of earlier days."""

    recipe: int
    version: str
    trained_through: date
    days: int  # how many days it learned from
    entries: int
    rounds: int  # trees kept: 0 if nothing it learned held up on the held-out days
    average: float  # an entry's average R: all it says with no trees
    codes: dict[str, int]  # each strategy's category
    best_from: float  # a forecast (in stops) at least this is among its best 5%
    leans_on: list[list]  # [fact, share of what the forecasts lose without it], most first
    gbm: object | None

    def forecast(self, rows: Rows, extra: np.ndarray | None = None) -> np.ndarray:
        """Each entry's forecast R; `extra` is the day's `lately` facts (unknown if None)."""
        if self.gbm is None or not len(rows):
            return np.full(len(rows), self.average, dtype=np.float32)
        return self.gbm.predict(_matrix(rows, self.codes, extra)).astype(np.float32)


def _matrix(rows: Rows, codes: dict[str, int], extra: np.ndarray | None = None) -> np.ndarray:
    """A day's entries as a model's columns (`LEARNED`): the table's facts, how entries
    have been going, and the strategy's category (NaN for one unseen)."""
    if extra is None:
        extra = np.full((len(rows), len(LATELY)), math.nan)
    code = np.array([codes.get(n, math.nan) for n in rows.names], dtype=np.float64)
    return np.column_stack([rows.facts.astype(np.float64), extra, code[rows.strategy]])


def _before(
    order_by: np.ndarray, values: np.ndarray, moments: np.ndarray, least: int
) -> np.ndarray:
    """For each moment, the average of the `values` whose `order_by` came strictly before
    it; NaN with fewer than `least` of them."""
    order = np.argsort(order_by, kind="stable")
    sums = np.concatenate([[0.0], np.cumsum(values[order])])
    count = np.searchsorted(order_by[order], moments, side="left")
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(count >= least, sums[count] / count, math.nan)


def lately(history_rows: list[Rows]) -> dict[date, np.ndarray]:
    """For each day's entries, how entries had been going when each was made (`LATELY`):
    over the LATELY_DAYS days before (at least 3 of them), and among the entries of that
    day already over by then. In R; NaN where too few to say."""
    past: list[tuple[dict[str, tuple[float, int]], float, int]] = []  # a day's sums, by strategy
    found = {}
    for rows in history_rows:
        r = _r(rows)
        window = past[-LATELY_DAYS:]
        extra = np.full((len(rows), len(LATELY)), math.nan)
        if len(window) >= 3:
            total, count = sum(w[1] for w in window), sum(w[2] for w in window)
            if count:
                extra[:, 1] = total / count
            for i, name in enumerate(rows.names):
                s = sum(w[0].get(name, (0.0, 0))[0] for w in window)
                n = sum(w[0].get(name, (0.0, 0))[1] for w in window)
                if n >= 20:
                    extra[rows.strategy == i, 0] = s / n
        if len(rows):
            extra[:, 2] = _before(rows.exit, r, rows.time, 5)
            for i in range(len(rows.names)):
                own = rows.strategy == i
                extra[own, 3] = _before(rows.exit[own], r[own], rows.time[own], 2)
        found[rows.day] = extra
        by = {name: (float(r[rows.strategy == i].sum()), int((rows.strategy == i).sum()))
              for i, name in enumerate(rows.names)}  # fmt: skip
        past.append((by, float(r.sum()), len(rows)))
    return found


def _r(rows: Rows) -> np.ndarray:
    return (rows.move / rows.risk).astype(np.float64)


_deltas: dict[str, float] = {}


def _delta(names: list[str]) -> np.ndarray:
    """Each strategy's option delta, as its settings estimate it."""
    from spy0dte.strategies import STRATEGIES

    for n in names:
        if n not in _deltas:
            _deltas[n] = rules_of(STRATEGIES[n]()).est_delta if n in STRATEGIES else 0.5
    return np.array([_deltas[n] for n in names])


def gross(rows: Rows, r: np.ndarray) -> np.ndarray:
    """An option's dollars before costs for an entry that goes `r` stops its way."""
    return 100 * _delta(rows.names)[rows.strategy] * rows.risk * r


def _gbm(rounds: int):
    from sklearn.ensemble import HistGradientBoostingRegressor

    return HistGradientBoostingRegressor(
        max_iter=rounds, early_stopping=False, categorical_features=[len(LEARNED) - 1],
        random_state=0, **PARAMS,
    )  # fmt: skip


def train(history_rows: list[Rows], version: str, extra: dict | None = None) -> Model:
    """A model of the days given (in order; `extra` is their `lately` facts, worked out if
    not given). It's fitted to all but the last of them and tried on those: the number of
    trees that forecast them best is kept, and if none beats the plain average, none is.
    Then it's fitted to every day with that many."""
    names = sorted({n for rows in history_rows for n in rows.names})
    codes = {n: i for i, n in enumerate(names)}
    extra = lately(history_rows) if extra is None else extra
    held = max(1, round(len(history_rows) * HOLD_OUT))
    fit_rows, held_rows = history_rows[:-held], history_rows[-held:]

    def stacked(some: list[Rows]) -> tuple[np.ndarray, np.ndarray]:
        some = [rows for rows in some if len(rows)]
        if not some:
            return np.empty((0, len(LEARNED))), np.empty(0)
        return (np.vstack([_matrix(r, codes, extra[r.day]) for r in some]),
                np.concatenate([_r(r) for r in some]))  # fmt: skip

    x_fit, y_fit = stacked(fit_rows)
    x_held, y_held = stacked(held_rows)
    x_all, y_all = stacked(history_rows)
    average = float(y_all.mean()) if len(y_all) else 0.0
    model = Model(RECIPE, version, history_rows[-1].day, len(history_rows), len(y_all), 0, average,
                  codes, math.inf, [], None)  # fmt: skip
    if len(y_fit) < 10 * PARAMS["min_samples_leaf"] or not len(y_held):
        return model  # too little to learn from: the average
    first = _gbm(ROUNDS).fit(x_fit, y_fit)
    best, best_error, best_forecast = 0, float(np.mean((y_held - y_fit.mean()) ** 2)), None
    for rounds, forecast in enumerate(first.staged_predict(x_held), 1):
        error = float(np.mean((y_held - forecast) ** 2))
        if error < best_error:
            best, best_error, best_forecast = rounds, error, forecast
    if not best:
        return model  # nothing it learned held up
    # One of hundreds of tree counts will look a little better by chance: it's kept only if
    # it forecast the held-out days better than the average did by more than luck, by day
    better = (y_held - y_fit.mean()) ** 2 - (y_held - best_forecast) ** 2
    ends = np.cumsum([len(rows) for rows in held_rows if len(rows)])
    by_day = [float(part.mean()) for part in np.split(better, ends[:-1])]
    low = low_end(by_day)
    if low is None or low <= 0:
        return model
    model.rounds = best
    model.best_from = float(np.quantile(best_forecast, 1 - BEST_SHARE))
    model.leans_on = _leans_on(first, best, x_held, y_held)
    model.gbm = _gbm(best).fit(x_all, y_all)
    return model


def _leans_on(fitted, rounds: int, x: np.ndarray, y: np.ndarray, top: int = 8) -> list[list]:
    """The facts the forecasts lean on most: how much worse the held-out days are forecast
    with each fact shuffled, as shares of the whole."""

    def error(matrix: np.ndarray) -> float:
        for i, forecast in enumerate(fitted.staged_predict(matrix), 1):
            if i == rounds:
                return float(np.mean((y - forecast) ** 2))
        return math.nan

    base = error(x)
    rng = np.random.default_rng(0)
    lost = {}
    for j, fact in enumerate(LEARNED):
        shuffled = x.copy()
        shuffled[:, j] = rng.permutation(shuffled[:, j])
        lost[fact] = max(error(shuffled) - base, 0.0)
    total = sum(lost.values())
    if not total:
        return []
    ranked = sorted(lost.items(), key=lambda kv: kv[1], reverse=True)[:top]
    return [[fact, round(loss / total, 4)] for fact, loss in ranked if loss]


def _forecast_path(data_dir: Path, day: date) -> Path:
    return data_dir / FORECASTS_DIR / f"{day}.npz"


def _of(rows: Rows) -> str:
    """A fingerprint of a day's entries: forecasts are of these, in this order."""
    import hashlib

    digest = hashlib.sha1(rows.time.tobytes(), usedforsecurity=False)
    digest.update(rows.facts.tobytes())
    digest.update(rows.move.tobytes())
    return digest.hexdigest()[:12]


def save_forecast(data_dir: Path, rows: Rows, model: Model, extra: np.ndarray | None) -> None:
    path = _forecast_path(data_dir, rows.day)
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = {"recipe": RECIPE, "version": model.version, "entries": _of(rows),
            "trained_through": str(model.trained_through), "trained_on": model.days,
            "rounds": model.rounds, "best_from": model.best_from}  # fmt: skip
    scratch = path.with_suffix(".tmp.npz")
    np.savez_compressed(scratch, meta=json.dumps(meta), r=model.forecast(rows, extra))
    scratch.replace(path)


def load_forecast(data_dir: Path, rows: Rows, through: date, days: int) -> dict | None:
    """A day's kept forecasts, if they're of its entries as they are now, by a model of the
    current recipe trained on exactly the `days` days through `through`."""
    path = _forecast_path(data_dir, rows.day)
    if not path.exists():
        return None
    with np.load(path, allow_pickle=False) as saved:
        meta = json.loads(str(saved["meta"]))
        want = {"recipe": RECIPE, "version": history.version(), "entries": _of(rows),
                "trained_through": str(through), "trained_on": days}  # fmt: skip
        if any(meta.get(k) != v for k, v in want.items()):
            return None
        return meta | {"r": saved["r"]}


def load_model(data_dir: Path) -> Model | None:
    path = data_dir / MODEL_FILE
    try:
        with open(path, "rb") as f:
            model = pickle.load(f)  # noqa: S301 - the bot's own file, written by `update`
    except (OSError, pickle.UnpicklingError, AttributeError, EOFError, ImportError):
        return None
    current = isinstance(model, Model) and model.recipe == RECIPE
    return model if current and model.version == history.version() else None


def blocks(days: list[date]) -> list[tuple[int, list[date]]]:
    """The test days in blocks of REFIT_DAYS, each with how many days come before it: what
    its model is trained on."""
    return [(start, days[start : start + REFIT_DAYS])
            for start in range(FIRST_TRAIN, len(days), REFIT_DAYS)]  # fmt: skip


def walk(data_dir: Path, log=print) -> int:
    """Forecast every test day that isn't yet (or whose entries or training days changed),
    each by a model of the days before its block. Returns how many were forecast."""
    days = learn_days(data_dir)
    version = history.version()
    rows = {}
    for day in days:
        found = load_rows(data_dir, day)
        if found is not None:
            rows[day] = found
    days = [d for d in days if d in rows]
    done = 0
    saved = load_model(data_dir)
    extra: dict | None = None  # how entries had been going: worked out only if there's work
    for start, test_days in blocks(days):
        through = days[start - 1]
        missing = [d for d in test_days
                   if load_forecast(data_dir, rows[d], through, start) is None]  # fmt: skip
        if not missing:
            continue
        if extra is None:
            extra = lately([rows[d] for d in days])
        if saved is not None and (saved.trained_through, saved.days) == (through, start):
            model = saved
        else:
            model = train([rows[d] for d in days[:start]], version, extra)
            if test_days[-1] == days[-1]:  # the latest block's: tomorrow's forecasts use it
                path = data_dir / MODEL_FILE
                path.parent.mkdir(parents=True, exist_ok=True)
                scratch = path.with_suffix(".tmp")
                with open(scratch, "wb") as f:
                    pickle.dump(model, f)
                scratch.replace(path)
                saved = model
            kept = f"{model.rounds} trees" if model.rounds else "nothing held up: the average"
            log(f"Trained on {model.entries:,} entries of {start} days through {through}: {kept}.")
        for day in missing:
            save_forecast(data_dir, rows[day], model, extra[day])
            done += 1
    return done


# --- trading the forecasts, and what it adds up to ---


_rules: dict[str, object] = {}


def _rules_of(names: list[str]) -> list:
    from spy0dte.strategies import STRATEGIES

    for n in names:
        if n not in _rules:
            _rules[n] = rules_of(STRATEGIES[n]()) if n in STRATEGIES else None
    return [_rules[n] for n in names]


def taken(rows: Rows, allowed: np.ndarray) -> list[int]:
    """The entries the bot would have taken among those `allowed`, strategy by strategy, one
    at a time: while in a trade and its cooldown it misses the ones that come, and it stops
    at its daily limit (as `history.take`)."""
    rules = _rules_of(rows.names)
    chosen: list[int] = []
    current, free_at, count = -1, -math.inf, 0
    for i in np.lexsort((rows.time, rows.strategy)):
        s = int(rows.strategy[i])
        if s != current:
            current, free_at, count = s, -math.inf, 0
        r = rules[s]
        if r is None or not allowed[i] or count >= r.max_trades or rows.time[i] < free_at:
            continue
        chosen.append(int(i))
        count += 1
        free_at = rows.exit[i] + r.cooldown_minutes * 60
    return chosen


def _kinds(names: list[str]) -> np.ndarray:
    """1 for a day trade, 0 for a scalp."""
    from spy0dte.strategies import STRATEGIES

    return np.array([float(n in STRATEGIES and STRATEGIES[n]().s.style == "day") for n in names])


def score_day(rows: Rows, forecast: dict, drag: float) -> dict:
    """A test day traded each way: what the forecasts' picks made, and what as many trades
    of the same kind picked at random would have (from every entry taken one at a time)."""
    cost = history.COST + drag
    made = gross(rows, _r(rows)) - cost  # each entry's estimate, followed on its own
    expected = gross(rows, forecast["r"]) - cost  # ...and what was forecast for it
    kind = _kinds(rows.names)[rows.strategy]
    everything = taken(rows, np.ones(len(rows), dtype=bool))
    typical = {}  # an average trade of each kind that day, with no model
    for k in (0.0, 1.0):
        of_kind = [i for i in everything if kind[i] == k]
        typical[k] = float(np.mean(made[of_kind])) if of_kind else 0.0
    out = {
        "day": str(rows.day),
        "entries": len(rows),
        "everything": [len(everything), round(float(made[everything].sum()), 2)],
        "rungs": [],
    }
    # A model that kept to the average has no opinion of any entry: it trades nothing
    knows = np.full(len(rows), forecast.get("rounds", 0) > 0)
    allowed = {
        "expected": knows & (expected > 0),
        "best": knows & (forecast["r"] >= forecast["best_from"]),
    }
    for key, mask in allowed.items():
        picks = taken(rows, mask)
        out[key] = {
            "passed": int(mask.sum()),
            "trades": len(picks),
            "pnl": round(float(made[picks].sum()), 2),
            "chance": round(float(sum(typical[kind[i]] for i in picks)), 2),
            "day_trades": int(kind[picks].sum()) if picks else 0,
        }
    edges = (-math.inf, *LADDER, math.inf)
    for low, high in zip(edges, edges[1:], strict=False):
        on = knows & (expected >= low) & (expected < high)
        out["rungs"].append(
            [int(on.sum()), round(float(expected[on].sum()), 2), round(float(made[on].sum()), 2)]
        )
    return out


def _judge(key: str, label: str, note: str, scored: list[dict], tried: int = TRIED) -> dict:
    """One way of trading the forecasts over the test days: its picks' days graded as the
    report card grades a strategy's (allowing for what's been `tried`), and how far ahead
    of their own kind they were trade for trade, with whether that's more than luck."""
    days_ = [DayScore(d[key]["trades"], 0, d[key]["pnl"], 0.0, 0.0) for d in scored]
    g = grade(key, days_, tried)
    acted = [d for d in scored if d[key]["trades"]]
    edges = [d[key]["pnl"] - d[key]["chance"] for d in acted]
    low = low_end(edges, 1 - (1 - CONFIDENCE) / tried)
    trades = sum(d[key]["trades"] for d in scored)
    entries = sum(d["entries"] for d in scored)
    years: dict[str, list[float]] = defaultdict(list)
    for d in scored:
        years[d["day"][:4]].append(d[key]["pnl"])
    return {
        "key": key,
        "label": label,
        "note": note,
        "test_days": len(scored),
        "traded_days": len(acted),
        "passed": round(sum(d[key]["passed"] for d in scored) / entries, 4) if entries else None,
        "trades": trades,
        "per_trade": round(g.pnl / trades, 2) if trades else None,
        "per_day": g.per_day,
        "low": g.low,
        "high": g.high,
        "verdict": g.verdict,
        "edge": round(sum(edges) / len(edges), 2) if edges else None,
        "edge_low": None if low is None else round(low, 2),
        "informed": len(acted) >= MIN_TEST_DAYS and low is not None and low > 0,
        "day_trades": round(sum(d[key]["day_trades"] for d in scored) / trades, 4)
        if trades
        else None,
        "years": {y: round(sum(v) / len(v), 2) for y, v in sorted(years.items())},
    }


def _money(x: float | None) -> str:
    return "" if x is None else f"{'−' if x < 0 else '+'}${abs(x):,.2f}"


def verdict(found: dict) -> str:
    """The search in a few sentences."""
    if not found["test_days"]:
        return (
            f"Not started: the first model needs {FIRST_TRAIN} days of entries to learn from "
            f"(there are {found['days']}); then every day after is a test day."
        )
    by = {r["key"]: r for r in found["rules"]}
    expected, best = by["expected"], by["best"]
    days_ = f"{found['test_days']:,} test days"
    if expected["verdict"] == "promising":
        return (
            f"It found something, as far as candles can tell: over {days_} the entries it "
            f"expected a profit on made {_money(expected['per_day'])} a day, a gain even at the "
            f"cautious end of its range ({_money(expected['low'])}), allowing for the "
            f"{TRIED} tries so far. That has earned a test on real option prices, not real money."
        )
    t = found["trainings"]
    held = t["held_up"]
    times = "never" if not held else "only once" if held == 1 else f"{held} times"
    parts = [
        f"Not so far. The model has learned {t['count']} times, a month apart, each time from "
        f"all the days before; {times} did what it learned forecast the days held out from it "
        "better than the plain average, by more than luck."
    ]
    if not expected["trades"]:
        parts.append(f"So over {days_} it had nothing to trade on.")
    else:
        result = (
            f"lost ${-expected['per_day']:,.2f} a day"
            if expected["per_day"] < 0
            else f"made {_money(expected['per_day'])} a day"
        )
        luck = "" if expected["verdict"] == "losing" else ", which could be luck"
        parts.append(
            f"Over {days_}, each forecast by a model that hadn't seen it, it expected a profit "
            f"after costs on {expected['passed']:.2%} of entries, and trading those {result}{luck}."
        )
    if best["edge"] is not None and best["informed"]:
        parts.append(
            f"It did tell better entries from worse: its best 5% beat other trades of the same "
            f"kind by {_money(best['edge'])} a day, more than luck would explain. But they still "
            f"came to {_money(best['per_day'])} a day: not enough to pay the costs."
        )
    parts.append("It learns again every month, and every new day is another test.")
    return " ".join(parts)


def summary(data_dir: Path) -> dict:
    """Every test day traded by its forecasts, and what that adds up to."""
    days = learn_days(data_dir)
    rows = {d: r for d in days if (r := load_rows(data_dir, d)) is not None}
    days = [d for d in days if d in rows]
    drag = history.calibration(data_dir)["drag"]
    scored, latest = [], None
    trainings: dict[int, int] = {}  # each model, by the days it learned from: its trees
    for start, test_days in blocks(days):
        for day in test_days:
            forecast = load_forecast(data_dir, rows[day], days[start - 1], start)
            if forecast is None:
                continue
            scored.append(score_day(rows[day], forecast, drag))
            trainings[start] = forecast["rounds"]
            latest = forecast
    unseen = [d for d in scored if d["day"] > str(RECIPE_SINCE)]
    rungs = [[0, 0.0, 0.0] for _ in range(len(LADDER) + 1)]
    for d in scored:
        for total, rung in zip(rungs, d["rungs"], strict=True):
            for i in range(3):
                total[i] += rung[i]
    edges = (None, *LADDER, None)
    everything = [d["everything"] for d in scored]
    model = load_model(data_dir)
    found = {
        "days": len(days),
        "first": str(days[0]) if days else None,
        "last": str(days[-1]) if days else None,
        "entries": sum(len(r) for r in rows.values()),
        "test_days": len(scored),
        "first_test": scored[0]["day"] if scored else None,
        "refit_days": REFIT_DAYS,
        "facts": len(LEARNED),
        "trainings": {"count": len(trainings), "held_up": sum(r > 0 for r in trainings.values())},
        "cost": round(history.COST + drag, 2),
        "everything": {
            "trades": sum(t for t, _ in everything),
            "per_day": round(sum(p for _, p in everything) / len(scored), 2) if scored else None,
        },
        "rules": [_judge(key, label, note, scored) for key, label, note in RULES],
        # The days since the recipe was set: unseen by whoever chose it, so judged on their own
        "forward": {
            "since": str(RECIPE_SINCE),
            "days": len(unseen),
            "rules": [_judge(key, label, note, unseen, len(RULES)) for key, label, note in RULES],
        },
        "ladder": [
            {
                "from": low,
                "to": high,
                "entries": n,
                "expected": round(e / n, 2) if n else None,
                "made": round(m / n, 2) if n else None,
            }
            for low, high, (n, e, m) in zip(edges, edges[1:], rungs, strict=False)
        ],  # fmt: skip
        "model": None
        if model is None
        else {
            "trained_through": str(model.trained_through),
            "days": model.days,
            "entries": model.entries,
            "rounds": model.rounds,
            "leans_on": [[fact, share, PHRASES[fact]] for fact, share in model.leans_on],
        },  # fmt: skip
        "latest": None if latest is None else latest["trained_through"],
    }
    return found | {"verdict": verdict(found)}


def _stamp(data_dir: Path) -> str:
    """What the kept result is made from: the days' entries, the forecasts, the exit lab's
    days (the costs' drag), and this code."""
    import hashlib

    from spy0dte import research

    digest = hashlib.sha256(Path(__file__).read_bytes())
    digest.update(history.version().encode())
    for folder in (data_dir / LEARN_DIR, data_dir / FORECASTS_DIR,
                   data_dir / research.RESEARCH_DIR, data_dir / EDGE_DIR):  # fmt: skip
        for f in sorted(folder.glob("*.*")):
            digest.update(
                f"{folder.name}/{f.name}:{f.stat().st_mtime_ns}:{f.stat().st_size}".encode()
            )
    return digest.hexdigest()[:16]


def save(data_dir: Path) -> dict:
    """Work the result out and keep it for the app. Returns it."""
    found = summary(data_dir)
    history.keep(data_dir / EDGE_FILE, _stamp(data_dir), found)
    return found


def load(data_dir: Path) -> dict | None:
    """The kept result, if it's of the files and the code there are now."""
    return history.kept(data_dir / EDGE_FILE, _stamp(data_dir))


def update(data_dir: Path, log=print) -> dict:
    """The nightly step: forecast the days that aren't yet (training a model when a block of
    days is full), then work the result out and keep it."""
    done = walk(data_dir, log)
    if done:
        log(f"Forecast {done} day{'' if done == 1 else 's'} of entries.")
    return save(data_dir)


# --- the command ---


def headline(found: dict) -> str:
    return f"The search for an edge: {found['verdict']}"


def format_report(found: dict) -> str:
    if not found["test_days"]:
        return found["verdict"]
    lines = [
        f"Is there an edge to learn? {found['entries']:,} entries on {found['days']} days of "
        f"minute candles ({found['first']} to {found['last']}); the {found['test_days']} from "
        f"{found['first_test']} on were each forecast by a model trained only on the days "
        "before them.",
        "",
        f"{'':<26}{'Entries let in':>15}{'Trades':>8}{'A trade':>10}{'A day':>10}"
        f"{'Range':>22}  {'Grade':<10}{'Against chance':>15}",
    ]
    for r in found["rules"]:
        span = f"{_money(r['low'])} to {_money(r['high'])}" if r["low"] is not None else ""
        luck = (
            "" if r["edge"] is None else "  more than luck" if r["informed"] else "  could be luck"
        )
        lines.append(
            f"{r['label']:<26}{r['passed']:>15.1%}{r['trades']:>8}{_money(r['per_trade']):>10}"
            f"{_money(r['per_day']):>10}{span:>22}  {r['verdict']:<10}{_money(r['edge']):>15}{luck}"
        )
    e = found["everything"]
    lines += [
        f"{'Every entry, no model':<26}{'100.0%':>15}{e['trades']:>8}{'':>10}"
        f"{_money(e['per_day']):>10}",
        "",
        found["verdict"],
        "",
        f"What it forecast against what came (a trade, after ${found['cost']:.2f} of costs):",
        f"{'It expected':<20}{'Entries':>10}{'Expected':>10}{'Came':>10}",
    ]
    for rung in found["ladder"]:
        low, high = rung["from"], rung["to"]
        span = (f"under {_money(high)}" if low is None else f"{_money(low)} or more"
                if high is None else f"{_money(low)} to {_money(high)}")  # fmt: skip
        lines.append(
            f"{span:<20}{rung['entries']:>10,}{_money(rung['expected']):>10}{_money(rung['made']):>10}"
        )
    model = found["model"]
    if model:
        lines += ["", f"The latest model: {model['entries']:,} entries of {model['days']} days "
                  f"through {model['trained_through']}, {model['rounds']} trees."]  # fmt: skip
        if model["leans_on"]:
            most = (f"{phrase} ({share:.0%})" for _, share, phrase in model["leans_on"][:6])
            lines.append("It leans most on: " + "; ".join(most) + ".")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Is there an edge to learn? A model walked forward over the minute history."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    print(format_report(update(args.data)))


if __name__ == "__main__":
    main()
