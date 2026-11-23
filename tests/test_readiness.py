import json
from datetime import timedelta

import pytest
from conftest import TRADING_DAY, at

from spy0dte import readiness
from spy0dte.scoreboard import DayScore


def score(pnl, trades=4):
    return DayScore(trades, int(pnl > 0) * trades, pnl, 1.0 * trades, 0.0)


def table_of(days: dict[str, list[float]]):
    """A scoreboard: each strategy's P&L day by day, on consecutive days."""
    length = max(len(v) for v in days.values())
    return {
        TRADING_DAY + timedelta(days=i): {n: score(v[i]) for n, v in days.items() if i < len(v)}
        for i in range(length)
    }


STEADY = [50.0, 60.0, 55.0, 45.0, 52.0, 58.0, 49.0, 61.0]  # eight good days: it passes
NOISY = [50.0, -60.0, 55.0, -45.0, 52.0, -58.0, 49.0, -61.0]


def test_a_strategy_passes_and_then_has_to_keep_working():
    assert readiness.passed(table_of({"noisy": NOISY})) == []
    first = TRADING_DAY + timedelta(days=7)  # graded from its eighth day
    (it,) = readiness.passed(table_of({"steady": STEADY, "noisy": NOISY}))
    assert (it.name, it.passed_on, it.days_since, it.since) == ("steady", first, 0, 0.0)
    assert not it.confirmed  # no day since: nothing to confirm it with
    # Ten more days, and it kept making money: confirmed
    (it,) = readiness.passed(table_of({"steady": STEADY + [40.0] * 10, "noisy": NOISY * 3}))
    assert (it.passed_on, it.days_since, it.since, it.confirmed) == (first, 10, 400.0, True)
    # Nine more days aren't enough, however good
    (it,) = readiness.passed(table_of({"steady": STEADY + [40.0] * 9, "noisy": NOISY * 3}))
    assert not it.confirmed
    # It gave some back afterwards, yet still passes on all its days: not confirmed
    slipping = STEADY + [-2.0] * 10
    (it,) = readiness.passed(table_of({"steady": slipping, "noisy": NOISY * 3}))
    assert (it.days_since, it.since, it.confirmed) == (10, -20.0, False)
    held = readiness._holds([it])
    assert held.met is False and "hasn't continued" in held.detail


def test_the_owners_limits(tmp_path):
    assert readiness.limits(tmp_path) == {"starting_money": None, "max_loss": None, "set_at": None}
    assert readiness._limits(readiness.limits(tmp_path)).met is False
    kept = readiness.save_limits(tmp_path, 2000, 500, at(12, 0))
    assert kept == {"starting_money": 2000.0, "max_loss": 500.0, "set_at": at(12, 0).isoformat()}
    line = readiness._limits(readiness.limits(tmp_path))
    assert line.met and line.detail == "Start with $2,000; stop for good after losing $500."
    for money, loss in ((0, 0), (1000, 0), (1000, 1500), (-5, 1)):
        with pytest.raises(ValueError):
            readiness.save_limits(tmp_path, money, loss)


def test_gaps_count_only_while_the_bot_can_hold_positions():
    checked = {"spy_gaps": [["09:20", "09:28"], ["14:09", "14:14"], ["15:55", "15:59"]]}
    assert readiness.own_gaps(checked, []) == [("14:09", "14:14")]
    # What the backup recorder had to fill was this Mac's gap too
    filled = [[at(11, 0).isoformat(), at(11, 20).isoformat()]]
    assert readiness.own_gaps(checked, filled) == [("11:00", "11:20"), ("14:09", "14:14")]
    assert readiness.own_gaps(None, []) == []
    # The lid closing just before the close, as most days, isn't one
    assert readiness.own_gaps({"spy_gaps": [["15:46", "15:59"]]}, []) == []
    assert readiness.own_gaps({"spy_gaps": [["15:44", "15:59"]]}, []) == [("15:44", "15:59")]


def checks(days, gaps=None, grade="usable"):
    gaps = gaps or {}
    return [
        {"day": str(TRADING_DAY + timedelta(days=i)), "grade": grade, "spy_gaps": gaps.get(i, [])}
        for i in range(days)
    ]


