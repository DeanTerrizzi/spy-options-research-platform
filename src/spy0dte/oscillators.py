"""Oscillator strategies: overbought and oversold readings turning back.

An oscillator swings between fixed bounds (0 to 100 for most) as momentum ebbs and flows.
With the trend, a dip to "oversold" in an uptrend is a pullback ending; against it, on a
quiet day without a trend, a stretch to an extreme is a snap-back to trade. Each strategy
follows its oscillator's best-known rule:

- stoch-pullback: in a trend, the Stochastic's %K crosses back over %D out of oversold
  (in an uptrend) or overbought (in a downtrend): George Lane's classic entry.
- stoch-rsi: the same with the faster Stochastic RSI (Chande & Kroll).
- cci-breakout: CCI crossing +100 (or -100) starts a strong move; trade with it, on the
  trend's side. Donald Lambert's original use.
- cci-reversal: on a day without a trend (low ADX), CCI back above -100 after a stretch
  below -200, or back below +100 after one above +200: trade the snap-back.
- williams-r: in a trend, %R leaving oversold (up through -80) or overbought (down
  through -20).
- mfi-reversal: the volume-weighted RSI turning back from an extreme (20 or 80) while
  price is stretched a standard deviation past VWAP.
- ultimate-oscillator: back up through 30 (or down through 70), with a confirmation
  candle, on a day without a strong trend.
- awesome-oscillator: Bill Williams' zero-line cross, on VWAP's side.
- trix-cross: TRIX crossing its signal line on the trend's side of zero.

Like every strategy here, these are well-known rules with sensible starting settings, not
proven edges: the scoreboard and backtests judge them.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import time, timedelta

from spy0dte import indicators as ind
from spy0dte.models import Bar
from spy0dte.momentum import MomentumSettings, trend_direction
from spy0dte.strategy import OptionScalper, ScalperSettings, Setup, Snapshot


def cross_up(prev: float, cur: float, level: float) -> bool:
    return prev <= level < cur


def cross_down(prev: float, cur: float, level: float) -> bool:
    return prev >= level > cur


# --- shared machinery for strategies built around one indicator ---


@dataclass(frozen=True, slots=True)
class IndicatorSettings(MomentumSettings):
    """Scalps: in and out within minutes; see MomentumSettings."""

    oversold: float = 20
    overbought: float = 80
    min_adx: float = 0.0  # enter only when ADX is at least this (a trend); 0: any day
    max_adx: float = 0.0  # enter only when ADX is under this (no trend); 0: any day


# Mean reversion: later start, shorter holds, nearer targets, stops past the extreme.
REVERSION = dict(
    first_entry=time(10, 0),
    last_entry=time(14, 30),
    max_hold=timedelta(minutes=15),
    target_r=1.5,
    stop_buffer_atr=0.25,
)


class IndicatorStrategy(OptionScalper):
    """One main indicator (or None), with its value a candle back (for rules about
    crossings), plus ADX, the trend, and a stop past the latest swing. Subclasses write
    `signal`."""

    s: ScalperSettings

    def __init__(self, settings: ScalperSettings, name: str, indicator, by_candle: bool = True):
        super().__init__(settings, name)
        self.indicator = indicator
        self._by_candle = by_candle  # fed whole candles, or just closes
        self.prev_value = None
        self.adx = ind.ADX()

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self.indicator is not None:
            self.prev_value = self.indicator.value
            self.indicator.update(candle if self._by_candle else candle.close)
        self.adx.update(candle)
        self.watch(candle, snap)

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        """Any other bookkeeping, at every completed candle."""

    def ready(self, snap: Snapshot) -> bool:
        indicator_ready = self.indicator is None or (
            self.prev_value is not None and self.indicator.value is not None
        )
        return (
            snap.vwap is not None
            and snap.atr is not None
            and indicator_ready
            and self._adx_allows()
        )

    def _adx_allows(self) -> bool:
        low, high = getattr(self.s, "min_adx", 0.0), getattr(self.s, "max_adx", 0.0)
        if not low and not high:
            return True
        adx = self.adx.value
        return adx is not None and (not low or adx[0] >= low) and (not high or adx[0] < high)

    def trend(self, snap: Snapshot) -> int:
        """+1 in a clear uptrend (EMAs apart, price above VWAP), -1 in a downtrend, else 0."""
        if snap.ema_fast is None or snap.ema_slow is None:
            return 0
        min_gap = getattr(self.s, "min_trend_atr", 0.3)
        return trend_direction(
            snap.ema_fast, snap.ema_slow, snap.candle.close, snap.vwap, snap.atr, min_gap
        )

    def swing_stop(self, direction: int, atr: float) -> float:
        n = getattr(self.s, "swing_candles", 5)
        buffer = getattr(self.s, "stop_buffer_atr", 0.1) * atr
        return self.swing_low(n) - buffer if direction > 0 else self.swing_high(n) + buffer

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        """+1 for a call, -1 for a put, 0 for nothing."""
        raise NotImplementedError

    def stop_for(self, direction: int, candle: Bar, snap: Snapshot) -> float:
        return self.swing_stop(direction, snap.atr)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        direction = self.signal(prev, candle, snap)
        if not direction:
            return None
        stop = self.stop_for(direction, candle, snap)
        return self.reward_multiple(direction, candle.close, stop, getattr(self.s, "target_r", 2))


# --- the rules, as plain functions ---


def kd_pullback(
    prev: tuple[float, float], cur: tuple[float, float], trend: int, low: float, high: float
) -> int:
    """%K crossing %D in the oversold zone in an uptrend (+1), or in the overbought zone in
    a downtrend (-1)."""
    (pk, pd), (k, d) = prev, cur
    if trend > 0 and pk <= pd and k > d and min(pk, k) < low:
        return 1
    if trend < 0 and pk >= pd and k < d and max(pk, k) > high:
        return -1
    return 0


def cci_breakout(prev: float, cur: float, close: float, vwap: float, ema_trend: int) -> int:
    """CCI through +100 above VWAP with the EMAs up (+1), or the mirror image (-1)."""
    if cross_up(prev, cur, 100) and close > vwap and ema_trend > 0:
        return 1
    if cross_down(prev, cur, -100) and close < vwap and ema_trend < 0:
        return -1
    return 0


def cci_snapback(prev: float, cur: float, recent: list[float], extreme: float = 200) -> int:
    """CCI back inside +-100 soon after a stretch beyond +-`extreme`."""
    if cross_up(prev, cur, -100) and min(recent) <= -extreme:
        return 1
    if cross_down(prev, cur, 100) and max(recent) >= extreme:
        return -1
    return 0


def williams_turn(prev: float, cur: float, trend: int) -> int:
    """%R up through -80 in an uptrend (+1), or down through -20 in a downtrend (-1)."""
    if trend > 0 and cross_up(prev, cur, -80):
        return 1
    if trend < 0 and cross_down(prev, cur, -20):
        return -1
    return 0


def mfi_turn(
    prev: float, cur: float, close: float, vwap: float, std: float, low: float, high: float
) -> int:
    """MFI turning up from under `low` with price a standard deviation below VWAP (+1), or
    down from over `high` a standard deviation above it (-1)."""
    if cross_up(prev, cur, low) and close < vwap - std:
        return 1
    if cross_down(prev, cur, high) and close > vwap + std:
        return -1
    return 0


def zero_cross(prev: float, cur: float, close: float, vwap: float) -> int:
    """Crossing zero upward above VWAP (+1), or downward below it (-1)."""
    if cross_up(prev, cur, 0) and close > vwap:
        return 1
    if cross_down(prev, cur, 0) and close < vwap:
        return -1
    return 0


def signal_line_cross(
    prev: tuple[float, float], cur: tuple[float, float], close: float, vwap: float
) -> int:
    """A line crossing its signal line on the trend's side of zero, with price on VWAP's."""
    (pl, ps), (line, sig) = prev, cur
    if pl <= ps and line > sig and line > 0 and close > vwap:
        return 1
    if pl >= ps and line < sig and line < 0 and close < vwap:
        return -1
    return 0


# --- the strategies ---


class StochPullback(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "stoch-pullback"):
        super().__init__(settings or IndicatorSettings(), name, ind.Stochastic())

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        return kd_pullback(
            self.prev_value, self.indicator.value, self.trend(snap), self.s.oversold,
            self.s.overbought,
        )  # fmt: skip


class StochRsiPullback(StochPullback):
    def __init__(self, settings: IndicatorSettings | None = None, name: str = "stoch-rsi"):
        IndicatorStrategy.__init__(
            self, settings or IndicatorSettings(), name, ind.StochRSI(), by_candle=False
        )


class CciBreakout(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "cci-breakout"):
        super().__init__(settings or IndicatorSettings(), name, ind.CCI())

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        if snap.ema_fast is None or snap.ema_slow is None:
            return 0
        ema_trend = (snap.ema_fast > snap.ema_slow) - (snap.ema_fast < snap.ema_slow)
        return cci_breakout(
            self.prev_value, self.indicator.value, candle.close, snap.vwap, ema_trend
        )


class CciReversal(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "cci-reversal"):
        super().__init__(settings or IndicatorSettings(**REVERSION, max_adx=25), name, ind.CCI())
        self._recent: deque[float] = deque(maxlen=10)

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        if self.indicator.value is not None:
            self._recent.append(self.indicator.value)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        return cci_snapback(self.prev_value, self.indicator.value, list(self._recent))


class WilliamsRTurn(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "williams-r"):
        super().__init__(settings or IndicatorSettings(), name, ind.WilliamsR())

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        return williams_turn(self.prev_value, self.indicator.value, self.trend(snap))


class MfiReversal(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "mfi-reversal"):
        super().__init__(settings or IndicatorSettings(**REVERSION), name, ind.MFI())

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        std = self.vwap.std or 0.0
        return mfi_turn(
            self.prev_value, self.indicator.value, candle.close, snap.vwap, std,
            self.s.oversold, self.s.overbought,
        )  # fmt: skip


class UltimateReversal(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(
        self, settings: IndicatorSettings | None = None, name: str = "ultimate-oscillator"
    ):
        defaults = IndicatorSettings(**REVERSION, oversold=30, overbought=70, max_adx=30)
        super().__init__(settings or defaults, name, ind.UltimateOscillator())

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        before, now = self.prev_value, self.indicator.value
        if cross_up(before, now, self.s.oversold) and ind.bullish_confirmation(prev, candle):
            return 1
        if cross_down(before, now, self.s.overbought) and ind.bearish_confirmation(prev, candle):
            return -1
        return 0


class AwesomeZeroCross(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "awesome-oscillator"):
        super().__init__(settings or IndicatorSettings(), name, ind.AwesomeOscillator())

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        return zero_cross(self.prev_value, self.indicator.value, candle.close, snap.vwap)


class TrixCross(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "trix-cross"):
        super().__init__(settings or IndicatorSettings(), name, ind.TRIX(), by_candle=False)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        return signal_line_cross(self.prev_value, self.indicator.value, candle.close, snap.vwap)
