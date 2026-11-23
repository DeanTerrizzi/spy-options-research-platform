"""Day trades around yesterday's prices: the overnight gap and yesterday's high and low.

These use SPY's daily history (market.py), which the live feed refreshes each morning,
and only ever days before the one being traded.

- gap-fill: a modest gap from yesterday's close tends to close back up during the day
  ("fill"). Once SPY starts moving back toward yesterday's close, trade toward it.
- gap-and-go: a big gap tends to keep going instead. Once SPY breaks beyond the first
  5 minutes' range in the gap's direction, trade with it.
- prev-day-breakout: yesterday's high and low are levels traders watch; a clean break
  beyond one, on VWAP's side, tends to run.
- noise-area: SPY's usual distance from its open at each time of day, over the last 14
  days, marks a band; a break out of it tends to keep going (Zarattini, Aziz & Barbon,
  2024). Uses SPY's 30-minute history.

Gap fills and gap continuations are long-standing trader lore with mixed evidence; the
split between "fill" and "go" at a gap of about 0.6% is a common rule of thumb, not a
research result. Starting points to test, like the rest.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time

from spy0dte.daytrade import DayTradeSettings
from spy0dte.engine import TradingEngine
from spy0dte.models import ET, Bar, Fill
from spy0dte.strategy import OptionScalper, Setup, Snapshot


def gap_pct(day_open: float, prev_close: float) -> float:
    """Today's open vs yesterday's close, in percent."""
    return (day_open / prev_close - 1) * 100


class _Levels(OptionScalper):
    """Shared: yesterday's daily bar, from the engine's daily history."""

    def _yesterday(self):
        if self.ctx is None or self._day is None:
            return None
        return self.ctx.daily.previous(self._day)

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None  # the 5-minute ATR isn't ready this early


# --- gap fill ---


@dataclass(frozen=True, slots=True)
class GapFillSettings(DayTradeSettings):
    first_entry: time = time(9, 40)
    last_entry: time = time(10, 30)
    max_trades_per_day: int = 1
    min_gap_pct: float = 0.15  # smaller gaps are noise
    max_gap_pct: float = 0.6  # bigger ones tend to keep going (see gap-and-go)
    target_r: float = 3.0  # overridden by the fill itself when that's nearer


def gap_fill_signal(
    gap: float, min_gap: float, max_gap: float, close: float, day_open: float, vwap: float
) -> int:
    """-1 (a put) when a modest gap up starts closing: SPY back below its open and VWAP.
    +1 (a call) for the mirror image after a gap down. 0 otherwise."""
    if not min_gap <= abs(gap) <= max_gap:
        return 0
    if gap > 0 and close < day_open and close < vwap:
        return -1
    if gap < 0 and close > day_open and close > vwap:
        return 1
    return 0


class GapFill(_Levels):
    s: GapFillSettings

    def __init__(self, settings: GapFillSettings | None = None, name: str = "gap-fill"):
        super().__init__(settings or GapFillSettings(), name)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        yesterday = self._yesterday()
        if yesterday is None or self._day_open is None:
            return None
        gap = gap_pct(self._day_open, yesterday.close)
        direction = gap_fill_signal(
            gap, self.s.min_gap_pct, self.s.max_gap_pct, candle.close, self._day_open, snap.vwap
        )
        if not direction:
            return None
        fill_target = yesterday.close
        if (fill_target - candle.close) * direction <= 0:
            return None  # the gap has already filled: nothing left to trade toward
        # The stop goes past the day's extreme on the gap's side; the target is the fill.
        stop = self._day_high if direction < 0 else self._day_low
        setup = self.reward_multiple(direction, candle.close, stop, self.s.target_r)
        if setup is None:
            return None
        if (fill_target - candle.close) * direction < (setup.target - candle.close) * direction:
            setup = Setup(direction, stop, fill_target)
        return setup


# --- gap and go ---


@dataclass(frozen=True, slots=True)
class GapGoSettings(DayTradeSettings):
    first_entry: time = time(9, 40)
    last_entry: time = time(11, 0)
    max_trades_per_day: int = 1
    min_gap_pct: float = 0.6


def gap_go_signal(
    gap: float, min_gap: float, close: float, first_high: float, first_low: float, vwap: float
) -> int:
    """A big gap, and SPY breaks beyond the first 5 minutes' range in the gap's direction,
    on VWAP's side."""
    if abs(gap) < min_gap:
        return 0
    if gap > 0 and close > first_high and close > vwap:
        return 1
    if gap < 0 and close < first_low and close < vwap:
        return -1
    return 0


