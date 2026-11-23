"""Hard safety limits that every order passes through, whatever the strategy wants.

Orders that open or add to a position are checked against every limit. Orders that
reduce a position are always allowed, so the bot can always get out.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from spy0dte.models import (
    ET,
    OrderRequest,
    Side,
    SpreadOrder,
    ny_day,
    parse_option_symbol,
    require_aware,
)
from spy0dte.news import EconomicEvent

MARKET_OPEN = time(9, 30)
REGULAR_CLOSE = time(16, 0)


@dataclass(frozen=True, slots=True)
class RiskLimits:
    # Placeholder amounts for paper trading. Set these deliberately before any real money.
    max_daily_loss: float = 200.0  # dollars, after fees, including open positions
    # Across all symbols, including unfilled opening orders. Each leg counts, so a one-lot
    # iron condor (four legs) is four contracts.
    max_open_contracts: int = 4
    # Averaging more than 390 option orders a day for a month gets an account reclassified
    # as a "professional" customer, with higher fees and costlier data. Every cancel/replace
    # counts as an order, so keep a wide margin.
    max_orders_per_day: int = 300
    # SPY options settle into shares, and brokers may force-close expiring positions late in
    # the day. Stop opening trades well before the close and be flat before it.
    stop_entries_before_close: timedelta = timedelta(minutes=30)
    flatten_before_close: timedelta = timedelta(minutes=15)
    # Selling an option you don't own, on its own ("naked"), can lose without limit. Credit
    # spreads may sell one only in the same order as buying a protective one further out.
    allow_short: bool = False
    # Scheduled economic news (news.py): around high-impact releases during market hours,
    # no new positions from `news_pause_before` before one until `news_pause_after` after,
    # and open positions are closed as the pause begins. Right after big news SPY can jump
    # either way within seconds, and option spreads widen.
    news_pause: bool = True
    news_pause_before: timedelta = timedelta(minutes=5)
    news_pause_after: timedelta = timedelta(minutes=10)
    # Two pauses less than this apart are one: a trade opened between them would be closed
    # minutes later (the Fed's 2 PM decision and its 2:30 press conference leave 15 minutes).
    news_pause_join: timedelta = timedelta(minutes=30)
    news_pause_impacts: tuple[str, ...] = ("high",)


def pause_windows(
    events: Iterable[EconomicEvent], limits: RiskLimits
) -> list[tuple[datetime, datetime, EconomicEvent]]:
    """When trading pauses for a day's `events`, in time order: from `news_pause_before` each
    high-impact release during market hours until `news_pause_after` it, a pause that ends
    less than `news_pause_join` before the next one running on to it."""
    if not limits.news_pause:
        return []
    pauses = sorted(
        (
            (e.when - limits.news_pause_before, e.when + limits.news_pause_after, e)
            for e in events
            if e.impact in limits.news_pause_impacts and e.during_market_hours
        ),
        key=lambda p: p[0],
    )
    for i in range(len(pauses) - 1):
        start, end, event = pauses[i]
        if pauses[i + 1][0] - end < limits.news_pause_join:
            pauses[i] = (start, max(end, pauses[i + 1][0]), event)
    return pauses


class RiskGuard:
    """Tracks one trading day at a time. It resets itself when the New York date changes.

    `early_closes` maps dates to their close time. On early-close days (for example the
    day after Thanksgiving) the market closes at 1:00 PM ET and the cutoffs move with it.
    `news` is the economic calendar, for pausing around big releases.
    """

    def __init__(
        self,
        limits: RiskLimits,
        early_closes: Mapping[date, time] | None = None,
        news: Iterable[EconomicEvent] = (),
    ):
        self.limits = limits
        self.early_closes = dict(early_closes or {})
        self._news: dict[date, list[EconomicEvent]] = defaultdict(list)
        for event in news:
            self._news[event.day].append(event)
        self._day: date | None = None
        self._day_start = self._day_end = self._stop_entries_at = self._flatten_at = None
        self._pauses: list[tuple[datetime, datetime, EconomicEvent]] = []
        self._orders_today = 0
        self._halted_reason: str | None = None

    def close_at(self, day: date) -> datetime:
        """When `day`'s market closes, and its same-day options expire."""
        return datetime.combine(day, self.early_closes.get(day, REGULAR_CLOSE), tzinfo=ET)

    def news_today(self, now: datetime) -> list[EconomicEvent]:
        """The day's scheduled economic news, including releases before the open."""
        self._roll_day(now)
        return self._news.get(self._day, [])

    def news_pause(self, now: datetime) -> EconomicEvent | None:
        """The news event trading is paused for at `now`, if any."""
        self._roll_day(now)
        for start, end, event in self._pauses:
            if start <= now < end:
                return event
        return None

    def entry_block(self, now: datetime) -> str | None:
        """Why no new position may open at `now` (the news pause, the cutoff before the
        close, ...), or None if one may."""
        self._roll_day(now)
        return self._entry_reason(now, now.astimezone(ET))

    def set_early_close(self, day: date, close: time) -> None:
        """Note that `day` closes early, e.g. at 1 PM on the day after Thanksgiving."""
        self.early_closes[day] = close
        if day == self._day:
            self._set_cutoffs(day)

    @property
    def orders_today(self) -> int:
        return self._orders_today

    @property
    def halted_reason(self) -> str | None:
        """Why trading stopped for the rest of the day, or None if it hasn't."""
        return self._halted_reason

    def check(
        self,
        request: OrderRequest,
        now: datetime,
        positions: Mapping[str, int],
        pending_opening_qty: int,
        day_pnl: float,
    ) -> str | None:
        """Return the reason to reject this order, or None if it may be sent.

        `positions` maps symbols to signed contract counts. `pending_opening_qty` is the
        number of contracts in working orders that would open or add to positions.
        `day_pnl` is today's profit after fees, including open positions.
        """
        self._roll_day(now)
        self._update_halt(now, day_pnl)
        local = now.astimezone(ET)

        held = positions.get(request.symbol, 0)
        if _only_reduces(request, held):
            return None

        if reason := self._entry_reason(now, local):
            return reason
        if self._orders_today >= self.limits.max_orders_per_day:
            return f"daily order limit of {self.limits.max_orders_per_day} reached"
        signed = request.qty if request.side is Side.BUY else -request.qty
        if held + signed < 0 and not self.limits.allow_short:
            return "order would open a short position"
        added = abs(held + signed) - abs(held)  # contracts held after the fill minus now
        open_contracts = sum(abs(q) for q in positions.values()) + pending_opening_qty
        if open_contracts + added > self.limits.max_open_contracts:
            return f"would exceed {self.limits.max_open_contracts} open contracts"
        return None

    def check_spread(
        self,
        order: SpreadOrder,
        now: datetime,
        positions: Mapping[str, int],
        pending_opening_qty: int,
        day_pnl: float,
    ) -> str | None:
        """Like `check`, for a spread: every leg is checked, and a sold option must be
        covered by a bought one further out in the same order."""
        self._roll_day(now)
        self._update_halt(now, day_pnl)
        requests = [OrderRequest(leg.symbol, leg.side, leg.qty) for leg in order.legs]
        if all(_only_reduces(r, positions.get(r.symbol, 0)) for r in requests):
            return None  # closing a spread is always allowed
        if reason := self._entry_reason(now, now.astimezone(ET)):
            return reason
        if self._orders_today + len(order.legs) > self.limits.max_orders_per_day:
            return f"daily order limit of {self.limits.max_orders_per_day} reached"
        if uncovered := _uncovered_short(order, positions):
            return f"{uncovered} would be sold without protection bought in the same order"
        added = sum(r.qty for r in requests if not _only_reduces(r, positions.get(r.symbol, 0)))
        open_contracts = sum(abs(q) for q in positions.values()) + pending_opening_qty
        if open_contracts + added > self.limits.max_open_contracts:
            return f"would exceed {self.limits.max_open_contracts} open contracts"
        return None

    def _entry_reason(self, now: datetime, local: datetime) -> str | None:
        """Why no new position may open right now, if there's a reason."""
        if self._halted_reason:
            return f"trading halted for the day: {self._halted_reason}"
        if local.time() < MARKET_OPEN:
            return "market is not open yet"
        if paused_for := self.news_pause(now):
            return f"paused for economic news: {paused_for.describe()}"
        if now >= self._stop_entries_at:
            return "too close to the close to open new positions"
        return None

    def record_order(self, now: datetime) -> None:
        """Count an order sent to the broker, including cancel/replaces and exits."""
        self._roll_day(now)
        self._orders_today += 1

    def must_flatten(self, now: datetime, day_pnl: float) -> bool:
        """True when the bot should close every position and cancel every opening order."""
        self._roll_day(now)
        self._update_halt(now, day_pnl)
        return self._halted_reason is not None or now >= self._flatten_at

    def _roll_day(self, now: datetime) -> None:
        if self._day_start is not None and self._day_start <= now < self._day_end:
            return  # the same day as last time: the common, fast case
        self._day, self._day_start, self._day_end = ny_day(require_aware(now))
        self._orders_today = 0
        self._halted_reason = None
        self._set_cutoffs(self._day)

    def _set_cutoffs(self, day: date) -> None:
        close = datetime.combine(day, self.early_closes.get(day, REGULAR_CLOSE), tzinfo=ET)
        self._stop_entries_at = close - self.limits.stop_entries_before_close
        self._flatten_at = close - self.limits.flatten_before_close
        self._pauses = pause_windows(self._news.get(day, []), self.limits)

    def _update_halt(self, now: datetime, day_pnl: float) -> None:
        if self._halted_reason is None and day_pnl <= -self.limits.max_daily_loss:
            self._halted_reason = (
                f"daily loss limit of ${self.limits.max_daily_loss:,.2f} hit at "
                f"{now.astimezone(ET):%H:%M:%S}"
            )


