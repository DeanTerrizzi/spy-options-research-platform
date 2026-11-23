from datetime import UTC, timedelta

from conftest import TRADING_DAY, at

from spy0dte import quality
from spy0dte.recorder import occ_symbol


def _stamp(t):
    return t.astimezone(UTC).isoformat()


def _day(tmp_path, skip=range(33, 38), jump_at=None):
    """A full session: SPY, VIX, and the nearest options each minute (none in `skip`
    minutes after the open), and every 5-second candle."""
    quotes, bars = ["ts,symbol,bid,ask"], ["start,end,open,high,low,close,volume"]
    for m in range(390):
        t = at(9, 30) + timedelta(minutes=m)
        price = 650.0 + (5 if jump_at is not None and m >= jump_at else 0)
        if m not in skip:
            quotes.append(f"{_stamp(t + timedelta(seconds=1))},SPY,{price},{price + 0.01}")
            quotes.append(f"{_stamp(t + timedelta(seconds=2))},VIX,16.0,16.0")
            for right in ("C", "P"):
                symbol = occ_symbol(TRADING_DAY, right, round(price))
                quotes.append(f"{_stamp(t + timedelta(seconds=3))},{symbol},1.0,1.02")
        for s in range(0, 60, 5):
            start = t + timedelta(seconds=s)
            end = start + timedelta(seconds=5)
            bars.append(
                f"{_stamp(start)},{_stamp(end)},{price},{price + 0.05},{price - 0.05},{price},100"
            )
    for name, rows in (("quotes", quotes), ("bars", bars)):
        (tmp_path / name).mkdir(exist_ok=True)
        (tmp_path / name / f"{TRADING_DAY}.csv").write_text("\n".join(rows) + "\n")
    return tmp_path


def test_a_gap_in_the_session_is_found_and_reported_once(tmp_path):
    r = quality.check_day(_day(tmp_path), TRADING_DAY)
    assert r["spy_gaps"] == [["10:03", "10:07"]] and r["spy"] == round(385 / 390, 4)
    assert r["near_money"] == r["spy"] and r["bars"] == 1.0 and r["jump_count"] == 0
    texts = [p["text"] for p in r["problems"]]
    assert texts[0].startswith("No SPY quotes at 10:03-10:07")
    assert not any("stale" in t or "VIX" in t for t in texts)  # the same outage, once
    assert r["grade"] == "usable"  # 98.7% of the session


def test_a_clean_day_is_good_and_a_jump_is_noticed(tmp_path):
    r = quality.check_day(_day(tmp_path, skip=(), jump_at=200), TRADING_DAY)
    assert r["spy"] == 1.0 and r["near_money"] == 1.0 and r["vix"] == 1.0
    assert r["jump_count"] == 1 and r["jumps"][0]["at"] == "12:50:01"
    assert r["grade"] == "good"
    assert any("jumped" in p["text"] for p in r["problems"])


def test_a_day_mostly_missing_is_poor_and_saved_until_it_changes(tmp_path):
    data = _day(tmp_path, skip=range(0, 300))
    logged = []
    assert quality.update(data, at(12, 0), logged.append) == []  # not over yet
    [r] = quality.update(data, at(17, 0), logged.append)
    assert r["grade"] == "poor" and r["problems"][0]["level"] == "bad"
    assert quality.update(data, at(17, 0), logged.append) == []  # saved
    assert quality.summary(data)[0]["day"] == str(TRADING_DAY)


def test_candles_that_reach_the_live_bot_late_are_noticed(tmp_path):
    """Saved with their true times, late candles leave the recording whole: only the live
    bot's log shows them (2026-10-12: 15 minutes late)."""
    from test_reconcile import _bot_log

    _day(tmp_path, skip=())
    _bot_log(tmp_path, TRADING_DAY, 5)
    r = quality.check_day(tmp_path, TRADING_DAY)
    assert r["candle_delay"] == 5 and r["grade"] == "good"
    assert not any("late" in p["text"] for p in r["problems"])
    _bot_log(tmp_path, TRADING_DAY, 896)
    r = quality.check_day(tmp_path, TRADING_DAY)
    assert r["candle_delay"] == 896 and r["grade"] == "good"  # (the recording is whole)
    assert any(p["text"].startswith("Candles reached the live bot 15 minutes late")
               for p in r["problems"])  # fmt: skip
    # 5-minute candles on time: "09:35:05  09:30 candle" is 5 seconds, not 4 minutes late
    _bot_log(tmp_path, TRADING_DAY, 5, minutes=5)
    r = quality.check_day(tmp_path, TRADING_DAY)
    assert r["candle_delay"] == 5 and not quality.late_candles(tmp_path, TRADING_DAY)
    _bot_log(tmp_path, TRADING_DAY, 896, minutes=5)
    assert quality.late_candles(tmp_path, TRADING_DAY)  # and late ones still are
