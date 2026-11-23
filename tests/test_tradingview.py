"""The TradingView picks (tradingview.py) and their counts (indicators.ExhaustionCount): the
published 9-candle setup and 13-candle countdown, on made-up prices whose answers are known."""

from datetime import time, timedelta

import pytest
from conftest import at

from spy0dte import indicators as ind
from spy0dte import strategies
from spy0dte.models import ET, Bar


def _bars(closes: list[float], spread: float = 0.2) -> list[Bar]:
    start = at(9, 30)
    return [Bar("SPY", start + timedelta(minutes=5 * i), start + timedelta(minutes=5 * (i + 1)),
                c, c + spread, c - spread, c, 1000.0) for i, c in enumerate(closes)]  # fmt: skip


def _events(closes: list[float]) -> list[tuple[int, tuple]]:
    count = ind.ExhaustionCount()
    out = []
    for i, bar in enumerate(_bars(closes)):
        out += [(i, e) for e in count.update(bar)]
    return out


RISING = [100 + 0.5 * k for k in range(8)]  # candles 0-7, up to 103.50


def _falling(n: int) -> list[float]:
    """Down a dollar a candle from candle 8 (102.50): candle 8 still closes above the close 4
    before it, candle 9 below: the price flip, so a buy setup counts candles 9 to 17."""
    return [RISING[-1] - 1.0 * k for k in range(1, n + 1)]


def test_a_buy_setup_is_nine_closes_below_the_close_four_before_after_a_flip():
    events = _events(RISING + _falling(10))
    setups = [(i, e) for i, e in events if e[0] == "setup"]
    assert len(setups) == 1
    i, (_, side, perfected, risk) = setups[0]
    assert (i, side, perfected) == (17, 1, True)
    # the lowest low (candle 17's, 93.30) less its true range: from the close before (94.50)
    assert abs(risk - (93.3 - (94.5 - 93.3))) < 1e-9


def test_a_level_close_or_no_flip_starts_no_setup():
    closes = RISING + _falling(10)
    closes[12] = closes[8]  # candle 12 closes level with candle 8: the count stops, no new flip
    assert not [e for _, e in _events(closes) if e[0] == "setup"]
    assert not [e for _, e in _events([100 - 1.0 * k for k in range(20)]) if e[0] == "setup"]


def test_the_thirteens_come_as_soon_as_the_vendor_says_they_can():
    # DeMARK: a Sequential 13 needs as few as 12 candles past the 9, a Combo 13 as few as 4
    events = _events(RISING + _falling(25))
    sequential = [i for i, e in events if e[0] == "sequential" and e[1] == 1]
    combo = [i for i, e in events if e[0] == "combo" and e[1] == 1]
    assert sequential == [17 + 12] and combo == [17 + 4]


def test_a_true_low_above_the_setups_tdst_cancels_the_countdowns():
    # the setup (candles 9-17) has its highest true high at candle 9: 102.50, the close before
    jump = [103.0, 104.0]  # the second's true low (103.00) is above it: cancelled
    closes = RISING + _falling(10) + jump + [103.5 - 1.0 * k for k in range(1, 6)]
    events = _events(closes)
    assert not [e for _, e in events if e[0] in ("sequential", "combo")]


def test_counting_goes_on_from_earlier_days_when_given_them():
    from spy0dte.market import DailyHistory, _candles

    minutes = []
    start = at(9, 30, day=at(9, 30).date() - timedelta(days=1))
    for k in range(390):  # yesterday, a minute at a time, falling all day
        p = 500 - 0.01 * k
        minutes.append(Bar("SPY", start + timedelta(minutes=k), start + timedelta(minutes=k + 1),
                           p, p + 0.01, p - 0.01, p, 10.0))  # fmt: skip
    daily = DailyHistory()
    daily.set_minutes(lambda d: minutes if d == start.date() else [])
    past = daily.past_candles(at(9, 30).date(), minutes=5, count=400)
    assert len(past) == 78 and past == _candles(minutes, 5)
    assert all(b.start.date() < at(9, 30).date() for b in past)  # never the day itself


def test_the_strategies_are_day_trades_on_five_minute_candles():
    for name in ("exhaustion-9", "exhaustion-13", "exhaustion-13-strict"):
        s = strategies.STRATEGIES[name]()
        assert s.s.style == "day" and s.s.candle_minutes == 5


