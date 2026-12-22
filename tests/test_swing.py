"""Swing trades held for days, asked of SPY's minute history (swing.py)."""

from datetime import date, timedelta

import pytest

from spy0dte import swing
from spy0dte.swing import Day, Trade


def series(prices, start=date(2025, 1, 2), closes=None):
    """Trading days (weekdays) with these 3:55 PM prices (the closes the same, unless given)."""
    out, day = [], start
    for i, p in enumerate(prices):
        while day.weekday() >= 5:
            day += timedelta(days=1)
        out.append(Day(day, p, closes[i] if closes else p))
        day += timedelta(days=1)
    return out


def test_wilders_rsi():
    assert swing.rsi([1, 2, 3, 4]) == 100  # only gains
    assert swing.rsi([4, 3, 2, 1]) == 0
    assert swing.rsi([1, 2]) is None  # too short
    assert 0 < swing.rsi([10, 11, 10.5, 10.2]) < 50


def test_a_dip_in_an_uptrend_is_bought_and_sold_on_the_rebound():
    prices = [100 + 0.1 * i for i in range(220)] + [119.0, 118.0, 120.5, 121.0]
    found = swing.trades(series(prices), "rsi2-dip")
    [t] = found
    assert t.way == 1 and t.entry == 119.0 and t.exit == 120.5 and t.held == 2
    assert t.move == pytest.approx(120.5 / 119.0 - 1)


def test_a_decision_uses_only_what_was_known_at_3_55():
    """Today's close comes after the decision: changing it changes nothing that day."""
    prices = [100 + 0.1 * i for i in range(220)] + [119.0, 118.0, 120.5, 121.0]
    closes = list(prices)
    closes[221] = 50.0  # the dip day's close, at 4 PM: unknown at 3:55
    a = swing.trades(series(prices), "rsi2-dip")[0]
    b = swing.trades(series(prices, closes=closes), "rsi2-dip")[0]
    assert a.entered == b.entered and a.entry == b.entry


def test_a_breakout_is_followed_both_ways():
    prices = [100.0] * 21 + [101.0, 102.0, 103.0] + [99.0] + [100.0] * 15 + [98.0, 97.0, 101.0]
    found = swing.trades(series(prices), "breakout-20")
    assert found[0].way == 1 and found[0].entry == 101.0 and found[0].exit == 99.0
    short = found[1]  # the fall to 98 breaks the other way; out when 101 tops the 10 before
    assert short.way == -1 and short.entry == 98.0 and short.exit == 101.0
    assert len(swing.trades(series(prices[:-1]), "breakout-20")) == 1  # (still open: not yet)


def test_the_turn_of_the_month():
    start = date(2025, 1, 2)
    s = series([100 + i for i in range(45)], start=start)
    [t, *_] = swing.trades(s, "turn-of-month")
    assert t.entered == date(2025, 1, 30)  # the second-to-last trading day of January
    assert t.left == date(2025, 2, 5)  # the third trading day of February


def test_a_fear_spike_is_bought_and_vix_is_only_yesterdays():
    prices = [100.0] * 15 + [97.0, 99.0, 101.0]
    s = series(prices)
    vix = {d.day: 15.0 for d in s}
    spike = s[15].day
    vix[s[14].day] = 20.0  # yesterday's close stretched: known this morning
    [t] = swing.trades(s, "fear-spike", vix)
    assert t.entered == spike and t.way == 1
    vix[s[14].day], vix[spike] = 15.0, 25.0  # a stretch only at today's 4:15 close...
    [t] = swing.trades(s, "fear-spike", vix)
    assert t.entered == s[16].day  # ...is known, and bought, the next day


def test_double_7s_buys_a_7_day_low_in_an_uptrend_and_sells_a_7_day_high():
    prices = [100 + 0.1 * i for i in range(210)] + [119.0, 119.5, 120.0, 121.5, 121.0]
    [t] = swing.trades(series(prices), "double-7s")
    assert t.way == 1 and t.entry == 119.0 and t.exit == 121.5 and t.held == 3
    falling = [200 - 0.1 * i for i in range(210)] + [170.0, 172.0, 175.0]
    assert swing.trades(series(falling), "double-7s") == []  # under its 200-day average: never


def trading_days(start, end):
    """The market's trading days from `start` through `end` (holidays left out)."""
    from spy0dte import holidays

    out, day = [], start
    while day <= end:
        if holidays.is_trading_day(day):
            out.append(day)
        day += timedelta(days=1)
    return out


