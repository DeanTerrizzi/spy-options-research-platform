"""Trend-following strategies: indicators that define a trend, traded as it turns.

- supertrend: the Supertrend flips (a close through its line) on VWAP's side; the line
  then trails as the stop. 5-minute candles, held for hours: a day trade.
- donchian-breakout: the Turtles' rule on 5-minute candles: a close beyond the last 20
  candles' range; out when price crosses the 10-candle channel the other way. A day trade.
- psar-flip: the Parabolic SAR flips with ADX showing a real trend, and trails as the
  stop, as Welles Wilder designed it. 3-minute candles.
- ichimoku-tk: the conversion line crosses the base line (a "TK cross") above the cloud,
  with the lagging span clear of price 26 candles back: Ichimoku's strong signal.
- ichimoku-breakout: a close out of the cloud (a kumo breakout) in the lines' direction.
- keltner-breakout: a close outside the Keltner Channel as ADX rises: volatility
  expanding in one direction.
- hull-turn: the Hull moving average turns, on VWAP's side.
- kama-cross: price crosses Kaufman's adaptive average while price moves efficiently.
- aroon-trend: Aroon up rises past 70 with Aroon down under 30 (or the mirror image).
- vortex-cross: VI+ crosses VI- with ADX above 20.
- heikin-ashi: after a pullback of opposite-color Heikin-Ashi candles, the first strong
  one with no wick against it, in the trend's direction. 3-minute candles.
- ema-ribbon: the 8/13/21/34/55 EMAs fan out in order (a Fibonacci ribbon), with price
  beyond the fastest.
- regression-channel: in a rising least-squares channel, a dip to its lower edge that
  turns back up (or the mirror image in a falling one).
- elder-impulse: Alexander Elder's impulse system: the first candle on which the 13 EMA
  and the MACD histogram both rise (or both fall).
- triple-screen: Elder's triple screen in miniature: the tide from a slow EMA's slope, a
  pullback when the 2-candle force index goes against it, and entry on the candle that
  breaks back past the previous one.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import time, timedelta

from spy0dte import indicators as ind
from spy0dte.daytrade import DayTradeSettings
from spy0dte.models import Bar
from spy0dte.oscillators import IndicatorSettings, IndicatorStrategy
from spy0dte.strategy import Snapshot


@dataclass(frozen=True, slots=True)
class TrendDaySettings(DayTradeSettings):
    """Day trades on 5-minute candles, trailed by the strategy's own indicator."""

    last_entry: time = time(14, 30)
    max_trades_per_day: int = 3
    trail_r: float = 0.0  # the indicator trails the stop instead (see `manage`)
    swing_candles: int = 3


def flipped(before: int, now: int, close: float, vwap: float) -> int:
    """A trend reading that just changed, on VWAP's side: +1, -1, or 0."""
    if now == before:
        return 0
    if now > 0 and close > vwap:
        return 1
    if now < 0 and close < vwap:
        return -1
    return 0


# --- Supertrend ---


class SupertrendFlip(IndicatorStrategy):
    s: TrendDaySettings

    def __init__(self, settings: TrendDaySettings | None = None, name: str = "supertrend"):
        super().__init__(settings or TrendDaySettings(), name, ind.Supertrend())

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        return flipped(self.prev_value[1], self.indicator.value[1], candle.close, snap.vwap)

    def stop_for(self, direction: int, candle: Bar, snap: Snapshot) -> float:
        return self.indicator.value[0]  # the line itself

    def manage(self, pos, candle: Bar, snap: Snapshot) -> float | None:
        value = self.indicator.value
        return value[0] if value and value[1] == pos.direction else None


# --- Donchian (the Turtles) ---


@dataclass(frozen=True, slots=True)
class DonchianSettings(TrendDaySettings):
    period: int = 20
    exit_period: int = 10


def channel_break(prior: tuple[float, float, float], close: float, vwap: float) -> int:
    """A close above the prior channel's top, above VWAP (+1), or below its bottom (-1)."""
    upper, lower, _ = prior
    if close > upper and close > vwap:
        return 1
    if close < lower and close < vwap:
        return -1
    return 0


