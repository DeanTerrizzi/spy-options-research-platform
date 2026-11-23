import pytest
from conftest import at

from spy0dte.confluence import (
    Confluence,
    ConfluenceSettings,
    agreement,
    combo,
    vote_bollinger,
    vote_ema,
    vote_macd,
    vote_pattern,
    vote_rsi,
    vote_volume,
    vote_vwap,
)
from spy0dte.models import Bar
from spy0dte.strategies import COMBOS, STRATEGIES
from spy0dte.strategy import Snapshot


def c(o, h, low, close, minute=0, volume=1000.0):
    return Bar("SPY", at(10, minute), at(10, minute + 1), o, h, low, close, volume)


def test_votes():
    assert vote_vwap(650.5, 650.0, atr=0.2, min_distance_atr=0.1) == 1
    assert vote_vwap(650.01, 650.0, atr=0.2, min_distance_atr=0.1) == 0  # hugging VWAP
    assert vote_vwap(650.0, None, atr=0.2, min_distance_atr=0.1) is None  # not ready
    assert vote_ema(650.1, 650.0, atr=0.2, min_trend_atr=0.3) == 1
    assert vote_ema(649.9, 650.0, atr=0.2, min_trend_atr=0.3) == -1
    assert [vote_rsi(r) for r in (60, 40, 80, 20, None)] == [1, -1, 0, 0, None]
    assert [vote_macd(h) for h in (0.02, -0.02, None)] == [1, -1, None]
    assert vote_bollinger(651, 650) == 1 and vote_bollinger(649, 650) == -1
    assert vote_volume(c(650, 651, 650, 650.8, volume=2000), 1000, 1.2) == 1
    assert vote_volume(c(650, 651, 650, 650.8, volume=1100), 1000, 1.2) == 0  # not heavy
    assert vote_volume(c(650.8, 651, 650, 650, volume=2000), 1000, 1.2) == -1
    down, engulfing = c(650.3, 650.35, 650.05, 650.1), c(650.05, 650.5, 649.95, 650.45, 1)
    assert vote_pattern(down, engulfing) == 1
    assert vote_pattern(None, engulfing) is None


def test_agreement_needs_every_vote():
    assert agreement([1, 1, 1]) == 1
    assert agreement([-1, -1]) == -1
    assert agreement([1, 1, 0]) == 0
    assert agreement([1, -1]) == 0


def test_triggers_only_when_agreement_starts():
    strategy = Confluence(ConfluenceSettings(indicators=("vwap", "ema")), "test")
    candle = c(650, 650.6, 649.9, 650.5)

    def step(vwap, fast, slow):
        strategy.recent.append(candle)
        strategy.observe(candle, Snapshot(candle, fast, slow, vwap, 55, 0.2))
        return strategy._trigger

    up, split, down = (650.0, 650.4, 650.3), (650.6, 650.4, 650.3), (651.0, 650.2, 650.3)
    assert step(*up) == 0  # agree, but no candle before it to tell it's new
    assert step(*split) == 0  # price below VWAP while EMAs point up: no agreement
    assert step(*up) == 0  # agreement back after 1 candle: just flicker, ignore
    for _ in range(3):
        assert step(*split) == 0
    assert step(*up) == 1  # agreement starts after 3 quiet candles: trigger
    assert step(*up) == 0  # still agreeing: no new trigger
    assert step(*down) == -1  # flipped straight to agreeing down: trigger


def test_combos_come_in_twos_threes_and_fours():
    assert sorted({len(i) for i in COMBOS}) == [2, 3, 4]
    for indicators in COMBOS:
        assert combo(*indicators).name in STRATEGIES


def test_unknown_indicator_is_an_error():
    with pytest.raises(ValueError, match="unknown indicators"):
        Confluence(ConfluenceSettings(indicators=("vwap", "astrology")), "bad")
