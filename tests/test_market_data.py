import asyncio
import csv
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as Event

import pytest
from conftest import CALL, TRADING_DAY, at
from test_strategy import CALL_651, FAST, Harness

from spy0dte import recorder
from spy0dte.backtest import variant_label
from spy0dte.engine import TradingEngine
from spy0dte.features import MarketState, entry_features
from spy0dte.market import DailyBar, DailyHistory, load_daily, save_daily
from spy0dte.models import ET, Bar, Quote
from spy0dte.options import (
    SECONDS_PER_YEAR,
    black_scholes,
    expected_daily_move,
    greeks,
    implied_vol,
)
from spy0dte.recorder import (
    HistoryCollector,
    LiveFeed,
    OptionStats,
    candle_symbol,
    extras_guard,
)
from spy0dte.risk import RiskGuard, RiskLimits
from spy0dte.sim_broker import SimBroker
from spy0dte.strategies import make_strategy


def rows(path):
    return list(csv.DictReader(path.read_text().splitlines()))


# --- option math ---


def test_implied_volatility_recovers_the_volatility_used_to_price():
    years = 3 * 3600 / SECONDS_PER_YEAR  # 3 hours to the close
    for right in ("C", "P"):
        price = black_scholes(650.0, 651.0, years, 0.18, right)
        assert implied_vol(price, 650.0, 651.0, years, right) == pytest.approx(0.18, abs=1e-6)
    assert implied_vol(0.5, 650.0, 649.0, years, "C") is None  # below what it's worth now


def test_greeks():
    years = 3 * 3600 / SECONDS_PER_YEAR
    call, put = greeks(650, 650, years, 0.15, "C"), greeks(650, 650, years, 0.15, "P")
    assert 0.45 < call.delta < 0.55 and -0.55 < put.delta < -0.45
    assert call.theta_per_hour < 0 and call.gamma > 0
    later = greeks(650, 650, years / 3, 0.15, "C")
    assert later.theta_per_hour < call.theta_per_hour  # decay speeds up toward the close
    assert expected_daily_move(650, 16) == pytest.approx(650 * 0.16 / 252**0.5)


# --- daily history ---


def bar(day, o, h, low, c):
    return DailyBar(day, o, h, low, c, 1000)


def test_daily_history_merges_and_never_includes_today(tmp_path):
    d = [TRADING_DAY - timedelta(days=n) for n in (3, 2, 1, 0)]
    save_daily(tmp_path, "SPY", [bar(d[0], 1, 2, 0.5, 1.5), bar(d[1], 1, 2, 0.5, 1.2)])
    save_daily(tmp_path, "SPY", [bar(d[1], 1, 2, 0.5, 1.8), bar(d[3], 9, 9, 9, 9)])
    loaded = load_daily(tmp_path)
    assert [b.day for b in loaded] == [d[0], d[1], d[3]] and loaded[1].close == 1.8
    history = DailyHistory(loaded)
    assert history.previous(d[3]).day == d[1]  # not today's own bar
    assert [b.day for b in history.before(d[3], 1)] == [d[1]]


# --- the recorder's extras ---


def test_candle_symbols():
    assert candle_symbol("SPY{=5s,tho=true}") == ("SPY", "5s")
    assert candle_symbol("SPY{=m}") == ("SPY", "m")
    assert candle_symbol("VIX1D{=d,tho=true}") == ("VIX1D", "d")


def test_option_stats_wait_a_minute_then_snapshot_every_minute(tmp_path):
    stats = OptionStats(tmp_path)
    stats.update(CALL, iv=0.15, delta=float("nan"), volume=100)
    stats.snapshot_if_due(at(10, 0))  # starts the clock
    stats.update(CALL, volume=150, open_interest=20)
    stats.snapshot_if_due(at(10, 0, 30))
    assert not list(tmp_path.glob("*.csv"))
    stats.snapshot_if_due(at(10, 1))
    stats.close()
    [row] = rows(tmp_path / f"{TRADING_DAY}.csv")
    assert row["iv"] == "0.15" and row["delta"] == "" and row["volume"] == "150.0"


