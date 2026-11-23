"""Why the big days moved (big_move_days.py, docs/BIG-MOVE-DAYS.md)."""

from datetime import UTC, datetime, timedelta

from spy0dte import big_move_days as bm


def test_a_day_is_cut_into_its_legs_at_each_turn_back_by_a_third():
    up = [100 + k * 0.1 for k in range(60)]  # to 105.9
    down = [up[-1] - k * 0.1 for k in range(1, 31)]  # back 3.0: half the range
    legs = bm.legs(up + down)
    assert legs == [(0, 59), (59, 89)]
    assert bm.legs([100.0] * 10) == [(0, 9)]  # a flat day is one leg
    wiggle = [100 + (0.1 if k % 2 else 0) for k in range(100)] + [100 + k for k in range(1, 6)]
    assert len(bm.legs(wiggle)) == 1  # a wiggle smaller than a third of the range isn't a turn


def test_the_night_is_reckoned_from_the_close_before_with_whole_half_hours_only():
    start = datetime(2026, 11, 13, 21, 0, tzinfo=UTC)  # 4 PM in New York
    bars = [(start - bm.BAR, 99, 100, 99, 100.0)]
    bars += [(start + k * bm.BAR, 100, 101, 98, 100 - k * 0.5) for k in range(4)]
    found = bm.night(bars, start, start + 4 * bm.BAR)
    assert [round(found[k], 2) for k in ("move", "high", "low")] == [-1.5, 1.0, -2.0]
    cut = bm.night(bars, start, start + 2 * bm.BAR + timedelta(minutes=10))
    assert round(cut["move"], 2) == -0.5  # a half hour not over by the end isn't counted


def test_a_story_counts_only_headlines_about_the_market():
    found = [{"title": "Chip stocks slide as Nvidia falls"},
             {"title": "Fed's Warsh says rates may rise; stocks dip"},
             {"title": "Recipe: the perfect chocolate chip cookie"},
             {"title": "Chipotle stock jumps on earnings"}]  # fmt: skip
    themes = bm.themes_of(found)
    assert themes["ai_chips"] == 1 and themes["fed_rates"] == 1 and themes["earnings"] == 1


def test_each_big_day_is_set_against_the_ordinary_mornings_nearest_it():
    def day(name, paid, gap, es):
        return {"day": name, "paid": paid, "ran": 2.0 if paid else 0.5, "change": gap,
                "gap": gap, "night": {"ES": {"move": es}, "NQ": {"move": es * 2}},
                "briefing": {"vix_change": 1.0, "score": -0.5}}  # fmt: skip

    found = [day("a", True, -0.6, -0.6), day("b", False, -0.5, -0.6), day("c", False, 0.9, 0.8)]
    near = bm.lookalikes(found, most=1)
    assert [n["day"] for n in near] == ["a"] and near[0]["alike"][0]["day"] == "b"
