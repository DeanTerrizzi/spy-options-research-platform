"""Strategies on other markets and SPY's order flow (cross_market.py, order_flow.py)."""

from datetime import timedelta
from types import SimpleNamespace

from conftest import at

from spy0dte.cross_market import BreadthBreakout, RiskDivergence, TechLeads
from spy0dte.markets import Markets
from spy0dte.models import Bar
from spy0dte.order_flow import AbsorptionFade, FlowVwapBreak
from spy0dte.strategy import Snapshot


def spy(minute, o, h, low, c, size=1, hour=9, base=30):
    start = at(hour, base) + timedelta(minutes=minute * size)
    return Bar("SPY", start, start + timedelta(minutes=size), o, h, low, c, 1000)


def snap(candle, vwap=650.0, atr=0.5):
    return Snapshot(candle, 650.0, 650.0, vwap, 50.0, atr)


def markets_moving(**moves):
    """Each symbol's 1-minute candles from 9:30 to 11:00, moving `moves[symbol]` in all
    (e.g. RSP=0.004 is +0.4%), evenly."""
    m = Markets()
    rows = []
    for symbol, move in moves.items():
        for i in range(90):
            start = at(9, 30) + timedelta(minutes=i)
            price = 100 * (1 + move * (i + 1) / 90)
            rows.append({
                "symbol": symbol, "start": start.isoformat(),
                "end": (start + timedelta(minutes=1)).isoformat(), "open": 100 if i == 0 else price,
                "high": price, "low": price, "close": price, "volume": 1,
            })  # fmt: skip
    m.add_candles(rows)
    return m


def with_markets(strategy, markets):
    strategy.ctx = SimpleNamespace(markets=markets)
    return strategy


def test_breadth_breakout_needs_the_average_stock_with_it():
    def run(markets):
        s = with_markets(BreadthBreakout(), markets)
        for i in range(6):  # the opening range, 9:30-10:00 on 5-minute candles: 649-651
            s.watch(spy(i, 650, 651, 649, 650, size=5), None)
        prev = spy(6, 650.5, 650.9, 650.4, 650.8, size=5)
        cur = spy(7, 650.8, 651.6, 650.7, 651.5, size=5)  # 10:05-10:10, closes above 651
        return s.signal(prev, cur, snap(cur))

    assert run(markets_moving(RSP=0.004, IWM=0.003)) == 1
    assert run(markets_moving(RSP=0.004, IWM=-0.002)) == 0  # small companies falling
    assert run(Markets()) == 0  # nothing recorded: no trade


def test_tech_leads_when_qqq_makes_the_high_first():
    s = with_markets(TechLeads(), markets_moving(QQQ=0.005))  # QQQ at a new high all along
    for i in range(14):
        s.recent.append(spy(30 + i, 651, 652.5 if i == 0 else 651.2, 650.5, 651))
    cur = spy(44, 650.6, 651.0, 650.5, 650.9)  # 10:14: SPY turns up, still well short of 652.5
    s.recent.append(cur)
    setup = s.find_setup(s.recent[-2], cur, snap(cur))
    assert setup is not None and setup.direction == 1 and setup.target == 652.5
    assert setup.stop < 650.5
    lagging = with_markets(TechLeads(), markets_moving(QQQ=-0.005))  # QQQ at lows instead
    lagging.recent.extend(s.recent)
    assert lagging.find_setup(s.recent[-2], cur, snap(cur)) is None  # SPY isn't turning down


def test_risk_divergence_fades_the_high_when_bonds_turn_cautious():
    s = with_markets(RiskDivergence(), markets_moving(HYG=-0.004, TLT=0.004))
    prev = spy(0, 652.0, 653.0, 651.9, 652.8, size=5, hour=10, base=30)
    cur = spy(1, 652.8, 652.9, 651.7, 651.8, size=5, hour=10, base=30)  # closes below prev's low
    s._day_high, s._day_low = 653.0, 648.0
    assert s.signal(prev, cur, snap(cur)) == -1
    calm = with_markets(RiskDivergence(), markets_moving(HYG=0.004, TLT=-0.004))
    calm._day_high, calm._day_low = 653.0, 648.0
    assert calm.signal(prev, cur, snap(cur)) == 0  # bonds say risk-on: no fade


def flow_markets(bought, sold, until=(10, 30)):
    """Even flow from 9:31 to `until`: `bought` and `sold` per 5 seconds."""
    m = Markets()
    t, end = at(9, 31), at(*until)
    rows = []
    while t < end:
        rows.append({"start": t.isoformat(), "buy_volume": bought, "sell_volume": sold})
        t += timedelta(seconds=5)
    m.add_flow(rows)
    return m


def test_absorption_fade_at_a_high_with_selling_underneath():
    def run(bought, sold):
        s = with_markets(AbsorptionFade(), flow_markets(bought, sold))
        for i in range(5):
            s.recent.append(spy(i, 650, 651, 649.5, 650.5, size=5, hour=10))
        cur = spy(5, 650.8, 651.8, 650.6, 650.9, size=5, hour=10)  # a new high, closing weak
        s.recent.append(cur)
        return s.find_setup(s.recent[-2], cur, snap(cur, vwap=649.0))

    setup = run(bought=100, sold=200)  # a third bought at the ask: absorbed
    assert setup is not None and setup.direction == -1 and setup.target == 649.0
    assert run(bought=200, sold=100) is None  # the buying is real: no fade


def test_flow_vwap_break_needs_the_flow_behind_it():
    def run(bought, sold):
        s = with_markets(FlowVwapBreak(), flow_markets(bought, sold, until=(10, 20)))
        prev = spy(0, 649.8, 650.0, 649.7, 649.9, hour=10, base=20)
        cur = spy(1, 649.9, 650.4, 649.9, 650.3, hour=10, base=20)  # 10:21: closes above VWAP
        return s.signal(prev, cur, snap(cur))

    assert run(bought=70, sold=30) == 1
    assert run(bought=50, sold=50) == 0
    assert run(bought=20, sold=80) == 0  # selling into the break


def test_the_breadth_filter_skips_trades_against_the_average_stock():
    from dataclasses import replace

    from test_strategy import FAST, Harness

    def call_with(markets, settings):
        h = Harness(settings)
        h.engine.markets = markets
        h.warm_up(until_minute=59)
        h.option_quotes(at(9, 59, 30))
        h.spy(at(9, 59, 30), 650.40)
        h.signal_on_next_candle(minute=0)  # a call setup
        return h.strategy._entry

    falling = markets_moving(RSP=-0.004)
    assert call_with(falling, FAST)  # off by default
    assert call_with(falling, replace(FAST, breadth_filter=True)) is None
    assert call_with(markets_moving(RSP=0.004), replace(FAST, breadth_filter=True))
    assert call_with(Markets(), replace(FAST, breadth_filter=True))  # not recorded: no effect
