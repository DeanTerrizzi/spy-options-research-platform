"""Spotting the days that pay (docs/SURPRISE-DAYS.md, its plan written first; 2026-11-16, the owner:
"that's our number one priority ... we need to find out how best we can spot these big days").

The strategies make their money on days SPY runs further than its options priced. How early, and
how well, can such a day be told? At each decision time T (`TIMES`), every day from 2016:

- the targets (`targets_of`): the same-day straddle bought at T at the ask and sold at 3:45 PM at
  the bid makes money after fees (`pays`, real quotes from 2020); SPY's net move from T to 3:45 is
  larger than the straddle's midpoint at T (`runs`); the same two priced by VIX at the close before
  (`pays_vix`, `runs_vix`, every day, calibrated on the exploring days alone: `calibrate`); and
  the strategies' trades entered from T, one contract each, at real prices (`money`, 2023 on, from
  once_a_day.py's replay);
- the facts, by family (`FAMILIES`), each known at T from data that existed then.

Every forecast is walk-forward (`screen`: one fact at a time, each day ranked only against the
days before it). Explored on 2020-2024; 2025-2026 described; checked once on 2016-2019 against
the VIX-priced targets; then forward. It only measures: nothing here trades.

    uv run python -m spy0dte.surprise_days --build     # every day's facts and targets
    uv run python -m spy0dte.surprise_days --more      # families A, D, F and G added
    uv run python -m spy0dte.surprise_days --screen    # one fact at a time, on the exploring days
    uv run python -m spy0dte.surprise_days --models    # by family and all together
    uv run python -m spy0dte.surprise_days --nowcast pays linear   # every minute 10:00 to 1:00
    uv run python -m spy0dte.surprise_days --describe  # the leaders on 2025 on, described
    uv run python -m spy0dte.surprise_days --regime-check   # once, on 2016-2019
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import statistics
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np

from spy0dte import history, holidays
from spy0dte.models import ET

METHOD = 1  # raise when a target, a fact or how they're reckoned changes
FOLDER = Path("research") / "surprise-days"
DAYS_FILE = FOLDER / "days.json"  # each day's raw readings, before calibration
SCREEN_FILE = FOLDER / "screen.json"

TIMES = {"0945": time(9, 45), "1000": time(10, 0), "1030": time(10, 30), "1100": time(11, 0),
         "1130": time(11, 30), "1200": time(12, 0), "1230": time(12, 30),
         "1300": time(13, 0)}  # fmt: skip
EXIT = time(15, 45)
FIRST, LAST = date(2016, 1, 1), date(2026, 11, 13)
EXPLORE = (date(2020, 1, 1), date(2024, 12, 31))
DESCRIBED = (date(2025, 1, 1), LAST)
CHECK = (date(2016, 1, 1), date(2019, 12, 31))
USUAL = 20  # days the usual is the average of
FLAG_LAG = 2  # minutes from T until a flag could be acted on (the 9:45 flag is made at 9:47)
# Other markets with minutes from 2016 (the fresh years' folder has no IEF: left out, 2026-11-16,
# before anything was run)
OTHERS = ("QQQ", "IWM", "DIA", "RSP", "XLF", "XLK", "SMH", "TLT", "HYG", "GLD", "UUP")
TARGETS = ("pays", "runs")
SIGMA_SHARE = 0.8  # an at-the-money straddle is about 0.8 of a standard deviation of the move


def _minute(t: time) -> int:
    return t.hour * 60 + t.minute - 570


def _root(data_dir: Path, day: date) -> Path:
    return data_dir / history.HISTORY_DIR / "fresh" if day.year <= 2022 else data_dir


def minutes(data_dir: Path, day: date, symbol: str = "SPY") -> list[list[float]] | None:
    """`symbol`'s whole session (390 minutes of [open, high, low, close, volume]); None for a
    half day or without it."""
    from spy0dte.the_one import session_minutes

    if history.early_close(day):
        return None
    rows = session_minutes(_root(data_dir, day), day, symbol)
    return rows if rows is not None and len(rows) == 390 else None


def sessions(first: date, last: date) -> list[date]:
    out, d = [], first
    while d <= last:
        if holidays.is_trading_day(d) and not history.early_close(d):
            out.append(d)
        d += timedelta(days=1)
    return out


# --- each day's summary, for the usual of the days after ---


def _summary(rows: list[list[float]]) -> dict:
    return {"open": rows[0][0], "close": rows[-1][3], "high": max(r[1] for r in rows),
            "low": min(r[2] for r in rows),
            "volume": [sum(r[4] for r in rows[:_minute(t)]) for t in TIMES.values()]}  # fmt: skip


def _summaries(args: tuple) -> tuple[str, dict]:
    data_dir, day_text = Path(args[0]), args[1]
    day = date.fromisoformat(day_text)
    out = {}
    for symbol in ("SPY",) + OTHERS:
        rows = minutes(data_dir, day, symbol)
        if rows is not None:
            out[symbol] = _summary(rows)
    return day_text, out


# --- the facts (each family's, at T from the minutes before T only) ---


def path_facts(rows: list[list[float]], m: int, usual: float) -> dict:
    """C. The shape of SPY's move in its first `m` minutes."""
    closes = [rows[0][0]] + [r[3] for r in rows[:m]]
    spot, start = closes[-1], closes[0]
    moved = spot - start
    way = 1 if moved >= 0 else -1
    traveled = sum(abs(b - a) for a, b in zip(closes, closes[1:], strict=False))
    highs, lows = [r[1] for r in rows[:m]], [r[2] for r in rows[:m]]
    hi, lo, extremes, last_extreme = highs[0], lows[0], 0, 0
    for k in range(1, m):
        if highs[k] > hi or lows[k] < lo:
            extremes += 1
            last_extreme = k
        hi, lo = max(hi, highs[k]), min(lo, lows[k])
    pv = vol = 0.0
    same_side = 0
    for r in rows[:m]:
        typical = (r[1] + r[2] + r[3]) / 3
        pv, vol = pv + typical * r[4], vol + r[4]
        vwap = pv / vol if vol else typical
        same_side += (r[3] - vwap) * way > 0
    first_15_hi, first_15_lo = max(highs[:15]), min(lows[:15])
    broke = [k for k in range(15, m) if highs[k] > first_15_hi or lows[k] < first_15_lo]
    recent = [b - a for a, b in zip(closes[-31:], closes[-30:], strict=False)]
    out = {
        "efficiency": abs(moved) / traveled if traveled else 0.0,
        "new_extremes": extremes / m,
        "since_extreme": (m - 1 - last_extreme) / m,
        "vwap_side": same_side / m,
        "or_broke": float(bool(broke)) if m > 15 else None,
        "or_broke_ago": (m - broke[0]) / m if broke else None,
        "recent_same_way": (sum(x * way > 0 for x in recent) / len(recent)) if recent else None,
        "move_so_far": abs(moved) / usual,
        "range_so_far": (hi - lo) / usual,
        "close_place": (spot - lo) / (hi - lo) if hi > lo else 0.5,
    }
    if m >= 30:
        first30 = closes[30] - start
        out["first30"] = abs(first30) / usual
        out["first30_agrees"] = float(first30 * moved > 0)
    return out


