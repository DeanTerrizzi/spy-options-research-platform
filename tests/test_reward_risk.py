"""Reward : risk and trailing stops, asked of the minute history (reward_risk.py)."""

import json
import random
from datetime import date, datetime, timedelta

import numpy as np
import pytest

from spy0dte import history as h
from spy0dte import reward_risk as rr
from spy0dte.models import ET, Bar
from spy0dte.research import Rules, Signal

DAY = date(2025, 3, 4)
OPEN = datetime(2025, 3, 4, 9, 30, tzinfo=ET)
FLATTEN = datetime(2025, 3, 4, 15, 45, tzinfo=ET).timestamp()
EXPIRES = datetime(2025, 3, 4, 16, 0, tzinfo=ET).timestamp()


def rules(hold=30.0, trail=0.0, cooldown=2.0, max_trades=5):
    return Rules(hold_minutes=hold, trail_r=trail, cooldown_minutes=cooldown,
                 max_trades=max_trades, strike_offset=0, max_spread=0.05, entry_slippage=0.02,
                 entry_timeout=10, min_reward_to_cost=0.0, est_delta=0.5,
                 est_fees=1.25)  # fmt: skip


def walk(seed, minutes=390, start=600.0):
    """A random day of minute candles."""
    rng = random.Random(seed)
    bars, price = [], start
    for k in range(minutes):
        t = OPEN + timedelta(minutes=k)
        o = price
        c = o + rng.gauss(0, 0.25)
        hi, lo = max(o, c) + abs(rng.gauss(0, 0.12)), min(o, c) - abs(rng.gauss(0, 0.12))
        if rng.random() < 0.03:  # a gap now and then
            o = o + rng.choice((-1, 1)) * rng.uniform(0.3, 0.8)
            hi, lo = max(hi, o), min(lo, o)
        bars.append(Bar("SPY", t, t + timedelta(minutes=1), o, hi, lo, c, 100.0))
        price = c
    return bars


def arrays(bars):
    return (np.array([b.end.timestamp() for b in bars]),
            np.array([[b.open, b.high, b.low, b.close] for b in bars]))  # fmt: skip


@pytest.mark.parametrize("seed", range(8))
def test_an_entry_is_followed_as_the_candle_test_follows_it(seed):
    """The strategy's own exits here are the candle test's, candle for candle: the stop before
    the target, a gap through the stop, the trailing stop moving after each candle."""
    bars = walk(seed)
    ends, prices = arrays(bars)
    rng = random.Random(100 + seed)
    for _ in range(60):
        k = rng.randrange(5, 370)
        t = bars[k].end.timestamp() + 5
        way = rng.choice((1, -1))
        spot = bars[k].close
        risk = rng.uniform(0.2, 1.5)
        target_r = rng.choice((0.5, 1.0, 2.0, 3.0))
        s = [t, way, spot, spot - way * risk, spot + way * risk * target_r]
        r = rules(hold=rng.choice((10.0, 30.0, 120.0, 360.0)), trail=rng.choice((0.0, 1.0, 1.5)))
        mine = rr.After(s, ends, prices, FLATTEN, r.hold_minutes)
        theirs = h.follow(Signal(*s), bars, r, FLATTEN)
        if theirs is None:
            assert not mine.ok
            continue
        move, out = mine.exit(mine.own_target, r.trail_r)
        assert move == pytest.approx(theirs.move, abs=1e-9) and out == theirs.exit_time


def test_targets_and_trailing_stops():
    """SPY rises 3 risks, falls back 2, rises again: each exit leaves where it should."""
    path = [600.0, 601.0, 602.0, 603.0, 602.0, 601.0, 602.0, 604.0, 604.0, 604.0]
    bars = [Bar("SPY", OPEN + timedelta(minutes=k), OPEN + timedelta(minutes=k + 1), p, p, p, p, 1)
            for k, p in enumerate(path)]  # fmt: skip
    ends, prices = arrays(bars)
    s = [OPEN.timestamp() + 5, 1, 600.0, 599.0, 602.0]  # 1R is a dollar; its own target 2:1
    a = rr.After(s, ends, prices, FLATTEN, 60)
    assert a.exit(1.0, 0.0)[0] == 1.0  # the 1:1 target, the first minute
    assert a.exit(3.0, 0.0)[0] == 3.0
    assert a.exit(None, 0.0)[0] == 4.0  # no target, no trail: held to the last candle
    assert a.exit(None, 1.0)[0] == 2.0  # trailing 1R: out at 603 - 1 = 602
    assert a.exit(None, 1.5)[0] == 1.0  # 1.5R: the stop at 601.50, jumped: out at 601
    assert a.exit(a.own_target, 0.0)[0] == 2.0


