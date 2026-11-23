import json
from datetime import date, timedelta

import pytest
from conftest import TRADING_DAY, at

from spy0dte import exits

NO_TARGET_ALL_DAY = {"label": "no target, all day", "target": None, "trail": "own", "hold": None}
TWO_TO_ONE = {"label": "2:1, trailing 1R", "target": 2.0, "trail": 1.0, "hold": "own"}


def _chosen(data_dir, day, found):
    exits.save(data_dir, day, {"made": "then", "exits": found})


def test_an_exit_becomes_the_settings_it_changes():
    assert exits.settings_of(None) == {} == exits.settings_of({"target": "own"})
    assert exits.settings_of(NO_TARGET_ALL_DAY) == {
        "fixed_target_r": exits.NO_TARGET, "max_hold": exits.ALL_DAY}  # fmt: skip
    assert exits.settings_of(TWO_TO_ONE) == {"fixed_target_r": 2.0, "trail_r": 1.0}
    held = exits.settings_of({"target": "own", "trail": 0.0, "hold": 60})
    assert held == {"trail_r": 0.0, "max_hold": timedelta(minutes=60)}


def test_a_day_trades_the_latest_choice_made_for_it_or_before(tmp_path):
    assert exits.in_force(tmp_path, TRADING_DAY) == {}  # nothing chosen yet: their own
    _chosen(tmp_path, date(2026, 10, 28), {"vwap-trend": NO_TARGET_ALL_DAY})
    _chosen(tmp_path, date(2026, 11, 26), {"vwap-trend": TWO_TO_ONE})
    (tmp_path / exits.FOLDER / "notes.json").write_text("{}")  # not a day: ignored
    assert exits.in_force(tmp_path, date(2026, 10, 27)) == {}
    assert exits.in_force(tmp_path, date(2026, 10, 28))["vwap-trend"] == NO_TARGET_ALL_DAY
    assert exits.in_force(tmp_path, date(2026, 11, 6))["vwap-trend"] == NO_TARGET_ALL_DAY
    # from Nov 9 an exit that isn't a reward : risk alone gives way to 2:1 held to the close
    assert exits.in_force(tmp_path, date(2026, 11, 25))["vwap-trend"] == exits.RR_FALLBACK
    assert exits.in_force(tmp_path, date(2026, 12, 1))["vwap-trend"] == exits.RR_FALLBACK
    assert exits.latest(tmp_path, date(2026, 12, 1))["day"] == "2026-11-26"


def test_only_strategies_the_tests_follow_get_chosen_exits():
    assert exits.changes("vwap-trend", NO_TARGET_ALL_DAY)["max_hold"] == exits.ALL_DAY
    assert exits.changes("vwap-trend", None) == {}
    assert exits.changes("vwap-pullback", NO_TARGET_ALL_DAY) == {}  # the baseline, unchanged
    assert exits.changes("supertrend", NO_TARGET_ALL_DAY) == {}  # moves its own stop
    assert exits.changes("calm-condor", NO_TARGET_ALL_DAY) == {}  # a spread
    assert exits.changes("my-own", NO_TARGET_ALL_DAY) == {}  # built in the app: the owner's
    assert exits.changes("no-such-strategy", NO_TARGET_ALL_DAY) == {}
    made = exits.maker("vwap-trend", TWO_TO_ONE, strike_offset=1)()
    assert (made.s.fixed_target_r, made.s.trail_r, made.s.strike_offset) == (2.0, 1.0, 1)
    own = exits.maker("supertrend", TWO_TO_ONE)()
    assert own.s.fixed_target_r == 0.0  # its own target, untouched


def test_a_choice_trades_from_the_first_day_the_bot_hasnt_started():
    assert exits.first_open_day(at(8, 0)) == TRADING_DAY  # a Monday morning, before 9:20
    assert exits.first_open_day(at(16, 30)) == TRADING_DAY + timedelta(days=1)
    friday = at(17, 0, day=date(2026, 10, 2))
    assert exits.first_open_day(friday) == date(2026, 10, 5)  # over the weekend
    assert exits.first_open_day(at(10, 0, day=date(2026, 11, 26))) == date(2026, 11, 27)


