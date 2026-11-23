from dataclasses import replace
from datetime import time, timedelta

import pytest
from conftest import CALL, TRADING_DAY, at
from test_strategy import CALL_651, FAST, Harness

from spy0dte.engine import Trade, TradingEngine
from spy0dte.features import entry_features
from spy0dte.models import Bar, OrderRequest, Quote, Side
from spy0dte.news import (
    EconomicEvent,
    explain,
    format_week,
    load_events,
    parse_feed,
    reactions,
    save_events,
)
from spy0dte.risk import RiskGuard, RiskLimits
from spy0dte.sim_broker import SimBroker
from spy0dte.strategies import HOURS, make_strategy
from spy0dte.timeofday import (
    format_movement,
    format_trades_by_time,
    half_hour,
    movement_by_half_hour,
    trades_by_half_hour,
)

NEXT_DAY = TRADING_DAY + timedelta(days=1)
FOMC = EconomicEvent(at(14, 0), "FOMC Statement", "high")
CPI = EconomicEvent(at(8, 30), "CPI m/m", "high", "0.3%", "0.2%")
SPEECH = EconomicEvent(at(11, 0), "FOMC Member Cook Speaks", "low")
ISM = EconomicEvent(at(10, 0), "ISM Manufacturing PMI", "medium")


# --- the calendar ---


def test_parse_feed_keeps_us_events_with_an_impact():
    items = [
        {"title": "CPI m/m", "country": "USD", "date": "2026-09-28T08:30:00-04:00",
         "impact": "High", "forecast": "0.3%", "previous": "0.2%"},
        {"title": "Cash Rate", "country": "AUD", "date": "2026-09-28T00:30:00-04:00",
         "impact": "High"},
        {"title": "Bank Holiday", "country": "USD", "date": "2026-09-28T00:00:00-04:00",
         "impact": "Holiday"},
        {"title": "Broken", "country": "USD", "date": "not a date", "impact": "Low"},
    ]  # fmt: skip
    [event] = parse_feed(items)
    assert event == CPI


def test_saved_events_merge_replacing_the_days_fetched_again(tmp_path):
    old_next_day = EconomicEvent(at(10, 0, day=NEXT_DAY), "Rescheduled", "medium")
    save_events(tmp_path, [CPI, FOMC, old_next_day])
    moved = EconomicEvent(at(10, 30, day=NEXT_DAY), "Rescheduled", "medium")
    saved = save_events(tmp_path, [moved])
    assert saved == [CPI, FOMC, moved]  # the next day was replaced; the first day kept
    assert load_events(tmp_path) == saved


def test_explanations():
    assert "jobs report" in explain("Non-Farm Employment Change")
    assert "private estimate" in explain("ADP Non-Farm Employment Change")
    assert "inflation" in explain("Final GDP Price Index q/q")
    assert "interest-rate decision" in explain("FOMC Statement")
    assert explain("Something Obscure") == ""


def test_week_lists_medium_and_high_news_with_notes():
    text = format_week([CPI, ISM, SPEECH, FOMC], today=TRADING_DAY)
    assert "CPI m/m" in text and "forecast 0.3%" in text and "before the open" in text
    assert "ISM Manufacturing" in text and "Cook Speaks" not in text
    assert "Cook Speaks" in format_week([SPEECH], TRADING_DAY, show_low=True)


def _minute_bars(day, moves):
    """1-minute SPY bars from 9:30, with each minute's range given by `moves`."""
    bars, t = [], at(9, 30, day=day)
    for rng in moves:
        bars.append(Bar("SPY", t, t + timedelta(minutes=1), 650, 650 + rng, 650, 650, 100))
        t += timedelta(minutes=1)
    return bars


def test_reactions_compare_the_move_after_news_with_news_free_days():
    quiet = [0.2] * 390
    busy = [0.2] * 30 + [1.0] * 15 + [0.2] * 345  # a big move right after 10:00
    found = reactions(
        [ISM],
        {TRADING_DAY: _minute_bars(TRADING_DAY, busy), NEXT_DAY: _minute_bars(NEXT_DAY, quiet)},
    )
    [r] = found
    assert r.move == pytest.approx(1.0) and r.typical == pytest.approx(0.2)
    assert r.window == "15 min after"
    [premarket] = reactions([CPI], {TRADING_DAY: _minute_bars(TRADING_DAY, busy)})
    assert premarket.window == "first 30 min" and premarket.typical is None


