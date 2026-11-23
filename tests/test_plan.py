import math
import os
from datetime import UTC, date, datetime, time, timedelta

import pytest
from conftest import CALL, PUT, TRADING_DAY, at
from fastapi.testclient import TestClient

from spy0dte.app import plan as p
from spy0dte.app import server
from spy0dte.app.server import create_app, open_legs, position
from spy0dte.market import DailyBar, save_daily
from spy0dte.models import Fill, Side
from spy0dte.overnight import Briefing, load_early, save_early
from spy0dte.paper import FillLog

FRIDAY, SATURDAY = date(2026, 10, 2), date(2026, 10, 3)
TUESDAY = date(2026, 9, 29)
PREVIOUS = date(2026, 9, 25)  # the Friday before the test trading day


def test_the_plan_is_for_today_until_the_close_then_the_next_weekday():
    assert p.session_day(at(8, 0)) == (TRADING_DAY, "premarket")
    assert p.session_day(at(9, 30)) == (TRADING_DAY, "session")
    assert p.session_day(at(16, 0)) == (TUESDAY, "next")
    assert p.session_day(at(17, 0, day=FRIDAY)) == (date(2026, 10, 5), "next")
    assert p.session_day(at(10, 0, day=SATURDAY)) == (date(2026, 10, 5), "next")


def test_the_expected_move():
    straddle = p.expected_move(650.0, 12.0, 4.2)
    assert straddle["move"] == 4.2 and "straddle" in straddle["source"]
    assert straddle["low"] == pytest.approx(645.8) and straddle["high"] == pytest.approx(654.2)
    # Before 9:45: what the straddle would cost, from VIX1D (a day's standard deviation
    # times sqrt(2/pi))
    estimate = p.expected_move(650.0, 12.0, None)
    one_sd = 650 * 0.12 / math.sqrt(252)
    assert estimate["move"] == pytest.approx(one_sd * math.sqrt(2 / math.pi), abs=0.01)
    assert "VIX1D" in estimate["source"]
    assert p.expected_move(650.0, None, None) == {}


def test_calendar_notes():
    assert p.quarter_end(date(2026, 9, 30)) and p.quarter_end(date(2026, 12, 31))
    assert p.quarter_end(date(2027, 3, 31)) and not p.quarter_end(TUESDAY)
    assert not p.quarter_end(date(2026, 8, 31))  # not a quarter's month
    names = [n["name"] for n in p.calendar_notes(date(2026, 9, 30), [])]
    assert names == ["End of the quarter", "Turn of the month"]
    assert [n["name"] for n in p.calendar_notes(date(2026, 10, 16), [])] == [
        "Monthly options expiration"
    ]


def _bars(tmp_path, day, start=(9, 30), minutes=3, price=650.0):
    path = tmp_path / "bars" / f"{day}.csv"
    path.parent.mkdir(exist_ok=True)
    rows = ["start,end,open,high,low,close,volume"]
    t = at(*start, day=day)
    for i in range(minutes * 12):
        end = t + timedelta(seconds=5)
        rows.append(f"{t.isoformat()},{end.isoformat()},{price},{price + i / 100},{price - 1},"
                    f"{price + 0.5},100")  # fmt: skip
        t = end
    path.write_text("\n".join(rows) + "\n")


def test_the_prior_day_prefers_the_full_daily_history(tmp_path):
    _bars(tmp_path, PREVIOUS, start=(13, 0))  # the bot recorded only the afternoon
    assert p.prior_day(tmp_path, TRADING_DAY)["partial"]  # as far as it recorded
    save_daily(tmp_path, "SPY", [DailyBar(PREVIOUS, 649, 655, 645, 652, 1e6)])
    prior = p.prior_day(tmp_path, TRADING_DAY)
    assert prior == {"day": str(PREVIOUS), "open": 649, "high": 655, "low": 645, "close": 652}
    assert p.prior_day(tmp_path, PREVIOUS) is None


def _premarket(tmp_path, day=TRADING_DAY):
    path = tmp_path / "premarket" / f"{day}.csv"
    path.parent.mkdir(exist_ok=True)
    rows = ["start,end,open,high,low,close,volume"]
    for i, (high, low, close) in enumerate([(651, 649.5, 650.5), (652, 650, 651.2)]):
        start = at(8, i, day=day)
        rows.append(f"{start.isoformat()},{(start + timedelta(minutes=1)).isoformat()},"
                    f"650,{high},{low},{close},500")  # fmt: skip
    path.write_text("\n".join(rows) + "\n")


