"""Markets abroad and the days that pay (docs/FOREIGN-MARKETS.md, its plan written first;
2026-11-17, the owner: "let's look into foreign markets too and see if we can find something
that helps us spot big days as well").

By 9:45, does what markets abroad did tell which days SPY's same-day straddle will pay, beyond what
its options already priced? The targets are surprise_days.py's own at 9:45 (`pays`, `runs`); the
facts (family W, `facts_of`) are twelve US-listed country funds' moves since the close before
(Alpaca's minutes), Taiwan's index (the Taiwan Stock Exchange's own monthly files), VSTOXX (STOXX's
free file) and Cboe's gauges abroad (its free files), each used only from when it was known. It's
judged as surprise_days.py judges: one fact at a time walk-forward (`screen`), and together
(`models`), at the bar for every try so far; explored on 2020-2024, checked once (`check`) on 2025
to 2026-09-25. It only measures.

    uv run python -m spy0dte.foreign_markets --fetch      # the four sources
    uv run python -m spy0dte.foreign_markets --facts      # each day's facts
    uv run python -m spy0dte.foreign_markets --screen     # one fact at a time, 2020-2024
    uv run python -m spy0dte.foreign_markets --models     # together, 2020-2024
    uv run python -m spy0dte.foreign_markets --check      # once: 2025 to 2026-09-25
    uv run python -m spy0dte.foreign_markets --recorded   # the recorded days, described
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
import statistics
import time as clock
import urllib.parse
import urllib.request
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np

from spy0dte import surprise_days as sd
from spy0dte.models import ET

METHOD = 1
FOLDER = Path("research") / "foreign-markets"
FUNDS_DIR = FOLDER / "funds"  # each day's minutes, 4:00 to 9:45 AM
DAILY_FILE = FOLDER / "funds-daily.json"
TAIEX_FILE = FOLDER / "taiex.json"
VSTOXX_FILE = FOLDER / "vstoxx.txt"
CBOE_DIR = FOLDER / "cboe"
FACTS_FILE = FOLDER / "facts.json"
SCREEN_FILE = FOLDER / "screen.json"
MODELS_FILE = FOLDER / "models.json"
CHECK_FILE = FOLDER / "check.json"
RECORDED_FILE = FOLDER / "recorded.json"

ASIA = ("EWJ", "EWT", "EWY", "FXI", "EWH", "INDA", "EWA")
EUROPE = ("EWG", "EWU", "EZU")
BROAD = ("EEM", "EFA")
FUNDS = ASIA + EUROPE + BROAD
GAUGES = ("VXEEM", "VXEFA", "VXFXI", "VXEWZ")
FIRST_FETCH = date(2019, 10, 1)  # 20 sessions before the exploring years, and more
EXPLORE = (date(2020, 1, 2), date(2024, 12, 31))
CHECK = (
    date(2025, 1, 2),
    date(2026, 9, 25),
)  # the recorded days after it: their case files were read
RECORDED = (date(2026, 9, 28), date(2026, 11, 16))
TIME = "0945"
BY = time(9, 45)
USUAL = 20
TRIED_BEFORE = 1788  # surprise_days.py's tries (its screen and models)
TRIED_HERE = 98  # 47 facts x 2 targets, and 4 models
TRIED = TRIED_BEFORE + TRIED_HERE
GROUPS = ("W", "WE")
TWSE = "https://www.twse.com.tw/rwd/en/TAIEX/MI_5MINS_HIST?date={month}01&response=json"
VSTOXX_URL = "https://www.stoxx.com/document/Indices/Current/HistoricalData/h_v2tx.txt"
AGENT = {"User-Agent": "spy0dte research (a personal project)"}


# --- the data ---


def _get(url: str) -> str:
    request = urllib.request.Request(url, headers=AGENT)
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed URLs
        return response.read().decode("utf-8", "replace")


def fetch_taiex(data_dir: Path, get=_get, last: date | None = None, log=print) -> int:
    """TAIEX's open, high, low and close by the day, month by month from the exchange, into
    TAIEX_FILE (months already kept aren't asked again, but the latest is)."""
    path = data_dir / TAIEX_FILE
    kept = json.loads(path.read_text()) if path.exists() else {}
    last = last or date.today()
    month = FIRST_FETCH.replace(day=1)
    asked = 0
    while month <= last:
        key = f"{month:%Y-%m}"
        have = any(d.startswith(key) for d in kept)
        if not have or (month.year, month.month) >= (last.year, last.month - 1):
            data = json.loads(get(TWSE.format(month=f"{month:%Y%m}")))
            for row in data.get("data") or []:
                day = row[0].replace("/", "-")
                kept[day] = [float(v.replace(",", "")) for v in row[1:5]]
            asked += 1
            clock.sleep(3)  # the exchange asks for a few seconds between requests
        month = (month + timedelta(days=32)).replace(day=1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(sorted(kept.items()))))
    log(f"TAIEX: {len(kept)} sessions kept ({asked} months asked).")
    return len(kept)


