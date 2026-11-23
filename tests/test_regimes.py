"""The bigger picture and the market's mood: Choppiness, Fisher, the 30-minute trend, fair
value gaps, market structure, and the shared filters built on them."""

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

from conftest import TRADING_DAY, at
from test_strategy import FAST, Harness

from spy0dte import indicators as ind
from spy0dte.market import DailyHistory
from spy0dte.models import Bar


def bar(minute, o, h, low, c, hour=10, size=1, day=TRADING_DAY):
    start = at(hour, 0, day=day) + timedelta(minutes=minute * size)
    return Bar("SPY", start, start + timedelta(minutes=size), o, h, low, c, 1000)


def test_choppiness_is_high_sideways_and_low_trending():
    sideways, trending = ind.Choppiness(14), ind.Choppiness(14)
    for i in range(14):
        up = i % 2 == 0
        sideways.update(bar(i, 650, 651, 649, 650.8 if up else 649.2))
        trending.update(bar(i, 650 + i, 651 + i, 650 + i - 0.1, 651 + i))
    assert sideways.value > 61.8 and trending.value < 38.2


def test_fisher_turns_with_price():
    f = ind.FisherTransform(9)
    values = []
    for i in range(20):
        price = 650 + (i if i < 12 else 24 - i)  # up for 12 candles, then down
        values.append(f.update(bar(i, price, price + 0.2, price - 0.2, price)))
    assert values[7] is None and values[11][0] > 1  # stretched up at the top
    fisher, trigger = values[-1]
    assert fisher < trigger  # turned down


def test_the_30_minute_trend_is_ready_from_the_open():
    t = ind.TrendTracker(30)
    assert t.trend(650) == 0  # nothing yet
    t.seed([600 + i for i in range(40)])  # earlier days: rising
    assert t.trend(645) == 1 and t.trend(600) == 0  # up, unless price is under the slow EMA
    t.seed([700 - i for i in range(40)])
    assert t.trend(650) == -1
    # Today's candles count once each 30 minutes is over.
    before = t.emas
    for i in range(29):
        t.update(bar(i, 700, 701, 699, 700, hour=9, day=TRADING_DAY))
    assert t.emas == before
    t.update(bar(29, 700, 701, 699, 700, hour=9, day=TRADING_DAY))
    assert t.emas != before


def test_half_hour_closes_come_only_from_earlier_days():
    def half(day, i, close):
        start = at(9, 30, day=day) + timedelta(minutes=30 * i)
        return Bar("SPY", start, start + timedelta(minutes=30), close, close, close, close, 1)

    earlier = TRADING_DAY - timedelta(days=3)  # the Friday before
    history = DailyHistory(half_hours=[half(earlier, i, 600 + i) for i in range(13)]
                           + [half(TRADING_DAY, i, 700) for i in range(13)])  # fmt: skip
    assert history.half_hour_closes(TRADING_DAY, 5) == [608, 609, 610, 611, 612]
    assert 700 not in history.half_hour_closes(TRADING_DAY + timedelta(days=1), 40)[:13]


def test_fair_value_gaps_open_and_fill():
    gaps = ind.FairValueGaps()
    gaps.update(bar(0, 650.0, 650.2, 649.8, 650.1))
    gaps.update(bar(1, 650.1, 651.5, 650.0, 651.4))  # a fast move up
    gaps.update(bar(2, 651.4, 651.8, 650.6, 651.6))  # its low stays above the first's high
    assert [(d, lo, hi) for d, lo, hi, _ in gaps.gaps] == [(1, 650.2, 650.6)]
    gaps.update(bar(3, 651.6, 651.7, 650.4, 650.5))  # dips into it but closes inside
    assert gaps.gaps
    gaps.update(bar(4, 650.5, 650.5, 649.9, 650.0))  # closes below it: filled
    assert [g[0] for g in gaps.gaps] == [-1]  # and the fast drop left a bearish gap of its own


def test_swings_are_confirmed_only_after_they_happen():
    s = ind.SwingStructure(n=2)
    highs = [650, 651, 653, 652, 651]
    for i, h in enumerate(highs[:4]):
        s.update(bar(i, h - 0.5, h, h - 1, h - 0.2))
    assert s.last_high is None  # 653 isn't confirmed until two lower candles follow
    s.update(bar(4, 650.5, 651, 650, 650.8))
    assert s.last_high == 653


def _call(settings, daily=None):
    h = Harness(settings)
    if daily is not None:
        h.engine.daily = daily
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30))
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0)  # a call setup
    return h.strategy._entry


def _history(step):
    """Earlier days' 30-minute closes moving `step` each, ending near 650."""
    bars = []
    for d in range(1, 4):
        day = TRADING_DAY - timedelta(days=d + 2)  # the Thursday, Wednesday, Tuesday before
        for i in range(13):
            start = at(9, 30, day=day) + timedelta(minutes=30 * i)
            close = 650 - step * (d * 13 - i)
            bars.append(
                Bar("SPY", start, start + timedelta(minutes=30), close, close, close, close, 1)
            )
    return DailyHistory(half_hours=bars)


