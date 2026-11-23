from datetime import time, timedelta

import pytest
from conftest import CALL, TRADING_DAY, at
from test_spreads import call, calm_morning, chain, put
from test_strategy import PUT_650, Harness

from spy0dte.engine import TradingEngine
from spy0dte.features import MarketState, entry_features
from spy0dte.flows import LiveFlows, OptionFlows
from spy0dte.levels import trend_day_signal
from spy0dte.market import DailyBar, DailyHistory
from spy0dte.models import Bar, Quote, Side
from spy0dte.news import EconomicEvent
from spy0dte.options import expected_daily_move
from spy0dte.orb import breakout_failed
from spy0dte.reversion import rsi2_signal
from spy0dte.risk import RiskGuard, RiskLimits
from spy0dte.sim_broker import SimBroker
from spy0dte.spreads import realized_vol
from spy0dte.strategies import make_strategy


def snapshot_rows(ts, stats):
    """Rows like the recorder's option snapshots: {symbol: (volume, open interest)}."""
    return [
        {"ts": ts.isoformat(), "symbol": s, "volume": str(v), "open_interest": str(oi)}
        for s, (v, oi) in stats.items()
    ]


# --- option flows ---


def test_flows_are_used_a_minute_after_each_snapshot():
    flows = OptionFlows(
        snapshot_rows(at(10, 0), {call(650): (100, 500), put(650): (300, 800)})
        + snapshot_rows(
            at(10, 1), {call(650): (200, 500), put(650): (300, 800), call(652): (0, 5000)}
        )
    )
    assert flows.latest(at(10, 0, 59)) == {}
    assert flows.put_call_volume(at(10, 1)) == 3.0  # the 10:00 snapshot: 300 puts, 100 calls
    assert flows.put_call_volume(at(10, 2)) == 1.5
    assert flows.pin_strike(at(10, 1, 30), spot=650.2) == 650  # 1,300 contracts at 650
    assert flows.pin_strike(at(10, 2), spot=650.2) == 652  # 5,000 at 652, within $3
    assert flows.pin_strike(at(10, 2), spot=650.2, within=1.0) == 650


def test_live_flows_read_the_file_as_it_grows(tmp_path):
    path = tmp_path / "options" / f"{TRADING_DAY}.csv"
    path.parent.mkdir()
    header = "ts,symbol,iv,delta,gamma,theta,vega,theo,volume,open_interest\n"
    path.write_text(header + f"{at(10, 0).isoformat()},{call(650)},,,,,,,100.0,500.0\n")
    flows = LiveFlows(tmp_path, at(10, 0, 30))
    assert flows.latest(at(10, 1))[call(650)].volume == 100
    with open(path, "a") as f:  # the next snapshot, the second line still being written
        f.write(f"{at(10, 1).isoformat()},{call(650)},,,,,,,150.0,500.0\n{at(10, 1).isoformat()},")
    flows.refresh(at(10, 1, 30))
    assert flows.latest(at(10, 2))[call(650)].volume == 150


def test_flow_features():
    flows = OptionFlows(snapshot_rows(at(10, 0), {call(652): (100, 5000), put(650): (200, 10)}))
    candle = Bar("SPY", at(10, 10), at(10, 11), 650, 650.5, 649.9, 650.0, 1000)
    quote = Quote(CALL, at(10, 11), 1.00, 1.02)
    args = (candle, [candle], 650, 650.2, 650.1, 650.0, 55, 0.3, quote, at(10, 11), (), None)
    f = entry_features(1, 649.0, 651.0, *args, MarketState(flows=flows))
    assert f["put_call_volume"] == 2.0
    assert f["pin_distance"] == pytest.approx(2 / 650 * 100)  # the pin is above: with a call


# --- selling the variance risk premium ---


def test_realized_volatility():
    assert realized_vol([100, 101, 100, 101, 100]) == pytest.approx(
        (((0.00995 * 2) ** 2 * 4 / 3) ** 0.5 / 2) * 252**0.5 * 100, rel=0.05
    )
    assert realized_vol([100, 101]) is None


def _quiet_history(days=11):
    """Daily closes alternating 0.6% apart: about 9.5% annualized volatility."""
    return DailyHistory(
        [DailyBar(TRADING_DAY - timedelta(days=n), 650, 653, 648, 650 * (1.006 if n % 2 else 1), 1)
         for n in range(days, 0, -1)]
    )  # fmt: skip


