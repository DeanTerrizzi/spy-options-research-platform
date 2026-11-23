import json
from dataclasses import asdict, replace
from datetime import date, timedelta

import pytest
from conftest import CALL, TRADING_DAY, at
from test_strategy import FAST, Harness

from spy0dte import scoreboard
from spy0dte.features import MarketState, entry_features
from spy0dte.models import Bar, Quote
from spy0dte.news import EconomicEvent
from spy0dte.overnight import Briefing, save
from spy0dte.picker import (
    DayConditions,
    Picks,
    TrialDay,
    choose_method,
    day_conditions,
    distance,
    morning_picks,
    save_picks,
    similar_pick,
    walk_forward_similar,
)
from spy0dte.risk import RiskGuard, RiskLimits
from spy0dte.scoreboard import DayScore
from spy0dte.seasonality import is_fed_day, monthly_expiration, turn_of_month
from spy0dte.strategies import REGIMES, make_strategy

FOMC = EconomicEvent(at(14, 0), "FOMC Statement", "high")


# --- the calendar ---


def test_calendar_days():
    assert turn_of_month(date(2026, 9, 30))  # September's last weekday
    assert all(turn_of_month(date(2026, 10, d)) for d in (1, 2, 5))  # October's first three
    assert not turn_of_month(date(2026, 10, 6)) and not turn_of_month(date(2026, 9, 28))
    assert monthly_expiration(date(2026, 10, 16)) and not monthly_expiration(date(2026, 10, 9))
    assert is_fed_day(TRADING_DAY, [FOMC])
    assert not is_fed_day(TRADING_DAY, [EconomicEvent(at(14, 0), "FOMC Meeting Minutes", "high")])


def test_calendar_and_regime_features():
    candle = Bar("SPY", at(10, 0), at(10, 1), 650, 650.5, 649.9, 650.4, 1000)
    quote = Quote(CALL, at(10, 1), 1.00, 1.02)
    args = (candle, [candle], 650, 650.2, 650.1, 650.0, 55, 0.3, quote, at(10, 1), [FOMC], None)
    f = entry_features(1, 650.0, 651.0, *args, MarketState(vix1d=12.0, vix9d=15.0))
    assert f["vix_term"] == pytest.approx(0.8) and f["fed_day"] == 1
    assert f["turn_of_month"] == 0 and f["monthly_expiration"] == 0


# --- VIX regimes ---


def _signal_in_regime(vix1d, vix9d, regime="calm"):
    h = Harness(replace(FAST, vix_term_range=REGIMES[regime]))
    for symbol, level in (("VIX1D", vix1d), ("VIX9D", vix9d)):
        if level:
            h.engine.on_quote(Quote(symbol, at(9, 30), level, level))
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30))
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0)
    return h.strategy._entry


def test_regime_filter_enters_only_on_matching_days():
    assert _signal_in_regime(10.0, 15.0) is not None  # 0.67: calm
    assert _signal_in_regime(15.0, 14.0) is None  # 1.07: not calm
    assert _signal_in_regime(18.0, 15.0, "stressed") is not None  # 1.2: stressed
    assert _signal_in_regime(None, 15.0) is None  # no VIX1D: can't tell
    assert make_strategy("vwap-trend", regime="calm").s.vix_term_range == REGIMES["calm"]


def test_pre_fed_drift_buys_a_call_on_fed_days_only():
    for news, expected in (([FOMC], True), ([], False)):
        h = Harness(strategy=make_strategy("pre-fed-drift"))
        h.engine.guard = RiskGuard(RiskLimits(), news=news)
        h.option_quotes(at(9, 30, 5))
        h.spy(at(9, 30, 5), 650.0)
        t = at(9, 30)
        while t < at(10, 0):
            h.engine.on_bar(Bar("SPY", t, t + timedelta(minutes=1), 650, 650.2, 649.8, 650, 1))
            t += timedelta(minutes=1)
        entry = h.strategy._entry
        assert (entry is not None and entry.direction == 1) is expected