def regime_facts(closes: list[float], vix: list[float]) -> dict:
    """E. The volatility regime before the open, from the closes of the days before (oldest
    first, the last the close before) and VIX's closes on those days."""
    moves = [abs(math.log(b / a)) for a, b in zip(closes, closes[1:], strict=False)]
    priced = [v / 100 / math.sqrt(252) for v in vix[:-1]]  # each move against VIX the day before
    surprise = [mv / p for mv, p in zip(moves, priced, strict=True) if p > 0]
    out = {}
    for n in (1, 5, 20):
        if len(surprise) >= n:
            out[f"surprise_{n}d"] = statistics.fmean(surprise[-n:])
    if len(surprise) >= 20:
        out["surprised_20d"] = sum(s > 1 for s in surprise[-20:]) / 20
    if len(vix) >= 6:
        out["vix_change_1d"] = math.log(vix[-1] / vix[-2])
        out["vix_change_5d"] = math.log(vix[-1] / vix[-6])
    out["vix"] = vix[-1]
    return out


def market_facts(spy: list[list[float]], others: dict, m: int, usual: dict, before: dict) -> dict:
    """B. Other markets at T: each one's move since its open and since the close before against
    its usual range, signed so that plus is SPY's way; how many agree with SPY."""
    spy_move = spy[m - 1][3] - spy[0][0]
    way = 1 if spy_move >= 0 else -1
    spy_ret = spy[m - 1][3] / spy[0][0] - 1
    out, agree, counted = {}, 0, 0
    for symbol, rows in others.items():
        if rows is None or not usual.get(symbol):
            continue
        move = rows[m - 1][3] - rows[0][0]
        out[f"{symbol}_move"] = way * move / usual[symbol]
        if before.get(symbol):
            out[f"{symbol}_since_close"] = way * (rows[m - 1][3] - before[symbol]) / usual[symbol]
        if symbol in ("QQQ", "IWM", "DIA", "RSP", "XLF", "XLK", "SMH"):
            agree += move * spy_move > 0
            counted += 1
        if symbol in ("RSP", "IWM"):
            out[f"{symbol}_vs_spy"] = way * (rows[m - 1][3] / rows[0][0] - 1 - spy_ret)
    if counted:
        out["stocks_agree"] = agree / counted
    return out


def option_facts(data_dir: Path, day: date, spy: list[list[float]]) -> dict:
    """A. The same-day options' own behavior at each T (2020 on): the at-the-money straddle's
    implied volatility against the open's, its spread, and the skew of a put and a call a
    straddle's width out, and its change since the open, signed so plus is the puts dearer on
    SPY's way down (or the calls on its way up)."""
    from spy0dte import day_types
    from spy0dte.the_one import option_minutes

    kept = option_minutes(data_dir, day)
    if kept is None:
        return {}
    symbols, stamps, quotes = kept
    expiry, calls, strikes = day_types._parts(np.array(symbols))
    today = expiry == str(day)
    if not today.any():
        return {}
    col = {int(s): k for k, s in enumerate(stamps.tolist())}

    def mid(k: int, strike: float, call: bool) -> float | None:
        i = np.nonzero(today & (strikes == strike) & (calls == call))[0]
        if len(i) != 1:
            return None
        b, a = quotes[i[0], k, 0], quotes[i[0], k, 1]
        return (b + a) / 200 if b > 0 and a > 0 else None

    def near(price: float) -> float:
        return float(strikes[today][np.argmin(abs(strikes[today] - price))])

    def at(minute: int) -> dict | None:
        k = col.get(int(datetime.combine(day, _clock(minute), ET).timestamp()))
        if k is None:
            return None
        spot = spy[minute - 1][3] if minute else spy[0][0]
        atm = near(spot)
        c, p = mid(k, atm, True), mid(k, atm, False)
        if c is None or p is None:
            return None
        width = c + p
        i = np.nonzero(today & (strikes == atm))[0]
        spread = sum(quotes[j, k, 1] - quotes[j, k, 0] for j in i) / 100 / width
        put, call = mid(k, near(spot - width), False), mid(k, near(spot + width), True)
        left = 390 - minute
        return {"iv": width / (spot * math.sqrt(left)), "spread": spread,
                "skew": math.log(put / call) if put and call else None}  # fmt: skip

    opening = at(1)  # 9:31: the 9:30 quote is often blank in 2020
    if opening is None:
        return {}
    out = {}
    for name, t in TIMES.items():
        m = _minute(t)
        now = at(m + 1)  # the quote a minute after T, as the targets' straddle is bought
        if now is None:
            continue
        way = 1 if spy[m - 1][3] >= spy[0][0] else -1
        out[f"A_iv_change_{name}"] = now["iv"] / opening["iv"]
        out[f"A_spread_{name}"] = now["spread"]
        out[f"A_spread_change_{name}"] = now["spread"] / opening["spread"]
        if now["skew"] is not None:
            out[f"A_skew_{name}"] = now["skew"]
            if opening["skew"] is not None:
                out[f"A_skew_way_{name}"] = -way * (now["skew"] - opening["skew"])
    return out


def gamma_facts(data_dir: Path, day: date, spy: list[list[float]]) -> dict:
    """F. Dealer gamma reckoned at SPY's price at each T (the morning's open interest, the close
    before's prices; day_types.positioning), and how far SPY is from the flip."""
    from spy0dte import day_types

    before = holidays.previous_trading_day(day)
    out = {}
    for name, t in TIMES.items():
        spot = spy[_minute(t) - 1][3]
        found = day_types.positioning(data_dir, day, before, spot)
        if not found:
            return out
        out[f"F_gex_{name}"] = found["gex"]
        out[f"F_gex_0dte_{name}"] = found["gex_0dte"]
        out[f"F_gex_slope_{name}"] = found["gex_slope"]
        if "flip_distance" in found:
            out[f"F_flip_distance_{name}"] = abs(found["flip_distance"])
    return out


