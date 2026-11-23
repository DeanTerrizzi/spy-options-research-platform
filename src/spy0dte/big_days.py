"""Spotting a big day early (docs/BIG-DAYS.md: the owner's 2026-11-10 "spot a big move day early ...
doesn't have to be perfect but should be at least somewhat accurate"): at each decision time of the
morning, how well a day that's simply big, and one bigger than its options priced, can be told,
from facts that exist on every day since 2020; walk-forward on the exploring years (2020-2024),
and what buying the same-day straddle on the flagged days did. Its one rule is checked once on
2025-2026. It only measures.

    uv run python -m spy0dte.big_days --rows       # each day's facts and targets
    uv run python -m spy0dte.big_days --explore
"""

from __future__ import annotations

import argparse
import json
import math
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np

from spy0dte import day_types, history
from spy0dte.models import ET

FOLDER = Path("research")
ROWS = FOLDER / "big-days-rows.json"
FILE = FOLDER / "big-days.json"
CHECK_FILE = FOLDER / "big-days-check.json"
EXPLORE = (date(2020, 1, 2), date(2024, 12, 31))
CHECK = (date(2025, 1, 2), date(2026, 11, 6))
TIMES = {"open": time(9, 31), "0945": time(9, 45), "1000": time(10, 0), "1030": time(10, 30),
         "1100": time(11, 0)}  # fmt: skip
EXIT = time(15, 45)
USUAL = 20  # days the usual range is the average of
BIG_PCT, BIG_OVER = 70, 250  # big: above the 70th percentile of the 250 days before
WARM = 250  # days that only train
REFIT = 21
KEEP_FACTS = 8
SHARES = (0.1, 0.2, 0.3)
CUTOFF_DAYS, CUTOFF_LEAST = 250, 60  # a flag's cutoff: the forecasts of the days before
Z = 1.645


def _minute(t: time) -> int:
    return t.hour * 60 + t.minute - 570


def spy_minutes(data_dir: Path, day: date) -> list:
    """SPY's regular-hours minutes: the fresh years' folder through 2022, the history after."""
    root = data_dir / history.HISTORY_DIR / "fresh" if day.year <= 2022 else data_dir
    return history.session(history.spy_minutes(root, day)[1])


def _day_stats(data_dir: Path, day: date) -> dict | None:
    """A whole day's minutes summed up: open, close, range, and its ranges and volumes by minute."""
    return _stats_of(spy_minutes(data_dir, day), day)


def _stats_of(bars: list, day: date, whole: bool = True) -> dict | None:
    """`_day_stats` from minutes; with `whole` False, the minutes so far (a morning, live)."""
    if (whole and len(bars) < 380) or history.early_close(day) or not bars:
        return None
    by = {_minute(b.start.astimezone(ET).time()): b for b in bars}
    if 0 not in by:
        return None
    hi = lo = None
    out = {"day": str(day), "open": by[0].open, "close": bars[-1].close, "high": [], "low": [],
           "close_at": [], "volume": []}  # fmt: skip
    vol, last = 0.0, by[0]
    for m in range(390 if whole else max(by) + 1):
        b = by.get(m, last)
        last = b
        hi = b.high if hi is None else max(hi, b.high)
        lo = b.low if lo is None else min(lo, b.low)
        vol += b.volume if m in by else 0.0
        out["high"].append(b.high)
        out["low"].append(b.low)
        out["close_at"].append(b.close)
        out["volume"].append(vol)
    out["range"] = hi - lo
    return out


def _window_range(s: dict, start: int, end: int) -> float:
    return max(s["high"][start:end]) - min(s["low"][start:end])


def _quotes_at(data_dir: Path, day: date):
    """ThetaData's same-day options for `day` (else the bot's own recording, read the same
    way): a function giving the at-the-money straddle's (strike, ask, bid, mid) at a minute,
    nearest to a price; None without them."""
    from spy0dte import the_one

    kept = the_one.option_minutes(data_dir, day)
    if kept is None:
        return None
    symbols, minutes, quotes = kept
    expiry, calls, strikes = day_types._parts(np.array(symbols))
    today = expiry == str(day)
    if not today.any():
        return None
    col = {int(m): k for k, m in enumerate(minutes.tolist())}

    def straddle(at: time, spot: float | None = None, strike: float | None = None):
        k = col.get(int(datetime.combine(day, at, ET).timestamp()))
        if k is None:
            return None
        if strike is None:
            strike = float(strikes[today][np.argmin(abs(strikes[today] - spot))])
        pair = np.nonzero(today & (strikes == strike))[0]
        if len(pair) != 2:
            return None
        q = quotes[pair, k].astype(float)  # [bid, ask, sizes] in cents, -1 unquoted
        bid = np.where(q[:, 0] > 0, q[:, 0], 0.0).sum() / 100
        ask = q[:, 1].sum() / 100 if (q[:, 1] > 0).all() else None
        mid = (q[:, 0] + q[:, 1]).sum() / 200 if (q[:, :2] > 0).all() else None
        return strike, ask, bid, mid

    return straddle


def _fees() -> float:
    from spy0dte import the_one

    return 2 * the_one.fee(True, False) + 2 * the_one.fee(False, True)


