from conftest import at

from spy0dte.models import Bar
from spy0dte.oscillators import (
    cci_breakout,
    cci_snapback,
    kd_pullback,
    mfi_turn,
    signal_line_cross,
    williams_turn,
    zero_cross,
)
from spy0dte.patterns import harami_at_extreme, soldiers_or_crows, star_at_extreme
from spy0dte.pivots import aimed, bounce, golden_pocket, next_level
from spy0dte.trend_following import (
    SupertrendFlip,
    channel_break,
    flipped,
    heikin_resume,
    kumo_breakout,
    slope_turn,
    tk_cross,
)
from spy0dte.volume_flow import SpikeSettings, back_into_value, obv_breakout, spike, vwap_reclaim


def c(o, h, low, close, minute=0, volume=1000.0):
    return Bar("SPY", at(10, minute), at(10, minute + 1), o, h, low, close, volume)


# --- oscillators ---


def test_stochastic_pullback_needs_the_trend_and_the_zone():
    assert kd_pullback((15, 18), (19, 17), trend=1, low=20, high=80) == 1
    assert kd_pullback((15, 18), (19, 17), trend=-1, low=20, high=80) == 0  # against the trend
    assert kd_pullback((45, 48), (49, 47), trend=1, low=20, high=80) == 0  # not oversold
    assert kd_pullback((85, 82), (81, 83), trend=-1, low=20, high=80) == -1


def test_cci_rules():
    assert cci_breakout(90, 110, close=651, vwap=650, ema_trend=1) == 1
    assert cci_breakout(90, 110, close=649, vwap=650, ema_trend=1) == 0
    assert cci_breakout(-90, -120, close=649, vwap=650, ema_trend=-1) == -1
    assert cci_snapback(-120, -90, recent=[-150, -230, -120]) == 1
    assert cci_snapback(-120, -90, recent=[-150, -180, -120]) == 0  # never stretched far
    assert cci_snapback(120, 90, recent=[250, 120]) == -1


def test_williams_mfi_zero_and_signal_line_crosses():
    assert williams_turn(-85, -75, trend=1) == 1 and williams_turn(-85, -75, trend=0) == 0
    assert williams_turn(-15, -25, trend=-1) == -1
    assert mfi_turn(15, 25, close=647, vwap=650, std=2, low=20, high=80) == 1
    assert mfi_turn(15, 25, close=649, vwap=650, std=2, low=20, high=80) == 0  # not stretched
    assert zero_cross(-0.1, 0.1, close=651, vwap=650) == 1
    assert zero_cross(0.1, -0.1, close=651, vwap=650) == 0
    assert signal_line_cross((0.1, 0.2), (0.3, 0.25), close=651, vwap=650) == 1
    assert signal_line_cross((-0.1, 0.2), (0.3, -0.25), close=649, vwap=650) == 0


# --- trend following ---


def test_flips_channels_and_ichimoku():
    assert flipped(-1, 1, close=651, vwap=650) == 1 and flipped(1, 1, 651, 650) == 0
    assert flipped(1, -1, close=651, vwap=650) == 0  # a down flip above VWAP
    assert channel_break((652, 648, 650), close=652.5, vwap=650) == 1
    assert channel_break((652, 648, 650), close=647, vwap=650) == -1
    #            tenkan kijun cloud_a cloud_b lagging
    before = (650.0, 650.2, 648, 647, 649)
    assert tk_cross(before, (650.5, 650.3, 648, 647, 649), close=651) == 1
    assert tk_cross(before, (650.5, 650.3, 648, 652, 649), close=651) == 0  # inside the cloud
    assert kumo_breakout(before, (651, 650, 649, 648, 0), prev_close=647.5, close=649.5) == 1


def test_slope_turn_and_heikin_ashi_resumption():
    assert slope_turn([650.2, 650.0, 650.1], close=650.5, vwap=650) == 1
    assert slope_turn([650.0, 650.2, 650.1], close=649.5, vwap=650) == -1
    red = [c(651, 651.1, 650.4, 650.5), c(650.5, 650.6, 650.0, 650.1)]
    strong_green = c(650.1, 651.0, 650.1, 650.9)
    assert heikin_resume(red, strong_green, trend=1) == 1
    assert heikin_resume(red, strong_green, trend=-1) == 0
    wicky_green = c(650.1, 651.0, 649.5, 650.9)
    assert heikin_resume(red, wicky_green, trend=1) == 0


