"""Machine learning running by itself: saved trades, the nightly update, the walk-forward
test, and shadow mode."""

import json
import random
from datetime import timedelta

import pytest
from conftest import TRADING_DAY, at
from test_ml import fake_records

from spy0dte import ml
from spy0dte.features import FEATURES
from spy0dte.ml import (
    MLTradeFilter,
    ShadowFilter,
    has_records,
    load_mode,
    load_records,
    load_shadow,
    load_status,
    save_mode,
    save_records,
    summarize_walk_forward,
    update,
)


def _saved(tmp_path, records, version):
    by_day = {}
    for r in records:
        by_day.setdefault(r.day, []).append(
            {
                "strategy": r.strategy,
                "opened": at(10, 0, day=r.day).isoformat(),
                "features": r.features,
                "pnl": r.pnl,
            }  # fmt: skip
        )
    for day, rows in by_day.items():
        save_records(tmp_path, day, version, rows)
    return sorted(by_day)


def test_records_are_saved_per_day_and_code_version(tmp_path):
    rows = [{"strategy": "orb", "opened": at(10, 0).isoformat(), "features": {"a": 1.0}, "pnl": 5}]
    save_records(tmp_path, TRADING_DAY, "abc123", rows)
    assert has_records(tmp_path, TRADING_DAY, "abc123")
    assert not has_records(tmp_path, TRADING_DAY, "other") and not has_records(
        tmp_path, TRADING_DAY + timedelta(days=1), "abc123"
    )
    [record] = load_records(tmp_path, TRADING_DAY, "abc123")
    assert record.strategy == "orb" and record.pnl == 5 and record.opened == at(10, 0)
    assert load_records(tmp_path, TRADING_DAY, "other") is None


def test_the_update_waits_for_enough_data(tmp_path, monkeypatch):
    monkeypatch.setattr("spy0dte.scoreboard.code_version", lambda: "v1")
    days = _saved(tmp_path, fake_records(n=60), "v1")
    status = update(tmp_path, days, log=lambda _: None)
    assert status["trades"] == 60 and len(status["days"]) == 10 and "model" not in status
    assert load_status(tmp_path)["min_trades"] == ml.MIN_TRADES
    assert not (tmp_path / ml.MODEL_PATH).exists()


def test_the_update_tests_walk_forward_then_trains(tmp_path, monkeypatch):
    monkeypatch.setattr("spy0dte.scoreboard.code_version", lambda: "v1")
    records = fake_records(n=1200, days=20)
    days = _saved(tmp_path, records, "v1")
    runs = []

    def filtered(data_dir, day, names, model, processes=None):
        runs.append(day)
        return {n: [10.0] for n in names}  # pretend the filter leaves one winner each

    monkeypatch.setattr(ml, "filtered_day", filtered)
    status = update(tmp_path, days, log=lambda _: None)
    wf = status["walk_forward"]
    # Test days need 5 earlier days and 200 earlier trades: the 6th of 20 days onward
    assert wf["test_days"] == [str(d) for d in days[5:]]
    # A day is re-run with the model only when what it learned held up before it; on the
    # others it stepped aside, every trade taken as it was
    saved = {d: json.loads((tmp_path / ml.WALK_DIR / f"{d}.json").read_text()) for d in days[5:]}
    assert runs == [d for d in days[5:] if saved[d]["kept"]] and wf["kept_days"] == len(runs)
    assert not saved[days[5]]["kept"]  # 5 days to learn from: too few to check it on
    assert all(saved[d]["kept"] for d in days[-3:])  # the planted pattern holds up by then
    assert wf["after"]["trades"] == len(runs) * 3 + sum(
        len(v) for d in days[5:] if not saved[d]["kept"] for v in saved[d]["before"].values()
    )
    # Its picks among the trades as they happened: the planted pattern (mornings win) is real
    assert wf["taken"]["trades"] + wf["skipped"]["trades"] == wf["before"]["trades"] == 900
    assert wf["taken"]["pnl"] + wf["skipped"]["pnl"] == pytest.approx(wf["before"]["pnl"])
    assert wf["edge"] == pytest.approx(wf["taken"]["pnl"] - wf["chance"], abs=0.05)
    assert wf["edge"] > 0 and wf["better_days"] == len(runs) and wf["trusted"]
    assert "stepped aside on" in wf["verdict"]
    model = status["model"]
    assert (
        model["trades"] == 1200 and model["kept"] and model["rules"] and model["check"]["low"] > 0
    )
    assert (tmp_path / ml.MODEL_PATH).exists()
    before = list(runs)
    update(tmp_path, days, log=lambda _: None)
    assert runs == before  # each test day is run once for this code
    # A day saved by an older version of the test is tested again
    last = tmp_path / ml.WALK_DIR / f"{days[-1]}.json"
    last.write_text(last.read_text().replace(f'"format": {ml.WALK_FORMAT}', '"format": 1'))
    update(tmp_path, days, log=lambda _: None)
    assert runs == [*before, days[-1]]


