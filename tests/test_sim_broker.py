from datetime import datetime

import pytest
from conftest import CALL, PUT, at

from spy0dte.models import OrderRequest, Quote, Side
from spy0dte.sim_broker import SimBroker


def quote(ts, bid, ask, symbol=CALL):
    return Quote(symbol, ts, bid, ask)


def test_buy_fills_at_ask_only_after_latency():
    broker = SimBroker()
    broker.submit(OrderRequest(CALL, Side.BUY, 1), at(10, 0))

    assert broker.on_quote(quote(at(10, 0, ms=100), 0.98, 1.00)) == []
    fills = broker.on_quote(quote(at(10, 0, ms=300), 0.99, 1.01))

    assert len(fills) == 1
    assert fills[0].price == 1.01
    assert broker.positions[CALL].qty == 1


def test_round_trip_profit_is_net_of_fees():
    broker = SimBroker()
    broker.submit(OrderRequest(CALL, Side.BUY, 1), at(10, 0))
    broker.on_quote(quote(at(10, 0, 1), 0.98, 1.00))
    broker.submit(OrderRequest(CALL, Side.SELL, 1), at(10, 5))
    broker.on_quote(quote(at(10, 5, 1), 1.10, 1.12))

    assert broker.realized_pnl == pytest.approx(10.00)  # 10 cents x 100 shares
    assert broker.total_fees == pytest.approx(1.0453 + 1.04859)
    assert broker.net_pnl == pytest.approx(10.00 - 1.0453 - 1.04859)
    assert broker.positions[CALL].qty == 0


def test_limit_buy_waits_for_the_ask_to_reach_it():
    broker = SimBroker()
    broker.submit(OrderRequest(CALL, Side.BUY, 1, limit_price=0.95), at(10, 0))

    assert broker.on_quote(quote(at(10, 0, 1), 0.94, 1.00)) == []  # bid touching isn't enough
    fills = broker.on_quote(quote(at(10, 0, 2), 0.88, 0.90))

    assert fills[0].price == 0.90  # fills at the ask when the ask is better than the limit


def test_cancelled_order_never_fills():
    broker = SimBroker()
    order_id = broker.submit(OrderRequest(CALL, Side.BUY, 1), at(10, 0))

    assert broker.cancel(order_id)
    assert broker.on_quote(quote(at(10, 0, 1), 0.98, 1.00)) == []
    assert not broker.cancel(order_id)


def test_sell_does_not_fill_without_a_bid():
    broker = SimBroker()
    broker.submit(OrderRequest(CALL, Side.SELL, 1), at(10, 0))

    assert broker.on_quote(quote(at(10, 0, 1), 0.00, 0.01)) == []


def test_crossed_quote_is_ignored():
    broker = SimBroker()
    broker.submit(OrderRequest(CALL, Side.BUY, 1), at(10, 0))

    assert broker.on_quote(quote(at(10, 0, 1), 1.10, 1.00)) == []


def test_orders_only_fill_on_their_own_symbol():
    broker = SimBroker()
    broker.submit(OrderRequest(CALL, Side.BUY, 1), at(10, 0))

    assert broker.on_quote(quote(at(10, 0, 1), 0.98, 1.00, symbol=PUT)) == []
    assert len(broker.working_orders) == 1


def test_open_long_is_valued_at_the_bid():
    broker = SimBroker()
    broker.submit(OrderRequest(CALL, Side.BUY, 1), at(10, 0))
    broker.on_quote(quote(at(10, 0, 1), 0.98, 1.00))
    broker.on_quote(quote(at(10, 0, 2), 1.05, 1.07))

    assert broker.unrealized_pnl() == pytest.approx(5.00)


def test_adding_averages_the_entry_and_partial_exit_realizes_profit():
    broker = SimBroker()
    broker.submit(OrderRequest(CALL, Side.BUY, 1), at(10, 0))
    broker.on_quote(quote(at(10, 0, 1), 0.98, 1.00))
    broker.submit(OrderRequest(CALL, Side.BUY, 1), at(10, 1))
    broker.on_quote(quote(at(10, 1, 1), 1.18, 1.20))
    assert broker.positions[CALL].avg_price == pytest.approx(1.10)

    broker.submit(OrderRequest(CALL, Side.SELL, 1), at(10, 2))
    broker.on_quote(quote(at(10, 2, 1), 1.30, 1.32))

    assert broker.realized_pnl == pytest.approx(20.00)
    assert broker.positions[CALL].qty == 1
    assert broker.positions[CALL].avg_price == pytest.approx(1.10)


def test_naive_timestamps_are_rejected():
    broker = SimBroker()
    with pytest.raises(ValueError, match="timezone-aware"):
        broker.submit(OrderRequest(CALL, Side.BUY, 1), datetime(2026, 9, 28, 10, 0))


def test_invalid_orders_are_rejected():
    with pytest.raises(ValueError):
        OrderRequest(CALL, Side.BUY, 0)
    with pytest.raises(ValueError):
        OrderRequest(CALL, Side.BUY, 1, limit_price=0)
