import json
from datetime import datetime, timedelta

from conftest import CALL, PUT, TRADING_DAY, at
from fastapi.testclient import TestClient

from spy0dte.app import server
from spy0dte.app.server import create_app
from spy0dte.confluence import INDICATORS
from spy0dte.models import Fill, Side
from spy0dte.overnight import Briefing, save
from spy0dte.paper import FillLog


def _data(tmp_path):
    fills = FillLog(tmp_path / "paper" / "orb-5")
    fills.save(Fill("sim-1", CALL, Side.BUY, 1, 1.00, 1.1, at(10, 0, 30)))
    fills.save(Fill("sim-2", CALL, Side.SELL, 1, 1.40, 0.1, at(10, 12)))
    bars = tmp_path / "bars" / f"{TRADING_DAY}.csv"
    bars.parent.mkdir()
    rows = ["start,end,open,high,low,close,volume"]
    t = at(9, 30)
    for i in range(24):  # 2 minutes of 5-second bars
        end = t + timedelta(seconds=5)
        rows.append(f"{t.isoformat()},{end.isoformat()},650,650.2,649.9,650.1,{100 + i}")
        t += timedelta(seconds=5)
    bars.write_text("\n".join(rows) + "\n")
    save(tmp_path, Briefing(at(9, 20), futures=0.3, vix1d=12.0, vix9d=15.0, score=0.4))
    (tmp_path / "scoreboard").mkdir()
    return tmp_path


def test_day_report_and_chart(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    day = client.get(f"/api/day?day={TRADING_DAY}").json()
    [orb] = day["strategies"]
    assert orb["name"] == "orb-5" and orb["trades"] == 1 and orb["pnl"] == 38.8
    assert orb["trade_list"][0]["option"] == "SPY 650 call"
    chart = client.get(f"/api/chart?day={TRADING_DAY}").json()
    assert len(chart["candles"]) == 2 and len(chart["vwap"]) == 2
    assert [v["value"] for v in chart["volume"]] == [sum(range(100, 112)), sum(range(112, 124))]
    first = chart["candles"][0]
    assert first["open"] == 650 and first["high"] == 650.2
    # Shifted so the chart's clock reads New York time: 9:30 shows as 09:30.
    assert first["time"] % 86400 == 9 * 3600 + 30 * 60
    assert [m["buy"] for m in chart["markers"]] == [True, False]
    assert "orb-5: bought SPY 650 call" in chart["markers"][0]["text"]


def test_studies_come_from_the_bots_own_indicators(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    out = client.get(f"/api/studies?day={TRADING_DAY}&names=ema,rsi,supertrend,vwap-bands").json()
    ema = out["studies"]["ema"]
    assert [s["label"] for s in ema] == ["EMA 9", "EMA 21"] and ema[0]["pane"] == "price"
    assert len(ema[0]["points"]) == 2 and ema[0]["points"][0]["value"] is None  # not ready yet
    assert out["studies"]["rsi"][0]["pane"] == "lower" and out["studies"]["rsi"][0]["levels"]
    assert out["studies"]["vwap-bands"][0]["points"][0]["value"] is not None
    assert client.get(f"/api/studies?day={TRADING_DAY}&names=nope").status_code == 400
    assert client.get(f"/api/studies?day={TRADING_DAY}&names=ema&minutes=3").status_code == 400


def test_status_news_and_strategies(tmp_path, monkeypatch):
    data = _data(tmp_path)
    monkeypatch.setattr(
        server, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: at(10, 30))})
    )
    client = TestClient(create_app(data))
    status = client.get("/api/status").json()
    assert "running" in status and "summary" in status["coverage"]
    assert status["coverage"]["quotes"] == 0 and status["coverage"]["spy_from"] is None
    news = client.get("/api/news").json()
    assert news["briefing"]["label"] == "bullish" and news["briefing"]["vix9d"] == 15.0
    strategies = client.get("/api/strategies").json()
    assert len(strategies["rows"]) > 40 and strategies["days"] == []
    orb = next(r for r in strategies["rows"] if r["name"] == "orb-5")
    assert orb["summary"] and orb["style"] == "scalp" and orb["family"] == "Opening range"
    assert all(r["summary"] for r in strategies["rows"])
    combo = next(r for r in strategies["rows"] if r["name"] == "combo-cci-ema-volume")
    assert combo["summary"] == (
        "Enters the moment CCI, the EMAs, and volume all start agreeing on a direction."
    )


def test_the_dashboard_and_its_files_are_served(tmp_path):
    client = TestClient(create_app(tmp_path))
    assert "SPY 0DTE Bot" in client.get("/").text
    assert client.get("/app.js").status_code == 200
    assert client.get("/vendor/lightweight-charts.js").status_code == 200
    assert json.loads(client.get("/api/day?day=2026-09-28").text)["strategies"] == []


HEADER = {"X-SPY-Bot": "1"}


def test_strategy_page_and_backtest_lab(tmp_path):
    data = _data(tmp_path)
    quotes = data / "quotes" / f"{TRADING_DAY}.csv"
    quotes.parent.mkdir()
    quotes.write_text(f"ts,symbol,bid,ask\n{at(9, 30, 1).isoformat()},SPY,650,650.02\n")
    client = TestClient(create_app(data))
    page = client.get("/api/strategy/noise-area").json()
    assert page["style"] == "day" and "usual range" in page["summary"]
    assert "(levels.py)" not in page["summary"]
    assert any(x["name"] == "First entry" and x["value"] == "10:00 AM" for x in page["settings"])
    assert client.get("/api/strategy/nope").status_code == 404
    # A strategy without its own explanation doesn't show its base class's.
    assert client.get("/api/strategy/supertrend").json()["about"] == ""

    run = client.post("/api/backtest", json={"strategy": "orb-5", "risk": "low"}, headers=HEADER)
    assert run.status_code == 200
    result = run.json()
    assert result["days"] == [str(TRADING_DAY)] and result["trades"] == 0 and result["equity"] == []


