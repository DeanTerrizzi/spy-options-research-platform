"""The strategies from the internet (internet.py): each rule, and each through the engine."""

from datetime import timedelta

import pytest
from conftest import TRADING_DAY, at
from test_spreads import calm_morning, chain
from test_strategy import Harness

from spy0dte import history
from spy0dte.internet import reversal_signal, soup_signal
from spy0dte.market import DailyBar, DailyHistory
from spy0dte.models import Bar, Quote, Side, SpreadOrder
from spy0dte.recorder import occ_symbol
from spy0dte.strategies import STRATEGIES, make_strategy, style_of

NEW = ["ict-silver-bullet", "ten-am-reversal", "turtle-soup", "ema-clouds", "daily-put-spread",
       "breakeven-condor"]  # fmt: skip
FRIDAY = TRADING_DAY - timedelta(days=3)
MINUTE = timedelta(minutes=1)


def feed(h, start, bars):
    """One-minute SPY bars from `start`, each (open, high, low, close)."""
    t = start
    for o, hi, lo, c in bars:
        h.engine.on_bar(Bar("SPY", t, t + MINUTE, o, hi, lo, c, 1000))
        t += MINUTE


def quotes(h, ts, spot):
    """Tight quotes on the calls and puts a few strikes either side of `spot`, and SPY's."""
    for strike in range(round(spot) - 3, round(spot) + 4):
        for right in ("C", "P"):
            h.engine.on_quote(Quote(occ_symbol(TRADING_DAY, right, strike), ts, 1.00, 1.02))
    h.engine.on_quote(Quote("SPY", ts, spot - 0.01, spot + 0.01))


def test_the_six_are_listed_with_their_styles_and_family():
    from spy0dte.app.server import family_of

    assert all(n in STRATEGIES for n in NEW)
    assert [style_of(n) for n in NEW] == ["scalp", "day", "day", "day", "spread", "spread"]
    assert {family_of(make_strategy(n)) for n in NEW} == {"From the internet"}
    # The ones that buy an option decide from candles alone: the years can test them
    assert [history.left_out(n) is None for n in NEW] == [True] * 4 + [False] * 2


def _bar(o, hi, lo, c):
    return Bar("SPY", at(10, 0), at(10, 5), o, hi, lo, c, 1000)


def test_the_ten_am_reversal_needs_a_run_peaking_late_that_turns():
    prev, turning = _bar(652.2, 652.5, 652.1, 652.4), _bar(652.4, 652.45, 651.9, 651.95)
    nine45, nine35 = at(9, 45).time(), at(9, 35).time()
    # Up 0.38% from the open, peaking at 9:55, then a close below the last candle's low
    args = (650.0, 652.5, 650.0, at(9, 55).time(), at(9, 30).time(), prev, turning)
    assert reversal_signal(*args, 0.25, nine45) == -1
    assert reversal_signal(*args, 0.5, nine45) == 0  # too small a run
    early = (650.0, 652.5, 650.0, nine35, at(9, 30).time(), prev, turning)
    assert reversal_signal(*early, 0.25, nine45) == 0  # it peaked right at the open
    holding = _bar(652.4, 652.6, 652.3, 652.5)
    assert reversal_signal(*args[:6], holding, 0.25, nine45) == 0  # still going
    # The mirror image: down from the open, then a close above the last candle's high
    up_turn = _bar(647.6, 648.2, 647.5, 648.1)
    down = (
        650.0,
        650.0,
        647.5,
        at(9, 30).time(),
        at(9, 50).time(),
        _bar(647.9, 648.0, 647.5, 647.6),
    )
    assert reversal_signal(*down, up_turn, 0.25, nine45) == 1


