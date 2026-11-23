"""Dean's Strategy (2026-11-07, the owner's): one trade a day, entered only from 9:45 to
11:00 AM, risking the same amount every day at 1 : 2, on a combination of two or three basic
indicators confirming each other.

The owner asked for it in these words: "I want it to make one trade every day only between
9:45 and 11:00. It'll risk the same amount every day. It'll have a 1:2 risk to reward. I want
you to experiment with 2 or 3 indicators at a time in a combination, also for confirmations
with each other. Just use the basic indicators mixing different parameters of each indicator
and try to come up with the strategy that has the most green days per month and using the
data we have from thetadata."

How it trades:
- **The entry:** a trigger (one indicator's event, such as the 9 EMA crossing the 21, on the
  candle that just closed) in a direction, with one or two other indicators' readings agreeing
  (such as RSI over 50 and SPY above VWAP); or, with no trigger, the first candle on which all
  of them agree. Only on a candle closing from 9:45 up to 11:00, and once a day.
- **The same risk every day:** one contract, out once its bid is `stop` dollars under what was
  paid (a $0.50 stop risks $50 a contract), whatever SPY is doing.
- **1 : 2:** the target is twice the stop: out once its bid is 2 x `stop` over what was paid.
  Neither by 3:45 PM, the bot sells it then, as it does every position.

Every reading comes from indicators.py's own indicators, started fresh each morning on the
day's own candles as the live bot does (and the 30-minute trend seeded from the days before,
as every strategy's is), so the search that chose the combination (deans_search.py) and the
strategy read the same numbers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time, timedelta

from spy0dte.indicators import (
    ADX,
    CCI,
    EMA,
    MACD,
    RSI,
    VWAP,
    Bollinger,
    CandleBuilder,
    Stochastic,
    TrendTracker,
)
from spy0dte.models import Bar
from spy0dte.strategy import OptionScalper, ScalperSettings, Setup, Snapshot

WINDOW = (time(9, 45), time(11, 0))  # entries on candles closing from 9:45 up to 11:00
FAR = 1000.0  # SPY dollars: the stop and target in SPY's terms, never reached

# What each indicator can be read as. A state holds while it's true (+1 for calls, -1 for puts,
# 0 neither); an event happens on the candle that just closed. The strength readings
# (`UNSIGNED`) say only that a trend is strong, either way: 1 or 0.
STATES = {
    "ema": ("above",),
    "price-ema": ("above",),
    "rsi": ("over-50", "over-55"),
    "macd": ("over-signal", "over-zero"),
    "bollinger": ("over-middle",),
    "stochastic": ("k-over-d",),
    "vwap": ("above",),
    "adx": ("di", "over-20", "over-25"),
    "cci": ("over-zero",),
    "trend": ("trend",),
}
EVENTS = {
    "ema": ("cross",),
    "price-ema": ("cross",),
    "rsi": ("cross-50", "out-of-30", "out-of-20", "through-60"),
    "macd": ("cross-signal", "cross-zero"),
    "bollinger": ("break-out", "back-in"),
    "stochastic": ("cross", "cross-in-zone"),
    "vwap": ("cross",),
    "adx": ("di-cross",),
    "cci": ("break-100", "back-from-100"),
}
UNSIGNED = {"over-20", "over-25"}


@dataclass(frozen=True)
class Part:
    """One indicator, with its settings, on `tf`-minute candles, read as `how`."""

    name: str
    tf: int
    settings: tuple = ()
    how: str = ""

    @property
    def gauge(self) -> tuple:
        return (self.name, self.tf, self.settings)

    @property
    def is_event(self) -> bool:
        return self.how in EVENTS.get(self.name, ())

    def label(self) -> str:
        settings = ",".join(f"{s:g}" for s in self.settings)
        made = f"{self.name}({settings})" if settings else self.name
        return f"{made} {self.how} on {self.tf}-minute candles"


def _sign(x: float) -> int:
    return 1 if x > 0 else -1 if x < 0 else 0


def _crossed(prev: float | None, now: float | None, level: float = 0.0) -> int:
    """+1 where a reading rose through `level` on this candle, -1 where it fell through."""
    if prev is None or now is None:
        return 0
    if prev <= level < now:
        return 1
    if prev >= level > now:
        return -1
    return 0


class Gauge:
    """One indicator on its own candles, read after each 1-minute candle."""

    def __init__(self, name: str, tf: int, settings: tuple) -> None:
        self.name, self.tf, self.settings = name, tf, settings
        self.candles = CandleBuilder(tf)
        self.closed = False  # whether the last 1-minute candle closed one of this gauge's
        self.prev: tuple | None = None
        self.now: tuple | None = None
        s = settings
        if name == "ema":
            self._made = (EMA(int(s[0])), EMA(int(s[1])))
        elif name == "price-ema":
            self._made = EMA(int(s[0]))
        elif name == "rsi":
            self._made = RSI(int(s[0]))
        elif name == "macd":
            self._made = MACD(int(s[0]), int(s[1]), int(s[2]))
        elif name == "bollinger":
            self._made = Bollinger(int(s[0]), float(s[1]))
        elif name == "stochastic":
            self._made = Stochastic(int(s[0]), 3, 3)
        elif name == "vwap":
            self._made = VWAP()
        elif name == "adx":
            self._made = ADX(int(s[0]))
        elif name == "cci":
            self._made = CCI(int(s[0]))
        elif name == "trend":
            self._made = TrendTracker()
        else:
            raise ValueError(name)

    def seed(self, closes: list[float]) -> None:
        """The 30-minute trend's start: earlier days' 30-minute closes, oldest first."""
        if self.name == "trend":
            self._made.seed(closes)

    def update(self, bar: Bar) -> None:
        if self.name == "trend":  # it builds its own 30-minute candles
            self._made.update(bar)
            self.closed = True
            self.prev, self.now = self.now, (self._made.trend(bar.close),)
            return
        candle = self.candles.add(bar)
        self.closed = candle is not None
        if candle is None:
            return
        self.prev, self.now = self.now, self._value(candle)

    def _value(self, c: Bar) -> tuple | None:
        made, name = self._made, self.name
        if name == "ema":
            fast, slow = made[0].update(c.close), made[1].update(c.close)
            return None if fast is None or slow is None else (fast - slow,)
        if name == "price-ema":
            e = made.update(c.close)
            return None if e is None else (c.close - e,)
        if name == "rsi":
            r = made.update(c.close)
            return None if r is None else (r,)
        if name == "macd":
            v = made.update(c.close)
            return None if v is None else (v[0] - v[1], v[0])
        if name == "bollinger":
            v = made.update(c.close)
            return None if v is None else (c.close, *v)  # close, middle, upper, lower
        if name == "stochastic":
            v = made.update(c)
            return None if v is None else (v[0] - v[1], v[0])
        if name == "vwap":
            v = made.update(c)
            return None if v is None else (c.close - v,)
        if name == "adx":
            v = made.update(c)
            return None if v is None else (v[1] - v[2], v[0])
        if name == "cci":
            v = made.update(c)
            return None if v is None else (v,)
        raise ValueError(name)

    def read(self, how: str) -> int:
        """The reading `how` after the latest 1-minute candle: a state as it stands, an event
        only on the candle that closed one of this gauge's."""
        now, prev = self.now, self.prev
        if now is None:
            return 0
        if how in EVENTS.get(self.name, ()):
            if not self.closed or prev is None:
                return 0
            return self._event(how, prev, now)
        return self._state(how, now)

    def _state(self, how: str, v: tuple) -> int:
        name = self.name
        if name in ("ema", "price-ema", "vwap") or how in ("over-signal", "di", "k-over-d"):
            return _sign(v[0])
        if how == "trend":
            return int(v[0])
        if how == "over-zero":
            return _sign(v[1]) if name == "macd" else _sign(v[0])
        if how == "over-50":
            return _sign(v[0] - 50)
        if how == "over-55":
            return 1 if v[0] > 55 else -1 if v[0] < 45 else 0
        if how == "over-middle":
            return _sign(v[0] - v[1])
        if how in ("over-20", "over-25"):
            return int(v[1] > (20 if how == "over-20" else 25))
        raise ValueError(how)

    def _event(self, how: str, p: tuple, v: tuple) -> int:
        if how in ("cross", "cross-signal", "di-cross"):
            return _crossed(p[0], v[0])
        if how == "cross-zero":
            return _crossed(p[1], v[1])
        if how == "cross-50":
            return _crossed(p[0], v[0], 50)
        if how in ("out-of-30", "out-of-20"):
            low = 30 if how == "out-of-30" else 20
            return 1 if _crossed(p[0], v[0], low) == 1 else (
                -1 if _crossed(p[0], v[0], 100 - low) == -1 else 0)  # fmt: skip
        if how == "through-60":
            return 1 if _crossed(p[0], v[0], 60) == 1 else (
                -1 if _crossed(p[0], v[0], 40) == -1 else 0)  # fmt: skip
        if how == "cross-in-zone":
            crossed = _crossed(p[0], v[0])
            if crossed == 1 and p[1] < 20:
                return 1
            if crossed == -1 and p[1] > 80:
                return -1
            return 0
        if how == "break-out":  # (close, middle, upper, lower)
            if p[0] <= p[2] and v[0] > v[2]:
                return 1
            if p[0] >= p[3] and v[0] < v[3]:
                return -1
            return 0
        if how == "back-in":
            if p[0] < p[3] and v[0] >= v[3]:
                return 1
            if p[0] > p[2] and v[0] <= v[2]:
                return -1
            return 0
        if how == "break-100":
            return 1 if _crossed(p[0], v[0], 100) == 1 else (
                -1 if _crossed(p[0], v[0], -100) == -1 else 0)  # fmt: skip
        if how == "back-from-100":
            return 1 if _crossed(p[0], v[0], -100) == 1 else (
                -1 if _crossed(p[0], v[0], 100) == -1 else 0)  # fmt: skip
        raise ValueError(how)