def test_the_premarket_range(tmp_path):
    _premarket(tmp_path)
    pre = p.premarket(tmp_path, TRADING_DAY)
    assert (pre["high"], pre["low"], pre["last"]) == (652, 649.5, 651.2)
    assert p.premarket(tmp_path, TUESDAY) is None


def _quotes(tmp_path, rows, day=TRADING_DAY):
    path = tmp_path / "quotes" / f"{day}.csv"
    path.parent.mkdir(exist_ok=True)
    path.write_text("ts,symbol,bid,ask\n" + "".join(
        f"{t.astimezone(UTC).isoformat()},{symbol},{bid},{ask}\n" for t, symbol, bid, ask in rows
    ))  # fmt: skip
    return path


def test_the_latest_quotes_are_read_from_the_end(tmp_path):
    rows = [(at(10, 0, s), "SPY", 650 + s / 100, 650.01 + s / 100) for s in range(50)]
    rows += [(at(9, 59), CALL, 1.0, 1.02), (at(10, 1), "VIX1D", 12.5, 12.5)]
    path = _quotes(tmp_path, sorted(rows))
    found = p.latest_quotes(path, {"SPY", CALL, "VIX1D"}, chunk=400)  # grows to find them
    assert found["SPY"][:2] == (650.49, 650.5) and found[CALL][:2] == (1.0, 1.02)
    assert found["VIX1D"][0] == 12.5
    assert p.latest_quotes(tmp_path / "none.csv", {"SPY"}) == {}


def test_the_straddle_at_9_45(tmp_path):
    rows = [
        (at(9, 44), "SPY", 650.1, 650.12),
        (at(9, 44, 10), CALL, 2.0, 2.1),
        (at(9, 44, 20), PUT, 1.8, 1.9),
        (at(9, 44, 30), "SPY260928C00655000", 0.4, 0.45),  # not the nearest strike
        (at(9, 46), CALL, 9.0, 9.1),  # after 9:45: not used
    ]
    _quotes(tmp_path, rows)
    assert p.straddle_at(tmp_path, TRADING_DAY) == (3.9, pytest.approx(650.11))  # 2.05 + 1.85


def test_the_days_releases_and_the_bots_pauses(tmp_path):
    (tmp_path / "events.csv").write_text(
        "when,name,impact,forecast,previous\n"
        f"{at(8, 30).astimezone(UTC).isoformat()},CPI m/m,high,0.3%,0.2%\n"
        f"{at(10, 0).astimezone(UTC).isoformat()},ISM Services PMI,high,,\n"
        f"{at(11, 0).astimezone(UTC).isoformat()},Crude Oil Inventories,low,,\n"
    )
    events, _, loaded = p.events_of(tmp_path, TRADING_DAY)
    assert loaded and [e["name"] for e in events] == ["CPI m/m", "ISM Services PMI"]
    cpi, ism = events
    assert cpi["before_open"] and "pause_from" not in cpi  # pauses only in market hours
    assert cpi["explain"].startswith("consumer inflation")
    assert ism["pause_from"] == at(9, 55).isoformat() and ism["pause_to"] == at(10, 10).isoformat()
    assert not p.events_of(tmp_path, date(2026, 10, 5))[2]  # next week isn't loaded


def test_the_plan_shows_pauses_close_together_as_the_bot_joins_them(tmp_path):
    (tmp_path / "events.csv").write_text(
        "when,name,impact,forecast,previous\n"
        f"{at(14, 0).astimezone(UTC).isoformat()},FOMC Statement,high,,\n"
        f"{at(14, 30).astimezone(UTC).isoformat()},FOMC Press Conference,high,,\n"
    )
    statement, talk = p.events_of(tmp_path, TRADING_DAY)[0]
    assert (statement["pause_from"], statement["pause_to"]) == (at(13, 55).isoformat(),
                                                                at(14, 25).isoformat())  # fmt: skip
    assert (talk["pause_from"], talk["pause_to"]) == (at(14, 25).isoformat(),
                                                      at(14, 40).isoformat())  # fmt: skip


