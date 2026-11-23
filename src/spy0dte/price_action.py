"""Price action with the bigger picture: fair value gaps, market structure, and pullbacks in
the 30-minute trend (indicators.py: FairValueGaps, SwingStructure, TrendTracker), and the
Fisher Transform's turns.

- fvg-retest: with the 30-minute trend, price comes back into a fair value gap it left
  behind (the gap the trend's fast move ran through) and closes back out of it: the gap
  held as support (resistance). Stop just past the gap's far side.
- structure-break: with the 30-minute trend and SPY making higher highs and higher lows, a
  close through the last confirmed swing high: the trend's next leg. Stop past the last
  swing low. The mirror image for downtrends.
- htf-pullback: the classic multi-time-frame entry: with the 30-minute trend up, a
  1-minute dip to the 21 EMA that turns back up on a confirmation candle.
- fisher-turn: the Fisher Transform turning back from a stretch beyond 1.5, aimed at VWAP.

The trend part is the 30-minute candles' EMAs, started each morning from earlier days, so
all of these can trade from the open. None has a track record yet.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time, timedelta

from spy0dte import indicators as ind
from spy0dte.models import Bar
from spy0dte.oscillators import REVERSION, IndicatorSettings, IndicatorStrategy
from spy0dte.pivots import aimed
from spy0dte.strategy import Setup, Snapshot

# --- fair value gaps ---


@dataclass(frozen=True, slots=True)
class FvgSettings(IndicatorSettings):
    first_entry: time = time(9, 45)
    min_gap_atr: float = 0.2  # ignore gaps smaller than this many ATRs
    stop_buffer_atr: float = 0.1
    max_risk_atr: float = 3.0


class FvgRetest(IndicatorStrategy):
    s: FvgSettings

    def __init__(self, settings: FvgSettings | None = None, name: str = "fvg-retest"):
        super().__init__(settings or FvgSettings(), name, None)
        self.gaps = ind.FairValueGaps()
        self._new: list = []  # the gaps the latest candle made (too fresh to retest)

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        before = self.gaps.gaps
        self.gaps.update(candle)
        self._new = [g for g in self.gaps.gaps if g not in before]  # formed on this candle

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        trend = self.htf.trend(candle.close)
        if not trend:
            return None
        for direction, low, high, _ in reversed(self.gaps.gaps):
            if direction != trend or (low, high) in {(g[1], g[2]) for g in self._new}:
                continue
            if high - low < self.s.min_gap_atr * snap.atr:
                continue
            near, far = (high, low) if direction > 0 else (low, high)
            touched = candle.low <= near if direction > 0 else candle.high >= near
            held = (candle.close - near) * direction > 0
            if touched and held:
                stop = far - direction * self.s.stop_buffer_atr * snap.atr
                return self.reward_multiple(direction, candle.close, stop, self.s.target_r)
        return None


# --- market structure ---


@dataclass(frozen=True, slots=True)
class StructureSettings(IndicatorSettings):
    first_entry: time = time(9, 50)
    swing_n: int = 3  # a swing needs this many candles on each side
    stop_buffer_atr: float = 0.1
    max_risk_atr: float = 3.0


class StructureBreak(IndicatorStrategy):
    s: StructureSettings

    def __init__(self, settings: StructureSettings | None = None, name: str = "structure-break"):
        s = settings or StructureSettings()
        super().__init__(s, name, None)
        self.swings = ind.SwingStructure(s.swing_n)

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        self.swings.update(candle)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        trend, structure = self.htf.trend(candle.close), self.swings.trend
        high, low = self.swings.last_high, self.swings.last_low
        if not trend or trend != structure or high is None or low is None:
            return 0
        if trend > 0 and prev.close <= high < candle.close:
            return 1
        if trend < 0 and prev.close >= low > candle.close:
            return -1
        return 0

    def stop_for(self, direction: int, candle: Bar, snap: Snapshot) -> float:
        buffer = self.s.stop_buffer_atr * snap.atr
        return self.swings.last_low - buffer if direction > 0 else self.swings.last_high + buffer


# --- pullbacks in the 30-minute trend ---


@dataclass(frozen=True, slots=True)
class HtfPullbackSettings(IndicatorSettings):
    first_entry: time = time(9, 45)
    touch_atr: float = 0.1  # the dip reaches within this many ATRs of the 21 EMA


class HtfPullback(IndicatorStrategy):
    s: HtfPullbackSettings

    def __init__(self, settings: HtfPullbackSettings | None = None, name: str = "htf-pullback"):
        super().__init__(settings or HtfPullbackSettings(), name, None)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        trend, slow = self.htf.trend(candle.close), snap.ema_slow
        if not trend or slow is None:
            return 0
        touch = self.s.touch_atr * snap.atr
        if trend > 0 and candle.low <= slow + touch and candle.close > slow:
            return 1 if ind.bullish_confirmation(prev, candle) else 0
        if trend < 0 and candle.high >= slow - touch and candle.close < slow:
            return -1 if ind.bearish_confirmation(prev, candle) else 0
        return 0


# --- the Fisher Transform ---


@dataclass(frozen=True, slots=True)
class FisherSettings(IndicatorSettings):
    stretch: float = 1.5
    min_reward_r: float = 1.0


class FisherTurn(IndicatorStrategy):
    s: FisherSettings

    def __init__(self, settings: FisherSettings | None = None, name: str = "fisher-turn"):
        super().__init__(
            settings or FisherSettings(**(REVERSION | {"max_hold": timedelta(minutes=15)})),
            name,
            ind.FisherTransform(9),
        )

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        value = self.indicator.value
        if value is None:
            return None
        fisher, before = value
        if before > self.s.stretch and fisher < before:
            direction = -1
        elif before < -self.s.stretch and fisher > before:
            direction = 1
        else:
            return None
        stop = self.swing_stop(direction, snap.atr)
        if (snap.vwap - candle.close) * direction > 0:
            return aimed(direction, candle.close, stop, snap.vwap, self.s.min_reward_r)
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)
