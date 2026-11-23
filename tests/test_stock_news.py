"""A stock's own news (stock_news.py, docs/STOCK-NEWS.md)."""

import gzip
import json
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pytest

from spy0dte import in_play
from spy0dte import stock_news as sn
from spy0dte.models import ET

DAY = date(2024, 3, 12)  # a Tuesday


def _utc(hour: int, minute: int, second: int = 0, day: date = DAY) -> str:
    t = datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=ET)
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_the_versions_and_the_bar():
    assert len(sn.versions()) == 64 == sn.TRIED
    assert sn.name_of(("follow", "overnight", "earnings", "2:1")) == "follow overnight earnings 2:1"


@pytest.mark.parametrize(
    "headline, kind",
    [
        ("MINISO Q2 Adj. EPS $0.30 Beats $0.27 Estimate, Sales $541.04M Beat", "earnings"),
        ("Acme Raises FY24 Guidance", "guidance"),
        ("KeyBanc Maintains Overweight on Oracle, Raises Price Target to $82", "rating"),
        ("Goldman Sachs Upgrades Boeing to Buy", "rating"),
        ("FDA Approves Acme's Drug For Migraine", "health"),
        ("Acme To Acquire Widget Co For $2B", "deal"),
        ("Acme Prices $300M Public Offering", "offering"),
        ("Acme CEO Steps Down", "other"),  # "steps" isn't EPS
    ],
)
def test_the_kind_of_news_from_its_headline(headline, kind):
    assert sn.kind_of(headline) == kind


def _daily(days: list[date], rows: dict[str, tuple[float, float]]) -> in_play.Daily:
    """Each symbol at (close, volume) every day, its range a dollar."""
    symbols = sorted(rows)
    shape = (len(symbols), len(days))
    close = np.array([[rows[s][0]] * len(days) for s in symbols], dtype=np.float32)
    volume = np.array([[rows[s][1]] * len(days) for s in symbols], dtype=np.float32)
    assert close.shape == shape
    return in_play.Daily(symbols, days, close, close + 0.5, close - 0.5, close, volume)


def _sessions_before(day: date, n: int) -> list[date]:
    found, d = [], day
    while len(found) < n:
        d -= timedelta(days=1)
        if sn.holidays.is_trading_day(d):
            found.append(d)
    return sorted(found)


def test_the_stocks_come_from_the_sessions_before():
    days = _sessions_before(DAY, 25) + [DAY]
    daily = _daily(days, {"A": (50, 2e6), "CHEAP": (8, 5e6), "QUIET": (50, 5e5), "GAP": (50, 2e6)})
    daily.close[daily.symbols.index("GAP"), -5] = np.nan  # a session it didn't trade
    daily.volume[daily.symbols.index("A"), -1] = 0  # today's own volume isn't known yet
    found = sn.universe(daily, DAY)
    assert set(found) == {"A"}
    assert found["A"].close == 50 and found["A"].atr == pytest.approx(1.0)


def _story(symbols, hour, minute, headline="Acme News", day=DAY, sid=1):
    return {"id": sid, "created_at": _utc(hour, minute, day=day), "headline": headline,
            "symbols": symbols}  # fmt: skip


def test_each_stock_has_its_first_moment_of_the_day():
    stocks = {s: sn.Stock(50, 1) for s in ("A", "B", "E", "F", "G")}
    before = sn.holidays.previous_trading_day(DAY)
    stories = [
        _story(["A"], 10, 0, "Acme Q4 EPS Beats"),
        _story(["A"], 17, 30, "Acme Upgraded", day=before),  # overnight: A's moment
        _story(["B"], 11, 0),
        _story(["B"], 10, 0, "Acme To Acquire Bolt"),  # B's first in the session
        _story(["B", "A"], 9, 50),  # two stocks: nobody's own news
        _story(["D"], 10, 0),  # not one of the stocks
        _story(["E"], 15, 0),  # after 2:50 PM
        _story(["F"], 9, 27),  # after 9:25, before the open
        _story(["G"], 15, 30, day=before),  # before the close the session before
    ]
    found = sn.moments(DAY, stocks, stories)
    assert [(m.symbol, m.moment, m.kind) for m in found] == [
        ("A", "overnight", "rating"),
        ("B", "session", "deal"),
    ]
    assert found[0].decided() == sn.OVERNIGHT_DECIDED == 5


def test_a_story_is_decided_on_the_first_whole_minute_five_minutes_after_it():
    def decided(hour, minute, second):
        published = datetime(2024, 3, 12, hour, minute, second, tzinfo=ET)
        return sn.Moment("A", "session", published, "other", "", None).decided()

    assert decided(10, 0, 0) == 35  # usable at 10:05
    assert decided(10, 0, 30) == 36  # usable at 10:05:30: decided at 10:06


