"""Why trend days trend, and how early they can be told (2026-11-08, at the owner's asking).

The plan, the facts and how they're judged were written down first, in docs/WHY-TREND-DAYS.md,
and are kept as written. A trend day is docs/TREND-DAYS.md's: SPY opens in one quarter of its
9:30-4:00 range and closes in the opposite quarter, on a day whose range is at least the
average of the 14 days before. Every fact is taken only from when it was known. Explore on
2023-2024 (The One's EXPLORE); the check years aren't looked at here. It only measures.

    uv run python -m spy0dte.trend_why          # explore 2023-2024
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import numpy as np

from spy0dte import history, news_history, seasonality, the_one, thetadata
from spy0dte.models import ET

FILE = Path("research") / "trend-why.json"
AVERAGE_OF = 14  # days behind the average range, as in the trend-day rule
TIMES = (time(9, 45), time(10, 0), time(10, 30))
MARKETS = ("QQQ", "IWM", "DIA", "RSP")

# Scheduled releases, from the Fed's and the Bureau of Labor Statistics' published schedules
FOMC = """2020-01-29 2020-04-29 2020-06-10 2020-07-29 2020-09-16 2020-11-05 2020-12-16
2021-01-27 2021-03-17 2021-04-28 2021-06-16 2021-07-28 2021-09-22 2021-11-03 2021-12-15
2022-01-26 2022-03-16 2022-05-04 2022-06-15 2022-07-27 2022-09-21 2022-11-02 2022-12-14
2023-02-01 2023-03-22 2023-05-03 2023-06-14 2023-07-26 2023-09-20 2023-11-01 2023-12-13
2024-01-31 2024-03-20 2024-05-01 2024-06-12 2024-07-31 2024-09-18 2024-11-07 2024-12-18
2025-01-29 2025-03-19 2025-05-07 2025-06-18 2025-07-30 2025-09-17 2025-10-29 2025-12-10
2026-01-28 2026-03-18 2026-04-29 2026-06-17 2026-07-29 2026-09-16 2026-10-28 2026-12-09
2027-01-27 2027-03-17 2027-04-28 2027-06-09 2027-07-28 2027-09-15 2027-10-27 2027-12-08"""
CPI = """2020-01-14 2020-02-13 2020-03-11 2020-04-10 2020-05-12 2020-06-10 2020-07-14 2020-08-12
2020-09-11 2020-10-13 2020-11-12 2020-12-10 2021-01-13 2021-02-10 2021-03-10 2021-04-13
2021-05-12 2021-06-10 2021-07-13 2021-08-11 2021-09-14 2021-10-13 2021-11-10 2021-12-10
2022-01-12 2022-02-10 2022-03-10 2022-04-12 2022-05-11 2022-06-10 2022-07-13 2022-08-10
2022-09-13 2022-10-13 2022-11-10 2022-12-13 2023-01-12 2023-02-14 2023-03-14 2023-04-12
2023-05-10 2023-06-13 2023-07-12 2023-08-10 2023-09-13 2023-10-12 2023-11-14 2023-12-12
2024-01-11 2024-02-13 2024-03-12 2024-04-10 2024-05-15 2024-06-12 2024-07-11 2024-08-14
2024-09-11 2024-10-10 2024-11-13 2024-12-11 2025-01-15 2025-02-12 2025-03-12 2025-04-10
2025-05-13 2025-06-11 2025-07-15 2025-08-12 2025-09-11 2025-10-24 2025-12-18 2026-01-13
2026-02-13 2026-03-11 2026-04-10 2026-05-12 2026-06-10 2026-07-14 2026-08-12 2026-09-11
2026-10-14 2026-11-10 2026-12-10 2027-01-13 2027-02-11 2027-03-10 2027-04-13
2027-05-12 2027-06-10 2027-07-14 2027-08-11 2027-09-14 2027-10-14 2027-11-10 2027-12-10"""
JOBS = """2020-01-10 2020-02-07 2020-03-06 2020-04-03 2020-05-08 2020-06-05 2020-07-02 2020-08-07
2020-09-04 2020-10-02 2020-11-06 2020-12-04 2021-01-08 2021-02-05 2021-03-05 2021-04-02
2021-05-07 2021-06-04 2021-07-02 2021-08-06 2021-09-03 2021-10-08 2021-11-05 2021-12-03
2022-01-07 2022-02-04 2022-03-04 2022-04-01 2022-05-06 2022-06-03 2022-07-08 2022-08-05
2022-09-02 2022-10-07 2022-11-04 2022-12-02 2023-01-06 2023-02-03 2023-03-10 2023-04-07
2023-05-05 2023-06-02 2023-07-07 2023-08-04 2023-09-01 2023-10-06 2023-11-03 2023-12-08
2024-01-05 2024-02-02 2024-03-08 2024-04-05 2024-05-03 2024-06-07 2024-07-05 2024-08-02
2024-09-06 2024-10-04 2024-11-01 2024-12-06 2025-01-10 2025-02-07 2025-03-07 2025-04-04
2025-05-02 2025-06-06 2025-07-03 2025-08-01 2025-09-05 2025-11-20 2025-12-16 2026-01-09
2026-02-11 2026-03-06 2026-04-03 2026-05-08 2026-06-05 2026-07-02 2026-08-07 2026-09-04
2026-10-02 2026-11-06 2026-12-04 2027-01-08 2027-02-05 2027-03-05 2027-04-02
2027-05-07 2027-06-04 2027-07-02 2027-08-06 2027-09-03 2027-10-08 2027-11-05 2027-12-03"""
EVENTS = {name: {date.fromisoformat(d) for d in text.split()}
          for name, text in (("fed", FOMC), ("cpi", CPI), ("jobs", JOBS))}  # fmt: skip

# The headlines' subjects (the "why", after the fact), fixed with the plan
SUBJECTS = {
    "inflation": r"\bcpi\b|inflation|\bppi\b|\bpce\b",
    "fed": r"\bfed\b|powell|fomc|rate cut|rate hike|interest rate",
    "jobs": r"payroll|jobs report|jobless|unemployment|nonfarm",
    "earnings": r"earnings|\beps\b|guidance|quarterly results",
    "megacaps": r"nvidia|apple|microsoft|amazon|alphabet|google|\bmeta\b|tesla",
    "tariffs": r"tariff|trade war|trade deal",
    "banks": r"\bbank|svb|credit suisse|regional lender",
    "yields": r"yield|treasur|bond",
    "geopolitics": r"\bwar\b|israel|iran|ukraine|russia|china|missile|attack",
    "oil": r"\boil\b|crude|opec",
}


def _cboe(path: Path, column: str) -> dict[date, float]:
    out = {}
    if not path.exists():
        return out
    with path.open() as f:
        for row in csv.DictReader(f):
            m, d, y = row["DATE"].split("/")
            out[date(int(y), int(m), int(d))] = float(row[column])
    return out


def _session(bars):
    return [b for b in bars if history.OPEN <= b.start.astimezone(ET).time() < history.CLOSE]


def _at(bars, t: time):
    """The session's candles that had ended by `t`."""
    return [b for b in bars if b.end.astimezone(ET).time() <= t]