def test_a_model_that_never_holds_up_steps_aside_every_day(tmp_path, monkeypatch):
    monkeypatch.setattr("spy0dte.scoreboard.code_version", lambda: "v1")
    days = _saved(tmp_path, fake_records(n=900, days=15, planted=False), "v1")
    monkeypatch.setattr(ml, "filtered_day", lambda *a, **k: pytest.fail("nothing to re-run"))
    wf = update(tmp_path, days, log=lambda _: None)["walk_forward"]
    assert wf["kept_days"] == 0 and wf["edge"] == 0 and wf["skipped"]["trades"] == 0
    assert wf["verdict"].startswith("On none of the 10 test days did what it learned hold up")


def _test_days(count, taken, skipped):
    """`count` test days, each with these picks (functions of the day's number)."""
    return [
        {"day": f"2026-10-{i + 1:02d}", "before": {"a": [*taken(i), *skipped(i)]},
         "after": {"a": taken(i)}, "taken": taken(i), "skipped": skipped(i)}
        for i in range(count)
    ]  # fmt: skip


def test_the_walk_forward_summary():
    tests = _test_days(2, lambda i: [10.0, -5.0][: i + 1], lambda i: [-20.0, 5.0][: 2 - i])
    s = summarize_walk_forward(tests)
    assert s["before"] == {"trades": 6, "wins": 3, "pnl": -20.0}
    assert s["taken"] == {"trades": 3, "wins": 2, "pnl": 15.0}
    assert s["skipped"] == {"trades": 3, "wins": 1, "pnl": -35.0}
    # Day 1: 1 of 3 trades taken, which made +10 of the day's -5: a random one would have
    # made -1.67. Day 2: 2 of 3 taken, +5 of the day's -15: two at random, -10.
    assert [d["chance"] for d in s["days"]] == [-1.67, -10.0] and s["chance"] == -11.67
    assert [d["edge"] for d in s["days"]] == [11.67, 15.0] and s["edge"] == 26.67
    assert s["better_days"] == 2 and s["worse_days"] == 0
    assert not s["trusted"] and "Too early to judge (2 test days" in s["verdict"]
    assert [x["name"] for x in s["by_strategy"]] == ["a"]
    assert summarize_walk_forward([])["verdict"] == "" and not summarize_walk_forward([])["helps"]


def test_skipping_losing_trades_at_random_isnt_helping():
    # Every trade loses $10 and the model takes half: it "saves" $50 a day, exactly what
    # skipping any half would. Losing less isn't skill.
    coin = summarize_walk_forward(_test_days(12, lambda i: [-10.0] * 5, lambda i: [-10.0] * 5))
    assert coin["taken"]["pnl"] - coin["before"]["pnl"] == 600  # it lost $600 less...
    assert coin["edge"] == 0 and coin["trusted"] and not coin["helps"]  # ...with no edge
    assert "could be luck" in coin["verdict"] and "shadow mode" in coin["verdict"]
    # An edge that comes and goes isn't proof either
    noisy = summarize_walk_forward(
        _test_days(12, lambda i: [-10.0] * 4 + [20.0 if i % 2 else -40.0], lambda i: [-10.0] * 5)
    )
    assert [d["edge"] for d in noisy["days"]][:2] == [-15.0, 15.0]
    assert noisy["trusted"] and not noisy["helps"] and noisy["worse_days"] == 6


