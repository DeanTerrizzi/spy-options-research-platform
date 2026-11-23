"""What works for people online (online_ideas.py, docs/ONLINE-IDEAS.md): each idea trades as its
source describes it, through the bot's own engine."""

import json
import math
from datetime import time, timedelta

import pytest
from conftest import TRADING_DAY, at
from test_giveback import FEES

from spy0dte import online_ideas as oi
from spy0dte.backtest import FreshEachDay, run_many
from spy0dte.models import ET, Bar, Quote
from spy0dte.real_prices import SHOWN_AT
from spy0dte.recorder import LIVE_BAR_DELAY, occ_symbol


def _value(spot: float, strike: float, right: str, minutes_left: float) -> float:
    """A same-day option's price: what it's worth now, and time value that fades with distance
    and with the time left."""
    inside = max(spot - strike, 0.0) if right == "C" else max(strike - spot, 0.0)
    return inside + 0.8 * math.sqrt(max(minutes_left, 1) / 390) * math.exp(-abs(spot - strike) / 2)


def _day(path, vix: float | None = 15.0):
    """As the real-price replay feeds a day, with strikes 640 to 660 and VIX's level."""
    events, sent = [], {}
    first, after = SHOWN_AT
    for k in range(385):
        start = at(9, 30) + timedelta(minutes=k)
        end = start + timedelta(minutes=1)
        before, price = path(k), path(k + 1)
        events.append(Bar("SPY", start, end, before, max(before, price), min(before, price),
                          price, 1000.0, available=end + LIVE_BAR_DELAY))  # fmt: skip
        events.append(Quote("SPY", end, price, price))
        if vix is not None:
            events.append(Quote("VIX", end, vix, vix))
        for strike in range(640, 661):
            for right in ("C", "P"):
                symbol = occ_symbol(TRADING_DAY, right, strike)
                bid = round(max(0.01, _value(price, strike, right, 390 - k - 1) - 0.01), 2)
                if sent.get(symbol) != bid:
                    events.append(Quote(symbol, end + first, bid, bid + 0.02))
                    sent[symbol] = bid
                events.append(Quote(symbol, end + after, bid, bid + 0.02))
    return sorted(events, key=lambda e: e.ts)


def _range_then_up(k: int) -> float:
    """From 9:30 to 10:30 between 649 and 651, then up to 653 by 11:10 and flat."""
    if k < 60:
        return 650.0 + math.sin(k / 3)
    return min(651.0 + 0.05 * (k - 59), 653.0)


def _run(name: str, events, fed=frozenset(), vix=15.0):
    opens = {str(TRADING_DAY): vix}
    (result,) = run_many(events, [FreshEachDay(lambda: oi.make(name, {}, fed, opens))], fees=FEES,
                         news=[])  # fmt: skip
    return result.trades


def _local(ts) -> time:
    return ts.astimezone(ET).time()


def test_the_opening_range_sold_at_its_far_edge():
    (trade,) = _run("orb-credit-spread", _day(_range_then_up))
    short, long_ = trade.symbol.split("/")
    assert short.endswith("P00649000") and long_.endswith("P00647000")  # at the range's low
    assert time(10, 30) < _local(trade.opened) <= time(12, 0)
    assert _local(trade.closed) >= time(15, 44)  # held to the close
    assert trade.pnl > 0  # SPY stayed well above it
    assert _run("orb-credit-spread", _day(_range_then_up), frozenset({str(TRADING_DAY)})) == []


def test_the_five_minute_range_bought_on_mondays_wednesdays_and_fridays(monkeypatch):
    def up(k):  # flat for five minutes, then up
        return 650.0 + (0.3 * math.sin(k) if k < 5 else min(0.1 * (k - 4), 3.0))

    (trade,) = _run("orb-5-options-cafe", _day(up))  # 2026-09-28 is a Monday
    assert trade.symbol[9] == "C" and _local(trade.opened) < time(9, 45)
    monkeypatch.setattr(oi.OrbFive, "DAYS", (1, 3))
    assert _run("orb-5-options-cafe", _day(up)) == []


def test_the_iron_butterfly_at_1_45_only_under_vix_20():
    (trade,) = _run("iron-fly-145", _day(_range_then_up))
    assert len(trade.symbol.split("/")) == 4 and _local(trade.opened) >= time(13, 45)
    assert any(s.endswith("P00653000") for s in trade.symbol.split("/"))  # the put nearest SPY
    assert _run("iron-fly-145", _day(_range_then_up), vix=25.0) == []


def test_the_owners_signal_sold_as_a_spread():
    trades = _run("signal-spread-10", _day(_range_then_up))
    assert trades and all(len(t.symbol.split("/")) == 2 for t in trades)
    (held,) = _run("signal-spread-close", _day(_range_then_up))
    assert _local(held.closed) >= time(15, 44)


def test_a_dollar_off_for_each_option_sold_to_open():
    assert oi.sold_legs("SPY260928C00650000") == 0
    assert oi.sold_legs("A/B") == 1 and oi.sold_legs("A/B/C/D") == 2


def test_the_bar_and_the_check_runs_once(tmp_path, monkeypatch):
    from spy0dte import the_one

    assert oi.tried() == the_one.TRIED + 1 + len(oi.JUDGED)
    days = [{"day": f"2023-{k:03d}", "names": list(oi.JUDGED),
             "trades": {n: [[30, 40, -5.0]] for n in oi.JUDGED}} for k in range(10)]  # fmt: skip
    monkeypatch.setattr(oi, "record", lambda *a, **k: days)
    found = oi.explore(tmp_path)
    assert found["to_check"] == [] and found["ideas"]["iron-fly-145"]["total"] == -50.0
    assert oi.check(tmp_path)["checked"] == []
    with pytest.raises(SystemExit):
        oi.check(tmp_path)
    assert json.loads((tmp_path / oi.CHECK_FILE).read_text())["checked"] == []