def breadth_facts(data_dir: Path, day: date, spy: list[list[float]]) -> dict:
    """G. The 500 most traded stocks at each T to 11:00 (2023 on; day_types._breadth)."""
    from spy0dte import day_types

    sides = {t: (1 if spy[_minute(t) - 1][3] >= spy[0][0] else -1) for t in day_types.TIMES}
    return {f"G_{k}": v for k, v in day_types._breadth(data_dir, day, sides).items()}


ALARM = ("war", "attack", "sanction", "tariff", "default", "crash", "emergency", "halt",
         "downgrade", "bankrupt", "recession", "plunge", "surge", "shock", "crisis")  # fmt: skip
NEWS_DELAY = timedelta(minutes=5)  # a headline is known 5 minutes after it's published


def _news_day(data_dir: Path, day: date) -> list[tuple[datetime, bool]]:
    """Each headline of `day`'s file: when it's known (New York time) and whether it has a word
    of alarm."""
    path = data_dir / history.HISTORY_DIR / "news" / f"{day}.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        try:
            story = json.loads(line)
            at = datetime.fromisoformat(story["created_at"].replace("Z", "+00:00")).astimezone(ET)
        except (ValueError, KeyError):
            continue
        words = (story.get("headline") or "").lower()
        out.append((at + NEWS_DELAY, any(w in words for w in ALARM)))
    return out


def news_counts(data_dir: Path, days: list[date]) -> dict[str, dict]:
    """D, before the usual: each session's headlines known by each T since the close before,
    those in the hour before T, and those with words of alarm (the files are by UTC date, so a
    session reads its day's, the day before's and the day after's)."""
    cache: dict[date, list] = {}

    def heads(d: date) -> list:
        if d not in cache:
            cache[d] = _news_day(data_dir, d)
        return cache[d]

    out = {}
    for day in days:
        before = holidays.previous_trading_day(day)
        since = datetime.combine(before, time(16), ET)
        files = sorted({before, day - timedelta(days=1), day, day + timedelta(days=1)})
        stories = [h for d in files for h in heads(d)]
        found = {}
        for name, t in TIMES.items():
            now = datetime.combine(day, t, ET)
            known = [h for h in stories if since < h[0] <= now]
            found[name] = (len(known), sum(h[1] for h in known),
                           sum(now - timedelta(hours=1) < h[0] <= now for h in known))  # fmt: skip
        out[str(day)] = found
    return out


def news_facts(counts: dict[str, dict], kept: list[str], j: int) -> dict:
    """D. The headlines at each T against the usual of the 20 sessions before."""
    day, past = kept[j], kept[max(0, j - USUAL) : j]
    out = {}
    for name in TIMES:
        n, alarm, hour = counts[day][name]
        usual = statistics.fmean(counts[p][name][0] for p in past) if past else 0
        usual_hour = statistics.fmean(counts[p][name][2] for p in past) if past else 0
        out[f"D_count_{name}"] = n / usual if usual else None
        out[f"D_last_hour_{name}"] = hour / usual_hour if usual_hour else None
        out[f"D_alarm_{name}"] = alarm / n if n else 0.0
    return out


def _more(args: tuple) -> tuple[str, dict]:
    data_dir, day_text = Path(args[0]), args[1]
    day = date.fromisoformat(day_text)
    spy = minutes(data_dir, day)
    if spy is None:
        return day_text, {}
    out: dict = {}
    if day >= date(2020, 1, 1):
        out |= option_facts(data_dir, day, spy)
        out |= gamma_facts(data_dir, day, spy)
    if day >= date(2023, 1, 1):
        out |= breadth_facts(data_dir, day, spy)
    return day_text, out


def build_more(data_dir: Path, processes: int = 6, log=print) -> list[dict]:
    """Families A, D, F and G added to each kept day."""
    kept = json.loads((data_dir / DAYS_FILE).read_text())
    rows = kept["rows"]
    days = [r["day"] for r in rows]
    counts = news_counts(data_dir, [date.fromisoformat(d) for d in days])
    log("news counted.")
    extra: dict[str, dict] = {}
    with ProcessPoolExecutor(processes) as pool:
        for day_text, found in pool.map(_more, [(str(data_dir), d) for d in days], chunksize=4):
            extra[day_text] = found
    for j, r in enumerate(rows):
        r |= news_facts(counts, days, j) | extra.get(r["day"], {})
    log(f"{sum(bool(e) for e in extra.values())} days with option, gamma or breadth facts.")
    text = json.dumps(kept | {"more": True}, default=lambda o: o.item())
    (data_dir / DAYS_FILE).write_text(text)
    return rows


