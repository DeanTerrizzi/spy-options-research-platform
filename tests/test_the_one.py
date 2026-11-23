"""The One (the_one.py): the afternoon call spread's trade, its fees, the intraday momentum
rule in shares, the judging rule, and the one look at the checking years. Every day here is
made up: no ThetaData, no data folder."""

from datetime import UTC, date, time

import numpy as np
import pytest
from conftest import at

from spy0dte import history, the_one, thetadata
from spy0dte.models import ET, Bar

DAY = date(2025, 3, 12)  # a Wednesday, not a month's last trading day
OPEN_FEES = the_one.fee(True, True) + the_one.fee(True, False)


def _day(spy_entry=500.0, spy_check=499.0, settle=499.5, short_quote=(0.30, 0.31),
         long_quote=(0.02, 0.03), late_short=(0.10, 0.12), late_long=(0.0, 0.01),
         day=DAY):  # fmt: skip
    entry, late = time(14, 45), time(15, 58)
    quotes = {
        ("C", 500.0): {entry: (2.00, 2.02)},
        ("P", 500.0): {entry: (1.98, 2.00)},  # the expected move: 2.01 + 1.99 = $4
        ("C", 502.0): {entry: short_quote, late: late_short},  # 500 + 0.5 x 4: sold
        ("C", 507.0): {entry: long_quote, late: late_long},  # $5 above: bought
        ("C", 501.0): {entry: (0.80, 0.81)},
    }
    return the_one.Day(day, {entry: spy_entry, late: spy_check, time(16): settle}, settle, quotes)


def test_fees_are_tastytrades_as_charged():
    assert the_one.fee(True, True) == pytest.approx(1.0 + 0.1203 + 0.00329)  # sold to open
    assert the_one.fee(True, False) == pytest.approx(1.1203)  # bought to open
    assert the_one.fee(False, False) == pytest.approx(0.1203)  # bought back: no commission
    assert the_one.fee(True, False, contracts=20) == pytest.approx(10.0 + 20 * 0.1203)


def test_it_sells_half_an_expected_move_above_spy_and_lets_it_expire_out_of_the_money():
    found = the_one.trade(_day(), the_one.AFTERNOON_CALLS)
    assert (found["short"], found["long"], found["credit"]) == (502.0, 507.0, 0.27)
    assert found["how"] == "expired"
    assert found["pnl"] == pytest.approx(27 - OPEN_FEES, abs=0.01)


def test_it_buys_back_near_the_sold_strike_and_sells_the_bought_call_if_anyone_bids():
    near = the_one.trade(_day(spy_check=501.6, settle=501.9), the_one.AFTERNOON_CALLS)
    assert near["how"] == "bought back"
    # paid the ask of $0.12; nobody bid for the bought call, which expires worthless
    assert near["pnl"] == pytest.approx(15 - OPEN_FEES - the_one.fee(False, False), abs=0.01)
    past = the_one.trade(_day(spy_check=509.0, settle=510.0, late_short=(7.00, 7.05),
                              late_long=(2.00, 2.05)), the_one.AFTERNOON_CALLS)  # fmt: skip
    closing = the_one.fee(False, False) + the_one.fee(False, True)
    assert past["pnl"] == pytest.approx((0.27 - 7.05 + 2.00) * 100 - OPEN_FEES - closing, abs=0.01)


def test_left_to_expire_it_pays_what_spy_closes_at():
    # SPY was $0.60 under the sold strike at 3:58 and jumped past it by the close
    found = the_one.trade(_day(spy_check=501.4, settle=503.0), the_one.AFTERNOON_CALLS)
    assert found["how"] == "expired"
    assert found["pnl"] == pytest.approx((0.27 - 1.00) * 100 - OPEN_FEES, abs=0.01)


