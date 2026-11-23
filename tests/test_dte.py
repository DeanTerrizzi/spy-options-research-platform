"""Days to expiry (dte.py): each expiration's prices shown as a same-day option, and the
judging by day against the same-day options. Every price here is made up: no ThetaData."""

import json
from datetime import date

import numpy as np

from spy0dte import dte, thetadata

DAY = date(2025, 3, 12)  # a Wednesday


def _save(path, symbols, quotes):
    path.parent.mkdir(parents=True, exist_ok=True)
    minutes = np.array([1741786200, 1741786260], dtype=np.int64)  # 9:30 and 9:31
    np.savez_compressed(path, symbols=np.array(symbols), minutes=minutes,
                        quotes=np.array(quotes, dtype=np.int32))  # fmt: skip


def test_an_option_further_out_is_shown_as_a_same_day_one(tmp_path):
    _save(tmp_path / thetadata.FOLDER / f"{DAY}.npz", ["SPY250312C00560000"],
          [[[100, 102, 5, 5], [-1, -1, -1, -1]]])  # fmt: skip
    _save(tmp_path / thetadata.NEAR_FOLDER / f"{DAY}.npz",
          ["SPY250313C00560000", "SPY250314C00560000", "SPY250314P00560000"],
          [[[300, 305, 5, 5], [310, 315, 5, 5]],
           [[400, 405, 5, 5], [-1, -1, -1, -1]],
           [[390, 395, 5, 5], [395, 400, 5, 5]]])  # fmt: skip
    assert dte.prices(tmp_path, DAY, 0) == [(1741786200, "SPY250312C00560000", 1.0, 1.02)]
    one = [(1741786200, "SPY250312C00560000", 3.0, 3.05),
           (1741786260, "SPY250312C00560000", 3.1, 3.15)]  # fmt: skip
    assert dte.prices(tmp_path, DAY, 1) == one
    two = dte.prices(tmp_path, DAY, 2)  # the Friday's, as the Wednesday's: its own prices
    assert {s for _, s, _, _ in two} == {"SPY250312C00560000", "SPY250312P00560000"}
    assert (1741786200, "SPY250312C00560000", 4.0, 4.05) in two and len(two) == 3
    assert dte.prices(tmp_path, DAY, 3) == []  # nothing expires on the Saturday
    assert dte.prices(tmp_path, date(2025, 3, 13), 1) == []  # nothing kept that day


def _kept(folder, day, results):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{day}.json").write_text(json.dumps(
        {"day": str(day), "version": "v", "results": results}))  # fmt: skip


def test_each_number_of_days_is_judged_by_day_against_the_same_day(tmp_path, monkeypatch):
    monkeypatch.setattr(dte, "TRIED", 1)
    days = [date(2025, 1, 2 + k) for k in range(20)]
    for k, day in enumerate(days):
        wobble = 1 if k % 2 else -1
        _kept(tmp_path, day, {
            "0": {"a": [2, 1, -20.0, 2.0], "b": [1, 0, -10.0, 1.0]},  # loses $30 a day
            "1": {"a": [2, 1, -5.0 + wobble, 2.0], "b": [1, 1, 0.0, 1.0]},  # $25 better
            **({"2": {"a": [1, 0, -40.0, 1.0]}} if k % 3 == 0 else {}),  # some days only, worse
        })  # fmt: skip
    found = dte.summary(tmp_path, "v")
    rows = {r["days_out"]: r for r in found["rows"]}
    assert rows[0]["days"] == 20 and rows[0]["own"]["per_day"] == -30.0
    assert rows[0]["per_trade"] == -10.0 and not rows[0]["makes_money"]
    one = rows[1]["against_same_day"]
    assert one["per_day"] == 25.0 and one["verdict"] == "helps" and rows[1]["better"]
    assert not rows[1]["makes_money"]  # better, but still losing
    assert rows[2]["days"] == 7 and rows[2]["against_same_day"]["per_day"] == -10.0
    assert not rows[2]["better"] and rows[7]["days"] == 0
    assert found["passed"] == [1]
    assert "1 days out: 60 trades on 20 days, $-5.00 a day" in found["said"]
    assert "(better by the rule)" in found["said"]
    assert dte.summary(tmp_path, "other")["said"] == "Days to expiry: no day replayed yet."
