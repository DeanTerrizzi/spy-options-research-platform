"""The search for an edge: a model of every entry, walked forward over the minute history."""

import math
from collections import deque
from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import at
from test_history import bar
from test_premium import index_file

from spy0dte import edge as e
from spy0dte import history as h
from spy0dte.strategies import STRATEGIES

START = date(2025, 1, 6)
FAST = {"learning_rate": 0.2, "max_leaf_nodes": 7, "min_samples_leaf": 20, "l2_regularization": 0.0}


@pytest.fixture(autouse=True)
def small(monkeypatch):
    """Models quick enough for tests, on a walk short enough to make by hand."""
    monkeypatch.setattr(e, "PARAMS", FAST)
    monkeypatch.setattr(e, "ROUNDS", 40)
    monkeypatch.setattr(e, "FIRST_TRAIN", 20)
    monkeypatch.setattr(e, "REFIT_DAYS", 5)


def a_day(i: int) -> date:
    return START + timedelta(days=i)


def rows_of(day, entries, names=("orb-5",)) -> e.Rows:
    """A day's entries: each (strategy index, minute after 10:00, minutes held, R, facts)."""
    start = at(10, 0, day=day).timestamp()
    facts = np.zeros((len(entries), len(e.FACTS)), dtype=np.float32)
    for i, entry in enumerate(entries):
        facts[i, : len(entry[4])] = entry[4]
    return e.Rows(
        day,
        list(names),
        np.array([x[0] for x in entries], dtype=np.int16),
        np.array([start + 60 * x[1] for x in entries], dtype=np.float64),
        np.array([start + 60 * (x[1] + x[2]) for x in entries], dtype=np.float64),
        np.ones(len(entries), dtype=np.int8),
        np.full(len(entries), 0.5, dtype=np.float32),  # a 50-cent stop
        np.array([0.5 * x[3] for x in entries], dtype=np.float32),
        facts,
    )


def table_of(rows: e.Rows) -> dict:
    return {"names": rows.names, "strategy": rows.strategy, "time": rows.time, "exit": rows.exit,
            "direction": rows.direction, "risk": rows.risk, "move": rows.move,
            "facts": rows.facts}  # fmt: skip


def world(days: int, per_day: int = 60, knows: bool = True, seed: int = 0) -> list[e.Rows]:
    """Days of entries by a scalp and a day trade. If the first fact `knows`, entries with
    it above zero go a stop and a half their way and the others half a stop against;
    otherwise every entry is noise around nothing."""
    rng = np.random.default_rng(seed)
    made = []
    for i in range(days):
        entries = []
        for j in range(per_day):
            fact = float(rng.normal())
            noise = float(rng.normal(0, 0.4))
            r = (1.5 if fact > 0 else -0.5) + noise if knows else noise
            entries.append((j % 2, 5 * j, 3, r, [fact, float(rng.normal())]))
        made.append(rows_of(a_day(i), entries, names=("orb-5", "donchian-breakout")))
    return made


def saved_world(tmp_path, days: int, **how) -> list[e.Rows]:
    made = world(days, **how)
    for rows in made:
        e.save_rows(tmp_path, rows.day, table_of(rows), h.version())
    return made


# --- each day's entries ---


