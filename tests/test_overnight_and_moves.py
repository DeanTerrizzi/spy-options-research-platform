from datetime import UTC, timedelta

import pytest
from conftest import CALL, TRADING_DAY, at

from spy0dte.engine import TradingEngine
from spy0dte.features import MarketState, entry_features
from spy0dte.headlines import Headline, HeadlineStore
from spy0dte.models import Bar, Quote
from spy0dte.moves import MoveWatcher, SharpMove, moves_in, possible_reasons, save_move
from spy0dte.news import EconomicEvent
from spy0dte.overnight import Briefing, build, load_briefings, save, sentiment
from spy0dte.risk import RiskGuard, RiskLimits
from spy0dte.sim_broker import SimBroker

FRIDAY = TRADING_DAY - timedelta(days=3)


class Idle:
    def on_quote(self, quote, ctx): ...
    def on_bar(self, bar, ctx): ...
    def on_fill(self, fill, ctx): ...


def minute(t, close):
    return Bar("SPY", t, t + timedelta(minutes=1), close, close, close, close, 100)


# --- the morning briefing ---


def test_sentiment_combines_futures_vix_and_headlines():
    assert sentiment(0.5, None, -5.0, 1.0) == 1.0
    assert sentiment(-0.25, None, None, None) == -0.5
    assert sentiment(None, 0.5, None, None) == 1.0  # SPY pre-market when futures are missing
    assert sentiment(None, None, 10.0, -0.2) == pytest.approx(-0.6)
    assert sentiment(None, None, None, None) is None


def test_briefing_reads_the_night():
    now = at(9, 20)
    spy = [
        minute(at(16, 30, day=FRIDAY), 651.0),  # after hours Friday
        minute(at(19, 59, day=FRIDAY), 651.5),
        minute(at(9, 15), 653.25),  # Monday pre-market
    ]
    futures = [
        Bar("/ES", at(15, 30, day=FRIDAY), at(16, 0, day=FRIDAY), 6500, 6500, 6500, 6500, 1),
        Bar("/ES", at(8, 30), at(9, 0), 6526, 6526, 6526, 6526, 1),
    ]
    store = HeadlineStore(
        [Headline(at(8, 0), at(7, 0), "t", f"Stock futures rally, story {i}") for i in range(5)]
    )
    b = build(
        now, {"SPY": 650.0, "VIX": 16.0, "VIX1D": 12.0}, spy, futures,
        {"VIX": 15.2, "VIX1D": 10.8}, store, ["8:30 AM CPI m/m (high impact)"],
    )  # fmt: skip
    assert b.after_hours == pytest.approx((651.5 / 650 - 1) * 100)
    assert b.premarket == pytest.approx(0.5) and b.spy_last == 653.25
    assert b.futures == pytest.approx(0.4)
    assert b.vix_change == pytest.approx(-5.0) and b.vix1d_change == pytest.approx(-10.0)
    assert b.headline_mood == 1.0 and b.headline_count == 5
    assert b.label == "bullish" and "CPI" in b.describe()


def test_after_a_half_day_the_futures_are_measured_from_1_pm():
    from datetime import date, datetime

    from spy0dte.models import ET

    def et(day, hour, minute=0):
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=ET)

    friday, monday = date(2026, 11, 27), date(2026, 11, 30)  # Friday closed at 1 PM
    futures = [
        Bar("/ES", et(friday, 12, 30), et(friday, 13), 6500, 6500, 6500, 6500, 1),
        Bar("/ES", et(friday, 13), et(friday, 13, 30), 6510, 6510, 6510, 6510, 1),  # to 1:15
        Bar("/ES", et(monday, 8, 30), et(monday, 9), 6526, 6526, 6526, 6526, 1),
    ]
    b = build(et(monday, 9, 20), {"SPY": 650.0}, [], futures, {}, HeadlineStore([]), [])
    assert b.futures == pytest.approx(0.4)


