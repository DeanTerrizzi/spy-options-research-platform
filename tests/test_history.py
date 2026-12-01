"""The long history of minute candles, and the test of entry signals on it."""

import json
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import TRADING_DAY, at

from spy0dte import history as h
from spy0dte import research as r
from spy0dte.models import ET, Bar, Quote
from spy0dte.research import Rules, Signal

RULES = Rules(
    hold_minutes=10, trail_r=0.0, cooldown_minutes=2, max_trades=3, strike_offset=0,
    max_spread=0.05, entry_slippage=0.02, entry_timeout=10, min_reward_to_cost=0.0,
    est_delta=0.5, est_fees=1.25,
)  # fmt: skip
FLATTEN = at(15, 45).timestamp()
MINUTE = timedelta(minutes=1)


def bar(start, o, hi, lo, c, symbol="SPY", volume=1000.0):
    return Bar(symbol, start, start + MINUTE, o, hi, lo, c, volume)


def flat_day(day=TRADING_DAY, price=650.0, first=(9, 20), last=(16, 0)):
    """A day of minute candles that go nowhere, from 9:20 to the close."""
    t, bars = at(*first, day=day), []
    while t < at(*last, day=day):
        bars.append(bar(t, price, price + 0.05, price - 0.05, price))
        t += MINUTE
    return bars


TEN, JUST_AFTER_TEN = at(10, 0), at(10, 0, 6)


@pytest.fixture(autouse=True)
def no_alpaca(monkeypatch):
    """Tests never read the owner's Alpaca keys (or reach Alpaca) unless they set fake ones."""
    monkeypatch.setattr(h, "alpaca_keys", lambda: None)


def signal(when=JUST_AFTER_TEN, way=1, spot=650.0, risk=0.5, reward=1.0):
    return Signal(when.timestamp(), way, spot, spot - way * risk, spot + way * reward)


def path(*candles, start=TEN):
    """Minute candles from 10:00 on, each (open, high, low, close)."""
    return [bar(start + i * MINUTE, *c) for i, c in enumerate(candles)]


# --- the saved minutes ---


def test_minutes_are_saved_by_day_and_merged(tmp_path):
    first = [bar(at(9, 30), 650, 651, 649, 650.5), bar(at(9, 31), 650.5, 651, 650, 650.8)]
    night = bar(at(20, 0), 1, 1, 1, 1)  # outside the hours kept
    weekend = bar(at(10, 0, day=date(2026, 10, 3)), 1, 1, 1, 1)
    assert h.save_minutes(tmp_path, "SPY", [*first, night, weekend]) == [TRADING_DAY]
    again = bar(at(9, 31), 650.5, 652, 650, 651.9)  # the same minute, fetched again
    h.save_minutes(tmp_path, "SPY", [again, bar(at(9, 32), 652, 652, 652, 652)])
    saved = h.load_minutes(tmp_path, "SPY", TRADING_DAY)
    assert [b.start for b in saved] == [at(9, 30), at(9, 31), at(9, 32)]
    assert saved[1].close == 651.9 and saved[0].end == at(9, 31)
    assert h.saved_days(tmp_path) == [TRADING_DAY] and h.saved_days(tmp_path, "VIX") == []
    text = (tmp_path / "history" / "SPY" / f"{TRADING_DAY}.csv").read_text()
    assert "2026-09-28T13:30:00+00:00" in text  # saved in UTC


def test_a_day_is_usable_when_it_covers_the_hours_the_bot_trades():
    assert h.usable(flat_day())
    assert h.usable(flat_day(last=(15, 50)))  # the lid closed a little early: still fine
    assert not h.usable(flat_day(last=(13, 0)))  # a half day
    assert not h.usable(flat_day()[:200] + flat_day()[230:])  # a half-hour gap


def test_a_days_move_is_set_against_the_days_before(tmp_path, monkeypatch):
    def day_of(day, width):  # minutes going nowhere, `width` from their low to their high
        return [replace(b, high=650.0 + width / 2, low=650.0 - width / 2) for b in flat_day(day)]

    monkeypatch.setattr(h, "QUIET_FROM", 4)
    days = [TRADING_DAY + timedelta(days=d) for d in (1, 2, 3, 4)]  # Tuesday to Friday
    for day, width in zip(days, (1.0, 2.0, 3.0, 4.0), strict=True):
        h.save_minutes(tmp_path, "SPY", day_of(day, width))
    assert h.how_quiet(tmp_path, days[-1]) is None  # three days before it: too few
    monday = TRADING_DAY + timedelta(days=7)
    h.save_minutes(tmp_path, "SPY", day_of(monday, 2.5))
    moved, more, since = h.how_quiet(tmp_path, monday)
    assert moved == pytest.approx(2.5 / 650) and more == 0.5 and since == days[0]
    assert h.how_quiet(tmp_path, monday + timedelta(days=1)) is None  # no minutes for it


def test_a_feed_candle_becomes_a_minute_bar():
    stamp = int(at(9, 30).timestamp() * 1000)
    prices = {"open": "650.1", "high": "650.4", "low": "650", "close": "650.3", "volume": "NaN"}
    candle = SimpleNamespace(time=stamp, **{k: Decimal(v) for k, v in prices.items()})
    made = h.candle_bar("VIX", candle)
    assert made.start == at(9, 30) and made.end == at(9, 31) and made.close == 650.3
    assert made.volume == 0.0  # an index has no volume
    candle.low = Decimal("NaN")
    assert h.candle_bar("VIX", candle) is None


