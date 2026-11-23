import random
from datetime import timedelta

import pytest
from conftest import TRADING_DAY, at

from spy0dte import indicators as ind
from spy0dte.backtest import FreshEachDay, run_many
from spy0dte.models import Bar, Quote
from spy0dte.momentum import (
    ema_cross,
    inside_bar_break,
    macd_cross,
    squeeze_fired,
    trend_direction,
    vwap_bounce,
)
from spy0dte.recorder import occ_symbol
from spy0dte.reversion import bollinger_snapback, vwap_fade
from spy0dte.strategies import STRATEGIES


def c(o, h, low, close, minute=0, volume=1000.0):
    return Bar("SPY", at(10, minute), at(10, minute + 1), o, h, low, close, volume)


# --- indicators ---


def test_bollinger_bands_surround_the_average():
    bands = ind.Bollinger(period=4, k=2)
    for price in (10, 12, 10, 12):
        value = bands.update(price)
    mid, upper, lower = value
    assert mid == 11
    assert upper == pytest.approx(13) and lower == pytest.approx(9)  # sd is 1


def test_macd_is_ready_after_slow_plus_signal_periods():
    macd = ind.MACD(fast=2, slow=3, signal=2)
    values = [macd.update(p) for p in (10, 11, 12, 13)]
    assert values[:3] == [None, None, None]
    line, signal, histogram = values[3]
    assert line > 0 and histogram == pytest.approx(line - signal)


def test_vwap_standard_deviation():
    vwap = ind.VWAP()
    vwap.update(c(10, 10, 10, 10, volume=1))
    vwap.update(c(12, 12, 12, 12, minute=1, volume=1))
    assert vwap.value == 11 and vwap.std == pytest.approx(1)


# --- entry rules ---


def test_trend_needs_separated_emas_and_the_right_side_of_vwap():
    assert trend_direction(651, 650, 652, 649, atr=1, min_trend_atr=0.3) == 1
    assert trend_direction(650.1, 650, 652, 649, atr=1, min_trend_atr=0.3) == 0  # too flat
    assert trend_direction(651, 650, 648, 649, atr=1, min_trend_atr=0.3) == 0  # below VWAP
    assert trend_direction(649, 650, 648, 649.5, atr=1, min_trend_atr=0.3) == -1


def test_vwap_bounce():
    prev = c(650.5, 650.6, 650.2, 650.3)  # dipping toward VWAP at 650.0
    bounce = c(650.2, 650.8, 649.98, 650.7, minute=1)  # tagged VWAP, closed above prev high
    assert vwap_bounce(prev, bounce, vwap=650.0, trend=1, atr=0.2) == 1
    assert vwap_bounce(prev, bounce, vwap=650.0, trend=0, atr=0.2) == 0
    stays_high = c(650.4, 650.8, 650.35, 650.7, minute=1)  # never came near VWAP
    assert vwap_bounce(prev, stays_high, vwap=650.0, trend=1, atr=0.2) == 0


def test_ema_cross():
    up = c(650, 650.5, 649.9, 650.4)
    assert ema_cross(649.9, 650.0, 650.1, 650.0, up, vwap=650.2) == 1
    assert ema_cross(649.9, 650.0, 650.1, 650.0, up, vwap=650.6) == 0  # below VWAP
    assert ema_cross(650.1, 650.0, 650.2, 650.0, up, vwap=650.2) == 0  # crossed earlier
    down = c(650.4, 650.5, 649.9, 650.0)
    assert ema_cross(650.1, 650.0, 649.9, 650.0, down, vwap=650.2) == -1


def test_macd_cross():
    candle = c(650, 650.5, 649.9, 650.4)
    assert macd_cross(-0.01, 0.02, macd=0.1, cur=candle, vwap=650.0) == 1
    assert macd_cross(-0.01, 0.02, macd=-0.1, cur=candle, vwap=650.0) == 0  # below zero
    assert macd_cross(0.01, 0.02, macd=0.1, cur=candle, vwap=650.0) == 0  # no cross


def test_squeeze_fires_only_after_a_long_enough_squeeze():
    assert squeeze_fired(6, False, close=651, middle=650, vwap=649, min_candles=5) == 1
    assert squeeze_fired(6, False, close=649, middle=650, vwap=651, min_candles=5) == -1
    assert squeeze_fired(3, False, close=651, middle=650, vwap=649, min_candles=5) == 0
    assert squeeze_fired(6, True, close=651, middle=650, vwap=649, min_candles=5) == 0