def test_an_entrys_facts_are_kept_as_the_replay_notes_it(tmp_path):
    day = date(2026, 9, 22)  # a Tuesday
    index_file(tmp_path, [(date(2026, 9, 21), 9.0, 16.0), (day, 12.6, 15.0)])
    note = e.Noter(tmp_path, day)
    assert (note.at_open, note.before) == (12.6, 16.0)
    strategy = STRATEGIES["orb-5"]()
    candles = [bar(at(9, 30 + i, day=day), 700 + i * 0.1, 700.3 + i * 0.1, 699.9 + i * 0.1,
                   700.2 + i * 0.1) for i in range(10)]  # fmt: skip
    strategy.recent = deque(candles, maxlen=30)
    strategy._day_open, strategy._day_high, strategy._day_low = 700.0, 701.2, 699.9
    setup = SimpleNamespace(direction=1, stop=700.6, target=702.1)
    snap = SimpleNamespace(ema_fast=700.9, ema_slow=700.6, vwap=700.5, rsi=62.0, atr=0.25)
    ctx = SimpleNamespace(now=at(9, 40, 6, day=day), daily=None)
    note("orb-5", strategy, setup, candles[-1], snap, ctx)
    [row] = note.facts["orb-5"]
    fact = dict(zip(e.FACTS, row, strict=True))
    assert len(row) == len(e.FACTS) == 26
    assert fact["minutes_since_open"] == 10 and fact["is_call"] == 1.0
    assert fact["rsi_momentum"] == 12.0 and fact["vwap_distance"] == pytest.approx(
        (701.1 - 700.5) / 0.25
    )
    assert fact["reward_risk"] == pytest.approx(
        1.0 / 0.5
    )  # a dollar to the target, 50 cents to the stop
    assert (fact["vix1d_open"], fact["vix1d_prev"], fact["weekday"]) == (12.6, 16.0, 1.0)
    # Of the day's priced move (SPY x 12.6% a year / sqrt(252)), the range so far has used:
    assert fact["move_used"] == pytest.approx(1.3 / (701.1 * 0.126 / math.sqrt(252)))
    assert fact["day_trade"] == 0.0 and fact["hold_minutes"] > 0
    assert set(e.PHRASES) == set(e.LEARNED) and e.LEARNED[-1] == "strategy"
    # Then how the entry went; one the bot wouldn't have taken is left out
    went = h.Followed(ctx.now.timestamp(), 1, 0.5, 0.75, 4.0, "target", ctx.now.timestamp() + 240)
    note("orb-5", strategy, setup, candles[-1], snap, ctx)
    note.kept("orb-5", [went, None])
    found = note.table()
    assert found["names"] == ["orb-5"] and found["facts"].shape == (1, 26)
    assert (found["risk"][0], found["move"][0], found["direction"][0]) == (0.5, 0.75, 1)
    # Saved and read back, for the current code only
    e.save_rows(tmp_path, day, found, h.version())
    back = e.load_rows(tmp_path, day)
    assert len(back) == 1 and back.names == ["orb-5"] and back.facts[0, 0] == 10
    assert e.learn_days(tmp_path) == [day]
    e.save_rows(tmp_path, day, found, "older-code")
    assert e.load_rows(tmp_path, day) is None
    e.save_rows(tmp_path, day, None, h.version())  # a day without a table: nothing kept
    assert e.learn_days(tmp_path) == []


def test_a_fact_that_cant_be_had_costs_the_days_table_not_the_candle_test(tmp_path):
    note = e.Noter(tmp_path, a_day(0))
    assert math.isnan(note.at_open) and math.isnan(note.before)  # no file from Cboe: unknown
    note("orb-5", SimpleNamespace(), SimpleNamespace(), None, None, None)  # nothing to read
    note.kept("orb-5", [None])
    assert note.failed.startswith("orb-5:") and note.table() is None
    # ...and a replay that noted entries without their facts
    quiet = e.Noter(tmp_path, a_day(0))
    quiet.kept("orb-5", [None, None])
    assert "facts for 0 of 2 entries" in quiet.failed and quiet.table() is None


def test_vix1d_comes_from_cboes_file_or_the_feeds_minutes(tmp_path):
    mon, tue, wed = date(2026, 9, 21), date(2026, 9, 22), date(2026, 9, 23)
    index_file(tmp_path, [(mon, 9.0, 16.0), (tue, 12.6, 15.0)])
    assert e.day_levels(tmp_path, tue) == (12.6, 16.0)
    # Cboe hasn't Wednesday yet (the evening run comes first): the feed's first minute
    levels = [
        bar(at(9, 31 + i, day=wed), 11.0 + i, 11.5 + i, 10.5 + i, 11.2 + i, "VIX1D")
        for i in range(3)
    ]
    h.save_minutes(tmp_path, "VIX1D", levels)
    assert e.day_levels(tmp_path, wed) == (11.0, 15.0)
    # A close "before" from more than a long weekend ago isn't the evening before
    far = date(2026, 10, 5)
    at_open, before = e.day_levels(tmp_path, far)
    assert math.isnan(at_open) and math.isnan(before)