def test_an_entry_held_to_other_time_limits():
    """Held all day it rides to the 3:45 flatten; an hour's limit ends it an hour in."""
    path = [600.0 + 0.01 * k for k in range(380)]  # a slow climb, never 1R a candle
    bars = [Bar("SPY", OPEN + timedelta(minutes=k), OPEN + timedelta(minutes=k + 1), p, p, p, p, 1)
            for k, p in enumerate(path)]  # fmt: skip
    ends, prices = arrays(bars)
    s = [OPEN.timestamp() + 65, 1, 600.0, 599.0, 610.0]  # in at 9:31, 1R a dollar, a far target
    a = rr.After(s, ends, prices, FLATTEN, 10)
    assert a.exit(None, 0.0)[1] == (OPEN + timedelta(minutes=11)).timestamp()  # its own 10 min
    hour = a.exit(None, 0.0, a.limit_for(60))
    assert hour[1] == (OPEN + timedelta(minutes=61)).timestamp()
    move, out = a.exit(None, 0.0, a.limit_for(None))
    assert out == FLATTEN and move == pytest.approx(path[374] - 600.0)


def test_each_exit_has_a_plain_name():
    assert rr.label(rr.AS_IS) == "its own exits"
    assert rr.label(rr.EXITS.index((2.0, 1.0, rr.OWN))) == "2:1, trailing 1R"
    assert rr.label(rr.ALL_DAY) == "no target, all day"
    assert rr.label(rr.EXITS.index((rr.OWN, rr.OWN, 30))) == "its own target, out after 30 minutes"
    assert rr.label(rr.EXITS.index((rr.OWN, rr.OWN, 60))) == "its own target, out after an hour"
    assert rr.label(rr.EXITS.index((None, rr.OWN, 120))) == "no target, out after 2 hours"
    assert rr.label(rr.EXITS.index((None, rr.OWN, rr.OWN))) == "no target, its own time limit"
    assert rr.label(rr.EXITS.index((None, 0.0, rr.OWN))) == "no target"
    assert len(set(map(rr.label, range(rr.AS_IS + 1)))) == rr.AS_IS + 1  # each its own


def test_an_option_is_priced_by_the_time_of_day():
    flat = [1.0] * len(rr.CHECKS)
    up = rr.option_gain(600.0, 1, 2.0, OPEN.timestamp() + 3600, OPEN.timestamp() + 4800,
                        EXPIRES, 0.15, flat)  # fmt: skip
    down = rr.option_gain(600.0, -1, 2.0, OPEN.timestamp() + 3600, OPEN.timestamp() + 4800,
                          EXPIRES, 0.15, flat)  # fmt: skip
    assert up > 50 and down > 50  # a $2 move the trade's way, call or put
    held = rr.option_gain(600.0, 1, 0.0, OPEN.timestamp() + 3600, FLATTEN, EXPIRES, 0.15, flat)
    assert held < -40  # nothing moved: the day's time decay
    dearer_late = [1.0] * (len(rr.CHECKS) - 4) + [1.5] * 4
    assert rr.option_gain(600.0, 1, 0.0, OPEN.timestamp() + 3600, FLATTEN, EXPIRES, 0.15,
                          dearer_late) > held  # fmt: skip


def _quotes(tmp_path, day, rows):
    lines = ["ts,symbol,bid,ask"] + [f"{t.isoformat()},{s},{b},{a}" for t, s, b, a in rows]
    path = tmp_path / "quotes" / f"{day}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")


def test_the_curve_is_measured_from_the_recorded_options(tmp_path):
    """At-the-money 0DTE options priced at VIX1D's own volatility read as 1 throughout."""
    from spy0dte.options import black_scholes

    vix1d = 16.0
    rows = []
    for m in range(0, 391, 5):
        t = OPEN + timedelta(minutes=m)
        years = (390 - m) / rr.YEAR_MINUTES
        call = black_scholes(600.0, 600, years, vix1d / 100, "C") if years else 0.0
        put = black_scholes(600.0, 600, years, vix1d / 100, "P") if years else 0.0
        call, put = round(call, 4), round(put, 4)
        rows += [(t, "SPY", 599.99, 600.01), (t, "SPY250304C00600000", call, call),
                 (t, "SPY250304P00600000", put, put)]  # fmt: skip
    _quotes(tmp_path, DAY, rows)
    found = rr.day_curve(tmp_path, DAY, vix1d)
    assert len(found) == len(rr.CHECKS)
    assert all(r == pytest.approx(1.0, abs=0.02) for r in found)


def _kept(tmp_path, stamp, days, names, results):
    folder = tmp_path / rr.FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    for day, res in zip(days, results, strict=True):
        np.savez_compressed(folder / f"{day}.npz", names=np.array(names), results=res,
                            stamp=np.array(stamp))  # fmt: skip


