from datetime import time, timedelta

from conftest import TRADING_DAY
from test_more_strategies import random_day

from spy0dte.backtest import FreshEachDay, run_many
from spy0dte.custom import Spec, build, check, load, save
from spy0dte.models import parse_option_symbol


def test_a_spec_becomes_a_confluence_strategy_with_its_settings():
    spec = Spec("my-puts", ["ema", "vwap"], candle_minutes=3, direction=-1, hours="morning",
                target_r=3, stop_scale=0.5, max_hold_minutes=90, trail_r=1)  # fmt: skip
    s = build(spec)
    assert s.name == "my-puts" and s.s.indicators == ("ema", "vwap")
    assert s.s.candle_minutes == 3 and s.s.direction_only == -1 and s.s.fixed_target_r == 3
    assert s.s.max_hold == timedelta(minutes=90) and s.s.style == "day"
    assert s.s.last_entry == time(15, 0)  # a day trade may enter after 2 PM
    assert s.s.entry_windows and s.s.trail_r == 1 and s.s.stop_scale == 0.5


def test_puts_only_really_means_puts_only():
    events = random_day(seed=7) + random_day(seed=8, day=TRADING_DAY.replace(day=29))
    both = Spec("my-both", ["ema", "vwap"])
    puts = Spec("my-puts", ["ema", "vwap"], direction=-1)
    results = run_many(
        events, [FreshEachDay(lambda: build(both)), FreshEachDay(lambda: build(puts))]
    )
    rights = [{parse_option_symbol(t.symbol)[1] for t in r.trades} for r in results]
    assert rights[0] == {"C", "P"} and rights[1] == {"P"}


def test_checks_and_saving(tmp_path):
    assert check(Spec("my-ok", ["rsi"])) == []
    problems = check(Spec("bad name", ["nope"], candle_minutes=2), taken={"bad name"})
    assert len(problems) == 4  # the name (twice), the indicator, the candles
    save(tmp_path, [Spec("my-ok", ["rsi"], description="mine")])
    assert load(tmp_path) == [Spec("my-ok", ["rsi"], description="mine")]