def _uncovered_short(order: SpreadOrder, positions: Mapping[str, int]) -> str | None:
    """A leg that would sell an option short without a bought option of the same expiry and
    type in the same order to cap the loss, if there is one. Any strike caps it: further out
    of the money makes a credit spread (the loss is the width minus the credit), closer in
    a debit spread (the loss is what was paid)."""
    bought = [
        (parse_option_symbol(leg.symbol), leg.qty) for leg in order.legs if leg.side is Side.BUY
    ]
    spare = {i: qty for i, (_, qty) in enumerate(bought)}
    for leg in order.legs:
        if leg.side is not Side.SELL or positions.get(leg.symbol, 0) > 0:
            continue  # buying, or selling one already owned
        short = parse_option_symbol(leg.symbol)
        need = leg.qty
        for i, (long, _) in enumerate(bought):
            if need == 0:
                break
            if short is None or long is None or long[:2] != short[:2]:
                continue  # a different expiry or type
            if spare[i]:
                used = min(spare[i], need)
                spare[i] -= used
                need -= used
        if need:
            return leg.symbol
    return None


def _only_reduces(request: OrderRequest, held: int) -> bool:
    """True if the order shrinks an existing position without flipping it."""
    if held > 0:
        return request.side is Side.SELL and request.qty <= held
    if held < 0:
        return request.side is Side.BUY and request.qty <= -held
    return False
