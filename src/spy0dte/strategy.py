"""Strategies that read SPY's chart and buy a same-day call or put.

`OptionScalper` holds what every strategy shares: building candles and indicators, picking
the option, sending the entry, and exiting at a target, a stop (optionally trailing), or a
time limit, all measured on SPY's price. A strategy only decides when there's a setup, by
implementing `find_setup`. The strategies to choose from are listed in `strategies.py`:
scalps, held for minutes, and day trades, held for up to hours.

These rules are starting points to test, not proven edges. Every threshold is a setting,
so backtests can show which ones matter.
"""

from __future__ import annotations

import logging
import math
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Protocol

from spy0dte import indicators as ind
from spy0dte.engine import TradingEngine
from spy0dte.features import MarketState, entry_features
from spy0dte.models import (
    CONTRACT_MULTIPLIER,
    ET,
    Bar,
    Fill,
    Leg,
    OrderRequest,
    Quote,
    Side,
    SpreadOrder,
    ny_day,
    parse_option_symbol,
)

log = logging.getLogger("spy0dte.strategy")

UNDERLYING = "SPY"


def closing_order(legs: tuple[Leg, ...], ctx: TradingEngine) -> OrderRequest | SpreadOrder | None:
    """The order that closes a spread's legs: sold options are bought back, bought ones sold.
    A bought option nobody bids for can't be sold; it's worthless and is left to expire."""
    closing = []
    for leg in legs:
        if leg.side is Side.BUY:
            quote = ctx.quote(leg.symbol)
            if quote is None or quote.bid <= 0:
                continue
        closing.append(Leg(leg.symbol, Side.SELL if leg.side is Side.BUY else Side.BUY, leg.qty))
    if not closing:
        return None
    if len(closing) == 1:
        return OrderRequest(closing[0].symbol, closing[0].side, closing[0].qty)
    return SpreadOrder(tuple(closing))


def _spread_value(legs: tuple[Leg, ...], ctx: TradingEngine) -> float | None:
    """What closing the legs would bring in now, per share: bought legs at the bid, sold
    legs at the ask (a negative number for a credit spread that would cost to close)."""
    total = 0.0
    for leg in legs:
        quote = ctx.quote(leg.symbol)
        if quote is None or not quote.is_tradeable:
            return None
        total += quote.bid if leg.side is Side.BUY else -quote.ask
    return total


def _symbols_of(pos) -> list[str]:
    return [leg.symbol for leg in pos.legs] if pos.legs else [pos.symbol]


def describe_option(symbol: str) -> str:
    """SPY260928C00768000 -> "SPY 768 call"; a spread's joined legs -> e.g. "SPY 760/758 put
    spread". Other symbols come back unchanged."""
    if "/" in symbol:
        legs = [parse_option_symbol(s) for s in symbol.split("/")]
        if None in legs:
            return symbol
        puts = [f"{k:g}" for _, r, k in legs if r == "P"]
        calls = [f"{k:g}" for _, r, k in legs if r == "C"]
        if puts and calls:
            return f"SPY {'/'.join(puts)} put, {'/'.join(calls)} call iron condor"
        return f"SPY {'/'.join(puts or calls)} {'put' if puts else 'call'} spread"
    parsed = parse_option_symbol(symbol)
    if parsed is None:
        return symbol
    _, right, strike = parsed
    return f"SPY {strike:g} {'call' if right == 'C' else 'put'}"