class GapAndGo(_Levels):
    s: GapGoSettings

    def __init__(self, settings: GapGoSettings | None = None, name: str = "gap-and-go"):
        super().__init__(settings or GapGoSettings(), name)
        self.new_day()

    def new_day(self) -> None:
        self._first: Bar | None = None  # the first 5-minute candle

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._first is None and candle.start.astimezone(ET).time() == time(9, 30):
            self._first = candle

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        yesterday = self._yesterday()
        if yesterday is None or self._first is None or self._day_open is None:
            return None
        gap = gap_pct(self._day_open, yesterday.close)
        first = self._first
        direction = gap_go_signal(
            gap, self.s.min_gap_pct, candle.close, first.high, first.low, snap.vwap
        )
        if not direction:
            return None
        stop = first.low if direction > 0 else first.high
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)


# --- yesterday's high and low ---


@dataclass(frozen=True, slots=True)
class PrevDaySettings(DayTradeSettings):
    first_entry: time = time(10, 0)
    last_entry: time = time(14, 0)
    swing_candles: int = 3


def prev_day_break(prev_close: float, close: float, high: float, low: float, vwap: float) -> int:
    """A candle closing beyond yesterday's high (low) after the one before it hadn't, on
    VWAP's side."""
    if prev_close <= high < close and close > vwap:
        return 1
    if prev_close >= low > close and close < vwap:
        return -1
    return 0


class PrevDayBreakout(_Levels):
    s: PrevDaySettings

    def __init__(self, settings: PrevDaySettings | None = None, name: str = "prev-day-breakout"):
        super().__init__(settings or PrevDaySettings(), name)
        self.new_day()

    def new_day(self) -> None:
        self._traded: set[int] = set()  # each direction once a day

    def on_fill(self, fill: Fill, ctx: TradingEngine) -> None:
        super().on_fill(fill, ctx)
        if self._pos is not None:
            self._traded.add(self._pos.direction)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        yesterday = self._yesterday()
        if yesterday is None:
            return None
        direction = prev_day_break(
            prev.close, candle.close, yesterday.high, yesterday.low, snap.vwap
        )
        if not direction or direction in self._traded:
            return None
        n = self.s.swing_candles
        stop = self.swing_low(n) if direction > 0 else self.swing_high(n)
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)


# --- the noise area: intraday momentum on SPY ---


@dataclass(frozen=True, slots=True)
class NoiseAreaSettings(DayTradeSettings):
    first_entry: time = time(10, 0)
    last_entry: time = time(15, 0)
    max_trades_per_day: int = 3
    lookback_days: int = 14
    band_scale: float = 1.0  # widen (above 1) or narrow the noise band
    trail_r: float = 0.0  # the stop follows the band and VWAP instead
    target_r: float = 50.0  # no target: held until the stop or the close


def noise_bounds(
    day_open: float, prev_close: float, noise: float, scale: float = 1.0
) -> tuple[float, float]:
    """The band SPY usually stays inside at this time of day: (upper, lower)."""
    return (
        max(day_open, prev_close) * (1 + scale * noise),
        min(day_open, prev_close) * (1 - scale * noise),
    )


def noise_signal(close: float, upper: float, lower: float) -> int:
    return 1 if close > upper else -1 if close < lower else 0


