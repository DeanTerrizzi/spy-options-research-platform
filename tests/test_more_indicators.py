import pytest
from conftest import at

from spy0dte import indicators as ind
from spy0dte.models import Bar


def c(o, h, low, close, minute=0, volume=1000.0):
    return Bar("SPY", at(10, minute), at(10, minute + 1), o, h, low, close, volume)


def rising(n, start=100.0, step=1.0, volume=1000.0):
    """Candles climbing `step` a minute, each closing at its high."""
    return [
        c(start + i * step, start + (i + 1) * step, start + i * step - 0.5, start + (i + 1) * step,
          minute=i % 50, volume=volume)
        for i in range(n)
    ]  # fmt: skip


def falling(n, start=100.0, step=1.0):
    return [
        c(start - i * step, start - i * step + 0.5, start - (i + 1) * step, start - (i + 1) * step,
          minute=i % 50)
        for i in range(n)
    ]  # fmt: skip


def feed(indicator, values):
    out = None
    for v in values:
        out = indicator.update(v)
    return out


# --- moving averages ---


def test_sma_and_wma():
    assert feed(ind.SMA(3), [1, 2, 3]) == 2
    assert ind.SMA(3).update(1) is None
    assert feed(ind.WMA(3), [1, 2, 3]) == pytest.approx(14 / 6)


def test_hull_moving_average_has_no_lag_on_a_straight_line():
    assert feed(ind.HullMA(4), range(10)) == pytest.approx(9)


def test_kama_efficiency_is_one_on_a_straight_line_and_low_in_chop():
    kama = ind.KAMA(period=4)
    feed(kama, [1, 2, 3, 4, 5])
    assert kama.efficiency == 1
    choppy = ind.KAMA(period=4)
    feed(choppy, [1, 2, 1, 2, 1])
    assert choppy.efficiency == 0
    before = choppy.value
    choppy.update(2)
    assert abs(choppy.value - before) < 0.1  # barely moves in chop


# --- channels ---


def test_keltner_bands_are_atrs_around_the_ema():
    candles = [c(100, 101, 99, 100, minute=i) for i in range(5)]
    mid, upper, lower = feed(ind.Keltner(period=3, k=2, atr_period=3), candles)
    assert mid == 100 and upper == pytest.approx(104) and lower == pytest.approx(96)


def test_donchian_keeps_the_channel_before_the_latest_candle():
    d = ind.Donchian(period=3)
    feed(d, [c(100, 101, 99, 100), c(100, 102, 99, 101), c(101, 101, 98, 100)])
    assert d.value == (102, 98, 100)
    d.update(c(100, 105, 100, 104))
    assert d.prior == (102, 98, 100) and d.value[0] == 105


def test_linear_regression_fits_a_line():
    level, slope, spread = feed(ind.LinearRegression(5), [2 * x + 1 for x in range(5)])
    assert level == pytest.approx(9) and slope == pytest.approx(2) and spread == pytest.approx(0)


# --- oscillators ---


def test_stochastic_is_100_when_closing_at_the_highs():
    k, d = feed(ind.Stochastic(period=3, smooth=2, signal=2), rising(8))
    assert k == pytest.approx(100) and d == pytest.approx(100)


def test_stochastic_rsi_stays_between_0_and_100():
    s = ind.StochRSI(rsi_period=3, period=3, smooth=2, signal=2)
    values = [feed(s, [100 + (i % 5) - (i % 3) for i in range(n)]) for n in range(1, 30)]
    ready = [v for v in values if v]
    assert ready and all(0 <= k <= 100 and 0 <= d <= 100 for k, d in ready)


def test_cci_of_a_textbook_series():
    candles = [c(x, x, x, x, minute=i) for i, x in enumerate([1, 2, 3])]
    assert feed(ind.CCI(3), candles) == pytest.approx(100)  # (3 - 2) / (0.015 * 2/3)


def test_williams_r_runs_from_minus_100_to_0():
    w = ind.WilliamsR(3)
    feed(w, [c(100, 102, 98, 100), c(100, 101, 99, 100)])
    assert w.update(c(100, 100, 98, 98)) == pytest.approx(-100)
    w2 = ind.WilliamsR(3)
    assert feed(w2, rising(3)) == pytest.approx(0)


def test_mfi_is_100_when_money_only_flows_in():
    assert feed(ind.MFI(3), rising(5)) == 100


def test_ultimate_oscillator_is_100_when_closing_at_the_highs():
    assert feed(ind.UltimateOscillator(1, 2, 3), rising(6)) == pytest.approx(100)


def test_awesome_oscillator_rate_of_change_and_trix_are_positive_in_a_rise():
    assert feed(ind.AwesomeOscillator(2, 4), rising(6)) > 0
    assert feed(ind.ROC(2), [100, 105, 110]) == pytest.approx(10)
    trix, signal = feed(ind.TRIX(period=3, signal=2), [100 * 1.01**i for i in range(15)])
    assert trix > 0 and signal > 0


# --- trend ---


