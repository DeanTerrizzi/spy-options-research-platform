"""Strategies that read other markets beside SPY (markets.py: their 1-minute candles, each
usable a minute after it ends).

- breadth-breakout: a break out of the first 30 minutes' range, only when the average
  stock is moving with SPY: RSP (the S&P 500 with every company weighted equally) and IWM
  (smaller companies) up on the day for a break up, down for a break down. A move carried
  by a few giants alone is the kind that fades; one the broad market joins tends to hold
  (market breadth, e.g. Zweig's breadth thrust).
- tech-leads: QQQ (the big tech stocks, most of SPY's weight) reaches a new 15-minute high
  or low while SPY hasn't yet, and SPY starts to follow: trade the catch-up.
- risk-divergence: SPY at the day's high while the bond market turns cautious (HYG, riskier
  corporate bonds, falling and TLT, Treasuries, rising over the last half hour), and SPY
  turns down: a put. The mirror image at the day's low: a call. Credit markets often turn
  before stocks do.
- vix-divergence: SPY at its high of the last half hour while VIX has risen over it (the
  options market paying up for protection as prices climb), and SPY turns down: a put.
  The mirror image at a low while VIX falls: a call. VIX usually moves against SPY; both
  rising together is a classic warning.

None of these has a track record yet: the related markets are recorded from 9/30/2026.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from spy0dte import indicators as ind
from spy0dte.daytrade import DayTradeSettings
from spy0dte.models import ET, Bar
from spy0dte.oscillators import IndicatorSettings, IndicatorStrategy
from spy0dte.pivots import aimed
from spy0dte.strategy import Setup, Snapshot

# --- breadth ---


@dataclass(frozen=True, slots=True)
class BreadthSettings(DayTradeSettings):
    first_entry: time = time(10, 0)
    last_entry: time = time(12, 30)
    max_trades_per_day: int = 1
    range_minutes: int = 30  # the opening range
    confirm: tuple[str, ...] = ("RSP", "IWM")  # each must be moving SPY's way on the day
    swing_candles: int = 3


class BreadthBreakout(IndicatorStrategy):
    s: BreadthSettings

    def __init__(self, settings: BreadthSettings | None = None, name: str = "breadth-breakout"):
        super().__init__(settings or BreadthSettings(), name, None)
        self.range: tuple[float, float] | None = None  # the opening range's low and high

    def new_day(self) -> None:
        self.range = None

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        local = candle.start.astimezone(ET)
        opened = datetime.combine(local.date(), time(9, 30), tzinfo=ET)
        if local < opened + timedelta(minutes=self.s.range_minutes):
            low, high = self.range or (candle.low, candle.high)
            self.range = (min(low, candle.low), max(high, candle.high))

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        if self.range is None or self.ctx is None:
            return 0
        low, high = self.range
        direction = (
            1
            if prev.close <= high < candle.close
            else -1
            if prev.close >= low > candle.close
            else 0
        )
        if not direction:
            return 0
        for symbol in self.s.confirm:
            move = self.ctx.markets.change(symbol, candle.end)
            if move is None or move * direction <= 0:
                return 0  # the broad market isn't with it
        return direction


# --- big tech leading ---


@dataclass(frozen=True, slots=True)
class TechLeadsSettings(IndicatorSettings):
    first_entry: time = time(10, 0)
    last_entry: time = time(14, 30)
    lookback: int = 15  # candles (minutes) for "a new high"
    lag_atr: float = 0.5  # SPY still at least this many ATRs short of its own high
    leader: str = "QQQ"
    min_reward_r: float = 1.0


class TechLeads(IndicatorStrategy):
    s: TechLeadsSettings

    def __init__(self, settings: TechLeadsSettings | None = None, name: str = "tech-leads"):
        super().__init__(settings or TechLeadsSettings(), name, None)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self.ctx is None or len(self.recent) < self.s.lookback:
            return None
        direction = self.ctx.markets.at_high(self.s.leader, candle.end, self.s.lookback)
        if not direction or (candle.close - candle.open) * direction <= 0:
            return None  # no lead, or SPY isn't turning to follow yet
        # Where SPY would be if it caught up: its own high (or low) of the same stretch
        level = (
            self.swing_high(self.s.lookback) if direction > 0 else self.swing_low(self.s.lookback)
        )
        if (level - candle.close) * direction < self.s.lag_atr * snap.atr:
            return None  # SPY is already there
        stop = self.swing_stop(direction, snap.atr)
        return aimed(direction, candle.close, stop, level, self.s.min_reward_r)


# --- the bond market turning ---


@dataclass(frozen=True, slots=True)
class RiskDivergenceSettings(IndicatorSettings):
    candle_minutes: int = 5
    first_entry: time = time(10, 15)
    last_entry: time = time(14, 30)
    max_hold: timedelta = timedelta(minutes=30)
    max_trades_per_day: int = 2
    lookback: int = 30  # minutes of HYG and TLT
    target_r: float = 1.5
    swing_candles: int = 3


class RiskDivergence(IndicatorStrategy):
    s: RiskDivergenceSettings

    def __init__(
        self, settings: RiskDivergenceSettings | None = None, name: str = "risk-divergence"
    ):
        super().__init__(settings or RiskDivergenceSettings(), name, None)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        if self.ctx is None or self._day_high is None or self._day_low is None:
            return 0
        credit = self.ctx.markets.change("HYG", candle.end, self.s.lookback)
        treasuries = self.ctx.markets.change("TLT", candle.end, self.s.lookback)
        if credit is None or treasuries is None:
            return 0
        at_high = max(prev.high, candle.high) >= self._day_high
        at_low = min(prev.low, candle.low) <= self._day_low
        if at_high and credit < 0 < treasuries and ind.bearish_confirmation(prev, candle):
            return -1  # stocks at the high, bonds turning cautious, SPY turning down
        if at_low and treasuries < 0 < credit and ind.bullish_confirmation(prev, candle):
            return 1
        return 0


# --- VIX against SPY ---


@dataclass(frozen=True, slots=True)
class VixDivergenceSettings(IndicatorSettings):
    first_entry: time = time(10, 0)
    last_entry: time = time(14, 30)
    max_hold: timedelta = timedelta(minutes=20)
    max_trades_per_day: int = 2
    lookback: int = 30  # minutes: SPY's high (low) of these, and VIX's move over them
    min_vix_move: float = 0.02  # VIX up (down) at least 2% over them
    target_r: float = 1.5
    swing_candles: int = 3


class VixDivergence(IndicatorStrategy):
    s: VixDivergenceSettings

    def __init__(self, settings: VixDivergenceSettings | None = None, name: str = "vix-divergence"):
        super().__init__(settings or VixDivergenceSettings(), name, None)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        if self.ctx is None or len(self.recent) < self.s.lookback:
            return 0
        vix = self.ctx.change("VIX", self.s.lookback)
        if vix is None:
            return 0
        high, low = self.swing_high(self.s.lookback), self.swing_low(self.s.lookback)
        at_high = max(prev.high, candle.high) >= high
        at_low = min(prev.low, candle.low) <= low
        if at_high and vix >= self.s.min_vix_move and ind.bearish_confirmation(prev, candle):
            return -1
        if at_low and vix <= -self.s.min_vix_move and ind.bullish_confirmation(prev, candle):
            return 1
        return 0
