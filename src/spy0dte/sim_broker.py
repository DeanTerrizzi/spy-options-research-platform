"""A simulated broker that fills orders against quotes, for backtests and paper trading.

The fill rules are deliberately pessimistic. Good backtest results that come from
unrealistic fills are the most common way a trading bot looks profitable on paper
and loses money live.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from spy0dte.fees import FeeModel
from spy0dte.models import (
    CONTRACT_MULTIPLIER,
    Fill,
    OrderRequest,
    Quote,
    Side,
    SpreadOrder,
    require_aware,
)


@dataclass(slots=True)
class Position:
    qty: int = 0  # contracts; positive is long, negative is short
    avg_price: float = 0.0  # average entry premium per share


@dataclass(frozen=True, slots=True)
class _WorkingOrder:
    id: str
    request: OrderRequest | SpreadOrder
    fillable_from: datetime  # the earliest moment the order can reach the market


class SimBroker:
    """Fills orders the way a real market would treat a small retail order, or worse.

    - Buys fill at the ask and sells at the bid, never at the midpoint.
    - An order can only fill on a quote that arrives at least `latency` after it was
      submitted, to mimic the round trip to a real broker.
    - A limit order fills only when the market reaches it: a buy limit needs the ask to be
      at or below the limit. A limit order resting at the bid is never assumed to fill.
    - A spread's legs fill together, each at its own bid (sold) or ask (bought), and only
      when that net price meets the spread's limit.
    """

    def __init__(
        self, fees: FeeModel | None = None, latency: timedelta = timedelta(milliseconds=250)
    ) -> None:
        self.fees = fees or FeeModel()
        self.latency = latency
        self.positions: dict[str, Position] = {}
        self.fills: list[Fill] = []
        self.realized_pnl = 0.0  # dollars, before fees
        self.total_fees = 0.0
        self._working: dict[str, _WorkingOrder] = {}
        self._last_quotes: dict[str, Quote] = {}
        self._next_id = 1

    def submit(self, request: OrderRequest | SpreadOrder, now: datetime) -> str:
        """Accept an order and return its id. It fills later, from `on_quote`."""
        require_aware(now)
        order_id = f"sim-{self._next_id}"
        self._next_id += 1
        self._working[order_id] = _WorkingOrder(order_id, request, now + self.latency)
        return order_id

    def cancel(self, order_id: str) -> bool:
        """Cancel a working order. Returns False if it already filled or never existed."""
        return self._working.pop(order_id, None) is not None

    @property
    def working_orders(self) -> list[OrderRequest | SpreadOrder]:
        return [order.request for order in self._working.values()]

    @property
    def working_by_id(self) -> dict[str, OrderRequest | SpreadOrder]:
        return {order_id: order.request for order_id, order in self._working.items()}

    def on_quote(self, quote: Quote) -> list[Fill]:
        """Feed the next quote in time order. Returns any fills it caused."""
        require_aware(quote.ts)
        self._last_quotes[quote.symbol] = quote
        if not quote.is_tradeable:
            return []

        fills = []
        for order in list(self._working.values()):
            req = order.request
            if isinstance(req, SpreadOrder):
                if quote.ts >= order.fillable_from and quote.symbol in req.symbol.split("/"):
                    fills += self._try_spread(order, quote.ts)
                continue
            if req.symbol != quote.symbol or quote.ts < order.fillable_from:
                continue
            price = quote.ask if req.side is Side.BUY else quote.bid
            if price <= 0:  # no bid: nobody is buying this contract right now
                continue
            if req.limit_price is not None and not _limit_reached(req, price):
                continue
            del self._working[order.id]
            fills.append(self._fill(order.id, req, price, quote.ts))
        return fills

    def unrealized_pnl(self) -> float:
        """Open positions valued at what closing them would get right now.

        Longs are valued at the bid and shorts at the ask, not at the midpoint.
        """
        total = 0.0
        for symbol, pos in self.positions.items():
            quote = self._last_quotes.get(symbol)
            if pos.qty == 0 or quote is None:
                continue
            exit_price = quote.bid if pos.qty > 0 else quote.ask
            total += (exit_price - pos.avg_price) * pos.qty * CONTRACT_MULTIPLIER
        return total

    @property
    def net_pnl(self) -> float:
        """Realized profit after fees, plus open positions valued as in `unrealized_pnl`."""
        return self.realized_pnl - self.total_fees + self.unrealized_pnl()

    def expire(self, symbol: str, value: float, ts: datetime) -> Fill | None:
        """Settle an option at expiry at `value` per share (what it's worth in the money,
        0 out of it), with no fees, and cancel any orders still working on it."""
        for order_id, order in list(self._working.items()):
            if symbol in order.request.symbol.split("/"):  # a single option, or a spread's leg
                del self._working[order_id]
        pos = self.positions.get(symbol)
        if pos is None or pos.qty == 0:
            return None
        side = Side.SELL if pos.qty > 0 else Side.BUY
        fill = Fill(f"expired-{symbol}", symbol, side, abs(pos.qty), value, 0.0, ts)
        self._record(fill)
        return fill

    def restore_fill(self, fill: Fill) -> None:
        """Re-apply a fill from an earlier run, e.g. after a restart mid-day."""
        self._record(fill)

    def _try_spread(self, order: _WorkingOrder, ts: datetime) -> list[Fill]:
        """Fill every leg at once if all are quoted and the net price meets the limit."""
        req = order.request
        assert isinstance(req, SpreadOrder)
        prices = []
        for leg in req.legs:
            quote = self._last_quotes.get(leg.symbol)
            if quote is None or not quote.is_tradeable:
                return []
            price = quote.ask if leg.side is Side.BUY else quote.bid
            if price <= 0:
                return []
            prices.append(price)
        credit = sum(
            (p if leg.side is Side.SELL else -p) * leg.qty
            for leg, p in zip(req.legs, prices, strict=True)
        )
        if req.limit_credit is not None and credit < req.limit_credit - 1e-9:
            return []
        del self._working[order.id]
        return [
            self._fill(order.id, OrderRequest(leg.symbol, leg.side, leg.qty), price, ts)
            for leg, price in zip(req.legs, prices, strict=True)
        ]

    def _fill(self, order_id: str, req: OrderRequest, price: float, ts: datetime) -> Fill:
        fees = self.fees.order_fees(req.side, req.qty, price)
        fill = Fill(order_id, req.symbol, req.side, req.qty, price, fees, ts)
        self._record(fill)
        return fill

    def _record(self, fill: Fill) -> None:
        self.fills.append(fill)
        self.total_fees += fill.fees
        pos = self.positions.setdefault(fill.symbol, Position())
        self.realized_pnl += _apply_fill(pos, fill.side, fill.qty, fill.price)


def _limit_reached(req: OrderRequest, price: float) -> bool:
    assert req.limit_price is not None
    if req.side is Side.BUY:
        return price <= req.limit_price
    return price >= req.limit_price


def _apply_fill(pos: Position, side: Side, qty: int, price: float) -> float:
    """Update the position for a fill. Returns the realized profit in dollars, before fees."""
    signed = qty if side is Side.BUY else -qty
    if pos.qty == 0 or (pos.qty > 0) == (signed > 0):
        # Opening or adding: the average entry price moves toward this fill.
        total = abs(pos.qty) + qty
        pos.avg_price = (pos.avg_price * abs(pos.qty) + price * qty) / total
        pos.qty += signed
        return 0.0

    # Reducing, closing, or flipping to the other side.
    closed = min(qty, abs(pos.qty))
    direction = 1 if pos.qty > 0 else -1
    realized = (price - pos.avg_price) * closed * direction * CONTRACT_MULTIPLIER
    pos.qty += signed
    if pos.qty == 0:
        pos.avg_price = 0.0
    elif closed < qty:  # flipped: the leftover contracts opened at this fill's price
        pos.avg_price = price
    return realized
