"""Stocks in play (in_play.py): which stocks count, the filters and relative volume from the days
before only, the opening range breakout's fills and stops, and the fetch's paging. Every stock
and day here is made up: nothing reaches Alpaca."""

from datetime import date

import numpy as np
import pytest

from spy0dte import in_play, the_one

DAYS = [date(2025, 2, 3), date(2025, 2, 4), date(2025, 2, 5), date(2025, 2, 6), date(2025, 2, 7),
        date(2025, 2, 10), date(2025, 2, 11), date(2025, 2, 12), date(2025, 2, 13),
        date(2025, 2, 14), date(2025, 2, 18), date(2025, 2, 19), date(2025, 2, 20),
        date(2025, 2, 21), date(2025, 2, 24), date(2025, 2, 25)]  # fmt: skip


def test_a_stock_is_listed_lettered_and_not_a_fund():
    assert in_play.stock({"symbol": "NVDA", "name": "NVIDIA Corp", "exchange": "NASDAQ"})
    assert in_play.stock({"symbol": "BRK.B", "name": "Berkshire Hathaway", "exchange": "NYSE"})
    assert not in_play.stock(
        {"symbol": "QQQ", "name": "Invesco QQQ Trust ETF", "exchange": "NASDAQ"}
    )
    assert not in_play.stock({"symbol": "ABCD", "name": "Pink Co", "exchange": "OTC"})
    assert not in_play.stock({"symbol": "382ESC010", "name": "Escrow", "exchange": "NYSE"})


def test_the_pages_follow_alpacas_token():
    asked = []

    def get(url, keys):
        asked.append(url)
        if "page_token" not in url:
            return {"bars": {"A": [{"t": "x"}]}, "next_page_token": "more"}
        return {"bars": {"B": [{"t": "y"}]}, "next_page_token": None}

    pages = list(in_play.bars_pages({"symbols": "A,B"}, ("k", "s"), get))
    assert pages == [{"A": [{"t": "x"}]}, {"B": [{"t": "y"}]}] and "page_token=more" in asked[1]


def _daily(volumes, ranges, closes=None):
    """Two stocks over DAYS: daily volumes and high-low ranges (each a list or a number)."""
    n = len(DAYS)

    def row(x):
        return np.array(x if isinstance(x, list) else [x] * n, dtype=np.float32)

    close = np.stack([row(closes or 50.0), row(50.0)])
    high = close + np.stack([row(ranges[0]), row(ranges[1])]) / 2
    low = close - np.stack([row(ranges[0]), row(ranges[1])]) / 2
    volume = np.stack([row(volumes[0]), row(volumes[1])])
    return in_play.Daily(["BIG", "THIN"], list(DAYS), close.copy(), high, low, close, volume)


def test_the_filters_use_only_the_14_days_before():
    daily = _daily(volumes=(2_000_000, 400_000), ranges=(2.0, 2.0))
    passes, average, atr = in_play.candidates(daily)
    # 14 days before, and the close before those (a true range starts from the day before's)
    assert not passes[0, 14] and passes[0, 15]
    assert not passes[1].any()  # too few shares a day
    assert average[0, 14] == pytest.approx(2_000_000) and atr[0, 15] == pytest.approx(2.0)
    calm = _daily(volumes=(2_000_000, 2_000_000), ranges=(0.4, 2.0))
    assert not in_play.candidates(calm)[0][0].any()  # an ATR under $0.50


def _opening(tmp_path, day, rows):
    path = tmp_path / in_play.OPENING / f"{day}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["symbol,open,high,low,close,volume,asked"]
    lines += [f"{s},{o},{h},{lo},{c},{v},1" for s, (o, h, lo, c, v) in rows.items()]
    path.write_text("\n".join(lines) + "\n")


def test_relative_volume_sets_todays_first_five_minutes_against_the_14_days_before(tmp_path):
    daily = _daily(volumes=(2_000_000, 2_000_000), ranges=(2.0, 2.0))
    for day in DAYS[:-1]:
        _opening(tmp_path, day, {"BIG": (50, 50.5, 49.8, 50.2, 10_000),
                                 "THIN": (50, 50.5, 49.8, 50.2, 10_000)})  # fmt: skip
    _opening(
        tmp_path,
        DAYS[-1],
        {
            "BIG": (51, 52, 50.9, 51.8, 50_000),  # 5 times its usual
            "THIN": (51, 52, 50.9, 51.8, 8_000),
        },
    )  # less than usual
    passes, _, atr = in_play.candidates(daily)
    found = in_play.picks(tmp_path, daily, passes, atr, DAYS[-1])
    assert [p.symbol for p in found] == ["BIG"] and found[0].relative == pytest.approx(5.0)
    assert (found[0].high, found[0].low, found[0].close) == (52, 50.9, 51.8)
    cheap = {"BIG": (4.5, 4.6, 4.4, 4.55, 50_000), "THIN": (51, 52, 50.9, 51.8, 8_000)}
    _opening(tmp_path, DAYS[-1], cheap)
    assert in_play.picks(tmp_path, daily, passes, atr, DAYS[-1]) == []  # opened under $5


def _minutes(path):
    """390 minutes from (minute, (open, high, low, close)) changes; flat in between."""
    out, bar = [], None
    marks = dict(path)
    for k in range(in_play.SESSION):
        bar = marks.get(k, (bar[3],) * 4 if bar else None)
        out.append(bar)
    return out


