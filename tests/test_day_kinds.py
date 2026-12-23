"""Big days and ordinary days (day_kinds.py, the app's page of that name): every strategy sorted
by whether it made money on SPY's biggest days, on the rest, on both or on neither."""

import json
from datetime import date, timedelta

import pytest

from spy0dte import day_kinds as dk
from spy0dte import once_a_day


def _part(pnl: float, trades: int = 30) -> dict:
    return {"pnl": pnl, "trades": trades}


def test_a_strategy_is_sorted_by_both_kinds_of_day():
    assert dk.group_of(_part(10), _part(5)) == dk.BOTH
    assert dk.group_of(_part(-10), _part(5)) == dk.BIG
    assert dk.group_of(_part(10), _part(-5)) == dk.ORDINARY
    assert dk.group_of(_part(-10), _part(-5)) == dk.NEITHER
    assert dk.group_of(_part(0), _part(0)) == dk.NEITHER  # breaking even isn't doing well
    assert dk.group_of(_part(10, dk.MIN_TRADES - 1), _part(5)) == dk.FEW  # too few to say
    assert dk.group_of(_part(10), _part(5, dk.MIN_TRADES - 1)) == dk.FEW


def _days(first: date, sizes: list[float], trades) -> tuple[list[dict], dict[str, float]]:
    """Days from `first`, each with its size and `trades(i)`: [(strategy index, pnl), ...]."""
    days, found = [], {}
    for i, size in enumerate(sizes):
        day = str(first + timedelta(days=i))
        found[day] = size
        days.append({"day": day, "names": ["a", "b"],
                     "trades": [[k, 10, 20, pnl] for k, pnl in trades(i)]})  # fmt: skip
    return days, found


def test_the_biggest_fifth_of_days_are_big():
    # Ten days, sizes 1% to 10%: the two biggest are big. "a" wins 25 trades on each of them
    # and loses 1 on each other day; "b" the other way round.
    sizes = [(i + 1) / 100 for i in range(10)]

    def trades(i):
        return [(0, 1.0)] * 25 + [(1, -1.0)] * 25 if i >= 8 else [(0, -1.0)] * 3 + [(1, 1.0)] * 3

    days, found = _days(date(2024, 3, 1), sizes, trades)
    sorted_ = dk.sort(days, found, ["a", "b", "never"])
    assert sorted_["cut"] == 0.09 and sorted_["big_days"] == 2 and sorted_["ordinary_days"] == 8
    a, b = sorted_["strategies"]  # one that never ran isn't listed
    assert (a["name"], a["group"], b["group"]) == ("a", dk.BIG, dk.ORDINARY)
    assert a["big"]["pnl"] == 50 and a["big"]["trades"] == 50 and a["ordinary"]["pnl"] == -24
    assert b["ordinary"]["won"] == 1.0 and b["big"]["per_trade"] == -1.0
    assert a["years"] == {"2024": {"ordinary": -24.0, "big": 50.0}}
    assert sorted_["counts"] == {dk.BOTH: 0, dk.BIG: 1, dk.ORDINARY: 1, dk.NEITHER: 0, dk.FEW: 0}
    assert sorted_["by_year"] == {"2024": {"big": 2, "ordinary": 8}}
    assert sorted_["fresh"]["days"] == 0 and a["fresh"]["group"] == dk.FEW  # all before SEEDED


def test_the_days_after_seeded_are_kept_apart():
    sizes = [(i + 1) / 100 for i in range(10)]
    first = dk.SEEDED - timedelta(days=4)  # days 5 to 9 come after it

    def trades(i):
        return [(0, 2.0)] * 30

    days, found = _days(first, sizes, trades)
    row = dk.sort(days, found, ["a"])["strategies"][0]
    assert row["fresh"]["ordinary"]["days"] == 3 and row["fresh"]["big"]["days"] == 2
    assert row["fresh"]["big"]["pnl"] == 120 and row["fresh"]["group"] == dk.BOTH
    assert row["ordinary"]["days"] == 8  # every day counts in the whole record too


def test_a_day_kept_here_comes_before_once_a_days(tmp_path):
    early, late = dk.SEEDED - timedelta(days=1), dk.SEEDED + timedelta(days=3)
    for day in (early, late):  # once_a_day's replay; its days after SEEDED aren't read
        path = once_a_day._path(tmp_path, day)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"day": str(day), "trades": [], "version": "old"}))
    assert dk.kept(tmp_path, early)["version"] == "old"
    assert dk.kept(tmp_path, late) is None
    dk._path(tmp_path, early).parent.mkdir(parents=True)
    dk._path(tmp_path, early).write_text(
        json.dumps({"day": str(early), "none": True, "version": "new"})
    )
    assert dk.kept(tmp_path, early) == {"day": str(early), "none": True, "version": "new"}
    # never kept first, then those kept for older code, as many as a night allows
    assert dk.to_replay(tmp_path, [early, late], "new", None) == [late]
    assert dk.to_replay(tmp_path, [early, late], "newer", 1) == [late]
    assert dk.to_replay(tmp_path, [early, late], "newer", None) == [late, early]


def test_the_years_are_replayed_at_seededs_exits_not_their_own_days(tmp_path, monkeypatch):
    from spy0dte import exits

    asked = []
    monkeypatch.setattr(exits, "in_force", lambda data_dir, day: asked.append(day) or {"a": {}})
    long_ago, late = date(2024, 3, 18), dk.SEEDED + timedelta(days=3)
    for day in (long_ago, dk.SEEDED, late):
        assert dk.exits_for(tmp_path, day, ["a", "b"]) == {"a": {}, "b": None}
    assert asked == [dk.SEEDED, dk.SEEDED, late]