# --- the news pause ---


def check(guard, request, now, positions=None):
    return guard.check(request, now, positions or {}, 0, 0.0)


BUY = OrderRequest(CALL, Side.BUY, 1)


def test_no_new_trades_around_high_impact_news_during_market_hours():
    guard = RiskGuard(RiskLimits(), news=[FOMC, CPI, ISM, SPEECH])
    assert check(guard, BUY, at(13, 54, 59)) is None
    assert "FOMC Statement" in check(guard, BUY, at(13, 55))  # 5 minutes before
    assert "paused" in check(guard, BUY, at(14, 9, 59))
    assert check(guard, BUY, at(14, 10)) is None  # 10 minutes after
    assert check(guard, OrderRequest(CALL, Side.SELL, 1), at(14, 0), {CALL: 1}) is None
    assert check(guard, BUY, at(9, 30)) is None  # CPI came out at 8:30, before the open
    assert check(guard, BUY, at(10, 0)) is None  # medium impact: no pause by default
    assert guard.news_today(at(12, 0)) == [FOMC, CPI, ISM, SPEECH]
    assert guard.news_today(at(12, 0, day=NEXT_DAY)) == []


def test_pauses_close_together_are_one():
    # The Fed's statement at 2:00 and its chair's press conference at 2:30: the 15 minutes
    # between their pauses would only open trades to close them at 2:25
    talk = EconomicEvent(at(14, 30), "FOMC Press Conference", "high")
    guard = RiskGuard(RiskLimits(), news=[FOMC, talk])
    assert "FOMC Statement" in check(guard, BUY, at(14, 15))
    assert "Press Conference" in check(guard, BUY, at(14, 30))
    assert check(guard, BUY, at(14, 39, 59)) is not None
    assert check(guard, BUY, at(14, 40)) is None
    # An hour apart, there's time to trade between them
    later = EconomicEvent(at(15, 0), "FOMC Press Conference", "high")
    guard = RiskGuard(RiskLimits(), news=[FOMC, later])
    assert check(guard, BUY, at(14, 10)) is None
    assert "Press Conference" in check(guard, BUY, at(14, 55))


def test_news_pause_can_be_turned_off_or_widened():
    off = RiskGuard(RiskLimits(news_pause=False), news=[FOMC])
    assert check(off, BUY, at(14, 0)) is None
    medium = RiskGuard(RiskLimits(news_pause_impacts=("high", "medium")), news=[ISM])
    assert "ISM" in check(medium, BUY, at(10, 0))


class Recorder:
    def __init__(self):
        self.bars = 0

    def on_quote(self, quote, ctx):
        pass

    def on_bar(self, bar, ctx):
        self.bars += 1

    def on_fill(self, fill, ctx):
        pass


def test_open_positions_are_closed_as_the_pause_begins_and_data_keeps_flowing():
    strategy = Recorder()
    engine = TradingEngine(strategy, SimBroker(), RiskGuard(RiskLimits(), news=[FOMC]))
    engine.on_quote(Quote(CALL, at(13, 50), 1.00, 1.02))
    engine.submit(OrderRequest(CALL, Side.BUY, 1))
    engine.on_quote(Quote(CALL, at(13, 50, 1), 1.00, 1.02))
    assert engine.position(CALL) == 1

    engine.on_quote(Quote(CALL, at(13, 54, 59), 1.10, 1.12))
    assert engine.working_orders == {}  # not yet
    engine.on_quote(Quote(CALL, at(13, 55), 1.10, 1.12))
    [order] = engine.working_orders.values()
    assert order.side is Side.SELL
    engine.on_quote(Quote(CALL, at(13, 55, 1), 1.10, 1.12))
    assert engine.position(CALL) == 0
    engine.on_bar(Bar("SPY", at(13, 56), at(13, 57), 650, 650, 650, 650, 1))
    assert strategy.bars == 1  # the strategy still sees the chart during the pause


