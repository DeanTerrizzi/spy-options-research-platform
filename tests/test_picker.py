from datetime import date, datetime, timedelta

from conftest import TRADING_DAY, at

from spy0dte import scoreboard
from spy0dte.picker import (
    Picks,
    format_walk_forward,
    load_picks,
    pick,
    save_picks,
    walk_forward,
)
from spy0dte.scoreboard import DayScore, format_scoreboard, scores

DAYS = [TRADING_DAY + timedelta(days=n) for n in range(8)]


def score(pnl, trades=2):
    return DayScore(trades, int(pnl > 0) * trades, pnl, 1.0, 0.0)


def table(pnls: dict[str, list[float]]) -> dict[date, dict[str, DayScore]]:
    return {d: {name: score(p[i]) for name, p in pnls.items()} for i, d in enumerate(DAYS)}


def test_picks_need_enough_days_then_take_the_recent_winners():
    t = table({"steady": [5] * 8, "lucky": [-5, -5, -5, -5, 30, -5, -5, -5], "bad": [-3] * 8})
    assert pick(t, DAYS[3], "default").strategies == ["default"]  # only 3 days before
    picks = pick(t, DAYS[5], "default", top=3)
    assert picks.strategies == ["steady", "lucky"]  # lucky: -20 + 30 = +10 over 5 days
    assert picks.through == DAYS[4] and "steady $25.00" in picks.reason
    only_losers = table({"bad": [-3] * 8})
    assert pick(only_losers, DAYS[7], "default").strategies == ["default"]


def test_picks_skip_strategies_that_barely_traded():
    t = {d: {"rare": score(50, trades=0), "busy": score(1, trades=2)} for d in DAYS}
    assert pick(t, DAYS[6], "default").strategies == ["busy"]


def test_walk_forward_shows_whether_picking_beats_running_everything():
    t = table({"steady": [5] * 8, "bad": [-3] * 8, "default": [0] * 8})
    test = walk_forward(t, "default")
    assert [d.day for d in test] == DAYS[5:]  # the first 5 days only build history
    assert all(d.picks == ["steady"] and d.picked == 5 for d in test)
    assert all(abs(d.everything - 2 / 3) < 1e-9 for d in test)
    assert "Total" in format_walk_forward(test)


def test_picks_are_saved_for_the_paper_trader(tmp_path):
    save_picks(tmp_path, Picks(["orb", "iron-condor"], TRADING_DAY, "best over 10 days"))
    loaded = load_picks(tmp_path)
    assert loaded.strategies == ["orb", "iron-condor"] and loaded.through == TRADING_DAY


def test_scoreboard_runs_each_finished_day_once(tmp_path, monkeypatch):
    calls = []

    def fake_run(data_dir, day, names):
        calls.append(day)
        return {n: score(1.0) for n in names}, []

    monkeypatch.setattr(scoreboard, "run_day_records", fake_run)
    evening = datetime.combine(DAYS[1], datetime.min.time()).replace(
        hour=17, tzinfo=at(0, 0).tzinfo
    )
    scores(tmp_path, DAYS[:2], evening, log=lambda _: None)
    scores(tmp_path, DAYS[:2], evening, log=lambda _: None)
    assert calls == [DAYS[0], DAYS[1]]  # the second time, both came from the saved files
    # The trades for machine learning are saved with them; without them, a day runs again.
    records = tmp_path / "ml" / "records" / f"{DAYS[0]}.json"
    assert records.exists()
    records.unlink()
    scores(tmp_path, DAYS[:2], evening, log=lambda _: None)
    assert calls == [DAYS[0], DAYS[1], DAYS[0]]

    midday = evening.replace(hour=12)
    scores(tmp_path, [DAYS[2]], midday.replace(day=DAYS[2].day), log=lambda _: None)
    scores(tmp_path, [DAYS[2]], midday.replace(day=DAYS[2].day), log=lambda _: None)
    assert calls.count(DAYS[2]) == 2  # a day still in progress is never saved

    monkeypatch.setattr(scoreboard, "code_version", lambda: "changed")
    scores(tmp_path, DAYS[:1], evening, log=lambda _: None)
    assert calls.count(DAYS[0]) == 3  # new code: run again
    assert "Green days" in format_scoreboard(scores(tmp_path, DAYS[:1], evening, lambda _: None))