def test_the_last_trading_day_before_a_holiday_is_held():
    listed = trading_days(date(2025, 11, 3), date(2025, 12, 5))
    s = [Day(d, 600.0 + i, 600.0 + i) for i, d in enumerate(listed)]
    [t] = swing.trades(s, "pre-holiday")  # Thanksgiving, Thursday 2025-11-27
    assert t.entered == date(2025, 11, 25) and t.left == date(2025, 11, 26) and t.held == 1
    assert swing.pre_holiday(date(2025, 11, 26)) and not swing.pre_holiday(date(2025, 11, 25))
    assert swing.pre_holiday(date(2025, 4, 17))  # Good Friday after it
    assert not swing.pre_holiday(date(2025, 10, 10))  # Columbus Day: the market is open


def test_the_options_expiration_week_is_held():
    assert swing.expiration(2025, 11) == date(2025, 11, 21)  # the third Friday
    assert swing.expiration(2025, 4) == date(2025, 4, 17)  # Good Friday: the Thursday before
    listed = trading_days(date(2025, 11, 3), date(2025, 11, 28))
    s = [Day(d, 600.0 + i, 600.0 + i) for i, d in enumerate(listed)]
    [t] = swing.trades(s, "opex-week")
    assert t.entered == date(2025, 11, 14) and t.left == date(2025, 11, 21)
    april = trading_days(date(2025, 4, 1), date(2025, 4, 30))
    [t] = swing.trades([Day(d, 500.0, 500.0) for d in april], "opex-week")
    assert t.entered == date(2025, 4, 11) and t.left == date(2025, 4, 17)


def test_chance_is_every_hold_of_the_same_length():
    s = series([100.0, 110.0, 99.0, 108.9])
    assert swing.chance(s, 1, 1) == pytest.approx((0.1 - 0.1 + 0.1) / 3)
    assert swing.chance(s, 1, -1) == pytest.approx(-(0.1 - 0.1 + 0.1) / 3)


def test_the_trade_as_a_month_out_option():
    day = date(2025, 3, 3)
    vix = {day - timedelta(days=1): 20.0, day + timedelta(days=4): 20.0}
    up = Trade("x", 1, day, day + timedelta(days=5), 3, 600.0, 612.0)
    down = Trade("x", -1, day, day + timedelta(days=5), 3, 600.0, 612.0)
    call, put = swing.as_option(up, vix, 0.05), swing.as_option(down, vix, 0.05)
    assert call > 400 and put < -300  # a 2% move in a month-out option, either way
    flat = Trade("x", 1, day, day + timedelta(days=5), 3, 600.0, 600.0)
    assert swing.as_option(flat, vix, 0.05) < -5 - 1.24  # time decay and costs, nothing else
    assert swing.as_option(up, {}, 0.05) is None  # no VIX: no price
    # Priced at a lower volatility than VIX's, a flat week costs less time decay
    assert swing.as_option(flat, vix, 0.05, 0.8) > swing.as_option(flat, vix, 0.05)
    assert swing.as_option(up, vix, 0.05, 1.0) == swing.as_option(up, vix, 0.05)


def test_vix_from_cboe_is_saved_whole_or_refused(tmp_path):
    good = (
        "DATE,OPEN,HIGH,LOW,CLOSE\n01/02/1990,17.24,17.24,17.24,17.24\n"
        "01/03/1990,18.19,18.19,18.19,18.19\n"
    )
    assert swing.fetch_vix(tmp_path, get=lambda url: good, log=lambda _: None) == 2
    assert swing.load_vix(tmp_path)[date(1990, 1, 3)] == 18.19
    with pytest.raises(ValueError):
        swing.fetch_vix(tmp_path, get=lambda url: "something else\n", log=lambda _: None)
    with pytest.raises(ValueError):  # fewer days than saved
        swing.fetch_vix(
            tmp_path,
            get=lambda url: good.splitlines()[0] + "\n" + good.splitlines()[1],
            log=lambda _: None,
        )
    assert len(swing.load_vix(tmp_path)) == 2


