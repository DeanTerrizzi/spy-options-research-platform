"""The combined TradingView search (tv_combos.py): its filters and versions as planned, and the
TradingView readings judged against the trade's side."""

import math

import numpy as np

from spy0dte import tv_combos as tc
from spy0dte import tv_tuning as tt


def test_the_filters_and_versions_are_as_planned():
    assert len(tc.READINGS) == 28 and tc.FAMILIES == 14
    assert len(tc.FILTERS) == 1 + 28 + 91 * 4 == 393
    assert len(tc.VERSIONS) == 393 * 2 * 2 * 2 * 2 * 2 * 30 == 377_280
    assert sum(len(k) for k in tc.KINDS.values()) == 15


def test_the_tradingview_readings_are_with_or_against_the_trade():
    close = np.array([101.0, 99.0, 100.0])
    series = {"lux": np.array([0.5, -0.5, np.nan]), "flux": np.array([25.0, -30.0, 10.0]),
              "top": np.array([100.5, 100.5, 100.5]), "bottom": np.array([99.5, 99.5, 99.5]),
              "poc": np.array([100.0, 100.0, 100.0]), "rolling": np.array([1, -1, 0]),
              "channels": np.array([1, 1, -1]), "demark": np.array([-1, 0, 1])}  # fmt: skip
    st = tc.tv_states(close, series)
    call, put = st[0], st[1]
    # candle 0: everything up but DeMARK's latest 9 (a sell)
    assert list(call[0]) == [1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 0, 1]
    assert list(put[0]) == [0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 1, 0]
    # candle 1: the mirror; no DeMARK 9 yet means neither state
    assert list(put[1][:12]) == [1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 0, 1]
    assert not put[1][12] and not put[1][13]
    # candle 2: inside the band and at the POC, no EMAs yet: none of those states
    assert not call[2][[0, 1, 2, 3, 4, 5, 6, 7]].any()


def test_latest_side_carries_each_signal_forward():
    sigs = [tt.Signal(0, 4, 100.0, 1.0, [(None, 1, 99.0)]),
            tt.Signal(0, 9, 100.0, 1.0, [(None, -1, 101.0)])]  # fmt: skip
    index = {(0, m): c for c, m in enumerate(range(0, 15))}
    assert list(tc.latest_side(sigs, index, 15)) == [0] * 4 + [1] * 5 + [-1] * 6


SOURCES = {"perfected-9": ("demark", "perfected-9"), "rolling": ("rolling", "signal"),
           "break": ("levels", "break"), "bounce": ("levels", "bounce"), "lux": ("lux", "cross"),
           "thermal-bounce": ("thermal", "bounce"), "thermal-break": ("thermal", "break"),
           "swingpoc-break": ("swingpoc", "break"), "flux": ("flux", "bias"),
           "channels": ("channels", "breakout")}  # fmt: skip


def _made_up(n_days: int, seed: int, drift=None):
    """`n_days` of made-up minutes as the tester's days, and 160 days of daily history rising
    in waves before them (so Flux Charts' day and week have something to say)."""
    from datetime import timedelta

    from test_tv_pairs import _days_of_candles

    from spy0dte import indicator_search as arrays
    from spy0dte.market import DailyBar, DailyHistory

    bars1, where1 = _days_of_candles(days=n_days, seed=seed, drift=drift)
    spy = np.zeros((n_days, 390, 5))
    for b, (day, m) in zip(bars1, where1, strict=True):
        spy[day, m] = (b.open, b.high, b.low, b.close, b.volume)
    first = bars1[0].start.astimezone(tt.ET).date()
    days = [str(bars1[390 * k].start.astimezone(tt.ET).date()) for k in range(n_days)]
    past = []
    for k in range(160):  # rising in waves, so the day and the week have swings to read
        c = 340 + k + 6 * math.sin(k * 2 * math.pi / 12)
        past.append(DailyBar(first - timedelta(days=161 - k), c - 0.5, c + 1, c - 1, c, 1e6))
    return arrays.Days(days, spy, None, np.zeros(n_days)), DailyHistory(past), first