def test_the_evening_run_records_itself_and_tells_of_a_failed_step(tmp_path, monkeypatch, capsys):
    import sys

    import pytest

    import spy0dte.notify
    from spy0dte import nightly, picker

    told = []
    monkeypatch.setattr(
        spy0dte.notify, "notify", lambda title, message: told.append((title, message))
    )

    def a_night(data_dir, run, tell=None):  # the run's steps, in miniature
        with run.step("score the day for every strategy", must=True):
            pass
        with run.step("grade the strategies"):
            raise KeyError("orb")
        if tell:
            tell("SPY bot: tomorrow's strategies", "Next: orb")

    monkeypatch.setattr(picker, "evening", a_night)
    # As the service runs it: the picks are announced, and so is the step that failed
    monkeypatch.setattr(sys, "argv", ["spy0dte-pick", "--data", str(tmp_path), "--notify"])
    picker.main()
    assert [title for title, _ in told] == [
        "SPY bot: tomorrow's strategies",
        "SPY bot: the evening run",
    ]
    assert "1 of 2 steps failed (grade the strategies)" in told[1][1]
    (kept,) = nightly.runs(tmp_path)
    assert kept["state"] == "done" and [s["status"] for s in kept["steps"]] == ["ok", "failed"]
    assert "The evening run: 1 of 2 steps failed" in capsys.readouterr().out
    # By hand, without --notify: recorded just the same, and nobody is told
    told.clear()
    monkeypatch.setattr(sys, "argv", ["spy0dte-pick", "--data", str(tmp_path)])
    picker.main()
    assert told == [] and nightly.runs(tmp_path)[0]["failed"] == 1

    # A step the rest is built on fails: the run stops, and it's still recorded and told
    def a_bad_night(data_dir, run, tell=None):
        with run.step("score the day for every strategy", must=True):
            raise ValueError("no quotes")

    monkeypatch.setattr(picker, "evening", a_bad_night)
    monkeypatch.setattr(sys, "argv", ["spy0dte-pick", "--data", str(tmp_path), "--notify"])
    with pytest.raises(ValueError):
        picker.main()
    assert told and "score the day for every strategy" in told[-1][1]
    assert nightly.runs(tmp_path)[0]["steps"][0]["detail"] == "ValueError: no quotes"


def test_the_evening_message_names_what_trades_next(tmp_path):
    """Strategies chosen in the app trade, not the automatic picks: it names them."""
    from datetime import date

    from spy0dte.picker import Picks, save_manual, tomorrow_message
    from spy0dte.scoreboard import DayScore

    day = date(2026, 10, 26)
    table = {
        day: {
            "orb-day": DayScore(1, 1, 118.76, 1.0, 0.0),
            "noise-area": DayScore(2, 1, -3.0, 2.0, 0.0),
        }
    }
    picks = Picks(["vwap-trend-day", "breadth-breakout"], day, "best lately", "recent")
    assert tomorrow_message(tmp_path, table, day, picks) == (
        "Today's best: orb-day $118.76. Next: vwap-trend-day, breadth-breakout"
    )
    save_manual(tmp_path, ["noise-area", "supertrend", "trend-pullback", "power-hour"])
    assert tomorrow_message(tmp_path, table, day, picks) == (
        "Next: the 4 you chose in the app (noise-area, supertrend, trend-pullback and 1 more)."
    )
    save_manual(tmp_path, [], everything=True)
    assert tomorrow_message(tmp_path, table, day, picks).startswith("Next: every strategy (")