def _stories(data_dir: Path, day: date) -> list[dict]:
    out = []
    for d in (day - timedelta(days=3), day - timedelta(days=2), day - timedelta(days=1), day):
        out += news_history.load(data_dir, d)
    return out


def _made(story: dict) -> float:
    return datetime.fromisoformat(story["created_at"].replace("Z", "+00:00")).timestamp()


def _put_share(data_dir: Path, day: date, t: time) -> float | None:
    kept = thetadata.load_volume(data_dir, day)
    if kept is None:
        return None
    symbols, minutes, trades, _ = kept
    until = datetime.combine(day, t, ET).timestamp()
    cols = np.nonzero(minutes + 60 <= until)[0]
    if not len(cols):
        return None
    vol = trades[:, cols, 0].sum(axis=1).astype(float)
    puts = np.array([s[9] == "P" for s in symbols])
    total = vol.sum()
    return float(vol[puts].sum() / total) if total else None


def _trend(o, hi, lo, c, wide) -> int:
    rng = hi - lo
    if not wide or rng <= 0:
        return 0
    po, pc = (o - lo) / rng, (c - lo) / rng
    return 1 if po <= 0.25 and pc >= 0.75 else -1 if po >= 0.75 and pc <= 0.25 else 0


def days_of(data_dir: Path, first: date, last: date, log=print) -> list[dict]:
    """Each trading day from `first` to `last` with its trend label and its facts."""
    vix = _cboe(data_dir / "history" / "cboe" / "VIX.csv", "CLOSE")
    vix1d = _cboe(data_dir / "history" / "cboe" / "VIX1D.csv", "OPEN")
    start = first - timedelta(days=40)  # enough days before for the averages
    rows, past = [], []  # past: earlier days' sessions, newest last
    day = start
    while day <= last:
        if day.weekday() < 5 and not history.early_close(day):
            bars = _session(history.spy_minutes(data_dir, day)[1])
            if len(bars) >= 380:
                row = _one(data_dir, day, bars, past, vix, vix1d) if day >= first else None
                o, c = bars[0].open, bars[-1].close
                hi, lo = max(b.high for b in bars), min(b.low for b in bars)
                ranges = [p["range"] for p in past[-AVERAGE_OF:]]
                wide = len(ranges) == AVERAGE_OF and hi - lo >= statistics.fmean(ranges)
                past.append({"day": day, "open": o, "close": c, "high": hi, "low": lo,
                             "range": hi - lo, "trend": _trend(o, hi, lo, c, wide),
                             "volume": {t: sum(b.volume for b in _at(bars, t)) for t in TIMES},
                             "put_share": row["_put_share"] if row else {}})  # fmt: skip
                if row:
                    row["trend"] = past[-1]["trend"]
                    rows.append(row)
                    if len(rows) % 50 == 0:
                        log(f"  {len(rows)} days read, to {day}")
        day += timedelta(days=1)
    return rows


