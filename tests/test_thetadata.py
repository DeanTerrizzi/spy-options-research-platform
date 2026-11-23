"""ThetaData's prices, checked against the bot's own recordings (thetadata.py). No network:
the terminal's answers are made up."""

import urllib.error
from datetime import date, datetime, timedelta

import numpy as np
import pytest

from spy0dte import thetadata
from spy0dte.models import ET

DAY = date(2026, 10, 28)
HEADER = (
    "symbol,expiration,strike,right,created,last_trade,open,high,low,close,volume,count,"
    "bid_size,bid_exchange,bid,bid_condition,ask_size,ask_exchange,ask,ask_condition\n"
)


def _row(expiration, strike, right, bid, ask):
    return (f"SPY,{expiration},{strike},{right},2026-10-28T17:15:00,,1,1,1,1,10,5,"
            f"10,1,{bid},0,10,1,{ask},0\n")  # fmt: skip


def test_its_fields_become_the_bots_symbols():
    assert thetadata.symbol_of("SPY", "2026-10-29", "call", "769.000") == "SPY261029C00769000"
    assert thetadata.symbol_of("SPY", "20261106", "P", "757.5") == "SPY261106P00757500"
    assert thetadata.symbol_of("SPY", "20261106", "PUT", "757500") == "SPY261106P00757500"


def test_its_end_of_day_quotes_are_set_against_the_bots_last_ones(tmp_path):
    (tmp_path / "quotes").mkdir()
    (tmp_path / "quotes" / f"{DAY}.csv").write_text(
        "ts,symbol,bid,ask\n"
        "2026-10-28T19:00:00+00:00,SPY261028C00770000,1.00,1.05\n"
        "2026-10-28T19:59:58+00:00,SPY261028C00770000,2.10,2.12\n"  # 3:59:58 PM: the last
        "2026-10-28T20:00:05+00:00,SPY261028C00770000,9.00,9.50\n"  # after the close: not
        "2026-10-28T19:59:59+00:00,SPY261028P00770000,0.01,0.02\n"
        "2026-10-28T19:59:59+00:00,SPY261028P00760000,0.01,0.02\n"  # not in ThetaData's
        "2026-10-28T19:59:59+00:00,SPY,770.10,770.11\n"  # SPY itself
    )  # fmt: skip
    (tmp_path / "swing").mkdir()
    (tmp_path / "swing" / f"{DAY}.csv").write_text(
        "ts,symbol,bid,ask,iv,delta,gamma,theta,vega,theo,volume,open_interest\n"
        "2026-10-28T19:55:00+00:00,SPY261106C00757000,16.64,18.25,0.18,0.7,0.01,-0.4,0.4,18,,97\n"
    )  # fmt: skip
    asked = []

    def get(path, params):
        asked.append((path, params["expiration"], params["start_date"]))
        if params["expiration"] == "20261028":
            return HEADER + _row("2026-10-28", "770.000", "call", 2.10, 2.13) + _row(
                "2026-10-28", "770.000", "put", 0.01, 0.02)  # fmt: skip
        return HEADER + _row("2026-11-06", "757.000", "call", 16.20, 17.90)

    found = thetadata.check(tmp_path, [DAY], get)
    assert asked == [("/v3/option/history/eod", "20261028", "20261028"),
                     ("/v3/option/history/eod", "20261106", "20261028")]  # fmt: skip
    same, later = found["same day"], found["later"]
    assert same["options"] == 2 and same["missing"] == 1
    assert same["same"] == 1.0 and same["median"] == 0.0  # the ask a cent off counts as the same
    assert later["options"] == 1 and later["close"] == 0.0  # it quoted on to 4:15
    said = thetadata.format_check(found)
    assert "Same-day options (theirs is the last quote at 4:15 PM" in said
    assert "1 of the bot's weren't in ThetaData's" in said


MINUTE_HEADER = (
    "symbol,expiration,strike,right,timestamp,bid_size,bid_exchange,bid,bid_condition,"
    "ask_size,ask_exchange,ask,ask_condition\n"
)