# --- picking by similar days ---


def conditions(futures, vix1d=12.0, big_news=False):
    return DayConditions(futures, futures, vix1d, 0.8, futures, big_news)


def test_distance_between_days():
    a, b = conditions(0.5), conditions(0.5)
    assert distance(a, b) == 0
    assert distance(a, conditions(-0.5)) > distance(a, conditions(0.3))
    assert distance(DayConditions(), DayConditions()) is None
    b = Briefing(at(9, 20), futures=0.4, premarket=0.3, vix1d=12, vix9d=15, score=0.5)
    c = day_conditions(b, [FOMC], TRADING_DAY)
    assert c == DayConditions(0.4, 0.3, 12, pytest.approx(0.8), 0.5, True)


DAYS = [TRADING_DAY + timedelta(days=n) for n in range(24)]


def _history():
    """Up days (futures +0.5%) suit 'bull'; down days suit 'bear'."""
    table, conds = {}, {}
    for i, d in enumerate(DAYS):
        up = i % 2 == 0
        conds[d] = conditions(0.5 if up else -0.5)
        table[d] = {
            "bull": DayScore(2, 2 if up else 0, 10.0 if up else -8.0, 1, 0),
            "bear": DayScore(2, 0 if up else 2, -8.0 if up else 10.0, 1, 0),
            "vwap-trend": DayScore(1, 0, 0.0, 1, 0),
        }
    return table, conds


def test_similar_days_pick_what_worked_in_like_conditions():
    table, conds = _history()
    up_day = similar_pick(table, conds, conditions(0.5), DAYS[20], "vwap-trend")
    down_day = similar_pick(table, conds, conditions(-0.5), DAYS[20], "vwap-trend")
    assert up_day.strategies == ["bull"] and down_day.strategies == ["bear"]
    assert up_day.method == "similar"
    early = similar_pick(table, conds, conditions(0.5), DAYS[5], "vwap-trend")
    assert early.strategies == ["vwap-trend"]  # too few past days


def test_similar_days_take_over_only_after_beating_recent_winners():
    table, conds = _history()
    similar = walk_forward_similar(table, conds, "vwap-trend")
    assert similar and all(t.picked == 10.0 for t in similar)
    losing_recent = [TrialDay(t.day, ["bull"], 1.0, 0.0, 0.0) for t in similar]
    assert choose_method(losing_recent, similar) == "similar"
    assert choose_method(losing_recent, similar[:5]) == "recent"  # too few test days


def test_morning_picks_redo_the_pick_from_todays_briefing(tmp_path, monkeypatch):
    table, conds = _history()
    monkeypatch.setattr(scoreboard, "code_version", lambda: "v1")
    (tmp_path / "scoreboard").mkdir()
    for d, results in table.items():
        (tmp_path / "scoreboard" / f"{d}.json").write_text(
            json.dumps({"code": "v1", "results": {n: asdict(s) for n, s in results.items()}})
        )  # fmt: skip
        c = conds[d]
        save(tmp_path, Briefing(at(9, 20, day=d), futures=c.futures, premarket=c.gap,
                                vix1d=12.0, vix9d=15.0, score=c.sentiment))  # fmt: skip
    save_picks(tmp_path, Picks(["vwap-trend"], DAYS[-1], "evening", "similar"))
    today = DAYS[-1] + timedelta(days=1)
    briefing = Briefing(at(9, 20, day=today), futures=-0.5, premarket=-0.5, vix1d=12.0,
                        vix9d=15.0, score=-0.5)  # fmt: skip
    assert morning_picks(tmp_path, briefing, "vwap-trend").strategies == ["bear"]
    save_picks(tmp_path, Picks(["orb"], DAYS[-1], "evening", "recent"))
    assert morning_picks(tmp_path, briefing, "vwap-trend").strategies == ["orb"]
