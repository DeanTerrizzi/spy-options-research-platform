"""Opening range breakout (ORB): trade the first strong move out of the morning's range.

SPY's high and low over the first 15 minutes (9:30-9:45) mark the opening range. When a
1-minute candle closes above the range high, on heavier volume than the candles before it
and above VWAP, buy the nearest call; a close below the range low, below VWAP, buys the
nearest put. The stop goes at the middle of the range and the target one range-height
beyond the breakout.

It trades only in the morning, when moves are biggest and same-day options lose value to
the clock most slowly, and at most once in each direction per day.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time, timedelta
from statistics import median

from spy0dte.engine import TradingEngine
from spy0dte.models import ET, Bar, Fill
from spy0dte.strategy import OptionScalper, ScalperSettings, Setup, Snapshot


@dataclass(frozen=True, slots=True)
class OrbSettings(ScalperSettings):
    range_minutes: int = 15
    first_entry: time = time(9, 45)
    last_entry: time = time(11, 30)
    max_hold: timedelta = timedelta(minutes=20)
    max_trades_per_day: int = 2
    # The breakout candle's volume vs the median of the candles before it (not the opening
    # range's: the first minutes, the 9:30 auction above all, trade far more than any later
    # candle, which made the check nearly impossible to pass).
    volume_factor: float = 1.2
    volume_candles: int = 10
    target_ranges: float = 1.0  # target this many range-heights beyond the breakout level
    max_risk_atr: float = 4.0
    min_reward_to_cost: float = 3.0


class OpeningRangeBreakout(OptionScalper):
    s: OrbSettings

    def __init__(self, settings: OrbSettings | None = None, name: str = "orb") -> None:
        super().__init__(settings or OrbSettings(), name)
        self.new_day()

    def new_day(self) -> None:
        self._high: float | None = None
        self._low: float | None = None
        self._range_volumes: list[float] = []
        self._traded: set[int] = set()  # directions already traded today

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._in_range(candle):
            self._high = max(self._high or candle.high, candle.high)
            self._low = min(self._low or candle.low, candle.low)
            self._range_volumes.append(candle.volume)

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None  # ATR isn't ready in the first minutes; don't wait for it

    def on_fill(self, fill: Fill, ctx: TradingEngine) -> None:
        super().on_fill(fill, ctx)
        if self._pos is not None:
            self._traded.add(self._pos.direction)

    def _heavy(self, candle: Bar) -> bool:
        """The candle trades `volume_factor` times the median of the candles before it,
        leaving out 9:30's (the opening auction)."""
        opening = time(9, 30)
        earlier = [
            c.volume for c in list(self.recent)[:-1] if c.start.astimezone(ET).time() > opening
        ][-self.s.volume_candles :]
        return bool(earlier) and candle.volume >= self.s.volume_factor * median(earlier)

    def _in_range(self, candle: Bar) -> bool:
        start = candle.start.astimezone(ET)
        opening = start.replace(hour=9, minute=30, second=0, microsecond=0)
        return opening <= start < opening + timedelta(minutes=self.s.range_minutes)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self._in_range(candle) or candle.start.astimezone(ET).time() < time(9, 30):
            return None
        if self._high is None or self._low is None or not self._range_volumes:
            return None  # started after the open: no range today
        assert snap.vwap is not None
        if not self._heavy(candle):
            return None
        height = self._high - self._low
        middle = (self._high + self._low) / 2
        if candle.close > self._high >= prev.close and candle.close > snap.vwap:
            direction, level = 1, self._high
        elif candle.close < self._low <= prev.close and candle.close < snap.vwap:
            direction, level = -1, self._low
        else:
            return None
        if direction in self._traded:
            return None
        return Setup(direction, middle, level + direction * self.s.target_ranges * height)


# --- failed breakouts ---


@dataclass(frozen=True, slots=True)
class OrbFailureSettings(OrbSettings):
    first_entry: time = time(9, 46)  # a breakout can fail right after the range closes
    last_entry: time = time(11, 30)
    max_candles_outside: int = 5  # a failure must come back inside within this many candles
    stop_buffer_ranges: float = 0.1  # the stop goes this share of the range past the extreme


def breakout_failed(prev_close: float, close: float, level: float, direction: int) -> bool:
    """After a break beyond `level` in `direction`, a close back inside it."""
    return (prev_close - level) * direction > 0 >= (close - level) * direction


class OrbFailure(OpeningRangeBreakout):
    """A break out of the opening range that fails, closing back inside within a few
    candles, traps the traders who bought the breakout; their exits can push SPY across
    the range. Trade back toward the range's middle, with the stop past the breakout's
    extreme. The mirror image of `orb`, for days the breakout doesn't hold."""

    s: OrbFailureSettings

    def __init__(self, settings: OrbFailureSettings | None = None, name: str = "orb-failure"):
        super().__init__(settings or OrbFailureSettings(), name)

    def new_day(self) -> None:
        super().new_day()
        self._outside: dict[int, tuple[int, float]] = {}  # direction -> (candles out, extreme)

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        super().observe(candle, snap)
        if self._in_range(candle) or self._high is None:
            return
        for direction, level in ((1, self._high), (-1, self._low)):
            beyond = (candle.close - level) * direction > 0
            if beyond:
                count, extreme = self._outside.get(direction, (0, level))
                far = max(extreme, candle.high) if direction > 0 else min(extreme, candle.low)
                self._outside[direction] = (count + 1, far)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self._in_range(candle) or self._high is None or self._low is None:
            return None
        height = self._high - self._low
        middle = (self._high + self._low) / 2
        for direction, level in ((1, self._high), (-1, self._low)):
            count, extreme = self._outside.get(direction, (0, level))
            if not count or count > self.s.max_candles_outside or -direction in self._traded:
                continue
            if breakout_failed(prev.close, candle.close, level, direction):
                del self._outside[direction]
                stop = extreme + direction * self.s.stop_buffer_ranges * height
                return Setup(-direction, stop, middle)
        return None