PICK = in_play.Pick("BIG", 5.0, atr=2.0, open=50.0, high=51.0, low=49.5, close=50.8)  # went up


def test_an_up_opening_buys_its_high_and_holds_to_the_close():
    minutes = _minutes([(0, (50, 51, 49.5, 50.8)), (6, (50.9, 51.2, 50.9, 51.1)),
                        (389, (52.0, 52.0, 52.0, 52.0))])  # fmt: skip
    found = in_play.trade(PICK, minutes, account=25_000)
    # each of 20 places is $1,250: 1% of it at a stop of 10% of $2 is 62 shares; 4 times it
    # in shares would be 98, so 62
    assert found["side"] == "long" and found["shares"] == 62 and found["how"] == "at the close"
    assert found["entry"] == pytest.approx(51.01) and found["exit"] == pytest.approx(51.99)
    fees = the_one.share_fee(51.99 * 62, 62)
    assert found["pnl"] == pytest.approx((51.99 - 51.01) * 62 - fees, abs=0.01)


def test_the_stop_is_a_tenth_of_the_atr_and_a_gap_past_it_fills_at_the_open():
    stopped = _minutes([(0, (50, 51, 49.5, 50.8)), (6, (50.9, 51.2, 50.9, 51.1)),
                        (30, (51.0, 51.0, 50.7, 50.9))])  # fmt: skip
    found = in_play.trade(PICK, stopped, account=25_000)
    assert found["how"] == "stopped" and found["exit"] == pytest.approx(51.01 - 0.2 - 0.01)
    gapped = _minutes([(0, (50, 51, 49.5, 50.8)), (6, (50.9, 51.2, 50.9, 51.1)),
                       (30, (50.5, 50.6, 50.4, 50.5))])  # fmt: skip
    assert in_play.trade(PICK, gapped, account=25_000)["exit"] == pytest.approx(50.49)


def test_a_stop_reached_in_the_entrys_own_minute_counts_as_hit():
    same = _minutes([(0, (50, 51, 49.5, 50.8)), (6, (50.7, 51.2, 50.6, 51.1))])
    found = in_play.trade(PICK, same, account=25_000)
    assert found["how"] == "stopped" and found["exit"] == pytest.approx(51.01 - 0.2 - 0.01)


def test_a_down_opening_sells_its_low_an_even_one_and_an_unreached_order_dont_trade():
    down = in_play.Pick("BIG", 5.0, atr=2.0, open=50.0, high=50.3, low=49.0, close=49.2)
    minutes = _minutes([(0, (50, 50.3, 49.0, 49.2)), (8, (49.1, 49.1, 48.8, 48.9)),
                        (389, (48.0, 48.0, 48.0, 48.0))])  # fmt: skip
    found = in_play.trade(down, minutes, account=25_000)
    assert found["side"] == "short" and found["entry"] == pytest.approx(48.99)
    assert found["exit"] == pytest.approx(48.01)
    fees = the_one.share_fee(48.99 * found["shares"], found["shares"])  # the short sale
    assert found["pnl"] == pytest.approx((48.99 - 48.01) * found["shares"] - fees, abs=0.01)
    even = in_play.Pick("BIG", 5.0, atr=2.0, open=50.0, high=50.3, low=49.7, close=50.0)
    assert in_play.trade(even, minutes, account=25_000) is None
    never = _minutes([(0, (50, 51, 49.5, 50.8)), (6, (50.8, 50.9, 50.6, 50.7))])
    assert in_play.trade(PICK, never, account=25_000) is None


def test_a_day_adds_up_its_stocks_and_can_leave_out_the_shorts():
    down = in_play.Pick("DOWN", 3.0, atr=2.0, open=50.0, high=50.3, low=49.0, close=49.2)
    up_minutes = _minutes([(0, (50, 51, 49.5, 50.8)), (6, (50.9, 51.2, 50.9, 51.1)),
                           (389, (52.0, 52.0, 52.0, 52.0))])  # fmt: skip
    down_minutes = _minutes([(0, (50, 50.3, 49.0, 49.2)), (8, (49.1, 49.1, 48.8, 48.9))])
    minutes = {"BIG": up_minutes, "DOWN": down_minutes}
    both = in_play.day_result(DAYS[-1], [PICK, down], minutes, account=25_000)
    assert both["trades"] == 2 and set(both["stocks"]) == {"BIG", "DOWN"}
    longs = in_play.day_result(DAYS[-1], [PICK, down], minutes, account=25_000, longs_only=True)
    assert longs["trades"] == 1 and list(longs["stocks"]) == ["BIG"]
    nothing = in_play.day_result(DAYS[-1], [], minutes, account=25_000)
    assert nothing == {"pnl": 0.0, "skipped": "no stock reached its order"}


def test_the_entry_minutes_stop_and_the_stops_width_can_be_changed_for_exploring():
    same = _minutes([(0, (50, 51, 49.5, 50.8)), (6, (50.7, 51.2, 50.6, 51.1)),
                     (389, (52.0, 52.0, 52.0, 52.0))])  # fmt: skip
    assert in_play.trade(PICK, same, account=25_000)["how"] == "stopped"
    lenient = in_play.trade(PICK, same, account=25_000, strict=False)
    assert lenient["how"] == "at the close"
    wide = in_play.trade(PICK, same, account=25_000, stop_atr=0.5)  # a $1 stop: not reached
    assert wide["how"] == "at the close" and wide["shares"] == 12  # 1% of $1,250 over $1