def _minute(strike, right, clock, bid, ask, day="2026-10-28"):
    return (f"SPY,{day},{strike},{right},{day}T{clock}:00.000,5,1,{bid},0,"
            f"7,1,{ask},0\n")  # fmt: skip


def test_its_minute_quote_is_the_one_at_that_clock_time():
    text = MINUTE_HEADER + _minute("770.000", "CALL", "09:31", 2.10, 2.12)

    def get(path, params):
        assert path == "/v3/option/history/quote" and params["interval"] == "1m"
        assert params["strike"] == "*" and params["right"] == "both"
        return text

    found = thetadata.minute_quotes(DAY, DAY, get)
    at = datetime(2026, 10, 28, 9, 31, tzinfo=ET).timestamp()
    assert found == {"SPY261028C00770000": {at: (2.10, 2.12, 5, 7)}}


def _recorded(tmp_path, day, rows):
    (tmp_path / "quotes").mkdir(exist_ok=True)
    (tmp_path / "quotes" / f"{day}.csv").write_text("ts,symbol,bid,ask\n" + "".join(rows))


def test_the_minute_check_sets_theirs_against_the_bots_a_second_later(tmp_path):
    late_day = date(2026, 10, 27)
    # 9:31 is 13:31 UTC. The bot's quote a moment after ThetaData's minute is the one compared.
    _recorded(tmp_path, DAY, [
        "2026-10-28T13:30:40+00:00,SPY261028C00770000,1.00,1.02\n",  # before: not this one
        "2026-10-28T13:31:00.6+00:00,SPY261028C00770000,2.10,2.12\n",  # 0.6 s after: this one
        "2026-10-28T13:31:05+00:00,SPY261028C00770000,3.00,3.02\n",  # too late to count
        "2026-10-28T13:31:00.5+00:00,SPY261028P00770000,1.00,1.10\n",
        "2026-10-28T13:31:00+00:00,SPY261028P00760000,0.01,0.02\n",  # not in ThetaData's
        "2026-10-28T13:31:00+00:00,SPY,770.10,770.11\n",
    ])  # fmt: skip
    _recorded(tmp_path, late_day, ["2026-10-27T13:31:00.5+00:00,SPY261027C00770000,9.00,9.10\n"])

    def get(path, params):
        if params["date"] == "20261027":
            return MINUTE_HEADER + _minute("770.000", "CALL", "09:31", 2.00, 2.10, "2026-10-27")
        return (MINUTE_HEADER + _minute("770.000", "CALL", "09:31", 2.10, 2.12)
                + _minute("770.000", "PUT", "09:31", 1.00, 1.14))  # fmt: skip

    found = thetadata.check_minutes(tmp_path, [late_day, DAY], get,
                                    late=lambda _, d: d == late_day)  # fmt: skip
    a = found["all"]
    assert a["minutes"] == 2 and a["same"] == 0.5 and a["close"] == 1.0
    assert a["spread_lean"] == 0.02 and a["mid_lean"] == 0.01  # the put's ask 4 cents up
    assert found["late"]["minutes"] == 1 and found["days"][str(late_day)]["group"] == "late"
    assert found["missing"] == 1
    assert not found["matches"]  # leaning by more than half a cent
    said = thetadata.format_minutes(found)
    assert "Left apart, the bot's own feed came late: 2026-10-27" in said
    assert "doesn't match" in said


def test_nothing_is_fetched_before_the_minute_check_matches(tmp_path):
    asked = []
    log = []
    assert thetadata.fetch(tmp_path, get=lambda p, q: asked.append(p), log=log.append) == 0
    assert asked == [] and "run the minute check first" in log[0]