def _one(data_dir: Path, day: date, bars, past, vix, vix1d) -> dict | None:
    if len(past) < 20:
        return None
    before = past[-1]
    avg = statistics.fmean(p["range"] for p in past[-AVERAGE_OF:])
    o = bars[0].open
    f: dict = {"day": str(day)}
    # before the open
    for name, days in EVENTS.items():
        f[name] = int(day in days)
    f["prior_range"] = before["range"] / avg
    f["prior_nr7"] = int(before["range"] <= min(p["range"] for p in past[-7:]))
    f["prior_trend"] = int(before["trend"] != 0)
    earlier = [d for d in sorted(vix) if d < day]
    f["vix"] = vix[earlier[-1]] if earlier else None
    f["vix_5d"] = vix[earlier[-1]] - vix[earlier[-6]] if len(earlier) > 6 else None
    stories = _stories(data_dir, day)
    prior_close = datetime.combine(before["day"], time(16), ET)
    open_at = datetime.combine(day, time(9, 25), ET)
    f["_story_times"] = sorted(news_history.usable_from(s).timestamp() for s in stories)
    f["overnight_news"] = sum(prior_close.timestamp() <= t < open_at.timestamp()
                              for t in f["_story_times"])  # fmt: skip
    f["weekday"] = day.weekday()
    f["turn_of_month"] = int(seasonality.turn_of_month(day))
    # at the open
    f["gap"] = (o - before["close"]) / avg
    f["gap_size"] = abs(f["gap"])
    f["open_outside"] = int(o > before["high"] or o < before["low"])
    f["vix1d_vs_vix"] = vix1d[day] / f["vix"] if day in vix1d and f["vix"] else None
    # whole-day headline subjects, for the why (after the fact)
    whole_end = datetime.combine(day, time(16), ET).timestamp()
    f["subjects"] = Counter()
    for s in stories:
        made = _made(s)
        if prior_close.timestamp() <= made < whole_end:
            text = f"{s.get('headline') or ''} {s.get('summary') or ''}".lower()
            for subject, pattern in SUBJECTS.items():
                if re.search(pattern, text):
                    f["subjects"][subject] += 1
    by_1030 = datetime.combine(day, time(10, 30), ET).timestamp()
    f["headlines"] = [
        s["headline"] for s in stories
        if prior_close.timestamp() <= _made(s) < by_1030
    ][:8]  # fmt: skip
    # during the morning
    markets = {m: _session(history.load_minutes(data_dir, m, day, history.ALPACA))
               for m in MARKETS}  # fmt: skip
    f["_put_share"] = {}
    for t in TIMES:
        k = t.strftime("%H%M")
        so_far = _at(bars, t)
        price = so_far[-1].close
        hi, lo = max(b.high for b in so_far), min(b.low for b in so_far)
        move = price - o
        side = 1 if move >= 0 else -1
        f[f"move_{k}"] = move / avg
        f[f"move_size_{k}"] = abs(move) / avg
        f[f"range_{k}"] = (hi - lo) / avg
        pv = v = 0.0
        on_side = counted = 0
        for b in so_far:
            v += b.volume
            pv += b.volume * (b.high + b.low + b.close) / 3
            if b.end.astimezone(ET).time() > time(9, 35) and v:
                counted += 1
                on_side += (b.close - pv / v) * side > 0
        f[f"one_sided_{k}"] = on_side / counted if counted else None
        f[f"drive_{k}"] = (
            (1 - ((o - lo) if side > 0 else (hi - o)) / (hi - lo)) if hi > lo else None
        )
        f[f"broke_prior_{k}"] = int(hi > before["high"] if side > 0 else lo < before["low"])
        vols = [p["volume"][t] for p in past[-AVERAGE_OF:]]
        f[f"rel_volume_{k}"] = sum(b.volume for b in so_far) / statistics.fmean(vols)
        agree = []
        for m_bars in markets.values():
            m_so_far = _at(m_bars, t)
            if m_so_far:
                agree.append((m_so_far[-1].close - m_bars[0].open) * side > 0)
        f[f"markets_agree_{k}"] = sum(agree) if len(agree) == len(MARKETS) else None
        share = _put_share(data_dir, day, t)
        f["_put_share"][t] = share
        earlier_shares = [p["put_share"].get(t) for p in past[-AVERAGE_OF:]]
        earlier_shares = [s for s in earlier_shares if s is not None]
        enough = share is not None and len(earlier_shares) >= 10
        f[f"put_tilt_{k}"] = share - statistics.fmean(earlier_shares) if enough else None
        t_end = datetime.combine(day, t, ET).timestamp()
        t_open = datetime.combine(day, time(9, 30), ET).timestamp()
        f[f"news_since_open_{k}"] = sum(t_open <= x < t_end for x in f["_story_times"])
    del f["_story_times"]
    f["subjects"] = dict(f["subjects"])
    return f