def agrees(reading: int, part: Part, direction: int) -> bool:
    """Whether a confirmation's reading agrees with a trade in `direction`."""
    return reading == 1 if part.how in UNSIGNED else reading == direction


@dataclass(frozen=True)
class Rule:
    """A trigger (None: the first candle on which every confirmation agrees) and the readings
    that must agree with it."""

    trigger: Part | None
    confirms: tuple[Part, ...]

    def parts(self) -> tuple[Part, ...]:
        return ((self.trigger,) if self.trigger else ()) + self.confirms

    def label(self) -> str:
        agree = " and ".join(p.label() for p in self.confirms)
        if self.trigger is None:
            return f"the first candle where {agree} all agree"
        return f"{self.trigger.label()}, with {agree} agreeing"


class Reader:
    """A rule's indicators, fed 1-minute candles; `direction` says after each one whether the
    rule enters, and which way."""

    def __init__(self, rule: Rule) -> None:
        self.rule = rule
        self.gauges = {p.gauge: Gauge(*p.gauge) for p in rule.parts()}

    def seed(self, closes: list[float]) -> None:
        for g in self.gauges.values():
            g.seed(closes)

    def update(self, bar: Bar) -> None:
        for g in self.gauges.values():
            g.update(bar)

    def direction(self) -> int:
        trigger = self.rule.trigger
        if trigger is not None:
            direction = self.gauges[trigger.gauge].read(trigger.how)
        else:
            signed = {self.gauges[p.gauge].read(p.how) for p in self.rule.confirms
                      if p.how not in UNSIGNED}  # fmt: skip
            direction = signed.pop() if len(signed) == 1 else 0
        if not direction:
            return 0
        for p in self.rule.confirms:
            if not agrees(self.gauges[p.gauge].read(p.how), p, direction):
                return 0
        return direction


