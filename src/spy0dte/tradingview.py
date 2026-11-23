"""Strategies from TradingView's indicators, the owner's picks, dissected one at a time
(docs/TRADINGVIEW.md, each rule written there before it was tested). An open-source script is
followed from its published code; a paid one is our own version, built only from what is published
about it, never from its hidden code.

- exhaustion-9, exhaustion-13 and exhaustion-13-strict (2026-11-09, after DeMARK's paid "DeMARK
  9-13", as DeMARK's own description of it has the rules and defaults): Tom DeMark's 9 Setup and
  13 Countdowns (indicators.ExhaustionCount) on 5-minute candles counted on through the days as a
  chart counts them. A perfected 9, a Sequential 13 or a Combo 13 says a move is exhausted: trade
  the turn, stop at that signal's risk level. (A first version, nine-thirteen and setup-nine,
  differed from the description and was retired before it traded live.)
- rolling-profile (2026-11-09): Zeiierman's open-source "Rolling Candle Profile with Buy/Sell
  Signals" (CC BY-NC-SA 4.0, (c) Zeiierman; ported, credited, non-commercial;
  indicators.RollingCandleProfile), its BUY and SELL at its defaults on 5-minute candles counted
  on through the days: a call on a BUY, a put on a SELL, stop past the lower (higher) of its
  anchor and the last 5 candles' extreme.
- sr-bounce and sr-break (2026-11-09): Zeiierman's open-source "Buyers & Sellers Profile +
  Dynamic S/R" (CC BY-NC-SA 4.0, (c) Zeiierman; ported, credited, non-commercial;
  indicators.ProfileLevels), its support and resistance levels at its defaults on 5-minute
  candles counted on through the days. It gives no signals, so the two rules were written first:
  a bounce off an active level (the author's suggested use) and a break through one (its alerts).
- wyckoff (2026-11-09): theUltimator5's open-source "Wyckoff" (credited, private, for the owner's
  use; indicators.Wyckoff), its chart-timeframe engine at its defaults on 5-minute candles counted
  on through the days: a call on its long entry, a put on its short entry (once a campaign, on its
  Phase C test or LPS), stop a tenth of an ATR past that event's swing.
- lux-ema-cross (2026-11-09): LuxAlgo's open-source "Universal Signal Backtester" (CC BY-NC-SA 4.0,
  (c) LuxAlgo; ported, credited, non-commercial) at its defaults: the 9 EMA crossing the 21 on
  5-minute candles counted on through the days, a call on a cross up, a put on a cross down, the
  stop at its first stop, 1.5 of its ATR(14).
- thermal-bounce and thermal-break (2026-11-09): BigBeluga's open-source "Liquidity Thermal Map"
  (CC BY-NC-SA 4.0, (c) BigBeluga; ported, credited, non-commercial; indicators.ThermalMap), its
  busiest band of the last 300 5-minute candles at its defaults. It gives no signals, so the two
  rules were written first: a bounce off the band (the screenshot's use) and a break through it.
- swing-poc-bounce and swing-poc-break (2026-11-09): BigBeluga's open-source "Swing Profile"
  (CC BY-NC-SA 4.0, (c) BigBeluga; ported, credited, non-commercial; indicators.SwingProfile):
  the latest finished swing's point of control at its defaults on 5-minute candles. No signals,
  so the two rules were written first: a bounce off it (the screenshot's use) and a break.
- flux-bias (2026-11-09): Flux Charts' open-source "Market Structure Dashboard" (Mozilla Public
  License 2.0, (c) fluxchart; ported with credit; indicators.FluxFrame): its Trend Bias at its
  defaults from the 5-minute, 15-minute, 1-hour, 4-hour, daily and weekly structure, order blocks,
  fair value gaps and swings; a call as it turns BULLISH, a put as it turns BEARISH.
- breakout-channels (2026-11-09): AlgoAlpha's open-source "Smart Money Breakout Channels" (Mozilla
  Public License 2.0, (c) AlgoAlpha; ported with credit; indicators.BreakoutChannels) at its
  defaults on 5-minute candles: a call on its bullish breakout, a put on its bearish one, the stop
  just back inside the broken edge.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from datetime import time, timedelta

from spy0dte import indicators as ind
from spy0dte.daytrade import DayTradeSettings
from spy0dte.models import ET, Bar
from spy0dte.strategy import OptionScalper, Setup, Snapshot

SEED_CANDLES = 400  # 5-minute candles before each open the count is rebuilt from (about 5 days)
LEVEL_SEED = 1000  # ...and the levels (about 13 days: a level can stand that long)
WYCKOFF_SEED = 1500  # ...and the Wyckoff campaign (about 19 days)
OPEN = time(9, 30)


def _regular_hours(candle: Bar) -> bool:
    """A candle a TradingView chart of SPY shows by default (regular hours, as the morning's
    rebuild is): the feed's candles from 9:20 AM aren't counted, and give no signal."""
    return candle.start.astimezone(ET).time() >= OPEN


@dataclass(frozen=True, slots=True)
class ExhaustionSettings(DayTradeSettings):
    candle_minutes: int = 5
    first_entry: time = time(9, 50)
    last_entry: time = time(15, 0)
    max_trades_per_day: int = 2
    max_risk_atr: float = 3.0  # a stop further than this many ATRs away: no trade


class _Exhaustion(OptionScalper):
    """Trades one kind of the count's events: "setup" (perfected only), "sequential" or
    "combo". The count goes on through the days: each morning it's rebuilt from the candles
    before the open (ctx.daily.past_candles), then fed each new one."""

    s: ExhaustionSettings
    kind = ""

    def __init__(self, settings: ExhaustionSettings | None, name: str):
        super().__init__(settings or ExhaustionSettings(), name)
        self.count = ind.ExhaustionCount()
        self._seeded = None
        self._fed = False

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._seeded != self._day:
            self._seeded = self._day
            self.count.reset()
            daily = getattr(self.ctx, "daily", None)
            if daily is not None and self._day is not None:
                for past in daily.past_candles(self._day, self.s.candle_minutes, SEED_CANDLES):
                    self.count.update(past)
        self._fed = _regular_hours(candle)
        if self._fed:
            self.count.update(candle)

    def ready(self, snap: Snapshot) -> bool:
        return self._fed and snap.atr is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        for event in self.count.events:
            if event[0] != self.kind:
                continue
            if self.kind == "setup" and not event[2]:
                continue  # only a perfected 9
            return self.reward_multiple(event[1], candle.close, event[-1], self.s.target_r)
        return None


class ExhaustionNine(_Exhaustion):
    """A perfected 9 Setup: a call after a buy 9, a put after a sell 9."""

    kind = "setup"

    def __init__(self, settings: ExhaustionSettings | None = None, name: str = "exhaustion-9"):
        super().__init__(settings, name)


class ExhaustionThirteen(_Exhaustion):
    """A Sequential 13: a call after a buy 13, a put after a sell 13."""

    kind = "sequential"

    def __init__(self, settings: ExhaustionSettings | None = None, name: str = "exhaustion-13"):
        super().__init__(settings, name)


class ExhaustionThirteenStrict(_Exhaustion):
    """A Combo 13: a call after a buy 13, a put after a sell 13."""

    kind = "combo"

    def __init__(self, settings: ExhaustionSettings | None = None,
                 name: str = "exhaustion-13-strict"):  # fmt: skip
        super().__init__(settings, name)


class RollingProfile(OptionScalper):
    """Zeiierman's Rolling Candle Profile's BUY (a call) and SELL (a put), rebuilt each morning
    from the 400 5-minute candles before the open, then fed each new one."""

    s: ExhaustionSettings
    REBUILT_IN_FULL = 20  # of the morning's 400, the last ones whose bands are worked out

    def __init__(self, settings: ExhaustionSettings | None = None, name: str = "rolling-profile"):
        super().__init__(settings or ExhaustionSettings(), name)
        self.profile = ind.RollingCandleProfile()
        self._seeded = None
        self._fed = False

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._seeded != self._day:
            self._seeded = self._day
            self.profile.reset()
            daily = getattr(self.ctx, "daily", None)
            past = daily.past_candles(self._day, self.s.candle_minutes, SEED_CANDLES) if (
                daily is not None and self._day is not None) else []  # fmt: skip
            for k, bar in enumerate(past):
                self.profile.update(bar, profile=k >= len(past) - self.REBUILT_IN_FULL)
        self._fed = _regular_hours(candle)
        if self._fed:
            self.profile.update(candle)

    def ready(self, snap: Snapshot) -> bool:
        return self._fed and snap.atr is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        side = self.profile.signal
        if not side or self.profile.anchor is None:
            return None
        lows, highs = self.profile.hist["low"][-5:], self.profile.hist["high"][-5:]
        buffer = 0.1 * snap.atr
        if side > 0:
            stop = min(self.profile.anchor, min(lows)) - buffer
        else:
            stop = max(self.profile.anchor, max(highs)) + buffer
        return self.reward_multiple(side, candle.close, stop, self.s.target_r)


class _ProfileLevels(OptionScalper):
    """Trades Zeiierman's profile-guided levels (indicators.ProfileLevels), rebuilt each morning
    from the 1,000 5-minute candles before the open, then fed each new one. A level that's
    traded isn't traded again that day."""

    s: ExhaustionSettings

    def __init__(self, settings: ExhaustionSettings | None, name: str):
        super().__init__(settings or ExhaustionSettings(), name)
        self.levels = ind.ProfileLevels()
        self._seeded = None
        self._fed = False
        self._before: dict[int, float] = {}  # the levels as the candle before left them
        self._traded: set[int] = set()
        self._pending: int | None = None  # the level the latest setup came from

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._seeded != self._day:
            self._seeded = self._day
            self.levels.reset()
            self._traded = set()
            daily = getattr(self.ctx, "daily", None)
            if daily is not None and self._day is not None:
                for past in daily.past_candles(self._day, self.s.candle_minutes, LEVEL_SEED):
                    self.levels.update(past)
        self._fed = _regular_hours(candle)
        if self._fed:
            self._before = {lv.id: lv.p for lv in self.levels.levels}
            self.levels.update(candle)

    def ready(self, snap: Snapshot) -> bool:
        return self._fed and snap.atr is not None and self.levels.atr.value is not None

    def _enter(self, setup: Setup, candle: Bar, snap: Snapshot, ctx) -> None:
        had = self._entry
        super()._enter(setup, candle, snap, ctx)
        if self._pending is not None and self._entry is not None and self._entry is not had:
            self._traded.add(self._pending)  # an order went in: that level is spent today

    def _setup(self, choices: list, candle: Bar) -> Setup | None:
        """The strongest of (score, level id, side, stop), as a setup."""
        self._pending = None
        if not choices:
            return None
        _, level, side, stop = max(choices, key=lambda c: c[0])
        self._pending = level
        return self.reward_multiple(side, candle.close, stop, self.s.target_r)