def _row(args: tuple) -> dict | None:
    """One day's facts (each named for when it was known) and targets, given the days before.
    With `upto` (a decision time) and the morning's `bars`, live: the facts known by then only,
    and no targets."""
    data_dir, day_text, past, before_facts = args[:4]
    upto, bars = (args[4], args[5]) if len(args) > 4 else (None, None)
    data_dir, day = Path(data_dir), date.fromisoformat(day_text)
    s = _stats_of(bars, day, whole=False) if bars is not None else _day_stats(data_dir, day)
    straddle = _quotes_at(data_dir, day)
    if s is None or straddle is None or len(past) < USUAL:
        return None
    usual = sum(p["range"] for p in past[-USUAL:]) / USUAL
    prev = past[-1]
    row = {"day": day_text, **before_facts}
    row["size_1d"] = prev["range"] / usual
    row["size_5d"] = sum(p["range"] for p in past[-5:]) / 5 / usual
    row["size_22d"] = sum(p["range"] for p in past[-22:]) / min(22, len(past)) / usual
    row["open_gap"] = (s["open"] - prev["close"]) / usual
    row["open_gap_size"] = abs(row["open_gap"])
    fees = _fees()
    opening = straddle(time(9, 31), spot=s["close_at"][0])
    if opening is None or opening[3] is None:
        return None
    open_mid = opening[3]
    row["open_straddle_vs_usual"] = open_mid / usual
    for name, at in TIMES.items():
        m = _minute(at)  # SPY's minutes before `at` are known: indexes 0 .. m-1
        spot = s["close_at"][m - 1]
        so_far = _window_range(s, 0, m)
        if name != "open":
            row[f"range_so_far_{name}"] = so_far / usual
            row[f"move_so_far_{name}"] = abs(spot - s["open"]) / usual
            row[f"surprise_{name}"] = so_far / open_mid
            row[f"close_place_{name}"] = (spot - min(s["low"][:m])) / so_far if so_far else 0.5
            usual_vol = np.mean([p["volume"][m - 1] for p in past[-USUAL:]])
            row[f"volume_so_far_{name}"] = s["volume"][m - 1] / usual_vol if usual_vol else None
            moves = np.diff(np.log(s["close_at"][:m]))
            day_rv = math.sqrt(float(np.sum(moves**2)) * 390 / max(len(moves), 1))
            implied = open_mid / (0.8 * s["open"])  # a straddle is about 0.8 of a day's sigma
            row[f"rv_vs_iv_{name}"] = day_rv / implied if implied else None
        bought = straddle(time(at.hour, at.minute + 1) if at.minute < 59 else at, spot=spot)
        if bought is None or bought[1] is None:
            continue
        strike, ask, _, mid = bought
        left_now, left_open = 390 - m, 389
        if name != "open" and mid:
            row[f"reprice_{name}"] = mid / (open_mid * math.sqrt(left_now / left_open))
        if mid:
            row[f"straddle_vs_usual_{name}"] = mid / usual
        if upto is not None:
            if name == upto:
                break
            continue
        sold = straddle(EXIT, strike=strike)
        if sold is None:
            continue
        end = _minute(EXIT)
        rest = _window_range(s, m, end + 1)
        usual_rest = sum(_window_range(p, m, end + 1) for p in past[-USUAL:]) / USUAL
        row[f"rest_size_{name}"] = rest / usual_rest if usual_rest else None
        pnl = (sold[2] - ask) * 100 - fees
        row[f"pnl_{name}"] = pnl
        row[f"ret_{name}"] = pnl / (ask * 100)
        row[f"ret_mid_{name}"] = (sold[3] - mid) / mid if sold[3] is not None and mid else None
        row[f"cost_{name}"] = ask * 100
    return row


def _before_facts(data_dir: Path, days: list[date], spots: dict,
                  live: bool = False) -> dict[str, dict]:  # fmt: skip
    """Each day's facts known before the open that don't need its minutes: Cboe's VIX family at
    the close before, the calendar, the morning's economic releases, the dealers' gamma. `live`
    leaves out the releases and the gamma, which the live flag doesn't use (`LIVE_EXCLUDED`)."""
    from spy0dte import holidays

    cboe = day_types._cboe_closes(data_dir)
    found = [] if live else day_types.releases(data_dir, date(2016, 1, 1), days[-1])
    out = {}
    for day in days:
        prev = day - timedelta(days=1)
        if live:  # the trading day before
            while not holidays.is_trading_day(prev):
                prev -= timedelta(days=1)
        while not live and prev not in spots and (day - prev).days < 10:
            prev -= timedelta(days=1)
        f: dict = {}
        vix = cboe["VIX"].get(prev) or (_recorded_vix(data_dir, prev) if live else None)
        f["vix"] = vix
        for name in ("VIX9D", "VIX3M"):
            v = cboe[name].get(prev)
            f[f"{name.lower()}_vs_vix"] = v / vix if v and vix else None
        f["vvix"], f["skew"] = cboe["VVIX"].get(prev), cboe["SKEW"].get(prev)
        f.update(day_types.calendar_of(day))
        f["fed_today"] = int(day in _fed_days())
        since = datetime.combine(day, time(0), ET).timestamp()
        rel = day_types._release_facts(found, day, since, scheduled_until=time(9, 30))
        f["releases_high_today"] = rel["releases_high_today"]
        f["release_surprise"] = rel["release_surprise"]
        if prev in spots and not live:
            pos = day_types.positioning(data_dir, day, prev, spots[prev])
            for k in ("gex", "gex_0dte", "flip_distance"):
                f[k] = pos.get(k)
        out[str(day)] = f
    return out


def _recorded_vix(data_dir: Path, day: date) -> float | None:
    """VIX's last level on `day` in the bot's own recording (bid = ask = the level), until 4:15
    PM: for the live flag when Cboe's daily file hasn't caught up yet (it can lag a day or two,
    while its VIX9D and VIX3M don't)."""
    path = data_dir / "quotes" / f"{day}.csv"
    if not path.exists():
        return None
    last = None
    cut = datetime.combine(day, time(16, 15), ET)
    with path.open() as f:
        for line in f:
            if ",VIX," not in line:
                continue
            ts, _, bid, _ = line.rstrip().split(",")
            if datetime.fromisoformat(ts) <= cut:
                last = float(bid)
    return last