@dataclass(frozen=True, slots=True)
class DeansSettings(ScalperSettings):
    style: str = "day"
    entry_windows: tuple[tuple[time, time], ...] = (WINDOW,)
    max_trades_per_day: int = 1
    max_hold: timedelta = timedelta(hours=7)  # held until 3:45 PM if neither is reached
    qty: int = 1
    rule: Rule = field(default_factory=lambda: Rule(None, ()))


class DeansStrategy(OptionScalper):
    """Dean's Strategy: one trade a day from 9:45 to 11:00 AM, when its indicators agree; out at
    a fixed loss in dollars or twice that in profit, else at 3:45 PM."""

    def __init__(self, settings: DeansSettings | None = None, name: str = "deans-strategy"):
        super().__init__(settings or DeansSettings(), name=name)
        self._reader: Reader | None = None
        self._read_day = None

    def ready(self, snap: Snapshot) -> bool:
        return True  # its own indicators say when they're ready

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._read_day != self._day or self._reader is None:
            self._read_day = self._day
            self._reader = Reader(self.s.rule)
            daily = getattr(getattr(self, "ctx", None), "daily", None)
            self._reader.seed(daily.half_hour_closes(self._day, 40) if daily and self._day
                              else [])  # fmt: skip
        self._reader.update(candle)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        direction = self._reader.direction() if self._reader else 0
        if not direction:
            return None
        return Setup(direction, candle.close - direction * FAR, candle.close + direction * FAR)


# The rule its search chose (deans_search.py, 2026-11-07; The One's idea 5, `DEANS_STRATEGY`):
# the stochastic (14) crossing on 1-minute candles, with the 20 EMA on the 50's side and RSI (7)
# on 50's side on 5-minute candles agreeing; $1 in the money, out at $1.00 lost or $2.00 made.
CHOSEN = Rule(
    Part("stochastic", 1, (14,), "cross"),
    (Part("ema", 1, (20, 50), "above"), Part("rsi", 5, (7,), "over-50")),
)


def deans_strategy() -> DeansStrategy:
    """Dean's Strategy as it trades."""
    return DeansStrategy(DeansSettings(rule=CHOSEN, strike_offset=1, premium_stop_dollars=1.0,
                                       premium_target_dollars=2.0))  # fmt: skip