@pytest.fixture
def plugged_in(monkeypatch):
    monkeypatch.setattr(p, "power", lambda: {"plugged_in": True, "battery": 90})


def _status(**changes):
    return {"installed": True, "running": False, "stopped_today": False,
            "closed_today": False} | changes  # fmt: skip


def _checks(tmp_path, now, phase, status=None, briefing=None):
    picks = {"rows": [{"name": "vwap-trend"}], "stale": False, "manual": False}
    out = p.checks(tmp_path, now, now.astimezone(p.ET).date(), phase, status or _status(),
                   picks, briefing, True)  # fmt: skip
    return {c["label"]: c for c in out}


def test_readiness_before_the_open(tmp_path, plugged_in):
    checks = _checks(tmp_path, at(8, 0), "premarket")
    assert checks["Service"]["level"] == "ok" and "9:20 AM" in checks["Service"]["detail"]
    assert checks["tastytrade"]["level"] == "warn"  # no snapshot by 8 AM
    assert checks["Power"]["level"] == "ok" and "lid" in checks["Power"]["detail"]
    assert checks["Headlines"]["level"] == "warn"  # none collected
    early = {"kind": "early", "tried_at": at(8, 15).isoformat(), "error": "ConnectError: no DNS"}
    assert (
        _checks(tmp_path, at(8, 20), "premarket", briefing=early)["tastytrade"]["level"] == "warn"
    )
    worked = early | {"error": None, "made_at": at(8, 15, 20).isoformat()}
    assert _checks(tmp_path, at(8, 20), "premarket", briefing=worked)["tastytrade"]["level"] == "ok"
    stopped = _checks(tmp_path, at(8, 0), "premarket", _status(stopped_today=True))
    assert stopped["Service"]["level"] == "warn"


def test_the_weeks_calendar_is_waited_for_until_the_bot_first_starts_that_week(
    tmp_path, plugged_in
):
    def line(now, day, loaded=False):
        picks = {"rows": [{"name": "vwap-trend"}], "stale": False, "manual": False}
        found = p.checks(tmp_path, now, day, "premarket", _status(), picks, None, loaded)
        told = next(c for c in found if c["label"] == "News calendar")
        return told["level"], told["detail"]

    monday = TRADING_DAY  # the bot fetches the week's calendar when it starts, at 9:20
    sunday, wednesday = date(2026, 9, 27), date(2026, 9, 30)
    assert line(at(18, 0, day=sunday), monday) == (
        "wait",
        "Next week's releases load Monday morning",
    )
    assert line(at(5, 30), monday) == (  # Monday before the start: nothing's wrong yet
        "wait",
        "This week's releases load when the bot starts, at 9:20 AM",
    )
    assert line(at(9, 25), monday)[0] == "warn"  # it started, and they still aren't there
    assert line(at(8, 0, day=wednesday), wednesday)[0] == "warn"
    assert line(at(5, 30), monday, loaded=True)[0] == "ok"
    # A week that opens on a Tuesday (Labor Day): it's that morning's start that fetches it
    saturday, labor_day, tuesday = date(2026, 9, 5), date(2026, 9, 7), date(2026, 9, 8)
    assert line(at(12, 0, day=saturday), tuesday) == (
        "wait",
        "Next week's releases load Tuesday morning",
    )
    assert line(at(12, 0, day=labor_day), tuesday) == (
        "wait",
        "This week's releases load when the bot starts on Tuesday, at 9:20 AM",
    )
    assert line(at(8, 0, day=tuesday), tuesday)[0] == "wait"
    assert line(at(10, 0, day=tuesday), tuesday)[0] == "warn"


def test_readiness_during_the_session_watches_the_prices(tmp_path, plugged_in):
    today = datetime.now(p.ET).date()
    path = _quotes(tmp_path, [(at(10, 0, day=today), "SPY", 650, 650.01)], day=today)
    noon = datetime.combine(today, time(12, 0), p.ET).timestamp()
    os.utime(path, (noon, noon))  # saved at noon: three minutes later is still today, at any hour
    running = _status(running=True)
    fresh = datetime.fromtimestamp(path.stat().st_mtime, UTC) + timedelta(seconds=10)
    assert _checks(tmp_path, fresh, "session", running)["Live prices"]["level"] == "ok"
    stale = fresh + timedelta(minutes=3)
    assert _checks(tmp_path, stale, "session", running)["Live prices"]["level"] == "bad"
    down = _checks(tmp_path, fresh, "session")
    assert down["Service"]["level"] == "bad"


