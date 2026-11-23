"""Every pair of indicators (pair_combos.py, docs/PAIR-COMBOS.md)."""

import json

import pytest

from spy0dte import exits
from spy0dte import pair_combos as pc


def test_every_pair_the_years_can_feed():
    assert len(pc.USED) == 20 and not set(pc.NOT_IN_THE_YEARS) & set(pc.USED)
    assert len(pc.PAIRS) == 190 == len(set(pc.PAIRS))
    assert len(pc.versions()) == 380 and pc.TRIED == 930


def test_each_version_trades_its_exit():
    two, held = pc.maker(("macd", "rsi"), "2:1")(), pc.maker(("macd", "rsi"), "no target")()
    assert two.s.indicators == ("macd", "rsi") and two.s.fixed_target_r == 2.0
    assert held.s.fixed_target_r == exits.NO_TARGET
    assert two.s.max_hold == held.s.max_hold == exits.ALL_DAY and two.s.trail_r == 0.0


def test_judged_by_day():
    names = ["a 2:1", "b 2:1"]
    days = [{"day": f"2023-01-{d:02d}", "names": names,
             "trades": [[0, 10, 20, 50.0], [1, 10, 20, -5.0]]} for d in range(1, 41)]  # fmt: skip
    found = pc.judge(days, 2, names, {"2023-01-01": 0.05}, 0.04)
    a, b = found["strategies"]
    assert a["name"] == "a 2:1" and a["net"] == 2000 and a["makes money"]
    assert not b["makes money"] and found["finalists"] == ["a 2:1"]
    assert a["big_days"] == 50 and a["ordinary_days"] == 0  # a day without a size: neither


def test_the_check_is_never_run_twice(tmp_path, monkeypatch):
    from spy0dte import real_prices

    monkeypatch.setattr(real_prices, "days_to_replay", lambda data_dir, first, last: [])
    (tmp_path / pc.FOLDER).mkdir(parents=True)
    (tmp_path / pc.EXPLORE_FILE).write_text(json.dumps({"finalists": []}))
    assert pc.check(tmp_path)["passed"] == []
    with pytest.raises(SystemExit):
        pc.check(tmp_path)