def test_the_30_minute_trend_filter():
    assert _call(FAST)  # off by default
    assert _call(replace(FAST, htf_filter=True), _history(0.1)) is not None  # an uptrend: a call
    assert _call(replace(FAST, htf_filter=True), _history(-0.1)) is None  # against it
    assert _call(replace(FAST, htf_filter=True)) is None  # no history: unclear, skipped


def test_the_chop_filter_and_the_green_day_lock():
    from spy0dte.strategy import Setup, VwapPullback

    s = VwapPullback(replace(FAST, max_chop=60, lock_profit_at=50))
    call, candle = Setup(1, 649.0, 652.0), bar(0, 650, 650.5, 649.5, 650.2)
    s.chop.value = 70.0
    assert "choppy" in s._filtered_out(call, candle)
    s.chop.value = 40.0
    s.ctx = SimpleNamespace(day_pnl=60.0)
    s._day_best = 80.0
    assert s._filtered_out(call, candle) is None  # still above half of the best
    s.ctx = SimpleNamespace(day_pnl=40.0)
    assert "green day" in s._filtered_out(call, candle)
    s._day_best = 45.0  # never reached the $50 that turns it on
    assert s._filtered_out(call, candle) is None


# --- the price-action strategies ---


def _trending(strategy, up=True):
    strategy.htf.seed([(640 + i / 4) if up else (660 - i / 4) for i in range(40)])
    return strategy


def snap(candle, atr=0.5, vwap=649.0, slow=650.0):
    from spy0dte.strategy import Snapshot

    return Snapshot(candle, slow + 0.2, slow, vwap, 55.0, atr)


def test_fvg_retest_buys_a_dip_into_a_gap_that_holds():
    from spy0dte.price_action import FvgRetest

    s = _trending(FvgRetest())
    candles = [
        bar(0, 650.0, 650.2, 649.8, 650.1),
        bar(1, 650.1, 651.5, 650.0, 651.4),  # the fast move up
        bar(2, 651.4, 651.8, 650.6, 651.6),  # leaves a gap from 650.2 to 650.6
        bar(3, 651.6, 651.9, 651.2, 651.7),
    ]
    for c in candles:
        s.watch(c, snap(c))
    dip = bar(4, 651.7, 651.7, 650.5, 650.8)  # into the gap, closing back above it
    s.watch(dip, snap(dip))
    setup = s.find_setup(candles[-1], dip, snap(dip))
    assert setup is not None and setup.direction == 1 and setup.stop < 650.2
    down = _trending(FvgRetest(), up=False)  # a downtrend: no call from a bullish gap
    for c in [*candles, dip]:
        down.watch(c, snap(c))
    assert down.find_setup(candles[-1], dip, snap(dip)) is None


def test_structure_break_with_the_trend():
    from spy0dte.price_action import StructureBreak

    s = _trending(StructureBreak())
    s.swings.highs = [(at(10, 0), 650.5), (at(10, 10), 651.0)]  # higher highs...
    s.swings.lows = [(at(10, 5), 649.5), (at(10, 15), 650.0)]  # ...and higher lows
    prev, cur = bar(20, 650.8, 651.0, 650.6, 650.9), bar(21, 650.9, 651.3, 650.9, 651.2)
    assert s.signal(prev, cur, snap(cur)) == 1
    assert s.stop_for(1, cur, snap(cur)) < 650.0
    assert _trending(StructureBreak(), up=False).signal(prev, cur, snap(cur)) == 0


def test_htf_pullback_to_the_21_ema():
    from spy0dte.price_action import HtfPullback

    s = _trending(HtfPullback())
    prev = bar(0, 650.4, 650.5, 650.1, 650.2)
    cur = bar(
        1, 650.2, 650.6, 649.95, 650.55
    )  # dips to the 21 EMA (650) and closes above prev's high
    assert s.signal(prev, cur, snap(cur)) == 1
    assert _trending(HtfPullback(), up=False).signal(prev, cur, snap(cur)) == 0


def test_every_new_strategy_runs_a_whole_day(tmp_path):
    from spy0dte.backtest import FreshEachDay, run_many
    from spy0dte.strategies import STRATEGIES

    names = [
        "fvg-retest", "structure-break", "htf-pullback", "fisher-turn", "vwap-trend-htf",
        "orb-htf", "bollinger-reversion-chop", "combo-htf-vwap-ema",
        "combo-breadth-htf-vwap", "combo-structure-vwap-volume",
    ]  # fmt: skip
    events, price, t = [], 650.0, at(9, 30)
    for i in range(6 * 60 * 12):  # six hours of 5-second bars, swinging
        price += 0.02 if (i // 400) % 2 else -0.018
        events.append(
            Bar("SPY", t, t + timedelta(seconds=5), price, price + 0.03, price - 0.03, price, 100)
        )
        t += timedelta(seconds=5)
    results = run_many(events, [FreshEachDay(STRATEGIES[n]) for n in names])
    assert len(results) == len(names)  # none raised