def test_the_whole_plan(tmp_path, plugged_in, monkeypatch):
    save_daily(tmp_path, "SPY", [DailyBar(PREVIOUS, 649, 655, 645, 652, 1e6)])
    _premarket(tmp_path)
    save_early(tmp_path, at(8, 15), Briefing(at(8, 15), vix1d=12.0, score=0.3, spy_last=651.2),
               None)  # fmt: skip
    client = TestClient(create_app(tmp_path))
    monkeypatch.setattr(server, "datetime", _clock(at(8, 30)))
    plan = client.get("/api/plan").json()
    assert plan["day"] == str(TRADING_DAY) and plan["phase"] == "premarket"
    assert plan["briefing"]["kind"] == "early" and plan["briefing"]["label"] == "bullish"
    levels = plan["levels"]
    assert levels["prior"]["close"] == 652 and levels["pivots"]["P"] == pytest.approx(650.67)
    assert levels["premarket"]["last"] == 651.2
    assert levels["expected"]["center"] == 651.2 and "VIX1D" in levels["expected"]["source"]
    assert plan["spot"] == 651.2  # before the bot's quotes: the pre-market's latest
    assert plan["strategies"]["rows"][0]["name"] == "vwap-trend"  # the default
    assert {c["label"] for c in plan["checks"]} >= {"Service", "tastytrade", "Strategies"}
    assert plan["risk"]["last_entry"] == "3:30 PM"


def test_a_day_gone_by_has_its_plan_as_it_stood(tmp_path, monkeypatch):
    """The Yesterday tab (and Today's page on any past day) shows the day's plan as it stood
    that morning: no checklist, the strategies the bot started with, SPY's close."""
    from spy0dte.picker import save_trading

    save_daily(tmp_path, "SPY", [DailyBar(PREVIOUS, 649, 655, 645, 652, 1e6)])
    _premarket(tmp_path)
    _bars(tmp_path, TRADING_DAY, minutes=30)
    save_early(tmp_path, at(8, 15), Briefing(at(8, 15), vix1d=12.0, score=0.3, spy_last=651.2),
               None)  # fmt: skip
    save_trading(tmp_path, TRADING_DAY, ["vwap-pullback"])
    client = TestClient(create_app(tmp_path))
    monkeypatch.setattr(server, "datetime", _clock(at(10, 0, day=TUESDAY)))
    past = client.get(f"/api/plan?day={TRADING_DAY}").json()
    assert past["day"] == str(TRADING_DAY) and past["phase"] == "past" and past["checks"] == []
    assert past["briefing"]["label"] == "bullish" and past["levels"]["prior"]["close"] == 652
    assert past["levels"]["expected"]["center"] == 650  # the day's open
    assert past["spot"] == 650.5  # where it closed
    picks = past["strategies"]
    assert [r["name"] for r in picks["rows"]] == ["vwap-pullback"] and "started" in picks["how"]
    # A day the bot didn't note gets no strategies (today's choice says nothing of it)
    assert client.get(f"/api/plan?day={PREVIOUS}").json()["strategies"]["rows"] == []
    assert client.get("/api/plan?day=2026-09-27").json() is None  # a Sunday: no plan
    assert client.get(f"/api/plan?day={TUESDAY}").status_code == 400  # hasn't gone by
    assert client.get("/api/status").json()["previous_session"] == str(TRADING_DAY)


def _clock(now):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now

    return Clock


def test_early_snapshots_keep_the_last_good_one(tmp_path):
    save_early(tmp_path, at(8, 0), Briefing(at(8, 0), futures=0.2), None)
    save_early(tmp_path, at(8, 15), None, "ConnectError: no network")
    early = load_early(tmp_path, TRADING_DAY)
    assert early.error == "ConnectError: no network" and early.tried_at == at(8, 15)
    assert early.briefing.futures == 0.2
    assert load_early(tmp_path, TUESDAY) is None


# --- open positions ---


