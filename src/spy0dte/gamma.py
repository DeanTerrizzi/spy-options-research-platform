"""Same-day option strategies from options dealers' positioning and the options market's
own forecast of the day, from the recorded Greeks, open interest, and quotes.

Dealers take the other side of customers' option trades and hedge by trading SPY. By the
usual convention (flows.py), when they're long gamma their hedging leans against moves
(they sell rallies, buy dips); when short, it adds to moves. Popular among same-day
traders (SqueezeMetrics' "GEX", 2017; SpotGamma), and studied: Barbon & Buraschi (2021),
"Gamma Fragility", found intraday momentum when dealers are short gamma and reversals when
they're long. Our strikes are the 33 nearest SPY, where same-day gamma is concentrated.

- gamma-breakout: dealers short gamma (net gamma negative): trade a 5-minute close beyond
  the last hour's range, trailing the stop along the last half hour's channel.
- gamma-fade: dealers long gamma (net positive): fade a stretch 1.5 standard deviations
  from VWAP that turns back, aimed at VWAP.
- gamma-walls: the strike with the most put gamma below SPY (the put wall) and the most
  call gamma above (the call wall) tend to act as support and resistance: trade bounces.
- expected-move-fade: the at-the-money straddle's price at 9:45 is the move the options
  market expects today. A reach to the open plus or minus that move that turns back is
  faded toward VWAP.
- expected-move-breakout: a 5-minute close beyond it (a bigger day than priced) is traded
  with, trailed. A day trade.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time, timedelta

from spy0dte import indicators as ind
from spy0dte.daytrade import DayTradeSettings
from spy0dte.models import ET, Bar
from spy0dte.oscillators import REVERSION, IndicatorSettings, IndicatorStrategy
from spy0dte.pivots import aimed, bounce
from spy0dte.strategy import Setup, Snapshot
from spy0dte.trend_following import DonchianBreakout, DonchianSettings, channel_break


def _net_gamma(strategy, candle: Bar) -> float | None:
    ctx = strategy.ctx
    return ctx.flows.gamma_exposure(candle.end, candle.close) if ctx is not None else None


# --- dealers short gamma: breakouts run ---


@dataclass(frozen=True, slots=True)
class GammaBreakoutSettings(DonchianSettings):
    period: int = 12  # the last hour, on 5-minute candles
    exit_period: int = 6  # the last half hour
    max_hold: timedelta = timedelta(hours=2)


class GammaBreakout(DonchianBreakout):
    s: GammaBreakoutSettings

    def __init__(self, settings: GammaBreakoutSettings | None = None, name: str = "gamma-breakout"):
        super().__init__(settings or GammaBreakoutSettings(), name)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        gamma = _net_gamma(self, candle)
        if gamma is None or gamma >= 0:
            return 0
        return channel_break(self.prev_value, candle.close, snap.vwap)


# --- dealers long gamma: stretches snap back ---


@dataclass(frozen=True, slots=True)
class GammaFadeSettings(IndicatorSettings):
    stretch_std: float = 1.5  # how far from VWAP counts as stretched
    min_reward_r: float = 1.0


def stretched_back(prev: Bar, cur: Bar, vwap: float, std: float, stretch: float) -> int:
    """The previous candle closed `stretch` deviations from VWAP and this one turns back:
    -1 from above (a put), +1 from below."""
    if prev.close > vwap + stretch * std and ind.bearish_confirmation(prev, cur):
        return -1
    if prev.close < vwap - stretch * std and ind.bullish_confirmation(prev, cur):
        return 1
    return 0


class GammaFade(IndicatorStrategy):
    s: GammaFadeSettings

    def __init__(self, settings: GammaFadeSettings | None = None, name: str = "gamma-fade"):
        super().__init__(settings or GammaFadeSettings(**REVERSION), name, None)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        gamma, std = _net_gamma(self, candle), self.vwap.std
        if gamma is None or gamma <= 0 or not std:
            return None
        direction = stretched_back(prev, candle, snap.vwap, std, self.s.stretch_std)
        if not direction:
            return None
        stop = self.swing_stop(direction, snap.atr)
        return aimed(direction, candle.close, stop, snap.vwap, self.s.min_reward_r)


# --- the gamma walls ---


@dataclass(frozen=True, slots=True)
class WallSettings(IndicatorSettings):
    touch_atr: float = 0.15
    stop_buffer_atr: float = 0.25
    target_r: float = 2.0


class GammaWalls(IndicatorStrategy):
    s: WallSettings

    def __init__(self, settings: WallSettings | None = None, name: str = "gamma-walls"):
        super().__init__(settings or WallSettings(), name, None)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self.ctx is None:
            return None
        put_wall, call_wall = self.ctx.flows.gamma_walls(candle.end, prev.close)
        touch, buffer = self.s.touch_atr * snap.atr, self.s.stop_buffer_atr * snap.atr
        if put_wall is not None and bounce(prev, candle, put_wall, touch) > 0:
            return self.reward_multiple(1, candle.close, put_wall - buffer, self.s.target_r)
        if call_wall is not None and bounce(prev, candle, call_wall, touch) < 0:
            return self.reward_multiple(-1, candle.close, call_wall + buffer, self.s.target_r)
        return None


# --- the expected move ---


MEASURE_AT = time(9, 45)


def straddle(strategy, spot: float) -> float | None:
    """The at-the-money straddle's price (call mid plus put mid at the strike nearest
    SPY), from the latest quotes, or None."""
    ctx = strategy.ctx
    if ctx is None:
        return None
    strikes = {k for r, k in strategy._options.values()}
    if not strikes:
        return None
    nearest = min(strikes, key=lambda k: abs(k - spot))
    mids = []
    for symbol, (_, strike) in strategy._options.items():
        if strike == nearest and (q := ctx.quote(symbol)) and q.is_tradeable and q.bid > 0:
            mids.append(q.mid)
    return sum(mids) if len(mids) == 2 else None


class _ExpectedMove(IndicatorStrategy):
    """Shared: today's expected move, measured once at 9:45, around the day's open."""

    needs_option_quotes = True  # to price the straddle (see research.collect_signals)

    def __init__(self, settings, name: str) -> None:
        super().__init__(settings, name, None)
        self.move: float | None = None

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        if self.move is None and candle.end.astimezone(ET).time() >= MEASURE_AT:
            self.move = straddle(self, candle.close)

    def levels(self) -> tuple[float, float] | None:
        if self.move is None or self._day_open is None:
            return None
        return self._day_open - self.move, self._day_open + self.move


@dataclass(frozen=True, slots=True)
class ExpectedFadeSettings(IndicatorSettings):
    first_entry: time = time(10, 0)
    last_entry: time = time(14, 30)
    max_hold: timedelta = timedelta(minutes=30)
    reach: float = 0.9  # "at the expected move" means this share of it or more
    stop_buffer_atr: float = 0.25
    min_reward_r: float = 1.0


class ExpectedMoveFade(_ExpectedMove):
    s: ExpectedFadeSettings

    def __init__(
        self, settings: ExpectedFadeSettings | None = None, name: str = "expected-move-fade"
    ):
        super().__init__(settings or ExpectedFadeSettings(), name)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        levels = self.levels()
        if levels is None:
            return None
        low, high = levels
        middle = (low + high) / 2
        reach_up = middle + self.s.reach * (high - middle)
        reach_down = middle - self.s.reach * (middle - low)
        buffer = self.s.stop_buffer_atr * snap.atr
        if (
            candle.high >= reach_up
            and candle.close < reach_up
            and ind.bearish_confirmation(prev, candle)
        ):
            return aimed(-1, candle.close, candle.high + buffer, snap.vwap, self.s.min_reward_r)
        if (
            candle.low <= reach_down
            and candle.close > reach_down
            and ind.bullish_confirmation(prev, candle)
        ):
            return aimed(1, candle.close, candle.low - buffer, snap.vwap, self.s.min_reward_r)
        return None


@dataclass(frozen=True, slots=True)
class ExpectedBreakoutSettings(DayTradeSettings):
    first_entry: time = time(10, 0)
    last_entry: time = time(14, 30)
    swing_candles: int = 3


class ExpectedMoveBreakout(_ExpectedMove):
    s: ExpectedBreakoutSettings

    def __init__(
        self, settings: ExpectedBreakoutSettings | None = None, name: str = "expected-move-breakout"
    ):
        super().__init__(settings or ExpectedBreakoutSettings(), name)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        levels = self.levels()
        if levels is None:
            return 0
        low, high = levels
        if prev.close <= high < candle.close and candle.close > snap.vwap:
            return 1
        if prev.close >= low > candle.close and candle.close < snap.vwap:
            return -1
        return 0