def test_turtle_soup_fades_a_poke_that_closes_back_inside_soon_enough():
    # A poke above yesterday's 651 high, then a falling candle closing back below it
    assert soup_signal(650.7, 650.9, 651.0, 648.0, poke=1, candles_since=0, within=6) == -1
    assert soup_signal(650.7, 650.6, 651.0, 648.0, poke=1, candles_since=0, within=6) == 0  # up
    assert soup_signal(651.2, 651.4, 651.0, 648.0, poke=1, candles_since=2, within=6) == 0  # out
    assert soup_signal(650.7, 650.9, 651.0, 648.0, poke=1, candles_since=7, within=6) == 0  # late
    assert soup_signal(648.3, 648.1, 651.0, 648.0, poke=-1, candles_since=3, within=6) == 1


def test_the_silver_bullet_trades_the_turn_after_a_run_past_the_opening_range():
    h = Harness(strategy=make_strategy("ict-silver-bullet"))
    # 9:30 to 10:00: a range from 650.0 to 651.6
    feed(h, at(9, 30), [(650.5, 651.6, 650.0, 650.5)] + [(650.5, 650.9, 650.1, 650.5)] * 29)
    feed(h, at(10, 0), [
        (650.3, 650.35, 649.70, 649.80),  # 10:00: a run under the range's low takes the stops
        (649.80, 649.90, 649.75, 649.85),  # 10:01
        (649.85, 650.60, 649.85, 650.55),  # 10:02: the turn, fast enough to leave a gap...
        (650.55, 650.70, 650.30, 650.65),  # 10:03: ...from 649.90 to 650.30
    ])  # fmt: skip
    assert h.strategy._entry is None
    quotes(h, at(10, 4, 30), 650.5)
    feed(h, at(10, 4), [(650.60, 650.62, 650.25, 650.45)])  # back into the gap, and it holds
    entry = h.strategy._entry
    assert entry is not None and entry.direction == 1
    assert entry.target == 651.6 and entry.stop < 649.70  # the range's top; past the run


def test_the_ten_am_reversal_trades_back_toward_the_open():
    h = Harness(strategy=make_strategy("ten-am-reversal"))
    rising = [650.0 + 0.085 * i for i in range(30)]  # 9:30 to 9:59: up 0.38%
    feed(h, at(9, 30), [(p, p + 0.04, p - 0.02, p + 0.03) for p in rising])
    quotes(h, at(9, 59, 59), 652.4)
    falling = [652.40, 652.25, 652.10, 652.00, 651.95]  # 10:00 to 10:04
    feed(h, at(10, 0), [(p + 0.02, p + 0.05, p - 0.03, p) for p in falling])
    entry = h.strategy._entry
    assert entry is not None and entry.direction == -1
    assert entry.target == pytest.approx(650.0) and entry.stop > 652.5  # the open; the peak


def test_turtle_soup_fades_a_poke_past_yesterdays_high():
    h = Harness(strategy=make_strategy("turtle-soup"))
    h.engine.daily = DailyHistory([DailyBar(FRIDAY, 649, 651.0, 648.0, 650.0, 1)])
    drift = [650.0 + 0.02 * i for i in range(40)]  # 9:30 to 10:09, under 651
    feed(h, at(9, 30), [(p, p + 0.05, p - 0.05, p) for p in drift])
    quotes(h, at(10, 14, 30), 650.7)
    feed(h, at(10, 10), [
        (650.80, 651.10, 650.80, 651.05),
        (651.05, 651.30, 651.00, 651.20),  # the poke
        (651.20, 651.25, 650.90, 650.95),
        (650.95, 651.00, 650.70, 650.75),
        (650.75, 650.80, 650.60, 650.65),  # 10:10 to 10:15: back under 651, falling
    ])  # fmt: skip
    entry = h.strategy._entry
    assert entry is not None and entry.direction == -1 and entry.stop > 651.30


def _rising_days(days=10):
    """Half-hour bars over the days before, closing steadily higher, to 649."""
    bars, price, step = [], 630.0, 19 / (days * 13)
    for d in range(days, 0, -1):
        day = TRADING_DAY - timedelta(days=d)
        for k in range(13):
            start = at(9, 30, day=day) + timedelta(minutes=30 * k)
            bars.append(Bar("SPY", start, start + timedelta(minutes=30), price, price + 0.2,
                            price - 0.2, price + step, 1))  # fmt: skip
            price += step
    return bars


