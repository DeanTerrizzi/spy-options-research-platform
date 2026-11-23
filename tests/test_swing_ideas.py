"""Thirty swing trades (swing_ideas.py, docs/SWING-IDEAS.md): the rules decide from closes up to
their own day, the options are bought at the ask and sold at the bid with a roll, and each trade
is set against chance."""

import json
import math
from datetime import date, timedelta

import numpy as np
import pytest

from spy0dte import holidays
from spy0dte import swing_ideas as si


def _days(n: int, start: date = date(2021, 1, 4)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if holidays.is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def _daily(closes, fed=(), start: date = date(2021, 1, 4)) -> si.Daily:
    c = np.array(closes, dtype=float)
    days = _days(len(c), start)
    nan = np.full(len(c), math.nan)
    return si.Daily(days, c, c + 1, c - 1, c, nan, nan, nan, nan, nan, frozenset(fed))


def test_the_indicators_use_nothing_after_their_day():
    rng = np.random.default_rng(1)
    c = 100 + np.cumsum(rng.normal(0, 1, 300))
    whole = si.Book(_daily(c))
    cut = si.Book(_daily(c[:250]))
    for name in ("sma200", "rsi2", "rsi4", "pct_b", "macd", "adx", "rv20"):
        a, b = getattr(whole, name)[:250], getattr(cut, name)
        assert np.allclose(a, b, equal_nan=True), name


def test_the_average_is_missing_where_a_value_is():
    x = np.array([1.0, 2.0, math.nan, 4.0, 5.0, 6.0])
    assert np.isnan(si.sma(x, 2)[2]) and np.isnan(si.sma(x, 2)[3])
    assert si.sma(x, 2)[5] == 5.5


def test_one_position_at_a_time_and_closed_on_the_last_day():
    b = si.Book(_daily([100.0] * 30))
    trades = si._scan(b, 0, 29, lambda i: 1 if i in (3, 5, 20) else 0, lambda i, t: i == 10)
    assert [(t.entry, t.exit) for t in trades] == [(3, 10), (20, 29)]


def test_down_three_and_turnaround_tuesday():
    closes = [100, 99, 98, 97, 98, 99, 100, 101, 102, 103]
    b = si.Book(_daily(closes))
    (t,) = si.RULES["down-three"](b, 0, len(closes) - 1)
    assert (t.entry, t.exit, t.side) == (3, 4, 1)  # bought on the third down close, out on the up
    days = _days(10)
    monday = next(i for i, d in enumerate(days) if d.weekday() == 0 and i > 0)
    closes = [100.0] * 10
    closes[monday] = 98.0  # Monday 2% under Friday
    (t,) = si.RULES["turnaround-tuesday"](si.Book(_daily(closes)), 0, 9)
    assert (t.entry, t.exit) == (monday, monday + 1)


def test_the_fed_rules_hold_the_days_they_say():
    days = _days(60)
    decision = days[20]
    b = si.Book(_daily([100.0] * 60, fed={decision}))
    (drift,) = si.RULES["fomc-drift"](b, 0, 59)
    assert (drift.entry, drift.exit) == (19, 20)  # the close before to the decision's close
    held = {j for t in si.RULES["fomc-cycle"](b, 0, 59) for j in range(t.entry + 1, t.exit + 1)}
    assert {19, 20, 21, 22, 23, 29, 33, 39, 43, 49, 53} <= held and not {24, 28, 34, 44} & held


class _Quotes(si.Options):
    def __init__(self, picks, quotes):
        self.picks, self.quotes = picks, quotes


def test_an_option_bought_at_the_ask_rolled_and_sold_at_the_bid():
    from spy0dte.the_one import fee

    days = _days(12, date(2021, 6, 21))
    d = _daily([420.0] * 12, start=days[0])
    first, second = "SPY210630C00420000", "SPY210730C00420000"
    picks = {str(x): {"C": first if x < date(2021, 6, 23) else second, "P": None} for x in days}
    quotes = {first: {str(x): [2.0, 2.1] for x in days}, second: {str(x): [5.0, 5.2] for x in days}}
    o = _Quotes(picks, quotes)
    pnl = si.option_trade(o, d, si.Trade(0, 5, 1))
    # bought the June 30 call on the 21st; by the 23rd it has 7 days left: sold, July's bought
    expected = (-210 - fee(True, False)) + (200 - fee(False, True)) + (-520 - fee(True, False)) \
        + (500 - fee(False, True))  # fmt: skip
    assert pnl == pytest.approx(expected)
    assert si.option_trade(o, d, si.Trade(0, 5, -1)) is None  # no put to buy


def test_chance_is_the_same_trade_on_every_day():
    d = _daily([100.0 + k for k in range(20)])
    chance = si.Chance(d, None, 0, 19)
    every = [si.share_trade(d, si.Trade(s, s + 2, 1)) for s in range(18)]
    assert chance("shares", 1, 2) == pytest.approx(sum(every) / len(every))


def test_thirty_rules_judged_two_ways_and_the_check_runs_once(tmp_path):
    assert len(si.RULES) == 30 and si.TRIED == 60
    (tmp_path / si.FOLDER).mkdir(parents=True)
    (tmp_path / si.EXPLORE_FILE).write_text(json.dumps({"passed": []}))
    assert si.check(tmp_path)["checked"] == []
    with pytest.raises(SystemExit):
        si.check(tmp_path)
