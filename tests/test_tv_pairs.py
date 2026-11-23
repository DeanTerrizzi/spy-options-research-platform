"""The paired TradingView search's tester (tv_pairs.py), on a made-up day whose exits are known."""

import numpy as np

from spy0dte import indicator_search as arrays
from spy0dte import tv_pairs as tp
from spy0dte import tv_tuning as tt


def _day(path: list[float]) -> arrays.Days:
    """One day: SPY's minutes follow `path` (high and low 2 cents either side), and every call
    and put is quoted at $1.00 bid, $1.05 ask, plus the call's (put's) intrinsic move."""
    spy = np.zeros((1, 390, 5))
    for m, p in enumerate(path + [path[-1]] * (390 - len(path))):
        spy[0, m] = (p, p + 0.02, p - 0.02, p, 1000.0)
    quotes = np.full((1, 2, 2 * arrays.STRIKES + 1, 391, 2), np.nan, dtype=np.float32)
    closes = spy[0, :, 3]
    for q in range(391):
        move = closes[min(q, 389)] - closes[0]
        quotes[0, 0, :, q] = (1.00 + move, 1.05 + move)  # calls
        quotes[0, 1, :, q] = (1.00 - move, 1.05 - move)  # puts
    return arrays.Days(["2024-01-02"], spy, quotes, np.array([round(path[0])]))


def test_a_scalp_leaves_at_its_time_limit_and_a_stop_comes_first():
    path = [500.0] * 30 + [500.0 + 0.01 * k for k in range(60)]  # flat, then a slow climb
    book = tt.Book(_day(path))
    fade_at = np.full(len(tp.FADES), -1)
    res = tp.outcome(book, 0, 29, 500.0, 1, 499.0, 1.0, fade_at, np.arange(390))
    start = 30
    e = tp.EXITS.index(("scalp", 1.0, 1.0, 5))  # 1R is $1 away: not reached in 5 minutes
    assert res[0, e, 0] == start + 5
    # bought at the ask at the entry ($1.05), sold at the bid 5 minutes on ($1.00 + $0.05)
    assert abs(res[0, e, 1] - (-arrays.OPEN_FEE - arrays.CLOSE_FEE)) < 1e-4
    falling = [500.0] * 30 + [500.0 - 0.1 * k for k in range(60)]  # a stop $0.50 away: hit
    book = tt.Book(_day(falling))
    res = tp.outcome(book, 0, 29, 500.0, 1, 499.5, 1.0, fade_at, np.arange(390))
    e = tp.EXITS.index(("scalp", 1.0, 1.0, 30))
    # the low (2 cents under the close) first reaches 499.50 in the sixth minute: sold at its end
    assert res[0, e, 0] == start + 6


def test_a_fade_exit_leaves_on_the_candle_its_reading_turned():
    path = [500.0] * 30 + [500.0 + 0.01 * k for k in range(60)]
    book = tt.Book(_day(path))
    fade_at = np.full(len(tp.FADES), -1)
    fade_at[tp.FADES.index("vwap")] = 44  # the 1-minute candle 44 closed on the wrong side
    res = tp.outcome(book, 0, 29, 500.0, 1, 499.0, 1.0, fade_at, np.arange(390))
    assert res[0, tp.EXITS.index(("fade", 1.0, "vwap", None)), 0] == 45
    assert res[0, tp.EXITS.index(("fade", 1.0, "ema", None)), 0] == tt.FLAT  # never turned


def test_the_pairings_and_exits_are_as_planned():
    assert len(tp.FILTERS) == 99 and len(tp.EXITS) == 30
    assert len(tp.VERSIONS) == 99 * 2 * 2 * 2 * 2 * 2 * 30


def _days_of_candles(days: int = 4, seed: int = 11, drift=None):
    """`days` sessions of made-up 1-minute candles, and each one's (day, minute); `drift(day)`
    is added to each minute's move, if given."""
    import random
    from datetime import timedelta

    from conftest import at

    from spy0dte.models import Bar

    rng, price, bars, where = random.Random(seed), 500.0, [], []
    first = at(9, 30).date()
    for d in range(days):
        start = at(9, 30, day=first + timedelta(days=d))
        for m in range(390):
            o = price
            c = o + rng.gauss(0, 0.2) + (drift(d) if drift else 0.0)
            h, lo = max(o, c) + abs(rng.gauss(0, 0.08)), min(o, c) - abs(rng.gauss(0, 0.08))
            t = start + timedelta(minutes=m)
            volume = 1000.0 * rng.uniform(0.5, 3)
            bars.append(Bar("SPY", t, t + timedelta(minutes=1), o, h, lo, c, volume))
            where.append((d, m))
            price = c
    return bars, where


def test_the_paired_strategies_enter_where_the_tester_did():
    from spy0dte import tradingview as tv

    bars, where = _days_of_candles()
    index = {w: c for c, w in enumerate(where)}
    day_of = np.array([w[0] for w in where])
    r = tp.readings(bars)
    st = tp.states(r)
    runs = {"perfected-9": tt.demark(bars, where, 4)["perfected-9"],
            "rolling": tt.rolling(bars, where, 21, 60, 0.25, 7)["signal"]}  # fmt: skip
    levels = tt.levels(bars, where, 5, 600, 30, 0.10)
    runs["bounce"], runs["break"] = levels["bounce"], levels["break"]
    checked = 0
    for cls in tv.PAIRED:
        s = cls()
        sigs = [tt.Signal(x.day, x.end, x.spot, x.atr, x.choices[:1]) for x in runs[cls.source]]
        f = tp.FILTERS.index(tuple(cls.readings))
        expected, seen = [], set()
        for _, mode, di, c, side, stop, passes in sorted(
                tp.entries(sigs, index, r, st, day_of), key=lambda e: e[3]):  # fmt: skip
            if mode == int(cls.confirm) and di == int(cls.reverse) and passes[f] and c not in seen:
                seen.add(c)
                expected.append((c, side, round(stop, 9)))
        mine = []
        for c, bar in enumerate(bars):
            s._feed(bar)
            if s._entry_now is not None:
                mine.append((c, s._entry_now[0], round(s._entry_now[1], 9)))
        assert mine == expected, cls.__name__
        checked += len(mine)
    assert checked > 10


def test_the_forward_test_trades_the_six_with_their_own_exits():
    """docs/TRADINGVIEW-PAIRS.md: the six paper trade from 2026-11-10 on the exits their search
    chose, never a ratio the nightly walk chooses."""
    from datetime import timedelta

    from spy0dte import exits
    from spy0dte import tradingview as tv
    from spy0dte.strategies import STRATEGIES

    chosen = {"label": "2:1", "target": 2.0, "trail": 0.0, "hold": None}
    assert set(exits.PAIRED_FORWARD) == {cls().name for cls in tv.PAIRED}
    for name in exits.PAIRED_FORWARD:
        s = STRATEGIES[name]()
        assert exits.changes(name, chosen) == {}
        assert s.s.trail_r == 0.0
        scalp = name.endswith("-scalp")
        assert s.s.style == ("scalp" if scalp else "day")
        assert s.s.max_hold == (timedelta(minutes=30) if scalp else exits.ALL_DAY)
