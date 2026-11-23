import random
from datetime import date, timedelta

import pytest
from conftest import TRADING_DAY, at
from test_more_strategies import random_day
from test_strategy import CALL_651, Harness

from spy0dte.features import FEATURES
from spy0dte.ml import MLTradeFilter, TradeRecord, collect_records, walk_forward

BUSY = ["vwap-pullback", "inside-bar", "bollinger-reversion"]  # strategies that trade often


def fake_records(n=300, seed=1, days=10, planted=True):
    """Trades where morning setups win and afternoon ones lose, plus noise (or, not
    `planted`, nothing but noise: 40% win, whatever the facts)."""
    rng = random.Random(seed)
    records = []
    for i in range(n):
        features = {f: rng.gauss(0, 1) for f in FEATURES}
        features["minutes_since_open"] = rng.uniform(15, 330)
        morning = features["minutes_since_open"] < 150
        won = rng.random() < ((0.75 if morning else 0.25) if planted else 0.4)
        records.append(
            TradeRecord(
                TRADING_DAY + timedelta(days=i % days),
                rng.choice(BUSY),
                features,
                30.0 if won else -20.0,
            )
        )
    return records


def test_model_learns_a_planted_pattern_and_explains_it():
    model = MLTradeFilter().fit(fake_records(n=600, days=20))
    assert model.kept and model.check["held_out_days"] == 6 and model.check["low"] > 0
    typical = {f: 0.0 for f in FEATURES}
    morning, afternoon = (
        {**typical, "minutes_since_open": 60},
        {**typical, "minutes_since_open": 300},
    )

    assert model.win_chance("inside-bar", morning) > 0.6
    assert model.win_chance("inside-bar", afternoon) < 0.4
    assert model.decide("inside-bar", morning)[0] is True
    assert model.decide("inside-bar", afternoon)[0] is False
    assert "More likely to lose with later in the day" in model.explain()[0]


def test_a_model_that_doesnt_hold_up_steps_aside():
    """Nothing to learn (or too few days to check it on): it gives the plain win rate for
    every trade and takes them all."""
    for records in (fake_records(n=600, days=20, planted=False), fake_records()):
        model = MLTradeFilter().fit(records)
        assert not model.kept and model.model is None and model.explain() == []
        bad = {**{f: 0.0 for f in FEATURES}, "minutes_since_open": 300}
        assert model.win_chance("inside-bar", bad) == model.base_rate
        assert model.decide("inside-bar", bad) == (True, "nothing it learned has held up yet, "
                                                         "so it takes every trade")  # fmt: skip
    few = MLTradeFilter().fit(fake_records(days=5))  # 3 days held out leave 2 to learn from
    assert not few.kept and few.check["why"] == "too few days to check it on"


def test_model_survives_saving_and_loading(tmp_path):
    model = MLTradeFilter().fit(fake_records())
    model.save(tmp_path / "m.pkl")
    loaded = MLTradeFilter.load(tmp_path / "m.pkl")
    features = {f: 0.5 for f in FEATURES}
    assert loaded.win_chance("inside-bar", features) == model.win_chance("inside-bar", features)
    assert loaded.trade_count == 300


def test_model_refuses_to_learn_without_both_wins_and_losses():
    records = [r for r in fake_records() if r.won]
    with pytest.raises(ValueError, match="both winning and losing"):
        MLTradeFilter().fit(records)


class Refuse:
    def decide(self, strategy, features, now=None):
        return False, "test says no"


class Approve:
    def decide(self, strategy, features, now=None):
        self.features = features
        return True, "test says yes"


def _setup_trade(trade_filter):
    h = Harness()
    h.strategy.trade_filter = trade_filter
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30))
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0)
    return h


def test_filter_can_veto_an_entry():
    assert _setup_trade(Refuse()).engine.working_orders == {}


def test_approved_entries_carry_every_feature_into_the_journal():
    approve = Approve()
    h = _setup_trade(approve)
    assert set(approve.features) == set(FEATURES)
    h.option_quotes(at(10, 1, 1))  # the entry fills
    [entry] = h.strategy.journal
    assert entry.symbol == CALL_651 and entry.features == approve.features


def test_collect_records_and_walk_forward_on_random_days():
    days = [date(2026, 9, 28) + timedelta(days=i) for i in range(8)]
    events = {d: random_day(seed=i, day=d) for i, d in enumerate(days)}
    records = collect_records(days, events.__getitem__, BUSY)
    assert len(records) > 30
    assert all(set(r.features) == set(FEATURES) for r in records)

    wf = walk_forward(days, events.__getitem__, BUSY, records, min_trades=20, min_days=3)
    assert wf.test_days and wf.test_days[0] > days[2]
    # Each test day was re-run with a model trained on earlier days only.
    assert all(sum(len(v) for v in side.values()) > 0 for side in (wf.before, wf.after))