def test_the_scoreboard_backtests_a_day_with_the_exits_it_traded(tmp_path, monkeypatch):
    from spy0dte import backtest, scoreboard

    _chosen(tmp_path, TRADING_DAY, {"vwap-trend": TWO_TO_ONE})
    made = {}

    def run_many(events, strategies, **context):
        for wrapped in strategies:
            made[wrapped.inner.name] = wrapped.inner.s
        return []

    monkeypatch.setattr(backtest, "run_many", run_many)
    monkeypatch.setattr(backtest, "load_day", lambda data_dir, day: [])
    monkeypatch.setattr(scoreboard, "day_context", lambda data_dir, day: {})
    monkeypatch.setattr("spy0dte.ml.records_of", lambda names, wrapped, results: [])
    with pytest.raises(ValueError):  # no results for the names: only what was made matters
        scoreboard._run_day(tmp_path, TRADING_DAY, ["vwap-trend", "vwap-bounce"])
    assert (made["vwap-trend"].fixed_target_r, made["vwap-trend"].trail_r) == (2.0, 1.0)
    assert made["vwap-bounce"].fixed_target_r == 0.0  # not chosen: its own


def test_choices_are_kept_only_when_they_change_what_trades(tmp_path, monkeypatch):
    from spy0dte import reward_risk

    summary = {"next": {"first": "2023-01-03", "last": "2026-10-20", "days": 945, "exits": {
        "vwap-trend": {**NO_TARGET_ALL_DAY, "per_trade": -0.56, "own_per_trade": -2.8},
        "vwap-bounce": {"label": "its own exits", "target": "own", "trail": "own", "hold": "own"},
        "supertrend": {**TWO_TO_ONE, "per_trade": 9.5, "own_per_trade": 8.4},
        "vwap-pullback": {**TWO_TO_ONE, "per_trade": 1.0, "own_per_trade": -2.8},
    }}}  # fmt: skip
    monkeypatch.setattr(reward_risk, "load", lambda data_dir: summary)
    evening = at(16, 30, day=date(2026, 10, 27))
    said = reward_risk.choose_exits(tmp_path, evening)
    assert "1 strategy trades" in said and "no target, all day (1)" in said
    kept = json.loads((tmp_path / exits.FOLDER / "2026-10-28.json").read_text())
    assert list(kept["exits"]) == ["vwap-trend"]  # its own, own stops and the baseline left out
    assert kept["from"] == {"first": "2023-01-03", "last": "2026-10-20", "days": 945}
    # The same choice the next evening: nothing new kept, the first one stays in force
    reward_risk.choose_exits(tmp_path, at(16, 30, day=date(2026, 10, 28)))
    assert sorted(p.name for p in (tmp_path / exits.FOLDER).iterdir()) == ["2026-10-28.json"]
    summary["next"]["exits"]["vwap-trend"] = {**TWO_TO_ONE, "per_trade": 1, "own_per_trade": 0}
    reward_risk.choose_exits(tmp_path, at(16, 30, day=date(2026, 10, 28)))
    assert exits.in_force(tmp_path, date(2026, 10, 29))["vwap-trend"]["target"] == 2.0
    assert exits.in_force(tmp_path, date(2026, 10, 28))["vwap-trend"]["target"] is None
    monkeypatch.setattr(reward_risk, "load", lambda data_dir: None)
    assert "nothing chosen yet" in reward_risk.choose_exits(tmp_path, evening)


def _switch(data_dir, since, strategies):
    path = data_dir / exits.SWITCHED
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"since": since, "settings": {"entry_at_mid": True},
                                "strategies": strategies}))  # fmt: skip


