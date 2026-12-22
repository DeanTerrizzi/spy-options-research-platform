import json
from datetime import date

import pytest

from spy0dte import day_review as dr


def review(day: str = "2026-12-21", **over) -> dict:
    r = {
        "day": day,
        "format": dr.FORMAT,
        "market": {
            "prev_close": 727.32, "open": 731.34, "high": 733.45, "low": 728.35, "close": 731.57,
            "change": 0.58, "range": 0.7, "range_vs_usual": 0.39, "gap": 0.55,
            "open_place": 0.6, "close_place": 0.63, "straddle": 3.55, "straddle_pnl": -229.49,
            "net_move": 0.85, "ran": 0.24, "paid": False, "markets": {"SMH": -0.7, "QQQ": -0.3},
            "events": [], "before": "2026-12-18", "moved": "SPY moved 0.70% from its low to its "
            "high, quieter than 69% of days since 2023.", "moved_more": 0.69,
            "themes": {"ai_chips": 52}, "legs": [{"from": "10:58", "to": "12:17", "min": 79,
                                                 "pct": -0.63, "heads": []}],
            "high_at": "09:32", "low_at": "12:14",
        },
        "morning": {"flag": {"flag": "quiet", "chance": 0.07, "big": False},
                    "gamma": {"net": 2372, "short": False}, "breaks": [["10:05", -1]]},
        "paper": {
            "trading": 122, "traded": 75, "trades": 184, "won": 16, "pnl": -5671.58, "green": 10,
            "loss_limit": 200.0, "at_loss_limit": 4,
            "greeks": {"delta": -4692, "gamma": 1673, "time": -1496, "vol": -715, "spread": 206,
                       "fees": 238},
            "by_side": {"call": [100, 11, -2531.0], "put": [81, 4, -3105.0]},
            "by_ending": {"stopped": [158, 0, -6254.0], "target": [11, 11, 607.0]},
            "by_half_hour": {"10:00": [40, 4, -2019.0], "12:00": [21, 6, 237.0]},
            "by_chosen_exit": {"no target": [141, 5, -4940.0]},
            "first": [75, -3550.0], "later": [109, -2121.0],
            "best": [[165.0, "gamma-fade", 5]], "worst": [[-201.0, "cci-breakout", 4]],
        },
        "live_vs_backtest": {"live": -5672.0, "backtest": -5415.0, "matched": 165,
                             "matched_diff": -32.0, "only_live": 19, "only_backtest": 16},
        "own_exits": {"strategies": 108, "own": [225, -372.0], "chosen": [172, -5115.0]},
        "hindsight": {"held_to_345_no_stop": [191, -12422.0], "after_flag": [178, -5262.0]},
        "running": {"grade": "good", "steps": 44, "troubles": [], "messages": [
            ["08:00", "SPY bot: your Mac is up", "Awake"]]},
    }  # fmt: skip
    r.update(over)
    return r


def test_title_says_how_big_its_shape_and_the_result():
    assert dr.title(review()) == "Monday, December 21, 2026: a quiet day, +0.58%, −$5,672"
    m = {**review()["market"], "open_place": 0.1, "close_place": 0.95, "moved_more": 0.06,
         "change": 3.3}  # fmt: skip
    assert dr.title(review(market=m)) == (
        "Monday, December 21, 2026: a big up-trend day, +3.30%, −$5,672"
    )
    choppy = {**m, "open_place": 0.5, "close_place": 0.5, "moved_more": 0.4,
              "legs": [{"from": "09:30", "to": "09:40", "min": 10, "pct": 0.1}] * 8}  # fmt: skip
    assert dr.title(review(market=choppy)).startswith("Monday, December 21, 2026: a choppy day")
    assert dr.title({"day": "2026-12-21"}) == "Monday, December 21, 2026"


def test_sections_word_every_part_and_the_table():
    parts = {s["title"]: s for s in dr.sections(review())}
    assert list(parts) == ["The market", "What the morning said", "The paper trades",
                           "Live against the backtest", "Could it have done better?",
                           "The running"]  # fmt: skip
    morning = " ".join(parts["What the morning said"]["lines"])
    assert "so it was right" in morning and "10:05 down" in morning and "(+2,372)" in morning
    better = " ".join(parts["Could it have done better?"]["lines"])
    assert "the own exits would have done $4,743 better" in better
    assert "nothing after the 9:45 quiet flag" in better
    table = parts["The paper trades"]["table"]
    assert table[0] == ["Sorted by", "Trades", "Won", "Result"]
    assert ["Calls", "100", "11", "−$2,531"] in table
    assert ["Worst half hour to enter: 10:00", "40", "4", "−$2,019"] in table
    assert "−$5,672" in parts["The paper trades"]["lines"][0]
    md = dr.markdown(review())
    assert md.startswith("## Monday, December 21, 2026") and "| Calls | 100 | 11 | −$2,531 |" in md


def test_a_part_that_cant_be_worded_doesnt_cost_the_rest():
    r = review(market={"open": 1.0})  # the rest of the market's facts missing
    parts = {s["title"]: s["lines"] for s in dr.sections(r)}
    assert parts["The market"][0].startswith("(This part couldn't be worded")
    assert "The paper trades" in parts
    # no hindsight flag line when the flag wasn't quiet
    usual = review(morning={"flag": {"flag": "usual", "chance": 0.2}})
    better = {s["title"]: s["lines"] for s in dr.sections(usual)}["Could it have done better?"]
    assert not any("quiet flag" in line for line in better)