def _clock(minute: int) -> time:
    whole = minute + 570
    return time(whole // 60, whole % 60)


FAMILIES = {"A": "the options' own behavior", "B": "other markets", "C": "the shape of SPY's move",
            "D": "news flow", "E": "the volatility regime", "F": "dealer gamma as SPY moves",
            "G": "breadth"}  # fmt: skip


# --- a day ---


def _vix_closes(data_dir: Path) -> dict[str, float]:
    import csv

    path = data_dir / history.HISTORY_DIR / "cboe" / "VIX.csv"
    out = {}
    with path.open() as f:
        for row in csv.DictReader(f):
            m, d, y = row["DATE"].split("/")
            out[f"{y}-{m}-{d}"] = float(row["CLOSE"])
    return out


def _money(data_dir: Path, day: date) -> dict | None:
    """The replayed strategies' trades entered from each T (+ FLAG_LAG), the day's total."""
    path = data_dir / "research" / "once-a-day" / "days" / f"{day}.json"
    if not path.exists():
        return None
    kept = json.loads(path.read_text())
    return {name: round(sum(t[3] for t in kept["trades"] if t[1] >= _minute(at) + FLAG_LAG), 2)
            for name, at in TIMES.items()}  # fmt: skip


def day_row(args: tuple) -> dict | None:
    """One day's facts and raw targets, given the summaries of the days before (oldest first)."""
    from spy0dte.big_days import _fees, _quotes_at

    data_dir, day_text, past, closes, vix = Path(args[0]), args[1], args[2], args[3], args[4]
    day = date.fromisoformat(day_text)
    spy = minutes(data_dir, day)
    if spy is None or len(past) < USUAL:
        return None
    others = {s: minutes(data_dir, day, s) for s in OTHERS}
    usual = {s: statistics.fmean(p[s]["high"] - p[s]["low"] for p in past[-USUAL:] if s in p)
             for s in ("SPY",) + OTHERS if any(s in p for p in past[-USUAL:])}  # fmt: skip
    before = {s: past[-1][s]["close"] for s in ("SPY",) + OTHERS if s in past[-1]}
    straddle = _quotes_at(data_dir, day) if day >= date(2020, 1, 1) else None
    fees = _fees()
    row = {"day": day_text, "vix_before": vix[-1], "money": _money(data_dir, day)}
    row |= {f"E_{k}": v for k, v in regime_facts(closes, vix).items()}
    row["E_gap"] = abs(spy[0][0] - before["SPY"]) / usual["SPY"]
    row["E_size_1d"] = (past[-1]["SPY"]["high"] - past[-1]["SPY"]["low"]) / usual["SPY"]
    e = _minute(EXIT)
    exit_price = spy[e - 1][3]
    for (name, at), i in zip(TIMES.items(), range(len(TIMES)), strict=True):
        m = _minute(at)
        spot = spy[m - 1][3]
        t = {"spot": spot, "net": abs(exit_price - spot), "left": 390 - m}
        vol = [p["SPY"]["volume"][i] for p in past[-USUAL:]]
        t["volume_so_far"] = sum(r[4] for r in spy[:m]) / statistics.fmean(vol) if vol else None
        if straddle is not None:
            bought = straddle(time(at.hour, at.minute + 1), spot=spot)
            if bought is not None and bought[1] is not None and bought[3]:
                strike, ask, _, mid = bought
                sold = straddle(EXIT, strike=strike)
                if sold is not None:
                    pays = bool((sold[2] - ask) * 100 - fees > 0)
                    t |= {"ask": float(ask), "mid": float(mid), "sold": float(sold[2]),
                          "pays": pays, "runs": bool(t["net"] > mid)}  # fmt: skip
        row[name] = t
        row |= {f"C_{k}_{name}": v for k, v in path_facts(spy, m, usual["SPY"]).items()}
        row[f"C_volume_so_far_{name}"] = t["volume_so_far"]
        row |= {f"B_{k}_{name}": v
                for k, v in market_facts(spy, others, m, usual, before).items()}  # fmt: skip
    return row


def build(data_dir: Path, processes: int = 6, log=print) -> list[dict]:
    """Every session from FIRST to LAST: its facts and raw targets, kept in DAYS_FILE."""
    days = sessions(FIRST - timedelta(days=60), LAST)
    summaries: dict[str, dict] = {}
    with ProcessPoolExecutor(processes) as pool:
        for day_text, found in pool.map(_summaries, [(str(data_dir), str(d)) for d in days],
                                        chunksize=8):  # fmt: skip
            if "SPY" in found:
                summaries[day_text] = found
    log(f"{len(summaries)} sessions summed up.")
    vix_closes = _vix_closes(data_dir)
    kept = sorted(summaries)
    jobs = []
    for d in days:
        if d < FIRST or str(d) not in summaries:
            continue
        j = bisect.bisect_left(kept, str(d))
        past = [summaries[k] for k in kept[max(0, j - 60) : j]]
        closes = [p["SPY"]["close"] for p in past[-21:]]
        vix = [vix_closes.get(k) for k in kept[max(0, j - 21) : j]]
        if len(closes) < 21 or any(v is None for v in vix) or len(vix) != len(closes):
            continue
        jobs.append((str(data_dir), str(d), past, closes, vix))
    rows = []
    with ProcessPoolExecutor(processes) as pool:
        for row in pool.map(day_row, jobs, chunksize=4):
            if row is not None:
                rows.append(row)
    log(f"{len(rows)} days with their facts and targets.")
    (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
    text = json.dumps({"method": METHOD, "rows": rows}, default=lambda o: o.item())  # numpy values
    (data_dir / DAYS_FILE).write_text(text)
    return rows


# --- the targets, calibrated on the exploring days alone ---


def _in(row: dict, stretch: tuple[date, date]) -> bool:
    return str(stretch[0]) <= row["day"] <= str(stretch[1])


def approx_mid(row: dict, name: str, ratio: float) -> float:
    """The straddle's midpoint at T priced by VIX at the close before: `ratio` times the
    move VIX prices for the time left."""
    t = row[name]
    sigma = row["vix_before"] / 100 * math.sqrt(t["left"] / (390 * 252))
    return ratio * SIGMA_SHARE * t["spot"] * sigma


def calibrate(rows: list[dict]) -> dict:
    """At each time, from the exploring days: the real straddle's midpoint against the VIX
    estimate (the median ratio), and its ask against its midpoint."""
    out = {}
    for name in TIMES:
        ratios, asks = [], []
        for r in rows:
            t = r.get(name, {})
            if _in(r, EXPLORE) and t.get("mid"):
                ratios.append(t["mid"] / approx_mid(r, name, 1.0))
                asks.append(t["ask"] / t["mid"])
        out[name] = {"ratio": statistics.median(ratios), "ask": statistics.median(asks),
                     "days": len(ratios)}  # fmt: skip
    return out


def targets_of(rows: list[dict], calibration: dict) -> dict[str, dict[str, np.ndarray]]:
    """Each target at each time, a value a day (NaN where it can't be told)."""
    from spy0dte.big_days import _fees

    fees = _fees() / 100
    out: dict[str, dict[str, np.ndarray]] = {}
    for name in TIMES:
        c = calibration[name]
        cols = {k: np.full(len(rows), np.nan) for k in ("pays", "runs", "pays_vix", "runs_vix",
                                                          "money")}  # fmt: skip
        for i, r in enumerate(rows):
            t = r[name]
            if "pays" in t:
                cols["pays"][i], cols["runs"][i] = float(t["pays"]), float(t["runs"])
            mid = approx_mid(r, name, c["ratio"])
            cols["pays_vix"][i] = float(t["net"] - mid * c["ask"] - fees > 0)
            cols["runs_vix"][i] = float(t["net"] > mid)
            if r.get("money"):
                cols["money"][i] = r["money"][name]
        out[name] = cols
    return out


# --- one fact at a time, walk-forward ---

WARM = 250  # days that only train
FACT_PREFIXES = ("A_", "B_", "C_", "D_", "E_", "F_", "G_", "X_")
NOT_FACTS = ("rest_", "pnl_", "ret_", "cost_")  # big_days' targets, never facts


def with_base(data_dir: Path, rows: list[dict]) -> list[dict]:
    """The base: big_days.py's facts for each day it kept (2020 on), as X_ ones."""
    from spy0dte import big_days

    path = data_dir / big_days.ALL_ROWS
    base = {r["day"]: r for r in json.loads(path.read_text())} if path.exists() else {}
    for r in rows:
        for k, v in base.get(r["day"], {}).items():
            if k != "day" and not k.startswith(NOT_FACTS) and isinstance(v, int | float):
                r[f"X_{k}"] = v
    return rows


REFIT = 21
Z_ONE_SIDED = 1.645


def fact_names(rows: list[dict], name: str) -> list[str]:
    """The facts known at time `name`: the family facts named for it, and those before the open."""
    found = set()
    for r in rows:
        for k in r:
            if k[:2] not in FACT_PREFIXES:
                continue
            timed = any(k.endswith(f"_{t}") for t in TIMES)  # an "_open" one is known from 9:31
            if k.endswith(f"_{name}") or k[:2] == "E_" or (k[:2] == "X_" and not timed):
                found.add(k)
    return sorted(found)


def walk_scores(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Each day from the WARM'th, the fact's rank among the training days before it, its sign
    chosen on those days (the way it sorted their outcomes); refit every REFIT days."""
    out = np.full(len(x), np.nan)
    for start in range(WARM, len(x), REFIT):
        train = np.isfinite(x[:start]) & np.isfinite(y[:start])
        if train.sum() < 100:
            continue
        xt, yt = x[:start][train], y[:start][train]
        sign = 1.0 if _auc(xt, yt) >= 0.5 else -1.0
        ordered = np.sort(xt[-WARM:])
        for i in range(start, min(start + REFIT, len(x))):
            if np.isfinite(x[i]):
                out[i] = sign * np.searchsorted(ordered, x[i]) / len(ordered)
    return out


def _auc(score: np.ndarray, y: np.ndarray) -> float:
    pos, neg = score[y == 1], score[y == 0]
    if not len(pos) or not len(neg):
        return 0.5
    from scipy.stats import rankdata

    ranks = rankdata(np.concatenate([pos, neg]))
    return float((ranks[: len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def auc_judged(score: np.ndarray, y: np.ndarray, tried: int) -> dict:
    """The AUC with its cautious end (Hanley and McNeil's error, the bar raised for `tried`), and
    in each half of the days."""
    from scipy.stats import norm

    ok = np.isfinite(score) & np.isfinite(y)
    s, t = score[ok], y[ok]
    a = _auc(s, t)
    n1, n0 = int(t.sum()), int((1 - t).sum())
    if not n1 or not n0:
        return {"auc": None, "days": int(ok.sum())}
    q1, q2 = a / (2 - a), 2 * a * a / (1 + a)
    se = math.sqrt((a * (1 - a) + (n1 - 1) * (q1 - a * a) + (n0 - 1) * (q2 - a * a)) / (n1 * n0))
    z = norm.ppf(1 - 0.05 / max(1, tried))
    half = len(s) // 2
    halves = [round(_auc(s[:half], t[:half]), 3), round(_auc(s[half:], t[half:]), 3)]
    return {"auc": round(a, 4), "low": round(a - z * se, 4), "halves": halves,
            "days": int(ok.sum()), "rate": round(float(t.mean()), 3)}  # fmt: skip


def screen(data_dir: Path, log=print) -> dict:
    """Every fact at every time against pays and runs on the exploring days, walk-forward, at
    the bar for every one tried; and each against the VIX-priced targets, which the check uses."""
    rows = json.loads((data_dir / DAYS_FILE).read_text())["rows"]
    rows = with_base(data_dir, [r for r in rows if _in(r, EXPLORE)])  # never the check years
    calibration = calibrate(rows)
    targets = targets_of(rows, calibration)
    explore = np.ones(len(rows), dtype=bool)
    jobs = [(name, f) for name in TIMES for f in fact_names(rows, name)]
    tried = len(jobs) * len(TARGETS)
    found = []
    for name, f in jobs:
        x = np.array([np.nan if r.get(f) is None else float(r[f]) for r in rows])
        entry = {"time": name, "fact": f, "family": f[0]}
        for target in TARGETS + ("pays_vix", "runs_vix"):
            y = targets[name][target]
            score = walk_scores(x, y)
            score[~explore] = np.nan
            entry[target] = auc_judged(score, y, tried)
        entry["finalist"] = any(
            entry[t]["auc"] is not None and entry[t]["low"] > 0.5
            and min(entry[t]["halves"]) > 0.5 and entry[f"{t}_vix"]["auc"] > 0.5
            for t in TARGETS)  # fmt: skip
        found.append(entry)
    found.sort(key=lambda e: -max(e[t]["auc"] or 0 for t in TARGETS))
    finalists = [(e["time"], e["fact"]) for e in found if e["finalist"]]
    out = {"method": METHOD, "tried": tried, "calibration": calibration, "facts": found,
           "finalists": finalists}  # fmt: skip
    (data_dir / SCREEN_FILE).write_text(json.dumps(out, indent=1))
    log(f"{tried} tried; finalists: {out['finalists']}")
    return out


# --- by family and all together, walk-forward models ---

MODELS_FILE = FOLDER / "models.json"
KINDS = ("linear", "boosted")
KEEP_FACTS = 8  # the strongest on each training window, as big_days.py keeps
SHARE = 0.2  # a flagged day is in the top fifth of the forecasts of the days before
GROUPS = tuple(p[0] for p in FACT_PREFIXES) + ("all",)


def model_walk(x: np.ndarray, y: np.ndarray, kind: str) -> np.ndarray:
    """Each day from the WARM'th, its chance from a model fitted on the days before only
    (refit every REFIT), on the KEEP_FACTS facts that went with the target most on those days."""
    from spy0dte import day_types

    out = np.full(len(y), np.nan)
    for start in range(WARM, len(y), REFIT):
        train = np.isfinite(y[:start])
        if train.sum() < 100 or len(set(y[:start][train].tolist())) < 2:
            continue
        xt, yt = x[:start][train], y[:start][train]
        cols = np.nonzero(np.isfinite(xt).sum(axis=0) >= 60)[0]
        if not len(cols):
            continue
        cols = day_types._strongest(xt, yt, cols, KEEP_FACTS)
        model = day_types._model(kind, "trend").fit(xt[:, cols], yt)
        test = slice(start, min(start + REFIT, len(y)))
        out[test] = model.predict_proba(x[test][:, cols])[:, 1]
    return out


def straddle_pnl(rows: list[dict], name: str) -> np.ndarray:
    """The straddle bought at T at the ask and sold at 3:45 at the bid, after fees, in dollars."""
    from spy0dte.big_days import _fees

    fees = _fees()
    return np.array([(r[name]["sold"] - r[name]["ask"]) * 100 - fees if "sold" in r[name]
                     else np.nan for r in rows])  # fmt: skip


def _random_edge(values: np.ndarray, flagged: np.ndarray, ok: np.ndarray, draws: int = 4000,
                 seed: int = 0) -> dict:  # fmt: skip
    """The flagged days' average against as many of the same days picked at random: how far
    above, and how often random picks did as well (a one-sided p)."""
    rng = np.random.default_rng(seed)
    pool = values[ok]
    k = int((flagged & ok).sum())
    if k < 5 or len(pool) <= k:
        return {"flagged": k}
    mean = float(values[flagged & ok].mean())
    picks = np.array([rng.choice(pool, k, replace=False).mean() for _ in range(draws)])
    return {"flagged": k, "mean": round(mean, 2), "every_day": round(float(pool.mean()), 2),
            "p": round(float((picks >= mean).mean()), 4)}  # fmt: skip


def judge_forecast(rows: list[dict], name: str, chances: np.ndarray, targets: dict,
                   tried: int) -> dict:  # fmt: skip
    """A forecast at T: its AUC for each target (and the VIX-priced ones), and on its flagged
    days the straddle and (2023 on) the strategies' money, each against as many random days."""
    from spy0dte.big_days import flags

    t = targets[name]
    out = {k: auc_judged(chances, t[k], tried) for k in TARGETS + ("pays_vix", "runs_vix")}
    flagged = flags(chances, SHARE)
    pnl = straddle_pnl(rows, name)
    out["straddle"] = _random_edge(pnl, flagged, np.isfinite(pnl) & np.isfinite(chances))
    money = t["money"]
    out["money"] = _random_edge(money, flagged, np.isfinite(money) & np.isfinite(chances))
    return out


def _is_finalist(judged: dict) -> bool:
    """The plan's rule: the AUC's cautious end (the bar for every one tried) and both halves
    above 0.5, the VIX-priced target agreeing, and the flagged days' straddle and money each
    above as many random days' (one-sided 5%)."""
    for target in TARGETS:
        a = judged[target]
        if a.get("auc") is None or a["low"] <= 0.5 or min(a["halves"]) <= 0.5:
            continue
        if (judged[f"{target}_vix"].get("auc") or 0) <= 0.5:
            continue
        s, m = judged["straddle"], judged["money"]
        if s.get("p", 1) < 0.05 and (m.get("p") is None or m["p"] < 0.05):
            return True
    return False


_SHARED: dict = {}


def _share(rows: list[dict], targets: dict) -> None:
    _SHARED["rows"], _SHARED["targets"] = rows, targets


def _model_job(job: tuple) -> tuple[np.ndarray | None, int]:
    name, group, target, kind = job
    rows = _SHARED["rows"]
    names = [f for f in fact_names(rows, name) if group == "all" or f[0] == group]
    if not names:
        return None, 0
    x = np.array([[np.nan if r.get(f) is None else float(r[f]) for f in names] for r in rows])
    return model_walk(x, _SHARED["targets"][name][target], kind), len(names)


def models(data_dir: Path, processes: int = 6, log=print) -> dict:
    """Every family, and all of them, at every time, for pays and runs, by two kinds of model,
    walk-forward on the exploring days; the bar raised for these and the screen's facts."""
    rows = json.loads((data_dir / DAYS_FILE).read_text())["rows"]
    rows = with_base(data_dir, [r for r in rows if _in(r, EXPLORE)])
    targets = targets_of(rows, calibrate(rows))
    screened = json.loads((data_dir / SCREEN_FILE).read_text())["tried"]
    jobs = [(n, g, tg, k) for n in TIMES for g in GROUPS for tg in TARGETS for k in KINDS]
    tried = screened + len(jobs)
    found = []
    with ProcessPoolExecutor(processes, initializer=_share, initargs=(rows, targets)) as pool:
        for (name, group, target, kind), (chances, facts) in zip(
                jobs, pool.map(_model_job, jobs), strict=True):  # fmt: skip
            if chances is None:
                continue
            judged = judge_forecast(rows, name, chances, targets, tried)
            entry = {"time": name, "group": group, "target": target, "kind": kind,
                     "facts": facts} | judged  # fmt: skip
            entry["finalist"] = _is_finalist(judged)
            found.append(entry)
            log(name, group, target, kind, judged[target].get("auc"), judged[target].get("low"),
                judged[target].get("halves"), "straddle", judged["straddle"].get("mean"),
                judged["straddle"].get("every_day"), judged["straddle"].get("p"))  # fmt: skip
    out = {"method": METHOD, "tried": tried, "models": found,
           "finalists": [(e["time"], e["group"], e["target"], e["kind"]) for e in found
                         if e["finalist"]]}  # fmt: skip
    (data_dir / MODELS_FILE).write_text(json.dumps(out, indent=1))
    log(f"{tried} tried; finalists: {out['finalists']}")
    return out


# --- as the day goes: every minute from 10:00 to 1:00 ---

NOWCAST_FILE = FOLDER / "nowcast.json"
NOWCAST_FROM, NOWCAST_TO = time(10, 0), time(13, 0)
NOWCAST_GROUPS = ("B", "C", "E", "X")  # the families that can be read every minute
NOT_EACH_MINUTE = ("C_volume_so_far",)  # kept only at the decision times


def _anchor(m: int) -> str:
    """The last decision time at or before minute `m`."""
    return [name for name, at in TIMES.items() if _minute(at) <= m][-1]


def _minute_job(args: tuple) -> tuple[str, dict] | None:
    """One day's B and C facts at every minute from NOWCAST_FROM to NOWCAST_TO (named as if at
    that minute's anchor time), and at each: the straddle bought a minute after at the ask and
    sold at 3:45 at the bid, after fees, and whether SPY's net move to 3:45 beat its midpoint."""
    from spy0dte.big_days import _fees, _quotes_at

    data_dir, day_text, usual, before = Path(args[0]), args[1], args[2], args[3]
    day = date.fromisoformat(day_text)
    spy = minutes(data_dir, day)
    straddle = _quotes_at(data_dir, day)
    if spy is None or straddle is None:
        return None
    others = {s: minutes(data_dir, day, s) for s in OTHERS}
    fees, e = _fees(), _minute(EXIT)
    out = {}
    for m in range(_minute(NOWCAST_FROM), _minute(NOWCAST_TO) + 1):
        name = _anchor(m)
        facts = {f"C_{k}_{name}": v for k, v in path_facts(spy, m, usual["SPY"]).items()}
        facts |= {f"B_{k}_{name}": v
                  for k, v in market_facts(spy, others, m, usual, before).items()}  # fmt: skip
        bought = straddle(_clock(m + 1), spot=spy[m - 1][3])
        if bought is None or bought[1] is None or bought[3] is None:
            continue
        sold = straddle(EXIT, strike=bought[0])
        if sold is None:
            continue
        net = abs(spy[e - 1][3] - spy[m - 1][3])
        out[m] = {"facts": facts, "pnl": (sold[2] - bought[1]) * 100 - fees,
                  "runs": float(net > bought[3])}  # fmt: skip
    return day_text, out


def minute_rows(data_dir: Path, rows: list[dict], processes: int = 6) -> dict[str, dict]:
    """`_minute_job` for each of `rows`' days, with the usual ranges and closes before as
    build() reckons them."""
    days = [date.fromisoformat(r["day"]) for r in rows]
    every = sessions(days[0] - timedelta(days=60), days[-1])
    with ProcessPoolExecutor(processes) as pool:
        summaries = {d: f for d, f in pool.map(_summaries, [(str(data_dir), str(d)) for d in every],
                                               chunksize=8) if "SPY" in f}  # fmt: skip
    kept = sorted(summaries)
    jobs = []
    for d in days:
        j = bisect.bisect_left(kept, str(d))
        past = [summaries[k] for k in kept[max(0, j - USUAL) : j]]
        usual = {s: statistics.fmean(p[s]["high"] - p[s]["low"] for p in past if s in p)
                 for s in ("SPY",) + OTHERS if any(s in p for p in past)}  # fmt: skip
        before = {s: past[-1][s]["close"] for s in ("SPY",) + OTHERS if s in past[-1]}
        jobs.append((str(data_dir), str(d), usual, before))
    with ProcessPoolExecutor(processes) as pool:
        return {d: f for d, f in (x for x in pool.map(_minute_job, jobs, chunksize=4) if x)}


def nowcast_names(rows: list[dict], name: str) -> list[str]:
    return [f for f in fact_names(rows, name)
            if f[0] in NOWCAST_GROUPS and not f.startswith(NOT_EACH_MINUTE)]  # fmt: skip


def nowcast_walk(rows: list[dict], each: dict[str, dict], targets: dict, target: str,
                 kind: str) -> list[dict | None]:  # fmt: skip
    """Each day from the WARM'th: the first minute from 10:00 its chance, from the model of that
    minute's anchor time (fitted on the days before only, every REFIT), reaches the top SHARE of
    that model's forecasts of up to the 250 days before at the anchor; None if it never does."""
    from spy0dte import day_types

    names = {n: nowcast_names(rows, n) for n in TIMES}
    x = {n: np.array([[np.nan if r.get(f) is None else float(r[f]) for f in names[n]]
                      for r in rows]) for n in TIMES}  # fmt: skip
    at_anchor = {n: np.full(len(rows), np.nan) for n in TIMES}
    out: list[dict | None] = [None] * len(rows)
    for start in range(WARM, len(rows), REFIT):
        fitted = {}
        for n in TIMES:
            y = targets[n][target][:start]
            train = np.isfinite(y)
            if train.sum() < 100:
                continue
            xt, yt = x[n][:start][train], y[train]
            cols = np.nonzero(np.isfinite(xt).sum(axis=0) >= 60)[0]
            cols = day_types._strongest(xt, yt, cols, KEEP_FACTS)
            fitted[n] = (cols, day_types._model(kind, "trend").fit(xt[:, cols], yt))
        for i in range(start, min(start + REFIT, len(rows))):
            for n, (cols, model) in fitted.items():
                at_anchor[n][i] = model.predict_proba(x[n][i : i + 1, cols])[0, 1]
            day = each.get(rows[i]["day"])
            if not day:
                continue
            for m in sorted(day):
                n = _anchor(m)
                before = at_anchor[n][max(0, i - 250) : i]
                before = before[np.isfinite(before)]
                if n not in fitted or len(before) < 60:
                    continue
                cols, model = fitted[n]
                facts = rows[i] | day[m]["facts"]  # the minute's B and C facts over the anchor's
                v = np.array([[np.nan if facts.get(names[n][c]) is None
                               else float(facts[names[n][c]]) for c in cols]])  # fmt: skip
                if model.predict_proba(v)[0, 1] >= np.quantile(before, 1 - SHARE):
                    out[i] = {"minute": m, **{k: day[m][k] for k in ("pnl", "runs")}}
                    break
    return out


def nowcast(data_dir: Path, target: str, kind: str, processes: int = 6, log=print) -> dict:
    """The day as it goes, on the exploring days with real quotes: each flagged day's straddle
    bought the minute after its flag against the average day's bought at that same minute, and
    how often its run beat what was priced against every day's at that minute."""
    rows = json.loads((data_dir / DAYS_FILE).read_text())["rows"]
    rows = with_base(data_dir, [r for r in rows if _in(r, EXPLORE)])
    targets = targets_of(rows, calibrate(rows))
    each = minute_rows(data_dir, rows, processes)
    flags = nowcast_walk(rows, each, targets, target, kind)
    walked = [i for i in range(WARM, len(rows)) if each.get(rows[i]["day"])]
    usual = {}
    for m in range(_minute(NOWCAST_FROM), _minute(NOWCAST_TO) + 1):
        got = [each[rows[i]["day"]][m] for i in walked if m in each[rows[i]["day"]]]
        if got:
            usual[m] = (statistics.fmean(g["pnl"] for g in got),
                        statistics.fmean(g["runs"] for g in got))  # fmt: skip
    edges = np.array([f["pnl"] - usual[f["minute"]][0] for f in flags if f])
    runs = np.array([f["runs"] - usual[f["minute"]][1] for f in flags if f])
    from spy0dte.big_days import _cautious

    half = len(edges) // 2
    out = {"target": target, "kind": kind, "days": len(walked), "flagged": len(edges),
           "minutes": [f["minute"] for f in flags if f],
           "straddle_edge": [round(v, 2) for v in _cautious(edges)],
           "halves": [round(float(edges[:half].mean()), 2), round(float(edges[half:].mean()), 2)],
           "runs_edge": [round(v, 3) for v in _cautious(runs)],
           "flagged_days": [rows[i]["day"] for i, f in enumerate(flags) if f]}  # fmt: skip
    path = data_dir / NOWCAST_FILE
    kept = json.loads(path.read_text()) if path.exists() else {}
    kept[f"{target}-{kind}"] = out
    path.write_text(json.dumps(kept, indent=1))
    log({k: v for k, v in out.items() if k not in ("minutes", "flagged_days")})
    return out


# --- 2025 on, described ---

DESCRIBED_FILE = FOLDER / "described.json"
DESCRIBE_MOST = 10  # the exploring years' leaders, by how their flagged days' straddle did


def describe(data_dir: Path, processes: int = 6, log=print) -> dict:
    """The exploring years' leading models walked on through DESCRIBED (each day still forecast
    from the days before it only), their results there reported alone. Described, not judged:
    those days were looked at for big days again and again."""
    kept = json.loads((data_dir / MODELS_FILE).read_text())["models"]
    leaders = sorted(kept, key=lambda e: e["straddle"].get("p", 1))[:DESCRIBE_MOST]
    rows = json.loads((data_dir / DAYS_FILE).read_text())["rows"]
    rows = with_base(data_dir, [r for r in rows if r["day"] >= str(EXPLORE[0])])
    targets = targets_of(rows, calibrate(rows))  # calibrated on the exploring days alone
    later = np.array([_in(r, DESCRIBED) for r in rows])
    jobs = [(e["time"], e["group"], e["target"], e["kind"]) for e in leaders]
    found = []
    with ProcessPoolExecutor(processes, initializer=_share, initargs=(rows, targets)) as pool:
        for job, (chances, _) in zip(jobs, pool.map(_model_job, jobs), strict=True):
            name = job[0]
            only = np.where(later, chances, np.nan)
            from spy0dte.big_days import flags

            flagged = flags(chances, SHARE) & later
            t = targets[name]
            pnl = straddle_pnl(rows, name)
            entry = dict(zip(("time", "group", "target", "kind"), job, strict=True))
            entry |= {k: auc_judged(only, t[k], 1) for k in TARGETS}
            entry["straddle"] = _random_edge(pnl, flagged, np.isfinite(pnl) & np.isfinite(only))
            entry["money"] = _random_edge(t["money"], flagged,
                                          np.isfinite(t["money"]) & np.isfinite(only))  # fmt: skip
            found.append(entry)
            log(job, entry[job[2]].get("auc"), entry["straddle"], entry["money"])
    out = {"method": METHOD, "days": int(later.sum()), "models": found}
    (data_dir / DESCRIBED_FILE).write_text(json.dumps(out, indent=1))
    return out


# --- the regime flag's check, once (docs/SURPRISE-DAYS.md, written before it ran) ---

REGIME_CHECK_FILE = FOLDER / "regime-check.json"
REGIME_TIME = "0945"
REGIME_FACTS = ("E_gap", "E_size_1d", "E_surprise_1d", "E_surprise_5d", "E_surprise_20d",
                "E_surprised_20d", "E_vix", "E_vix_change_1d", "E_vix_change_5d")  # fmt: skip


def _matrix(rows: list[dict], names: tuple[str, ...]) -> np.ndarray:
    return np.array([[np.nan if r.get(f) is None else float(r[f]) for f in names] for r in rows])


def regime_model(rows: list[dict], targets: dict):
    """Fitted once on every exploring day with real quotes, for `pays` at REGIME_TIME."""
    from spy0dte import day_types

    y = targets[REGIME_TIME]["pays"]
    ok = np.isfinite(y)
    return day_types._model("linear", "trend").fit(_matrix(rows, REGIME_FACTS)[ok], y[ok])


def vix_straddle_pnl(rows: list[dict], name: str, calibration: dict) -> np.ndarray:
    """The VIX-priced straddle bought at T at the estimated ask and worth SPY's net move at 3:45,
    after fees, in dollars."""
    from spy0dte.big_days import _fees

    c = calibration[name]
    return np.array([(r[name]["net"] - approx_mid(r, name, c["ratio"]) * c["ask"]) * 100 - _fees()
                     for r in rows])  # fmt: skip


def regime_check(data_dir: Path, log=print) -> dict:
    """The frozen regime model on CHECK's days, once, by the rule written before it ran."""
    from spy0dte.big_days import flags

    path = data_dir / REGIME_CHECK_FILE
    if path.exists():
        raise SystemExit(f"The regime check has run: {path}")
    every = json.loads((data_dir / DAYS_FILE).read_text())["rows"]
    explore = [r for r in every if _in(r, EXPLORE)]
    calibration = calibrate(explore)
    model = regime_model(explore, targets_of(explore, calibration))
    rows = [r for r in every if _in(r, CHECK)]
    targets = targets_of(rows, calibration)[REGIME_TIME]
    chances = model.predict_proba(_matrix(rows, REGIME_FACTS))[:, 1]
    chances[~np.isfinite(_matrix(rows, REGIME_FACTS)).all(axis=1)] = np.nan
    flagged = flags(chances, SHARE)
    judged = {k: auc_judged(chances, targets[k], 1) for k in ("pays_vix", "runs_vix")}
    pnl = vix_straddle_pnl(rows, REGIME_TIME, calibration)
    scored = np.isfinite(chances) & np.isfinite(pnl)
    scored[:60] = False  # flags need 60 days before them
    straddle = _random_edge(pnl, flagged, scored)
    a = judged["pays_vix"]
    passed = bool(a["low"] > 0.5 and min(a["halves"]) > 0.5 and straddle.get("p", 1) < 0.05)
    out = {"method": METHOD, "rule": "docs/SURPRISE-DAYS.md, the regime flag's check",
           "days": len(rows), "coefficients": dict(zip(REGIME_FACTS, model[-1].coef_[0].tolist(),
                                                       strict=True)),
           "judged": judged, "straddle": straddle, "passed": passed}  # fmt: skip
    (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    log(json.dumps({k: v for k, v in out.items() if k != "coefficients"}, indent=1))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--more", action="store_true", help="families A, D, F and G")
    parser.add_argument("--screen", action="store_true")
    parser.add_argument("--models", action="store_true")
    parser.add_argument("--nowcast", nargs=2, metavar=("TARGET", "KIND"))
    parser.add_argument("--describe", action="store_true", help="2025 on, described")
    parser.add_argument("--regime-check", action="store_true", help="once, on 2016-2019")
    args = parser.parse_args()
    if args.build:
        build(args.data)
    if args.more:
        build_more(args.data)
    if args.screen:
        found = screen(args.data)
        for e in found["facts"][:40]:
            print(e["time"], f"{e['fact']:34}", *(f"{t} {e[t].get('auc')} [{e[t].get('low')}] "
                  f"{e[t].get('halves')}" for t in TARGETS + ("pays_vix",)))  # fmt: skip
    if args.models:
        models(args.data)
    if args.nowcast:
        nowcast(args.data, *args.nowcast)
    if args.describe:
        describe(args.data)
    if args.regime_check:
        regime_check(args.data)


if __name__ == "__main__":
    main()
