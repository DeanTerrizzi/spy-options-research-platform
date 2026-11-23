"""Price levels traders work out before the open: pivot points, Camarilla levels, and
Fibonacci retracements of the first hour.

- pivot-bounce: yesterday's floor-trader pivots (the pivot P, supports S1-S3, resistances
  R1-R3). A dip to a level that holds, with a confirmation candle, is a call aimed at the
  next level up; a rally to one that fails, a put aimed at the next level down.
- pivot-breakout: a heavy-volume close through R1 above VWAP (or through S1 below it),
  aimed at R2 (or S2).
- camarilla: Camarilla levels from yesterday's range, with their two classic rules: fade
  a move to H3 or L3 that turns back (on days that open between them), and trade a close
  through H4 or L4.
- fib-retracement: after the first hour's move, a pullback into the "golden pocket"
  (50-61.8% of the way back) that turns with a confirmation candle, aimed at the move's
  extreme, with the stop past the 78.6% level.

Levels like these work, when they do, because many traders watch the same prices. They
come from yesterday's daily bar (market.py) or from today's candles so far, never later.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time, timedelta

from spy0dte import indicators as ind
from spy0dte.models import ET, Bar
from spy0dte.oscillators import IndicatorSettings, IndicatorStrategy
from spy0dte.strategy import Setup, Snapshot


@dataclass(frozen=True, slots=True)
class LevelSettings(IndicatorSettings):
    last_entry: time = time(14, 30)
    max_hold: timedelta = timedelta(minutes=20)
    max_trades_per_day: int = 4
    stop_buffer_atr: float = 0.25
    touch_atr: float = 0.1  # "at the level" means within this many ATRs of it
    min_reward_r: float = 1.0  # skip when the target is nearer than the risk
    volume_factor: float = 1.2  # heavy volume for breakouts, vs the recent average
    volume_lookback: int = 20


def aimed(direction: int, entry: float, stop: float, target: float, min_r: float) -> Setup | None:
    """A setup with a set target, or None if the stop is on the wrong side or the target
    is nearer than `min_r` times the risk."""
    risk = (entry - stop) * direction
    if risk <= 0 or (target - entry) * direction < min_r * risk:
        return None
    return Setup(direction, stop, target)


def bounce(prev: Bar, cur: Bar, level: float, touch: float) -> int:
    """Price comes down to `level` and holds (+1), or up to it and fails (-1)."""
    if prev.close > level and cur.low <= level + touch and cur.close > level:
        return 1 if ind.bullish_confirmation(prev, cur) else 0
    if prev.close < level and cur.high >= level - touch and cur.close < level:
        return -1 if ind.bearish_confirmation(prev, cur) else 0
    return 0


def next_level(levels: list[float], price: float, direction: int) -> float | None:
    """The nearest level beyond `price` in `direction`."""
    beyond = [x for x in levels if (x - price) * direction > 0]
    if not beyond:
        return None
    return min(beyond) if direction > 0 else max(beyond)


class _Levels(IndicatorStrategy):
    """Shared: today's levels from yesterday's daily bar, worked out once a day."""

    s: LevelSettings

    def __init__(self, settings: LevelSettings, name: str) -> None:
        super().__init__(settings, name, None)
        self._levels_day: date | None = None
        self._levels: dict[str, float] | None = None

    def compute(self, high: float, low: float, close: float) -> dict[str, float]:
        raise NotImplementedError

    def levels(self) -> dict[str, float] | None:
        if self._day != self._levels_day:
            self._levels_day, self._levels = self._day, None
            yesterday = self.ctx.daily.previous(self._day) if self.ctx and self._day else None
            if yesterday is not None:
                self._levels = self.compute(yesterday.high, yesterday.low, yesterday.close)
        return self._levels

    def heavy(self, candle: Bar) -> bool:
        earlier = list(self.recent)[-self.s.volume_lookback - 1 : -1]
        if not earlier:
            return False
        return candle.volume >= self.s.volume_factor * sum(c.volume for c in earlier) / len(earlier)


class PivotBounce(_Levels):
    def __init__(self, settings: LevelSettings | None = None, name: str = "pivot-bounce"):
        super().__init__(settings or LevelSettings(), name)

    def compute(self, high: float, low: float, close: float) -> dict[str, float]:
        return ind.floor_pivots(high, low, close)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        levels = self.levels()
        if not levels:
            return None
        prices = sorted(levels.values())
        touch, buffer = self.s.touch_atr * snap.atr, self.s.stop_buffer_atr * snap.atr
        held = [(abs(candle.close - x), x) for x in prices if bounce(prev, candle, x, touch)]
        if not held:
            return None
        level = min(held)[1]
        direction = bounce(prev, candle, level, touch)
        target = next_level(prices, candle.close, direction)
        if target is None:
            return None
        stop = level - buffer if direction > 0 else level + buffer
        return aimed(direction, candle.close, stop, target, self.s.min_reward_r)


class PivotBreakout(_Levels):
    def __init__(self, settings: LevelSettings | None = None, name: str = "pivot-breakout"):
        super().__init__(settings or LevelSettings(), name)

    def compute(self, high: float, low: float, close: float) -> dict[str, float]:
        return ind.floor_pivots(high, low, close)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        levels = self.levels()
        if not levels or not self.heavy(candle):
            return None
        if prev.close <= levels["R1"] < candle.close and candle.close > snap.vwap:
            direction, target = 1, levels["R2"]
        elif prev.close >= levels["S1"] > candle.close and candle.close < snap.vwap:
            direction, target = -1, levels["S2"]
        else:
            return None
        stop = self.swing_stop(direction, snap.atr)
        return aimed(direction, candle.close, stop, target, self.s.min_reward_r)


class Camarilla(_Levels):
    def __init__(self, settings: LevelSettings | None = None, name: str = "camarilla"):
        super().__init__(settings or LevelSettings(), name)
        self._center: float | None = None

    def compute(self, high: float, low: float, close: float) -> dict[str, float]:
        self._center = close
        return ind.camarilla(high, low, close)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        levels = self.levels()
        if not levels or self._day_open is None:
            return None
        buffer, touch = self.s.stop_buffer_atr * snap.atr, self.s.touch_atr * snap.atr
        # Breakouts through H4 and L4
        if prev.close <= levels["H4"] < candle.close:
            return self.reward_multiple(1, candle.close, self.swing_stop(1, snap.atr), 2.0)
        if prev.close >= levels["L4"] > candle.close:
            return self.reward_multiple(-1, candle.close, self.swing_stop(-1, snap.atr), 2.0)
        # Fades at H3 and L3, on days that opened between them
        if not levels["L3"] < self._day_open < levels["H3"]:
            return None
        if bounce(prev, candle, levels["H3"], touch) < 0:
            stop = candle.high + buffer
            return aimed(-1, candle.close, stop, self._center, self.s.min_reward_r)
        if bounce(prev, candle, levels["L3"], touch) > 0:
            stop = candle.low - buffer
            return aimed(1, candle.close, stop, self._center, self.s.min_reward_r)
        return None


# --- Fibonacci retracement of the first hour ---


@dataclass(frozen=True, slots=True)
class FibSettings(LevelSettings):
    first_entry: time = time(10, 30)
    last_entry: time = time(13, 30)
    max_hold: timedelta = timedelta(minutes=30)
    max_trades_per_day: int = 1
    move_end: time = time(10, 30)  # the move is the first hour's, 9:30 to this
    min_move_atr: float = 3.0  # it must span at least this many ATRs to count


def golden_pocket(move_start: float, move_end: float, cur: Bar, prev: Bar) -> int:
    """A candle reaching 50-61.8% of the way back from a move, then turning back its way."""
    levels = ind.fibonacci_levels(move_start, move_end)
    half, golden = levels[0.5], levels[0.618]
    if move_end > move_start and cur.low <= half and cur.close >= golden:
        return 1 if ind.bullish_confirmation(prev, cur) else 0
    if move_end < move_start and cur.high >= half and cur.close <= golden:
        return -1 if ind.bearish_confirmation(prev, cur) else 0
    return 0


class FibRetracement(IndicatorStrategy):
    s: FibSettings

    def __init__(self, settings: FibSettings | None = None, name: str = "fib-retracement"):
        super().__init__(settings or FibSettings(), name, None)
        self.new_day()

    def new_day(self) -> None:
        self._high: tuple[float, int] | None = None  # (price, candle number)
        self._low: tuple[float, int] | None = None
        self._count = 0

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        self._count += 1
        local = candle.start.astimezone(ET).time()
        if not time(9, 30) <= local < self.s.move_end:
            return
        if self._high is None or candle.high > self._high[0]:
            self._high = (candle.high, self._count)
        if self._low is None or candle.low < self._low[0]:
            self._low = (candle.low, self._count)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self._high is None or self._low is None:
            return None
        if candle.start.astimezone(ET).time() < self.s.move_end:
            return None
        (high, when_high), (low, when_low) = self._high, self._low
        if high - low < self.s.min_move_atr * snap.atr:
            return None
        start, end = (low, high) if when_high > when_low else (high, low)
        direction = golden_pocket(start, end, candle, prev)
        if not direction:
            return None
        buffer = self.s.stop_buffer_atr * snap.atr
        stop = ind.fibonacci_levels(start, end)[0.786] - direction * buffer
        return aimed(direction, candle.close, stop, end, self.s.min_reward_r)