def _walk(steps: list[float], start: float = 500.0) -> list[Bar]:
    """Candles that each open at the last close and move `step`, with small wicks."""
    out, price, t = [], start, at(9, 30)
    for k, step in enumerate(steps):
        o, c = price, price + step
        out.append(Bar("SPY", t + timedelta(minutes=5 * k), t + timedelta(minutes=5 * (k + 1)),
                       o, max(o, c) + 0.02, min(o, c) - 0.02, c, 1000.0))  # fmt: skip
        price = c
    return out


def test_the_rolling_profile_buys_a_steady_rise_and_sells_a_steady_fall():
    flat = [0.05 if k % 2 else -0.05 for k in range(80)]
    for direction in (1, -1):
        profile = ind.RollingCandleProfile()
        signals = [
            (k, profile.update(b)) for k, b in enumerate(_walk(flat + [0.3 * direction] * 30))
        ]
        fired = [(k, s) for k, s in signals if s]
        assert fired and all(s == direction for _, s in fired)
        assert all(k >= 62 for k, _ in fired)  # never before its 63rd candle
        ks = [k for k, _ in fired]
        assert all(b - a >= profile.GAP for a, b in zip(ks, ks[1:], strict=False))


def test_the_rolling_profile_is_a_registered_day_trade():
    s = strategies.STRATEGIES["rolling-profile"]()
    assert s.s.style == "day" and s.s.candle_minutes == 5


def _candle(k: int, o: float, h: float, lo: float, c: float, v: float = 1000.0) -> Bar:
    t = at(9, 30) + timedelta(minutes=5 * k)
    return Bar("SPY", t, t + timedelta(minutes=5), o, h, lo, c, v)


def _dip() -> list[Bar]:
    """60 flat candles at 500, five down to 498 (the last very heavy, with a long lower wick to
    497.80: the swing low, candle 64), then up 0.30 a candle with no lower wicks."""
    out = []
    for k in range(60):
        c = 500.05 if k % 2 else 499.95
        out.append(_candle(k, 500.0, max(500.0, c) + 0.05, min(500.0, c) - 0.05, c))
    price = 500.0
    for k in range(60, 65):
        c = price - 0.4
        low = c - (0.2 if k == 64 else 0.02)
        out.append(_candle(k, price, price + 0.02, low, c, 100_000.0 if k == 64 else 1000.0))
        price = c
    for k in range(65, 75):
        out.append(_candle(k, price, price + 0.32, price, price + 0.3))
        price += 0.3
    return out


def test_a_swing_low_on_heavy_volume_becomes_a_support_five_candles_later():
    levels = ind.ProfileLevels()
    born = {}
    for k, bar in enumerate(_dip()):
        levels.update(bar)
        for lv in levels.added:
            born.setdefault(lv.id, (k, lv))
    supports = [(k, lv) for k, lv in born.values() if lv.supp]
    assert len(supports) == 1
    k, lv = supports[0]
    assert k == 64 + 5  # known only once the swing is confirmed, never at the swing itself
    assert abs(lv.raw - 497.8) < 1e-9 and lv.born == _dip()[64].start
    assert 497.8 - 1e-9 <= lv.p <= 498.4 and lv.sc >= 30  # at most moved toward the heavy rows


def test_a_close_more_than_a_tenth_of_an_atr_through_a_level_breaks_it():
    levels = ind.ProfileLevels()
    bars = _dip()
    for bar in bars:
        levels.update(bar)
    (support,) = [lv for lv in levels.levels if lv.supp]
    atr, p, k = levels.atr.value, support.p, len(bars)
    last = bars[-1].close
    near = p - 0.05 * atr  # through it, but within the buffer: it stands
    levels.update(_candle(k, last, last, near - 0.01, near))
    assert support in levels.levels and not levels.broken
    far = p - 0.3 * atr
    levels.update(_candle(k + 1, near, near, far - 0.01, far))
    assert support not in levels.levels and support in levels.broken


def test_no_more_than_twenty_levels_the_weakest_go_first():
    levels = ind.ProfileLevels()
    for bar in _dip()[:20]:
        levels.update(bar)
    levels.levels = [
        ind.ProfileLevel(i, 400.0 + i, float(i), True, 400.0, 400.0, 0.5, at(9, 30))
        for i in range(25)
    ]  # supports far below the price: none breaks
    levels.update(_candle(20, 500.0, 500.1, 499.9, 500.0))
    assert sorted(lv.sc for lv in levels.levels) == [float(i) for i in range(5, 25)]


