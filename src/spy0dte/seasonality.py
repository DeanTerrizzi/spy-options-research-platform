"""Calendar effects: days the market has tended to behave differently.

- Fed decision days (from the economic calendar): stocks have tended to rise in the hours
  before a scheduled FOMC announcement (Lucca & Moench, 2015, "The Pre-FOMC Announcement
  Drift", Journal of Finance), though studies since find it weaker after 2015.
- The turn of the month: the last trading day of a month and the first three of the next
  have carried much of the stock market's gains (McConnell & Xu, 2008, "Equity Returns at
  the Turn of the Month", Financial Analysts Journal); partly overnight, so less of it is
  there to trade within the day.
- Monthly options expiration, the third Friday: open interest is at its largest, so
  pinning to heavily held strikes is strongest (Ni, Pearson & Poteshman, 2005).

Market holidays aren't known here, so trading days are counted as weekdays; a holiday
next to a month's end can shift the turn of the month by a day.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta

from spy0dte.news import EconomicEvent

FED_DECISION_NAMES = ("Federal Funds Rate", "FOMC Statement")


def is_fed_day(day: date, events: Iterable[EconomicEvent]) -> bool:
    """A scheduled FOMC decision is announced on `day`."""
    return any(e.day == day and any(n in e.name for n in FED_DECISION_NAMES) for e in events)


def _weekdays(start: date, end: date) -> list[date]:
    days, d = [], start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def turn_of_month(day: date) -> bool:
    """The last trading day of a month, or one of the first three of the next."""
    first = day.replace(day=1)
    next_month = (first + timedelta(days=32)).replace(day=1)
    this_month = _weekdays(first, next_month - timedelta(days=1))
    return day in this_month[:3] or day == this_month[-1]


def monthly_expiration(day: date) -> bool:
    """The third Friday of the month, when the monthly options expire."""
    return day.weekday() == 4 and 15 <= day.day <= 21