@dataclass(frozen=True, slots=True)
class ScalperSettings:
    """Settings every strategy shares."""

    style: str = "scalp"  # "scalp" (minutes) or "day" (up to hours), for grouping results
    candle_minutes: int = 1
    ema_fast: int = 9
    ema_slow: int = 21
    rsi_period: int = 14
    atr_period: int = 14
    first_entry: time = time(9, 45)  # the first 15 minutes are the most erratic
    last_entry: time = time(15, 0)
    # If set, enter only inside these (start, end) windows, New York time, as well as
    # between first_entry and last_entry. E.g. HOURS["morning"] in strategies.py.
    entry_windows: tuple[tuple[time, time], ...] = ()
    max_hold: timedelta = timedelta(minutes=10)
    max_spread: float = 0.05  # skip options whose bid/ask spread is wider than this
    entry_slippage: float = 0.02  # pay at most this much above the ask
    entry_timeout: timedelta = timedelta(seconds=10)
    max_trades_per_day: int = 6
    cooldown_candles: int = 2  # candles to wait after a trade closes
    qty: int = 1
    # Skip a trade unless reaching the target would earn this many times its costs (the
    # bid/ask spread plus fees). 0 turns the check off.
    min_reward_to_cost: float = 0.0
    est_fees_round_trip: float = 1.25  # dollars per contract, roughly tastytrade's
    est_delta: float = 0.5  # how much a near-the-money option moves per $1 of SPY
    # Skip a setup whose stop is more than this many ATRs away. 0 turns the check off.
    max_risk_atr: float = 0.0
    # Which strike to buy: 0 is the one nearest SPY's price (at the money); 1 is one strike
    # in the money (pricier, moves more with SPY, loses less of its price to time decay);
    # -1 is one strike out of the money (cheaper, needs a bigger move). Strikes are $1 apart.
    strike_offset: int = 0
    # Skip trades against the pre-market news mood (headlines.py) when it leans at least
    # this far the other way, from 0 to 1. 0 turns the filter off.
    mood_filter: float = 0.0
    # Skip trades against the average stock: calls while RSP (the S&P 500 with every company
    # weighted equally) is down on the day, puts while it's up (markets.py; no effect on
    # days before it was recorded, 9/30/2026).
    breadth_filter: bool = False
    # Trade only with the bigger picture: the 30-minute candles' 9 and 21 EMAs (started from
    # earlier days' 30-minute closes, so it's ready from the open) must point the setup's way,
    # with price on that side of the slower one; unclear skips too. See `TrendTracker`.
    htf_filter: bool = False
    # Skip setups when the Choppiness Index (14 of the strategy's candles) is above
    # `max_chop` (going sideways, where breakouts fail; ~61.8) or below `min_chop` (trending
    # hard, where fading fails; ~38.2). 0 turns each off.
    max_chop: float = 0.0
    min_chop: float = 0.0
    # Protect a green day (0 turns it off): once this strategy's day has been up
    # `lock_profit_at` dollars (after fees, counting open trades), take no new trades that
    # day if it falls back to `lock_keep` of its best (0.5: half). Open trades exit as usual.
    lock_profit_at: float = 0.0
    lock_keep: float = 0.5
    # Skip calls while VIX has risen at least this much over the last 15 minutes (0.02: 2%),
    # and puts while it has fallen that much: the options market paying up for protection
    # against the trade. 0 turns it off.
    vix_filter: float = 0.0
    # Trailing stop: the stop follows SPY's best price since entry, this many times the
    # trade's original risk behind it, and only ever tightens. With 1, the stop reaches
    # break-even once SPY is 1x the risk in profit. 0 keeps the stop where it started.
    trail_r: float = 0.0
    # Stretch or shrink every setup's target and stop distance; 1 keeps the strategy's own.
    # The risk profiles in strategies.py use these.
    target_scale: float = 1.0
    stop_scale: float = 1.0
    # Put every setup's target this many times its risk away (the reward : risk ratio),
    # after any stop scaling, in place of the strategy's own target. 0 keeps its own. The
    # exit lab (research.py) tests these.
    fixed_target_r: float = 0.0
    # Trade one direction only: 1 for calls (up moves), -1 for puts (down moves), 0 both.
    direction_only: int = 0
    # Exits on the option's own price, as a share of what was paid: take the profit once
    # its bid is up `premium_target` (1.0 means doubled), and get out once it's down
    # `premium_stop` (0.3 means 30% lost). 0 turns each off.
    premium_target: float = 0.0
    premium_stop: float = 0.0
    # The same in dollars an option, so every trade risks the same amount: out once its bid is
    # `premium_stop_dollars` under what was paid (0.50 risks $50 a contract), or
    # `premium_target_dollars` over it. 0 turns each off.
    premium_target_dollars: float = 0.0
    premium_stop_dollars: float = 0.0
    # Enter with a limit order at the midpoint between the bid and the ask instead of
    # paying the ask: cheaper when it fills, but it fills only if a seller comes down to it
    # before the entry times out. Trading costs are most of what 0DTE buyers lose.
    entry_at_mid: bool = False
    # Buy a debit spread instead of a single option: also sell the option this many dollars
    # further out of the money. Cheaper, and less lost to time decay, but the profit is
    # capped at the width. 0 buys the single option.
    debit_width: float = 0.0
    # Enter only when VIX1D / VIX9D, today's expected move against the next nine days', is in
    # this range: below ~0.85 the market expects a calm day, above ~1.1 a stressed one. None
    # enters on any day. See REGIMES in strategies.py.
    vix_term_range: tuple[float, float] | None = None