def test_the_profile_spreads_every_candles_volume_over_its_rows():
    levels = ind.ProfileLevels()
    bars = _dip()
    for bar in bars:
        levels.update(bar)
    bot, step, tot, buy = levels._profile(0, len(bars) - 1)
    assert abs(tot.sum() - sum(b.volume for b in bars)) < 1e-6
    assert abs(step * levels.ROWS - (max(b.high for b in bars) - min(b.low for b in bars))) < 1e-9
    assert (buy <= tot + 1e-9).all()  # the buying share of a row is never more than all of it


def _with_atr(name: str):
    s = strategies.STRATEGIES[name]()
    for bar in _bars([500.0] * 15, spread=0.25):
        s.levels.atr.update(bar)
    return s, s.levels.atr.value


def test_sr_bounce_buys_a_dip_to_a_support_that_closes_back_above_it():
    s, atr = _with_atr("sr-bounce")
    support = ind.ProfileLevel(7, 500.0, 50.0, True, 500.0, 500.0, 0.5, at(9, 30))
    s.levels.levels = [support]
    prev = _candle(0, 500.6, 500.7, 500.4, 500.5)
    dip = _candle(1, 500.5, 500.6, 499.9, 500.2)
    s._before = {}  # not there when the candle began: no trade
    assert s.find_setup(prev, dip, None) is None
    s._before = {7: 500.0}
    setup = s.find_setup(prev, dip, None)
    assert setup.direction == 1 and abs(setup.stop - (499.9 - 0.1 * atr)) < 1e-9
    s._traded.add(7)  # traded once today: not again
    assert s.find_setup(prev, dip, None) is None
    closes_under = _candle(1, 500.5, 500.6, 499.9, 499.95)
    s._traded.clear()
    assert s.find_setup(prev, closes_under, None) is None


def test_sr_break_buys_a_close_through_a_resistance():
    s, atr = _with_atr("sr-break")
    weak = ind.ProfileLevel(1, 501.0, 40.0, False, 501.0, 501.0, 0.5, at(9, 30))
    strong = ind.ProfileLevel(2, 500.8, 60.0, False, 500.8, 500.8, 0.5, at(9, 30))
    s.levels.broken = [weak, strong]
    candle = _candle(1, 500.5, 501.3, 500.4, 501.2)
    setup = s.find_setup(candle, candle, None)
    assert setup.direction == 1 and abs(setup.stop - (500.8 - 0.1 * atr)) < 1e-9  # the strongest
    s.levels.broken = [ind.ProfileLevel(3, 501.5, 50.0, True, 501.5, 501.5, 0.5, at(9, 30))]
    assert s.find_setup(candle, candle, None).direction == -1


def test_the_profile_strategies_are_registered_day_trades():
    for name in ("sr-bounce", "sr-break"):
        s = strategies.STRATEGIES[name]()
        assert s.s.style == "day" and s.s.candle_minutes == 5


def _selling_climax() -> list[Bar]:
    """100 candles falling 0.30 each (a downtrend), then a wide candle on five times the volume
    to a new low that closes in its upper half (candle 100), then candles climbing 0.10 each."""
    out, price = [], 530.0
    for k in range(100):
        out.append(_candle(k, price, price + 0.02, price - 0.32, price - 0.30))
        price -= 0.30
    low = price - 1.5
    out.append(_candle(100, price, price + 0.02, low, low + 1.0, 5000.0))
    price = low + 1.0
    for k in range(101, 112):
        out.append(_candle(k, price, price + 0.12, price - 0.02, price + 0.10))
        price += 0.10
    return out


def test_wyckoff_confirms_a_selling_climax_only_once_it_holds():
    engine = ind.Wyckoff()
    seen = {}
    for k, bar in enumerate(_selling_climax()):
        engine.update(bar)
        for name in engine.events:
            seen.setdefault(name, k)
        if k == 100:  # the climax candle starts a campaign, not yet confirmed
            assert engine.s.phase == engine.A and engine.s.stop_side == engine.ACCUM
            assert "SC" not in engine.events
    # confirmed 3 candles on, once the low held and price came back up
    assert seen.get("SC") == 103
    assert abs(engine.s.climax_price - (530.0 - 0.30 * 100 - 1.5)) < 1e-9
    assert engine.entry is None


