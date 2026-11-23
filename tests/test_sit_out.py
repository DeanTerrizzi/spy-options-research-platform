import json
from datetime import date, timedelta

import pytest

from spy0dte import once_a_day
from spy0dte import sit_out as so


def _days(n, start=date(2023, 1, 2)):
    return [str(start + timedelta(days=k)) for k in range(n)]


def test_a_flag_is_set_by_the_days_before_only():
    days = _days(120)
    chances = {d: (k % 10) / 10 for k, d in enumerate(days)}
    flags = so.flags(chances)
    assert days[so.MIN_MEMORY - 1] not in flags and days[so.MIN_MEMORY] in flags  # warm-up
    later = dict(chances)
    later[days[-1]] = 0.0  # what a later day does changes no earlier flag
    assert {d: f for d, f in so.flags(later).items() if d != days[-1]} == {
        d: f for d, f in flags.items() if d != days[-1]
    }
    assert so.flags(later)[days[-1]] is True
    assert all(flags[d] == (chances[d] < 0.1) for d in flags)  # the lowest fifth of 0.0 to 0.9


def test_only_trades_opened_from_10_46_count(tmp_path):
    folder = tmp_path / once_a_day.DAYS
    folder.mkdir(parents=True)
    trades = [[0, 10, 50, -100.0], [1, so.ACT_FROM, 120, -40.0], [2, 200, 300, 15.5]]
    (folder / "2024-03-01.json").write_text(json.dumps({"day": "2024-03-01", "trades": trades}))
    assert so.late_results(tmp_path) == {"2024-03-01": -24.5}


def test_flagged_days_that_lose_more_beat_random_days():
    days = _days(200, date(2024, 1, 1))
    flagged = {d: k % 5 == 0 for k, d in enumerate(days)}
    late = {d: (-500.0 if flagged[d] else -50.0) for d in days}
    r = so.judge(flagged, late, date(2024, 1, 1), date(2024, 12, 31))
    assert r["flagged"] == 40 and r["saved"] == 20_000
    assert r["p"] < 0.001 and r["flagged_day"] == -500 and r["other_day"] == -50
    assert r["years"]["2024"]["saved"] > r["years"]["2024"]["random_mean"]
    same = so.judge(flagged, dict.fromkeys(days, -50.0), date(2024, 1, 1), date(2024, 12, 31))
    assert same["p"] > 0.5  # no worse than any other day: no better than chance


def test_it_passes_only_beyond_the_raised_bar_and_in_every_year():
    years = {"2025": {"flagged": 9, "saved": 10, "random_mean": 5},
             "2026": {"flagged": 8, "saved": 9, "random_mean": 4}}  # fmt: skip
    assert so.passes({"p": 0.001, "years": years})
    assert not so.passes({"p": 0.01, "years": years})  # under 0.05, over 0.05 / TRIED
    worse = years | {"2026": {"flagged": 8, "saved": 3, "random_mean": 4}}
    assert not so.passes({"p": 0.001, "years": worse})


def test_the_check_runs_once(tmp_path):
    path = tmp_path / so.CHECK_FILE
    path.parent.mkdir(parents=True)
    path.write_text("{}")
    with pytest.raises(SystemExit, match="never run again"):
        so.check(tmp_path)
