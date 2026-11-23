"""Sudden moves ("shocks"), traded by whether news explains them.

Research on stock prices found that big moves with news behind them tend to keep going,
while big moves without news tend to reverse (Chan, 2003, "Stock price reaction to news
and no-news: drift and reversal after headlines", Journal of Financial Economics). That
was individual stocks over weeks; applying it to SPY within the day is this bot's own
experiment.

A shock is a 5-minute candle that moves SPY at least 0.25% and at least twice its typical
candle (ATR). The strategies wait one more candle, then look at the market headlines the
bot has collected since 15 minutes before the shock (headlines.py; the live bot also
fetches fresh ones the moment it sees a sharp move, see moves.py):

- shock-follow: with news, trade in the shock's direction, if the next candle holds it.
- shock-fade: without news, trade the other way, if the next candle stops extending.

Free news feeds lag, so a headline can arrive after the decision; some "no news" shocks
really had news. Judge them on many trades.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import time, timedelta

from spy0dte.daytrade import DayTradeSettings
from spy0dte.headlines import HeadlineStore
from spy0dte.models import ET, Bar
from spy0dte.strategy import UNDERLYING, OptionScalper, ScalperSettings, Setup, Snapshot

log = logging.getLogger(__name__)


def shock_direction(candle: Bar, atr: float | None, min_pct: float, min_atr: float) -> int:
    """+1 for a sudden rise, -1 for a sudden drop, 0 for an ordinary candle."""
    move = candle.close - candle.open
    if abs(move) / candle.open * 100 < min_pct:
        return 0
    if atr is not None and abs(move) < min_atr * atr:
        return 0
    return 1 if move > 0 else -1


def news_since(headlines: HeadlineStore, since, now) -> list:
    """Market headlines published since `since` that the bot knew about by `now`."""
    return [h for h in headlines.known(now) if h.published >= since]


class _ShockStrategy(OptionScalper):
    """Shared: spot shocks and decide one candle later, knowing whether news came out."""

    def new_day(self) -> None:
        self._shock: Bar | None = None
        self._shock_dir = 0
        self._shock_new = False

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._shock is not None and candle.start > self._shock.end:
            self._shock = None  # too late to act on it
        direction = shock_direction(candle, snap.atr, self.s.min_move_pct, self.s.min_move_atr)
        if direction and (self._shock is None or candle.start > self._shock.end):
            self._shock, self._shock_dir = candle, direction
            self._shock_new = True
        else:
            self._shock_new = False

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None

    def _pending_shock(self, candle: Bar) -> Bar | None:
        """The shock the candle just after it is deciding on, if any."""
        shock = self._shock
        if shock is None or self._shock_new or candle.start != shock.end:
            return None
        return shock

    def _had_news(self, shock: Bar, candle: Bar) -> bool:
        if self.ctx is None:
            return False
        since = shock.start - self.s.news_window
        return bool(news_since(self.ctx.headlines, since, candle.end))


@dataclass(frozen=True, slots=True)
class ShockFollowSettings(DayTradeSettings):
    first_entry: time = time(9, 45)
    last_entry: time = time(15, 0)
    atr_period: int = 6
    max_trades_per_day: int = 2
    min_move_pct: float = 0.25
    min_move_atr: float = 2.0
    news_window: timedelta = timedelta(minutes=15)


class ShockFollow(_ShockStrategy):
    s: ShockFollowSettings

    def __init__(self, settings: ShockFollowSettings | None = None, name: str = "shock-follow"):
        super().__init__(settings or ShockFollowSettings(), name)
        self.new_day()

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        shock = self._pending_shock(candle)
        if shock is None or not self._had_news(shock, candle):
            return None
        direction = self._shock_dir
        middle = (shock.open + shock.close) / 2
        if (candle.close - middle) * direction <= 0:
            return None  # the next candle gave back half the move: not holding
        return self.reward_multiple(direction, candle.close, middle, self.s.target_r)


@dataclass(frozen=True, slots=True)
class ShockFadeSettings(ScalperSettings):
    candle_minutes: int = 5
    atr_period: int = 6
    first_entry: time = time(9, 45)
    last_entry: time = time(15, 0)
    max_hold: timedelta = timedelta(minutes=30)
    max_trades_per_day: int = 2
    min_move_pct: float = 0.25
    min_move_atr: float = 2.0
    news_window: timedelta = timedelta(minutes=15)
    stop_buffer_pct: float = 0.05  # past the shock's extreme


class ShockFade(_ShockStrategy):
    s: ShockFadeSettings

    def __init__(self, settings: ShockFadeSettings | None = None, name: str = "shock-fade"):
        super().__init__(settings or ShockFadeSettings(), name)
        self.new_day()

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        shock = self._pending_shock(candle)
        if shock is None or self._had_news(shock, candle):
            return None
        up = self._shock_dir > 0
        if (candle.close >= shock.close) if up else (candle.close <= shock.close):
            return None  # still extending: don't stand in front of it
        buffer = shock.close * self.s.stop_buffer_pct / 100
        stop = shock.high + buffer if up else shock.low - buffer
        direction = -self._shock_dir
        if (shock.open - candle.close) * direction <= 0:
            return None  # already back where it started
        return Setup(direction, stop, shock.open)  # target: back to where the shock began


# --- catching a sharp move sooner (docs/EARLY-MOVES.md) ---


@dataclass(frozen=True, slots=True)
class EarlyMoveSettings(ScalperSettings):
    first_entry: time = time(9, 31)
    last_entry: time = time(15, 0)
    max_trades_per_day: int = 3
    max_hold: timedelta = timedelta(minutes=10)
    cooldown_candles: int = 0  # the move's own 15 minutes keep them apart
    min_move_pct: float = 0.20
    move_window: timedelta = timedelta(minutes=3)
    move_cooldown: timedelta = timedelta(minutes=15)
    target_r: float = 1.0


class _EarlyMove(OptionScalper):
    """SPY moving at least 0.20% within 3 minutes (moves.MoveWatcher, regular hours only):
    trade with it, the stop where half the move is given back, the target 1 times that, out
    after 10 minutes. `every_bar`: decide on every 5-second bar, the moment the move is there;
    else when each 1-minute candle closes."""

    s: EarlyMoveSettings
    every_bar = False

    def __init__(self, settings: EarlyMoveSettings | None, name: str):
        super().__init__(settings or EarlyMoveSettings(), name)
        self.new_day()

    def new_day(self) -> None:
        from spy0dte.moves import MoveWatcher

        self.watcher = MoveWatcher(self.s.min_move_pct, self.s.move_window, self.s.move_cooldown)
        self._move = None
        self._snap: Snapshot | None = None

    def ready(self, snap: Snapshot) -> bool:
        return True  # it reads no indicator

    def _setup(self, move) -> Setup | None:
        direction = 1 if move.change > 0 else -1
        middle = move.from_price + move.change / 2
        return self.reward_multiple(direction, move.to_price, middle, self.s.target_r)

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        self._snap = snap
        regular = candle.start.astimezone(ET).time() >= time(9, 30)
        self._move = self.watcher.update(candle) if regular and not self.every_bar else None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        return self._setup(self._move) if self._move is not None else None

    def on_bar(self, bar: Bar, ctx) -> None:
        super().on_bar(bar, ctx)
        if not self.every_bar or bar.symbol != UNDERLYING:
            return
        if bar.start.astimezone(ET).time() < time(9, 30):
            return
        move = self.watcher.update(bar)
        if move is None or self._snap is None:
            return
        setup = self._setup(move)
        if setup is None:
            return
        kind = self._setup_kind(setup)
        if reason := self._filtered_out(setup, bar):
            log.info("%s setup at SPY %.2f, skipped: %s", kind, bar.close, reason)
        elif not self._can_enter(bar.end):
            log.info("%s setup at SPY %.2f, skipped: %s", kind, bar.close, self._why_not())
        elif not self._in_regime(ctx):
            log.info("%s setup at SPY %.2f, skipped: not the VIX regime it trades", kind, bar.close)
        else:
            log.info("%s setup at SPY %.2f (5-second bar)", kind, bar.close)
            self._enter(setup, bar, self._snap, ctx)


class EarlyMove(_EarlyMove):
    every_bar = True

    def __init__(self, settings: EarlyMoveSettings | None = None, name: str = "early-move"):
        super().__init__(settings, name)


class EarlyMoveCandle(_EarlyMove):
    def __init__(self, settings: EarlyMoveSettings | None = None,
                 name: str = "early-move-candle"):  # fmt: skip
        super().__init__(settings, name)
