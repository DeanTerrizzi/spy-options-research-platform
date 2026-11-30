from datetime import date, datetime

from spy0dte import holidays


def test_the_markets_holidays_by_the_exchanges_rules():
    assert holidays.closed(2026) == {
        date(2026, 1, 1): "New Year's Day",
        date(2026, 1, 19): "Martin Luther King Jr. Day",
        date(2026, 2, 16): "Presidents' Day",
        date(2026, 4, 3): "Good Friday",
        date(2026, 5, 25): "Memorial Day",
        date(2026, 6, 19): "Juneteenth",
        date(2026, 7, 3): "Independence Day",  # July 4 is a Saturday: the Friday is taken
        date(2026, 9, 7): "Labor Day",
        date(2026, 11, 26): "Thanksgiving",
        date(2026, 12, 25): "Christmas",
    }
    y2027 = holidays.closed(2027)
    assert y2027[date(2027, 3, 26)] == "Good Friday" and holidays.easter(2027) == date(2027, 3, 28)
    assert y2027[date(2027, 6, 18)] == "Juneteenth"  # the 19th is a Saturday
    assert y2027[date(2027, 7, 5)] == "Independence Day"  # the 4th is a Sunday
    assert y2027[date(2027, 12, 24)] == "Christmas"  # the 25th is a Saturday
    assert len(y2027) == 10
    # New Year's Day on a Sunday is taken on the Monday...
    assert holidays.holiday(date(2023, 1, 2)) == "New Year's Day"
    # ...but on a Saturday it isn't taken at all: the Friday ends the old year
    assert holidays.is_trading_day(date(2021, 12, 31)) and len(holidays.closed(2022)) == 9
    # Juneteenth has been a market holiday since 2022
    assert holidays.is_trading_day(date(2021, 6, 18)) and not holidays.is_trading_day(
        date(2022, 6, 20)
    )
    # Other years' Easters, as a check on the rule
    assert [holidays.easter(y) for y in (2023, 2024, 2025)] == [
        date(2023, 4, 9), date(2024, 3, 31), date(2025, 4, 20),
    ]  # fmt: skip


def test_counting_trading_days():
    wednesday = date(2026, 11, 25)  # the day before Thanksgiving
    assert holidays.is_trading_day(wednesday) and not holidays.is_trading_day(date(2026, 11, 26))
    assert not holidays.is_trading_day(date(2026, 11, 28))  # a Saturday
    assert holidays.next_trading_day(wednesday) == date(2026, 11, 27)  # over the holiday
    assert holidays.next_trading_day(date(2026, 11, 27)) == date(2026, 11, 30)  # and a weekend
    # ...and back (the app's Yesterday tab)
    assert holidays.previous_trading_day(date(2026, 11, 27)) == wednesday  # over the holiday
    assert holidays.previous_trading_day(date(2026, 11, 30)) == date(2026, 11, 27)
    assert holidays.previous_trading_day(date(2026, 11, 29)) == date(2026, 11, 27)  # a Sunday
    assert holidays.trading_days_from(date(2026, 11, 26), 3) == [
        date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 1),
    ]  # fmt: skip
    assert holidays.trading_days_from(wednesday, 1) == [wednesday]
    assert holidays.trading_days_from(wednesday, 0) == []


def test_the_half_day_rule_and_the_holidays_agree_but_once():
    """`history.early_close` calls Christmas Eve a half day; in 2027 it's the day Christmas
    itself is taken, so the market is shut. That's the only clash through 2030: mend
    `early_close` when the history's code is next changed (it means a full retest)."""
    from datetime import timedelta

    from spy0dte.history import early_close

    days = (date(2023, 1, 1) + timedelta(days=i) for i in range(8 * 366))
    assert [d for d in days if early_close(d) and not holidays.is_trading_day(d)] == [
        date(2027, 12, 24)
    ]


def test_the_app_knows_the_market_is_shut_on_a_holiday(tmp_path):
    from datetime import datetime

    from spy0dte.app import menubar, plan
    from spy0dte.app.learning import schedule
    from spy0dte.app.server import status
    from spy0dte.models import ET

    def at(day, hour):
        return datetime(day.year, day.month, day.day, hour, 0, tzinfo=ET)

    eve, thanksgiving, friday = date(2026, 11, 25), date(2026, 11, 26), date(2026, 11, 27)
    # The plan is for the next day the market trades
    assert plan.session_day(at(eve, 10)) == (eve, "session")
    assert plan.session_day(at(eve, 17)) == (friday, "next")
    assert plan.session_day(at(thanksgiving, 10)) == (friday, "next")
    assert plan.session_day(at(friday, 8)) == (friday, "premarket")
    # The status says so, for the sidebar's "opens..." line
    s = status(tmp_path, at(thanksgiving, 10), coverage=False)
    assert (s["holiday"], s["next_session"]) == ("Thanksgiving", str(friday))
    s = status(tmp_path, at(eve, 10), coverage=False)
    assert (s["holiday"], s["next_session"]) == (None, str(friday))
    # ...and the bot being off that day isn't a fault
    off = {"installed": True, "running": False, "market_hours": True, "closed_today": False,
           "stopped_today": False, "prices_at": None, "holiday": "Thanksgiving"}  # fmt: skip
    assert menubar.bot_state(off, at(thanksgiving, 10)) == ("Bot off for Thanksgiving", "hollow")
    assert menubar.bot_state(off | {"holiday": None}, at(eve, 10))[0] == "Bot not running"
    # Counting recorded days ahead skips it
    assert schedule(4, at(eve, 10))["first_model"] == str(eve)  # the 5th day is today's
    assert schedule(3, at(eve, 10))["first_model"] == str(friday)  # ...the next, Friday's


def test_the_night_is_measured_from_the_last_sessions_real_close():
    """After a half day the market closed at 1 PM (the futures at 1:15), so there's no 4 PM
    price to measure the night from (2026-11-30: the briefing had no futures reading)."""
    from spy0dte.models import ET

    assert holidays.session_close(date(2026, 11, 27)).hour == 13  # the day after Thanksgiving
    assert holidays.session_close(date(2026, 11, 25)).hour == 16
    assert holidays.last_close(date(2026, 11, 30)) == datetime(2026, 11, 27, 13, tzinfo=ET)
    assert holidays.last_close(date(2026, 9, 8)) == datetime(2026, 9, 4, 16, tzinfo=ET)  # Labor Day
