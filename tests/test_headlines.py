from dataclasses import replace
from datetime import UTC, date, timedelta

import pytest
from conftest import CALL, TRADING_DAY, at
from test_strategy import CALL_651, FAST, Harness

from spy0dte import headlines as hl
from spy0dte.daily import Supervisor
from spy0dte.daytrade import news_mood_signal
from spy0dte.features import entry_features
from spy0dte.headlines import (
    HEADLINE_DELAY,
    Headline,
    HeadlineStore,
    briefing,
    collect_interval,
    headline_key,
    history,
    is_market_news,
    load_day,
    parse_rss,
    previous_close,
    save_new,
    score,
)
from spy0dte.models import Bar, Quote
from spy0dte.strategies import make_strategy

MONDAY = TRADING_DAY  # 2026-09-28
FRIDAY = MONDAY - timedelta(days=3)


# --- scoring ---


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Stocks fall as higher oil prices, Treasury yields weigh - reuters.com", -1),
        ("Surging Treasury yields pose a brand new problem for the Fed", -1),
        ("Stocks rally to record high as inflation cools", 1),
        ("Dow futures rise after jobs report beats expectations", 1),
        ("Oil prices jump on Middle East tensions", -1),
        ("Stocks rise as yields fall", 1),
        ("Nearly half the stocks in the S&P 500 are at cross purposes", 0),
    ],
)
def test_score(title, expected):
    assert score(title) == expected


def test_only_market_wide_news_counts():
    assert is_market_news("S&P 500 futures slip ahead of CPI")
    assert is_market_news("Fed's Waller says rate cuts are coming")
    assert not is_market_news("Why is Fair Isaac stock sliding today?")  # one company
    assert not is_market_news("Federalist Society meets")  # "fed" only as a word


# --- feeds and files ---

RSS = b"""<?xml version="1.0"?><rss><channel>
<item><title>Stocks slide as yields jump</title><link>https://x/1</link>
  <pubDate>Mon, 28 Sep 2026 12:00:00 GMT</pubDate></item>
<item><title>Future-dated story</title><pubDate>Mon, 28 Sep 2026 23:00:00 GMT</pubDate></item>
<item><title>No date</title></item>
<item><title></title></item>
</channel></rss>"""


def test_parse_rss():
    seen = at(9, 0)
    first, future, undated = parse_rss("test", RSS, seen)
    assert first.title == "Stocks slide as yields jump" and first.link == "https://x/1"
    assert first.published == at(8, 0)  # 12:00 GMT
    assert future.published == seen and undated.published == seen  # never after seen


def test_same_story_from_two_feeds_is_saved_once(tmp_path):
    a = Headline(at(9, 0), at(8, 0), "cnbc", "Stocks slide as yields jump")
    b = Headline(at(9, 0), at(8, 0), "google", "Stocks slide as yields jump - CNBC")
    assert headline_key(a.title) == headline_key(b.title)
    assert save_new(tmp_path, [a, b]) == [a]
    assert save_new(tmp_path, [b]) == []  # already saved
    [loaded] = load_day(tmp_path, MONDAY)
    assert loaded == a


def test_collects_often_before_the_open_and_rarely_at_night():
    assert collect_interval(at(4, 0)) == timedelta(minutes=5)
    assert collect_interval(at(15, 59)) == timedelta(minutes=5)
    assert collect_interval(at(20, 0)) == timedelta(minutes=30)
    assert collect_interval(at(10, 0, day=MONDAY - timedelta(days=1))) == timedelta(minutes=30)


def test_collect_if_due(tmp_path, monkeypatch):
    fetched = [Headline(at(9, 0), at(8, 0), "t", "Stocks rally")]
    calls = []
    monkeypatch.setattr(hl, "FEEDS", {"t": "url"})
    monkeypatch.setattr(hl, "fetch", lambda source, url, now: calls.append(now) or fetched)
    assert "1 new headlines" in hl.collect_if_due(tmp_path, at(9, 0).astimezone(UTC))
    assert hl.collect_if_due(tmp_path, at(9, 0).astimezone(UTC)) is None  # not due yet
    assert len(calls) == 1

    def broken(source, url, now):
        raise OSError("offline")

    monkeypatch.setattr(hl, "fetch", broken)
    assert "offline" in hl.collect_if_due(tmp_path, at(9, 10).astimezone(UTC))
    assert "offline" in hl.collect_if_due(tmp_path, at(9, 11).astimezone(UTC))  # retried soon


def test_service_never_crashes_over_headlines(tmp_path, monkeypatch):
    def boom(data_dir):
        raise RuntimeError("feed exploded")

    monkeypatch.setattr(hl, "collect_if_due", boom)
    sup = Supervisor(tmp_path)
    sup.logs.mkdir(parents=True)
    sup.collect_headlines()
    assert "feed exploded" in next(sup.logs.glob("*.log")).read_text()


# --- the mood ---


def bullish(n, published, seen=None, day=MONDAY):
    seen = seen or published
    return [Headline(seen, published, "t", f"Stocks rally, story {i}") for i in range(n)]


