"""Once a day (once_a_day.py, docs/ONCE-A-DAY.md): a strategy's first trade of the day is what it
trades at max_trades_per_day = 1, and only first trades are judged."""

import dataclasses
import json
from datetime import time, timedelta

import pytest
from test_exit_choices import _day
from test_giveback import FEES

from spy0dte import once_a_day as oad
from spy0dte.strategy import OptionScalper, ScalperSettings, Setup


class _Often(OptionScalper):
    """A call on every candle it may enter on from 10:00, its stop and target $0.50 from SPY."""

    def __init__(self):
        super().__init__(ScalperSettings(first_entry=time(10), max_trades_per_day=6,
                                         max_hold=timedelta(hours=7)), "often")  # fmt: skip

    def ready(self, snap):
        return True

    def find_setup(self, prev, candle, snap):
        return Setup(1, candle.close - 0.5, candle.close + 0.5)


def _zigzag(minute: int) -> float:
    """SPY up and down $1 every 20 minutes around 650, all day."""
    step = minute % 40
    return 650.0 + (0.05 * step if step <= 20 else 0.05 * (40 - step))


def _once():
    strategy = _Often()
    strategy.s = dataclasses.replace(strategy.s, max_trades_per_day=1)  # as exits.maker sets it
    return strategy


CONTEXT = {"fees": FEES, "news": []}


def test_the_first_trade_is_the_once_a_day_trade():
    events = _day(_zigzag)
    (found,) = oad.trades_of(events, [_Often], CONTEXT)
    assert len(found) >= 3  # several trades a day as it is
    assert [t[0] for t in found] == sorted(t[0] for t in found)  # in the order they opened
    assert oad.once_off(events, [_once], CONTEXT, [found]) == 0  # at 1 a day: the first alone
    wrong = [[(found[0][0], found[0][1], found[0][2] + 1.0)]]
    assert oad.once_off(events, [_once], CONTEXT, wrong) == 1  # and a difference is counted


def _days():
    return [
        {"day": "2023-01-03", "names": ["a", "b"], "checked": 2, "mismatched": 0,
         "trades": [[0, 0, 10, 50.0], [0, 20, 30, -10.0]]},
        {"day": "2023-01-04", "names": ["a", "b"],
         "trades": [[0, 5, 6, -20.0], [1, 3, 4, 30.0], [1, 40, 50, 10.0]]},
    ]  # fmt: skip


def test_only_first_trades_are_judged():
    found = oad.judge(_days(), ["a", "b"], tried=2)
    rows = {r["name"]: r for r in found["strategies"]}
    assert rows["a"]["trades"] == 2 and rows["a"]["net"] == 30.0
    assert rows["a"]["trades_as_now"] == 3 and rows["a"]["net_as_now"] == 20.0
    assert rows["b"]["trades"] == 1 and rows["b"]["net"] == 30.0 and rows["b"]["first_at"] == "9:33"
    together = found["together"]
    assert together["net"] == 60.0 and together["net_as_now"] == 60.0
    assert together["against_random"]["per_day"] == 20.0  # 50 against 20; 0; 30 against 20
    assert found["self_check"] == {"days": 1, "strategy_days": 2, "mismatched": 0}


def test_a_finalist_by_its_first_trades_alone():
    days = []
    for d in range(120):
        first = 20.0 + (d % 5)  # its first trade always wins
        days.append({"day": f"2023-{d:03d}", "names": ["a"],
                     "trades": [[0, 15, 60, first], [0, 90, 120, -200.0]]})  # fmt: skip
    found = oad.judge(days, ["a"], tried=550)
    (row,) = found["strategies"]
    assert row["makes money"] and found["finalists"] == ["a"]
    assert row["net_as_now"] < 0  # as it trades now, it loses


def test_a_day_kept_and_read_back(tmp_path, monkeypatch):
    path = tmp_path / "d.json"
    path.write_text(json.dumps({"version": "v1", "asked": ["a", "b"], "names": ["a"],
                                "trades": []}))  # fmt: skip
    assert oad._load(path, "v1", ["a"]) is not None
    assert oad._load(path, "v1", ["a", "c"]) is None  # not asked for c: replayed again
    assert oad._load(path, "v2", ["a"]) is None  # changed code: replayed again


def test_the_days_and_the_bar():
    assert oad.EXPLORE[1] < oad.CHECK[0] and oad.CHECK[0].year == 2025
    assert oad.BEFORE == 434  # with the 116 tried here, 550


def test_the_check_is_never_run_twice(tmp_path):
    (tmp_path / oad.FOLDER).mkdir(parents=True)
    with pytest.raises(SystemExit):  # nothing explored yet
        oad.check(tmp_path)
    (tmp_path / oad.EXPLORE_FILE).write_text(json.dumps({"finalists": [], "exits": {}}))
    assert oad.check(tmp_path)["finalists"] == []
    with pytest.raises(SystemExit):
        oad.check(tmp_path)


def test_the_group_by_its_rule():
    row = {"net": 10.0, "net_as_now": -5.0}
    explored = {"strategies": [
        {"name": "a"} | row,
        {"name": "b", "net": 10.0, "net_as_now": 10.0},  # the same as now: not more
        {"name": "c", "net": -1.0, "net_as_now": -9.0},  # loses less, but loses
        {"name": "deans-strategy"} | row,  # chosen on those days
        {"name": "rolling-profile-pairs-day"} | row,  # chosen on those days too
    ]}  # fmt: skip
    assert oad.group_names(explored) == ["a"]


def test_the_group_judged_by_day():
    days = []
    for d in range(120):
        days.append({"day": f"{2025 + d // 60}-{d:03d}", "names": ["a", "b", "z"],
                     "trades": [[0, 15, 60, 20.0 + d % 5], [0, 90, 120, -200.0],
                                [1, 10, 20, 5.0], [2, 10, 20, -999.0]]})  # fmt: skip
    found = oad.judge_group(days, ["a", "b"])  # z isn't in the group
    group = found["group"]
    assert group["makes money"] and group["beats as now"]  # the -200 trades skipped
    assert found["together"]["once"]["per_day"] == 27.0  # 22 on average and 5
    assert group["years"] == {"2025": 1620.0, "2026": 1620.0}
    assert group["drawdown"] == 0.0 and group["drawdown_as_now"] > 0
    losing = [d | {"trades": [[0, 15, 60, -1.0 - n % 3]]} for n, d in enumerate(days)]
    assert not oad.judge_group(losing, ["a"])["group"]["makes money"]


def test_the_group_check_is_never_run_twice(tmp_path, monkeypatch):
    (tmp_path / oad.FOLDER).mkdir(parents=True)
    with pytest.raises(SystemExit):  # nothing explored yet
        oad.group_check(tmp_path)
    explored = {"strategies": [{"name": "a", "net": 1.0, "net_as_now": 0.0}], "exits": {}}
    (tmp_path / oad.EXPLORE_FILE).write_text(json.dumps(explored))
    monkeypatch.setattr(oad, "record", lambda *a, **k: 0)
    monkeypatch.setattr(oad, "kept_days", lambda *a, **k: [])
    assert oad.group_check(tmp_path)["names"] == ["a"]
    with pytest.raises(SystemExit):
        oad.group_check(tmp_path)