class DonchianBreakout(IndicatorStrategy):
    s: DonchianSettings

    def __init__(self, settings: DonchianSettings | None = None, name: str = "donchian-breakout"):
        settings = settings or DonchianSettings()
        super().__init__(settings, name, ind.Donchian(settings.period))
        self.exit_channel = ind.Donchian(settings.exit_period)

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        self.exit_channel.update(candle)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        return channel_break(self.prev_value, candle.close, snap.vwap)

    def stop_for(self, direction: int, candle: Bar, snap: Snapshot) -> float:
        exits = self.exit_channel.value
        if exits is None:
            return self.swing_stop(direction, snap.atr)
        buffer = self.s.stop_buffer_atr * snap.atr
        return exits[1] - buffer if direction > 0 else exits[0] + buffer

    def manage(self, pos, candle: Bar, snap: Snapshot) -> float | None:
        exits = self.exit_channel.value
        if exits is None:
            return None
        return exits[1] if pos.direction > 0 else exits[0]


# --- Parabolic SAR ---


@dataclass(frozen=True, slots=True)
class PsarSettings(IndicatorSettings):
    candle_minutes: int = 3
    max_hold: timedelta = timedelta(minutes=30)
    target_r: float = 3.0
    min_adx: float = 20


class PsarFlip(IndicatorStrategy):
    s: PsarSettings

    def __init__(self, settings: PsarSettings | None = None, name: str = "psar-flip"):
        super().__init__(settings or PsarSettings(), name, ind.ParabolicSAR())

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        return flipped(self.prev_value[1], self.indicator.value[1], candle.close, snap.vwap)

    def manage(self, pos, candle: Bar, snap: Snapshot) -> float | None:
        value = self.indicator.value
        return value[0] if value and value[1] == pos.direction else None


# --- Ichimoku ---


def tk_cross(prev: tuple, cur: tuple, close: float) -> int:
    """The conversion line crossing the base line, with price beyond the cloud and past
    where it was 26 candles ago."""
    pt, pk = prev[0], prev[1]
    tenkan, kijun, a, b, lagging = cur
    if pt <= pk and tenkan > kijun and close > max(a, b) and close > lagging:
        return 1
    if pt >= pk and tenkan < kijun and close < min(a, b) and close < lagging:
        return -1
    return 0


def kumo_breakout(prev: tuple, cur: tuple, prev_close: float, close: float) -> int:
    """A close out of the cloud, having been in or beyond the other side of it, with the
    conversion line on the breakout's side of the base line."""
    tenkan, kijun, a, b, _ = cur
    pa, pb = prev[2], prev[3]
    if prev_close <= max(pa, pb) and close > max(a, b) and tenkan > kijun:
        return 1
    if prev_close >= min(pa, pb) and close < min(a, b) and tenkan < kijun:
        return -1
    return 0


class IchimokuTK(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "ichimoku-tk"):
        super().__init__(settings or IndicatorSettings(), name, ind.Ichimoku())

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        return tk_cross(self.prev_value, self.indicator.value, candle.close)

    def stop_for(self, direction: int, candle: Bar, snap: Snapshot) -> float:
        kijun, buffer = self.indicator.value[1], self.s.stop_buffer_atr * snap.atr
        return kijun - buffer if direction > 0 else kijun + buffer


class IchimokuBreakout(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "ichimoku-breakout"):
        super().__init__(settings or IndicatorSettings(), name, ind.Ichimoku())

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        return kumo_breakout(self.prev_value, self.indicator.value, prev.close, candle.close)


# --- Keltner Channels ---


class KeltnerBreakout(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "keltner-breakout"):
        super().__init__(settings or IndicatorSettings(min_adx=20), name, ind.Keltner())
        self._adx: deque[float] = deque(maxlen=2)

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        if self.adx.value is not None:
            self._adx.append(self.adx.value[0])

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        if len(self._adx) < 2 or self._adx[1] <= self._adx[0]:
            return 0  # ADX must be rising
        _, upper, lower = self.indicator.value
        _, prev_upper, prev_lower = self.prev_value
        if prev.close <= prev_upper and candle.close > upper and candle.close > snap.vwap:
            return 1
        if prev.close >= prev_lower and candle.close < lower and candle.close < snap.vwap:
            return -1
        return 0


