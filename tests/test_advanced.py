from datetime import time, timedelta

import pytest
from conftest import TRADING_DAY, at
from test_spreads import calm_morning, chain
from test_strategy import Harness

from spy0dte.daytrade import vwap_cross
from spy0dte.engine import TradingEngine
from spy0dte.headlines import Headline, HeadlineStore
from spy0dte.levels import noise_bounds, noise_signal
from spy0dte.market import DailyBar, DailyHistory
from spy0dte.models import Bar, Side, SpreadOrder
from spy0dte.risk import RiskGuard, RiskLimits
from spy0dte.shocks import news_since, shock_direction
from spy0dte.sim_broker import SimBroker
from spy0dte.strategies import make_strategy


def bar(start, o, c, h=None, low=None, minutes=1):
    h = max(o, c) + 0.02 if h is None else h
    low = min(o, c) - 0.02 if low is None else low
    return Bar("SPY", start, start + timedelta(minutes=minutes), o, h, low, c, 1000)


# --- the noise area ---


def half_hours(days, move_pct):
    """30-minute candles for `days` past days, each ending `move_pct` from its open."""
    bars = []
    for n in range(1, days + 1):
        day = TRADING_DAY - timedelta(days=n)
        t, price = at(9, 30, day=day), 650.0
        for _ in range(13):
            close = 650.0 * (1 + move_pct / 100)
            bars.append(bar(t, price, close, minutes=30))
            t, price = t + timedelta(minutes=30), close
    return bars


def test_noise_is_the_typical_move_from_the_open_at_that_time():
    history = DailyHistory([], half_hours(14, 0.2))
    assert history.noise(TRADING_DAY, time(10, 0)) == pytest.approx(0.002)
    assert DailyHistory([], half_hours(13, 0.2)).noise(TRADING_DAY, time(10, 0)) is None
    upper, lower = noise_bounds(day_open=651, prev_close=650, noise=0.002)
    assert upper == pytest.approx(651 * 1.002) and lower == pytest.approx(650 * 0.998)
    assert [noise_signal(c, upper, lower) for c in (653, 648, 650.5)] == [1, -1, 0]


def test_noise_area_buys_a_breakout_above_the_band_on_the_half_hour():
    h = Harness(strategy=make_strategy("noise-area"))
    yesterday = DailyBar(TRADING_DAY - timedelta(days=1), 649, 651, 648, 650.0, 1)
    h.engine.daily = DailyHistory([yesterday], half_hours(14, 0.1))  # band: +/-0.1%
    h.option_quotes(at(9, 30, 5))
    t, price = at(9, 30), 650.0
    while t < at(10, 0):  # a steady climb well past 650.65, the top of the band
        h.engine.on_bar(bar(t, price, price + 0.05))
        t, price = t + timedelta(minutes=1), price + 0.05
    entry = h.strategy._entry
    assert entry is not None and entry.direction == 1 and entry.sent == at(10, 0)


def test_vwap_cross():
    assert vwap_cross(649.9, 650.0, 650.3, 650.05, min_distance=0.1) == 1
    assert vwap_cross(649.9, 650.0, 650.1, 650.05, min_distance=0.1) == 0  # hugging VWAP
    assert vwap_cross(650.2, 650.0, 649.7, 649.95, min_distance=0.1) == -1


# --- shocks ---


def test_shock_needs_a_big_move_in_percent_and_in_atrs():
    assert shock_direction(bar(at(11, 0), 650, 652, minutes=5), 0.5, 0.25, 2.0) == 1
    assert shock_direction(bar(at(11, 0), 650, 650.8, minutes=5), 0.3, 0.25, 2.0) == 0  # 0.12%
    assert shock_direction(bar(at(11, 0), 650, 648, minutes=5), 1.5, 0.25, 2.0) == 0  # 1.3 ATR
    assert shock_direction(bar(at(11, 0), 650, 648, minutes=5), None, 0.25, 2.0) == -1


def test_news_since_uses_only_headlines_the_bot_had_seen():
    store = HeadlineStore([Headline(at(11, 2), at(11, 1), "t", "Stocks tumble on Fed news")])
    assert news_since(store, at(10, 45), at(11, 2)) == []  # seen, but not usable for a minute
    assert len(news_since(store, at(10, 45), at(11, 3, 1))) == 1
    assert news_since(store, at(11, 5), at(11, 10)) == []  # published before the window


def _shock_day(h, headlines=()):
    """Calm 5-minute candles, a sudden 2-dollar drop at 11:00, then a partial bounce."""
    h.engine.headlines = HeadlineStore(list(headlines))
    h.option_quotes(at(9, 30, 5))
    t = at(9, 30)
    while t < at(11, 0):
        h.engine.on_bar(bar(t, 650.0, 650.05 if t.minute % 2 else 649.95))
        t += timedelta(minutes=1)
    for i in range(5):  # 11:00-11:05: the shock, 650 -> 648
        h.engine.on_bar(bar(t, 650 - 0.4 * i, 650 - 0.4 * (i + 1)))
        t += timedelta(minutes=1)
    for i in range(5):  # 11:05-11:10: bounces a little, to 648.5
        h.engine.on_bar(bar(t, 648 + 0.1 * i, 648 + 0.1 * (i + 1)))
        t += timedelta(minutes=1)


def test_shock_without_news_is_faded():
    h = Harness(strategy=make_strategy("shock-fade"))
    _shock_day(h)
    entry = h.strategy._entry
    assert entry is not None and entry.direction == 1  # back up toward where it began
    assert entry.target == pytest.approx(650.0)


def test_shock_with_news_is_not_faded_but_followed_only_if_it_holds():
    news = [Headline(at(11, 3), at(11, 2), "t", "Stocks slide as yields jump")]
    fade = Harness(strategy=make_strategy("shock-fade"))
    _shock_day(fade, news)
    assert fade.strategy._entry is None
    follow = Harness(strategy=make_strategy("shock-follow"))
    _shock_day(follow, news)
    assert follow.strategy._entry is not None and follow.strategy._entry.direction == -1


# --- the iron butterfly ---


def test_iron_butterfly_sells_the_strike_nearest_spy_on_both_sides():
    fly = make_strategy("iron-butterfly")
    engine = TradingEngine(fly, SimBroker(), RiskGuard(RiskLimits()))
    chain(engine, at(10, 29), 650)
    calm_morning(engine, until=at(10, 30))
    [order] = engine.working_orders.values()
    assert isinstance(order, SpreadOrder) and len(order.legs) == 4
    sold = sorted(leg.symbol for leg in order.legs if leg.side is Side.SELL)
    assert [s[-8:] for s in sold] == ["00650000", "00650000"]  # the same strike, call and put
    bought = sorted(float(leg.symbol[-8:]) / 1000 for leg in order.legs if leg.side is Side.BUY)
    assert bought == [646.0, 654.0]
