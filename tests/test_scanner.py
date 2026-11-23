"""The stock scanner (scanner.py): every minute, the stocks with news of their own and their
options' quotes, recorded; it never trades."""

import asyncio
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

from spy0dte import scanner, stock_news
from spy0dte.models import ET

DAY = date(2026, 11, 17)  # a Tuesday


def _utc(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _story(sid, symbols, t, headline="Acme News"):
    return {"id": sid, "created_at": _utc(t), "headline": headline, "symbols": symbols}


def test_the_stocks_with_news_of_their_own_today():
    stocks = {"A": stock_news.Stock(50, 2), "B": stock_news.Stock(20, 1)}
    stories = [
        _story(1, ["A"], datetime(2026, 11, 16, 17, 0, tzinfo=ET), "Acme Q3 EPS Beats"),
        _story(2, ["A"], datetime(2026, 11, 17, 10, 0, tzinfo=ET)),
        _story(3, ["B"], datetime(2026, 11, 17, 11, 0, tzinfo=ET), "Goldman Upgrades Bolt"),
        _story(4, ["A", "B"], datetime(2026, 11, 17, 11, 5, tzinfo=ET)),  # nobody's own
        _story(5, ["C"], datetime(2026, 11, 17, 11, 5, tzinfo=ET)),  # not one of the stocks
        _story(6, ["B"], datetime(2026, 11, 16, 15, 0, tzinfo=ET)),  # before the close before
        _story(7, ["B"], datetime(2026, 11, 17, 12, 0, tzinfo=ET)),  # after now
    ]
    found = scanner.own_news(DAY, stocks, stories, datetime(2026, 11, 17, 11, 30, tzinfo=ET))
    assert set(found) == {"A", "B"}
    a, b = found["A"], found["B"]
    assert (a.moment, a.kind, len(a.stories)) == ("overnight", "earnings", 2)
    assert (b.moment, b.kind, len(b.stories)) == ("session", "rating", 1)


def test_the_strikes_around_the_price():
    strikes = [(float(k), f"C{k}", f"P{k}") for k in range(90, 111, 5)]
    assert [s[0] for s in scanner.near_strikes(strikes, 101)] == [95, 100, 105, 110]
    assert scanner.nearest(strikes, 101)[0] == 100
    assert scanner.nearest(strikes, 102.5)[0] == 100  # a tie: the lower


def _quote(symbol, bid, ask, last=None):
    return SimpleNamespace(symbol=symbol, bid=Decimal(str(bid)), ask=Decimal(str(ask)),
                           last=None if last is None else Decimal(str(last)), volume=Decimal(10),
                           day_high_price=None, day_low_price=None, prev_close=None,
                           bid_size=Decimal(1), ask_size=Decimal(1))  # fmt: skip


def test_a_minute_records_the_news_the_quotes_and_the_list(tmp_path, monkeypatch):
    import tastytrade.instruments
    import tastytrade.market_data

    prices = {"ABC": _quote("ABC", 54.9, 55.1, 55.0),
              "ABC   261120C00055000": _quote("ABC   261120C00055000", 1.2, 1.3),
              "ABC   261120P00055000": _quote("ABC   261120P00055000", 1.1, 1.25)}  # fmt: skip
    asked = []

    async def market_data(session, equities=None, options=None, **_):
        asked.append((equities, options))
        return [prices[s] for s in (equities or []) + (options or []) if s in prices]

    async def chain(cls, session, symbol):
        def strike(k):
            return SimpleNamespace(strike_price=Decimal(k), call=f"ABC   261120C000{k}000",
                                   put=f"ABC   261120P000{k}000")  # fmt: skip

        strikes = [strike(k) for k in (50, 55, 60)]
        return [SimpleNamespace(root_symbol="ABC", expirations=[
            SimpleNamespace(expiration_date=date(2026, 11, 17), strikes=[]),
            SimpleNamespace(expiration_date=date(2026, 11, 20), strikes=strikes)])]  # fmt: skip

    monkeypatch.setattr(tastytrade.market_data, "get_market_data_by_type", market_data)
    monkeypatch.setattr(tastytrade.instruments.NestedOptionChain, "get", classmethod(chain))
    stories = [_story(1, ["ABC"], datetime(2026, 11, 17, 7, 0, tzinfo=ET), "ABC Q3 EPS Beats")]
    pages = [{"news": stories, "next_page_token": None}]
    stocks = {"ABC": stock_news.Stock(50.0, 4.0)}
    s = scanner.Scanner(tmp_path, DAY, stocks, ("k", "s"), object(), news_get=lambda u, k: pages[0])
    now = datetime(2026, 11, 17, 9, 40, tzinfo=ET)
    done = asyncio.run(s.tick(now))
    assert done == {"fresh": 1, "own": 1, "options": 2}
    assert asyncio.run(s.tick(now))["fresh"] == 0  # the same story isn't kept twice
    listed = json.loads((tmp_path / scanner.LIST / f"{DAY}.json").read_text())
    row = listed["stocks"][0]
    assert (row["symbol"], row["kind"], row["change"], row["size"], row["jolt"]) == (
        "ABC", "earnings", 0.1, 1.25, True)  # fmt: skip
    assert row["expires"] == "2026-11-20"  # not today's
    assert row["call"] == {"strike": 55.0, "option": "ABC261120C00055000", "bid": 1.2, "ask": 1.3}
    options = (tmp_path / scanner.OPTIONS / f"{DAY}.csv").read_text().splitlines()
    assert options[0].startswith("at,option,bid,ask") and len(options) == 5  # two minutes
    assert len((tmp_path / scanner.NEWS / f"{DAY}.jsonl").read_text().splitlines()) == 1
    again = scanner.Scanner(tmp_path, DAY, stocks, ("k", "s"), object(),
                            news_get=lambda u, k: pages[0])  # fmt: skip
    assert len(again.stories) == 1  # started again mid-day, it knows what it kept


def test_the_days_stocks_come_from_the_sessions_before(tmp_path, monkeypatch):
    from spy0dte import in_play

    (tmp_path / in_play.ASSETS).parent.mkdir(parents=True)
    (tmp_path / in_play.ASSETS).write_text(json.dumps([{"symbol": "ABC"}, {"symbol": "LOW"}]))
    days = [d for d in stock_news._calendar(date(2026, 10, 1), date(2026, 11, 16))
            if stock_news.holidays.is_trading_day(d)]  # fmt: skip

    def bars(price, volume):
        return [{"t": f"{d}T14:30:00Z", "o": price, "h": price + 1, "l": price - 1, "c": price,
                 "v": volume} for d in days]  # fmt: skip

    def get(url, keys):
        return {"bars": {"ABC": bars(50, 2e6), "LOW": bars(5, 2e6)}, "next_page_token": None}

    found = scanner.stocks_of(tmp_path, DAY, ("k", "s"), get, log=lambda m: None)
    assert set(found) == {"ABC"} and found["ABC"].atr == 2.0
    assert scanner.stocks_of(tmp_path, DAY, ("k", "s"), lambda u, k: {}, log=lambda m: None) == {
        "ABC": stock_news.Stock(50.0, 2.0)
    }  # kept: not asked again
