import json
from datetime import timedelta
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import TRADING_DAY, at

from spy0dte import strike_ladder as sl
from spy0dte.models import Quote
from spy0dte.options import black_scholes

SPOT, VOL = 650.0, 0.15


class Guard:
    def close_at(self, day):
        return at(16, 0, day=day)


def _market(now, spread=0.02, strikes=range(640, 661)):
    """Same-day calls and puts priced at one volatility, `spread` wide, at `now`."""
    years = (at(16, 0) - now).total_seconds() / (365 * 24 * 3600)
    options, quotes = {}, {}
    for k in strikes:
        for right in "CP":
            symbol = f"SPY260928{right}{k * 1000:08d}"
            mid = black_scholes(SPOT, k, years, VOL, right)
            options[symbol] = (right, float(k))
            quotes[symbol] = Quote(
                symbol, now, round(mid - spread / 2, 4), round(mid + spread / 2, 4)
            )
    ctx = SimpleNamespace(now=now, guard=Guard(), quote=quotes.get)
    return options, ctx


def _strategy(options, max_spread=0.05):
    return SimpleNamespace(_options=options, s=SimpleNamespace(max_spread=max_spread))


def test_it_buys_the_option_whose_delta_is_nearest_the_target():
    options, ctx = _market(at(10, 0))
    strategy = _strategy(options)
    for target in sl.TARGETS:
        for right in "CP":
            symbol, delta, ask = sl.pick(strategy, right, SPOT, ctx, target)
            assert abs(delta - target) <= sl.TOLERANCE and ask == ctx.quote(symbol).ask
            strike = options[symbol][1]
            further_out = strike > SPOT if right == "C" else strike < SPOT
            assert further_out == (target < 0.5)  # a low delta is out of the money


def test_no_option_near_the_target_or_too_wide_is_no_entry():
    options, ctx = _market(at(10, 0), strikes=range(650, 653))  # at the money and above
    assert sl.pick(_strategy(options), "C", SPOT, ctx, 0.70) is None  # no call deep enough
    options, ctx = _market(at(10, 0), spread=0.10)
    assert sl.pick(_strategy(options), "C", SPOT, ctx, 0.40) is None  # over max_spread


def test_the_wrapper_replaces_the_pick_and_notes_each_one():
    from spy0dte.strategies import STRATEGIES

    options, ctx = _market(at(11, 0))
    strategy = STRATEGIES["vwap-pullback"]()
    own = strategy._pick_option(  # as it picks today: nearest the money, empty without options
        "C", SPOT, ctx
    )
    assert own is None
    strategy._options = dict(options)
    as_is = sl.with_delta(STRATEGIES["vwap-pullback"](), None)
    as_is._options = dict(options)
    nearest = as_is._pick_option("C", SPOT, ctx)
    assert options[nearest][1] == SPOT and abs(as_is._ladder[0][0] - 0.5) < 0.05
    deep = sl.with_delta(STRATEGIES["vwap-pullback"](), 0.70)
    deep._options = dict(options)
    symbol = deep._pick_option("P", SPOT, ctx)
    assert options[symbol][1] > SPOT and abs(deep._ladder[0][0] - 0.70) <= 0.10
    deep._options = {}
    assert deep._pick_option("P", SPOT, ctx) is None and deep._ladder[-1] is None


def _days(n=80, gain=15.0):
    """Two strategies; each delta's trades made `gain` times its distance from 0.5 more a day."""
    rng = np.random.default_rng(0)
    days = []
    for i in range(n):
        base = float(rng.normal(-20, 30))
        runs = {sl._key(None): [[2, base, 1, 40.0, base - 40.0, base, 0.0], [0] * 7]}
        picks = {sl._key(None): [2, 1.0, 3.0, 0]}
        for t in sl.TARGETS:
            mine = base + gain * (t - 0.5) * 10 + float(rng.normal(0, 3))
            runs[sl._key(t)] = [[2, mine, 1, 30.0, mine - 30.0, mine, 0.0], [0] * 7]
            picks[sl._key(t)] = [2, 2 * t, 4.0, 1]
        day = TRADING_DAY + timedelta(days=i)
        days.append({"day": str(day), "names": ["a", "b"], "range": 0.01 + i / 1e4,
                     "runs": runs, "picks": picks})  # fmt: skip
    return days


def test_each_delta_is_judged_against_as_they_are_by_day():
    found = sl.judge(_days())
    assert found["tried"] == 16 and [t["target"] for t in found["targets"]] == list(sl.TARGETS)
    low, _, _, high = found["targets"]
    assert high["per_day"] == pytest.approx(30, abs=2) and high["finalist"]
    assert low["verdict"] == "hurts" and not low["finalist"]
    assert high["described"]["average_delta"] == 0.7 and high["described"]["picks"] == 160
    assert high["described"]["skipped_for_no_option"] == 80
    assert found["as_they_are"]["average_delta"] == 0.5 and high["strategies_better"] == 1


def test_the_check_runs_once_and_the_explore_isnt_redone_after_it(tmp_path):
    path = tmp_path / sl.CHECK_FILE
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({}))
    with pytest.raises(SystemExit, match="never run again"):
        sl.check(tmp_path)
    with pytest.raises(SystemExit, match="never redone"):
        sl.explore(tmp_path)


def test_the_days_are_the_plans():
    assert sl.CHECK[1] < sl.SEEN[0] and sl.EXPLORE[1] < sl.CHECK[0]
    assert sl.words({"finalists": [], "passed": []}).startswith("No delta was a finalist")