def test_each_day_keeps_the_strikes_near_spy_at_the_open(tmp_path):
    (tmp_path / thetadata.CHECK_FILE).parent.mkdir(parents=True)
    (tmp_path / thetadata.CHECK_FILE).write_text('{"matches": true}')
    listed = "symbol,expiration\nSPY,2026-10-27\nSPY,2026-10-28\nSPY,2026-10-29\nSPY,2026-11-06\n"
    asked = []

    def get(path, params):
        if path == "/v3/option/list/expirations":
            return listed
        asked.append(params["date"])
        if params["date"] == "20261029":  # a closed day it lists an expiration for
            raise urllib.error.HTTPError("url", 472, "no data", None, None)
        rows = [
            _minute("770.000", "CALL", "09:30", 5.00, 5.10),  # SPY near 770 at the open
            _minute("770.000", "PUT", "09:30", 4.90, 5.00),
            _minute("770.000", "CALL", "09:31", 5.20, 5.30),
            _minute("760.000", "CALL", "09:30", 12.0, 12.2),
            _minute("760.000", "PUT", "09:30", 0.0, 0.0),  # blank, as at 9:30 in 2020
            _minute("760.000", "PUT", "09:31", 0.50, 0.55),
            _minute("700.000", "PUT", "09:30", 0.00, 0.01),
        ]  # $70 away: not kept
        return MINUTE_HEADER + "".join(rows)

    log = []
    kept = thetadata.fetch(tmp_path, since=DAY, today=date(2026, 10, 31), get=get,
                           log=log.append)  # fmt: skip
    assert kept == 1 and asked == ["20261028", "20261029"]  # not before `since`, nor settling
    assert any("2026-10-29: ThetaData has nothing that day" in line for line in log)
    symbols, minutes, quotes = thetadata.load_minutes(tmp_path, DAY)
    assert symbols == ["SPY261028C00760000", "SPY261028C00770000", "SPY261028P00760000",
                       "SPY261028P00770000"]  # fmt: skip
    assert len(minutes) == 2
    call = symbols.index("SPY261028C00770000")
    assert quotes[call].tolist() == [[500, 510, 5, 7], [520, 530, 5, 7]]
    assert quotes[symbols.index("SPY261028P00770000"), 1].tolist() == [-1, -1, -1, -1]
    assert quotes[symbols.index("SPY261028P00760000"), 0].tolist() == [-1, -1, -1, -1]
    assert thetadata.fetch(tmp_path, since=DAY, today=date(2026, 10, 28), get=get,
                           log=log.append) == 0  # fmt: skip
    assert log[-1] == "Every day is kept already."


def test_the_evening_run_keeps_new_days_while_the_terminal_runs_and_the_plan_lasts(tmp_path):
    later = date(2026, 10, 31)
    assert "nothing to add to" in thetadata.keep_new(tmp_path, later, get=None)
    (tmp_path / thetadata.CHECK_FILE).parent.mkdir(parents=True)
    (tmp_path / thetadata.CHECK_FILE).write_text('{"matches": true}')
    (tmp_path / thetadata.FOLDER).mkdir(parents=True)
    (tmp_path / thetadata.FOLDER / "2026-10-27.npz").write_bytes(b"")

    def down(path, params):
        raise urllib.error.URLError("connection refused")

    def ended(path, params):
        raise urllib.error.HTTPError("url", 403, "subscription", None, None)

    assert "isn't running" in thetadata.keep_new(tmp_path, later, get=down)
    assert "refused (403)" in thetadata.keep_new(tmp_path, later, get=ended)
    asked = []

    def get(path, params):
        if path == "/v3/option/list/expirations":
            return "symbol,expiration\nSPY,2026-10-27\nSPY,2026-10-28\nSPY,2026-10-29\n"
        asked.append((params["date"], params["expiration"]))
        return MINUTE_HEADER + _minute("770.000", "CALL", "09:30", 5.00, 5.10) + _minute(
            "770.000", "PUT", "09:30", 4.90, 5.00)  # fmt: skip

    said = thetadata.keep_new(tmp_path, later, get=get, log=lambda line: None)
    assert said == "ThetaData's minutes: 2 new days kept, 7 of the options a few days out"
    same_day = [d for d, e in asked if d == e]
    assert same_day == ["20261028", "20261029"]  # after the latest kept, settled ones
    assert "ended" in thetadata.keep_new(tmp_path, date(2026, 12, 11), get=down)