# --- moving averages that turn ---


def slope_turn(values: list[float], close: float, vwap: float) -> int:
    """The latest three values of a line: it turned up, with price above it and VWAP (+1),
    or turned down, with price below both (-1)."""
    a, b, c = values
    if b - a <= 0 < c - b and close > c and close > vwap:
        return 1
    if b - a >= 0 > c - b and close < c and close < vwap:
        return -1
    return 0


class HullTurn(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "hull-turn"):
        super().__init__(settings or IndicatorSettings(), name, ind.HullMA(21), by_candle=False)
        self._values: deque[float] = deque(maxlen=3)

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        if self.indicator.value is not None:
            self._values.append(self.indicator.value)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        if len(self._values) < 3:
            return 0
        return slope_turn(list(self._values), candle.close, snap.vwap)


@dataclass(frozen=True, slots=True)
class KamaSettings(IndicatorSettings):
    min_efficiency: float = 0.3  # price must move this efficiently (0 to 1)


class KamaCross(IndicatorStrategy):
    s: KamaSettings

    def __init__(self, settings: KamaSettings | None = None, name: str = "kama-cross"):
        super().__init__(settings or KamaSettings(), name, ind.KAMA(), by_candle=False)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        efficiency = self.indicator.efficiency
        if efficiency is None or efficiency < self.s.min_efficiency:
            return 0
        before, now = self.prev_value, self.indicator.value
        if prev.close <= before and candle.close > now and now > before:
            return 1
        if prev.close >= before and candle.close < now and now < before:
            return -1
        return 0


class EmaRibbon(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "ema-ribbon"):
        super().__init__(settings or IndicatorSettings(), name, ind.EMA(55), by_candle=False)
        self._fast = [ind.EMA(n) for n in (8, 13, 21, 34)]
        self._state = self._state_before = 0

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        values = [e.update(candle.close) for e in self._fast] + [self.indicator.value]
        self._state_before = self._state
        if None in values:
            self._state = 0
        elif (
            all(a > b for a, b in zip(values, values[1:], strict=False))
            and candle.close > values[0]
        ):
            self._state = 1
        elif (
            all(a < b for a, b in zip(values, values[1:], strict=False))
            and candle.close < values[0]
        ):
            self._state = -1
        else:
            self._state = 0

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        if self._state == self._state_before or not self._state:
            return 0
        side = 1 if candle.close > snap.vwap else -1
        return self._state if self._state == side else 0


# --- Aroon and Vortex ---


class AroonTrend(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "aroon-trend"):
        super().__init__(settings or IndicatorSettings(), name, ind.Aroon(25))

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        (pu, pd), (up, down) = self.prev_value, self.indicator.value
        if pu < 70 <= up and down <= 30 and candle.close > snap.vwap:
            return 1
        if pd < 70 <= down and up <= 30 and candle.close < snap.vwap:
            return -1
        return 0


class VortexCross(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "vortex-cross"):
        super().__init__(settings or IndicatorSettings(min_adx=20), name, ind.Vortex())

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        (pp, pm), (plus, minus) = self.prev_value, self.indicator.value
        if pp <= pm and plus > minus and candle.close > snap.vwap:
            return 1
        if pp >= pm and plus < minus and candle.close < snap.vwap:
            return -1
        return 0


# --- Heikin-Ashi ---


@dataclass(frozen=True, slots=True)
class HeikinSettings(IndicatorSettings):
    candle_minutes: int = 3
    max_hold: timedelta = timedelta(minutes=30)
    pullback_candles: int = 2


def heikin_resume(pullback: list[Bar], ha: Bar, trend: int) -> int:
    """After `pullback` Heikin-Ashi candles against the trend, a strong one with it: a
    body at least half its range and no wick on the side it's leaving."""
    span = ha.high - ha.low
    if span <= 0 or abs(ha.close - ha.open) < 0.5 * span:
        return 0
    if trend > 0 and ha.close > ha.open and min(ha.open, ha.close) - ha.low <= 0.05 * span:
        return 1 if all(c.close < c.open for c in pullback) else 0
    if trend < 0 and ha.close < ha.open and ha.high - max(ha.open, ha.close) <= 0.05 * span:
        return -1 if all(c.close > c.open for c in pullback) else 0
    return 0


