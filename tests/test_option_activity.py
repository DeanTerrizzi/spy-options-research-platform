"""The strategies that read the options market's own activity (option_activity.py)."""

from types import SimpleNamespace

from conftest import TRADING_DAY, at

from spy0dte import option_activity as oa
from spy0dte.flows import OptionFlows
from spy0dte.models import Bar
from spy0dte.recorder import occ_symbol


def book(minute, rows):
    """A snapshot at 9:`minute` (or later hours as (hour, minute)) of (right, strike, the day's
    volume so far, implied volatility)."""
    when = at(*minute) if isinstance(minute, tuple) else at(9, minute)
    return [
        {"ts": when.isoformat(), "symbol": occ_symbol(TRADING_DAY, right, strike),
         "volume": str(volume), "open_interest": "1000", "gamma": "0.1", "iv": str(iv)}
        for right, strike, volume, iv in rows
    ]  # fmt: skip


def candle(start, open_, high, low, close):
    return Bar("SPY", start, start.replace(minute=start.minute + 1), open_, high, low, close, 1000)


def test_out_of_the_money_volume_and_its_bursts():
    flows = OptionFlows(
        book((10, 20), [("C", 651, 1000, 0.2), ("C", 652, 1000, 0.2), ("C", 655, 9000, 0.2),
                        ("P", 649, 1000, 0.2), ("C", 649, 7000, 0.2)])
        + book((10, 30), [("C", 651, 3500, 0.2), ("C", 652, 3500, 0.2), ("C", 655, 9000, 0.2),
                          ("P", 649, 1200, 0.2), ("C", 649, 7000, 0.2)])
    )  # fmt: skip
    later = at(10, 31, 30)  # (a snapshot counts from a minute after its time)
    snap = flows.latest(later)
    assert oa.otm_volume(snap, 650.0, "C", 3.0) == 7000  # 651 and 652, not 655 or 649
    assert oa.otm_volume(snap, 650.0, "P", 3.0) == 1200
    # By 10:21:30, 2,000 calls in 51.5 minutes: 388 a 10 minutes. Then 5,000 in 10: 12.9 times
    assert round(oa.burst(flows, later, 650.0, "C", oa.SurgeSettings().window, 3.0), 2) == 12.88
    assert (
        round(oa.burst(flows, later, 650.0, "P", oa.SurgeSettings().window, 3.0), 2) == 1.03
    )  # the usual pace
    assert oa.burst(flows, at(9, 35), 650.0, "C", oa.SurgeSettings().window, 3.0) is None


def test_the_price_of_protection():
    snap = OptionFlows(book((10, 0), [("P", 647, 0, 0.25), ("C", 653, 0, 0.18),
                                     ("C", 660, 0, 0.30)])).latest(at(10, 1, 30))  # fmt: skip
    assert round(oa.skew(snap, 650.0, 3.0), 3) == 0.07  # the put 7 points dearer
    assert oa.skew(snap, 640.0, 3.0) is None  # no put near 637


def _strategy(kind, flows):
    strategy = kind()
    strategy.ctx = SimpleNamespace(flows=flows)
    return strategy


def test_a_burst_of_call_buying_with_spy_breaking_up_is_followed():
    flows = OptionFlows(
        book((10, 20), [("C", 651, 2000, 0.2), ("P", 649, 2000, 0.2)])
        + book((10, 30), [("C", 651, 7000, 0.2), ("P", 649, 2400, 0.2)])
    )
    strategy = _strategy(oa.OptionVolumeSurge, flows)
    prev = candle(at(10, 30), 650.0, 650.2, 649.9, 650.1)
    up = candle(at(10, 31), 650.1, 650.6, 650.1, 650.5)
    snap = SimpleNamespace(vwap=649.8)
    assert strategy.signal(prev, up, snap) == 1
    assert strategy.signal(prev, up, SimpleNamespace(vwap=651.0)) == 0  # under VWAP: no
    flat = candle(at(10, 31), 650.1, 650.15, 650.0, 650.1)
    assert strategy.signal(prev, flat, snap) == 0  # SPY hasn't broken out
    # Both sides bought alike is no lead
    both = OptionFlows(
        book((10, 20), [("C", 651, 2000, 0.2), ("P", 649, 2000, 0.2)])
        + book((10, 30), [("C", 651, 7000, 0.2), ("P", 649, 7000, 0.2)])
    )
    assert _strategy(oa.OptionVolumeSurge, both).signal(prev, up, snap) == 0
    assert _strategy(oa.OptionVolumeSurge, None).signal(prev, up, snap) == 0


def test_a_fearful_crowd_with_spy_holding_up_is_faded():
    fearful = OptionFlows(book((10, 0), [("P", 649, 3000, 0.2), ("C", 651, 2000, 0.2)]))
    calm = OptionFlows(book((10, 0), [("P", 649, 2000, 0.2), ("C", 651, 2000, 0.2)]))
    prev = candle(at(10, 40), 650.4, 650.5, 650.1, 650.2)
    turn = candle(at(10, 41), 650.2, 650.8, 650.2, 650.7)
    snap = SimpleNamespace(vwap=650.0)
    assert _strategy(oa.PutCallFade, fearful).signal(prev, turn, snap) == 1
    assert _strategy(oa.PutCallFade, calm).signal(prev, turn, snap) == 0
    assert _strategy(oa.PutCallFade, fearful).signal(prev, turn, SimpleNamespace(vwap=651)) == 0


def test_protection_bought_while_spy_stands_still_is_a_put():
    flows = OptionFlows(
        book((10, 30), [("P", 647, 0, 0.20), ("C", 653, 0, 0.18)])
        + book((11, 0), [("P", 647, 0, 0.25), ("C", 653, 0, 0.18)])  # 3 points dearer, and more
    )
    strategy = _strategy(oa.SkewShift, flows)
    snap = SimpleNamespace(vwap=650.5, atr=0.6)
    then = candle(at(10, 31), 650.2, 650.3, 650.1, 650.2)
    strategy.watch(then, snap)
    prev = candle(at(11, 1), 650.3, 650.4, 650.1, 650.3)
    down = candle(at(11, 2), 650.3, 650.3, 649.8, 649.9)
    assert strategy.signal(prev, down, snap) == -1
    # SPY moved meanwhile: the strikes' own place changed their prices, so no
    moved = _strategy(oa.SkewShift, flows)
    moved.watch(candle(at(10, 31), 651.2, 651.3, 651.1, 651.2), snap)
    assert moved.signal(prev, down, snap) == 0
    # No reading half an hour back: nothing
    fresh = _strategy(oa.SkewShift, flows)
    assert fresh.signal(prev, down, snap) == 0


def test_they_are_listed_and_kept_out_of_the_candle_years():
    from spy0dte import history
    from spy0dte.app.server import FAMILIES
    from spy0dte.strategies import STRATEGIES, style_of

    for name in ("option-volume-surge", "put-call-fade", "skew-shift"):
        assert (
            name in STRATEGIES and history.left_out(name) == "reads the options' volume and prices"
        )
    assert style_of("skew-shift") == "day" and style_of("put-call-fade") == "scalp"
    assert FAMILIES["option_activity"] == "Options activity"