def fetch_files(data_dir: Path, get=_get, log=print) -> None:
    """VSTOXX from STOXX and the four gauges from Cboe, whole each time."""
    text = get(VSTOXX_URL)
    if text.startswith("Date;") and len(text) > 10_000:
        (data_dir / VSTOXX_FILE).parent.mkdir(parents=True, exist_ok=True)
        (data_dir / VSTOXX_FILE).write_text(text)
        log(f"VSTOXX: {text.count(chr(10)) - 1} days.")
    from spy0dte.day_types import CBOE

    (data_dir / CBOE_DIR).mkdir(parents=True, exist_ok=True)
    for name in GAUGES:
        text = get(CBOE.format(name=name))
        if text.upper().startswith("DATE") and len(text) > 10_000:
            (data_dir / CBOE_DIR / f"{name}.csv").write_text(text)
            log(f"{name}: {text.count(chr(10)) - 1} days.")


def fetch_funds(data_dir: Path, last: date, keys=None, get=None, log=print) -> int:
    """The funds' and SPY's daily bars since FIRST_FETCH, and each trading day's minutes from
    4:00 to 9:45 AM (Alpaca, split-adjusted both, so a split doesn't look like a move)."""
    from spy0dte import day_types, history

    keys = keys or history.alpaca_keys()
    get = get or history._alpaca_get
    symbols = [*FUNDS, "SPY"]
    query = {"symbols": ",".join(symbols), "timeframe": "1Day",
             "start": day_types._stamp(FIRST_FETCH, time(0)),
             "end": day_types._stamp(last, time(20)),
             "limit": 10_000, "adjustment": "split", "feed": "sip"}  # fmt: skip
    daily: dict[str, list] = {}
    while True:
        data = day_types._ask(f"{history.ALPACA_URL}?{urllib.parse.urlencode(query)}", keys, get)
        for symbol, rows in (data.get("bars") or {}).items():
            daily.setdefault(symbol, []).extend(rows)
        if not data.get("next_page_token"):
            break
        query["page_token"] = data["next_page_token"]
    (data_dir / DAILY_FILE).parent.mkdir(parents=True, exist_ok=True)
    (data_dir / DAILY_FILE).write_text(json.dumps(daily))
    folder = data_dir / FUNDS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    kept = 0
    for day in day_types._days(EXPLORE[0], last):
        path = folder / f"{day}.json.gz"
        if path.exists():
            continue
        q = {"symbols": ",".join(symbols), "timeframe": "1Min",
             "start": day_types._stamp(day, time(4)), "end": day_types._stamp(day, BY),
             "limit": 10_000, "adjustment": "split", "feed": "sip"}  # fmt: skip
        found: dict[str, list] = {}
        while True:
            data = day_types._ask(f"{history.ALPACA_URL}?{urllib.parse.urlencode(q)}", keys, get)
            for symbol, rows in (data.get("bars") or {}).items():
                found.setdefault(symbol, []).extend(rows)
            if not data.get("next_page_token"):
                break
            q["page_token"] = data["next_page_token"]
        path.write_bytes(gzip.compress(json.dumps(found).encode()))
        kept += 1
        if kept % 200 == 0:
            log(f"  funds: {kept} days kept, to {day}")
    log(f"Funds: {kept} new days of minutes; daily bars of {len(daily)} symbols.")
    return kept


