"""Candles, indicators, and candlestick patterns, updated one candle at a time.

Everything here updates incrementally, so a live bot and a backtest compute exactly the
same values from the same candles, with no chance of peeking at future data.
"""

from __future__ import annotations

import math
from collections import deque
from datetime import date, datetime, timedelta

from spy0dte.models import ET, Bar


class CandleBuilder:
    """Combines small bars (the recorder's 5-second bars) into candles aligned to the clock.

    With `minutes=1`, candles run 9:30:00-9:31:00, 9:31:00-9:32:00, and so on.
    """

    def __init__(self, minutes: int = 1) -> None:
        self.size = timedelta(minutes=minutes)
        self._current: Bar | None = None
        self._current_end: datetime | None = None

    def add(self, bar: Bar) -> Bar | None:
        """Add a bar. Returns a candle when this bar completes one, otherwise None."""
        completed = None
        if self._current_end is not None and bar.start >= self._current_end:
            completed = self._current  # a gap in the data: close the old candle as it is
            self._current = None
        if self._current is None:
            start = _floor(bar.start, self.size)
            self._current_end = start + self.size
            self._current = Bar(
                bar.symbol,
                start,
                self._current_end,
                bar.open,
                bar.high,
                bar.low,
                bar.close,
                bar.volume,
            )
        else:
            c = self._current
            self._current = Bar(
                c.symbol,
                c.start,
                c.end,
                c.open,
                max(c.high, bar.high),
                min(c.low, bar.low),
                bar.close,
                c.volume + bar.volume,
            )
        if bar.end >= self._current.end:
            completed, self._current, self._current_end = self._current, None, None
        return completed


