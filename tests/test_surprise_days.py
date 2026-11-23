"""Spotting the days that pay (surprise_days.py, docs/SURPRISE-DAYS.md)."""

import math

import numpy as np

from spy0dte import surprise_days as sd


def _day(prices: list[float]) -> list[list[float]]:
    """390 minutes, each opening at the last close and closing at the next price."""
    rows, last = [], prices[0]
    for k in range(390):
        p = prices[min(k, len(prices) - 1)]
        rows.append([last, max(last, p), min(last, p), p, 1000.0])
        last = p
    return rows


def test_the_shape_of_the_move_sees_only_the_minutes_before_t():
    steady = _day([100 + 0.01 * k for k in range(390)])  # up a cent a minute
    found = sd.path_facts(steady, 60, usual=2.0)
    assert found["efficiency"] == 1.0 and found["vwap_side"] > 0.9 and found["recent_same_way"] == 1
    assert math.isclose(found["move_so_far"], 0.59 / 2.0)  # 9:30 to 10:29's close
    assert found["or_broke"] == 1.0 and found["first30_agrees"] == 1.0
    later = [row[:] for row in steady]
    for row in later[60:]:
        row[:4] = [50.0, 50.0, 50.0, 50.0]  # a crash after T changes nothing at T
    assert sd.path_facts(later, 60, usual=2.0) == found
    choppy = _day([100 + (0.5 if k % 2 else 0) for k in range(390)])
    assert sd.path_facts(choppy, 60, usual=2.0)["efficiency"] < 0.05


def test_the_regime_sets_each_move_against_vix_the_day_before():
    closes = [100.0] * 20 + [102.0]  # 2% on the last day
    vix = [16.0] * 21  # prices about 1% a day
    found = sd.regime_facts(closes, vix)
    assert math.isclose(found["surprise_1d"], math.log(1.02) / (0.16 / math.sqrt(252)))
    assert found["surprised_20d"] == 0.05 and found["vix_change_5d"] == 0.0


def test_other_markets_are_signed_so_plus_is_spys_way():
    spy = _day([100 - 0.01 * k for k in range(390)])  # down
    qqq = _day([200 - 0.02 * k for k in range(390)])  # down too
    tlt = _day([90 + 0.01 * k for k in range(390)])  # up: against SPY
    found = sd.market_facts(spy, {"QQQ": qqq, "TLT": tlt}, 60, {"QQQ": 4.0, "TLT": 1.0},
                            {"QQQ": 201.0})  # fmt: skip
    assert found["QQQ_move"] > 0 and found["TLT_move"] < 0 and found["stocks_agree"] == 1.0
    assert found["QQQ_since_close"] > found["QQQ_move"]  # it opened below the close before


def test_the_walk_ranks_each_day_only_against_the_days_before():
    rng = np.random.default_rng(1)
    x = rng.normal(size=600)
    y = (x + rng.normal(size=600) > 0).astype(float)
    score = sd.walk_scores(x, y)
    assert np.isnan(score[: sd.WARM]).all() and np.isfinite(score[sd.WARM :]).all()
    judged = sd.auc_judged(score, y, tried=10)
    assert judged["auc"] > 0.7 and judged["low"] > 0.5
    changed = y.copy()
    changed[400:] = 1 - changed[400:]  # the outcomes from day 400 on can't move earlier scores
    assert np.array_equal(sd.walk_scores(x, changed)[:400], score[:400], equal_nan=True)
    flipped = sd.walk_scores(-x, y)
    assert sd.auc_judged(flipped, y, 10)["auc"] > 0.7  # its sign is chosen on the days before


def test_the_vix_priced_straddle_is_calibrated_on_the_exploring_days():
    def row(day, mid, net):
        return {"day": day, "vix_before": 16.0,
                "0945": {"spot": 500.0, "net": net, "left": 375, "mid": mid, "ask": mid * 1.02,
                         "pays": net > mid * 1.02, "runs": net > mid}}  # fmt: skip

    rows = [row("2021-03-01", 4.0, 1.0), row("2021-03-02", 4.0, 9.0), row("2017-03-01", 8.0, 9.0)]
    for name in sd.TIMES:
        for r in rows:
            r.setdefault(name, r["0945"])
    c = sd.calibrate(rows)["0945"]
    assert c["days"] == 2 and math.isclose(c["ask"], 1.02)  # 2017's isn't one of the exploring days
    assert math.isclose(sd.approx_mid(rows[0], "0945", c["ratio"]), 4.0)
    t = sd.targets_of(rows, sd.calibrate(rows))["0945"]
    assert list(t["runs_vix"]) == [0.0, 1.0, 1.0] and list(t["runs"]) == [0.0, 1.0, 1.0]


def test_a_model_forecasts_each_day_from_the_days_before_only():
    rng = np.random.default_rng(2)
    x = rng.normal(size=(500, 3))
    y = (x[:, 0] + rng.normal(size=500) > 0).astype(float)
    chances = sd.model_walk(x, y, "linear")
    assert np.isnan(chances[: sd.WARM]).all() and np.isfinite(chances[sd.WARM :]).all()
    assert sd.auc_judged(chances, y, 1)["auc"] > 0.7
    changed = y.copy()
    changed[sd.WARM + sd.REFIT :] = 0  # later outcomes don't move the first window's forecasts
    changed[sd.WARM + sd.REFIT] = 1  # (both kinds still in the window after)
    again = sd.model_walk(x, changed, "linear")
    assert np.allclose(again[: sd.WARM + sd.REFIT], chances[: sd.WARM + sd.REFIT], equal_nan=True)


def test_flagged_days_are_set_against_as_many_random_days():
    values = np.zeros(200)
    flagged = np.zeros(200, dtype=bool)
    flagged[:20] = True
    values[:20] = 5.0
    found = sd._random_edge(values, flagged, np.ones(200, dtype=bool), draws=500)
    assert found["flagged"] == 20 and found["mean"] == 5.0 and found["p"] == 0.0
    plain = sd._random_edge(np.ones(200), flagged, np.ones(200, dtype=bool), draws=500)
    assert plain["p"] == 1.0  # no better than any other days


def test_each_minute_reads_the_model_of_the_last_decision_time_passed():
    assert sd._anchor(30) == "1000" and sd._anchor(59) == "1000" and sd._anchor(60) == "1030"
    assert sd._anchor(210) == "1300"  # 1:00 PM
    names = sd.nowcast_names([{"C_efficiency_1000": 1, "C_volume_so_far_1000": 2, "A_skew_1000": 3,
                               "E_vix": 4, "X_gap": 5}], "1000")  # fmt: skip
    assert names == ["C_efficiency_1000", "E_vix", "X_gap"]  # what can be read every minute


def test_the_regime_check_runs_once(tmp_path):
    import pytest

    (tmp_path / sd.FOLDER).mkdir(parents=True)
    (tmp_path / sd.REGIME_CHECK_FILE).write_text("{}")
    with pytest.raises(SystemExit):
        sd.regime_check(tmp_path)