def _check(cls, d, daily, first, prep) -> int:
    """`cls` fed `d`'s candles straight through, as the tester counts them: its raw signals, its
    readings on every candle, and its entries, against the tester's. The signals compared.

    The day's last candle and the next morning's first are left out: the tester feeds the day's
    last (shorter) 1-hour and 4-hour candles to Flux Charts' rows on the next morning's first
    candle, the strategy at 4 PM. Neither candle can be traded (entries are 9:50 to 3:00)."""
    from datetime import date

    from spy0dte import indicators as ind

    s = cls()
    gauges = [g for g in (getattr(s, "flux", None), getattr(s.tv, "flux", None)) if g is not None]
    where, r, st = prep["where"], prep["readings"], prep["states"]
    index = {w: c for c, w in enumerate(where)}
    day_of = np.array([w[0] for w in where])
    indicator, kind = SOURCES[cls.source]
    sigs = [tt.Signal(x.day, x.end, x.spot, x.atr, x.choices[:1])
            for x in prep["signals"][indicator].get(kind, [])]  # fmt: skip
    f = tc.FILTERS.index(tuple(cls.readings))
    expected, seen = [], set()
    for _, mode, di, c, side, stop, passes in sorted(
            tc.entries(sigs, index, r, st, day_of), key=lambda e: e[3]):  # fmt: skip
        if mode == int(cls.confirm) and di == int(cls.reverse) and passes[f] and c not in seen:
            seen.add(c)
            expected.append((c, side, round(stop, 9)))
    raw_of = {index[(x.day, x.end)]: (x.choices[0][1], round(x.choices[0][2], 9)) for x in sigs}
    raw_of = {c: v for c, v in raw_of.items()
              if not (where[c][1] == 389 or (c and where[c - 1][1] == 389))}  # fmt: skip
    raws, seen_raw = [], {}
    inner = s._raw

    def spy_raw(candle, atr):
        got = inner(candle, atr)
        raws.append(got)
        return got

    s._raw = spy_raw
    mine, readings = [], list(cls.readings)
    today = None
    for c, bar in enumerate(prep["bars"]):
        if where[c][0] != today:  # each morning the day and the week are rebuilt, as live
            today = where[c][0]
            for g in gauges:
                g.frames["D"], g.frames["W"] = ind.FluxFrame(), ind.FluxFrame()
                g.days(daily, date.fromisoformat(d.days[today]))
        s._feed(bar)
        got = raws[-1]
        edge = where[c][1] == 389 or (c and where[c - 1][1] == 389)
        if got is not None and s.atr14.value is not None and not edge:
            seen_raw[c] = (got[1], round(got[2], 9))
        for si, side in enumerate((1, -1)):
            if edge:
                break
            states = s.gauges.states(side) + s.tv.states(side)
            assert [bool(states[i]) for i in readings] == list(st[si, c, readings]), (
                cls.__name__, c, side)  # fmt: skip
        if s._entry_now is not None:
            mine.append((c, s._entry_now[0], round(s._entry_now[1], 9)))
    assert seen_raw == raw_of, cls.__name__
    assert mine == expected, cls.__name__
    return len(raw_of)


def test_the_combined_finalists_enter_where_the_tester_did():
    """Each finalist built as a strategy enters on the candles, sides and stops the tester's
    entries have, its signals and readings matching on every candle."""
    from spy0dte import tradingview as tv

    d, daily, first = _made_up(8, 5)
    preps, compared = {}, {}
    for cls in tv.COMBOS:
        m = cls().s.candle_minutes
        prep = preps.setdefault(m, tc.built(d, m, daily))
        compared[cls.__name__] = _check(cls, d, daily, first, prep)
    long_d, long_daily, long_first = _made_up(40, 6)  # enough 15-minute candles for ATR(200)
    for cls in tv.COMBOS:
        if cls().s.candle_minutes == 15:
            prep = tc.built(long_d, 15, long_daily)
            compared[cls.__name__] += _check(cls, long_d, long_daily, long_first, prep)
    trend_d, trend_daily, trend_first = _made_up(10, 7, drift=lambda d: 0.03 if d < 5 else -0.03)
    prep = tc.built(trend_d, 1, trend_daily)  # a trend up, then down: the bias turns both ways
    for cls in tv.COMBOS:
        if cls.source == "flux":
            compared[cls.__name__] += _check(cls, trend_d, trend_daily, trend_first, prep)
    assert all(n > 0 for n in compared.values()), compared