def test_parabolic_sar_trails_an_uptrend_and_flips_on_a_break():
    sar = ind.ParabolicSAR()
    candles = rising(10)
    value = feed(sar, candles)
    assert value[1] == 1 and value[0] < candles[-1].low
    top = max(x.high for x in candles)
    flipped = sar.update(c(110, 110, 95, 96, minute=11))
    assert flipped == (top, -1)  # the SAR jumps to the uptrend's high


def test_supertrend_follows_the_trend_and_flips():
    st = ind.Supertrend(period=3, multiplier=1)
    candles = rising(10)
    line, direction = feed(st, candles)
    assert direction == 1 and line < candles[-1].close
    line, direction = feed(st, falling(6, start=candles[-1].close, step=3))
    assert direction == -1 and line > 90


def test_ichimoku_is_ready_after_the_cloud_is_drawn_and_uses_only_past_candles():
    ichimoku = ind.Ichimoku(tenkan=2, kijun=3, senkou=4, shift=2)
    candles = rising(8)
    values = [ichimoku.update(x) for x in candles]
    assert values[4] is None and values[5] is not None  # 4 candles to draw, then 2 ahead
    tenkan, kijun, cloud_a, cloud_b, lagging = values[-1]
    assert tenkan > kijun > cloud_a > cloud_b  # a steady rise: lines above the cloud
    assert lagging == candles[-3].close


def test_aroon_and_vortex_in_an_uptrend():
    up, down = feed(ind.Aroon(5), rising(8))
    assert up == 100 and down == 0
    plus, minus = feed(ind.Vortex(3), rising(6))
    assert plus > minus


def test_heikin_ashi_averages_candles():
    ha = ind.HeikinAshi()
    first = ha.update(c(100, 104, 98, 102))
    assert first.open == 101 and first.close == 101
    second = ha.update(c(102, 103, 101, 102, minute=1))
    assert second.open == 101 and second.close == 102


# --- volume ---


def test_obv_chaikin_force_and_elder_ray():
    obv = ind.OBV()
    for x in (c(1, 1, 1, 100, volume=10), c(1, 1, 1, 101, volume=20), c(1, 1, 1, 100, volume=5)):
        obv.update(x)
    assert obv.value == 15
    assert feed(ind.ChaikinMoneyFlow(3), rising(3)) == pytest.approx(1)
    assert feed(ind.ForceIndex(2), rising(4)) > 0
    ema, bull, bear = feed(ind.ElderRay(3), rising(5))
    assert bull > 0 and bear > -3


def test_volume_profile_point_of_control_and_value_area():
    vp = ind.VolumeProfile(step=1.0, share=0.7)
    vp.update(c(100, 100, 100, 100, volume=60))
    vp.update(c(101, 101, 101, 101, volume=20, minute=1))
    vp.update(c(99, 99, 99, 99, volume=15, minute=2))
    vp.update(c(105, 105, 105, 105, volume=5, minute=3))
    assert vp.poc == 100
    assert vp.value_area == (100, 101)  # 60 + 20 = 80% >= 70%


# --- price levels ---


def test_pivots_camarilla_and_fibonacci():
    p = ind.floor_pivots(110, 100, 105)
    assert p == {"P": 105, "R1": 110, "S1": 100, "R2": 115, "S2": 95, "R3": 120, "S3": 90}
    cam = ind.camarilla(110, 100, 105)
    assert cam["H4"] == pytest.approx(110.5) and cam["L3"] == pytest.approx(102.25)
    fib = ind.fibonacci_levels(100, 110)
    assert fib[0.5] == 105 and fib[0.618] == pytest.approx(103.82)


# --- candle patterns ---


def test_star_patterns():
    down, pause = c(105, 105.2, 100, 100.2), c(100.2, 100.5, 99.5, 100.1)
    up = c(100, 104, 100, 103.5)
    assert ind.morning_star(down, pause, up)
    assert not ind.evening_star(down, pause, up)
    rise, top = c(100, 105, 99.8, 104.8), c(104.8, 105.5, 104.5, 104.9)
    drop = c(105, 105, 101, 101.5)
    assert ind.evening_star(rise, top, drop)


def test_soldiers_crows_harami_piercing_dark_cloud_and_doji():
    assert ind.three_white_soldiers(c(100, 101.1, 99.9, 101), c(100.5, 102.1, 100.4, 102),
                                    c(101.5, 103.1, 101.4, 103))  # fmt: skip
    assert ind.three_black_crows(c(103, 103.1, 101.9, 102), c(102.5, 102.6, 100.9, 101),
                                 c(101.5, 101.6, 99.9, 100))  # fmt: skip
    assert ind.bullish_harami(c(105, 105, 100, 100), c(101, 102, 100.5, 102))
    assert ind.bearish_harami(c(100, 105, 100, 105), c(104, 104.5, 103, 103))
    assert ind.piercing_line(c(105, 105, 100, 100), c(100, 104, 99.5, 103.5))
    assert ind.dark_cloud_cover(c(100, 105, 100, 105), c(105, 105.5, 101, 101.5))
    assert ind.doji(c(100, 101, 99, 100.05)) and not ind.doji(c(100, 101, 99, 101))