def test_ending_sorts_how_a_trade_ended():
    assert dr.ending("stop hit") == "stopped"
    assert dr.ending("the option is down $1.00") == "stopped"
    assert dr.ending("spread loss reached 1.0x the credit") == "stopped"
    assert dr.ending("target reached") == "target"
    assert dr.ending("spread kept 25% of the credit") == "target"
    assert dr.ending("closed by the bot (the day's end or a news pause)") == "day's end"
    assert dr.half_hour("10:29:59") == "10:00" and dr.half_hour("10:30:00") == "10:30"


def test_fit_is_least_squares_with_the_intercepts_error():
    xs = [-200.0, -100.0, 0.0, 100.0, 300.0]
    ys = [22 * x + 500 for x in xs]
    fit = dr._fit(xs, ys)
    assert fit["beta"] == 22.0 and fit["alpha"] == 500 and fit["alpha_se"] == 0
    assert fit["corr"] == pytest.approx(1.0)
    assert dr._fit([1.0, 2.0], [1.0, 2.0]) is None


def test_so_far_counts_the_kept_reviews_and_the_flags_record(tmp_path):
    folder = tmp_path / dr.FOLDER
    folder.mkdir()
    for day, straddle, pnl in (("2026-12-17", 500.0, 11500.0), ("2026-12-18", 100.0, 2700.0)):
        r = review(day, market={"straddle_pnl": straddle}, paper={"pnl": pnl})
        (folder / f"{day}.json").write_text(json.dumps(r))
    (folder / "2026-12-16.json").write_text(json.dumps({"day": "2026-12-16"}))  # by hand: no format
    forward = {"2026-12-18": {"flag": "quiet", "bot": {"after": [100, 2000.0]}},
               "2026-12-21": {"flag": "quiet", "bot": {"after": [178, -5262.0]}},
               "2026-12-22": {"flag": "big", "bot": {"after": [1, 9.0]}}}  # fmt: skip
    (tmp_path / "research").mkdir()
    (tmp_path / "research" / "big-days-forward.json").write_text(json.dumps(forward))
    this = review(market={"straddle_pnl": -200.0}, paper={"pnl": -3900.0})
    s = dr.so_far(tmp_path, date(2026, 12, 21), this)
    assert s["days"] == 3 and s["from"] == "2026-12-17" and s["green"] == 2
    assert s["paper"] == pytest.approx(10300.0)
    assert s["as_straddles"]["beta"] == 22.0 and s["as_straddles"]["agree"] == 3
    assert s["exits"] == {"days": 3, "own": -1116.0, "chosen": -15345.0, "chosen_better": 0}
    assert s["flags"] == {"quiet": [2, -3262.0, 1]}  # 12/22's isn't counted on 12/21
    assert s["live_minus_backtest"] == pytest.approx(-771.0)
    words = " ".join(dr._so_far_lines({"so_far": s}))
    assert "moved like 22.0 straddles" in words and "green on 1 of 2" in words


def test_running_counts_only_the_steps_done(tmp_path):
    record = {"steps": [{"doing": "score the day", "status": "ok"},
                        {"doing": "keep SPY's night", "status": "failed", "detail": "DNS"},
                        {"doing": "review the day", "status": "running"}]}  # fmt: skip
    r = dr.running(tmp_path, date(2026, 12, 21), record)
    assert r["steps"] == 2 and r["troubles"] == [["keep SPY's night", "failed", "DNS"]]


def test_read_and_the_page(tmp_path):
    from fastapi.testclient import TestClient

    from spy0dte.app.server import create_app

    assert dr.read(tmp_path, date(2026, 12, 21)) == {"day": "2026-12-21", "found": False}
    (tmp_path / dr.FOLDER).mkdir()
    dr.path_of(tmp_path, date(2026, 12, 21)).write_text(json.dumps(review()))
    got = dr.read(tmp_path, date(2026, 12, 21))
    assert got["found"] and got["title"].endswith("−$5,672")
    (tmp_path / "scoreboard").mkdir()
    client = TestClient(create_app(tmp_path))
    page = client.get("/api/review?day=2026-12-21").json()
    assert page["found"] and page["sections"][0]["title"] == "The market"
    assert client.get("/api/review?day=2026-12-18").json()["found"] is False


def test_the_evening_summary_is_handed_the_review(tmp_path):
    from spy0dte import evening_summary

    assert evening_summary._review(tmp_path, date(2026, 12, 21)) is None
    (tmp_path / dr.FOLDER).mkdir()
    dr.path_of(tmp_path, date(2026, 12, 21)).write_text(json.dumps(review()))
    got = evening_summary._review(tmp_path, date(2026, 12, 21))
    assert got["headline"].startswith("Monday, December 21")
    assert set(got) == {"headline", "Could it have done better?"}


def test_keep_says_when_theres_no_recording(tmp_path):
    assert dr.keep(tmp_path, date(2026, 12, 21)) == "no recording of 2026-12-21: no review"
