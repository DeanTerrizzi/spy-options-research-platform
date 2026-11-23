"""Day trades on calendar effects (seasonality.py has the research behind each).

- pre-fed-drift: on a Fed decision day, buy a call mid-morning; the news pause closes it
  five minutes before the 2 PM announcement, so it holds only the drift before it.
- turn-of-month-dip: on the turn of the month, buy calls only, on dips to VWAP that hold.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time

from spy0dte.daytrade import DayTradeSettings
from spy0dte.models import Bar
from spy0dte.momentum import vwap_bounce
from spy0dte.seasonality import is_fed_day, turn_of_month
from spy0dte.strategy import OptionScalper, Setup, Snapshot


@dataclass(frozen=True, slots=True)
class PreFedSettings(DayTradeSettings):
    first_entry: time = time(10, 0)
    last_entry: time = time(11, 0)
    max_trades_per_day: int = 1
    atr_period: int = 6
    stop_atr: float = 1.5


class PreFedDrift(OptionScalper):
    """Lucca & Moench (2015): stocks have tended to rise in the hours before a scheduled
    FOMC announcement. On those days, buy a call at 10 AM; it's held until the stop, the
    trailing stop, or the news pause at 1:55 PM, before the decision comes out."""

    s: PreFedSettings

    def __init__(self, settings: PreFedSettings | None = None, name: str = "pre-fed-drift"):
        super().__init__(settings or PreFedSettings(), name)

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None and snap.atr is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self.ctx is None or not is_fed_day(self._day, self.ctx.news_today()):
            return None
        stop = candle.close - self.s.stop_atr * snap.atr
        return self.reward_multiple(1, candle.close, stop, self.s.target_r)


@dataclass(frozen=True, slots=True)
class TurnOfMonthSettings(DayTradeSettings):
    first_entry: time = time(10, 0)
    last_entry: time = time(14, 0)
    atr_period: int = 6
    stop_buffer_atr: float = 0.1


class TurnOfMonthDip(OptionScalper):
    """McConnell & Xu (2008): the turn of the month has carried much of the market's gains.
    On those days, lean long: buy a call when SPY dips to VWAP and turns back up."""

    s: TurnOfMonthSettings

    def __init__(
        self, settings: TurnOfMonthSettings | None = None, name: str = "turn-of-month-dip"
    ):
        super().__init__(settings or TurnOfMonthSettings(), name)

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None and snap.atr is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self._day is None or not turn_of_month(self._day):
            return None
        if vwap_bounce(prev, candle, snap.vwap, 1, snap.atr) != 1:
            return None
        stop = min(candle.low, snap.vwap) - self.s.stop_buffer_atr * snap.atr
        return self.reward_multiple(1, candle.close, stop, self.s.target_r)