def test_the_recorded_days_own_minutes_fill_in(tmp_path):
    # No history saved, but the bot recorded the day: its 5-second bars become minutes,
    # and its VIX quotes the levels.
    bars = tmp_path / "bars" / f"{TRADING_DAY}.csv"
    bars.parent.mkdir()
    rows, t = ["start,end,open,high,low,close,volume"], at(9, 30)
    while t < at(15, 50):
        end = t + timedelta(seconds=5)
        rows.append(f"{t.isoformat()},{end.isoformat()},650,650.2,649.9,650.1,10")
        t = end
    bars.write_text("\n".join(rows) + "\n")
    quotes = tmp_path / "quotes" / f"{TRADING_DAY}.csv"
    quotes.parent.mkdir()
    quotes.write_text(
        "ts,symbol,bid,ask\n"
        f"{at(9, 30, 10).isoformat()},VIX,16.1,16.1\n"
        f"{at(9, 30, 40).isoformat()},VIX,16.3,16.3\n"
        f"{at(9, 31, 5).isoformat()},SPY,650,650.01\n"
    )
    spy, indexes = h.minutes_of(tmp_path, TRADING_DAY)
    assert h.usable(spy) and spy[0].volume == 120 and spy[0].end == at(9, 31)
    assert [b.close for b in indexes["VIX"]] == [16.3] and indexes["VIX1D"] == []
    assert h.testable_days(tmp_path) == [TRADING_DAY]
    # A recorded day's test also keeps the entries from the bot's own candles, for `fidelity`
    h._daily.cache_clear()
    result = h.test_day(tmp_path, TRADING_DAY, ["orb-5", "combo-vix-vwap-ema"])
    assert set(result["own"]) == {"orb-5", "combo-vix-vwap-ema"} and set(result["trades"]) == {
        "orb-5"
    }


# --- replaying a day ---


def test_a_day_arrives_as_the_bot_would_have_seen_it():
    spy = [bar(at(9, 19), 1, 1, 1, 1), bar(at(9, 20), 650, 651, 649, 650.5)]
    vix = [bar(at(9, 20), 16, 16, 16, 16.2, "VIX")]
    events = h.day_events(spy, {"VIX": vix})
    kinds = [(type(e).__name__, e.symbol) for e in events]
    # From 9:20; the price and the level at the minute's end, the candle a few seconds on
    assert kinds == [("Quote", "SPY"), ("Quote", "VIX"), ("Bar", "SPY")]
    assert events[0] == Quote("SPY", at(9, 21), 650.5, 650.5)
    assert events[2].available > at(9, 21) and events[2].ts == events[2].available


def test_real_strategies_replay_from_candles(tmp_path):
    h.save_minutes(tmp_path, "SPY", flat_day())
    h._daily.cache_clear()
    result = h.test_day(tmp_path, TRADING_DAY, ["vwap-trend", "orb-5", "combo-vix-vwap-ema"])
    # Without the VIX family's levels that day, the strategy that reads them sits it out.
    assert set(result["trades"]) == {"vwap-trend", "orb-5"} and not result["vix"]
    assert result["trades"]["orb-5"] == []  # a day that goes nowhere: nothing to enter
    assert h.test_day(tmp_path, date(2026, 9, 29), ["orb-5"]) is None  # no minutes


def test_which_strategies_candles_can_replay():
    assert h.left_out("vwap-trend") is None and h.left_out("orb-5") is None
    assert "spreads" in h.left_out("calm-condor")
    assert h.left_out("gamma-walls") == "reads the options' open interest"
    assert h.left_out("tech-leads") == "reads other markets"
    assert h.left_out("news-mood") == "reads the headlines"
    assert h.left_out("expected-move-fade") == "prices options itself"
    assert h.reads_vix("combo-vix-vwap-ema") and not h.reads_vix("vwap-trend")
    names = h.testable()
    assert "vwap-trend" in names and "calm-condor" not in names and len(names) > 80


# --- following an entry ---


def test_an_entry_is_followed_to_its_target_stop_or_time():
    s = signal()  # long from 650: stop 649.50, target 651
    hit = h.follow(
        s, path((650, 650.4, 649.9, 650.3), (650.3, 651.2, 650.2, 651.1)), RULES, FLATTEN
    )
    assert (hit.reason, hit.move, hit.minutes) == ("target", 1.0, pytest.approx(1.9))
    stopped = h.follow(s, path((650, 650.2, 649.4, 649.6)), RULES, FLATTEN)
    assert (stopped.reason, stopped.move) == ("stop", -0.5)
    # A candle that holds both the stop and the target counts as the stop
    both = h.follow(s, path((650, 651.5, 649.4, 651.0)), RULES, FLATTEN)
    assert both.reason == "stop" and both.move == -0.5
    # A gap through the stop costs more than the stop
    gap = h.follow(s, path((650, 650.1, 650, 650), (648.8, 649, 648.5, 648.9)), RULES, FLATTEN)
    assert gap.reason == "stop" and gap.move == pytest.approx(-1.2)
    # Neither within the 10 minutes it holds: out at that candle's close
    slow = h.follow(s, path(*[(650, 650.2, 649.9, 650.1)] * 15), RULES, FLATTEN)
    assert slow.reason == "time" and slow.move == pytest.approx(0.1)
    assert slow.minutes == pytest.approx(9.9)
    # A put gains when SPY falls
    put = h.follow(signal(way=-1), path((650, 650.1, 648.9, 649.0)), RULES, FLATTEN)
    assert (put.reason, put.move) == ("target", 1.0)