def _jolted() -> list:
    """390 candles, each (open, high, low, close): flat at 100 until 10:00, when the stock
    jumps to 101 and stays there."""
    return [(100, 100, 100, 100)] * 30 + [(100, 101, 100, 101)] + [(101, 101, 101, 101)] * 359


def _session_jolt(candles, hour=10, minute=0, atr=2.0):
    published = datetime(2024, 3, 12, hour, minute, tzinfo=ET)
    m = sn.Moment("ABC", "session", published, "other", "", None)
    return sn.jolt_of(m, sn.Stock(99, atr), candles)


def test_a_jolt_is_the_move_from_the_story_to_the_decision():
    # The story at 10:00 (minute 30); the price then is 9:59's close, 100. By 10:05 it's 101.
    candles = _jolted()
    j = _session_jolt(candles)
    assert (j.decided, j.at_news, j.price, j.move) == (35, 100, 101, 1)
    assert sn.is_jolt(j) and j.size == 0.5
    assert not sn.is_jolt(_session_jolt(candles, atr=5.0))  # a fifth of a 5-dollar ATR
    overnight = sn.Moment("ABC", "overnight", datetime(2024, 3, 12, 7, tzinfo=ET), "other", "", 1)
    j = sn.jolt_of(overnight, sn.Stock(95, 8), candles)
    assert (j.at_news, j.price, j.size) == (95, 100, 0.625)  # the close before, at 9:35


def _quotes(bid: float, ask: float, changes: dict[int, tuple[float, float]] | None = None):
    b = np.full(sn.MINUTES, round(bid * 100), dtype=np.int32)
    a = np.full(sn.MINUTES, round(ask * 100), dtype=np.int32)
    for k, (kb, ka) in (changes or {}).items():
        b[k], a[k] = round(kb * 100), round(ka * 100)
    return b, a


def test_a_followed_jolt_trades_the_call_to_its_target():
    candles = _jolted()
    candles[40] = (101, 103.2, 101, 103)  # 2R above 101: the target
    j = _session_jolt(candles)
    quotes = {
        "ABC240315C00101000": _quotes(1.95, 2.05, {36: (1.98, 2.10), 41: (3.00, 3.10)}),
        "ABC240315C00105000": _quotes(0.50, 0.55),
        "ABC240315P00101000": _quotes(1.90, 2.00),
    }
    done = sn.trade(j, "follow", 2.0, candles, quotes)
    assert done["option"] == "ABC240315C00101000" and done["how"] == "target" and done["out"] == 41
    assert done["paid"] == 2.10  # the worse ask of 10:05's and 10:06's
    assert done["contracts"] == 4  # $1,000 at $210 a contract
    assert done["sold"] == 1.95  # the worse bid of 10:11's and 10:12's
    fees = 4 * 1.0 + 2 * 4 * sn_fee_per_contract() + 4 * 0.00329
    assert done["pnl"] == round((1.95 - 2.10) * 400 - fees, 2)
    held = sn.trade(j, "follow", None, candles, quotes)
    assert held["how"] == "3:55" and held["out"] == sn.OUT_AT
    faded = sn.trade(j, "fade", None, candles, quotes)
    assert faded["option"] == "ABC240315P00101000" and faded["how"] == "stop"  # 103: 102's past


def sn_fee_per_contract() -> float:
    from spy0dte.the_one import PER_CONTRACT

    return PER_CONTRACT


def test_no_trade_on_a_wide_spread_and_an_exit_unquoted_waits_for_a_quote():
    candles = _jolted()
    candles[50] = (101, 101, 99.5, 99.5)  # back past 100: the stop
    j = _session_jolt(candles)
    wide = {"ABC240315C00101000": _quotes(1.80, 2.20)}
    assert sn.trade(j, "follow", None, candles, wide) is None
    b, a = _quotes(1.95, 2.05)
    b[51:60], a[51:60] = -1, -1
    done = sn.trade(j, "follow", None, candles, {"ABC240315C00101000": (b, a)})
    assert (done["how"], done["out"], done["sold"]) == ("stop", 51, 1.95)
    b[51:], a[51:] = -1, -1
    assert sn.trade(j, "follow", None, candles, {"ABC240315C00101000": (b, a)})["sold"] == 0.0


