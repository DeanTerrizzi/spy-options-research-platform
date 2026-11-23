"""The day trades re-tested two cheaper ways each night (cost_ideas.py)."""

from datetime import date

import pytest

from spy0dte import cost_ideas, scoreboard
from spy0dte.scoreboard import DayScore


def _score(trades, pnl):
    return DayScore(trades, 0, pnl, 0.0, 0.0)


@pytest.fixture
def tried(monkeypatch):
    """Two day trades, two scored days and a fresh one; each way's results made up."""
    days = [date(2026, 10, 22), date(2026, 10, 23), date(2026, 10, 26)]
    table = {d: {"a": _score(1, -10.0), "b": _score(2, 5.0), "scalp": _score(9, -50.0)}
             for d in days}  # fmt: skip
    monkeypatch.setattr(cost_ideas, "names", lambda: ["a", "b"])
    monkeypatch.setattr(cost_ideas, "stamp", lambda: "code-1")
    monkeypatch.setattr(scoreboard, "load_saved", lambda data_dir: table)
    ran = []

    def run_day(data_dir, day):
        ran.append(day)
        return day, {"mid": {"a": [1, -4.0], "b": [1, 5.0]},  # $6 a day better
                     "itm": {"a": [1, -14.0], "b": [2, 3.0]}}  # $6 a day worse  # fmt: skip

    monkeypatch.setattr(cost_ideas, "run_day", run_day)
    return days, table, ran


def test_each_way_is_set_against_how_the_day_trades_trade_now(tmp_path, tried, monkeypatch):
    days, _, ran = tried
    found = cost_ideas.update(tmp_path, days, log=lambda _: None, processes=1)
    assert ran == days and found["strategies"] == 2
    mid, itm = found["ways"]
    assert mid["way"] == "mid" and mid["settings"] == {"entry_at_mid": True}
    assert mid["days"] == 3 and mid["per_day"] == 6.0 and mid["better"] == 3 and mid["worse"] == 0
    assert mid["pnl"] == 3.0 and mid["pnl_now"] == -15.0  # the scalp is no part of it
    assert mid["trades"] == 6 and mid["trades_now"] == 9
    assert itm["per_day"] == -6.0 and itm["worse"] == 3
    assert mid["verdict"] == itm["verdict"] == "too early"  # 3 days, not JUDGE_DAYS
    assert mid["fresh"]["days"] == 1 and mid["fresh"]["per_day"] == 6.0  # from 2026-10-26
    assert cost_ideas.load_summary(tmp_path) == found
    assert "buying at the midpoint +$6.00 a day (too early to judge)" in cost_ideas.headline(found)
    # Kept: nothing runs again for the same code...
    cost_ideas.update(tmp_path, days, log=lambda _: None, processes=1)
    assert ran == days
    # ...and every day runs again when the trading code changes
    monkeypatch.setattr(cost_ideas, "stamp", lambda: "code-2")
    cost_ideas.update(tmp_path, days, log=lambda _: None, processes=1)
    assert ran == days + days


def test_the_verdict_waits_for_enough_days_and_needs_the_whole_range(tmp_path, tried, monkeypatch):
    days, _, _ = tried
    monkeypatch.setattr(cost_ideas, "JUDGE_DAYS", 3)
    mid, itm = cost_ideas.update(tmp_path, days, log=lambda _: None, processes=1)["ways"]
    assert mid["verdict"] == "helps" and itm["verdict"] == "hurts"  # the same every day
    assert cost_ideas.verdict({"days": 3, "low": -1.0, "high": 4.0}) == "unclear"
    assert cost_ideas.verdict({"days": 2, "low": 1.0, "high": 4.0}) == "too early"


def test_nothing_tried_yet(tmp_path, monkeypatch):
    monkeypatch.setattr(scoreboard, "load_saved", lambda data_dir: {})
    monkeypatch.setattr(cost_ideas, "stamp", lambda: "code-1")
    found = cost_ideas.update(tmp_path, [], log=lambda _: None, processes=1)
    assert found["first"] is None and all(w["days"] == 0 for w in found["ways"])
    assert cost_ideas.headline(found) == "Cheaper ways to trade the day trades: no day tried yet."


def test_buying_at_the_midpoint_is_judged_once_and_switched_on_only_if_it_helps(
    tmp_path, tried, monkeypatch
):
    """The owner's call (2026-10-29): on if its first verdict helps, never judged again."""
    from conftest import at

    from spy0dte import exits

    days, _, _ = tried
    friday = at(16, 40, day=date(2026, 11, 20))
    found = cost_ideas.update(tmp_path, days, log=lambda _: None, processes=1)
    assert cost_ideas.decide(tmp_path, found, friday) is None  # too early: nothing decided
    assert exits.switched(tmp_path) is None and cost_ideas.decision(tmp_path) is None
    monkeypatch.setattr(cost_ideas, "JUDGE_DAYS", 3)
    found = cost_ideas.update(tmp_path, days, log=lambda _: None, processes=1)
    said = cost_ideas.decide(tmp_path, found, friday)
    assert said.startswith("Buying at the midpoint helps the day trades beyond luck (+$6.00 a day")
    assert said.endswith("switched on for them from Monday, November 23.")
    on = exits.switched(tmp_path)
    assert on["since"] == "2026-11-23" and on["settings"] == {"entry_at_mid": True}
    assert on["strategies"] == ["a", "b"] and on["judged"] == "2026-11-20"
    assert cost_ideas.load_summary(tmp_path)["decision"] == on  # the app's card says so tonight
    before = exits.in_force(tmp_path, date(2026, 11, 20)).values()
    assert not any("settings" in e for e in before)  # the days before: as they were
    assert exits.in_force(tmp_path, date(2026, 11, 23))["a"] == {"settings": {"entry_at_mid": True}}
    assert cost_ideas.decide(tmp_path, found, at(16, 40, day=date(2026, 11, 23))) is None  # once
    # From then it's how they trade: its row counts only the days before
    later = [*days, date(2026, 11, 23)]
    monkeypatch.setattr(
        scoreboard, "load_saved", lambda data_dir: {d: tried[1][days[0]] for d in later}
    )
    mid, itm = cost_ideas.update(tmp_path, later, log=lambda _: None, processes=1)["ways"]
    assert mid["days"] == 3 and itm["days"] == 4


def test_a_midpoint_verdict_that_doesnt_help_leaves_it_off(tmp_path, tried, monkeypatch):
    from conftest import at

    from spy0dte import exits

    days, _, _ = tried
    monkeypatch.setattr(cost_ideas, "JUDGE_DAYS", 3)
    monkeypatch.setattr(
        cost_ideas,
        "run_day",
        lambda data_dir, day: (
            day,
            {"mid": {"a": [1, -10.0], "b": [2, 5.0]}, "itm": {"a": [1, -10.0], "b": [2, 5.0]}},
        ),
    )
    found = cost_ideas.update(tmp_path, days, log=lambda _: None, processes=1)
    said = cost_ideas.decide(tmp_path, found, at(16, 40, day=date(2026, 11, 20)))
    assert said == ("Buying at the midpoint was judged after 3 days: within luck (+$0.00 a "
                    "day), so it stays off.")  # fmt: skip
    assert cost_ideas.decision(tmp_path)["verdict"] == "unclear"
    assert exits.switched(tmp_path) is None
    assert not any("settings" in e for e in exits.in_force(tmp_path, date(2026, 12, 1)).values())