def test_the_options_a_few_days_out_are_kept_a_day_to_a_file(tmp_path):
    (tmp_path / thetadata.CHECK_FILE).parent.mkdir(parents=True)
    (tmp_path / thetadata.CHECK_FILE).write_text('{"matches": true}')
    listed = [date(2026, 10, 28), date(2026, 10, 30), date(2026, 11, 4), date(2026, 11, 20)]
    assert thetadata.near_expirations(listed, DAY) == [date(2026, 10, 30), date(2026, 11, 4)]
    asked = []

    def get(path, params):
        if path == "/v3/option/list/expirations":
            return "symbol,expiration\n" + "".join(f"SPY,{e}\n" for e in listed)
        asked.append((params["date"], params["expiration"]))
        if params["date"] != "20261028":
            raise urllib.error.HTTPError("url", 472, "no data", None, None)
        e = f"{params['expiration'][:4]}-{params['expiration'][4:6]}-{params['expiration'][6:]}"

        def row(strike, right, clock, bid, ask):  # quoted on the 28th, expiring later
            return (f"SPY,{e},{strike},{right},2026-10-28T{clock}:00.000,5,1,{bid},0,"
                    f"7,1,{ask},0\n")  # fmt: skip

        late = "09:31" if e == "2026-11-04" else "09:30"  # each quoted at its own minutes
        return MINUTE_HEADER + "".join([row("770.000", "CALL", "09:30", 6.0, 6.1),
                                        row("770.000", "PUT", "09:30", 5.9, 6.0),
                                        row("770.000", "CALL", late, 6.2, 6.3)])  # fmt: skip

    kept = thetadata.fetch_near(tmp_path, since=date(2026, 10, 27), today=date(2026, 10, 30),
                                get=get, log=lambda line: None)  # fmt: skip
    assert kept == 2  # the 28th, and the 27th (nothing quoted: kept empty, not asked again)
    assert asked[0][0] == "20261028"  # newest first
    symbols, minutes, quotes = thetadata.load_near(tmp_path, DAY)
    assert symbols == ["SPY261030C00770000", "SPY261030P00770000",
                       "SPY261104C00770000", "SPY261104P00770000"]  # fmt: skip
    assert len(minutes) == 2  # 9:30 and 9:31, across both
    assert quotes[0, :, :2].tolist() == [[620, 630], [-1, -1]]  # its 9:30 last quote
    assert quotes[2, :, :2].tolist() == [[600, 610], [620, 630]]
    assert thetadata.load_near(tmp_path, date(2026, 10, 27))[0] == []
    assert thetadata.load_near(tmp_path, date(2026, 10, 26)) is None
    assert thetadata.fetch_near(tmp_path, since=date(2026, 10, 27), today=date(2026, 10, 30),
                                get=get, log=lambda line: None) == 0  # fmt: skip


def test_a_server_error_is_asked_again(monkeypatch):
    answers = [500, 500, "fine"]

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"fine"

    def urlopen(url, timeout):
        found = answers.pop(0)
        if found != "fine":
            raise urllib.error.HTTPError(url, found, "server error", None, None)
        return Answer()

    waits = []
    monkeypatch.setattr(thetadata.urllib.request, "urlopen", urlopen)
    assert thetadata._get("/x", {}, sleep=waits.append) == "fine"
    assert waits == [2, 4]
    answers[:] = [472]  # nothing that day: told at once, never asked again
    with pytest.raises(urllib.error.HTTPError):
        thetadata._get("/x", {}, sleep=waits.append)
    assert waits == [2, 4]