def test_it_skips_a_small_credit_the_months_last_day_and_half_days():
    small = the_one.trade(_day(short_quote=(0.10, 0.11)), the_one.AFTERNOON_CALLS)
    assert small["pnl"] == 0.0 and "under $15" in small["skipped"]
    assert the_one.month_end(date(2025, 1, 31)) and not the_one.month_end(date(2025, 1, 30))
    assert the_one.month_end(date(2025, 2, 28))  # a Friday; March 3 is the next trading day
    last = the_one.trade(_day(day=date(2025, 1, 31)), the_one.AFTERNOON_CALLS)
    assert last["skipped"] == "the month's last trading day"
    half = the_one.trade(_day(day=date(2025, 12, 24)), the_one.AFTERNOON_CALLS)
    assert half["skipped"] == "a half day"


def _results(values):
    days = [date(2025, 1, 2).toordinal() + i for i in range(len(values))]
    return [
        {"day": str(date.fromordinal(d)), "pnl": v, "credit": 0.2}
        for d, v in zip(days, values, strict=True)
    ]


def test_an_idea_passes_only_with_a_cautious_end_above_zero_both_halves_up_and_enough_trades():
    steady = _results([12.0, 8.0, -20.0, 15.0, 9.0] * 40)  # 200 trades, $4.80 a day
    found = the_one.judged(steady, tried=1)
    assert found["passed"] and found["trades"] == 200 and found["low"] > 0
    assert the_one.judged(steady, tried=1)["max_drawdown"] == -20.0
    late = _results([12.0, 8.0, -20.0, 15.0, 9.0] * 30 + [-5.0] * 50)  # the second half lost
    assert not the_one.judged(late, tried=1)["passed"]
    few = _results([10.0, 9.0, 11.0] * 20)  # sure, but only 60 trades
    assert not the_one.judged(few, tried=1)["passed"]