# --- the facts ---


def _et(bar: dict) -> datetime:
    return datetime.fromisoformat(bar["t"].replace("Z", "+00:00")).astimezone(ET)


def _closes(data_dir: Path) -> dict[str, dict[str, float]]:
    """Each fund's (and SPY's) regular close by New York date."""
    raw = json.loads((data_dir / DAILY_FILE).read_text())
    return {s: {str(_et(b).date()): b["c"] for b in bars} for s, bars in raw.items()}


def usual_size(closes: dict[str, float], day: str, n: int = USUAL) -> tuple[float, float] | None:
    """(The close before `day`, the mean size of the n close-to-close moves before it.)"""
    before = [c for d, c in sorted(closes.items()) if d < day][-(n + 1) :]
    if len(before) < n + 1:
        return None
    moves = [abs(b / a - 1) for a, b in zip(before, before[1:], strict=False)]
    return before[-1], statistics.fmean(moves)


def fund_facts(minutes: dict[str, list], closes: dict, day: str) -> dict[str, float]:
    """Each fund's move from the close before to its last trade before 9:45, and its size against
    its usual; the Asia, Europe and world sizes; abroad's size less SPY's; and how they lean."""
    moves, sizes = {}, {}
    for symbol in (*FUNDS, "SPY"):
        known = usual_size(closes.get(symbol, {}), day)
        bars = [b for b in minutes.get(symbol, []) if _et(b).time() < BY]
        if known is None or not bars or not known[1]:
            continue
        moves[symbol] = bars[-1]["c"] / known[0] - 1
        sizes[symbol] = abs(moves[symbol]) / known[1]
    out = {}
    for f in FUNDS:
        if f in moves:
            out[f"W_{f}_move"], out[f"W_{f}_size"] = moves[f], sizes[f]

    def mean(group: tuple[str, ...]) -> float | None:
        found = [sizes[f] for f in group if f in sizes]
        return statistics.fmean(found) if len(found) >= len(group) / 2 else None

    out["W_asia_size"], out["W_europe_size"], out["W_world_size"] = (
        mean(ASIA), mean(EUROPE), mean(FUNDS))  # fmt: skip
    abroad = [f for f in FUNDS if f in sizes]
    if len(abroad) >= len(FUNDS) / 2:
        out["W_world_max"] = max(sizes[f] for f in abroad)
        out["W_world_signed"] = statistics.fmean(
            moves[f] / (abs(moves[f]) / sizes[f]) if sizes[f] else 0.0 for f in abroad
        )  # each move over its usual size
        if "SPY" in sizes:
            out["W_world_over_spy"] = out["W_world_size"] - sizes["SPY"]
            way = math.copysign(1, moves["SPY"]) if moves["SPY"] else 0
            out["W_world_agree"] = statistics.fmean(
                1.0 if way and math.copysign(1, moves[f]) == way else 0.0 for f in abroad
            )
    return {k: v for k, v in out.items() if v is not None}


def taiex_facts(taiex: dict[str, list[float]], day: str) -> dict[str, float]:
    """Taiwan's session of the same date (over before New York opens): its change, and its
    change's size, range and opening gap each against the 20 sessions before."""
    days = sorted(d for d in taiex if d <= day)
    if not days or days[-1] != day or len(days) < USUAL + 2:
        return {}

    def reading(i: int) -> tuple[float, float, float]:
        o, h, lo, c = taiex[days[i]]
        prev = taiex[days[i - 1]][3]
        return c / prev - 1, (h - lo) / prev, abs(o / prev - 1)

    now = reading(len(days) - 1)
    past = [reading(i) for i in range(len(days) - 1 - USUAL, len(days) - 1)]
    usual = [statistics.fmean(abs(p[k]) for p in past) for k in range(3)]
    out = {"W_taiex_move": now[0]}
    for k, name in enumerate(("W_taiex_size", "W_taiex_range", "W_taiex_gap")):
        if usual[k]:
            out[name] = abs(now[k]) / usual[k]
    return out