def test_briefings_are_saved_and_used_only_once_made(tmp_path):
    b = Briefing(made_at=at(9, 20), futures=0.4, vix_change=-5.0, score=0.6)
    save(tmp_path, b)
    loaded = load_briefings(tmp_path)
    assert loaded[TRADING_DAY].made_at == at(9, 20).astimezone(UTC)
    engine = TradingEngine(Idle(), SimBroker(), RiskGuard(RiskLimits()), briefings=loaded)
    engine.on_quote(Quote("SPY", at(9, 19), 650, 650.02))
    assert engine.briefing() is None  # not made yet at 9:19
    engine.on_quote(Quote("SPY", at(9, 21), 650, 650.02))
    assert engine.briefing().score == 0.6


def test_overnight_features_lean_with_the_trade():
    candle = Bar("SPY", at(10, 0), at(10, 1), 650, 650.5, 649.9, 650.4, 1000)
    quote = Quote(CALL, at(10, 1), 1.00, 1.02)
    market = MarketState(briefing=Briefing(at(9, 20), futures=0.4, vix_change=-5.0, score=0.6))
    args = (candle, [candle], 650, 650.2, 650.1, 650.0, 55, 0.3, quote, at(10, 1), (), None)
    call = entry_features(1, 650.0, 651.0, *args, market)
    put = entry_features(-1, 651.0, 650.0, *args, market)
    assert call["overnight_sentiment"] == 0.6 and put["overnight_sentiment"] == -0.6
    assert call["futures_overnight"] == 0.4 and call["vix_change"] == -5.0


# --- sharp moves ---


def test_watcher_spots_a_sharp_move_once():
    watcher = MoveWatcher(min_pct=0.25)
    t, price = at(11, 0), 650.0
    moves = []
    for _ in range(4):  # 4 calm minutes
        moves.append(watcher.update(minute(t, price)))
        t += timedelta(minutes=1)
    for _ in range(3):  # then down 0.8 a minute
        price -= 0.8
        moves.append(watcher.update(minute(t, price)))
        t += timedelta(minutes=1)
    found = [m for m in moves if m]
    assert len(found) == 1
    [move] = found
    # 648.40 is only -0.246%; the next minute's 647.60 (-0.37%) crosses the line.
    assert move.from_price == 650.0 and move.to_price == pytest.approx(647.6)
    assert "dropped $2.40 (-0.37%)" in move.describe()
    assert watcher.update(minute(t, price - 2)) is None  # a cooldown after each move


def test_calm_days_have_no_sharp_moves():
    bars = [
        minute(at(10, 0) + timedelta(minutes=i), 650 + (0.1 if i % 2 else 0)) for i in range(60)
    ]
    assert moves_in(bars) == []


def test_possible_reasons_are_nearby_news_the_bot_had_seen(tmp_path):
    move = SharpMove(at(11, 0), at(11, 4), 650.0, 648.0)
    headlines = [
        Headline(at(11, 5), at(10, 58), "t", "Stocks tumble as Fed official warns on rates"),
        Headline(at(11, 5), at(9, 0), "t", "Stocks slip before the open"),  # too early
        Headline(at(11, 30), at(11, 3), "t", "Dow sinks on trade war fears"),  # seen too late
        Headline(at(11, 5), at(11, 1), "t", "Apple unveils a new phone"),  # not market news
    ]
    events = [
        EconomicEvent(at(11, 0), "Fed Chair Speaks", "high"),
        EconomicEvent(at(10, 0), "ISM Manufacturing PMI", "medium"),  # too early
    ]
    reasons = possible_reasons(move, headlines, events, known_by=at(11, 10))
    assert len(reasons) == 2
    assert "Fed Chair Speaks" in reasons[0] and "Fed official warns" in reasons[1]
    save_move(tmp_path, move, reasons, "right away")
    text = (tmp_path / "moves" / f"{TRADING_DAY}.csv").read_text()
    assert "Fed official warns" in text and "right away" in text