def test_history_adds_up_spy_days_and_keeps_the_premarket(tmp_path):
    today = TRADING_DAY
    friday = today - timedelta(days=3)
    history = HistoryCollector(tmp_path, today)
    for minute, (o, c) in ((0, (770.0, 771.0)), (30, (771.0, 769.5))):
        start = at(15, minute, day=friday)
        history.add("SPY", "30m", Bar("SPY", start, start, o, max(o, c) + 1, min(o, c) - 1, c, 10))
    history.add("SPY", "30m", Bar("SPY", at(9, 30), at(10, 0), 1, 1, 1, 1, 1))  # today: unfinished
    midnight = datetime.combine(friday, datetime.min.time(), tzinfo=UTC)
    history.add("VIX", "d", Bar("VIX", midnight, midnight, 15, 16, 14, 15.5, 0))
    history.add("SPY", "m", Bar("SPY", at(8, 0), at(8, 1), 768, 768.2, 767.9, 768.1, 5))
    history.add("SPY", "m", Bar("SPY", at(9, 30), at(9, 31), 1, 1, 1, 1, 1))  # not pre-market
    history.flush()
    [spy] = load_daily(tmp_path)
    assert (spy.day, spy.open, spy.close, spy.high, spy.low, spy.volume) == (
        friday, 770.0, 769.5, 772.0, 768.5, 20,
    )  # fmt: skip
    assert load_daily(tmp_path, "VIX")[0].day == friday  # stamped at midnight UTC
    [premarket] = rows(tmp_path / "premarket" / f"{today}.csv")
    assert premarket["close"] == "768.1"


def test_extras_problems_never_escape():
    with extras_guard("test"):
        raise AttributeError("a field the feed didn't send")


class FakeStreamer:
    def __init__(self, events):
        self.events = events

    async def listen(self, cls):
        for e in self.events.get(cls, []):
            yield e
        await asyncio.Event().wait()  # then nothing more


def test_live_feed_records_index_levels_option_stats_and_history(tmp_path, monkeypatch):
    real_sleep = asyncio.sleep

    async def quick_sleep(delay, *args, **kwargs):
        await real_sleep(min(delay, 0.01))

    monkeypatch.setattr(recorder.asyncio, "sleep", quick_sleep)
    now = datetime.now(UTC)
    today = now.astimezone(ET).date()
    yesterday = today - timedelta(days=1)

    def ms(t):
        return int(t.timestamp() * 1000)

    def candle(symbol, t, o, c, volume=100.0):
        return Event(event_symbol=symbol, time=ms(t), open=o, high=max(o, c), low=min(o, c),
                     close=c, volume=volume)  # fmt: skip

    Q, C, T, G, S = (type(n, (), {}) for n in "QCTGS")
    feed = LiveFeed(15, tmp_path)
    feed._quote_cls, feed._candle_cls, feed._trade_cls = Q, C, T
    feed._greeks_cls, feed._summary_cls = G, S
    feed._symbols = {"SPY": "SPY", ".SPY-C": CALL}
    feed.today = today
    feed.open_at, feed.close_at = now - timedelta(hours=1), now + timedelta(seconds=1.2)
    half_hour = datetime.combine(yesterday, datetime.min.time(), tzinfo=ET) + timedelta(hours=10)
    feed._streamer = FakeStreamer(
        {
            Q: [
                Event(
                    event_symbol="SPY",
                    bid_price=650.0,
                    ask_price=650.02,
                    bid_time=0,
                    ask_time=0,
                    event_time=0,
                )
            ],  # fmt: skip
            C: [
                candle("SPY{=5s,tho=true}", now - timedelta(minutes=1), 650.0, 650.1),
                candle("SPY{=30m,tho=true}", half_hour, 649.0, 651.0),
                candle(
                    "VIX{=d,tho=true}",
                    datetime.combine(yesterday, datetime.min.time(), tzinfo=UTC),
                    15.0,
                    15.5,
                    volume=None,
                ),  # fmt: skip
                candle(
                    "SPY{=m}",
                    datetime.combine(today, datetime.min.time(), tzinfo=ET) + timedelta(hours=8),
                    648.0,
                    648.5,
                ),  # fmt: skip
            ],
            T: [
                Event(event_symbol="VIX1D", price=11.5, time=ms(now), day_volume=None),
                Event(event_symbol=".SPY-C", price=1.0, time=ms(now), day_volume=1234),
            ],
            G: [
                Event(event_symbol=".SPY-C"),  # missing fields: skipped, the feed carries on
                Event(
                    event_symbol=".SPY-C",
                    volatility=0.15,
                    delta=0.5,
                    gamma=0.1,
                    theta=-1.2,
                    vega=0.05,
                    price=1.01,
                ),  # fmt: skip
            ],
            S: [Event(event_symbol=".SPY-C", open_interest=321)],
        }
    )

    async def run():
        return [e async for e in feed.events()]

    events = asyncio.run(run())
    assert any(isinstance(e, Quote) and e.symbol == "VIX1D" and e.bid == 11.5 for e in events)
    assert any(isinstance(e, Bar) and e.symbol == "SPY" for e in events)
    [row] = rows(tmp_path / "options" / f"{today}.csv")
    assert row["symbol"] == CALL and row["iv"] == "0.15" and row["volume"] == "1234.0"
    assert row["open_interest"] == "321.0"
    assert load_daily(tmp_path)[0].close == 651.0
    assert load_daily(tmp_path, "VIX")[0].close == 15.5
    assert (tmp_path / "premarket" / f"{today}.csv").exists()