def _levels(path: Path, sep: str, day_format: str, col: str) -> dict[str, float]:
    out = {}
    if not path.exists():
        return out
    with path.open() as f:
        for r in csv.DictReader(f, delimiter=sep):
            try:
                out[
                    str(datetime.strptime(r["Date" if "Date" in r else "DATE"], day_format).date())
                ] = float(r[col])
            except (KeyError, TypeError, ValueError):
                continue
    return dict(sorted(out.items()))


def gauge_facts(levels: dict[str, float], vix: dict[str, float], day: str, name: str,
                with_level: bool = False, with_week: bool = False) -> dict[str, float]:  # fmt: skip
    """A gauge's close before `day` against VIX's close that date, and its change over 1 (and
    5) closes."""
    before = [d for d in levels if d < day][-6:]
    if len(before) < 6:
        return {}
    last = levels[before[-1]]
    out = {f"W_{name}_chg1": math.log(last / levels[before[-2]])}
    if with_week:
        out[f"W_{name}_chg5"] = math.log(last / levels[before[0]])
    if with_level:
        out[f"W_{name}"] = last
    if vix.get(before[-1]):
        out[f"W_{name}_vix"] = last / vix[before[-1]]
    return out


def facts_of(data_dir: Path, day: str, closes: dict, taiex: dict, vstoxx: dict,
             gauges: dict, vix: dict) -> dict[str, float]:  # fmt: skip
    path = data_dir / FUNDS_DIR / f"{day}.json.gz"
    minutes = json.loads(gzip.decompress(path.read_bytes())) if path.exists() else {}
    out = fund_facts(minutes, closes, day) | taiex_facts(taiex, day)
    out |= gauge_facts(vstoxx, vix, day, "vstoxx", with_level=True, with_week=True)
    for name, levels in gauges.items():
        out |= gauge_facts(levels, vix, day, name.lower())
    return out


def build_facts(data_dir: Path, log=print) -> dict[str, dict]:
    """Every day from the exploring years to the last recorded one: its W facts."""
    from spy0dte import day_types

    closes = _closes(data_dir)
    taiex = json.loads((data_dir / TAIEX_FILE).read_text())
    vstoxx = _levels(data_dir / VSTOXX_FILE, ";", "%d.%m.%Y", "Indexvalue")
    gauges = {
        n: _levels(data_dir / CBOE_DIR / f"{n}.csv", ",", "%m/%d/%Y", "CLOSE") for n in GAUGES
    }
    vix = sd._vix_closes(data_dir)
    out = {str(d): facts_of(data_dir, str(d), closes, taiex, vstoxx, gauges, vix)
           for d in day_types._days(EXPLORE[0], RECORDED[1])}  # fmt: skip
    (data_dir / FACTS_FILE).write_text(json.dumps(out))
    names = {k for f in out.values() for k in f}
    log(f"{len(out)} days, {len(names)} facts.")
    return out


# --- judged as surprise_days.py judges ---


def _rows(data_dir: Path, stretch: tuple[date, date]) -> list[dict]:
    """surprise_days.py's rows in `stretch`, each with its W facts."""
    every = json.loads((data_dir / sd.DAYS_FILE).read_text())["rows"]
    facts = json.loads((data_dir / FACTS_FILE).read_text())
    return [r | facts.get(r["day"], {}) for r in every if sd._in(r, stretch)]


def fact_list(rows: list[dict]) -> list[str]:
    return sorted({k for r in rows for k in r if k.startswith("W_")})


def _column(rows: list[dict], f: str) -> np.ndarray:
    return np.array([np.nan if r.get(f) is None else float(r[f]) for r in rows])


def _finalist(entry: dict) -> bool:
    return any(
        entry[t]["auc"] is not None and entry[t]["low"] > 0.5 and min(entry[t]["halves"]) > 0.5
        and (entry[f"{t}_vix"]["auc"] or 0) > 0.5
        for t in sd.TARGETS)  # fmt: skip


