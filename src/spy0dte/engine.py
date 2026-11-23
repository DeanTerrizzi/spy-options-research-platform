"""The loop that connects a strategy to a broker, with the risk guard in between.

Backtests and paper trading both run through `TradingEngine`, so a strategy cannot tell
them apart. Every order a strategy sends is checked by `RiskGuard` first, and the engine
flattens positions on its own near the close or when the daily loss limit is hit.
"""

from __future__ import annotations

import bisect
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol

from spy0dte.flows import OptionFlows
from spy0dte.headlines import HeadlineStore, Mood
from spy0dte.market import DailyHistory
from spy0dte.markets import Markets
from spy0dte.models import (
    CONTRACT_MULTIPLIER,
    ET,
    Bar,
    Fill,
    OrderRequest,
    Quote,
    Side,
    SpreadOrder,
    parse_option_symbol,
)
from spy0dte.news import EconomicEvent
from spy0dte.options import intrinsic
from spy0dte.overnight import Briefing
from spy0dte.risk import RiskGuard
from spy0dte.sim_broker import SimBroker


class Strategy(Protocol):
    def on_quote(self, quote: Quote, ctx: TradingEngine) -> None:
        """Called for every quote, after any fills it caused have been reported."""
        ...

    def on_bar(self, bar: Bar, ctx: TradingEngine) -> None:
        """Called for every completed bar, such as SPY's 5-second candles."""
        ...

    def on_fill(self, fill: Fill, ctx: TradingEngine) -> None:
        """Called once for each fill of the strategy's orders or of the engine's exits."""
        ...


TRACKED = ("SPY", "VIX")  # levels kept through the day, for `change` (VIX: intraday fear)
TRAIL_EVERY = timedelta(seconds=10)


class LevelTrail:
    """A symbol's level through the day, one point per `TRAIL_EVERY`, as quotes arrive."""

    def __init__(self) -> None:
        self.day: date | None = None
        self.times: list[datetime] = []
        self.levels: list[float] = []

    def add(self, ts: datetime, level: float) -> None:
        day = ts.astimezone(ET).date()
        if day != self.day:
            self.day, self.times, self.levels = day, [], []
        if self.times and ts - self.times[-1] < TRAIL_EVERY:
            self.levels[-1] = level  # the latest within the step
            return
        self.times.append(ts)
        self.levels.append(level)

    def change(self, now: datetime, minutes: float) -> float | None:
        """The move over the last `minutes` to `now`, as a fraction (0.02 is +2%), from
        the level known then; None if nothing is known from that far back today."""
        if not self.times or now.astimezone(ET).date() != self.day:
            return None
        i = bisect.bisect_right(self.times, now) - 1
        j = bisect.bisect_right(self.times, now - timedelta(minutes=minutes)) - 1
        if i < 0 or j < 0 or self.levels[j] <= 0:
            return None
        return self.levels[i] / self.levels[j] - 1


@dataclass(frozen=True, slots=True)
class Rejection:
    ts: datetime
    request: OrderRequest | SpreadOrder
    reason: str


@dataclass(frozen=True, slots=True)
class Trade:
    """One round trip in a symbol, or a spread's legs together: from flat, back to flat."""

    symbol: str  # a spread's is its legs' symbols joined with "/"
    opened: datetime
    closed: datetime
    pnl: float  # dollars, after fees