def test_volume_and_open_interest_are_kept_for_the_options_whose_quotes_are_kept(tmp_path):
    keep = ["SPY261028C00770000", "SPY261028P00770000"]
    folder = tmp_path / thetadata.FOLDER
    folder.mkdir(parents=True)
    np.savez_compressed(folder / f"{DAY}.npz", symbols=np.array(keep), minutes=np.zeros(1),
                        quotes=np.zeros((2, 1, 4), dtype=np.int32))  # fmt: skip
    asked = []

    def get(path, params):
        asked.append(path)
        if path.endswith("open_interest"):
            return ("symbol,expiration,strike,right,timestamp,open_interest\n"
                    "SPY,2026-10-28,770.000,CALL,2026-10-28T06:30:00.000,1200\n"
                    "SPY,2026-10-28,900.000,CALL,2026-10-28T06:30:00.000,5\n")  # fmt: skip
        return ("symbol,expiration,strike,right,timestamp,open,high,low,close,volume,count,vwap\n"
                "SPY,2026-10-28,770.000,CALL,2026-10-28T09:30:00.000,6,6.2,5.9,6.1,40,9,6.05\n"
                "SPY,2026-10-28,770.000,CALL,2026-10-28T09:31:00.000,0,0,0,0,0,0,0\n"
                "SPY,2026-10-28,770.000,PUT,2026-10-28T09:31:00.000,5,5,5,5,3,1,5.00\n"
                "SPY,2026-10-28,900.000,PUT,2026-10-28T09:31:00.000,1,1,1,1,8,2,1\n")  # fmt: skip

    kept = thetadata.fetch_volume(tmp_path, since=DAY, today=DAY + timedelta(days=3), get=get,
                                  log=lambda line: None)  # fmt: skip
    assert kept == 1 and sorted(set(asked)) == ["/v3/option/history/ohlc",
                                                "/v3/option/history/open_interest"]  # fmt: skip
    symbols, minutes, trades, oi = thetadata.load_volume(tmp_path, DAY)
    assert symbols == keep and len(minutes) == 2  # the 900 strike isn't one of the kept
    assert trades[0].tolist() == [[40, 9, 605, 610], [0, 0, -1, -1]]  # no trade at 9:31
    assert trades[1].tolist() == [[0, 0, -1, -1], [3, 1, 500, 500]]
    assert oi.tolist() == [1200, -1]  # the put's wasn't reported
    assert thetadata.fetch_volume(tmp_path, since=DAY, today=DAY + timedelta(days=3), get=get,
                                  log=lambda line: None) == 0  # fmt: skip


def test_the_whole_chain_is_kept_a_day_to_a_file(tmp_path):
    def get(path, params):
        assert params["expiration"] == "*"
        if path.endswith("open_interest"):
            return ("symbol,expiration,strike,right,timestamp,open_interest\n"
                    "SPY,2026-10-28,770.000,CALL,2026-10-28T06:30:00.000,1200\n"
                    "SPY,2026-11-20,700.000,PUT,2026-10-28T06:30:00.000,50\n")  # fmt: skip
        return (
            HEADER
            + _row("2026-10-28", "770.000", "CALL", 1.10, 1.12)
            + _row("2026-12-18", "800.000", "CALL", 0.40, 0.45)
        )

    kept = thetadata.fetch_chain(tmp_path, DAY, DAY + timedelta(days=1), get=get,
                                 log=lambda line: None)  # fmt: skip
    assert kept == 2  # the 28th and the 29th, both trading days
    found = thetadata.load_chain(tmp_path, DAY)
    symbols = found["symbols"].tolist()
    assert symbols == ["SPY261028C00770000", "SPY261120P00700000", "SPY261218C00800000"]
    assert found["open_interest"].tolist() == [1200, 50, -1]  # the December call's not reported
    assert found["bid"][0] == pytest.approx(1.10) and np.isnan(found["bid"][1])
    assert found["volume"].tolist() == [10, 0, 10]
    assert thetadata.fetch_chain(tmp_path, DAY, DAY + timedelta(days=1), get=get,
                                 log=lambda line: None) == 0  # fmt: skip