def test_how_entries_have_been_going_is_known_only_from_before():
    # Four days of ten entries by one strategy, ten minutes apart and held five: all a stop
    # their way on the first three days, and on the fourth 1, 2, 3 ... stops
    days_ = [rows_of(a_day(i), [(0, 10 * j, 5, 1.0, []) for j in range(10)]) for i in range(3)]
    days_.append(rows_of(a_day(3), [(0, 10 * j, 5, float(j + 1), []) for j in range(10)]))
    found = e.lately(days_)
    assert list(found) == [a_day(i) for i in range(4)] and found[a_day(3)].shape == (10, 4)
    names = list(e.LATELY)
    over = {k: found[a_day(3)][:, names.index(k)] for k in names}
    # Three days before it: enough to say how they went, for everyone and for the strategy
    assert (over["everyone_lately"] == 1.0).all() and (over["strategy_lately"] == 1.0).all()
    assert np.isnan(found[a_day(2)][:, :2]).all()  # only two days before the third: unknown
    # During the day, only the entries already over count: the sixth entry knows five
    assert np.isnan(over["everyone_today"][:5]).all()
    assert over["everyone_today"][5] == pytest.approx((1 + 2 + 3 + 4 + 5) / 5)
    assert over["everyone_today"][9] == pytest.approx(sum(range(1, 10)) / 9)
    # ...and the strategy's own, from its second
    assert np.isnan(over["strategy_today"][:2]).all() and over["strategy_today"][2] == 1.5
    # An entry over at the very moment of the next isn't known to it yet
    close = rows_of(a_day(4), [(0, 10 * j, 10, 1.0, []) for j in range(8)])
    late = e.lately([*days_, close])[a_day(4)]
    assert np.isnan(late[:6, 2]).all() and late[6, 2] == 1.0 and late[7, 2] == 1.0
    # The fourth day's own results are part of "lately" only for the day after
    assert late[0, 1] == pytest.approx((30 + 55) / 40) and e.lately([]) == {}


# --- trading a day's entries ---