def test_a_cheaper_way_switched_on_rides_along_from_its_first_day(tmp_path):
    _chosen(tmp_path, date(2026, 10, 28), {"vwap-trend": NO_TARGET_ALL_DAY})
    _switch(tmp_path, "2026-10-30", ["vwap-trend", "supertrend"])
    assert exits.in_force(tmp_path, date(2026, 10, 29)) == {"vwap-trend": NO_TARGET_ALL_DAY}
    on = exits.in_force(tmp_path, date(2026, 10, 30))
    assert on["vwap-trend"] == {**NO_TARGET_ALL_DAY, "settings": {"entry_at_mid": True}}
    assert on["supertrend"] == {"settings": {"entry_at_mid": True}}
    # An exit still only for the strategies the tests follow; the cheaper way for each it's on
    assert exits.changes("supertrend", on["supertrend"]) == {}
    assert exits.cheaper(on["supertrend"]) == {"entry_at_mid": True} and exits.cheaper(None) == {}
    own = exits.maker("supertrend", on["supertrend"])()
    assert own.s.entry_at_mid and own.s.fixed_target_r == 0.0
    trend = exits.maker("vwap-trend", on["vwap-trend"])()
    assert trend.s.entry_at_mid and trend.s.max_hold == exits.ALL_DAY
    assert not exits.maker("vwap-trend", exits.in_force(tmp_path, date(2026, 10, 29))
                           .get("vwap-trend"))().s.entry_at_mid  # fmt: skip
    # ...and it stays on under the 2:1 every strategy trades from Nov 9 without a ratio chosen
    later = exits.in_force(tmp_path, date(2026, 11, 9))["supertrend"]
    assert later == {"settings": {"entry_at_mid": True}, **exits.RR_FALLBACK}


def test_a_cheaper_way_in_force_is_not_taken_for_a_new_exit_choice(tmp_path, monkeypatch):
    from spy0dte import reward_risk

    summary = {
        "next": {
            "first": "2023-01-03",
            "last": "2026-10-20",
            "days": 945,
            "exits": {
                "vwap-trend": {**NO_TARGET_ALL_DAY, "per_trade": -0.56, "own_per_trade": -2.8}
            },
        }
    }
    monkeypatch.setattr(reward_risk, "load", lambda data_dir: summary)
    reward_risk.choose_exits(tmp_path, at(16, 30, day=date(2026, 10, 27)))
    _switch(tmp_path, "2026-10-29", ["vwap-trend", "supertrend"])
    reward_risk.choose_exits(tmp_path, at(16, 30, day=date(2026, 10, 29)))
    assert sorted(p.name for p in (tmp_path / exits.FOLDER).iterdir()) == ["2026-10-28.json"]


def test_from_november_9_every_strategy_exits_on_its_reward_to_risk(tmp_path):
    assert exits.in_force(tmp_path, date(2026, 11, 6)) == {}  # before: their own exits
    after = exits.in_force(tmp_path, date(2026, 11, 9))
    assert after["ema-cross"] == exits.RR_FALLBACK  # nothing chosen yet: the common 2:1
    made = exits.maker("ema-cross", after["ema-cross"])()  # a scalp of 10 minutes
    assert (made.s.fixed_target_r, made.s.trail_r, made.s.max_hold) == (2.0, 0.0, exits.ALL_DAY)
    # one that moves its own stops keeps doing so, under the target and the close
    assert exits.changes("psar-flip", after["psar-flip"]) == {
        "fixed_target_r": 2.0, "max_hold": exits.ALL_DAY}  # fmt: skip
    for kept in ("vwap-pullback", "calm-condor"):
        assert kept not in after  # the baseline; a spread
    three = {"label": "3:1, held to the close", "target": 3.0, "trail": 0.0, "hold": None,
             "per_trade": -1.2, "own_per_trade": -2.0}  # fmt: skip
    _chosen(tmp_path, date(2026, 11, 9), {"vwap-trend": three, "orb-day": TWO_TO_ONE})
    chosen = exits.in_force(tmp_path, date(2026, 11, 9))
    assert chosen["vwap-trend"] == three and exits.reward_risk_only(three)
    assert chosen["orb-day"] == exits.RR_FALLBACK  # not a ratio alone: 2:1 instead
    assert exits.changes("vwap-trend", three) == {
        "fixed_target_r": 3.0, "trail_r": 0.0, "max_hold": exits.ALL_DAY}  # fmt: skip