def test_following_respects_the_flatten_the_trailing_stop_and_the_costs():
    late = signal(at(15, 40, 6))
    candles = path(*[(650, 650.2, 649.9, 650.1)] * 10, start=at(15, 40))
    closed = h.follow(late, candles, RULES, FLATTEN)
    assert closed.reason == "close" and closed.exit_time == at(15, 45).timestamp()
    assert h.follow(signal(at(15, 46)), candles, RULES, FLATTEN) is None
    # Trailing half a risk behind the best price: up 0.60, then back to 650.35
    trailing = replace(RULES, trail_r=0.5)
    trailed = h.follow(
        signal(), path((650, 650.6, 650, 650.5), (650.5, 650.55, 650.3, 650.4)), trailing, FLATTEN
    )
    assert trailed.reason == "stop" and trailed.move == pytest.approx(0.35)
    # A target too small to cover the costs enough times over isn't taken, as the bot's rule
    picky = replace(RULES, min_reward_to_cost=3.0)  # needs 3 x ($1 spread + $1.25 fees)
    assert h.follow(signal(reward=0.1), candles, picky, FLATTEN) is None
    assert h.follow(signal(reward=1.0), path((650, 651.1, 650, 651)), picky, FLATTEN) is not None
    assert h.follow(signal(risk=0.0), candles, RULES, FLATTEN) is None


def test_entries_are_taken_one_at_a_time():
    candles = path(*[(650, 650.2, 649.9, 650.1)] * 60)
    signals = [signal(at(10, m, 6)) for m in (0, 5, 11, 12, 30, 45)]
    taken = h.take(signals, candles, RULES, FLATTEN)
    # 10:00 holds to 10:10 and cools down to 10:12: 10:05 and 10:11 are missed. Then
    # 10:12, then 10:30: the daily limit of three.
    assert [datetime.fromtimestamp(t.time, ET).minute for t in taken] == [0, 12, 30]


# --- a tested day, and what it adds up to ---


def _tested(tmp_path, day, trades, signals=None, source="alpaca", **bots):
    """A saved day's test: `bots` are the bot's entries to set the source's against ("own",
    from its recording, or "feed", from tastytrade's candles); the same entries if none."""
    path_ = tmp_path / h.SIGNALS_DIR / f"{day}.json"
    path_.parent.mkdir(parents=True, exist_ok=True)
    signals = signals or {n: [[t[0], t[1]] for t in rows] for n, rows in trades.items()}
    saved = {"day": str(day), "source": source, "vix": True, "signals": signals, "trades": trades,
             "version": h.version(), "names": sorted(trades)}  # fmt: skip
    path_.write_text(json.dumps(saved | (bots or {"own": signals})))


def _trade(day, minute, move, way=1):
    return [at(10, minute, 6, day=day).isoformat(), way, 0.5, move, 5.0, "target"]


def test_testing_saves_each_day_once(tmp_path, monkeypatch):
    h.save_minutes(tmp_path, "SPY", flat_day())
    h._daily.cache_clear()
    calls = []

    def collect(data_dir, events, names, also=None):
        calls.append(names)
        return {n: [signal()] for n in names}

    monkeypatch.setattr(h, "collect", collect)
    monkeypatch.setattr(h, "testable", lambda data_dir=None: ["vwap-trend", "orb-5"])
    assert h.test(tmp_path, log=lambda _: None) == 1
    saved = h.load_day(tmp_path, TRADING_DAY)
    assert saved["names"] == ["vwap-trend", "orb-5"] and saved["source"] == "tastytrade"
    [trade] = saved["trades"]["orb-5"]  # the flat day: out at the time limit, about even
    assert trade[5] == "time" and trade[3] == 0.0
    assert "signals" not in saved  # every entry is kept only on days with the bot's candles too
    assert h.test(tmp_path, log=lambda _: None) == 0  # already tested
    monkeypatch.setattr(h, "testable", lambda data_dir=None: ["orb-5"])
    assert h.test(tmp_path, log=lambda _: None) == 0  # fewer strategies: nothing new to test
    monkeypatch.setattr(h, "testable", lambda data_dir=None: ["orb-5", "ema-cross"])
    assert h.test(tmp_path, log=lambda _: None) == 1 and len(calls) == 2  # a new one: again
    # The day's minutes arrive from Alpaca too: tested again, from those
    h.save_minutes(tmp_path, "SPY", flat_day(price=651.0), h.ALPACA)
    assert h.test(tmp_path, log=lambda _: None) == 1
    saved = h.load_day(tmp_path, TRADING_DAY)
    assert saved["source"] == "alpaca"
    # ...and with tastytrade's too, every entry from both is kept, to set side by side
    assert (
        saved["feed"]
        == saved["signals"]
        == {n: [[JUST_AFTER_TEN.isoformat(), 1]] for n in calls[-1]}
    )
    assert "own" not in saved and len(calls) == 4
    assert h.test(tmp_path, log=lambda _: None) == 0
    monkeypatch.setattr(h, "version", lambda: "new-code")
    assert h.load_day(tmp_path, TRADING_DAY) is None  # new trading code: tested again