def test_entries_are_taken_one_at_a_time_as_the_bot_would():
    rules = e._rules_of(["orb-5"])[0]
    assert rules.max_trades >= 2
    # Entries at 10:00, 10:05 and 10:30, each held 10 minutes
    rows = rows_of(a_day(0), [(0, 0, 10, 1.0, []), (0, 5, 10, -1.0, []), (0, 30, 10, 2.0, [])])
    everything = e.taken(rows, np.ones(3, dtype=bool))
    assert everything == [0, 2]  # still in the first at 10:05
    # As history.chosen takes them, from the same entries
    followed = [h.Followed(t, 1, 0.5, m, 10.0, "time", x)
                for t, m, x in zip(rows.time, rows.move, rows.exit, strict=True)]  # fmt: skip
    assert [f.time for f in h.chosen(followed, rules)] == [rows.time[i] for i in everything]
    # Skipping the first leaves the bot free for the one it would have missed
    assert e.taken(rows, np.array([False, True, True])) == [1, 2]
    assert e.taken(rows, np.zeros(3, dtype=bool)) == []
    # A strategy's daily limit holds, each strategy on its own
    many = rows_of(a_day(0), [(i % 2, 20 * (i // 2), 5, 1.0, []) for i in range(40)],
                   names=("orb-5", "donchian-breakout"))  # fmt: skip
    picked = e.taken(many, np.ones(40, dtype=bool))
    limits = [r.max_trades for r in e._rules_of(["orb-5", "donchian-breakout"])]
    assert [sum(many.strategy[i] == s for i in picked) for s in (0, 1)] == [
        min(20, m) for m in limits
    ]


# --- the model ---


def test_a_model_learns_what_holds_up_and_keeps_to_the_average_when_nothing_does():
    knowing = e.train(world(40), "v")
    assert knowing.rounds > 0 and knowing.days == 40 and knowing.entries == 40 * 60
    assert knowing.trained_through == a_day(39) and knowing.codes == {
        "donchian-breakout": 0,
        "orb-5": 1,
    }
    test = world(1, seed=9)[0]
    forecast = knowing.forecast(test)
    good = test.facts[:, 0] > 0
    assert forecast[good].mean() > 1.2 and forecast[~good].mean() < -0.2
    assert knowing.leans_on[0][0] == "minutes_since_open" and knowing.leans_on[0][1] > 0.9
    # "Its best 5%" starts where the held-out days' forecasts did, in dollars before costs
    assert 1.0 < knowing.best_from < 2.5  # in stops: the entries that went a stop and a half
    # Noise: no number of trees forecasts the held-out days better than the average does
    blind = e.train(world(40, knows=False), "v")
    assert blind.rounds == 0 and blind.gbm is None and blind.best_from == math.inf
    assert np.allclose(blind.forecast(test), blind.average) and abs(blind.average) < 0.05
    assert blind.leans_on == []
    # Too few entries to learn from at all
    few = e.train(world(3, per_day=5), "v")
    assert few.rounds == 0 and few.entries == 15
    # A strategy it never saw is forecast without knowing which it is
    stranger = rows_of(
        a_day(50), [(0, 0, 3, 1.0, [1.0]), (0, 9, 3, 1.0, [-1.0])], names=("vwap-trend",)
    )
    up, down = knowing.forecast(stranger)
    assert up > 1.0 and down < 0.0


def test_the_walk_never_forecasts_a_day_with_a_model_that_saw_it(tmp_path):
    made = saved_world(tmp_path, 32)
    notes = []
    assert e.walk(tmp_path, notes.append) == 12  # days 20 to 31, in blocks of five
    # Three blocks: models of the first 20, 25 and 30 days
    assert [n.split(" days through ")[0].split(" of ")[1] for n in notes] == ["20", "25", "30"]
    assert all("trees" in n for n in notes)
    for index, trained_on in ((20, 20), (24, 20), (25, 25), (31, 30)):
        rows = made[index]
        kept = e.load_forecast(tmp_path, rows, a_day(trained_on - 1), trained_on)
        assert kept["trained_through"] == str(a_day(trained_on - 1)) and len(kept["r"]) == len(rows)
        assert e.load_forecast(tmp_path, rows, a_day(trained_on), trained_on + 1) is None
    # The latest block's model is kept, for the days still to come in it
    model = e.load_model(tmp_path)
    assert (model.days, model.trained_through) == (30, a_day(29))
    assert e.walk(tmp_path, notes.append) == 0 and len(notes) == 3  # nothing new: nothing done
    # The next day is in the same block: forecast by the kept model, without training
    new = world(33)[32]
    e.save_rows(tmp_path, new.day, table_of(new), h.version())
    assert e.walk(tmp_path, notes.append) == 1 and len(notes) == 3
    # Three more fill the block; the day after starts a new one, and a new model
    for rows in world(36)[33:]:
        e.save_rows(tmp_path, rows.day, table_of(rows), h.version())
    assert e.walk(tmp_path, notes.append) == 3 and len(notes) == 4
    assert e.load_model(tmp_path).days == 35
    # A day whose entries changed is forecast again, with its block
    changed = world(36, seed=5)[22]
    e.save_rows(tmp_path, changed.day, table_of(changed), h.version())
    assert e.walk(tmp_path, notes.append) == 1
    # Before there are enough days to learn from, nothing is forecast
    assert e.walk(tmp_path / "none", notes.append) == 0


# --- what it adds up to ---


def test_a_day_is_traded_by_its_forecasts_and_set_against_its_own_kind():
    # A scalp's three entries and a day trade's two; the model forecasts R for each
    rows = rows_of(a_day(0), [
        (0, 0, 5, 2.0, []), (0, 10, 5, -1.0, []), (0, 20, 5, 1.0, []),
        (1, 0, 60, 3.0, []), (1, 90, 60, -1.0, []),
    ], names=("vwap-pullback", "donchian-breakout"))  # fmt: skip
    forecast = {"r": np.array([1.0, 0.1, -0.5, 2.0, 0.05], dtype=np.float32), "best_from": 1.5,
                "rounds": 12}  # fmt: skip
    found = e.score_day(rows, forecast, drag=0.76)  # costs: $3.00 a trade
    # A model that kept to the average has no opinion of any entry, so it trades nothing
    blank = e.score_day(rows, forecast | {"rounds": 0}, drag=0.76)
    assert blank["expected"]["trades"] == blank["best"]["trades"] == 0
    assert blank["everything"] == found["everything"] and not any(r[0] for r in blank["rungs"])
    # A stop is 50 cents, so a contract makes $25 a stop, less $3
    made = [47.0, -28.0, 22.0, 72.0, -28.0]
    assert found["entries"] == 5 and found["everything"] == [5, sum(made)]
    # It expected a profit where it forecast more than $3 before costs: 1.0 and 2.0 stops
    chance = pytest.approx((47 - 28 + 22) / 3 + (72 - 28) / 2, abs=0.01)  # an average of each kind
    assert found["expected"] == {"passed": 2, "trades": 2, "pnl": 47.0 + 72.0, "chance": chance,
                                 "day_trades": 1}  # fmt: skip
    # Its best: forecasts of $40 or more before costs: only the day trade's 2.0 stops
    assert found["best"] == {"passed": 1, "trades": 1, "pnl": 72.0, "chance": 22.0, "day_trades": 1}
    # Each entry on the rung of what was expected of it, with what was expected and what came
    assert [r[0] for r in found["rungs"]] == [1, 0, 0, 1, 1, 0, 0, 2]
    assert found["rungs"][0] == [1, -15.5, 22.0] and found["rungs"][-1] == [2, 22.0 + 47.0, 119.0]


def test_the_search_is_judged_on_days_the_model_hadnt_seen(tmp_path, monkeypatch):
    saved_world(tmp_path, 60)
    e.walk(tmp_path, lambda _: None)
    found = e.summary(tmp_path)
    expected, best = found["rules"]
    assert (found["days"], found["test_days"], found["first_test"]) == (60, 40, str(a_day(20)))
    assert found["entries"] == 60 * 60 and found["cost"] == h.COST
    # The fact that knows is found: it trades about half the entries, and they make money
    assert expected["key"] == "expected" and 0.4 < expected["passed"] < 0.6
    assert (
        expected["verdict"] == "promising" and expected["per_trade"] > 20 and expected["informed"]
    )
    assert best["key"] == "best" and 0 < best["passed"] < 0.15 and best["verdict"] == "promising"
    assert found["everything"]["per_day"] < expected["per_day"]
    # What it expected is about what came, rung by rung
    top = found["ladder"][-1]
    assert (top["from"], top["to"]) == (2.0, None) and top["entries"] > 500
    assert top["made"] == pytest.approx(top["expected"], rel=0.25)
    assert found["model"]["rounds"] > 0 and found["model"]["leans_on"][0][0] == "minutes_since_open"
    assert found["model"]["leans_on"][0][2] == "later in the day"
    assert found["verdict"].startswith("It found something, as far as candles can tell")
    report = e.format_report(found)
    assert (
        "When it expects a profit" in report
        and "promising" in report
        and "more than luck" in report
    )
    assert "It leans most on: later in the day" in report
    assert e.headline(found).startswith("The search for an edge: It found something")


def test_noise_finds_nothing_and_says_so(tmp_path):
    saved_world(tmp_path, 45, knows=False)
    notes = []
    found = e.update(tmp_path, notes.append)
    assert (
        notes[0].endswith("nothing held up: the average.")
        and notes[-1] == "Forecast 25 days of entries."
    )
    expected, best = found["rules"]
    # Next to nothing was expected to make money after costs, so next to nothing was traded
    assert expected["passed"] < 0.02 and expected["trades"] < 20
    assert expected["verdict"] != "promising" and not expected["informed"]
    assert best["verdict"] != "promising"
    assert found["verdict"].startswith("Not so far. The model has learned 5 times, a month apart")
    assert found["trainings"]["count"] == 5 and found["facts"] == len(e.LEARNED) == 31
    assert found["verdict"].endswith(
        "It learns again every month, and every new day is another test."
    )
    # Kept for the app, until the days or the forecasts change
    assert e.load(tmp_path) == found
    extra = world(46, knows=False)[45]
    e.save_rows(tmp_path, extra.day, table_of(extra), h.version())
    assert e.load(tmp_path) is None
    # Too few days to start
    early = e.summary(tmp_path / "none")
    assert early["test_days"] == 0 and early["verdict"].startswith(
        "Not started: the first model needs 20 days"
    )
    assert e.format_report(early) == early["verdict"]


def test_the_verdict_says_what_the_test_days_showed():
    def rule(key, **changes):
        row = {"key": key, "passed": 0.012, "trades": 900, "per_day": -4.2, "low": -9.0,
               "high": -1.0, "verdict": "losing", "edge": 3.1, "edge_low": -1.0,
               "informed": False, "traded_days": 80}  # fmt: skip
        return row | changes

    found = {"test_days": 683, "days": 933, "trainings": {"count": 33, "held_up": 4},
             "rules": [rule("expected"), rule("best", per_day=-6.5)]}  # fmt: skip
    text = e.verdict(found)
    assert text.startswith(
        "Not so far. The model has learned 33 times, a month apart, each time from all the days "
        "before; 4 times did what it learned forecast the days held out from it better than the "
        "plain average, by more than luck."
    )
    assert (
        "Over 683 test days, each forecast by a model that hadn't seen it, it expected a profit "
        "after costs on 1.20% of entries, and trading those lost $4.20 a day." in text
    )
    # A model that never learned anything that held up had nothing to trade on
    idle = [rule("expected", trades=0, passed=0.0), rule("best", edge=None)]
    never = found | {"trainings": {"count": 33, "held_up": 0}, "rules": idle}
    text_never = e.verdict(never)
    assert "before; never did what it learned" in text_never
    assert "So over 683 test days it had nothing to trade on." in text_never
    assert "only once did what it learned" in e.verdict(
        found | {"trainings": {"count": 33, "held_up": 1}}
    )
    assert "Its best 5%" not in text  # ahead of its kind, but by no more than luck: left unsaid
    # A model that tells better from worse, without making money
    knows = found | {"rules": [rule("expected"), rule("best", informed=True, per_day=-2.0)]}
    text = e.verdict(knows)
    assert (
        "It did tell better entries from worse" in text and "more than luck would explain" in text
    )
    assert "they still came to −$2.00 a day: not enough to pay the costs." in text
    # A gain that could be luck
    maybe = found | {
        "rules": [rule("expected", per_day=5.0, verdict="unclear"), rule("best", edge=-2.0)]
    }
    text = e.verdict(maybe)
    assert "trading those made +$5.00 a day, which could be luck." in text
    # ...and one that isn't
    gain = found | {
        "rules": [rule("expected", per_day=14.0, low=3.0, verdict="promising"), rule("best")]
    }
    assert e.verdict(gain).startswith(
        "It found something, as far as candles can tell: over 683 test days"
    )
    assert f"(+$3.00), allowing for the {e.TRIED} tries so far" in e.verdict(gain)
    assert len(e.RULES) * e.RECIPE == e.TRIED  # each recipe tried on these days raises the bar


def test_the_machine_learning_page_shows_the_search(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from spy0dte.app.server import create_app

    client = TestClient(create_app(tmp_path))
    assert client.get("/api/ml").json()["edge"] is None  # nothing kept yet
    saved_world(tmp_path, 30)
    found = e.update(tmp_path, lambda _: None)
    monkeypatch.setattr(e, "summary", lambda data_dir: 1 / 0)  # shown as kept, not worked out
    shown = client.get("/api/ml").json()["edge"]
    assert shown["test_days"] == 10 and shown["verdict"] == found["verdict"]
    assert [r["key"] for r in shown["rules"]] == ["expected", "best"]
    monkeypatch.setattr(e, "load", lambda data_dir: 1 / 0)
    assert client.get("/api/ml").json()["edge"] is None  # the page loads without it