def screen(data_dir: Path, log=print) -> dict:
    """Each W fact against pays and runs on the exploring days, walk-forward, at the bar for
    TRIED; with the VIX-priced targets beside them."""
    rows = _rows(data_dir, EXPLORE)
    calibration = sd.calibrate(rows)
    targets = sd.targets_of(rows, calibration)[TIME]
    found = []
    for f in fact_list(rows):
        x = _column(rows, f)
        entry = {"fact": f}
        for target in (*sd.TARGETS, "pays_vix", "runs_vix"):
            entry[target] = sd.auc_judged(
                sd.walk_scores(x, targets[target]), targets[target], TRIED
            )
        entry["finalist"] = _finalist(entry)
        found.append(entry)
    found.sort(key=lambda e: -max(e[t]["auc"] or 0 for t in sd.TARGETS))
    out = {"method": METHOD, "tried": TRIED, "facts": found,
           "finalists": [e["fact"] for e in found if e["finalist"]]}  # fmt: skip
    (data_dir / SCREEN_FILE).write_text(json.dumps(out, indent=1))
    for e in found[:12]:
        log(e["fact"], {t: (e[t]["auc"], e[t]["low"], e[t]["halves"]) for t in sd.TARGETS})
    log(f"{len(found)} facts screened; finalists: {out['finalists']}")
    return out


def _names(rows: list[dict], group: str) -> list[str]:
    names = fact_list(rows)
    if group == "WE":
        names += sorted({k for r in rows for k in r if k.startswith("E_")})
    return names


def models(data_dir: Path, log=print) -> dict:
    """W alone and with the volatility regime (E), linear and boosted, for `pays`, walk-forward
    on the exploring days."""
    rows = _rows(data_dir, EXPLORE)
    targets = sd.targets_of(rows, sd.calibrate(rows))
    found = []
    for group in GROUPS:
        names = _names(rows, group)
        x = np.array([[np.nan if r.get(f) is None else float(r[f]) for f in names] for r in rows])
        for kind in sd.KINDS:
            chances = sd.model_walk(x, targets[TIME]["pays"], kind)
            judged = sd.judge_forecast(rows, TIME, chances, targets, TRIED)
            entry = {"group": group, "kind": kind, "facts": len(names)} | judged
            entry["finalist"] = sd._is_finalist(judged)
            found.append(entry)
            log(group, kind, judged["pays"].get("auc"), judged["pays"].get("low"),
                judged["pays"].get("halves"), "straddle", judged["straddle"])  # fmt: skip
    out = {"method": METHOD, "tried": TRIED, "models": found,
           "finalists": [(e["group"], e["kind"]) for e in found if e["finalist"]]}  # fmt: skip
    (data_dir / MODELS_FILE).write_text(json.dumps(out, indent=1))
    log(f"finalists: {out['finalists']}")
    return out


