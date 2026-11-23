"""Which longer-dated SPY options the recorder keeps for research on swing trades (recorder.py,
data/swing/). Nothing trades on them, so this isn't trading code: changing it starts no new
run, as a change to the recorder itself would.

A trade held for days is priced when it's bought and again when it's sold, so the same
contracts have to be recorded day after day. Expiries chosen by their distance from today
moved every day (on 2026-10-19 to 22 the "week out" was Oct 26, 27, 28, then 29), so they
are the standard ones: the next Friday at least 5 days out (recorded for a week), and the
next two monthly expirations (third Fridays) at least 14 days out (each recorded for a month
or more). The strikes are the 15 on each side of SPY, so a few days' move stays in range.

It also says which options a few days from expiry the recorder keeps for research on day
trades in them (2026-11-07, the owner's: docs/DAYS-TO-EXPIRY.md, data/near/): every expiry 1 to
`NEAR_DAYS` calendar days out, the 15 strikes on each side of SPY, bid and ask once a minute.

It imports nothing heavy: the live recorder loads it.
"""

from __future__ import annotations

from datetime import date, timedelta

SWING_STRIKES_EACH_SIDE = 15
SWING_EVERY = timedelta(minutes=5)  # how often the recorder saves their quotes and Greeks
WEEK_OUT = 5  # days: the Friday expiry recorded is at least this far off
MONTH_OUT = 14  # days: the monthly expirations recorded are at least this far off
MONTHLIES = 2
NEAR_DAYS = 7  # the options expiring 1 to this many calendar days out
NEAR_STRIKES_EACH_SIDE = 15
NEAR_EVERY = timedelta(minutes=1)  # how often the recorder saves their bid and ask


def _monthly(listed: list[date], year: int, month: int) -> date | None:
    """A month's standard expiration: its third Friday, or the listed day before it when
    that Friday is a holiday."""
    in_week = [d for d in listed if d.year == year and d.month == month and 15 <= d.day <= 21]
    fridays = [d for d in in_week if d.weekday() == 4]
    return fridays[0] if fridays else (max(in_week) if in_week else None)


def swing_expiries(expiries, today: date) -> list[date]:
    """The expiries to record today, from those listed: the next Friday at least `WEEK_OUT`
    days off, then the next `MONTHLIES` monthly expirations at least `MONTH_OUT` days off."""
    listed = sorted(expiries)
    chosen: list[date] = []
    fridays = [d for d in listed if d.weekday() == 4 and (d - today).days >= WEEK_OUT]
    if fridays:
        chosen.append(fridays[0])
    year, month = today.year, today.month
    for _ in range(24):  # look up to two years ahead
        found = _monthly(listed, year, month)
        if found and (found - today).days >= MONTH_OUT and found not in chosen:
            chosen.append(found)
            if len(chosen) - (1 if fridays else 0) == MONTHLIES:
                break
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return chosen


def near_expiries(expiries, today: date) -> list[date]:
    """The expiries 1 to `NEAR_DAYS` calendar days after today, from those listed."""
    return sorted(d for d in expiries if 0 < (d - today).days <= NEAR_DAYS)
