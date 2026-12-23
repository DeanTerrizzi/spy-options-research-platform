"""Taking the other side in the auctions (docs/AUCTION-FADE.md): the limits, the fills, what they
cost and the check's lock."""

import gzip
import json
import math
from datetime import date, timedelta

import numpy as np
import pytest

from spy0dte import auction_fade as af
from spy0dte import in_play
from spy0dte import night_and_day as nd
from spy0dte.the_one import SEC_FEE, TAF

DAYS = [d for k in range(130) if (d := date(2023, 1, 2) + timedelta(days=k)).weekday() < 5]
N = len(DAYS)
MARCH = nd.months(DAYS)[2].columns
J = 5  # the session in March every test trades on
AT = MARCH[J]


def _daily(prices: dict[str, tuple[np.ndarray, np.ndarray]], volume=1e6) -> in_play.Daily:
    names = sorted(prices)
    o = np.array([prices[s][0] for s in names], dtype=np.float32)
    c = np.array([prices[s][1] for s in names], dtype=np.float32)
    v = np.where(np.isnan(c), np.nan, volume).astype(np.float32)
    return in_play.Daily(names, list(DAYS), o, np.fmax(o, c), np.fmin(o, c), c, v)


def _calm(size: float = 0.01) -> tuple[np.ndarray, np.ndarray]:
    """A stock at 100 whose nights go up and down by `size` in turn, and are undone by day."""
    nights = np.where(np.arange(N) % 2, 1 + size, 1 - size)
    return 100 * nights, np.full(N, 100.0)


def _market(prices, adjusted=None, spy=None, before_open=None) -> af.Market:
    raw = _daily(prices)
    stocks = nd.Stocks(raw, _daily(adjusted or prices), nd.months(DAYS))
    flat = np.full(N, 400.0)
    spy = _daily({"SPY": spy or (flat, flat)})
    return af.Market(stocks, spy, spy, before_open or dict.fromkeys(DAYS, 400.0))


def _month(market: af.Market, k: int = 2, dollars: float = 1e6, spy=None) -> af.Month:
    """March, its auctions at the candles' own prices."""
    stocks = market.stocks
    names = list(stocks.raw.symbols)
    reach = stocks.months[k].columns + [stocks.months[k].columns[-1] + 1]
    flat = np.full(len(reach), 400.0)
    opens = {s: stocks.raw.open[stocks.row[s], reach].astype(float) for s in names}
    closes = {s: stocks.raw.close[stocks.row[s], reach].astype(float) for s in names}
    opens["SPY"], closes["SPY"] = spy or (flat, flat)
    prices = nd.Prices(stocks, stocks.months[k].columns, opens, closes, 1.0)
    traded = np.full((len(names) + 1, len(reach)), dollars)
    return af.Month(k, names, prices, traded, traded.copy())


def _with(prices: tuple, at: int, opened=None, closed=None) -> tuple:
    o, c = prices[0].copy(), prices[1].copy()
    o[at] = o[at] if opened is None else opened
    c[at] = c[at] if closed is None else closed
    return o, c


def test_an_auction_is_its_largest_print():
    price, dollars = af.biggest([{"p": 5.0, "s": 10}, {"p": 7.0, "s": 1000}, {"p": 6.0}])
    assert (price, dollars) == (7.0, 7000.0)
    price, dollars = af.biggest([])
    assert math.isnan(price) and dollars == 0


def test_how_much_a_stock_varies_is_known_beforehand():
    rng = np.random.default_rng(1)
    moves = rng.normal(0, 1, (2, 40))
    moves[1, 10:20] = np.nan  # too few of the 20 before column 25 are there
    got = af.varied(moves)
    assert got[0, 30] == pytest.approx(np.std(moves[0, 10:30], ddof=1))
    assert np.isnan(got[0, af.LEAST - 1]) and got[0, af.LEAST] > 0
    assert np.isnan(got[1, 25]) and got[1, 36] > 0
    later = moves.copy()
    later[:, 30:] = 99  # that day itself and after can't change it
    assert af.varied(later)[0, 30] == got[0, 30]


def test_an_order_fills_only_beyond_its_limit():
    assert af.beyond(97.9, 100, 0.02) == 1
    assert af.beyond(98.0, 100, 0.02) == 0  # merely at it
    assert af.beyond(102.1, 100, 0.02) == -1
    assert af.beyond(math.nan, 100, 0.02) == af.beyond(90, math.nan, 0.02) == 0
    assert af.beyond(90, 100, math.nan) == 0  # nothing known of how it varies: no order


