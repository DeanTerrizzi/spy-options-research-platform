import csv
from datetime import UTC, datetime, timedelta

from conftest import TRADING_DAY, at

from spy0dte.models import ET, Bar
from spy0dte.recorder import CONTEXT_SYMBOLS, HistoryCollector, OrderFlow, UnderlyingStats


def rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def test_order_flow_adds_up_trades_every_5_seconds(tmp_path):
    flow = OrderFlow(tmp_path / "flow")
    t = at(10, 0).astimezone(UTC)
    flow.add(t + timedelta(seconds=1), 100, "BUY")
    flow.add(t + timedelta(seconds=2), 300, "SELL")
    flow.add(t + timedelta(seconds=4.5), 50, "UNDEFINED")
    flow.add(t + timedelta(seconds=6), 1000, "BUY")  # the next 5 seconds
    flow.flush(t + timedelta(seconds=11))  # the first bucket is over, the second isn't yet
    saved = rows(tmp_path / "flow" / f"{TRADING_DAY}.csv")
    assert len(saved) == 1
    first = saved[0]
    assert first["start"] == t.isoformat()
    assert (first["buy_volume"], first["sell_volume"], first["other_volume"]) == (
        "100.0",
        "300.0",
        "50.0",
    )
    assert first["trades"] == "3" and first["largest"] == "300.0"
    flow.flush(t, final=True)
    flow.close()
    assert len(rows(tmp_path / "flow" / f"{TRADING_DAY}.csv")) == 2


def test_underlying_stats_snapshot_the_option_market(tmp_path):
    stats = UnderlyingStats(tmp_path / "underlying")
    stats.update("SPY", iv=0.14, call_volume=1_000_000, put_volume=1_300_000, put_call_ratio=1.3)
    stats.snapshot(at(10, 1))
    stats.close()
    [row] = rows(tmp_path / "underlying" / f"{TRADING_DAY}.csv")
    assert row["symbol"] == "SPY" and row["put_call_ratio"] == "1.3" and row["back_iv"] == ""


def test_related_markets_are_saved_as_1_minute_candles(tmp_path):
    history = HistoryCollector(tmp_path, TRADING_DAY)
    assert "QQQ" in CONTEXT_SYMBOLS
    first = Bar("QQQ", at(9, 30), at(9, 31), 500, 501, 499, 500.5, 1000)
    history.add("QQQ", "m", first)
    history.add("QQQ", "m", Bar("QQQ", at(9, 30), at(9, 31), 500, 502, 499, 501.5, 1500))  # updated
    history.add("IWM", "m", Bar("IWM", at(9, 30), at(9, 31), 200, 201, 199, 200, 800))
    history.add("XYZ", "m", Bar("XYZ", at(9, 30), at(9, 31), 1, 1, 1, 1, 1))  # not recorded
    history.flush()
    saved = rows(tmp_path / "context" / f"{TRADING_DAY}.csv")
    assert [r["symbol"] for r in saved] == ["IWM", "QQQ"]
    assert saved[1]["close"] == "501.5" and saved[1]["volume"] == "1500"


def test_order_flow_from_trade_updates_judged_against_the_quote(tmp_path):
    flow = OrderFlow(tmp_path / "flow")
    t = at(10, 0).astimezone(UTC)
    quote = (650.00, 650.02)
    flow.add_trade(t, 650.02, 1_000_000, quote)  # the day so far: only the starting count
    flow.add_trade(t + timedelta(seconds=1), 650.02, 1_000_300, quote)  # at the ask: bought
    flow.add_trade(t + timedelta(seconds=2), 650.00, 1_000_500, quote)  # at the bid: sold
    flow.add_trade(t + timedelta(seconds=3), 650.01, 1_000_600, quote)  # the middle: neither
    flow.add_trade(t + timedelta(seconds=4), 650.02, 1_000_600, None)  # no new volume
    flow.flush(t, final=True)
    flow.close()
    [row] = rows(tmp_path / "flow" / f"{TRADING_DAY}.csv")
    assert (row["buy_volume"], row["sell_volume"], row["other_volume"]) == (
        "300.0",
        "200.0",
        "100.0",
    )
    assert row["trades"] == "3" and row["largest"] == "300.0"


def test_order_flow_skips_updates_stamped_long_before_they_arrive(tmp_path):
    # Before the open SPY's updates keep yesterday's last trade time as the volume grows.
    flow = OrderFlow(tmp_path / "flow")
    yesterday = at(15, 59, 55).astimezone(UTC) - timedelta(days=1)
    morning = at(9, 20).astimezone(UTC)
    quote = (650.00, 650.02)
    flow.add_trade(yesterday, 650.02, 1_000, quote, morning)  # the day so far
    flow.add_trade(yesterday, 650.02, 5_000, quote, morning + timedelta(seconds=30))
    flow.add_trade(yesterday, 650.00, 9_000, quote, morning + timedelta(minutes=9))
    opened = at(9, 30, 1).astimezone(UTC)
    flow.add_trade(opened, 650.02, 9_400, quote, opened)  # only its own 400 count
    flow.flush(opened, final=True)
    flow.close()
    assert not (tmp_path / "flow" / f"{yesterday.astimezone(ET).date()}.csv").exists()
    [row] = rows(tmp_path / "flow" / f"{TRADING_DAY}.csv")
    assert datetime.fromisoformat(row["start"]) == at(9, 30) and row["buy_volume"] == "400.0"
