from datetime import timedelta

import pytest
from conftest import at

from spy0dte.engine import TradingEngine
from spy0dte.models import Bar, OrderRequest, Quote, Side
from spy0dte.risk import RiskGuard, RiskLimits
from spy0dte.sim_broker import SimBroker
from spy0dte.strategy import VwapPullback, VwapPullbackSettings

CALL_650 = "SPY260928C00650000"
CALL_651 = "SPY260928C00651000"
PUT_650 = "SPY260928P00650000"
# Short indicator periods so a few candles warm everything up.
FAST = VwapPullbackSettings(ema_fast=2, ema_slow=3, rsi_period=2, atr_period=2)


def candle(o, h, low, c, minute=0):
    return Bar("SPY", at(10, minute), at(10, minute + 1), o, h, low, c, 1000)


# --- the entry rules ---


def test_long_setup_needs_trend_pullback_confirmation_and_rsi():
    s = VwapPullback()
    prev = candle(650.30, 650.35, 650.05, 650.10)  # a down candle
    cur = candle(650.05, 650.50, 649.95, 650.45, minute=1)  # engulfs it, dipped to the EMA
    ok = {"fast": 650.00, "slow": 649.80, "vwap": 649.50, "rsi": 60}

    assert s._signal(prev, cur, **ok) == 1
    assert s._signal(prev, cur, **{**ok, "rsi": 75}) == 0  # overbought
    assert s._signal(prev, cur, **{**ok, "vwap": 651.0}) == 0  # below VWAP
    assert s._signal(prev, cur, **{**ok, "slow": 650.2}) == 0  # EMAs pointing down
    assert s._signal(prev, cur, **{**ok, "fast": 649.90}) == 0  # never pulled back to the EMA


def test_short_setup_is_the_mirror_image():
    s = VwapPullback()
    prev = candle(650.10, 650.35, 650.05, 650.30)  # an up candle
    cur = candle(650.35, 650.45, 649.90, 649.95, minute=1)  # engulfs it, rallied to the EMA
    assert s._signal(prev, cur, fast=650.40, slow=650.60, vwap=651.0, rsi=40) == -1
    assert s._signal(prev, cur, fast=650.40, slow=650.60, vwap=651.0, rsi=20) == 0  # oversold


# --- entries and exits through the real engine ---


class Harness:
    """Drives the strategy through the real engine and simulated broker."""

    def __init__(self, settings=FAST, strategy=None):
        self.strategy = strategy or VwapPullback(settings)
        self.engine = TradingEngine(self.strategy, SimBroker(), RiskGuard(RiskLimits()))

    def warm_up(self, until_minute: int) -> None:
        """One-minute SPY bars, gently rising, from 9:30 up to 9:`until_minute`."""
        t = at(9, 30)
        price = 650.0
        while t < at(9, until_minute):
            price += 0.02
            end = t + timedelta(minutes=1)
            self.engine.on_bar(Bar("SPY", t, end, price, price + 0.1, price - 0.1, price, 1000))
            t = end

    def option_quotes(self, ts, call_650=(0.98, 1.10), call_651=(1.00, 1.02)):
        self.engine.on_quote(Quote(CALL_650, ts, *call_650))  # too wide a spread
        self.engine.on_quote(Quote(CALL_651, ts, *call_651))
        self.engine.on_quote(Quote(PUT_650, ts, 1.00, 1.02))

    def spy(self, ts, price):
        self.engine.on_quote(Quote("SPY", ts, price - 0.01, price + 0.01))

    def signal_on_next_candle(self, minute: int, direction: int = 1, hour: int = 10) -> None:
        self.strategy._signal = lambda *args, **kwargs: direction
        t = at(hour, minute)
        self.engine.on_bar(Bar("SPY", t, t + timedelta(minutes=1), 650.4, 650.5, 650.3, 650.4, 1))


def test_enters_on_a_signal_with_the_nearest_tight_spread_call_then_takes_profit():
    h = Harness()
    h.warm_up(until_minute=59)  # 9:30 to 9:59
    h.option_quotes(at(9, 59, 30))
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0)  # the 10:00 candle closes at 10:01

    [(order_id, order)] = h.engine.working_orders.items()
    assert order == OrderRequest(CALL_651, Side.BUY, 1, limit_price=1.04)  # ask + 2 cents

    h.option_quotes(at(10, 1, 1))  # arrives after the 250 ms delay: fills at the ask
    assert h.engine.position(CALL_651) == 1
    target = h.strategy._pos.target

    h.spy(at(10, 2), target + 0.01)  # SPY reaches the target: sell
    h.option_quotes(at(10, 2, 1), call_651=(1.30, 1.32))
    assert h.engine.position(CALL_651) == 0
    [trade] = h.engine.trades
    assert trade.pnl == pytest.approx((1.30 - 1.02) * 100 - h.engine.broker.total_fees)
    assert h.strategy._trades_today == 1


def test_short_signal_buys_a_put():
    h = Harness()
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30))
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0, direction=-1)
    [order] = h.engine.working_orders.values()
    assert order.symbol == PUT_650


def test_unfilled_entry_is_cancelled_after_10_seconds():
    h = Harness()
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30))
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0)

    h.option_quotes(at(10, 1, 11), call_651=(1.18, 1.20))  # ran away past our limit
    assert h.engine.working_orders == {}
    assert h.strategy._entry is None
    assert h.engine.position(CALL_651) == 0


def test_time_stop_exits_after_10_minutes():
    h = Harness()
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30))
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0)
    h.option_quotes(at(10, 1, 1))
    assert h.engine.position(CALL_651) == 1

    h.spy(at(10, 10), 650.40)  # 9 minutes in, going nowhere: hold
    assert h.engine.working_orders == {}
    h.spy(at(10, 11, 2), 650.40)  # 10 minutes: give up
    [order] = h.engine.working_orders.values()
    assert order.side is Side.SELL


def test_no_entries_before_9_45():
    h = Harness()
    h.warm_up(until_minute=39)
    h.option_quotes(at(9, 39, 30))
    h.spy(at(9, 39, 30), 650.40)
    h.signal_on_next_candle(minute=39, hour=9)  # closes at 9:40
    assert h.engine.working_orders == {}


def test_no_entry_when_every_nearby_option_has_a_wide_spread():
    h = Harness()
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30), call_651=(0.90, 1.10))
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0)
    assert h.engine.working_orders == {}
