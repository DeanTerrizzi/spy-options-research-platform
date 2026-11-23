"""Volume strategies: trade when volume says who's behind a move.

- obv-breakout: price closes at a new 30-candle high with on-balance volume also at a new
  high (volume confirming the breakout), above VWAP; or the mirror image. Joe
  Granville's rule that volume leads price.
- cmf-trend: Chaikin Money Flow crossing +0.1 (buyers in control) above VWAP with the EMAs
  up, or -0.1 below it with them down.
- vwap-reclaim: after at least half an hour below VWAP, a close back above it on heavy
  volume (or a loss of VWAP after half an hour above): a day-trader favorite.
- value-area: Market Profile's "80% rule", on the day's developing profile: price that
  leaves the value area and closes back inside tends to cross it to the point of control;
  trade toward it.
- volume-spike: a candle on three times the recent volume that closes near its extreme,
  on VWAP's side: someone big stepped in.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import time, timedelta

from spy0dte import indicators as ind
from spy0dte.models import Bar
from spy0dte.oscillators import IndicatorSettings, IndicatorStrategy, cross_down, cross_up
from spy0dte.strategy import Setup, Snapshot


def _average_volume(candles: list[Bar]) -> float | None:
    return sum(c.volume for c in candles) / len(candles) if candles else None


# --- on-balance volume ---


@dataclass(frozen=True, slots=True)
class ObvSettings(IndicatorSettings):
    lookback: int = 30


def obv_breakout(
    close: float, prior_high: float, prior_low: float, obv: float, obv_high: float,
    obv_low: float, vwap: float,
) -> int:  # fmt: skip
    """Price and OBV both beyond their prior highs, above VWAP (+1), or both below their
    prior lows, below it (-1)."""
    if close > prior_high and obv > obv_high and close > vwap:
        return 1
    if close < prior_low and obv < obv_low and close < vwap:
        return -1
    return 0


class ObvBreakout(IndicatorStrategy):
    s: ObvSettings

    def __init__(self, settings: ObvSettings | None = None, name: str = "obv-breakout"):
        settings = settings or ObvSettings()
        super().__init__(settings, name, ind.OBV())
        self._obv: deque[float] = deque(maxlen=settings.lookback + 1)
        self.channel = ind.Donchian(settings.lookback)

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        self._obv.append(self.indicator.value)
        self.channel.update(candle)

    def ready(self, snap: Snapshot) -> bool:
        full = len(self._obv) == self._obv.maxlen
        return super().ready(snap) and full and self.channel.prior is not None

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        earlier = list(self._obv)[:-1]
        high, low, _ = self.channel.prior
        return obv_breakout(
            candle.close, high, low, self._obv[-1], max(earlier), min(earlier), snap.vwap
        )


# --- Chaikin Money Flow ---


class CmfTrend(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "cmf-trend"):
        super().__init__(settings or IndicatorSettings(), name, ind.ChaikinMoneyFlow())

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        if snap.ema_fast is None or snap.ema_slow is None:
            return 0
        before, now = self.prev_value, self.indicator.value
        up, down = snap.ema_fast > snap.ema_slow, snap.ema_fast < snap.ema_slow
        if cross_up(before, now, 0.1) and candle.close > snap.vwap and up:
            return 1
        if cross_down(before, now, -0.1) and candle.close < snap.vwap and down:
            return -1
        return 0


# --- VWAP reclaim ---


@dataclass(frozen=True, slots=True)
class ReclaimSettings(IndicatorSettings):
    last_entry: time = time(14, 30)
    min_candles_away: int = 30  # how long price stayed on the other side of VWAP first
    volume_factor: float = 1.5
    volume_lookback: int = 20


def vwap_reclaim(candles_below: int, candles_above: int, close: float, vwap: float,
                 heavy: bool, min_away: int) -> int:  # fmt: skip
    """A heavy-volume close back above VWAP after `min_away` candles below it (+1), or back
    below after as long above (-1). The counts are up to the previous candle."""
    if not heavy:
        return 0
    if candles_below >= min_away and close > vwap:
        return 1
    if candles_above >= min_away and close < vwap:
        return -1
    return 0


class VwapReclaim(IndicatorStrategy):
    s: ReclaimSettings

    def __init__(self, settings: ReclaimSettings | None = None, name: str = "vwap-reclaim"):
        super().__init__(settings or ReclaimSettings(), name, None)
        self._below = self._above = 0  # candles in a row on each side, before this one
        self._counts = (0, 0)

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        self._counts = (self._below, self._above)
        if snap.vwap is not None:
            self._below = self._below + 1 if candle.close < snap.vwap else 0
            self._above = self._above + 1 if candle.close > snap.vwap else 0

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        earlier = list(self.recent)[-self.s.volume_lookback - 1 : -1]
        average = _average_volume(earlier)
        heavy = average is not None and candle.volume >= self.s.volume_factor * average
        below, above = self._counts
        return vwap_reclaim(below, above, candle.close, snap.vwap, heavy, self.s.min_candles_away)

    def stop_for(self, direction: int, candle: Bar, snap: Snapshot) -> float:
        buffer = self.s.stop_buffer_atr * snap.atr
        return candle.low - buffer if direction > 0 else candle.high + buffer


# --- the value area ("80% rule") ---


@dataclass(frozen=True, slots=True)
class ValueAreaSettings(IndicatorSettings):
    first_entry: time = time(11, 0)  # the profile needs time to take shape
    last_entry: time = time(14, 30)
    max_hold: timedelta = timedelta(minutes=30)
    max_trades_per_day: int = 3
    stop_buffer_atr: float = 0.25
    min_reward_r: float = 1.0  # skip when the point of control is nearer than the risk


def back_into_value(prev_close: float, close: float, low: float, high: float) -> int:
    """A close back inside the value area from above it (-1, toward the point of control
    below) or from below it (+1)."""
    if prev_close > high >= close > low:
        return -1
    if prev_close < low <= close < high:
        return 1
    return 0


class ValueArea(IndicatorStrategy):
    s: ValueAreaSettings

    def __init__(self, settings: ValueAreaSettings | None = None, name: str = "value-area"):
        super().__init__(settings or ValueAreaSettings(), name, ind.VolumeProfile())
        self._area_before: tuple[float, float] | None = None

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        self._area_before = self.indicator.value_area  # judged on the profile so far
        self.indicator.update(candle)

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None and snap.atr is not None and self._area_before is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        low, high = self._area_before
        direction = back_into_value(prev.close, candle.close, low, high)
        poc = self.indicator.poc
        if not direction or poc is None:
            return None
        stop = self.swing_stop(direction, snap.atr)
        risk = (candle.close - stop) * direction
        reward = (poc - candle.close) * direction
        if risk <= 0 or reward < self.s.min_reward_r * risk:
            return None
        return Setup(direction, stop, poc)


# --- volume spike ---


@dataclass(frozen=True, slots=True)
class SpikeSettings(IndicatorSettings):
    volume_factor: float = 3.0
    volume_lookback: int = 20
    min_body: float = 0.6  # the body's share of the candle's range
    close_zone: float = 0.25  # closes within this share of the range from the extreme


def spike(candle: Bar, average: float, vwap: float, s: SpikeSettings) -> int:
    span = candle.high - candle.low
    if span <= 0 or candle.volume < s.volume_factor * average:
        return 0
    if abs(candle.close - candle.open) < s.min_body * span:
        return 0
    if candle.close > candle.open and candle.high - candle.close <= s.close_zone * span:
        return 1 if candle.close > vwap else 0
    if candle.close < candle.open and candle.close - candle.low <= s.close_zone * span:
        return -1 if candle.close < vwap else 0
    return 0


class VolumeSpike(IndicatorStrategy):
    s: SpikeSettings

    def __init__(self, settings: SpikeSettings | None = None, name: str = "volume-spike"):
        super().__init__(settings or SpikeSettings(), name, None)

    def ready(self, snap: Snapshot) -> bool:
        return super().ready(snap) and len(self.recent) > self.s.volume_lookback

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        earlier = list(self.recent)[-self.s.volume_lookback - 1 : -1]
        return spike(candle, _average_volume(earlier), snap.vwap, self.s)

    def stop_for(self, direction: int, candle: Bar, snap: Snapshot) -> float:
        buffer = self.s.stop_buffer_atr * snap.atr
        return candle.low - buffer if direction > 0 else candle.high + buffer
