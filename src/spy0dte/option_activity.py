"""Strategies from what the options market itself is doing: who is buying today's options,
and what protection costs, from the recorder's once-a-minute option snapshots (flows.py,
each usable a minute after its time, in backtests as live).

No other strategy reads these. Each follows a published idea, none proven for SPY's
same-day options within a day, so they're experiments, judged like every strategy:

- option-volume-surge: the last 10 minutes' volume in out-of-the-money calls (strikes up
  to $3 above SPY) at least 2.5 times the day's pace so far, and at least twice the puts'
  own burst, with SPY breaking the last candle's high above VWAP: someone is buying the
  move; trade with it (the mirror for puts). Option volume, especially buyers opening
  positions, has been found to lead stock prices (Pan & Poteshman, 2006, "The Information
  in Option Volume for Future Stock Prices", Review of Financial Studies).
- put-call-fade: from 10:30, today's put volume at least 1.4 times the call volume (a
  fearful crowd) while SPY holds above VWAP and turns up: the hedged crowd's fear isn't in
  the price; trade up (the mirror at 0.65 or less, a complacent crowd, for puts). The
  put/call ratio as a contrary sign (Simon & Wiggins, 2001, "S&P futures returns and
  contrary sentiment indicators", Journal of Futures Markets).
- skew-shift: a day trade. Over the last half hour the put $3 under SPY has grown dearer
  against the call $3 over it by 3 points of implied volatility or more, while SPY itself
  hardly moved: protection is being bought ahead of a fall. On the first candle that turns
  down below VWAP, a put, trailed (the mirror for calls when protection cheapens). A
  steeper "smirk" has been found to come before weaker returns (Xing, Zhang & Zhao, 2010,
  "What Does the Individual Option Volatility Smirk Tell Us About Future Equity Returns?",
  JFQA).

The thresholds sit past what nine recorded days in ten show (on Oct 1-16, 2026: the
put/call ratio 0.69 to 1.27; a 10-minute burst up to 1.5 times the day's pace; the skew's
half-hour change -0.03 to +0.03), set from the readings alone, never from trade results.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from spy0dte import indicators as ind
from spy0dte.daytrade import DayTradeSettings
from spy0dte.models import ET, Bar, parse_option_symbol
from spy0dte.oscillators import IndicatorSettings, IndicatorStrategy
from spy0dte.strategy import Snapshot

OPEN = time(9, 30)


def _flows(strategy):
    ctx = strategy.ctx
    return ctx.flows if ctx is not None else None


def otm_volume(book: dict, spot: float, right: str, within: float) -> float:
    """Contracts traded today in the out-of-the-money calls (strikes above `spot`, up to
    `within` dollars) or puts (below it), from one snapshot."""
    total = 0.0
    for symbol, stats in book.items():
        parsed = parse_option_symbol(symbol)
        if parsed is None or parsed[1] != right:
            continue
        strike = parsed[2]
        above = right == "C" and spot < strike <= spot + within
        below = right == "P" and spot - within <= strike < spot
        if above or below:
            total += stats.volume
    return total


def burst(flows, now: datetime, spot: float, right: str, window: timedelta, within: float):
    """The last `window`'s volume against the day's pace before it (1: just the usual), or
    None before there's a pace to compare with."""
    then = now - window
    opened = datetime.combine(now.astimezone(ET).date(), OPEN, tzinfo=ET)
    elapsed = (then - opened).total_seconds()
    if elapsed <= 0:
        return None
    before = otm_volume(flows.latest(then), spot, right, within)
    after = otm_volume(flows.latest(now), spot, right, within)
    if before <= 0 or after < before:
        return None
    return (after - before) / (before * window.total_seconds() / elapsed)


def skew(book: dict, spot: float, within: float, near: float = 1.0) -> float | None:
    """The implied volatility of the put `within` dollars under `spot` less that of the
    call as far over it (each the recorded strike nearest, no more than `near` off), or
    None if either has none."""

    def iv(right: str, target: float) -> float | None:
        found = []
        for symbol, stats in book.items():
            parsed = parse_option_symbol(symbol)
            if parsed and parsed[1] == right and stats.iv > 0 and abs(parsed[2] - target) <= near:
                found.append((abs(parsed[2] - target), stats.iv))
        return min(found)[1] if found else None

    put, call = iv("P", spot - within), iv("C", spot + within)
    return None if put is None or call is None else put - call


# --- fresh buying of out-of-the-money options ---


