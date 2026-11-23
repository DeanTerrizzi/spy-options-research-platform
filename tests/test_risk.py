from datetime import date, datetime, time, timedelta

import pytest
from conftest import CALL, PUT, TRADING_DAY, at

from spy0dte.models import OrderRequest, Side
from spy0dte.risk import RiskGuard, RiskLimits

BUY_1 = OrderRequest(CALL, Side.BUY, 1)
SELL_1 = OrderRequest(CALL, Side.SELL, 1)


def check(guard, request, now, positions=None, pending=0, pnl=0.0):
    return guard.check(request, now, positions or {}, pending, pnl)


def test_entry_allowed_during_the_day():
    assert check(RiskGuard(RiskLimits()), BUY_1, at(10, 0)) is None


def test_no_entries_before_the_open_or_near_the_close():
    guard = RiskGuard(RiskLimits())
    assert "not open" in check(guard, BUY_1, at(9, 29, 59))
    assert "close" in check(guard, BUY_1, at(15, 30))


def test_exits_are_always_allowed():
    guard = RiskGuard(RiskLimits())
    assert check(guard, SELL_1, at(15, 55), positions={CALL: 1}) is None


def test_flatten_time():
    guard = RiskGuard(RiskLimits())
    assert not guard.must_flatten(at(15, 44, 59), day_pnl=0)
    assert guard.must_flatten(at(15, 45), day_pnl=0)


def test_early_close_moves_the_cutoffs():
    day_after_thanksgiving = date(2026, 11, 27)
    guard = RiskGuard(RiskLimits(), early_closes={day_after_thanksgiving: time(13, 0)})

    assert check(guard, BUY_1, at(12, 29, day=day_after_thanksgiving)) is None
    assert "close" in check(guard, BUY_1, at(12, 30, day=day_after_thanksgiving))
    assert guard.must_flatten(at(12, 45, day=day_after_thanksgiving), day_pnl=0)


def test_daily_loss_limit_halts_entries_but_not_exits():
    guard = RiskGuard(RiskLimits(max_daily_loss=200))

    assert "halted" in check(guard, BUY_1, at(11, 0), positions={CALL: 1}, pnl=-200)
    assert check(guard, SELL_1, at(11, 0), positions={CALL: 1}, pnl=-200) is None
    assert guard.must_flatten(at(11, 0), day_pnl=-200)
    # The halt sticks for the rest of the day even if prices recover.
    assert "halted" in check(guard, BUY_1, at(11, 5), pnl=-50)
    assert check(guard, BUY_1, at(10, 0, day=TRADING_DAY + timedelta(days=1))) is None


def test_open_contract_limit_counts_positions_and_pending_orders():
    guard = RiskGuard(RiskLimits(max_open_contracts=2))
    put = OrderRequest(PUT, Side.BUY, 1)

    assert check(guard, put, at(10, 0), positions={CALL: 1}) is None
    assert "open contracts" in check(guard, put, at(10, 0), positions={CALL: 2})
    assert "open contracts" in check(guard, put, at(10, 0), positions={CALL: 1}, pending=1)


def test_daily_order_limit_resets_the_next_day():
    guard = RiskGuard(RiskLimits(max_orders_per_day=3))
    for _ in range(3):
        guard.record_order(at(10, 0))

    assert "order limit" in check(guard, BUY_1, at(10, 1))
    assert check(guard, BUY_1, at(10, 0, day=TRADING_DAY + timedelta(days=1))) is None


def test_short_selling_is_blocked_by_default():
    guard = RiskGuard(RiskLimits())
    assert "short" in check(guard, SELL_1, at(10, 0))
    flip = OrderRequest(CALL, Side.SELL, 2)
    assert "short" in check(guard, flip, at(10, 0), positions={CALL: 1})

    allowing = RiskGuard(RiskLimits(allow_short=True))
    assert check(allowing, SELL_1, at(10, 0)) is None


def test_naive_timestamps_are_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        check(RiskGuard(RiskLimits()), BUY_1, datetime(2026, 9, 28, 10, 0))
