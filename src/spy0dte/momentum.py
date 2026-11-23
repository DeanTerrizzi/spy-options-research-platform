"""Momentum strategies: join a move as it starts, in the direction of the trend.

Each strategy's entry rule is a plain function of candles and indicator values, so it can
be tested on its own; the class around it keeps the indicators and turns a signal into a
setup with a stop and a target. All of them buy the nearest call for an up move and the
nearest put for a down move, target twice the risk, and stop entering at 2 PM.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time

from spy0dte import indicators as ind
from spy0dte.models import Bar
from spy0dte.strategy import OptionScalper, ScalperSettings, Setup, Snapshot


@dataclass(frozen=True, slots=True)
class MomentumSettings(ScalperSettings):
    last_entry: time = time(14, 0)  # same-day options decay fastest in the afternoon
    min_reward_to_cost: float = 3.0
    max_risk_atr: float = 3.0
    target_r: float = 2.0  # target twice the risk
    min_trend_atr: float = 0.3  # a trend needs the EMAs this many ATRs apart
    swing_candles: int = 5  # stops go past the swing low/high of this many candles
    stop_buffer_atr: float = 0.1  # ...plus this many ATRs


def trend_direction(
    fast: float, slow: float, close: float, vwap: float, atr: float, min_trend_atr: float
) -> int:
    """+1 for a clear uptrend (EMAs apart, price above VWAP), -1 for a downtrend, else 0."""
    if fast - slow >= min_trend_atr * atr and close > vwap:
        return 1
    if slow - fast >= min_trend_atr * atr and close < vwap:
        return -1
    return 0


class MomentumStrategy(OptionScalper):
    s: MomentumSettings

    def _swing_stop(self, direction: int, atr: float) -> float:
        n, buffer = self.s.swing_candles, self.s.stop_buffer_atr * atr
        return self.swing_low(n) - buffer if direction > 0 else self.swing_high(n) + buffer

    def _trend(self, snap: Snapshot) -> int:
        return trend_direction(
            snap.ema_fast,
            snap.ema_slow,
            snap.candle.close,
            snap.vwap,
            snap.atr,
            self.s.min_trend_atr,
        )


# --- VWAP bounce ---


def vwap_bounce(
    prev: Bar, cur: Bar, vwap: float, trend: int, atr: float, touch_atr: float = 0.1
) -> int:
    """In a trend, price comes back to VWAP, holds it, and turns back with the trend."""
    near = touch_atr * atr
    if trend > 0 and prev.close > vwap and cur.low <= vwap + near and cur.close > vwap:
        return 1 if ind.bullish_confirmation(prev, cur) else 0
    if trend < 0 and prev.close < vwap and cur.high >= vwap - near and cur.close < vwap:
        return -1 if ind.bearish_confirmation(prev, cur) else 0
    return 0


class VwapBounce(MomentumStrategy):
    def __init__(self, settings: MomentumSettings | None = None, name: str = "vwap-bounce"):
        super().__init__(settings or MomentumSettings(), name)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        direction = vwap_bounce(prev, candle, snap.vwap, self._trend(snap), snap.atr)
        if not direction:
            return None
        buffer = self.s.stop_buffer_atr * snap.atr
        if direction > 0:
            stop = min(candle.low, snap.vwap) - buffer
        else:
            stop = max(candle.high, snap.vwap) + buffer
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)


# --- EMA crossover ---


def ema_cross(
    prev_fast: float, prev_slow: float, fast: float, slow: float, cur: Bar, vwap: float
) -> int:
    """The 9 EMA crosses the 21 EMA, on a candle moving that way, on the same side of VWAP."""
    if prev_fast <= prev_slow and fast > slow and cur.close > vwap and cur.close > cur.open:
        return 1
    if prev_fast >= prev_slow and fast < slow and cur.close < vwap and cur.close < cur.open:
        return -1
    return 0


class EmaCross(MomentumStrategy):
    def __init__(self, settings: MomentumSettings | None = None, name: str = "ema-cross"):
        super().__init__(settings or MomentumSettings(), name)
        self._prev_snap: Snapshot | None = None
        self._snap: Snapshot | None = None

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        self._prev_snap, self._snap = self._snap, snap

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        p = self._prev_snap
        if p is None or p.ema_fast is None or p.ema_slow is None:
            return None
        direction = ema_cross(
            p.ema_fast, p.ema_slow, snap.ema_fast, snap.ema_slow, candle, snap.vwap
        )
        if not direction:
            return None
        stop = self._swing_stop(direction, snap.atr)
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)


# --- MACD momentum ---


def macd_cross(prev_histogram: float, histogram: float, macd: float, cur: Bar, vwap: float) -> int:
    """MACD crosses its signal line on the trend's side of zero, with price on VWAP's side."""
    if prev_histogram <= 0 < histogram and macd > 0 and cur.close > vwap:
        return 1
    if prev_histogram >= 0 > histogram and macd < 0 and cur.close < vwap:
        return -1
    return 0


class MacdMomentum(MomentumStrategy):
    def __init__(self, settings: MomentumSettings | None = None, name: str = "macd-momentum"):
        super().__init__(settings or MomentumSettings(), name)
        self.macd = ind.MACD()
        self._prev: tuple[float, float, float] | None = None

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        self._prev = self.macd.value
        self.macd.update(candle.close)

    def ready(self, snap: Snapshot) -> bool:
        return super().ready(snap) and self._prev is not None and self.macd.value is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        assert self._prev is not None and self.macd.value is not None
        macd, _, histogram = self.macd.value
        direction = macd_cross(self._prev[2], histogram, macd, candle, snap.vwap)
        if not direction:
            return None
        stop = self._swing_stop(direction, snap.atr)
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)


# --- volatility squeeze ---


@dataclass(frozen=True, slots=True)
class SqueezeSettings(MomentumSettings):
    bands_period: int = 20
    bollinger_k: float = 2.0
    keltner_atr: float = 1.5
    min_squeeze_candles: int = 5  # how long volatility must stay compressed first


def squeeze_fired(
    squeeze_candles: int,
    squeezed_now: bool,
    close: float,
    middle: float,
    vwap: float,
    min_candles: int,
) -> int:
    """After volatility stayed compressed for a while, it expands: trade the breakout side."""
    if squeeze_candles < min_candles or squeezed_now:
        return 0
    if close > middle and close > vwap:
        return 1
    if close < middle and close < vwap:
        return -1
    return 0


class Squeeze(MomentumStrategy):
    """Bollinger Bands inside Keltner Channels means unusually quiet trading, which tends
    to end in a sharp move. When the bands pop back out, trade in the breakout's direction."""

    s: SqueezeSettings

    def __init__(self, settings: SqueezeSettings | None = None, name: str = "squeeze"):
        super().__init__(settings or SqueezeSettings(), name)
        self.bands = ind.Bollinger(self.s.bands_period, self.s.bollinger_k)
        self.keltner_mid = ind.EMA(self.s.bands_period)
        self._count = self._count_before = 0
        self._squeezed = False

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        bands = self.bands.update(candle.close)
        mid = self.keltner_mid.update(candle.close)
        if bands is None or mid is None or snap.atr is None:
            return
        _, upper, lower = bands
        width = self.s.keltner_atr * snap.atr
        self._squeezed = upper < mid + width and lower > mid - width
        self._count_before = self._count
        self._count = self._count + 1 if self._squeezed else 0

    def ready(self, snap: Snapshot) -> bool:
        return super().ready(snap) and self.bands.value is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        assert self.bands.value is not None
        direction = squeeze_fired(
            self._count_before,
            self._squeezed,
            candle.close,
            self.bands.value[0],
            snap.vwap,
            self.s.min_squeeze_candles,
        )
        if not direction:
            return None
        stop = self._swing_stop(direction, snap.atr)
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)