def test_picking_better_than_chance_day_after_day_is_helping():
    # It takes the winners and a loser or two; it skips most of the losers.
    def taken(i):
        return [20.0] * 4 + [-15.0] * (1 + i % 2)

    skilled = summarize_walk_forward(_test_days(12, taken, lambda i: [-15.0] * 7))
    assert skilled["trusted"] and skilled["helps"] and skilled["profitable"]
    assert skilled["better_days"] == 12 and skilled["edge_low"] > 0
    assert skilled["verdict"].endswith("worth turning on.")
    # Picking the smaller losses is skill too, but it doesn't make money
    less_bad = summarize_walk_forward(
        _test_days(12, lambda i: [-5.0] * (5 + i % 2), lambda i: [-30.0] * 6)
    )
    assert less_bad["helps"] and not less_bad["profitable"]
    assert "lose less, not make money" in less_bad["verdict"]


def test_shadow_mode_saves_its_opinion_and_takes_every_trade(tmp_path):
    model = MLTradeFilter().fit(fake_records(n=600, days=20))
    shadow = ShadowFilter(model, tmp_path)
    rng = random.Random(3)
    features = {f: rng.gauss(0, 1) for f in FEATURES}
    take, why = shadow.decide("vwap-pullback", features, at(10, 30))
    assert take and "shadow mode" in why
    take, why = shadow.decide("vwap-pullback", {}, at(10, 31))  # no facts: no opinion, taken
    assert take and "no opinion" in why
    [row] = load_shadow(tmp_path, TRADING_DAY)  # stamped with the market's time
    assert row["strategy"] == "vwap-pullback" and 0 <= row["win_chance"] <= 1
    assert row["ts"] == at(10, 30)


def test_the_mode_defaults_to_shadow(tmp_path):
    assert load_mode(tmp_path) == "shadow"
    save_mode(tmp_path, "on")
    assert load_mode(tmp_path) == "on"
    with pytest.raises(ValueError):
        save_mode(tmp_path, "maybe")


# --- the app's page ---


def test_the_schedule_counts_coming_weekdays():
    from spy0dte.app.learning import schedule

    # Tuesday evening with 2 days recorded: Wed, Thu, Fri bring the 5th (Friday's close)
    tuesday = at(20, 0, day=TRADING_DAY + timedelta(days=1))
    s = schedule(2, tuesday)
    assert s["first_model"] == "2026-10-02" and s["first_test"] == "2026-10-05"
    assert s["trusted"] == "2026-10-16"
    assert schedule(6, tuesday)["first_model"] is None
    # During a trading day, that day counts
    assert (
        schedule(4, at(10, 0, day=TRADING_DAY + timedelta(days=1)))["first_model"] == "2026-09-29"
    )


def test_shadow_opinions_are_matched_with_their_trades(tmp_path):
    from conftest import CALL

    from spy0dte.app.learning import shadow_review
    from spy0dte.models import Fill, Side
    from spy0dte.paper import FillLog

    log = FillLog(tmp_path / "paper" / "orb")
    log.save(Fill("a", CALL, Side.BUY, 1, 1.00, 1.0, at(10, 0, 5)))
    log.save(Fill("b", CALL, Side.SELL, 1, 1.30, 1.0, at(10, 10)))
    log.save(Fill("c", CALL, Side.BUY, 1, 1.00, 1.0, at(11, 0, 5)))
    log.save(Fill("d", CALL, Side.SELL, 1, 0.80, 1.0, at(11, 10)))
    shadow = tmp_path / "ml" / "shadow" / f"{TRADING_DAY}.csv"
    shadow.parent.mkdir(parents=True)
    shadow.write_text(
        "ts,strategy,take,win_chance,expected\n"
        f"{at(10, 0, 2).isoformat()},orb,1,0.6,4.5\n"
        f"{at(11, 0, 1).isoformat()},orb,0,0.3,-6.0\n"
        f"{at(12, 0).isoformat()},orb,0,0.3,-6.0\n"  # an entry that never filled
    )
    review = shadow_review(tmp_path, TRADING_DAY)
    assert review["opinions"] == 3
    assert review["would_take"] == {"trades": 1, "wins": 1, "pnl": 28.0}
    assert review["would_skip"] == {"trades": 1, "wins": 0, "pnl": -22.0}
    assert [t["take"] for t in review["trades"]] == [False, True]  # newest first


