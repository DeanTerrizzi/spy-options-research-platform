"""Spotting a big day early (big_days.py): a forecast sees only what was known by its time, and a
flag's cutoff and a day's "big" come only from the days before."""

import json
from datetime import date

import numpy as np

from spy0dte import big_days as bd


def _rows(n: int = 3) -> list[dict]:
    rows = []
    for i in range(n):
        r = {"day": f"2021-01-{i + 1:02d}", "vix": 20.0 + i, "size_1d": 1.0,
             "straddle_vs_usual_open": 0.7}  # fmt: skip
        for t in bd.TIMES:
            r[f"range_so_far_{t}"] = 0.5
            r[f"rest_size_{t}"] = 1.0 + i
            r[f"pnl_{t}"] = 10.0 * i
            r[f"ret_{t}"] = 0.1 * i
            r[f"ret_mid_{t}"] = 0.1 * i
            r[f"cost_{t}"] = 300.0
        rows.append(r)
    return rows


def test_a_forecast_sees_only_what_was_known_by_its_time():
    rows = _rows()
    at_ten = bd._facts_for(rows, "1000")
    assert "range_so_far_1000" in at_ten and "vix" in at_ten and "size_1d" in at_ten
    assert not any(k.endswith(("_1030", "_1100", "_0945")) for k in at_ten)
    assert not any(k.split("_")[0] in ("pnl", "ret", "rest", "cost") for k in at_ten)
    at_open = bd._facts_for(rows, "open")
    assert "straddle_vs_usual_open" in at_open
    assert not any("so_far" in k for k in at_open)


def test_a_flag_and_a_big_day_come_from_the_days_before():
    chances = np.arange(100, dtype=float)  # rising: each day above all before it
    f = bd.flags(chances, 0.2)
    assert not f[:60].any() and f[60:].all()
    chances[80] = 0.0  # lowest so far: not flagged, and later days don't look back on it alone
    assert not bd.flags(chances, 0.2)[80]
    rows = [{"day": str(i), "rest_size_1000": float(i % 10)} for i in range(200)]
    big = bd._big(rows, "1000")
    assert np.isnan(big[:60]).all()
    # above the 70th percentile of 0..9 repeating (6.3): 7, 8 and 9 are big
    assert all(big[i] == float(i % 10 >= 7) for i in range(60, 200))


def test_judging_counts_every_forecast_day():
    rows = [{"day": f"d{i}", "pnl_1000": (5.0 if i % 2 else -3.0)} for i in range(200)]
    chances = np.array([float(i % 2) + i * 1e-6 for i in range(200)])  # the winners ranked first
    chances[:100] = np.nan  # forecast from day 100 on
    j = bd.judge(rows, "1000", chances, 0.3)
    assert j["days"] == 100
    assert j["flagged"] > 0 and j["flagged_mean"] == 5.0
    assert j["every_day_mean"] == 1.0  # the forecast days' average: half +5, half -3


def test_the_live_flag_reads_vix_from_the_recording_and_the_app_shows_its_record(tmp_path):
    import json
    from datetime import date

    from spy0dte.app import plan

    quotes = tmp_path / "quotes"
    quotes.mkdir()
    (quotes / "2026-11-09.csv").write_text(
        "ts,symbol,bid,ask\n"
        "2026-11-09T20:59:00+00:00,VIX,20.5,20.5\n"
        "2026-11-09T21:10:00+00:00,SPY261109C00750000,1.0,1.1\n"
        "2026-11-09T21:14:00+00:00,VIX,19.98,19.98\n"
        "2026-11-09T21:30:00+00:00,VIX,19.0,19.0\n"  # after 4:15 PM: not the close
    )
    assert bd._recorded_vix(tmp_path, date(2026, 11, 9)) == 19.98
    assert bd._recorded_vix(tmp_path, date(2026, 11, 10)) is None
    assert plan.big_flag(tmp_path, date(2026, 11, 10)) is None  # nothing fitted yet
    (tmp_path / "research").mkdir()
    record = {"days": 10, "since": "2021-08-18", "big_when_flagged_big": 0.66,
              "big_when_flagged_quiet": 0.12, "big_usually": 0.31}  # fmt: skip
    (tmp_path / bd.LIVE_SUMMARY).write_text(json.dumps(record))
    (tmp_path / bd.FORWARD).write_text(json.dumps({
        "2026-11-10": {"flag": "quiet", "big": False},
        "2026-11-11": {"flag": "quiet", "big": True},
        "2026-11-12": {"flag": "big", "big": True}, "2026-11-13": {"flag": "usual"}}))  # fmt: skip
    (tmp_path / "forecasts").mkdir()
    bd.flag_path(tmp_path, date(2026, 11, 13)).write_text(json.dumps({"flag": "usual"}))
    shown = plan.big_flag(tmp_path, date(2026, 11, 13))
    assert shown["today"]["flag"] == "usual" and shown["record"]["big_usually"] == 0.31
    assert shown["live"] == {"quiet": [2, 1], "big": [1, 1]}  # the 13th hasn't come yet


def test_a_weekend_or_a_holiday_adds_no_day(tmp_path):
    """The evening run on a day the market was shut has no new day to add (on a Saturday it
    once failed on the empty list)."""
    assert bd.build_rows(tmp_path, date(2026, 11, 21), date(2026, 11, 22)) == []  # a weekend
    assert bd.build_rows(tmp_path, date(2026, 11, 26), date(2026, 11, 26)) == []  # Thanksgiving
    kept = [{"day": "2026-11-20"}]
    (tmp_path / bd.ALL_ROWS).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / bd.ALL_ROWS).write_text(json.dumps(kept))
    assert bd.extend_rows(tmp_path, date(2026, 11, 22), log=lambda line: None) == kept
