"""Moving the stop to break-even (breakeven.py, docs/BREAKEVEN.md): the shortcut that follows each
trade's minutes must make what the full engine makes trading the rule itself."""

import dataclasses
import json

import pytest
from test_giveback import FEES, _day, _Once

from spy0dte import breakeven, exits, giveback
from spy0dte.backtest import FreshEachDay, run_many


def _strategy(target, rule=breakeven.NONE):
    strategy = _Once()
    aim = exits.NO_TARGET if target is None else target
    strategy.s = dataclasses.replace(strategy.s, fixed_target_r=aim)
    return breakeven.with_rule(strategy, rule)


def _followed(events, rnd=breakeven.FIRST):
    noted: list = []
    (held,) = run_many(events, [FreshEachDay(lambda: giveback._recording(_strategy(None), noted))],
                       fees=FEES)  # fmt: skip
    ((_, way, made, _),) = giveback.followed(noted, held.trades, FEES.order_fees, breakeven.follow,
                                             rnd.columns())  # fmt: skip
    assert way == 1
    return dict(zip(rnd.columns(), made, strict=True))


@pytest.mark.parametrize("rnd", [breakeven.FIRST, breakeven.SOONER])
@pytest.mark.parametrize("late", [False, True])
def test_the_shortcut_makes_what_the_full_engine_makes(late, rnd):
    events = _day(late)
    for (target, rule), quick in _followed(events, rnd).items():
        (full,) = run_many(events, [FreshEachDay(lambda t=target, r=rule: _strategy(t, r))],
                           fees=FEES)  # fmt: skip
        assert quick == pytest.approx(full.net_pnl, abs=0.011), (target, rule)


def test_each_rule_goes_out_where_it_says():
    got = _followed(_day())  # up 2R to 652, then down through the entry to the stop
    as_is = got[(None, breakeven.NONE)]
    assert as_is < 0
    spy = [got[(None, r)] for r in (*breakeven.FIRST_SPY, breakeven.TRAIL_TO_EVEN)]
    # each out at the entry price, 650, on the way down
    assert len(set(spy)) == 1 and spy[0] > as_is
    assert spy[0] < 0  # SPY back at the entry isn't the option back at what was paid
    for rule in breakeven.OPTION_UP:  # the option's own break-even: out at about nothing
        assert spy[0] < got[(None, rule)] and abs(got[(None, rule)]) < 3


def test_the_rules_and_the_bar():
    judged = breakeven.pairs()
    assert len(judged) == breakeven.TRIED_HERE == 33 and breakeven.TRIED == 64
    assert (1.0, "break-even at half R") in judged and (1.0, "break-even at 1R") not in judged
    assert breakeven.spy_stop("break-even at half R", 650.4, 650, 1.0, 1) is None
    assert breakeven.spy_stop("break-even at half R", 650.5, 650, 1.0, 1) == 650
    assert breakeven.spy_stop("break-even at 2R", 648.0, 650, 1.0, -1) == 650
    assert breakeven.spy_stop(breakeven.TRAIL_TO_EVEN, 650.4, 650, 1.0, 1) == pytest.approx(649.4)
    assert breakeven.spy_stop(breakeven.TRAIL_TO_EVEN, 653.0, 650, 1.0, 1) == 650  # never past it
    assert breakeven.spy_stop("break-even at a tenth R", 650.1, 650, 1.0, 1) == 650
    assert breakeven.spy_stop("break-even at a quarter R", 650.2, 650, 1.0, 1) is None
    even = breakeven.even_price(1.00, 1, FEES.order_fees)
    assert 1.00 < even < 1.03  # what was paid, plus the fees in and out a share


def test_the_sooner_round_has_its_own_files_and_a_higher_bar():
    sooner = breakeven.SOONER
    assert len(sooner.pairs()) == 10 and sooner.tried == 74  # these 10 and the 64 before
    assert set(sooner.rules).isdisjoint(breakeven.RULES)
    assert sooner.folder != breakeven.FIRST.folder
    got = _followed(_day(), sooner)  # up 2R, back through the entry: out at the entry price
    first = _followed(_day())
    for rule in sooner.rules:
        assert got[(None, rule)] == first[(None, "break-even at half R")]


def test_only_strategies_whose_stop_stays_put():
    from spy0dte.strategies import STRATEGIES

    names = breakeven.buyers()
    assert names and set(names) <= set(giveback.buyers())
    assert not any(exits.own_stops(STRATEGIES[n]()) for n in names)


def test_the_check_is_never_run_twice(tmp_path):
    (tmp_path / breakeven.FOLDER).mkdir(parents=True)
    with pytest.raises(SystemExit):  # not through the full engine yet
        breakeven.check(tmp_path)
    (tmp_path / breakeven.EXPLORE_FILE).write_text(json.dumps({"comparisons": []}))
    (tmp_path / breakeven.FULL_FILE).write_text(json.dumps({"passed": []}))
    assert breakeven.check(tmp_path)["finalists"] == []
    with pytest.raises(SystemExit):
        breakeven.check(tmp_path)
    with pytest.raises(SystemExit):  # the sooner round's check is its own
        breakeven.check(tmp_path, rnd=breakeven.SOONER)
