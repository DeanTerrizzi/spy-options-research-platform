"""VIX during the day: the engine's trail of it, and what uses it."""

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest
from conftest import TRADING_DAY, at
from test_strategy import FAST

from spy0dte.engine import LevelTrail, TradingEngine
from spy0dte.models import Bar, Quote
from spy0dte.risk import RiskGuard, RiskLimits
from spy0dte.sim_broker import SimBroker
from spy0dte.strategy import Setup, VwapPullback


def test_the_engine_keeps_vix_and_spy_through_the_day():
    engine = TradingEngine(VwapPullback(FAST), SimBroker(), RiskGuard(RiskLimits()))
    for minute, level in ((0, 16.0), (10, 16.2), (15, 16.4), (20, 16.8)):
        engine.on_quote(Quote("VIX", at(10, minute), level, level))
    assert engine.change("VIX", 15) == pytest.approx(16.8 / 16.0 - 1)  # at 10:05: the 10:00 level
    assert engine.change("VIX", 60) is None  # nothing known that far back
    assert engine.change("QQQ", 15) is None  # not kept


def test_the_trail_keeps_one_point_per_10_seconds_and_resets_each_day():
    trail = LevelTrail()
    trail.add(at(10, 0), 16.0)
    trail.add(at(10, 0, 3), 16.1)  # within 10 seconds: replaces the latest
    trail.add(at(10, 0, 12), 16.2)
    assert trail.levels == [16.1, 16.2]
    next_day = TRADING_DAY + timedelta(days=1)
    trail.add(at(10, 0, day=next_day), 20.0)
    assert trail.levels == [20.0] and trail.change(at(10, 5, day=next_day), 1) == 0.0
    assert trail.change(at(10, 5), 1) is None  # a different day than the trail's


def test_the_vix_filter_skips_trades_against_it():
    s = VwapPullback(replace(FAST, vix_filter=0.02))
    candle = Bar("SPY", at(10, 0), at(10, 1), 650, 650.5, 649.5, 650.2, 1000)
    call, put = Setup(1, 649.0, 652.0), Setup(-1, 651.0, 648.0)
    s.ctx = SimpleNamespace(change=lambda symbol, minutes: 0.03)  # VIX up 3%
    assert "VIX rising" in s._filtered_out(call, candle) and s._filtered_out(put, candle) is None
    s.ctx = SimpleNamespace(change=lambda symbol, minutes: -0.03)
    assert s._filtered_out(call, candle) is None and "VIX falling" in s._filtered_out(put, candle)
    s.ctx = SimpleNamespace(change=lambda symbol, minutes: None)  # not known
    assert s._filtered_out(call, candle) is None


def test_vix_divergence_fades_a_high_that_vix_doesnt_believe():
    from spy0dte.cross_market import VixDivergence
    from spy0dte.strategy import Snapshot

    s = VixDivergence()
    for i in range(30):
        s.recent.append(Bar("SPY", at(10, i), at(10, i + 1), 650, 651.0, 649.5, 650.5, 1000))
    prev = Bar("SPY", at(10, 30), at(10, 31), 650.8, 651.2, 650.7, 651.0, 1000)  # a new high
    cur = Bar("SPY", at(10, 31), at(10, 32), 651.0, 651.1, 650.4, 650.5, 1000)  # closes under it
    s.recent.extend([prev, cur])
    snap = Snapshot(cur, 650.6, 650.4, 650.0, 55.0, 0.4)
    s.ctx = SimpleNamespace(change=lambda symbol, minutes: 0.03)  # VIX up 3% as SPY rose
    assert s.signal(prev, cur, snap) == -1
    s.ctx = SimpleNamespace(change=lambda symbol, minutes: -0.01)  # VIX falling: no warning
    assert s.signal(prev, cur, snap) == 0


def test_vix_votes_and_facts():
    from spy0dte.confluence import vote_vix
    from spy0dte.features import MarketState, _vix_features

    assert (vote_vix(-0.01), vote_vix(0.01), vote_vix(0.001), vote_vix(None)) == (1, -1, 0, None)
    both_up = _vix_features(1, MarketState(vix_15m=0.02, spy_15m=0.002))
    assert both_up == {"vix_move": pytest.approx(-2.0), "vix_divergence": 1.0}
    usual = _vix_features(-1, MarketState(vix_15m=0.02, spy_15m=-0.002))
    assert usual == {"vix_move": pytest.approx(2.0), "vix_divergence": 0.0}


def test_the_vix_study(tmp_path):
    from spy0dte.app.server import _vix_levels

    quotes = tmp_path / "quotes" / f"{TRADING_DAY}.csv"
    quotes.parent.mkdir()
    quotes.write_text("ts,symbol,bid,ask\n"
                      f"{at(9, 30, 20).isoformat()},VIX,16.0,16.0\n"
                      f"{at(9, 31, 30).isoformat()},VIX,16.3,16.3\n")  # fmt: skip
    candles = [Bar("SPY", at(9, 30 + i), at(9, 31 + i), 650, 650, 650, 650, 1) for i in range(3)]
    assert _vix_levels(tmp_path, candles) == [16.0, 16.3, 16.3]
