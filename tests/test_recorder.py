from conftest import CALL, TRADING_DAY, at

from spy0dte.backtest import load_bars_csv, load_quotes_csv
from spy0dte.models import Bar, Quote
from spy0dte.recorder import (
    BarWriter,
    CandleCollector,
    QuoteWriter,
    load_env,
    occ_symbol,
    pick_strikes,
    strikes_to_add,
)


def test_occ_symbol_matches_the_standard_format():
    assert occ_symbol(TRADING_DAY, "C", 650) == CALL
    assert occ_symbol(TRADING_DAY, "P", 649.5) == "SPY260928P00649500"


def test_pick_strikes_centers_on_the_spot_price():
    strikes = [float(k) for k in range(640, 661)]
    assert pick_strikes(strikes, 650.30, 2) == [649.0, 650.0, 651.0, 652.0]


def test_the_strikes_follow_spy_once_it_nears_the_edge():
    listed = [float(k) for k in range(700, 801)]
    morning = set(pick_strikes(listed, 765.4, 15))  # 751 to 780
    assert strikes_to_add(listed, morning, 762.0, 15) == []  # well inside
    assert strikes_to_add(listed, morning, 755.5, 15) == []  # 5 strikes still below
    added = strikes_to_add(listed, morning, 754.5, 15)  # only 4 below: the 15 under it
    assert added == [float(k) for k in range(740, 751)]
    assert strikes_to_add(listed, morning | set(added), 754.5, 15) == []  # streamed once


def test_the_feed_streams_the_strikes_it_adds(tmp_path):
    import asyncio
    from types import SimpleNamespace

    from spy0dte.recorder import LiveFeed

    def option(right, strike):
        return SimpleNamespace(root_symbol="SPY", strike_price=strike,
                               option_type=SimpleNamespace(value=right),
                               streamer_symbol=f".SPY260928{right}{strike}")  # fmt: skip

    asked = []

    async def subscribe(kind, symbols):
        asked.append((kind, sorted(symbols)))

    feed = LiveFeed(2, tmp_path)
    feed.today = TRADING_DAY
    feed._todays = [option(r, k) for r in "CP" for k in range(640, 661)]
    feed._listed = [float(k) for k in range(640, 661)]
    feed._streamed = {649.0, 650.0, 651.0, 652.0}
    feed._symbols = {"SPY": "SPY"}
    feed._streamer = SimpleNamespace(subscribe=subscribe)
    feed._quote_cls, feed._trade_cls, feed._greeks_cls, feed._summary_cls = "Q", "T", "G", "S"
    feed._spy_quote = (650.2, 650.4)  # two below, two above: under 5 a side, but all streamed
    asyncio.run(feed._follow_spy())
    assert asked == []
    feed._spy_quote = (646.2, 646.4)
    asyncio.run(feed._follow_spy())
    new = [".SPY260928C645", ".SPY260928C646", ".SPY260928C647", ".SPY260928C648",
           ".SPY260928P645", ".SPY260928P646", ".SPY260928P647", ".SPY260928P648"]  # fmt: skip
    assert asked == [(kind, new) for kind in "QTGS"]
    assert feed._symbols[".SPY260928P645"] == "SPY260928P00645000"


def test_writer_skips_unchanged_and_empty_quotes_and_round_trips(tmp_path):
    writer = QuoteWriter(tmp_path)
    assert writer.write_quote(Quote(CALL, at(10, 0), 0.98, 1.00))
    assert not writer.write_quote(Quote(CALL, at(10, 0, 1), 0.98, 1.00))  # unchanged
    assert not writer.write_quote(Quote(CALL, at(10, 0, 2), float("nan"), 1.00))
    assert writer.write_quote(Quote(CALL, at(10, 0, 3), 0.99, 1.01))
    writer.close()

    quotes = list(load_quotes_csv(tmp_path / "2026-09-28.csv"))
    assert quotes == [Quote(CALL, at(10, 0), 0.98, 1.00), Quote(CALL, at(10, 0, 3), 0.99, 1.01)]


def test_writer_appends_after_a_restart_without_a_second_header(tmp_path):
    for second, bid in ((0, 0.98), (1, 0.99)):
        writer = QuoteWriter(tmp_path)
        writer.write_quote(Quote(CALL, at(10, 0, second), bid, 1.00))
        writer.close()

    assert len(list(load_quotes_csv(tmp_path / "2026-09-28.csv"))) == 2


def test_bar_writer_round_trips(tmp_path):
    bar = Bar("SPY", at(10, 0), at(10, 0, 5), 650.0, 650.2, 649.9, 650.1, 12000.0)
    writer = BarWriter(tmp_path)
    writer.write_bar(bar)
    writer.close()

    assert list(load_bars_csv(tmp_path / "2026-09-28.csv")) == [bar]


