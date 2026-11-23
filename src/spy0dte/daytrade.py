"""Day trades: fewer, bigger trades held for up to hours, instead of minutes.

Scalps take many small moves with tight targets. Day trades wait for one of the day's big
moves, with a wider stop and a far-off target, and let a trailing stop decide when to get
out: it follows SPY as the trade works and locks in profit, so a winner can run while a
reversal still ends the trade. Each is based on published research or a long-standing
trading rule, adapted to what this bot knows (it starts fresh each morning, so nothing
here uses yesterday's prices):

- orb-day: the direction of the first 5 minutes, held for the day. From Zarattini & Aziz
  (2023), "Can Day Trading Really Be Profitable?", tested on QQQ 2016-2023.
- trend-pullback: in a strong trend (ADX), buy the pullback to the 20 EMA. Linda
  Raschke's "Holy Grail" setup, from Street Smarts (Raschke & Connors, 1995).
- power-hour: the first half hour's direction tends to return late in the day. From Gao,
  Han, Li & Zhou (2018), "Market Intraday Momentum", tested on SPY 1993-2013.
- orb-30-day (defined in strategies.py): the 30-minute opening range breakout, held for
  the day. Toby Crabel's opening range breakout (1990), a day-trading staple.
- vwap-trend-day: hold calls above VWAP and puts below it, switching on a cross. From
  Zarattini & Aziz (2023), "Volume Weighted Average Price (VWAP): The Holy Grail for Day
  Trading Systems", tested on QQQ.
- news-mood: trade the direction of the pre-market news headlines (headlines.py) once the
  market agrees. Media pessimism predicting market moves is documented (Tetlock, 2007),
  but the effect is small and this version is this bot's own, so it's the least proven.

The research traded shares, not same-day options, and usually ignored spreads, so these
are starting points to test, not proven edges.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time, timedelta

from spy0dte import indicators as ind
from spy0dte.models import ET, Bar
from spy0dte.orb import OpeningRangeBreakout, OrbSettings
from spy0dte.strategy import OptionScalper, ScalperSettings, Setup, Snapshot


@dataclass(frozen=True, slots=True)
class DayTradeSettings(ScalperSettings):
    style: str = "day"
    candle_minutes: int = 5  # day traders read 5-minute candles; 1-minute ones are noise here
    max_hold: timedelta = timedelta(hours=6)  # in practice, until the 3:45 PM flatten
    max_trades_per_day: int = 2
    cooldown_candles: int = 1
    target_r: float = 10.0  # far off: the trailing stop, not the target, ends most trades
    trail_r: float = 1.5  # break-even once 1.5x the risk in profit, then follow SPY
    stop_buffer_atr: float = 0.1


# --- first 5 minutes' direction, held for the day ---


@dataclass(frozen=True, slots=True)
class OrbDaySettings(OrbSettings):
    style: str = "day"
    range_minutes: int = 5
    first_entry: time = time(9, 35)
    last_entry: time = time(9, 36)  # only the signal right after the opening range
    max_hold: timedelta = timedelta(hours=7)
    max_trades_per_day: int = 1
    target_r: float = 10.0  # the paper's target: 10x the risk, or else the close
    trail_r: float = 2.0  # loose: the paper held to the close, relying on a few big winners


class OrbDay(OpeningRangeBreakout):
    """If the first 5 minutes closed up, buy a call; down, a put. The stop goes at the other
    end of the 5-minute range. Held until the trailing stop, the 10x target, or the close.

    Candles are 1 minute so the entry comes right at 9:35, as in the paper.
    """

    s: OrbDaySettings

    def __init__(self, settings: OrbDaySettings | None = None, name: str = "orb-day") -> None:
        super().__init__(settings or OrbDaySettings(), name)

    def new_day(self) -> None:
        super().new_day()
        self._range_open: float | None = None

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._in_range(candle) and self._range_open is None:
            self._range_open = candle.open
        super().observe(candle, snap)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if not self._in_range(candle) or self._range_open is None:
            return None
        end = candle.end.astimezone(ET)
        opening = end.replace(hour=9, minute=30, second=0, microsecond=0)
        if end != opening + timedelta(minutes=self.s.range_minutes):
            return None  # not the range's last candle
        assert self._high is not None and self._low is not None
        direction = first_candle_direction(self._range_open, candle.close)
        if not direction:
            return None
        stop = self._low if direction > 0 else self._high
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)


def first_candle_direction(opened: float, close: float) -> int:
    """+1 if the opening range closed up, -1 if down, 0 if flat."""
    return (close > opened) - (close < opened)


# --- the "Holy Grail": pullback to the 20 EMA in a strong trend ---


@dataclass(frozen=True, slots=True)
class TrendPullbackSettings(DayTradeSettings):
    ema_slow: int = 20  # the pullback line
    # ADX is usually 14 candles, but the bot starts fresh each morning, and ADX needs about
    # twice its period to be ready: 7 five-minute candles makes it ready by about 10:40.
    adx_period: int = 7
    min_adx: float = 30.0
    first_entry: time = time(10, 0)
    last_entry: time = time(14, 0)
    swing_candles: int = 3  # the stop goes past the pullback's low (or high)


def holy_grail(
    prev: Bar,
    cur: Bar,
    ema: float,
    vwap: float,
    adx: float,
    plus_di: float,
    minus_di: float,
    min_adx: float,
) -> int:
    """In a strong trend, a candle pulled back to the EMA, and the next closes past its high
    (low, for a downtrend), resuming the trend."""
    if adx < min_adx:
        return 0
    touched, resumed = prev.low <= ema < cur.close, cur.close > prev.high
    if plus_di > minus_di and cur.close > vwap and touched and resumed:
        return 1
    touched, resumed = prev.high >= ema > cur.close, cur.close < prev.low
    if minus_di > plus_di and cur.close < vwap and touched and resumed:
        return -1
    return 0


class TrendPullback(OptionScalper):
    """Linda Raschke's "Holy Grail": when ADX says the trend is strong, the first pullback
    to the 20 EMA tends to be bought (or sold), and the trend resumes."""

    s: TrendPullbackSettings

    def __init__(self, settings: TrendPullbackSettings | None = None, name: str = "trend-pullback"):
        super().__init__(settings or TrendPullbackSettings(), name)
        self.adx = ind.ADX(self.s.adx_period)

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        self.adx.update(candle)

    def ready(self, snap: Snapshot) -> bool:
        return super().ready(snap) and self.adx.value is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        assert self.adx.value is not None
        adx, plus_di, minus_di = self.adx.value
        direction = holy_grail(
            prev, candle, snap.ema_slow, snap.vwap, adx, plus_di, minus_di, self.s.min_adx
        )
        if not direction:
            return None
        n, buffer = self.s.swing_candles, self.s.stop_buffer_atr * snap.atr
        stop = self.swing_low(n) - buffer if direction > 0 else self.swing_high(n) + buffer
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)


# --- intraday momentum into the close ---


@dataclass(frozen=True, slots=True)
class PowerHourSettings(DayTradeSettings):
    # The paper traded the last half hour, 3:30-4:00; this bot stops entering at 3:30 and
    # flattens at 3:45, so it enters at 3:00 and holds until the flatten.
    first_entry: time = time(15, 0)
    last_entry: time = time(15, 0)
    max_hold: timedelta = timedelta(minutes=50)
    max_trades_per_day: int = 1
    min_move_pct: float = 0.1  # skip days whose first half hour moved less than this %
    # The paper found the half hour before the final one predicts it too; require it to
    # agree with the morning for a stronger signal.
    need_afternoon_agreement: bool = True
    stop_atr: float = 1.0
    trail_r: float = 1.0


def intraday_momentum(morning_move: float, afternoon_move: float | None, min_move: float) -> int:
    """The first half hour's direction, if it moved at least `min_move` (in dollars), and
    if `afternoon_move` is given, only when the afternoon moved the same way."""
    if abs(morning_move) < min_move or morning_move == 0:
        return 0
    direction = 1 if morning_move > 0 else -1
    if afternoon_move is not None and afternoon_move * direction <= 0:
        return 0
    return direction


class PowerHour(OptionScalper):
    """SPY's 9:30-10:00 direction predicts its direction into the close: at 3 PM, buy a call
    after an up morning (a put after a down one), if 2:30-3:00 agrees, and hold to the
    flatten.

    The paper measured the first half hour from the previous day's close, including the
    overnight gap; this uses today's open, since the bot starts fresh each morning.
    """

    s: PowerHourSettings

    def __init__(self, settings: PowerHourSettings | None = None, name: str = "power-hour"):
        super().__init__(settings or PowerHourSettings(), name)
        self.new_day()

    def new_day(self) -> None:
        self._morning_move: float | None = None
        self._price_at_230: float | None = None

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        end = candle.end.astimezone(ET).time()
        if end == time(10, 0) and self._day_open is not None:
            self._morning_move = candle.close - self._day_open
        elif end == time(14, 30):
            self._price_at_230 = candle.close

    def ready(self, snap: Snapshot) -> bool:
        return snap.atr is not None and snap.vwap is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if candle.end.astimezone(ET).time() != self.s.first_entry or self._morning_move is None:
            return None
        afternoon = None
        if self.s.need_afternoon_agreement:
            if self._price_at_230 is None:
                return None
            afternoon = candle.close - self._price_at_230
        min_move = self.s.min_move_pct / 100 * candle.close
        direction = intraday_momentum(self._morning_move, afternoon, min_move)
        if not direction:
            return None
        stop = candle.close - direction * self.s.stop_atr * snap.atr
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)


# --- the pre-market news mood ---


@dataclass(frozen=True, slots=True)
class NewsMoodSettings(DayTradeSettings):
    first_entry: time = time(9, 45)
    last_entry: time = time(10, 30)
    max_trades_per_day: int = 1
    min_mood: float = 0.25  # how one-sided the pre-market headlines must be, 0 to 1


def news_mood_signal(
    mood: float | None, min_mood: float, close: float, vwap: float, day_open: float
) -> int:
    """The pre-market news leans one way, and SPY agrees: it's on that side of both VWAP and
    the day's open."""
    if mood is None or abs(mood) < min_mood:
        return 0
    if mood > 0 and close > vwap and close > day_open:
        return 1
    if mood < 0 and close < vwap and close < day_open:
        return -1
    return 0


