"""Targets, stops and time stops (exit_choices.py, docs/EXIT-CHOICES.md): the shortcut that follows
each trade through the day's events under every exit must make what the full engine makes trading
that exit itself."""

import json
from datetime import timedelta

import numpy as np
import pytest
from conftest import TRADING_DAY, at
from test_giveback import FEES, _Once

from spy0dte import breakeven
from spy0dte import exit_choices as xc
from spy0dte.backtest import FreshEachDay, run_many
from spy0dte.models import Bar, Quote
from spy0dte.news import EconomicEvent
from spy0dte.real_prices import SHOWN_AT
from spy0dte.recorder import LIVE_BAR_DELAY, occ_symbol

NEWS = [EconomicEvent(at(13, 0), "Something big", "high")]  # trading pauses 12:55 to 1:10


def _dip_then_run(minute: int) -> float:
    """SPY `minute`s after 9:30: 650 to 10:15, down $0.05 a minute to 648.75 at 10:40 (through
    the stop at 649 a call bought at 10:00 has), up as fast to 653.75 at 12:20, flat to 3:30,
    then down to 653 at the close's flatten."""
    if minute <= 45:
        return 650.0
    if minute <= 70:
        return 650.0 - 0.05 * (minute - 45)
    if minute <= 170:
        return 648.75 + 0.05 * (minute - 70)
    if minute <= 360:
        return 653.75
    return 653.75 - 0.05 * (minute - 360)


def _up_then_late_fall(minute: int) -> float:
    """giveback's late day: up to 652 by 10:40, flat to 3 PM, then down through the flatten."""
    if minute <= 30:
        return 650.0
    if minute <= 70:
        return 650.0 + 0.05 * (minute - 30)
    return 652.0 if minute <= 330 else 652.0 - 0.05 * (minute - 330)


def _day(path, minutes: int = 385):
    """As the real-price replay feeds a day: each minute's candle a few seconds after it ends,
    SPY's price at its end, and the options' quotes after it, the first showing only when it
    changed. A call's bid moves half as much as SPY."""
    events, sent = [], {}
    first, after = SHOWN_AT
    for k in range(minutes):
        start = at(9, 30) + timedelta(minutes=k)
        end = start + timedelta(minutes=1)
        before, price = path(k), path(k + 1)
        events.append(Bar("SPY", start, end, before, max(before, price), min(before, price),
                          price, 1000.0, available=end + LIVE_BAR_DELAY))  # fmt: skip
        events.append(Quote("SPY", end, price, price))
        for strike in range(645, 657):
            for right, value in (("C", price - strike), ("P", strike - price)):
                symbol = occ_symbol(TRADING_DAY, right, strike)
                bid = round(max(0.05, 0.50 + 0.5 * value), 2)
                if sent.get(symbol) != bid:
                    events.append(Quote(symbol, end + first, bid, bid + 0.02))
                    sent[symbol] = bid
                events.append(Quote(symbol, end + after, bid, bid + 0.02))
    return sorted(events, key=lambda e: e.ts)


def _shortcut(events, news=()) -> dict:
    found = xc.followed_day(events, ["once"], lambda n: lambda: xc.with_exit(_Once(), xc.RECORDED),
                            {"fees": FEES, "news": list(news)}, FEES.order_fees)  # fmt: skip
    assert found["mismatched"] == 0  # its own exit is the engine's
    (row,) = found["made"]
    return dict(zip(xc.EXITS, row, strict=True))


def _full(events, exit, news=()) -> float:
    (result,) = run_many(events, [FreshEachDay(lambda: xc.with_exit(_Once(), exit))], fees=FEES,
                         news=list(news))  # fmt: skip
    return result.net_pnl


SOME = sorted(
    {(t, s, xc.NO_TIME) for t in xc.TARGETS for s in ("1x", "2x")}
    | {(xc.NO_TARGET, s, xc.NO_TIME) for s in xc.STOPS}
    | {(xc.NO_TARGET, s, f) for f in xc.TIMES for s in ("1x", "2x")}
    | {("+30%", "-25%", "15 min"), ("2R", "0.5x", "30 min"), ("1R", "1.5x", "60 min"),
       ("+50%", "2x", "120 min"), ("0.5R", "-50%", xc.NO_TIME), ("3R", "0.75x", "15 min")}
)  # fmt: skip


@pytest.mark.parametrize(
    ("path", "news", "exits"),
    [(_dip_then_run, (), SOME), (_dip_then_run, NEWS, SOME[::3]),
     (_up_then_late_fall, (), SOME[::3])],
)  # fmt: skip
def test_the_shortcut_makes_what_the_full_engine_makes(path, news, exits):
    events = _day(path)
    quick = _shortcut(events, news)
    for exit in exits:
        assert quick[exit] == pytest.approx(_full(events, exit, news), abs=0.011), exit