def test_changes_need_the_apps_header(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    assert client.post("/api/picks", json={"strategies": ["orb-5"]}).status_code == 403
    assert client.post("/api/service/stop").status_code == 403
    assert client.post("/api/backtest", json={"strategy": "orb-5"}).status_code == 403


def test_choosing_strategies_by_hand(tmp_path):
    from spy0dte.picker import load_manual, morning_picks

    data = _data(tmp_path)
    client = TestClient(create_app(data))
    ok = client.post("/api/picks", json={"strategies": ["orb-5", "calm-condor"]}, headers=HEADER)
    assert ok.status_code == 200 and load_manual(data) == ["orb-5", "calm-condor"]
    assert client.get("/api/strategies").json()["manual"] == ["orb-5", "calm-condor"]
    picks = morning_picks(data, None, "vwap-trend")
    assert picks.strategies == ["orb-5", "calm-condor"] and picks.method == "manual"
    bad = client.post("/api/picks", json={"strategies": ["nope"]}, headers=HEADER)
    assert bad.status_code == 400
    client.post("/api/picks", json={"strategies": []}, headers=HEADER)  # back to automatic
    assert load_manual(data) == []


def test_stop_and_resume_the_service_for_today(tmp_path):
    from spy0dte.models import ET

    (tmp_path / "data").mkdir()
    data = _data(tmp_path / "data")  # as in the project folder: data/ inside it
    client = TestClient(create_app(data, project=tmp_path))
    assert client.post("/api/service/stop", headers=HEADER).json() == {"stopped": True}
    from datetime import datetime

    marker = data / "logs" / f".stopped-{datetime.now(ET).date()}"
    assert marker.exists()
    client.post("/api/service/resume", headers=HEADER)
    assert not marker.exists()


def test_disk_space_per_data_folder(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    out = client.get("/api/storage").json()
    names = {f["folder"]: f for f in out["folders"]}
    assert names["bars"]["name"] == "5-second bars" and names["bars"]["files"] == 1
    assert out["total"] == sum(f["bytes"] for f in out["folders"]) > 0


def test_the_exit_lab_endpoint(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    everything = client.get("/api/research?scope=all").json()
    assert everything["days"] == [] and everything["strategies"] > 70
    assert len(everything["grid"]) == 840 and everything["best"] == []
    one = client.get("/api/research?scope=strategy:vwap-trend").json()
    assert one["names"] == ["vwap-trend"]
    assert client.get("/api/research?scope=strategy:calm-condor").status_code == 404  # a spread
    assert client.get("/api/research?scope=nonsense").status_code == 400


def test_the_paper_trading_record(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    p = client.get("/api/performance").json()
    assert p["strategies"] == ["orb-5"] and p["trades"] == 1 and p["pnl"] == 38.8
    assert p["win_rate"] == 1 and p["profit_factor"] is None and p["max_drawdown"] == 0
    assert p["days"] == [{"day": str(TRADING_DAY), "pnl": 38.8, "trades": 1}]
    assert p["by_hour"][0]["hour"] == 10 and p["by_direction"][0]["direction"] == "call"
    assert p["by_hold"][0]["bucket"] == "10–30 min" and len(p["equity"]) == 1
    assert client.get("/api/performance?strategy=nope").json()["trades"] == 0


def test_building_your_own_strategy(tmp_path):
    from spy0dte.strategies import STRATEGIES, reload_custom

    data = _data(tmp_path)
    client = TestClient(create_app(data))
    catalog = client.get("/api/custom").json()
    assert (
        len(catalog["votes"]) == len(INDICATORS)
        and "morning" in catalog["hours"]
        and catalog["strategies"] == []
    )
    spec = {
        "name": "my-trend",
        "indicators": ["supertrend", "adx", "vwap"],
        "target_r": 2,
        "max_hold_minutes": 30,
    }
    run = client.post("/api/custom/backtest", json=spec, headers=HEADER)
    assert run.status_code == 200 and "net_pnl" in run.json()  # tried without saving
    assert "my-trend" not in STRATEGIES
    assert client.post("/api/custom", json=spec).status_code == 403  # changes need the header
    saved = client.post("/api/custom", json=spec, headers=HEADER)
    assert saved.status_code == 200 and "my-trend" in STRATEGIES
    row = next(r for r in client.get("/api/strategies").json()["rows"] if r["name"] == "my-trend")
    assert row["family"] == "My strategies" and "Supertrend" in row["summary"]
    again = client.post("/api/custom", json=spec, headers=HEADER)
    assert again.status_code == 400 and "already" in again.json()["detail"]
    renamed = client.post(
        "/api/custom", json=spec | {"name": "my-trend-2", "replace": "my-trend"}, headers=HEADER
    )
    assert (
        renamed.status_code == 200 and "my-trend" not in STRATEGIES and "my-trend-2" in STRATEGIES
    )
    bad = client.post(
        "/api/custom", json=spec | {"name": "Trend!", "indicators": []}, headers=HEADER
    )
    assert bad.status_code == 400 and "my-" in bad.json()["detail"]
    client.post("/api/picks", json={"strategies": ["orb-5", "my-trend-2"]}, headers=HEADER)
    assert client.delete("/api/custom/my-trend-2", headers=HEADER).status_code == 200
    assert "my-trend-2" not in STRATEGIES
    assert client.get("/api/strategies").json()["manual"] == ["orb-5"]  # dropped from the picks
    reload_custom()


def _quotes(data, rows):
    path = data / "quotes" / f"{TRADING_DAY}.csv"
    path.parent.mkdir(exist_ok=True)
    lines = ["ts,symbol,bid,ask"] + [f"{t.isoformat()},{s},{b},{a}" for t, s, b, a in rows]
    path.write_text("\n".join(lines) + "\n")


def test_replaying_a_trade(tmp_path):
    # orb bought the call at $1.00 at 10:00:30 and sold it at $1.40 at 10:12, $1.20 in fees.
    data = _data(tmp_path)
    _quotes(data, [
        (at(9, 58), CALL, 0.95, 1.00),
        (at(10, 5), CALL, 1.60, 1.65),  # its best: up $60 before fees
        (at(10, 8), CALL, 0.80, 0.85),  # its worst
        (at(10, 11, 50), CALL, 1.40, 1.45),
        (at(10, 20), CALL, 2.00, 2.05),
        (at(10, 40), CALL, 0.50, 0.55),
        (at(15, 30), CALL, 0.10, 0.12),
        (at(15, 59, 30), "SPY", 650, 650.02),  # recorded until the close
    ])  # fmt: skip
    client = TestClient(create_app(data))
    opened = at(10, 0, 30).isoformat()
    r = client.get(
        "/api/replay", params={"day": TRADING_DAY, "strategy": "orb-5", "opened": opened}
    )
    r = r.json()
    assert r["option"] == "SPY 650 call" and r["pnl"] == 38.8 and r["fees"] == 1.2
    assert r["best"]["pnl"] == 58.8 and r["worst"]["pnl"] == -21.2
    # Holding on: at 10:17 still $1.40, at 10:27 $2.00, at 10:42 $0.50; at 3:59, $0.10.
    assert [a["pnl"] for a in r["after"]] == [38.8, 98.8, -51.2]
    assert r["at_close"] == -91.2
    assert r["best"]["time"] % 86400 == (10 * 60 + 5) * 60 and r["worst"]["exit"] is False
    # From 5 minutes before the entry to 30 after the exit, a point every 2 seconds.
    assert r["step"] == 2 and r["times"][-1] - r["times"][0] == (46 * 60 + 30)
    assert {b - a for a, b in zip(r["times"], r["times"][1:], strict=False)} == {2}
    during = [p for p in r["during"] if "value" in p]
    later = [p for p in r["later"] if "value" in p]
    assert during[0]["value"] == -6.2  # the bid right after buying at the ask, less fees
    assert during[-1] == later[0] and later[0]["value"] == 38.8  # the lines meet at the exit
    assert later[-1]["value"] == -51.2
    asks = [p for p in r["price"]["ask"] if "value" in p]
    assert r["price"]["label"] == "Option bid and ask" and asks[0]["value"] == 1.0
    assert "value" not in r["price"]["ask"][0]  # no quote yet at 9:55:30: a gap, not a guess
    bought, sold = r["fills"]
    assert bought["buy"] and bought["price"] == 1.0 and not sold["buy"] and sold["price"] == 1.4
    assert bought["time"] in r["times"] and sold["time"] == during[-1]["time"]
    assert not any("value" in p for p in r["spy"])  # the test's bars end at 9:32

    def get(**q):
        return client.get("/api/replay", params={"day": TRADING_DAY, "strategy": "orb-5", **q})

    assert get(opened=at(10, 1).isoformat()).status_code == 404
    assert get(opened="10:00").status_code == 400
    assert get(opened="2026-09-28T10:00:30").status_code == 400  # no time zone
    assert (
        client.get(
            "/api/replay", params={"day": TRADING_DAY, "strategy": "nope", "opened": opened}
        ).status_code
        == 404
    )


def test_replaying_a_credit_spread(tmp_path):
    other = PUT.replace("650", "648")
    fills = FillLog(tmp_path / "paper" / "put-spread")
    fills.save(Fill("sim-1", PUT, Side.SELL, 1, 1.00, 0, at(11, 0)))
    fills.save(Fill("sim-1", other, Side.BUY, 1, 0.40, 0, at(11, 0)))
    fills.save(Fill("sim-2", PUT, Side.BUY, 1, 0.50, 0, at(11, 30)))
    fills.save(Fill("sim-2", other, Side.SELL, 1, 0.20, 0, at(11, 30)))
    _quotes(tmp_path, [
        (at(10, 59), PUT, 0.95, 1.00), (at(10, 59), other, 0.40, 0.45),
        (at(11, 10), PUT, 0.75, 0.80), (at(11, 10), other, 0.30, 0.35),
        (at(11, 50), "SPY", 650, 650.02),
    ])  # fmt: skip
    client = TestClient(create_app(tmp_path))
    params = {"day": TRADING_DAY, "strategy": "put-spread", "opened": at(11, 0).isoformat()}
    r = client.get("/api/replay", params=params).json()
    assert r["option"] == "SPY 650/648 put spread" and r["credit"] and r["pnl"] == 30.0
    assert [leg["qty"] for leg in r["legs"]] == [-1, 1]
    assert r["price"]["label"] == "Cost to close the spread" and r["price"]["ask"] == []
    cost = {p["time"]: p.get("value") for p in r["price"]["bid"]}
    assert cost[r["fills"][0]["time"]] == 0.60  # buy back at the ask, sell the other at the bid
    assert 0.50 in cost.values()
    opening, closing = r["fills"]
    assert opening["credit"] and opening["price"] == 0.6 and not opening["buy"]
    assert closing["buy"] and closing["price"] == 0.3
    assert r["best"] == {"pnl": 30.0, "time": closing["time"], "exit": True}
    assert r["worst"]["pnl"] == 0.0
    assert r["at_close"] is None  # the recording stops at 11:50


def test_running_means_the_paper_trader_not_a_quick_chore(tmp_path, monkeypatch):
    # The service also wakes for a few seconds outside its hours (headlines, snapshots).
    from spy0dte import daily

    monkeypatch.setattr(daily, "_running_pid", lambda logs: 123)
    (tmp_path / "logs").mkdir()
    assert server.status(tmp_path, at(8, 33), coverage=False)["running"] is False
    assert server.status(tmp_path, at(10, 0), coverage=False)["running"] is True
    (tmp_path / "logs" / f".closed-{TRADING_DAY}").touch()
    assert server.status(tmp_path, at(10, 0), coverage=False)["running"] is False


def test_news_shows_the_pre_market_snapshot_until_the_briefing(tmp_path):
    from spy0dte.overnight import save_early

    save_early(tmp_path, at(8, 20), Briefing(at(8, 20), futures=0.1, score=-0.2), None)
    early = server.news(tmp_path, at(8, 40))["briefing"]
    assert early["kind"] == "early" and early["futures"] == 0.1 and early["label"]
    save_early(tmp_path, at(8, 35), None, "ConnectError: no network")  # keeps the last good one
    kept = server.news(tmp_path, at(8, 40))["briefing"]["made_at"]
    assert datetime.fromisoformat(kept) == at(8, 20)
    save(tmp_path, Briefing(at(9, 20), futures=0.3, score=0.4))
    assert server.news(tmp_path, at(9, 30))["briefing"]["kind"] == "final"
    assert server.news(tmp_path / "empty", at(8, 40))["briefing"] is None


def test_related_markets_and_order_flow(tmp_path):
    data = _data(tmp_path)  # SPY 650 -> 650.1 from 9:30 to 9:32
    (data / "context").mkdir()
    rows = ["symbol,start,end,open,high,low,close,volume"]
    for symbol, move in (("QQQ", 0.5), ("RSP", -0.3), ("IWM", -0.2), ("TLT", 0.2), ("HYG", -0.1)):
        start = at(9, 30)
        rows.append(
            f"{symbol},{start.isoformat()},{at(9, 31).isoformat()},100,101,99,{100 + move},9"
        )
    (data / "context" / f"{TRADING_DAY}.csv").write_text("\n".join(rows) + "\n")
    (data / "flow").mkdir()
    (data / "flow" / f"{TRADING_DAY}.csv").write_text(
        "start,buy_volume,sell_volume,other_volume,trades,largest\n"
        f"{at(9, 31).isoformat()},700,300,0,4,300\n"
    )
    client = TestClient(create_app(data))
    m = client.get("/api/markets", params={"day": str(TRADING_DAY)}).json()
    assert [x["symbol"] for x in m["markets"]] == ["QQQ", "RSP", "IWM", "TLT", "HYG"]
    assert m["markets"][0]["change"] == 0.5 and m["flow"]["share_30"] == 0.7
    assert not any(r.startswith(("Narrow", "Broad")) for r in m["reading"])  # SPY barely moved
    assert any(r.startswith("Bonds are cautious") for r in m["reading"])
    assert any(r.startswith("Buyers") for r in m["reading"])
    assert client.get("/api/markets", params={"day": "2026-09-01"}).json()["markets"] == []
    study = client.get(f"/api/studies?day={TRADING_DAY}&names=orderflow").json()
    total, each = study["studies"]["orderflow"]
    assert total["pane"] == "lower" and each["role"] == "histogram"
    assert [p["value"] for p in total["points"]] == [None, 400.0]  # the 9:31 candle's buying


def test_reading_how_broad_a_move_is():
    reading = server._market_reading
    assert reading(0.5, {"RSP": -0.2, "IWM": -0.1}, None)[0].startswith("Narrow: SPY is up")
    assert reading(-0.5, {"RSP": -0.2, "IWM": -0.1}, None)[0].startswith("Broad")
    assert reading(0.5, {"RSP": 0.2, "IWM": -0.1}, None) == []  # mixed: nothing to say
    assert reading(0.05, {"RSP": -0.2, "IWM": -0.1}, 0.5) == []  # SPY flat, flow even


def test_a_closed_trades_plan_is_saved_and_replayed(tmp_path):
    from test_strategy import CALL_651, FAST, Harness

    from spy0dte.paper import Narrated
    from spy0dte.strategy import VwapPullback

    strategy = VwapPullback(FAST)
    fills = FillLog(tmp_path / "paper" / "vwap-pullback")
    h = Harness(strategy=strategy)
    h.engine.strategy = Narrated(strategy, fills, alerts=False)  # as the paper trader runs it
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30))
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0)
    h.option_quotes(at(10, 1, 1))  # the entry fills
    target, stop = strategy._pos.target, strategy._pos.stop
    h.spy(at(10, 2), target + 0.01)  # SPY reaches the target: sell
    h.option_quotes(at(10, 2, 1), call_651=(1.30, 1.32))
    [plan] = fills.load_plans(TRADING_DAY)
    assert plan["reason"] == "target reached" and plan["direction"] == 1
    assert (plan["target"], plan["stop"], plan["final_stop"]) == (target, stop, stop)
    assert fills.days() == [TRADING_DAY]  # the plans file isn't taken for a day of fills

    _quotes(tmp_path, [(at(10, 0), CALL_651, 1.00, 1.02), (at(10, 2), CALL_651, 1.30, 1.32)])
    client = TestClient(create_app(tmp_path))
    [opened] = [f.ts for f in fills.load(TRADING_DAY)][:1]
    params = {"day": TRADING_DAY, "strategy": "vwap-pullback", "opened": opened.isoformat()}
    r = client.get("/api/replay", params=params).json()
    assert r["plan"]["reason"] == "target reached" and r["plan"]["target"] == target


def test_the_new_studies_and_the_15_minute_chart(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    out = client.get(f"/api/studies?day={TRADING_DAY}&names=htf,swings,chop,fisher").json()
    assert [s["label"] for s in out["studies"]["htf"]] == ["30-min EMA 9", "30-min EMA 21"]
    assert out["studies"]["chop"][0]["pane"] == "lower" and out["studies"]["chop"][0]["levels"]
    assert {s["pane"] for s in out["studies"]["fisher"]} == {"lower"}
    assert all(s["radius"] for s in out["studies"]["swings"])
    assert client.get(f"/api/studies?day={TRADING_DAY}&names=htf&minutes=15").status_code == 200


def test_the_report_card_in_the_app(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    card = client.get("/api/strategies").json()["report_card"]
    assert card["mode"] == "auto" and card["skipping"] == [] and "Not tested yet" in card["check"]
    assert (
        client.post("/api/report-card", json={"skip_losers": "on"}, headers=HEADER).status_code
        == 200
    )
    assert client.get("/api/strategies").json()["report_card"]["mode"] == "on"
    assert (
        client.post("/api/report-card", json={"skip_losers": "nope"}, headers=HEADER).status_code
        == 400
    )
    assert client.post("/api/report-card", json={"skip_losers": "off"}).status_code == 403
    assert client.get("/api/strategy/orb-30").json()["grade"] is None  # not scored yet


def test_the_conditions_page(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    empty = client.get("/api/conditions").json()
    assert empty["trades"] == 0 and empty["findings"] == [] and empty["conditions"]
    assert client.get("/api/conditions", params={"scope": "strategy:orb-5"}).status_code == 200
    assert client.get("/api/conditions", params={"scope": "style:day"}).status_code == 200
    assert client.get("/api/conditions", params={"scope": "strategy:nope"}).status_code == 404
    assert client.get("/api/conditions", params={"scope": "nope"}).status_code == 400


def test_live_against_the_backtest_in_the_app(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    r = client.get("/api/reconcile").json()
    assert r["compared_days"] == 0 and r["strategies"] == [] and r["drifting"] == []


def test_one_account_in_the_app(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    a = client.get("/api/portfolio", params={"mode": "skip-losers", "max_open": 1}).json()
    assert a["days"] == [] and a["label"].startswith("Every strategy but")
    assert client.get("/api/portfolio", params={"mode": "nope"}).status_code == 400
    assert client.get("/api/portfolio", params={"max_open": 0}).status_code == 400


def test_the_week_in_the_app(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    w = client.get("/api/weekly", params={"week": str(TRADING_DAY)}).json()
    assert w["week"] == str(TRADING_DAY) and w["headline"].startswith("Week of Sep 28")
    assert w["live"]["pnl"] == 38.8  # the orb trade in _data


def test_the_backup_recorder_in_the_app(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    b = client.get("/api/backup").json()
    assert b == {"set_up": False, "last_sync": None, "days": [], "health": None,
                 "device": None, "code": None}  # fmt: skip


def test_the_safe_copy_in_the_app(tmp_path):
    from spy0dte import safe_copy

    data = _data(tmp_path)
    client = TestClient(create_app(data))
    assert client.get("/api/safe-copy").json()["to"] is None
    usb = tmp_path / "Volumes" / "MY USB"
    usb.mkdir(parents=True)
    safe_copy.set_destination(data, usb)
    safe_copy.update(data, at(17, 0), lambda m: None)
    c = client.get("/api/safe-copy").json()
    assert c["connected"] and c["days"] == 1 and c["last"] and c["error"] is None
    assert safe_copy.folder_place("/Volumes/MY USB") == "the drive MY USB"
    drive = "/Users/x/Library/CloudStorage/GoogleDrive-a@b.com/My Drive"
    assert safe_copy.folder_place(drive) == "Google Drive"


def test_data_quality_and_costs_in_the_app(tmp_path):
    from spy0dte import costs, quality

    data = _data(tmp_path)
    client = TestClient(create_app(data))
    assert client.get("/api/quality").json() == []
    assert client.get("/api/costs").json()["total"]["trades"] == 0
    (data / "quotes").mkdir(exist_ok=True)
    (data / "quotes" / f"{TRADING_DAY}.csv").write_text(
        f"ts,symbol,bid,ask\n{at(10, 0).isoformat()},{CALL},1.0,1.02\n"
    )
    quality.update(data, at(17, 0), lambda m: None)
    costs.update(data, at(17, 0), lambda m: None)
    days = client.get("/api/quality").json()
    assert days and days[0]["grade"] in ("good", "usable", "poor") and "problems" in days[0]
    c = client.get("/api/costs").json()
    assert c["total"]["trades"] >= 1 and c["strategies"][0]["name"] == "orb-5"
    assert client.get("/api/costs", params={"strategy": "nope"}).json()["total"]["trades"] == 0


def test_ready_for_real_money_in_the_app(tmp_path):
    data = _data(tmp_path)
    client = TestClient(create_app(data))
    r = client.get("/api/readiness").json()
    assert not r["ready"] and r["of"] == 9 and r["limits"]["max_loss"] is None
    assert [line["key"] for line in r["lines"]][-2:] == ["limits", "orders"]
    # The owner's two numbers: only the app's own page can set them, and they must make sense
    limits = {"starting_money": 2500, "max_loss": 600}
    assert client.post("/api/readiness", json=limits).status_code == 403
    mine = {"X-SPY-Bot": "1"}
    bad = client.post("/api/readiness", json={"starting_money": 500, "max_loss": 900}, headers=mine)
    assert bad.status_code == 400 and "no more than you start with" in bad.json()["detail"]
    saved = client.post("/api/readiness", json=limits, headers=mine).json()
    assert saved["limits"]["starting_money"] == 2500 and saved["limits"]["max_loss"] == 600
    line = next(x for x in saved["lines"] if x["key"] == "limits")
    assert line["met"] and line["detail"] == "Start with $2,500; stop for good after losing $600."


def test_the_evening_runs_record_in_the_app(tmp_path):
    from spy0dte import nightly

    data = _data(tmp_path)
    client = TestClient(create_app(data))
    assert client.get("/api/nightly").json() == {"runs": []}
    labels = [c["label"] for c in client.get("/api/plan").json()["checks"]]
    assert "Evening run" not in labels  # no run recorded yet: nothing to say
    run = nightly.Run(data, log=lambda m: None)
    with run.step("score the day for every strategy") as said:
        said.note("5 recorded days")
    with run.step("grade the strategies"):
        raise KeyError("orb-5")
    run.finish()
    (shown,) = client.get("/api/nightly").json()["runs"]
    assert (shown["state"], shown["ok"], shown["failed"]) == ("done", 1, 1)
    assert [s["status"] for s in shown["steps"]] == ["ok", "failed"]
    line = next(c for c in client.get("/api/plan").json()["checks"] if c["label"] == "Evening run")
    assert (
        line["level"] == "warn" and "1 of 2 steps failed (grade the strategies)" in line["detail"]
    )


def test_whats_new_and_the_marks_on_the_equity_curve(tmp_path):
    data = _data(tmp_path)
    client = TestClient(create_app(data))
    seen = client.get("/api/changes").json()
    assert seen["commits"] == [] and seen["code"]  # no git history in a bare folder
    p = client.get("/api/performance").json()
    assert p["code_changes"] == []  # one day of trades: nothing to mark between


def test_performance_of_only_the_run_since_the_trading_code_last_changed(tmp_path):
    from datetime import date

    data = _data(tmp_path)  # a winning trade on the first day...
    later = date(2026, 9, 29)
    option = "SPY260929C00650000"
    fills = FillLog(data / "paper" / "orb-5")  # ...and a losing one the day after
    fills.save(Fill("sim-3", option, Side.BUY, 1, 1.00, 1.1, at(10, 0, 30, day=later)))
    fills.save(Fill("sim-4", option, Side.SELL, 1, 0.80, 0.1, at(10, 5, day=later)))
    client = TestClient(create_app(data))

    def stamp(day, code):  # as each morning's start notes its trading code
        path = data / "logs" / f".trading-{day}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"strategies": ["orb-5"], "code": code}))

    # The same code both days: one run, and nothing to choose between
    stamp(TRADING_DAY, "aaaa")
    stamp(later, "aaaa")
    for asked in ("", "?run=true"):
        p = client.get(f"/api/performance{asked}").json()
        assert p["trades"] == 2 and p["pnl"] == 17.6 and p["code_changes"] == []
        assert p["run"] == {"on": False, "since": str(TRADING_DAY), "changes": 0, "days": 2}

    # Different code on the second day: every day still adds both up, marked where it changed
    stamp(later, "bbbb")
    p = client.get("/api/performance").json()
    assert p["trades"] == 2 and p["pnl"] == 17.6 and p["max_drawdown"] == 21.2
    assert [(m["day"], m["time"]) for m in p["code_changes"]] == [
        (str(later), p["equity"][1]["time"])
    ]
    assert p["run"] == {"on": False, "since": str(later), "changes": 1, "days": 1}
    # ...and the run now on is the second day alone, in every number
    p = client.get("/api/performance?run=true").json()
    assert p["run"] == {"on": True, "since": str(later), "changes": 1, "days": 1}
    assert p["trades"] == 1 and p["pnl"] == -21.2 and p["win_rate"] == 0
    assert p["days"] == [{"day": str(later), "pnl": -21.2, "trades": 1}]
    assert len(p["equity"]) == 1 and p["max_drawdown"] == 21.2
    assert p["by_weekday"][0]["weekday"] == "Tue" and len(p["by_weekday"]) == 1
    assert p["code_changes"] == []  # where the run began isn't a change within it
    assert [t["day"] for t in p["recent"]] == [str(later)]
    # A strategy with no trade in this run has nothing to show, and the run is the same one
    (data / "paper" / "vwap-trend").mkdir()
    FillLog(data / "paper" / "vwap-trend").save(
        Fill("sim-5", CALL, Side.BUY, 1, 1.00, 1.1, at(11, 0))
    )
    FillLog(data / "paper" / "vwap-trend").save(
        Fill("sim-6", CALL, Side.SELL, 1, 1.10, 0.1, at(11, 3))
    )
    p = client.get("/api/performance?run=true&strategy=vwap-trend").json()
    assert p["trades"] == 0 and p["run"]["since"] == str(later) and p["run"]["on"]
    assert client.get("/api/performance?strategy=vwap-trend").json()["trades"] == 1


def test_the_app_comes_back_to_its_own_port(tmp_path):
    import socket

    from spy0dte import app

    free = app._free_port()
    assert app._port(free) == free  # its own port when nothing else has it...
    with socket.socket() as other:  # ...and any free one while something does
        other.bind(("127.0.0.1", 0))
        other.listen()
        taken = other.getsockname()[1]
        got = app._port(taken)
        assert got != taken and got > 0
    assert 1024 < app.PORT < 49152  # below the range the system hands out by itself
    assert app.SMALLEST[0] <= app.SIZE[0] and app.SMALLEST[1] <= app.SIZE[1]


def test_the_server_answers_only_to_this_macs_own_names(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    for name in ("127.0.0.1:48620", "localhost:48620", "127.0.0.1"):
        assert client.get("/api/status", headers={"host": name}).status_code == 200
    # A page elsewhere that points its own name at this Mac is refused, whatever it asks for
    for path in ("/api/status", "/", "/app.js"):
        assert client.get(path, headers={"host": "elsewhere.example:48620"}).status_code == 400
    refused = client.post(
        "/api/service/stop", headers=HEADER | {"host": "elsewhere.example"}, json={}
    )
    assert refused.status_code == 400


def test_a_day_that_isnt_one_is_the_askers_mistake(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    for path in ("/api/day?day=nope", "/api/chart?day=2026-13-45", "/api/weekly?week=soon"):
        got = client.get(path)
        assert got.status_code == 400 and "isn't a day" in got.json()["detail"]
    assert client.get(f"/api/day?day={TRADING_DAY}").status_code == 200


def test_the_page_works_in_the_windows_own_engine(tmp_path):
    """The app's window is the Mac's own WebKit, which on an older macOS is years behind
    the browsers a page is usually tried in. `spy0dte-app --check` loads the page in it,
    off the screen: here, that its script starts and runs, that this WebKit understands
    every rule of the stylesheet, and that the first page fits the window at both sizes."""
    import subprocess
    import sys

    import pytest

    if sys.platform != "darwin":
        pytest.skip("the app's window is the Mac's WebKit: there's none here")
    done = subprocess.run(
        [sys.executable, "-m", "spy0dte.app", "--check", "--only", "Today"]
        + ["--data", str(_data(tmp_path))],
        capture_output=True,
        text=True,
        timeout=180,
    )
    if done.returncode == 2:  # no WebKit to be had (no screen session, say)
        pytest.skip(done.stdout.strip())
    assert done.returncode == 0, done.stdout + done.stderr
    assert "2 pages" not in done.stdout and "1 page" in done.stdout  # one page, at two sizes
    assert "Every page fits" in done.stdout


def test_the_glossary_and_the_labels_that_link_to_it(tmp_path):
    import re
    from pathlib import Path

    from spy0dte.app import glossary

    client = TestClient(create_app(_data(tmp_path)))
    groups = client.get("/api/glossary").json()["groups"]
    assert [g["name"] for g in groups] == list(glossary.GROUPS) and all(g["terms"] for g in groups)
    terms = [t for g in groups for t in g["terms"]]
    ids = [t["id"] for t in terms]
    assert len(ids) == len(set(ids)) > 80  # one entry each
    for t in terms:
        assert re.fullmatch(r"[a-z0-9-]+", t["id"]) and t["term"] and t["text"].endswith((".", ")"))
        assert len(t["text"]) < 320  # a definition, not an essay
    assert (
        glossary.term("midpoint")["group"] == "Prices and costs" and glossary.term("nope") is None
    )
    # Every label in the page that links to the glossary names an entry that exists
    static = Path(glossary.__file__).parent / "static"
    page = (static / "index.html").read_text() + (static / "app.js").read_text()
    linked = set(re.findall(r'data-term="([a-z0-9-]+)"', page))
    linked |= {"midpoint", "spread", "fees"}  # the ones the page's script attaches itself
    assert len(linked) > 15 and linked <= set(ids)


def test_the_window_always_asks_for_the_newest_files(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    for path in ("/", "/app.js", "/app.css"):
        got = client.get(path)
        assert got.status_code == 200 and got.headers["cache-control"] == "no-cache"
        assert got.headers["etag"]  # ...so asking again is cheap when nothing changed
    again = client.get("/app.js", headers={"If-None-Match": client.get("/app.js").headers["etag"]})
    assert again.status_code == 304


def test_the_plan_says_what_comes_next_and_a_strategy_names_its_look_alikes(tmp_path):
    from datetime import timedelta

    from spy0dte.ml import save_records
    from spy0dte.scoreboard import code_version

    data = _data(tmp_path)
    client = TestClient(create_app(data))
    coming = client.get("/api/plan").json()["coming"]
    assert coming["key"] and coming["on"] and coming["label"]  # soonest of what's waited for
    assert client.get("/api/strategy/orb-30").json()["look_alikes"] is None  # too few trades yet
    # Two strategies in the same trades, a third at other times
    records = []
    for i in range(12):
        opened = at(10 + i // 4, 15 * (i % 4))
        for name, shift in (("orb-30", 0), ("orb-5", 1), ("vwap-trend", 8)):
            start = opened + timedelta(minutes=shift)
            records.append({
                "strategy": name, "opened": start.isoformat(),
                "closed": (start + timedelta(minutes=5)).isoformat(), "symbol": CALL,
                "features": {}, "pnl": 1.0,
            })  # fmt: skip
    save_records(data, TRADING_DAY, code_version(), records)
    near = client.get("/api/strategy/orb-30").json()["look_alikes"]
    assert near == {"near": [{"name": "orb-5", "alike": 1.0}], "alone": False}
    assert client.get("/api/strategy/vwap-trend").json()["look_alikes"] == {
        "near": [],
        "alone": True,
    }
    # The scoreboard's rows carry the same: which strategy stands for a group, and its size
    rows = {r["name"]: r["idea"] for r in client.get("/api/strategies").json()["rows"]}
    assert rows["orb-30"] == rows["orb-5"] == {"stands_for": "orb-30", "size": 2}
    assert rows["vwap-trend"] is None and rows["vwap-pullback"] is None  # alone, or no trades


def test_every_alert_and_warning_has_its_advice(tmp_path):
    """The Help page says what to do about each thing the bot can tell its owner. The
    alerts, the checklist's lines and the notifications' titles are read out of the code
    here, so one added without an entry in `app/guide.py` fails this test."""
    import re
    from pathlib import Path

    import spy0dte
    from spy0dte.app import guide

    code = Path(spy0dte.__file__).parent
    client = TestClient(create_app(_data(tmp_path)))
    groups = client.get("/api/guide").json()["groups"]
    assert [g["name"] for g in groups] == list(guide.GROUPS) and all(g["entries"] for g in groups)
    entries = [e for g in groups for e in g["entries"]]
    ids = [e["id"] for e in entries]
    assert len(ids) == len(set(ids)) > 20
    for e in entries:
        assert re.fullmatch(r"[a-z-]+", e["id"]) and e["title"] and e["where"]
        assert e["means"].endswith(".") and e["how_soon"] == guide.SOON[e["soon"]]
        assert e["steps"] or e["soon"] == "nothing"  # something to do, unless there's nothing
        assert all(step.endswith((".", ")")) and len(step) < 330 for step in e["steps"])
    assert guide.entry("github-email")["where"] == ["Email"] and guide.entry("nope") is None
    answered = guide.answers()

    # Every kind of alert the service raises (daily.py)
    daily = (code / "daily.py").read_text()
    kinds = set(re.findall(r'alert_once\(\s*"([a-z-]+)"', daily))
    kinds |= set(re.findall(r'append\(\("([a-z-]+)",', daily))  # power and prices
    kinds |= set(re.findall(r'return "([a-z-]+)", message', daily))  # the Mac, from the Pi
    assert {"setup", "crashes", "battery", "prices", "mac-asleep", "mac-late"} <= kinds
    assert "mac-quiet" in kinds
    assert kinds <= answered["alerts"], kinds - answered["alerts"]

    # ...and each alert's own words lead to its entry (the Messages page links by them)
    from datetime import timedelta

    from spy0dte import daily as service

    said = dict(re.findall(r'alert_once\(\s*"([a-z-]+)",\s*"([^"]+)"', daily))
    power = {"plugged_in": False, "battery": 20}
    said |= dict(service.health_alerts(power, timedelta(minutes=5), at(10, 0)))
    said |= dict([service.mac_alert(at(8, 0), at(9, 30)), service.mac_alert(at(9, 40), at(10, 0))])
    said |= dict([service.mac_alert(at(7, 0), at(8, 20))])  # ...and when it hasn't woken
    assert set(said) == kinds
    for kind, message in said.items():
        found = guide.for_message("SPY bot needs attention", message)
        assert found and kind in next(e for e in guide._ENTRIES if e["id"] == found)["alerts"]
    assert guide.for_message("SPY bot backup recorder", "Its code was not updated: x") == (
        "recorder-code"
    )
    assert guide.for_message("SPY bot (orb, paper)", "Bought 1 SPY 650 call") == "only-news"
    up = "SPY bot: your Mac is up"  # the morning's word: only news, unless it's on battery
    assert guide.for_message(up, service.up_message({"plugged_in": True}, at(8, 3))) == "only-news"
    assert guide.for_message(up, service.up_message({"plugged_in": False}, at(8, 3))) == (
        "on-battery"
    )
    assert guide.for_message("Something new", "that no entry answers") is None

    # Every line the morning checklist can show (app/plan.py)
    plan = (code / "app" / "plan.py").read_text()
    labels = set(re.findall(r'add\(\s*"([^"]+)"', plan))
    assert {"Service", "Live prices", "News calendar", "Disk space"} <= labels
    assert labels <= answered["checks"], labels - answered["checks"]
    assert answered["checks"] <= labels, answered["checks"] - labels  # none for a line that's gone

    # Every notification with a title of its own (the "needs attention" ones are the alerts)
    titles = set()
    for path in code.glob("*.py"):
        text = path.read_text()
        titles |= set(re.findall(r'(?:notify|tell)\(\s*f?"([^"{]+)', text))
    assert {"SPY bot: the evening run", "SPY bot backup recorder"} <= titles
    for title in titles:
        assert any(title.startswith(t) for t in answered["titles"]), title


def test_the_week_on_a_page(tmp_path, monkeypatch):
    """The printable report gathers the week from what's already worked out: the review,
    each trading day, the week's changes to the code, and the bar for real money."""
    from spy0dte import changes

    def commits(project):  # one before the week, two in it, one after
        return [
            {"at": "2026-10-05T10:00:00-04:00", "title": "After", "trading": False},
            {"at": "2026-10-03T11:00:00-04:00", "title": "Saturday's", "trading": False},
            {"at": "2026-09-29T19:00:00-04:00", "title": "Tuesday's", "trading": True},
            {"at": "2026-09-27T23:59:00-04:00", "title": "Before", "trading": True},
        ]

    monkeypatch.setattr(changes, "commits", commits)
    client = TestClient(create_app(_data(tmp_path)))
    r = client.get("/api/report?week=2026-09-30").json()  # any day of the week names it
    assert (r["week"], r["ends"], r["over"], r["holidays"]) == (
        "2026-09-28",
        "2026-10-02",
        True,
        [],
    )
    assert [d["day"] for d in r["days"]] == [
        "2026-09-28", "2026-09-29", "2026-09-30", "2026-10-01", "2026-10-02",
    ]  # fmt: skip
    assert set(r["days"][0]) == {"day", "trades", "wins", "mid", "spread", "fees", "net",
                                 "data", "mac"}  # fmt: skip
    assert [c["title"] for c in r["changes"]] == ["Saturday's", "Tuesday's"]  # the weekend's too
    assert r["review"]["week"] == "2026-09-28" and r["review"]["headline"].startswith(
        "Week of Sep 28"
    )
    assert len(r["readiness"]["lines"]) == 9 and r["readiness"]["headline"].startswith("Not ready")
    # A week with a holiday has four sessions, and says which day the market is closed
    t = client.get("/api/report?week=2027-11-24").json()  # a week still to come
    assert [d["day"][-2:] for d in t["days"]] == ["22", "23", "24", "26"]
    assert t["holidays"] == [{"day": "2027-11-25", "name": "Thanksgiving"}]
    assert not t["over"] and t["changes"] == []  # it hasn't happened yet
    assert client.get("/api/report?week=soon").status_code == 400
    # ...and the week card's own numbers come from the same review
    assert client.get("/api/weekly?week=2026-09-30").json()["headline"] == r["review"]["headline"]


def test_the_tour_goes_only_to_pages_that_exist(tmp_path):
    """The tour walks from page to page by name: each step's page has to be in the app, and
    every page in the sidebar has to be on the tour or one of the pages a step speaks for."""
    import re
    from pathlib import Path

    from spy0dte.app import guide

    static = Path(guide.__file__).parent / "static"
    page, script = (static / "index.html").read_text(), (static / "app.js").read_text()
    tour = script[script.index("const TOUR = [") : script.index("state.tour = -1")]
    steps = re.findall(r'\{ view: "([a-z]+)", title: "([^"]+)"', tour)
    assert len(steps) >= 8 and steps[0][0] == "today" and steps[-1][1] == "That's the tour"
    views = set(re.findall(r'<section id="view-([a-z]+)"', page))
    assert {view for view, _ in steps} <= views
    in_sidebar = set(re.findall(r'class="nav-item[^"]*" data-view="([a-z]+)"', page))
    # named in another page's step (Yesterday is Today's page, on the day before)
    spoken_for = {"conditions", "help", "glossary", "changes", "yesterday"}
    assert in_sidebar <= {view for view, _ in steps} | spoken_for
    for name in ("Conditions", "Help", "Glossary", "What's new", "Yesterday"):
        assert name in tour  # ...and said by name there
    # Offered once on Today, and always to be had from the Help page
    assert 'id="tour-offer"' in page and 'id="help-tour"' in page and "tourOffered" in script


def test_the_swing_page_reads_what_the_evening_run_kept(tmp_path):
    from spy0dte import month_end, shares_desk, swing, wider_desk

    client = TestClient(create_app(tmp_path))
    before = dict.fromkeys(("research", "desk", "shares", "wider", "month_end"))
    assert client.get("/api/swing").json() == before  # before any
    research = {"days": 3, "rules": [], "tried": 7, "judged": 14}
    desk = {"since": "2026-10-23", "rules": [], "closed": 0, "won": 0, "pnl": 0, "open": []}
    shares = {"since": "2026-11-23", "rules": [], "closed": 0, "bets": 0, "open": []}
    (tmp_path / swing.SWING_FILE).parent.mkdir(parents=True)
    (tmp_path / swing.SWING_FILE).write_text(json.dumps(research))
    (tmp_path / swing.FORWARD_FILE).write_text(json.dumps(desk))
    (tmp_path / shares_desk.FILE).write_text(json.dumps(shares))
    wider = {"since": "2026-12-23", "families": {}, "rules": [], "trades": [], "open": []}
    (tmp_path / wider_desk.FILE).write_text(json.dumps(wider))
    month = {"since": "2026-12", "judge": 60, "trades": [], "open": None}
    (tmp_path / month_end.FILE).write_text(json.dumps(month))
    found = client.get("/api/swing").json()
    assert found == {"research": research, "desk": desk, "shares": shares, "wider": wider,
                     "month_end": month}  # fmt: skip


def test_the_cheaper_ways_card_reads_the_nightly_summary(tmp_path):
    from spy0dte import cost_ideas

    client = TestClient(create_app(tmp_path))
    assert client.get("/api/cost-ideas").json() is None  # before the first evening run
    found = {"strategies": 20, "judge_days": 40, "fresh_from": "2026-10-26", "ways": []}
    (tmp_path / cost_ideas.FOLDER).mkdir()
    (tmp_path / cost_ideas.FOLDER / "summary.json").write_text(json.dumps(found))
    assert client.get("/api/cost-ideas").json() == found


def test_the_exit_labs_years_card_reads_the_nightly_summary(tmp_path):
    from spy0dte import reward_risk

    client = TestClient(create_app(tmp_path))
    assert client.get("/api/reward-risk").json() is None  # before the first evening run
    found = {"days": 0, "rows": [], "groups": [], "said": "Not tested yet."}
    (tmp_path / reward_risk.SUMMARY_FILE).parent.mkdir(parents=True)
    (tmp_path / reward_risk.SUMMARY_FILE).write_text(json.dumps(found))
    assert client.get("/api/reward-risk").json() == found


def test_the_times_of_day_card_reads_the_nightly_summary(tmp_path):
    from spy0dte import timeofday

    client = TestClient(create_app(tmp_path))
    assert client.get("/api/times").json() is None  # before the first evening run
    found = {"days": 0, "lenses": {}, "said": "No days of minutes sorted by the time of day yet."}
    (tmp_path / timeofday.SUMMARY_FILE).parent.mkdir(parents=True)
    (tmp_path / timeofday.SUMMARY_FILE).write_text(json.dumps(found))
    assert client.get("/api/times").json() == found


def test_each_trade_s_price_for_the_today_page_rows(tmp_path):
    """/api/trade-paths: every trade of a strategy that day, finished or still open, from its
    entry to its exit (or the latest quote): what closing it would have got, per share."""
    from spy0dte.app.replay import trade_paths

    data = _data(tmp_path)  # orb-5 bought the call at $1.00 at 10:00:30, sold at $1.40 at 10:12
    FillLog(data / "paper" / "orb-5").save(Fill("sim-3", CALL, Side.BUY, 1, 2.00, 1.1, at(10, 30)))
    _quotes(data, [
        (at(9, 58), CALL, 0.95, 1.00), (at(10, 5), CALL, 1.60, 1.65), (at(10, 8), CALL, 0.80, 0.85),
        (at(10, 11, 50), CALL, 1.40, 1.45), (at(10, 20), CALL, 2.00, 2.05),
        (at(10, 40), CALL, 0.50, 0.55), (at(15, 59, 30), "SPY", 650, 650.02),
    ])  # fmt: skip
    r = trade_paths(data, TRADING_DAY, "orb-5", now=at(12, 0))
    done, still = r["trades"]
    assert not done["open"] and done["option"] == "SPY 650 call" and not done["credit"]
    assert done["entry"] == 1.0 and done["exit"] == 1.4 and done["pnl"] == 38.8
    prices = [p["value"] for p in done["price"] if "value" in p]
    assert prices[0] == 0.95 and max(prices) == 1.6 and min(prices) == 0.8 and prices[-1] == 1.4
    assert done["times"][0] % 86400 == (10 * 60) * 60 + 30 and len(done["times"]) <= 302
    assert [f["buy"] for f in done["fills"]] == [True, False]
    # still open: bought at $2.00, the bid since 10:40 $0.50; to noon (the time asked for)
    assert still["open"] and still["closed"] is None and still["exit"] is None
    assert still["entry"] == 2.0 and still["price"][-1]["value"] == 0.5
    assert still["pnl"] == -150.0 and not still["after_fees"]  # before the fees to close
    assert still["times"][-1] % 86400 == 12 * 3600
    client = TestClient(create_app(data))
    got = client.get("/api/trade-paths", params={"day": TRADING_DAY, "strategy": "orb-5"})
    assert got.status_code == 200 and len(got.json()["trades"]) == 2
    missing = client.get("/api/trade-paths", params={"day": TRADING_DAY, "strategy": "nobody"})
    assert missing.status_code == 404


def test_every_timeframe_is_served_for_a_day(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    got = client.get("/api/timeframes", params={"day": str(TRADING_DAY)}).json()
    assert got["day"] == str(TRADING_DAY) and {r["frame"] for r in got["rows"]} >= {"1m"}
    assert client.get("/api/timeframes", params={"day": "2026-09-01"}).json()["rows"] == []
    assert client.get("/api/timeframes", params={"day": "soon"}).status_code == 400


def test_the_fear_gauge_is_served_and_empty_before_its_first_evening(tmp_path):
    client = TestClient(create_app(_data(tmp_path)))
    got = client.get("/api/fear", params={"day": str(TRADING_DAY)}).json()
    assert got["latest"] is None and got["history"] == []