def test_wyckoff_trades_its_entry_with_the_stop_past_the_qualifying_swing():
    s = strategies.STRATEGIES["wyckoff"]()
    assert s.s.style == "day" and s.s.candle_minutes == 5
    for bar in _bars([500.0] * 20, spread=0.25):
        s.engine.update(bar)
    atr = s.engine.hist["a"][-1]
    candle = _candle(1, 500.0, 500.5, 499.9, 500.4)
    s.engine.entry = (1, ind.Wyckoff.ENTRY_TEST, 499.8)  # a long entry on a test of 499.80
    setup = s.find_setup(candle, candle, None)
    assert setup.direction == 1 and abs(setup.stop - (499.8 - 0.1 * atr)) < 1e-9
    s.engine.entry = (-1, ind.Wyckoff.ENTRY_LPS, 500.7)  # a short entry on an LPSY at 500.70
    setup = s.find_setup(candle, candle, None)
    assert setup.direction == -1 and abs(setup.stop - (500.7 + 0.1 * atr)) < 1e-9
    s.engine.entry = None
    assert s.find_setup(candle, candle, None) is None


def test_the_tradingview_ports_count_only_regular_hours_as_a_chart_does():
    for name, attr in (("exhaustion-13-strict", "count"), ("rolling-profile", "profile"),
                       ("sr-break", "levels"), ("wyckoff", "engine")):  # fmt: skip
        s = strategies.STRATEGIES[name]()
        s.ctx, s._day = None, at(9, 30).date()
        fed = []
        getattr(s, attr).update = lambda candle, *a, fed=fed, **k: fed.append(candle)
        s.observe(_candle(-2, 500.0, 500.1, 499.9, 500.0), None)  # 9:20, before the open
        assert fed == [] and not s.ready(None)
        s.observe(_candle(0, 500.0, 500.1, 499.9, 500.0), None)  # 9:30
        assert len(fed) == 1


def _random_walk(n: int, seed: int = 7) -> list[Bar]:
    import random

    rng, price, out = random.Random(seed), 500.0, []
    for k in range(n):
        o = price
        c = o + rng.gauss(0, 0.25)
        h, lo = max(o, c) + abs(rng.gauss(0, 0.1)), min(o, c) - abs(rng.gauss(0, 0.1))
        t = at(9, 30) + timedelta(minutes=k)
        out.append(
            Bar("SPY", t, t + timedelta(minutes=1), o, h, lo, c, 1000.0 * rng.uniform(0.5, 3))
        )
        price = c
    return out


def test_the_tuned_strategies_read_their_indicators_as_the_tuning_tester_did():
    from spy0dte import tradingview as tv
    from spy0dte import tv_tuning

    bars = _random_walk(1500)
    where = [(0, k) for k in range(len(bars))]
    tested = {
        "exhaustion-9-tuned": tv_tuning.demark(bars, where, look_back=3)["any-9"],
        "rolling-profile-tuned": tv_tuning.rolling(bars, where, 9, 120, 0.40, 7)["signal"],
        "sr-break-tuned": tv_tuning.levels(bars, where, 3, 300, 30, 0.25)["break"],
    }
    classes = {
        "exhaustion-9-tuned": tv.TunedNine,
        "rolling-profile-tuned": tv.TunedRolling,
        "sr-break-tuned": tv.TunedBreak,
    }
    for name, cls in classes.items():
        s = cls()
        mine = []
        for k, bar in enumerate(bars):
            s._feed(bar)
            if s._signal is not None:
                mine.append((k, s._signal[0], round(s._signal[1], 9)))
        theirs = [(sig.end, sig.choices[0][1], round(sig.choices[0][2], 9)) for sig in tested[name]]
        assert mine == theirs and len(mine) > 3, name


def test_lux_ema_cross_trades_the_9_21_cross_with_its_stop_at_1_5_atrs():
    """LuxAlgo's Universal Signal Backtester: a cross of the 9 EMA over the 21 (above now, at
    or below before) is a call; under, a put; the stop 1.5 of its own ATR(14) away."""
    from spy0dte import tradingview as tv

    s = strategies.STRATEGIES["lux-ema-cross"]()
    assert s.s.style == "day" and s.s.candle_minutes == 5 and s.s.stop_atr == 1.5
    closes = [100 - 0.1 * k for k in range(40)] + [96 + 0.3 * k for k in range(20)]
    closes += [101.7 - 0.4 * k for k in range(20)]
    fast, slow, crosses = ind.EMA(9), ind.EMA(21), []
    gap = None
    for i, bar in enumerate(_bars(closes)):
        f, w = fast.update(bar.close), slow.update(bar.close)
        if f is not None and w is not None:
            if gap is not None and (f - w > 0 >= gap or f - w < 0 <= gap):
                crosses.append((i, 1 if f > w else -1))
            gap = f - w
    assert [c[1] for c in crosses] == [1, -1]
    found = []
    for i, bar in enumerate(_bars(closes)):
        s._count(bar)
        if s.cross:
            found.append((i, s.cross))
            setup = s.find_setup(bar, bar, None)
            risk = (bar.close - setup.stop) * s.cross
            assert abs(risk - 1.5 * s.atr14.value) < 1e-9
    assert found == crosses
    assert isinstance(s, tv.LuxEmaCross)


