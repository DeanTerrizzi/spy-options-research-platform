import json
from datetime import UTC, date, timedelta

import numpy as np
import pandas as pd
import pytest
from conftest import TRADING_DAY, at

from spy0dte import timeframes as tf


def _flags(o, h, low, c):
    return tf.flags_of(*(np.array(x, dtype=float) for x in (o, h, low, c)))


def test_each_bar_is_read_from_itself_and_the_bars_before():
    h = [10, 12, 11, 13, 12.5]
    low = [8, 9, 10, 7, 12]
    c = [9, 11, 10.5, 12, 12.2]
    f = _flags(c, h, low, c)
    assert f["inside"].tolist() == [False, False, True, False, True]
    assert f["outside"].tolist() == [False, False, False, True, False]
    c = [1, 2, 3, 4, 3, 2, 1, 0.5]
    s = tf.streaks(np.array(c, dtype=float))
    assert s.tolist() == [0, 1, 2, 3, -1, -2, -3, -4]
    f = _flags(c, c, c, c)
    assert f["up_streak"][3] and f["down_streak"][6] and not f["up_streak"][2]
    # the narrowest range of the last 7, and a close at the highest of the last 20
    rng = [5, 4, 6, 3, 5, 4, 2, 6]
    f = _flags([10] * 8, [10 + r for r in rng], [10] * 8, [10] * 8)
    assert f["nr7"].tolist() == [False] * 6 + [True, False]
    climb = np.arange(1.0, 61.0)
    f = _flags(climb, climb, climb, climb)
    assert f["high_20"][19] and not f["high_20"][18] and f["trend_up"][-1] and f["rsi_high"][-1]
    # what a later bar does changes nothing about an earlier one
    later = climb.copy()
    later[-1] = 0.0
    g = _flags(later, later, later, later)
    assert all((g[k][:-1] == f[k][:-1]).all() for k in f)


def test_rsi_is_wilders():
    up = tf.rsi(np.arange(1.0, 40.0))
    assert np.isnan(up[:14]).all() and up[-1] == 100
    zigzag = tf.rsi(np.array([10.0, 11.0] * 30))
    assert 45 < zigzag[-1] < 55


def test_the_next_bar_never_crosses_into_another_session():
    c = np.array([100.0, 101.0, 102.0, 50.0, 51.0])
    out = tf._next_change(c, np.array([0, 0, 0, 1, 1]))
    assert out[0] == pytest.approx(1.0) and out[3] == pytest.approx(2.0)
    assert np.isnan(out[2]) and np.isnan(out[-1])
    rates = tf.describe({"x": np.array([True, True, False, True, False])}, out)
    assert rates["all"]["n"] == 3 and rates["flags"]["x"] == {"n": 3, "up": 1.0, "avg": 1.33}


def test_bars_start_at_the_open_and_periods_follow_the_calendar():
    m = pd.DataFrame({"minute": range(12), "open": range(12), "high": range(1, 13),
                      "low": range(12), "close": range(12)})  # fmt: skip
    bars = tf.intraday_bars(m, 5)
    assert bars["start"].tolist() == [0, 5, 10] and bars["close"].tolist() == [4, 9, 11]
    days = [date(2026, 10, 29), date(2026, 10, 30), date(2026, 11, 2), date(2026, 11, 3)]
    weeks = tf.period_bars(days, np.array([1.0, 3.0, 2.0, 4.0]), "week")
    assert weeks["close"].tolist() == [3.0, 4.0] and weeks["low"].tolist() == [1.0, 2.0]
    months = tf.period_bars(days, np.array([1.0, 3.0, 2.0, 4.0]), "month")
    assert months["open"].tolist() == [1.0, 2.0] and str(months["last"].iloc[0]) == "2026-10-30"


def _recording(tmp_path, minutes: int) -> None:
    """The bot's own bars for the test day: one a minute from 9:30, each 1 cent higher."""
    path = tmp_path / "bars" / f"{TRADING_DAY}.csv"
    path.parent.mkdir(parents=True)
    rows = ["start,end,open,high,low,close,volume"]
    for k in range(minutes):
        start = at(9, 30) + timedelta(minutes=k)
        p = 600 + k / 100
        rows.append(f"{start.astimezone(UTC).isoformat()},"
                    f"{(start + timedelta(seconds=5)).astimezone(UTC).isoformat()},"
                    f"{p},{p + 0.005},{p - 0.005},{p},100")  # fmt: skip
    path.write_text("\n".join(rows) + "\n")


def test_the_state_reads_only_what_was_there_at_the_moment(tmp_path):
    _recording(tmp_path, 390)
    s = tf.state(tmp_path, TRADING_DAY, at(11, 7, 30))
    assert s["live"] and s["price"] == 600.97  # the minute begun at 11:07 is the latest
    rows = {r["frame"]: r for r in s["rows"]}
    one = rows["1m"]
    assert one["as_of"] == "11:07 AM" and one["close"] == 600.96  # 11:06's, the last finished
    assert one["forming"] == {"price": 600.97, "where": "above"}
    assert rows["5m"]["as_of"] == "11:05 AM" and rows["15m"]["as_of"] == "11:00 AM"
    assert rows["1h"]["as_of"] == "10:30 AM" and one["trend"] == "up" and one["streak"] > 3
    closed = tf.state(tmp_path, TRADING_DAY, at(17, 0))
    last = {r["frame"]: r for r in closed["rows"]}["1m"]
    assert not closed["live"] and last["as_of"] == "4:00 PM" and last["forming"] is None
    assert last["close"] == 603.89


def test_the_rates_are_worked_out_again_only_once_a_week_old(tmp_path):
    path = tmp_path / tf.FILE
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"made": at(18, 0).isoformat(), "frames": {}}))
    assert "stand" in tf.update(tmp_path, at(18, 0) + timedelta(days=6))


def test_the_day_row_says_how_the_session_after_ran_for_the_patterns_that_passed(tmp_path):
    from spy0dte import timeframe_study

    path = tmp_path / timeframe_study.CHECK_FILE
    path.parent.mkdir(parents=True)
    passed = [{"question": "before", "frame": "day", "target": "size", "pattern": "low_20",
               "difference": 0.46, "explored": {"difference": 0.58}},
              {"question": "own", "frame": "1m", "target": "next bar", "pattern": "up_streak",
               "difference": -0.001, "explored": {"difference": -0.001}}]  # fmt: skip
    path.write_text(json.dumps({"passed": passed}))
    found = tf._next_session(tmp_path, {"low_20": True, "up_streak": True})
    assert found == [{"pattern": "low_20", "says": tf.FLAGS["low_20"], "way": "bigger",
                      "explored": 0.58, "checked": 0.46}]  # fmt: skip
    assert tf._next_session(tmp_path, {"low_20": False}) == []
    assert tf._next_session(tmp_path / "nowhere", {"low_20": True}) == []