def test_a_stock_that_opens_far_down_is_bought_and_sold_at_the_close():
    down = _with(_calm(), AT, opened=95.0, closed=97.0)
    market = _market({"CALM": _calm(), "DOWN": down})
    fills = af.at_the_open(market, _month(market), J, 3.0)
    assert [(f.symbol, f.side, f.day) for f in fills] == [("DOWN", 1, DAYS[AT])]
    assert fills[0].gross == pytest.approx(97 / 95 - 1)
    want = 4 * af.COST + 2 * SEC_FEE + TAF * (1 / 95 + 1 / 400)
    assert fills[0].cost == pytest.approx(want)
    assert len(af.at_the_open(market, _month(market), J, 6.0)) == 0  # its nights vary by 1%


def test_one_that_opens_far_up_is_sold_short():
    market = _market({"UP": _with(_calm(), AT, opened=106.0, closed=103.0)})
    (fill,) = af.at_the_open(market, _month(market), J, 3.0)
    assert fill.side == -1 and fill.gross == pytest.approx(1 - 103 / 106)


def test_each_fill_is_hedged_with_spy():
    market = _market({"DOWN": _with(_calm(), AT, opened=95.0, closed=97.0)})
    reach = len(MARCH) + 1
    opened, closed = np.full(reach, 400.0), np.full(reach, 400.0)
    closed[J] = 404.0  # SPY made 1% that day: the hedge lost it
    (fill,) = af.at_the_open(market, _month(market, spy=(opened, closed)), J, 3.0)
    assert fill.gross == pytest.approx(97 / 95 - 1 - 0.01)


def test_where_a_stock_should_open_moves_with_spy():
    market = _market({"DOWN": _with(_calm(), AT, opened=95.0)},
                     before_open=dict.fromkeys(DAYS, 400.0) | {DAYS[AT]: 380.0})  # fmt: skip
    assert market.spy_moved(AT) == pytest.approx(-0.05)
    assert af.at_the_open(market, _month(market), J, 3.0) == []  # all of it the market's
    quiet = _market({"DOWN": _with(_calm(), AT, opened=95.0)}, before_open={DAYS[0]: 400.0})
    assert af.at_the_open(quiet, _month(quiet), J, 1.0) == []  # no price of SPY's: no orders


def test_a_split_and_a_dividend_are_no_gap():
    o, c = _calm()
    after = np.arange(N) >= AT
    split = (np.where(after, o / 2, o), np.where(after, c / 2, c))
    market = _market({"SPLIT": split}, adjusted={"SPLIT": (o / 2, c / 2)})
    assert market.last_close[0, AT] == pytest.approx(50)
    assert af.at_the_open(market, _month(market), J, 3.0) == []


def test_no_fill_in_a_tiny_auction_or_with_news_or_on_the_morning_nyse_failed(monkeypatch):
    market = _market({"DOWN": _with(_calm(), AT, opened=95.0)})
    assert af.at_the_open(market, _month(market, dollars=99_000), J, 3.0) == []
    assert af.at_the_open(market, _month(market), J, 3.0, {"DOWN"}) == []
    monkeypatch.setattr(af, "LEFT_OUT", (DAYS[AT],))
    assert af.at_the_open(market, _month(market), J, 3.0) == []


def test_the_close_is_taken_the_other_side_of_until_the_next_open(monkeypatch):
    o, c = _calm(0.0)
    c[AT], o[AT + 1] = 96.0, 99.0
    up = _calm(0.0)
    up[1][AT], up[0][AT + 1] = 104.0, 103.0
    market = _market({"DOWN": (o, c), "UP": up})
    month = _month(market)
    late, finish = np.array([100.0, 100.0]), np.array([0.01, 0.01])
    down, over = af.at_the_close(market, month, J, 3.0, late, finish)
    assert (down.symbol, down.side, over.symbol, over.side) == ("DOWN", 1, "UP", -1)
    assert down.gross == pytest.approx(99 / 96 - 1)
    assert over.gross == pytest.approx(1 - 103 / 104)
    nights = (DAYS[AT + 1] - DAYS[AT]).days
    spy = month.prices.close["SPY"][J]
    for fill, price in ((down, 96.0), (over, 104.0)):  # SPY is what's short behind a bought stock
        assert fill.cost - af._fees(price, spy) == pytest.approx(af.BORROW * nights / 365)
    # Nothing on a half day, or the evening before the morning NYSE's auctions failed.
    monkeypatch.setattr(af, "LEFT_OUT", (DAYS[AT + 1],))
    assert af.at_the_close(market, month, J, 3.0, late, finish) == []
    monkeypatch.setattr(af, "LEFT_OUT", ())
    monkeypatch.setattr(af.history, "early_close", lambda d: d == DAYS[AT])
    assert af.at_the_close(market, month, J, 3.0, late, finish) == []


