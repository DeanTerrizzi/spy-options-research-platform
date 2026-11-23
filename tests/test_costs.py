from datetime import UTC

from conftest import CALL, TRADING_DAY, at

from spy0dte import costs
from spy0dte.models import Fill, Side
from spy0dte.paper import FillLog


def _data(tmp_path):
    quotes = tmp_path / "quotes"
    quotes.mkdir()
    rows = [(at(10, 0), 1.00, 1.04), (at(10, 5), 1.28, 1.30), (at(11, 0), 0.50, 0.60)]
    quotes.joinpath(f"{TRADING_DAY}.csv").write_text(
        "ts,symbol,bid,ask\n"
        + "".join(f"{t.astimezone(UTC).isoformat()},{CALL},{b},{a}\n" for t, b, a in rows)
    )
    log = FillLog(tmp_path / "paper" / "orb")
    log.save(Fill("a", CALL, Side.BUY, 1, 1.04, 1.12, at(10, 0, 1)))  # at the ask: mid 1.02
    log.save(Fill("b", CALL, Side.SELL, 1, 1.28, 0.12, at(10, 5, 1)))  # at the bid: mid 1.29
    return tmp_path


def test_a_trade_split_into_the_idea_spread_and_fees(tmp_path):
    day = costs.day_costs(_data(tmp_path), TRADING_DAY)["orb"]
    assert day["trades"] == 1 and day["fills"] == 2 and day["off_quote"] == 0
    assert day["fees"] == 1.24 and day["spread"] == 3.0  # $2 in, $1 out
    assert day["net"] == round(128 - 104 - 1.24, 2)
    assert day["mid"] == round(day["net"] + 1.24 + 3.0, 2) == 27.0  # 1.02 to 1.29


def test_expiring_options_cross_no_spread_and_days_add_up(tmp_path):
    data = _data(tmp_path)
    log = FillLog(data / "paper" / "fade")
    log.save(Fill("c", CALL, Side.BUY, 1, 0.60, 1.12, at(11, 0, 1)))
    log.save(Fill(f"expired-{CALL}", CALL, Side.SELL, 1, 0.0, 0.0, at(16, 0)))
    assert costs.update(data, at(12, 0), lambda m: None) == []  # not over yet
    assert costs.update(data, at(17, 0), lambda m: None) == [TRADING_DAY]
    s = costs.summary(data)
    fade = next(r for r in s["strategies"] if r["name"] == "fade")
    assert fade["spread"] == 5.0 and fade["net"] == -61.12  # only the buy crossed it
    assert s["total"]["trades"] == 2 and s["green_at_mid"] == 1
    assert costs.summary(data, "orb")["total"]["trades"] == 1


def test_each_trade_is_placed_by_its_price_and_by_how_long_it_was_held(tmp_path):
    data = _data(tmp_path)
    log = FillLog(data / "paper" / "fade")
    log.save(Fill("c", CALL, Side.BUY, 1, 0.60, 1.12, at(11, 0, 1)))
    log.save(Fill(f"expired-{CALL}", CALL, Side.SELL, 1, 0.0, 0.0, at(16, 0)))
    day = costs.day_costs(data, TRADING_DAY)
    quick = {"trades": 1, "wins": 1, "net": 22.76, "fees": 1.24, "spread": 3.0, "mid": 27.0,
             "moved": 27.0}  # fmt: skip
    assert day["orb"]["by"] == {"price": {"$1 to $2": quick}, "hold": {"5 to 15 minutes": quick}}
    assert list(day["fade"]["by"]["price"]) == ["under $1"]
    assert day["fade"]["by"]["hold"]["over an hour"]["moved"] == 55.0  # it lost $55 at the midpoint
    costs.update(data, at(17, 0), lambda m: None)
    by = costs.summary(data)["by"]
    assert [g["label"] for g in by["price"]] == ["under $1", "$1 to $2"]  # in the groups' order
    cheap, dearer = by["price"]
    assert (cheap["trades"], cheap["mid_per_trade"], cheap["net_per_trade"]) == (1, -55.0, -61.12)
    # The same few dollars of costs are a bigger share of a trade that moves less
    assert (cheap["cost_per_trade"], cheap["cost_share"]) == (6.12, 0.111)
    assert (dearer["cost_per_trade"], dearer["cost_share"]) == (4.24, 0.157)
    assert [g["label"] for g in by["hold"]] == ["5 to 15 minutes", "over an hour"]
    assert [g["label"] for g in costs.summary(data, "orb")["by"]["hold"]] == ["5 to 15 minutes"]
    report = costs.format_summary(costs.summary(data))
    assert "By the option's price" in report and "(few trades)" in report
    # A day saved before the breakdowns existed adds nothing to them, and breaks nothing
    import json

    saved = data / "costs" / f"{TRADING_DAY}.json"
    old = json.loads(saved.read_text())
    for row in old["strategies"].values():
        del row["by"]
    saved.write_text(json.dumps(old))
    s = costs.summary(data)
    assert s["by"] == {"price": [], "hold": []} and s["total"]["trades"] == 2