def test_the_years_add_up_by_style_and_the_walk_chooses_from_the_past(tmp_path, monkeypatch):
    """A scalp whose 1R trailing stops gain $10 a day over no trailing stop, every day, and
    whose 3:1 target beats its own exits by $5 a trade, but it isn't chosen: only a reward : risk
    held to the close is (its 3:1 there: $3 a trade). The day trade's no target held there is."""
    monkeypatch.setattr(rr, "FIRST_TEST", 5)
    monkeypatch.setattr(rr, "REFIT_DAYS", 5)
    monkeypatch.setattr(rr, "MIN_TRADES", 2)
    monkeypatch.setattr(rr, "_drag", lambda data_dir: 0.0)
    days = [date(2025, 1, 2) + timedelta(days=k) for k in range(20)]
    names = ["vwap-trend", "noise-area"]  # a scalp and a day trade
    results = []
    for _ in days:
        res = np.zeros((2, rr.AS_IS + 1, rr.PARTS))
        res[:, :, rr.TRADES] = 2
        res[:, :, rr.GAIN] = 2 * h.COST  # every exit breaks even after costs...
        for target in rr.TARGETS:
            res[0, rr.EXITS.index((target, 1.0, rr.OWN)), rr.GAIN] += 10  # ...but the scalp's
        res[0, rr.EXITS.index((3.0, 1.0, rr.OWN)), rr.GAIN] += 10  # trailing, its 3:1 the most
        res[1, rr.ALL_DAY, rr.GAIN] += 4  # and the day trade's held all day: $2 a trade more
        res[0, rr.EXITS.index((3.0, 0.0, None)), rr.GAIN] += 6  # the scalp's 3:1 to the close,
        res[1, rr.EXITS.index((None, 0.0, None)), rr.GAIN] += 4  # the day trade's no target
        results.append(res)
    _kept(tmp_path, "test-stamp", days, names, results)
    measured = {"days": 0, "checks": list(rr.CHECKS), "ratios": [1.0] * len(rr.CHECKS)}
    found = rr.summary(tmp_path, "test-stamp", measured)
    assert found["days"] == 20 and found["strategies"] == 2
    scalps = next(g for g in found["groups"] if g["name"] == "scalp")
    one, loose = scalps["trailing"]
    assert one["trail"] == 1.0 and one["per_day"] == 12.0 and one["verdict"] == "helps"
    assert loose["per_day"] == 0.0 and loose["verdict"] == "unclear"
    assert scalps["cells"][rr.EXITS.index((3.0, 1.0, rr.OWN))] == 10.0 and scalps["as_is"] == 0.0
    row = next(r for r in found["rows"] if r["name"] == "vwap-trend")
    assert row["best"]["label"] == "3:1, trailing 1R" and row["best"]["per_trade"] == 10.0
    assert row["walk"]["days"] == 15 and row["walk"]["per_day"] == 6.0  # its 3:1 to the close
    assert found["walk"]["verdict"] == "helps" and found["walk"]["per_day"] == 10.0  # both
    fair = found["walk"]["fair"]  # as many trades every day here: the same
    assert fair["per_day"] == 10.0 and found["walk"]["trades"] == found["walk"]["trades_own"]
    assert "fewer trades" not in found["said"]
    assert "beat its own exits by $10.00 a day, beyond luck" in found["said"]
    day = next(g for g in found["groups"] if g["name"] == "day")
    assert day["trailing"][0]["verdict"] == "unclear"  # nothing to tell apart
    held = next(x for x in day["holds"] if x["exit"] == rr.ALL_DAY)
    assert held["per_trade"] == 2.0 and held["per_day"] == 4.0 and held["verdict"] == "helps"
    assert all(x["verdict"] == "unclear" for x in day["holds"] if x["exit"] != rr.ALL_DAY)
    noise = next(r for r in found["rows"] if r["name"] == "noise-area")
    assert noise["all_day"]["per_day"] == 4.0 and noise["all_day"]["label"] == "no target, all day"
    assert "holding all day with no target helped (+$2.00 a trade, against +$0.00" in found["said"]
    assert "With the chosen exits they made +$10.00 a day, against +$0.00 with" in found["said"]
    json.dumps(found)  # it's kept as JSON


def test_nothing_followed_yet(tmp_path, monkeypatch):
    flat = {"days": 0, "checks": list(rr.CHECKS), "ratios": [1.0] * len(rr.CHECKS)}
    monkeypatch.setattr(rr, "curve", lambda data_dir: flat)
    found = rr.update(tmp_path, log=lambda _: None, processes=1)
    assert found["days"] == 0 and found["rows"] == []
    assert rr.headline(found) == "Reward : risk and trailing stops: no day followed yet."
    assert rr.load(tmp_path) == found