# --- features ---


def test_option_regime_and_trend_features():
    spot, strike = 650.0, 650.0
    close_at = at(16, 0)
    now = at(13, 0)
    years = 3 * 3600 / SECONDS_PER_YEAR
    mid = black_scholes(spot, strike, years, 0.2, "C")
    quote = Quote(CALL, now, round(mid - 0.01, 2), round(mid + 0.01, 2))
    candle = Bar("SPY", at(12, 59), at(13, 0), 649.5, 650.2, 649.4, spot, 1000)
    past = [bar(TRADING_DAY - timedelta(days=n), 640 + n, 645, 635, 640) for n in range(25, 0, -1)]
    past[-1] = bar(TRADING_DAY - timedelta(days=1), 645, 648, 644, 647)  # yesterday: up
    market = MarketState(DailyHistory(past), vix=16, vix1d=12, day_high=652, day_low=648,
                         close_at=close_at)  # fmt: skip

    def features(direction):
        return entry_features(
            direction, 649.0, 652.0, candle, [candle], 648.0, 650.1, 650.0, 649.8, 55, 0.3,
            quote, now, (), None, market,
        )  # fmt: skip

    f = features(1)
    assert f["iv"] == pytest.approx(0.2, abs=0.01) and 0.45 < f["delta"] < 0.55
    assert f["theta_share"] > 0 and f["extrinsic_share"] == pytest.approx(1.0)
    assert f["minutes_to_close"] == 180
    assert f["vix1d"] == 12 and f["vix_ratio"] == 0.75
    assert f["move_used"] == pytest.approx(4 / expected_daily_move(spot, 12))
    assert f["gap"] == pytest.approx((648 / 647 - 1) * 100)  # opened above yesterday's close
    assert f["prev_day"] > 0 and features(-1)["prev_day"] < 0  # signed by the trade's direction
    assert f["prev_range"] == 1.5  # above yesterday's high
    assert entry_features(-1, 651, 648, candle, [candle], 648, 650.1, 650, 649.8, 55, 0.3,
                          quote, now)["gap"] == 0  # fmt: skip


# --- strike choice ---


def _signal(settings):
    h = Harness(settings)
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30))
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0)  # a call; the nearest strike is 650
    return h.strategy._entry


def test_strike_offset_picks_in_or_out_of_the_money():
    assert _signal(FAST).symbol == CALL_651  # 650's spread is too wide, so the next nearest
    assert _signal(replace(FAST, strike_offset=-1)).symbol == CALL_651  # one out of the money
    assert _signal(replace(FAST, strike_offset=1)) is None  # 649 isn't streamed
    assert make_strategy("vwap-trend", strike_offset=1).s.strike_offset == 1
    assert variant_label(strike_offset=1) == "strikes 1 in the money"
    assert variant_label(trail_r=1.0, strike_offset=-2) == "trailing 1R, strikes 2 out of the money"


def test_engine_reports_index_levels():
    engine = TradingEngine(Harness().strategy, SimBroker(), RiskGuard(RiskLimits()))
    assert engine.index_level("VIX1D") is None
    engine.on_quote(Quote("VIX1D", at(10, 0), 11.5, 11.5))
    assert engine.index_level("VIX1D") == 11.5


# --- data coverage ---


def test_coverage_spots_a_late_start_and_missing_extras(tmp_path):
    from spy0dte.coverage import day_coverage

    (tmp_path / "quotes").mkdir()
    (tmp_path / "quotes" / f"{TRADING_DAY}.csv").write_text(
        "ts,symbol,bid,ask\n"
        f"{at(13, 58).isoformat()},SPY,650,650.02\n"
        f"{at(13, 58).isoformat()},{CALL},1.0,1.02\n"
        f"{at(13, 59).isoformat()},VIX1D,11.5,11.5\n"
        f"{at(15, 59).isoformat()},SPY,650,650.02\n"
    )
    c = day_coverage(tmp_path, TRADING_DAY)
    assert "SPY 13:58-15:59, 4 quotes (1 options, 1 indexes)" in c.summary()
    problems = c.problems()
    assert "quotes start at 13:58, after the open" in problems
    assert "no VIX, VIX9D levels" in problems and "no option Greeks" in problems
    assert not any("stop at" in p for p in problems)
    assert day_coverage(tmp_path, TRADING_DAY - timedelta(days=1)).summary() == "nothing recorded"
