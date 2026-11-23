"""The morning window (morning.py): the trend day decided from the minutes known by 11:00, the
window around each strategy's entries, and the judging against leaving as many trades out at
random. Every price here is made up."""

import json
from datetime import date, timedelta
from types import SimpleNamespace

from conftest import TRADING_DAY, at

from spy0dte import morning
from spy0dte.market import DailyBar, DailyHistory
from spy0dte.models import Bar


def _morning(step: float, volume: float = 100.0, until=(11, 0)) -> list[Bar]:
    """SPY's minutes from 9:30, each `step` above the last, ending at `until`."""
    bars, price, start = [], 500.0, at(9, 30)
    while start + timedelta(minutes=1) <= at(*until):
        bars.append(Bar("SPY", start, start + timedelta(minutes=1), price, price + 0.05,
                        price - 0.05, price + step, volume))  # fmt: skip
        price += step
        start += timedelta(minutes=1)
    return bars


def test_a_usual_range_is_from_the_days_before_only():
    days = [DailyBar(TRADING_DAY - timedelta(days=k), 500, 504, 500, 502, 1) for k in range(1, 15)]
    today = DailyBar(TRADING_DAY, 500, 600, 400, 550, 1)  # a huge day: never counted on itself
    daily = DailyHistory(days + [today])
    assert morning.usual_range(daily, TRADING_DAY) == 4.0
    assert morning.usual_range(DailyHistory(days[:13]), TRADING_DAY) is None


def test_a_trend_day_is_a_big_move_on_one_side_of_vwap_by_11():
    up = _morning(0.05)  # 90 minutes: +$4.50 from the open, always above VWAP
    assert morning.trend_of(up, usual=6.0) == 1  # at least half the usual range
    assert morning.trend_of(up, usual=10.0) == 0  # not big enough
    down = _morning(-0.05)
    assert morning.trend_of(down, usual=6.0) == -1
    later = _morning(0.05, until=(12, 0))  # minutes after 11 aren't known yet: same answer
    assert morning.trend_of(later, usual=6.0) == 1
    back = _morning(0.05)
    back[45] = Bar("SPY", back[45].start, back[45].end, 501, 501, 499, 499, 100_000)  # 10:16
    assert morning.trend_of(back, usual=6.0) == 0  # a minute's close under VWAP
    assert morning.trend_of(up[:-1], usual=6.0) == 0  # no 10:59 minute: not a whole morning
    assert morning.trend_of(up[1:], usual=6.0) == 0  # no 9:30 open
    assert morning.trend_of(up, usual=None) == 0  # no 14 days before


def test_entries_are_let_through_only_in_the_window_and_on_a_trend_day_after_it():
    def strategy():
        taken = []
        s = SimpleNamespace(taken=taken)
        s._enter = lambda setup, candle, snap, ctx: taken.append((candle.end, setup.direction))
        return s

    def candle(hour, minute):
        return SimpleNamespace(end=at(hour, minute))

    call, put = SimpleNamespace(direction=1), SimpleNamespace(direction=-1)
    tries = [(candle(9, 40), call), (candle(9, 45), call), (candle(10, 59), put),
             (candle(11, 0), call), (candle(11, 0), put), (candle(14, 0), call)]  # fmt: skip
    for way, trend, expected in [
        ("all", 0, 6),
        ("window", 1, [(at(9, 45), 1), (at(10, 59), -1)]),
        ("trend", 0, [(at(9, 45), 1), (at(10, 59), -1)]),  # no trend day: the window only
        ("trend", 1, [(at(9, 45), 1), (at(10, 59), -1), (at(11, 0), 1), (at(14, 0), 1)]),
        ("trend", -1, [(at(9, 45), 1), (at(10, 59), -1), (at(11, 0), -1)]),
    ]:
        s = morning.gated(strategy(), way, trend)
        for c, setup in tries:
            s._enter(setup, c, None, None)
        assert (len(s.taken) if way == "all" else s.taken) == expected, (way, trend)


def _kept(folder, day, results, trend=0):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{day}.json").write_text(json.dumps(
        {"day": str(day), "version": "v", "trend": trend, "results": results}))  # fmt: skip


def test_each_way_is_judged_against_leaving_as_many_out_at_random(tmp_path, monkeypatch):
    monkeypatch.setattr(morning, "TRIED", 1)
    for k in range(20):
        day = date(2025, 1, 2) + timedelta(days=k)
        wobble = 1 if k % 2 else -1
        _kept(tmp_path, day, {
            "all": {"a": [8, 2, -40.0, 8.0], "b": [2, 1, 0.0, 2.0]},  # 10 trades, -$4 each
            "window": {"a": [2, 1, -8.0 + wobble, 2.0], "b": [0, 0, 0.0, 0.0]},  # -$4 each
            "trend": {"a": [2, 2, 10.0 + wobble, 2.0], "b": [1, 1, 5.0, 1.0]},  # +$5 each
        }, trend=1 if k < 3 else 0)  # fmt: skip
    found = morning.summary(tmp_path, "v")
    rows = {r["way"]: r for r in found["rows"]}
    assert rows["all"]["own"]["per_day"] == -40.0 and rows["all"]["per_trade"] == -4.0
    window = rows["window"]
    assert window["against_all_day"]["per_day"] == 32.0  # loses less: it trades less
    assert window["against_random"]["per_day"] == 0.0 and not window["better"]  # no better
    trend = rows["trend"]
    assert trend["against_random"]["per_day"] == 27.0 and trend["better"]  # 15 - 3 x -4
    assert trend["makes_money"]
    assert found["passed"] == ["trend"] and found["trend_days"] == {"up": 3, "down": 0}
    assert "9:45 to 11:00: 40 trades, $-8.00 a day" in found["said"]
    assert "(better by the rule)" in found["said"]
    assert morning.summary(tmp_path, "other")["said"] == "The morning window: no day replayed yet."