def test_the_thermal_map_finds_the_busiest_band_as_the_script_loops_do():
    """BigBeluga's loops: 31 bands from the lowest low to the highest high of the last 300
    candles; a candle's volume goes to every band whose middle is under a band from its close."""
    import random

    rng, price, bars = random.Random(5), 500.0, []
    start = at(9, 30)
    for i in range(420):
        o, price = price, price + rng.gauss(0, 0.3)
        t = start + timedelta(minutes=5 * i)
        hi, lo = max(o, price) + rng.random() * 0.2, min(o, price) - rng.random() * 0.2
        bars.append(
            Bar("SPY", t, t + timedelta(minutes=5), o, hi, lo, price, rng.uniform(1e3, 5e3))
        )
    m = ind.ThermalMap()
    for i, bar in enumerate(bars):
        band = m.update(bar)
        if i < 299:
            assert band is None
            continue
        last = bars[i - 299 : i + 1]
        top, bottom = max(b.high for b in last), min(b.low for b in last)
        step = (top - bottom) / 31
        vols = []
        for k in range(31):
            mid = bottom + step * k + step / 2
            vols.append(sum(b.volume for b in last if abs(b.close - mid) < step))
        k = vols.index(max(vols))
        assert abs(band[0] - (bottom + step * k)) < 1e-9 and abs(band[1] - band[0] - step) < 1e-9
        assert abs(band[2] - vols[k]) < 1e-6


def test_the_thermal_rules_bounce_off_and_break_through_the_busiest_band():
    def candle(o, h, lo, c):
        return Bar("SPY", at(10, 0), at(10, 5), o, h, lo, c, 1000.0)

    bounce = strategies.STRATEGIES["thermal-bounce"]()
    brk = strategies.STRATEGIES["thermal-break"]()
    assert bounce.s.style == brk.s.style == "day"
    bottom, top, atr = 499.0, 499.5, 1.0
    # came down from above, reached the band's top, closed back above it: a call
    assert bounce._signal(candle(500.2, 500.3, 499.4, 500.1), 500.2, bottom, top, atr) == (
        1, 499.0 - 0.1)  # fmt: skip
    # came up from below, reached its bottom, closed back under: a put, stop above its top
    assert bounce._signal(candle(498.5, 499.2, 498.4, 498.6), 498.5, bottom, top, atr) == (
        -1, 499.5 + 0.1)  # fmt: skip
    assert bounce._signal(candle(500.2, 500.3, 499.6, 500.1), 500.2, bottom, top, atr) is None
    # a close more than a tenth of an ATR under its bottom, from at or above it: a put
    assert brk._signal(candle(499.2, 499.3, 498.7, 498.8), 499.2, bottom, top, atr) == (-1, 499.6)
    assert brk._signal(candle(499.2, 499.3, 498.9, 498.95), 499.2, bottom, top, atr) is None
    # and through its top from at or below it: a call, stop under its bottom
    assert brk._signal(candle(499.4, 499.8, 499.3, 499.7), 499.4, bottom, top, atr) == (1, 498.9)