def test_premarket_mood_covers_the_previous_close_to_the_open():
    assert previous_close(MONDAY) == at(16, 0, day=FRIDAY)  # over the weekend
    store = HeadlineStore(
        bullish(5, at(18, 0, day=FRIDAY))  # after Friday's close: counts
        + [Headline(at(15, 0, day=FRIDAY), at(15, 0, day=FRIDAY), "t", "Stocks tumble")]
        + [Headline(at(10, 0), at(10, 0), "t", "Stocks tumble")]  # after the open: doesn't
    )
    mood = store.premarket_mood(at(9, 45))
    assert mood.score == 1 and mood.count == 5 and mood.label == "leaning bullish"


def test_a_headline_counts_only_a_minute_after_the_bot_saw_it():
    # Published overnight, but the bot only saw them at 9:40.
    store = HeadlineStore(bullish(5, at(7, 0), seen=at(9, 40)))
    assert store.premarket_mood(at(9, 40) + HEADLINE_DELAY - timedelta(seconds=1)) is None
    assert store.premarket_mood(at(9, 40) + HEADLINE_DELAY).count == 5


def test_mood_needs_enough_headlines_and_recent_mood_looks_back_an_hour():
    store = HeadlineStore(bullish(4, at(8, 0)))
    assert store.premarket_mood(at(9, 45)) is None  # 4 is too few
    store.add(bullish(5, at(11, 0), seen=at(11, 0)))
    assert store.recent_mood(at(11, 30)).count == 5
    assert store.recent_mood(at(12, 30)) is None
    assert store.flow(at(11, 30)) == 5


def test_briefing():
    store = HeadlineStore(bullish(6, at(8, 0)))
    text = briefing(store, at(9, 45))
    assert "Pre-market news mood: leaning bullish" in text and "Stocks rally" in text
    evening = HeadlineStore(bullish(6, at(17, 0)))
    assert "since the close: leaning bullish" in briefing(evening, at(20, 0))


def test_history_compares_the_mood_with_spys_day():
    store = HeadlineStore(bullish(6, at(8, 0)))
    bars = [
        Bar("SPY", at(9, 30), at(9, 31), 650, 650.5, 649.9, 650.4, 1),
        Bar("SPY", at(15, 59), at(16, 0), 651, 651.2, 650.9, 651.0, 1),
    ]
    text = history(store, {MONDAY: bars, date(2026, 9, 29): []})
    assert "leaning bullish" in text and "day  +1.00" in text
    assert "matched SPY's direction on 1" in text


# --- trading with it ---


def test_mood_features_lean_with_the_trade():
    store = HeadlineStore(bullish(6, at(8, 0)))
    candle = Bar("SPY", at(10, 10), at(10, 11), 650, 650.5, 649.9, 650.4, 1000)
    quote = Quote(CALL, at(10, 11), 1.00, 1.02)
    args = (candle, [candle], 650, 650.2, 650.1, 650.0, 55, 0.3, quote, at(10, 11), ())
    call = entry_features(1, 650.0, 651.0, *args, store)
    put = entry_features(-1, 651.0, 650.0, *args, store)
    assert call["premarket_mood"] == 1 and put["premarket_mood"] == -1
    assert call["news_flow"] == 0  # none published in the last hour
    assert entry_features(1, 650.0, 651.0, *args)["premarket_mood"] == 0  # no headlines


def _signal_with_mood(settings, store):
    h = Harness(settings)
    h.engine.headlines = store
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30))
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0)  # a call setup
    return h


def test_mood_filter_skips_trades_against_the_news():
    bearish = HeadlineStore(
        [Headline(at(8, 0), at(8, 0), "t", f"Stocks tumble, story {i}") for i in range(5)]
    )
    assert _signal_with_mood(FAST, bearish).strategy._entry  # filter off by default
    assert _signal_with_mood(replace(FAST, mood_filter=0.3), bearish).strategy._entry is None
    agreeing = HeadlineStore(bullish(5, at(8, 0)))
    assert _signal_with_mood(replace(FAST, mood_filter=0.3), agreeing).strategy._entry


def test_news_mood_signal():
    assert news_mood_signal(0.5, 0.25, close=651, vwap=650, day_open=650.5) == 1
    assert news_mood_signal(0.5, 0.25, close=649, vwap=650, day_open=650.5) == 0  # SPY disagrees
    assert news_mood_signal(-0.5, 0.25, close=649, vwap=650, day_open=650.5) == -1
    assert news_mood_signal(0.1, 0.25, close=651, vwap=650, day_open=650.5) == 0  # too mixed
    assert news_mood_signal(None, 0.25, close=651, vwap=650, day_open=650.5) == 0


def test_news_mood_buys_a_call_at_9_45_after_bullish_premarket_news():
    h = Harness(strategy=make_strategy("news-mood"))
    h.engine.headlines = HeadlineStore(bullish(6, at(8, 0)))
    h.option_quotes(at(9, 30, 5))
    h.spy(at(9, 30, 5), 650.0)
    h.warm_up(until_minute=45)  # rising: above VWAP and the open
    entry = h.strategy._entry
    assert entry.sent == at(9, 45) and entry.symbol == CALL_651 and entry.direction == 1
    assert entry.stop == pytest.approx(649.92)  # the day's low so far
