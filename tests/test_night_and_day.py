"""Night and day (docs/NIGHT-AND-DAY.md): the list, the ranking, the prices and the check's lock."""

import json
import math
from datetime import date, timedelta

import numpy as np
import pytest

from spy0dte import in_play
from spy0dte import night_and_day as nd
from spy0dte.the_one import SEC_FEE, TAF

DAYS = [d for k in range(120) if (d := date(2022, 12, 30) + timedelta(days=k)).weekday() < 5]


def _candles(prices: dict[str, tuple[np.ndarray, np.ndarray]], volume=1e6) -> in_play.Daily:
    """Daily candles from each stock's opens and closes over DAYS."""
    names = sorted(prices)
    o = np.array([prices[s][0] for s in names], dtype=np.float32)
    c = np.array([prices[s][1] for s in names], dtype=np.float32)
    v = np.where(np.isnan(c), np.nan, volume).astype(np.float32)
    return in_play.Daily(names, list(DAYS), o, np.fmax(o, c), np.fmin(o, c), c, v)


def _steady(night: float, day: float, start: float = 100.0) -> tuple[np.ndarray, np.ndarray]:
    """A stock that makes the same every night and every day."""
    o, c, price = [], [], start
    for _ in DAYS:
        o.append(price * (1 + night))
        price = o[-1] * (1 + day)
        c.append(price)
    return np.array(o), np.array(c)


def _stocks(prices, adjusted=None) -> nd.Stocks:
    raw = _candles(prices)
    return nd.Stocks(raw, _candles(adjusted or prices), nd.months(raw.days))


def _save_auctions(tmp_path, stocks: nd.Stocks, k: int, **changed) -> None:
    """The auctions at the daily candles' own prices, but for what's `changed`."""

    def get(url, keys):
        out = {}
        for i, s in enumerate(stocks.raw.symbols):
            out[s] = [
                {"d": str(d),
                 "o": [{"p": 1.0, "s": 5}, {"p": float(stocks.raw.open[i, j]), "s": 9000}],
                 "c": [{"p": float(stocks.raw.close[i, j]), "s": 9000}, {"p": 1.0, "s": 1}]}
                for j, d in enumerate(stocks.raw.days) if stocks.raw.open[i, j] > 0]  # fmt: skip
        return {"auctions": out | changed}

    nd.fetch_month(tmp_path, stocks, k, keys=("k", "s"), get=get)


@pytest.fixture
def small(monkeypatch):
    monkeypatch.setattr(nd, "STOCKS", 10)
    monkeypatch.setattr(nd, "SIDE", 1)
    monkeypatch.setattr(nd.sides, "__defaults__", (1,))
    monkeypatch.setattr(nd.sessions, "__defaults__", (1,))


def test_the_list_has_the_companies_that_are_gone_and_no_funds():
    listed = {
        "AAPL": {"name": "Apple Inc. Common Stock", "exchange": "NASDAQ"},
        "QQQ": {"name": "Invesco QQQ Trust, Series 1", "exchange": "NASDAQ"},
        "TLT": {"name": "iShares 20+ Year Treasury Bond ETF", "exchange": "NASDAQ"},
        "XLF": {"name": "Something plain", "exchange": "ARCA"},
        "O": {"name": "Realty Income Corporation", "exchange": "NYSE"},
        "ACME.WS": {"name": "Acme Warrants", "exchange": "NYSE"},
        "ANSS": {"name": "Leverage Shares 1X Short Daily ETF", "exchange": "BATS"},
        "SIVBQ": {"name": "SVB Financial", "exchange": "OTC"},
    }
    got = nd.candidates(listed, ["TWTR", "QQQ", "XLF", "BRK.B", "ES=F", "AAPL"])
    assert got == ["AAPL", "ANSS", "BRK.B", "CBOE", "O", "TWTR"]


def test_the_months_stocks_are_its_most_traded_above_five_dollars(monkeypatch):
    monkeypatch.setattr(nd, "STOCKS", 2)
    flat = np.ones(len(DAYS))
    raw = _candles({"BIG": (100 * flat, 100 * flat), "CHEAP": (4 * flat, 4 * flat),
                    "MID": (50 * flat, 50 * flat), "RARE": (90 * flat, 90 * flat),
                    "SMALL": (10 * flat, 10 * flat)})  # fmt: skip
    january = nd.months(raw.days)[1]
    raw.volume[raw.symbols.index("CHEAP")] = 1e9
    raw.volume[raw.symbols.index("RARE"), january.columns[8:]] = np.nan  # 8 sessions only
    # What trades after the month can't bring a stock into it.
    raw.volume[raw.symbols.index("SMALL"), january.columns[-1] + 1 :] = 1e9
    assert [raw.symbols[i] for i in nd.universe(raw, january.columns)] == ["BIG", "MID"]


