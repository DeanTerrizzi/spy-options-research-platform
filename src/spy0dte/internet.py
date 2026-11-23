"""Strategies from the internet: the setups traders talk about most on Reddit (r/Daytrading,
r/options, r/thetagang, r/wallstreetbets) and the sites around it, that weren't here yet.
Each follows its most common published description, written down on 2026-10-28 before any
was tested here.

Reddit doesn't let Claude's research tools read it, so the rules come from the places that
describe and test what Reddit trades (Option Alpha, tastylive, LuxAlgo, TradingView's
community scripts, Day Trading Toolkit, Street Smarts), not from any one post. Most of the
favorites were here already: opening range breakouts (orb-*), the 9 EMA pullback above
VWAP (vwap-trend), VWAP bounces and reclaims, the end-of-day lotto (lotto-breakout), fair
value gaps (fvg-retest), gamma levels (gamma-walls), the iron condor and butterfly
(calm-condor, iron-butterfly). These six weren't:

- ict-silver-bullet: the Inner Circle Trader's "Silver Bullet". From 10 to 11 AM, price
  runs past the opening half hour's high or low, then turns hard enough to leave a fair
  value gap; enter as it comes back into the gap and holds, stop past the run, aim for the
  other side of the opening half hour. The thinking: big players push price through
  obvious levels to fill their orders against the stops resting there ("liquidity"), and
  only then does the real move start.
- ten-am-reversal: the opening move often stalls and turns around 10 AM, as the first
  half hour's orders run out and the 10 o'clock reports land. After a run of at least
  0.25% from the open, peaking from 9:45 on, a 5-minute candle closing back through the one
  before it (from 10:00 to 10:20): trade back toward the open, stop past the run's peak.
- turtle-soup: Raschke and Connors' "Turtle Soup" (Street Smarts, 1995), as traders now use
  it on yesterday's high and low: price pokes past one and closes back inside within half
  an hour. The breakout buyers' stops were taken and the breakout failed: fade it, stop
  past the poke, aim for twice the risk.
- ema-clouds: Ripster's EMA clouds, a fixture of r/Daytrading: the 34-50 EMA cloud as the
  trend (here on 30-minute candles, started each morning from earlier days), the 5-12
  cloud as the fast trend line, on 5-minute candles (he favors 10, but the bot starts each
  day afresh, and 12 of those take until late morning). With both stacked the same way, a
  dip into the 5-12 cloud that closes back out of it: ride it behind a trailing stop.
- daily-put-spread: r/thetagang's everyday 0DTE trade: at 10:30, sell a put credit spread
  about 12-delta below SPY, $2 wide; buy it back at half the credit kept or at twice the
  credit lost. The thinking: options are priced for bigger moves than usually come, and
  SPY drifts up more often than down, so the puts expire worthless on most days.
- breakeven-condor: John Sandvand's "breakeven iron condor": from 9:45 to 10:45, an iron
  condor bought back once either side is worth as much as the whole credit collected
  (at the midpoints, as a stop order on it watches), which makes a losing day about even
  before costs: that side's loss is the other side's credit. His trade SPX, five condors
  a morning held to expiry (Option Alpha's SPY copy: five, 10 to 15 delta, $10 wings);
  here one, 15 delta with the bot's $2 wings, held to the 3:45 PM flatten, and the whole
  condor is bought back at the stop (the other side then costs a little).

What the internet doesn't say: its posts are its winners. A trader whose rule lost rarely
posts it, so a setup's popularity says little about its results; retail buyers of 0DTE
options lost about $358,000 a day in 2023, over half of it to costs (Beckmeyer, Branger &
Gayda). The four that trade single options are tested on the years like every other
strategy (history.py, and fresh_years.py on 2016 to 2022); the two spreads only on the
recorded days.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from spy0dte import indicators as ind
from spy0dte.daytrade import DayTradeSettings
from spy0dte.engine import TradingEngine
from spy0dte.models import ET, Bar, Fill, Leg, Side, SpreadOrder
from spy0dte.oscillators import IndicatorSettings, IndicatorStrategy
from spy0dte.pivots import aimed
from spy0dte.spreads import BULLISH, NEUTRAL, CreditSpread, SpreadSettings, _SpreadPosition
from spy0dte.strategy import OptionScalper, Setup, Snapshot, closing_order

log = logging.getLogger("spy0dte.strategy")

OPEN = time(9, 30)


def _local(t: datetime) -> time:
    return t.astimezone(ET).time()


# --- the Silver Bullet ---


@dataclass(frozen=True, slots=True)
class SilverBulletSettings(IndicatorSettings):
    first_entry: time = time(10, 0)  # ICT's New York morning window
    last_entry: time = time(11, 0)
    range_end: time = time(10, 0)  # the liquidity: the high and low from the open to this
    max_hold: timedelta = timedelta(minutes=45)
    max_trades_per_day: int = 1
    min_reward_r: float = 1.0  # the other side of the range must be at least this far
    stop_buffer_atr: float = 0.1


class SilverBullet(IndicatorStrategy):
    s: SilverBulletSettings

    def __init__(
        self, settings: SilverBulletSettings | None = None, name: str = "ict-silver-bullet"
    ):
        super().__init__(settings or SilverBulletSettings(), name, None)
        self.gaps = ind.FairValueGaps()
        self.new_day()

    def new_day(self) -> None:
        self._high: float | None = None  # the opening range, with the stops resting past it
        self._low: float | None = None
        # The latest run past the range: (+1 above / -1 below, its extreme, when it began)
        self._sweep: tuple[int, float, datetime] | None = None

    def watch(self, candle: Bar, snap: Snapshot) -> None:
        self.gaps.update(candle)
        start = _local(candle.start)
        if OPEN <= start < self.s.range_end:
            self._high = max(self._high or candle.high, candle.high)
            self._low = min(self._low or candle.low, candle.low)
        elif self._high is not None and self._low is not None and start >= self.s.range_end:
            if candle.high > self._high:
                self._note_sweep(1, candle.high, candle.end)
            if candle.low < self._low:
                self._note_sweep(-1, candle.low, candle.end)

    def _note_sweep(self, side: int, extreme: float, at: datetime) -> None:
        sweep = self._sweep
        if sweep and sweep[0] == side:
            further = max(sweep[1], extreme) if side > 0 else min(sweep[1], extreme)
            self._sweep = (side, further, sweep[2])
        else:
            self._sweep = (side, extreme, at)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self._sweep is None or self._high is None or self._low is None:
            return None
        side, extreme, began = self._sweep
        direction = -side  # against the run: it took the stops, now the real move
        if not self._low < candle.close < self._high:
            return None  # back inside the range first
        for gap_side, low, high, made in reversed(self.gaps.gaps):
            # A gap the turn left after the run began, not one this candle just made
            if gap_side != direction or not began < made < candle.end:
                continue
            near = high if direction > 0 else low
            touched = candle.low <= near if direction > 0 else candle.high >= near
            if touched and (candle.close - near) * direction > 0:
                stop = extreme - direction * self.s.stop_buffer_atr * snap.atr
                target = self._high if direction > 0 else self._low
                return aimed(direction, candle.close, stop, target, self.s.min_reward_r)
        return None


# --- the 10 AM reversal ---


@dataclass(frozen=True, slots=True)
class TenAmSettings(DayTradeSettings):
    first_entry: time = time(10, 0)  # the candle ending at 10 AM...
    last_entry: time = time(10, 20)  # ...to the one ending at 10:20
    max_hold: timedelta = timedelta(hours=2)
    max_trades_per_day: int = 1
    min_move_pct: float = 0.25  # the opening run, from the open to its peak
    peak_from: time = time(9, 45)  # ...which it reached into 10 AM, not right at the open
    stop_buffer_pct: float = 0.02  # past the peak (the 5-minute ATR isn't ready this early)
    min_reward_r: float = 1.0  # the open must be at least this far


def reversal_signal(
    day_open: float,
    high: float,
    low: float,
    high_at: time,
    low_at: time,
    prev: Bar,
    candle: Bar,
    min_move_pct: float,
    peak_from: time,
) -> int:
    """-1 (a put) when a run up of at least `min_move_pct` from the open, peaking from
    `peak_from` on, turns: a candle closing below the low of the one before it. +1 (a call)
    for the mirror image after a run down."""
    up, down = (high / day_open - 1) * 100, (1 - low / day_open) * 100
    if up >= min_move_pct and up > down and high_at >= peak_from and candle.close < prev.low:
        return -1
    if down >= min_move_pct and down > up and low_at >= peak_from and candle.close > prev.high:
        return 1
    return 0


class TenAmReversal(OptionScalper):
    s: TenAmSettings

    def __init__(self, settings: TenAmSettings | None = None, name: str = "ten-am-reversal"):
        super().__init__(settings or TenAmSettings(), name)
        self.new_day()

    def new_day(self) -> None:
        self._open: float | None = None  # at 9:30, not the bot's first candle at 9:20
        self._high: tuple[float, time] | None = None  # the morning's peak, and when
        self._low: tuple[float, time] | None = None

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        start = _local(candle.start)
        if start < OPEN:
            return
        if self._open is None:
            self._open = candle.open
        if self._high is None or candle.high > self._high[0]:
            self._high = (candle.high, start)
        if self._low is None or candle.low < self._low[0]:
            self._low = (candle.low, start)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self._open is None or self._high is None or self._low is None:
            return None
        (high, high_at), (low, low_at) = self._high, self._low
        direction = reversal_signal(
            self._open, high, low, high_at, low_at, prev, candle,
            self.s.min_move_pct, self.s.peak_from,
        )  # fmt: skip
        if not direction:
            return None
        peak = high if direction < 0 else low
        stop = peak * (1 - direction * self.s.stop_buffer_pct / 100)
        return aimed(direction, candle.close, stop, self._open, self.s.min_reward_r)


# --- Turtle Soup at yesterday's high and low ---


@dataclass(frozen=True, slots=True)
class TurtleSoupSettings(DayTradeSettings):
    first_entry: time = time(9, 45)
    last_entry: time = time(14, 0)
    max_hold: timedelta = timedelta(hours=2)
    target_r: float = 2.0
    reclaim_candles: int = 6  # back inside within this many candles of the poke: 30 minutes
    stop_buffer_pct: float = 0.02  # past the poke's extreme


def soup_signal(
    close: float, candle_open: float, high: float, low: float, poke: int, candles_since: int,
    within: int,
) -> int:  # fmt: skip
    """-1 (a put) when a candle closes back below yesterday's `high`, falling, within
    `within` candles of a poke above it (`poke` +1, `candles_since` ago); +1 (a call) for the
    mirror image at yesterday's `low`."""
    if not poke or candles_since > within:
        return 0
    if poke > 0 and close < high and close < candle_open:
        return -1
    if poke < 0 and close > low and close > candle_open:
        return 1
    return 0


