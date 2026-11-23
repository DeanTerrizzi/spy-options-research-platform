"""The break-and-retest search (retest_search.py) on one made-up day: the break, the retest, the
entry, and the exits priced at the option's bid. No real prices."""

import numpy as np

from spy0dte import indicator_search as search
from spy0dte import retest_search as rs


def _day(path):
    """SPY 100-101 for 15 minutes, a break to 101.6 at 9:50, back to 101.0 at 9:55, then up
    $0.02 a minute; the 100 call's bid is SPY less 100, its ask 5 cents more."""
    spy = np.zeros((1, search.MINUTES, 5))
    price = []
    for m in range(search.MINUTES):
        if m < 15:
            p = 100.5 + (0.5 if m == 3 else -0.5 if m == 7 else 0.0)
        elif m < 20:
            p = 100.8
        elif m < 25:
            p = 101.6
        elif m == 25:
            p = 101.2
        else:
            p = 101.3 + 0.02 * (m - 26)
        price.append(p)
    for m, p in enumerate(price):
        o = price[m - 1] if m else p
        spy[0, m] = (o, max(o, p) + 0.01, min(o, p) - 0.01, p, 1000)
    spy[0, 25, 2] = 100.99  # the retest reaches the level
    quotes = np.full((1, 2, 2 * search.STRIKES + 1, search.MINUTES + 1, 2), np.nan)
    for k in range(2 * search.STRIKES + 1):  # strikes 80 to 120
        for m in range(search.MINUTES + 1):
            bid = max(price[min(m, search.MINUTES - 1)] - (80 + k), 0.05)
            quotes[0, 0, k, m] = (bid, bid + 0.05)
    return search.Days(["2025-03-12"], spy, quotes.astype(np.float32), np.array([100]))


def test_a_break_retest_and_turn_is_found_once_a_side():
    d = _day(None)
    known = rs.levels(d, {}, "or15")
    assert known[0][:2] == (101.01, 99.99)
    touch = rs.Pattern("or15", 1, 0.0, 0.0, 15, "touch")
    assert rs.finds(d, touch, known) == [(0, 25, 1, 100.99)]  # the retest closes above: in
    turn = rs.Pattern("or15", 1, 0.0, 0.0, 15, "turn")
    assert rs.finds(d, turn, known) == [(0, 26, 1, 100.99)]  # the next candle closing up
    late = rs.Pattern("or15", 1, 0.0, 0.0005, 15, "touch")  # within 5 cents counts too
    assert rs.finds(d, late, known)[0][1] == 25
    assert rs.finds(d, rs.Pattern("or15", 1, 0.01, 0.0, 15, "touch"), known) == []  # no break
    assert rs.levels(d, {}, "day-before") == [None]  # no day before: no level


def test_exits_are_priced_at_the_bid_once_spy_reaches_them():
    d = _day(None)
    entry = (0, 25, 1, 100.99)
    out = rs.outcomes(d, [entry], strike=0)
    fees = search.OPEN_FEE + search.CLOSE_FEE
    k = search.STRIKES + 1  # the 101 strike: nearest SPY at 101.20
    ask = float(d.quotes[0, 0, k, 26, 1])  # at the entry candle's end
    risk = 101.2 - (100.99 - 0.05)  # 0.26
    j = rs.EXITS.index(("retest", 2.0, None))
    goal = 101.2 + 2 * risk  # reached on the candle whose high first gets there
    m = next(m for m in range(26, search.MINUTES) if d.spy[0, m, 1] >= goal)
    bid = min(d.quotes[0, 0, k, m, 0], d.quotes[0, 0, k, m + 1, 0])
    assert round(out[0, j], 2) == round((float(bid) - ask) * 100 - fees, 2)
    held = rs.EXITS.index(("retest", None, 30))  # no target, out after 30 minutes
    bid30 = float(d.quotes[0, 0, k, 26 + 30, 0])
    assert round(out[0, held], 2) == round((bid30 - ask) * 100 - fees, 2)
    assert np.isnan(rs.outcomes(d, [(0, 25, -1, 101.5)], strike=0)).all()  # no put offered