def test_a_months_return_splits_into_its_nights_and_its_days():
    prices = {"UPS": _steady(0.004, -0.002)}
    # Adjusted for a dividend since: every close before it is a little lower.
    o, c = prices["UPS"]
    raw = _candles(prices)
    january = nd.months(raw.days)[1]
    paid = january.columns[5]
    lower = np.where(np.arange(len(DAYS)) < paid, 0.99, 1.0)
    adjusted = _candles({"UPS": (o * lower, c * lower)})
    night, day = nd.month_returns(raw, adjusted, np.array([0]), january.columns)
    n = len(january.columns)
    assert day[0] == pytest.approx(0.998**n - 1, rel=1e-4)
    assert night[0] == pytest.approx(1.004**n / 0.99 - 1, rel=1e-4)  # the dividend counts at night


def test_the_ranking_comes_from_the_month_before(small):
    n = len(DAYS)
    base = _steady(0, 0)
    late = np.arange(n) >= nd.months(DAYS)[2].columns[0]
    o, c = base[0].copy(), base[1].copy()
    c[late] *= 3  # jumps in February: January's ranking can't know
    stocks = _stocks({"A": _steady(0.003, 0), "B": _steady(-0.003, 0), "LATE": (o, c)})
    assert stocks.ranking(2)[nd.NIGHT] == ["B", "LATE", "A"]


def test_the_largest_print_is_the_stocks_own_exchange():
    assert nd.biggest([{"p": 5.0, "s": 10}, {"p": 7.0, "s": 90_000}, {"p": 6.0}]) == 7.0
    assert math.isnan(nd.biggest([])) and math.isnan(nd.biggest(None))


def test_auctions_are_read_page_by_page():
    morning = {"d": "2023-02-01", "o": [{"p": 1.0, "s": 5}], "c": None}
    evening = {"d": "2023-02-01", "o": None, "c": [{"p": 2.0, "s": 5}]}
    pages = [{"auctions": {"A": [morning]}, "next_page_token": "x"},
             {"auctions": {"A": [evening]}}]  # fmt: skip
    asked = []

    def get(url, keys):
        asked.append(url)
        return pages[len(asked) - 1]

    got = nd.fetch_auctions(["A"], date(2023, 2, 1), date(2023, 2, 2), ("k", "s"), get)
    assert got == {"A": {date(2023, 2, 1): (1.0, 2.0)}} and "page_token=x" in asked[1]


def test_a_night_allows_for_a_split_and_waits_out_a_halt(tmp_path, small, monkeypatch):
    monkeypatch.setattr(nd, "SIDE", 2)  # every stock here is held
    flat = np.full(len(DAYS), 100.0)
    feb = nd.months(DAYS)[2].columns
    split = np.where(np.arange(len(DAYS)) > feb[3], 50.0, 100.0)  # two for one after the 4th
    halted = flat.copy()
    halted[feb[6] : feb[8]] = np.nan  # no session on the 7th and 8th
    back = halted.copy()
    back[feb[8] :] = 80.0  # and it opens 20% lower
    prices = {"HALT": (back, back), "SPLIT": (split, split), "SPY": (flat, flat)}
    stocks = _stocks(prices, prices | {"SPLIT": (flat / 2, flat / 2)})
    _save_auctions(tmp_path, stocks, 2)
    p = nd.prices_of(tmp_path, stocks, 2)
    assert p.printed == 1.0
    assert p.night("SPLIT", 3) == pytest.approx(0)
    assert p.night("HALT", 5) == pytest.approx(-0.2)
    assert p.night("HALT", 6) is None and p.day("HALT", 7) is None  # not trading: nothing held