class TurtleSoup(OptionScalper):
    s: TurtleSoupSettings

    def __init__(self, settings: TurtleSoupSettings | None = None, name: str = "turtle-soup"):
        super().__init__(settings or TurtleSoupSettings(), name)
        self.new_day()

    def new_day(self) -> None:
        self._open: float | None = None
        self._count = 0  # candles since the open
        self._poke: tuple[int, float, int] | None = None  # (+1/-1, its extreme, at candle)
        self._traded: set[int] = set()  # each direction once a day

    def _yesterday(self):
        if self.ctx is None or self._day is None:
            return None
        return self.ctx.daily.previous(self._day)

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None

    def on_fill(self, fill: Fill, ctx: TradingEngine) -> None:
        super().on_fill(fill, ctx)
        if self._pos is not None:
            self._traded.add(self._pos.direction)

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if _local(candle.start) < OPEN:
            return
        self._count += 1
        if self._open is None:
            self._open = candle.open
        y = self._yesterday()
        if y is None:
            return
        beyond = {1: candle.high > y.high, -1: candle.low < y.low}
        poke = self._poke
        if poke and self._count - poke[2] > self.s.reclaim_candles and not beyond[poke[0]]:
            poke = None  # it stayed out too long to be a poke, and is back: start afresh
        for side, extreme in ((1, candle.high), (-1, candle.low)):
            if not beyond[side]:
                continue
            if poke and poke[0] == side:  # the same poke going further: it keeps its start
                poke = (side, max(poke[1], extreme) if side > 0 else min(poke[1], extreme), poke[2])
            else:
                poke = (side, extreme, self._count)
        self._poke = poke

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        yesterday, poke = self._yesterday(), self._poke
        if yesterday is None or poke is None or self._open is None:
            return None
        if not yesterday.low < self._open < yesterday.high:
            return None  # opened outside yesterday's range: a gap, not a poke
        side, extreme, at = poke
        direction = soup_signal(
            candle.close, candle.open, yesterday.high, yesterday.low, side, self._count - at,
            self.s.reclaim_candles,
        )  # fmt: skip
        if not direction or direction in self._traded:
            return None
        stop = extreme * (1 - direction * self.s.stop_buffer_pct / 100)
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)