def test_option_quotes_keep_the_strikes_around_the_days_range():
    rows = ["symbol,expiration,strike,right,timestamp,bid,ask"]
    for strike in range(80, 125, 5):
        rows.append(f'"ABC","2024-03-15",{strike}.000,"CALL",2024-03-12T09:30:00.000,0.0,0.0')
        rows.append(f'"ABC","2024-03-15",{strike}.000,"CALL",2024-03-12T09:31:00.000,1.0,1.1')
    found = sn.option_quotes("ABC", DAY, date(2024, 3, 15), 99, 101,
                             get=lambda path, params: "\n".join(rows))  # fmt: skip
    strikes = sorted(int(o[-8:]) // 1000 for o in found)
    assert strikes == [85, 90, 95, 100, 105, 110, 115]  # 100 is in the range, three each side
    bid, ask = found["ABC240315C00100000"]
    assert (bid[0], ask[0], bid[1], ask[1]) == (-1, -1, 100, 110)


def test_the_nearest_expiration_after_the_day():
    listed = ["2024-03-12", "2024-03-15", "2024-04-19"]
    assert sn.expiration_for(listed, DAY) == date(2024, 3, 15)
    assert sn.expiration_for(["2024-06-21"], DAY) is None  # more than 45 days out


def test_a_days_news_is_kept_whole(tmp_path):
    pages = [
        {"news": [{"id": 1, "created_at": "x", "symbols": ["A"], "content": "no"}],
         "next_page_token": "t"},
        {"news": [{"id": 2, "created_at": "y", "symbols": []}], "next_page_token": None},
    ]  # fmt: skip
    asked = []

    def get(url, keys):
        asked.append(url)
        return pages[len(asked) - 1]

    assert sn.fetch_news_day(tmp_path, DAY, ("k", "s"), get) == 2
    assert "page_token=t" in asked[1] and "symbols" not in asked[0]  # every stock's
    kept = sn.load_news(tmp_path, DAY)
    assert [s["id"] for s in kept] == [1, 2] and "content" not in kept[0]
    with gzip.open(sn._news_path(tmp_path, DAY), "rt") as f:
        assert json.loads(f.readline())["symbols"] == ["A"]


def _day(trades):
    return {"day": "x", "moments": [], "trades": trades}


def _t(pnl, kind="earnings", rule="follow", moment="session", exit_name="held"):
    return {"rule": rule, "moment": moment, "kind": kind, "exit": exit_name, "pnl": pnl,
            "back": pnl / 1000}  # fmt: skip


def test_judged_by_day_with_enough_trades():
    days = [_day([_t(30.0 + k % 3), _t(-5.0 - k % 2, kind="rating")]) for k in range(40)]
    found = sn.judge(days, 64)
    rows = {r["name"]: r for r in found["versions"]}
    assert rows["follow session earnings held"]["makes money"]
    assert rows["follow session all held"]["net"] == 1000 + 39 - 20
    assert not rows["follow session rating held"]["makes money"]
    few = sn.judge([_day([_t(30.0)]) for _ in range(20)], 64)
    assert few["finalists"] == []  # 20 trades: too few to say


def test_the_check_waits_for_its_data_runs_once_and_describes_2025_on(tmp_path, monkeypatch):
    (tmp_path / sn.FOLDER).mkdir(parents=True)
    (tmp_path / sn.EXPLORE_FILE).write_text(json.dumps({"finalists": []}))
    lacking = [["2025-01-02"] * 10]

    def days(data_dir, first, last, log=print):
        return [_day([_t(5.0 + first.year % 3)]) for _ in range(100)], lacking[0]

    monkeypatch.setattr(sn, "_days", days)
    with pytest.raises(SystemExit, match="fetch them first"):
        sn.check(tmp_path)  # 10 of 110 sessions without their data: not yet
    assert not (tmp_path / sn.CHECK_FILE).exists()
    lacking[0] = []
    found = sn.check(tmp_path)
    assert found["passed"] == [] and found["judged"] is None  # no finalists: none judged
    rows = {r["name"]: r for r in found["described"]["versions"]}
    assert rows["follow session earnings held"]["trades"] == 100  # every version described
    assert found["every_day"]["days"] == 300 and "described" in found["after"]
    with pytest.raises(SystemExit):
        sn.check(tmp_path)
    with pytest.raises(SystemExit):
        sn.holdout(tmp_path)  # nothing passed: the years kept apart stay unseen


# --- the second round: shares, and the biggest stocks' options ---


def test_the_second_rounds_versions_and_bar():
    assert len(sn.more_versions()) == 80 and sn.MORE_TRIED == 144
    assert sum(f == "biggest" for f, _ in sn.more_versions()) == 16


def test_a_share_trade_long_and_short():
    from spy0dte.the_one import share_fee

    candles = _jolted()
    candles[40] = (101, 103.2, 101, 103)  # 2R above 101: the target
    candles[41], candles[42] = (103, 103, 103, 103), (102.5, 102.5, 102.5, 102.5)
    j = _session_jolt(candles)  # decided at 10:05 (minute 35), at 101, up a dollar
    done = sn.share_trade(j, "follow", 2.0, candles)
    assert done["side"] == "long" and done["how"] == "target" and done["out"] == 41
    assert done["opened"] == round(101 + 0.101, 4)  # the worse open of two, 0.1% worse
    assert done["shares"] == 98  # $10,000 at 101.101
    assert done["closed"] == round(102.5 - 0.1025, 4)  # the worse open of 10:11's and 10:12's
    sold = 102.3975 * 98
    assert done["pnl"] == round((102.3975 - 101.101) * 98 - share_fee(sold, 98), 2)
    faded = sn.share_trade(j, "fade", None, candles)
    assert faded["side"] == "short" and faded["how"] == "stop" and faded["out"] == 41  # 103 > 102
    entry, shares = 101 - 0.101, 99  # sold short at the worse open, slipped
    assert (faded["opened"], faded["shares"]) == (round(entry, 4), shares)
    bought = 103 + 0.103  # bought back at the worse of 103 and 102.5: 103
    assert faded["pnl"] == round((entry - bought) * shares - share_fee(entry * shares, shares), 2)
    assert faded["back"] < 0
    held = sn.share_trade(_session_jolt(_jolted()), "follow", None, _jolted())
    assert held["how"] == "3:55" and held["out"] == sn.OUT_AT and held["pnl"] < 0  # the slips


def test_the_biggest_are_by_dollars_traded_before_the_day(monkeypatch):
    monkeypatch.setattr(sn, "BIGGEST", 2)
    days = _sessions_before(DAY, 30)
    daily = _daily(days + [DAY], {"A": (20, 5e6), "B": (100, 2e6), "C": (50, 1e6), "D": (500, 1e6)})
    stocks = {s: sn.Stock(1, 1) for s in "ABC"}  # D isn't one of the day's stocks
    assert sn.biggest(daily, DAY, stocks) == {"B", "A"}  # $200M and $100M a day, not C's $50M


def test_the_second_round_judges_its_families_apart():
    def t(pnl, family):
        return _t(pnl) | {"family": family}

    days = [_day([t(30.0 + k % 3, "shares"), t(-5.0 - k % 2, "biggest")]) for k in range(40)]
    found = sn.judge(days, sn.MORE_TRIED, chosen=sn.more_versions())
    rows = {r["name"]: r for r in found["versions"]}
    assert rows["shares follow session earnings held"]["makes money"]
    assert rows["biggest follow session earnings held"]["net"] < 0
    assert rows["shares follow session all held"]["trades"] == 40
    assert "follow session earnings held" not in rows  # the first round's aren't in it
    assert sn.judge(days, 64)["versions"][0]["trades"] == 0  # nor this round's in the first's


def test_the_second_rounds_check_waits_runs_once_and_describes(tmp_path, monkeypatch):
    (tmp_path / sn.FOLDER).mkdir(parents=True)
    (tmp_path / sn.MORE_EXPLORE_FILE).write_text(json.dumps({"finalists": []}))
    lacking = [["2025-01-02"] * 10]
    shares = _t(5.0) | {"family": "shares", "side": "long"}

    def days(data_dir, first, last, log=print, of=None):
        assert of is sn.day_more
        return [_day([shares]) for _ in range(100)], lacking[0]

    monkeypatch.setattr(sn, "_days", days)
    with pytest.raises(SystemExit, match="fetch them first"):
        sn.check_more(tmp_path)
    lacking[0] = []
    found = sn.check_more(tmp_path)
    assert found["passed"] == [] and found["judged"] is None
    assert found["every_day"]["days"] == 300
    assert found["described"]["described"]["shares session earnings"]["long_trades"] == 100
    with pytest.raises(SystemExit):
        sn.check_more(tmp_path)
    with pytest.raises(SystemExit):
        sn.holdout_more(tmp_path)


def test_a_days_share_trades_are_found_by_their_versions(tmp_path, monkeypatch):
    candles = _jolted()
    published = datetime(2024, 3, 12, 10, 0, tzinfo=ET)
    m = sn.Moment("ABC", "session", published, "earnings", "", None)
    monkeypatch.setattr(sn, "day_moments", lambda d, daily, day: [m])
    monkeypatch.setattr(sn, "load_minutes", lambda d, day: {"ABC": candles})
    monkeypatch.setattr(sn, "load_options", lambda d, day: (set(), {}))
    monkeypatch.setattr(sn, "universe", lambda daily, day: {"ABC": sn.Stock(99, 2.0)})
    monkeypatch.setattr(sn, "biggest", lambda daily, day, stocks: set())
    d = sn.day_more(tmp_path, None, DAY)
    assert len(d["trades"]) == 4 and {t["exit"] for t in d["trades"]} == {"held", "2:1"}
    rows = {
        r["name"]: r for r in sn.judge([d], sn.MORE_TRIED, chosen=sn.more_versions())["versions"]
    }
    assert rows["shares follow session earnings held"]["trades"] == 1
    assert rows["shares fade session all 2:1"]["trades"] == 1