class ProfileBounce(_ProfileLevels):
    """A candle that reaches an active support from above and closes back above it: a call,
    stop a tenth of an ATR under the lower of its low and the level. The mirror at a
    resistance: a put."""

    def __init__(self, settings: ExhaustionSettings | None = None, name: str = "sr-bounce"):
        super().__init__(settings, name)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        buffer = self.levels.BREAK_ATR * self.levels.atr.value
        choices = []
        for lv in self.levels.levels:
            if lv.id in self._traded or self._before.get(lv.id) != lv.p:
                continue  # traded today, or not there (at this price) when the candle began
            if lv.supp and prev.close > lv.p >= candle.low and candle.close > lv.p:
                choices.append((lv.sc, lv.id, 1, min(candle.low, lv.p) - buffer))
            elif not lv.supp and prev.close < lv.p <= candle.high and candle.close < lv.p:
                choices.append((lv.sc, lv.id, -1, max(candle.high, lv.p) + buffer))
        return self._setup(choices, candle)


class ProfileBreak(_ProfileLevels):
    """A resistance broken by a close (more than a tenth of an ATR above it): a call, stop a
    tenth of an ATR under the level. A support broken: a put, mirror."""

    def __init__(self, settings: ExhaustionSettings | None = None, name: str = "sr-break"):
        super().__init__(settings, name)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        buffer = self.levels.BREAK_ATR * self.levels.atr.value
        choices = []
        for lv in self.levels.broken:
            if lv.supp:
                choices.append((lv.sc, lv.id, -1, lv.p + buffer))
            else:
                choices.append((lv.sc, lv.id, 1, lv.p - buffer))
        return self._setup(choices, candle)


class WyckoffEntry(OptionScalper):
    """theUltimator5's Wyckoff long and short entries (indicators.Wyckoff), rebuilt each morning
    from the 1,500 5-minute candles before the open, then fed each new one."""

    s: ExhaustionSettings

    def __init__(self, settings: ExhaustionSettings | None = None, name: str = "wyckoff"):
        super().__init__(settings or ExhaustionSettings(), name)
        self.engine = ind.Wyckoff()
        self._seeded = None
        self._fed = False

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._seeded != self._day:
            self._seeded = self._day
            self.engine.reset()
            daily = getattr(self.ctx, "daily", None)
            if daily is not None and self._day is not None:
                for past in daily.past_candles(self._day, self.s.candle_minutes, WYCKOFF_SEED):
                    self.engine.update(past)
        self._fed = _regular_hours(candle)
        if self._fed:
            self.engine.update(candle)

    def ready(self, snap: Snapshot) -> bool:
        return self._fed and snap.atr is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self.engine.entry is None:
            return None
        side, _, swing = self.engine.entry
        buffer = 0.1 * self.engine.hist["a"][-1]  # its own ATR
        stop = swing - buffer if side > 0 else swing + buffer
        return self.reward_multiple(side, candle.close, stop, self.s.target_r)


@dataclass(frozen=True, slots=True)
class LuxSettings(ExhaustionSettings):
    max_risk_atr: float = 0.0  # its stop is always 1.5 of its own ATR
    stop_atr: float = 1.5  # the script's first stop (its others are never reached first)


class LuxEmaCross(OptionScalper):
    """LuxAlgo's Universal Signal Backtester at its defaults: the 9 EMA crossing the 21 on
    5-minute candles counted on through the days (rebuilt each morning from the 400 before the
    open): a call on a cross up, a put on a cross down, the stop 1.5 of its own ATR(14) away."""

    s: LuxSettings

    def __init__(self, settings: LuxSettings | None = None, name: str = "lux-ema-cross"):
        super().__init__(settings or LuxSettings(), name)
        self._seeded = None
        self._fed = False
        self._restart()

    def _restart(self) -> None:
        self.fast, self.slow, self.atr14 = ind.EMA(9), ind.EMA(21), ind.ATR(14)
        self._gap: float | None = None  # the fast EMA less the slow on the candle before
        self.cross = 0  # +1: crossed up on the latest candle; -1: crossed down

    def _count(self, candle: Bar) -> None:
        fast, slow = self.fast.update(candle.close), self.slow.update(candle.close)
        self.atr14.update(candle)
        self.cross = 0
        if fast is None or slow is None:
            return
        gap = fast - slow
        if self._gap is not None:  # Pine's ta.crossover: above now, at or below before
            self.cross = 1 if gap > 0 >= self._gap else -1 if gap < 0 <= self._gap else 0
        self._gap = gap

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._seeded != self._day:
            self._seeded = self._day
            self._restart()
            daily = getattr(self.ctx, "daily", None)
            if daily is not None and self._day is not None:
                for past in daily.past_candles(self._day, self.s.candle_minutes, SEED_CANDLES):
                    self._count(past)
        self._fed = _regular_hours(candle)
        if self._fed:
            self._count(candle)
        else:
            self.cross = 0

    def ready(self, snap: Snapshot) -> bool:
        return self._fed and self.atr14.value is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if not self.cross:
            return None
        stop = candle.close - self.cross * self.s.stop_atr * self.atr14.value
        return self.reward_multiple(self.cross, candle.close, stop, self.s.target_r)


THERMAL_SEED = 300  # the 5-minute candles before each open the thermal map is rebuilt from