def test_a_day_replayed_at_its_own_days_exits_gives_way_to_once_a_days(tmp_path):
    # From 2026-11-25 to 12-22 the years were replayed at the wrong exits: those files don't say
    # which they traded, so once_a_day's replay stands until the day is replayed again.
    early, late = dk.SEEDED - timedelta(days=1), dk.SEEDED + timedelta(days=3)
    for path in (once_a_day._path(tmp_path, early), dk._path(tmp_path, early)):
        path.parent.mkdir(parents=True, exist_ok=True)
    once_a_day._path(tmp_path, early).write_text(json.dumps({"trades": [], "version": "old"}))
    here = {"trades": [], "version": "new"}
    dk._path(tmp_path, early).write_text(json.dumps(here))
    assert dk.kept(tmp_path, early)["version"] == "old"
    assert dk.to_replay(tmp_path, [early], "new", None) == [early]
    dk._path(tmp_path, early).write_text(json.dumps(here | {"exits": str(dk.SEEDED)}))
    assert dk.kept(tmp_path, early)["version"] == "new"
    dk._path(tmp_path, late).write_text(json.dumps(here))  # each day after trades its own exits
    assert dk.kept(tmp_path, late)["version"] == "new"


def test_it_remembers_when_a_strategy_changed_group(tmp_path):
    def evening(through, groups):
        found = {
            "through": through,
            "strategies": [{"name": n, "group": g} for n, g in groups.items()],
        }
        return dk.remember(tmp_path, found)

    first = evening("2026-11-13", {"a": dk.BIG, "b": dk.BOTH})
    assert first == {
        "a": {"since": "2026-11-13", "was": None},
        "b": {"since": "2026-11-13", "was": None},
    }
    evening("2026-11-16", {"a": dk.BIG, "b": dk.BOTH})
    moved = evening("2026-11-17", {"a": dk.BOTH, "b": dk.BOTH})
    assert moved["a"] == {"since": "2026-11-17", "was": dk.BIG}
    assert moved["b"] == {"since": "2026-11-13", "was": None}
    again = evening("2026-11-17", {"a": dk.BOTH, "b": dk.NEITHER})  # the same day, sorted again
    assert again["b"] == {"since": "2026-11-17", "was": dk.BOTH}
    assert len(json.loads((tmp_path / dk.SORTS_FILE).read_text())) == 3


def test_the_evening_step_replays_what_it_lacks_and_keeps_the_summary(tmp_path, monkeypatch):
    from spy0dte import real_prices, worth_holding
    from spy0dte.models import Bar

    names = ["vwap-pullback", "orb-failure"]
    days = [dk.SEEDED - timedelta(days=k) for k in range(12, 0, -1)] + [
        dk.SEEDED + timedelta(days=3)
    ]
    monkeypatch.setattr(real_prices, "days_to_replay", lambda data_dir, since: days)
    monkeypatch.setattr(real_prices, "replayable", lambda data_dir: names)
    monkeypatch.setattr(once_a_day, "version", lambda: "v1")
    asked = []

    def replay(data_dir, todo, names, log=print, processes=None):
        asked.append(list(todo))
        for i, day in enumerate(todo):
            pnl = 1.0 if i % 2 else -1.0
            path = dk._path(data_dir, day)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"day": str(day), "names": names, "version": "v1",
                                        "exits": str(dk.exits_day(day)),
                                        "trades": [[0, 5, 9, pnl], [1, 5, 9, -pnl]]}))  # fmt: skip
        return []

    def spy(data_dir, day):
        from datetime import datetime, time

        from spy0dte.models import ET

        start = datetime.combine(day, time(9, 30), ET)
        return [
            Bar("SPY", start, start + timedelta(minutes=1), 100, 100 + day.day % 7, 100, 100, 1)
        ]

    monkeypatch.setattr(dk, "replay", replay)
    monkeypatch.setattr(worth_holding, "_spy", spy)
    found = dk.update(tmp_path, most=5)
    assert asked == [days[:5]]  # five a night at most
    assert found["days"] == 5 and found["not_replayed"] == 8
    assert {r["name"] for r in found["strategies"]} == set(names)
    assert found["strategies"][0]["style"] in ("scalp", "day", "spread")
    assert dk.load(tmp_path)["said"] == found["said"] and found["said"].startswith("Big days")
    dk.update(tmp_path, most=None)
    assert asked[-1] == days[5:]
    assert dk.load(tmp_path)["fresh"]["days"] == 1


@pytest.mark.parametrize(
    "summary", [None, {"made": "x", "strategies": [{"name": "vwap-pullback"}]}]
)
def test_the_page_reads_what_the_evening_run_kept(tmp_path, monkeypatch, summary):
    from fastapi.testclient import TestClient

    from spy0dte.app.server import create_app

    monkeypatch.setattr(dk, "load", lambda data_dir: summary)
    found = TestClient(create_app(tmp_path)).get("/api/day-kinds").json()
    assert found["fresh_from"] == "2026-11-16"  # the Monday after SEEDED
    if summary is None:
        assert found["summary"] is None
    else:
        assert found["summary"]["strategies"][0]["description"]  # what it does, from the list