FACTS_BEFORE = (
    "fed",
    "cpi",
    "jobs",
    "prior_range",
    "prior_nr7",
    "prior_trend",
    "vix",
    "vix_5d",
    "overnight_news",
    "turn_of_month",
    "gap_size",
    "open_outside",
    "vix1d_vs_vix",
)
FACTS_AT = (
    "move_size",
    "range",
    "one_sided",
    "drive",
    "broke_prior",
    "rel_volume",
    "markets_agree",
    "put_tilt",
    "news_since_open",
)
SIGNED = ("gap", "move", "put_tilt")  # facts whose sign says which way, set against the trend's


def facts() -> list[str]:
    return list(FACTS_BEFORE) + [f"{n}_{t.strftime('%H%M')}" for t in TIMES for n in FACTS_AT]


def judge(rows: list[dict]) -> dict:
    from scipy.stats import mannwhitneyu

    names = facts()
    tried = len(names)
    out = {"days": len(rows), "trend_days": sum(r["trend"] != 0 for r in rows),
           "up": sum(r["trend"] > 0 for r in rows), "down": sum(r["trend"] < 0 for r in rows),
           "tried": tried, "facts": {}}  # fmt: skip
    for name in names:
        pairs = [(r[name], r["trend"] != 0) for r in rows if r.get(name) is not None]
        yes = [v for v, t in pairs if t]
        no = [v for v, t in pairs if not t]
        if len(yes) < 10 or len(no) < 10:
            continue
        test = mannwhitneyu(yes, no, alternative="two-sided")
        auc = test.statistic / (len(yes) * len(no))
        values = sorted(v for v, _ in pairs)
        cuts = (values[len(values) // 3], values[2 * len(values) // 3])
        thirds = [[t for v, t in pairs if v < cuts[0]],
                  [t for v, t in pairs if cuts[0] <= v < cuts[1]],
                  [t for v, t in pairs if v >= cuts[1]]]  # fmt: skip
        if len(set(values)) <= 5:  # a yes/no or a count: by value instead
            thirds = [[t for v, t in pairs if v == x] for x in sorted(set(values))]
            groups = [str(x) for x in sorted(set(values))]
        else:
            groups = [f"under {cuts[0]:.3g}", f"{cuts[0]:.3g} to {cuts[1]:.3g}",
                      f"{cuts[1]:.3g} and over"]  # fmt: skip
        out["facts"][name] = {
            "days": len(pairs),
            "auc": round(auc, 3),
            "p": test.pvalue,
            "beyond_luck": bool(test.pvalue * tried < 0.05),
            "mean_trend": round(statistics.fmean(yes), 3),
            "mean_other": round(statistics.fmean(no), 3),
            "groups": {
                g: {"days": len(x), "trend_rate": round(sum(x) / len(x), 3) if x else None}
                for g, x in zip(groups, thirds, strict=True)
            },  # fmt: skip
        }
    for name in ("gap",) + tuple(f"{s}_{t.strftime('%H%M')}" for t in TIMES
                                 for s in ("move", "put_tilt")):  # fmt: skip
        signed = [(r[name], r["trend"]) for r in rows if r["trend"] and r.get(name)]
        if signed:
            way = -1 if name.startswith("put_tilt") else 1  # more puts: down
            right = sum((v * way > 0) == (t > 0) for v, t in signed)
            out["facts"].setdefault(name, {})["direction_right"] = round(right / len(signed), 3)
    out["weekday"] = {d: round(statistics.fmean([r["trend"] != 0 for r in rows
                                                if r["weekday"] == i]), 3)
                      for i, d in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri"))}  # fmt: skip
    subjects = {}
    for s in SUBJECTS:
        on = [r["subjects"].get(s, 0) for r in rows if r["trend"]]
        off = [r["subjects"].get(s, 0) for r in rows if not r["trend"]]
        subjects[s] = {"trend_days": round(statistics.fmean(on), 2),
                       "other_days": round(statistics.fmean(off), 2)}  # fmt: skip
    out["subjects"] = subjects
    out["each_trend_day"] = [
        {k: r.get(k) for k in ("day", "trend", "fed", "cpi", "jobs", "gap", "vix", "move_1000",
                               "range_1000", "subjects", "headlines")}
        for r in rows if r["trend"]
    ]  # fmt: skip
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    first, last = the_one.EXPLORE
    rows = days_of(args.data, first, last, log=lambda s: print(s, flush=True))
    for r in rows:
        r.pop("_put_share", None)
    kept = {"made": datetime.now(UTC).isoformat(), "first": str(first), "last": str(last),
            "judged": judge(rows), "rows": rows}  # fmt: skip
    path = args.data / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(kept, indent=1, default=str))
    j = kept["judged"]
    print(f"{j['days']} days, {j['trend_days']} trend days ({j['up']} up, {j['down']} down)")
    for name, f in sorted(j["facts"].items(), key=lambda x: -abs(x[1].get("auc", 0.5) - 0.5)):
        print(name, f)


if __name__ == "__main__":
    main()