def test_the_summary_grades_what_spy_did_for_each_strategys_entries(tmp_path, monkeypatch):
    monkeypatch.setattr(h, "testable", lambda data_dir=None: ["orb-5", "vwap-trend"])
    nothing = {"trades": 0, "pnl": 0.0, "per_trade": None}
    checked = {"drag": 0.5, "days": [], "estimate": nothing, "real": nothing, "correlation": None}
    monkeypatch.setattr(h, "calibration", lambda data_dir: checked)
    days = [date(2026, 8, 3) + timedelta(days=i) for i in range(12)]
    for i, day in enumerate(days):
        _tested(tmp_path, day, {
            # right by 30 cents, three times a day: 0.5 x 100 x 0.30 - 2.24 - 0.50 = +12.26
            "orb-5": [_trade(day, m, 0.30 + 0.01 * (i % 3)) for m in (0, 20, 40)],
            # right by 2 cents: not enough to cover the costs
            "vwap-trend": [_trade(day, m, 0.02) for m in (0, 20, 40)],
            "left-out-since": [_trade(day, 0, 5.0)],
        })  # fmt: skip
    s = h.summary(tmp_path)
    orb, trend = s["strategies"]
    assert (orb["name"], orb["verdict"]) == ("orb-5", "promising")
    assert orb["trades"] == 36 and orb["right"] == 1.0 and orb["move"] == pytest.approx(0.31)
    assert orb["per_trade"] == pytest.approx(0.5 * 100 * 0.31 - 2.24 - 0.5, abs=0.01)
    assert orb["needs"] == pytest.approx(0.0548)  # 5.5 cents of SPY to cover $2.74
    assert (trend["name"], trend["verdict"]) == ("vwap-trend", "losing")
    assert trend["per_trade"] == pytest.approx(1.0 - 2.74)
    assert s["counts"]["promising"] == 1 and len(s["days"]) == 12 and s["drag"] == 0.5
    assert orb["years"] == {"2026": pytest.approx(3 * orb["per_trade"], abs=0.01)}
    report = h.format_summary(s)
    assert "12 days of minute candles" in report and "5.5¢" in report and "orb-5" in report
    assert "by year" not in report  # one year only: nothing to set side by side
    assert "No days tested yet" in h.format_summary(h.summary(tmp_path / "empty"))
    # With an earlier year that went the other way, the hopeful rows are shown by year
    for i in range(3):
        day = date(2025, 8, 4) + timedelta(days=i)
        _tested(tmp_path, day, {"orb-5": [_trade(day, 0, -0.10)], "vwap-trend": []})
    orb = h.summary(tmp_path)["strategies"][0]
    assert orb["name"] == "orb-5" and orb["years"]["2025"] == pytest.approx(-5 - 2.74)
    assert list(orb["years"]) == ["2025", "2026"]
    report = h.format_summary(h.summary(tmp_path))
    assert "by year" in report and "2025     2026" in report and "-7.74" in report


def test_the_summary_is_kept_for_the_app(tmp_path, monkeypatch):
    from spy0dte.app import server

    monkeypatch.setattr(h, "testable", lambda data_dir=None: ["orb-5"])
    day = date(2026, 8, 3)
    _tested(tmp_path, day, {"orb-5": [_trade(day, 0, 0.3)]})
    assert h.load_summary(tmp_path) is None  # nothing kept yet
    kept = h.save_summary(tmp_path)
    assert kept["strategies"][0]["trades"] == 1 and h.load_summary(tmp_path) == kept
    assert [p.name for p in (tmp_path / "history").iterdir() if p.is_file()] == ["summary.json"]
    # The app shows the kept one without working it out again
    monkeypatch.setattr(h, "summary", lambda data_dir: 1 / 0)
    server._candles.clear()
    assert server.candle_test(tmp_path)["days"] == 1
    # Another tested day, or a strategy left out since: it's no longer the summary of what's there
    later = date(2026, 8, 4)
    _tested(tmp_path, later, {"orb-5": [_trade(later, 0, 0.3)]})
    assert h.load_summary(tmp_path) is None
    (tmp_path / h.SIGNALS_DIR / f"{later}.json").unlink()
    assert h.load_summary(tmp_path) == kept
    h._save_state(tmp_path, {"drifted": {"orb-5": "1 of its 9 entries matched"}})
    assert h.load_summary(tmp_path) is None
    (tmp_path / h.SUMMARY_FILE).write_text("{")  # cut off mid-write: as good as none
    assert h.load_summary(tmp_path) is None


# --- checks against the recorded days ---


