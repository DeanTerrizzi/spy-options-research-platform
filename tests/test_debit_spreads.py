import json

import numpy as np
import pytest

from spy0dte import debit_spreads as ds


def _days(n=80, gain=15.0):
    """Two strategies; each width's trades made `gain` more a day than as they are."""
    rng = np.random.default_rng(0)
    days = []
    for i in range(n):
        base = float(rng.normal(-20, 30))
        runs = {ds._key(ds.AS_THEY_ARE): [[2, base, 1, 40.0, base - 40.0], [0, 0.0, 0, 0.0, 0.0]]}
        for w in ds.WIDTHS:
            mine = base + gain * w + float(rng.normal(0, 3))
            runs[ds._key(w)] = [[2, mine, 1, 30.0, mine - 30.0], [0, 0.0, 0, 0.0, 0.0]]
        days.append({"day": f"2024-{1 + i // 28:02d}-{1 + i % 28:02d}", "names": ["a", "b"],
                     "range": 0.01 + i / 1e4, "runs": runs})  # fmt: skip
    return days


def test_each_width_is_judged_against_as_they_are_by_day():
    found = ds.judge(_days())
    assert found["tried"] == 5 and [w["width"] for w in found["widths"]] == [1.0, 2.0, 3.0]
    one = found["widths"][0]
    assert one["per_day"] == pytest.approx(15, abs=1.5) and one["finalist"]
    assert one["strategies_better"] == 1 and one["strategies_worse"] == 0  # b never traded
    assert found["as_they_are"]["trades"] == 160 and one["described"]["average_win"] == 30.0
    worse = ds.judge(_days(gain=-15.0))["widths"][2]
    assert worse["verdict"] == "hurts" and not worse["finalist"]


def test_the_keys_name_the_width():
    assert ds._key(0.0) == "as they are" and ds._key(2.0) == "$2"


def test_the_check_runs_once(tmp_path):
    path = tmp_path / ds.CHECK_FILE
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({}))
    with pytest.raises(SystemExit, match="never run again"):
        ds.check(tmp_path)


def test_the_explore_is_never_redone_once_checked(tmp_path):
    path = tmp_path / ds.CHECK_FILE
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"finalists": [], "passed": []}))
    with pytest.raises(SystemExit, match="never redone"):
        ds.explore(tmp_path)