def _floor(ts: datetime, size: timedelta) -> datetime:
    local = ts.astimezone(ET)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight + ((local - midnight) // size) * size


class EMA:
    """Exponential moving average. `value` is None until `period` values have arrived."""

    def __init__(self, period: int) -> None:
        self.period = period
        self._alpha = 2 / (period + 1)
        self._count = 0
        self._value: float | None = None

    def update(self, x: float) -> float | None:
        self._count += 1
        if self._value is None:
            self._value = x
        else:
            self._value += self._alpha * (x - self._value)
        return self.value

    @property
    def value(self) -> float | None:
        return self._value if self._count >= self.period else None


class VWAP:
    """Volume-weighted average price since the open. Resets each New York trading day."""

    def __init__(self) -> None:
        self._day: date | None = None
        self._pv = self._pv2 = self._volume = 0.0

    def update(self, candle: Bar) -> float | None:
        day = candle.start.astimezone(ET).date()
        if day != self._day:
            self._day, self._pv, self._pv2, self._volume = day, 0.0, 0.0, 0.0
        typical = (candle.high + candle.low + candle.close) / 3
        self._pv += typical * candle.volume
        self._pv2 += typical * typical * candle.volume
        self._volume += candle.volume
        return self.value

    @property
    def value(self) -> float | None:
        return self._pv / self._volume if self._volume > 0 else None

    @property
    def std(self) -> float | None:
        """Volume-weighted standard deviation of price around VWAP: the width of its bands."""
        if self._volume <= 0:
            return None
        mean = self._pv / self._volume
        return math.sqrt(max(self._pv2 / self._volume - mean * mean, 0.0))


class Bollinger:
    """Bollinger Bands: a moving average with bands `k` standard deviations above and below."""

    def __init__(self, period: int = 20, k: float = 2.0) -> None:
        self.k = k
        self._closes: deque[float] = deque(maxlen=period)
        self.value: tuple[float, float, float] | None = None  # (middle, upper, lower)

    def update(self, close: float) -> tuple[float, float, float] | None:
        self._closes.append(close)
        if len(self._closes) == self._closes.maxlen:
            n = len(self._closes)
            mean = sum(self._closes) / n
            sd = math.sqrt(sum((c - mean) ** 2 for c in self._closes) / n)
            self.value = (mean, mean + self.k * sd, mean - self.k * sd)
        return self.value


class MACD:
    """MACD: the gap between a fast and a slow EMA, with a signal line (an EMA of that gap)."""

    def __init__(self, fast: int = 12, slow: int = 26, signal: int = 9) -> None:
        self._fast, self._slow, self._signal = EMA(fast), EMA(slow), EMA(signal)
        self.value: tuple[float, float, float] | None = None  # (macd, signal, histogram)

    def update(self, close: float) -> tuple[float, float, float] | None:
        fast, slow = self._fast.update(close), self._slow.update(close)
        if fast is None or slow is None:
            return None
        macd = fast - slow
        signal = self._signal.update(macd)
        if signal is not None:
            self.value = (macd, signal, macd - signal)
        return self.value


class RSI:
    """Relative strength index (Wilder's smoothing), from 0 to 100."""

    def __init__(self, period: int = 14) -> None:
        self.period = period
        self._prev: float | None = None
        self._gains: list[float] = []
        self._avg_gain = self._avg_loss = 0.0
        self._ready = False

    def update(self, close: float) -> float | None:
        if self._prev is None:
            self._prev = close
            return None
        change, self._prev = close - self._prev, close
        gain, loss = max(change, 0.0), max(-change, 0.0)
        if not self._ready:
            self._gains.append(change)
            if len(self._gains) == self.period:
                self._avg_gain = sum(max(c, 0.0) for c in self._gains) / self.period
                self._avg_loss = sum(max(-c, 0.0) for c in self._gains) / self.period
                self._ready = True
            return self.value
        n = self.period
        self._avg_gain = (self._avg_gain * (n - 1) + gain) / n
        self._avg_loss = (self._avg_loss * (n - 1) + loss) / n
        return self.value

    @property
    def value(self) -> float | None:
        if not self._ready:
            return None
        if self._avg_loss == 0:
            return 100.0
        return 100 - 100 / (1 + self._avg_gain / self._avg_loss)


class ATR:
    """Average true range (Wilder's smoothing): how far price typically moves per candle."""

    def __init__(self, period: int = 14) -> None:
        self.period = period
        self._prev_close: float | None = None
        self._ranges: list[float] = []
        self._value: float | None = None

    def update(self, candle: Bar) -> float | None:
        tr = candle.high - candle.low
        if self._prev_close is not None:
            tr = max(tr, abs(candle.high - self._prev_close), abs(candle.low - self._prev_close))
        self._prev_close = candle.close
        if self._value is None:
            self._ranges.append(tr)
            if len(self._ranges) == self.period:
                self._value = sum(self._ranges) / self.period
        else:
            self._value = (self._value * (self.period - 1) + tr) / self.period
        return self._value

    @property
    def value(self) -> float | None:
        return self._value


class ADX:
    """Average directional index (Wilder): how strongly price is trending, either way.

    `value` is (adx, plus_di, minus_di). ADX runs 0-100: under ~20 is a choppy, trendless
    market; over ~25-30 a strong trend. +DI above -DI means the trend is up, below means
    down. It needs about twice `period` candles before it's ready.
    """

    def __init__(self, period: int = 14) -> None:
        self.period = period
        self._prev: Bar | None = None
        self._count = 0
        self._tr = self._plus_dm = self._minus_dm = 0.0  # Wilder's running sums
        self._dx: list[float] = []
        self._adx: float | None = None
        self._value: tuple[float, float, float] | None = None

    def update(self, candle: Bar) -> tuple[float, float, float] | None:
        prev, self._prev = self._prev, candle
        if prev is None:
            return None
        up, down = candle.high - prev.high, prev.low - candle.low
        plus_dm = up if up > down and up > 0 else 0.0
        minus_dm = down if down > up and down > 0 else 0.0
        tr = max(
            candle.high - candle.low, abs(candle.high - prev.close), abs(candle.low - prev.close)
        )
        p = self.period
        if self._count < p:
            self._tr += tr
            self._plus_dm += plus_dm
            self._minus_dm += minus_dm
            self._count += 1
            if self._count < p:
                return None
        else:
            self._tr += tr - self._tr / p
            self._plus_dm += plus_dm - self._plus_dm / p
            self._minus_dm += minus_dm - self._minus_dm / p
        plus_di = 100 * self._plus_dm / self._tr if self._tr else 0.0
        minus_di = 100 * self._minus_dm / self._tr if self._tr else 0.0
        total = plus_di + minus_di
        dx = 100 * abs(plus_di - minus_di) / total if total else 0.0
        if self._adx is None:
            self._dx.append(dx)
            if len(self._dx) < p:
                return None
            self._adx = sum(self._dx) / p
        else:
            self._adx = (self._adx * (p - 1) + dx) / p
        self._value = (self._adx, plus_di, minus_di)
        return self._value

    @property
    def value(self) -> tuple[float, float, float] | None:
        return self._value


# --- more moving averages ---


class SMA:
    """Simple moving average of the latest `period` values."""

    def __init__(self, period: int) -> None:
        self._values: deque[float] = deque(maxlen=period)
        self.value: float | None = None

    def update(self, x: float) -> float | None:
        self._values.append(x)
        if len(self._values) == self._values.maxlen:
            self.value = sum(self._values) / len(self._values)
        return self.value


class WMA:
    """Weighted moving average: the latest value counts `period` times, the oldest once."""

    def __init__(self, period: int) -> None:
        self._values: deque[float] = deque(maxlen=period)
        self._weights = period * (period + 1) / 2
        self.value: float | None = None

    def update(self, x: float) -> float | None:
        self._values.append(x)
        if len(self._values) == self._values.maxlen:
            self.value = sum(v * (i + 1) for i, v in enumerate(self._values)) / self._weights
        return self.value


class HullMA:
    """Hull moving average (Alan Hull, 2005): smooth, yet quick to turn.
    WMA(2 * WMA(n/2) - WMA(n)) over sqrt(n) values."""

    def __init__(self, period: int = 21) -> None:
        self._half, self._full = WMA(max(period // 2, 1)), WMA(period)
        self._smooth = WMA(max(round(math.sqrt(period)), 1))
        self.value: float | None = None

    def update(self, x: float) -> float | None:
        half, full = self._half.update(x), self._full.update(x)
        if half is not None and full is not None:
            self.value = self._smooth.update(2 * half - full)
        return self.value


class KAMA:
    """Kaufman's adaptive moving average (Perry Kaufman, 1995): follows price closely while
    it moves efficiently in one direction and barely moves in chop. `efficiency` is the
    latest efficiency ratio: 0 is pure noise, 1 a straight line."""

    def __init__(self, period: int = 10, fast: int = 2, slow: int = 30) -> None:
        self._closes: deque[float] = deque(maxlen=period + 1)
        self._fast, self._slow = 2 / (fast + 1), 2 / (slow + 1)
        self.value: float | None = None
        self.efficiency: float | None = None

    def update(self, x: float) -> float | None:
        self._closes.append(x)
        if len(self._closes) < self._closes.maxlen:
            return None
        closes = list(self._closes)
        change = abs(closes[-1] - closes[0])
        noise = sum(abs(b - a) for a, b in zip(closes, closes[1:], strict=False))
        self.efficiency = change / noise if noise else 0.0
        sc = (self.efficiency * (self._fast - self._slow) + self._slow) ** 2
        self.value = x if self.value is None else self.value + sc * (x - self.value)
        return self.value


# --- channels ---


class Keltner:
    """Keltner Channels: an EMA with bands `k` ATRs above and below it.
    `value` is (middle, upper, lower)."""

    def __init__(self, period: int = 20, k: float = 2.0, atr_period: int = 10) -> None:
        self._ema, self._atr, self.k = EMA(period), ATR(atr_period), k
        self.value: tuple[float, float, float] | None = None

    def update(self, candle: Bar) -> tuple[float, float, float] | None:
        mid, atr = self._ema.update(candle.close), self._atr.update(candle)
        if mid is not None and atr is not None:
            self.value = (mid, mid + self.k * atr, mid - self.k * atr)
        return self.value


class Donchian:
    """Donchian channel (Richard Donchian; the Turtles' breakout): the highest high and
    lowest low of the latest `period` candles. `value` is (upper, lower, middle) including
    the latest candle; `prior` is the channel before it, which a breakout closes beyond."""

    def __init__(self, period: int = 20) -> None:
        self._candles: deque[Bar] = deque(maxlen=period)
        self.value: tuple[float, float, float] | None = None
        self.prior: tuple[float, float, float] | None = None

    def update(self, candle: Bar) -> tuple[float, float, float] | None:
        self.prior = self.value
        self._candles.append(candle)
        if len(self._candles) == self._candles.maxlen:
            high = max(c.high for c in self._candles)
            low = min(c.low for c in self._candles)
            self.value = (high, low, (high + low) / 2)
        return self.value


class LinearRegression:
    """A least-squares line through the latest `period` closes. `value` is (level, slope,
    spread): the line's value at the latest candle, its rise per candle, and the standard
    deviation of closes around it (for a regression channel)."""

    def __init__(self, period: int = 30) -> None:
        self._closes: deque[float] = deque(maxlen=period)
        self.value: tuple[float, float, float] | None = None

    def update(self, close: float) -> tuple[float, float, float] | None:
        self._closes.append(close)
        n = len(self._closes)
        if n < self._closes.maxlen:
            return None
        ys = list(self._closes)
        mean_x, mean_y = (n - 1) / 2, sum(ys) / n
        sxx = sum((x - mean_x) ** 2 for x in range(n))
        slope = sum((x - mean_x) * (y - mean_y) for x, y in enumerate(ys)) / sxx
        intercept = mean_y - slope * mean_x
        spread = math.sqrt(sum((y - intercept - slope * x) ** 2 for x, y in enumerate(ys)) / n)
        self.value = (intercept + slope * (n - 1), slope, spread)
        return self.value


# --- oscillators ---


def _range_position(candles: deque[Bar], close: float) -> float:
    """Where `close` sits in the candles' range: 0 at the low, 1 at the high."""
    high = max(c.high for c in candles)
    low = min(c.low for c in candles)
    return (close - low) / (high - low) if high > low else 0.5


class Stochastic:
    """Stochastic oscillator (George Lane): where the close sits in the range of the latest
    `period` candles, 0 (at the low) to 100 (at the high). `value` is (%K, %D): %K smoothed
    over `smooth` candles (the "slow" stochastic) and %D, its `signal`-candle average.
    Under 20 is oversold, over 80 overbought."""

    def __init__(self, period: int = 14, smooth: int = 3, signal: int = 3) -> None:
        self._candles: deque[Bar] = deque(maxlen=period)
        self._k, self._d = SMA(smooth), SMA(signal)
        self.value: tuple[float, float] | None = None

    def update(self, candle: Bar) -> tuple[float, float] | None:
        self._candles.append(candle)
        if len(self._candles) < self._candles.maxlen:
            return None
        k = self._k.update(100 * _range_position(self._candles, candle.close))
        if k is not None and (d := self._d.update(k)) is not None:
            self.value = (k, d)
        return self.value


class StochRSI:
    """Stochastic RSI (Chande & Kroll, 1994): the stochastic of RSI itself, so it swings
    between oversold and overbought faster than RSI. `value` is (%K, %D), 0 to 100."""

    def __init__(
        self, rsi_period: int = 14, period: int = 14, smooth: int = 3, signal: int = 3
    ) -> None:
        self._rsi = RSI(rsi_period)
        self._values: deque[float] = deque(maxlen=period)
        self._k, self._d = SMA(smooth), SMA(signal)
        self.value: tuple[float, float] | None = None

    def update(self, close: float) -> tuple[float, float] | None:
        rsi = self._rsi.update(close)
        if rsi is None:
            return None
        self._values.append(rsi)
        if len(self._values) < self._values.maxlen:
            return None
        high, low = max(self._values), min(self._values)
        k = self._k.update(100 * (rsi - low) / (high - low) if high > low else 50.0)
        if k is not None and (d := self._d.update(k)) is not None:
            self.value = (k, d)
        return self.value


class CCI:
    """Commodity Channel Index (Donald Lambert, 1980): how far the typical price is from its
    `period`-candle average, in units of its mean deviation. Beyond +100 or -100 is an
    unusually strong move."""

    def __init__(self, period: int = 20) -> None:
        self._typical: deque[float] = deque(maxlen=period)
        self.value: float | None = None

    def update(self, candle: Bar) -> float | None:
        typical = (candle.high + candle.low + candle.close) / 3
        self._typical.append(typical)
        n = len(self._typical)
        if n < self._typical.maxlen:
            return None
        mean = sum(self._typical) / n
        deviation = sum(abs(x - mean) for x in self._typical) / n
        self.value = (typical - mean) / (0.015 * deviation) if deviation else 0.0
        return self.value


class WilliamsR:
    """Williams %R (Larry Williams): the close's place in the latest `period` candles'
    range, from -100 (at the low) to 0 (at the high). Under -80 is oversold, over -20
    overbought."""

    def __init__(self, period: int = 14) -> None:
        self._candles: deque[Bar] = deque(maxlen=period)
        self.value: float | None = None

    def update(self, candle: Bar) -> float | None:
        self._candles.append(candle)
        if len(self._candles) == self._candles.maxlen:
            self.value = -100 * (1 - _range_position(self._candles, candle.close))
        return self.value


class MFI:
    """Money Flow Index: RSI weighted by volume, 0 to 100. Under 20 is oversold, over 80
    overbought."""

    def __init__(self, period: int = 14) -> None:
        self._flows: deque[tuple[float, float]] = deque(maxlen=period)  # (in, out)
        self._prev_typical: float | None = None
        self.value: float | None = None

    def update(self, candle: Bar) -> float | None:
        typical = (candle.high + candle.low + candle.close) / 3
        flow = typical * candle.volume
        prev, self._prev_typical = self._prev_typical, typical
        if prev is None:
            return None
        self._flows.append((flow if typical > prev else 0.0, flow if typical < prev else 0.0))
        if len(self._flows) < self._flows.maxlen:
            return None
        inflow = sum(f for f, _ in self._flows)
        outflow = sum(f for _, f in self._flows)
        self.value = 100.0 if outflow == 0 else 100 - 100 / (1 + inflow / outflow)
        return self.value


class UltimateOscillator:
    """Ultimate Oscillator (Larry Williams, 1976): buying pressure over three spans at once
    (7, 14, and 28 candles), weighted 4:2:1, from 0 to 100. Under 30 is oversold, over 70
    overbought."""

    def __init__(self, short: int = 7, medium: int = 14, long: int = 28) -> None:
        self._spans = (short, medium, long)
        self._pressure: deque[tuple[float, float]] = deque(maxlen=long)  # (buying, range)
        self._prev_close: float | None = None
        self.value: float | None = None

    def update(self, candle: Bar) -> float | None:
        prev, self._prev_close = self._prev_close, candle.close
        if prev is None:
            return None
        low, high = min(candle.low, prev), max(candle.high, prev)
        self._pressure.append((candle.close - low, high - low))
        if len(self._pressure) < self._pressure.maxlen:
            return None
        rows = list(self._pressure)
        averages = []
        for n in self._spans:
            buying = sum(b for b, _ in rows[-n:])
            ranges = sum(r for _, r in rows[-n:])
            averages.append(buying / ranges if ranges else 0.5)
        self.value = 100 * (4 * averages[0] + 2 * averages[1] + averages[2]) / 7
        return self.value


class AwesomeOscillator:
    """Awesome Oscillator (Bill Williams): the 5-candle average of the candles' midpoints
    minus the 34-candle average. Above zero, short-term momentum is up."""

    def __init__(self, fast: int = 5, slow: int = 34) -> None:
        self._fast, self._slow = SMA(fast), SMA(slow)
        self.value: float | None = None

    def update(self, candle: Bar) -> float | None:
        mid = (candle.high + candle.low) / 2
        fast, slow = self._fast.update(mid), self._slow.update(mid)
        if fast is not None and slow is not None:
            self.value = fast - slow
        return self.value


class ROC:
    """Rate of change: the close's percent change over the latest `period` candles."""

    def __init__(self, period: int = 12) -> None:
        self._closes: deque[float] = deque(maxlen=period + 1)
        self.value: float | None = None

    def update(self, close: float) -> float | None:
        self._closes.append(close)
        if len(self._closes) == self._closes.maxlen:
            self.value = 100 * (close / self._closes[0] - 1)
        return self.value


class TRIX:
    """TRIX (Jack Hutson, 1980s): the percent change of a triple-smoothed EMA, which filters
    out small moves, with a signal line. `value` is (trix, signal)."""

    def __init__(self, period: int = 15, signal: int = 9) -> None:
        self._emas = (EMA(period), EMA(period), EMA(period))
        self._signal = EMA(signal)
        self._prev: float | None = None
        self.value: tuple[float, float] | None = None

    def update(self, close: float) -> tuple[float, float] | None:
        x: float | None = close
        for ema in self._emas:
            x = ema.update(x)
            if x is None:
                return None
        prev, self._prev = self._prev, x
        if prev is None or prev == 0:
            return None
        trix = 100 * (x - prev) / prev
        signal = self._signal.update(trix)
        if signal is not None:
            self.value = (trix, signal)
        return self.value


# --- trend ---


class ParabolicSAR:
    """Parabolic SAR (Welles Wilder, 1978): a stop that trails price, closing in faster
    each time the trend makes a new extreme; when price crosses it, the trend flips.
    `value` is (sar, direction): +1 with the SAR under price (an uptrend), -1 over it."""

    def __init__(self, step: float = 0.02, max_step: float = 0.2) -> None:
        self.step, self.max_step = step, max_step
        self._prev: Bar | None = None
        self._prev2: Bar | None = None
        self._direction = 0
        self._sar = self._extreme = 0.0
        self._af = step
        self.value: tuple[float, int] | None = None

    def update(self, candle: Bar) -> tuple[float, int] | None:
        prev = self._prev
        if prev is None:
            self._prev = candle
            return None
        if self._direction == 0:  # start in the second candle's direction
            self._direction = 1 if candle.close >= prev.close else -1
            up = self._direction > 0
            self._sar = min(prev.low, candle.low) if up else max(prev.high, candle.high)
            self._extreme = max(prev.high, candle.high) if up else min(prev.low, candle.low)
        else:
            sar = self._sar + self._af * (self._extreme - self._sar)
            before = [c for c in (prev, self._prev2) if c is not None]
            if self._direction > 0:
                sar = min(sar, *(c.low for c in before))  # never inside the last two candles
                if candle.low < sar:  # stopped out: the trend flips down
                    self._direction, self._af = -1, self.step
                    sar, self._extreme = max(self._extreme, candle.high), candle.low
                elif candle.high > self._extreme:
                    self._extreme = candle.high
                    self._af = min(self._af + self.step, self.max_step)
            else:
                sar = max(sar, *(c.high for c in before))
                if candle.high > sar:
                    self._direction, self._af = 1, self.step
                    sar, self._extreme = min(self._extreme, candle.low), candle.high
                elif candle.low < self._extreme:
                    self._extreme = candle.low
                    self._af = min(self._af + self.step, self.max_step)
            self._sar = sar
        self._prev2, self._prev = prev, candle
        self.value = (self._sar, self._direction)
        return self.value


class Supertrend:
    """Supertrend (Olivier Seban): a line `multiplier` ATRs from the candle's midpoint that
    only moves in the trend's direction; a close through it flips the trend. `value` is
    (line, direction): +1 with the line under price (an uptrend), -1 over it."""

    def __init__(self, period: int = 10, multiplier: float = 3.0) -> None:
        self._atr = ATR(period)
        self.multiplier = multiplier
        self._upper: float | None = None
        self._lower: float | None = None
        self._direction = 0
        self._prev_close: float | None = None
        self.value: tuple[float, int] | None = None

    def update(self, candle: Bar) -> tuple[float, int] | None:
        atr = self._atr.update(candle)
        prev_close, self._prev_close = self._prev_close, candle.close
        if atr is None:
            return None
        mid = (candle.high + candle.low) / 2
        upper, lower = mid + self.multiplier * atr, mid - self.multiplier * atr
        if self._upper is None or self._lower is None or prev_close is None:
            self._direction = 1 if candle.close >= mid else -1
        else:
            # The bands only tighten, unless price closed beyond them.
            if upper > self._upper and prev_close <= self._upper:
                upper = self._upper
            if lower < self._lower and prev_close >= self._lower:
                lower = self._lower
            if self._direction > 0 and candle.close < lower:
                self._direction = -1
            elif self._direction < 0 and candle.close > upper:
                self._direction = 1
        self._upper, self._lower = upper, lower
        self.value = (lower if self._direction > 0 else upper, self._direction)
        return self.value


class Ichimoku:
    """Ichimoku Kinko Hyo (Goichi Hosoda). `value` is (tenkan, kijun, cloud_a, cloud_b,
    lagging):
    - tenkan, the conversion line: the midpoint of the latest 9 candles' range
    - kijun, the base line: the midpoint of the latest 26
    - cloud_a and cloud_b: the cloud (kumo) under the latest candle, which was drawn 26
      candles ago from (tenkan + kijun) / 2 and from the midpoint of 52 candles' range
    - lagging: the close 26 candles ago, which today's close (the lagging span) is judged
      against.
    Only past candles go into any of it."""

    def __init__(self, tenkan: int = 9, kijun: int = 26, senkou: int = 52, shift: int = 26):
        self._periods = (tenkan, kijun, senkou)
        self._candles: deque[Bar] = deque(maxlen=senkou)
        self._drawn: deque[tuple[float, float | None]] = deque(maxlen=shift + 1)
        self._closes: deque[float] = deque(maxlen=shift + 1)
        self.value: tuple[float, float, float, float, float] | None = None

    def _mid(self, n: int) -> float | None:
        if len(self._candles) < n:
            return None
        recent = list(self._candles)[-n:]
        return (max(c.high for c in recent) + min(c.low for c in recent)) / 2

    def update(self, candle: Bar) -> tuple[float, float, float, float, float] | None:
        self._candles.append(candle)
        self._closes.append(candle.close)
        tenkan, kijun, senkou = (self._mid(n) for n in self._periods)
        if tenkan is None or kijun is None:
            return None
        self._drawn.append(((tenkan + kijun) / 2, senkou))
        if len(self._drawn) < self._drawn.maxlen:
            return None
        cloud_a, cloud_b = self._drawn[0]  # drawn `shift` candles ago, under today's candle
        if cloud_b is None:
            return None
        self.value = (tenkan, kijun, cloud_a, cloud_b, self._closes[0])
        return self.value


class Aroon:
    """Aroon (Tushar Chande, 1995): how recently the latest `period` candles' highest high
    and lowest low happened, 0 to 100 each. `value` is (up, down): up near 100 means a
    fresh high, i.e. a strong uptrend."""

    def __init__(self, period: int = 25) -> None:
        self.period = period
        self._candles: deque[Bar] = deque(maxlen=period + 1)
        self.value: tuple[float, float] | None = None

    def update(self, candle: Bar) -> tuple[float, float] | None:
        self._candles.append(candle)
        if len(self._candles) < self._candles.maxlen:
            return None
        rows = list(self._candles)
        newest_high = max(range(len(rows)), key=lambda i: (rows[i].high, i))
        newest_low = max(range(len(rows)), key=lambda i: (-rows[i].low, i))
        self.value = (100 * newest_high / self.period, 100 * newest_low / self.period)
        return self.value


class Vortex:
    """Vortex indicator (Botes & Siepman, 2010). `value` is (plus, minus): VI+ above VI-
    means upward movement dominates."""

    def __init__(self, period: int = 14) -> None:
        self._rows: deque[tuple[float, float, float]] = deque(maxlen=period)
        self._prev: Bar | None = None
        self.value: tuple[float, float] | None = None

    def update(self, candle: Bar) -> tuple[float, float] | None:
        prev, self._prev = self._prev, candle
        if prev is None:
            return None
        true_range = max(
            candle.high - candle.low, abs(candle.high - prev.close), abs(candle.low - prev.close)
        )
        self._rows.append((abs(candle.high - prev.low), abs(candle.low - prev.high), true_range))
        if len(self._rows) < self._rows.maxlen:
            return None
        total = sum(r for _, _, r in self._rows)
        if total:
            self.value = (
                sum(p for p, _, _ in self._rows) / total,
                sum(m for _, m, _ in self._rows) / total,
            )
        return self.value


class HeikinAshi:
    """Heikin-Ashi ("average bar") candles: each averages the real candle with the previous
    Heikin-Ashi one, smoothing out noise so trends show as runs of one color. `update`
    returns each candle's Heikin-Ashi version."""

    def __init__(self) -> None:
        self.value: Bar | None = None

    def update(self, candle: Bar) -> Bar:
        prev = self.value
        close = (candle.open + candle.high + candle.low + candle.close) / 4
        open_ = (prev.open + prev.close) / 2 if prev else (candle.open + candle.close) / 2
        self.value = Bar(
            candle.symbol,
            candle.start,
            candle.end,
            open_,
            max(candle.high, open_, close),
            min(candle.low, open_, close),
            close,
            candle.volume,
        )
        return self.value


# --- volume ---


class OBV:
    """On-balance volume (Joe Granville, 1963): a running total that adds each up candle's
    volume and subtracts each down candle's. OBV rising means volume is behind the rise;
    its direction matters, not its level."""

    def __init__(self) -> None:
        self._prev_close: float | None = None
        self.value: float | None = None

    def update(self, candle: Bar) -> float | None:
        prev, self._prev_close = self._prev_close, candle.close
        if prev is None:
            self.value = 0.0
        elif candle.close > prev:
            self.value = (self.value or 0.0) + candle.volume
        elif candle.close < prev:
            self.value = (self.value or 0.0) - candle.volume
        return self.value


class ChaikinMoneyFlow:
    """Chaikin Money Flow (Marc Chaikin): over the latest `period` candles, the share of
    volume that closed near the highs (positive) or near the lows (negative), -1 to +1."""

    def __init__(self, period: int = 20) -> None:
        self._rows: deque[tuple[float, float]] = deque(maxlen=period)
        self.value: float | None = None

    def update(self, candle: Bar) -> float | None:
        span = candle.high - candle.low
        where = (candle.close - candle.low) - (candle.high - candle.close)
        closed_at = where / span if span else 0.0
        self._rows.append((closed_at * candle.volume, candle.volume))
        if len(self._rows) == self._rows.maxlen:
            volume = sum(v for _, v in self._rows)
            self.value = sum(f for f, _ in self._rows) / volume if volume else 0.0
        return self.value


class ForceIndex:
    """Force index (Alexander Elder): each candle's price change times its volume, smoothed
    by an EMA; 2 candles for timing entries, 13 for the trend."""

    def __init__(self, period: int = 2) -> None:
        self._ema = EMA(period)
        self._prev_close: float | None = None
        self.value: float | None = None

    def update(self, candle: Bar) -> float | None:
        prev, self._prev_close = self._prev_close, candle.close
        if prev is not None:
            self.value = self._ema.update((candle.close - prev) * candle.volume)
        return self.value


class ElderRay:
    """Elder-ray (Alexander Elder): bull power is the high's distance above a 13-candle
    EMA, bear power the low's. `value` is (ema, bull, bear)."""

    def __init__(self, period: int = 13) -> None:
        self._ema = EMA(period)
        self.value: tuple[float, float, float] | None = None

    def update(self, candle: Bar) -> tuple[float, float, float] | None:
        ema = self._ema.update(candle.close)
        if ema is not None:
            self.value = (ema, candle.high - ema, candle.low - ema)
        return self.value


class VolumeProfile:
    """The day's volume at each price, in `step`-dollar bins, spreading each candle's
    volume evenly over its range. `poc` is the price with the most volume (the point of
    control); `value_area` the range around it holding `share` (70%) of the volume, as
    Market Profile traders define it. Starts over each New York day."""

    def __init__(self, step: float = 0.1, share: float = 0.7) -> None:
        self.step, self.share = step, share
        self._bins: dict[int, float] = {}
        self._day: date | None = None

    def update(self, candle: Bar) -> None:
        day = candle.start.astimezone(ET).date()
        if day != self._day:
            self._day, self._bins = day, {}
        low, high = round(candle.low / self.step), round(candle.high / self.step)
        share = candle.volume / (high - low + 1)
        for b in range(low, high + 1):
            self._bins[b] = self._bins.get(b, 0.0) + share

    def _poc_bin(self) -> int | None:
        return max(self._bins, key=lambda b: (self._bins[b], -b)) if self._bins else None

    @property
    def poc(self) -> float | None:
        b = self._poc_bin()
        return None if b is None else b * self.step

    @property
    def value_area(self) -> tuple[float, float] | None:
        """(low, high): grown from the point of control, a bin at a time on the side with
        more volume, until it holds `share` of the day's volume."""
        poc = self._poc_bin()
        if poc is None:
            return None
        lowest, highest = min(self._bins), max(self._bins)
        target = self.share * sum(self._bins.values())
        low = high = poc
        volume = self._bins[poc]
        while volume < target and (low > lowest or high < highest):
            below = self._bins.get(low - 1, 0.0) if low > lowest else -1.0
            above = self._bins.get(high + 1, 0.0) if high < highest else -1.0
            if below > above:
                low -= 1
                volume += below
            else:
                high += 1
                volume += above
        return low * self.step, high * self.step


# --- regimes, market structure, and higher time frames ---


class Choppiness:
    """Choppiness Index (E.W. Dreiss): how much price wandered compared with how far it
    got over `period` candles, 0-100. Above ~61.8 the market is going sideways (chop);
    below ~38.2 it's trending. The sum of each candle's true range against the whole
    stretch's range, on a log scale."""

    def __init__(self, period: int = 14) -> None:
        self.period = period
        self._prev_close: float | None = None
        self._window: deque[tuple[float, float, float]] = deque(maxlen=period)  # tr, high, low
        self.value: float | None = None

    def update(self, candle: Bar) -> float | None:
        tr = candle.high - candle.low
        if self._prev_close is not None:
            tr = max(tr, abs(candle.high - self._prev_close), abs(candle.low - self._prev_close))
        self._prev_close = candle.close
        self._window.append((tr, candle.high, candle.low))
        if len(self._window) == self.period:
            span = max(h for _, h, _ in self._window) - min(lo for _, _, lo in self._window)
            total = sum(t for t, _, _ in self._window)
            if span > 0 and total > 0:
                self.value = 100 * math.log10(total / span) / math.log10(self.period)
        return self.value


class FisherTransform:
    """Fisher Transform (John Ehlers): price's place in its recent range, stretched so
    turning points stand out as sharp peaks. `value` is (fisher, trigger), the trigger
    being the value a candle before; crosses beyond about +-1.5 mark stretched turns."""

    def __init__(self, period: int = 9) -> None:
        self._mids: deque[float] = deque(maxlen=period)
        self._x = 0.0
        self._fisher = 0.0
        self.value: tuple[float, float] | None = None

    def update(self, candle: Bar) -> tuple[float, float] | None:
        mid = (candle.high + candle.low) / 2
        self._mids.append(mid)
        if len(self._mids) < self._mids.maxlen:
            return None
        low, high = min(self._mids), max(self._mids)
        position = (mid - low) / (high - low) - 0.5 if high > low else 0.0
        self._x = max(-0.999, min(0.999, 0.66 * position + 0.67 * self._x))
        prev, self._fisher = (
            self._fisher,
            0.5 * math.log((1 + self._x) / (1 - self._x)) + 0.5 * self._fisher,
        )
        self.value = (self._fisher, prev)
        return self.value


class TrendTracker:
    """A higher time frame's trend: 9- and 21-candle EMAs of `minutes`-long candles' closes.
    `seed` starts them from earlier days' closes (so it's ready from the open), and
    `update` takes the chart's own candles, counting each longer candle once it's over."""

    def __init__(self, minutes: int = 30, fast: int = 9, slow: int = 21) -> None:
        self.minutes, self._periods = minutes, (fast, slow)
        self.seed([])

    def seed(self, closes: list[float]) -> None:
        """Start over from these closes (oldest first), e.g. the last few days'."""
        self._builder = CandleBuilder(self.minutes)
        self._fast, self._slow = EMA(self._periods[0]), EMA(self._periods[1])
        for c in closes:
            self._fast.update(c)
            self._slow.update(c)

    def update(self, candle: Bar) -> None:
        done = self._builder.add(candle)
        if done is not None:
            self._fast.update(done.close)
            self._slow.update(done.close)

    @property
    def emas(self) -> tuple[float, float] | None:
        fast, slow = self._fast.value, self._slow.value
        return None if fast is None or slow is None else (fast, slow)

    def trend(self, price: float) -> int:
        """+1 up (the fast EMA above the slow, and `price` above the slow), -1 down, else 0."""
        emas = self.emas
        if emas is None:
            return 0
        fast, slow = emas
        if fast > slow and price >= slow:
            return 1
        if fast < slow and price <= slow:
            return -1
        return 0


class FairValueGaps:
    """Fair value gaps (a price-action idea from ICT): three candles where the first's high
    is below the third's low (a gap up the middle candle ran through, bullish) or the
    first's low above the third's high (bearish). Price often comes back into a gap; one
    it closes through is gone. Keeps today's open gaps as (direction, low, high, made at)."""

    def __init__(self, keep: int = 10, min_size: float = 0.0) -> None:
        self._candles: deque[Bar] = deque(maxlen=3)
        self.keep, self.min_size = keep, min_size
        self.gaps: list[tuple[int, float, float, datetime]] = []

    def update(self, candle: Bar) -> None:
        day = candle.start.astimezone(ET).date()
        if self._candles and self._candles[-1].start.astimezone(ET).date() != day:
            self._candles.clear()
            self.gaps = []
        # A candle closing through a gap fills it.
        self.gaps = [
            g for g in self.gaps if not (candle.close < g[1] if g[0] > 0 else candle.close > g[2])
        ]
        self._candles.append(candle)
        if len(self._candles) == 3:
            first, _, third = self._candles
            if third.low - first.high > self.min_size:
                self.gaps.append((1, first.high, third.low, candle.end))
            elif first.low - third.high > self.min_size:
                self.gaps.append((-1, third.high, first.low, candle.end))
            self.gaps = self.gaps[-self.keep :]


class SwingStructure:
    """Market structure: swing highs and lows, each confirmed once `n` candles on either
    side are lower (higher) than it, so only `n` candles after it happened (never sooner).
    `trend` is +1 for higher highs and higher lows, -1 for lower highs and lower lows."""

    def __init__(self, n: int = 3) -> None:
        self.n = n
        self._candles: deque[Bar] = deque(maxlen=2 * n + 1)
        self.highs: list[tuple[datetime, float]] = []  # confirmed swings, oldest first
        self.lows: list[tuple[datetime, float]] = []

    def update(self, candle: Bar) -> None:
        if (
            self._candles
            and self._candles[-1].start.astimezone(ET).date() != candle.start.astimezone(ET).date()
        ):
            self._candles.clear()
            self.highs, self.lows = [], []
        self._candles.append(candle)
        if len(self._candles) < self._candles.maxlen:
            return
        middle = self._candles[self.n]
        others = [c for i, c in enumerate(self._candles) if i != self.n]
        if all(middle.high > c.high for c in others):
            self.highs = [*self.highs[-9:], (middle.start, middle.high)]
        if all(middle.low < c.low for c in others):
            self.lows = [*self.lows[-9:], (middle.start, middle.low)]

    @property
    def last_high(self) -> float | None:
        return self.highs[-1][1] if self.highs else None

    @property
    def last_low(self) -> float | None:
        return self.lows[-1][1] if self.lows else None

    @property
    def trend(self) -> int:
        if len(self.highs) < 2 or len(self.lows) < 2:
            return 0
        (_, h1), (_, h2) = self.highs[-2:]
        (_, l1), (_, l2) = self.lows[-2:]
        if h2 > h1 and l2 > l1:
            return 1
        if h2 < h1 and l2 < l1:
            return -1
        return 0


# --- price levels ---


def floor_pivots(high: float, low: float, close: float) -> dict[str, float]:
    """Classic floor traders' pivot points from yesterday's high, low, and close: the pivot
    P, and three levels each of resistance (R1-R3) and support (S1-S3)."""
    p = (high + low + close) / 3
    return {
        "P": p,
        "R1": 2 * p - low,
        "S1": 2 * p - high,
        "R2": p + (high - low),
        "S2": p - (high - low),
        "R3": high + 2 * (p - low),
        "S3": low - 2 * (high - p),
    }


def camarilla(high: float, low: float, close: float) -> dict[str, float]:
    """Camarilla levels (Nick Scott, 1989): around yesterday's close, scaled by its range.
    Traders fade moves to H3 and L3, and trade breaks through H4 and L4."""
    r = (high - low) * 1.1
    return {"H4": close + r / 2, "H3": close + r / 4, "L3": close - r / 4, "L4": close - r / 2}


FIB_RATIOS = (0.236, 0.382, 0.5, 0.618, 0.786)


def fibonacci_levels(start: float, end: float) -> dict[float, float]:
    """Fibonacci retracements of a move from `start` to `end`: the price at each ratio of
    the way back toward `start`."""
    return {r: end - (end - start) * r for r in FIB_RATIOS}


# --- candlestick patterns: each takes the previous and the latest completed candle ---


def _body(c: Bar) -> float:
    return abs(c.close - c.open)


def bullish_engulfing(prev: Bar, cur: Bar) -> bool:
    """A down candle followed by an up candle whose body covers it."""
    return (
        prev.close < prev.open
        and cur.close > cur.open
        and cur.close >= prev.open
        and cur.open <= prev.close
        and _body(cur) > _body(prev)
    )


def bearish_engulfing(prev: Bar, cur: Bar) -> bool:
    """An up candle followed by a down candle whose body covers it."""
    return (
        prev.close > prev.open
        and cur.close < cur.open
        and cur.close <= prev.open
        and cur.open >= prev.close
        and _body(cur) > _body(prev)
    )


def hammer(cur: Bar) -> bool:
    """Long lower wick, small body near the top: sellers pushed down and got rejected."""
    rng = cur.high - cur.low
    if rng <= 0:
        return False
    lower_wick = min(cur.open, cur.close) - cur.low
    upper_wick = cur.high - max(cur.open, cur.close)
    return lower_wick >= 2 * _body(cur) and lower_wick >= 0.6 * rng and upper_wick <= 0.15 * rng


def shooting_star(cur: Bar) -> bool:
    """Long upper wick, small body near the bottom: buyers pushed up and got rejected."""
    rng = cur.high - cur.low
    if rng <= 0:
        return False
    upper_wick = cur.high - max(cur.open, cur.close)
    lower_wick = min(cur.open, cur.close) - cur.low
    return upper_wick >= 2 * _body(cur) and upper_wick >= 0.6 * rng and lower_wick <= 0.15 * rng


def bullish_confirmation(prev: Bar, cur: Bar) -> bool:
    """Signs a dip is over: a bullish engulfing candle, a hammer, or a close above prev's high."""
    return bullish_engulfing(prev, cur) or hammer(cur) or cur.close > prev.high


def bearish_confirmation(prev: Bar, cur: Bar) -> bool:
    """Signs a bounce is over: a bearish engulfing candle, a shooting star, or a close below
    prev's low."""
    return bearish_engulfing(prev, cur) or shooting_star(cur) or cur.close < prev.low


def _range(c: Bar) -> float:
    return c.high - c.low


def doji(cur: Bar, max_body: float = 0.1) -> bool:
    """Open and close nearly equal: indecision."""
    return _range(cur) > 0 and _body(cur) <= max_body * _range(cur)


def morning_star(first: Bar, star: Bar, cur: Bar) -> bool:
    """A strong down candle, a small-bodied pause, then an up candle closing past the middle
    of the first one's body: a three-candle bottom."""
    return (
        first.close < first.open
        and _body(first) >= 0.5 * _range(first) > 0
        and _body(star) <= 0.5 * _body(first)
        and max(star.open, star.close) <= first.close + 0.25 * _body(first)
        and cur.close > cur.open
        and cur.close > (first.open + first.close) / 2
    )


def evening_star(first: Bar, star: Bar, cur: Bar) -> bool:
    """The mirror image of a morning star: a three-candle top."""
    return (
        first.close > first.open
        and _body(first) >= 0.5 * _range(first) > 0
        and _body(star) <= 0.5 * _body(first)
        and min(star.open, star.close) >= first.close - 0.25 * _body(first)
        and cur.close < cur.open
        and cur.close < (first.open + first.close) / 2
    )


def three_white_soldiers(a: Bar, b: Bar, c: Bar) -> bool:
    """Three up candles in a row, each opening inside the previous body, closing higher,
    and closing near its high: steady buying."""
    candles = (a, b, c)
    return (
        all(x.close > x.open and x.high - x.close <= 0.3 * _range(x) for x in candles)
        and a.close < b.close < c.close
        and a.open <= b.open <= a.close
        and b.open <= c.open <= b.close
    )


def three_black_crows(a: Bar, b: Bar, c: Bar) -> bool:
    """Three down candles in a row, each opening inside the previous body, closing lower,
    and closing near its low: steady selling."""
    candles = (a, b, c)
    return (
        all(x.close < x.open and x.close - x.low <= 0.3 * _range(x) for x in candles)
        and a.close > b.close > c.close
        and a.close <= b.open <= a.open
        and b.close <= c.open <= b.open
    )


def bullish_harami(prev: Bar, cur: Bar) -> bool:
    """A big down candle, then a small up candle inside its body: selling is drying up."""
    return (
        prev.close < prev.open
        and cur.close > cur.open
        and cur.open >= prev.close
        and cur.close <= prev.open
        and _body(cur) <= 0.5 * _body(prev)
    )


def bearish_harami(prev: Bar, cur: Bar) -> bool:
    """A big up candle, then a small down candle inside its body: buying is drying up."""
    return (
        prev.close > prev.open
        and cur.close < cur.open
        and cur.open <= prev.close
        and cur.close >= prev.open
        and _body(cur) <= 0.5 * _body(prev)
    )


def piercing_line(prev: Bar, cur: Bar) -> bool:
    """A down candle, then an up candle from at or below its close to past the middle of
    its body (but not above its open)."""
    middle = (prev.open + prev.close) / 2
    return (
        prev.close < prev.open
        and cur.close > cur.open
        and cur.open <= prev.close
        and middle < cur.close < prev.open
    )


def dark_cloud_cover(prev: Bar, cur: Bar) -> bool:
    """An up candle, then a down candle from at or above its close to past the middle of
    its body (but not below its open)."""
    middle = (prev.open + prev.close) / 2
    return (
        prev.close > prev.open
        and cur.close < cur.open
        and cur.open >= prev.close
        and prev.open < cur.close < middle
    )


class ExhaustionCount:
    """Tom DeMark's 9-13 as DeMARK describes its TradingView indicator (docs/TRADINGVIEW.md,
    1b), one finished candle at a time: the 9 Setup (perfected or not, its TDST and risk level),
    the Sequential countdown (from setup bar 9; the 13th on its open or close, waiting for the
    "last vs. 8" qualifier), the Combo countdown (from setup bar 1), cancelling and recycling.
    `events` holds what the latest candle completed: ("setup", side, perfected, risk),
    ("sequential", side, risk), ("combo", side, risk); side +1 a buy (a call), -1 a sell."""

    SETUP, LOOK_BACK, COUNTDOWN, RECYCLE = 9, 4, 13, 22

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.candles: list[Bar] = []
        self.side = 0  # the setup counting: +1 a buy (closes below), -1 a sell, 0 none
        self.start = 0
        self.count = 0
        self.countdowns: dict[str, dict] = {}  # "sequential", "combo": each waiting countdown
        self.events: list[tuple] = []

    # --- the candles' true highs and lows ---

    def _true_high(self, i: int) -> float:
        c = self.candles
        return max(c[i].high, c[i - 1].close) if i else c[i].high

    def _true_low(self, i: int) -> float:
        c = self.candles
        return min(c[i].low, c[i - 1].close) if i else c[i].low

    def _risk(self, idx: list[int], side: int) -> float:
        """The lowest low's candle less its true range (a buy); mirror for a sell."""
        c = self.candles
        if side > 0:
            j = min(idx, key=lambda k: c[k].low)
            return c[j].low - (self._true_high(j) - self._true_low(j))
        j = max(idx, key=lambda k: c[k].high)
        return c[j].high + (self._true_high(j) - self._true_low(j))

    def _relation(self, i: int) -> int:
        if i < self.LOOK_BACK:
            return 0
        a, b = self.candles[i].close, self.candles[i - self.LOOK_BACK].close
        return -1 if a < b else 1 if a > b else 0  # "without equal"

    # --- each candle ---

    def update(self, candle: Bar) -> list[tuple]:
        self.events = []
        self.candles.append(candle)
        i = len(self.candles) - 1
        rel, before = self._relation(i), self._relation(i - 1)
        want = -rel  # a close below the close 4 before counts toward a buy setup (+1)
        if rel == 0:
            self.side, self.count = 0, 0
        elif self.side == want:
            self.count += 1  # it keeps counting past 9
        elif before == -rel:  # a price flip
            self.side, self.start, self.count = want, i, 1
        else:
            self.side, self.count = 0, 0
        self._cancel(i)
        if self.side and self.count == self.SETUP:
            self._setup_done(i)
        if self.side and self.count == self.RECYCLE:  # recycled ("R"): begun again from here
            tdst = self._tdst(self.side, list(range(self.start, self.start + self.SETUP)))
            for kind in [k for k, cd in self.countdowns.items() if cd["side"] == self.side]:
                self._begin(kind, self.side, tdst, i, from_index=i)
        for kind in ("sequential", "combo"):
            if kind in self.countdowns:
                self._count(kind, i)
        return self.events

    def _tdst(self, side: int, bars: list[int]) -> float:
        """A buy setup's highest true high; a sell's lowest true low."""
        if side > 0:
            return max(self._true_high(k) for k in bars)
        return min(self._true_low(k) for k in bars)

    def _setup_done(self, i: int) -> None:
        side, bars = self.side, list(range(self.start, i + 1))
        lows = [self.candles[k].low for k in bars]
        highs = [self.candles[k].high for k in bars]
        if side > 0:
            perfected = min(lows[7], lows[8]) < min(lows[5], lows[6])
        else:
            perfected = max(highs[7], highs[8]) > max(highs[5], highs[6])
        self.events.append(("setup", side, perfected, self._risk(bars, side)))
        for kind in [k for k, cd in self.countdowns.items() if cd["side"] == -side]:
            del self.countdowns[kind]  # an opposite 9 cancels an unfinished countdown
        tdst = self._tdst(side, bars)
        for kind in ("sequential", "combo"):
            if kind not in self.countdowns:  # one already waiting the same way goes on
                self._begin(kind, side, tdst, i, from_index=self.start)

    def _begin(self, kind: str, side: int, tdst: float, i: int, from_index: int) -> None:
        """A countdown: the Sequential from candle `i` (the setup's 9th), the Combo from
        `from_index` (its 1st), the candles between already closed and counted now."""
        first = i if kind == "sequential" else from_index
        self.countdowns[kind] = {"side": side, "tdst": tdst, "counted": [], "next": first}
        for k in range(first, i):  # the Combo's catch-up
            self._count(kind, k, catching_up=True)

    def _cancel(self, i: int) -> None:
        for kind, cd in list(self.countdowns.items()):
            above = cd["side"] > 0 and self._true_low(i) > cd["tdst"]  # past a buy's TDST
            below = cd["side"] < 0 and self._true_high(i) < cd["tdst"]
            if above or below:
                del self.countdowns[kind]

    def _count(self, kind: str, i: int, catching_up: bool = False) -> None:
        cd = self.countdowns.get(kind)
        if cd is None or i < cd["next"] or i < 2:
            return
        c, side = self.candles, cd["side"]
        bar, back2, prev = c[i], c[i - 2], c[i - 1]
        n = len(cd["counted"])
        if kind == "sequential":
            if n < self.COUNTDOWN - 1:
                ok = bar.close <= back2.low if side > 0 else bar.close >= back2.high
                if ok:
                    cd["counted"].append(i)
                return
            # the 13th: on its open or its close, and only past the 8th's close
            near = min(bar.open, bar.close) if side > 0 else max(bar.open, bar.close)
            ok = near <= back2.low if side > 0 else near >= back2.high
            eighth = c[cd["counted"][7]].close
            qualified = bar.low <= eighth if side > 0 else bar.high >= eighth
            if ok and qualified:
                self._done(kind, [*cd["counted"], i], side, catching_up)
            return
        last = c[cd["counted"][-1]].close if cd["counted"] else None
        if n < 10:
            if side > 0:
                ok = bar.close <= back2.low and bar.low < prev.low and bar.close < prev.close
            else:
                ok = bar.close >= back2.high and bar.high > prev.high and bar.close > prev.close
            ok = ok and (last is None or (bar.close < last if side > 0 else bar.close > last))
        else:
            ok = bar.close < last if side > 0 else bar.close > last
        if ok:
            cd["counted"].append(i)
            if len(cd["counted"]) == self.COUNTDOWN:
                self._done(kind, cd["counted"], side, catching_up)

    def _done(self, kind: str, counted: list[int], side: int, catching_up: bool) -> None:
        if not catching_up:  # a 13 found catching up was before this candle: past, not now
            self.events.append((kind, side, self._risk(counted, side)))
        del self.countdowns[kind]


class RollingCandleProfile:
    """Zeiierman's "Rolling Candle Profile with Buy/Sell Signals" (TradingView, open source,
    CC BY-NC-SA 4.0: (c) Zeiierman; this port is credited to him and kept non-commercial), at its
    default settings (EMA 21 anchor, "Price Pressure", the chart's own candles, width 0.01, wick
    rejection 0.85, dominance 0.25, 7 colored bands, signals 6 candles apart), followed line for
    line, one finished candle at a time (docs/TRADINGVIEW.md, 2). `signal` is +1 on a BUY, -1 on
    a SELL, 0 otherwise. `update(..., profile=False)` keeps the averages and history but skips
    the bands (for the far part of a morning's rebuild)."""

    BANDS, LOOK, ANCHOR, BASE = 12, 60, 21, 55
    WIDTH, WICK, DOMINANCE, MIN_BANDS, GAP = 0.01, 0.85, 0.25, 7, 6
    TICK = 0.01  # SPY's minimum tick
    AGE = 0.5 ** (1.0 / 3)

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.n = 0  # candles seen: the script's bar_index + 1
        self.anchor: float | None = None
        self.prev_anchor: float | None = None
        self.baseline: float | None = None
        self.atr = ATR(14)
        self.closes: list[float] = []
        self.hist: dict[str, list[float]] = {k: [] for k in (
            "buy", "sell", "low_rej", "high_rej", "buy_ctr", "sell_ctr", "low_ctr", "high_ctr",
            "base_w", "low", "high")}  # fmt: skip
        self.last_buy: int | None = None
        self.last_sell: int | None = None
        self.prev_buy_align = self.prev_sell_align = False
        self.signal = 0
        self.vis_bands = 0

    @staticmethod
    def _clamp(x: float, lo: float, hi: float) -> float:
        return max(lo, min(hi, x))

    def _ema(self, prev: float | None, x: float, length: int) -> float:
        a = 2.0 / (length + 1)
        return x if prev is None else a * x + (1 - a) * prev

    def update(self, c: Bar, profile: bool = True) -> int:
        clamp = self._clamp
        o, h, lo, cl = c.open, c.high, c.low, c.close
        close1 = self.closes[-1] if self.closes else None
        close2 = self.closes[-2] if len(self.closes) >= 2 else None
        r = max(h - lo, self.TICK)
        directional = clamp((cl - o) / r, -1.0, 1.0)
        travel = clamp((cl - (close1 if close1 is not None else o)) / r, -1.5, 1.5)
        close_loc = clamp((2.0 * cl - h - lo) / r, -1.0, 1.0)
        response = clamp(0.55 * travel + 0.25 * directional + 0.20 * close_loc, -1.5, 1.5)
        force = abs(response)
        prior = (close1 - close2) if close1 is not None and close2 is not None else 0.0
        cont = 1.45 if prior * response > 0 else 0.55 if prior * response < 0 else 1.0
        buy = max(response, 0.0) * (1.0 + force * 1.25) * cont * 2.0
        sell = max(-response, 0.0) * (1.0 + force * 1.25) * cont * 2.0
        low_w, high_w = max(0.0, min(o, cl) - lo) / r, max(0.0, h - max(o, cl)) / r
        low_rej = low_w * (0.35 + 1.20 * max(response, 0.0))
        high_rej = high_w * (0.35 + 1.20 * max(-response, 0.0))
        stall = (1.0 - clamp(force, 0.0, 1.0)) * 0.20
        hlc3 = (h + lo + cl) / 3.0
        buy_ctr = cl * 0.70 + h * 0.30 if buy > 0 else hlc3
        sell_ctr = cl * 0.70 + lo * 0.30 if sell > 0 else hlc3
        low_ctr = (lo + min(o, cl)) * 0.5 if low_rej > 0 else lo
        high_ctr = (h + max(o, cl)) * 0.5 if high_rej > 0 else h
        total_now = buy + sell + low_rej + high_rej + stall
        self.baseline = self._ema(self.baseline, total_now, self.BASE)
        scale = min(1.0, max(self.baseline, 1e-6) * 20.0 / total_now) if total_now > 0 else 1.0
        buy, sell, low_rej, high_rej = buy * scale, sell * scale, low_rej * scale, high_rej * scale
        self.prev_anchor = self.anchor
        self.anchor = self._ema(self.anchor, cl, self.ANCHOR)
        atr = self.atr.update(c)
        for key, value in (("buy", buy), ("sell", sell), ("low_rej", low_rej),
                           ("high_rej", high_rej), ("buy_ctr", buy_ctr), ("sell_ctr", sell_ctr),
                           ("low_ctr", low_ctr), ("high_ctr", high_ctr),
                           ("base_w", r * self.WIDTH), ("low", lo), ("high", h)):  # fmt: skip
            series = self.hist[key]
            series.append(value)
            if len(series) > self.LOOK:
                series.pop(0)
        self.closes.append(cl)
        if len(self.closes) > 3:
            self.closes.pop(0)
        index = self.n
        self.n += 1
        self.signal = 0
        anchor = self.anchor
        body_lo, body_hi = min(o, cl), max(o, cl)
        edge = body_lo if anchor < body_lo else body_hi if anchor > body_hi else None
        ready = (index >= max(self.ANCHOR + 2, self.LOOK + 2) and edge is not None
                 and atr is not None and abs(edge - anchor) > 2 * self.TICK)  # fmt: skip
        if not profile or not ready:
            self.prev_buy_align = self.prev_sell_align = False
            self.vis_bands = 0
            return 0
        prof_buy, prof_sell, vis, buy_bands, sell_bands = self._bands(anchor, edge, total_now)
        self.vis_bands = vis
        prof_total = prof_buy + prof_sell
        prof_bias = (prof_buy - prof_sell) / prof_total if prof_total > 0 else 0.0
        curr_buy, curr_sell = buy + self.WICK * low_rej, sell + self.WICK * high_rej
        curr_total = curr_buy + curr_sell
        curr_bias = (curr_buy - curr_sell) / curr_total if curr_total > 0 else 0.0
        has_profile = vis >= self.MIN_BANDS and prof_total > 0
        bias = prof_bias if has_profile else curr_bias
        rising = self.prev_anchor is not None and anchor > self.prev_anchor
        falling = self.prev_anchor is not None and anchor < self.prev_anchor
        d = self.DOMINANCE
        buy_press = bias >= d and (buy_bands > sell_bands if has_profile
                                   else prof_total <= 0 or prof_bias > -d)  # fmt: skip
        sell_press = bias <= -d and (sell_bands > buy_bands if has_profile
                                     else prof_total <= 0 or prof_bias < d)  # fmt: skip
        buy_align = has_profile and cl > anchor and rising and buy_press
        sell_align = has_profile and cl < anchor and falling and sell_press
        if buy_align and not self.prev_buy_align and (
                self.last_buy is None or index - self.last_buy >= self.GAP):  # fmt: skip
            self.last_buy, self.signal = index, 1
        if sell_align and not self.prev_sell_align and (
                self.last_sell is None or index - self.last_sell >= self.GAP):  # fmt: skip
            self.last_sell, self.signal = index, -1
        self.prev_buy_align, self.prev_sell_align = buy_align, sell_align
        return self.signal

    def _bands(self, anchor: float, edge: float, total_now: float) -> tuple:
        """The 12 bands' pressure from the last 60 candles: the colored ones' buying and selling,
        how many are colored, and how many lean each way."""
        import numpy as np

        distance = (edge - anchor) / self.BANDS
        h = {k: np.array(v[::-1]) for k, v in self.hist.items()}  # [0] is this candle
        age = self.AGE ** np.arange(len(h["buy"]))
        min_w, min_wick = abs(distance) * 1.15, abs(distance) * 1.00
        inv_w = 1.0 / np.maximum(np.maximum(h["base_w"], min_w), self.TICK)
        inv_wick = 1.0 / np.maximum(np.maximum(h["base_w"] * 0.6, min_wick), self.TICK)
        here = (anchor + distance * (np.arange(self.BANDS) + 0.5))[:, None]

        def kernel(center, inv):
            q = 1.0 - np.abs(here - center[None, :]) * inv[None, :]
            return np.where(q <= 0.0, 0.0, q * q * (3.0 - 2.0 * q))

        buy_field = ((h["buy"] * age) * kernel(h["buy_ctr"], inv_w)).sum(axis=1)
        buy_field += self.WICK * ((h["low_rej"] * age) * kernel(h["low_ctr"], inv_wick)).sum(axis=1)
        sell_field = ((h["sell"] * age) * kernel(h["sell_ctr"], inv_w)).sum(axis=1)
        sell_field += self.WICK * ((h["high_rej"] * age) * kernel(h["high_ctr"], inv_wick)).sum(
            axis=1
        )
        total = buy_field + sell_field
        imbalance = np.where(total > 0, np.clip((buy_field - sell_field) / np.where(
            total > 0, total, 1.0) * 3.0, -1.0, 1.0), 0.0)  # fmt: skip
        vol_base = max(1e-6, self.baseline if self.baseline is not None else total_now)
        activity = np.clip(total / (vol_base * 0.80), 0.0, 1.0)
        visible = (activity >= 0.08) & (np.abs(imbalance) >= 0.14)
        return (float(buy_field[visible].sum()), float(sell_field[visible].sum()),
                int(visible.sum()), int((visible & (imbalance > 0.03)).sum()),
                int((visible & (imbalance < -0.03)).sum()))  # fmt: skip


class ProfileLevel:
    """One of ProfileLevels' active levels: its price, score (0 to 100), side, and an id that
    stays with it while it lives (a stronger level merged in keeps the id, at its own price)."""

    __slots__ = ("id", "p", "sc", "supp", "raw", "node", "evid", "born")

    def __init__(self, id: int, p: float, sc: float, supp: bool, raw: float, node: float,
                 evid: float, born: datetime) -> None:  # fmt: skip
        self.id, self.p, self.sc, self.supp = id, p, sc, supp
        self.raw, self.node, self.evid, self.born = raw, node, evid, born

    def __repr__(self) -> str:
        side = "support" if self.supp else "resistance"
        return f"ProfileLevel({side} {self.p:.2f}, score {self.sc:.0f})"


class ProfileLevels:
    """Zeiierman's "Buyers & Sellers Profile + Dynamic S/R" (TradingView, open source,
    CC BY-NC-SA 4.0: (c) Zeiierman; this port is credited to him and kept non-commercial), its
    levels at its default settings, followed line for line, one finished candle at a time
    (docs/TRADINGVIEW.md, 3). A swing low or high (5 candles each side) confirmed 5 candles on
    is moved toward the strongest nearby row of the 600 candles' volume profile up to it, scored,
    and kept as a support or resistance until a close more than 0.1 ATR through it. After
    `update`: `levels` (active), `added` (stored or strengthened this candle) and `broken`
    (removed by a close through it this candle). It draws nothing and gives no signals."""

    LOOKBACK, ROWS, SWING = 600, 72, 5
    SEARCH_ATR, NODE_MIN, EVIDENCE_MIN, PULL_MAX = 1.20, 0.08, 0.22, 0.85
    SCORE_MIN, MAX_LEVELS, MERGE_ATR, BREAK_ATR = 30.0, 20, 0.16, 0.10
    VOL_LEN, PIV_VOL_X, ABS_BODY_MAX, ABS_VOL_X = 40, 2.2, 0.40, 1.5
    ABS_RAD = min(3, SWING)
    TICK = 0.01  # SPY's minimum tick
    KEEP = LOOKBACK + SWING + 10  # candles of history a pivot's evaluation reads

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.n = 0  # candles seen: the script's bar_index + 1
        self.atr = ATR(14)
        self._vol_sum = 0.0
        self._vols: deque[float] = deque(maxlen=self.VOL_LEN)
        self.hist: dict[str, deque] = {
            k: deque(maxlen=self.KEEP)
            for k in ("open", "high", "low", "close", "volume", "avg_vol", "atr", "time")
        }
        self.levels: list[ProfileLevel] = []
        self.added: list[ProfileLevel] = []
        self.broken: list[ProfileLevel] = []
        self._next_id = 0

    @staticmethod
    def _clip(x: float) -> float:
        return max(0.0, min(1.0, x))

    def _at(self, key: str, k: int):
        """The series' value k candles back ([0] is this candle), None before it existed."""
        series = self.hist[key]
        return series[-1 - k] if k < len(series) else None

    def update(self, c: Bar) -> list[ProfileLevel]:
        volume = max(c.volume or 0.0, 0.0)
        if len(self._vols) == self.VOL_LEN:
            self._vol_sum -= self._vols[0]
        self._vols.append(volume)
        self._vol_sum += volume
        avg_vol = self._vol_sum / self.VOL_LEN if len(self._vols) == self.VOL_LEN else None
        atr = self.atr.update(c)
        for key, value in (("open", c.open), ("high", c.high), ("low", c.low),
                           ("close", c.close), ("volume", volume), ("avg_vol", avg_vol),
                           ("atr", atr), ("time", c.start)):  # fmt: skip
            self.hist[key].append(value)
        index = self.n  # bar_index
        self.n += 1
        self.added, self.broken = [], []
        ready = index > self.VOL_LEN + self.SWING * 2 + 5
        if ready:
            low = self._pivot(supp=True)
            if low is not None:
                self._evaluate(low, True, index)
            high = self._pivot(supp=False)
            if high is not None:
                self._evaluate(high, False, index)
        buf = max((atr or 0.0) * self.BREAK_ATR, 0.0)
        for lv in list(reversed(self.levels)):
            if (c.close < lv.p - buf) if lv.supp else (c.close > lv.p + buf):
                self.levels.remove(lv)
                self.broken.append(lv)
        while len(self.levels) > self.MAX_LEVELS:
            weak = 0
            for i in range(1, len(self.levels)):
                if self.levels[i].sc < self.levels[weak].sc:
                    weak = i
            self.levels.pop(weak)
        return self.levels

    def _pivot(self, supp: bool) -> float | None:
        """ta.pivotlow / ta.pivothigh(5, 5): the swing 5 candles back, if it's at least the 5
        before it and beyond the 5 after."""
        s = self.SWING
        series = self.hist["low" if supp else "high"]
        if len(series) < 2 * s + 1:
            return None
        swing = series[-1 - s]
        before = [series[-1 - k] for k in range(s + 1, 2 * s + 1)]
        after = [series[-1 - k] for k in range(s)]
        if supp:
            ok = all(swing <= x for x in before) and all(swing < x for x in after)
        else:
            ok = all(swing >= x for x in before) and all(swing > x for x in after)
        return swing if ok else None

    def _profile(self, newest: int, oldest: int):
        """The script's `profile`: the volume of candles [newest .. oldest] spread over 72 rows
        by how much of each candle's range lies in each, with its buying share by where it
        closed in its range."""
        import numpy as np

        h = self.hist
        take = slice(len(h["high"]) - 1 - oldest, len(h["high"]) - newest)
        highs = np.array(list(h["high"])[take])
        lows = np.array(list(h["low"])[take])
        closes = np.array(list(h["close"])[take])
        vols = np.array(list(h["volume"])[take])
        rows = self.ROWS
        lo, hi = float(lows.min()), float(highs.max())
        span = max(hi - lo, self.TICK * rows)
        bot = lo - (span - (hi - lo)) * 0.5
        step = span / rows
        rng = highs - lows
        has = rng > 0
        safe = np.where(has, rng, 1.0)
        bf = np.where(has, np.clip((closes - lows) / safe, 0.0, 1.0), 0.5)
        r0 = np.clip(np.floor((lows - bot) / step), 0, rows - 1)
        r1 = np.clip(np.floor((highs - bot) / step), 0, rows - 1)
        j = np.arange(rows)[None, :]
        within = (j >= r0[:, None]) & (j <= r1[:, None])
        rl = bot + j * step
        ov = np.maximum(0.0, np.minimum(highs[:, None], rl + step) - np.maximum(lows[:, None], rl))
        frac = np.where(has[:, None], ov / safe[:, None], 1.0)
        frac = np.where(within & (frac > 0), frac, 0.0)
        av = vols[:, None] * frac
        return bot, step, av.sum(axis=0), (av * bf[:, None]).sum(axis=0)

    def _node(self, raw: float, supp: bool, atr_p: float, bot: float, step: float, tot, buy):
        """The script's `profile_node`: the row near the swing with the best evidence."""
        mx = max(float(tot.max()), 0.0000001)
        rad = max(atr_p * self.SEARCH_ATR, step * 2.0)
        best = (raw, -1.0, 0.0)  # price, evidence, strength
        rows = len(tot)
        for r in range(rows):
            p = bot + (r + 0.5) * step
            d = abs(p - raw)
            if d > rad:
                continue
            rv = float(tot[r])
            strength = rv / mx
            left = float(tot[r - 1]) if r > 0 else rv
            right = float(tot[r + 1]) if r < rows - 1 else rv
            n_avg = max((left + right) * 0.5, mx * 0.01)
            pk = self._clip((rv / n_avg - 0.85) / 0.65)
            share = self._clip(float(buy[r]) / rv) if rv > 0 else 0.5
            lean = share if supp else 1.0 - share
            e = 0.50 * strength + 0.20 * pk + 0.20 * lean + 0.10 * (1.0 - d / rad)
            if e > best[1]:
                best = (p, e, strength)
        return best[0], max(best[1], 0.0), best[2]

    def _features(self, supp: bool) -> tuple[float, float, float]:
        """The script's `pivot_features`: the swing candle's volume and wick, and the heaviest
        small-bodied candle around it ("absorption")."""
        s, at, clip = self.SWING, self._at, self._clip
        vol = at("volume", s)
        vb = at("avg_vol", s)
        vb = vol if vb is None else vb
        vr = vol / vb if vb > 0 else 1.0
        v_sc = clip((vr - 0.8) / (self.PIV_VOL_X - 0.8))
        o, h, lo, c = at("open", s), at("high", s), at("low", s), at("close", s)
        pr = max(h - lo, self.TICK)
        wick = (min(o, c) - lo) if supp else (h - max(o, c))
        w_sc = clip((wick / pr) / 0.50)
        abs_sc = 0.0
        for n in range(self.ABS_RAD * 2 + 1):
            k = s - self.ABS_RAD + n
            cr = max(at("high", k) - at("low", k), self.TICK)
            v = at("volume", k)
            base = at("avg_vol", k)
            base = v if base is None else base
            v_rat = v / base if base > 0 else 1.0
            b_rat = abs(at("close", k) - at("open", k)) / cr
            small = clip((self.ABS_BODY_MAX - b_rat) / self.ABS_BODY_MAX)
            heavy = clip((v_rat - 1.0) / (self.ABS_VOL_X - 1.0))
            abs_sc = max(abs_sc, math.sqrt(small * heavy))
        return v_sc, w_sc, abs_sc

    def _evaluate(self, raw: float, supp: bool, index: int) -> None:
        """The script's `pivot_eval` and `store_lvl`."""
        s = self.SWING
        bars = max(1, min(self.LOOKBACK, index - s + 1, len(self.hist["high"]) - s))
        bot, step, tot, buy = self._profile(s, s + bars - 1)
        atr_s = self._at("atr", s)
        atr_p = max(self.TICK if atr_s is None else atr_s, self.TICK)
        node, evid, strength = self._node(raw, supp, atr_p, bot, step, tot, buy)
        v_sc, w_sc, a_sc = self._features(supp)
        ok = strength >= self.NODE_MIN and evid >= self.EVIDENCE_MIN
        pull = self.PULL_MAX * self._clip(evid / 0.65) if ok else 0.0
        p = raw + (node - raw) * pull
        sc = 100.0 * (0.50 * evid + 0.20 * a_sc + 0.15 * v_sc + 0.15 * w_sc)
        if not (ok and sc >= self.SCORE_MIN):
            return
        tol = max(atr_p * self.MERGE_ATR, self.TICK)
        near, best = None, 1e20
        for lv in self.levels:
            if lv.supp == supp:
                d = abs(lv.p - p)
                if d <= tol and d < best:
                    near, best = lv, d
        born = self._at("time", s)
        if near is not None:
            if sc > near.sc:
                near.p, near.sc, near.raw, near.node, near.evid, near.born = (
                    p, sc, raw, node, evid, born)  # fmt: skip
                self.added.append(near)
            return
        lv = ProfileLevel(self._next_id, p, sc, supp, raw, node, evid, born)
        self._next_id += 1
        self.levels.append(lv)
        self.added.append(lv)


class _Campaign:
    """The Wyckoff script's `WS`: one campaign's state (None where Pine has na)."""

    def __init__(self) -> None:
        self.stop_side = self.outcome = self.phase = self.ev = 0
        self.start_bar = self.piv_len = self.birth_trend = None
        self.ctx_bull = self.ctx_bear = False
        self.climax_bar = self.climax_time = self.climax_price = None
        self.climax_eff = self.climax_spr = self.climax_atr = None
        self.climax_score = 0
        self.absorbed = False
        self.ps_time = self.ps_price = None
        self.ps_score = 0
        self.orig_high = self.orig_low = self.range_high = self.range_low = None
        self.ar_run_price = self.ar_run_bar = self.ar_run_time = None
        self.ar_ok = False
        self.ar_bar = self.ar_time = self.ar_price = None
        self.st_count = self.st_n = 0
        self.st_eff_sum = self.st_spr_sum = 0.0
        self.last_good_eff = self.last_good_spr = None
        self.st_bar = self.st_time = self.st_price = None
        self.st_score = 0
        self.edge1 = self.edge2 = self.edge3 = None
        self.opp_count = self.op_n = 0
        self.op_eff_sum = self.op_spr_sum = 0.0
        self.op_last_bar = self.op_last_price = None
        self.trav_count = self.last_zone = 0
        self.last_zone_bar = self.last_bad_bar = None
        self.b_start_bar = self.b_start_time = self.c_start_time = self.c_ready_bar = None
        self.d_start_bar = self.d_start_time = self.e_start_bar = self.e_start_time = None
        self.pend = False
        self.pend_edge = 0
        self.pend_start_bar = self.pend_ext_bar = self.pend_ext = self.pend_ext_time = None
        self.pend_eff = self.pend_spr = self.pend_cool_bar = None
        self.prov_edge = 0
        self.prov_bar = self.prov_price = self.prov_time = self.prov_eff = self.prov_spr = None
        self.prov_score = 0
        self.exc = self.exc_tested = False
        self.exc_bar = self.exc_price = self.exc_time = self.exc_eff = self.exc_spr = None
        self.exc_score = 0
        self.test_time = self.test_price = None
        self.test_score = 0
        self.str_bar = self.str_time = self.str_price = None
        self.str_score = 0
        self.lps_time = self.lps_price = self.lps_bar = None
        self.lps_score = 0
        self.entry_time = self.entry_price = None
        self.entry_kind = 0
        self.out_count = 0
        self.last_event_bar = self.last_event_time = self.last_event_price = None
        self.last_act_bar = None
        self.cf_prior = self.cf_climax = self.cf_ar = self.cf_st = self.cf_exc = False
        self.cf_test = self.cf_strength = self.cf_lps = self.cf_accept = False


def _ge(x: float | None, y: float | None) -> bool:
    """Pine's x >= y: false when either is na."""
    return x is not None and y is not None and x >= y


def _le(x: float | None, y: float | None) -> bool:
    return x is not None and y is not None and x <= y


def _gt(x: float | None, y: float | None) -> bool:
    return x is not None and y is not None and x > y


def _lt(x: float | None, y: float | None) -> bool:
    return x is not None and y is not None and x < y


def _nz(x: float | None, y: float = 0.0) -> float:
    return y if x is None else x


def _round(x: float) -> int:
    """Pine's math.round: half away from zero."""
    return int(math.floor(abs(x) + 0.5)) * (1 if x >= 0 else -1)


class Wyckoff:
    """theUltimator5's "Wyckoff" (TradingView, open source; credited, kept private and for the
    owner's use), its chart-timeframe engine (`f_engine`) at its defaults and "Standard" entry
    strictness, followed line for line, one finished candle at a time (docs/TRADINGVIEW.md, 4).
    It follows one Wyckoff campaign at a time: a selling (buying) climax, its automatic rally and
    secondary tests (phase A), the range they build (B), a Spring (UTAD) and its test or a
    terminal test (C), a sign of strength (weakness) and last point of support (supply) (D), and
    acceptance outside the range (E). After `update`: `events` (the bits it raised this candle, by
    name) and `entry`: (direction, kind, the qualifying event's swing price) on the candle its
    long or short entry qualified (once a campaign), else None."""

    TICK = 0.01  # SPY's minimum tick
    KEEP = 260  # candles of history the engine reads back
    # its hard-coded settings
    PIVOT_LEN, SWING_MIN, SWING_MAX, SWING_VOL_LEN = 4, 2, 10, 50
    TREND_LEN, TREND_MAX_BARS, TREND_PIVOT_FACTOR = 25, 200, 8.0
    TREND_STRONG, TREND_NEUTRAL, CONT_TREND_LEN, OPP_CYCLE_MIN = 35.0, 15.0, 200, 25
    EXTREME_LEN = 30
    A_MIN_BARS, A_AFTER_AR_MAX, B_IDLE_MAX, C_IDLE_MAX = 6, 45, 125, 50
    INVALID_ATR, INVALID_BARS = 0.50, 2
    B_DEPART_BARS, B_DEPART_FRAC, B_DEPART_ATR = 3, 0.35, 0.75
    A_DEPART_BARS, A_DEPART_FRAC, A_DEPART_ATR = 3, 0.30, 0.75
    D_FAIL_BARS, E_MAX_BARS = 3, 300
    VOL_LEN, ATR_LEN = 50, 14
    CLIMAX_VOL, CLIMAX_SPREAD, RELAXED = 1.8, 1.5, 0.80
    PRELIM_VOL, PRELIM_EXTREME, PRELIM_LOOK, PRELIM_RATIO, PRELIM_MIN = 1.25, 0.75, 10, 0.80, 4
    SC_CLOSE_MIN, BC_CLOSE_MAX, CLIMAX_MIN = 0.35, 0.65, 5
    ABS_MIN, ABS_MAX, ABS_EXTREME, ABS_REBOUND, ABS_VOL = 3, 8, 0.50, 0.35, 0.90
    MIN_AR_ATR, MAX_AR_BARS, AR_MAX_EXT = 2.0, 30, 15.0
    BOUNDARY_TOL, ST_VOL, ST_SPREAD, ST_MIN = 0.75, 0.90, 0.90, 4
    MIN_B_BARS, MIN_B_TESTS, MIN_B_OPP, MIN_B_TRAV = 30, 2, 1, 2
    B_ZONE, B_RANGE_MIN, B_RANGE_MAX, B_BAD_COOL, B_EDGE_CAP = 0.25, 1.5, 8.0, 2.0, 0.15
    TERM_AFTER_ST, TERM_VOL, TERM_SPREAD, TERM_OTHER = 3, 0.85, 0.85, 1.05
    EXC_RECOVERY, SPRING_MIN, SPRING_MAX, SPRING_CLOSE, UTAD_CLOSE = 3, 0.15, 2.5, 0.55, 0.45
    SPRING_EFFORT, EXC_MIN = 1.50, 3
    TEST_TOL, TEST_VOL, TEST_SPREAD, TEST_EXTREME, TEST_MIN = 1.25, 0.80, 0.80, 0.15, 2
    C_TO_D_MIN, D_MIN_BARS, D_VALIDATION, D_DOMINANCE = 3, 4, 60, 0.65
    BREAK_ATR, STRENGTH_VOL, STRENGTH_SPREAD, SOS_CLOSE, SOW_CLOSE, STRENGTH_MIN = (
        0.15, 1.15, 1.15, 0.65, 0.35, 3)  # fmt: skip
    MB_LEN, MB_ATR, MB_EFFORT = 5, 2.0, 1.10
    LPS_BOUNDARY, LPS_VOL, LPS_SPREAD, LPS_MIN = 1.50, 1.00, 1.00, 2
    CONFIRM_BARS, DIRECT_BARS, DIRECT_CONF, MIN_CONF_C, MIN_CONF_D = 3, 5, 75, 45, 55
    STRICTNESS = "Standard"  # its "Entry Strictness": "Conservative", "Standard", "Aggressive"
    ENTRY_CONF = {"Conservative": 75, "Standard": 60, "Aggressive": 55}
    ENTRY_TESTS = {"Conservative": 7, "Standard": 6, "Aggressive": 5}
    # its names
    ACCUM, DIST = 1, -1
    A, B, C, D, E = 1, 2, 3, 4, 5
    EV_SC, EV_BC, EV_AR, EV_ST, EV_SPRING, EV_UTAD, EV_TEST, EV_SOS, EV_SOW = range(1, 10)
    EV_LPS, EV_LPSY, EV_CTEST_ACC, EV_CTEST_DST, EV_MARKUP, EV_MARKDOWN = range(10, 16)
    GOOD, POOR, FAILED = 1, 2, 3
    ENTRY_TEST, ENTRY_STRENGTH, ENTRY_LPS = 1, 2, 3
    MARKUP, MARKDOWN = 1, -1

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.n = 0  # the script's bar_index + 1
        self.atr = ATR(self.ATR_LEN)
        self.cum_vol = 0.0
        self.hist: dict[str, deque] = {
            k: deque(maxlen=self.KEEP)
            for k in (
                "open",
                "high",
                "low",
                "close",
                "time",
                "eff",
                "atr_raw",
                "avg_eff_raw",
                "a",
                "ph",
                "pl",
                "long_sma",
                "live_len",
                "dn_effc",
                "up_effc",
            )  # fmt: skip
        }
        self.s = _Campaign()
        self.regime = 0
        self.regime_bar = None
        self.prelim_bar = self.prelim_time = self.prelim_price = None
        self.prelim_dir = self.prelim_score = 0
        self.last_pl_bar = self.last_ph_bar = None
        self.events: list[str] = []
        self.entry: tuple[int, int, float] | None = None
        self.tf_secs = 300.0

    # --- series helpers: [k] is k candles back, None before it existed ---

    def _at(self, key: str, k: int):
        series = self.hist[key]
        return series[-1 - k] if k < len(series) else None

    def _window(self, key: str, length: int, back: int = 0) -> list | None:
        """The `length` values ending `back` candles ago, or None without enough history."""
        series = self.hist[key]
        if len(series) < length + back:
            return None
        end = len(series) - back
        return [series[i] for i in range(end - length, end)]

    def _sma(self, key: str, length: int, back: int = 0) -> float | None:
        w = self._window(key, length, back)
        return None if w is None else sum(w) / length

    def _highest(self, key: str, length: int, back: int = 0) -> float | None:
        w = self._window(key, length, back)
        return None if w is None else max(w)

    def _lowest(self, key: str, length: int, back: int = 0) -> float | None:
        w = self._window(key, length, back)
        return None if w is None else min(w)

    def _pivot(self, key: str, length: int, high: bool) -> float | None:
        """ta.pivothigh / ta.pivotlow(length, length): the swing `length` candles back, if it's
        at least the candles before it and beyond the candles after."""
        series = self.hist[key]
        if len(series) < 2 * length + 1:
            return None
        swing = series[-1 - length]
        older = [series[-1 - k] for k in range(length + 1, 2 * length + 1)]
        newer = [series[-1 - k] for k in range(length)]
        if high:
            ok = all(swing >= x for x in older) and all(swing > x for x in newer)
        else:
            ok = all(swing <= x for x in older) and all(swing < x for x in newer)
        return swing if ok else None

    # --- the script's helpers ---

    def _prior_trend_score(self, n: int, e: int) -> float:
        n, e = max(n, 2), max(e, 0)
        c_end, c_start = self._at("close", e), self._at("close", e + n)
        if c_end is None or c_start is None:
            return 0.0
        unit_a = max(_nz(self._at("a", e), self.hist["a"][-1]), self.TICK)
        net = c_end - c_start
        disp = max(-3.0, min(3.0, net / (unit_a * math.sqrt(n)))) * 15.0
        path, hh, ll, lh, hl = 0.0, 0, 0, 0, 0
        last_ph = last_pl = None
        for k in range(n - 1, -1, -1):
            o = e + k
            here = _nz(self._at("close", o))
            path += abs(here - _nz(self._at("close", o + 1), here))
            vph, vpl = self._at("ph", o), self._at("pl", o)
            if vph is not None:
                if last_ph is not None:
                    hh += vph > last_ph
                    lh += vph < last_ph
                last_ph = vph
            if vpl is not None:
                if last_pl is not None:
                    hl += vpl > last_pl
                    ll += vpl < last_pl
                last_pl = vpl
        er = abs(net) / path if path > 0 else 0.0
        er_part = (1.0 if net >= 0 else -1.0) * er * 25.0
        swings = hh + ll + lh + hl
        swing_part = (hh + hl - lh - ll) / swings * 20.0 if swings > 0 else 0.0
        sma_end, sma_start = self._at("long_sma", e), self._at("long_sma", e + n)
        sma_part = 0.0
        if sma_end is not None and sma_start is not None:
            sma_part = 10.0 if sma_end > sma_start else -10.0 if sma_end < sma_start else 0.0
        return max(-100.0, min(100.0, disp + er_part + swing_part + sma_part))

    @staticmethod
    def _structure_confidence(*flags: bool) -> int:
        weights = (10, 15, 10, 15, 15, 15, 10, 10)
        return sum(w for w, f in zip(weights, flags, strict=True) if f)

    def _validation_score(self, trend: float, absorbed: bool, range_atr: float, st: int,
                          opp: int, trav: int, clean: bool, cause: float, terminal: bool,
                          strength: bool, lps: bool) -> int:  # fmt: skip
        v = 10 if abs(trend) >= self.TREND_STRONG else 5 if abs(trend) >= self.TREND_NEUTRAL else 0
        v += 15 if absorbed else 0
        if self.B_RANGE_MIN <= range_atr <= self.B_RANGE_MAX:
            v += 10
        elif self.B_RANGE_MIN * 0.75 <= range_atr <= self.B_RANGE_MAX * 1.5:
            v += 5
        v += 15 if st >= self.MIN_B_TESTS else 8 if st >= 1 else 0
        v += 15 if opp >= 1 and trav >= 2 else 8 if opp >= 1 or trav >= 1 else 0
        v += 10 if clean else 0
        v += 10 if cause >= 3.0 else 5 if cause >= 1.5 else 0
        v += 10 if terminal else 0
        v += 3 if strength else 0
        v += 2 if lps else 0
        return min(v, 100)

    def _cause_units(self, trav: int, b_age: int, p: int, range_atr: float) -> float:
        time_units = b_age / max(p * 6.0, 1.0)
        return time_units + trav * 0.5 + (0.5 if range_atr >= self.B_RANGE_MIN else 0.0)

    def _test_class(self, near: bool, holds: bool, close_ok: bool, e: float, sp: float,
                    c_e: float | None, c_s: float | None) -> int:  # fmt: skip
        if not near:
            return 0
        if not holds:
            return self.FAILED
        if close_ok and _le(e, None if c_e is None else c_e * self.ST_VOL) and _le(
                sp, None if c_s is None else c_s * self.ST_SPREAD):  # fmt: skip
            return self.GOOD
        return self.POOR

    def _a_min_bars(self, p: int) -> int:
        return max(self.A_MIN_BARS, max(p, 1) * 2)

    def _b_min_bars(self, p: int, range_atr: float) -> int:
        p = max(p, 1)
        raw = _round(max(float(p * 6), range_atr * p))
        return max(self.MIN_B_BARS, min(raw, self.MIN_B_BARS * 2))

    def _c_to_d_min_bars(self, p: int) -> int:
        return max(self.C_TO_D_MIN, max(p, 1) // 2)

    def _d_min_bars(self, p: int) -> int:
        return max(self.D_MIN_BARS, max(p, 1))

    def _recovery_limit(self, p: int) -> int:
        return max(self.EXC_RECOVERY, _round(max(p, 1) * 0.75))

    def _idle_limit(self, phase: int, has_ar: bool, p: int) -> int | None:
        p = max(p, 1)
        if phase == self.A:
            return max(self.A_AFTER_AR_MAX, p * 6) if has_ar else max(self.MAX_AR_BARS, p * 4)
        if phase == self.B:
            return max(self.B_IDLE_MAX, p * 20)
        if phase == self.C:
            return max(self.C_IDLE_MAX, p * 8)
        if phase == self.D:
            return max(self.C_IDLE_MAX * 2, p * 16)
        return None

    @staticmethod
    def _improving(n: int, eff_sum: float, spr_sum: float, last_e, last_s) -> bool:
        if n >= 2 and last_e is not None and last_s is not None:
            return last_e <= eff_sum / n and last_s <= spr_sum / n * 1.05
        return False

    @staticmethod
    def _robust_edge(e1, e2, e3, orig, is_low: bool):
        med = None
        if e1 is not None and e2 is not None and e3 is not None:
            med = e1 + e2 + e3 - max(e1, e2, e3) - min(e1, e2, e3)
        elif e1 is not None and e2 is not None:
            med = ((e1 + e2) / 2.0 + orig) / 2.0
        elif e1 is not None:
            med = (e1 + orig) / 2.0
        if med is None:
            return orig
        return max(orig, med) if is_low else min(orig, med)

    # --- campaign helpers ---

    def _set_event(self, ev: int) -> None:
        s = self.s
        s.ev, s.last_event_bar, s.last_event_time = ev, self._bar, self._time
        s.last_event_price, s.last_act_bar = self._close, self._bar

    def _range_atr(self, a_now: float) -> float:
        s = self.s
        if s.range_high is None or s.range_low is None:
            return 0.0
        return abs(s.range_high - s.range_low) / max(_nz(s.climax_atr, a_now), self.TICK)

    def _hard_level(self, side: int):
        s = self.s
        if side == self.ACCUM:
            if s.exc and s.outcome == self.ACCUM and s.exc_price is not None:
                return s.exc_price
            if s.orig_low is None:
                return s.range_low
            return min(s.orig_low, _nz(s.range_low, s.orig_low))
        if s.exc and s.outcome == self.DIST and s.exc_price is not None:
            return s.exc_price
        if s.orig_high is None:
            return s.range_high
        return max(s.orig_high, _nz(s.range_high, s.orig_high))

    def _seed(self, side: int, score: int, p_len: int, trend: float, bull: bool, bear: bool,
              a_now: float, eff_now: float, spr_now: float) -> None:  # fmt: skip
        s = self.s
        s.stop_side, s.phase, s.start_bar, s.piv_len, s.birth_trend = (
            side, self.A, self._bar, p_len, trend)  # fmt: skip
        s.ctx_bull, s.ctx_bear = bull, bear
        s.climax_bar, s.climax_time = self._bar, self._time
        s.climax_price = self._low if side == self.ACCUM else self._high
        s.climax_eff, s.climax_spr, s.climax_atr, s.climax_score = eff_now, spr_now, a_now, score
        if side == self.ACCUM:
            s.orig_low = s.range_low = self._low
        else:
            s.orig_high = s.range_high = self._high
        s.cf_prior = True
        self._set_event(self.EV_SC if side == self.ACCUM else self.EV_BC)

    def _freeze_ar(self) -> None:
        s = self.s
        s.ar_bar, s.ar_time, s.ar_price = s.ar_run_bar, s.ar_run_time, s.ar_run_price
        s.cf_ar = True
        if s.stop_side == self.ACCUM:
            s.orig_high = s.range_high = s.ar_run_price
        else:
            s.orig_low = s.range_low = s.ar_run_price

    def _register_st(self, price: float, t, pb: int, e: float, sp: float, score: int) -> None:
        s = self.s
        s.st_count += 1
        s.st_n += 1
        s.st_eff_sum += e
        s.st_spr_sum += sp
        s.last_good_eff, s.last_good_spr = e, sp
        s.st_bar, s.st_time, s.st_price, s.st_score = pb, t, price, score
        s.edge3, s.edge2, s.edge1 = s.edge2, s.edge1, price
        if s.stop_side == self.ACCUM:
            s.range_low = self._robust_edge(s.edge1, s.edge2, s.edge3, s.orig_low, True)
        else:
            s.range_high = self._robust_edge(s.edge1, s.edge2, s.edge3, s.orig_high, False)
        s.cf_st = True
        self._set_event(self.EV_ST)

    def _register_opp(self, price: float, pb: int, e: float, sp: float) -> None:
        s = self.s
        s.opp_count += 1
        s.op_n += 1
        s.op_eff_sum += e
        s.op_spr_sum += sp
        s.op_last_bar, s.op_last_price = pb, price
        s.last_act_bar = self._bar

    def _clear_terminal(self) -> None:
        s = self.s
        s.exc = s.exc_tested = False
        s.exc_bar = s.exc_price = s.exc_time = s.exc_eff = s.exc_spr = None
        s.exc_score = 0
        s.test_time = s.test_price = None
        s.test_score = 0
        s.cf_exc = s.cf_test = False
        s.c_ready_bar = s.c_start_time = None

    def _exc_from_pend(self, score: int) -> None:
        s = self.s
        s.exc, s.exc_tested = True, False
        s.exc_bar, s.exc_price, s.exc_time = s.pend_ext_bar, s.pend_ext, s.pend_ext_time
        s.exc_eff, s.exc_spr, s.exc_score = s.pend_eff, s.pend_spr, score
        s.cf_exc = True
        s.outcome = s.pend_edge
        s.c_start_time = s.pend_ext_time
        s.phase = self.C
        s.c_ready_bar = None
        s.pend = False
        s.prov_edge = 0
        self._set_event(self.EV_SPRING if s.outcome == self.ACCUM else self.EV_UTAD)

    def _adopt_prov(self) -> None:
        s = self.s
        s.exc, s.exc_tested = True, False
        s.exc_bar, s.exc_price, s.exc_time = s.prov_bar, s.prov_price, s.prov_time
        s.exc_eff, s.exc_spr, s.exc_score = s.prov_eff, s.prov_spr, s.prov_score
        s.cf_exc = True
        s.outcome = s.prov_edge
        s.c_start_time = s.prov_time
        s.prov_edge = 0

    def _enter_c_test(self, outcome: int, t, price: float, score: int) -> None:
        s = self.s
        s.phase, s.outcome, s.c_start_time, s.c_ready_bar = self.C, outcome, t, self._bar
        s.test_time, s.test_price, s.test_score = t, price, score
        s.cf_test = True
        s.pend = False
        self._set_event(self.EV_CTEST_ACC if outcome == self.ACCUM else self.EV_CTEST_DST)

    def _promote_d(self, outcome: int, score: int, price: float) -> None:
        s = self.s
        s.outcome, s.phase = outcome, self.D
        s.d_start_bar, s.d_start_time = self._bar, self._time
        s.str_bar, s.str_time, s.str_price, s.str_score = self._bar, self._time, price, score
        s.cf_strength = True
        s.pend = False
        s.out_count = 0
        self._set_event(self.EV_SOS if outcome == self.ACCUM else self.EV_SOW)

    def _demote_to_b(self) -> None:
        s = self.s
        self._clear_terminal()
        s.outcome, s.phase = 0, self.B
        s.str_bar = s.str_time = s.str_price = None
        s.str_score = 0
        s.lps_time = s.lps_price = s.lps_bar = None
        s.lps_score = 0
        s.d_start_bar = s.d_start_time = None
        s.cf_strength = s.cf_lps = False
        s.prov_edge = 0
        s.pend = False
        s.out_count = 0
        s.last_bad_bar = s.last_act_bar = self._bar

    def _confidence(self) -> int:
        s = self.s
        c_done = s.cf_test or (s.cf_exc and s.cf_strength)
        return self._structure_confidence(s.cf_prior, s.cf_climax, s.cf_ar, s.cf_st, c_done,
                                          s.cf_strength, s.cf_lps, s.cf_accept)  # fmt: skip

    def _validation(self, p: int, trend_now: float, a_now: float) -> int:
        s = self.s
        if s.stop_side == 0:
            return 0
        r_atr = self._range_atr(a_now)
        b_age = max(self._bar - s.b_start_bar, 0) if s.b_start_bar is not None else 0
        bad_age = -1 if s.last_bad_bar is None else self._bar - s.last_bad_bar
        clean = bad_age < 0 or bad_age >= _round(p * self.B_BAD_COOL)
        cause = self._cause_units(s.trav_count, b_age, p, r_atr)
        terminal = (s.cf_test and (not s.exc or s.exc_tested)) or (s.cf_exc and s.cf_strength)
        return self._validation_score(_nz(s.birth_trend, trend_now), s.absorbed, r_atr,
                                      s.st_count, s.opp_count, s.trav_count, clean, cause,
                                      terminal, s.cf_strength, s.cf_lps)  # fmt: skip

    def _mature(self, p: int, a_now: float) -> bool:
        s = self.s
        r_atr = self._range_atr(a_now)
        b_age = self._bar - s.b_start_bar if s.b_start_bar is not None else 0
        b_min = self._b_min_bars(p, r_atr)
        bad_age = -1 if s.last_bad_bar is None else self._bar - s.last_bad_bar
        clean = bad_age < 0 or bad_age >= _round(p * self.B_BAD_COOL)
        opp = s.opp_count >= self.MIN_B_OPP
        trav = s.trav_count >= self.MIN_B_TRAV
        ch = self._improving(s.st_n, s.st_eff_sum, s.st_spr_sum, s.last_good_eff, s.last_good_spr)
        support = opp + trav + clean + ch
        sane = self.B_RANGE_MIN * 0.75 <= r_atr <= self.B_RANGE_MAX * 2.0
        return (s.phase == self.B and b_age >= b_min and s.st_count >= self.MIN_B_TESTS
                and sane and support >= 2)  # fmt: skip

    def _readiness(self, min_conf: int, val_floor: int, a_now: float) -> int:
        s = self.s
        bull = s.outcome == self.ACCUM
        if s.range_high is None or s.range_low is None:
            dist = 99.0
        elif bull:
            dist = (self._close - s.range_high) / max(a_now, self.TICK)
        else:
            dist = (s.range_low - self._close) / max(a_now, self.TICK)
        age = 999.0
        if s.last_event_time is not None:
            age = (self._time - s.last_event_time).total_seconds() / max(self.tf_secs, 1.0)
        terminal = (s.exc and s.exc_tested) or (not s.exc and s.cf_test)
        r = (s.outcome != 0) + (s.phase >= self.C) + terminal + s.cf_strength + s.cf_lps
        r += self._confidence() >= min_conf
        r += self._validation(_nz(s.piv_len, self.PIVOT_LEN), s.birth_trend, a_now) >= val_floor
        r += dist <= 2.0
        r += age <= 50.0
        return int(r)

    # --- the engine, one finished candle at a time ---

    def update(self, c: Bar) -> tuple[int, int, float] | None:
        H, at, T = self.hist, self._at, self.TICK
        ACCUM, DIST = self.ACCUM, self.DIST
        bi = self.n  # bar_index
        self.n += 1
        self._bar, self._time = bi, c.start
        self._open, self._high, self._low, self._close = c.open, c.high, c.low, c.close
        if c.end is not None and c.start is not None:
            self.tf_secs = (c.end - c.start).total_seconds() or self.tf_secs
        o, h, lo, cl = c.open, c.high, c.low, c.close
        self.events, self.entry = [], None
        sig: set[str] = set()

        # Bar measurements
        raw_vol = c.volume or 0.0
        self.cum_vol += raw_vol
        spr = max(h - lo, T)
        eff = spr if self.cum_vol <= 0.0 else raw_vol
        for key, value in (("open", o), ("high", h), ("low", lo), ("close", cl),
                           ("time", c.start), ("eff", eff)):  # fmt: skip
            H[key].append(value)
        avg_eff_prev_raw = at("avg_eff_raw", 0)  # the candle before's, before this one is added
        avg_eff_raw = self._sma("eff", self.VOL_LEN)
        H["avg_eff_raw"].append(avg_eff_raw)
        avg_eff = _nz(avg_eff_raw, eff)
        avg_eff_prev = _nz(avg_eff_prev_raw, avg_eff)
        atr_prev_raw = self.atr.value
        atr_raw = self.atr.update(c)
        H["atr_raw"].append(atr_raw)
        a = _nz(atr_raw, spr)
        a_prev = _nz(atr_prev_raw, a)
        H["a"].append(a)
        unit = max(a, T)
        c_pos = (cl - lo) / spr
        rel_e = eff / max(avg_eff, 1e-10)
        spr_atr = spr / unit
        recent_eff = self._sma("eff", self.ABS_MIN)
        recent_low = self._lowest("low", self.ABS_MIN)
        recent_high = self._highest("high", self.ABS_MIN)
        prior_lo = self._lowest("low", self.EXTREME_LEN, back=1)
        prior_hi = self._highest("high", self.EXTREME_LEN, back=1)
        eff_hi_prior = self._highest("eff", self.EXTREME_LEN, back=1)
        new_low = prior_lo is not None and lo <= prior_lo
        new_high = prior_hi is not None and h >= prior_hi
        a_base = self._sma("a", self.SWING_VOL_LEN)
        a_ratio = a / a_base if _nz(a_base) > 0.0 else 1.0
        live_len = max(self.SWING_MIN, min(self.SWING_MAX, _round(self.PIVOT_LEN * a_ratio)))
        H["live_len"].append(live_len)
        pre_len = _nz(at("live_len", 3), live_len)

        s = self.s
        p_len = _nz(s.piv_len, live_len) if s.phase != 0 else live_len
        ph = self._pivot("high", p_len, high=True)
        pl = self._pivot("low", p_len, high=False)
        H["ph"].append(ph)
        H["pl"].append(pl)
        piv_bar = bi - p_len
        p_a = max(_nz(at("atr_raw", p_len), a), T)
        p_eff = _nz(at("eff", p_len), eff)
        p_spr = max(_nz(at("high", p_len), h) - _nz(at("low", p_len), lo), T)
        p_cpos = (_nz(at("close", p_len), cl) - _nz(at("low", p_len), lo)) / p_spr
        p_avg_eff = _nz(at("avg_eff_raw", p_len), avg_eff)
        p_time = at("time", p_len) or c.start

        long_sma = self._sma("close", self.CONT_TREND_LEN)
        H["long_sma"].append(long_sma)
        trend_bars = _round(live_len * self.TREND_PIVOT_FACTOR)
        trend_bars = max(self.TREND_LEN, min(self.TREND_MAX_BARS, trend_bars))
        trend_end = max(2, min(8, _round(live_len * 0.75)))
        trend = self._prior_trend_score(trend_bars, trend_end)
        down_trend, up_trend = trend <= -self.TREND_NEUTRAL, trend >= self.TREND_NEUTRAL
        strong_trend = abs(trend) >= self.TREND_STRONG
        close_1, sma_1, sma_20 = at("close", 1), at("long_sma", 1), at("long_sma", 20)
        long_bull = _nz(close_1) > _nz(sma_1) and _nz(sma_1) > _nz(sma_20)
        long_bear = sma_20 is not None and _nz(close_1) < _nz(sma_1) and _nz(sma_1) < _nz(sma_20)

        effort2 = max(rel_e, 0.01) * max(spr_atr, 0.01)
        dn_effc = max(_nz(close_1, cl) - cl, 0.0) / unit / effort2
        up_effc = max(cl - _nz(close_1, cl), 0.0) / unit / effort2
        H["dn_effc"].append(dn_effc)
        H["up_effc"].append(up_effc)
        dn_base = self._sma("dn_effc", self.PRELIM_LOOK, back=1)
        up_base = self._sma("up_effc", self.PRELIM_LOOK, back=1)
        dn_absorb = dn_base is not None and dn_effc <= dn_base * self.PRELIM_RATIO
        up_absorb = up_base is not None and up_effc <= up_base * self.PRELIM_RATIO
        near_recent_low = prior_lo is not None and lo <= prior_lo + a * self.PRELIM_EXTREME
        near_recent_high = prior_hi is not None and h >= prior_hi - a * self.PRELIM_EXTREME

        hi_c_inv = self._highest("close", self.INVALID_BARS)
        lo_c_inv = self._lowest("close", self.INVALID_BARS)
        hi_c_dep = self._highest("close", self.B_DEPART_BARS)
        lo_c_dep = self._lowest("close", self.B_DEPART_BARS)
        hi_c_a = self._highest("close", self.A_DEPART_BARS)
        lo_c_a = self._lowest("close", self.A_DEPART_BARS)
        hi_c_conf = self._highest("close", self.CONFIRM_BARS)
        lo_c_conf = self._lowest("close", self.CONFIRM_BARS)
        hi_c_dir = self._highest("close", self.DIRECT_BARS)
        lo_c_dir = self._lowest("close", self.DIRECT_BARS)
        hi_c_fail = self._highest("close", self.D_FAIL_BARS)
        lo_c_fail = self._lowest("close", self.D_FAIL_BARS)
        mb_low = self._lowest("low", self.MB_LEN)
        mb_high = self._highest("high", self.MB_LEN)
        eff5 = self._window("eff", self.MB_LEN)
        mb_ratio = None if eff5 is None else sum(eff5) / max(avg_eff * self.MB_LEN, 1e-10)
        mb_sos = (mb_low is not None and (cl - mb_low) / unit >= self.MB_ATR
                  and _ge(mb_ratio, self.MB_EFFORT) and c_pos >= 0.50)  # fmt: skip
        mb_sow = (mb_high is not None and (mb_high - cl) / unit >= self.MB_ATR
                  and _ge(mb_ratio, self.MB_EFFORT) and c_pos <= 0.50)  # fmt: skip
        close_3 = _nz(at("close", 3), cl)
        res3_up, res3_dn = max(cl - close_3, 0.0) / unit, max(close_3 - cl, 0.0) / unit
        heavy, wide = rel_e >= self.STRENGTH_VOL, spr_atr >= self.STRENGTH_SPREAD
        sos_score = heavy + wide + (c_pos >= self.SOS_CLOSE) + (cl > o and cl - o >= a * 0.50)
        sow_score = heavy + wide + (c_pos <= self.SOW_CLOSE) + (cl < o and o - cl >= a * 0.50)
        close1, close2 = _nz(close_1, cl), _nz(at("close", 2), cl)
        ctx_bars = max(self.TREND_MAX_BARS, self.CONT_TREND_LEN) * 2

        # (the script's `if _commit`: every candle here is finished)
        p0 = _nz(s.piv_len, live_len)
        rk0 = s.range_high is not None and s.range_low is not None
        r_h0, r_l0 = s.range_high, s.range_low
        r_ht0 = max(r_h0 - r_l0, T) if rk0 else None
        r_mid0 = (r_h0 + r_l0) / 2.0 if rk0 else None
        probe_open = s.pend and bi - s.pend_start_bar <= self._recovery_limit(p0)
        struct_age = bi - s.start_bar if s.start_bar is not None else 0
        age_ok_bull = self.regime != self.MARKDOWN or struct_age >= self.OPP_CYCLE_MIN
        age_ok_bear = self.regime != self.MARKUP or struct_age >= self.OPP_CYCLE_MIN
        hard_bull0, hard_bear0 = self._hard_level(ACCUM), self._hard_level(DIST)
        reset = False

        # Retire structures that no longer fit
        if s.phase == self.A:
            climax_age = bi - s.climax_bar
            inv_acc = s.stop_side == ACCUM and _lt(hi_c_inv, s.climax_price - a * self.INVALID_ATR)
            inv_dst = s.stop_side == DIST and _gt(lo_c_inv, s.climax_price + a * self.INVALID_ATR)
            absorb_exp = not s.absorbed and climax_age > self.ABS_MAX
            no_ar = not s.ar_ok and climax_age > self.MAX_AR_BARS
            over_ext = (
                s.ar_ok
                and s.ar_run_price is not None
                and abs(s.ar_run_price - s.climax_price) / max(_nz(s.climax_atr, a), T)
                > self.AR_MAX_EXT
            )
            depart = False
            if climax_age > self.MAX_AR_BARS and rk0:
                buf = max(r_ht0 * self.A_DEPART_FRAC, a * self.A_DEPART_ATR)
                depart = (s.stop_side == ACCUM and _gt(lo_c_a, r_h0 + buf)) or (
                    s.stop_side == DIST and _lt(hi_c_a, r_l0 - buf))  # fmt: skip
            reset = inv_acc or inv_dst or absorb_exp or no_ar or over_ext or depart
        if s.phase == self.C and not probe_open and not reset:
            reset = (s.outcome == ACCUM and hard_bull0 is not None
                     and _lt(hi_c_inv, hard_bull0 - a * self.INVALID_ATR)) or (
                s.outcome == DIST and hard_bear0 is not None
                and _gt(lo_c_inv, hard_bear0 + a * self.INVALID_ATR))  # fmt: skip
        if s.phase == self.D and rk0 and not reset:
            if s.outcome == ACCUM:
                if hard_bull0 is not None and _lt(hi_c_inv, hard_bull0 - a * self.INVALID_ATR):
                    reset = True
                elif _lt(hi_c_fail, r_mid0):
                    self._demote_to_b()
            elif s.outcome == DIST:
                if hard_bear0 is not None and _gt(lo_c_inv, hard_bear0 + a * self.INVALID_ATR):
                    reset = True
                elif _gt(lo_c_fail, r_mid0):
                    self._demote_to_b()
        if s.phase == self.E and rk0 and not reset:
            failed = _lt(hi_c_fail, r_mid0) if s.outcome == ACCUM else _gt(lo_c_fail, r_mid0)
            old = s.e_start_bar is not None and bi - s.e_start_bar > self.E_MAX_BARS
            reset = failed or old
        idle = self._idle_limit(s.phase, s.ar_ok, p0)
        if (not reset and not probe_open and idle is not None and s.last_act_bar is not None
                and bi - s.last_act_bar > idle):  # fmt: skip
            reset = True
        if reset:
            s = self.s = _Campaign()

        # Track preliminary support/supply and seed new climaxes
        if s.phase in (0, self.E):
            vol_ps, wide_ps = rel_e >= self.PRELIM_VOL, spr_atr >= 0.80
            ps_sc = down_trend + near_recent_low + vol_ps + wide_ps + (c_pos >= 0.45) + dn_absorb
            psy_sc = up_trend + near_recent_high + vol_ps + wide_ps + (c_pos <= 0.55) + up_absorb
            stale = self.prelim_bar is None or bi - self.prelim_bar > self.EXTREME_LEN
            again = self.prelim_dir != ACCUM or stale or ps_sc >= self.prelim_score
            again_y = self.prelim_dir != DIST or stale or psy_sc >= self.prelim_score
            if down_trend and near_recent_low and vol_ps and ps_sc >= self.PRELIM_MIN and again:
                self.prelim_bar, self.prelim_time, self.prelim_price = bi, c.start, lo
                self.prelim_dir, self.prelim_score = ACCUM, ps_sc
            elif up_trend and near_recent_high and vol_ps and psy_sc >= self.PRELIM_MIN and again_y:
                self.prelim_bar, self.prelim_time, self.prelim_price = bi, c.start, h
                self.prelim_dir, self.prelim_score = DIST, psy_sc

        relax = self.RELAXED if strong_trend else 1.0
        vol_hit = eff >= avg_eff_prev * self.CLIMAX_VOL * relax
        spr_hit = spr >= a_prev * self.CLIMAX_SPREAD * relax
        exceptional = _ge(eff, eff_hi_prior) or spr >= a_prev * self.CLIMAX_SPREAD * 1.5
        sc_sc = (
            down_trend + new_low + vol_hit + spr_hit + (c_pos >= self.SC_CLOSE_MIN) + exceptional
        )
        bc_sc = up_trend + new_high + vol_hit + spr_hit + (c_pos <= self.BC_CLOSE_MAX) + exceptional
        seed_open = s.phase in (0, self.E)
        can_sc = seed_open or (
            s.phase == self.A and s.stop_side == ACCUM and _lt(lo, s.climax_price)
        )
        can_bc = seed_open or (s.phase == self.A and s.stop_side == DIST and _gt(h, s.climax_price))
        is_sc = (can_sc and down_trend and new_low and vol_hit and spr_hit
                 and sc_sc >= self.CLIMAX_MIN)  # fmt: skip
        is_bc = (can_bc and up_trend and new_high and vol_hit and spr_hit
                 and bc_sc >= self.CLIMAX_MIN)  # fmt: skip
        if is_sc != is_bc:
            side = ACCUM if is_sc else DIST
            recent = self.regime_bar is not None and bi - self.regime_bar <= ctx_bars
            markup, markdown = (
                recent and self.regime == self.MARKUP,
                recent and self.regime == self.MARKDOWN,
            )
            s = self.s = _Campaign()
            self._seed(side, sc_sc if is_sc else bc_sc, pre_len, trend, markup or long_bull,
                       markdown or long_bear, a, eff, spr)  # fmt: skip
            if (self.prelim_dir == side and self.prelim_bar is not None and self.prelim_bar < bi
                    and bi - self.prelim_bar <= self.EXTREME_LEN):  # fmt: skip
                s.ps_time, s.ps_price, s.ps_score = (
                    self.prelim_time, self.prelim_price, self.prelim_score)  # fmt: skip

        # Confirm stopping action and build the AR
        if s.phase == self.A and not s.absorbed and s.climax_bar is not None:
            abs_age = bi - s.climax_bar
            if self.ABS_MIN <= abs_age <= self.ABS_MAX:
                effort_ok = _ge(recent_eff, avg_eff * self.ABS_VOL)
                acc_abs = (
                    s.stop_side == ACCUM
                    and _ge(recent_low, s.climax_price - s.climax_atr * self.ABS_EXTREME)
                    and cl >= s.climax_price + s.climax_atr * self.ABS_REBOUND
                )
                dst_abs = (
                    s.stop_side == DIST
                    and _le(recent_high, s.climax_price + s.climax_atr * self.ABS_EXTREME)
                    and cl <= s.climax_price - s.climax_atr * self.ABS_REBOUND
                )
                if effort_ok and (acc_abs or dst_abs):
                    s.absorbed = s.cf_climax = True
                    s.last_act_bar = bi
                    sig.add("SC" if s.stop_side == ACCUM else "BC")
                    if s.ps_time is not None:
                        sig.add("PS")
        if (s.phase == self.A and s.ar_bar is None and s.climax_bar is not None
                and s.climax_bar < bi <= s.climax_bar + self.MAX_AR_BARS):  # fmt: skip
            if s.stop_side == ACCUM:
                if s.ar_run_price is None or h > s.ar_run_price:
                    s.ar_run_price, s.ar_run_bar, s.ar_run_time = h, bi, c.start
                s.ar_ok = s.ar_ok or s.ar_run_price - s.climax_price >= a * self.MIN_AR_ATR
            else:
                if s.ar_run_price is None or lo < s.ar_run_price:
                    s.ar_run_price, s.ar_run_bar, s.ar_run_time = lo, bi, c.start
                s.ar_ok = s.ar_ok or s.climax_price - s.ar_run_price >= a * self.MIN_AR_ATR
        if s.phase == self.A and s.ar_ok and s.absorbed and s.ar_bar is None:
            if s.stop_side == ACCUM:
                s.range_high = s.orig_high = s.ar_run_price
            else:
                s.range_low = s.orig_low = s.ar_run_price

        p1 = _nz(s.piv_len, live_len)
        rk1 = s.range_high is not None and s.range_low is not None
        r_h1, r_l1 = s.range_high, s.range_low
        orig_ht1 = max(_nz(s.orig_high, r_h1) - _nz(s.orig_low, r_l1), T) if rk1 else None
        mature1 = self._mature(p1, a)
        new_pl = pl is not None and (self.last_pl_bar is None or piv_bar > self.last_pl_bar)
        new_ph = ph is not None and (self.last_ph_bar is None or piv_bar > self.last_ph_bar)
        if new_pl:
            self.last_pl_bar = piv_bar
        if new_ph:
            self.last_ph_bar = piv_bar
        pl_used = ph_used = False

        # Terminal tests: from a mature Phase B straight into Phase C
        for low_side in (True, False):
            if not ((new_pl if low_side else new_ph) and s.phase == self.B and mature1 and rk1):
                continue
            ref_st = s.stop_side == (ACCUM if low_side else DIST)
            ref_n = s.st_n if ref_st else s.op_n
            ref_bar = s.st_bar if ref_st else s.op_last_bar
            ref_price = s.st_price if ref_st else s.op_last_price
            if ref_n <= 0 or ref_bar is None:
                continue
            ref_eff = (s.st_eff_sum if ref_st else s.op_eff_sum) / ref_n
            ref_spr = (s.st_spr_sum if ref_st else s.op_spr_sum) / ref_n
            later = piv_bar >= ref_bar + self.TERM_AFTER_ST
            tol, extreme = p_a * self.TEST_TOL, p_a * self.TEST_EXTREME
            if low_side:
                near = pl <= r_l1 + tol
                holds = pl >= min(_nz(s.orig_low, r_l1), r_l1) - extreme
                beyond = ref_price is None or pl >= ref_price - extreme
                closes = p_cpos >= 0.50
            else:
                near = ph >= r_h1 - tol
                holds = ph <= max(_nz(s.orig_high, r_h1), r_h1) + extreme
                beyond = ref_price is None or ph <= ref_price + extreme
                closes = p_cpos <= 0.50
            q_v, q_s = p_eff <= ref_eff * self.TERM_VOL, p_spr <= ref_spr * self.TERM_SPREAD
            n_v, n_s = p_eff <= ref_eff * self.TERM_OTHER, p_spr <= ref_spr * self.TERM_OTHER
            score = q_v + q_s + closes
            if (later and near and holds and beyond and ((q_v and n_s) or (q_s and n_v))
                    and score >= self.TEST_MIN):  # fmt: skip
                if low_side:
                    self._enter_c_test(ACCUM, p_time, pl, score)
                    pl_used = True
                else:
                    self._enter_c_test(DIST, p_time, ph, score)
                    ph_used = True
                sig.add("CTEST")

        # Phase A to B: the secondary test freezes the AR
        for low_side in (True, False):
            side = ACCUM if low_side else DIST
            fresh = (new_pl and not pl_used) if low_side else (new_ph and not ph_used)
            if not (fresh and s.phase == self.A and s.stop_side == side and s.absorbed and s.ar_ok
                    and s.ar_run_bar is not None and piv_bar > s.ar_run_bar):  # fmt: skip
                continue
            tol = p_a * self.BOUNDARY_TOL
            if low_side:
                zone = s.orig_low + (s.ar_run_price - s.orig_low) * self.B_ZONE
                near = abs(pl - s.orig_low) <= tol or pl <= zone
                holds = pl >= s.orig_low - tol
                closes = p_cpos >= 0.45
            else:
                zone = s.orig_high - (s.orig_high - s.ar_run_price) * self.B_ZONE
                near = abs(ph - s.orig_high) <= tol or ph >= zone
                holds = ph <= s.orig_high + tol
                closes = p_cpos <= 0.55
            kind = self._test_class(near, holds, closes, p_eff, p_spr, s.climax_eff, s.climax_spr)
            score = (near + (p_eff <= s.climax_eff * self.ST_VOL)
                     + (p_spr <= s.climax_spr * self.ST_SPREAD) + holds + closes + 1)  # fmt: skip
            aged = piv_bar - s.start_bar >= self._a_min_bars(p1)
            spaced = piv_bar - s.ar_run_bar >= max(2, p1)
            if near:
                s.last_act_bar = bi
            if kind == self.GOOD and score >= self.ST_MIN and aged and spaced:
                self._freeze_ar()
                self._register_st(pl if low_side else ph, p_time, piv_bar, p_eff, p_spr, score)
                s.phase, s.b_start_bar, s.b_start_time = self.B, piv_bar, p_time
                sig.update(("AR", "ST"))
                if low_side:
                    pl_used = True
                else:
                    ph_used = True

        # Phase B: tests of the climax's edge, and of the other
        rk1 = s.range_high is not None and s.range_low is not None
        for low_side in (True, False):
            fresh = (new_pl and not pl_used) if low_side else (new_ph and not ph_used)
            if not (fresh and s.phase == self.B and rk1 and _gt(piv_bar, s.b_start_bar)):
                continue
            p = pl if low_side else ph
            tol = p_a * self.BOUNDARY_TOL
            height = max(s.range_high - s.range_low, T)
            if s.stop_side == (ACCUM if low_side else DIST):
                if low_side:
                    near = (abs(p - s.range_low) <= tol or _le(abs(p - _nz(s.orig_low, math.inf)),
                            tol) or p <= s.range_low + height * self.B_ZONE)  # fmt: skip
                    holds = _ge(p, None if s.orig_low is None else s.orig_low - tol)
                    closes = p_cpos >= 0.45
                else:
                    near = (abs(p - s.range_high) <= tol or _le(abs(p - _nz(s.orig_high, math.inf)),
                            tol) or p >= s.range_high - height * self.B_ZONE)  # fmt: skip
                    holds = _le(p, None if s.orig_high is None else s.orig_high + tol)
                    closes = p_cpos <= 0.55
                kind = self._test_class(near, holds, closes, p_eff, p_spr, s.climax_eff,
                                        s.climax_spr)  # fmt: skip
                quiet = _le(p_eff, s.climax_eff * self.ST_VOL)
                narrow = _le(p_spr, s.climax_spr * self.ST_SPREAD)
                score = near + quiet + narrow + holds + closes + 1
                edge = ACCUM if low_side else DIST
                is_prov = (s.prov_edge == edge and s.prov_bar is not None
                           and abs(piv_bar - s.prov_bar) <= p1)  # fmt: skip
                if near:
                    s.last_act_bar = bi
                if kind == self.FAILED and not is_prov:
                    s.last_bad_bar = piv_bar
                elif kind == self.GOOD and score >= self.ST_MIN:
                    self._register_st(p, p_time, piv_bar, p_eff, p_spr, score)
                    sig.add("ST")
            else:
                cap = None if orig_ht1 is None else orig_ht1 * self.B_EDGE_CAP
                if low_side:
                    floor = None if cap is None else _nz(s.orig_low, s.range_low) - cap
                    if p < s.range_low and _ge(p, floor):
                        s.range_low = p
                    ht = max(s.range_high - s.range_low, T)
                    near = p <= s.range_low + tol or p <= s.range_low + ht * self.B_ZONE
                    inside = _ge(p, floor)
                else:
                    ceiling = None if cap is None else _nz(s.orig_high, s.range_high) + cap
                    if p > s.range_high and _le(p, ceiling):
                        s.range_high = p
                    ht = max(s.range_high - s.range_low, T)
                    near = p >= s.range_high - tol or p >= s.range_high - ht * self.B_ZONE
                    inside = _le(p, ceiling)
                ctrl = _le(p_eff, s.climax_eff * 1.20) and _le(p_spr, s.climax_spr * 1.20)
                if near and inside and ctrl and (s.op_last_bar is None or piv_bar > s.op_last_bar):
                    self._register_opp(p, piv_bar, p_eff, p_spr)

        # Build and score the trading range
        if s.phase == self.B and s.range_high is not None and s.range_low is not None:
            ht = max(s.range_high - s.range_low, T)
            lo_zone = new_pl and pl <= s.range_low + ht * self.B_ZONE
            hi_zone = new_ph and ph >= s.range_high - ht * self.B_ZONE
            zone = (-1 if lo_zone else 1) if lo_zone != hi_zone else 0
            if zone != 0 and (s.last_zone_bar is None or piv_bar > s.last_zone_bar):
                if s.last_zone != 0 and zone != s.last_zone:
                    s.trav_count += 1
                    s.last_act_bar = bi
                s.last_zone, s.last_zone_bar = zone, piv_bar

        # The test after a Spring (UTAD)
        for low_side in (True, False):
            side = ACCUM if low_side else DIST
            fresh = new_pl if low_side else new_ph
            edge = s.range_low if low_side else s.range_high
            if not (fresh and s.phase == self.C and s.outcome == side and s.exc
                    and not s.exc_tested and piv_bar > s.exc_bar and edge is not None):  # fmt: skip
                continue
            p = pl if low_side else ph
            if low_side:
                near = p <= edge + p_a * self.TEST_TOL
                keep = p >= s.exc_price - p_a * self.TEST_EXTREME
                closes = p_cpos >= 0.50
            else:
                near = p >= edge - p_a * self.TEST_TOL
                keep = p <= s.exc_price + p_a * self.TEST_EXTREME
                closes = p_cpos <= 0.50
            score = (_le(p_eff, None if s.exc_eff is None else s.exc_eff * self.TEST_VOL)
                     + _le(p_spr, None if s.exc_spr is None else s.exc_spr * self.TEST_SPREAD)
                     + closes)  # fmt: skip
            if near and keep and score >= self.TEST_MIN:
                s.exc_tested = True
                s.c_ready_bar = bi
                s.test_time, s.test_price, s.test_score = p_time, p, score
                s.cf_test = True
                self._set_event(self.EV_TEST)
                sig.add("TEST")

        # The last point of support (supply)
        for low_side in (True, False):
            side = ACCUM if low_side else DIST
            fresh = new_pl if low_side else new_ph
            edge = s.range_high if low_side else s.range_low
            if not (fresh and s.phase == self.D and s.outcome == side and s.str_bar is not None
                    and piv_bar > s.str_bar and edge is not None):  # fmt: skip
                continue
            p = pl if low_side else ph
            hard = self._hard_level(side)
            quiet = (p_eff <= p_avg_eff * self.LPS_VOL) + (p_spr <= p_a * self.LPS_SPREAD)
            if low_side:
                on_side = hard is not None and p > hard - p_a * self.TEST_EXTREME
                at_edge = p >= edge - p_a * self.LPS_BOUNDARY
                score = quiet + (p_cpos >= 0.45)
            else:
                on_side = hard is not None and p < hard + p_a * self.TEST_EXTREME
                at_edge = p <= edge + p_a * self.LPS_BOUNDARY
                score = quiet + (p_cpos <= 0.55)
            if on_side and at_edge and score >= self.LPS_MIN:
                s.lps_time, s.lps_price, s.lps_bar, s.lps_score = p_time, p, bi, score
                s.cf_lps = True
                self._set_event(self.EV_LPS if low_side else self.EV_LPSY)
                sig.add("LPS" if low_side else "LPSY")

        p2 = _nz(s.piv_len, live_len)
        rk2 = s.range_high is not None and s.range_low is not None
        r_h2, r_l2 = s.range_high, s.range_low
        rec_limit2 = self._recovery_limit(p2)
        mature2 = self._mature(p2, a)
        b_age2 = bi - s.b_start_bar if s.b_start_bar is not None else 0

        # Spring, UTAD and terminal tests
        probe_b = s.phase == self.B and s.st_count >= 1 and b_age2 >= max(3, p2 * 2)
        probe_c_lo = s.phase == self.C and s.outcome == ACCUM and not s.exc
        probe_c_hi = s.phase == self.C and s.outcome == DIST and not s.exc
        if rk2 and not s.pend and (s.pend_cool_bar is None or bi > s.pend_cool_bar):
            pen_lo, pen_hi = r_l2 - lo, h - r_h2
            lo_min, lo_max = a * self.SPRING_MIN, a * self.SPRING_MAX
            ok_lo = (probe_b or probe_c_lo) and lo_min <= pen_lo <= lo_max
            ok_hi = (probe_b or probe_c_hi) and lo_min <= pen_hi <= lo_max
            if ok_lo != ok_hi:
                s.pend, s.pend_edge = True, ACCUM if ok_lo else DIST
                s.pend_start_bar = s.pend_ext_bar = bi
                s.pend_ext, s.pend_ext_time = (lo if ok_lo else h), c.start
                s.pend_eff, s.pend_spr = eff, spr
        if s.pend and rk2 and s.phase in (self.B, self.C):
            if s.pend_edge == ACCUM and lo < s.pend_ext:
                s.pend_ext, s.pend_ext_bar, s.pend_ext_time = lo, bi, c.start
                s.pend_eff, s.pend_spr = max(_nz(s.pend_eff), eff), max(_nz(s.pend_spr), spr)
            elif s.pend_edge == DIST and h > s.pend_ext:
                s.pend_ext, s.pend_ext_bar, s.pend_ext_time = h, bi, c.start
                s.pend_eff, s.pend_spr = max(_nz(s.pend_eff), eff), max(_nz(s.pend_spr), spr)
            rec_age = bi - s.pend_start_bar
            if s.pend_edge == ACCUM:
                recovered, depth = cl > r_l2, r_l2 - s.pend_ext
                rec_sc = ((c_pos >= self.SPRING_CLOSE) + (eff <= avg_eff * self.SPRING_EFFORT)
                          + (cl > o) + (spr >= a * 0.50))  # fmt: skip
            else:
                recovered, depth = cl < r_h2, s.pend_ext - r_h2
                rec_sc = ((c_pos <= self.UTAD_CLOSE) + (eff <= avg_eff * self.SPRING_EFFORT)
                          + (cl < o) + (spr >= a * 0.50))  # fmt: skip
            depth_ok = a * self.SPRING_MIN <= depth <= a * self.SPRING_MAX
            if recovered and depth_ok and rec_age <= rec_limit2 and rec_sc >= self.EXC_MIN:
                edge = s.pend_edge
                if s.phase == self.B and not mature2:
                    s.prov_edge, s.prov_bar, s.prov_price = edge, s.pend_ext_bar, s.pend_ext
                    s.prov_time, s.prov_eff, s.prov_spr = s.pend_ext_time, s.pend_eff, s.pend_spr
                    s.prov_score, s.last_act_bar, s.pend = rec_sc, bi, False
                else:
                    if s.phase == self.C:
                        self._clear_terminal()
                    self._exc_from_pend(rec_sc)
                    sig.add("SPRING" if edge == ACCUM else "UTAD")
            elif rec_age > rec_limit2 or (not depth_ok and depth > a * self.SPRING_MAX):
                if s.phase == self.B:
                    s.last_bad_bar = bi
                s.pend = False
                s.pend_cool_bar = bi + p2

        if s.phase == self.C and s.exc and not s.exc_tested and rk2:
            if s.outcome == ACCUM and lo < s.exc_price and lo >= r_l2 - a * self.SPRING_MAX:
                s.exc_price, s.exc_bar, s.exc_time = lo, bi, c.start
                s.exc_eff, s.exc_spr = max(_nz(s.exc_eff), eff), max(_nz(s.exc_spr), spr)
            elif s.outcome == DIST and h > s.exc_price and h <= r_h2 + a * self.SPRING_MAX:
                s.exc_price, s.exc_bar, s.exc_time = h, bi, c.start
                s.exc_eff, s.exc_spr = max(_nz(s.exc_eff), eff), max(_nz(s.exc_spr), spr)

        # Look for SOS or SOW and promote to Phase D
        if s.phase == self.C and rk2 and not s.pend:
            formal = not s.exc or s.exc_tested
            anchor = s.c_ready_bar if s.c_ready_bar is not None else s.exc_bar
            aged = anchor is not None and bi - anchor >= self._c_to_d_min_bars(p2)
            val = self._validation(p2, trend, a)
            val_d = val if formal else min(100, val + 13)
            conf = self._confidence()
            conf_d = conf if formal else min(100, conf + 30)
            ht = max(r_h2 - r_l2, T)
            if aged and val_d >= self.D_VALIDATION and conf_d >= self.MIN_CONF_C:
                need = self.STRENGTH_MIN if formal else max(2, self.STRENGTH_MIN - 1)
                if s.outcome == ACCUM and age_ok_bull:
                    dom = r_l2 + ht * self.D_DOMINANCE
                    dom_ok = cl > r_h2 + a * self.BREAK_ATR or (
                        cl >= dom and close1 >= dom and (formal or close2 >= dom))  # fmt: skip
                    strong = sos_score >= need or mb_sos or (not formal and res3_up >= 1.0)
                    if dom_ok and strong:
                        self._promote_d(ACCUM, sos_score, h)
                        sig.add("SOS")
                elif s.outcome == DIST and age_ok_bear:
                    dom = r_h2 - ht * self.D_DOMINANCE
                    dom_ok = cl < r_l2 - a * self.BREAK_ATR or (
                        cl <= dom and close1 <= dom and (formal or close2 <= dom))  # fmt: skip
                    weak = sow_score >= need or mb_sow or (not formal and res3_dn >= 1.0)
                    if dom_ok and weak:
                        self._promote_d(DIST, sow_score, lo)
                        sig.add("SOW")

        # Leaving Phase B: adopt a provisional Spring (UTAD), or reset on an unconfirmed departure
        reset_late = False
        if s.phase == self.B and rk2 and not s.pend:
            ht = max(r_h2 - r_l2, T)
            buf = max(ht * self.B_DEPART_FRAC, a * self.B_DEPART_ATR)
            brk = a * self.BREAK_ATR
            up_acc = cl > r_h2 + brk and close1 > r_h2 + brk
            dn_acc = cl < r_l2 - brk and close1 < r_l2 - brk
            up_sus, dn_sus = _gt(lo_c_dep, r_h2 + buf), _lt(hi_c_dep, r_l2 - buf)
            up_go = (up_acc and (sos_score >= self.STRENGTH_MIN or mb_sos)) or up_sus
            dn_go = (dn_acc and (sow_score >= self.STRENGTH_MIN or mb_sow)) or dn_sus
            prov_limit = self._idle_limit(self.C, True, p2)
            if up_go and not dn_go:
                prov = (s.prov_edge == ACCUM and s.prov_bar is not None
                        and bi - s.prov_bar <= prov_limit)  # fmt: skip
                if age_ok_bull and prov and mature2:
                    self._adopt_prov()
                    self._promote_d(ACCUM, sos_score, h)
                    sig.update(("SPRING", "SOS"))
                elif up_sus and not prov:
                    reset_late = True
            elif dn_go and not up_go:
                prov = (s.prov_edge == DIST and s.prov_bar is not None
                        and bi - s.prov_bar <= prov_limit)  # fmt: skip
                if age_ok_bear and prov and mature2:
                    self._adopt_prov()
                    self._promote_d(DIST, sow_score, lo)
                    sig.update(("UTAD", "SOW"))
                elif dn_sus and not prov:
                    reset_late = True
        if reset_late:
            s = self.s = _Campaign()

        after_lps = s.phase == self.D and s.outcome == ACCUM and s.ev == self.EV_LPS
        if after_lps and s.range_high is not None and (
                cl > s.range_high + a * self.BREAK_ATR and rel_e >= self.STRENGTH_VOL
                and c_pos >= self.SOS_CLOSE):  # fmt: skip
            s.str_bar, s.str_time, s.str_price, s.str_score = bi, c.start, h, sos_score
            self._set_event(self.EV_SOS)
            sig.add("SOS")
        after_lpsy = s.phase == self.D and s.outcome == DIST and s.ev == self.EV_LPSY
        if after_lpsy and s.range_low is not None and (
                cl < s.range_low - a * self.BREAK_ATR and rel_e >= self.STRENGTH_VOL
                and c_pos <= self.SOW_CLOSE):  # fmt: skip
            s.str_bar, s.str_time, s.str_price, s.str_score = bi, c.start, lo, sow_score
            self._set_event(self.EV_SOW)
            sig.add("SOW")

        # Confirm acceptance into Phase E
        if s.phase == self.D and s.range_high is not None and s.range_low is not None:
            conf = self._confidence()
            d_age = bi - s.d_start_bar if s.d_start_bar is not None else 0
            d_min = self._d_min_bars(_nz(s.piv_len, live_len))
            lps_held = (s.cf_lps and s.lps_bar is not None
                        and bi - s.lps_bar >= self.CONFIRM_BARS)  # fmt: skip
            direct_age = d_age >= max(d_min, self.DIRECT_BARS)
            if s.outcome == ACCUM:
                s.out_count = s.out_count + 1 if cl > s.range_high else 0
                opp_ok = self.regime != self.MARKDOWN or s.cf_lps
                std = (lps_held and d_age >= d_min and _gt(lo_c_conf, s.range_high)
                       and conf >= self.MIN_CONF_D)  # fmt: skip
                direct = (not s.cf_lps and direct_age and _gt(lo_c_dir, s.range_high)
                          and conf >= self.DIRECT_CONF)  # fmt: skip
                if (std or direct) and opp_ok:
                    s.cf_accept, s.phase, s.e_start_bar, s.e_start_time = True, self.E, bi, c.start
                    self.regime, self.regime_bar = self.MARKUP, bi
                    self._set_event(self.EV_MARKUP)
                    sig.add("E")
            elif s.outcome == DIST:
                s.out_count = s.out_count + 1 if cl < s.range_low else 0
                opp_ok = self.regime != self.MARKUP or s.cf_lps
                std = (lps_held and d_age >= d_min and _lt(hi_c_conf, s.range_low)
                       and conf >= self.MIN_CONF_D)  # fmt: skip
                direct = (not s.cf_lps and direct_age and _lt(hi_c_dir, s.range_low)
                          and conf >= self.DIRECT_CONF)  # fmt: skip
                if (std or direct) and opp_ok:
                    s.cf_accept, s.phase, s.e_start_bar, s.e_start_time = True, self.E, bi, c.start
                    self.regime, self.regime_bar = self.MARKDOWN, bi
                    self._set_event(self.EV_MARKDOWN)
                    sig.add("E")

        # The entry: once a campaign, at its strictness
        if s.entry_time is None and s.outcome != 0:
            strict = self.STRICTNESS
            min_conf, min_tests = self.ENTRY_CONF[strict], self.ENTRY_TESTS[strict]
            val_floor = (self.D_VALIDATION if strict == "Conservative"
                         else max(45, self.D_VALIDATION - 10))  # fmt: skip
            val = self._validation(_nz(s.piv_len, live_len), trend, a)
            ready = self._readiness(min_conf, val_floor, a)
            quality = self._confidence() >= min_conf and val >= val_floor and ready >= min_tests
            test_bit = bool(sig & {"TEST", "CTEST"})
            strength_bit = bool(sig & {"SOS", "SOW"})
            lps_bit = bool(sig & {"LPS", "LPSY"})
            on_test = (
                quality
                and test_bit
                and (
                    strict == "Aggressive"
                    or (strict == "Standard" and s.test_score >= self.TEST_MIN)
                )
            )
            on_strength = (strict == "Aggressive" and strength_bit and quality
                           and s.test_time is None)  # fmt: skip
            on_lps = strict in ("Standard", "Conservative") and lps_bit and quality
            if on_test or on_strength or on_lps:
                s.entry_time, s.entry_price = c.start, cl
                if on_lps:
                    s.entry_kind, price = self.ENTRY_LPS, s.lps_price
                elif on_strength:  # its stop: the range's middle, where the script gives up
                    s.entry_kind = self.ENTRY_STRENGTH
                    price = (s.range_high + s.range_low) / 2.0
                else:
                    s.entry_kind, price = self.ENTRY_TEST, s.test_price
                self.entry = (s.outcome, s.entry_kind, price)
        self.events = sorted(sig)
        return self.entry


class ThermalMap:
    """BigBeluga's "Liquidity Thermal Map" (open source, CC BY-NC-SA 4.0, (c) BigBeluga; ported,
    credited, non-commercial) at its defaults ("Balanced Profile"): the range of the last
    `period` candles (this one included), lowest low to highest high, cut into 31 equal bands;
    each band gathers the volume of every one of those candles whose close is less than a band's
    height from the band's middle. `band` is the busiest one's (bottom, top, volume), the lowest
    on a tie; None until `period` candles have come."""

    BANDS = 31

    def __init__(self, period: int = 300) -> None:
        self.period = period
        self.reset()

    def reset(self) -> None:
        self.hist: deque[tuple[float, float, float, float]] = deque(maxlen=self.period)
        self.band: tuple[float, float, float] | None = None

    def update(self, candle: Bar) -> tuple[float, float, float] | None:
        import numpy as np

        self.hist.append((candle.high, candle.low, candle.close, candle.volume))
        self.band = None
        if len(self.hist) < self.period:
            return None
        h = np.array(self.hist)
        top, bottom = h[:, 0].max(), h[:, 1].min()
        step = (top - bottom) / self.BANDS
        if step <= 0:
            return None
        middles = bottom + step * np.arange(self.BANDS) + step / 2
        near = np.abs(h[None, :, 2] - middles[:, None]) < step
        volume = (near * h[None, :, 3]).sum(axis=1)
        i = int(np.argmax(volume))  # the first, lowest, of any tie
        self.band = (bottom + step * i, bottom + step * (i + 1), float(volume[i]))
        return self.band


class SwingProfile:
    """BigBeluga's "Swing Profile" (open source, CC BY-NC-SA 4.0, (c) BigBeluga; ported,
    credited, non-commercial) at its defaults: swings by the 50-candle high and low, and each
    finished leg's volume profile in bands half of ATR(200) tall. `poc` is the latest finished
    leg's point of control (its busiest band's middle, the lowest on a tie), `new_poc` it when
    this candle finished a leg (else None). The candles kept are the last `keep` (the script
    looks back up to 5,000)."""

    def __init__(self, length: int = 50, atr_length: int = 200, keep: int = 5000) -> None:
        self.length, self.atr_length, self.keep = length, atr_length, keep
        self.reset()

    def reset(self) -> None:
        self.atr = ATR(self.atr_length)
        self.highs: deque[float] = deque(maxlen=self.length)
        self.lows: deque[float] = deque(maxlen=self.length)
        self.candles: deque[tuple[int, float, float]] = deque(maxlen=self.keep)  # i, close, vol
        self.n = 0
        self.down = False  # the script's isDownMove
        self.high_swing: tuple[float, int] | None = None  # (price, candle index)
        self.low_swing: tuple[float, int] | None = None
        self._last: tuple[float, float, float | None, float | None] | None = None
        self.poc: float | None = None
        self.new_poc: float | None = None

    def update(self, candle: Bar) -> float | None:
        i = self.n
        self.n += 1
        self.highs.append(candle.high)
        self.lows.append(candle.low)
        self.candles.append((i, candle.close, candle.volume))
        self.atr.update(candle)
        full = len(self.highs) == self.length
        top = max(self.highs) if full else None
        bottom = min(self.lows) if full else None
        was = self.down
        if top is not None and candle.high == top:
            self.down = True
        if bottom is not None and candle.low == bottom:
            self.down = False
        if self._last is not None:
            high_before, low_before, top_before, bottom_before = self._last
            if top_before is not None and high_before == top_before and candle.high < top:
                self.high_swing = (high_before, i - 1)
            if bottom_before is not None and low_before == bottom_before and candle.low > bottom:
                self.low_swing = (low_before, i - 1)
        self._last = (candle.high, candle.low, top, bottom)
        self.new_poc = None
        if self.down != was and self.high_swing and self.low_swing and self.atr.value:
            self.new_poc = self._profile(self.atr.value * 0.5)
            if self.new_poc is not None:
                self.poc = self.new_poc
        return self.new_poc

    def _profile(self, size: float) -> float | None:
        (hp, hi), (lp, li) = self.high_swing, self.low_swing
        low = min(hp, lp)
        count = int(abs(hp - lp) / size)
        if count < 1:
            return None
        step = abs(hp - lp) / count
        first, last = min(hi, li), max(hi, li)
        volume = [0.0] * count
        for k_index, close, vol in self.candles:
            if first <= k_index <= last:
                for k in range(count):
                    if abs(low + k * step + step / 2 - close) < step:
                        volume[k] += vol
        k = volume.index(max(volume))
        return low + k * step + step / 2


class FluxFrame:
    """One timeframe of Flux Charts' "Market Structure Dashboard" (open source, Mozilla Public
    License 2.0, (c) fluxchart; ported with credit) at its defaults, fed that timeframe's
    finished candles: its 5-candle swings (`swing_high`, `swing_low`), its `structure` (+1
    higher highs and higher lows, -1 lower and lower, else 0), and the direction of the order
    block (`ob_dir`) and the fair value gap (`fvg_dir`) nearest the close (+1, -1, 0 if none),
    as the script's calcSwingHL, calcStructure, calcOrderBlock and calcFVG have them."""

    SWING = 5  # ta.pivothigh / ta.pivotlow(5, 5)
    KEEP = 6  # order blocks and fair value gaps kept
    SEARCH = 50  # candles an order block's candle is looked for in

    def __init__(self) -> None:
        self.n = 0
        size = self.SEARCH + 2 * self.SWING + 2
        self.o, self.h = deque(maxlen=size), deque(maxlen=size)
        self.l, self.c = deque(maxlen=size), deque(maxlen=size)
        self.swing_high: float | None = None
        self.swing_low: float | None = None
        self._prev_high: float | None = None  # the swing high before the latest
        self._prev_low: float | None = None
        self._high_type = self._low_type = 0
        self.structure = 0
        self._ph: tuple[float, int] | None = None  # the swing high not yet broken, and its bar
        self._pl: tuple[float, int] | None = None
        self.obs: list[list] = []  # [dir, top, bottom, bar], newest first
        self.fvgs: list[list] = []
        self.ob_dir = self.fvg_dir = 0

    def _pivot(self, series: deque, high: bool) -> float | None:
        s = self.SWING
        if len(series) < 2 * s + 1:
            return None
        swing = series[-1 - s]
        older = [series[-1 - k] for k in range(s + 1, 2 * s + 1)]
        newer = [series[-1 - k] for k in range(s)]
        if high:
            ok = all(swing >= x for x in older) and all(swing > x for x in newer)
        else:
            ok = all(swing <= x for x in older) and all(swing < x for x in newer)
        return swing if ok else None

    def update(self, candle: Bar) -> None:
        i = self.n
        self.n += 1
        before = self.c[-1] if self.c else None
        self.o.append(candle.open)
        self.h.append(candle.high)
        self.l.append(candle.low)
        self.c.append(candle.close)
        close = candle.close
        ph, pl = self._pivot(self.h, True), self._pivot(self.l, False)
        # swings and structure (calcSwingHL, calcStructure)
        if ph is not None:
            self._prev_high, self.swing_high = self.swing_high, ph
            if self._prev_high is not None:
                self._high_type = 1 if ph > self._prev_high else -1
        if pl is not None:
            self._prev_low, self.swing_low = self.swing_low, pl
            if self._prev_low is not None:
                self._low_type = 1 if pl > self._prev_low else -1
        high_type, low_type = self._high_type, self._low_type
        if self._prev_low is not None and close < self._prev_low:
            low_type = -1  # a lower low as it happens
        if self._prev_high is not None and close > self._prev_high:
            high_type = 1
        self.structure = (1 if high_type == 1 and low_type == 1 else
                          -1 if high_type == -1 and low_type == -1 else 0)  # fmt: skip
        # order blocks (trackPivotBreaks, detectOB, mitigateOBs)
        if ph is not None:
            self._ph = (ph, i - self.SWING)
        if pl is not None:
            self._pl = (pl, i - self.SWING)
        if self._ph and before is not None and close > self._ph[0] and before <= self._ph[0]:
            self._block(1, i, self._ph[1])
            self._ph = None
        if self._pl and before is not None and close < self._pl[0] and before >= self._pl[0]:
            self._block(-1, i, self._pl[1])
            self._pl = None
        self.obs = [z for z in self.obs if not (z[0] == 1 and close < z[2] or
                                                z[0] == -1 and close > z[1])]  # fmt: skip
        # fair value gaps (detectFVGSignal, mitigateFVGs)
        if len(self.c) >= 4:
            o, h, lo, c = self.o, self.h, self.l, self.c
            green = c[-3] > o[-3] or c[-3] > c[-4]
            red = c[-3] < o[-3] or c[-3] < c[-4]
            gap = None
            if lo[-2] > h[-4] and green and lo[-2] < h[-3] and lo[-3] < h[-4]:
                gap = [1, lo[-2], h[-4], i - 3]
            if h[-2] < lo[-4] and red and h[-2] > lo[-3] and h[-3] > lo[-4]:
                gap = [-1, lo[-4], h[-2], i - 3]
            if gap:
                self.fvgs.insert(0, gap)
                if len(self.fvgs) > self.KEEP:
                    self.fvgs.pop()
        self.fvgs = [z for z in self.fvgs if not (z[0] == 1 and candle.low < z[2] or
                                                  z[0] == -1 and candle.high > z[1])]  # fmt: skip
        self.ob_dir, self.fvg_dir = self._nearest(self.obs, close), self._nearest(self.fvgs, close)

    def _block(self, side: int, i: int, pivot_bar: int) -> None:
        back = min(max(0, i - pivot_bar - 1), self.SEARCH, len(self.l) - 1)
        best = len(self.l) - 1  # the current candle first, then older ones that beat it
        for k in range(back + 1):
            j = len(self.l) - 1 - k
            if side > 0 and self.l[j] < self.l[best] or side < 0 and self.h[j] > self.h[best]:
                best = j
        top, bottom = self.h[best], self.l[best]
        if any(z[0] == side and top >= z[2] and bottom <= z[1] for z in self.obs):
            return  # overlaps one already kept
        self.obs.insert(0, [side, top, bottom, i - (len(self.l) - 1 - best)])
        if len(self.obs) > self.KEEP:
            self.obs.pop()

    @staticmethod
    def _nearest(zones: list[list], close: float) -> int:
        bull = bear = 100000.0
        for z in zones:
            if z[0] == 1:
                d = z[1] - close
                if abs(d) < abs(bull):
                    bull = d
            else:
                d = z[2] - close
                if abs(d) < abs(bear):
                    bear = d
        if abs(bull) < abs(bear) and abs(bull) < 100000.0:
            return 1
        return -1 if abs(bear) < 100000.0 else 0

    def swing_reading(self, close: float) -> int:
        """The script's swingBiasDir: where `close` sits in this timeframe's swing range."""
        if self.swing_high is None or self.swing_low is None:
            return 0
        pct = (close - self.swing_low) / max(self.swing_high - self.swing_low, 0.01) * 100
        return -1 if pct < 0 else 1 if pct > 100 else 1 if pct < 30 else -1 if pct > 70 else 0

    def score(self, close: float) -> int:
        """Structure, order block, fair value gap and swing: the bias's four default readings."""
        return self.structure + self.ob_dir + self.fvg_dir + self.swing_reading(close)


class BreakoutChannels:
    """AlgoAlpha's "Smart Money Breakout Channels" (open source, Mozilla Public License 2.0,
    (c) AlgoAlpha; ported with credit) at its defaults: a channel is the range of a quiet
    spell (the 14-candle standard deviation of the close placed in its 100-candle range, its
    lowest reading more recent than its highest over 15 candles, for more than 10 candles); a
    candle's middle (open and close) beyond a channel's top is a bullish breakout, beyond its
    bottom a bearish one, and the channel goes. After `update`, `up` and `down` are the broken
    edges of this candle's breakouts (None if none); `channels` are [top, bottom], newest first."""

    NORM, LENGTH, MIN_DURATION = 100, 14, 10

    def __init__(self) -> None:
        self.highs: deque[float] = deque(maxlen=self.NORM)
        self.lows: deque[float] = deque(maxlen=self.NORM)
        self.norms: deque[float | None] = deque(maxlen=self.LENGTH)
        self.vols: deque[float | None] = deque(maxlen=self.LENGTH + 1)
        self.recent: deque[tuple[float, float]] = deque(maxlen=5000)  # (high, low)
        self._timing: tuple[float, float] | None = None  # (upper, lower) on the candle before
        self.since: int | None = None  # candles since "lower" last crossed above "upper"
        self.channels: list[list[float]] = []
        self.up: float | None = None
        self.down: float | None = None

    @staticmethod
    def _where(values: list[float], best) -> float:
        """ta.highestbars / ta.lowestbars(15) + 14, over 14: 1 for this candle, 0 for 14 back
        (the latest of any tie)."""
        target = best(values)
        idx = max(k for k, v in enumerate(values) if v == target)
        return idx / (len(values) - 1)

    def update(self, candle: Bar) -> None:
        self.highs.append(candle.high)
        self.lows.append(candle.low)
        self.recent.append((candle.high, candle.low))
        top, bottom = max(self.highs), min(self.lows)
        full = len(self.highs) == self.NORM and top > bottom
        self.norms.append((candle.close - bottom) / (top - bottom) if full else None)
        norms = list(self.norms)
        if len(norms) == self.LENGTH and None not in norms:
            mean = sum(norms) / len(norms)
            self.vols.append(math.sqrt(sum((x - mean) ** 2 for x in norms) / len(norms)))
        else:
            self.vols.append(None)
        vols = list(self.vols)
        timing = None
        if len(vols) == self.LENGTH + 1 and None not in vols:
            timing = (self._where(vols, max), self._where(vols, min))
        before, self._timing = self._timing, timing
        lower_over = upper_over = False
        if timing and before:
            (u, lo), (u0, lo0) = timing, before
            lower_over, upper_over = lo > u and lo0 <= u0, u > lo and u0 <= lo0
        if lower_over:
            self.since = 0
        elif self.since is not None:
            self.since += 1
        duration = max(self.since or 0, 1)
        if upper_over and duration > self.MIN_DURATION:
            span = list(self.recent)[-duration:]
            h, low = max(x[0] for x in span), min(x[1] for x in span)
            if not any(h > c[1] and low < c[0] for c in self.channels):
                self.channels.insert(0, [h, low])
        self.up = self.down = None
        middle = (candle.close + candle.open) / 2
        i = 0
        while i < len(self.channels):  # Pine v6's loop: its end moves as channels go
            c_top, c_bottom = self.channels[i]
            if middle > c_top:
                self.up = c_top
                self.channels.pop(i)
            elif middle < c_bottom:
                self.down = c_bottom
                self.channels.pop(i)
            i += 1
