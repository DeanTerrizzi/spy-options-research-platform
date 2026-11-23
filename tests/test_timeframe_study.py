import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from spy0dte import timeframe_study as ts


def test_flagged_against_the_rest_counts_a_cluster_together():
    rng = np.random.default_rng(1)
    values = rng.normal(0, 1, 400)
    flagged = np.arange(400) % 4 == 0
    alone = ts.compare(values, flagged, np.arange(400))
    assert alone["n_flagged"] == 100 and alone["p"] > 0.01
    shifted = values + np.where(flagged, 1.0, 0.0)
    assert ts.compare(shifted, flagged, np.arange(400))["p"] < 1e-6
    # the same values in a few big clusters: too few to judge
    few = ts.compare(shifted, flagged, np.arange(400) // 50)
    assert few["p"] == 1.0 and few["clusters"] < ts.MIN_CLUSTERS


def test_clusters_that_move_together_widen_the_doubt():
    rng = np.random.default_rng(2)
    month = np.repeat(np.arange(40), 20)
    level = rng.normal(0, 1, 40)[month]  # each month's days alike
    values = level + rng.normal(0, 0.1, len(month))
    flagged = month % 2 == 0
    alone = ts.compare(values, flagged, np.arange(len(values)))["p"]
    together = ts.compare(values, flagged, month)["p"]
    assert together > alone


def test_a_session_sees_the_day_week_and_month_before_only():
    days = pd.DataFrame({
        "day": ["2026-10-29", "2026-10-30", "2026-11-02", "2026-11-03", "2026-11-04"],
        "open": [10.0, 11, 12, 13, 14], "high": [10.5, 11.5, 12.5, 13.5, 14.5],
        "low": [9.5, 10.5, 11.5, 12.5, 13.5], "close": [10.2, 11.2, 12.2, 13.2, 14.2],
    })  # fmt: skip
    known = ts.before_the_open(days)
    up = known["day"]["up_streak"]
    assert up.tolist() == [False, False, False, False, True]  # three higher closes by 11/3's
    assert not known["month"]["up_streak"].any()  # one month finished: no streak yet
    assert set(known) == {"day", "week", "month"}


def test_the_check_runs_once(tmp_path):
    path = tmp_path / ts.CHECK_FILE
    path.parent.mkdir(parents=True)
    path.write_text("{}")
    with pytest.raises(SystemExit, match="never run again"):
        ts.check(tmp_path)


def test_the_years_are_split_by_date():
    inside = ts._in(pd.Series(["2020-12-31", "2021-01-04"]), ts.SPY_EXPLORE)
    assert inside.tolist() == [True, False] and ts.SPY_CHECK[0] == date(2021, 1, 1)
    assert ts.TRIED == 77 + 66


def test_the_forward_record_is_judged_once_on_the_patterns_that_passed(tmp_path):
    assert ts.forward(tmp_path) == "nothing passed to follow"
    rng = np.random.default_rng(3)
    rows = []
    for k in range(300):
        day = f"2027-{1 + k // 25:02d}-{1 + k % 25:02d}"
        flagged = k % 3 == 0
        size = rng.normal(0.4 if flagged else 0.0, 0.3)
        rows.append({"day": day, "size": size, "straightness": 0.05,
                     "flags": ["low_20"] if flagged else []})  # fmt: skip
    passed = [{"pattern": "low_20", "difference": 0.46}, {"pattern": "nr7", "difference": -0.2}]
    (tmp_path / ts.FOLDER).mkdir(parents=True)
    said = ts.judge_forward(tmp_path, rows, passed)
    assert said.endswith("1 held (low_20)")
    verdict = json.loads((tmp_path / ts.VERDICT_FILE).read_text())
    assert verdict["bar"] == 0.025 and [v["held"] for v in verdict["verdicts"]] == [True, False]