class NewsMood(OptionScalper):
    """If the headlines from the previous close to the open lean bullish, and between 9:45
    and 10:30 SPY is above VWAP and its open, buy a call (bearish: the mirror image, a put).
    The stop goes past the day's low (high) so far. Held behind a trailing stop."""

    s: NewsMoodSettings

    def __init__(self, settings: NewsMoodSettings | None = None, name: str = "news-mood"):
        super().__init__(settings or NewsMoodSettings(), name)

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None  # the 5-minute ATR isn't ready this early

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        mood = self.ctx.premarket_mood() if self.ctx else None
        direction = news_mood_signal(
            mood.score if mood else None,
            self.s.min_mood,
            candle.close,
            snap.vwap,
            self._day_open or candle.open,
        )
        if not direction:
            return None
        n = len(self.recent)
        stop = self.swing_low(n) if direction > 0 else self.swing_high(n)
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)


# --- VWAP trend: be on the side of VWAP the market is on ---


@dataclass(frozen=True, slots=True)
class VwapTrendDaySettings(DayTradeSettings):
    first_entry: time = time(10, 0)
    last_entry: time = time(15, 0)
    max_trades_per_day: int = 4
    cooldown_candles: int = 0
    atr_period: int = 6  # ready by 10 AM on 5-minute candles
    min_distance_atr: float = 0.1  # a close must clear VWAP by this much to count
    trail_r: float = 0.0  # the stop follows VWAP instead
    target_r: float = 50.0  # no target: held until SPY crosses back through VWAP


