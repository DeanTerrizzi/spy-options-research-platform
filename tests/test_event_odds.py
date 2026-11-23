"""Event odds (event_odds.py): the live bot's jolt rule, moves signed the event's way, topics from
headlines, matches from the event's own kind, and the live recorder's bars as minutes. No network,
nothing from data/."""

from datetime import date

from spy0dte import event_odds as eo


def _bars(prices: dict[int, float]) -> list[tuple]:
    return [(m, p, p, p, p, 100.0) for m, p in sorted(prices.items())]


def test_a_jolt_is_the_live_bots_sharp_move_and_one_per_quarter_hour():
    prices = {m: 500.0 for m in range(0, 60)}
    prices |= {20: 500.5, 21: 501.0, 22: 501.4}  # +0.28% within 5 minutes, known at 23
    prices |= {m: 501.4 for m in range(23, 60)}
    prices[30] = 500.0  # back down again soon after: within the 15 minutes, not counted
    found = eo.jolts_of(_bars(prices))
    assert len(found) == 1
    start, end, p0, p1 = found[0]
    assert end == 23 and p0 == 500.0 and p1 == 501.4


def test_what_came_after_is_signed_the_events_way():
    prices = {m: 500.0 - 0.1 * max(0, m - 10) for m in range(0, 390)}  # falling all day
    after = eo.aftermath(_bars(prices), usual=5.0, card=10, side=-1)  # a move down: kept going
    assert after["cont_30"] > 0 and after["pct_close"] > 0
    after_up = eo.aftermath(_bars(prices), usual=5.0, card=10, side=1)
    assert after_up["cont_30"] < 0


def test_a_jolts_topic_comes_from_its_headlines():
    assert eo.topic_of([]) == "no headline"
    assert eo.topic_of(["Powell says the Fed is in no hurry to cut rates"]) == "fed"
    assert eo.topic_of(["Shares of a retailer rose"]) == "other news"
    assert eo.topic_of(["New tariffs on imports", "Trade war fears"]) == "tariffs"


def test_the_calendars_names_map_to_the_tables_families():
    assert eo.family_of_calendar("Non-Farm Employment Change") == "payrolls"
    assert eo.family_of_calendar("Core CPI m/m") == "cpi"
    assert eo.family_of_calendar("Prelim UoM Consumer Sentiment") == "michigan"
    assert eo.family_of_calendar("Natural Gas Storage") is None


def test_matches_come_from_the_events_own_family_or_its_group():
    def release(family, group, z, reaction, day="2024-01-02"):
        return {"kind": "release", "family": family, "group": group, "z": z,
                "reaction": reaction, "day": day, "at": "08:30", "cont_60": 1.0,
                "pct_60": 0.1}  # fmt: skip

    past = [release("cpi", "big before the open", z / 10, 0.1) for z in range(20)]
    past += [release("ppi", "big before the open", 0.0, 0.1) for _ in range(5)]
    found, label = eo.matches(release("cpi", "big before the open", 1.0, 0.1), past)
    assert (
        label == "cpi" and len(found) == eo.K_RELEASE and all(m["family"] == "cpi" for m in found)
    )
    assert abs(found[0]["z"] - 1.0) < 1e-9  # the nearest surprise first
    found, label = eo.matches(release("pce", "big before the open", 0.0, 0.1), past)
    assert label == "big before the open"  # too few PCE mornings: its group's


def test_the_live_recorders_bars_become_minutes(tmp_path):
    folder = tmp_path / "bars"
    folder.mkdir()
    rows = ["start,end,open,high,low,close,volume"]
    # 9:30:00 and 9:30:05 New York (14:30 UTC in November), then 9:31:00
    for t, o, h, lo, c in (("14:30:00", 500, 501, 499.5, 500.5), ("14:30:05", 500.5, 502, 500, 501),
                           ("14:31:00", 501, 501.2, 500.8, 501.1)):  # fmt: skip
        rows.append(f"2026-11-09T{t}+00:00,2026-11-09T{t}+00:00,{o},{h},{lo},{c},10")
    (folder / "2026-11-09.csv").write_text("\n".join(rows) + "\n")
    minutes = eo._live_minutes(tmp_path, date(2026, 11, 9))
    assert minutes == [(0, 500.0, 502.0, 499.5, 501.0, 20.0), (1, 501.0, 501.2, 500.8, 501.1, 10.0)]