def test_the_ml_endpoints(tmp_path):
    from fastapi.testclient import TestClient

    from spy0dte.app.server import create_app

    client = TestClient(create_app(tmp_path))
    page = client.get("/api/ml").json()
    assert page["mode"] == "shadow" and not page["model"] and page["shadow"] is None
    assert len(page["features"]) == len(FEATURES) and page["status"]["trades"] == 0
    headers = {"X-SPY-Bot": "1"}
    assert client.post("/api/ml/mode", json={"mode": "on"}, headers=headers).status_code == 400
    MLTradeFilter().fit(fake_records()).save(tmp_path / ml.MODEL_PATH)
    assert client.post("/api/ml/mode", json={"mode": "on"}, headers=headers).json()["mode"] == "on"
    assert client.post("/api/ml/mode", json={"mode": "on"}).status_code == 403  # not the app
    assert client.post("/api/ml/mode", json={"mode": "x"}, headers=headers).status_code == 400
    assert load_mode(tmp_path) == "on"


def test_trading_every_strategy_from_the_app(tmp_path):
    from fastapi.testclient import TestClient

    from spy0dte.app.server import create_app
    from spy0dte.picker import trades_everything
    from spy0dte.strategies import STRATEGIES

    client = TestClient(create_app(tmp_path))
    saved = client.post("/api/picks", json={"all": True}, headers={"X-SPY-Bot": "1"}).json()
    assert saved["everything"] and saved["manual"] == list(STRATEGIES)
    assert trades_everything(tmp_path) and client.get("/api/strategies").json()["everything"]
    plan = client.get("/api/plan").json()
    assert plan["strategies"]["everything"] and len(plan["strategies"]["rows"]) == len(STRATEGIES)
    check = next(c for c in plan["checks"] if c["label"] == "Strategies")
    assert check["detail"].startswith("Every strategy")


def test_the_page_uses_the_codes_thresholds_and_drops_an_old_style_test(tmp_path):
    import json
    from datetime import UTC, datetime

    from spy0dte.app.learning import learning

    before = {"test_days": ["2026-10-05"], "helps": True, "trusted": True}
    old = {"days": ["2026-09-28"], "trades": 9, "trust_days": 5, "walk_forward": before}
    (tmp_path / "ml").mkdir()
    (tmp_path / ml.STATUS_PATH).write_text(json.dumps(old))
    status = learning(tmp_path, datetime.now(UTC))["status"]
    assert status["trust_days"] == ml.TRUST_DAYS == 10 and "walk_forward" not in status


# --- counting each bet once, the recipes tried, and whether its chances mean anything ---


