"""Every strategy on years none was built on: fetched apart, and judged by a rule fixed first."""

from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

from conftest import at

from spy0dte import fresh_years as f
from spy0dte import history as h
from spy0dte import safe_copy
from spy0dte.scoreboard import DayScore

MINUTE = timedelta(minutes=1)


def _rows(day, price=210.0):
    t, rows = at(9, 30, day=day), []
    while t < at(16, 0, day=day):
        stamp = t.astimezone(h.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows.append({"t": stamp, "o": price, "h": price + 0.1, "l": price - 0.1, "c": price,
                     "v": 5000})  # fmt: skip
        t += MINUTE
    return rows


def test_the_fresh_years_are_fetched_apart_and_carry_on_from_where_they_stopped(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(h, "alpaca_keys", lambda: ("id", "secret"))
    days = [date(2016, 1, 4), date(2016, 1, 5)]
    asked = []

    def get(url, keys):
        asked.append(parse_qs(urlparse(url).query))
        if len(asked) == 1:
            return {"bars": {"SPY": _rows(days[0])}, "next_page_token": "more"}
        return {"bars": {"SPY": _rows(days[1])}, "next_page_token": None}

    notes = []
    assert f.fetch(tmp_path, notes.append, get) == 2
    assert asked[0]["start"] == ["2016-01-04T05:00:00Z"]  # from the first day, New York time
    assert asked[0]["end"] == ["2022-12-31T05:00:00Z"]  # through the last
    fresh = f.folder(tmp_path)
    assert h.saved_days(fresh, source=h.ALPACA) == days
    assert h.history_days(tmp_path) == []  # apart from the nightly test's own years
    assert "fetched 2 days; saved: 2, 2016-01-04 to 2016-01-05" in notes[-1]
    assert f.fetch(tmp_path, notes.append, get) == 0 and len(asked) == 2  # all there: not asked
    # Cut off before the end, it carries on from the last day it got
    h._save_state(fresh, {"alpaca": {"through": "2016-01-05"}})
    f.fetch(tmp_path, notes.append, get)
    assert asked[2]["start"] == ["2016-01-05T05:00:00Z"]
    # Without the keys nothing is asked
    monkeypatch.setattr(h, "alpaca_keys", lambda: None)
    assert f.fetch(tmp_path, notes.append, get) == 0 and len(asked) == 3
    # Alpaca has them, so the safe copy leaves them out
    assert not safe_copy._copied("history/fresh/history/alpaca/SPY/2016-01-04.csv")


def test_the_fresh_years_leave_out_what_the_nightly_test_does(tmp_path, monkeypatch):
    h._save_state(tmp_path, {"drifted": {"combo-vix-vwap-ema": "22 of its 28 entries matched"}})
    tested = []
    monkeypatch.setattr(h, "test", lambda data_dir, log: tested.append(data_dir) or 3)
    assert f.test(tmp_path) == 3 and tested == [f.folder(tmp_path)]
    assert list(h.load_state(f.folder(tmp_path))["drifted"]) == ["combo-vix-vwap-ema"]


def _years(per_year: dict[int, tuple[float, float]], days: int = 20) -> dict[date, float]:
    """Each year's days alternating between two results."""
    found = {}
    for year, (a, b) in per_year.items():
        for i in range(days):
            found[date(year, 3, 1) + timedelta(days=i)] = a if i % 2 else b
    return found


def test_a_strategy_holds_up_only_by_the_rule_fixed_before_testing(tmp_path, monkeypatch):
    steady = {y: (6.0, 4.0) for y in range(2016, 2023)}  # a gain every year
    four_years = {y: (11.0, 9.0) if y < 2020 else (0.0, -2.0) for y in range(2016, 2023)}
    thin = {y: (9.0, -7.5) for y in range(2016, 2023)}  # +$0.75 a day, and noisy
    results = {
        "donchian-breakout": _years(steady),  # a lead, ahead over 2023 on too: it holds
        "gap-and-go": _years(steady),  # as good here, but it lost over 2023 on
        "power-hour": _years(four_years),  # promising, but a gain in only 4 of the 7 years
        "supertrend": _years(thin),  # a lead: judged as one of 8
        "pivot-breakout": _years(thin),  # the same days, judged as one of twice all graded
    }
    table: dict = {}
    days: dict = {}
    for name, by_day in results.items():
        for day, pnl in by_day.items():
            table.setdefault(day, {})[name] = DayScore(1, int(pnl > 0), pnl, 2.24, 0.0)
            days.setdefault(day, {"trades": {}})["trades"][name] = [["", 1, 0.5, 0.06, 20, "time"]]
    then = [{"name": n, "per_day": -1.0 if n == "gap-and-go" else 2.0, "per_trade": 1.0,
             "verdict": "unclear"} for n in results]  # fmt: skip
    recent = {"drag": 0.0, "first": "2023-01-03", "last": "2026-10-27", "days": ["d"] * 950,
              "strategies": then}  # fmt: skip
    monkeypatch.setattr(h, "load_summary", lambda data_dir: recent)
    monkeypatch.setattr(h, "day_scores", lambda data_dir, drag: table)
    monkeypatch.setattr(h, "tested_days", lambda data_dir: days)
    monkeypatch.setattr(h, "testable", lambda data_dir: [*results, "stressed-breakout"])
    s = f.summary(tmp_path)
    assert s["holds"] == ["donchian-breakout"] and s["days"] == 140
    rows = {r["name"]: r for r in s["strategies"]}
    assert rows["gap-and-go"]["verdict"] == "promising" and not rows["gap-and-go"]["holds"]
    assert rows["power-hour"]["verdict"] == "promising" and rows["power-hour"]["years_up"] == 4
    assert (rows["supertrend"]["tries"], rows["pivot-breakout"]["tries"]) == (8, 10)
    assert rows["supertrend"]["low"] > rows["pivot-breakout"]["low"]  # the leads' bar is lower
    assert round(rows["donchian-breakout"]["move"], 4) == 0.06
    assert rows["donchian-breakout"]["years_up"] == 7
    assert s["sat_out"] == ["stressed-breakout"]  # it reads VIX, which these years don't have
    report = f.format_summary(s)
    assert "Holds up: donchian-breakout" in report and "stressed-breakout" in report