class HeikinAshiTrend(IndicatorStrategy):
    s: HeikinSettings

    def __init__(self, settings: HeikinSettings | None = None, name: str = "heikin-ashi"):
        settings = settings or HeikinSettings()
        super().__init__(settings, name, ind.HeikinAshi())
        self._candles: deque[Bar] = deque(maxlen=settings.pullback_candles + 1)

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        self._candles.append(self.indicator.value)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        if len(self._candles) < self._candles.maxlen:
            return 0
        *pullback, ha = self._candles
        return heikin_resume(pullback, ha, self.trend(snap))


# --- regression channel ---


@dataclass(frozen=True, slots=True)
class RegressionSettings(IndicatorSettings):
    period: int = 30
    channel_std: float = 2.0
    min_slope_atr: float = 0.02  # the line must rise (or fall) this many ATRs a candle


class RegressionChannel(IndicatorStrategy):
    s: RegressionSettings

    def __init__(
        self, settings: RegressionSettings | None = None, name: str = "regression-channel"
    ):
        settings = settings or RegressionSettings()
        super().__init__(settings, name, ind.LinearRegression(settings.period), by_candle=False)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        level, slope, spread = self.indicator.value
        edge, steep = self.s.channel_std * spread, self.s.min_slope_atr * snap.atr
        lower, upper = level - edge, level + edge
        if slope >= steep and candle.low <= lower < candle.close:
            return 1 if ind.bullish_confirmation(prev, candle) else 0
        if slope <= -steep and candle.high >= upper > candle.close:
            return -1 if ind.bearish_confirmation(prev, candle) else 0
        return 0


# --- Alexander Elder ---


class ElderImpulse(IndicatorStrategy):
    s: IndicatorSettings

    def __init__(self, settings: IndicatorSettings | None = None, name: str = "elder-impulse"):
        super().__init__(settings or IndicatorSettings(), name, ind.EMA(13), by_candle=False)
        self.macd = ind.MACD()
        self._histogram: float | None = None
        self._color = self._color_before = 0

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        before = self._histogram
        self.macd.update(candle.close)
        self._histogram = self.macd.value[2] if self.macd.value else None
        self._color_before = self._color
        ema, prev_ema = self.indicator.value, self.prev_value
        if None in (ema, prev_ema, before, self._histogram):
            self._color = 0
        elif ema > prev_ema and self._histogram > before:
            self._color = 1  # green: both rising
        elif ema < prev_ema and self._histogram < before:
            self._color = -1  # red: both falling
        else:
            self._color = 0

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        if not self._color or self._color == self._color_before:
            return 0
        side = 1 if candle.close > snap.vwap else -1
        return self._color if self._color == side else 0


@dataclass(frozen=True, slots=True)
class TripleScreenSettings(IndicatorSettings):
    tide_period: int = 65  # about a 13-candle EMA on 5-minute candles
    tide_lookback: int = 5


class TripleScreen(IndicatorStrategy):
    s: TripleScreenSettings

    def __init__(self, settings: TripleScreenSettings | None = None, name: str = "triple-screen"):
        settings = settings or TripleScreenSettings()
        super().__init__(settings, name, ind.ForceIndex(2))
        self.tide = ind.EMA(settings.tide_period)
        self._tide: deque[float] = deque(maxlen=settings.tide_lookback + 1)

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        if (value := self.tide.update(candle.close)) is not None:
            self._tide.append(value)

    def ready(self, snap: Snapshot) -> bool:
        return super().ready(snap) and len(self._tide) == self._tide.maxlen

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        force = self.prev_value  # the previous candle's: was it a pullback?
        if self._tide[-1] > self._tide[0] and force < 0 and candle.close > prev.high:
            return 1
        if self._tide[-1] < self._tide[0] and force > 0 and candle.close < prev.low:
            return -1
        return 0