# --- news features ---


def test_news_features():
    candle = Bar("SPY", at(10, 10), at(10, 11), 650, 650.5, 649.9, 650.4, 1000)
    quote = Quote(CALL, at(10, 11), 1.00, 1.02)

    def features(news, now=None):
        now = now or at(10, 11)
        return entry_features(
            1, 650.0, 651.0, candle, [candle], 650, 650.2, 650.1, 650.0, 55, 0.3, quote, now, news
        )

    assert features([])["news_day"] == 0 and features([])["news_recent"] == 0
    assert features([CPI])["news_day"] == 1  # high impact today, even before the open
    assert features([CPI])["news_recent"] == 0  # but not in the last 30 minutes
    assert features([ISM])["news_recent"] == 1  # 11 minutes ago
    assert features([ISM], now=at(10, 31))["news_recent"] == 0
    assert features([SPEECH], now=at(11, 5))["news_recent"] == 0  # low impact


# --- entry hours ---


def _signal_at_10(settings):
    h = Harness(settings)
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30))
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0)  # closes at 10:01
    return h


def test_entry_windows_limit_when_a_strategy_may_enter():
    assert _signal_at_10(replace(FAST, entry_windows=HOURS["morning"])).strategy._entry
    assert _signal_at_10(replace(FAST, entry_windows=HOURS["afternoon"])).strategy._entry is None
    h = _signal_at_10(replace(FAST, entry_windows=HOURS["open"]))
    assert h.strategy._entry.symbol == CALL_651


def test_hours_presets_apply_to_any_strategy():
    assert make_strategy("vwap-trend").s.entry_windows == ()
    assert make_strategy("vwap-trend", hours="no-lunch").s.entry_windows == HOURS["no-lunch"]
    windows = HOURS["no-lunch"]
    assert windows[0][1] <= time(11, 30) and windows[1][0] >= time(13, 30)  # skips lunch


# --- time of day ---


def test_half_hours():
    assert half_hour(at(9, 30)) == time(9, 30)
    assert half_hour(at(9, 59, 59)) == time(9, 30)
    assert half_hour(at(10, 0)) == time(10, 0)
    assert half_hour(at(15, 45)) == time(15, 30)


def test_movement_by_half_hour():
    moves = [1.0] * 30 + [0.2] * 360  # busy first half hour
    movement = movement_by_half_hour({TRADING_DAY: _minute_bars(TRADING_DAY, moves)})
    assert list(movement)[0] == time(9, 30) and len(movement) == 13
    assert movement[time(9, 30)][0] == pytest.approx(1.0)
    assert movement[time(12, 0)] == (pytest.approx(0.2), 3000)  # 30 bars of 100 volume
    text = format_movement(movement, days=1)
    assert "09:30-10:00" in text and "15:30-16:00" in text


def test_trades_by_half_hour():
    trades = [
        Trade(CALL, at(9, 50), at(9, 55), 10.0),
        Trade(CALL, at(9, 40), at(9, 45), -5.0),
        Trade(CALL, at(13, 0), at(13, 5), -2.0),
    ]
    groups = trades_by_half_hour(trades)
    assert groups == {time(9, 30): [10.0, -5.0], time(13, 0): [-2.0]}
    text = format_trades_by_time(groups)
    assert "09:30-10:00" in text and "50%" in text and "5.00" in text


def test_recent_calendar_isnt_fetched_again(tmp_path, monkeypatch):
    from spy0dte import news

    calls = []
    monkeypatch.setattr(news, "fetch_week", lambda: calls.append(1) or [CPI])
    assert news.refresh_events(tmp_path) is None and calls == [1]
    assert news.refresh_events(tmp_path) is None and calls == [1]  # saved moments ago

    def offline():
        raise OSError("no internet")

    monkeypatch.setattr(news, "fetch_week", offline)
    error = news.refresh_events(tmp_path, max_age=timedelta(0))
    assert "no internet" in error and load_events(tmp_path) == [CPI]  # saved events remain
