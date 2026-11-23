import asyncio
from datetime import time
from types import SimpleNamespace

import pytest
from conftest import CALL, TRADING_DAY, at

from spy0dte import recorder
from spy0dte.backtest import early_closes, load_day
from spy0dte.engine import TradingEngine
from spy0dte.models import Bar, Fill, Quote, Side
from spy0dte.paper import FillLog
from spy0dte.recorder import BarWriter, QuoteWriter, load_sessions, save_session
from spy0dte.report import day_result, format_report, format_trades
from spy0dte.risk import RiskGuard, RiskLimits
from spy0dte.sim_broker import SimBroker


class Idle:
    def on_quote(self, quote, ctx): ...
    def on_bar(self, bar, ctx): ...
    def on_fill(self, fill, ctx): ...


def fill(ts, side, price, fees=1.0, symbol=CALL):
    return Fill("x", symbol, side, 1, price, fees, ts)


MORNING = [
    fill(at(10, 0), Side.BUY, 1.00),
    fill(at(10, 5), Side.SELL, 0.50),  # lost $50 + $2 fees
    fill(at(11, 0), Side.BUY, 1.00),  # still open when the bot restarted
]


def test_restore_carries_the_days_losses_and_closes_leftover_positions():
    engine = TradingEngine(Idle(), SimBroker(), RiskGuard(RiskLimits(max_daily_loss=40)))
    engine.restore(MORNING, TRADING_DAY)

    assert len(engine.trades) == 1
    assert engine.trades[0].pnl == pytest.approx(-52.0)
    assert engine.guard.orders_today == 3

    engine.on_quote(Quote(CALL, at(11, 30), 0.90, 0.92))  # first quote after the restart
    [order] = engine.working_orders.values()
    assert (order.side, order.qty) == (Side.SELL, 1)
    # The morning's loss still counts: the $40 daily limit is already exceeded.
    assert engine.day_pnl < -40


def test_fill_log_round_trips_and_feeds_the_report(tmp_path):
    log = FillLog(tmp_path)
    for f in MORNING[:2]:
        log.save(f)

    assert [(f.side, f.price) for f in log.load(TRADING_DAY)] == [(Side.BUY, 1.0), (Side.SELL, 0.5)]
    result = day_result(log, TRADING_DAY)
    assert result.net_pnl == pytest.approx(-52.0)
    assert not result.still_open
    report = format_report([result])
    assert "Total after fees: $-52.00" in report


def test_backtest_bars_arrive_as_late_as_they_would_live(tmp_path):
    quotes, bars = QuoteWriter(tmp_path / "quotes"), BarWriter(tmp_path / "bars")
    bars.write_bar(Bar("SPY", at(10, 0), at(10, 0, 5), 650, 650, 650, 650, 100))
    quotes.write_quote(Quote("SPY", at(10, 0, 5, ms=500), 649.99, 650.01))
    quotes.write_quote(Quote("SPY", at(10, 0, 11, ms=500), 650.00, 650.02))
    quotes.close()
    bars.close()

    events = list(load_day(tmp_path, TRADING_DAY))

    assert [type(e).__name__ for e in events] == ["Quote", "Bar", "Quote"]
    assert events[1].ts == at(10, 0, 11)  # ended 10:00:05, reaches the strategy 6s later


def test_sessions_file_records_early_closes(tmp_path):
    save_session(tmp_path, at(9, 30), at(16, 0))
    half_day = TRADING_DAY.replace(month=11, day=27)
    save_session(tmp_path, at(9, 30, day=half_day), at(13, 0, day=half_day))

    assert load_sessions(tmp_path)[TRADING_DAY] == (time(9, 30), time(16, 0))
    assert early_closes(tmp_path) == {half_day: time(13, 0)}


def test_todays_hours_uses_the_session_that_opens_today(monkeypatch):
    def snap(day, close_hour=16):
        return SimpleNamespace(open_at=at(9, 30, day=day), close_at=at(close_hour, 0, day=day))

    friday = TRADING_DAY.replace(day=25)
    current = SimpleNamespace(
        open_at=None,
        close_at=None,
        next_session=snap(TRADING_DAY, 13),
        previous_session=snap(friday),
    )

    async def fake_sessions(session, exchanges):
        return [current]

    import tastytrade.market_sessions as ms

    monkeypatch.setattr(ms, "get_market_sessions", fake_sessions)
    hours = asyncio.run(recorder.todays_hours(None, TRADING_DAY))
    assert hours == (at(9, 30), at(13, 0))
    assert asyncio.run(recorder.todays_hours(None, TRADING_DAY.replace(day=27))) is None


def test_trade_listing_shows_money_spent_and_trade_pnl(tmp_path):
    log = FillLog(tmp_path)
    for f in MORNING[:2]:
        log.save(f)
    listing = format_trades(log, TRADING_DAY)
    assert "BUY  1 SPY 650 call   at $1.00  spent $100.00" in listing
    assert "received $50.00" in listing
    assert "trade P&L $-52.00" in listing
