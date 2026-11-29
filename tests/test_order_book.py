import numpy as np
import pytest

from spy0dte import order_book as ob


def _day(seed=0, mid=None):
    rng = np.random.default_rng(seed)
    n = ob.SESSION
    s = {}
    for k in range(ob.LEVELS):
        s[f"bid_sz_{k:02d}"] = rng.integers(1, 500, n).astype(float)
        s[f"ask_sz_{k:02d}"] = rng.integers(1, 500, n).astype(float)
    for name in ("cancelled_ask", "cancelled_bid", "traded_bid", "traded_ask"):
        s[name] = rng.integers(0, 100, n).astype(float)
    s["mid"] = mid if mid is not None else 600 + np.cumsum(rng.normal(0, 0.01, n))
    return s


def test_a_reading_uses_only_the_five_minutes_before_it():
    s = _day()
    ends, first = ob.readings(s)
    later = {k: v.copy() for k, v in s.items()}
    k = 3
    for name in later:
        if name != "mid":
            later[name][ends[k] :] = 9999  # what came after the reading
    _, second = ob.readings(later)
    for name in ob.READINGS:
        assert first[name][k] == pytest.approx(second[name][k])
        assert first[name][k + 1] != pytest.approx(second[name][k + 1])


def test_the_move_starts_a_second_after_the_reading_and_stays_in_the_session():
    mid = np.arange(ob.SESSION, dtype=float)
    ends = np.array([ob.FIRST, ob.SESSION - 100])
    out = ob.moves(mid, ends, 5)
    assert out[0] == 300 and np.isnan(out[1])


def test_a_reading_that_leads_the_move_is_found_and_noise_is_not():
    rng = np.random.default_rng(1)
    days = {}
    for d in range(40):
        s = _day(seed=d)
        # buyers' or sellers' turns lasting 20 minutes: the book leans, and SPY follows
        regime = np.repeat(rng.choice([-1.0, 1.0], ob.SESSION // 1200 + 1), 1200)[: ob.SESSION]
        s["bid_sz_00"] = 300 + 150 * regime + rng.integers(0, 50, ob.SESSION)
        s["ask_sz_00"] = 300 - 150 * regime + rng.integers(0, 50, ob.SESSION)
        s["mid"] = 600 + np.cumsum(0.002 * regime + rng.normal(0, 0.01, ob.SESSION))
        days[str(d)] = ob.day_rhos(s)
    found = {t["test"]: t for t in ob.judge(days)}
    assert found["top_5"]["finalist"] and found["top_5"]["mean_rho"] > 0
    assert not found["pulled_30"]["finalist"]  # cancels here are noise


def test_the_check_runs_once(tmp_path):
    path = tmp_path / ob.CHECK_FILE
    path.parent.mkdir(parents=True)
    path.write_text("{}")
    with pytest.raises(SystemExit, match="never run again"):
        ob.check(tmp_path)
    assert ob.TRIED == 15
