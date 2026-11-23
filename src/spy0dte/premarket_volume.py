"""Volume before the open and the size of the day (docs/PREMARKET-VOLUME.md, its plan written first;
2026-11-17, the owner: "is there any way maybe we can use volume during the overnight and premarket
to somehow determine if a day is going to be bigger than usual or not?").

By 9:45, does how much traded before the open tell a day whose rest is bigger than usual (the 9:45
flag's own target, `big_days._big`), a day the straddle pays (surprise_days.py's `pays` and `runs`),
or add anything to the flag? The facts (family V, `facts`) are SPY's, QQQ's and the country funds'
volume before the open, each against the same window on the 20 trading days before, from Alpaca's
minutes as traded. One fact at a time walk-forward (`screen`), added to the flag (`added`), each
explored on 2020-2024; the screen's finalists checked once (`check`) on 2025 to 2026-09-25; and the
recorded nights' futures volume described (`nights`). It only measures.

    uv run python -m spy0dte.premarket_volume --fetch
    uv run python -m spy0dte.premarket_volume --facts
    uv run python -m spy0dte.premarket_volume --screen
    uv run python -m spy0dte.premarket_volume --added
    uv run python -m spy0dte.premarket_volume --check     # once
    uv run python -m spy0dte.premarket_volume --nights
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import statistics
import urllib.parse
from datetime import date, datetime, time
from pathlib import Path

import numpy as np

from spy0dte import foreign_markets as fm
from spy0dte import surprise_days as sd
from spy0dte.models import ET

METHOD = 1
FOLDER = Path("research") / "premarket-volume"
MINUTES_DIR = FOLDER / "minutes"  # SPY and QQQ, 4:00 PM the trading day before to 9:30 AM
FACTS_FILE = FOLDER / "facts.json"
SCREEN_FILE = FOLDER / "screen.json"
ADDED_FILE = FOLDER / "added.json"
CHECK_FILE = FOLDER / "check.json"
NIGHTS_FILE = FOLDER / "nights.json"
FIRST_FETCH = date(2019, 11, 1)
EXPLORE, CHECK, RECORDED = fm.EXPLORE, fm.CHECK, fm.RECORDED
TIME = "0945"
USUAL = 20
TARGETS = ("big", "pays", "runs")
TRIED = 1788 + 98 + 26  # surprise_days', foreign_markets', and these 24 + 2
PRE = (time(4), time(9, 30))
EARLY, LATE = (time(4), time(8)), (time(8), time(9, 30))
AFTER = (time(16), time(20))
FACTS = ("V_pre", "V_pre_early", "V_pre_late", "V_pre_range", "V_pre_per_range", "V_after",
         "V_qqq_pre", "V_abroad_pre")  # fmt: skip


# --- the data ---


def fetch(data_dir: Path, last: date, keys=None, get=None, log=print) -> int:
    """SPY's and QQQ's minutes from 4:00 PM the trading day before to 9:30 AM, each trading day
    (Alpaca, as traded, split-adjusted)."""
    from spy0dte import day_types, history, holidays

    keys = keys or history.alpaca_keys()
    get = get or history._alpaca_get
    folder = data_dir / MINUTES_DIR
    folder.mkdir(parents=True, exist_ok=True)
    kept = 0
    for day in day_types._days(FIRST_FETCH, last):
        path = folder / f"{day}.json.gz"
        if path.exists():
            continue
        before = holidays.previous_trading_day(day)
        query = {"symbols": "SPY,QQQ", "timeframe": "1Min",
                 "start": day_types._stamp(before, AFTER[0]), "end": day_types._stamp(day, PRE[1]),
                 "limit": 10_000, "adjustment": "split", "feed": "sip"}  # fmt: skip
        found: dict[str, list] = {}
        while True:
            url = f"{history.ALPACA_URL}?{urllib.parse.urlencode(query)}"
            data = day_types._ask(url, keys, get)
            for symbol, rows in (data.get("bars") or {}).items():
                found.setdefault(symbol, []).extend(rows)
            if not data.get("next_page_token"):
                break
            query["page_token"] = data["next_page_token"]
        path.write_bytes(gzip.compress(json.dumps(found).encode()))
        kept += 1
        if kept % 250 == 0:
            log(f"  {kept} days kept, to {day}")
    log(f"{kept} new days of SPY's and QQQ's minutes before the open.")
    return kept


# --- the facts ---


def _load(path: Path) -> dict:
    return json.loads(gzip.decompress(path.read_bytes())) if path.exists() else {}


def window(bars: list[dict], day: date, span: tuple[time, time]) -> list[dict]:
    """The bars of `day` starting from span[0] up to, not including, span[1]."""
    return [b for b in bars if (t := fm._et(b)).date() == day and span[0] <= t.time() < span[1]]


def raw(data_dir: Path, day: date) -> dict[str, float]:
    """A day's readings before they're set against the usual."""
    from spy0dte import holidays

    found = _load(data_dir / MINUTES_DIR / f"{day}.json.gz")
    out: dict[str, float] = {}
    spy, qqq = found.get("SPY", []), found.get("QQQ", [])
    if spy:
        pre = window(spy, day, PRE)
        out["pre"] = float(sum(b["v"] for b in pre))
        out["pre_early"] = float(sum(b["v"] for b in window(spy, day, EARLY)))
        out["pre_late"] = float(sum(b["v"] for b in window(spy, day, LATE)))
        if pre:
            out["pre_range"] = max(b["h"] for b in pre) - min(b["l"] for b in pre)
        after = window(spy, holidays.previous_trading_day(day), AFTER)
        out["after"] = float(sum(b["v"] for b in after))
    if qqq:
        out["qqq_pre"] = float(sum(b["v"] for b in window(qqq, day, PRE)))
    funds = _load(data_dir / fm.FUNDS_DIR / f"{day}.json.gz")
    for f in fm.FUNDS:
        if f in funds:
            out[f"fund_{f}"] = float(sum(b["v"] for b in window(funds[f], day, PRE)))
    return out


def against_usual(raws: list[tuple[str, dict]], i: int, key: str) -> float | None:
    """Day i's reading over its mean on the USUAL trading days before (at least 15 of them)."""
    value = raws[i][1].get(key)
    past = [r.get(key) for _, r in raws[max(0, i - USUAL) : i]]
    past = [p for p in past if p]
    if value is None or len(past) < 15:
        return None
    return value / statistics.fmean(past)


