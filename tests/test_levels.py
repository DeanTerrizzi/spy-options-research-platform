from datetime import timedelta

import pytest
from conftest import TRADING_DAY, at
from test_strategy import PUT_650, Harness

from spy0dte.levels import gap_fill_signal, gap_go_signal, gap_pct, prev_day_break
from spy0dte.market import DailyBar, DailyHistory
from spy0dte.models import Bar
from spy0dte.strategies import make_strategy, style_of

FRIDAY = TRADING_DAY - timedelta(days=3)


def test_gap_rules():
    assert gap_pct(651.3, 650.0) == pytest.approx(0.2)
    # A 0.3% gap up that SPY starts giving back: trade toward the fill with a put.
    assert gap_fill_signal(0.3, 0.15, 0.6, close=651.0, day_open=652.0, vwap=651.5) == -1
    assert gap_fill_signal(0.3, 0.15, 0.6, close=652.5, day_open=652.0, vwap=651.5) == 0
    assert gap_fill_signal(0.9, 0.15, 0.6, close=651.0, day_open=652.0, vwap=651.5) == 0  # big
    assert gap_fill_signal(-0.3, 0.15, 0.6, close=649.0, day_open=648.0, vwap=648.5) == 1
    # A 1% gap up breaking out of the first 5 minutes: go with it.
    assert gap_go_signal(1.0, 0.6, close=657.0, first_high=656.5, first_low=655, vwap=656) == 1
    assert gap_go_signal(0.3, 0.6, close=657.0, first_high=656.5, first_low=655, vwap=656) == 0
    assert gap_go_signal(-1.0, 0.6, close=644.0, first_high=645.5, first_low=644.5, vwap=645) == -1


def test_prev_day_break_needs_a_fresh_cross_on_vwaps_side():
    assert prev_day_break(651.9, 652.3, high=652.0, low=648.0, vwap=651.0) == 1
    assert prev_day_break(652.1, 652.3, high=652.0, low=648.0, vwap=651.0) == 0  # already above
    assert prev_day_break(651.9, 652.3, high=652.0, low=648.0, vwap=653.0) == 0  # below VWAP
    assert prev_day_break(648.2, 647.7, high=652.0, low=648.0, vwap=649.0) == -1


def _morning(h, prices):
    """1-minute bars at the given closes, from 9:30."""
    t = at(9, 30)
    for price in prices:
        end = t + timedelta(minutes=1)
        h.engine.on_bar(Bar("SPY", t, end, price, price + 0.05, price - 0.05, price, 1000))
        t = end


def test_gap_fill_buys_a_put_as_a_gap_up_starts_to_close():
    h = Harness(strategy=make_strategy("gap-fill"))
    h.engine.daily = DailyHistory([DailyBar(FRIDAY, 648, 649.5, 647, 649.0, 1)])
    h.option_quotes(at(9, 30, 5))
    h.spy(at(9, 30, 5), 650.4)
    # Opens at 650.4, 0.22% above Friday's 649.0 close, and drifts back down.
    _morning(h, [650.4 - 0.05 * i for i in range(15)])
    entry = h.strategy._entry
    assert entry is not None and entry.direction == -1 and entry.symbol == PUT_650
    assert entry.target == pytest.approx(649.0)  # the fill: Friday's close (nearer than 3x)


def test_level_strategies_do_nothing_without_yesterday():
    h = Harness(strategy=make_strategy("prev-day-breakout"))
    h.option_quotes(at(9, 30, 5))
    _morning(h, [650 + 0.1 * i for i in range(60)])
    assert h.strategy._entry is None  # no daily history: no levels to trade
    assert all(style_of(n) == "day" for n in ("gap-fill", "gap-and-go", "prev-day-breakout"))


def test_gap_fill_skips_a_gap_that_has_already_filled():
    h = Harness(strategy=make_strategy("gap-fill"))
    h.engine.daily = DailyHistory([DailyBar(FRIDAY, 648, 651, 647, 650.0, 1)])
    h.option_quotes(at(9, 30, 5))
    h.spy(at(9, 30, 5), 651.0)
    # Opens 0.2% above Friday's 650.0 close, then falls straight through it.
    _morning(h, [651.3 - 0.2 * i for i in range(15)])  # below 650 by 9:40
    assert h.strategy._entry is None
