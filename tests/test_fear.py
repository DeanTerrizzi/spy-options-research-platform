import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from spy0dte import fear


def _parts(n=400, seed=0):
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2022-01-03", periods=n)
    return pd.DataFrame({name: rng.normal(0, 1, n) for name in fear.PARTS}, index=days)


def test_each_part_is_ranked_against_the_year_before_and_fear_is_always_low():
    p = _parts()
    p.iloc[-1] = 10.0  # the highest of every part on the last day
    s = fear.scores(p)
    assert s["momentum"].iloc[-1] == 100 and s["volatility"].iloc[-1] == 0  # VIX high: fear
    assert s["put_call"].iloc[-1] == 0
    later = p.copy()
    later.iloc[-1] = -10.0  # what a later day does changes no earlier score
    assert fear.scores(later).iloc[:-1].equals(s.iloc[:-1])


def test_the_gauge_needs_five_parts_and_the_bands_are_cnns():
    p = _parts()
    p.loc[p.index[-1], ["strength", "breadth", "put_call"]] = np.nan
    g = fear.gauge(p)
    assert np.isnan(g.iloc[-1]) and not np.isnan(g.iloc[-2])
    assert [fear.band_of(x) for x in (10, 30, 50, 60, 90)] == [
        "extreme fear", "fear", "neutral", "greed", "extreme greed"]  # fmt: skip
    assert fear.band_of(float("nan")) is None


def test_a_session_is_shown_the_gauge_at_the_close_before_it(tmp_path):
    path = tmp_path / fear.GAUGE_FILE
    path.parent.mkdir(parents=True)
    kept = (("2026-11-24", 30.0), ("2026-11-25", 20.0), ("2026-11-27", 15.0))
    days = [{"day": d, "gauge": g, "band": fear.band_of(g), "scores": {}, "values": {}}
            for d, g in kept]  # fmt: skip
    path.write_text(json.dumps({"made": "2026-11-28", "days": days}))
    got = fear.reading(tmp_path, date(2026, 11, 27))
    assert got["latest"]["day"] == "2026-11-25" and [h["gauge"] for h in got["history"]] == [30, 20]
    assert fear.reading(tmp_path, date(2026, 11, 24))["latest"] is None
    assert fear.reading(tmp_path / "nothing", date(2026, 11, 27))["latest"] is None


def test_the_stocks_gain_the_days_since_the_last_kept(tmp_path):
    source = tmp_path / fear.STOCKS
    source.parent.mkdir(parents=True)
    ones = np.ones((2, 2), dtype=np.float32)
    np.savez(source, symbols=np.array(["AAA", "BBB"]),
             days=np.array(["2026-11-24", "2026-11-25"]), close=ones, volume=ones)  # fmt: skip

    def get(url, keys):
        assert "AAA%2CBBB" in url or "AAA,BBB" in url
        return {"bars": {"AAA": [{"t": "2026-11-27T05:00:00Z", "c": 7.5, "v": 100}]},
                "next_page_token": None}  # fmt: skip

    added = fear.extend_stocks(tmp_path, keys=("k", "s"), get=get, today=date(2026, 11, 30),
                               log=lambda s: None)  # fmt: skip
    z = np.load(tmp_path / fear.STOCK_FILE)
    assert added == 1 and list(z["days"])[-1] == "2026-11-27"
    assert z["close"][0, -1] == pytest.approx(7.5) and np.isnan(z["close"][1, -1])
    assert np.load(source)["close"].shape == (2, 2)  # the study's own file stays as it is


def test_the_check_runs_once(tmp_path):
    path = tmp_path / fear.FOLDER / "check.json"
    path.parent.mkdir(parents=True)
    path.write_text("{}")
    with pytest.raises(SystemExit, match="never run again"):
        fear.check(tmp_path)
    assert fear.tried(17) == 27
