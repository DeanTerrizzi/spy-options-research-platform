from datetime import timedelta

import pytest
from conftest import TRADING_DAY, at

from spy0dte.markets import LiveMarkets, Markets, load_markets


def _candle(symbol, minute, close, open_=None):
    start = at(9, 30) + timedelta(minutes=minute)
    return {
        "symbol": symbol, "start": start.isoformat(),
        "end": (start + timedelta(minutes=1)).isoformat(), "open": open_ or close,
        "high": close, "low": close, "close": close, "volume": "100",
    }  # fmt: skip


def _flow(hour, minute, second, bought, sold):
    return {
        "start": at(hour, minute, second).isoformat(),
        "buy_volume": bought,
        "sell_volume": sold,
    }


def test_a_candle_counts_a_minute_after_it_ends():
    m = Markets()
    m.add_candles([_candle("QQQ", 0, 501, open_=500), _candle("QQQ", 1, 502)])
    assert m.bars("QQQ", at(9, 31, 59)) == []  # the first ends 9:31, usable from 9:32
    assert [b.close for b in m.bars("QQQ", at(9, 32))] == [501]
    assert m.change("QQQ", at(9, 33)) == pytest.approx(0.004)  # 500 at the open to 502
    assert m.change("QQQ", at(9, 33), minutes=1) == pytest.approx(502 / 501 - 1)
    assert m.change("QQQ", at(9, 33), minutes=2) is None  # not enough candles yet
    assert m.change("IWM", at(9, 33)) is None
    # A candle seen again replaces the earlier version (the file holds each one's latest).
    m.add_candles([_candle("QQQ", 1, 499)])
    assert m.bars("QQQ", at(9, 33))[-1].close == 499
    assert m.at_high("QQQ", at(9, 33), 2) == -1 and m.at_high("QQQ", at(9, 33), 3) == 0


def test_order_flow_counts_from_931_and_a_minute_late():
    m = Markets()
    m.add_flow([
        _flow(9, 30, 0, 225_000, 0),  # the opening auction's lump: left out
        _flow(9, 31, 0, 300, 100),
        _flow(9, 31, 0, 50, 0),  # a late part of the same 5 seconds
        _flow(9, 35, 0, 100, 400),
    ])  # fmt: skip
    assert m.flow(at(9, 32, 4)) == (0.0, 0.0)  # 9:31:00's 5 seconds count from 9:32:05
    assert m.flow(at(9, 32, 5)) == (350.0, 100.0)
    assert m.flow(at(9, 40)) == (450.0, 500.0)
    assert m.flow(at(9, 40), minutes=1) == (100.0, 400.0)  # the last minute of flow known
    assert m.buying_share(at(9, 40), 10) == pytest.approx(450 / 950)
    assert m.buying_share(at(9, 31), 10) is None


def test_loading_and_reading_live_as_the_files_grow(tmp_path):
    context = tmp_path / "context" / f"{TRADING_DAY}.csv"
    flow = tmp_path / "flow" / f"{TRADING_DAY}.csv"
    context.parent.mkdir()
    flow.parent.mkdir()
    header = "symbol,start,end,open,high,low,close,volume\n"
    row = lambda c: ",".join(str(c[k]) for k in header.strip().split(",")) + "\n"  # noqa: E731
    context.write_text(header + row(_candle("RSP", 0, 190)))
    flow.write_text("start,buy_volume,sell_volume,other_volume,trades,largest\n"
                    f"{at(9, 31).isoformat()},10,5,0,1,10\n")  # fmt: skip
    assert load_markets(tmp_path).bars("RSP", at(10, 0))[0].close == 190
    live = LiveMarkets(tmp_path, at(9, 32))
    assert live.flow(at(9, 33)) == (10.0, 5.0)
    context.write_text(header + row(_candle("RSP", 0, 191)) + row(_candle("RSP", 1, 192)))
    with open(flow, "a") as f:
        f.write(f"{at(9, 31, 5).isoformat()},20,0,0,1,20\n{at(9, 31, 10).isoformat()},7")  # cut off
    live.refresh(at(9, 32, 10))  # checked 10 seconds ago: not yet
    assert live.flow(at(9, 35)) == (10.0, 5.0)
    live.refresh(at(9, 32, 30))
    assert [b.close for b in live.bars("RSP", at(9, 35))] == [191, 192]  # rewritten: re-read
    assert live.flow(at(9, 35)) == (30.0, 5.0)  # the cut-off line waits