def test_a_stock_that_never_trades_again(tmp_path, small, monkeypatch):
    monkeypatch.setattr(nd, "SIDE", 2)
    flat = np.full(len(DAYS), 100.0)
    feb = nd.months(DAYS)[2].columns
    gone = flat.copy()
    gone[feb[5] :] = np.nan
    stocks = _stocks({"BUST": (gone, gone), "DEAL": (gone, gone), "SPY": (flat, flat)})
    monkeypatch.setattr(nd, "GONE", {"BUST": -1.0})
    # They left before the month's end, so they aren't in February's own list, but January's.
    _save_auctions(tmp_path, stocks, 2)
    p = nd.prices_of(tmp_path, stocks, 2)
    assert p.night("BUST", 4) == -1.0 and p.night("DEAL", 4) == 0.0
    last = nd.Prices(stocks, [len(DAYS) - 1], {"SPY": flat[-1:]}, {"SPY": flat[-1:]}, 1.0)
    assert last.night("SPY", 0) is None  # the data's last evening has no morning yet
    when = str(DAYS[feb[4]])
    assert nd.ended(stocks, 2, p.open) == {"BUST": f"{when}, lost", "DEAL": f"{when}, paid out"}
    assert nd.ended(stocks, 3, p.open) == {}  # over before March


def test_spys_night_counts_its_dividend(tmp_path, small):
    flat = np.full(len(DAYS), 100.0)
    feb = nd.months(DAYS)[2].columns
    raw = _candles({"A": (flat, flat), "B": (flat, flat)})  # SPY isn't among the stocks' candles
    stocks = nd.Stocks(raw, raw, nd.months(raw.days), {DAYS[feb[3]]: 1.5})
    here = flat[feb]
    p = nd.Prices(stocks, feb, {"SPY": here}, {"SPY": here}, 1.0)
    assert p.night("SPY", 2) == pytest.approx(0.015) and p.night("SPY", 3) == 0


def test_crossing_the_spread_goes_by_what_a_stock_trades():
    flat = np.full(len(DAYS), 100.0)
    stocks = _stocks({"BIG": (flat, flat), "SMALL": (flat, flat)})
    january = nd.months(DAYS)[1].columns
    stocks.raw.volume[stocks.row["BIG"], january] = 6e6  # $600 million a day
    stocks.raw.volume[stocks.row["SMALL"], january] = 2e5
    stocks.raw.volume[stocks.row["SMALL"], january[-1] + 1 :] = 6e6  # known only afterwards
    assert stocks.crossing(2, "BIG") == pytest.approx(1.7 + 10.4)
    assert stocks.crossing(2, "SMALL") == pytest.approx(4.4 + 68.0)


def test_a_session_costs_two_auctions_a_side_the_fees_and_the_borrowing(tmp_path, small):
    stocks = _stocks({"UP": _steady(0.004, -0.002), "DOWN": _steady(-0.003, 0.001),
                      "SPY": _steady(0.0005, 0.0)})  # fmt: skip
    _save_auctions(tmp_path, stocks, 2)
    p, ranking = nd.prices_of(tmp_path, stocks, 2), stocks.ranking(2)
    assert ranking[nd.NIGHT] == ["DOWN", "SPY", "UP"]
    first = nd.sessions(p, ranking, "night after nights")[0]
    assert first.day == DAYS[p.columns[0]] and first.names == 2
    assert first.bought == pytest.approx(40, abs=0.05)
    assert first.sold == pytest.approx(-30, abs=0.05)
    assert first.spy == pytest.approx(5, abs=0.05)
    price = float(p.close["UP"][0])
    assert first.cost_bought == pytest.approx(1e4 * (2 * nd.COST + SEC_FEE + TAF / price))
    nights = (DAYS[p.columns[0] + 1] - DAYS[p.columns[0]]).days
    price = float(p.close["DOWN"][0])
    want = 1e4 * (2 * nd.COST + SEC_FEE + TAF / price + nd.BORROW * nights / 365)
    assert first.cost_sold == pytest.approx(want)
    assert first.net == pytest.approx(first.gross - first.cost_bought - first.cost_sold)
    # Both sides trade $100 million a day or a little less: across the spread instead.
    across = p.crossing["UP"] + p.crossing["DOWN"]
    assert first.crossed == pytest.approx(first.net + 1e4 * 4 * nd.COST - across)
    # By day the same ranking is traded the other way round, and nothing's borrowed overnight.
    day = nd.sessions(p, ranking, "day after nights")[0]
    assert day.bought == pytest.approx(10, abs=0.05) and day.sold == pytest.approx(-20, abs=0.05)
    assert day.cost_sold < first.cost_sold