def test_fidelity_compares_candle_entries_with_the_recordings(tmp_path, monkeypatch):
    day = TRADING_DAY
    stamp = lambda m: at(10, m, 6).isoformat()  # noqa: E731
    _tested(tmp_path, day, {"orb-5": [], "vix-reader": []}, signals={
        "orb-5": [[stamp(0), 1], [stamp(30), -1]],
        "vix-reader": [[stamp(m), 1] for m in (0, 5, 10, 15, 20, 25)],
    })  # fmt: skip
    lab = {
        "orb-5": [(signal(at(10, 0, 6)), True), (signal(at(10, 30, 8), way=-1), False)],
        "vix-reader": [(signal(at(10, m, 6)), True) for m in (0, 5)],
    }
    monkeypatch.setattr(r, "load_entries", lambda data_dir, d: lab if d == day else None)
    found = h.fidelity(tmp_path)
    assert found["orb-5"] == {"candles": 2, "recording": 2, "matched": 2, "days": 1, "share": 1.0}
    assert found["vix-reader"]["matched"] == 2 and found["vix-reader"]["share"] == pytest.approx(
        1 / 3
    )
    # The one that differs is left out from then on (and only told about once)
    notes = []
    assert list(h.note_drift(tmp_path, log=notes.append)) == ["vix-reader"]
    assert "2 of its 6 entries" in notes[0] and h.note_drift(tmp_path, log=notes.append) == {}
    monkeypatch.setattr("spy0dte.strategies.STRATEGIES", {"orb-5": None, "vix-reader": None})
    monkeypatch.setattr(h, "left_out", lambda name: None)
    assert h.testable(tmp_path) == ["orb-5"]
    # A day recorded badly isn't checked against
    monkeypatch.setattr(h, "_recorded_well", lambda data_dir, d: False)
    assert h.fidelity(tmp_path) == {}


def test_alike_sets_a_sources_entries_against_the_bots(tmp_path, monkeypatch):
    monkeypatch.setattr(
        h, "testable", lambda data_dir=None: ["orb-5", "volume-spike", "vwap-trend"]
    )
    nothing = {"trades": 0, "pnl": 0.0, "per_trade": None}
    checked = {"drag": 0.0, "days": [], "estimate": nothing, "real": nothing, "correlation": None}
    monkeypatch.setattr(h, "calibration", lambda data_dir: checked)
    days = [date(2026, 8, 3) + timedelta(days=i) for i in range(12)]
    stamp = lambda day, m: at(10, m, 6, day=day).isoformat()  # noqa: E731
    for i, day in enumerate(days):
        trades = {n: [_trade(day, 0, 0.3)] for n in ("orb-5", "volume-spike", "vwap-trend")}
        candles = {
            "orb-5": [[stamp(day, m), 1] for m in (0, 30)],
            "volume-spike": [[stamp(day, m), 1] for m in (0, 10, 20)],
            "vwap-trend": [[stamp(day, 0), 1]],
        }
        bot = {
            "orb-5": [[stamp(day, 0), 1], [stamp(day, 30), 1]],  # the same two
            # on the bot's volume: one the same, one a minute later, one the other way
            "volume-spike": [[stamp(day, 0), 1], [stamp(day, 11), 1], [stamp(day, 20), -1]],
            "vwap-trend": [[stamp(day, 0), 1]],
        }
        # The first days from before the recordings (tastytrade's candles), then the bot's own
        _tested(tmp_path, day, trades, candles, **{"feed" if i < 8 else "own": bot})
    # A day tested on the bot's own recording has nothing to be set against
    other = date(2026, 8, 17)
    _tested(tmp_path, other, {"orb-5": []}, {"orb-5": [[stamp(other, 0), 1]]}, source="recording",
            own={"orb-5": []})  # fmt: skip
    found = h.alike(tmp_path)
    assert found["orb-5"] == {"candles": 24, "bot": 24, "matched": 24, "days": 12, "share": 1.0}
    assert found["volume-spike"]["matched"] == 12 and found["volume-spike"]["share"] == 1 / 3
    s = h.summary(tmp_path)
    rows = {r["name"]: r for r in s["strategies"]}
    assert rows["orb-5"]["alike"] == 1.0 and not rows["orb-5"]["relative"]
    assert rows["volume-spike"]["alike"] == 1 / 3 and rows["volume-spike"]["relative"]
    # Too few entries on those days to say how alike: not judged, and not marked
    assert rows["vwap-trend"]["alike"] is None and not rows["vwap-trend"]["relative"]
    assert s["alike"] == {"days": 12, "share": pytest.approx(48 / 72), "relatives": 1}
    report = h.format_summary(s)
    assert "33%*" in report and "100%" in report and "on the 12 days that also have" in report
    assert "67% of the entries" in report and "Marked *: under 50%" in report


def test_calibration_measures_what_the_estimate_overstates(tmp_path, monkeypatch):
    day = TRADING_DAY
    # From candles: three trades, right by 10 cents each: 3 x (5.00 - 2.24) = +8.28
    _tested(tmp_path, day, {"orb-5": [_trade(day, m, 0.10) for m in (0, 20, 40)],
                            "vwap-trend": []})  # fmt: skip
    table = np.zeros((2, len(r.GRID) + 1, 4))
    table[0, r.AS_IS] = (3.0, 2, 1, 12.0)  # the exit lab, from real quotes: +$3 on 2 trades
    lab = {day: (["orb-5", "vwap-trend"], table, {})}
    monkeypatch.setattr(r, "saved_days", lambda data_dir: lab)
    c = h.calibration(tmp_path)
    assert c["days"] == [str(day)] and c["estimate"]["trades"] == 3 and c["real"]["trades"] == 2
    assert c["estimate"]["per_trade"] == pytest.approx(2.76) and c["real"]["per_trade"] == 1.5
    assert c["drag"] == pytest.approx(1.26)  # taken off every trade's estimate
    assert h.estimate(0.10, 0.5, c["drag"]) == pytest.approx(1.5)
    # An estimate that's too gloomy isn't raised: the drag is never less than nothing
    table[0, r.AS_IS] = (30.0, 2, 2, 12.0)
    assert h.calibration(tmp_path)["drag"] == 0.0
    assert h.calibration(tmp_path / "none")["drag"] == 0.0


# --- fetching ---