class TradingEngine:
    """Feeds quotes to the broker and the strategy, and is the strategy's only way to trade."""

    def __init__(
        self,
        strategy: Strategy,
        broker: SimBroker,
        guard: RiskGuard,
        headlines: HeadlineStore | None = None,
        daily: DailyHistory | None = None,
        briefings: Mapping[date, Briefing] | None = None,
        flows: OptionFlows | None = None,
        markets: Markets | None = None,
    ) -> None:
        self.strategy = strategy
        self.broker = broker
        self.guard = guard
        self.headlines = headlines or HeadlineStore()
        #: SPY's daily history; strategies should only look at days before today.
        self.daily = daily or DailyHistory()
        self.briefings = dict(briefings or {})
        #: Option volume and open interest by strike, as the recorder snapshots them.
        self.flows = flows or OptionFlows()
        #: Related markets' candles and SPY's order flow (markets.py).
        self.markets = markets or Markets()
        self.rejections: list[Rejection] = []
        self.trades: list[Trade] = []
        self.daily_pnl: dict[date, float] = {}
        self._now: datetime | None = None
        self._quotes: dict[str, Quote] = {}
        self._day: date | None = None
        self._day_start_net = 0.0
        self._flatten_orders: set[str] = set()
        self._trade_start: dict[str, tuple[datetime, float]] = {}  # open trades: start, cash
        self._open_qty: dict[str, int] = {}
        self._spread_orders: dict[str, SpreadOrder] = {}
        self._trails = {symbol: LevelTrail() for symbol in TRACKED}
        self._group_of: dict[str, str] = {}  # each open spread leg's symbol -> the spread's
        self._flatten_on_next_quote = False

    # --- what strategies may call ---

    @property
    def now(self) -> datetime:
        assert self._now is not None, "no quote has arrived yet"
        return self._now

    def quote(self, symbol: str) -> Quote | None:
        return self._quotes.get(symbol)

    def position(self, symbol: str) -> int:
        pos = self.broker.positions.get(symbol)
        return pos.qty if pos else 0

    def news_today(self) -> list[EconomicEvent]:
        """Today's scheduled economic news, from the calendar."""
        return self.guard.news_today(self.now)

    def change(self, symbol: str, minutes: float) -> float | None:
        """How far SPY or VIX moved over the last `minutes`, as a fraction, as known now."""
        trail = self._trails.get(symbol)
        return trail.change(self.now, minutes) if trail is not None and self._now else None

    def index_level(self, symbol: str) -> float | None:
        """The latest level of an index the feed records, e.g. "VIX1D"."""
        quote = self._quotes.get(symbol)
        return quote.mid if quote else None

    def briefing(self) -> Briefing | None:
        """Today's morning briefing (overnight.py), once it had been made."""
        b = self.briefings.get(self.now.astimezone(ET).date())
        return b if b is not None and b.made_at <= self.now else None

    def premarket_mood(self) -> Mood | None:
        """The mood of market headlines from the previous close to today's open."""
        return self.headlines.premarket_mood(self.now)

    def recent_mood(self) -> Mood | None:
        """The mood of the last hour's market headlines."""
        return self.headlines.recent_mood(self.now)

    @property
    def day_pnl(self) -> float:
        """Today's profit after fees, including open positions valued at the bid/ask."""
        return self.broker.net_pnl - self._day_start_net

    @property
    def working_orders(self) -> dict[str, OrderRequest]:
        return self.broker.working_by_id

    def submit(self, request: OrderRequest) -> str | None:
        """Send an order through the risk guard. Returns its id, or None if rejected."""
        reason = self.guard.check(
            request, self.now, self._positions(), self._pending_opening_qty(), self.day_pnl
        )
        if reason:
            self.rejections.append(Rejection(self.now, request, reason))
            return None
        return self._send(request)

    def submit_spread(self, order: SpreadOrder) -> str | None:
        """Send a spread (its legs fill together) through the risk guard. Returns its id,
        or None if rejected."""
        reason = self.guard.check_spread(
            order, self.now, self._positions(), self._pending_opening_qty(), self.day_pnl
        )
        if reason:
            self.rejections.append(Rejection(self.now, order, reason))
            return None
        for _ in order.legs[1:]:
            self.guard.record_order(self.now)  # count every leg, to stay well clear of limits
        order_id = self._send(order)
        self._spread_orders[order_id] = order
        return order_id

    def flatten(self) -> None:
        """Cancel what's working and exit every position now (e.g. when a strategy has to
        stop mid-day); the day's books carry on as usual."""
        self._flatten()

    def cancel(self, order_id: str) -> bool:
        return self.broker.cancel(order_id)

    # --- what the data feed calls ---

    def on_quote(self, quote: Quote) -> None:
        self._advance_clock(quote.ts)
        self._quotes[quote.symbol] = quote
        if (trail := self._trails.get(quote.symbol)) is not None and quote.is_tradeable:
            trail.add(quote.ts, quote.mid)
        for fill in self.broker.on_quote(quote):
            self._flatten_orders.discard(fill.order_id)
            if spread := self._spread_orders.get(fill.order_id):
                for leg in spread.legs:
                    self._group_of.setdefault(leg.symbol, spread.symbol)
            self._track_trade(fill)
            self.strategy.on_fill(fill, self)
        if self._flatten_on_next_quote:
            self._flatten_on_next_quote = False
            self._flatten()  # positions restored from before a restart
        if self.guard.must_flatten(self.now, self.day_pnl):
            self._flatten()
        else:
            self._flatten_for_news()
            self.strategy.on_quote(quote, self)

    def on_bar(self, bar: Bar) -> None:
        self._advance_clock(bar.ts)
        if self.guard.must_flatten(self.now, self.day_pnl):
            self._flatten()
        else:
            self._flatten_for_news()
            self.strategy.on_bar(bar, self)

    def restore(self, fills: list[Fill], day: date) -> None:
        """Rebuild `day` from fills saved by an earlier run, before any new events arrive.

        Positions, P&L, fees, completed trades, and the order count carry over, so the
        daily loss limit still counts the morning's losses. Any position still open is
        closed at the next opportunity, since the strategy that opened it is gone.
        """
        self._day = day
        self._day_start_net = 0.0
        legs = defaultdict(list)  # a spread's legs were saved with the same order id
        for fill in fills:
            if fill.symbol not in legs[fill.order_id]:
                legs[fill.order_id].append(fill.symbol)
        for fill in fills:
            symbols = legs[fill.order_id]
            if len(symbols) > 1:
                for symbol in symbols:
                    self._group_of.setdefault(symbol, "/".join(symbols))
            self.broker.restore_fill(fill)
            self.guard.record_order(fill.ts)
            self._track_trade(fill)
        self._flatten_on_next_quote = any(qty != 0 for qty in self._positions().values())

    def finish(self) -> None:
        """Call after the last quote to record the final day's P&L."""
        if self._day is not None:
            # After the flatten, anything still held couldn't be sold (nobody bid for it),
            # so it's settled as it will be at expiry. Recorded data often ends a few
            # seconds before 4 PM; a run stopped earlier in the day (a crash) isn't settled.
            flatten = self.guard.close_at(self._day) - self.guard.limits.flatten_before_close
            if self._now is not None and self._now >= flatten:
                self._expire(self._day)
            self.daily_pnl[self._day] = self.day_pnl

    # --- internals ---

    def _advance_clock(self, ts: datetime) -> None:
        # Live, a bar can arrive a few seconds after newer quotes; time never runs backwards.
        if self._now is None or ts > self._now:
            self._now = ts
        self._roll_day(self.now)

    def _send(self, request: OrderRequest | SpreadOrder) -> str:
        self.guard.record_order(self.now)
        return self.broker.submit(request, self.now)

    def _flatten(self) -> None:
        """Cancel everything except the engine's own exits, and exit every open position."""
        for order_id in self.broker.working_by_id:
            if order_id not in self._flatten_orders:
                self.broker.cancel(order_id)
        exiting = {self.broker.working_by_id[i].symbol for i in self._flatten_orders}
        for symbol, qty in self._positions().items():
            if qty != 0 and symbol not in exiting:
                side = Side.SELL if qty > 0 else Side.BUY
                self._flatten_orders.add(self._send(OrderRequest(symbol, side, abs(qty))))

    def _expire(self, day: date) -> None:
        """Settle `day`'s options still held after its close: the flatten sells everything
        it can, but an option nobody bids for can't be sold and simply expires, worthless
        if it's out of the money."""
        spy = self._quotes.get("SPY")
        when = self.guard.close_at(day)
        for symbol in [s for s, p in self.broker.positions.items() if p.qty]:
            parsed = parse_option_symbol(symbol)
            if parsed is None or parsed[0] != day:
                continue
            _, right, strike = parsed
            value = intrinsic(spy.mid, strike, right) if spy else 0.0
            if fill := self.broker.expire(symbol, round(value, 2), when):
                self._flatten_orders = {
                    i for i in self._flatten_orders if i in self.broker.working_by_id
                }
                self._track_trade(fill)
                self.strategy.on_fill(fill, self)

    def _flatten_for_news(self) -> None:
        """Get out ahead of big economic news. The strategy keeps receiving data meanwhile,
        so its indicators stay current; the guard refuses its entries until the pause ends."""
        if self.guard.news_pause(self.now) is None:
            return
        if self.broker.working_by_id or any(self._positions().values()):
            self._flatten()

    def _positions(self) -> dict[str, int]:
        return {symbol: pos.qty for symbol, pos in self.broker.positions.items()}

    def _pending_opening_qty(self) -> int:
        positions = self._positions()
        total = 0
        for req in self.broker.working_orders:
            legs = req.legs if isinstance(req, SpreadOrder) else [req]
            for leg in legs:
                held = positions.get(leg.symbol, 0)
                if held == 0 or (held > 0) == (leg.side is Side.BUY):
                    total += leg.qty
        return total

    def _roll_day(self, ts: datetime) -> None:
        day = ts.astimezone(ET).date()
        if day != self._day:
            if self._day is not None:
                self._expire(self._day)
                self.daily_pnl[self._day] = self.day_pnl
            self._day = day
            self._day_start_net = self.broker.net_pnl

    def _track_trade(self, fill: Fill) -> None:
        # A trade's result is the money in and out over its fills, fees included. Its own
        # count of open contracts says when it's done: the broker may already have
        # recorded later fills that arrived on the same quote.
        key = self._group_of.get(fill.symbol, fill.symbol)  # a spread's legs are one trade
        signed = fill.qty if fill.side is Side.BUY else -fill.qty
        self._open_qty[fill.symbol] = self._open_qty.get(fill.symbol, 0) + signed
        cash = -signed * fill.price * CONTRACT_MULTIPLIER - fill.fees
        opened, total = self._trade_start.get(key, (fill.ts, 0.0))
        symbols = key.split("/")
        if all(self._open_qty.get(s, 0) == 0 for s in symbols):
            self._trade_start.pop(key, None)
            self.trades.append(Trade(key, opened, fill.ts, total + cash))
            for symbol in symbols:
                self._group_of.pop(symbol, None)
        else:
            self._trade_start[key] = (opened, total + cash)