def test_candle_collector_waits_for_candles_to_finish_and_sorts_them():
    collector = CandleCollector(seconds=5)

    def bar(second, close):
        return Bar("SPY", at(10, 0, second), at(10, 0, second + 5), 650, 651, 649, close, 100)

    collector.add(bar(5, 650.5))  # arrives out of order
    collector.add(bar(0, 650.1))
    collector.add(bar(0, 650.2))  # the same candle again, updated
    assert collector.completed(at(10, 0, 9)) == []  # still within the grace period
    assert [b.close for b in collector.completed(at(10, 0, 11))] == [650.2]
    assert [b.close for b in collector.completed(at(10, 0, 16))] == [650.5]
    collector.add(bar(0, 999))  # a late repeat of a candle already written is ignored
    assert collector.completed(at(10, 1)) == []


def test_load_env_reads_values_without_overriding(tmp_path, monkeypatch):
    monkeypatch.setenv("TT_SECRET", "already-set")
    monkeypatch.delenv("TT_REFRESH", raising=False)
    path = tmp_path / ".env"
    path.write_text("# comment\nTT_SECRET=from-file\nTT_REFRESH='abc123'\n")

    load_env(path)

    import os

    assert os.environ["TT_SECRET"] == "already-set"
    assert os.environ["TT_REFRESH"] == "abc123"


def test_bar_writer_skips_bars_already_saved_before_a_restart(tmp_path):
    def bar(second):
        return Bar("SPY", at(10, 0, second), at(10, 0, second + 5), 650, 651, 649, 650, 100)

    first = BarWriter(tmp_path)
    first.write_bar(bar(0))
    first.write_bar(bar(5))
    first.close()

    restarted = BarWriter(tmp_path)  # replays the morning, as the feed does on startup
    assert not restarted.write_bar(bar(0))
    assert not restarted.write_bar(bar(5))
    assert restarted.write_bar(bar(10))
    restarted.close()

    starts = [b.start for b in load_bars_csv(tmp_path / "2026-09-28.csv")]
    assert starts == [at(10, 0, 0), at(10, 0, 5), at(10, 0, 10)]


def test_quotes_stay_in_time_order_in_the_file_and_when_loaded(tmp_path):
    from spy0dte.recorder import QuoteWriter

    writer = QuoteWriter(tmp_path)
    writer.write_quote(Quote("SPY", at(10, 0, 5), 650.0, 650.02))
    writer.write_quote(Quote(CALL, at(9, 59, 50), 1.0, 1.02))  # sent late, stamped earlier
    writer.close()
    [spy, call] = load_quotes_csv(tmp_path / f"{TRADING_DAY}.csv")
    assert call.ts == spy.ts == at(10, 0, 5)

    path = tmp_path / "old.csv"  # files recorded before the writer kept order
    path.write_text(
        f"ts,symbol,bid,ask\n{at(10, 0, 5).isoformat()},SPY,650,650.02\n"
        f"{at(9, 59, 50).isoformat()},{CALL},1.0,1.02\n"
    )
    assert [q.ts for q in load_quotes_csv(path)] == [at(10, 0, 5), at(10, 0, 5)]