def test_open_legs_and_their_value(tmp_path):
    fills = [
        Fill("o1", CALL, Side.BUY, 2, 1.00, 1.0, at(10, 0)),
        Fill("o2", CALL, Side.BUY, 1, 1.30, 1.0, at(10, 5)),
        Fill("o3", CALL, Side.SELL, 1, 1.50, 1.0, at(10, 10)),
        Fill("o4", PUT, Side.BUY, 1, 0.80, 1.0, at(10, 20)),
        Fill("o5", PUT, Side.SELL, 1, 0.90, 1.0, at(10, 25)),  # closed
    ]
    legs = open_legs(fills)
    assert list(legs) == [CALL] and legs[CALL]["qty"] == 2
    assert legs[CALL]["price"] == pytest.approx(1.10) and legs[CALL]["opened"] == at(10, 0)
    _quotes(tmp_path, [(at(10, 30), CALL, 1.25, 1.27)])
    pos = position(tmp_path, TRADING_DAY, fills)
    # Worth the bid: (1.25 - 1.10) x 100 x 2
    assert pos["option"] == "SPY 650 call" and pos["contracts"] == 2
    assert pos["mark"] == 2.5 and pos["pnl"] == pytest.approx(30.0)


def test_a_credit_spread_is_valued_at_what_closing_costs(tmp_path):
    short, long = PUT, "SPY260928P00648000"
    fills = [
        Fill("s", short, Side.SELL, 1, 0.80, 1.0, at(11, 0)),
        Fill("s", long, Side.BUY, 1, 0.30, 1.0, at(11, 0)),
    ]
    _quotes(tmp_path, [(at(11, 5), short, 0.60, 0.62), (at(11, 5), long, 0.20, 0.22)])
    pos = position(tmp_path, TRADING_DAY, fills)
    assert pos["entry"] == -0.5  # a $0.50 credit
    # Buying back the short at the ask, selling the long at the bid: $0.42
    assert pos["mark"] == -0.42 and pos["pnl"] == pytest.approx(8.0)
    assert pos["option"].startswith("sold SPY 650 put")


def test_the_day_report_shows_open_positions(tmp_path):
    log = FillLog(tmp_path / "paper" / "orb-5")
    log.save(Fill("o1", CALL, Side.BUY, 1, 1.00, 1.1, at(10, 0)))
    _quotes(tmp_path, [(at(10, 1), CALL, 0.9, 0.92)])
    day = TestClient(create_app(tmp_path)).get(f"/api/day?day={TRADING_DAY}").json()
    [orb] = day["strategies"]
    assert orb["open"] and orb["position"]["pnl"] == pytest.approx(-10.0)


def test_before_the_open_the_chart_shows_the_premarket(tmp_path):
    _premarket(tmp_path)
    save_daily(tmp_path, "SPY", [DailyBar(PREVIOUS, 649, 655, 645, 652, 1e6)])
    client = TestClient(create_app(tmp_path))
    chart = client.get(f"/api/chart?day={TRADING_DAY}").json()
    assert chart["session"] == "premarket" and len(chart["candles"]) == 2
    assert chart["vwap"] == [] and chart["prev_close"] == 652
    _bars(tmp_path, TRADING_DAY)
    chart = client.get(f"/api/chart?day={TRADING_DAY}").json()
    assert chart["session"] == "regular" and len(chart["candles"]) == 3


def test_the_status_can_skip_counting_the_data(tmp_path):
    client = TestClient(create_app(tmp_path))
    assert "coverage" not in client.get("/api/status?coverage=false").json()
    assert "coverage" in client.get("/api/status").json()


def test_the_plan_shows_what_the_running_bot_started_with(tmp_path):
    from spy0dte.app.plan import strategies_for
    from spy0dte.picker import load_trading, save_manual, save_trading

    save_manual(tmp_path, [], everything=True)  # every strategy, including ones added later
    assert len(strategies_for(tmp_path, TRADING_DAY)["rows"]) > 50
    assert load_trading(tmp_path, TRADING_DAY) is None
    save_trading(tmp_path, TRADING_DAY, ["orb-5", "vwap-trend"])  # what it actually started with
    assert [r["name"] for r in strategies_for(tmp_path, TRADING_DAY)["rows"]] == [
        "orb-5",
        "vwap-trend",
    ]