def test_update_saves_what_the_feed_gives(tmp_path, monkeypatch):
    asked = []

    async def fetch(symbols, since):
        asked.append(since)
        spy = flat_day() + flat_day(day=date(2026, 9, 29))
        return {
            "SPY": spy,
            "VIX": [bar(at(9, 30), 16, 16, 16, 16, "VIX")],
            "VIX1D": [],
            "VIX9D": [],
        }

    monkeypatch.setattr(h, "fetch", fetch)
    now = at(17, 0, day=date(2026, 9, 29))
    notes = []
    state = h.update(tmp_path, now, log=notes.append)
    assert asked == [now - h.FIRST_FETCH]  # the first time: as far back as the feed gives
    assert state["days"] == 2 and state["first"] == "2026-09-28" and state["last"] == "2026-09-29"
    assert state["symbols"] == {"SPY": 2, "VIX": 1, "VIX1D": 0, "VIX9D": 0}
    assert "tastytrade" in notes[0] and "saved: 2, 2026-09-28 to 2026-09-29" in notes[0]
    h.update(tmp_path, now + timedelta(days=1), log=notes.append)
    # Then from the last saved day on (it may have been fetched before it was over)
    assert asked[1] == datetime.combine(date(2026, 9, 29), time(0), tzinfo=ET)
    assert h.load_state(tmp_path)["days"] == 2


