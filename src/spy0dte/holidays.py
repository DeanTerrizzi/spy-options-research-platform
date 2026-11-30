"""The days the US stock market is closed, by the exchange's standing rules.

The bot never needs this to trade: each morning it learns the day's hours from tastytrade,
and on a holiday the trader finds the market shut and stops. What needs it is everything
that looks ahead without the feed: the app's "opens tomorrow", the plan for the next
session, and any date worked out by counting trading days ("grades start after three more").

The New York Stock Exchange closes on ten holidays a year. One that falls on a Sunday is
taken on the Monday; one on a Saturday, on the Friday before, except New Year's Day, when
that Friday would be the last day of the old year. Days that close early at 1 PM are
`history.early_close`. A closure nobody planned (a day of mourning, a storm) isn't known
here.
"""

from __future__ import annotations

import functools
from datetime import date, datetime, time, timedelta

MONDAY, THURSDAY, FRIDAY, SATURDAY, SUNDAY = 0, 3, 4, 5, 6


def easter(year: int) -> date:
    """Easter Sunday, by the calendar's own rule (the "anonymous Gregorian" computation)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    g = (b - (b + 8) // 25 + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    n = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * n) // 451
    month, day = divmod(h + n - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _nth(year: int, month: int, weekday: int, n: int) -> date:
    """The `n`-th such weekday of the month; n = -1 is the last."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _taken(day: date) -> date:
    """The day off for a holiday on a fixed date: itself, or the nearest weekday."""
    if day.weekday() == SATURDAY:
        return day - timedelta(days=1)
    if day.weekday() == SUNDAY:
        return day + timedelta(days=1)
    return day


@functools.lru_cache(maxsize=64)
def closed(year: int) -> dict[date, str]:
    """The year's holidays on which the market is closed, with their names."""
    found = {
        _nth(year, 1, MONDAY, 3): "Martin Luther King Jr. Day",
        _nth(year, 2, MONDAY, 3): "Presidents' Day",
        easter(year) - timedelta(days=2): "Good Friday",
        _nth(year, 5, MONDAY, -1): "Memorial Day",
        _taken(date(year, 7, 4)): "Independence Day",
        _nth(year, 9, MONDAY, 1): "Labor Day",
        _nth(year, 11, THURSDAY, 4): "Thanksgiving",
        _taken(date(year, 12, 25)): "Christmas",
    }
    new_year = date(year, 1, 1)
    if new_year.weekday() != SATURDAY:  # on a Saturday, the Friday is the old year's last day
        found[_taken(new_year)] = "New Year's Day"
    if year >= 2022:  # a market holiday since then
        found[_taken(date(year, 6, 19))] = "Juneteenth"
    return found


def holiday(day: date) -> str | None:
    """The holiday the market is closed for on `day`, if it is."""
    return closed(day.year).get(day)


def is_trading_day(day: date) -> bool:
    return day.weekday() < SATURDAY and holiday(day) is None


def next_trading_day(day: date) -> date:
    """The first trading day after `day`."""
    day += timedelta(days=1)
    while not is_trading_day(day):
        day += timedelta(days=1)
    return day


def previous_trading_day(day: date) -> date:
    """The last trading day before `day`."""
    day -= timedelta(days=1)
    while not is_trading_day(day):
        day -= timedelta(days=1)
    return day


def session_close(day: date) -> datetime:
    """When `day`'s regular session closes, New York time: 1 PM on the exchange's half days
    (`history.early_close`'s rule), else 4 PM."""
    from spy0dte.history import early_close
    from spy0dte.models import ET

    return datetime.combine(day, time(13) if early_close(day) else time(16), tzinfo=ET)


def last_close(day: date) -> datetime:
    """When the trading day before `day` closed: what the night before `day` is measured from
    (after a half day, 1 PM; after a holiday, the day before it)."""
    return session_close(previous_trading_day(day))


def trading_days_from(start: date, count: int) -> list[date]:
    """The first `count` trading days on or after `start`."""
    days = []
    day = start if is_trading_day(start) else next_trading_day(start)
    while len(days) < count:
        days.append(day)
        day = next_trading_day(day)
    return days