@dataclass(frozen=True, slots=True)
class Snapshot:
    """Indicator values at the close of one candle. None until an indicator has enough data."""

    candle: Bar
    ema_fast: float | None
    ema_slow: float | None
    vwap: float | None
    rsi: float | None
    atr: float | None


@dataclass(frozen=True, slots=True)
class Setup:
    """A trade idea: direction (+1 call, -1 put) with its exits, as SPY prices."""

    direction: int
    stop: float
    target: float


class TradeFilter(Protocol):
    """Something that vets each entry before it's sent, e.g. a machine-learning model."""

    def decide(
        self, strategy: str, features: dict[str, float], now: datetime | None = None
    ) -> tuple[bool, str]:
        """Whether to take the trade (at `now`), and a short explanation for the log."""
        ...


@dataclass(frozen=True, slots=True)
class TradePlan:
    """One closed trade's plan, as SPY prices, and why it ended: for the app's replay."""

    strategy: str
    symbol: str
    opened: datetime  # the entry fill's time, matching the engine's Trade.opened
    closed: datetime
    direction: int  # +1 a call, -1 a put
    target: float
    stop: float  # where the stop started
    final_stop: float  # where it ended (differs if it trailed)
    reason: str  # e.g. "target reached", "stop hit", "time limit"


@dataclass(frozen=True, slots=True)
class JournalEntry:
    """One trade's entry: the facts at the time, to join with its result later."""

    strategy: str
    symbol: str
    opened: datetime  # the entry fill's time, matching the engine's Trade.opened
    features: dict[str, float]


@dataclass(frozen=True, slots=True)
class _PendingEntry:
    order_id: str
    symbol: str
    sent: datetime
    direction: int
    target: float
    stop: float
    risk: float  # SPY distance from the signal price to the stop
    features: dict[str, float] = field(default_factory=dict)
    legs: tuple[Leg, ...] = ()  # a debit spread's legs; empty for a single option


@dataclass(slots=True)
class _Position:
    symbol: str
    direction: int  # +1 long SPY (a call), -1 short SPY (a put)
    target: float  # SPY price
    stop: float
    opened: datetime
    risk: float  # the original risk, in SPY dollars, that a trailing stop is measured in
    best: float  # SPY's most favorable price since entry
    trailing: bool = False  # whether the stop has moved from where it started
    paid: float = 0.0  # the option's entry price (a spread's net debit)
    exit_id: str | None = None
    legs: tuple[Leg, ...] = ()  # a debit spread's legs; empty for a single option
    first_stop: float = 0.0  # where the stop started
    exit_reason: str = ""  # why the strategy closed it; empty if the engine did