def test_an_exit_that_only_trades_less_is_found_out(tmp_path, monkeypatch):
    """Its own exits lose $1 a trade four times a day; held all day, one trade loses $2. All
    day loses less each day, but trade for trade it's worse: set against as many of its own
    trades, it hurts."""
    monkeypatch.setattr(rr, "FIRST_TEST", 5)
    monkeypatch.setattr(rr, "REFIT_DAYS", 5)
    monkeypatch.setattr(rr, "MIN_TRADES", 2)
    monkeypatch.setattr(rr, "_drag", lambda data_dir: 0.0)
    days = [date(2025, 1, 2) + timedelta(days=k) for k in range(20)]
    results = []
    for _ in days:
        res = np.zeros((1, rr.AS_IS + 1, rr.PARTS))
        res[0, :, rr.TRADES] = 4
        res[0, :, rr.GAIN] = 4 * h.COST - 8  # every other exit: $2 a trade lost
        res[0, rr.AS_IS] = (4 * h.COST - 4, 4, 0)  # its own: $1 a trade lost
        res[0, rr.ALL_DAY] = (h.COST - 2, 1, 0)  # all day: one trade, $2 lost
        res[0, rr.EXITS.index((None, 0.0, None))] = (h.COST - 2, 1, 0)  # and to the close
        results.append(res)
    _kept(tmp_path, "test-stamp", days, ["vwap-trend"], results)
    measured = {"days": 0, "checks": list(rr.CHECKS), "ratios": [1.0] * len(rr.CHECKS)}
    w = rr.summary(tmp_path, "test-stamp", measured)["walk"]
    assert w["per_day"] == 2.0 and w["verdict"] == "helps"  # -2 a day against -4
    assert w["trades"] == 15 and w["trades_own"] == 60
    assert w["fair"]["per_day"] == -1.0 and w["fair"]["verdict"] == "hurts"  # -2 against -1
    found = rr.summary(tmp_path, "test-stamp", measured)
    said = rr.verdict(found)
    assert (
        "It made 75% fewer trades; against as many of their own, −$1.00 a day: beyond luck." in said
    )
    assert "Both lost: −$2.00 a day with the chosen exits, −$4.00 with their own" in said
    # ...and held all day, set against as many of its own trades too: worse, not better
    scalps = next(g for g in found["groups"] if g["name"] == "scalp")
    held = next(x for x in scalps["holds"] if x["exit"] == rr.ALL_DAY)
    assert held["per_day"] == -1.0 and held["verdict"] == "hurts"
    assert found["rows"][0]["all_day"]["per_day"] == -1.0


def test_the_next_exits_are_chosen_from_the_days_before_their_block():
    n = rr.FIRST_TEST + 30
    days = [date(2023, 1, 2) + timedelta(days=i) for i in range(n)]
    net = np.zeros((n, 2, rr.AS_IS + 1))
    trades = np.ones_like(net)
    start = rr.FIRST_TEST + rr.REFIT_DAYS  # the block the days after the last kept one are in
    three, none = rr.EXITS.index((3.0, 0.0, None)), rr.EXITS.index((None, 0.0, None))
    net[:start, 0, three] = 1.0  # "a": 3:1 to the close the best ratio before that block
    net[:start, 0, 5] = 2.0  # ...exit 5 better, but it isn't a ratio alone (a trailing stop)
    net[start:, 0, none] = 100.0  # ...no target only after its start, which it can't see
    trades[5:, 1] = 0  # "b": too few trades for any exit
    found = rr.upcoming(["a", "b"], days, net, trades)
    assert (found["days"], found["last"]) == (start, str(days[start - 1]))
    a = found["exits"]["a"]
    assert (a["label"], (a["target"], a["trail"], a["hold"])) == ("3:1, held to the close",
                                                                 (3.0, 0.0, None))  # fmt: skip
    assert (a["per_trade"], a["own_per_trade"]) == (1.0, 0.0)
    b = found["exits"]["b"]  # the common 2:1
    assert b["label"] == "2:1, held to the close" and (b["target"], b["hold"]) == (2.0, None)
    assert rr.upcoming(["a"], days[:10], net[:10], trades[:10]) is None  # before the first choice


def test_each_strategy_chooses_a_reward_to_risk_held_to_the_close():
    assert [rr.label(c) for c in rr.CHOSEN_AMONG] == [
        "1:1, held to the close", "1.5:1, held to the close", "2:1, held to the close",
        "3:1, held to the close", "no target, held to the close"]  # fmt: skip
    assert all(rr.EXITS[c][1:] == (0.0, None) for c in rr.CHOSEN_AMONG)  # no trailing, no clock
    assert rr.EXITS[rr.FALLBACK] == (2.0, 0.0, None)
    assert len({rr.label(c) for c in range(rr.AS_IS + 1)}) == rr.AS_IS + 1  # each named apart
