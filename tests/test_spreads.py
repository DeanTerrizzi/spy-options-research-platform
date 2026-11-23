from datetime import timedelta

import pytest
from conftest import TRADING_DAY, at

from spy0dte.engine import TradingEngine
from spy0dte.models import Bar, Fill, Leg, OrderRequest, Quote, Side, SpreadOrder
from spy0dte.options import SECONDS_PER_YEAR, black_scholes
from spy0dte.paper import FillLog
from spy0dte.recorder import occ_symbol
from spy0dte.risk import RiskGuard, RiskLimits
from spy0dte.sim_broker import SimBroker
from spy0dte.strategies import STYLES, make_strategy, style_of
from spy0dte.strategy import describe_option
from spy0dte.synthetic import option_quote


def put(strike):
    return occ_symbol(TRADING_DAY, "P", strike)


def call(strike):
    return occ_symbol(TRADING_DAY, "C", strike)


PUT_SPREAD = SpreadOrder((Leg(put(645), Side.SELL, 1), Leg(put(643), Side.BUY, 1)), 0.30)


# --- the simulated broker ---


def test_spread_legs_fill_together_at_the_natural_price():
    broker = SimBroker()
    order_id = broker.submit(PUT_SPREAD, at(10, 0))
    broker.on_quote(Quote(put(645), at(10, 0, 1), 0.60, 0.62))
    assert broker.on_quote(Quote(put(643), at(10, 0, 1), 0.28, 0.31)) == []  # 0.29 < 0.30
    fills = broker.on_quote(Quote(put(643), at(10, 0, 2), 0.28, 0.30))  # 0.60 - 0.30 = 0.30
    assert [(f.symbol, f.side, f.price) for f in fills] == [
        (put(645), Side.SELL, 0.60),  # sold at the bid
        (put(643), Side.BUY, 0.30),  # bought at the ask
    ]
    assert {f.order_id for f in fills} == {order_id}
    assert broker.positions[put(645)].qty == -1 and broker.positions[put(643)].qty == 1


def test_spread_waits_for_the_latency_and_every_leg_quote():
    broker = SimBroker()
    broker.submit(PUT_SPREAD, at(10, 0))
    assert broker.on_quote(Quote(put(645), at(10, 0, 0, 100), 0.60, 0.62)) == []  # too soon
    assert broker.on_quote(Quote(put(645), at(10, 0, 1), 0.60, 0.62)) == []  # no 643 quote yet


# --- the risk limits ---


def check(guard, order, positions=None):
    return guard.check_spread(order, at(10, 0), positions or {}, 0, 0.0)


def test_only_covered_spreads_may_sell_options():
    guard = RiskGuard(RiskLimits())
    assert check(guard, PUT_SPREAD) is None
    naked = SpreadOrder((Leg(put(645), Side.SELL, 1), Leg(call(660), Side.BUY, 1)))
    assert "without protection" in check(guard, naked)
    debit = SpreadOrder((Leg(put(645), Side.SELL, 1), Leg(put(647), Side.BUY, 1)))
    assert check(guard, debit) is None  # a debit spread: the loss is capped at what's paid
    too_big = SpreadOrder((Leg(put(645), Side.SELL, 2), Leg(put(643), Side.BUY, 1)))
    assert "without protection" in check(guard, too_big)


def test_iron_condor_fits_the_contract_limit_and_closing_is_always_allowed():
    guard = RiskGuard(RiskLimits())
    condor = SpreadOrder(
        (
            Leg(put(645), Side.SELL, 1),
            Leg(put(643), Side.BUY, 1),
            Leg(call(655), Side.SELL, 1),
            Leg(call(657), Side.BUY, 1),
        )
    )
    assert check(guard, condor) is None
    assert "open contracts" in check(guard, condor, {put(640): 1})
    closing = SpreadOrder((Leg(put(645), Side.BUY, 1), Leg(put(643), Side.SELL, 1)))
    late = guard.check_spread(closing, at(15, 50), {put(645): -1, put(643): 1}, 0, 0.0)
    assert late is None


def test_single_options_still_cant_be_sold_short():
    guard = RiskGuard(RiskLimits())
    reason = guard.check(OrderRequest(put(645), Side.SELL, 1), at(10, 0), {}, 0, 0.0)
    assert "short" in reason


# --- the engine: one spread, one trade ---


class Idle:
    def on_quote(self, quote, ctx): ...
    def on_bar(self, bar, ctx): ...
    def on_fill(self, fill, ctx): ...


def test_a_spread_is_one_trade_including_when_the_engine_flattens_it():
    engine = TradingEngine(Idle(), SimBroker(), RiskGuard(RiskLimits()))
    engine.on_quote(Quote(put(645), at(10, 0), 0.60, 0.62))
    engine.on_quote(Quote(put(643), at(10, 0), 0.28, 0.30))
    assert engine.submit_spread(PUT_SPREAD) is not None
    engine.on_quote(Quote(put(643), at(10, 0, 1), 0.28, 0.30))  # fills: credit 0.30
    assert engine.trades == []
    engine.on_quote(Quote(put(645), at(15, 44), 0.10, 0.12))
    engine.on_quote(Quote(put(643), at(15, 44), 0.02, 0.04))
    engine.on_quote(Quote(put(645), at(15, 45), 0.10, 0.12))  # the flatten sends both legs
    engine.on_quote(Quote(put(645), at(15, 45, 1), 0.10, 0.12))
    engine.on_quote(Quote(put(643), at(15, 45, 1), 0.02, 0.04))
    [trade] = engine.trades
    assert trade.symbol == f"{put(645)}/{put(643)}"
    fees = engine.broker.total_fees
    assert trade.pnl == pytest.approx((0.30 - (0.12 - 0.02)) * 100 - fees)