# --- inside bar breakout ---


def inside_bar_break(mother: Bar, inside: Bar, cur: Bar, trend: int) -> int:
    """A candle inside the previous one (a pause), then a close beyond the bigger candle, in
    the trend's direction."""
    if not (inside.high <= mother.high and inside.low >= mother.low):
        return 0
    if trend > 0 and cur.close > mother.high:
        return 1
    if trend < 0 and cur.close < mother.low:
        return -1
    return 0


class InsideBar(MomentumStrategy):
    def __init__(self, settings: MomentumSettings | None = None, name: str = "inside-bar"):
        super().__init__(settings or MomentumSettings(), name)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if len(self.recent) < 3:
            return None
        mother, inside = self.recent[-3], self.recent[-2]
        direction = inside_bar_break(mother, inside, candle, self._trend(snap))
        if not direction:
            return None
        buffer = self.s.stop_buffer_atr * snap.atr
        stop = inside.low - buffer if direction > 0 else inside.high + buffer
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)


# --- late-day lotto breakout: high risk, high reward ---


@dataclass(frozen=True, slots=True)
class LottoSettings(MomentumSettings):
    first_entry: time = time(14, 30)
    last_entry: time = time(15, 25)  # the risk limits stop new trades at 3:30
    max_trades_per_day: int = 2
    strike_offset: int = -2  # two strikes out of the money: cheap, and it multiplies fast
    premium_target: float = 2.0  # sell at 3x what was paid...
    premium_stop: float = 0.5  # ...or once half of it is gone
    target_r: float = 10.0  # far off: the option's price, not SPY's, decides the exit
    min_reward_to_cost: float = 0.0
    max_risk_atr: float = 0.0
    volume_factor: float = 1.2  # the breakout candle's volume vs the recent average
    volume_lookback: int = 20


