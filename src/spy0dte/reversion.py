"""Mean-reversion strategies: fade a move that has stretched too far, as it turns back.

They buy a put after SPY spikes up and starts to fall back, and a call after it drops and
starts to recover, targeting a partial return toward the average. Trends can keep
stretching, so both wait for a reversal candle and a momentum extreme before entering,
and put the stop just past the extreme. They trade 10 AM-2:30 PM, after the opening rush.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time, timedelta

from spy0dte import indicators as ind
from spy0dte.models import Bar
from spy0dte.strategy import OptionScalper, ScalperSettings, Setup, Snapshot


@dataclass(frozen=True, slots=True)
class ReversionSettings(ScalperSettings):
    first_entry: time = time(10, 0)
    last_entry: time = time(14, 30)
    max_hold: timedelta = timedelta(minutes=15)
    min_reward_to_cost: float = 3.0
    max_risk_atr: float = 3.0
    stop_buffer_atr: float = 0.25
    oversold: float = 30  # RSI at or below this counts as stretched down
    overbought: float = 70


class _Reversion(OptionScalper):
    s: ReversionSettings

    def __init__(self, settings: ReversionSettings, name: str) -> None:
        super().__init__(settings, name)
        self._rsi_before: float | None = None
        self._rsi: float | None = None

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        self._rsi_before, self._rsi = self._rsi, snap.rsi

    def _rsi_extremes(self) -> tuple[float, float]:
        """The lowest and highest RSI over this candle and the previous one."""
        values = [r for r in (self._rsi_before, self._rsi) if r is not None]
        return min(values), max(values)

    def _setup(
        self, direction: int, prev: Bar, candle: Bar, target: float, atr: float
    ) -> Setup | None:
        buffer = self.s.stop_buffer_atr * atr
        if direction > 0:
            stop = min(prev.low, candle.low) - buffer
        else:
            stop = max(prev.high, candle.high) + buffer
        if (target - candle.close) * direction <= 0:
            return None  # already back past the target
        return Setup(direction, stop, target)


# --- VWAP band fade ---


@dataclass(frozen=True, slots=True)
class VwapFadeSettings(ReversionSettings):
    band_std: float = 2.0  # "stretched" means beyond this many standard deviations
    target_std: float = 1.0  # target the band this many standard deviations out


def vwap_fade(
    prev: Bar,
    cur: Bar,
    vwap: float,
    std: float,
    rsi_low: float,
    rsi_high: float,
    band_std: float,
    oversold: float,
    overbought: float,
) -> int:
    """Price poked outside VWAP's outer band with RSI at an extreme, then closed back inside
    on a reversal candle."""
    upper, lower = vwap + band_std * std, vwap - band_std * std
    poked_above = max(prev.high, cur.high) >= upper
    if poked_above and cur.close < upper and cur.close < cur.open and rsi_high >= overbought:
        return -1
    poked_below = min(prev.low, cur.low) <= lower
    if poked_below and cur.close > lower and cur.close > cur.open and rsi_low <= oversold:
        return 1
    return 0


class VwapFade(_Reversion):
    s: VwapFadeSettings

    def __init__(self, settings: VwapFadeSettings | None = None, name: str = "vwap-fade"):
        super().__init__(settings or VwapFadeSettings(), name)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        std = self.vwap.std
        if not std:
            return None
        low, high = self._rsi_extremes()
        direction = vwap_fade(
            prev,
            candle,
            snap.vwap,
            std,
            low,
            high,
            self.s.band_std,
            self.s.oversold,
            self.s.overbought,
        )
        if not direction:
            return None
        target = snap.vwap - direction * self.s.target_std * std
        return self._setup(direction, prev, candle, target, snap.atr)


# --- Bollinger snap-back ---


@dataclass(frozen=True, slots=True)
class BollingerSettings(ReversionSettings):
    period: int = 20
    k: float = 2.0


def bollinger_snapback(
    prev: Bar,
    cur: Bar,
    prev_bands: tuple[float, float, float],
    bands: tuple[float, float, float],
    rsi_low: float,
    rsi_high: float,
    oversold: float,
    overbought: float,
) -> int:
    """A candle closed outside a Bollinger Band, then the next closed back inside, turning,
    with RSI at an extreme."""
    _, prev_upper, prev_lower = prev_bands
    _, upper, lower = bands
    if prev.close < prev_lower and cur.close > lower and cur.close > cur.open:
        return 1 if rsi_low <= oversold else 0
    if prev.close > prev_upper and cur.close < upper and cur.close < cur.open:
        return -1 if rsi_high >= overbought else 0
    return 0


class BollingerReversion(_Reversion):
    """Targets the middle band: the 20-candle average price."""

    s: BollingerSettings

    def __init__(
        self, settings: BollingerSettings | None = None, name: str = "bollinger-reversion"
    ):
        super().__init__(settings or BollingerSettings(), name)
        self.bands = ind.Bollinger(self.s.period, self.s.k)
        self._bands_before: tuple[float, float, float] | None = None

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        super().observe(candle, snap)
        self._bands_before = self.bands.value
        self.bands.update(candle.close)

    def ready(self, snap: Snapshot) -> bool:
        return super().ready(snap) and None not in (self._bands_before, self.bands.value)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        assert self._bands_before is not None and self.bands.value is not None
        low, high = self._rsi_extremes()
        direction = bollinger_snapback(
            prev,
            candle,
            self._bands_before,
            self.bands.value,
            low,
            high,
            self.s.oversold,
            self.s.overbought,
        )
        if not direction:
            return None
        return self._setup(direction, prev, candle, self.bands.value[0], snap.atr)


# --- the 2-period RSI pullback ---


@dataclass(frozen=True, slots=True)
class Rsi2Settings(ScalperSettings):
    candle_minutes: int = 5
    rsi_period: int = 2
    ema_fast: int = 5
    ema_slow: int = 12
    atr_period: int = 6
    first_entry: time = time(10, 0)
    last_entry: time = time(14, 30)
    max_hold: timedelta = timedelta(minutes=30)
    max_trades_per_day: int = 3
    oversold: float = 10.0
    overbought: float = 90.0
    target_r: float = 1.5
    swing_candles: int = 3
    stop_buffer_atr: float = 0.1


def rsi2_signal(
    rsi: float, close: float, vwap: float, fast: float, slow: float, oversold: float,
    overbought: float,
) -> int:  # fmt: skip
    """A sharp but short dip (2-period RSI very low) in an uptrend, or the mirror image."""
    if rsi <= oversold and close > vwap and fast > slow:
        return 1
    if rsi >= overbought and close < vwap and fast < slow:
        return -1
    return 0


class Rsi2Pullback(OptionScalper):
    """Larry Connors' 2-period RSI rule, adapted from daily charts (where it has a long
    record on stock indexes) to 5-minute candles: in an uptrend, a dip that sends the
    2-period RSI under 10 tends to bounce. The mirror image in a downtrend."""

    s: Rsi2Settings

    def __init__(self, settings: Rsi2Settings | None = None, name: str = "rsi2-pullback"):
        super().__init__(settings or Rsi2Settings(), name)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        direction = rsi2_signal(
            snap.rsi, candle.close, snap.vwap, snap.ema_fast, snap.ema_slow,
            self.s.oversold, self.s.overbought,
        )  # fmt: skip
        if not direction:
            return None
        n, buffer = self.s.swing_candles, self.s.stop_buffer_atr * snap.atr
        stop = self.swing_low(n) - buffer if direction > 0 else self.swing_high(n) + buffer
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)
