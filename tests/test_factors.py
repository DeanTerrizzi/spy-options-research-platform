"""The factor study's pieces (factors.py): reading the Fed's pages, each number used only from when
it was known, and statistics that don't take a slow series' days as independent. No network,
nothing from data/."""

from datetime import date

import numpy as np

from spy0dte import factors as f


def test_the_feds_meetings_are_read_with_their_decision_day():
    html = ("<h5>January 31-February 1 Meeting - 2017</h5> <p>March 14-15 Meeting</p>"
            "<p>October 15 Conference Call</p><p>December 12-13 Meeting</p>")  # fmt: skip
    found = f.meetings_of(html, 2017)
    assert {"day": "2017-02-01", "kind": "meeting"} in found
    assert {"day": "2017-03-15", "kind": "meeting"} in found
    assert {"day": "2017-10-15", "kind": "call"} in found
    assert {"day": "2017-12-13", "kind": "meeting"} in found


def test_the_rate_changes_are_read_from_every_row():
    html = ("<h4>1991</h4><table><tr><th>Date</th><th>Increase</th><th>Decrease</th><th>Level</th>"
            "</tr><tr><td>December 20</td><td>...</td><td>50</td><td>4.00</td></tr>"
            '<tr class="alt"><td>December 6</td><td>...</td><td>25</td><td>4.50</td></tr></table>'
            "<h4>1994</h4><table><tr><td>February 4</td><td>25</td><td>...</td><td>3.25</td></tr>"
            "</table>")  # fmt: skip
    found = f.rate_changes(html)
    assert [(r["day"], r["change"]) for r in found] == [
        ("1991-12-06", -0.25), ("1991-12-20", -0.5), ("1994-02-04", 0.25)]  # fmt: skip


def test_a_number_is_used_only_from_the_day_it_is_known():
    rows = [(date(2024, 2, 20), 1.0), (date(2024, 3, 20), 2.0)]
    assert f._as_of(rows, date(2024, 2, 20)) is None  # known from that day: not yet before it
    assert f._as_of(rows, date(2024, 2, 21)) == 1.0
    assert f._as_of(rows, date(2024, 3, 21)) == 2.0
    assert f._as_of(rows, date(2024, 3, 21), back=1) == 1.0


def test_slow_series_count_as_fewer_days():
    rng = np.random.default_rng(3)
    slow_x = np.cumsum(rng.normal(size=2000))  # two random walks: correlated by chance alone
    slow_y = np.cumsum(rng.normal(size=2000))
    found = f.rho(slow_x.tolist(), slow_y.tolist(), lags=200)
    assert found["n_eff"] < 400
    fast = f.rho(rng.normal(size=2000).tolist(), rng.normal(size=2000).tolist())
    assert fast["n_eff"] > 1500 and fast["p"] > 0.001


def test_fifths_split_the_days_and_average_each_outcome():
    x = list(range(100))
    found = f.fifths(x, {"y": [v * 2 for v in x]})
    assert [b["days"] for b in found] == [20] * 5
    assert found[0]["y"] < found[-1]["y"]
    two = f.fifths([0, 1] * 40, {"y": [1, 3] * 40})
    assert [(b["from"], b["y"]) for b in two] == [(0.0, 1.0), (1.0, 3.0)]


def test_a_lead_holds_only_past_its_bar_and_in_both_halves():
    rng = np.random.default_rng(5)
    rows = []
    for i in range(3000):
        x = rng.normal()
        rows.append({"day": str(i), "first_day_of_month": int(i % 20 == 0),
                     "out_ret": 0.002 * (i % 20 == 0) + rng.normal() * 0.01, "ret_5d": x,
                     "out_size": 1 - 0.5 * x + rng.normal()})  # fmt: skip
    found = {j["lead"]: j for j in f.judge_leads(rows)}
    assert found["a bad week, a bigger day"]["held"]
    assert not found["a Fed decision day is up more"]["held"]  # no such fact in these rows


def test_minutes_before_2023_come_from_the_fresh_years_folder(tmp_path):
    from spy0dte import history

    folder = tmp_path / f.FRESH / history.HISTORY_DIR / history.ALPACA / "SPY"
    folder.mkdir(parents=True)
    (folder / "2018-03-12.csv").write_text(
        "start,end,open,high,low,close,volume\n"
        "2018-03-12T13:30:00+00:00,2018-03-12T13:31:00+00:00,279.0,279.5,278.9,279.4,1000\n"
    )
    bars = f._minutes(tmp_path, "SPY", date(2018, 3, 12))
    assert bars == [(0, 279.0, 279.5, 278.9, 279.4, 1000.0)]  # 9:30 New York time
    assert f._minutes(tmp_path, "SPY", date(2018, 3, 13)) == []