def test_copies_of_a_bet_share_one_vote():
    """Ten strategies buying the same option in the same minute are one bet: learning from
    the ten copies must come out as learning from the bet once."""
    from dataclasses import replace

    from spy0dte.ml import bet_weights

    base = fake_records(n=240, seed=4)
    records = [replace(r, opened=at(9, 40 + i % 300 // 60, i % 60, day=r.day),
                       symbol=f"SPY{i:04d}C") for i, r in enumerate(base)]  # fmt: skip
    copies = [replace(records[0], strategy=s) for s in ("orb", "orb-5", "vwap-trend")]
    assert bet_weights([records[0], *copies, records[1]]) == [0.25] * 4 + [1.0]
    assert bet_weights([replace(records[0], symbol="")] * 2) == [1.0, 1.0]  # nothing to compare
    # The same lesson with the copies sharing a vote as with the bet once (near enough)
    once = MLTradeFilter().fit(records)
    many = MLTradeFilter().fit(records + [replace(records[5]) for _ in range(9)])
    assert many.bets == once.bets == 240.0 and many.trade_count == 249
    features = records[5].features
    assert abs(once.win_chance("orb", features) - many.win_chance("orb", features)) < 0.01


def test_the_bar_rises_with_each_recipe_tried(monkeypatch):
    """A week of picks a little better than chance passes on one try and not on many."""

    def taken(i):
        return [20.0, -15.0 if i % 3 else 20.0, -15.0]

    days = _test_days(12, taken, lambda i: [-15.0, 20.0, -15.0])
    monkeypatch.setattr(ml, "TRIED", 1)
    once = summarize_walk_forward(days)
    monkeypatch.setattr(ml, "TRIED", 40)
    many = summarize_walk_forward(days)
    assert once["edge"] == many["edge"] > 0 and once["helps"] and not many["helps"]
    assert many["tried"] == 40


def test_the_days_since_the_recipe_are_kept_apart(monkeypatch):
    from datetime import date

    monkeypatch.setattr(ml, "RECIPE_SINCE", date(2026, 10, 8))
    s = summarize_walk_forward(_test_days(12, lambda i: [20.0], lambda i: [-15.0]))
    assert s["forward"]["since"] == "2026-10-08" and s["forward"]["days"] == 4  # 9th to 12th
    assert s["forward"]["better_days"] == 4 and s["recipe"] == ml.RECIPE


def test_whether_its_chances_mean_what_they_say():
    from spy0dte.ml import chance_check

    rng = random.Random(9)
    honest, flat = [], []
    for _ in range(2000):
        p = rng.random()
        honest.append((p, 10.0 if rng.random() < p else -10.0))  # it says 70%: 70% win
        flat.append((p, 10.0 if rng.random() < 0.4 else -10.0))  # 40% win, whatever it says
    good, bad = chance_check(honest), chance_check(flat)
    assert good["skill"] > 0.2 and bad["skill"] < 0
    assert [round(b["won"], 1) for b in good["bands"]] == [0.1, 0.3, 0.5, 0.7, 0.9]
    assert all(abs(b["won"] - 0.4) < 0.06 for b in bad["bands"])
    assert chance_check([])["skill"] is None and chance_check([(0.5, 1.0)])["skill"] is None


def test_each_live_opinion_says_which_recipe_gave_it(tmp_path):
    model = MLTradeFilter().fit(fake_records())
    rng = random.Random(3)
    features = {f: rng.gauss(0, 1) for f in FEATURES}
    ShadowFilter(model, tmp_path).decide("orb", features, at(10, 30))
    [row] = load_shadow(tmp_path, TRADING_DAY)
    assert row["recipe"] == ml.RECIPE
    # A day's file begun before recipes were noted keeps its columns, and reads as the first
    other = TRADING_DAY + timedelta(days=1)
    old = tmp_path / "ml" / "shadow" / f"{other}.csv"
    old.write_text(
        f"ts,strategy,take,win_chance,expected\n{at(10, 0, day=other).isoformat()},orb,1,0.5,1.0\n"
    )
    ShadowFilter(model, tmp_path).decide("orb", features, at(10, 31, day=other))
    assert old.read_text().splitlines()[0] == "ts,strategy,take,win_chance,expected"
    assert all(len(line.split(",")) == 5 for line in old.read_text().splitlines())
    assert [r["recipe"] for r in load_shadow(tmp_path, other)] == [1, 1]
    # A model saved before recipes were counted is the first recipe
    del model.recipe
    ShadowFilter(model, tmp_path).decide("orb", features, at(10, 32))
    assert [r["recipe"] for r in load_shadow(tmp_path, TRADING_DAY)] == [ml.RECIPE, 1]