def test_the_days_and_the_steady_lines():
    assert readiness._days(checks(4) + checks(1, grade="poor")).detail == (
        "4 of 40 days recorded well enough to test on (1 more day too thin to count)."
    )
    assert readiness._days(checks(40)).met
    assert readiness._steady([], {}).met is False
    short = readiness._steady(checks(5), {})
    assert short.met is False and short.detail == "The last 5 days ran through; it takes 10."
    assert readiness._steady(checks(12), {}).met
    # A gap long ago has rolled out of the last ten days; a recent one hasn't
    assert readiness._steady(checks(12, {0: [["10:00", "10:05"]]}), {}).met
    broken = readiness._steady(checks(12, {11: [["10:00", "10:05"]]}), {})
    assert broken.met is False and "Oct 9 (10:00 AM to 10:05 AM)" in broken.detail
    # ...and so is one the backup recorder filled
    day = TRADING_DAY + timedelta(days=11)
    fills = {
        str(day): {"mac_gaps": [[at(13, 0, day=day).isoformat(), at(13, 9, day=day).isoformat()]]}
    }
    assert "Oct 9 (1:00 PM to 1:09 PM)" in readiness._steady(checks(12), fills).detail


def test_the_history_line():
    steady = readiness.Passed("steady", TRADING_DAY, 12, 300.0)
    assert readiness._history([], {}).met is None
    assert readiness._history([steady], {"steady": "losing"}).met is False
    assert readiness._history([steady], {"steady": "unclear"}).met is True
    unknown = readiness._history([steady], {"other": "losing"})
    assert unknown.met is None and "can't be replayed on candles" in unknown.detail


def test_the_whole_bar_from_an_empty_folder_and_from_saved_days(tmp_path):
    s = readiness.summary(tmp_path)
    assert (s["ready"], s["met"], s["of"]) == (False, 0, 9)
    assert s["headline"] == "Not ready: 0 of 9 lines hold so far."
    assert [line["key"] for line in s["lines"]] == list(readiness.LABELS)
    assert s["lines"][-1]["detail"].startswith("Not built, on purpose")
    assert s["suggested"] == {"starting_money": 2000.0, "max_loss": 500.0}
    # The kept candle summary is read as it is, and its absence isn't an error
    assert readiness.candle_verdicts(tmp_path) == {}
    (tmp_path / "history").mkdir()
    kept = {"content": {"strategies": [{"name": "orb", "verdict": "losing"}]}}
    (tmp_path / "history" / "summary.json").write_text(json.dumps(kept))
    assert readiness.candle_verdicts(tmp_path) == {"orb": "losing"}
    readiness.save_limits(tmp_path, 3000, 600)
    s = readiness.summary(tmp_path)
    assert s["met"] == 1 and s["limits"]["max_loss"] == 600.0
    assert "0 of 9" not in readiness.format_summary(s) and "[yes] Your own limits" in (
        readiness.format_summary(s)
    )
    assert readiness.headline(8, [readiness._orders()] * 9).startswith("Every line holds but")


def test_what_happens_when(tmp_path):
    from datetime import date

    from spy0dte.models import ET

    def at_noon(day):
        from datetime import datetime

        return datetime(day.year, day.month, day.day, 12, 0, tzinfo=ET)

    # Nothing recorded yet, on a Sunday: every count starts with Monday
    sunday = date(2026, 10, 4)
    a = readiness.ahead(tmp_path, at_noon(sunday), tmp_path)
    assert (a["today"], a["counting_from"], a["reached"]) == ("2026-10-04", "2026-10-05", [])
    by = {w["key"]: w for w in a["waiting"]}
    assert (by["grades"]["have"], by["grades"]["need"], by["grades"]["on"]) == (0, 8, "2026-10-14")
    assert by["ml"]["on"] == by["live"]["on"] == by["steady"]["on"] == "2026-10-16"  # ten days
    assert by["skip"]["need"] == 18 and by["days"]["on"] == "2026-11-30"  # 40, over Thanksgiving
    assert "freeze" not in by  # none declared here
    assert [w["on"] for w in a["waiting"]] == sorted(w["on"] for w in a["waiting"])  # soonest first
    # On a trading day not yet scored, today is the first day counted
    assert readiness.ahead(tmp_path, at_noon(date(2026, 10, 5)), tmp_path)["counting_from"] == (
        "2026-10-05"
    )
    # A freeze on the trading code is one more thing with a date
    freeze = {"until": "2026-10-09", "code": "any"}
    (tmp_path / "freeze.json").write_text(json.dumps(freeze))
    a = readiness.ahead(tmp_path, at_noon(sunday), tmp_path)
    assert a["waiting"][0]["key"] == "freeze" and a["waiting"][0]["on"] == "2026-10-09"
    # It's part of what the app is given, and the report in the terminal
    s = readiness.summary(tmp_path)
    assert s["ahead"]["waiting"] and "What happens when" in readiness.format_summary(s)
