"""The times of day over the years (timeofday.py): each half hour's trades judged against the
other trades of their days. No minute history: the kept days are made up."""

from datetime import date, timedelta

import numpy as np
import pytest

from spy0dte import history, timeofday

FIRST = date(2025, 1, 6)


def _keep(data_dir, day, rows, names=("vwap-pullback", "orb-day"), stamp="test"):
    folder = data_dir / timeofday.FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(folder / f"{day}.npz", names=np.array(names),
                        rows=np.array(rows, dtype=float), stamp=np.array(stamp))  # fmt: skip


def test_a_trades_average_is_judged_by_day():
    est, low, high, held = timeofday._by_day([10.0, 12.0, 8.0, 10.0], [2, 2, 2, 2], k=1)
    assert est == pytest.approx(5.0) and low < 5 < high and held
    # One day's many trades count for more of the average, not for more certainty
    est, *_ = timeofday._by_day([30.0, 1.0], [10, 1], k=1)
    assert est == pytest.approx(31 / 11)


def test_each_half_hour_is_set_against_the_rest_of_its_days(tmp_path):
    cost = history.COST
    for i in range(40):
        day = FIRST + timedelta(days=i)
        noise = (i % 5 - 2) * 0.4
        rows = []
        for j in range(3):  # the scalp's trades: 10:00 wins after costs, 1:00 loses
            rows.append((0, 0, 0, 35 + j, cost + 5 + noise, 0.10))
            rows.append((0, 0, 0, 215 + j, cost - 5 + noise, -0.02))
        rows.append((0, 1, 0, 120, cost + noise, 0.0))  # the day trade, 11:30, about even
        rows.append((0, 0, 1, 35, cost + 1, 0.05))  # held all day: one trade a day
        _keep(tmp_path, day, rows)
    _keep(tmp_path, FIRST + timedelta(days=50), [(0, 0, 0, 35, 99.0, 1.0)], stamp="old")
    found = timeofday.summary(tmp_path, current="test")
    assert found["days"] == 40 and found["strategies"] == 2  # the old pricing's day left out
    every = found["lenses"]["own"]["all"]
    assert every["trades"] == 40 * 7
    ten, one = every["slots"][1], every["slots"][7]
    assert (ten["slot"], ten["until"], one["slot"]) == ("10:00", "10:30", "1:00")
    assert ten["trades"] == 120 and ten["per_trade"] == pytest.approx(5.0, abs=0.01)
    assert ten["verdict"] == "better" and ten["held"] and ten["made_verdict"] == "made money"
    assert one["verdict"] == "worse" and one["made_verdict"] == "lost money"
    assert ten["move"] == pytest.approx(10.0)  # cents SPY moved its way
    assert every["slots"][4]["verdict"] == "too few"  # 11:30: one trade a day
    assert found["lenses"]["own"]["day"]["trades"] == 40
    assert found["lenses"]["all day"]["all"]["trades"] == 40
    assert "10:00–10:30 did better" in every["said"] and "1:00–1:30 did worse" in every["said"]
    assert "trades entered at 10:00–10:30 made money after costs" in found["said"]
    assert found["run_one"] == timeofday.RUN_ONE


def test_nothing_kept_yet_says_so(tmp_path):
    found = timeofday.summary(tmp_path, current="test")
    assert found["days"] == 0 and found["said"].startswith("No days of minutes")
    assert found["lenses"]["own"]["all"]["said"] == "no trades yet."