class OptionScalper:
    """The shared machinery. Subclasses implement `find_setup`."""

    def __init__(self, settings: ScalperSettings, name: str) -> None:
        self.s = settings
        self.name = name
        self.candles = ind.CandleBuilder(settings.candle_minutes)
        self.ema_fast = ind.EMA(settings.ema_fast)
        self.ema_slow = ind.EMA(settings.ema_slow)
        self.vwap = ind.VWAP()
        self.rsi = ind.RSI(settings.rsi_period)
        self.atr = ind.ATR(settings.atr_period)
        self.htf = ind.TrendTracker(30)  # the bigger picture: 30-minute candles' trend
        self.chop = ind.Choppiness(14)
        self._htf_day: date | None = None
        self._day_best = 0.0  # the day's best P&L so far, for `lock_profit_at`
        self._prev_candle: Bar | None = None
        self.recent: deque[Bar] = deque(maxlen=30)  # today's latest candles, newest last
        self._day_open: float | None = None
        self._day_high: float | None = None
        self._day_low: float | None = None
        #: Every entry this strategy made, with the facts at the time.
        self.journal: list[JournalEntry] = []
        self.plans: list[TradePlan] = []  # closed trades' plans (the paper trader saves them)
        #: If set, vets each entry before it's sent.
        self.trade_filter: TradeFilter | None = None
        self._options: dict[str, tuple[str, float]] = {}  # today's symbols -> (right, strike)
        self._spot: float | None = None
        self._day: date | None = None
        self._day_bounds: tuple[datetime, datetime] | None = None
        self._trades_today = 0
        self._cooldown = 0
        self._entry: _PendingEntry | None = None
        self._entry_fills: list[Fill] = []
        self._pos: _Position | None = None
        #: Called with each completed candle's indicator values, e.g. to display them live.
        self.on_candle: Callable[[Snapshot], None] | None = None
        #: The engine, for strategies that look beyond the chart (e.g. at the news mood).
        self.ctx: TradingEngine | None = None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        """Called at each completed candle once the indicators are ready."""
        raise NotImplementedError

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        """Called at every completed candle, even before the indicators are ready."""

    def ready(self, snap: Snapshot) -> bool:
        """Whether the indicators this strategy uses have enough data."""
        return None not in (snap.ema_fast, snap.ema_slow, snap.vwap, snap.rsi, snap.atr)

    def new_day(self) -> None:
        """Called when a new trading day starts, to reset per-day state."""

    def manage(self, pos: _Position, candle: Bar, snap: Snapshot) -> float | None:
        """Called at each completed candle while a position is open. Return a new SPY stop
        price to move the stop there (it only ever tightens), or None to leave it."""
        return None

    # --- helpers for strategies ---

    def swing_low(self, candles: int) -> float:
        """The lowest low of the latest `candles` candles, including the current one."""
        return min(c.low for c in list(self.recent)[-candles:])

    def swing_high(self, candles: int) -> float:
        return max(c.high for c in list(self.recent)[-candles:])

    @staticmethod
    def reward_multiple(direction: int, entry: float, stop: float, r: float) -> Setup | None:
        """A setup with its target `r` times the risk away, or None if the stop is wrong-side."""
        risk = (entry - stop) * direction
        if risk <= 0:
            return None
        return Setup(direction, stop, entry + direction * r * risk)

    def restore_day(self, day: date, trades: int) -> None:
        """Continue a day an earlier run started: `trades` entries were already made."""
        self._day = day
        self._trades_today = trades

    # --- engine callbacks ---

    def on_quote(self, quote: Quote, ctx: TradingEngine) -> None:
        self._roll_day(quote.ts)
        if quote.symbol == UNDERLYING:
            if quote.is_tradeable:
                self._spot = quote.mid
                self._check_exit(ctx)
            return
        parsed = parse_option_symbol(quote.symbol)
        if parsed and parsed[0] == self._day:
            self._options[quote.symbol] = (parsed[1], parsed[2])
        pos = self._pos
        if pos and quote.is_tradeable and quote.symbol in _symbols_of(pos):
            self._check_premium_exit(quote, ctx)
        if self._entry and ctx.now - self._entry.sent > self.s.entry_timeout:
            ctx.cancel(self._entry.order_id)  # the market ran away from us; skip this one
            log.info("  entry order not filled in time; cancelled")
            self._entry, self._entry_fills = None, []

    def on_bar(self, bar: Bar, ctx: TradingEngine) -> None:
        if bar.symbol != UNDERLYING:
            return
        self.ctx = ctx
        self._roll_day(bar.end)
        self._spot = bar.close
        if self.s.lock_profit_at:
            self._day_best = max(self._day_best, getattr(ctx, "day_pnl", 0.0))
        self._check_exit(ctx)
        candle = self.candles.add(bar)
        if candle is None:
            return
        snap = Snapshot(
            candle,
            self.ema_fast.update(candle.close),
            self.ema_slow.update(candle.close),
            self.vwap.update(candle),
            self.rsi.update(candle.close),
            self.atr.update(candle),
        )
        if self._htf_day != self._day:  # each morning, start from the last days' 30 minutes
            self._htf_day = self._day
            daily = getattr(ctx, "daily", None)
            self.htf.seed(daily.half_hour_closes(self._day, 40) if daily and self._day else [])
        self.htf.update(candle)
        self.chop.update(candle)
        if self.on_candle:
            self.on_candle(snap)
        prev, self._prev_candle = self._prev_candle, candle
        if self._cooldown:
            self._cooldown -= 1
        self.recent.append(candle)
        if self._day_open is None:
            self._day_open = candle.open
        self._day_high = max(self._day_high or candle.high, candle.high)
        self._day_low = min(self._day_low or candle.low, candle.low)
        self.observe(candle, snap)
        pos = self._pos
        if isinstance(pos, _Position) and pos.exit_id is None:
            moved = self.manage(pos, candle, snap)
            if moved is not None and (moved - pos.stop) * pos.direction > 0:
                pos.stop, pos.trailing = moved, True
        if prev is None or not self.ready(snap):
            return
        setup = self.find_setup(prev, candle, snap)
        if setup is None or (self.s.direction_only and setup.direction != self.s.direction_only):
            return
        if self.s.target_scale != 1 or self.s.stop_scale != 1:
            entry = candle.close
            setup = Setup(
                setup.direction,
                entry - (entry - setup.stop) * self.s.stop_scale,
                entry + (setup.target - entry) * self.s.target_scale,
            )
        if self.s.fixed_target_r:
            entry = candle.close
            risk = abs(entry - setup.stop)
            setup = Setup(
                setup.direction, setup.stop, entry + setup.direction * self.s.fixed_target_r * risk
            )
        kind = self._setup_kind(setup)
        if reason := self._filtered_out(setup, candle):
            log.info("%s setup at SPY %.2f, skipped: %s", kind, candle.close, reason)
            return
        risk = abs(candle.close - setup.stop)
        if self.s.max_risk_atr and snap.atr and risk > self.s.max_risk_atr * snap.atr:
            log.info("%s setup at SPY %.2f, skipped: stop too far away", kind, candle.close)
            return
        if self._can_enter(candle.end) and not self._in_regime(ctx):
            log.info(
                "%s setup at SPY %.2f, skipped: not the VIX regime it trades", kind, candle.close
            )
        elif self._can_enter(candle.end):
            log.info("%s setup at SPY %.2f", kind, candle.close)
            self._enter(setup, candle, snap, ctx)
        else:
            log.info("%s setup at SPY %.2f, skipped: %s", kind, candle.close, self._why_not())

    def on_fill(self, fill: Fill, ctx: TradingEngine) -> None:
        if self._entry and fill.order_id == self._entry.order_id:
            e = self._entry
            self._entry_fills.append(fill)
            if len(self._entry_fills) < max(len(e.legs), 1):
                return  # a spread: wait for its other legs, which fill on the same quote
            paid = sum(f.price if f.side is Side.BUY else -f.price for f in self._entry_fills)
            opened = self._entry_fills[0].ts
            spot = self._spot if self._spot is not None else e.stop + e.direction * e.risk
            self._pos = _Position(
                e.symbol, e.direction, e.target, e.stop, opened, e.risk, spot, paid=paid,
                legs=e.legs, first_stop=e.stop,
            )  # fmt: skip
            self.journal.append(JournalEntry(self.name, e.symbol, opened, e.features))
            self._entry, self._entry_fills = None, []
            self._trades_today += 1
        elif self._pos and self._closed(self._pos, ctx):
            pos = self._pos
            reason = pos.exit_reason or "closed by the bot (the day's end or a news pause)"
            self.plans.append(
                TradePlan(
                    self.name,
                    pos.symbol,
                    pos.opened,
                    fill.ts,
                    pos.direction,
                    pos.target,
                    pos.first_stop,
                    pos.stop,
                    reason,
                )  # fmt: skip
            )
            self._pos = None  # closed by our exit or by the engine's end-of-day flatten
            self._cooldown = self.s.cooldown_candles

    # --- shared rules ---

    def _filtered_out(self, setup: Setup, candle: Bar) -> str | None:
        """Why the shared filters (`htf_filter`, the green-day lock, `max_chop`,
        `min_chop`) skip a setup."""
        if self.s.htf_filter:
            trend = self.htf.trend(candle.close)
            if trend != setup.direction:
                return (
                    "the 30-minute trend is unclear" if not trend else "against the 30-minute trend"
                )
        if self.s.lock_profit_at and self._day_best >= self.s.lock_profit_at:
            pnl = getattr(self.ctx, "day_pnl", 0.0)
            if pnl <= self._day_best * self.s.lock_keep:
                return (
                    f"protecting a green day (up ${self._day_best:,.0f} at best, now ${pnl:,.0f})"
                )
        if self.s.vix_filter and self.ctx is not None and hasattr(self.ctx, "change"):
            vix = self.ctx.change("VIX", 15)
            if vix is not None and vix * setup.direction >= self.s.vix_filter:
                way = "rising" if vix > 0 else "falling"
                return f"VIX {way} {abs(vix):.1%} in 15 minutes, against the trade"
        chop = self.chop.value
        if chop is not None and self.s.max_chop and chop > self.s.max_chop:
            return f"too choppy (choppiness {chop:.0f})"
        if chop is not None and self.s.min_chop and chop < self.s.min_chop:
            return f"trending too hard to fade (choppiness {chop:.0f})"
        return None

    def _in_regime(self, ctx: TradingEngine) -> bool:
        if self.s.vix_term_range is None:
            return True
        vix1d, vix9d = ctx.index_level("VIX1D"), ctx.index_level("VIX9D")
        if not vix1d or not vix9d:
            return False  # can't tell which regime it is
        low, high = self.s.vix_term_range
        return low <= vix1d / vix9d <= high

    def _setup_kind(self, setup: Setup) -> str:
        return "LONG (call)" if setup.direction > 0 else "SHORT (put)"

    def _can_enter(self, now: datetime) -> bool:
        local = now.astimezone(ET).time()
        return (
            self._pos is None
            and self._entry is None
            and self._cooldown == 0
            and self._trades_today < self.s.max_trades_per_day
            and self.s.first_entry <= local <= self.s.last_entry
            and self._in_entry_window(local)
        )

    def _in_entry_window(self, local: time) -> bool:
        windows = self.s.entry_windows
        return not windows or any(start <= local < end for start, end in windows)

    def _why_not(self) -> str:
        if self._pos or self._entry:
            return "already in a trade"
        if self._cooldown:
            return "cooling down after the last trade"
        if self._trades_today >= self.s.max_trades_per_day:
            return "daily trade limit reached"
        return "outside entry hours"

    def _enter(self, setup: Setup, candle: Bar, snap: Snapshot, ctx: TradingEngine) -> None:
        spot = candle.close
        right = "C" if setup.direction > 0 else "P"
        symbol = self._pick_option(right, self._spot or spot, ctx)
        if symbol is None:
            log.info("  no option with a tight enough spread; skipping")
            return
        quote = ctx.quote(symbol)
        assert quote is not None
        if self.s.mood_filter:
            mood = ctx.premarket_mood()
            if mood and mood.score * setup.direction <= -self.s.mood_filter:
                log.info("  against the pre-market news mood, %s; skipping", mood.describe())
                return
        if self.s.breadth_filter:
            breadth = ctx.markets.change("RSP", ctx.now)
            if breadth is not None and breadth * setup.direction < 0:
                log.info("  against the average stock (RSP %+.2f%% today); skipping", breadth * 100)
                return
        if self.s.min_reward_to_cost:
            qty = self.s.qty
            reward = abs(setup.target - spot) * self.s.est_delta * CONTRACT_MULTIPLIER * qty
            cost = (
                (quote.ask - quote.bid) * CONTRACT_MULTIPLIER + self.s.est_fees_round_trip
            ) * qty
            if reward < self.s.min_reward_to_cost * cost:
                log.info(
                    "  target too small for the costs ($%.2f vs $%.2f); skipping", reward, cost
                )
                return
        features = entry_features(
            setup.direction,
            setup.stop,
            setup.target,
            candle,
            self.recent,
            self._day_open or candle.open,
            snap.ema_fast,
            snap.ema_slow,
            snap.vwap,
            snap.rsi,
            snap.atr,
            quote,
            ctx.now,
            ctx.news_today(),
            ctx.headlines,
            MarketState(
                ctx.daily,
                ctx.index_level("VIX"),
                ctx.index_level("VIX1D"),
                self._day_high,
                self._day_low,
                ctx.guard.close_at(ctx.now.astimezone(ET).date()),
                ctx.briefing(),
                ctx.flows,
                ctx.index_level("VIX9D"),
                ctx.markets,
                self.htf.trend(candle.close),
                self.chop.value,
                ctx.change("VIX", 15),
                ctx.change("SPY", 15),
            ),
        )
        if self.trade_filter:
            take, why = self.trade_filter.decide(self.name, features, ctx.now)
            if not take:
                log.info("  skipped by the ML filter: %s", why)
                return
            log.info("  ML: %s", why)
        legs: tuple[Leg, ...] = ()
        if self.s.debit_width:
            short = self._debit_short(right, symbol, ctx)
            if short is None:
                log.info("  no option to sell for a debit spread; skipping")
                return
            sq = ctx.quote(short)
            legs = (Leg(symbol, Side.BUY, self.s.qty), Leg(short, Side.SELL, self.s.qty))
            if self.s.entry_at_mid:
                debit = math.ceil((quote.mid - sq.mid) * 100 - 1e-9) / 100
            else:
                debit = round(quote.ask - sq.bid + self.s.entry_slippage, 2)
            if debit <= 0:
                return
            limit = debit
            order = SpreadOrder(legs, limit_credit=-debit)  # pay at most `debit`
            order_id = ctx.submit_spread(order)
            symbol = order.symbol
        else:
            if self.s.entry_at_mid:
                limit = math.floor(quote.mid * 100 + 1e-9) / 100  # the midpoint, rounded down
            else:
                limit = round(quote.ask + self.s.entry_slippage, 2)
            order_id = ctx.submit(OrderRequest(symbol, Side.BUY, self.s.qty, limit))
        if order_id is None:
            log.info("  blocked by risk limits: %s", ctx.rejections[-1].reason)
            return
        self._entry = _PendingEntry(
            order_id,
            symbol,
            ctx.now,
            setup.direction,
            setup.target,
            setup.stop,
            abs(spot - setup.stop),
            features,
            legs,
        )
        log.info(
            "  buying %s, limit $%.2f; SPY target %.2f, stop %.2f",
            symbol,
            limit,
            setup.target,
            setup.stop,
        )

    def _debit_short(self, right: str, bought: str, ctx: TradingEngine) -> str | None:
        """The option `debit_width` further out of the money than `bought`, if it's quoted."""
        _, strike = self._options[bought]
        further = strike + self.s.debit_width if right == "C" else strike - self.s.debit_width
        for symbol, (r, k) in self._options.items():
            if r == right and abs(k - further) < 1e-6:
                q = ctx.quote(symbol)
                if q and q.is_tradeable and q.bid > 0 and q.ask - q.bid <= self.s.max_spread:
                    return symbol
        return None

    def _pick_option(self, right: str, spot: float, ctx: TradingEngine) -> str | None:
        """The strike nearest the SPY price with a tight enough spread, or, with a
        `strike_offset`, that many strikes in (or out of) the money if its spread is tight."""
        mine = sorted(
            (strike, symbol) for symbol, (r, strike) in self._options.items() if r == right
        )
        if not mine:
            return None
        if self.s.strike_offset:
            nearest = min(range(len(mine)), key=lambda i: abs(mine[i][0] - spot))
            toward_itm = -1 if right == "C" else 1  # lower strikes are in the money for calls
            i = nearest + toward_itm * self.s.strike_offset
            candidates = [mine[i][1]] if 0 <= i < len(mine) else []
        else:
            candidates = [symbol for _, symbol in sorted((abs(k - spot), s) for k, s in mine)][:3]
        for symbol in candidates:
            q = ctx.quote(symbol)
            if q and q.is_tradeable and q.bid > 0 and q.ask - q.bid <= self.s.max_spread:
                return symbol
        return None

    def _check_exit(self, ctx: TradingEngine) -> None:
        pos, spot = self._pos, self._spot
        if pos is None or spot is None or pos.exit_id is not None or self._closed(pos, ctx):
            return
        if (spot - pos.best) * pos.direction > 0:
            pos.best = spot
            self._trail(pos)
        if (spot - pos.target) * pos.direction >= 0:
            reason = "target reached"
        elif (spot - pos.stop) * pos.direction <= 0:
            reason = "trailing stop hit" if pos.trailing else "stop hit"
        elif ctx.now - pos.opened >= self.s.max_hold:
            reason = "time limit"
        else:
            return
        log.info("Exit %s: %s at SPY %.2f", pos.symbol, reason, spot)
        pos.exit_reason = reason
        pos.exit_id = self._close(pos, ctx)

    def _check_premium_exit(self, quote: Quote, ctx: TradingEngine) -> None:
        pos = self._pos
        if pos is None or pos.exit_id is not None or pos.paid <= 0 or self._closed(pos, ctx):
            return
        value = quote.bid if not pos.legs else _spread_value(pos.legs, ctx)
        if value is None:
            return
        change = value / pos.paid - 1
        moved = value - pos.paid
        if self.s.premium_target and change >= self.s.premium_target:
            reason = f"the option is up {change:.0%}"
        elif self.s.premium_stop and change <= -self.s.premium_stop:
            reason = f"the option is down {-change:.0%}"
        elif self.s.premium_target_dollars and moved >= self.s.premium_target_dollars - 1e-9:
            reason = f"the option is up ${moved:.2f}"
        elif self.s.premium_stop_dollars and moved <= -self.s.premium_stop_dollars + 1e-9:
            reason = f"the option is down ${-moved:.2f}"
        else:
            return
        log.info("Exit %s: %s", pos.symbol, reason)
        pos.exit_reason = reason
        pos.exit_id = self._close(pos, ctx)

    @staticmethod
    def _closed(pos: _Position, ctx: TradingEngine) -> bool:
        return all(ctx.position(s) == 0 for s in _symbols_of(pos))

    @staticmethod
    def _close(pos: _Position, ctx: TradingEngine) -> str | None:
        if not pos.legs:
            return ctx.submit(OrderRequest(pos.symbol, Side.SELL, ctx.position(pos.symbol)))
        order = closing_order(pos.legs, ctx)
        if isinstance(order, SpreadOrder):
            return ctx.submit_spread(order)
        return ctx.submit(order) if order else None

    def _trail(self, pos: _Position) -> None:
        """Pull the stop up behind SPY's new best price (down, for a put)."""
        if not self.s.trail_r or pos.risk <= 0:
            return
        trailed = pos.best - pos.direction * self.s.trail_r * pos.risk
        if (trailed - pos.stop) * pos.direction <= 0:
            return  # never loosen the stop
        if not pos.trailing:
            log.info("  trailing stop engaged for %s: stop now SPY %.2f", pos.symbol, trailed)
        pos.stop, pos.trailing = trailed, True

    def _roll_day(self, ts: datetime) -> None:
        if self._day_bounds and self._day_bounds[0] <= ts < self._day_bounds[1]:
            return  # the same day as last time: the common, fast case
        day, start, end = ny_day(ts)
        self._day_bounds = (start, end)
        if day != self._day:
            self._day = day
            self._day_best = 0.0
            self._trades_today = 0
            self._options.clear()
            self.recent.clear()
            self._day_open = self._day_high = self._day_low = None
            self.new_day()