def test_the_checking_years_are_looked_at_once(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(the_one, "days_for", lambda *a, **k: [DAY])
    monkeypatch.setattr(the_one, "run", lambda *a, **k: calls.append(1) or _results([5.0, 6.0]))
    first = the_one.check(tmp_path, log=lambda s: None)
    said = []
    again = the_one.check(tmp_path, log=said.append)
    assert len(calls) == len(the_one.IDEAS) and again == first
    assert "never redone" in said[0]


def test_the_years_kept_apart_wait_for_a_passed_check(tmp_path):
    said = []
    assert the_one.holdout(tmp_path, log=said.append) == {}
    assert "nothing goes to the years kept apart" in said[0]


def test_a_day_is_read_from_thetadatas_minutes(tmp_path, monkeypatch):
    stamps = [int(DAY_AT(14, 45)), int(DAY_AT(15, 58))]
    symbols = ["SPY250312C00500000", "SPY250312P00500000", "SPY250312C00502000"]
    table = np.full((3, 2, 4), -1, dtype=np.int32)
    table[0, 0], table[1, 0], table[2, 0] = (200, 202, 1, 1), (198, 200, 1, 1), (30, 31, 1, 1)
    table[2, 1] = (0, 1, 1, 1)  # no bid at 3:58: kept as $0, not left out
    folder = tmp_path / thetadata.FOLDER
    folder.mkdir(parents=True)
    np.savez_compressed(folder / f"{DAY}.npz", symbols=np.array(symbols),
                        minutes=np.array(stamps, dtype=np.int64), quotes=table)  # fmt: skip
    from datetime import datetime, timedelta

    start = datetime.combine(DAY, time(15, 59), tzinfo=ET)
    bars = [Bar("SPY", start, start + timedelta(minutes=1), 500, 500, 500, 499.8, 100)]
    monkeypatch.setattr(history, "spy_minutes", lambda d, day: ("own", bars))
    d = the_one.load_day(tmp_path, DAY)
    assert d.settle == 499.8 and d.spy == {time(16): 499.8}
    assert d.quotes[("C", 502.0)] == {time(14, 45): (0.30, 0.31), time(15, 58): (0.0, 0.01)}


def DAY_AT(hour, minute):
    from datetime import datetime

    return datetime.combine(DAY, time(hour, minute), tzinfo=ET).timestamp()


def test_spy_falls_back_to_a_source_that_reaches_the_close(tmp_path, monkeypatch):
    from datetime import datetime, timedelta

    def bars(last):  # a session's candles ending at `last`
        start = datetime.combine(DAY, time(9, 30), tzinfo=ET)
        out, t = [], start
        while (t + timedelta(minutes=1)).astimezone(ET).time() <= last:
            out.append(Bar("SPY", t, t + timedelta(minutes=1), 500, 500, 500, 500.0, 1))
            t += timedelta(minutes=1)
        return out

    monkeypatch.setattr(history, "spy_minutes", lambda d, day: ("alpaca", bars(time(15, 56))))
    monkeypatch.setattr(history, "load_minutes", lambda d, s, day, *a: bars(time(16, 0)))
    monkeypatch.setattr(history, "own_minutes", lambda d, day: [])
    spy = the_one._spy(tmp_path, DAY)
    assert time(16, 0) in spy and len(spy) == 390


# --- the intraday momentum rule, in shares ---

QUIET = [[0.001] * 390 for _ in range(14)]  # 14 full days, each 0.1% from its open all day
CALM = [100.0, 100.01] * 7 + [100.01]  # closes that barely move: the size is capped at 4x


def _session(prices, opened=None):
    """A day's minutes at `prices` (one a minute, 390 of them), 1,000 shares each."""
    rows = [[p, p, p, p, 1000.0] for p in prices]
    if opened is not None:
        rows[0][0] = opened
    return rows


def _path(*legs):
    """390 prices from (minutes, price) legs."""
    out = []
    for minutes, price in legs:
        out += [price] * minutes
    assert len(out) == 390
    return out


def test_a_share_sale_pays_the_secs_fee_and_finras_capped_at_its_most():
    assert the_one.share_fee(100_000, 1000) == pytest.approx(2.78 + 0.166)
    assert the_one.share_fee(1_000_000, 100_000) == pytest.approx(27.80 + 8.30)


def test_a_breakout_above_the_noise_area_is_held_long_to_the_close():
    prices = _path((20, 100.0), (369, 100.5), (1, 101.0))
    found = the_one.momentum_day(the_one.INTRADAY_MOMENTUM, DAY, _session(prices), QUIET, CALM)
    # the top: the higher of the open (100) and yesterday's close (100.01), plus 0.1%: 100.11.
    # Long at 10:00, filled at the next minute's 100.50 a cent worse; out at the close, 101.00
    # a cent worse; 25,000 x 4 / 100 = 1,000 shares.
    assert found["sides"] == ["long"] and found["shares"] == 1000
    fees = the_one.share_fee(100.99 * 1000, 1000)
    assert found["pnl"] == pytest.approx((100.99 - 100.51) * 1000 - fees, abs=0.01)


def test_vwap_stops_a_long_out_and_a_fall_through_the_bottom_goes_short():
    prices = _path((20, 100.0), (180, 100.5), (100, 100.2), (90, 99.5))
    found = the_one.momentum_day(the_one.INTRADAY_MOMENTUM, DAY, _session(prices), QUIET, CALM)
    # 1 PM: 100.20 is still above the top but under VWAP (100.44): out. 3 PM: 99.50 is under
    # the bottom (99.90) and VWAP: short, held to the close.
    assert found["sides"] == ["long", "short"]
    long = (100.19 - 100.51) * 1000
    short = (99.49 - 99.51) * 1000
    fees = the_one.share_fee(100.19 * 1000, 1000) + the_one.share_fee(99.49 * 1000, 1000)
    assert found["pnl"] == pytest.approx(long + short - fees, abs=0.01)


def test_a_day_inside_the_noise_area_or_a_half_day_isnt_traded():
    inside = _session(_path((390, 100.05)))
    found = the_one.momentum_day(the_one.INTRADAY_MOMENTUM, DAY, inside, QUIET, CALM)
    assert found == {"pnl": 0.0, "skipped": "SPY stayed in its noise area"}
    half = the_one.momentum_day(the_one.INTRADAY_MOMENTUM, date(2025, 12, 24), inside, QUIET, CALM)
    assert half["skipped"] == "a half day"


def test_the_size_follows_spys_volatility_under_the_cap():
    import statistics

    swings = [100.0, 102.0] * 7 + [100.0]
    prices = _path((20, 100.0), (370, 103.0))
    found = the_one.momentum_day(the_one.INTRADAY_MOMENTUM, DAY, _session(prices), QUIET, swings)
    volatility = statistics.stdev(b / a - 1 for a, b in zip(swings, swings[1:], strict=False))
    assert volatility > 0.005  # so the size is under the 4x cap
    assert found["shares"] == int(25_000 * 0.02 / volatility // 100.0)


def _write_day(data_dir, day, prices, opened):
    from datetime import datetime, timedelta

    start = datetime.combine(day, time(9, 30), tzinfo=ET)
    bars = []
    for i, p in enumerate(prices):
        t = start + timedelta(minutes=i)
        o = opened if i == 0 else p
        bars.append(Bar("SPY", t, t + timedelta(minutes=1), o, max(o, p), min(o, p), p, 1000))
    history.save_minutes(data_dir, "SPY", bars, history.ALPACA)


def test_each_day_is_judged_from_the_days_before_it_only(tmp_path):
    days = [date(2025, 3, d) for d in (3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 17, 18, 19, 20, 21, 24)]
    for k, day in enumerate(days[:-1]):  # 15 quiet days, 0.1% from the open
        _write_day(tmp_path, day, [100.1] * 389 + [100.1 + 0.1 * (k % 2)], opened=100.0)
    _write_day(tmp_path, days[-1], _path((10, 100.2), (379, 101.0), (1, 101.5)), opened=100.2)
    idea = the_one.INTRADAY_MOMENTUM
    assert the_one.days_for(idea, tmp_path, (days[0], days[-1])) == days  # no option prices needed
    found = the_one.run(tmp_path, days, idea)
    # only the 16th day has 14 full days and 15 closes before it
    assert [r["day"] for r in found] == [str(days[-1])]
    assert found[0]["sides"] == ["long"] and found[0]["shares"] == int(100_000 // 100.2)
    assert found[0]["pnl"] > 0


def test_other_markets_are_fetched_split_adjusted_beside_spys(tmp_path):
    asked = []
    day = date(2025, 3, 3)

    def get(url, keys):  # Alpaca's answer: one page with two of GLD's minutes
        asked.append(url)
        rows = [{"t": f"2025-03-03T14:{m}:00Z", "o": 260.0, "h": 260.2, "l": 259.9, "c": 260.1,
                 "v": 1000} for m in (30, 31)]  # fmt: skip
        return {"bars": {"GLD": rows}, "next_page_token": None}

    saved = the_one.fetch_markets(tmp_path, ("GLD",), day, day, keys=("id", "secret"), get=get,
                                  log=lambda s: None)  # fmt: skip
    assert saved == {"GLD": 1} and "adjustment=split" in asked[0] and "symbols=GLD" in asked[0]
    bars = history.load_minutes(tmp_path, "GLD", day, history.ALPACA)
    assert [b.close for b in bars] == [260.1, 260.1]
    assert the_one.fetch_markets(tmp_path, ("GLD",), day, day, keys=("id", "secret"), get=get,
                                 log=lambda s: None) == {"GLD": 1}  # fmt: skip
    assert len(asked) == 1  # saved already: not asked again


def test_a_basket_gives_each_market_its_share_of_the_account(tmp_path):
    from datetime import datetime, timedelta

    days = [date(2025, 3, d) for d in (3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 17, 18, 19, 20, 21, 24)]

    def write(symbol, day, prices, opened):
        start = datetime.combine(day, time(9, 30), tzinfo=ET)
        bars = [Bar(symbol, start + timedelta(minutes=i), start + timedelta(minutes=i + 1),
                    opened if i == 0 else p, max(p, opened), min(p, opened), p, 1000)
                for i, p in enumerate(prices)]  # fmt: skip
        history.save_minutes(tmp_path, symbol, bars, history.ALPACA)

    for symbol in ("GLD", "TLT"):
        for k, day in enumerate(days[:-1]):
            write(symbol, day, [100.1] * 389 + [100.1 + 0.1 * (k % 2)], opened=100.0)
    write("GLD", days[-1], _path((10, 100.2), (379, 101.0), (1, 101.5)), opened=100.2)  # breaks out
    write("TLT", days[-1], _path((390, 100.25)), opened=100.2)  # stays inside
    idea = the_one.Momentum("both", date(2026, 11, 6), symbols=("GLD", "TLT"))
    found = the_one.run(tmp_path, days, idea)
    assert [r["day"] for r in found] == [str(days[-1])]
    assert list(found[0]["markets"]) == ["GLD"] and found[0]["trades"] == 1
    alone = the_one.run(
        tmp_path, days, the_one.Momentum("gold", date(2026, 11, 6), symbols=("GLD",))
    )
    # the same trade on half the account: half the shares (rounded down), about half the result
    assert found[0]["pnl"] == pytest.approx(alone[0]["pnl"] / 2, rel=0.01)
    assert alone[0]["shares"] == int(100_000 // 100.2)


def test_the_indicator_idea_is_one_of_the_searched_versions_and_needs_option_prices(tmp_path):
    from spy0dte import indicator_search

    idea = the_one.EMA_MORNING
    assert (idea.target, idea.stop, idea.hold) in indicator_search.EXITS
    assert (idea.rule, dict(idea.settings)) in indicator_search.signal_rules()
    assert indicator_search.Setup(idea.hours, idea.most, idea.with_vwap, idea.strike) in (
        indicator_search.SETUPS)  # fmt: skip
    _write_day(tmp_path, DAY, [500.0] * 390, opened=500.0)
    assert the_one.days_for(idea, tmp_path, (DAY, DAY)) == []  # no option prices that day
    (tmp_path / thetadata.FOLDER).mkdir(parents=True)
    (tmp_path / thetadata.FOLDER / f"{DAY}.npz").write_bytes(b"")
    assert the_one.days_for(idea, tmp_path, (DAY, DAY)) == [DAY]
    (tmp_path / thetadata.FOLDER / f"{DAY}.npz").unlink()
    (tmp_path / "quotes").mkdir()
    (tmp_path / "quotes" / f"{DAY}.csv").write_text("ts,symbol,bid,ask\n")
    assert the_one.days_for(idea, tmp_path, (DAY, DAY)) == [DAY]  # or the bot's own recording
    record = the_one._record(idea, [], the_one.TRIED)
    assert record["idea"]["settings"] == [["tf", 5], ["fast", 20], ["slow", 50]]


def test_a_recorded_quote_stands_until_it_changes_while_the_feed_is_alive(tmp_path):
    def ts(hour, minute, second=0):
        return at(hour, minute, second, day=DAY).astimezone(UTC).isoformat()

    rows = ["ts,symbol,bid,ask"]
    for k in range(0, 22 * 60, 30):  # SPY every half minute from 9:29:50, silent 9:40-9:45
        hour, rest = divmod(9 * 3600 + 29 * 60 + 50 + k, 3600)
        if not (9 * 3600 + 40 * 60 <= hour * 3600 + rest < 9 * 3600 + 45 * 60):
            rows.append(f"{ts(hour, rest // 60, rest % 60)},SPY,500.0,500.01")
    rows.append(f"{ts(9, 30, 10)},SPY250312C00500000,1.0,1.1")  # once, then unchanged
    rows.append(f"{ts(9, 33, 30)},SPY250314C00500000,2.0,2.1")  # not a same-day option
    (tmp_path / "quotes").mkdir()
    (tmp_path / "quotes" / f"{DAY}.csv").write_text("\n".join(rows) + "\n")
    symbols, minutes, table = the_one.recorded_minutes(tmp_path, DAY)
    assert symbols == ["SPY250312C00500000"] and len(minutes) == 391
    quoted = {m: tuple(table[0, m, :2]) for m in (0, 1, 5, 12, 16)}
    assert quoted == {0: (-1, -1), 1: (100, 110), 5: (100, 110), 12: (-1, -1), 16: (100, 110)}
    assert the_one.option_minutes(tmp_path, DAY)[0] == symbols  # without ThetaData's
