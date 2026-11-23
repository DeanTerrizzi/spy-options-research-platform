from dataclasses import replace

import pytest
from conftest import TRADING_DAY, at
from test_strategy import CALL_651, FAST, Harness

from spy0dte.backtest import BacktestResult, format_comparison, variant_label
from spy0dte.engine import Trade
from spy0dte.models import Quote, Side, SpreadOrder
from spy0dte.momentum import new_extreme
from spy0dte.recorder import occ_symbol
from spy0dte.strategies import RISK_PROFILES, make_strategy

CALL_652 = occ_symbol(TRADING_DAY, "C", 652)


def _signal(settings):
    h = Harness(settings)
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30))  # the 651 call: bid 1.00, ask 1.02
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0)  # a call at SPY 650.40
    return h


def _enter(settings):
    h = _signal(settings)
    h.option_quotes(at(10, 1, 1))  # fills at the ask, 1.02
    return h


# --- exits on the option's own price ---


def test_takes_profit_when_the_option_is_up_enough():
    h = _enter(replace(FAST, premium_target=0.5, target_atr=20))
    assert h.strategy._pos.paid == 1.02
    h.option_quotes(at(10, 2), call_651=(1.52, 1.54))  # up 49%: hold
    assert h.engine.working_orders == {}
    h.option_quotes(at(10, 2, 30), call_651=(1.54, 1.56))  # up 51%: sell
    [order] = h.engine.working_orders.values()
    assert order.side is Side.SELL and order.symbol == CALL_651


def test_gets_out_when_the_option_loses_enough():
    h = _enter(replace(FAST, premium_stop=0.3, stop_atr=20))
    h.option_quotes(at(10, 2), call_651=(0.72, 0.74))  # down 29%
    assert h.engine.working_orders == {}
    h.option_quotes(at(10, 2, 30), call_651=(0.70, 0.72))  # down 31%
    assert [o.side for o in h.engine.working_orders.values()] == [Side.SELL]


def test_without_premium_exits_the_option_price_alone_never_exits():
    h = _enter(FAST)
    h.option_quotes(at(10, 2), call_651=(5.00, 5.02))
    assert h.engine.working_orders == {}


# --- scaling targets and stops ---


def test_target_and_stop_scaling():
    base = _enter(FAST).strategy._pos
    scaled = _enter(replace(FAST, target_scale=2.0, stop_scale=0.5)).strategy._pos
    assert scaled.target - 650.40 == pytest.approx(2 * (base.target - 650.40))
    assert 650.40 - scaled.stop == pytest.approx(0.5 * (650.40 - base.stop))


# --- entering at the midpoint ---


def test_midpoint_entry_waits_for_a_seller_to_come_down():
    h = _signal(replace(FAST, entry_at_mid=True))
    [order] = h.engine.working_orders.values()
    assert order.limit_price == 1.01  # between 1.00 and 1.02, not the 1.02 ask
    h.option_quotes(at(10, 1, 1))  # still 1.00 / 1.02: no fill
    assert h.engine.position(CALL_651) == 0
    h.option_quotes(at(10, 1, 5), call_651=(0.99, 1.01))  # a seller at 1.01
    assert h.engine.position(CALL_651) == 1
    assert h.strategy._pos.paid == 1.01


# --- risk profiles ---


def test_risk_profiles_apply_to_any_strategy_and_explicit_settings_win():
    low = make_strategy("vwap-trend", risk="low").s
    assert (low.strike_offset, low.target_scale, low.trail_r) == (1, 0.6, 1.0)
    high = make_strategy("orb-day", risk="high").s
    assert high.strike_offset == -2 and high.target_scale == 2.0
    assert make_strategy("vwap-trend", risk="low", trail_r=0).s.trail_r == 0
    assert set(RISK_PROFILES) == {"low", "high"}
    assert variant_label(risk="high", entry_at_mid=True) == "high risk, midpoint entries"


def test_lotto_breakout_rule():
    assert new_extreme(651.0, prior_high=650.5, prior_low=648, vwap=649, heavy=True) == 1
    assert new_extreme(651.0, prior_high=650.5, prior_low=648, vwap=649, heavy=False) == 0
    assert new_extreme(647.5, prior_high=650.5, prior_low=648, vwap=649, heavy=True) == -1
    assert new_extreme(650.0, prior_high=650.5, prior_low=648, vwap=649, heavy=True) == 0
    lotto = make_strategy("lotto-breakout").s
    assert (lotto.strike_offset, lotto.premium_target, lotto.premium_stop) == (-2, 2.0, 0.5)


def test_comparison_shows_win_size_next_to_loss_size():
    trades = [Trade("X", at(10, 0), at(10, 5), p) for p in (30, -10, -10)]
    table = format_comparison({"s": BacktestResult(10, 0, trades, {}, [], 0)})
    header, row = table.splitlines()
    assert "W/L" in header and "  3.0" in row  # wins average 3x the losses


# --- debit spreads instead of single options ---


def test_debit_spread_buys_the_option_and_sells_one_further_out():
    h = Harness(replace(FAST, debit_width=1.0, target_atr=20))
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30))
    h.engine.on_quote(Quote(CALL_652, at(9, 59, 30), 0.60, 0.62))
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0)  # a call: buy the 651 (650's spread is too wide)
    [order] = h.engine.working_orders.values()
    assert isinstance(order, SpreadOrder)
    assert [(leg.symbol, leg.side) for leg in order.legs] == [
        (CALL_651, Side.BUY),
        (CALL_652, Side.SELL),
    ]
    assert order.limit_credit == pytest.approx(-(1.02 - 0.60 + 0.02))  # pay at most the debit

    h.option_quotes(at(10, 1, 1))
    h.engine.on_quote(Quote(CALL_652, at(10, 1, 1), 0.60, 0.62))  # both legs fill
    pos = h.strategy._pos
    assert pos.paid == pytest.approx(0.42) and len(pos.legs) == 2

    h.spy(at(10, 5), pos.stop - 0.01)  # stopped out: both legs are closed together
    [exit_order] = h.engine.working_orders.values()
    assert [(leg.symbol, leg.side) for leg in exit_order.legs] == [
        (CALL_651, Side.SELL),
        (CALL_652, Side.BUY),
    ]
    h.engine.on_quote(Quote(CALL_652, at(10, 5, 1), 0.50, 0.52))  # both legs fill here
    [trade] = h.engine.trades
    assert trade.symbol == f"{CALL_651}/{CALL_652}"
    assert trade.pnl == pytest.approx((1.00 - 0.52 - 0.42) * 100 - h.engine.broker.total_fees)
    assert variant_label(debit_width=2.0) == "$2-wide debit spreads"