def test_no_auction_print_falls_back_to_the_days_candle(tmp_path, small):
    stocks = _stocks({"UP": _steady(0.004, 0), "DOWN": _steady(-0.003, 0), "SPY": _steady(0, 0)})
    _save_auctions(tmp_path, stocks, 2, UP=[])
    p = nd.prices_of(tmp_path, stocks, 2)
    assert p.printed == pytest.approx(2 / 3)
    assert p.night("UP", 0) == pytest.approx(0.004, abs=1e-5)


def test_later_candles_win_and_gaps_dont():
    a = _candles({"A": (np.ones(len(DAYS)), np.ones(len(DAYS)))})
    two = np.full(len(DAYS), np.nan)
    two[3] = 2.0
    b = _candles({"A": (two, two), "B": (two, two)})
    got = nd.joined([a, b], ["A", "B"], DAYS[1], DAYS[5])
    assert got.symbols == ["A", "B"] and got.days == DAYS[1:6]
    assert list(got.close[0]) == [1, 1, 2, 1, 1] and np.isnan(got.close[1]).sum() == 4


def test_a_candle_with_no_volume_is_no_session():
    flat = np.full(len(DAYS), 70.0)
    halted = _candles({"BANK": (flat, flat)})
    halted.volume[0, 10:] = 0  # its last price, carried on for years
    got = nd.joined([halted], ["BANK"], DAYS[0], DAYS[-1])
    assert np.flatnonzero(got.close[0] > 0).tolist() == list(range(10))


def test_a_company_that_changed_its_symbol_is_there_once():
    rng = np.random.default_rng(7)
    new = np.round(100 + np.cumsum(rng.normal(0, 1, len(DAYS))), 2)
    old = new.copy()
    old[60:] = np.nan  # the old symbol stops where the new one took over
    other = np.round(50 + np.cumsum(rng.normal(0, 1, len(DAYS))), 2)
    raw = _candles({"FB": (old, old), "META": (new, new), "ZZZ": (other, other)})
    assert nd.without_doubles(raw).symbols == ["META", "ZZZ"]


def test_the_check_runs_once_and_only_for_what_got_there(tmp_path):
    with pytest.raises(SystemExit, match="explore"):
        nd.check(tmp_path)
    nd._keep(tmp_path, "explore.json", {"finalists": []})
    assert nd.check(tmp_path)["finalists"] == []  # nothing is read: there are no prices here
    with pytest.raises(SystemExit, match="once"):
        nd.check(tmp_path)
    with pytest.raises(SystemExit, match="stays as it was"):
        nd.explore(tmp_path)  # what the check was made from can't change after it


@pytest.mark.parametrize("flags", [["--stocks"], ["--auctions", "explore"]])
def test_nothing_is_fetched_again_after_the_check(tmp_path, monkeypatch, flags):
    nd._keep(tmp_path, "check.json", {})
    monkeypatch.setattr("sys.argv", ["night_and_day", "--data", str(tmp_path), *flags])
    with pytest.raises(SystemExit, match="stays as it was"):
        nd.main()


def test_exploring_judges_every_rule_on_both_years(tmp_path, small, monkeypatch):
    stocks = _stocks({"UP": _steady(0.004, -0.002), "DOWN": _steady(-0.003, 0.001),
                      "SPY": _steady(0.0005, 0.0)})  # fmt: skip
    monkeypatch.setattr(nd, "load_stocks", lambda _: stocks)
    for k in (2, 3):
        _save_auctions(tmp_path, stocks, k)
    spans = [(date(2023, 2, 1), date(2023, 2, 28)), (date(2023, 3, 1), date(2023, 3, 31))]
    found = nd.run(tmp_path, nd.RULES, spans, 2.0)
    best = found["rules"]["night after nights"]
    assert best["passes"] and best["n"] == sum(len(stocks.months[k].columns) for k in (2, 3))
    assert best["described"]["before costs"]["mean"] == pytest.approx(70, abs=0.1)
    beside = [v for v in best["described"].values() if isinstance(v, dict)]
    assert len(beside) == 5 and not any("passes" in v or "low" in v for v in beside)
    # Ranked by its days, the same stocks come out the other way round, so it's the same trade.
    assert found["rules"]["night after days"]["mean"] == pytest.approx(best["mean"], abs=0.1)
    nd._keep(tmp_path, "explore.json", found)
    assert json.loads((tmp_path / nd.FOLDER / "explore.json").read_text())["auction prices"] == 1
