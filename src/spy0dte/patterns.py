"""Candlestick-pattern strategies: the classic multi-candle shapes, where they matter.

- star-reversal: a morning star at the low of the last 20 candles, or an evening star at
  their high. Reversal patterns only mean something at an extreme.
- soldiers-crows: three white soldiers above VWAP with the EMAs up (steady buying: the
  move continues), or three black crows below it with the EMAs down.
- harami-reversal: a bullish harami while RSI is oversold (under 30), or a bearish one
  while it's overbought (over 70): the textbook setting for them.

Patterns come from Japanese rice traders (popularized by Steve Nison); on 1-minute
candles they're noisier than on the daily charts they were made for, so judge them on
many trades.
"""

from __future__ import annotations

from dataclasses import dataclass

from spy0dte import indicators as ind
from spy0dte.models import Bar
from spy0dte.oscillators import REVERSION, IndicatorSettings, IndicatorStrategy
from spy0dte.strategy import Snapshot


@dataclass(frozen=True, slots=True)
class PatternSettings(IndicatorSettings):
    extreme_candles: int = 20  # "at an extreme" means the high or low of this many candles


def star_at_extreme(candles: list[Bar], lookback: int) -> int:
    """The last three candles form a morning star whose middle candle made the lowest low
    of `lookback` candles (+1), or an evening star at the highest high (-1)."""
    if len(candles) < 3:
        return 0
    first, star, cur = candles[-3:]
    window = candles[-lookback:]
    if ind.morning_star(first, star, cur) and min(first.low, star.low) <= min(
        c.low for c in window
    ):
        return 1
    if ind.evening_star(first, star, cur) and max(first.high, star.high) >= max(
        c.high for c in window
    ):
        return -1
    return 0


class StarReversal(IndicatorStrategy):
    s: PatternSettings

    def __init__(self, settings: PatternSettings | None = None, name: str = "star-reversal"):
        super().__init__(settings or PatternSettings(**REVERSION), name, None)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        return star_at_extreme(list(self.recent), self.s.extreme_candles)

    def stop_for(self, direction: int, candle: Bar, snap: Snapshot) -> float:
        return self.swing_stop(direction, snap.atr)


def soldiers_or_crows(candles: list[Bar], vwap: float, ema_fast: float, ema_slow: float) -> int:
    if len(candles) < 3:
        return 0
    a, b, c = candles[-3:]
    if ind.three_white_soldiers(a, b, c) and c.close > vwap and ema_fast > ema_slow:
        return 1
    if ind.three_black_crows(a, b, c) and c.close < vwap and ema_fast < ema_slow:
        return -1
    return 0


class SoldiersCrows(IndicatorStrategy):
    s: PatternSettings

    def __init__(self, settings: PatternSettings | None = None, name: str = "soldiers-crows"):
        super().__init__(settings or PatternSettings(), name, None)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        if snap.ema_fast is None or snap.ema_slow is None:
            return 0
        return soldiers_or_crows(list(self.recent), snap.vwap, snap.ema_fast, snap.ema_slow)

    def stop_for(self, direction: int, candle: Bar, snap: Snapshot) -> float:
        middle = self.recent[-2]  # past the middle soldier (or crow)
        buffer = self.s.stop_buffer_atr * snap.atr
        return middle.low - buffer if direction > 0 else middle.high + buffer


def harami_at_extreme(prev: Bar, cur: Bar, rsi_then: float, low: float, high: float) -> int:
    """A harami after RSI reached oversold (+1) or overbought (-1)."""
    if ind.bullish_harami(prev, cur) and rsi_then < low:
        return 1
    if ind.bearish_harami(prev, cur) and rsi_then > high:
        return -1
    return 0


class HaramiReversal(IndicatorStrategy):
    s: PatternSettings

    def __init__(self, settings: PatternSettings | None = None, name: str = "harami-reversal"):
        defaults = PatternSettings(**REVERSION, oversold=30, overbought=70)
        super().__init__(settings or defaults, name, None)
        self._rsi: float | None = None
        self._rsi_before: float | None = None

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        self._rsi_before, self._rsi = self._rsi, snap.rsi

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        if self._rsi_before is None:
            return 0
        return harami_at_extreme(prev, candle, self._rsi_before, self.s.oversold, self.s.overbought)

    def stop_for(self, direction: int, candle: Bar, snap: Snapshot) -> float:
        buffer = self.s.stop_buffer_atr * snap.atr
        return prev_extreme(self.recent[-2], direction) - direction * buffer


def prev_extreme(candle: Bar, direction: int) -> float:
    return candle.low if direction > 0 else candle.high