# --- Ripster's EMA clouds ---


@dataclass(frozen=True, slots=True)
class EmaCloudSettings(DayTradeSettings):
    candle_minutes: int = 5  # (Ripster's own is 10: 12 of those aren't in until late morning)
    ema_fast: int = 5  # the fast cloud: between the 5 and 12 EMAs
    ema_slow: int = 12
    rsi_period: int = 6  # short, so the shared indicators are ready by mid-morning
    atr_period: int = 6
    cloud_minutes: int = 30  # the slow cloud, between the 34 and 50 EMAs, on these candles
    first_entry: time = time(10, 30)
    last_entry: time = time(14, 30)
    max_risk_atr: float = 3.0


class EmaClouds(OptionScalper):
    s: EmaCloudSettings

    def __init__(self, settings: EmaCloudSettings | None = None, name: str = "ema-clouds"):
        s = settings or EmaCloudSettings()
        super().__init__(s, name)
        self.cloud = ind.TrendTracker(s.cloud_minutes, 34, 50)
        self._cloud_day = None

    def ready(self, snap: Snapshot) -> bool:
        return None not in (snap.ema_fast, snap.ema_slow, snap.vwap, snap.atr)

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._cloud_day != self._day:  # each morning, the slow cloud from earlier days
            self._cloud_day = self._day
            daily = getattr(self.ctx, "daily", None)
            self.cloud.seed(daily.half_hour_closes(self._day, 100) if daily and self._day else [])
        self.cloud.update(candle)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        slow = self.cloud.emas
        if slow is None:
            return None
        fast = (snap.ema_fast, snap.ema_slow)
        buffer = self.s.stop_buffer_atr * snap.atr
        # Both clouds pointing up, the fast one above the slow: a dip into it that holds
        stacked_up = slow[0] > slow[1] and fast[0] > fast[1] and min(fast) > max(slow)
        if stacked_up and candle.low <= max(fast) < candle.close and candle.close > candle.open:
            stop = min(candle.low, min(fast)) - buffer
            return self.reward_multiple(1, candle.close, stop, self.s.target_r)
        stacked_down = slow[0] < slow[1] and fast[0] < fast[1] and max(fast) < min(slow)
        if stacked_down and candle.high >= min(fast) > candle.close and candle.close < candle.open:
            stop = max(candle.high, max(fast)) + buffer
            return self.reward_multiple(-1, candle.close, stop, self.s.target_r)
        return None