# --- VWAP trend pullback ---


@dataclass(frozen=True, slots=True)
class VwapPullbackSettings(ScalperSettings):
    rsi_long: tuple[float, float] = (50, 70)
    rsi_short: tuple[float, float] = (30, 50)
    # Trend strength: how far apart the EMAs, and price from VWAP, must be, in ATRs.
    # 0 accepts any trend, however faint.
    min_trend_atr: float = 0.0
    min_vwap_distance_atr: float = 0.0
    # Where the stop goes: "atr" puts it `stop_atr` ATRs away; "candle" puts it just beyond
    # the signal candle's low (or high), `stop_buffer_atr` ATRs past it.
    stop_mode: str = "atr"
    stop_atr: float = 1.0
    stop_buffer_atr: float = 0.25
    # The target: `target_r` times the risk if set, otherwise `target_atr` ATRs away.
    target_atr: float = 1.5
    target_r: float | None = None


class VwapPullback(OptionScalper):
    """Trade in the direction SPY is moving, entering when a pullback ends.

    Long (buy the nearest call) when, on a completed 1-minute candle:
      1. Trend is up: price is above VWAP and the 9 EMA is above the 21 EMA, by at least
         the minimums in the settings.
      2. Price pulled back: the candle's low touched the 9 EMA, but it closed above it.
      3. The pullback is ending: a bullish engulfing candle, a hammer, or a close above
         the previous candle's high.
      4. Momentum is healthy but not stretched: RSI between 50 and 70.
    Short (buy the nearest put) is the mirror image.
    """

    s: VwapPullbackSettings

    def __init__(self, settings: VwapPullbackSettings | None = None, name: str = "vwap-pullback"):
        super().__init__(settings or VwapPullbackSettings(), name)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        fast, slow, vwap, rsi, atr = snap.ema_fast, snap.ema_slow, snap.vwap, snap.rsi, snap.atr
        assert None not in (fast, slow, vwap, rsi, atr)
        direction = self._signal(prev, candle, fast=fast, slow=slow, vwap=vwap, rsi=rsi)
        if not direction:
            return None
        trend, from_vwap = (fast - slow) * direction, (candle.close - vwap) * direction
        if self.s.min_trend_atr and trend < self.s.min_trend_atr * atr:
            return None  # the EMAs barely differ: a flat, choppy market
        if self.s.min_vwap_distance_atr and from_vwap < self.s.min_vwap_distance_atr * atr:
            return None  # hugging VWAP: no clear side
        if self.s.stop_mode == "candle":
            extreme = candle.low if direction > 0 else candle.high
            stop = extreme - direction * self.s.stop_buffer_atr * atr
        else:
            stop = candle.close - direction * self.s.stop_atr * atr
        risk = abs(candle.close - stop)
        reward = self.s.target_r * risk if self.s.target_r else self.s.target_atr * atr
        return Setup(direction, stop, candle.close + direction * reward)

    def _signal(self, prev: Bar, c: Bar, fast: float, slow: float, vwap: float, rsi: float) -> int:
        """The pattern alone: +1 for a long setup, -1 for a short setup, 0 for nothing."""
        lo, hi = self.s.rsi_long
        if (
            c.close > vwap
            and fast > slow
            and c.low <= fast < c.close
            and lo <= rsi <= hi
            and ind.bullish_confirmation(prev, c)
        ):
            return 1
        lo, hi = self.s.rsi_short
        if (
            c.close < vwap
            and fast < slow
            and c.high >= fast > c.close
            and lo <= rsi <= hi
            and ind.bearish_confirmation(prev, c)
        ):
            return -1
        return 0
