from dataclasses import replace
from datetime import timedelta

import pytest
from conftest import at
from test_strategy import CALL_651, FAST, Harness, candle

from spy0dte.backtest import BacktestResult, format_comparison
from spy0dte.engine import Trade
from spy0dte.models import Bar
from spy0dte.orb import OpeningRangeBreakout
from spy0dte.strategies import STRATEGIES, VWAP_TREND, make_strategy
from spy0dte.strategy import Snapshot, VwapPullback

PREV = candle(650.30, 650.35, 650.05, 650.10)  # a down candle
CUR = candle(650.05, 650.50, 649.95, 650.45, minute=1)  # bullish engulfing off the EMA


def snap(fast=650.00, slow=649.80, vwap=649.50, rsi=60, atr=0.20):
    return Snapshot(CUR, fast, slow, vwap, rsi, atr)


def test_every_listed_strategy_can_be_built():
    for name in STRATEGIES:
        assert make_strategy(name).name == name


def test_vwap_trend_puts_the_stop_past_the_candle_and_aims_for_twice_the_risk():
    setup = VwapPullback(VWAP_TREND).find_setup(PREV, CUR, snap())
    assert setup.direction == 1
    assert setup.stop == pytest.approx(649.95 - 0.25 * 0.20)  # the candle's low, less a buffer
    risk = 650.45 - setup.stop
    assert setup.target == pytest.approx(650.45 + 2 * risk)


def test_vwap_trend_skips_flat_or_vwap_hugging_markets():
    s = VwapPullback(VWAP_TREND)
    assert s.find_setup(PREV, CUR, snap(slow=649.98)) is None  # EMAs 2 cents apart
    assert s.find_setup(PREV, CUR, snap(vwap=650.42)) is None  # price 3 cents above VWAP
    assert VwapPullback().find_setup(PREV, CUR, snap(slow=649.98)) is not None  # baseline


def test_trades_whose_target_would_not_cover_costs_are_skipped():
    h = Harness(settings=replace(FAST, min_reward_to_cost=3.0))
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30), call_651=(1.00, 1.05))  # a 5-cent spread
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0)
    assert h.engine.working_orders == {}


# --- opening range breakout ---


def orb_morning(h, breakout_volume=2000.0):
    """A 9:30-9:45 range of 649.50-650.50, a quiet 9:45 candle, then a 9:46 breakout."""
    for minute in range(30, 45):
        t = at(9, minute)
        h.engine.on_bar(Bar("SPY", t, t + timedelta(minutes=1), 650, 650.5, 649.5, 650, 1000))
    t = at(9, 45)
    h.engine.on_bar(Bar("SPY", t, t + timedelta(minutes=1), 650, 650.4, 650.1, 650.3, 1000))
    h.option_quotes(at(9, 46, 30))
    h.spy(at(9, 46, 30), 650.70)
    t = at(9, 46)
    h.engine.on_bar(
        Bar("SPY", t, t + timedelta(minutes=1), 650.3, 650.8, 650.3, 650.7, breakout_volume)
    )


def test_orb_buys_a_call_on_a_high_volume_break_above_the_range():
    h = Harness(strategy=OpeningRangeBreakout())
    orb_morning(h)
    [order] = h.engine.working_orders.values()
    assert order.symbol == CALL_651
    assert h.strategy._entry.stop == pytest.approx(650.0)  # the middle of the range
    assert h.strategy._entry.target == pytest.approx(651.5)  # one range-height past the top


def test_orb_ignores_a_breakout_on_ordinary_volume():
    h = Harness(strategy=OpeningRangeBreakout())
    orb_morning(h, breakout_volume=1100.0)
    assert h.engine.working_orders == {}


def test_orb_judges_the_breakouts_volume_against_the_candles_before_it():
    # A busy open (the 9:30 auction trades 50x a later candle), then quieter candles: a
    # breakout on twice their volume counts, though far below the opening minutes'.
    h = Harness(strategy=OpeningRangeBreakout())
    for minute in range(30, 46):
        t = at(9, minute)
        volume = 500_000 if minute == 30 else 20_000 if minute < 36 else 10_000
        h.engine.on_bar(Bar("SPY", t, t + timedelta(minutes=1), 650, 650.5, 649.5, 650, volume))
    h.option_quotes(at(9, 46, 30))
    h.spy(at(9, 46, 30), 650.70)
    t = at(9, 46)
    h.engine.on_bar(Bar("SPY", t, t + timedelta(minutes=1), 650.3, 650.8, 650.3, 650.7, 20_000))
    [order] = h.engine.working_orders.values()
    assert order.symbol == CALL_651


def test_comparison_table_ranks_by_profit_and_shows_profit_factor():
    def result(*pnls):
        trades = [Trade("X", at(10, 0), at(10, 5), p) for p in pnls]
        return BacktestResult(sum(pnls), 0.0, trades, {}, [], 0.0)

    table = format_comparison({"loser": result(-10, -10, 5), "winner": result(30, -10)})
    lines = table.splitlines()
    assert lines[1].startswith("winner") and lines[2].startswith("loser")
    assert "3.00" in lines[1]  # won 30, lost 10