class NoiseArea(_Levels):
    """Zarattini, Aziz & Barbon (2024), "Beat the Market: An Effective Intraday Momentum
    Strategy for S&P500 ETF (SPY)": each day has a "noise area" around the open, as wide as
    SPY typically strays from its open by that time of day (the average over the last 14
    days). Inside it, moves are noise; a break out of it, checked on the hour and half hour,
    tends to keep going. The stop trails at the band's edge or VWAP, whichever is nearer.
    They report strong results on SPY shares 2007-2024; this trades same-day options."""

    s: NoiseAreaSettings

    def __init__(self, settings: NoiseAreaSettings | None = None, name: str = "noise-area"):
        super().__init__(settings or NoiseAreaSettings(), name)

    def _bounds(self, at: time) -> tuple[float, float] | None:
        yesterday = self._yesterday()
        if yesterday is None or self._day_open is None or self.ctx is None:
            return None
        noise = self.ctx.daily.noise(self._day, at, self.s.lookback_days)
        if noise is None:
            return None
        return noise_bounds(self._day_open, yesterday.close, noise, self.s.band_scale)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        end = candle.end.astimezone(ET)
        if end.minute not in (0, 30):
            return None  # the strategy checks on the hour and half hour
        bounds = self._bounds(end.time())
        if bounds is None:
            return None
        upper, lower = bounds
        direction = noise_signal(candle.close, upper, lower)
        if not direction:
            return None
        edge = upper if direction > 0 else lower
        stop = max(edge, snap.vwap) if direction > 0 else min(edge, snap.vwap)
        if (candle.close - stop) * direction <= 0:
            stop = edge
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)

    def manage(self, pos, candle: Bar, snap: Snapshot) -> float | None:
        end = candle.end.astimezone(ET)
        mark = end.replace(minute=0 if end.minute < 30 else 30).time()
        bounds = self._bounds(mark)
        if bounds is None or snap.vwap is None:
            return None
        upper, lower = bounds
        return max(upper, snap.vwap) if pos.direction > 0 else min(lower, snap.vwap)


# --- trend days: a first hour much wider than usual ---


@dataclass(frozen=True, slots=True)
class TrendDaySettings(DayTradeSettings):
    first_entry: time = time(10, 30)
    last_entry: time = time(10, 35)
    max_trades_per_day: int = 1
    range_multiple: float = 1.3  # the first hour at least this much wider than usual
    near_extreme: float = 0.2  # closing within this share of the range from its high (low)
    lookback_days: int = 14


def trend_day_signal(
    close: float, high: float, low: float, vwap: float, near_extreme: float
) -> int:
    """At the end of a wide first hour: closing near its high, above VWAP (or the mirror)."""
    span = high - low
    if span <= 0:
        return 0
    if close >= high - near_extreme * span and close > vwap:
        return 1
    if close <= low + near_extreme * span and close < vwap:
        return -1
    return 0


class TrendDayRider(_Levels):
    """A first hour much wider than SPY's usual first hour (from its 30-minute history),
    closing near one end of it, often marks a trend day: the move keeps going. At 10:30,
    trade that way, with the stop at the first hour's middle and a trailing stop after.
    Wide opening ranges predicting trend days is a long-standing trader rule (Crabel)."""

    s: TrendDaySettings

    def __init__(self, settings: TrendDaySettings | None = None, name: str = "trend-day-rider"):
        super().__init__(settings or TrendDaySettings(), name)
        self.new_day()

    def new_day(self) -> None:
        self._high: float | None = None
        self._low: float | None = None

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if candle.start.astimezone(ET).time() < time(10, 30):
            self._high = max(self._high or candle.high, candle.high)
            self._low = min(self._low or candle.low, candle.low)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if candle.end.astimezone(ET).time() != time(10, 30) or self._high is None:
            return None
        usual = (
            self.ctx.daily.first_hour_range(self._day, self.s.lookback_days) if self.ctx else None
        )
        span = self._high - self._low
        if not usual or span < self.s.range_multiple * usual:
            return None
        direction = trend_day_signal(
            candle.close, self._high, self._low, snap.vwap, self.s.near_extreme
        )
        if not direction:
            return None
        middle = (self._high + self._low) / 2
        return self.reward_multiple(direction, candle.close, middle, self.s.target_r)
