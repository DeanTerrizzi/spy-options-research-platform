"""EMA, VWAP and RSI with $10 exits (ema_vwap_rsi.py, docs/EMA-VWAP-RSI.md): the entry, the
dollar exits through the bot's own engine, and the news rule."""

import json
from datetime import time, timedelta

import pytest
from conftest import TRADING_DAY, at
from test_exit_choices import _day
from test_giveback import FEES

from spy0dte import ema_vwap_rsi as evr
from spy0dte.backtest import FreshEachDay, run_many
from spy0dte.models import ET, Bar

DAY = str(TRADING_DAY)


def _path(k: int) -> float:
    """SPY easing off for half an hour, rising for an hour from 10:00, then falling."""
    if k < 30:
        return 650.0 - 0.01 * k
    return 649.7 + 0.03 * (k - 30) if k < 90 else 651.5 - 0.03 * (k - 90)


def _trades(version: str, news: dict) -> list:
    (result,) = run_many(_day(_path), [FreshEachDay(lambda: evr.make(version, news))], fees=FEES,
                         news=[])  # fmt: skip
    return result.trades


def test_a_call_on_the_cross_out_at_ten_dollars():
    (trade,) = _trades("$10 / $10", {})
    assert "C" in trade.symbol  # SPY turned up: a call
    assert trade.opened.astimezone(ET).time() >= time(10, 0)
    assert 8.5 < trade.pnl < 10.0  # $10 on the option, less tastytrade's fees


def test_no_entry_around_big_news_until_a_trend_is_confirmed():
    news = {DAY: ["10:00"]}
    assert _trades("$10 / $10", news) == []  # the 10:07 call came before any confirmation
    assert len(_trades("$10 / $10, no news rule", news)) == 1  # the rule is what stopped it


def _bar(minute: int, price: float, high: float | None = None, low: float | None = None) -> Bar:
    start = at(9, 30) + timedelta(minutes=minute)
    return Bar("SPY", start, start + timedelta(minutes=1), price, high or price, low or price,
               price, 1000.0)  # fmt: skip


def test_the_gate_during_the_session():
    gate = evr.NewsGate([time(10, 0)])
    gate.update(_bar(10, 650.0))  # 9:41
    assert gate.allows(1) and gate.allows(-1)  # before it, either way
    gate.update(_bar(15, 650.0))  # the candle ending 9:46: 15 minutes before
    assert not gate.allows(1) and not gate.allows(-1)
    for k in range(30, 45):  # 10:00 to 10:15: its range, 649 to 651
        gate.update(_bar(k, 650.0, 651.0, 649.0))
    gate.update(_bar(46, 652.0))  # ends 10:17: not a 5-minute candle's close
    assert not gate.allows(1)
    gate.update(_bar(49, 652.0))  # ends 10:20, beyond the range: a trend up
    assert gate.allows(1) and not gate.allows(-1)


def test_the_gate_before_the_open_and_a_second_release():
    gate = evr.NewsGate([time(8, 30), time(14, 0)])
    for k in range(15):  # 9:30 to 9:45: the range
        gate.update(_bar(k, 650.0, 650.5, 649.5))
    assert not gate.allows(1) and not gate.allows(-1)
    gate.update(_bar(19, 649.0))  # ends 9:50, under the range: a trend down
    assert gate.allows(-1) and not gate.allows(1)
    gate.update(_bar(254, 649.0))  # ends 13:45: 15 minutes before the next one, closed again
    assert not gate.allows(-1) and not gate.allows(1)


def test_the_versions_and_the_bar():
    assert evr.VERSIONS[evr.OWNERS] == (10, 10, True)
    assert set(evr.DESCRIBED_ONLY) <= set(evr.VERSIONS)
    from spy0dte import the_one

    assert evr.tried() == the_one.TRIED + 1


def test_judged_by_day_and_only_a_version_that_passes_is_checked(tmp_path, monkeypatch):
    days = [{"day": f"2023-{k:03d}", "news": [], "names": list(evr.VERSIONS),
             "trades": {n: ([[30, 40, 9.0], [60, 70, -11.0]] if n == evr.OWNERS else [])
                        for n in evr.VERSIONS}} for k in range(10)]  # fmt: skip
    found = evr.judge(days, 7)
    owners = found[evr.OWNERS]
    assert owners["total"] == -20.0 and not owners["passed"]
    assert owners["described"]["won"] == 0.5 and owners["described"]["held_minutes"] == 10
    assert found["$50 / $50"]["trades"] == 0
    monkeypatch.setattr(evr, "record", lambda *a, **k: days)
    assert evr.explore(tmp_path)["to_check"] is None
    assert evr.check(tmp_path)["checked"] is None
    with pytest.raises(SystemExit):  # never twice
        evr.check(tmp_path)
    assert json.loads((tmp_path / evr.CHECK_FILE).read_text())["checked"] is None