# --- r/thetagang's daily put spread ---


class DailyPutSpread(CreditSpread):
    """Every day at 10:30, a put credit spread about 12-delta below SPY, $2 wide: bought back
    at half the credit kept, or at twice the credit lost."""

    def __init__(self, settings: SpreadSettings | None = None, name: str = "daily-put-spread"):
        super().__init__(
            settings
            or SpreadSettings(
                first_entry=time(10, 30),
                last_entry=time(10, 45),
                short_delta=0.12,
                take_profit=0.5,
                stop_loss=2.0,
                stop_at_short_strike=False,
            ),  # fmt: skip
            name,
        )

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        return Setup(BULLISH, candle.close, candle.close)


# --- Sandvand's breakeven iron condor ---


@dataclass(frozen=True, slots=True)
class BreakevenCondorSettings(SpreadSettings):
    first_entry: time = time(9, 45)
    last_entry: time = time(10, 45)
    short_delta: float = 0.15
    min_credit_share: float = 0.08  # both sides together
    take_profit: float = 1.0  # none: held to the flatten unless a side is stopped
    stop_loss: float = 99.0  # the condor's own stop is off; each side has the breakeven one
    stop_at_short_strike: bool = False


def side_value(legs: tuple[Leg, ...], ctx: TradingEngine) -> float | None:
    """One side's price now (a sold and a bought option), per share, at the midpoints: the
    spread's mark, which a broker's stop order on it watches. Measured at the ask and bid
    instead, the bid-ask spreads alone would reach a small SPY credit on a quiet day. None
    without both quotes."""
    total = 0.0
    for leg in legs:
        q = ctx.quote(leg.symbol)
        if q is None or not q.is_tradeable:
            return None
        total += (q.mid if leg.side is Side.SELL else -q.mid) * leg.qty
    return total / legs[0].qty


class BreakevenCondor(CreditSpread):
    s: BreakevenCondorSettings

    def __init__(
        self, settings: BreakevenCondorSettings | None = None, name: str = "breakeven-condor"
    ):
        super().__init__(settings or BreakevenCondorSettings(), name)

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        return Setup(NEUTRAL, candle.close, candle.close)

    def _check_exit(self, ctx: TradingEngine) -> None:
        pos = self._pos
        if isinstance(pos, _SpreadPosition) and pos.exit_id is None and pos.credit > 0:
            for side in (pos.legs[:2], pos.legs[2:]):
                value = side_value(side, ctx) if side else None
                if value is not None and value >= pos.credit:
                    reason = "a side is worth the whole credit (the breakeven stop)"
                    log.info("Exit %s: %s", pos.symbol, reason)
                    pos.exit_reason = reason
                    order = closing_order(pos.legs, ctx)
                    if isinstance(order, SpreadOrder):
                        pos.exit_id = ctx.submit_spread(order)
                    elif order is not None:
                        pos.exit_id = ctx.submit(order)
                    return
        super()._check_exit(ctx)