@dataclass(frozen=True, slots=True)
class ThermalSettings(ExhaustionSettings):
    max_risk_atr: float = 0.0  # checked on its own ATR instead (`most_risk_atr`)
    most_risk_atr: float = 3.0  # a stop further than this many of its own ATRs: no trade
    buffer_atr: float = 0.1  # stops (and a break's close) this many of its ATRs past the band


class _Thermal(OptionScalper):
    """BigBeluga's Liquidity Thermal Map's busiest band (indicators.ThermalMap), worked out
    again on every 5-minute candle, counted on through the days (rebuilt each morning from the
    300 before the open), with its own ATR(14) counted the same way. `_signal` gives a candle's
    (side, stop) from the band, the close before and the ATR."""

    s: ThermalSettings

    def __init__(self, settings: ThermalSettings | None, name: str):
        super().__init__(settings or ThermalSettings(), name)
        self._seeded = None
        self._fed = False
        self._restart()

    def _restart(self) -> None:
        self.map, self.atr14 = ind.ThermalMap(), ind.ATR(14)
        self._latest: float | None = None  # the latest candle's close
        self._before: float | None = None  # the close of the candle before it

    def _count(self, candle: Bar) -> None:
        self.map.update(candle)
        self.atr14.update(candle)
        self._before, self._latest = self._latest, candle.close

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._seeded != self._day:
            self._seeded = self._day
            self._restart()
            daily = getattr(self.ctx, "daily", None)
            if daily is not None and self._day is not None:
                for past in daily.past_candles(self._day, self.s.candle_minutes, THERMAL_SEED):
                    self._count(past)
        self._fed = _regular_hours(candle)
        if self._fed:
            self._count(candle)

    def ready(self, snap: Snapshot) -> bool:
        return (self._fed and self.atr14.value is not None and self.map.band is not None
                and self._before is not None)  # fmt: skip

    def _signal(self, candle: Bar, before: float, bottom: float, top: float, atr: float):
        raise NotImplementedError

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        bottom, top, _ = self.map.band
        atr = self.atr14.value
        found = self._signal(candle, self._before, bottom, top, atr)
        if found is None:
            return None
        side, stop = found
        if abs(candle.close - stop) > self.s.most_risk_atr * atr:
            return None
        return self.reward_multiple(side, candle.close, stop, self.s.target_r)


class ThermalBounce(_Thermal):
    """A close back above the busiest band after reaching it from above: a call, stop below the
    lower of the candle's low and the band's bottom; the mirror from below: a put."""

    def __init__(self, settings: ThermalSettings | None = None, name: str = "thermal-bounce"):
        super().__init__(settings, name)

    def _signal(self, candle: Bar, before: float, bottom: float, top: float, atr: float):
        buffer = self.s.buffer_atr * atr
        if before > top and candle.low <= top < candle.close:
            return 1, min(candle.low, bottom) - buffer
        if before < bottom and candle.high >= bottom > candle.close:
            return -1, max(candle.high, top) + buffer
        return None


class ThermalBreak(_Thermal):
    """A close more than a tenth of an ATR below the busiest band after one at or above its
    bottom: a put, stop above the band's top; the mirror through its top: a call."""

    def __init__(self, settings: ThermalSettings | None = None, name: str = "thermal-break"):
        super().__init__(settings, name)

    def _signal(self, candle: Bar, before: float, bottom: float, top: float, atr: float):
        buffer = self.s.buffer_atr * atr
        if before >= bottom and candle.close < bottom - buffer:
            return -1, top + buffer
        if before <= top and candle.close > top + buffer:
            return 1, bottom - buffer
        return None


SWING_SEED = 1500  # the 5-minute candles before each open the swing profile is rebuilt from


class _SwingPoc(OptionScalper):
    """BigBeluga's Swing Profile's latest finished swing's point of control
    (indicators.SwingProfile), on 5-minute candles counted on through the days (rebuilt each
    morning from the 1,500 before the open), with its own ATR(14) counted the same way. The POC
    traded is the one standing before the candle; `_signal` gives a candle's (side, stop)."""

    s: ThermalSettings

    def __init__(self, settings: ThermalSettings | None, name: str):
        super().__init__(settings or ThermalSettings(), name)
        self._seeded = None
        self._fed = False
        self._traded: set[float] = set()
        self._pending: float | None = None
        self._restart()

    def _restart(self) -> None:
        self.profile, self.atr14 = ind.SwingProfile(), ind.ATR(14)
        self._latest: float | None = None  # the latest candle's close
        self._before: float | None = None  # the close of the candle before it
        self._poc: float | None = None  # the POC standing before the latest candle

    def _count(self, candle: Bar) -> None:
        self._poc = self.profile.poc
        self.profile.update(candle)
        self.atr14.update(candle)
        self._before, self._latest = self._latest, candle.close

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._seeded != self._day:
            self._seeded = self._day
            self._restart()
            self._traded = set()
            daily = getattr(self.ctx, "daily", None)
            if daily is not None and self._day is not None:
                for past in daily.past_candles(self._day, self.s.candle_minutes, SWING_SEED):
                    self._count(past)
        self._fed = _regular_hours(candle)
        if self._fed:
            self._count(candle)

    def ready(self, snap: Snapshot) -> bool:
        return (self._fed and self.atr14.value is not None and self._poc is not None
                and self._before is not None)  # fmt: skip

    def _signal(self, candle: Bar, before: float, poc: float, atr: float):
        raise NotImplementedError

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        self._pending = None
        atr = self.atr14.value
        found = self._signal(candle, self._before, self._poc, atr)
        if found is None:
            return None
        side, stop = found
        if abs(candle.close - stop) > self.s.most_risk_atr * atr:
            return None
        self._pending = self._poc
        return self.reward_multiple(side, candle.close, stop, self.s.target_r)

    def _enter(self, setup: Setup, candle: Bar, snap: Snapshot, ctx) -> None:
        had = self._entry
        super()._enter(setup, candle, snap, ctx)
        if self._pending is not None and self._entry is not None and self._entry is not had:
            self._traded.add(self._pending)  # an order went in: that POC is spent today


class SwingPocBounce(_SwingPoc):
    """A close back above the POC after reaching it from above: a call, stop below the lower of
    the candle's low and the POC; the mirror from below: a put. Each POC once a day."""

    def __init__(self, settings: ThermalSettings | None = None, name: str = "swing-poc-bounce"):
        super().__init__(settings, name)

    def _signal(self, candle: Bar, before: float, poc: float, atr: float):
        if poc in self._traded:
            return None
        buffer = self.s.buffer_atr * atr
        if before > poc and candle.low <= poc < candle.close:
            return 1, min(candle.low, poc) - buffer
        if before < poc and candle.high >= poc > candle.close:
            return -1, max(candle.high, poc) + buffer
        return None


class SwingPocBreak(_SwingPoc):
    """A close more than a tenth of an ATR below the POC after one at or above it: a put, stop a
    tenth of an ATR above it; the mirror: a call."""

    def __init__(self, settings: ThermalSettings | None = None, name: str = "swing-poc-break"):
        super().__init__(settings, name)

    def _signal(self, candle: Bar, before: float, poc: float, atr: float):
        buffer = self.s.buffer_atr * atr
        if before >= poc and candle.close < poc - buffer:
            return -1, poc + buffer
        if before <= poc and candle.close > poc + buffer:
            return 1, poc - buffer
        return None


CHANNEL_SEED = 1000  # the 5-minute candles before each open the channels are rebuilt from