def test_the_auctions_own_miss_is_never_waited_for_too_close():
    o, c = _calm(0.0)
    c[AT] = 99.85  # 0.15% under its last trade before 4:00
    market = _market({"DOWN": (o, c)})
    month, last = _month(market), np.array([100.0])

    def fills(usual: float) -> int:
        return len(af.at_the_close(market, month, J, 2.0, last, np.array([usual]), af.LEAST_AWAY))

    assert fills(0.0001) == 1  # two usual misses are 0.02%, so the limit waits at 0.10%
    assert fills(0.0007) == 1 and fills(0.0008) == 0  # 0.14%, 0.16%
    assert fills(math.nan) == 0  # nothing known of its misses: no order
    c[AT] = 99.95
    market = _market({"DOWN": (o, c)})
    month = _month(market)
    assert fills(0.0001) == 0


def test_the_second_rounds_bar_counts_the_first():
    assert (af.tried(1), af.tried(2)) == (8, 11)
    assert set(af.ROUNDS[1]) | set(af.ROUNDS[2]) == set(af.VERSIONS)


def test_a_days_money_is_split_with_no_fill_getting_much():
    fill = af.Fill(DAYS[0], "A", 1, 0.02, 0.001)
    assert af.day_result([]) == 0
    assert af.day_result([fill]) == pytest.approx(0.019 * 1e4 / 20)  # a twentieth, no more
    assert af.day_result([fill] * 40) == pytest.approx(0.019 * 1e4)
    assert af.day_result([fill] * 40, net=False) == pytest.approx(0.02 * 1e4)


def test_a_print_outside_the_days_range_fills_nothing(tmp_path):
    market = _market({"ODD": _with(_calm(), AT, opened=99.0)})
    stocks = market.stocks
    reach = MARCH + [MARCH[-1] + 1]
    opened = np.array([stocks.raw.open[0, reach], np.full(len(reach), 400.0)], dtype=float)
    closed = np.array([stocks.raw.close[0, reach], np.full(len(reach), 400.0)], dtype=float)
    opened[0, J] = 50.0  # the day's low was 99
    path = af._month_file(tmp_path, "auctions", (2023, 3))
    path.parent.mkdir(parents=True)
    dollars = np.full(opened.shape, 1e6)
    np.savez(path, symbols=np.array(["ODD", "SPY"]), days=np.array([str(DAYS[c]) for c in reach]),
             open=opened, open_dollars=dollars, close=closed, close_dollars=dollars)  # fmt: skip
    month = af.load_month(tmp_path, stocks, 2)
    assert month.names == ["ODD"] and month.prices.open["ODD"][J] == 99.0
    assert month.open_dollars[0, J] == 0 and month.close_dollars[0, J] == 1e6
    assert af.at_the_open(market, month, J, 1.0) == []


def test_news_is_a_story_about_one_stock_since_the_last_close(tmp_path):
    folder = tmp_path / "history" / "news-stocks"
    folder.mkdir(parents=True)
    stories = {
        "2023-03-08": [("2023-03-08T20:59:00Z", ["EARLY"]), ("2023-03-08T21:01:00Z", ["FB"])],
        "2023-03-09": [("2023-03-09T14:21:00Z", ["JUST"]), ("2023-03-09T14:23:00Z", ["LATE"]),
                       ("2023-03-09T12:00:00Z", ["A", "B"])],
    }  # fmt: skip
    for day, rows in stories.items():
        with gzip.open(folder / f"{day}.jsonl.gz", "wt") as f:
            for at, symbols in rows:
                f.write(json.dumps({"created_at": at, "symbols": symbols}) + "\n")
    got = af.with_news(tmp_path, [(date(2023, 3, 8), date(2023, 3, 9))], {"FB": "META"})
    assert got == {date(2023, 3, 9): {"META", "JUST"}}


