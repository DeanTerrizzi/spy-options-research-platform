"""Option math: the value of a same-day option, the volatility its price implies, and its
Greeks (how its price changes with SPY, with time, and with volatility).

Computed from recorded bid/ask quotes, so every recorded day has them, in backtests
exactly as live. Same-day options lose value by the minute, so time is measured in
calendar seconds to the close, and interest is ignored: over one day it barely matters.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

SECONDS_PER_YEAR = 365 * 24 * 3600
HOURS_PER_YEAR = 365 * 24


def _cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _pdf(x: float) -> float:
    return math.exp(-x * x / 2) / math.sqrt(2 * math.pi)


def intrinsic(spot: float, strike: float, right: str) -> float:
    """What the option would be worth if it expired right now."""
    return max(spot - strike, 0.0) if right == "C" else max(strike - spot, 0.0)


def black_scholes(spot: float, strike: float, years: float, vol: float, right: str) -> float:
    """Option value with no interest or dividends: close enough for one day."""
    if years <= 0 or vol <= 0:
        return intrinsic(spot, strike, right)
    sd = vol * math.sqrt(years)
    d1 = (math.log(spot / strike) + sd * sd / 2) / sd
    d2 = d1 - sd
    if right == "C":
        return spot * _cdf(d1) - strike * _cdf(d2)
    return strike * _cdf(-d2) - spot * _cdf(-d1)


def implied_vol(price: float, spot: float, strike: float, years: float, right: str) -> float | None:
    """The volatility that makes the option worth `price`, or None if no volatility does
    (e.g. a price at or below what the option is worth right now)."""
    if years <= 0 or price <= intrinsic(spot, strike, right) + 1e-9:
        return None
    low, high = 1e-4, 10.0
    if black_scholes(spot, strike, years, high, right) < price:
        return None
    for _ in range(80):  # bisection: the value rises steadily with volatility
        mid = (low + high) / 2
        if black_scholes(spot, strike, years, mid, right) < price:
            low = mid
        else:
            high = mid
    return (low + high) / 2


@dataclass(frozen=True, slots=True)
class Greeks:
    delta: float  # option price change per $1 of SPY: calls 0 to 1, puts -1 to 0
    gamma: float  # how fast delta changes per $1 of SPY
    theta_per_hour: float  # value lost per hour with SPY standing still (negative)
    vega: float  # price change per 1 percentage point of volatility


def greeks(spot: float, strike: float, years: float, vol: float, right: str) -> Greeks:
    if years <= 0 or vol <= 0:
        itm = (spot > strike) if right == "C" else (spot < strike)
        delta = (1.0 if itm else 0.0) * (1 if right == "C" else -1)
        return Greeks(delta, 0.0, 0.0, 0.0)
    sd = vol * math.sqrt(years)
    d1 = (math.log(spot / strike) + sd * sd / 2) / sd
    delta = _cdf(d1) if right == "C" else _cdf(d1) - 1
    gamma = _pdf(d1) / (spot * sd)
    theta_per_year = -spot * _pdf(d1) * vol / (2 * math.sqrt(years))
    vega = spot * _pdf(d1) * math.sqrt(years) / 100
    return Greeks(delta, gamma, theta_per_year / HOURS_PER_YEAR, vega)


def expected_daily_move(spot: float, vix1d: float) -> float:
    """The one-day move, in dollars, that VIX1D (annualized, in percent) implies."""
    return spot * vix1d / 100 / math.sqrt(252)
