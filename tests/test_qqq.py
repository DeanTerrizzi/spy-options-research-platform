import json
from datetime import date

import numpy as np
import pytest

from spy0dte import history, qqq, thetadata


def test_a_qqq_option_is_written_as_spys():
    assert qqq.as_spy("QQQ230315C00247000") == "SPY230315C00247000"
    assert qqq.as_spy("SPY230315C00247000") == "SPY230315C00247000"


def test_the_folder_lays_qqqs_options_under_spys_names_and_links_the_rest(tmp_path):
    source = tmp_path / thetadata.QQQ_FOLDER
    source.mkdir(parents=True)
    quotes = np.full((2, 1, 4), 100, dtype=np.int32)
    np.savez_compressed(source / "2023-03-15.npz", minutes=np.array([1], dtype=np.int64),
                        symbols=np.array(["QQQ230315C00247000", "QQQ230315P00247000"]),
                        quotes=quotes)  # fmt: skip
    (tmp_path / history.HISTORY_DIR / "VIX").mkdir(parents=True)
    (tmp_path / "events.csv").write_text("when\n")
    assert qqq.prepare(tmp_path, log=lambda s: None) == 1
    out = qqq.data_dir_of(tmp_path)
    symbols, _, kept = thetadata.load_minutes(out, date(2023, 3, 15))
    assert symbols == ["SPY230315C00247000", "SPY230315P00247000"] and (kept == 100).all()
    assert (out / history.HISTORY_DIR / "VIX").is_symlink() and (out / "events.csv").is_symlink()
    assert qqq.prepare(tmp_path, log=lambda s: None) == 0  # once only


def _days(n=60, edge=20.0):
    days = []
    rng = np.random.default_rng(0)
    for i in range(n):
        trades = [[0, 30, 1, float(rng.normal(edge, 5))], [1, 40, -1, float(rng.normal(-5, 5))]]
        trades += [[0, 60, 1, float(rng.normal(edge, 5))]]
        days.append({"day": f"2024-{1 + i // 28:02d}-{1 + i % 28:02d}", "names": ["a", "b"],
                     "trades": trades, "range": 0.01 + i / 1e4})  # fmt: skip
    return days


def test_each_strategy_is_judged_by_day_allowing_for_every_one_judged():
    found = qqq.judge(_days(), spy={"a": {"2024-01-01": 50.0}})
    rows = {r["name"]: r for r in found["strategies"]}
    assert found["tried"] == 2 and rows["a"]["trades"] == 120 and rows["b"]["trades"] == 60
    assert rows["a"]["makes money"] and not rows["b"]["makes money"]
    assert found["passed"] == ["a"] and rows["a"]["spy_same_days"] == 50.0
    few = qqq.judge(_days(n=20))  # 40 trades: fewer than the 100 asked
    assert not any(r["makes money"] for r in few["strategies"])


def test_a_day_a_strategy_ran_without_trading_counts_as_nothing():
    day = {"day": "2024-01-02", "names": ["a", "b"], "trades": [[0, 30, 1, 10.0]], "range": 0.01}
    rows = qqq.by_strategy([day])
    assert rows == {"a": [("2024-01-02", 1, 10.0)], "b": [("2024-01-02", 0, 0.0)]}


def test_the_check_runs_once(tmp_path):
    path = tmp_path / qqq.CHECK_FILE
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({}))
    with pytest.raises(SystemExit, match="never run again"):
        qqq.check(tmp_path)
