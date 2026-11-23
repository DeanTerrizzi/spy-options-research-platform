"""Dean's Strategy (deans.py) and its search (deans_search.py): the indicators' readings, a
rule's trigger and confirmations, the exits a fixed number of dollars from what was paid, and
the search's pricing of a trade at the option's bid. Every price here is made up."""

from dataclasses import replace
from datetime import timedelta

import numpy as np
from conftest import at
from test_risk_profiles import _enter
from test_strategy import CALL_651, FAST

from spy0dte import deans
from spy0dte import deans_search as ds
from spy0dte import indicator_search as search
from spy0dte.models import Bar, Side


def _bars(prices, start=(9, 30)):
    out, t = [], at(*start)
    for i, p in enumerate(prices):
        o = prices[i - 1] if i else p
        out.append(Bar("SPY", t, t + timedelta(minutes=1), o, max(o, p) + 0.01,
                       min(o, p) - 0.01, p, 1000))  # fmt: skip
        t += timedelta(minutes=1)
    return out


def test_a_gauge_reads_nothing_until_ready_and_an_event_only_on_its_candle():
    g = deans.Gauge("ema", 1, (3, 8))
    falling = [500 - 0.1 * i for i in range(10)]
    rising = [falling[-1] + 0.3 * (i + 1) for i in range(5)]
    seen = []
    for bar in _bars(falling + rising):
        g.update(bar)
        seen.append((g.read("above"), g.read("cross")))
    assert seen[:7] == [(0, 0)] * 7  # the 8 EMA needs 8 candles
    assert seen[8] == (-1, 0)  # fast under slow while falling
    crossed = [i for i, (_, c) in enumerate(seen) if c == 1]
    assert len(crossed) == 1 and seen[crossed[0]][0] == 1 and seen[-1] == (1, 0)
    five = deans.Gauge("vwap", 5, ())
    for i, bar in enumerate(_bars([500.0] * 9)):
        five.update(bar)
        assert five.closed == (i == 4)  # the 5-minute candle 9:30-9:35 closes with 9:34's


def test_a_rule_needs_its_trigger_and_every_confirmation_to_agree():
    cross = deans.Part("ema", 1, (3, 8), "cross")
    above_vwap = deans.Part("vwap", 1, (), "above")
    strong = deans.Part("adx", 1, (7,), "over-20")
    rule = deans.Rule(cross, (above_vwap,))
    assert rule.label() == ("ema(3,8) cross on 1-minute candles, with vwap above on 1-minute "
                            "candles agreeing")  # fmt: skip
    r = deans.Reader(rule)
    r.gauges[cross.gauge].now, r.gauges[cross.gauge].prev = (0.1,), (-0.1,)
    r.gauges[cross.gauge].closed = True
    r.gauges[above_vwap.gauge].now = (0.5,)
    assert r.direction() == 1
    r.gauges[above_vwap.gauge].now = (-0.5,)
    assert r.direction() == 0  # SPY under VWAP: no call
    alone = deans.Reader(deans.Rule(None, (above_vwap, strong)))
    alone.gauges[above_vwap.gauge].now = (-0.5,)
    alone.gauges[strong.gauge].now = (2.0, 30.0)  # (DI+ less DI-, ADX): strong, either way
    assert alone.direction() == -1  # the states alone agree on a put
    alone.gauges[strong.gauge].now = (2.0, 15.0)
    assert alone.direction() == 0
    only_strength = deans.Reader(deans.Rule(None, (strong,)))
    only_strength.gauges[strong.gauge].now = (2.0, 30.0)
    assert only_strength.direction() == 0  # strength says no direction


def test_the_option_exits_a_fixed_number_of_dollars_from_what_was_paid():
    h = _enter(replace(FAST, premium_stop_dollars=0.30, premium_target_dollars=0.60,
                       target_atr=20, stop_atr=20))  # fmt: skip
    assert h.strategy._pos.paid == 1.02
    h.option_quotes(at(10, 2), call_651=(1.61, 1.63))  # up $0.59: hold
    assert h.engine.working_orders == {}
    h.option_quotes(at(10, 2, 30), call_651=(1.62, 1.64))  # up $0.60: sell
    [order] = h.engine.working_orders.values()
    assert order.side is Side.SELL and order.symbol == CALL_651
    h = _enter(replace(FAST, premium_stop_dollars=0.30, target_atr=20, stop_atr=20))
    h.option_quotes(at(10, 2), call_651=(0.73, 0.75))  # down $0.29: hold
    assert h.engine.working_orders == {}
    h.option_quotes(at(10, 2, 30), call_651=(0.72, 0.74))  # down $0.30: out
    assert [o.side for o in h.engine.working_orders.values()] == [Side.SELL]


def _day():
    """SPY at 100.20 all morning; the 100 call's bid rises a cent a minute from $1.00 after
    9:46, its ask 2 cents over."""
    spy = np.zeros((1, search.MINUTES, 5))
    spy[0, :, :4] = 100.2
    spy[0, :, 4] = 1000
    quotes = np.full((1, 2, 2 * search.STRIKES + 1, search.MINUTES + 1, 2), np.nan)
    for m in range(search.MINUTES + 1):
        bid = 1.0 + max(0, m - 16) * 0.01
        quotes[0, 0, search.STRIKES, m] = (bid, bid + 0.02)
    return search.Days(["2025-03-12"], spy, quotes.astype(np.float32), np.array([100]))


def test_the_search_prices_each_trade_at_the_bid_once_it_reaches_the_stop_or_twice_it():
    offered, pnl = ds.trades(_day())
    k = ds.STRIKES.index(0)
    assert offered[0, :, 0, k].all() and not offered[0, :, 1, k].any()  # no put quoted
    fees = search.OPEN_FEE + search.CLOSE_FEE
    # after the 9:45 candle: bought at the ask of 9:45 ($1.02); the bid is $1.01 at 9:47
    x = ds.STOPS.index(0.25)  # out once the bid is $1.52 (at 10:38)
    assert round(pnl[0, 0, 0, k, x], 2) == round((1.52 - 1.02) * 100 - fees, 2)
    big = ds.STOPS.index(1.00)  # $3.02 is reached only at 1:08 PM
    assert round(pnl[0, 0, 0, k, big], 2) == round((3.02 - 1.02) * 100 - fees, 2)
    assert not offered[0, :, 0, ds.STRIKES.index(1)].any()  # the 99 call isn't quoted