def _swing_pocs_as_the_script_does(bars, length, atr_length):
    """BigBeluga's Swing Profile, read the script's way: series by bar index, `[1]` the bar
    before; the POC of each finished leg, by the bar it was finished on."""
    highs, lows = [b.high for b in bars], [b.low for b in bars]
    atr, sizes = ind.ATR(atr_length), []
    for b in bars:
        sizes.append(atr.update(b))
    hh = [max(highs[i - length + 1 : i + 1]) if i >= length - 1 else None for i in range(len(bars))]
    ll = [min(lows[i - length + 1 : i + 1]) if i >= length - 1 else None for i in range(len(bars))]
    down, out, hs, ls = False, {}, None, None
    for i in range(len(bars)):
        was = down
        if hh[i] is not None and highs[i] == hh[i]:
            down = True
        if ll[i] is not None and lows[i] == ll[i]:
            down = False
        if i and hh[i - 1] is not None and highs[i - 1] == hh[i - 1] and highs[i] < hh[i]:
            hs = (highs[i - 1], i - 1)
        if i and ll[i - 1] is not None and lows[i - 1] == ll[i - 1] and lows[i] > ll[i]:
            ls = (lows[i - 1], i - 1)
        if down != was and hs and ls and sizes[i]:
            count = int(abs(hs[0] - ls[0]) / (sizes[i] * 0.5))
            if count < 1:
                continue
            step, bottom = abs(hs[0] - ls[0]) / count, min(hs[0], ls[0])
            vols = [0.0] * count
            for j in range(min(hs[1], ls[1]), max(hs[1], ls[1]) + 1):
                for k in range(count):
                    if abs(bottom + k * step + step / 2 - bars[j].close) < step:
                        vols[k] += bars[j].volume
            k = vols.index(max(vols))
            out[i] = bottom + k * step + step / 2
    return out


def test_the_swing_profile_finishes_legs_and_their_pocs_as_the_script_does():
    import random

    rng, price, bars = random.Random(8), 500.0, []
    start = at(9, 30)
    for i in range(700):
        o, price = price, price + rng.gauss(0, 0.4)
        t = start + timedelta(minutes=5 * i)
        hi, lo = max(o, price) + rng.random() * 0.2, min(o, price) - rng.random() * 0.2
        bars.append(
            Bar("SPY", t, t + timedelta(minutes=5), o, hi, lo, price, rng.uniform(1e3, 5e3))
        )
    expected = _swing_pocs_as_the_script_does(bars, 20, 40)
    sp, mine = ind.SwingProfile(20, 40), {}
    for i, bar in enumerate(bars):
        if sp.update(bar) is not None:
            mine[i] = sp.new_poc
    assert len(expected) > 10
    assert mine.keys() == expected.keys()
    assert all(abs(mine[i] - expected[i]) < 1e-9 for i in mine)


def test_the_swing_poc_rules_bounce_off_and_break_through_it():
    def candle(o, h, lo, c):
        return Bar("SPY", at(10, 0), at(10, 5), o, h, lo, c, 1000.0)

    bounce = strategies.STRATEGIES["swing-poc-bounce"]()
    brk = strategies.STRATEGIES["swing-poc-break"]()
    assert bounce.s.style == brk.s.style == "day"
    poc, atr = 500.0, 1.0
    assert bounce._signal(candle(500.4, 500.5, 499.8, 500.3), 500.4, poc, atr) == (1, 499.7)
    assert bounce._signal(candle(499.6, 500.2, 499.5, 499.7), 499.6, poc, atr) == (-1, 500.3)
    assert bounce._signal(candle(500.4, 500.5, 500.1, 500.3), 500.4, poc, atr) is None
    bounce._traded.add(poc)  # a POC traded today isn't traded again
    assert bounce._signal(candle(500.4, 500.5, 499.8, 500.3), 500.4, poc, atr) is None
    assert brk._signal(candle(500.1, 500.2, 499.7, 499.8), 500.1, poc, atr) == (-1, 500.1)
    assert brk._signal(candle(500.1, 500.2, 499.8, 499.95), 500.1, poc, atr) is None
    assert brk._signal(candle(499.9, 500.4, 499.8, 500.3), 499.9, poc, atr) == (1, 499.9)


def _hl_bars(rows):
    """5-minute candles from (open, high, low, close) rows."""
    start = at(9, 30)
    return [Bar("SPY", start + timedelta(minutes=5 * i), start + timedelta(minutes=5 * (i + 1)),
                o, h, lo, c, 1000.0) for i, (o, h, lo, c) in enumerate(rows)]  # fmt: skip


def _zigzag(points, each=6):
    """Candles walking straight between `points`, `each` candles a leg (high/low 0.1 around)."""
    rows, prev = [], points[0]
    for p in points[1:]:
        for k in range(1, each + 1):
            c = prev + (p - prev) * k / each
            o = prev + (p - prev) * (k - 1) / each
            rows.append((o, max(o, c) + 0.1, min(o, c) - 0.1, c))
        prev = p
    return rows