def facts_from(raws: list[tuple[str, dict]]) -> dict[str, dict[str, float]]:
    out = {}
    for i, (day, _) in enumerate(raws):
        f = {}
        for name, key in (("V_pre", "pre"), ("V_pre_early", "pre_early"),
                          ("V_pre_late", "pre_late"), ("V_pre_range", "pre_range"),
                          ("V_after", "after"), ("V_qqq_pre", "qqq_pre")):  # fmt: skip
            if (v := against_usual(raws, i, key)) is not None:
                f[name] = v
        if f.get("V_pre") is not None and f.get("V_pre_range"):
            f["V_pre_per_range"] = f["V_pre"] / f["V_pre_range"]
        funds = [v for k in fm.FUNDS if (v := against_usual(raws, i, f"fund_{k}")) is not None]
        if len(funds) >= len(fm.FUNDS) / 2:
            f["V_abroad_pre"] = statistics.fmean(funds)
        out[day] = f
    return out


def build_facts(data_dir: Path, log=print) -> dict:
    from spy0dte import day_types

    days = day_types._days(FIRST_FETCH, RECORDED[1])
    raws = [(str(d), raw(data_dir, d)) for d in days]
    out = facts_from(raws)
    (data_dir / FACTS_FILE).write_text(json.dumps(out))
    log(f"{len(out)} days; facts on {sum(1 for f in out.values() if f)}.")
    return out


# --- judged ---


def _big_by_day(data_dir: Path) -> dict[str, float]:
    from spy0dte import big_days

    rows = big_days.all_rows(data_dir)
    big = big_days._big(rows, TIME)
    return {r["day"]: float(b) for r, b in zip(rows, big, strict=True) if np.isfinite(b)}


def _rows(data_dir: Path, stretch: tuple[date, date]) -> tuple[list[dict], dict]:
    every = json.loads((data_dir / sd.DAYS_FILE).read_text())["rows"]
    facts = json.loads((data_dir / FACTS_FILE).read_text())
    rows = [r | facts.get(r["day"], {}) for r in every if sd._in(r, stretch)]
    return rows, _big_by_day(data_dir)


def _targets(rows: list[dict], big: dict, calibration: dict) -> dict[str, np.ndarray]:
    t = sd.targets_of(rows, calibration)[TIME]
    t["big"] = np.array([big.get(r["day"], np.nan) for r in rows])
    return t


def _qualifies(entry: dict, t: str) -> bool:
    """The screen's rule for one target: the AUC's cautious end and both halves above 0.5, and
    for pays and runs the VIX-priced version agreeing."""
    a = entry[t]
    return bool(a["auc"] is not None and a["low"] > 0.5 and min(a["halves"]) > 0.5
                and (t == "big" or (entry[f"{t}_vix"]["auc"] or 0) > 0.5))  # fmt: skip