def test_each_exit_goes_out_where_it_says():
    got = _shortcut(_day(_dip_then_run))
    own = got[xc.RECORDED]  # stopped at 649 on the dip
    assert own < 0
    wide = got[(xc.NO_TARGET, "2x", xc.NO_TIME)]  # past the dip, held to the flatten at 653
    assert wide > 100
    assert got[(xc.NO_TARGET, "1x", "15 min")] > own  # out flat at 10:15, before the dip
    assert got[(xc.NO_TARGET, "1x", "120 min")] == own  # the stop came first
    assert got[(xc.NO_TARGET, "2x", "120 min")] == wide  # ahead at noon: left alone
    assert got[(xc.NO_TARGET, "-25%", xc.NO_TIME)] > own  # out on the option's loss, sooner
    assert 0 < got[("+30%", "2x", xc.NO_TIME)] < got[("+100%", "2x", xc.NO_TIME)] < wide
    paused = _shortcut(_day(_dip_then_run), NEWS)[(xc.NO_TARGET, "2x", xc.NO_TIME)]
    assert paused > wide  # the news pause sold it at 653.75, before the late fall


def test_the_exits_and_the_bar():
    assert len(xc.EXITS) == 350 and len(set(xc.EXITS)) == 350
    assert xc.TRIED_HERE == 24 and xc.TRIED == 98
    assert xc.settings_for(xc.RECORDED) == {"fixed_target_r": 100.0, "stop_scale": 1.0,
                                            "trail_r": 0.0}  # fmt: skip
    assert xc.settings_for(("2R", "0.5x", "none"))["fixed_target_r"] == 4.0  # 2 of its own risks
    both = xc.settings_for(("+30%", "-25%", "30 min"))
    assert both["premium_target"] == 0.30 and both["premium_stop"] == 0.25
    assert both["stop_scale"] == 1.0
    assert xc.column(("stop", "2x"), "1.5R") == xc.INDEX[("1.5R", "2x", "none")]
    assert len(xc.candidates("all three", "1R")) == 350
    assert xc.describe(("+30%", "-25%", "30 min")) == (
        "option +30% target, option -25% stop, 30 min time stop"
    )


def test_only_option_buyers_whose_stop_stays_put():
    names = xc.buyers()
    assert len(names) == 94 and "lotto-breakout" not in names
    assert set(names) <= set(breakeven.buyers())


def test_each_strategy_chooses_from_the_days_before_only():
    days, good, bad = 120, 1, 0
    totals = np.zeros((days, 1, 2))
    totals[:63, 0, good] = 10.0  # the better exit before the first choice
    totals[63:84, 0, bad] = 1000.0  # then the other, but only on days already chosen for
    counts = np.ones((days, 1), dtype=int)
    choice = xc.walk_choices(totals, counts, [[bad, good]], np.array([bad]))
    assert (choice[:63, 0] == bad).all()  # as now, until the first choice
    assert (choice[63:84, 0] == good).all()  # chosen on days 0-62: blind to 63-83's
    assert (choice[84:105, 0] == bad).all()  # chosen again, with 63-83 now before it
    few = xc.walk_choices(totals, np.zeros((days, 1), dtype=int), [[bad, good]], np.array([bad]))
    assert (few == bad).all()  # too few trades to choose from


def test_judging_sets_each_against_as_traded_now():
    rng = np.random.default_rng(0)
    now = {"a": "2R", "b": xc.NO_TARGET}
    days = []
    for d in range(100):
        made = rng.normal(0, 30, (4, len(xc.EXITS)))
        made[:, xc.INDEX[("0.5R", "1x", "none")]] = made[:, xc.INDEX[("2R", "1x", "none")]] + 50
        days.append({"day": f"2023-01-{d:03d}", "move": 0.01 + d / 1e4, "names": ["a", "b"],
                     "who": np.array([0, 0, 1, 1]), "made": made, "mismatched": 0})  # fmt: skip
    found = xc.judge(days, now)
    by = {c["comparison"]: c for c in found["comparisons"]}
    assert len(by) == 24 and found["tried"] == 98
    assert by["target | 2R"]["changed"] == 200  # b's trades; a trades 2R now
    walk = by["walk | all three"]
    assert walk["days"] == 100 - xc.FIRST_CHOICE  # judged from its first choice on
    assert found["strategy_rows"][0]["name"] == "a"


def test_a_day_kept_and_read_back(tmp_path, monkeypatch):
    monkeypatch.setattr(xc, "version", lambda: "v1")
    found = {"day": "2023-01-03", "source": "test", "move": 0.01, "names": ["a"], "mismatched": 0,
             "who": np.array([0], dtype=np.int16), "minute": np.array([30], dtype=np.int16),
             "pnl": np.array([-12.5]), "made": np.full((1, len(xc.EXITS)), 3.25)}  # fmt: skip
    xc._save(tmp_path / "d.npz", found)
    back = xc._load(tmp_path / "d.npz", "v1")
    assert back["names"] == ["a"] and back["made"].shape == (1, 350) and back["made"][0, 7] == 3.25
    assert xc._load(tmp_path / "d.npz", "v2") is None  # changed code: replayed again


def test_the_check_is_never_run_twice(tmp_path):
    (tmp_path / xc.FOLDER).mkdir(parents=True)
    with pytest.raises(SystemExit):  # not through the full engine yet
        xc.check(tmp_path)
    (tmp_path / xc.EXPLORE_FILE).write_text(json.dumps({"comparisons": [], "as_now": {}}))
    (tmp_path / xc.FULL_FILE).write_text(json.dumps({"passed": []}))
    assert xc.check(tmp_path)["finalists"] == []
    with pytest.raises(SystemExit):
        xc.check(tmp_path)