def test_inside_bar_break():
    mother = c(650, 651, 649, 650.5)
    inside = c(650.5, 650.8, 649.5, 650.2, minute=1)
    assert inside_bar_break(mother, inside, c(650.2, 651.3, 650.1, 651.2, 2), trend=1) == 1
    assert inside_bar_break(mother, inside, c(650.2, 651.3, 650.1, 650.9, 2), trend=1) == 0
    assert inside_bar_break(mother, inside, c(650.2, 650.3, 648.5, 648.8, 2), trend=-1) == -1
    not_inside = c(650.5, 651.2, 649.5, 650.2, minute=1)
    assert inside_bar_break(mother, not_inside, c(650.2, 651.5, 650.1, 651.4, 2), trend=1) == 0


def test_vwap_fade():
    # VWAP 650, std 0.5: the outer bands are 649 and 651.
    spike = c(650.6, 651.2, 650.5, 651.1)
    turn = c(651.1, 651.15, 650.6, 650.7, minute=1)
    assert vwap_fade(spike, turn, 650, 0.5, 40, 75, 2.0, 30, 70) == -1
    assert vwap_fade(spike, turn, 650, 0.5, 40, 60, 2.0, 30, 70) == 0  # RSI not stretched
    drop = c(649.4, 649.5, 648.8, 648.9)
    recover = c(648.9, 649.4, 648.85, 649.3, minute=1)
    assert vwap_fade(drop, recover, 650, 0.5, 25, 60, 2.0, 30, 70) == 1


def test_bollinger_snapback():
    bands = (650.0, 651.0, 649.0)
    below = c(649.2, 649.3, 648.7, 648.8)
    back = c(648.8, 649.4, 648.75, 649.3, minute=1)
    assert bollinger_snapback(below, back, bands, bands, 25, 50, 30, 70) == 1
    assert bollinger_snapback(below, back, bands, bands, 35, 50, 30, 70) == 0  # RSI too high
    above = c(650.8, 651.3, 650.7, 651.2)
    back_down = c(651.2, 651.25, 650.6, 650.7, minute=1)
    assert bollinger_snapback(above, back_down, bands, bands, 40, 75, 30, 70) == -1


# --- every strategy through a whole (random) day ---


def random_day(seed: int, day=TRADING_DAY):
    """A trading day of trending and choppy SPY candles, with option quotes each minute."""
    rng = random.Random(seed)
    price, drift = 650.0, 0.0
    t = at(9, 30, day=day)
    events = []
    while t < at(15, 55, day=day):
        if t.minute % 20 == 0:
            drift = rng.choice([-0.06, 0.0, 0.06])
        opened = price
        price += drift + rng.gauss(0, 0.12)
        high, low = max(opened, price) + abs(rng.gauss(0, 0.05)), min(opened, price) - 0.05
        volume = rng.uniform(500, 2500)
        end = t + timedelta(minutes=1)
        events.append(Bar("SPY", t, end, opened, high, low, price, volume))
        quote_time = end + timedelta(seconds=1)
        events.append(Quote("SPY", quote_time, round(price - 0.01, 2), round(price + 0.01, 2)))
        for strike in range(round(price) - 3, round(price) + 4):
            for right, value in (("C", price - strike), ("P", strike - price)):
                mid = max(value, 0) + 0.5
                bid = round(mid - 0.01, 2)
                sym = occ_symbol(day, right, strike)
                events.append(Quote(sym, quote_time + timedelta(milliseconds=300), bid, bid + 0.02))
        t = end
    return events


def test_every_strategy_runs_a_full_day_and_ends_flat():
    events = random_day(seed=7) + random_day(seed=8, day=TRADING_DAY.replace(day=29))
    names = list(STRATEGIES)
    results = run_many(events, [FreshEachDay(STRATEGIES[n]) for n in names])
    for name, result in zip(names, results, strict=True):
        assert not result.open_positions, name
    assert sum(len(r.trades) for r in results) > 0  # the day gave at least some setups


def test_fresh_each_day_starts_with_empty_indicators():
    wrapped = FreshEachDay(STRATEGIES["vwap-trend"])
    first = wrapped.inner

    class Ctx:
        now = at(10, 0)

        def position(self, symbol):
            return 0

    bar = Bar("SPY", at(10, 0), at(10, 1), 650, 650, 650, 650, 1)
    wrapped.on_bar(bar, Ctx())
    assert wrapped.inner is first
    next_day = Bar(
        "SPY",
        at(10, 0, day=TRADING_DAY.replace(day=29)),
        at(10, 1, day=TRADING_DAY.replace(day=29)),
        650,
        650,
        650,
        650,
        1,
    )
    wrapped.on_bar(next_day, Ctx())
    assert wrapped.inner is not first