def check(data_dir: Path, log=print) -> dict:
    """Once: the finalists on CHECK's days by the plan's rule; and, apart, every fact described
    there (the walk run on through them, judged only on them)."""
    from spy0dte.big_days import flags

    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run: {path}")
    finalists = json.loads((data_dir / SCREEN_FILE).read_text())["finalists"]
    model_finalists = json.loads((data_dir / MODELS_FILE).read_text())["finalists"]
    explore = _rows(data_dir, EXPLORE)
    calibration = sd.calibrate(explore)
    both = _rows(data_dir, (EXPLORE[0], CHECK[1]))
    targets = sd.targets_of(both, calibration)[TIME]
    in_check = np.array([sd._in(r, CHECK) for r in both])
    count = max(1, len(finalists) + len(model_finalists))
    pnl = sd.straddle_pnl(both, TIME)
    judged, described = {}, []
    for f in fact_list(both):
        score = sd.walk_scores(_column(both, f), targets["pays"])
        score[~in_check] = np.nan
        entry = {"fact": f} | {t: sd.auc_judged(score, targets[t], 1) for t in sd.TARGETS}
        if f in finalists:
            a = sd.auc_judged(score, targets["pays"], count)  # one-sided 5% over the finalists
            flagged = flags(score, sd.SHARE)
            straddle = sd._random_edge(
                pnl, flagged & in_check, np.isfinite(score) & np.isfinite(pnl)
            )
            passed = bool(a["auc"] and a["low"] > 0.5 and min(a["halves"]) > 0.5
                          and straddle.get("p", 1) < 0.05 / count)  # fmt: skip
            judged[f] = {"pays": a, "straddle": straddle, "passed": passed}
        described.append(entry)
    for group, kind in model_finalists:  # fitted once on the exploring years
        from spy0dte import day_types

        names = _names(explore, group)
        xe = np.array(
            [[np.nan if r.get(f) is None else float(r[f]) for f in names] for r in explore]
        )
        ye = sd.targets_of(explore, calibration)[TIME]["pays"]
        ok = np.isfinite(ye)
        cols = day_types._strongest(xe[ok], ye[ok], np.arange(len(names)), sd.KEEP_FACTS)
        model = day_types._model(kind, "trend").fit(xe[ok][:, cols], ye[ok])
        rows = [r for r in both if sd._in(r, CHECK)]
        xc = np.array([[np.nan if r.get(f) is None else float(r[f]) for f in names] for r in rows])
        chances = model.predict_proba(xc[:, cols])[:, 1]
        y = sd.targets_of(rows, calibration)[TIME]["pays"]
        a = sd.auc_judged(chances, y, count)
        p = sd.straddle_pnl(rows, TIME)
        straddle = sd._random_edge(p, flags(chances, sd.SHARE), np.isfinite(p))
        passed = bool(a["low"] > 0.5 and min(a["halves"]) > 0.5
                      and straddle.get("p", 1) < 0.05 / count)  # fmt: skip
        judged[f"{group}-{kind}"] = {"pays": a, "straddle": straddle, "passed": passed}
    described.sort(key=lambda e: -(e["pays"]["auc"] or 0))
    out = {"method": METHOD, "rule": "docs/FOREIGN-MARKETS.md, The days",
           "days": int(in_check.sum()),
           "finalists": finalists + [f"{g}-{k}" for g, k in model_finalists], "judged": judged,
           "described": described}  # fmt: skip
    path.write_text(json.dumps(out, indent=1))
    log(f"{out['days']} check days; finalists {out['finalists']}; judged {judged}")
    for e in described[:10]:
        log("described", e["fact"], e["pays"]["auc"], e["pays"]["halves"], e["runs"]["auc"])
    return out


def recorded(data_dir: Path, log=print) -> list[dict]:
    """The recorded days' readings from abroad beside whether the straddle paid (hindsight)."""
    from spy0dte import big_move_days as bm

    cases = json.loads((data_dir / bm.CASES_FILE).read_text())
    facts = json.loads((data_dir / FACTS_FILE).read_text())
    keep = ("W_world_size", "W_asia_size", "W_europe_size", "W_world_over_spy",
            "W_EWT_move", "W_EWY_move", "W_taiex_move", "W_taiex_size", "W_vstoxx_vix",
            "W_vxeem_vix")  # fmt: skip
    out = []
    for c in cases:
        f = facts.get(c["day"], {})
        out.append({"day": c["day"], "paid": c["paid"], "change": c["change"]}
                   | {k: round(f[k], 4) for k in keep if k in f})  # fmt: skip
    (data_dir / RECORDED_FILE).write_text(json.dumps(out, indent=1))
    for k in keep:
        big = [o[k] for o in out if o["paid"] and k in o]
        rest = [o[k] for o in out if not o["paid"] and k in o]
        if big and rest:
            log(
                f"{k:20} paid median {statistics.median(big):8.4f}  "
                f"ordinary {statistics.median(rest):8.4f}"
            )
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for flag in ("fetch", "facts", "screen", "models", "check", "recorded"):
        parser.add_argument(f"--{flag}", action="store_true")
    parser.add_argument("--data", default="data")
    args = parser.parse_args()
    data_dir = Path(args.data)
    if args.fetch:
        fetch_files(data_dir)
        fetch_taiex(data_dir)
        fetch_funds(data_dir, RECORDED[1])
    if args.facts:
        build_facts(data_dir)
    if args.screen:
        screen(data_dir)
    if args.models:
        models(data_dir)
    if args.check:
        check(data_dir)
    if args.recorded:
        recorded(data_dir)


if __name__ == "__main__":
    main()