def test_the_strategies_page_shows_the_candle_test(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from spy0dte.app import server
    from spy0dte.app.server import create_app

    client = TestClient(create_app(tmp_path))
    page = client.get("/api/strategies").json()
    assert page["candles"]["days"] == 0 and page["candles"]["left_out"] > 10  # nothing tested yet
    rows = {r["name"]: r for r in page["rows"]}
    assert rows["calm-condor"]["candles"] == {"left_out": h.left_out("calm-condor")}
    assert rows["orb-5"]["candles"] is None
    days = [date(2026, 8, 3) + timedelta(days=i) for i in range(12)]
    for day in days:
        _tested(tmp_path, day, {"orb-5": [_trade(day, m, 0.30) for m in (0, 20, 40)]})
    server._candles.clear()
    page = client.get("/api/strategies").json()
    orb = {r["name"]: r for r in page["rows"]}["orb-5"]["candles"]
    assert orb["verdict"] == "promising" and orb["trades"] == 36 and page["candles"]["days"] == 12
    assert orb["alike"] == 1.0 and not orb["relative"] and list(orb["years"]) == ["2026"]
    assert page["candles"]["alike"] == {"days": 12, "share": 1.0, "relatives": 0}
    assert orb["fresh"] is None and page["candles"]["fresh"] is None  # the fresh years: not yet
    fresh = {"version": h.version(), "first": "2016-01-04", "last": "2022-12-30", "days": 1745,
             "holds": [], "counts": {"losing": 1}, "rule_set": "2026-10-28",
             "strategies": [{"name": "orb-5", "per_trade": -1.5, "per_day": -4.0,
                             "verdict": "losing", "years_up": 1, "move": 0.01, "tries": 162,
                             "holds": False}]}  # fmt: skip
    (tmp_path / "history" / "fresh-years.json").write_text(json.dumps(fresh))
    page = client.get("/api/strategies").json()
    orb = {r["name"]: r for r in page["rows"]}["orb-5"]["candles"]
    assert orb["fresh"]["verdict"] == "losing" and not orb["fresh"]["holds"]
    assert page["candles"]["fresh"]["tested"] == 1 and page["candles"]["fresh"]["holds"] == []
    # If the test can't be read, the page still loads without it
    monkeypatch.setattr(server, "candle_test", lambda data_dir: 1 / 0)
    assert client.get("/api/strategies").json()["candles"] is None


# --- years of minutes from Alpaca ---


def _alpaca_rows(day, first=(9, 30), last=(16, 0), price=650.0):
    t, rows = at(*first, day=day), []
    while t < at(*last, day=day):
        stamp = t.astimezone(h.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows.append({"t": stamp, "o": price, "h": price + 0.1, "l": price - 0.1, "c": price,
                     "v": 5000, "n": 40, "vw": price})  # fmt: skip
        t += MINUTE
    return rows


def test_alpacas_candles_are_read_a_page_at_a_time():
    day = TRADING_DAY
    rows = _alpaca_rows(day, last=(9, 34))
    asked, waits = [], []
    answers = [
        h.AlpacaError(429, "too many requests"),  # a pause, then the same page again
        {"bars": {"SPY": rows[:2]}, "next_page_token": "abc"},
        {"bars": {"SPY": [*rows[2:], {"t": "nonsense"}]}, "next_page_token": None},
    ]

    def get(url, keys):
        asked.append((url, keys))
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    pages = list(h.alpaca_pages("SPY", at(9, 30), at(16, 0), ("id", "secret"), get, waits.append))
    assert [len(p) for p in pages] == [2, 2] and waits == [20]  # the malformed row is dropped
    first = pages[0][0]
    assert first == Bar("SPY", at(9, 30), at(9, 31), 650.0, 650.1, 649.9, 650.0, 5000.0)
    url, keys = asked[1]
    assert keys == ("id", "secret") and url.startswith(h.ALPACA_URL + "?")
    for part in ("symbols=SPY", "timeframe=1Min", "feed=sip", "adjustment=raw", "limit=10000",
                 "start=2026-09-28T13%3A30%3A00Z", "end=2026-09-28T20%3A00%3A00Z"):  # fmt: skip
        assert part in url
    assert "page_token" not in url and "page_token=abc" in asked[2][0]
    # Any other error is the caller's to hear about
    with pytest.raises(h.AlpacaError, match="403"):
        list(h.alpaca_pages("SPY", at(9, 30), at(16, 0), ("id", "bad"), _refuses))


def _refuses(url, keys):
    raise h.AlpacaError(403, "forbidden")


def test_update_fetches_alpacas_years_and_carries_on_from_where_it_stopped(tmp_path, monkeypatch):
    async def nothing(symbols, since):
        return {s: [] for s in symbols}

    monkeypatch.setattr(h, "fetch", nothing)
    monkeypatch.setattr(h, "alpaca_keys", lambda: ("id", "secret"))
    asked = []
    days = [date(2026, 9, 24), date(2026, 9, 25), TRADING_DAY]

    def pages(symbol, start, end, keys):
        asked.append((start, end))
        for day in days:
            if day >= start.astimezone(ET).date():
                yield [h.alpaca_bar("SPY", r) for r in _alpaca_rows(day)]

    monkeypatch.setattr(h, "alpaca_pages", pages)
    notes = []
    now = at(17, 0)
    state = h.update(tmp_path, now, log=notes.append)
    # The first time from 2023, to 16 minutes ago (the free plan holds back the latest 15)
    assert asked == [(datetime.combine(h.ALPACA_FROM, time(0), tzinfo=ET), now - h.ALPACA_LATEST)]
    assert h.saved_days(tmp_path, source=h.ALPACA) == days and h.saved_days(tmp_path) == []
    assert h.history_days(tmp_path) == days and state["days"] == 3
    assert state["alpaca"] == {"through": str(TRADING_DAY)}
    assert "from Alpaca: fetched 3 days; saved: 3, 2026-09-24 to 2026-09-28" in notes[-1]
    assert (tmp_path / "history" / "alpaca" / "SPY" / "2026-09-24.csv").exists()
    # Then from the last day it got
    h.update(tmp_path, now + timedelta(days=1), log=notes.append)
    assert asked[1][0] == datetime.combine(TRADING_DAY, time(0), tzinfo=ET)
    # Without keys it isn't asked at all; and if it fails, the rest goes on
    monkeypatch.setattr(h, "alpaca_keys", lambda: None)
    h.update(tmp_path, now, log=notes.append)
    assert len(asked) == 2
    monkeypatch.setattr(h, "alpaca_keys", lambda: ("id", "bad"))
    monkeypatch.setattr(h, "alpaca_pages", lambda *a: _refuses("", a))
    h.update(tmp_path, now, log=notes.append)
    assert "Couldn't fetch minute candles from Alpaca (AlpacaError: 403: forbidden)" in notes[-1]


def test_alpacas_candles_must_line_up_with_the_feeds(tmp_path, monkeypatch):
    # A day both gave, with a price that moves: the same minutes agree; a minute's shift
    # would show the strategies each candle early, so it's refused.
    t, mine = at(9, 30), []
    while t < at(16, 0):
        price = 650 + ((t.minute * 7 + t.hour * 13) % 23) / 10
        mine.append(bar(t, price, price + 0.1, price - 0.1, price + 0.05))
        t += MINUTE
    h.save_minutes(tmp_path, "SPY", mine)
    shifted = [bar(b.start + MINUTE, b.open, b.high, b.low, b.close) for b in mine]
    assert h.lined_up(mine, mine) is True and h.lined_up(mine, shifted) is False
    assert h.lined_up(mine, mine[:50]) is None  # too few minutes in common to tell
    monkeypatch.setattr(h, "alpaca_keys", lambda: ("id", "secret"))

    async def nothing(symbols, since):
        return {s: [] for s in symbols}

    monkeypatch.setattr(h, "fetch", nothing)
    monkeypatch.setattr(h, "alpaca_pages", lambda symbol, start, end, keys: iter([shifted]))
    notes = []
    h.update(tmp_path, at(17, 0, day=date(2026, 9, 29)), log=notes.append)
    assert "don't line up with tastytrade's" in notes[-1]
    assert h.saved_days(tmp_path, source=h.ALPACA) == []  # nothing of it was kept
    monkeypatch.setattr(h, "alpaca_pages", lambda symbol, start, end, keys: iter([mine]))
    h.update(tmp_path, at(17, 0, day=date(2026, 9, 29)), log=notes.append)
    assert h.saved_days(tmp_path, source=h.ALPACA) == [TRADING_DAY]


def test_a_day_is_replayed_from_the_best_source_that_covers_it(tmp_path):
    day = TRADING_DAY
    assert h.spy_minutes(tmp_path, day) == ("none", [])
    h.save_minutes(tmp_path, "SPY", flat_day(price=650.0))  # tastytrade's
    assert h.spy_minutes(tmp_path, day)[0] == "tastytrade"
    h.save_minutes(tmp_path, "SPY", flat_day(price=651.0, last=(11, 0)), h.ALPACA)  # partial
    assert h.spy_minutes(tmp_path, day)[0] == "tastytrade"
    h.save_minutes(tmp_path, "SPY", flat_day(price=651.0), h.ALPACA)  # whole: preferred
    name, bars = h.spy_minutes(tmp_path, day)
    assert name == "alpaca" and bars[0].close == 651.0


def test_half_days_count_in_the_daily_history_but_arent_tested(tmp_path):
    assert [h.early_close(date(*d)) for d in ((2023, 7, 3), (2024, 11, 29), (2025, 12, 24))] == [
        True, True, True,
    ]  # fmt: skip
    # July 3, 2026 is the holiday itself (observed), and these are ordinary days
    assert not any(h.early_close(date(*d)) for d in ((2026, 7, 3), (2026, 7, 2), (2025, 11, 21),
                                                     (2023, 12, 22), (2026, 10, 2)))  # fmt: skip
    h.save_minutes(tmp_path, "SPY", flat_day(day=date(2025, 7, 2), price=640.0), h.ALPACA)
    # The 1 PM close before the holiday: its session at 645, then trades after hours at 700
    # nearly every minute, as a source that includes them has
    half = flat_day(day=date(2025, 7, 3), price=645.0, first=(9, 30), last=(13, 0))
    after = flat_day(day=date(2025, 7, 3), price=700.0, first=(13, 0), last=(16, 0))
    h.save_minutes(tmp_path, "SPY", half + after, h.ALPACA)
    late = flat_day(day=date(2025, 7, 7), price=1.0, first=(11, 0))  # a fetch cut off: not a day
    h.save_minutes(tmp_path, "SPY", late, h.ALPACA)
    h._daily.cache_clear()
    daily = h._daily(tmp_path)
    assert daily.half_hour_closes(date(2025, 7, 8), 2) == [645.0, 645.0]  # not the 700s
    assert not h.usable(half + after)  # ...and a half day's entries aren't tested
    assert h.test_day(tmp_path, date(2025, 7, 3), ["orb-5"]) is None


def test_saving_the_keys_leaves_the_rest_of_env_alone(tmp_path):
    env = tmp_path / ".env"
    env.write_text("TT_SECRET=one\n# a note\nAPCA_API_KEY_ID=old\nNTFY_TOPIC=two")
    h.save_keys(env, {"APCA_API_KEY_ID": "new-id", "APCA_API_SECRET_KEY": "new-secret"})
    assert env.read_text().splitlines() == [
        "TT_SECRET=one", "# a note", "NTFY_TOPIC=two",
        "APCA_API_KEY_ID=new-id", "APCA_API_SECRET_KEY=new-secret",
    ]  # fmt: skip
    assert env.stat().st_mode & 0o777 == 0o600
    assert [p.name for p in tmp_path.iterdir()] == [".env"]  # no scratch file left behind
    fresh = tmp_path / "new" / ".env"
    fresh.parent.mkdir()
    h.save_keys(fresh, {"A": "1"})
    assert fresh.read_text() == "A=1\n"


def test_setting_up_alpaca_saves_only_keys_that_work(tmp_path):
    env = tmp_path / ".env"
    env.write_text("TT_SECRET=one\n")
    said = []
    answers = {"API key ID: ": " my-id ", "secret": "my-secret"}

    def ask(prompt):
        return answers["secret" if "Secret" in prompt else prompt]

    def works(url, keys):
        assert keys == ("my-id", "my-secret") and "limit=5" in url
        return {"bars": {"SPY": _alpaca_rows(TRADING_DAY, last=(9, 33))}, "next_page_token": None}

    now = at(12, 0, day=date(2026, 10, 2))
    assert not h.setup_alpaca(env, ask, ask, _refuses, said.append, now)
    assert env.read_text() == "TT_SECRET=one\n" and "didn't accept those keys" in said[-1]
    empty = lambda url, keys: {"bars": {}, "next_page_token": None}  # noqa: E731
    assert not h.setup_alpaca(env, ask, ask, empty, said.append, now)
    assert not h.setup_alpaca(env, lambda prompt: "", ask, works, said.append, now)

    def closed(prompt):
        raise EOFError

    assert not h.setup_alpaca(env, closed, ask, works, said.append, now)
    assert env.read_text() == "TT_SECRET=one\n"  # nothing saved by any of those
    assert h.setup_alpaca(env, ask, ask, works, said.append, now)
    assert (
        env.read_text() == "TT_SECRET=one\nAPCA_API_KEY_ID=my-id\nAPCA_API_SECRET_KEY=my-secret\n"
    )
    assert "my-secret" not in "".join(said) and "my-id" not in "".join(said)  # never shown
    assert "The keys work" in said[-1]


def test_the_bots_own_minutes_keep_the_last_one_without_its_final_bar(tmp_path):
    """The recording's last 5-second bar (3:59:55 to 4:00) isn't always saved; the 3:59 candle
    must still count, or a day read from the bot's own bars falls short of the close."""
    path = tmp_path / "bars" / f"{TRADING_DAY}.csv"
    path.parent.mkdir()
    rows, t = ["start,end,open,high,low,close,volume"], at(15, 58)
    for k in range(23):  # 3:58:00 to 3:59:50: the 3:59:55 bar is missing
        end = t + timedelta(seconds=5)
        rows.append(f"{t.isoformat()},{end.isoformat()},650,{650 + k / 100},649.5,650.1,10")
        t = end
    path.write_text("\n".join(rows) + "\n")
    minutes = h.own_minutes(tmp_path, TRADING_DAY)
    assert [m.start for m in minutes] == [at(15, 58), at(15, 59)]
    assert minutes[1].high == 650.22 and minutes[1].volume == 110 and minutes[0].volume == 120