def test_supertrend_trails_its_stop_on_the_line():
    strategy = SupertrendFlip()

    class Pos:
        direction = 1

    strategy.indicator.value = (648.0, 1)
    assert strategy.manage(Pos(), c(650, 650, 650, 650), None) == 648.0
    strategy.indicator.value = (652.0, -1)
    assert strategy.manage(Pos(), c(650, 650, 650, 650), None) is None


# --- volume ---


def test_volume_rules():
    assert obv_breakout(652, 651, 648, obv=5000, obv_high=4000, obv_low=0, vwap=650) == 1
    assert obv_breakout(652, 651, 648, obv=3000, obv_high=4000, obv_low=0, vwap=650) == 0
    assert vwap_reclaim(35, 0, close=650.5, vwap=650, heavy=True, min_away=30) == 1
    assert vwap_reclaim(35, 0, close=650.5, vwap=650, heavy=False, min_away=30) == 0
    assert vwap_reclaim(10, 0, close=650.5, vwap=650, heavy=True, min_away=30) == 0
    assert back_into_value(prev_close=652.5, close=651.5, low=649, high=652) == -1
    assert back_into_value(prev_close=648.5, close=649.5, low=649, high=652) == 1
    s = SpikeSettings()
    assert spike(c(650, 651.05, 649.95, 651, volume=4000), 1000, vwap=650, s=s) == 1
    assert spike(c(650, 651.05, 649.95, 651, volume=2000), 1000, vwap=650, s=s) == 0


# --- levels ---


def test_level_bounces_targets_and_the_golden_pocket():
    prev, held = c(651, 651.2, 650.5, 650.6), c(650.6, 651.5, 649.95, 651.4, minute=1)
    assert bounce(prev, held, level=650, touch=0.05) == 1
    assert bounce(prev, c(650.6, 650.7, 649.5, 649.6, minute=1), level=650, touch=0.05) == 0
    assert next_level([645, 650, 655, 660], price=651, direction=1) == 655
    assert next_level([645, 650, 655, 660], price=651, direction=-1) == 650
    assert next_level([645, 650], price=651, direction=1) is None
    assert aimed(1, entry=651, stop=650, target=653, min_r=1) is not None
    assert aimed(1, entry=651, stop=650, target=651.5, min_r=1) is None  # too near
    assert aimed(1, entry=651, stop=652, target=655, min_r=1) is None  # stop on the wrong side
    # A move from 640 up to 650: the pocket is 643.82 to 645.
    dip = c(645.5, 645.9, 644.6, 645.8, minute=1)
    assert golden_pocket(640, 650, dip, c(646, 646.1, 645.4, 645.5)) == 1
    assert golden_pocket(640, 650, c(648, 649, 647.5, 648.8, minute=1), c(648, 648, 647, 647)) == 0


# --- patterns ---


def test_patterns_only_count_where_they_matter():
    lead_in = [c(660 - i, 660.5 - i, 659 - i, 659.5 - i, minute=i) for i in range(17)]
    down, pause, up = (
        c(643, 643.2, 638, 638.2),
        c(638.2, 638.5, 637.5, 638.1),
        c(638, 642, 638, 641.5),
    )
    assert star_at_extreme([*lead_in, down, pause, up], lookback=20) == 1
    high_up = [c(630 + i, 630.5 + i, 629.5 + i, 630 + i, minute=i) for i in range(17)]
    assert star_at_extreme([*high_up, down, pause, up], lookback=20) == 0  # not at a low
    soldiers = [c(650, 651.1, 649.9, 651), c(650.5, 652.1, 650.4, 652), c(651.5, 653.1, 651.4, 653)]
    assert soldiers_or_crows(soldiers, vwap=650, ema_fast=651, ema_slow=650) == 1
    assert soldiers_or_crows(soldiers, vwap=654, ema_fast=651, ema_slow=650) == 0
    big_down, small_up = c(655, 655, 650, 650), c(651, 652, 650.5, 652)
    assert harami_at_extreme(big_down, small_up, rsi_then=25, low=30, high=70) == 1
    assert harami_at_extreme(big_down, small_up, rsi_then=45, low=30, high=70) == 0