def test_after_a_half_day_the_news_counts_from_one_oclock(tmp_path):
    folder = tmp_path / "history" / "news-stocks"
    folder.mkdir(parents=True)
    friday, monday = date(2023, 11, 24), date(2023, 11, 27)
    with gzip.open(folder / f"{friday}.jsonl.gz", "wt") as f:
        for at, symbol in (("17:59", "BEFORE"), ("18:01", "AFTER")):  # 12:59 and 1:01 PM
            story = {"created_at": f"2023-11-24T{at}:00Z", "symbols": [symbol]}
            f.write(json.dumps(story) + "\n")
    assert af.with_news(tmp_path, [(friday, monday)], {}) == {monday: {"AFTER"}}


def test_the_auctions_and_the_late_prices_are_kept_a_month_at_a_time(tmp_path, monkeypatch):
    monkeypatch.setattr(nd, "STOCKS", 1)
    market = _market({"A": _calm(), "B": _calm()})
    market.stocks.raw.volume[1] = 1  # B is hardly traded: never among them
    asked = []

    def get(url, keys):
        asked.append(url)
        if "auctions" in url:
            one = {"d": str(DAYS[AT]), "o": [{"p": 95.0, "s": 2000}], "c": [{"p": 97.0, "s": 5000}]}
            return {"auctions": {"A": [one]}}
        return {"bars": {"A": [{"t": "x", "c": 96.0}, {"t": "y", "c": 96.5}]}}

    for _ in range(2):  # the second time it's all there
        af.fetch_auctions(tmp_path, market.stocks, 2, ("k", "s"), get)
        af.fetch_late(tmp_path, market.stocks, 2, ("k", "s"), get)
    assert len(asked) == 1 + len(MARCH)
    assert "B" not in "".join(asked[0].split("symbols=")[1].split("&")[0])
    with np.load(af._month_file(tmp_path, "auctions", (2023, 3))) as f:
        assert [str(s) for s in f["symbols"]] == ["A", "SPY"]
        assert f["open"][0, J] == 95 and f["close_dollars"][0, J] == 97 * 5000
    late = af.Late(tmp_path, market.stocks, [2])
    assert late.price[0, AT] == 96.5 and np.isnan(late.price[1, AT])
    assert np.isnan(af.Late(tmp_path, market.stocks, [2], "last").price).all()  # kept apart
    asked.clear()
    af.fetch_late(tmp_path, market.stocks, 2, ("k", "s"), get, "last")
    assert len(asked) == len(MARCH)
    assert "T20%3A55%3A00Z" in asked[0] and "T20%3A59%3A59Z" in asked[0]  # 3:55 to 4:00 in UTC
    assert af.Late(tmp_path, market.stocks, [2], "last").price[0, AT] == 96.5


def test_only_the_best_version_of_each_auction_goes_on():
    found = {v: {"passes": True, "t": k} for k, v in enumerate(af.VERSIONS)}
    assert af.finalists(found) == ["open, 3, no news", "miss, 5"]  # one at the close, not two
    found = {v: {"passes": v == "open, 1", "t": 3.0} for v in af.VERSIONS}
    assert af.finalists(found) == ["open, 1"]


def test_the_check_runs_once_and_locks_what_it_was_made_from(tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="explore"):
        af.check(tmp_path)
    af._keep(tmp_path, "explore.json", {"finalists": [], "versions": {}})
    with pytest.raises(SystemExit, match="explore 2"):
        af.check(tmp_path)
    af._keep(tmp_path, "explore-2.json", {"finalists": [], "versions": {}})
    assert af.check(tmp_path)["finalists"] == []  # nothing is read: there are no prices here
    with pytest.raises(SystemExit, match="once"):
        af.check(tmp_path)
    with pytest.raises(SystemExit, match="stays as it was"):
        af.explore(tmp_path)
    monkeypatch.setattr("sys.argv", ["auction_fade", "--data", str(tmp_path), "--fetch", "check"])
    with pytest.raises(SystemExit, match="stays as it was"):
        af.main()


def test_a_version_is_judged_by_its_days():
    fill = af.Fill(DAYS[0], "A", 1, 0.02, 0.001)
    short = af.Fill(DAYS[0], "B", -1, -0.01, 0.001)
    days = DAYS[:20]
    fills = {d: [fill, short] * (k % 3 + 1) for k, d in enumerate(days)} | {DAYS[20]: []}
    found = af.judged(fills, [(DAYS[0], DAYS[9]), (DAYS[10], DAYS[20])], 2.0)
    assert found["n"] == 21 and found["described"]["days without a fill"] == 1
    assert found["described"]["buys, before costs"]["a fill"] == pytest.approx(200)
    assert found["described"]["shorts, before costs"]["a fill"] == pytest.approx(-100)
    assert "passes" in found and "passes" not in found["described"]["before costs"]