def vwap_cross(
    prev_close: float, prev_vwap: float, close: float, vwap: float, min_distance: float
) -> int:
    """A 5-minute close clearly across VWAP after one on the other side."""
    if prev_close <= prev_vwap and close > vwap + min_distance:
        return 1
    if prev_close >= prev_vwap and close < vwap - min_distance:
        return -1
    return 0


class VwapTrendDay(OptionScalper):
    """Zarattini & Aziz (2023), "Volume Weighted Average Price (VWAP): The Holy Grail for
    Day Trading Systems": hold calls while SPY is above VWAP and puts while it's below,
    switching when it crosses. They report strong results on QQQ; it trades often on
    choppy days, and each switch pays the option spread and fees, so it needs trend days."""

    s: VwapTrendDaySettings

    def __init__(self, settings: VwapTrendDaySettings | None = None, name: str = "vwap-trend-day"):
        super().__init__(settings or VwapTrendDaySettings(), name)
        self._prev_vwap: float | None = None
        self._vwap: float | None = None

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        self._prev_vwap, self._vwap = self._vwap, snap.vwap

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None and snap.atr is not None and self._prev_vwap is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        gap = self.s.min_distance_atr * snap.atr
        direction = vwap_cross(prev.close, self._prev_vwap, candle.close, snap.vwap, gap)
        if not direction:
            return None
        stop = snap.vwap - direction * gap
        return self.reward_multiple(direction, candle.close, stop, self.s.target_r)

    def manage(self, pos, candle: Bar, snap: Snapshot) -> float | None:
        if snap.vwap is None or snap.atr is None:
            return None
        return snap.vwap - pos.direction * self.s.min_distance_atr * snap.atr