def test_where_a_trade_is_placed():
    from datetime import timedelta
    from types import SimpleNamespace

    def trade(symbol, minutes, pnl=10.0):
        return SimpleNamespace(symbol=symbol, opened=at(10, 0), closed=at(10, 0) + minutes, pnl=pnl)

    def bought(price):
        return [Fill("a", CALL, Side.BUY, 1, price, 1.0, at(10, 0))]

    def where(price, minutes):
        return costs.placed(trade(CALL, timedelta(minutes=minutes)), bought(price), {})[:2]

    assert where(0.99, 1.9) == ("under $1", "under 2 minutes")
    assert where(1.00, 2) == ("$1 to $2", "2 to 5 minutes")
    assert where(3.99, 14.9) == ("$2 to $4", "5 to 15 minutes")
    assert where(4.00, 59) == ("over $4", "15 to 60 minutes")
    assert where(12.0, 60) == ("over $4", "over an hour")
    # A spread comes in at a credit, not a price: it's kept apart
    spread = trade(f"{CALL}/{CALL[:-8]}00652000", timedelta(minutes=30))
    assert costs.placed(spread, bought(0.4), {})[0] == "spreads"
    # Its parts: what it made at the midpoint is the net with its own costs added back
    fills = bought(1.5)
    parts = costs.placed(trade(CALL, timedelta(minutes=3), -20.0), fills, {id(fills[0]): 2.0})[2]
    assert (parts["fees"], parts["spread"], parts["mid"], parts["moved"]) == (1.0, 2.0, -17.0, 17.0)


def _priced(tmp_path, name="vwap-pullback", spot_end=651.0, sold=False):
    """A day where SPY climbs a dollar in five minutes and a call is priced by Black and
    Scholes at a steady volatility, its bid and ask a cent around that."""
    from spy0dte.options import SECONDS_PER_YEAR, black_scholes

    quotes = tmp_path / "quotes"
    quotes.mkdir(exist_ok=True)
    rows = []
    for m in range(7):
        t = at(10, m)
        spot = 650 + (spot_end - 650) * min(m, 5) / 5
        years = (at(16, 0) - t).total_seconds() / SECONDS_PER_YEAR
        value = black_scholes(spot, 650, years, 0.2, "C")
        rows.append(f"{t.astimezone(UTC).isoformat()},SPY,{spot - 0.01:.2f},{spot + 0.01:.2f}\n")
        rows.append(
            f"{t.astimezone(UTC).isoformat()},{CALL},{value - 0.005:.3f},{value + 0.005:.3f}\n"
        )
    quotes.joinpath(f"{TRADING_DAY}.csv").write_text("ts,symbol,bid,ask\n" + "".join(rows))
    log = FillLog(tmp_path / "paper" / name)
    first, last = (Side.SELL, Side.BUY) if sold else (Side.BUY, Side.SELL)
    log.save(Fill("a", CALL, first, 1, 1.0, 1.12, at(10, 0, 1)))
    log.save(Fill("b", CALL, last, 1, 1.0, 0.12, at(10, 5, 1)))
    return tmp_path


def test_a_trade_split_by_the_greeks_adds_up_to_its_result_at_the_midpoint(tmp_path):
    day = costs.day_costs(_priced(tmp_path), TRADING_DAY)["vwap-pullback"]
    g = day["greeks"]
    assert g["trades"] == 1
    parts = sum(g[k] for k in costs.GREEKS)
    assert abs(parts - day["mid"]) < 0.011  # every dollar at the midpoint accounted for
    assert g["delta"] > 40  # SPY up $1 with a call near 0.5 delta: some $50 a contract
    assert 0 < g["gamma"] < 5 and g["time"] < 0  # the curve helps a little; time takes
    assert abs(g["vol"]) < 0.5 and abs(g["other"]) < 0.5  # a steady volatility: next to none
    assert (g["net"], g["fees"]) == (day["net"], day["fees"])  # the same trades' costs beside


def test_a_sold_option_earns_the_time_decay_and_pays_for_the_move(tmp_path):
    g = costs.day_costs(_priced(tmp_path, sold=True), TRADING_DAY)["vwap-pullback"]["greeks"]
    assert g["delta"] < -40 and g["gamma"] < 0 and g["time"] > 0


def test_the_greeks_by_style_and_without_spy_quotes(tmp_path):
    data = _priced(tmp_path)
    costs.update(data, at(17, 0), lambda m: None)
    found = costs.summary(data)["greeks"]
    assert [g["style"] for g in found] == ["scalp", "all"]
    scalp = found[0]["per_trade"]
    assert scalp["mid"] == round(sum(scalp[k] for k in costs.GREEKS), 2)
    assert "By the Greeks" in costs.format_summary(costs.summary(data))
    # Without SPY's quotes nothing is split, and nothing breaks
    (tmp_path / "other").mkdir()
    assert costs.day_costs(_data(tmp_path / "other"), TRADING_DAY)["orb"]["greeks"]["trades"] == 0