def test_flux_structure_is_up_after_a_higher_high_and_a_higher_low():
    f = ind.FluxFrame()
    for b in _hl_bars(_zigzag([100, 104, 101, 106, 103, 108, 105])):
        f.update(b)
    # swings at 104.1 then 106.1 (higher highs) and 100.9 then 102.9 (higher lows)
    assert f.swing_high == pytest.approx(108.1) and f.swing_low == pytest.approx(102.9)
    assert f.structure == 1
    g = ind.FluxFrame()
    for b in _hl_bars(_zigzag([108, 104, 107, 102, 105, 100, 103])):
        g.update(b)
    assert g.structure == -1


def test_flux_finds_a_fair_value_gap_and_drops_it_once_traded_through():
    f = ind.FluxFrame()
    rows = [(100, 100.5, 99.5, 100), (100, 100.6, 99.8, 100.4),  # the 4th back: high 100.6
            (100.4, 102.5, 100.3, 102.4),  # rising, its low under the first's high
            (102.4, 102.8, 101.0, 102.6),  # low 101.0 above 100.6: a gap from 100.6 to 101.0
            (102.6, 102.9, 102.2, 102.7)]  # fmt: skip
    for b in _hl_bars(rows):
        f.update(b)
    assert f.fvgs and f.fvgs[0][:3] == [1, 101.0, 100.6] and f.fvg_dir == 1
    f.update(_hl_bars([(0, 0, 0, 0)] * 5 + [(102.7, 102.8, 100.5, 100.7)])[-1])
    assert f.fvgs == [] and f.fvg_dir == 0  # a low under 100.6: filled


def test_flux_makes_an_order_block_when_a_close_breaks_the_swing_high():
    f = ind.FluxFrame()
    rows = _zigzag([100, 104, 101], each=6) + [(101, 101.5, 100.9, 101.4)] * 5
    rows += [(101.4, 104.5, 101.3, 104.4)]  # closes above the swing high (104.1)
    for b in _hl_bars(rows):
        f.update(b)
    side, top, bottom, _ = f.obs[0]
    # the block is the candle with the lowest low since the swing high, the leg down's last
    lowest = min(r[2] for r in rows[6:])
    assert side == 1 and bottom == pytest.approx(lowest) and f.ob_dir == 1


def test_flux_swing_reading_and_the_bias_weights_are_the_scripts():
    f = ind.FluxFrame()
    f.swing_high, f.swing_low = 110.0, 100.0
    assert [f.swing_reading(c) for c in (99, 101, 105, 109, 111)] == [-1, 1, 0, -1, 1]
    from spy0dte import tradingview as tv

    assert tv.FLUX_WEIGHTS == {5: 1, 15: 2, 60: 2, 240: 2, "D": 3, "W": 4}
    assert sum(tv.FLUX_WEIGHTS.values()) * tv.FLUX_FACTORS == 56


def test_flux_builds_four_hour_candles_from_930_and_130():
    s = strategies.STRATEGIES["flux-bias"]()
    fed = []
    s.frames[240].update = lambda b: fed.append(
        (b.start.astimezone(ET).time(), b.end.astimezone(ET).time())
    )
    for b in _hl_bars([(100, 101, 99, 100)] * 78):  # 9:30 to 4:00
        s._higher(b)
    assert fed == [(time(9, 30), time(13, 30)), (time(13, 30), time(16, 0))]


def _channel_breakouts_as_the_script_does(bars):
    """AlgoAlpha's Breakout Channels read the script's way, series by bar: each bar's
    (bullish edge, bearish edge) breakouts."""
    import statistics

    n, out = len(bars), {}
    norm, vol, upper, lower = [None] * n, [None] * n, [None] * n, [None] * n
    since, boxes = None, []
    for i in range(n):
        if i >= 99:
            hh = max(b.high for b in bars[i - 99 : i + 1])
            ll = min(b.low for b in bars[i - 99 : i + 1])
            norm[i] = (bars[i].close - ll) / (hh - ll) if hh > ll else None
        w = norm[i - 13 : i + 1] if i >= 13 else []
        if len(w) == 14 and None not in w:
            vol[i] = statistics.pstdev(w)
        v = vol[i - 14 : i + 1] if i >= 14 else []
        if len(v) == 15 and None not in v:
            hi = max(k for k in range(15) if v[k] == max(v))
            lo = max(k for k in range(15) if v[k] == min(v))
            upper[i], lower[i] = hi / 14, lo / 14
        ok = i and None not in (upper[i], lower[i], upper[i - 1], lower[i - 1])
        if ok and lower[i] > upper[i] and lower[i - 1] <= upper[i - 1]:
            since = 0
        elif since is not None:
            since += 1
        duration = max(since or 0, 1)
        if ok and upper[i] > lower[i] and upper[i - 1] <= lower[i - 1] and duration > 10:
            h = max(b.high for b in bars[i - duration + 1 : i + 1])
            low = min(b.low for b in bars[i - duration + 1 : i + 1])
            if all(not (h > b[1] and low < b[0]) for b in boxes):
                boxes.insert(0, [h, low])
        mid, up, down, j = (bars[i].close + bars[i].open) / 2, None, None, 0
        while j < len(boxes):
            if mid > boxes[j][0]:
                up = boxes.pop(j)[0]
            elif mid < boxes[j][1]:
                down = boxes.pop(j)[1]
            j += 1
        if up is not None or down is not None:
            out[i] = (up, down)
    return out