def screen(data_dir: Path, log=print) -> dict:
    rows, big = _rows(data_dir, EXPLORE)
    calibration = sd.calibrate(rows)
    targets = _targets(rows, big, calibration)
    found = []
    for f in FACTS:
        x = fm._column(rows, f)
        entry = {"fact": f}
        for target in (*TARGETS, "pays_vix", "runs_vix"):
            entry[target] = sd.auc_judged(
                sd.walk_scores(x, targets[target]), targets[target], TRIED
            )
        entry["finalist"] = any(_qualifies(entry, t) for t in TARGETS)
        found.append(entry)
        log(f, {t: (entry[t]["auc"], entry[t]["low"], entry[t]["halves"]) for t in TARGETS})
    out = {"method": METHOD, "tried": TRIED, "facts": found,
           "finalists": [e["fact"] for e in found if e["finalist"]]}  # fmt: skip
    (data_dir / SCREEN_FILE).write_text(json.dumps(out, indent=1))
    log(f"finalists: {out['finalists']}")
    return out


def _paired_gain(a: np.ndarray, b: np.ndarray, y: np.ndarray, draws: int = 2000) -> dict:
    """b's AUC less a's on the same days, with a paired bootstrap of days (its cautious end at
    the bar for TRIED), and in each half."""
    from scipy.stats import norm

    ok = np.isfinite(a) & np.isfinite(b) & np.isfinite(y)
    a, b, y = a[ok], b[ok], y[ok]
    gain = sd._auc(b, y) - sd._auc(a, y)
    rng = np.random.default_rng(0)
    boots = []
    for _ in range(draws):
        k = rng.integers(0, len(y), len(y))
        boots.append(sd._auc(b[k], y[k]) - sd._auc(a[k], y[k]))
    se = float(np.std(boots))
    z = norm.ppf(1 - 0.05 / TRIED)
    h = len(y) // 2
    halves = [round(sd._auc(b[s], y[s]) - sd._auc(a[s], y[s]), 4)
              for s in (slice(0, h), slice(h, None))]  # fmt: skip
    return {"days": int(ok.sum()), "flag_auc": round(sd._auc(a, y), 4),
            "with_volume_auc": round(sd._auc(b, y), 4), "gain": round(gain, 4),
            "low": round(gain - z * se, 4), "halves": halves}  # fmt: skip


def _flag_rows(data_dir: Path, last: date) -> list[dict]:
    from spy0dte import big_days

    facts = json.loads((data_dir / FACTS_FILE).read_text())
    return [
        r | facts.get(r["day"], {}) for r in big_days.all_rows(data_dir) if r["day"] <= str(last)
    ]


def added(data_dir: Path, log=print) -> dict:
    """The flag's walk-forward forecast against the same with the V facts, on the exploring years;
    and, described, on through the check years."""
    from spy0dte import big_days

    out = {"method": METHOD}
    for stretch, label in ((EXPLORE, "explore"), ((EXPLORE[0], CHECK[1]), "described")):
        rows = _flag_rows(data_dir, stretch[1])
        names = big_days.live_names(rows)
        names = [n for n in names if not n.startswith("V_")]
        y = big_days._big(rows, TIME)
        flag = big_days.forecast(rows, TIME, "big", "boosted", names)
        with_v = big_days.forecast(rows, TIME, "big", "boosted", names + list(FACTS))
        keep = np.array([label == "explore" or r["day"] >= str(CHECK[0]) for r in rows])
        y = np.where(keep, y, np.nan)
        out[label] = _paired_gain(flag, with_v, y)
        top_a, top_b = (
            big_days.flags(flag, big_days.BIG_SHARE),
            big_days.flags(with_v, big_days.BIG_SHARE),
        )
        ok = np.isfinite(y)
        out[label] |= {"big_when_flagged": round(float(y[top_a & ok].mean()), 3),
                       "big_when_flagged_with_volume": round(float(y[top_b & ok].mean()), 3),
                       "big_usually": round(float(y[ok].mean()), 3)}  # fmt: skip
        log(label, out[label])
    a = out["explore"]
    out["adds"] = bool(a["low"] > 0 and min(a["halves"]) > 0)
    (data_dir / ADDED_FILE).write_text(json.dumps(out, indent=1))
    return out