def test_restart_keeps_a_spreads_legs_together(tmp_path):
    log = FillLog(tmp_path)
    fills = [
        Fill("sim-1", put(645), Side.SELL, 1, 0.60, 1.1, at(10, 0, 1)),
        Fill("sim-1", put(643), Side.BUY, 1, 0.30, 1.1, at(10, 0, 1)),
        Fill("sim-2", put(645), Side.BUY, 1, 0.20, 0.1, at(11, 0)),
        Fill("sim-2", put(643), Side.SELL, 1, 0.05, 0.1, at(11, 0)),
    ]
    for f in fills:
        log.save(f)
    engine = TradingEngine(Idle(), SimBroker(), RiskGuard(RiskLimits()))
    engine.restore(log.load(TRADING_DAY), TRADING_DAY)
    [trade] = engine.trades
    assert trade.pnl == pytest.approx((0.30 - 0.15) * 100 - 2.4)


def test_spreads_are_described_plainly():
    assert describe_option(f"{put(645)}/{put(643)}") == "SPY 645/643 put spread"
    condor = "/".join([put(645), put(643), call(655), call(657)])
    assert describe_option(condor) == "SPY 645/643 put, 655/657 call iron condor"


# --- the strategies, through the engine ---


def chain(engine, now, spot, vol=0.15):
    """Quotes for 30 strikes around `spot`, priced by Black-Scholes."""
    years = (at(16, 0) - now).total_seconds() / SECONDS_PER_YEAR
    for strike in range(round(spot) - 15, round(spot) + 16):
        for right, symbol in (("C", call(strike)), ("P", put(strike))):
            bid, ask = option_quote(black_scholes(spot, strike, years, vol, right))
            if ask > 0:
                engine.on_quote(Quote(symbol, now, bid, ask))


def calm_morning(engine, until):
    """Flat 1-minute SPY bars around 650 from 9:30, with SPY quotes."""
    t = at(9, 30)
    while t < until:
        wiggle = 0.05 if t.minute % 2 else -0.05
        end = t + timedelta(minutes=1)
        engine.on_bar(Bar("SPY", t, end, 650, 650.2, 649.8, 650 + wiggle, 1000))
        engine.on_quote(Quote("SPY", end, 649.99, 650.01))
        t = end


def test_iron_condor_sells_both_sides_then_takes_profit_as_time_decays():
    from spy0dte.spreads import IronCondor

    condor = IronCondor()  # (the class, off the list since 10/17, behind calm-condor)
    engine = TradingEngine(condor, SimBroker(), RiskGuard(RiskLimits()))
    chain(engine, at(9, 59), 650)
    calm_morning(engine, until=at(10, 0))  # the 9:55 candle closes at 10:00, near VWAP
    [order] = engine.working_orders.values()
    assert isinstance(order, SpreadOrder) and len(order.legs) == 4
    sold = [leg for leg in order.legs if leg.side is Side.SELL]
    assert all(abs(float(leg.symbol[-8:]) / 1000 - 650) >= 3 for leg in sold)  # far out

    chain(engine, at(10, 0, 1), 650)  # the order fills
    assert sum(abs(engine.position(leg.symbol)) for leg in order.legs) == 4
    chain(engine, at(14, 0), 650)  # four hours of decay later, SPY unchanged
    engine.on_quote(Quote("SPY", at(14, 0, 1), 649.99, 650.01))  # checks the exit
    chain(engine, at(14, 0, 2), 650)  # the sold options are bought back
    sold_symbols = {leg.symbol for leg in sold}
    assert all(engine.position(s) == 0 for s in sold_symbols)
    # The protective options are worthless by now (no bids), so they're left to expire.
    assert engine.trades == []
    engine.on_quote(Quote("SPY", at(16, 0), 649.99, 650.01))
    engine.finish()
    [trade] = engine.trades
    assert all(engine.position(leg.symbol) == 0 for leg in order.legs)
    assert trade.pnl > 0 and describe_option(trade.symbol).endswith("iron condor")
    assert condor.journal[0].symbol == trade.symbol  # for machine learning


def test_spread_is_bought_back_when_spy_crosses_the_sold_strike():
    spread = make_strategy("afternoon-spread")
    engine = TradingEngine(spread, SimBroker(), RiskGuard(RiskLimits()))
    chain(engine, at(13, 59), 650)
    calm_morning(engine, until=at(13, 59))
    engine.on_bar(Bar("SPY", at(13, 59), at(14, 0), 650, 650.5, 650, 650.4, 1000))  # above VWAP
    [order] = engine.working_orders.values()
    assert all("P" in leg.symbol[9:10] for leg in order.legs)  # a put spread below
    chain(engine, at(14, 0, 1), 650.4)
    short = next(leg for leg in order.legs if leg.side is Side.SELL)
    strike = float(short.symbol[-8:]) / 1000
    chain(engine, at(14, 20), strike - 0.5)
    engine.on_quote(Quote("SPY", at(14, 20, 1), strike - 0.51, strike - 0.49))
    [exit_order] = engine.working_orders.values()
    assert all(
        leg.side is (Side.BUY if leg.symbol == short.symbol else Side.SELL)
        for leg in exit_order.legs
    )


def test_spread_strategies_are_their_own_style():
    names = ["trend-spread", "calm-condor", "afternoon-spread", "fade-spread"]
    assert all(style_of(n) == "spread" for n in names) and "spread" in STYLES