def test_ema_clouds_buy_a_dip_into_the_fast_cloud_above_the_slow_one():
    h = Harness(strategy=make_strategy("ema-clouds"))
    h.engine.daily = DailyHistory([], _rising_days())
    rising = [650.0 + 0.0286 * i for i in range(65)]  # 9:30 to 10:34
    feed(h, at(9, 30), [(p, p + 0.1, p - 0.1, p + 0.02) for p in rising])
    assert h.strategy._entry is None
    quotes(h, at(10, 39, 30), 651.9)
    dip = [651.86, 651.6, 651.45, 651.7, 651.95]  # 10:35 to 10:39: into the fast cloud and out
    feed(h, at(10, 35), [(p, p + 0.03, p - 0.05, p) for p in dip])
    entry = h.strategy._entry
    assert entry is not None and entry.direction == 1 and entry.stop < 651.4
    # Without the slow cloud's history (or with it falling) there's no trend to trade with
    h = Harness(strategy=make_strategy("ema-clouds"))
    feed(h, at(9, 30), [(p, p + 0.1, p - 0.1, p + 0.02) for p in rising])
    feed(h, at(10, 35), [(p, p + 0.03, p - 0.05, p) for p in dip])
    assert h.strategy._entry is None


def test_the_daily_put_spread_sells_puts_below_spy_at_half_past_ten():
    from spy0dte.engine import TradingEngine
    from spy0dte.risk import RiskGuard, RiskLimits
    from spy0dte.sim_broker import SimBroker

    engine = TradingEngine(make_strategy("daily-put-spread"), SimBroker(), RiskGuard(RiskLimits()))
    chain(engine, at(10, 29), 650)
    calm_morning(engine, until=at(10, 25))
    assert engine.working_orders == {}  # not before 10:30
    calm_morning_from(engine, at(10, 25), at(10, 30))
    [order] = engine.working_orders.values()
    assert isinstance(order, SpreadOrder) and len(order.legs) == 2
    sold = next(leg for leg in order.legs if leg.side is Side.SELL)
    assert sold.symbol[9] == "P" and float(sold.symbol[-8:]) / 1000 < 650


def calm_morning_from(engine, start, until):
    t = start
    while t < until:
        wiggle = 0.05 if t.minute % 2 else -0.05
        engine.on_bar(Bar("SPY", t, t + MINUTE, 650, 650.2, 649.8, 650 + wiggle, 1000))
        engine.on_quote(Quote("SPY", t + MINUTE, 649.99, 650.01))
        t += MINUTE


def test_the_breakeven_condor_is_bought_back_once_a_side_costs_the_whole_credit():
    from spy0dte.engine import TradingEngine
    from spy0dte.risk import RiskGuard, RiskLimits
    from spy0dte.sim_broker import SimBroker

    condor = make_strategy("breakeven-condor")
    engine = TradingEngine(condor, SimBroker(), RiskGuard(RiskLimits()))
    chain(engine, at(9, 44), 650)
    calm_morning(engine, until=at(9, 45))  # the 9:40 candle closes at 9:45
    [order] = engine.working_orders.values()
    assert len(order.legs) == 4
    chain(engine, at(9, 45, 1), 650)  # it fills
    pos = condor._pos
    assert pos is not None and pos.credit > 0
    chain(engine, at(11, 0), 650)  # SPY where it was: nothing to do
    engine.on_quote(Quote("SPY", at(11, 0, 1), 649.99, 650.01))
    assert pos.exit_id is None
    call_short = next(float(s.symbol[-8:]) / 1000 for s in pos.legs[2:] if s.side is Side.SELL)
    chain(engine, at(11, 30), call_short)  # SPY up to the sold call: that side costs the credit
    engine.on_quote(Quote("SPY", at(11, 30, 1), call_short - 0.01, call_short + 0.01))
    assert pos.exit_id is not None and "breakeven" in pos.exit_reason