def _fed_days() -> set[date]:
    from spy0dte.trend_why import EVENTS

    return set(EVENTS["fed"])


def build_rows(data_dir: Path, first: date, last: date, processes: int = 6, log=print) -> list:
    """Every day from `first` to `last` with same-day options: its facts and targets."""
    from spy0dte import holidays

    start = first - timedelta(days=60)
    days, d = [], start
    while d <= last:
        if holidays.is_trading_day(d):
            days.append(d)
        d += timedelta(days=1)
    if not any(first <= x <= last for x in days):  # a weekend or a holiday: no day to build
        return []
    stats: dict[date, dict] = {}
    with ProcessPoolExecutor(processes) as pool:
        for day, st in zip(days, pool.map(_stats_job, [(str(data_dir), str(x)) for x in days],
                                          chunksize=8), strict=True):  # fmt: skip
            if st is not None:
                stats[day] = st
    log(f"{len(stats)} whole days of SPY's minutes.")
    spots = {day: st["close"] for day, st in stats.items()}
    wanted = [x for x in days if first <= x <= last]
    before = _before_facts(data_dir, wanted, spots)
    log("facts before the open gathered.")
    jobs = []
    for x in wanted:
        past = [stats[p] for p in sorted(stats) if p < x][-60:]
        jobs.append((str(data_dir), str(x), past, before[str(x)]))
    rows = []
    with ProcessPoolExecutor(processes) as pool:
        for row in pool.map(_row, jobs, chunksize=4):
            if row is not None:
                rows.append(row)
    log(f"{len(rows)} days with same-day options and their straddles.")
    return rows


def _stats_job(args: tuple) -> dict | None:
    return _day_stats(Path(args[0]), date.fromisoformat(args[1]))


# --- forecasting, walk-forward ---


def _facts_for(rows: list[dict], name: str) -> list[str]:
    """The facts known by decision time `name`: before the open, at the open, and `name`'s own."""
    keys = sorted({k for r in rows for k in r})
    timed = {k for k in keys for t in TIMES if k.endswith(f"_{t}")}
    targets = {"day"} | {k for k in keys if k.split("_")[0] in ("pnl", "ret", "rest", "cost")}
    targets |= {k for k in keys if k.startswith("ret_mid")}
    base = [k for k in keys if k not in timed and k not in targets]
    own = [k for k in keys if k.endswith(f"_{name}") and k not in targets]
    if name == "open":
        own = [k for k in own if k.startswith("straddle_vs_usual")]
    return base + own


def _big(rows: list[dict], name: str) -> np.ndarray:
    """1 where the rest of the day from `name` was big: above the 70th percentile of the 250 days
    before (NaN before there are 60 of them, or without the measure)."""
    sizes = [r.get(f"rest_size_{name}") for r in rows]
    out = np.full(len(rows), np.nan)
    for i, v in enumerate(sizes):
        before = [x for x in sizes[max(0, i - BIG_OVER) : i] if x is not None]
        if v is not None and len(before) >= 60:
            out[i] = float(v > np.percentile(before, BIG_PCT))
    return out


def forecast(rows: list[dict], name: str, target: str, kind: str,
             names: list[str] | None = None) -> np.ndarray:  # fmt: skip
    """Each day from the `WARM`th, forecast by a model fitted on the days before only: the
    chance it's big ("big"), the chance its straddle makes money ("priced"), or the straddle's
    return ("ret"); from `names`, or every fact known by `name`."""
    names = names or _facts_for(rows, name)
    x = np.array([[np.nan if r.get(k) is None else float(r[k]) for k in names] for r in rows])
    if target == "big":
        y = _big(rows, name)
    else:
        ret = np.array([np.nan if r.get(f"ret_{name}") is None else r[f"ret_{name}"] for r in rows])
        y = (ret > 0).astype(float) if target == "priced" else ret
        y[np.isnan(ret)] = np.nan
    out = np.full(len(rows), np.nan)
    task = "size" if target == "ret" else "trend"
    for start in range(WARM, len(rows), REFIT):
        train = np.isfinite(y[:start])
        if train.sum() < 100:
            continue
        xt, yt = x[:start][train], y[:start][train]
        cols = np.nonzero(np.isfinite(xt).sum(axis=0) >= 30)[0]
        cols = day_types._strongest(xt, yt, cols, KEEP_FACTS)
        model = day_types._model(kind, task).fit(xt[:, cols], yt)
        test = slice(start, min(start + REFIT, len(rows)))
        if task == "size":
            out[test] = model.predict(x[test, cols])
        else:
            out[test] = model.predict_proba(x[test, cols])[:, 1]
    return out


def flags(chances: np.ndarray, share: float) -> np.ndarray:
    """Flagged days: a forecast at or above the (1 - share) quantile of the forecasts of up to
    the 250 days before (at least 60 of them)."""
    out = np.zeros(len(chances), dtype=bool)
    for i, c in enumerate(chances):
        before = chances[max(0, i - CUTOFF_DAYS) : i]
        before = before[np.isfinite(before)]
        if np.isfinite(c) and len(before) >= CUTOFF_LEAST:
            out[i] = c >= np.quantile(before, 1 - share)
    return out


def _cautious(values: np.ndarray, z: float = Z) -> tuple[float, float]:
    if len(values) < 2:
        return float("nan"), float("nan")
    m = float(np.mean(values))
    return m, m - z * float(np.std(values, ddof=1)) / math.sqrt(len(values))