def test_the_spread_is_measured_on_the_recorded_month_out_options(tmp_path):
    folder = tmp_path / "swing"
    folder.mkdir()
    rows = ["ts,symbol,bid,ask,iv,delta,gamma,theta,vega,theo,volume,open_interest",
            "2026-10-19T19:55:00+00:00,SPY261120C00760000,15.00,15.06,0.15,0.52,,,,,,",
            "2026-10-19T19:55:00+00:00,SPY261120C00790000,3.00,3.10,0.15,0.20,,,,,,",
            "2026-10-19T19:55:00+00:00,SPY261026C00760000,4.00,4.03,0.15,0.50,,,,,,"]  # fmt: skip
    (folder / "2026-10-19.csv").write_text("\n".join(rows) + "\n")
    assert swing.measured_spread(tmp_path) == pytest.approx(0.06)  # the month-out, near the money
    assert swing.measured_spread(tmp_path / "none") is None


def test_the_rules_are_judged_against_chance_and_kept(tmp_path, monkeypatch):
    prices = [100 + 0.1 * i + (0.5 if i % 7 == 0 else 0) for i in range(400)]
    s = series(prices)
    monkeypatch.setattr(swing, "days", lambda data_dir: s)
    found = swing.update(tmp_path, log=lambda _: None)
    assert found["days"] == 400 and found["tried"] == len(swing.RULES)
    assert [r["rule"] for r in found["rules"]] == list(swing.RULES)
    for r in found["rules"]:
        assert not r["informed"] or r["trades"] >= swing.MIN_TRADES
    assert swing.load(tmp_path) == found
    assert "Swing rules over 400 days" in swing.headline(found)


# --- the older years, from Alpaca's five-minute candles ---


