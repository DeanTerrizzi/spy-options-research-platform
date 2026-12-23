"""SPY's night, from the last close to the open (overnight_session.py)."""

import csv
from datetime import UTC, date, datetime

from spy0dte import overnight_session as o
from spy0dte.models import ET


def et(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=ET)


FRIDAY, MONDAY = date(2026, 12, 4), date(2026, 12, 7)  # the first weekend of 23-hour trading


def alpaca(minutes_at: list[datetime]):
    """Answers Alpaca's bars request with one candle at each of `minutes_at`, for any symbol."""
    asked = []

    def get(url, keys):
        asked.append(url)
        symbol = url.split("symbols=")[1].split("&")[0]
        bars = [{"t": m.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "o": 1, "h": 1, "l": 1,
                 "c": 1, "v": 10} for m in minutes_at]  # fmt: skip
        return {"bars": {symbol: bars}, "next_page_token": None}

    return get, asked


class Said:
    said = trouble = None

    def note(self, text):
        self.said = text

    def problem(self, text):
        self.trouble = text


def test_the_night_runs_from_the_last_close_to_the_open_and_is_split_in_three():
    assert o.span(MONDAY) == (et(FRIDAY, 16), et(MONDAY, 9, 30))
    assert o.span(date(2026, 11, 30))[0] == et(date(2026, 11, 27), 13)  # after a half day
    assert o.part_of(et(FRIDAY, 17)) == "after hours"
    assert o.part_of(et(date(2026, 12, 6), 21)) == o.part_of(et(MONDAY, 3)) == "night"
    assert o.part_of(et(MONDAY, 8)) == "before the open"
    assert o.part_of(et(date(2026, 11, 27), 14)) == "after hours"  # a half day's afternoon


def test_each_day_is_kept_once_with_its_parts_counted(tmp_path):
    minutes = [
        et(FRIDAY, 17),
        et(date(2026, 12, 6), 21, 5),
        et(MONDAY, 2),
        et(MONDAY, 9),
        et(MONDAY, 9, 30),
    ]  # fmt: skip  (the last is the open: left out)
    get, asked = alpaca(minutes)
    said = Said()
    words = o.keep(tmp_path, MONDAY, said, keys=("k", "s"), get=get)
    assert "Mon 12/07: SPY 1 after hours, 2 night, 1 before the open minutes" in words
    assert said.trouble is None
    with o.path_of(tmp_path, MONDAY).open() as f:
        rows = list(csv.reader(f))
    assert rows[0] == o.HEADER and {r[0] for r in rows[1:]} == {"SPY", "QQQ"} and len(rows) == 9
    before = len(asked)
    o.keep(tmp_path, MONDAY, Said(), keys=("k", "s"), get=get)
    assert len(asked) == before + 2 * (o.REACH - 1)  # only the days not kept yet are asked for


def test_a_night_not_over_yet_is_left_for_the_evening(tmp_path):
    get, _ = alpaca([et(FRIDAY, 8), et(FRIDAY, 17), et(date(2026, 12, 6), 21, 5), et(MONDAY, 2)])
    for now in (et(MONDAY, 0, 45), et(MONDAY, 9, 45)):  # Alpaca is 15 minutes behind
        o.keep(tmp_path, MONDAY, Said(), keys=("k", "s"), get=get, now=now)
        assert not o.path_of(tmp_path, MONDAY).exists()
        assert o.path_of(tmp_path, FRIDAY).exists()  # an evening missed is still caught up
    o.keep(tmp_path, MONDAY, Said(), keys=("k", "s"), get=get, now=et(MONDAY, 9, 46))
    assert o.path_of(tmp_path, MONDAY).exists()


def test_a_night_without_spy_trades_is_said_once_23_hour_trading_is_on(tmp_path):
    get, _ = alpaca([et(FRIDAY, 17), et(MONDAY, 8)])  # after hours and before the open only
    said = Said()
    o.keep(tmp_path, MONDAY, said, keys=("k", "s"), get=get)
    assert "no SPY trades between 8 PM and 4 AM before 12/07" in said.trouble


def test_without_keys_nothing_is_fetched(tmp_path, monkeypatch):
    from spy0dte import history

    monkeypatch.setattr(history, "alpaca_keys", lambda: None)
    said = Said()
    assert o.keep(tmp_path, MONDAY, said) == "no Alpaca keys" and "Alpaca" in said.trouble
    assert not (tmp_path / o.FOLDER).exists()