def test_vrp_condor_sells_one_expected_move_out_when_options_are_rich():
    strategy = make_strategy("vrp-condor")
    engine = TradingEngine(strategy, SimBroker(), RiskGuard(RiskLimits()), daily=_quiet_history())
    engine.on_quote(Quote("VIX1D", at(9, 59), 16.0, 16.0))  # well above ~9.5% realized
    chain(engine, at(9, 59), 650, vol=0.3)
    calm_morning(engine, until=at(10, 0))
    [order] = engine.working_orders.values()
    sold = sorted(float(leg.symbol[-8:]) / 1000 for leg in order.legs if leg.side is Side.SELL)
    left = (at(16, 0) - at(10, 0)).total_seconds() / (390 * 60)
    move = expected_daily_move(650, 16.0) * left**0.5
    assert sold[0] <= 650 - move < sold[0] + 1 and sold[1] - 1 < 650 + move <= sold[1]


def test_vrp_condor_stays_out_when_options_are_cheap():
    strategy = make_strategy("vrp-condor")
    engine = TradingEngine(strategy, SimBroker(), RiskGuard(RiskLimits()), daily=_quiet_history())
    engine.on_quote(Quote("VIX1D", at(9, 59), 8.0, 8.0))  # below realized volatility
    chain(engine, at(9, 59), 650, vol=0.3)
    calm_morning(engine, until=at(10, 0))
    assert engine.working_orders == {}


# --- after scheduled news, and pinning ---


def test_post_news_condor_waits_ten_minutes_after_a_release():
    ism = EconomicEvent(at(10, 0), "ISM Manufacturing PMI", "medium")
    strategy = make_strategy("post-news-condor")
    engine = TradingEngine(strategy, SimBroker(), RiskGuard(RiskLimits(), news=[ism]))
    chain(engine, at(9, 59), 650, vol=0.25)
    calm_morning(engine, until=at(10, 5))
    assert engine.working_orders == {}  # too soon after the release
    chain(engine, at(10, 9), 650, vol=0.25)
    calm_morning(engine, until=at(10, 10))
    assert len(engine.working_orders) == 1


def test_pin_butterfly_centers_on_the_most_held_strike():
    flows = OptionFlows(snapshot_rows(at(13, 50), {call(652): (0, 9000), put(650): (0, 1000)}))
    strategy = make_strategy("pin-butterfly")
    engine = TradingEngine(strategy, SimBroker(), RiskGuard(RiskLimits()), flows=flows)
    chain(engine, at(13, 59), 650, vol=0.3)
    calm_morning(engine, until=at(14, 0))
    [order] = engine.working_orders.values()
    sold = {leg.symbol[-8:] for leg in order.legs if leg.side is Side.SELL}
    assert sold == {"00652000"}  # both sold options at 652, not the 650 nearest SPY


# --- trend days, failed breakouts, RSI(2) ---


def test_trend_day_rules():
    assert trend_day_signal(652.8, high=653, low=650, vwap=651.5, near_extreme=0.2) == 1
    assert trend_day_signal(652.0, high=653, low=650, vwap=651.5, near_extreme=0.2) == 0
    assert trend_day_signal(650.3, high=653, low=650, vwap=651.5, near_extreme=0.2) == -1
    bars = []
    for n in range(1, 15):
        day = TRADING_DAY - timedelta(days=n)
        bars += [
            Bar("SPY", at(9, 30, day=day), at(10, 0, day=day), 650, 651, 649.5, 650.5, 1),
            Bar("SPY", at(10, 0, day=day), at(10, 30, day=day), 650.5, 651.5, 650, 651, 1),
        ]
    assert DailyHistory([], bars).first_hour_range(TRADING_DAY) == pytest.approx(2.0)


def test_orb_failure_fades_a_breakout_that_comes_back_inside():
    assert breakout_failed(650.8, 650.3, level=650.5, direction=1)
    assert not breakout_failed(650.8, 650.6, level=650.5, direction=1)
    h = Harness(strategy=make_strategy("orb-failure"))
    h.option_quotes(at(9, 30, 5))
    h.spy(at(9, 30, 5), 650.0)
    t = at(9, 30)
    closes = [650.0 + (0.4 if i % 2 else -0.4) for i in range(15)]  # range ~649.5-650.5
    closes += [650.7, 650.9, 650.3]  # 9:45 breaks out, 9:47 falls back inside
    for c in closes:
        h.engine.on_bar(Bar("SPY", t, t + timedelta(minutes=1), c, c + 0.05, c - 0.05, c, 1000))
        t += timedelta(minutes=1)
    entry = h.strategy._entry
    assert entry is not None and entry.direction == -1 and entry.symbol == PUT_650
    assert entry.stop > 650.95 and entry.target == pytest.approx(650.0, abs=0.05)


def test_rsi2_rule():
    assert rsi2_signal(5, 651, 650, 650.8, 650.5, 10, 90) == 1
    assert rsi2_signal(5, 649, 650, 650.8, 650.5, 10, 90) == 0  # below VWAP
    assert rsi2_signal(95, 649, 650, 650.2, 650.5, 10, 90) == -1
    assert make_strategy("rsi2-pullback").s.rsi_period == 2
    assert time(10, 0) == make_strategy("rsi2-pullback").s.first_entry