class BreakoutChannelsEntry(_Thermal):
    """AlgoAlpha's Smart Money Breakout Channels (indicators.BreakoutChannels) on 5-minute
    candles counted on through the days (rebuilt each morning from the 1,000 before the open):
    a call on a bullish breakout, a put on a bearish one, the stop a tenth of an ATR back inside
    the broken edge. A candle that breaks one channel up and another down gives no trade."""

    def __init__(self, settings: ThermalSettings | None = None, name: str = "breakout-channels"):
        super().__init__(settings, name)

    def _restart(self) -> None:
        super()._restart()
        self.map = ind.BreakoutChannels()  # fed by _Thermal's _count, as its map

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._seeded != self._day:
            self._seeded = self._day
            self._restart()
            daily = getattr(self.ctx, "daily", None)
            if daily is not None and self._day is not None:
                for past in daily.past_candles(self._day, self.s.candle_minutes, CHANNEL_SEED):
                    self._count(past)
        self._fed = _regular_hours(candle)
        if self._fed:
            self._count(candle)
        else:
            self.map.up = self.map.down = None

    def ready(self, snap: Snapshot) -> bool:
        return self._fed and self.atr14.value is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        up, down, atr = self.map.up, self.map.down, self.atr14.value
        if (up is None) == (down is None):
            return None  # no breakout, or both ways at once
        side = 1 if up is not None else -1
        stop = up - self.s.buffer_atr * atr if side > 0 else down + self.s.buffer_atr * atr
        if abs(candle.close - stop) > self.s.most_risk_atr * atr:
            return None
        return self.reward_multiple(side, candle.close, stop, self.s.target_r)


FLUX_SEED = 2000  # the 5-minute candles before each open the dashboard starts from (~26 days)
FLUX_WEIGHTS = {5: 1, 15: 2, 60: 2, 240: 2, "D": 3, "W": 4}  # its default trend weights
FLUX_FACTORS = 4  # structure, order block, fair value gap and swing (its EMA reading is off)
CLOSE = time(16, 0)


