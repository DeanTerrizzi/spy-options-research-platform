import numpy as np
import pytest
from conftest import at

from spy0dte import book_filter as bf
from spy0dte import order_book as ob

CALL, PUT = "SPY261127C00726000", "SPY261127P00726000"
CALL2, PUT2 = "SPY261127C00727000", "SPY261127P00725000"


def test_a_trade_has_the_way_it_wins():
    assert bf.way_of(CALL, credit=False) == 1 and bf.way_of(PUT, credit=False) == -1
    assert bf.way_of(f"{PUT}/{PUT2}", credit=True) == 1  # a put spread sold wins as SPY holds
    assert bf.way_of(f"{CALL}/{CALL2}", credit=True) == -1
    assert bf.way_of(f"{CALL}/{CALL2}", credit=False) == 1  # a call spread bought
    assert bf.way_of(f"{PUT}/{PUT2}/{CALL}/{CALL2}", credit=True) == 0  # a condor: no way
    assert bf.way_of("SPY", credit=False) == 0


def test_following_skips_what_the_book_leans_against_and_fading_what_it_leans_with():
    assert bf.skipped(-0.2, 1, follow=True, at_least=0) and not bf.skipped(0.2, 1, True, 0)
    assert bf.skipped(0.2, 1, follow=False, at_least=0) and not bf.skipped(-0.2, 1, False, 0)
    assert bf.skipped(0.2, -1, follow=True, at_least=0)  # buyers leaning against a put
    assert not bf.skipped(-0.05, 1, follow=True, at_least=0.1)  # a lean, not a clear one
    assert bf.skipped(-0.15, 1, follow=True, at_least=0.1)
    assert not bf.skipped(-0.5, 0, True, 0) and not bf.skipped(float("nan"), 1, True, 0)


def _day(seed=0):
    rng = np.random.default_rng(seed)
    s = {}
    for k in range(ob.LEVELS):
        s[f"bid_sz_{k:02d}"] = rng.integers(1, 500, ob.SESSION).astype(float)
        s[f"ask_sz_{k:02d}"] = rng.integers(1, 500, ob.SESSION).astype(float)
    for name in ("cancelled_ask", "cancelled_bid", "traded_bid", "traded_ask"):
        s[name] = rng.integers(0, 100, ob.SESSION).astype(float)
    return s


def test_a_trades_reading_comes_from_the_five_minutes_before_its_minute():
    s = _day()
    first = bf.minute_readings(s)
    m = 60  # 10:30
    later = {k: v.copy() for k, v in s.items()}
    for name in later:
        later[name][m * 60 :] = 9999  # from the trade's own minute on
    second = bf.minute_readings(later)
    for name in ob.READINGS:
        assert first[name][m] == pytest.approx(second[name][m])
        assert first[name][m + 1] != pytest.approx(second[name][m + 1])
        assert np.isnan(first[name][: bf.EARLIEST]).all()


def test_the_clear_lean_is_the_middle_size_of_the_days_before():
    days = [np.array([0.1, -0.3]) for _ in range(bf.USUAL_LEAST - 1)]
    assert bf.usual({"top": days}, "top") is None
    days.append(np.array([np.nan, 0.2]))
    assert bf.usual({"top": days}, "top") == pytest.approx(0.2)


def _judged_days(n=40, against_loses=True):
    rng = np.random.default_rng(1)
    days = []
    for i in range(n):
        trades = []
        for j in range(20):
            lean = rng.choice([-0.3, 0.3])
            way = int(rng.choice([-1, 1]))
            pnl = float(rng.normal(-30 if (lean * way < 0) == against_loses else 30, 5))
            reading = {r: lean for r in ob.READINGS}
            trades.append((f"s{j % 3}", 30 + j, way, pnl, reading))
        days.append({"day": f"d{i:02d}", "range": 0.01 + i / 1000,
                     "usual": {r: 0.1 for r in ob.READINGS}, "trades": trades})  # fmt: skip
    return days


def test_a_filter_is_judged_against_skipping_as_many_at_random():
    found = {(t["reading"], t["way"], t["lean"]): t for t in bf.judge(_judged_days())["tests"]}
    assert found[("top", "follow", "any")]["per_day"] > 0
    assert found[("top", "follow", "any")]["finalist"]
    assert found[("top", "fade", "any")]["per_day"] < 0
    assert found[("top", "fade", "any")]["verdict"] == "hurts"
    assert bf.TRIED == 35 and len(bf.TESTS) == 20


class _Strategy:
    def __init__(self):
        self.entered = []

    def _enter(self, setup, candle, snap, ctx):
        self.entered.append(setup.direction)


class _Setup:
    def __init__(self, direction):
        self.direction = direction


class _Ctx:
    def __init__(self, now):
        self.now = now


def test_the_full_engines_filter_stops_an_entry_the_book_leans_against():
    depth = np.full(ob.SESSION // 60, np.nan)
    depth[35] = -0.4  # 10:05: sellers clearly ahead over the 5 minutes before
    s = bf.with_filter(_Strategy(), {"depth": depth}, "depth", follow=True, at_least=0.1)
    now = _Ctx(at(10, 5, 1))
    for direction in (1, -1, 0):  # a call, a put, a condor
        s._enter(_Setup(direction), None, None, now)
    s._enter(_Setup(1), None, None, _Ctx(at(10, 6, 1)))  # no reading: never skipped
    assert s.entered == [-1, 0, 1]
