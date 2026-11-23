import json
from datetime import timedelta

import pytest
from conftest import TRADING_DAY, at

from spy0dte import nightly


class Clock:
    """A stopwatch and a wall clock the tests move by hand."""

    def __init__(self):
        self.seconds = 0.0

    def timer(self):
        return self.seconds

    def wall(self):
        return at(18, 30) + timedelta(seconds=self.seconds)

    def pass_(self, seconds):
        self.seconds += seconds


def a_run(tmp_path, clock=None, said=None):
    clock = clock or Clock()
    said = said if said is not None else []
    return nightly.Run(tmp_path, at(18, 30), clock.timer, clock.wall, said.append), clock, said


def test_each_step_is_timed_and_a_failing_one_doesnt_stop_the_rest(tmp_path):
    run, clock, said = a_run(tmp_path)
    with run.step("score the day") as step:
        clock.pass_(42)
        step.note("6 recorded days")
    with run.step("grade the strategies"):
        clock.pass_(3)
        raise KeyError("orb")
    with run.step("make the safe copy") as step:
        clock.pass_(5)
        step.problem("couldn't reach gdrive:")
    assert said == ["Couldn't grade the strategies: KeyError('orb')"]
    assert [(s["doing"], s["status"], s["seconds"], s["detail"]) for s in run.steps] == [
        ("score the day", "ok", 42.0, "6 recorded days"),
        ("grade the strategies", "failed", 3.0, "KeyError: 'orb'"),
        ("make the safe copy", "problem", 5.0, "couldn't reach gdrive:"),
    ]
    # Saved after every step, and at the end the owner is told about the failure only
    told = []
    seen = run.finish(lambda *a: told.append(a))
    saved = json.loads((tmp_path / "nightly" / f"{TRADING_DAY}.json").read_text())
    assert saved["finished"] and saved["seconds"] == 50.0 and len(saved["steps"]) == 3
    assert (seen["state"], seen["ok"], seen["failed"], seen["problems"]) == ("done", 1, 1, 1)
    assert seen["headline"] == (
        "1 of 3 steps failed (grade the strategies); the rest ran, in 50 seconds."
    )
    assert told == [("SPY bot: the evening run", f"{seen['headline']} The app's Data page has it.")]


def test_a_step_the_rest_depends_on_stops_the_run_and_is_still_recorded(tmp_path):
    run, clock, said = a_run(tmp_path)
    with pytest.raises(ValueError), run.step("score the day", must=True):
        raise ValueError("no quotes")
    told = []
    seen = run.finish(lambda *a: told.append(a))
    assert seen["steps"][0]["status"] == "failed" and len(told) == 1
    assert nightly.load(tmp_path, TRADING_DAY)["steps"][0]["detail"] == "ValueError: no quotes"


def test_a_clean_run_says_nothing_and_a_handled_problem_raises_no_alarm(tmp_path):
    run, clock, _ = a_run(tmp_path)
    for doing in ("score the day", "pick tomorrow's strategies"):
        with run.step(doing):
            clock.pass_(330)
    told = []
    assert run.finish(lambda *a: told.append(a))["headline"] == "All 2 steps done in 11 minutes."
    with run.step("send the backup recorder its code") as step:
        step.problem("couldn't send it (ssh: connect to host ...)")
    seen = run.finish(lambda *a: told.append(a))
    assert told == [] and seen["headline"] == (
        "All 3 steps done in 11 minutes. 1 couldn't do its job tonight: send the backup "
        "recorder its code."
    )


def test_a_run_cut_off_shows_where_it_stopped(tmp_path):
    run, clock, _ = a_run(tmp_path)
    with run.step("score the day"):
        clock.pass_(60)
    with pytest.raises(KeyboardInterrupt), run.step("research exits"):
        clock.pass_(120)
        raise KeyboardInterrupt  # (or the Mac was shut: no error of the step's own)
    saved = nightly.load(tmp_path, TRADING_DAY)
    assert saved["finished"] is None and saved["steps"][1]["status"] == "stopped"
    # While it's recent it counts as still running; later, as stopped
    soon = nightly.runs(tmp_path, at(18, 40))[0]
    assert soon["state"] == "running" and soon["headline"] == "Running: step 2, research exits."
    later = nightly.runs(tmp_path, at(20, 0))[0]
    assert later["state"] == "stopped" and later["headline"].startswith(
        "It stopped at 6:33 PM without finishing, at step 2 (research exits)"
    )
    assert nightly.check(tmp_path, at(18, 40))["level"] == "wait"
    assert nightly.check(tmp_path, at(20, 0))["level"] == "warn"


def test_the_latest_runs_and_the_checklist_line(tmp_path):
    assert nightly.runs(tmp_path) == [] and nightly.check(tmp_path, at(8, 0)) is None
    assert nightly.format_runs([]).startswith("No evening run has been recorded yet")
    run, clock, _ = a_run(tmp_path)
    with run.step("score the day"):
        clock.pass_(30)
    run.finish()
    morning = at(8, 0, day=TRADING_DAY + timedelta(days=1))
    assert nightly.check(tmp_path, morning) == {
        "level": "ok",
        "detail": "Monday's run: Its one step done in 30 seconds.",
    }
    (tmp_path / "nightly" / "2026-09-29.json").write_text("not json")  # unreadable: left out
    (found,) = nightly.runs(tmp_path, morning)
    assert found["day"] == str(TRADING_DAY)
    report = nightly.format_runs([found])
    assert "[ ok ]    30.0s  score the day" in report
