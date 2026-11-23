import pytest
from conftest import CALL, TRADING_DAY, at

from spy0dte import indicators as ind
from spy0dte.models import Bar
from spy0dte.strategy import parse_option_symbol
from spy0dte.synthetic import black_scholes


def candle(o, h, low, c, volume=1000.0, minute=0):
    return Bar("SPY", at(10, minute), at(10, minute + 1), o, h, low, c, volume)


def test_candle_builder_combines_5_second_bars_into_1_minute_candles():
    builder = ind.CandleBuilder(minutes=1)
    completed = []
    for i in range(24):  # two minutes of 5-second bars
        start = at(10, i // 12, (i % 12) * 5)
        end = at(10, (i + 1) // 12, ((i + 1) % 12) * 5)
        price = 650 + i * 0.01
        completed.append(
            builder.add(Bar("SPY", start, end, price, price + 0.05, price - 0.05, price, 100))
        )

    candles = [c for c in completed if c]
    assert len(candles) == 2
    first = candles[0]
    assert (first.start, first.end) == (at(10, 0), at(10, 1))
    assert first.open == 650.0 and first.close == pytest.approx(650.11)
    assert first.high == pytest.approx(650.16) and first.low == pytest.approx(649.95)
    assert first.volume == 1200


def test_ema_waits_for_its_period_then_tracks_price():
    ema = ind.EMA(3)
    assert ema.update(10) is None
    assert ema.update(10) is None
    assert ema.update(10) == 10
    assert ema.update(14) == pytest.approx(12)  # alpha = 2 / (3 + 1)


def test_vwap_weights_by_volume_and_resets_each_day():
    vwap = ind.VWAP()
    vwap.update(candle(10, 10, 10, 10, volume=100))
    assert vwap.update(candle(20, 20, 20, 20, volume=300, minute=1)) == pytest.approx(17.5)
    next_day = Bar(
        "SPY",
        at(10, 0, day=TRADING_DAY.replace(day=29)),
        at(10, 1, day=TRADING_DAY.replace(day=29)),
        5,
        5,
        5,
        5,
        10,
    )
    assert vwap.update(next_day) == 5


def test_rsi_is_100_when_price_only_rises_and_near_50_when_it_alternates():
    up = ind.RSI(14)
    for i in range(20):
        up.update(100 + i)
    assert up.value == 100

    flat = ind.RSI(14)
    for i in range(40):
        flat.update(100 + (i % 2))
    assert flat.value == pytest.approx(50, abs=5)


def test_atr_averages_true_range_including_gaps():
    atr = ind.ATR(2)
    atr.update(candle(10, 11, 9, 10))  # range 2
    assert atr.update(candle(13, 14, 13, 13.5)) == pytest.approx((2 + 4) / 2)  # gap from 10


def test_candlestick_patterns():
    assert ind.bullish_engulfing(candle(10, 10.1, 9.4, 9.5), candle(9.4, 10.3, 9.3, 10.2))
    assert ind.bearish_engulfing(candle(9.5, 10.1, 9.4, 10), candle(10.1, 10.2, 9.3, 9.4))
    assert ind.hammer(candle(10, 10.05, 9, 10.04))
    assert ind.shooting_star(candle(10, 11, 9.97, 9.98))
    assert not ind.hammer(candle(10, 11, 9, 10.5))


def test_parse_option_symbol():
    assert parse_option_symbol(CALL) == (TRADING_DAY, "C", 650.0)
    assert parse_option_symbol("SPY") is None


def test_black_scholes_put_call_parity():
    call = black_scholes(650, 648, 0.001, 0.2, "C")
    put = black_scholes(650, 648, 0.001, 0.2, "P")
    assert call - put == pytest.approx(650 - 648)
