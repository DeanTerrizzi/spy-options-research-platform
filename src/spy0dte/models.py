"""Core data types shared by the backtester, paper trading, and live trading."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import Enum
from functools import cache
from zoneinfo import ZoneInfo

# Exchange time. Every trading rule (open, close, cutoffs) is defined in New York time.
ET = ZoneInfo("America/New_York")

# One SPY option contract controls 100 shares, so a $1.00 premium costs $100.
CONTRACT_MULTIPLIER = 100


class Side(Enum):
    BUY = "buy"
    SELL = "sell"


@dataclass(frozen=True, slots=True)
class Quote:
    """Best bid and ask for one option contract at a moment in time."""

    symbol: str
    ts: datetime  # must be timezone-aware
    bid: float
    ask: float

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2

    @property
    def is_tradeable(self) -> bool:
        """False for empty or crossed quotes, which show up in real data and must not fill."""
        return self.ask > 0 and self.bid >= 0 and self.bid <= self.ask


@dataclass(frozen=True, slots=True)
class Bar:
    """Trades in one symbol over a time interval: a candlestick with volume."""

    symbol: str
    start: datetime  # must be timezone-aware
    end: datetime  # the bar is only known once this moment has passed
    open: float
    high: float
    low: float
    close: float
    volume: float
    # When the bot learns of the bar, if later than `end`. Live, a bar only counts as final a
    # few seconds after it ends; backtests set this too so they don't act sooner than live.
    available: datetime | None = None

    @property
    def ts(self) -> datetime:
        """When the bar becomes available, for ordering it among quotes."""
        return self.available or self.end


@dataclass(frozen=True, slots=True)
class OrderRequest:
    """What a strategy asks for. The broker turns it into a working order."""

    symbol: str
    side: Side
    qty: int
    limit_price: float | None = None  # None means a market order

    def __post_init__(self) -> None:
        if self.qty <= 0:
            raise ValueError(f"qty must be positive, got {self.qty}")
        if self.limit_price is not None and self.limit_price <= 0:
            raise ValueError(f"limit_price must be positive, got {self.limit_price}")


@dataclass(frozen=True, slots=True)
class Leg:
    symbol: str
    side: Side
    qty: int


@dataclass(frozen=True, slots=True)
class SpreadOrder:
    """Several option legs that fill together or not at all, like a broker's combo order.

    `limit_credit` is the least net credit per share to accept (sold legs' bids minus
    bought legs' asks); a negative value is the most net debit to pay. None means at market.
    """

    legs: tuple[Leg, ...]
    limit_credit: float | None = None

    def __post_init__(self) -> None:
        if len(self.legs) < 2:
            raise ValueError("a spread needs at least two legs")
        if any(leg.qty <= 0 for leg in self.legs):
            raise ValueError("every leg's qty must be positive")

    @property
    def symbol(self) -> str:
        """The spread's name, from its legs: e.g. SPY260929P00760000/SPY260929P00758000."""
        return spread_symbol(leg.symbol for leg in self.legs)


def spread_symbol(symbols) -> str:
    return "/".join(symbols)


@dataclass(frozen=True, slots=True)
class Fill:
    order_id: str
    symbol: str
    side: Side
    qty: int
    price: float  # premium per share, as quoted
    fees: float  # total dollars for this fill: commission plus pass-through fees
    ts: datetime


def ny_day(ts: datetime) -> tuple[date, datetime, datetime]:
    """The New York date `ts` falls on, with that day's start and end.

    Checking `start <= ts < end` is much cheaper than converting every timestamp to New
    York time, which matters when a backtest handles millions of quotes.
    """
    day = ts.astimezone(ET).date()
    start = datetime.combine(day, time(0), tzinfo=ET)
    return day, start, datetime.combine(day + timedelta(days=1), time(0), tzinfo=ET)


def require_aware(ts: datetime) -> datetime:
    """Reject naive datetimes: mixing time zones silently is a classic trading-bot bug."""
    if ts.tzinfo is None or ts.utcoffset() is None:
        raise ValueError(f"datetime must be timezone-aware, got {ts!r}")
    return ts


OPTION_ROOT = "SPY"


@cache
def parse_option_symbol(symbol: str) -> tuple[date, str, float] | None:
    """Split SPY260928C00650000 into (2026-09-28, "C", 650.0). None for non-options."""
    if len(symbol) != len(OPTION_ROOT) + 15 or not symbol.startswith(OPTION_ROOT):
        return None
    rest = symbol[len(OPTION_ROOT) :]
    try:
        expiry = datetime.strptime(rest[:6], "%y%m%d").date()
        return expiry, rest[6], int(rest[7:]) / 1000
    except ValueError:
        return None