def new_extreme(close: float, prior_high: float, prior_low: float, vwap: float, heavy: bool) -> int:
    """A close at a new high of the day, above VWAP, on heavy volume (or the mirror image)."""
    if not heavy:
        return 0
    if close > prior_high and close > vwap:
        return 1
    if close < prior_low and close < vwap:
        return -1
    return 0


class LateDayBreakout(MomentumStrategy):
    """Late in the day, same-day options out of the money cost pennies, and a sharp move
    can multiply them several times over in minutes (their gamma is at its highest). When
    SPY breaks to a new high or low of the day after 2:30 PM on heavy volume, buy the
    option two strikes out of the money; sell at 3x or when half is lost.

    Most of these expire worthless or get stopped: it wins rarely and big. Cheap options
    also have the widest spreads relative to their price, the main reason 0DTE buyers lose
    money (Beckmeyer, Branger & Gayda, 2023), so judge it on many trades.
    """

    s: LottoSettings

    def __init__(self, settings: LottoSettings | None = None, name: str = "lotto-breakout"):
        super().__init__(settings or LottoSettings(), name)
        self.new_day()

    def new_day(self) -> None:
        self._high: float | None = None  # the day's range before the latest candle
        self._low: float | None = None
        self._prior: tuple[float | None, float | None] = (None, None)

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        self._prior = (self._high, self._low)
        self._high = max(self._high or candle.high, candle.high)
        self._low = min(self._low or candle.low, candle.low)

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None and snap.atr is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        high, low = self._prior
        earlier = list(self.recent)[-self.s.volume_lookback - 1 : -1]
        if high is None or low is None or not earlier:
            return None
        average = sum(c.volume for c in earlier) / len(earlier)
        heavy = candle.volume >= self.s.volume_factor * average
        direction = new_extreme(candle.close, high, low, snap.vwap, heavy)
        if not direction:
            return None
        stop = self._swing_stop(direction, snap.atr)
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)