class FluxBias(OptionScalper):
    """Flux Charts' Market Structure Dashboard's Trend Bias (indicators.FluxFrame on each
    timeframe, weighted as the script does) on 5-minute candles: 15-minute, 1-hour and 4-hour
    candles built from them from 9:30 (finished ones only), the day and the week from SPY's
    finished days. A call when the bias becomes BULLISH (over 50%), a put when it becomes
    BEARISH; the stop a tenth of its ATR past the 5-minute swing low (high)."""

    s: ThermalSettings

    def __init__(self, settings: ThermalSettings | None = None, name: str = "flux-bias"):
        super().__init__(settings or ThermalSettings(), name)
        self._seeded = None
        self._fed = False
        self._restart()

    def _restart(self) -> None:
        self.frames = {k: ind.FluxFrame() for k in FLUX_WEIGHTS}
        self.atr14 = ind.ATR(14)
        self._forming: dict[int, list[Bar]] = {15: [], 60: [], 240: []}
        self.state = 0  # +1 BULLISH, -1 BEARISH, else 0, as of the latest candle
        self._was = 0  # ...and the candle before
        self.bias = 0.0

    def _higher(self, candle: Bar) -> None:
        """Feed the 15-minute, 1-hour and 4-hour candles this 5-minute one finishes."""
        local = candle.start.astimezone(ET)
        since = local.hour * 60 + local.minute - 570
        for m, forming in self._forming.items():
            if forming:
                first = forming[0].start.astimezone(ET)
                if (
                    first.date() != local.date()
                    or (first.hour * 60 + first.minute - 570) // m != since // m
                ):
                    self._finish(m)  # a group the day's end left unfinished (a half day)
            self._forming[m].append(candle)
            ends = min(570 + (since // m + 1) * m, 960)
            end = candle.end.astimezone(ET)
            if end.hour * 60 + end.minute >= ends:
                self._finish(m)

    def _finish(self, m: int) -> None:
        g = self._forming[m]
        self.frames[m].update(
            Bar(
                "SPY",
                g[0].start,
                g[-1].end,
                g[0].open,
                max(b.high for b in g),
                min(b.low for b in g),
                g[-1].close,
                sum(b.volume for b in g),
            )
        )
        self._forming[m] = []

    def _count(self, candle: Bar) -> None:
        self.frames[5].update(candle)
        self.atr14.update(candle)
        self._higher(candle)
        most = sum(FLUX_WEIGHTS.values()) * FLUX_FACTORS
        points = sum(w * self.frames[k].score(candle.close) for k, w in FLUX_WEIGHTS.items())
        self.bias = points / most * 100
        self._was, self.state = self.state, (1 if self.bias > 50 else -1 if self.bias < -50 else 0)

    def _daily(self, daily) -> None:
        """The day's and the week's frames from SPY's finished days (and weeks) before today."""
        days = daily.before(self._day)
        for b in days:
            self.frames["D"].update(Bar("SPY", _at_open(b.day), _at_open(b.day), b.open, b.high,
                                        b.low, b.close, b.volume))  # fmt: skip
        this_week = self._day.isocalendar()[:2]
        weeks: dict = {}
        for b in days:
            week = b.day.isocalendar()[:2]
            if week != this_week:
                weeks.setdefault(week, []).append(b)
        for _, g in sorted(weeks.items()):
            self.frames["W"].update(Bar("SPY", _at_open(g[0].day), _at_open(g[-1].day), g[0].open,
                                        max(b.high for b in g), min(b.low for b in g), g[-1].close,
                                        sum(b.volume for b in g)))  # fmt: skip

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._seeded != self._day:
            self._seeded = self._day
            self._restart()
            daily = getattr(self.ctx, "daily", None)
            if daily is not None and self._day is not None:
                self._daily(daily)
                for past in daily.past_candles(self._day, self.s.candle_minutes, FLUX_SEED):
                    self._count(past)
        self._fed = _regular_hours(candle)
        if self._fed:
            self._count(candle)

    def ready(self, snap: Snapshot) -> bool:
        return self._fed and self.atr14.value is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if not self.state or self.state == self._was:
            return None
        frame, atr = self.frames[5], self.atr14.value
        swing = frame.swing_low if self.state > 0 else frame.swing_high
        if swing is None:
            return None
        stop = swing - self.state * self.s.buffer_atr * atr
        if abs(candle.close - stop) > self.s.most_risk_atr * atr:
            return None
        return self.reward_multiple(self.state, candle.close, stop, self.s.target_r)


def _at_open(day):
    from datetime import datetime

    return datetime.combine(day, OPEN, tzinfo=ET)


# --- the indicators as tuned on 2023-2024 (docs/TRADINGVIEW-TUNING.md) ---


TUNED_MAX_RISK_ATR = 3.0  # a stop further than this many of the candles' own ATRs: no trade


@dataclass(frozen=True, slots=True)
class TunedSettings(ExhaustionSettings):
    max_risk_atr: float = 0.0  # checked on the indicator's own ATR instead (TUNED_MAX_RISK_ATR)
    trail_r: float = 0.0  # the tuning's exits: its stop, its target or none, and the close
    max_hold: timedelta = timedelta(hours=7)  # past the 3:45 PM flatten: held until then


class _Tuned(OptionScalper):
    """A TradingView indicator with the settings the tuning chose: rebuilt each morning from
    the `seed` candles before the open, fed regular hours only; its signal as meant or, with
    `reverse`, the other way (the stop then the same distance on the other side); no trade with
    a stop over 3 of the candles' own 14-candle ATRs, counted across days. `_read` gives the
    indicator's (side, stop) for a candle, as tv_tuning's tester reads it."""

    s: TunedSettings
    reverse = False
    seed = 1000

    def __init__(self, settings: TunedSettings, name: str):
        super().__init__(settings, name)
        self._seeded = None
        self._fed = False
        self._signal: tuple[int, float] | None = None
        self._start()

    def _start(self) -> None:
        self.atr14 = ind.ATR(14)

    def _read(self, candle: Bar, atr: float | None) -> tuple[int, float] | None:
        raise NotImplementedError

    def _feed(self, candle: Bar) -> None:
        atr = self.atr14.update(candle)
        self._signal = self._read(candle, atr)
        if atr is None:
            self._signal = None

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._seeded != self._day:
            self._seeded = self._day
            self._start()
            daily = getattr(self.ctx, "daily", None)
            if daily is not None and self._day is not None:
                for past in daily.past_candles(self._day, self.s.candle_minutes, self.seed):
                    self._feed(past)
        self._fed = _regular_hours(candle)
        if self._fed:
            self._feed(candle)
        else:
            self._signal = None

    def ready(self, snap: Snapshot) -> bool:
        return self._fed and self.atr14.value is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self._signal is None:
            return None
        side, stop = self._signal
        spot = candle.close
        if (spot - stop) * side <= 0:
            return None
        if self.reverse:
            side, stop = -side, spot + (spot - stop)
        if abs(spot - stop) * self.s.stop_scale > TUNED_MAX_RISK_ATR * self.atr14.value:
            return None
        return self.reward_multiple(side, spot, stop, self.s.target_r)


class TunedNine(_Tuned):
    """DeMARK's 9 Setup with a 3-candle look-back on 5-minute candles, any 9, traded the other
    way (nine closes lower: a put, the move going on), mornings, once a day, $2 in the money,
    its risk level as the stop, 1.5 times as far; out at 1.5 times that risk or 3:45 PM."""

    reverse = True
    seed = 1000

    def __init__(self, settings: TunedSettings | None = None, name: str = "exhaustion-9-tuned"):
        super().__init__(settings or TunedSettings(
            candle_minutes=5, last_entry=time(11, 30), max_trades_per_day=1, strike_offset=2,
            stop_scale=1.5, fixed_target_r=1.5), name)  # fmt: skip

    def _start(self) -> None:
        super()._start()
        self.count = type("Tuned", (ind.ExhaustionCount,), {"LOOK_BACK": 3})()

    def _read(self, candle: Bar, atr: float | None) -> tuple[int, float] | None:
        for ev in self.count.update(candle):
            if ev[0] == "setup":
                return ev[1], ev[-1]
        return None


class TunedRolling(_Tuned):
    """Zeiierman's Rolling Candle Profile with a 9-candle anchor, 120 candles, 0.40 dominance
    and 7 bands on 1-minute candles, traded the other way, mornings, once a day, $1 in the money,
    its stop 1.5 times as far; no target: out at the stop or 3:45 PM."""

    reverse = True
    seed = 1000

    def __init__(self, settings: TunedSettings | None = None,
                 name: str = "rolling-profile-tuned"):  # fmt: skip
        super().__init__(settings or TunedSettings(
            candle_minutes=1, last_entry=time(11, 30), max_trades_per_day=1, strike_offset=1,
            stop_scale=1.5, fixed_target_r=100.0), name)  # fmt: skip

    def _start(self) -> None:
        super()._start()
        settings = {"ANCHOR": 9, "LOOK": 120, "DOMINANCE": 0.40, "MIN_BANDS": 7}
        self.profile = type("Tuned", (ind.RollingCandleProfile,), settings)()

    def _read(self, candle: Bar, atr: float | None) -> tuple[int, float] | None:
        side = self.profile.update(candle)
        if not side or self.profile.anchor is None or atr is None:
            return None
        if side > 0:
            return side, min(self.profile.anchor, min(self.profile.hist["low"][-5:])) - 0.1 * atr
        return side, max(self.profile.anchor, max(self.profile.hist["high"][-5:])) + 0.1 * atr


class TunedBreak(_Tuned):
    """Zeiierman's profile-guided levels with 3-candle swings, a 300-candle profile and a 0.25 ATR
    break buffer on 2-minute candles: a close through the strongest level broken, afternoons
    (1:00 to 3:00 PM), once a day, $1 in the money, the stop the buffer back past the level, 1.5
    times as far; no target: out at the stop or 3:45 PM."""

    seed = 3000

    def __init__(self, settings: TunedSettings | None = None, name: str = "sr-break-tuned"):
        super().__init__(settings or TunedSettings(
            candle_minutes=2, first_entry=time(13, 0), max_trades_per_day=1, strike_offset=1,
            stop_scale=1.5, fixed_target_r=100.0), name)  # fmt: skip

    def _start(self) -> None:
        super()._start()
        settings = {"SWING": 3, "LOOKBACK": 300, "SCORE_MIN": 30, "BREAK_ATR": 0.25,
                    "KEEP": 300 + 3 + 10, "ABS_RAD": 3}  # fmt: skip
        self.levels = type("Tuned", (ind.ProfileLevels,), settings)()

    def _read(self, candle: Bar, atr: float | None) -> tuple[int, float] | None:
        self.levels.update(candle)
        a = self.levels.atr.value
        if a is None or not self.levels.broken:
            return None
        best = max(self.levels.broken, key=lambda x: x.sc)
        buf = self.levels.BREAK_ATR * a
        return (-1, best.p + buf) if best.supp else (1, best.p - buf)


# --- the TradingView signals, paired with readings of strength (docs/TRADINGVIEW-PAIRS.md) ---


class Gauges:
    """The seven readings of strength and weakness on a strategy's candles, as tv_pairs reads
    them: ADX (14) and its DIs, RSI (14), EMA (20) and its value 3 candles back, the day's VWAP,
    MACD's histogram and its last value, the day's open, and the Choppiness Index (14)."""

    def __init__(self) -> None:
        self.adx, self.rsi, self.ema, self.vwap = ind.ADX(14), ind.RSI(14), ind.EMA(20), ind.VWAP()
        self.macd, self.chop = ind.MACD(), ind.Choppiness(14)
        self.emas: deque[float] = deque(maxlen=4)
        self.day = None
        self.r: dict[str, float] = {}
        self._hist = math.nan

    def update(self, b: Bar) -> None:
        nan, r = math.nan, {}
        day = b.start.astimezone(ET).date()
        if day != self.day:
            self.day, self.day_open = day, b.open
        r["close"], r["high"], r["low"], r["open_day"] = b.close, b.high, b.low, self.day_open
        a = self.adx.update(b)
        r["adx"], r["pdi"], r["mdi"] = a if a is not None else (nan, nan, nan)
        x = self.rsi.update(b.close)
        r["rsi"] = nan if x is None else x
        x = self.ema.update(b.close)
        self.emas.append(nan if x is None else x)
        r["ema"] = self.emas[-1]
        r["ema3"] = self.emas[0] if len(self.emas) == 4 else nan
        x = self.vwap.update(b)
        r["vwap"] = nan if x is None else x
        m = self.macd.update(b.close)
        r["hist"], r["hist1"] = (nan if m is None else m[2]), self._hist
        self._hist = r["hist"]
        x = self.chop.update(b)
        r["chop"] = nan if x is None else x
        self.r = r

    def states(self, s: int) -> list[bool]:
        """The 14 readings' states against side `s` (tv_pairs.READINGS); NaN is never true."""
        r = self.r
        di = (r["pdi"] - r["mdi"]) * s
        return [r["adx"] >= 25 and di > 0, r["adx"] < 20,
                (r["rsi"] - 50) * s > 0, r["rsi"] <= 30 if s > 0 else r["rsi"] >= 70,
                (r["close"] - r["ema"]) * s > 0 and (r["ema"] - r["ema3"]) * s > 0,
                (r["close"] - r["ema"]) * s < 0,
                (r["close"] - r["vwap"]) * s > 0, (r["close"] - r["vwap"]) * s < 0,
                r["hist"] * s > 0 and (r["hist"] - r["hist1"]) * s > 0, r["hist"] * s < 0,
                (r["close"] - r["open_day"]) * s > 0, (r["close"] - r["open_day"]) * s < 0,
                r["chop"] < 50, r["chop"] > 61.8]  # fmt: skip


PAIRED_CONFIRM_WITHIN = 3  # candles a signal waits for a close beyond its candle


class _Paired(_Tuned):
    """A TradingView signal at its published settings (`source`: "perfected-9", "rolling",
    "bounce" or "break"), as meant or `reverse`d, entered at once or on `confirm`ation (the first
    of the next 3 candles of the day to close beyond the signal candle's high, for a call, or low),
    only when every reading in `readings` (tv_pairs.READINGS) holds at the entry candle for the
    trade's side; a bounce trades its strongest level, once a day."""

    source = ""
    readings: tuple[int, ...] = ()
    confirm = False

    def _start(self) -> None:
        super()._start()
        self.gauges = Gauges()
        self._pending: list[list] = []  # [side, stop, atr, key, high, low, candles left]
        self._entry_now: tuple[int, float, float, int | None] | None = None
        self._prev: Bar | None = None
        self._traded_keys: set[int] = set()
        self._key_day = None
        self._chosen_key: int | None = None
        if self.source == "perfected-9":
            self.count = ind.ExhaustionCount()
        elif self.source == "rolling":
            self.profile = ind.RollingCandleProfile()
        else:
            self.levels = ind.ProfileLevels()

    def _raw(self, candle: Bar, atr: float | None) -> tuple[int | None, int, float] | None:
        """The indicator's own (key, side, stop) for this candle, as tv_tuning's tester reads it."""
        if self.source == "perfected-9":
            for ev in self.count.update(candle):
                if ev[0] == "setup" and ev[2]:
                    return None, ev[1], ev[-1]
            return None
        if self.source == "rolling":
            side = self.profile.update(candle)
            if not side or self.profile.anchor is None or atr is None:
                return None
            p = self.profile
            if side > 0:
                return None, side, min(p.anchor, min(p.hist["low"][-5:])) - 0.1 * atr
            return None, side, max(p.anchor, max(p.hist["high"][-5:])) + 0.1 * atr
        lv = self.levels
        before = {x.id: x.p for x in lv.levels}
        lv.update(candle)
        a, prev = lv.atr.value, self._prev
        if a is None or prev is None:
            return None
        buf = lv.BREAK_ATR * a
        if self.source == "bounce":
            touched = []
            for x in lv.levels:
                if before.get(x.id) != x.p:
                    continue
                if x.supp and prev.close > x.p >= candle.low and candle.close > x.p:
                    touched.append((x.sc, x.id, 1, min(candle.low, x.p) - buf))
                elif not x.supp and prev.close < x.p <= candle.high and candle.close < x.p:
                    touched.append((x.sc, x.id, -1, max(candle.high, x.p) + buf))
            if not touched:
                return None
            best = sorted(touched, key=lambda c: -c[0])[0]
            return best[1], best[2], best[3]
        if not lv.broken:
            return None
        best = max(lv.broken, key=lambda x: x.sc)
        return (None, -1, best.p + buf) if best.supp else (None, 1, best.p - buf)

    def _passes(self, side: int) -> bool:
        states = self.gauges.states(side)
        return all(states[i] for i in self.readings)

    def _feed(self, candle: Bar) -> None:
        atr = self.atr14.update(candle)
        self.gauges.update(candle)
        raw = self._raw(candle, atr)
        self._prev = candle
        self._signal = None
        self._entry_now = None
        day = candle.start.astimezone(ET).date()
        self._pending = [p for p in self._pending if p[7] == day]
        if self.confirm:
            for p in list(self._pending):
                side = p[0]
                beyond = candle.close > p[4] if side > 0 else candle.close < p[5]
                p[6] -= 1
                if beyond:
                    self._pending.remove(p)
                    if self._entry_now is None and self._passes(side):
                        self._entry_now = (side, p[1], p[2], p[3])
                elif p[6] <= 0:
                    self._pending.remove(p)
        if raw is None or atr is None:
            return
        key, side, stop = raw
        if self.reverse:
            side, stop = -side, candle.close + (candle.close - stop)
        if self.confirm:
            self._pending.append([side, stop, atr, key, candle.high, candle.low,
                                  PAIRED_CONFIRM_WITHIN, day])  # fmt: skip
        elif self._passes(side):
            self._entry_now = (side, stop, atr, key)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self._key_day != self._day:
            self._key_day, self._traded_keys = self._day, set()
        self._chosen_key = None
        if self._entry_now is None:
            return None
        side, stop, atr, key = self._entry_now
        if key is not None and key in self._traded_keys:
            return None
        spot = candle.close
        if (spot - stop) * side <= 0:
            return None
        if abs(spot - stop) * self.s.stop_scale > TUNED_MAX_RISK_ATR * atr:
            return None
        self._chosen_key = key
        return self.reward_multiple(side, spot, stop, self.s.target_r)

    def _enter(self, setup: Setup, candle: Bar, snap: Snapshot, ctx) -> None:
        had = self._entry
        super()._enter(setup, candle, snap, ctx)
        if self._chosen_key is not None and self._entry is not None and self._entry is not had:
            self._traded_keys.add(self._chosen_key)  # that level is spent today


def _paired(name: str, source: str, minutes: int, readings: tuple[int, ...], confirm: bool,
            reverse: bool, seed: int, **settings) -> type:  # fmt: skip
    """A paired finalist's class: its signal, readings, entry and exits (TunedSettings)."""

    def __init__(self, s: TunedSettings | None = None, name: str = name):
        _Paired.__init__(self, s or TunedSettings(candle_minutes=minutes, **settings), name)

    attrs = {"source": source, "readings": readings, "confirm": confirm, "reverse": reverse,
             "seed": seed, "__init__": __init__}  # fmt: skip
    return type(name.title().replace("-", ""), (_Paired,), attrs)


SCALP_HOLD = {"max_hold": timedelta(minutes=30), "style": "scalp"}
PairedNineScalp = _paired("exhaustion-9-pairs-scalp", "perfected-9", 5, (6, 8), True, True, 1000,
                          max_trades_per_day=3, strike_offset=1, stop_scale=1.0,
                          fixed_target_r=0.5, **SCALP_HOLD)  # fmt: skip
PairedNineDay = _paired("exhaustion-9-pairs-day", "perfected-9", 3, (6, 8), True, True, 1000,
                        max_trades_per_day=1, strike_offset=1, stop_scale=1.0,
                        fixed_target_r=3.0)  # fmt: skip
PairedRollingScalp = _paired("rolling-profile-pairs-scalp", "rolling", 5, (0, 8), False, False,
                             1000, max_trades_per_day=3, strike_offset=0, stop_scale=1.0,
                             fixed_target_r=1.0, **SCALP_HOLD)  # fmt: skip
PairedRollingDay = _paired("rolling-profile-pairs-day", "rolling", 3, (0, 12), False, False, 1000,
                           max_trades_per_day=3, strike_offset=1, stop_scale=1.0,
                           fixed_target_r=3.0)  # fmt: skip
PairedBounceScalp = _paired("sr-bounce-pairs-scalp", "bounce", 5, (0, 8), False, True, 3000,
                            max_trades_per_day=1, strike_offset=0, stop_scale=1.0,
                            fixed_target_r=1.0, **SCALP_HOLD)  # fmt: skip
PairedBreakDay = _paired("sr-break-pairs-day", "break", 5, (), True, False, 3000,
                         last_entry=time(11, 30), max_trades_per_day=1, strike_offset=1,
                         stop_scale=1.5, fixed_target_r=3.0)  # fmt: skip
PAIRED = (PairedNineScalp, PairedNineDay, PairedRollingScalp, PairedRollingDay,
          PairedBounceScalp, PairedBreakDay)  # fmt: skip


# --- the combined finalists (docs/TRADINGVIEW-COMBOS.md), not registered unless one passes ---

COMBO_TFS = (1, 5, 15, 60, 240)  # Flux Charts' intraday rows; a row under the chart's is left out
COMBO_FLUX_WEIGHTS = {1: 1, 5: 1, 15: 2, 60: 2, 240: 2, "D": 3, "W": 4}


class FluxGauge:
    """Flux Charts' trend bias on charts of `minutes` (as tv_combos.flux): its rows from the
    chart's own up, the higher ones built from the chart's candles from 9:30 (finished ones
    only), the day and the week from SPY's finished days; `chart` is the chart's own frame (for
    its swings), `bias` the latest, in percent."""

    def __init__(self, minutes: int) -> None:
        self.minutes = minutes
        self.tfs = [tf for tf in COMBO_TFS if tf >= minutes]
        if any(tf % minutes for tf in self.tfs):
            raise ValueError(f"the bias's rows can't be built from {minutes}-minute candles")
        self.frames = {tf: ind.FluxFrame() for tf in self.tfs}
        self.frames |= {"D": ind.FluxFrame(), "W": ind.FluxFrame()}
        self.chart = self.frames[minutes] if minutes in self.frames else ind.FluxFrame()
        self._forming: dict[int, list[Bar]] = {tf: [] for tf in self.tfs if tf > minutes}
        self.most = sum(COMBO_FLUX_WEIGHTS[k] for k in self.frames) * FLUX_FACTORS
        self.bias = math.nan

    def days(self, daily, day) -> None:
        """The day's and the week's frames from SPY's finished days (and weeks) before `day`."""
        days = daily.before(day)
        at = _at_open(day)
        for b in days:
            self.frames["D"].update(Bar("SPY", at, at, b.open, b.high, b.low, b.close, b.volume))
        weeks: dict = {}
        for b in days:
            if b.day.isocalendar()[:2] != day.isocalendar()[:2]:
                weeks.setdefault(b.day.isocalendar()[:2], []).append(b)
        for _, g in sorted(weeks.items()):
            hi, lo = max(b.high for b in g), min(b.low for b in g)
            self.frames["W"].update(Bar("SPY", at, at, g[0].open, hi, lo, g[-1].close, 0.0))

    def update(self, candle: Bar) -> None:
        local = candle.start.astimezone(ET)
        since = local.hour * 60 + local.minute - 570
        end = candle.end.astimezone(ET)
        for tf, forming in self._forming.items():
            if forming:
                first = forming[0].start.astimezone(ET)
                if first.date() != local.date() or (
                        first.hour * 60 + first.minute - 570) // tf != since // tf:  # fmt: skip
                    self._finish(tf)
            self._forming[tf].append(candle)
            if end.hour * 60 + end.minute >= min(570 + (since // tf + 1) * tf, 960):
                self._finish(tf)
        self.chart.update(candle)
        points = sum(COMBO_FLUX_WEIGHTS[k] * f.score(candle.close) for k, f in self.frames.items())
        self.bias = points / self.most * 100

    def _finish(self, tf: int) -> None:
        g = self._forming[tf]
        self.frames[tf].update(Bar("SPY", g[0].start, g[-1].end, g[0].open,
                                   max(b.high for b in g), min(b.low for b in g), g[-1].close,
                                   sum(b.volume for b in g)))  # fmt: skip
        self._forming[tf] = []


class TvGauges:
    """The seven TradingView readings (tv_combos.TV_FAMILIES) on a strategy's candles, only the
    families asked for: LuxAlgo's 9/21 EMAs, Flux Charts' bias, the thermal map's busiest band,
    the swing profile's POC, the Rolling Candle Profile's and the breakout channels' latest
    signal, and DeMARK's latest 9."""

    FAMILIES = ("lux", "flux", "thermal", "swingpoc", "rolling", "channels", "demark")

    def __init__(self, families: set[str], minutes: int) -> None:
        self.families = families
        self.atr = ind.ATR(14)
        if "lux" in families:
            self.fast, self.slow = ind.EMA(9), ind.EMA(21)
        if "flux" in families:
            self.flux = FluxGauge(minutes)
        if "thermal" in families:
            self.thermal = ind.ThermalMap()
        if "swingpoc" in families:
            self.swing = ind.SwingProfile()
        if "rolling" in families:
            self.profile = ind.RollingCandleProfile()
        if "channels" in families:
            self.channels = ind.BreakoutChannels()
        if "demark" in families:
            self.count = ind.ExhaustionCount()
        nan = math.nan
        self.v = {"lux": nan, "flux": nan, "top": nan, "bottom": nan, "poc": nan,
                  "rolling": 0, "channels": 0, "demark": 0, "close": nan}  # fmt: skip

    def update(self, b: Bar) -> None:
        v, f = self.v, self.families
        a = self.atr.update(b)
        v["close"] = b.close
        if "lux" in f:
            fast, slow = self.fast.update(b.close), self.slow.update(b.close)
            v["lux"] = math.nan if fast is None or slow is None else fast - slow
        if "flux" in f:
            self.flux.update(b)
            v["flux"] = self.flux.bias
        if "thermal" in f:
            band = self.thermal.update(b)
            v["bottom"], v["top"] = (band[0], band[1]) if band else (math.nan, math.nan)
        if "swingpoc" in f:
            self.swing.update(b)
            v["poc"] = math.nan if self.swing.poc is None else self.swing.poc
        if "rolling" in f:
            side = self.profile.update(b)
            if side and self.profile.anchor is not None and a is not None:
                v["rolling"] = side
        if "channels" in f:
            self.channels.update(b)
            if (self.channels.up is None) != (self.channels.down is None):
                v["channels"] = 1 if self.channels.up is not None else -1
        if "demark" in f:
            for ev in self.count.update(b):
                if ev[0] == "setup" and a is not None:
                    v["demark"] = ev[1]

    def states(self, s: int) -> list[bool]:
        """The 14 TradingView readings' states against side `s`, in tv_combos.READINGS' order
        after the paired search's 14; NaN is never true."""
        v = self.v
        above, below = v["close"] > v["top"], v["close"] < v["bottom"]
        return [v["lux"] * s > 0, v["lux"] * s < 0, v["flux"] * s >= 20, v["flux"] * s <= -20,
                *((above, below) if s > 0 else (below, above)),
                (v["close"] - v["poc"]) * s > 0, (v["close"] - v["poc"]) * s < 0,
                v["rolling"] * s > 0, v["rolling"] * s < 0, v["channels"] * s > 0,
                v["channels"] * s < 0, v["demark"] * s > 0, v["demark"] * s < 0]  # fmt: skip


COMBO_SEEDS = {"perfected-9": 1000, "rolling": 1000, "bounce": 3000, "break": 3000, "lux": 400,
               "thermal-bounce": 400, "thermal-break": 400, "swingpoc-break": 1500,
               "flux": 2000, "channels": 1000}  # fmt: skip
GAUGE_SEEDS = {"lux": 400, "flux": 2000, "thermal": 400, "swingpoc": 1500, "rolling": 1000,
               "channels": 1000, "demark": 1000}  # fmt: skip


class _Combo(_Paired):
    """A combined finalist: a TradingView signal (`source`: the paired ones, or "lux",
    "thermal-bounce", "thermal-break", "swingpoc-break", "flux" or "channels") as meant or
    reversed, entered at once or confirmed, only when every reading in `readings`
    (tv_combos.READINGS: the paired search's 14, then the TradingView 14) holds at the entry
    candle; out at its stop, its target, its time limit, 3:45 PM or, with `fade`, the close of
    the first candle on which that reading turns against it."""

    fade = ""  # "ema", "vwap", "rsi", "macd" or "di"

    def _families(self) -> set[str]:
        return {TvGauges.FAMILIES[(r - 14) // 2] for r in self.readings if r >= 14}

    def _start(self) -> None:
        source = self.source
        if source in ("perfected-9", "rolling", "bounce", "break"):
            super()._start()
        else:
            _Tuned._start(self)
            self.gauges = Gauges()
            self._pending, self._entry_now, self._prev = [], None, None
            self._traded_keys, self._key_day, self._chosen_key = set(), None, None
            if source == "lux":
                self.fast, self.slow, self._gap = ind.EMA(9), ind.EMA(21), None
            elif source.startswith("thermal"):
                self.band_map = ind.ThermalMap()
                self.rule = (ThermalBounce if source == "thermal-bounce" else ThermalBreak)()
            elif source == "swingpoc-break":
                self.swing, self.rule = ind.SwingProfile(), SwingPocBreak()
            elif source == "flux":
                self.flux, self._state = FluxGauge(self.s.candle_minutes), 0
            elif source == "channels":
                self.channels = ind.BreakoutChannels()
        self.tv = TvGauges(self._families(), self.s.candle_minutes)
        self._close_before: float | None = None

    def _new_raw(self, candle: Bar, atr: float | None) -> tuple[int | None, int, float] | None:
        """The new ports' (key, side, stop), as tv_combos' runners have them."""
        source, before = self.source, self._close_before
        self._close_before = candle.close
        if source == "lux":
            f, s = self.fast.update(candle.close), self.slow.update(candle.close)
            if f is None or s is None:
                return None
            gap, self._gap = self._gap, f - s
            cross = 0 if gap is None else 1 if f - s > 0 >= gap else -1 if f - s < 0 <= gap else 0
            return (None, cross, candle.close - cross * 1.5 * atr) if cross and atr else None
        found = None
        if source.startswith("thermal"):
            band = self.band_map.update(candle)
            if band is not None and atr and before is not None:
                found = self.rule._signal(candle, before, band[0], band[1], atr)
        elif source == "swingpoc-break":
            poc = self.swing.poc
            self.swing.update(candle)
            if poc is not None and atr and before is not None:
                found = self.rule._signal(candle, before, poc, atr)
        elif source == "flux":
            self.flux.update(candle)
            b = self.flux.bias
            was, self._state = self._state, (1 if b > 50 else -1 if b < -50 else 0)
            if self._state and self._state != was and atr:
                frame = self.flux.chart
                swing = frame.swing_low if self._state > 0 else frame.swing_high
                if swing is not None:
                    found = (self._state, swing - self._state * 0.1 * atr)
        elif source == "channels":
            self.channels.update(candle)
            up, down = self.channels.up, self.channels.down
            if (up is None) != (down is None) and atr:
                side = 1 if up is not None else -1
                found = (side, up - 0.1 * atr if side > 0 else down + 0.1 * atr)
        if found is None or abs(candle.close - found[1]) > 3 * atr:
            return None
        return None, found[0], found[1]

    def _raw(self, candle: Bar, atr: float | None) -> tuple[int | None, int, float] | None:
        self.tv.update(candle)
        if self.source in ("perfected-9", "rolling", "bounce", "break"):
            return super()._raw(candle, atr)
        return self._new_raw(candle, atr)

    def _passes(self, side: int) -> bool:
        states = self.gauges.states(side) + self.tv.states(side)
        return all(states[i] for i in self.readings)

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._seeded != self._day:
            daily = getattr(self.ctx, "daily", None)
            self._seeded = self._day
            self._start()
            if daily is not None and self._day is not None:
                for fl in (getattr(self, "flux", None), getattr(self.tv, "flux", None)):
                    if fl is not None:
                        fl.days(daily, self._day)
                for past in daily.past_candles(self._day, self.s.candle_minutes, self.seed):
                    self._feed(past)
        self._fed = _regular_hours(candle)
        if self._fed:
            self._feed(candle)
        else:
            self._signal = None
            self._entry_now = None

    def manage(self, pos, candle: Bar, snap: Snapshot) -> float | None:
        """With `fade`: out on the close of the first candle its reading turns against it."""
        if not self.fade or not self._fed:
            return None
        r, s = self.gauges.r, pos.direction
        against = {"ema": (r["close"] - r["ema"]) * s < 0, "vwap": (r["close"] - r["vwap"]) * s < 0,
                   "rsi": (r["rsi"] - 50) * s < 0, "macd": r["hist"] * s < 0,
                   "di": (r["pdi"] - r["mdi"]) * s < 0}[self.fade]  # fmt: skip
        return candle.close + s * 1e6 if against else None


def _combo(name: str, source: str, minutes: int, readings: tuple[int, ...], confirm: bool,
           reverse: bool, fade: str = "", **settings) -> type:  # fmt: skip
    """A combined finalist's class: its signal, readings, entry and exits (TunedSettings)."""
    seed = max([COMBO_SEEDS[source]] + [GAUGE_SEEDS[TvGauges.FAMILIES[(r - 14) // 2]]
                                        for r in readings if r >= 14])  # fmt: skip
    if minutes == 1 and (source == "flux" or any(r in (16, 17) for r in readings)):
        seed = 10000  # the 4-hour row needs weeks of 1-minute candles

    def __init__(self, s: TunedSettings | None = None, name: str = name):
        _Paired.__init__(self, s or TunedSettings(candle_minutes=minutes, **settings), name)

    attrs = {"source": source, "readings": readings, "confirm": confirm, "reverse": reverse,
             "seed": seed, "fade": fade, "__init__": __init__}  # fmt: skip
    return type(name.title().replace("-", ""), (_Combo,), attrs)


_NO_TARGET = 100.0  # a target this many R away: out at the stop, a fade or 3:45 PM
_MORNING = {"last_entry": time(11, 30)}


def _scalp(minutes: int) -> dict:
    return {"max_hold": timedelta(minutes=minutes), "style": "scalp"}


# Readings by number (tv_combos.READINGS): 0 ADX strong with it, 2 RSI with it, 4 EMA with it,
# 8 MACD with it, 9 MACD against it, 12 trending; 14 LuxAlgo's EMAs with it, 17 Flux's bias
# against it, 18/19 the thermal band with/against, 21 the swing POC against, 22/23 the rolling
# profile's latest with/against, 24/25 the channels' latest with/against, 27 DeMARK's latest 9
# against it.
COMBOS = (
    _combo("exhaustion-9-combo-scalp", "perfected-9", 1, (17, 21), True, False, **_MORNING,
           max_trades_per_day=3, strike_offset=1, stop_scale=1.0, fixed_target_r=1.0,
           **_scalp(15)),
    _combo("exhaustion-9-combo-day", "perfected-9", 5, (8, 25), False, True,
           max_trades_per_day=3, strike_offset=1, stop_scale=1.0, fixed_target_r=3.0),
    _combo("rolling-profile-combo-scalp", "rolling", 5, (12, 17), False, False,
           max_trades_per_day=3, strike_offset=1, stop_scale=1.0, fixed_target_r=1.0,
           **_scalp(15)),
    _combo("sr-break-combo-scalp", "break", 5, (12, 18), True, False, **_MORNING,
           max_trades_per_day=3, strike_offset=1, stop_scale=0.5, fixed_target_r=0.5,
           **_scalp(30)),
    _combo("sr-break-combo-day", "break", 5, (14,), True, False, **_MORNING,
           max_trades_per_day=1, strike_offset=1, stop_scale=1.5, fixed_target_r=3.0),
    _combo("lux-ema-cross-combo-scalp", "lux", 15, (), True, False, **_MORNING,
           max_trades_per_day=1, strike_offset=1, stop_scale=1.0, fixed_target_r=1.0,
           **_scalp(15)),
    _combo("lux-ema-cross-combo-day", "lux", 3, (12, 25), False, False, fade="vwap", **_MORNING,
           max_trades_per_day=1, strike_offset=1, stop_scale=1.5, fixed_target_r=_NO_TARGET),
    _combo("thermal-combo-scalp", "thermal-bounce", 3, (23, 27), False, True,
           max_trades_per_day=1, strike_offset=1, stop_scale=1.0, fixed_target_r=1.0,
           **_scalp(30)),
    _combo("thermal-combo-day", "thermal-bounce", 1, (0, 22), False, True,
           max_trades_per_day=3, strike_offset=1, stop_scale=1.5, fixed_target_r=_NO_TARGET),
    _combo("swing-poc-combo-scalp", "swingpoc-break", 15, (2,), False, False,
           max_trades_per_day=3, strike_offset=1, stop_scale=1.0, fixed_target_r=0.5,
           **_scalp(5)),
    _combo("swing-poc-combo-day", "swingpoc-break", 1, (9, 27), True, True,
           max_trades_per_day=1, strike_offset=1, stop_scale=1.5, fixed_target_r=_NO_TARGET),
    _combo("flux-bias-combo-scalp", "flux", 1, (22, 24), False, False,
           max_trades_per_day=1, strike_offset=0, stop_scale=0.5, fixed_target_r=1.0,
           **_scalp(30)),
    _combo("flux-bias-combo-day", "flux", 1, (4, 21), False, True,
           max_trades_per_day=3, strike_offset=0, stop_scale=1.0, fixed_target_r=2.0),
    _combo("breakout-channels-combo-scalp", "channels", 1, (18, 23), True, False,
           max_trades_per_day=1, strike_offset=0, stop_scale=1.0, fixed_target_r=1.0,
           **_scalp(5)),
    _combo("breakout-channels-combo-day", "channels", 1, (14, 19), True, False,
           max_trades_per_day=3, strike_offset=0, stop_scale=1.0, fixed_target_r=_NO_TARGET),
)  # fmt: skip
