"""Strategies that read SPY's order flow (markets.py: its volume every 5 seconds, split into
what traded at the ask, buyers in a hurry, and at the bid, sellers; usable a minute late).

- absorption-fade: SPY at a 30-minute high while most of the last half hour's volume
  traded at the bid, and the candle closes weak: buying is being absorbed by sellers, so
  fade the move with a put. The mirror image at a 30-minute low: a call.
- flow-vwap-break: SPY closes across VWAP while at least 60% of the last 5 minutes'
  volume went its way (bought at the ask for a break up): go with it.

The flow is an estimate from the feed's trade updates (recorder.py) and has no track
record yet: it's recorded from 9/30/2026.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time, timedelta

from spy0dte.models import Bar
from spy0dte.oscillators import REVERSION, IndicatorSettings, IndicatorStrategy
from spy0dte.pivots import aimed
from spy0dte.strategy import Setup, Snapshot

# --- absorption ---


@dataclass(frozen=True, slots=True)
class AbsorptionSettings(IndicatorSettings):
    candle_minutes: int = 5
    lookback: int = 6  # candles: a 30-minute high or low
    flow_minutes: int = 30
    max_buying: float = 0.45  # at a high, at most this share bought at the ask
    swing_candles: int = 3
    min_reward_r: float = 1.0


class AbsorptionFade(IndicatorStrategy):
    s: AbsorptionSettings

    def __init__(self, settings: AbsorptionSettings | None = None, name: str = "absorption-fade"):
        super().__init__(
            settings or AbsorptionSettings(**(REVERSION | {"max_hold": timedelta(minutes=30)})),
            name,
            None,
        )

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self.ctx is None or len(self.recent) < self.s.lookback:
            return None
        share = self.ctx.markets.buying_share(candle.end, self.s.flow_minutes)
        if share is None:
            return None
        middle = (candle.high + candle.low) / 2
        if candle.high >= self.swing_high(self.s.lookback) and candle.close < middle:
            direction = -1 if share <= self.s.max_buying else 0
        elif candle.low <= self.swing_low(self.s.lookback) and candle.close > middle:
            direction = 1 if share >= 1 - self.s.max_buying else 0
        else:
            direction = 0
        if not direction:
            return None
        stop = self.swing_stop(direction, snap.atr)
        if (snap.vwap - candle.close) * direction > 0:  # VWAP is the way back
            return aimed(direction, candle.close, stop, snap.vwap, self.s.min_reward_r)
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)


# --- a VWAP cross with the flow behind it ---


@dataclass(frozen=True, slots=True)
class FlowVwapSettings(IndicatorSettings):
    first_entry: time = time(10, 0)
    flow_minutes: int = 5
    min_share: float = 0.6  # at least this share of the volume went the break's way


class FlowVwapBreak(IndicatorStrategy):
    s: FlowVwapSettings

    def __init__(self, settings: FlowVwapSettings | None = None, name: str = "flow-vwap-break"):
        super().__init__(settings or FlowVwapSettings(), name, None)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        if self.ctx is None:
            return 0
        vwap = snap.vwap
        direction = (
            1
            if prev.close <= vwap < candle.close
            else -1
            if prev.close >= vwap > candle.close
            else 0
        )
        if not direction:
            return 0
        share = self.ctx.markets.buying_share(candle.end, self.s.flow_minutes)
        if share is None:
            return 0
        agreeing = share if direction > 0 else 1 - share
        return direction if agreeing >= self.s.min_share else 0