def judge(rows: list[dict], name: str, chances: np.ndarray, share: float, z: float = Z) -> dict:
    """Buying the straddle at `name` on the flagged days: by day (every forecast day, $0 when not
    flagged), the flagged days alone, against the average day, both halves; and the flags'
    accuracy: of the flagged days, how many were big and how many bigger than priced."""
    pnl = np.array([np.nan if r.get(f"pnl_{name}") is None else r[f"pnl_{name}"] for r in rows])
    big = _big(rows, name)
    ok = np.isfinite(chances) & np.isfinite(pnl)
    flagged = flags(np.where(ok, chances, np.nan), share) & ok
    days = np.nonzero(ok)[0]
    if not len(days) or not flagged.any():
        return {"days": int(len(days)), "flagged": 0}
    by_day = np.where(flagged[days], pnl[days], 0.0)
    mean_day, low_day = _cautious(by_day, z)
    on = pnl[flagged]
    mean_on, low_on = _cautious(on, z)
    average = float(np.mean(pnl[days]))
    _, low_vs = _cautious(on - average, z)
    half = days[len(days) // 2]
    halves = [float(np.mean(pnl[flagged & (np.arange(len(rows)) < half)]) if
                    (flagged & (np.arange(len(rows)) < half)).any() else 0.0),
              float(np.mean(pnl[flagged & (np.arange(len(rows)) >= half)]) if
                    (flagged & (np.arange(len(rows)) >= half)).any() else 0.0)]  # fmt: skip
    priced = pnl > 0
    known_big = np.isfinite(big)

    def share_of(mask):
        return round(float(big[mask & known_big].mean()), 3) if (mask & known_big).any() else None

    return {
        "days": int(len(days)), "flagged": int(flagged.sum()),
        "per_day": round(mean_day, 2), "per_day_low": round(low_day, 2),
        "flagged_mean": round(mean_on, 2), "flagged_low": round(low_on, 2),
        "every_day_mean": round(average, 2), "vs_average_low": round(low_vs, 2),
        "halves": [round(h, 2) for h in halves],
        "big_share": share_of(flagged), "big_usual": share_of(ok),
        "priced_share": round(float(priced[flagged].mean()), 3),
        "priced_usual": round(float(priced[ok].mean()), 3),
    }  # fmt: skip


def accuracy(rows: list[dict], name: str, target: str, chances: np.ndarray) -> dict:
    """How well a forecast tells its target on the forecast days: AUC and Brier skill for a
    chance, R² and rank correlation for a return."""
    from scipy.stats import spearmanr
    from sklearn.metrics import roc_auc_score

    if target == "big":
        y = _big(rows, name)
    else:
        ret = np.array([np.nan if r.get(f"ret_{name}") is None else r[f"ret_{name}"] for r in rows])
        y = (ret > 0).astype(float) if target == "priced" else ret
        y[np.isnan(ret)] = np.nan
    ok = np.isfinite(y) & np.isfinite(chances)
    if ok.sum() < 30:
        return {}
    p, t = chances[ok], y[ok]
    if target == "ret":
        resid = np.sum((t - p) ** 2)
        total = np.sum((t - np.mean(y[:WARM][np.isfinite(y[:WARM])])) ** 2)
        return {"days": int(ok.sum()), "r2": round(float(1 - resid / total), 3),
                "rho": round(float(spearmanr(p, t).statistic), 3)}  # fmt: skip
    base = float(np.nanmean(y[:WARM]))
    brier, plain = float(np.mean((p - t) ** 2)), float(np.mean((base - t) ** 2))
    return {"days": int(ok.sum()), "rate": round(float(t.mean()), 3),
            "auc": round(float(roc_auc_score(t, p)), 3),
            "brier_skill": round(1 - brier / plain, 3)}  # fmt: skip


def explore(data_dir: Path, log=print) -> dict:
    """Every decision time, target and model on the exploring days (2020-2024): the forecasts'
    accuracy, the flags', and the straddle bought on the flagged days; the rule for the check is
    the best by its cautious end that made money in both halves and beat the average day."""
    rows = [r for r in load_rows(data_dir) if r["day"] <= str(EXPLORE[1])]
    log(f"{len(rows)} exploring days, {len(rows) - WARM} forecast.")
    out: dict = {"days": len(rows), "first": rows[0]["day"], "last": rows[-1]["day"],
                 "forecast_from": rows[WARM]["day"], "times": {}}  # fmt: skip
    candidates = []
    for name in TIMES:
        box: dict = {"straddle_every_day": None, "forecasts": {}}
        pnl = [r.get(f"pnl_{name}") for r in rows[WARM:] if r.get(f"pnl_{name}") is not None]
        rets = [
            r.get(f"ret_mid_{name}") for r in rows[WARM:] if r.get(f"ret_mid_{name}") is not None
        ]
        box["straddle_every_day"] = {"days": len(pnl), "mean": round(float(np.mean(pnl)), 2),
                                     "won": round(float(np.mean(np.array(pnl) > 0)), 3),
                                     "mid_return": round(float(np.mean(rets)), 4)}  # fmt: skip
        for target in ("big", "priced", "ret"):
            for kind in ("linear", "boosted"):
                chances = forecast(rows, name, target, kind)
                acc = accuracy(rows, name, target, chances)
                result = {"accuracy": acc, "flags": {}}
                for share in SHARES:
                    j = judge(rows, name, chances, share)
                    result["flags"][f"top_{round(share * 100)}pct"] = j
                    if j.get("flagged"):
                        candidates.append((name, target, kind, share, j))
                box["forecasts"][f"{target}_{kind}"] = result
                log(f"{name} {target} {kind}: {json.dumps(acc)}")
        out["times"][name] = box
    good = [c for c in candidates if c[4]["halves"][0] > 0 and c[4]["halves"][1] > 0
            and c[4]["vs_average_low"] > 0]  # fmt: skip
    best = max(good, key=lambda c: c[4]["per_day_low"]) if good else None
    out["tried"] = len(candidates)
    out["rule"] = None if best is None else {"time": best[0], "target": best[1], "kind": best[2],
                                             "share": best[3], **best[4]}  # fmt: skip
    listed = [{"time": c[0], "target": c[1], "kind": c[2], "share": c[3], **c[4]}
              for c in candidates]  # fmt: skip
    out["best_any"] = sorted(listed, key=lambda c: -c["per_day_low"])[:10]
    path = data_dir / FILE
    path.write_text(json.dumps(out, indent=1))
    log(f"the rule for the check: {json.dumps(out['rule'])}")
    return out


CHECK_RULE = {"time": "0945", "target": "big", "kind": "boosted", "share": 0.2}  # explore's
Z_CHECK = 2.13  # one-sided 95%, allowing for the 3 day-type rules judged on the check's days


def check(data_dir: Path, processes: int = 6, log=print) -> dict:
    """The rule chosen on the exploring days, once, over 2025-01-02 to 2026-11-06
    (docs/BIG-DAYS.md): each day forecast from all the days before it; kept, never run again."""
    from scipy.stats import mannwhitneyu
    from sklearn.metrics import roc_auc_score

    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run ({path}); it isn't run again.")
    rule = CHECK_RULE
    rows = [r for r in load_rows(data_dir) if r["day"] <= str(EXPLORE[1])]
    rows += build_rows(data_dir, CHECK[0], CHECK[1], processes, log=log)
    name = rule["time"]
    chances = forecast(rows, name, rule["target"], rule["kind"])
    pnl = np.array([np.nan if r.get(f"pnl_{name}") is None else r[f"pnl_{name}"] for r in rows])
    big = _big(rows, name)
    ok = np.isfinite(chances) & np.isfinite(pnl)
    flagged = flags(np.where(ok, chances, np.nan), rule["share"]) & ok
    on_check = np.array([CHECK[0] <= date.fromisoformat(r["day"]) <= CHECK[1] for r in rows])
    days = np.nonzero(on_check & ok)[0]
    hit = days[flagged[days]]
    mean_on, low_on = _cautious(pnl[hit], Z_CHECK)
    average = float(np.mean(pnl[days]))
    mean_vs, low_vs = _cautious(pnl[hit] - average, Z_CHECK)
    half = days[len(days) // 2]
    halves = [float(np.mean(pnl[hit[hit < half]])) if (hit < half).any() else 0.0,
              float(np.mean(pnl[hit[hit >= half]])) if (hit >= half).any() else 0.0]  # fmt: skip
    priced = (pnl[days] > 0).astype(int)
    honest_p = float(mannwhitneyu(chances[days][priced == 1], chances[days][priced == 0],
                                  alternative="greater").pvalue)  # fmt: skip
    known = np.isfinite(big[days])
    tests = {"makes_money": low_on > 0, "beats_average": low_vs > 0,
             "both_halves": halves[0] > 0 and halves[1] > 0, "honest": honest_p < 0.05}  # fmt: skip
    out = {
        "run": datetime.now(ET).isoformat(timespec="seconds"), "rule": rule, "z": Z_CHECK,
        "days": int(len(days)), "flagged": int(len(hit)),
        "flagged_mean": round(mean_on, 2), "flagged_low": round(low_on, 2),
        "every_day_mean": round(average, 2), "vs_average": round(mean_vs, 2),
        "vs_average_low": round(low_vs, 2), "halves": [round(h, 2) for h in halves],
        "priced_auc": round(float(roc_auc_score(priced, chances[days])), 3),
        "priced_p": round(honest_p, 4),
        "big_auc": round(float(roc_auc_score(big[days][known], chances[days][known])), 3),
        "big_share_flagged": round(float(np.nanmean(big[hit])), 3),
        "big_share_usual": round(float(np.nanmean(big[days])), 3),
        "priced_share_flagged": round(float((pnl[hit] > 0).mean()), 3),
        "priced_share_usual": round(float(priced.mean()), 3),
        "tests": tests, "passed": all(tests.values()),
        "flagged_days": [rows[i]["day"] for i in hit],
    }  # fmt: skip
    path.write_text(json.dumps(out, indent=1))
    log(json.dumps({k: v for k, v in out.items() if k != "flagged_days"}))
    return out


def load_rows(data_dir: Path) -> list[dict]:
    return json.loads((data_dir / ROWS).read_text())


# --- the flag, live (docs/BIG-DAYS.md, "Using the flag") ---

ALL_ROWS = FOLDER / "big-days-rows-all.json"  # every day so far, extended each evening
LIVE_MODEL = FOLDER / "big-days-live.pkl"
LIVE_SUMMARY = FOLDER / "big-days-live.json"  # its walk-forward record, for the app
FORWARD = FOLDER / "big-days-forward.json"
FLAGS = Path("forecasts")  # data/forecasts/big-DAY.json, made each morning at FLAG_AT
FLAG_AT = time(9, 47)  # SPY's minutes to 9:45 and the options' quotes at 9:46 are in by then
LIVE_TIME, LIVE_TARGET, LIVE_KIND = "0945", "big", "boosted"  # the checked forecast
BIG_SHARE, QUIET_SHARE = 0.2, 0.3
# Facts the bot can't have live: ThetaData's chain (gamma), the headline archive (fetched in the
# evening), and volume (the bot's feed counts about half of Alpaca's every-exchange volume).
LIVE_EXCLUDED = ("volume_so_far", "gex", "flip_distance", "releases_high_today",
                 "release_surprise")  # fmt: skip


def live_names(rows: list[dict]) -> list[str]:
    return [k for k in _facts_for(rows, LIVE_TIME) if not k.startswith(LIVE_EXCLUDED)]


def flag_path(data_dir: Path, day: date) -> Path:
    return data_dir / FLAGS / f"big-{day}.json"


def all_rows(data_dir: Path) -> list[dict]:
    path = data_dir / ALL_ROWS
    return json.loads(path.read_text()) if path.exists() else load_rows(data_dir)


def extend_rows(data_dir: Path, through: date, processes: int = 4, log=print) -> list[dict]:
    """Every day so far: the kept rows and any newer day to `through`, kept again."""
    rows = all_rows(data_dir)
    last = date.fromisoformat(rows[-1]["day"])
    if last < through:
        new = build_rows(data_dir, last + timedelta(days=1), through, processes, log=log)
        rows += [r for r in new if r["day"] > str(last)]
        (data_dir / ALL_ROWS).write_text(json.dumps(rows))
    return rows


def accuracy_live(data_dir: Path, rows: list[dict] | None = None) -> dict:
    """The live forecast's walk-forward record on every day so far (all of them already seen,
    so it describes, it doesn't test): AUC and, of the days flagged big and quiet by the live
    cutoffs, how many were big."""
    rows = rows or all_rows(data_dir)
    chances = forecast(rows, LIVE_TIME, LIVE_TARGET, LIVE_KIND, live_names(rows))
    big = _big(rows, LIVE_TIME)
    acc = accuracy(rows, LIVE_TIME, LIVE_TARGET, chances)
    top = flags(chances, BIG_SHARE)
    bottom = flags(-chances, QUIET_SHARE)
    ok = np.isfinite(big) & np.isfinite(chances)
    return {**acc, "first": rows[WARM]["day"], "last": rows[-1]["day"],
            "big_when_flagged_big": round(float(big[top & ok].mean()), 3),
            "big_when_flagged_quiet": round(float(big[bottom & ok].mean()), 3),
            "big_usually": round(float(big[ok].mean()), 3),
            "flagged_big": int((top & ok).sum()),
            "flagged_quiet": int((bottom & ok).sum())}  # fmt: skip


def keep_live(data_dir: Path, today: date, log=print) -> str:
    """The evening's part: add the day, refit the live forecast on every day so far (its cutoffs
    from the walk-forward forecasts of the 250 days before), and record each flagged day beside
    what came and the bot's paper results after the flag."""
    import pickle

    rows = extend_rows(data_dir, today, log=log)
    names = live_names(rows)
    chances = forecast(rows, LIVE_TIME, LIVE_TARGET, LIVE_KIND, names)
    recent = chances[np.isfinite(chances)][-CUTOFF_DAYS:]
    x = np.array([[np.nan if r.get(k) is None else float(r[k]) for k in names] for r in rows])
    y = _big(rows, LIVE_TIME)
    train = np.isfinite(y)
    cols = np.nonzero(np.isfinite(x[train]).sum(axis=0) >= 30)[0]
    cols = day_types._strongest(x[train], y[train], cols, KEEP_FACTS)
    model = day_types._model(LIVE_KIND, "trend").fit(x[train][:, cols], y[train])
    kept = {"model": model, "names": names, "cols": cols.tolist(),
            "cut_big": float(np.quantile(recent, 1 - BIG_SHARE)),
            "cut_quiet": float(np.quantile(recent, QUIET_SHARE)),
            "trained_through": rows[-1]["day"], "days": int(train.sum())}  # fmt: skip
    (data_dir / LIVE_MODEL).write_bytes(pickle.dumps(kept))
    top, bottom = flags(chances, BIG_SHARE), flags(-chances, QUIET_SHARE)
    ok = np.isfinite(y) & np.isfinite(chances)
    summary = {"trained_through": kept["trained_through"], "since": rows[WARM]["day"],
               "big_when_flagged_big": round(float(y[top & ok].mean()), 3),
               "big_when_flagged_quiet": round(float(y[bottom & ok].mean()), 3),
               "big_usually": round(float(y[ok].mean()), 3), "days": int(ok.sum())}  # fmt: skip
    (data_dir / LIVE_SUMMARY).write_text(json.dumps(summary, indent=1))
    forward = record_forward(data_dir, rows)
    quiet = sum(1 for f in forward.values() if f["flag"] == "quiet" and "big" in f)
    return (
        f"The 9:45 big-day flag refitted on {kept['days']} days (through "
        f"{kept['trained_through']}); {len(forward)} days flagged live, {quiet} of them "
        f"quiet with what came."
    )


def _paper_after(data_dir: Path, day: date, after: datetime) -> dict:
    """The bot's paper trades on `day` opened at or after `after`, and before it: trades and
    result, all strategies and by style."""
    from spy0dte.report import day_result, strategy_logs
    from spy0dte.strategies import STRATEGIES

    out: dict = {"after": [0, 0.0], "before": [0, 0.0], "by_style": {}}
    for name, log in strategy_logs(data_dir).items():
        if not log.path(day).exists():
            continue
        try:
            style = STRATEGIES[name]().s.style if name in STRATEGIES else "other"
        except Exception:  # noqa: BLE001 - one that can't be built is counted as "other"
            style = "other"
        for trade in day_result(log, day).trades:
            key = "after" if trade.opened >= after else "before"
            out[key][0] += 1
            out[key][1] += trade.pnl
            if key == "after":
                box = out["by_style"].setdefault(style, [0, 0.0])
                box[0] += 1
                box[1] += trade.pnl
    out["after"][1] = round(out["after"][1], 2)
    out["before"][1] = round(out["before"][1], 2)
    out["by_style"] = {k: [n, round(v, 2)] for k, (n, v) in out["by_style"].items()}
    return out


def record_forward(data_dir: Path, rows: list[dict]) -> dict:
    """Each day flagged live (data/forecasts/big-DAY.json): its flag beside what came (big or
    not, the straddle's result) and the bot's paper results after the flag was made."""
    path = data_dir / FORWARD
    found = json.loads(path.read_text()) if path.exists() else {}
    index = {r["day"]: i for i, r in enumerate(rows)}
    big = _big(rows, LIVE_TIME)
    for flag_file in sorted((data_dir / FLAGS).glob("big-*.json")):
        made = json.loads(flag_file.read_text())
        day = made.get("day")
        if day not in index or "flag" not in made:
            continue
        i = index[day]
        entry = {"flag": made["flag"], "chance": made["chance"], "made_at": made["made_at"]}
        if np.isfinite(big[i]):
            entry["big"] = bool(big[i])
        r = rows[i]
        entry["rest_size"] = r.get(f"rest_size_{LIVE_TIME}")
        entry["straddle"] = r.get(f"pnl_{LIVE_TIME}")
        entry["bot"] = _paper_after(data_dir, date.fromisoformat(day),
                                    datetime.fromisoformat(made["made_at"]))  # fmt: skip
        found[day] = entry
    path.write_text(json.dumps(found, indent=1))
    return found


def flag_now(data_dir: Path, now: datetime | None = None, log=print) -> dict:
    """The morning's 9:45 big-day flag, from the bot's own recording: SPY's minutes so far and
    the same-day options' quotes at 9:31 and 9:46; written to data/forecasts/big-DAY.json with
    when it was made. It trades nothing itself."""
    import pickle

    from spy0dte import holidays

    now = (now or datetime.now(ET)).astimezone(ET)
    day = now.date()
    out_path = flag_path(data_dir, day)
    kept = pickle.loads((data_dir / LIVE_MODEL).read_bytes())
    past, d = [], day - timedelta(days=1)
    while len(past) < 60 and (day - d).days < 120:
        if holidays.is_trading_day(d) and (s := _day_stats(data_dir, d)) is not None:
            past.insert(0, s)
        d -= timedelta(days=1)
    bars = [b for b in history.session(history.own_minutes(data_dir, day))
            if b.end.astimezone(ET).time() <= now.time()]  # fmt: skip
    before = _before_facts(data_dir, [day], {}, live=True)[str(day)]
    row = _row((str(data_dir), str(day), past, before, LIVE_TIME, bars))
    made = {"day": str(day), "made_at": now.isoformat(timespec="seconds"),
            "trained_through": kept["trained_through"]}  # fmt: skip
    if row is None or any(row.get(k) is None for k in np.array(kept["names"])[kept["cols"]]):
        made["missing"] = "the morning's prices weren't all there"
    else:
        x = np.array([[np.nan if row.get(k) is None else float(row[k]) for k in kept["names"]]])
        chance = float(kept["model"].predict_proba(x[:, kept["cols"]])[0, 1])
        used = np.array(kept["names"])[kept["cols"]]
        flag = ("big" if chance >= kept["cut_big"] else
                "quiet" if chance <= kept["cut_quiet"] else "usual")  # fmt: skip
        made.update(chance=round(chance, 4), cut_big=round(kept["cut_big"], 4),
                    cut_quiet=round(kept["cut_quiet"], 4), flag=flag,
                    facts={k: row.get(k) for k in used})  # fmt: skip
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(made, indent=1))
    log(f"9:45 big-day flag: {made.get('flag', 'none')} ({made.get('chance')})")
    return made


# --- selling a same-day iron condor on days flagged quiet: explored (docs/BIG-DAYS.md, use 3) ---

CONDOR_FILE = FOLDER / "big-days-condor.json"
CONDOR_SHORTS = (0.5, 0.75, 1.0, 1.25)  # the short strikes this many straddles from SPY
CONDOR_WINGS = (1.0, 2.0, 3.0)  # dollars beyond each short strike
CONDOR_EXITS = ("3:45", "close")
CONDOR_SHARES = (0.2, 0.3, 0.4)
CONDOR_SELL_AT = time(9, 46)


def _condor_day(args: tuple) -> dict | None:
    """One day's iron condors, sold at 9:46 at natural prices (shorts at the bid, wings at the
    ask), every short distance and wing: bought back at 3:45 PM at natural prices, or held to the
    close and settled at SPY's close (intrinsic value). Dollars for one condor, after
    tastytrade's fees as charged (`the_one.fee`); None where the day can't be priced."""
    from spy0dte import the_one

    data_dir, day_text = Path(args[0]), args[1]
    day = date.fromisoformat(day_text)
    s = _day_stats(data_dir, day)
    kept = the_one.option_minutes(data_dir, day)
    if s is None or kept is None:
        return None
    symbols, minutes, quotes = kept
    expiry, calls, strikes = day_types._parts(np.array(symbols))
    today = expiry == str(day)
    col = {int(m): k for k, m in enumerate(minutes.tolist())}
    sell = col.get(int(datetime.combine(day, CONDOR_SELL_AT, ET).timestamp()))
    out_at = col.get(int(datetime.combine(day, EXIT, ET).timestamp()))
    if sell is None or out_at is None:
        return None
    spot = s["close_at"][_minute(time(9, 45)) - 1]
    straddle = _quotes_at(data_dir, day)(CONDOR_SELL_AT, spot=spot)
    if straddle is None or straddle[3] is None:
        return None
    width = straddle[3]

    def quote(strike: float, call: bool, k: int):
        i = np.nonzero(today & (strikes == strike) & (calls == call))[0]
        if not len(i):
            return None
        bid, ask = (float(x) / 100 for x in quotes[i[0], k, :2])
        return bid, ask

    open_fee = 2 * the_one.fee(True, True) + 2 * the_one.fee(True, False)
    close_fee = 2 * the_one.fee(False, False) + 2 * the_one.fee(False, True)
    listed = np.unique(strikes[today])
    settle = s["close"]
    out = {}
    for k_short in CONDOR_SHORTS:
        above = listed[listed >= spot + k_short * width]
        below = listed[listed <= spot - k_short * width]
        if not len(above) or not len(below):
            continue
        sc, sp = float(above.min()), float(below.max())
        for wing in CONDOR_WINGS:
            lc, lp = sc + wing, sp - wing
            legs = [quote(sc, True, sell), quote(sp, False, sell), quote(lc, True, sell),
                    quote(lp, False, sell)]  # fmt: skip
            if any(q is None for q in legs) or legs[0][0] <= 0 or legs[1][0] <= 0 or (
                    legs[2][1] <= 0 or legs[3][1] <= 0):  # fmt: skip
                continue
            credit = legs[0][0] + legs[1][0] - legs[2][1] - legs[3][1]
            if credit <= 0:
                continue
            owed = (max(0.0, settle - sc) - max(0.0, settle - lc)
                    + max(0.0, sp - settle) - max(0.0, lp - settle))  # fmt: skip
            out[f"{k_short}|{wing}|close"] = round((credit - owed) * 100 - open_fee, 2)
            back = [quote(sc, True, out_at), quote(sp, False, out_at), quote(lc, True, out_at),
                    quote(lp, False, out_at)]  # fmt: skip
            if all(q is not None and q[1] > 0 for q in back[:2]):
                debit = back[0][1] + back[1][1] - max(back[2][0], 0) - max(back[3][0], 0)
                out[f"{k_short}|{wing}|3:45"] = round(
                    (credit - debit) * 100 - open_fee - close_fee, 2
                )
            out[f"{k_short}|{wing}|credit"] = round(credit * 100, 2)
    return {"day": day_text, "condors": out}


def condor_explore(data_dir: Path, processes: int = 6, log=print) -> dict:
    """Use 3's exploration: each condor version sold on the days flagged quiet by the live
    forecast's walk-forward flag, against the same condor sold every day, on the exploring days
    with a forecast (2021-08-18 to 2024-12-31); the version for the paper test is the one with
    the highest cautious end of its mean day that made money in both halves."""
    rows = all_rows(data_dir)
    chances = forecast(rows, LIVE_TIME, LIVE_TARGET, LIVE_KIND, live_names(rows))
    explore_days = [i for i, r in enumerate(rows)
                    if r["day"] <= str(EXPLORE[1]) and np.isfinite(chances[i])]  # fmt: skip
    with ProcessPoolExecutor(processes) as pool:
        found = list(pool.map(_condor_day, [(str(data_dir), rows[i]["day"]) for i in explore_days],
                              chunksize=8))  # fmt: skip
    by_day = {f["day"]: f["condors"] for f in found if f}
    log(f"{len(by_day)} of {len(explore_days)} forecast exploring days priced.")
    out: dict = {"days": len(explore_days), "priced": len(by_day), "versions": []}
    half = rows[explore_days[len(explore_days) // 2]]["day"]
    for share in CONDOR_SHARES:
        quiet = flags(-chances, share)
        for k_short in CONDOR_SHORTS:
            for wing in CONDOR_WINGS:
                for exit_ in CONDOR_EXITS:
                    key = f"{k_short}|{wing}|{exit_}"
                    days, every, flagged_pnl = [], [], []
                    for i in explore_days:
                        got = by_day.get(rows[i]["day"], {}).get(key)
                        if got is not None:
                            every.append(got)
                        value = got if (quiet[i] and got is not None) else 0.0
                        days.append((rows[i]["day"], value))
                        if quiet[i] and got is not None:
                            flagged_pnl.append(got)
                    values = np.array([v for _, v in days])
                    mean, low = _cautious(values)
                    first = [v for d, v in days if d < half]
                    second = [v for d, v in days if d >= half]
                    out["versions"].append({
                        "share": share, "short": k_short, "wing": wing, "exit": exit_,
                        "trades": len(flagged_pnl), "per_day": round(mean, 2),
                        "per_day_low": round(low, 2),
                        "per_trade": round(float(np.mean(flagged_pnl)), 2) if flagged_pnl else None,
                        "won": (round(float(np.mean(np.array(flagged_pnl) > 0)), 3)
                                if flagged_pnl else None),
                        "worst": round(min(flagged_pnl), 2) if flagged_pnl else None,
                        "every_day_per_trade": round(float(np.mean(every)), 2) if every else None,
                        "halves": [round(float(np.mean(first)), 2),
                                   round(float(np.mean(second)), 2)],
                    })  # fmt: skip
    good = [v for v in out["versions"] if v["halves"][0] > 0 and v["halves"][1] > 0]
    out["chosen"] = max(good, key=lambda v: v["per_day_low"]) if good else None
    (data_dir / CONDOR_FILE).write_text(json.dumps(out, indent=1))
    log(f"chosen: {json.dumps(out['chosen'])}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--rows", action="store_true")
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--check", action="store_true", help="once, ever")
    parser.add_argument("--flag", action="store_true", help="the morning's 9:45 flag, live")
    parser.add_argument("--keep-live", action="store_true", help="the evening's refit")
    parser.add_argument("--live-accuracy", action="store_true")
    parser.add_argument("--condor-explore", action="store_true")
    parser.add_argument("--processes", type=int, default=6)
    args = parser.parse_args()
    say = lambda s: print(s, flush=True)  # noqa: E731
    if args.rows:  # the exploring days only; the check's are built when it runs
        rows = build_rows(args.data, EXPLORE[0], EXPLORE[1], args.processes, log=say)
        (args.data / ROWS).write_text(json.dumps(rows))
    if args.explore:
        explore(args.data, log=say)
    if args.check:
        check(args.data, args.processes, log=say)
    if args.keep_live:
        say(keep_live(args.data, datetime.now(ET).date(), log=say))
    if args.live_accuracy:
        say(json.dumps(accuracy_live(args.data), indent=1))
    if args.flag:
        flag_now(args.data, log=say)
    if args.condor_explore:
        condor_explore(args.data, args.processes, log=say)


if __name__ == "__main__":
    main()