def test_the_longer_dated_options_for_swing_research(tmp_path):
    """The same contracts day after day: the next Friday at least 5 days out, and the next
    two monthly expirations at least 14 days out; 15 strikes each side, apart from the traded."""
    from datetime import UTC, date, datetime, timedelta
    from types import SimpleNamespace

    from spy0dte.recorder import LiveFeed, SwingStats
    from spy0dte.swing_picks import swing_expiries

    monday = date(2026, 10, 19)
    listed = [
        monday + timedelta(days=d) for d in range(120) if (monday + timedelta(days=d)).weekday() < 5
    ]
    picked = swing_expiries(listed, monday)
    assert picked == [date(2026, 10, 30), date(2026, 11, 20), date(2026, 12, 18)]
    assert swing_expiries(listed, monday + timedelta(days=1)) == picked  # they don't drift
    assert swing_expiries(listed, date(2026, 10, 26))[0] == date(2026, 11, 6)  # next week's
    # Under two weeks to go, a monthly gives way to the next (and is the week's Friday now)
    assert swing_expiries(listed, date(2026, 11, 9)) == [
        date(2026, 11, 20),
        date(2026, 12, 18),
        date(2027, 1, 15),
    ]
    # A third Friday that isn't listed (a holiday): the day before it stands in
    no_friday = [d for d in listed if d != date(2026, 11, 20)]
    assert date(2026, 11, 19) in swing_expiries(no_friday, monday)

    def option(expiry, right, strike):
        return SimpleNamespace(root_symbol="SPY", strike_price=strike,
                               option_type=SimpleNamespace(value=right),
                               streamer_symbol=f".SPY{expiry:%y%m%d}{right}{strike}")  # fmt: skip

    friday = date(2026, 10, 30)
    chain = {monday: [option(monday, "C", 700)],
             friday: [option(friday, r, k) for r in "CP" for k in range(670, 731)]}  # fmt: skip
    feed = LiveFeed(15)
    feed.spot = 700.4
    found = feed._swing_symbols(chain, monday)
    assert len(found) == 60  # 15 strikes each side, calls and puts
    assert found[".SPY261030C700"] == "SPY261030C00700000"
    assert min(found.values())[-8:] == "00686000" and ".SPY261019C700" not in found

    stats = SwingStats(tmp_path / "swing")
    stats.update("SPY261026C00700000", bid=5.1, ask=5.2, iv=0.14, open_interest=900)
    start = datetime(2026, 10, 19, 14, 0, tzinfo=UTC)
    for minute in range(11):
        stats.snapshot_if_due(start + timedelta(minutes=minute))
    stats.close()
    rows = (tmp_path / "swing" / "2026-10-19.csv").read_text().splitlines()
    assert rows[0].startswith("ts,symbol,bid,ask,iv,delta")
    assert len(rows) == 3  # at 5 and 10 minutes, after a first minute's wait
    assert rows[1].split(",")[1:5] == ["SPY261026C00700000", "5.1", "5.2", "0.14"]


def test_the_options_a_few_days_out_are_kept_once_a_minute(tmp_path):
    from datetime import UTC, date, datetime, timedelta
    from types import SimpleNamespace

    from spy0dte.recorder import LiveFeed, NearStats
    from spy0dte.swing_picks import near_expiries

    friday = date(2026, 11, 6)
    listed = [
        friday + timedelta(days=d) for d in range(12) if (friday + timedelta(d)).weekday() < 5
    ]
    assert near_expiries(listed, friday) == [date(2026, 11, d) for d in (9, 10, 11, 12, 13)]

    def option(expiry, right, strike):
        return SimpleNamespace(root_symbol="SPY", strike_price=strike,
                               option_type=SimpleNamespace(value=right),
                               streamer_symbol=f".SPY{expiry:%y%m%d}{right}{strike}")  # fmt: skip

    chain = {d: [option(d, r, k) for r in "CP" for k in range(670, 731)] for d in listed}
    feed = LiveFeed(15)
    feed.spot = 700.4
    found = feed._near_symbols(chain, friday)
    assert len(found) == 5 * 60  # five expiries, 15 strikes each side, calls and puts
    assert ".SPY261106C700" not in found and found[".SPY261109P700"] == "SPY261109P00700000"

    stats = NearStats(tmp_path / "near")
    stats.update("SPY261109P00700000", bid=3.1, ask=3.2)
    start = datetime(2026, 11, 6, 15, 0, tzinfo=UTC)
    for second in range(0, 181, 30):
        stats.snapshot_if_due(start + timedelta(seconds=second))
    stats.close()
    rows = (tmp_path / "near" / "2026-11-06.csv").read_text().splitlines()
    assert rows[0] == "ts,symbol,bid,ask" and len(rows) == 4  # at 1, 2 and 3 minutes
    assert rows[1].split(",")[1:] == ["SPY261109P00700000", "3.1", "3.2"]


def test_the_top_of_the_book_is_kept_once_a_second(tmp_path):
    import csv
    import math

    from spy0dte.recorder import TopOfBook

    book = TopOfBook(tmp_path / "book")
    book.update(at(9, 30, 0, 100), 600.00, 300, 600.01, 200)
    book.update(at(9, 30, 0, 900), 600.00, 500, 600.01, 100)  # the second's last counts
    book.update(at(9, 30, 0, 50), 600.00, 700, 600.01, 100)  # stamped earlier: still that second
    book.update(at(9, 30, 2, 10), 600.01, 900, 600.02, None)  # a size missing: kept blank
    book.update(at(9, 30, 3), None, 1, 600.02, 1)  # a side missing: no quote
    book.close()
    text = (tmp_path / "book" / f"{TRADING_DAY}.csv").read_text()
    rows = list(csv.DictReader(text.splitlines()))
    assert [(r["bid_size"], r["ask_size"], r["updates"]) for r in rows] == [
        ("700.0", "100.0", "3"), ("900.0", "nan", "1")]  # fmt: skip
    assert rows[0]["start"] == at(9, 30).isoformat() and rows[1]["bid"] == "600.01"
    assert math.isnan(float(rows[1]["ask_size"]))
