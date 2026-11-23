"""Rules for keeping a trade's gain (giveback.py, docs/GIVEBACK.md): the shortcut that follows each
trade's minutes must make what the full engine makes trading the rule itself."""

import dataclasses
import json
from datetime import time, timedelta

import pytest
from conftest import TRADING_DAY, at

from spy0dte import exits, giveback
from spy0dte.backtest import FEE_MODELS, FreshEachDay, run_many
from spy0dte.models import Bar, Quote
from spy0dte.real_prices import SHOWN_AT
from spy0dte.recorder import LIVE_BAR_DELAY, occ_symbol
from spy0dte.strategy import OptionScalper, ScalperSettings, Setup

FEES = FEE_MODELS["tastytrade"]


class _Once(OptionScalper):
    """A call at 10:00, its stop $1 under SPY."""

    def __init__(self):
        super().__init__(ScalperSettings(first_entry=time(10), max_trades_per_day=1,
                                         max_hold=timedelta(hours=7)), "once")  # fmt: skip

    def ready(self, snap):
        return True

    def find_setup(self, prev, candle, snap):
        return Setup(1, candle.close - 1.0, candle.close + 100)


def _path(minute: int, late: bool = False) -> float:
    """SPY `minute`s after 9:30: flat at 650 to 10:00, up $0.05 a minute to 652 at 10:40 (2R),
    then down as fast to 649 at 11:40 (the stop). `late`: it stays at 652 until 3 PM and falls
    from there, so the bot's 3:45 flatten closes it at 649.75."""
    if minute <= 30:
        return 650.0
    if minute <= 70:
        return 650.0 + 0.05 * (minute - 30)
    if late:
        return 652.0 if minute <= 330 else 652.0 - 0.05 * (minute - 330)
    return 652.0 - 0.05 * (minute - 70)


def _day(late: bool = False):
    """The day as the real-price replay feeds it: each minute's candle a few seconds after it
    ends, SPY's price at its end, the options' quotes a second later and again after the
    candle."""
    events = []
    for k in range(380 if late else 140):
        start = at(9, 30) + timedelta(minutes=k)
        end = start + timedelta(minutes=1)
        before, price = _path(k, late), _path(k + 1, late)
        events.append(Bar("SPY", start, end, before, max(before, price), min(before, price),
                          price, 1000.0, available=end + LIVE_BAR_DELAY))  # fmt: skip
        events.append(Quote("SPY", end, price, price))
        for strike in range(647, 655):
            for right, value in (("C", price - strike), ("P", strike - price)):
                bid = round(max(0.05, 0.50 + 0.5 * value), 2)  # half as much as SPY
                for shown in SHOWN_AT:
                    events.append(Quote(occ_symbol(TRADING_DAY, right, strike), end + shown, bid,
                                        bid + 0.02))  # fmt: skip
    return sorted(events, key=lambda e: e.ts)


def _strategy(target, rule=giveback.NONE):
    strategy = _Once()
    aim = exits.NO_TARGET if target is None else target
    strategy.s = dataclasses.replace(strategy.s, fixed_target_r=aim)
    return giveback.with_rule(strategy, rule)


@pytest.mark.parametrize("late", [False, True])
def test_the_shortcut_makes_what_the_full_engine_makes(late):
    events = _day(late)
    noted: list = []
    (held,) = run_many(events, [FreshEachDay(lambda: giveback._recording(_strategy(None), noted))],
                       fees=FEES)  # fmt: skip
    ((_, way, made, best),) = giveback.followed(noted, held.trades, FEES.order_fees)
    assert way == 1
    for (target, rule), quick in zip(giveback.columns(), made, strict=True):
        runs = giveback._runs_of(target, rule)
        full = [run_many(events, [FreshEachDay(lambda t=t, r=r: _strategy(t, r))], fees=FEES)[0]
                for t, r in runs]  # fmt: skip
        assert quick == pytest.approx(sum(r.net_pnl for r in full) / len(full), abs=0.011), (
            target, rule)  # fmt: skip
    assert best > max(made) - 0.01  # nothing makes more than the best moment did


def test_each_rule_goes_out_where_it_says():
    events = _day()
    noted: list = []
    (held,) = run_many(events, [FreshEachDay(lambda: giveback._recording(_strategy(None), noted))],
                       fees=FEES)  # fmt: skip
    ((_, _, made, _),) = giveback.followed(noted, held.trades, FEES.order_fees)
    got = dict(zip(giveback.columns(), made, strict=True))
    as_is = got[(None, giveback.NONE)]
    assert as_is < 0  # up 2R, then down to its stop
    assert got[(1.0, giveback.NONE)] > 0 and got[(2.0, giveback.NONE)] > got[(1.0, giveback.NONE)]
    # out at the entry price, 651 (a risk behind 652), 651.5, and 651 again
    assert as_is < got[(None, "break-even at 1R")] < got[(None, "trailing 1R")]
    assert got[(None, "trailing 1R")] < got[(None, "trailing half R after 1R")]
    assert got[(None, "keep half of SPY's move")] == got[(None, "trailing 1R")]
    assert got[(None, "keep half of the option's gain")] > as_is
    assert got[(None, "out at 3 PM")] == as_is  # stopped out long before 3
    assert got[(None, "half off at 1R")] == pytest.approx(
        (got[(1.0, giveback.NONE)] + got[(None, "break-even at 1R")]) / 2, abs=0.01
    )


def test_a_rule_that_starts_at_1r_isnt_judged_on_a_1_to_1_trade():
    judged = giveback.pairs()
    assert len(judged) == giveback.TRIED == 31
    assert (1.0, "trailing 1R") in judged and (1.0, "break-even at 1R") not in judged
    assert giveback.rule_stop("break-even at 1R", 650.9, 650, 1.0, 1) is None
    assert giveback.rule_stop("break-even at 1R", 651.0, 650, 1.0, 1) == 650
    assert giveback.rule_stop("trailing 1R", 650.5, 650, 1.0, 1) == 649.5
    assert giveback.rule_stop("trailing half R after 1R", 648.0, 650, 1.0, -1) == 648.5
    assert giveback.rule_stop("keep half of SPY's move", 653.0, 650, 1.0, 1) == 651.5


def test_the_check_is_never_run_twice(tmp_path):
    (tmp_path / giveback.FOLDER).mkdir(parents=True)
    (tmp_path / giveback.CHECK_FILE).write_text("{}")
    with pytest.raises(SystemExit):
        giveback.check(tmp_path)


def test_the_check_takes_only_finalists_that_passed_the_full_engine(tmp_path, monkeypatch):
    (tmp_path / giveback.FOLDER).mkdir(parents=True)
    finalist = {"target": "1.5:1", "rule": "out at 3 PM", "finalist": True}
    (tmp_path / giveback.EXPLORE_FILE).write_text(json.dumps({"comparisons": [finalist]}))
    with pytest.raises(SystemExit):  # not through the full engine yet
        giveback.check(tmp_path)
    (tmp_path / giveback.FULL_FILE).write_text(json.dumps({"passed": []}))
    monkeypatch.setattr(giveback, "_engine_days", lambda *a: pytest.fail("nothing to replay"))
    found = giveback.check(tmp_path)
    assert found["finalists"] == [] and found["passed"] == []
    assert (tmp_path / giveback.CHECK_FILE).exists()  # and it's never run again