def test_breakout_channels_break_where_the_script_does():
    import random

    rng, price, bars = random.Random(3), 500.0, []
    start = at(9, 30)
    for i in range(3000):
        size = 0.6 if (i // 150) % 2 else 0.1  # busy and quiet spells in turn
        o, price = price, price + rng.gauss(0, size)
        t = start + timedelta(minutes=5 * i)
        hi, lo = max(o, price) + rng.random() * size / 2, min(o, price) - rng.random() * size / 2
        bars.append(Bar("SPY", t, t + timedelta(minutes=5), o, hi, lo, price, 1000.0))
    expected = _channel_breakouts_as_the_script_does(bars)
    bc, mine = ind.BreakoutChannels(), {}
    for i, bar in enumerate(bars):
        bc.update(bar)
        if bc.up is not None or bc.down is not None:
            mine[i] = (bc.up, bc.down)
    assert len(expected) > 20
    assert mine == expected


def test_breakout_channels_trades_the_breakout_with_its_stop_inside_the_edge():
    s = strategies.STRATEGIES["breakout-channels"]()
    assert s.s.style == "day"

    class Atr:
        value = 1.0

    s.atr14 = Atr()
    bar = Bar("SPY", at(10, 0), at(10, 5), 100.5, 101.2, 100.4, 101.0, 1000.0)
    s.map.up, s.map.down = 100.0, None
    setup = s.find_setup(bar, bar, None)
    assert setup.direction == 1 and setup.stop == pytest.approx(99.9)
    s.map.up, s.map.down = None, 102.0
    setup = s.find_setup(bar, bar, None)
    assert setup.direction == -1 and setup.stop == pytest.approx(102.1)
    s.map.up, s.map.down = 100.0, 102.0  # both ways at once: no trade
    assert s.find_setup(bar, bar, None) is None


def test_flux_higher_candles_survive_a_half_day_and_a_gap():
    """A group the day's end left unfinished (a half day) is finished by the next morning's
    first candle, which starts the next group, not lost; and a gap in the minutes is no trouble."""
    from spy0dte import tradingview as tv

    def minutes(day: int, upto: int, skip=range(0)):
        start = at(9, 30) + timedelta(days=day)
        return [Bar("SPY", start + timedelta(minutes=m), start + timedelta(minutes=m + 1),
                    100, 101, 99, 100, 10.0) for m in range(upto) if m not in skip]  # fmt: skip

    g = tv.FluxGauge(1)
    fed = {60: [], 240: []}
    for tf in fed:
        g.frames[tf].update = lambda b, tf=tf: fed[tf].append(round(b.volume / 10))
    for b in minutes(0, 210) + minutes(1, 390, skip=range(30, 35)):  # 1 PM close; then a gap
        g.update(b)
    assert fed[60] == [60, 60, 60, 30, 55, 60, 60, 60, 60, 60, 30]
    assert fed[240] == [210, 235, 150]
    s = strategies.STRATEGIES["flux-bias"]()
    got = []
    s.frames[60].update = lambda b: got.append(round(b.volume / 10))
    for b in minutes(0, 210) + minutes(1, 390):
        if b.start.astimezone(ET).minute % 5 == 0:  # its 5-minute candles
            s._higher(Bar("SPY", b.start, b.start + timedelta(minutes=5), 100, 101, 99, 100, 50.0))
    assert got == [60, 60, 60, 30, 60, 60, 60, 60, 60, 60, 30]