def _session(day, price, minutes):
    """A whole session's candles, each `minutes` long; each closes a cent a minute higher."""
    from datetime import datetime

    from spy0dte.models import ET

    opened = datetime(day.year, day.month, day.day, 9, 30, tzinfo=ET)
    rows = []
    for k in range(390 // minutes):
        start = opened + timedelta(minutes=minutes * k)
        p = round(price + (minutes * k + minutes - 1) * 0.01, 2)
        rows.append((start, start + timedelta(minutes=minutes), p))
    return rows


def _minute_history(tmp_path, days):
    from datetime import UTC

    for day, price in days:
        rows = ["start,end,open,high,low,close,volume"]
        for start, end, p in _session(day, price, 1):
            s, e = start.astimezone(UTC).isoformat(), end.astimezone(UTC).isoformat()
            rows.append(f"{s},{e},{p},{p},{p},{p},100")
        path = tmp_path / "history" / "alpaca" / "SPY" / f"{day}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(rows) + "\n")


def _alpaca(days, shift=0.0):
    """A stand-in for Alpaca: one page of five-minute candles for `days` ([day, price])."""
    from datetime import UTC

    bars = []
    for day, price in days:
        for start, _, p in _session(day, price, 5):
            t = start.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            bars.append({"t": t, "o": p, "h": p, "l": p, "c": round(p + shift, 2), "v": 1})
    return lambda url, keys: {"bars": {"SPY": bars}, "next_page_token": None}


def test_a_day_from_five_minute_candles_is_the_same_as_from_minutes():
    from spy0dte.models import Bar

    day = date(2016, 3, 1)
    five = [Bar("SPY", s, e, p, p, p, p, 1) for s, e, p in _session(day, 200.0, 5)]
    one = [Bar("SPY", s, e, p, p, p, p, 1) for s, e, p in _session(day, 200.0, 1)]
    assert swing.day_of(day, five, 5) == swing.day_of(day, one) == Day(day, 203.84, 203.89)
    assert swing.day_of(day, five[:60], 5) is None  # most of the day missing


def test_the_older_years_are_fetched_checked_and_kept_apart(tmp_path):
    recent = [(date(2023, 1, 3), 380.0), (date(2023, 1, 4), 381.0)]
    older = [(date(2016, 1, 4), 200.0), (date(2016, 1, 5), 201.0)]
    _minute_history(tmp_path, recent)
    keys = ("key", "secret")
    n = swing.fetch_older(tmp_path, keys, get=_alpaca(older + recent), log=lambda _: None)
    assert n == 2 and [d.day for d in swing.load_older(tmp_path)] == [d for d, _ in older]
    merged = swing.days(tmp_path)
    assert [d.day for d in merged] == [d for d, _ in older + recent]
    assert merged[0] == Day(date(2016, 1, 4), 203.84, 203.89)
    # Candles stamped a few cents off on the days both have: refused, and nothing changes
    with pytest.raises(ValueError, match="don't line up"):
        swing.fetch_older(tmp_path, keys, get=_alpaca(older + recent, 0.05), log=lambda _: None)
    assert len(swing.load_older(tmp_path)) == 2
    with pytest.raises(ValueError, match="minute history"):  # nothing to check against
        swing.fetch_older(tmp_path / "empty", keys, get=_alpaca(older), log=lambda _: None)


def test_vix_is_looked_up_quickly_and_only_before_the_day():
    vix = swing.Levels({date(2025, 1, d): float(d) for d in (2, 3, 6, 7)})
    assert swing._vix_before(vix, date(2025, 1, 7), 2) == [3.0, 6.0]
    assert swing._vix_before(vix, date(2025, 1, 2), 5) == []
    assert swing._vix_before(dict(vix), date(2025, 1, 8), 1) == [7.0]  # a plain dict too


# --- the swing desk: every rule's forward record, at real option prices ---


def _swing_day(tmp_path, day, rows, vol=0.15, delta=0.5):
    """A day's recorded longer-dated options: (symbol, bid, ask) at 3:55 PM New York time, and
    other prices at 4 PM (after it: not the price traded at)."""
    from datetime import UTC, datetime

    from spy0dte.models import ET

    folder = tmp_path / "swing"
    folder.mkdir(exist_ok=True)
    lines = ["ts,symbol,bid,ask,iv,delta,gamma,theta,vega,theo,volume,open_interest"]
    at_355 = datetime(day.year, day.month, day.day, 15, 55, 20, tzinfo=ET).astimezone(UTC)
    at_400 = datetime(day.year, day.month, day.day, 16, 0, 20, tzinfo=ET).astimezone(UTC)
    for symbol, bid, ask in rows:
        lines.append(f"{at_355.isoformat()},{symbol},{bid},{ask},{vol},{delta},,,,,,")
    lines += [f"{at_400.isoformat()},{symbol},99,100,0.9,{delta},,,,,," for symbol, _, _ in rows]
    (folder / f"{day}.csv").write_text("\n".join(lines) + "\n")


def test_the_month_out_option_and_its_3_55_price(tmp_path):
    day = date(2026, 10, 26)
    _swing_day(tmp_path, day, [("SPY261106C00700000", 4.0, 4.1),  # 11 days: too near
                               ("SPY261120C00700000", 9.0, 9.1), ("SPY261120C00705000", 6.0, 6.1),
                               ("SPY261218C00700000", 15.0, 15.2),  # 53 days: further from 30
                               ("SPY261120P00700000", 8.0, 8.1)])  # fmt: skip
    book = swing.snapshot(tmp_path, day)
    assert book["SPY261120C00700000"]["ask"] == "9.1"  # 3:55's, not 4:00's
    assert swing.month_out(book, day, 701.0) == "SPY261120C00700000"
    assert swing.month_out(book, day, 704.0) == "SPY261120C00705000"
    assert swing.month_out(book, day, 701.0, "P") == "SPY261120P00700000"  # to sell short
    assert swing.month_out({}, day, 700.0) is None


def test_a_rules_trades_are_booked_at_recorded_prices(tmp_path, monkeypatch):
    start = date(2026, 1, 2)
    prices = [100 + 0.1 * i for i in range(220)] + [119.0, 118.0, 120.5, 121.0]
    s = series(prices, start=start)
    monkeypatch.setattr(swing, "days", lambda data_dir: s)
    bought, held, sold = s[220].day, s[221].day, s[222].day  # bought at 119, sold at 120.50
    monkeypatch.setattr(swing, "FORWARD_SINCE", bought)
    symbol = f"SPY{bought + timedelta(days=30):%y%m%d}C00119000"
    _swing_day(tmp_path, bought, [(symbol, 3.00, 3.10)])
    _swing_day(tmp_path, held, [(symbol, 2.60, 2.70)])
    _swing_day(tmp_path, sold, [(symbol, 4.00, 4.10)])
    record = swing.forward(tmp_path, "rsi2-dip")
    [first] = record["trades"]
    assert first["bought"] == {"day": str(bought), "spy": 119.0, "symbol": symbol, "ask": 3.1}
    assert first["sold"]["bid"] == 4.0 and first["pnl"] == round(100 * (4.0 - 3.1) - 1.24, 2)
    assert not first["sold"]["early"] and first["held"] == 2
    assert record["closed"] == 1 and record["pnl"] == 88.76 and record["open"] is None
    assert "1 trade closed, +$88.76 at real option prices" in swing.forward_line(record)
    # Still open a day in: valued at that day's bid
    monkeypatch.setattr(swing, "days", lambda data_dir: s[:222])
    record = swing.forward(tmp_path, "rsi2-dip")
    assert record["closed"] == 0 and record["open"]["pnl"] == round(100 * (2.60 - 3.1) - 1.24, 2)
    assert "no trade closed yet. One is open: bought" in swing.forward_line(record)
    # Days before the record began are no part of it
    monkeypatch.setattr(swing, "days", lambda data_dir: s)
    monkeypatch.setattr(swing, "FORWARD_SINCE", sold + timedelta(days=1))
    assert swing.forward(tmp_path, "rsi2-dip")["trades"] == []


def test_a_rule_added_later_begins_its_record_later():
    assert swing.since("rsi2-dip") == swing.FORWARD_SINCE
    assert swing.since("double-7s") == date(2026, 10, 26) > swing.FORWARD_SINCE
    assert set(swing.ADDED) < set(swing.RULES)


def test_the_swing_desk_keeps_every_rule_and_sells_a_week_before_expiry(tmp_path, monkeypatch):
    s = series([600.0 + i for i in range(15)], start=date(2026, 11, 2))
    symbol = "SPY261123P00600000"  # a put: the short sells SPY; 21 days out when bought
    _swing_day(tmp_path, s[0].day, [(symbol, 9.00, 9.20)])
    _swing_day(tmp_path, s[10].day, [(symbol, 1.00, 1.10)])  # Nov 16: a week left
    short = Trade("breakout-20", -1, s[0].day, s[12].day, 12, 600.0, 612.0)  # still holding

    def made(series_, rule, vix=None, still_open=None):
        if rule == "breakout-20":
            still_open.append(short)
        return []

    monkeypatch.setattr(swing, "trades", made)
    monkeypatch.setattr(swing, "days", lambda data_dir: s)
    monkeypatch.setattr(swing, "FORWARD_SINCE", s[0].day)
    monkeypatch.setattr(swing, "ADDED", {})
    found = swing.update_forward(tmp_path, log=lambda _: None)
    assert [r["rule"] for r in found["rules"]] == list(swing.RULES)
    [booked] = [b for r in found["rules"] for b in r["trades"]]
    assert booked["bought"]["symbol"] == symbol and booked["bought"]["ask"] == 9.2
    assert booked["sold"] == {"day": "2026-11-16", "spy": 610.0, "bid": 1.0, "early": True}
    assert not booked["open"] and booked["pnl"] == round(100 * (1.0 - 9.2) - 1.24, 2)
    assert booked["spy_move"] == round(-100 * (610 / 600 - 1), 3)  # SPY rose: the short lost
    assert found["closed"] == 1 and found["won"] == 0 and found["open"] == []
    assert swing.load_forward(tmp_path) == found
    assert "1 trade closed, −$821.24 at real option prices" in swing.desk_line(found)
    (tmp_path / swing.FORWARD_FILE).write_text('{"rule": "rsi2-dip", "trades": []}')
    assert swing.load_forward(tmp_path) is None  # the one-rule file of before


def test_option_prices_are_calibrated_against_vix(tmp_path, monkeypatch):
    vix = "DATE,OPEN,HIGH,LOW,CLOSE\n10/16/2026,20,20,20,20.0\n10/19/2026,16,16,16,16.0\n"
    path = tmp_path / swing.VIX_FILE
    path.parent.mkdir(parents=True)
    path.write_text(vix)
    month = [("SPY261120C00700000", 9.0, 9.1), ("SPY261120P00700000", 8.0, 8.1)]
    _swing_day(tmp_path, date(2026, 10, 19), month, vol=0.18)  # VIX the Friday before: 20
    _swing_day(tmp_path, date(2026, 10, 20), month, vol=0.144)  # VIX the day before: 16
    _swing_day(tmp_path, date(2026, 10, 21), [("SPY261023C00700000", 1, 2)], vol=0.5)  # 2 days
    found = swing.calibration(tmp_path)
    assert found["by_day"] == {"2026-10-19": 0.9, "2026-10-20": 0.9}  # the 2-day one left out
    assert found["ratio"] == 0.9 and found["days"] == 2 and not found["used"]
    assert found["scale"] == 1.0  # not enough days yet: priced at VIX itself
    monkeypatch.setattr(swing, "MIN_CALIBRATION", 2)
    assert swing.calibration(tmp_path)["scale"] == 0.9


def test_the_options_the_desk_holds_are_priced_at_3_55_whether_recorded_or_not(tmp_path):
    import json
    from datetime import datetime

    from spy0dte.models import ET

    held = "SPY261218C00740000"  # left behind by a fall: no longer among the recorder's strikes
    kept = {"rules": [], "open": [{"rule": "rsi2-dip", "bought": {"symbol": held}},
                                  {"rule": "opex-week", "bought": {"symbol": None}}]}  # fmt: skip
    assert swing.keep_held(tmp_path, quotes=lambda s: {}, log=lambda _: None) == 0  # none kept
    (tmp_path / swing.FORWARD_FILE).parent.mkdir(parents=True)
    (tmp_path / swing.FORWARD_FILE).write_text(json.dumps(kept))
    assert swing.held_symbols(tmp_path) == [held]
    asked = []

    def quotes(symbols):
        asked.append(symbols)
        return {held: (12.5, 12.8)}

    at = datetime(2026, 12, 28, 15, 55, 2, tzinfo=ET)
    assert swing.keep_held(tmp_path, at, quotes=quotes, log=lambda _: None) == 1
    assert asked == [[held]]
    _swing_day(tmp_path, at.date(), [("SPY270115C00731000", 10.0, 10.2)])  # the recorder's own
    book = swing.snapshot(tmp_path, at.date(), held=True)  # to sell by
    assert swing._price(book[held], "bid") == 12.5 and swing._price(book[held], "ask") == 12.8
    assert swing._price(book["SPY270115C00731000"], "bid") == 10.0
    assert held not in swing.snapshot(tmp_path, at.date())  # never to buy from, nor calibrate
    assert swing.held_check(tmp_path, at.date()) == ""  # none in both
    assert swing._tastytrade(held) == "SPY   261218C00740000"
    # Where both kept an option, the recorder's quote is the one used; the two are compared
    near = "SPY270115C00731000"
    swing.keep_held(tmp_path, at, quotes=lambda s: {held: (12.5, 12.8), near: (10.05, 10.2)},
                    log=lambda _: None)  # fmt: skip
    kept = {"rules": [], "open": [{"bought": {"symbol": held}}, {"bought": {"symbol": near}}]}
    (tmp_path / swing.FORWARD_FILE).write_text(json.dumps(kept))
    swing.keep_held(tmp_path, at, quotes=lambda s: {held: (12.5, 12.8), near: (10.05, 10.2)},
                    log=lambda _: None)  # fmt: skip
    assert swing._price(swing.snapshot(tmp_path, at.date(), held=True)[near], "bid") == 10.0
    assert swing.held_check(tmp_path, at.date()) == (
        "Its own 3:55 PM quotes against the recorder's: 1 option in both, at most $0.05 apart."
    )
    # Quotes that come after the 3:55 PM prices aren't kept
    late = datetime(2026, 12, 29, 15, 56, 5, tzinfo=ET)
    assert swing.keep_held(tmp_path, late, quotes=quotes, log=lambda _: None) == 0
    assert not (tmp_path / swing.HELD_FOLDER / "2026-12-29.csv").exists()


def test_the_held_options_are_priced_at_the_rules_minute_and_never_after(tmp_path, monkeypatch):
    from datetime import datetime

    from spy0dte.models import ET

    clock = [datetime(2026, 12, 28, 15, 50, tzinfo=ET)]
    slept, kept = [], []

    def sleep(seconds):
        slept.append(seconds)
        clock[0] += timedelta(seconds=seconds)

    def keep(data_dir, now=None, quotes=None, log=print, clock=None):
        kept.append(clock())  # stamped by the clock, once the quotes are in
        return 1

    monkeypatch.setattr(swing, "keep_held", keep)
    assert swing.held_when_due(tmp_path, now=lambda: clock[0], sleep=sleep) == 1
    assert kept == [datetime(2026, 12, 28, 15, 55, 2, tzinfo=ET)] and slept == [302.0]
    clock[0] = datetime(2026, 12, 28, 15, 56, tzinfo=ET)  # too late for 3:55's price
    assert swing.held_when_due(tmp_path, now=lambda: clock[0], sleep=sleep) == 0
    clock[0] = datetime(2026, 12, 24, 12, 52, tzinfo=ET)  # a half day: the rules decide at 12:55
    swing.held_when_due(tmp_path, now=lambda: clock[0], sleep=sleep)
    assert kept[-1] == datetime(2026, 12, 24, 12, 55, 2, tzinfo=ET)
    clock[0] = datetime(2026, 12, 22, 15, 54, tzinfo=ET)  # before the first day it's kept
    assert swing.held_when_due(tmp_path, now=lambda: clock[0], sleep=sleep) == 0 and len(kept) == 2