@dataclass(frozen=True, slots=True)
class SurgeSettings(IndicatorSettings):
    first_entry: time = time(10, 0)
    last_entry: time = time(14, 30)
    max_hold: timedelta = timedelta(minutes=30)
    target_r: float = 2.0
    window: timedelta = timedelta(minutes=10)
    within: float = 3.0  # dollars out of the money
    surge: float = 2.5  # times the day's pace
    lead: float = 2.0  # ...and times the other side's own burst


class OptionVolumeSurge(IndicatorStrategy):
    s: SurgeSettings

    def __init__(self, settings: SurgeSettings | None = None, name: str = "option-volume-surge"):
        super().__init__(settings or SurgeSettings(), name, None)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        flows = _flows(self)
        if flows is None:
            return 0
        s, spot = self.s, candle.close
        calls = burst(flows, candle.end, spot, "C", s.window, s.within)
        puts = burst(flows, candle.end, spot, "P", s.window, s.within)
        bought_calls = calls and calls >= s.surge and calls >= s.lead * (puts or 0.0)
        bought_puts = puts and puts >= s.surge and puts >= s.lead * (calls or 0.0)
        if bought_calls and candle.close > snap.vwap and candle.close > prev.high:
            return 1
        if bought_puts and candle.close < snap.vwap and candle.close < prev.low:
            return -1
        return 0


# --- a crowd's fear that isn't in the price ---


@dataclass(frozen=True, slots=True)
class PutCallSettings(IndicatorSettings):
    first_entry: time = time(10, 30)  # (the day's volume means little before)
    last_entry: time = time(14, 30)
    max_hold: timedelta = timedelta(minutes=45)
    target_r: float = 2.0
    fearful: float = 1.4  # puts traded per call
    complacent: float = 0.65


class PutCallFade(IndicatorStrategy):
    s: PutCallSettings

    def __init__(self, settings: PutCallSettings | None = None, name: str = "put-call-fade"):
        super().__init__(settings or PutCallSettings(), name, None)

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        flows = _flows(self)
        ratio = flows.put_call_volume(candle.end) if flows is not None else None
        if ratio is None:
            return 0
        if ratio >= self.s.fearful and candle.close > snap.vwap:
            return 1 if ind.bullish_confirmation(prev, candle) else 0
        if ratio <= self.s.complacent and candle.close < snap.vwap:
            return -1 if ind.bearish_confirmation(prev, candle) else 0
        return 0


# --- protection bought (or sold) while the price stands still: a day trade ---


@dataclass(frozen=True, slots=True)
class SkewSettings(DayTradeSettings):
    first_entry: time = time(10, 30)
    last_entry: time = time(14, 0)  # (same-day volatility is erratic in the last hours)
    lookback: timedelta = timedelta(minutes=30)
    within: float = 3.0
    shift: float = 0.03  # 3 points of implied volatility
    still_atr: float = 1.0  # SPY's move over the half hour, at most this many candles' range
    swing_candles: int = 3


class SkewShift(IndicatorStrategy):
    s: SkewSettings

    def __init__(self, settings: SkewSettings | None = None, name: str = "skew-shift"):
        super().__init__(settings or SkewSettings(), name, None)
        self._closes: deque[tuple[datetime, float]] = deque(maxlen=24)

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        day = candle.end.astimezone(ET).date()
        if self._closes and self._closes[-1][0].astimezone(ET).date() != day:
            self._closes.clear()
        self._closes.append((candle.end, candle.close))

    def _close_at(self, when: datetime) -> float | None:
        earlier = [close for end, close in self._closes if end <= when]
        return earlier[-1] if earlier else None

    def signal(self, prev: Bar, candle: Bar, snap: Snapshot) -> int:
        flows, s = _flows(self), self.s
        then = candle.end - s.lookback
        before = self._close_at(then)
        if flows is None or before is None or not snap.atr:
            return 0
        if abs(candle.close - before) > s.still_atr * snap.atr:
            return 0  # SPY moved: the strikes' own moneyness changed their prices
        now_skew = skew(flows.latest(candle.end), candle.close, s.within)
        then_skew = skew(flows.latest(then), candle.close, s.within)
        if now_skew is None or then_skew is None:
            return 0
        shift = now_skew - then_skew
        if shift >= s.shift and candle.close < snap.vwap and ind.bearish_confirmation(prev, candle):
            return -1
        if (
            shift <= -s.shift
            and candle.close > snap.vwap
            and ind.bullish_confirmation(prev, candle)
        ):
            return 1
        return 0