def check(data_dir: Path, log=print) -> dict:
    """Once: the screen's finalists on CHECK's days by the plan's rule, and every fact described."""
    from spy0dte.big_days import flags

    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run: {path}")
    screened = json.loads((data_dir / SCREEN_FILE).read_text())["facts"]
    pairs = {(e["fact"], t) for e in screened for t in TARGETS if _qualifies(e, t)}  # finalists
    finalists = sorted({f for f, _ in pairs})
    explore, big = _rows(data_dir, EXPLORE)
    calibration = sd.calibrate(explore)
    both, _ = _rows(data_dir, (EXPLORE[0], CHECK[1]))
    targets = _targets(both, big, calibration)
    in_check = np.array([sd._in(r, CHECK) for r in both])
    count = max(1, len(pairs))
    pnl = sd.straddle_pnl(both, TIME)
    judged, described = {}, []
    for f in FACTS:
        entry = {"fact": f}
        for t in TARGETS:
            score = sd.walk_scores(fm._column(both, f), targets[t])
            score[~in_check] = np.nan
            entry[t] = sd.auc_judged(score, targets[t], 1)
            if (f, t) in pairs:  # judged only on the target it was a finalist for
                a = sd.auc_judged(score, targets[t], count)
                flagged = flags(score, sd.SHARE) & in_check
                values = targets[t] if t == "big" else pnl
                edge = sd._random_edge(values, flagged, np.isfinite(score) & np.isfinite(values))
                passed = bool(a["auc"] and a["low"] > 0.5 and min(a["halves"]) > 0.5
                              and edge.get("p", 1) < 0.05 / count)  # fmt: skip
                judged[f"{f} {t}"] = {"auc": a, "edge": edge, "passed": passed}
        described.append(entry)
    out = {"method": METHOD, "rule": "docs/PREMARKET-VOLUME.md, The days",
           "days": int(in_check.sum()), "finalists": finalists, "judged": judged,
           "described": described}  # fmt: skip
    path.write_text(json.dumps(out, indent=1))
    log(json.dumps({k: v for k, v in out.items() if k != "described"}, indent=1))
    for e in described:
        log("described", e["fact"], {t: (e[t]["auc"], e[t]["halves"]) for t in TARGETS})
    return out


def nights(data_dir: Path, log=print) -> list[dict]:
    """The recorded nights: S&P and Nasdaq futures' volume from the 4 PM close to 9:30 against
    the nights before (at least 5), beside whether the day was big and paid (hindsight)."""
    from spy0dte import big_move_days as bm
    from spy0dte import holidays

    volumes: dict[str, dict[str, float]] = {}
    with (data_dir / bm.FUTURES_FILE).open() as f:
        bars = list(csv.DictReader(f))
    cases = json.loads((data_dir / bm.CASES_FILE).read_text())
    big = _big_by_day(data_dir)
    out = []
    for c in cases:
        day = date.fromisoformat(c["day"])
        start = datetime.combine(holidays.previous_trading_day(day), time(16), ET)
        end = datetime.combine(day, time(9, 30), ET)
        for symbol in ("ES", "NQ"):
            v = sum(float(b["volume"]) for b in bars if b["symbol"] == symbol
                    and start <= bm._utc(b["start"])
                    and bm._utc(b["start"]) + bm.BAR <= end)  # fmt: skip
            volumes.setdefault(symbol, {})[c["day"]] = v
        row = {"day": c["day"], "paid": c["paid"], "big": big.get(c["day"])}
        for symbol in ("ES", "NQ"):
            past = [volumes[symbol][d] for d in sorted(volumes[symbol]) if d < c["day"]][-USUAL:]
            if len(past) >= 5 and statistics.fmean(past):
                row[f"{symbol}_night"] = round(
                    volumes[symbol][c["day"]] / statistics.fmean(past), 3
                )
        out.append(row)
    (data_dir / NIGHTS_FILE).write_text(json.dumps(out, indent=1))
    for key in ("paid", "big"):
        for symbol in ("ES", "NQ"):
            yes = [r[f"{symbol}_night"] for r in out if r.get(key) and f"{symbol}_night" in r]
            no = [r[f"{symbol}_night"] for r in out if r.get(key) is not None
                  and not r.get(key) and f"{symbol}_night" in r]  # fmt: skip
            if yes and no:
                log(f"{symbol} night volume: {key} days median {statistics.median(yes):.2f} "
                    f"({len(yes)}), the rest {statistics.median(no):.2f} ({len(no)})")  # fmt: skip
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for flag in ("fetch", "facts", "screen", "added", "check", "nights"):
        parser.add_argument(f"--{flag}", action="store_true")
    parser.add_argument("--data", default="data")
    args = parser.parse_args()
    data_dir = Path(args.data)
    if args.fetch:
        fetch(data_dir, RECORDED[1])
    if args.facts:
        build_facts(data_dir)
    if args.screen:
        screen(data_dir)
    if args.added:
        added(data_dir)
    if args.check:
        check(data_dir)
    if args.nights:
        nights(data_dir)


if __name__ == "__main__":
    main()
