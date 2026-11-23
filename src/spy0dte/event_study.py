"""What scheduled events do to SPY (docs/EVENTS.md, its plan written first, 2026-11-08: the
owner's "research on the events that move markets ... as well as economic data and that economic
data's numbers"). Every economic release in the headlines, at its minute, with its number against
the estimate; the Fed's decisions, press conferences and minutes; each set against the same
minute on days without one. It explores on 2023-2024 and checks its rules once on 2025 to
2026-11-04 at a raised bar. It only measures."""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import numpy as np

from spy0dte import day_types as dt
from spy0dte import history, holidays
from spy0dte.models import ET

EXPLORE = (date(2023, 1, 1), date(2024, 12, 31))
CHECK = (date(2025, 1, 1), date(2026, 11, 4))
EXPLORE_FILE = Path("research") / "events-explore.json"
CHECK_FILE = Path("research") / "events-check.json"
AVERAGE_OF = 14  # days behind the usual range, as in day_types
EXIT = time(15, 55)  # a rule's options are sold at this minute's bid
NOISE = re.compile(r"natural gas|crude|oil|gasoline|distillate|cushing|rig count", re.I)

# A moment's family: its most important release's, in docs/EVENTS.md's order. Each family's
# series in the order its surprise is taken from, with the sign that makes plus hotter
# inflation or a stronger economy.
FAMILIES: tuple[tuple[str, tuple[tuple[str, int], ...]], ...] = (
    ("payrolls", ((r"^nonfarm payrolls$", 1), (r"^unemployment rate$", -1),
                  (r"^private nonfarm payrolls$", 1))),
    ("cpi", ((r"^core cpi mom$", 1), (r"^cpi mom$", 1), (r"^core cpi yoy$", 1),
             (r"^cpi yoy$", 1))),
    ("pce", ((r"^core pce price index mom$", 1), (r"^pce price index mom$", 1),
             (r"^core pce price index yoy$", 1), (r"^pce price index yoy$", 1))),
    ("ppi", ((r"^core ppi mom$", 1), (r"^ppi mom$", 1), (r"^core ppi yoy$", 1),
             (r"^ppi yoy$", 1))),
    ("retail sales", ((r"^retail sales mom$", 1), (r"^core retail sales mom$", 1))),
    ("gdp", ((r"^gdp qoq", 1), (r"^gdp\b", 1))),
    ("ism manufacturing", ((r"^ism manufacturing pmi$", 1),)),
    ("ism services", ((r"^ism non-manufacturing pmi$", 1), (r"^ism services pmi$", 1))),
    ("jolts", ((r"^jolts job openings$", 1),)),
    ("jobless claims", ((r"^initial jobless claims$", -1), (r"^continuing jobless claims$", -1))),
    ("adp", ((r"^adp nonfarm employment change$", 1),)),
    ("consumer confidence", ((r"^cb consumer confidence$", 1),)),
    ("michigan", ((r"^michigan consumer sentiment$", 1), (r"^michigan consumer expectations$", 1))),
    ("s&p pmi", ((r"^s&p global .*pmi$", 1), (r"^(manufacturing|services|composite) pmi$", 1))),
    ("regional fed", ((r"philadelphia fed|empire state|richmond|chicago pmi|kansas|dallas fed",
                       1),)),
    ("durable goods", ((r"^core durable goods orders mom$", 1),
                       (r"^durable goods orders mom$", 1))),
    ("housing", ((r"new home sales|existing home sales|housing starts|building permits|"
                  r"pending home sales|nahb|hpi|house price", 1),)),
)  # fmt: skip
FED = ("fomc", "fomc presser", "fomc minutes")
MINUTES_AFTER = 21  # days: the Fed's minutes come out three weeks after each meeting, at 2:00


def _minute(published: datetime) -> time:
    """A release's minute: the headline's, moved back to the quarter hour when it came up to 3
    minutes after one."""
    local = published.astimezone(ET)
    m = local.hour * 60 + local.minute
    if m % 15 <= 3:
        m -= m % 15
    return time(m // 60, m % 60)


def family_of(series: list[str]) -> tuple[str, int, str | None]:
    """The family of releases out together, the sign of its lead series and that series."""
    for name, members in FAMILIES:
        for pattern, sign in members:
            for s in series:
                if re.search(pattern, s):
                    return name, sign, s
    return "other", 1, None


def moments(data_dir: Path, first: date, last: date, extra: list[dict] | None = None) -> list[dict]:
    """Every event from `first` to `last`: the releases out at each minute as one moment, its
    family and signed surprise (its lead series' first known z), and the Fed's. `extra`: the
    stories of `last` itself, fetched live and not kept yet (event_odds' live cards)."""
    from spy0dte.trend_why import EVENTS

    if extra is None:
        found = dt.releases(data_dir, dt.RELEASES_FROM, last)
    else:
        found = dt.releases(data_dir, dt.RELEASES_FROM, last - timedelta(days=1), extra=extra)
    grouped: dict[tuple[date, time], list[dict]] = defaultdict(list)
    for r in found:
        published = datetime.fromtimestamp(r["at"], UTC) - timedelta(minutes=5)
        local = published.astimezone(ET)
        if not first <= local.date() <= last or NOISE.search(r["series"]):
            continue
        grouped[(local.date(), _minute(published))].append(r)
    out = []
    for (day, at), rs in grouped.items():
        if not holidays.is_trading_day(day):
            continue
        series = [r["series"] for r in rs]
        fam, _, _ = family_of(series)
        z, signs = None, []
        for name, members in FAMILIES:
            if name != fam:
                continue
            for pattern, sign in members:
                for r in rs:
                    if re.search(pattern, r["series"]) and r["z"] is not None:
                        signs.append(sign * r["z"])
                        z = sign * r["z"] if z is None else z
        known = [s for s in signs if s != 0]
        agree = None if len(known) < 2 else int(len({np.sign(s) for s in known}) == 1)
        out.append({"day": day.isoformat(), "at": at.strftime("%H:%M"), "family": fam, "z": z,
                    "agree": agree, "n": len(rs), "high": any(r["high"] for r in rs),
                    "series": sorted(series)})  # fmt: skip
    for meeting in sorted(EVENTS["fed"]):
        if first <= meeting <= last:
            out.append(_fed(meeting, "14:00", "fomc"))
            out.append(_fed(meeting, "14:30", "fomc presser"))
        minutes = meeting + timedelta(days=MINUTES_AFTER)
        if first <= minutes <= last and holidays.is_trading_day(minutes):
            out.append(_fed(minutes, "14:00", "fomc minutes"))
    out.sort(key=lambda m: (m["day"], m["at"]))
    return out


def _fed(day: date, at: str, family: str) -> dict:
    return {"day": day.isoformat(), "at": at, "family": family, "z": None, "agree": None,
            "n": 1, "high": True, "series": [family]}  # fmt: skip


# --- each day's prices, by the minute from 4:00 AM: the price known at each minute ---

START = time(4, 0)
LENGTH = 12 * 60 + 1  # 4:00 AM to 4:00 PM, both ends


def index_of(t: time) -> int:
    return (t.hour - START.hour) * 60 + t.minute - START.minute


def _clock(i: int) -> time:
    m = START.hour * 60 + START.minute + i
    return time(m // 60, m % 60)


def _csv_bars(path: Path) -> list[tuple[datetime, float, float, float, float]]:
    if not path.exists():
        return []
    with path.open() as f:
        return [(datetime.fromisoformat(r["start"]).astimezone(ET), float(r["open"]),
                 float(r["high"]), float(r["low"]), float(r["close"]))
                for r in csv.DictReader(f)]  # fmt: skip


def _json_bars(
    path: Path, symbol: str, day: date
) -> list[tuple[datetime, float, float, float, float]]:
    if not path.exists():
        return []
    raw = json.loads(gzip.decompress(path.read_bytes())).get(symbol, [])
    out = []
    for b in raw:
        at = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET)
        if at.date() == day:
            out.append((at, b["o"], b["h"], b["l"], b["c"]))
    return out


def _known(bars: list[tuple], day: date) -> np.ndarray:
    """The last close known at each minute from 4:00 AM (a bar's close from its end on)."""
    price = np.full(LENGTH, np.nan)
    for start, *_, close in sorted(bars, key=lambda b: b[0]):
        if start.date() != day:
            continue
        i = index_of(start.time()) + 1
        if 0 < i < LENGTH:
            price[i] = close
    for i in range(1, LENGTH):
        if np.isnan(price[i]):
            price[i] = price[i - 1]
    return price


def day_of(data_dir: Path, day: date) -> dict | None:
    """A day's SPY and TLT by the minute (pre-market included), its session's open, high, low
    and close, or None without SPY's session."""
    alpaca = data_dir / history.HISTORY_DIR / history.ALPACA
    spy = _csv_bars(alpaca / "SPY" / f"{day}.csv")
    session = [b for b in spy if time(9, 30) <= b[0].time() < time(16)]
    if len(session) < 300:
        return None
    early = [b for b in _json_bars(data_dir / dt.EARLY / f"{day}.json.gz", "SPY", day)
             if b[0].time() < time(9, 30)]  # fmt: skip
    regular = {b[0] for b in spy}
    spy_path = _known([b for b in early if b[0] not in regular] + spy, day)
    tlt = _csv_bars(alpaca / "TLT" / f"{day}.csv")
    world = [b for b in _json_bars(data_dir / dt.WORLD / f"{day}.json.gz", "TLT", day)
             if b[0].time() < time(9, 30)]  # fmt: skip
    return {"day": day.isoformat(), "spy": spy_path, "tlt": _known(world + tlt, day),
            "open": session[0][1], "high": max(b[2] for b in session),
            "low": min(b[3] for b in session), "close": session[-1][4]}  # fmt: skip


def _trend(o, hi, lo, c, wide) -> int:
    from spy0dte.trend_why import _trend

    return _trend(o, hi, lo, c, wide)


def days(data_dir: Path, first: date, last: date, log=print) -> list[dict]:
    """Each trading day from `first` to `last` with SPY's session: its minutes, size (range
    against the 14 days before), shape and type, and what the calendar says of it. Days without
    14 earlier ones in the data have no size and are left out."""
    out, ranges = [], []
    day = first - timedelta(days=40)
    while day <= last:
        if holidays.is_trading_day(day) and not history.early_close(day):
            d = day_of(data_dir, day)
            if d is not None:
                rng = (d["high"] - d["low"]) / d["open"]
                if day >= first and len(ranges) >= AVERAGE_OF:
                    usual = float(np.mean(ranges[-AVERAGE_OF:]))
                    size = rng / usual
                    shape = abs(d["close"] - d["open"]) / (d["high"] - d["low"])
                    trend = _trend(d["open"], d["high"], d["low"], d["close"], size >= 1)
                    d |= {
                        "usual": usual,
                        "size": size,
                        "shape": shape,
                        "trend": trend,
                        "type": "trend" if trend else "choppy" if size >= 1 else "quiet",
                    }
                    d |= dt.calendar_of(day)
                    out.append(d)
                ranges.append(rng)
        day += timedelta(days=1)
    log(f"  {len(out)} days, {first} to {last}")
    return out


# --- what SPY, bonds and options did from an event's minute ---


def _fees() -> float:
    from spy0dte.the_one import fee

    return fee(opening=True, sold=False) + fee(opening=False, sold=True)


def _options(data_dir: Path, day: date):
    from spy0dte import thetadata

    kept = thetadata.load_minutes(data_dir, day)
    if kept is None:
        return None
    symbols, minutes, quotes = kept
    _, calls, strikes = dt._parts(np.array(symbols))
    return {"calls": calls, "strikes": strikes, "minutes": {int(m): i for i, m in
            enumerate(minutes.tolist())}, "quotes": quotes}  # fmt: skip


def _quote(opts, day: date, at: time, strike: float, call: bool) -> tuple[float, float] | None:
    """The bid and ask in dollars of the same-day option at `at`, or None if it wasn't quoted."""
    j = opts["minutes"].get(int(datetime.combine(day, at, ET).timestamp()))
    if j is None:
        return None
    rows = np.nonzero((opts["strikes"] == strike) & (opts["calls"] == call))[0]
    if not len(rows):
        return None
    bid, ask = opts["quotes"][rows[0], j, :2]
    return (max(bid, 0) / 100, ask / 100) if ask > 0 else None


def _trades(opts, day: date, at: time, spot: float, close: float, side: int) -> dict:
    """At `at`: the at-the-money straddle's prices against what it was worth at 4:00, and the
    option bought the way `side` says (and the other way) at the ask, sold at 3:55's bid."""
    if opts is None or not side:
        return {}
    strikes = np.unique(opts["strikes"])
    for k in strikes[np.argsort(np.abs(strikes - spot))][:3]:
        call, put = _quote(opts, day, at, k, True), _quote(opts, day, at, k, False)
        if call and put:
            break
    else:
        return {}
    k = float(k)
    worth = abs(close - k)
    out_call, out_put = _quote(opts, day, EXIT, k, True), _quote(opts, day, EXIT, k, False)
    sold_call = out_call[0] if out_call else max(close - k, 0.0)  # unquoted: what it's worth
    sold_put = out_put[0] if out_put else max(k - close, 0.0)
    mid = (sum(call) + sum(put)) / 2
    cost = _fees()
    up = (sold_call - call[1]) * 100 - cost
    down = (sold_put - put[1]) * 100 - cost
    return {"strike": k, "straddle_mid": mid, "straddle_worth": worth,
            "straddle_ratio": worth / mid if mid > 0 else None,
            "follow": up if side > 0 else down, "fade": down if side > 0 else up,
            "follow_cost": (call[1] if side > 0 else put[1]) * 100}  # fmt: skip


def measure(d: dict, at: time, opts=None) -> dict | None:
    """SPY from an event's minute, in the day's usual range: the first 5 minutes (`react`); its
    size over 5, 30 and 60 minutes; `lead`, the move a rule acts on (the first 5 minutes, or for
    one before the open, from it to 9:30); and from a minute after that to 3:55 (`rest`) and for
    an hour (`hour`). TLT's first 5 minutes in percent, and the options a rule would trade."""
    p, u = d["spy"], d["usual"]
    i = index_of(at)
    if i < 0 or i + 5 >= LENGTH or not np.isfinite(p[i]) or not np.isfinite(p[i + 5]):
        return None
    base = p[i]
    out = {"react": (p[i + 5] - base) / base / u}
    for k in (5, 30, 60):
        j = min(i + k, index_of(time(16)))
        out[f"abs{k}"] = abs(p[j] - base) / base / u
    if at < time(9, 30):
        entry = index_of(time(9, 31))
        out["lead"] = (p[index_of(time(9, 30))] - base) / base / u
    else:
        entry = i + 6
        out["lead"] = out["react"]
    x = index_of(EXIT)
    if entry >= x:
        return None
    e = p[entry]
    out["rest"] = (p[x] - e) / e / u
    out["hour"] = (p[min(entry + 60, x)] - e) / e / u
    t = d["tlt"]
    ok = np.isfinite(t[i]) and np.isfinite(t[i + 5]) and t[i] > 0
    out["tlt"] = (t[i + 5] - t[i]) / t[i] * 100 if ok else None
    side = int(np.sign(out["lead"]))
    out |= _trades(opts, date.fromisoformat(d["day"]), _clock(entry), e, d["close"], side)
    return out


def _quiet_at(day_moments: list[dict], at: time) -> bool:
    """Whether a day had no event near `at`: none within 15 minutes, none at all before the open
    for a minute before it, and no Fed event in the afternoon."""
    m = at.hour * 60 + at.minute
    for e in day_moments:
        h, mm = map(int, e["at"].split(":"))
        em = h * 60 + mm
        if abs(em - m) <= 15 or (m < 570 and em < 570) or (e["family"] in FED and m >= 780):
            return False
    return True


def table(data_dir: Path, first: date, last: date, log=print) -> tuple[list, dict, list]:
    """The span's events, each with its day and what followed it; for each event's minute the
    same measures on every day without an event near it; and each day's size, type and
    calendar."""
    found = moments(data_dir, first, last)
    by_day: dict[str, list[dict]] = defaultdict(list)
    for m in found:
        by_day[m["day"]].append(m)
    clocks = sorted({m["at"] for m in found})
    rows, base, summaries = [], {c: [] for c in clocks}, []
    for d in days(data_dir, first, last, log):
        summaries.append({k: v for k, v in d.items() if k not in ("spy", "tlt")})
        day = date.fromisoformat(d["day"])
        opts = _options(data_dir, day)
        facts = {k: d[k] for k in ("day", "usual", "size", "shape", "type", "trend")}
        for m in by_day.get(d["day"], []):
            got = measure(d, time.fromisoformat(m["at"]), opts)
            if got is not None:
                rows.append(m | facts | got)
        for c in clocks:
            at = time.fromisoformat(c)
            if _quiet_at(by_day.get(d["day"], []), at):
                got = measure(d, at, opts)
                if got is not None:
                    base[c].append(facts | got)
    log(f"  {len(rows)} events measured, {len(clocks)} minutes")
    return rows, base, summaries


# --- the rules, fixed on the exploring years before the check (docs/EVENTS.md) ---

QUARTERS = ("09:45", "10:00", "10:15", "10:30")
SHARES_WORTH = 10_000.0  # dollars of SPY a share trade buys or sells short
SLIP = 0.01  # a share trade fills at the next minute's first trade, a cent worse
IN_THE_MONEY = 2.0  # dollars: the option rule's strike from the one nearest SPY
Z_CHECK = 2.576  # two rules on days spent twice before: 1 in 100 divided by two, one-sided


def signal(day_moments: list[dict]) -> dict | None:
    """The day's first release on the quarter hour from 9:45 to 10:30 with none of the important
    ones in it (day_types.HIGH_IMPACT), or None."""
    for m in day_moments:
        if m["at"] in QUARTERS and not m["high"] and m["family"] not in FED:
            return m
    return None


def rule_trades(data_dir: Path, first: date, last: date, log=print) -> list[dict]:
    """Each day's trade of both rules: SPY's move in the signal's first 5 minutes, then SPY
    bought (or sold short) that way a minute later and the same-day option $2 in the money
    bought that way at its ask, both out at 3:55 PM (shares a cent worse at the next minute's
    first trade, with the fees on every sale; the option at its bid, with tastytrade's fees)."""
    from spy0dte.the_one import share_fee

    by_day: dict[str, list[dict]] = defaultdict(list)
    for m in moments(data_dir, first, last):
        by_day[m["day"]].append(m)
    out = []
    for key in sorted(by_day):
        m = signal(by_day[key])
        day = date.fromisoformat(key)
        if m is None or history.early_close(day):
            continue
        bars = _csv_bars(data_dir / history.HISTORY_DIR / history.ALPACA / "SPY" / f"{day}.csv")
        known = _known(bars, day)
        opens = {b[0].time(): b[1] for b in bars}
        i = index_of(time.fromisoformat(m["at"]))
        side = int(np.sign(known[i + 5] - known[i])) if np.isfinite(known[i + 5]) else 0
        entry, out_at = _clock(i + 6), EXIT
        if not side or entry not in opens or out_at not in opens:
            continue
        bought = opens[entry] + side * SLIP
        sold = opens[out_at] - side * SLIP
        shares = int(SHARES_WORTH // bought)
        sale = sold if side > 0 else bought  # a short is sold first
        pnl = side * (sold - bought) * shares - share_fee(sale * shares, shares)
        trade = {"day": key, "at": m["at"], "family": m["family"], "side": side,
                 "shares_pct": pnl / (bought * shares) * 100}  # fmt: skip
        opts = _options(data_dir, day)
        if opts is not None:
            spot = known[i + 6]
            strikes = np.unique(opts["strikes"])
            k = float(strikes[np.argmin(np.abs(strikes - spot))]) - side * IN_THE_MONEY
            q = _quote(opts, day, entry, k, side > 0)
            x = _quote(opts, day, out_at, k, side > 0)
            close = next((b[4] for b in reversed(bars) if b[0].time() < time(16)), None)
            if q is not None and close is not None:
                worth = x[0] if x else max(side * (close - k), 0.0)
                trade |= {"strike": k, "option": (worth - q[1]) * 100 - _fees(),
                          "option_cost": q[1] * 100}  # fmt: skip
        out.append(trade)
    log(f"  {len(out)} trades, {first} to {last}")
    return out


def _cautious(values: list[float], z: float) -> dict:
    v = np.array(values, float)
    if len(v) < 3:
        return {"n": len(v)}
    se = float(v.std(ddof=1) / np.sqrt(len(v)))
    return {"n": len(v), "mean": float(v.mean()), "se": se, "cautious": float(v.mean() - z * se),
            "won": float(np.mean(v > 0))}  # fmt: skip


def judge_rules(trades: list[dict], z: float = Z_CHECK) -> dict:
    """Each rule: its mean trade after costs, the cautious end of it, and each half of the days
    (by date); it passes only if the cautious end and both halves are above nothing."""
    out = {}
    for rule, key in (("shares", "shares_pct"), ("option", "option")):
        values = [t[key] for t in trades if key in t]
        half = len(values) // 2
        found = _cautious(values, z)
        found["halves"] = [float(np.mean(values[:half])), float(np.mean(values[half:]))] if (
            half) else [0.0, 0.0]  # fmt: skip
        found["passed"] = bool(found.get("cautious", -1) > 0 and min(found["halves"]) > 0)
        out[rule] = found
    return out


# --- the exploring years' description ---

BIG_BEFORE_OPEN = ("payrolls", "cpi", "pce", "ppi", "retail sales", "gdp", "jobless claims",
                   "durable goods")  # fmt: skip


def _by_day(rows: list[dict], value) -> dict:
    """A mean over events, each day's events averaged first (a day's events overlap)."""
    per: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        v = value(r)
        if v is not None and np.isfinite(v):
            per[r["day"]].append(float(v))
    v = np.array([np.mean(x) for x in per.values()])
    if len(v) < 3:
        return {"days": len(v)}
    return {"days": len(v), "mean": round(float(v.mean()), 4),
            "t": round(float(v.mean() / (v.std(ddof=1) / np.sqrt(len(v)))), 2),
            "above": round(float(np.mean(v > 0)), 3)}  # fmt: skip


def _rho(x: list, y: list) -> dict:
    from scipy.stats import spearmanr

    ok = [(a, b) for a, b in zip(x, y, strict=True) if a is not None and b is not None]
    if len(ok) < 8:
        return {"n": len(ok)}
    r = spearmanr([a for a, _ in ok], [b for _, b in ok])
    return {"n": len(ok), "rho": round(float(r.statistic), 3), "p": round(float(r.pvalue), 4)}


def describe(rows: list[dict], base: dict, days_: list[dict]) -> dict:
    """Each family's events against the same minutes on days without one: how much SPY moved
    (5, 30, 60 minutes, the day), which way the surprise sent it and bonds, what came after the
    first 5 minutes, and what the at-the-money straddle charged against what it was worth."""
    med = {k: {c: float(np.median([abs(b["react"]) if k == "abs5" else b[k] for b in v]))
               for c, v in base.items() if v} for k in ("abs5", "abs30", "abs60")}  # fmt: skip
    cont = {c: float(np.mean([np.sign(b["lead"]) * b["rest"] for b in v])) for c, v in base.items()
            if v}  # fmt: skip
    ratio = {c: float(np.mean([b["straddle_ratio"] for b in v if b.get("straddle_ratio")]))
             for c, v in base.items() if any(b.get("straddle_ratio") for b in v)}  # fmt: skip
    every = {"days": len(days_), "size": round(float(np.mean([d["size"] for d in days_])), 3)}
    every |= {k: round(float(np.mean([d["type"] == k for d in days_])), 3)
              for k in ("trend", "choppy", "quiet")}  # fmt: skip
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r["family"]].append(r)
    quarter = [r for r in rows if r["at"] in QUARTERS and r["family"] not in FED]
    groups["big releases before the open"] = [r for r in rows if r["at"] < "09:30"
                                              and r["family"] in BIG_BEFORE_OPEN]  # fmt: skip
    groups["minor releases 9:45 to 10:30"] = [r for r in quarter if not r["high"]]
    groups["important releases 9:45 to 10:30"] = [r for r in quarter if r["high"]]
    out = {}
    for name, rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):

        def size(k, r):
            m = med[k].get(r["at"])
            return (abs(r["react"]) if k == "abs5" else r[k]) / m if m else None

        found = {"events": len(rs), "minute": max({r["at"] for r in rs},
                 key=[r["at"] for r in rs].count)}  # fmt: skip
        for k in ("abs5", "abs30", "abs60"):
            v = [size(k, r) for r in rs if size(k, r) is not None]
            found[f"moved_{k[3:]}"] = round(float(np.median(v)), 2) if v else None
        found["day_size"] = round(float(np.mean([r["size"] for r in rs])), 3)
        found |= {k: round(float(np.mean([r["type"] == k for r in rs])), 3)
                  for k in ("trend", "choppy", "quiet")}  # fmt: skip
        z = [r["z"] for r in rs]
        found["surprise_first_5"] = _rho(z, [r["react"] for r in rs])
        found["surprise_rest"] = _rho(z, [r["rest"] for r in rs])
        found["surprise_bonds"] = _rho(z, [r["tlt"] for r in rs])
        found["kept_going"] = _by_day(rs, lambda r: np.sign(r["lead"]) * r["rest"])
        found["kept_going_beyond_usual"] = _by_day(
            rs, lambda r: np.sign(r["lead"]) * r["rest"] - cont.get(r["at"], np.nan)
        )
        found["follow_dollars"] = _by_day(rs, lambda r: r.get("follow"))
        found["fade_dollars"] = _by_day(rs, lambda r: r.get("fade"))
        sr = [r["straddle_ratio"] for r in rs if r.get("straddle_ratio")]
        found["straddle_worth"] = round(float(np.mean(sr)), 3) if sr else None
        bs = [ratio[r["at"]] for r in rs if r.get("straddle_ratio") and r["at"] in ratio]
        found["straddle_worth_other_days"] = round(float(np.mean(bs)), 3) if bs else None
        out[name] = found
    return {"every_day": every, "groups": out}


def explore(data_dir: Path, log=print) -> dict:
    rows, base, days_ = table(data_dir, *EXPLORE, log=log)
    found = describe(rows, base, days_)
    found["rules"] = judge_rules(rule_trades(data_dir, *EXPLORE, log=log))
    found["span"] = [d.isoformat() for d in EXPLORE]
    path = data_dir / EXPLORE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1))
    return found


def check(data_dir: Path, log=print) -> dict:
    """The rules on 2025 to 2026-11-04, once (docs/EVENTS.md): refused if it has run."""
    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run ({path}): it's never run again.")
    trades = rule_trades(data_dir, *CHECK, log=log)
    found = {"span": [d.isoformat() for d in CHECK], "z": Z_CHECK,
             "rules": judge_rules(trades), "trades": trades,
             "ran_at": datetime.now(UTC).isoformat()}  # fmt: skip
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1))
    return found


# --- what options charge overnight for a release, and whether a surprise can be told ---

MORE_FILE = Path("research") / "events-more.json"
WINGS = (None, 5.0, 10.0)  # the straddle sold bare, and covered this many dollars out


def _chain(kept) -> dict:
    symbols, minutes, quotes = kept
    _, calls, strikes = dt._parts(np.array(symbols))
    at = {int(m): i for i, m in enumerate(minutes.tolist())}
    return {"calls": calls, "strikes": strikes, "exp": np.array([x[3:9] for x in symbols]),
            "minutes": at, "quotes": quotes}  # fmt: skip


def _leg(t: dict, day: date, at: time, k: float, call: bool, exp: str | None = None):
    j = t["minutes"].get(int(datetime.combine(day, at, ET).timestamp()))
    if j is None:
        return None
    ok = (t["strikes"] == k) & (t["calls"] == call)
    rows = np.nonzero(ok & (t["exp"] == exp) if exp else ok)[0]
    if not len(rows):
        return None
    bid, ask = t["quotes"][rows[0], j, :2]
    return (max(bid, 0) / 100, ask / 100) if ask > 0 else None


def overnight(data_dir: Path, first: date, last: date) -> list[dict]:
    """Each weeknight: the next day's at-the-money straddle at 3:55 PM (ThetaData's options a few
    days out), bought at the ask and sold at 9:31's bid; and sold at the bid and bought back at
    9:31's ask, bare and as an iron butterfly with wings `WINGS` out, with tastytrade's fees."""
    from spy0dte import thetadata
    from spy0dte.the_one import fee

    by_day: dict[str, list[dict]] = defaultdict(list)
    for m in moments(data_dir, first - timedelta(days=7), last):
        by_day[m["day"]].append(m)
    out, prev, day = [], None, first - timedelta(days=7)
    while day <= last:
        if not holidays.is_trading_day(day):
            day += timedelta(days=1)
            continue
        if (day >= first and prev is not None and (day - prev).days == 1
                and not history.early_close(prev) and not history.early_close(day)):  # fmt: skip
            near, same = thetadata.load_near(data_dir, prev), thetadata.load_minutes(data_dir, day)
            bars = _csv_bars(
                data_dir / history.HISTORY_DIR / history.ALPACA / "SPY" / f"{prev}.csv"
            )
            spot = next((b[4] for b in reversed(bars) if b[0].time() < time(15, 55)), None)
            if near and same and spot:
                tn, ts, exp = _chain(near), _chain(same), day.strftime("%y%m%d")
                ks = np.unique(tn["strikes"][tn["exp"] == exp])
                if len(ks):
                    k = float(ks[np.argmin(np.abs(ks - spot))])
                    pre = [m for m in by_day.get(day.isoformat(), []) if m["at"] < "09:30"]
                    big = next((m["family"] for m in pre if m["family"] in BIG_BEFORE_OPEN), None)
                    row = {"day": day.isoformat(), "big": big, "any_before_open": bool(pre)}
                    for w in WINGS:
                        legs = [(k, True, -1), (k, False, -1)]
                        legs += [] if w is None else [(k + w, True, 1), (k - w, False, 1)]
                        sold = 0.0
                        for kk, call, sign in legs:
                            a = _leg(tn, prev, time(15, 55), kk, call, exp)
                            b = _leg(ts, day, time(9, 31), kk, call)
                            if not a or not b:
                                sold = None
                                break
                            if sign < 0:
                                sold += (a[0] - b[1]) * 100 - fee(True, True) - fee(False, False)
                            else:
                                sold += (b[0] - a[1]) * 100 - fee(True, False) - fee(False, True)
                        if sold is not None:
                            row["sold" if w is None else f"fly_{w:.0f}"] = sold
                    c0, p0 = (
                        _leg(tn, prev, time(15, 55), k, True, exp),
                        _leg(tn, prev, time(15, 55), k, False, exp),
                    )
                    c1, p1 = (
                        _leg(ts, day, time(9, 31), k, True),
                        _leg(ts, day, time(9, 31), k, False),
                    )
                    if c0 and p0 and c1 and p1:
                        row["bought"] = (c1[0] + p1[0] - c0[1] - p0[1]) * 100 - 2 * _fees()
                    out.append(row)
        prev = day
        day += timedelta(days=1)
    return out


def surprises(data_dir: Path, first: date, last: date) -> dict:
    """From the releases alone: whether a series' surprise follows its last one (pooled too), how
    often each comes in above its estimate, and whether an earlier release's surprise tells a
    later one's (`LEADS`)."""
    found = [r for r in dt.releases(data_dir, dt.RELEASES_FROM, last) if r["z"] is not None
             and first <= datetime.fromtimestamp(r["at"], UTC).date() <= last]  # fmt: skip
    by: dict[str, list[dict]] = defaultdict(list)
    for r in found:
        by[r["series"]].append(r)
    series, pairs = {}, []
    for name, rs in by.items():
        if len(rs) < 20:
            continue
        z = [r["z"] for r in sorted(rs, key=lambda r: r["at"])]
        pairs += list(zip(z[:-1], z[1:], strict=True))
        v = np.array(z)
        series[name] = _rho(z[:-1], z[1:]) | {"above": round(float(np.mean(v > 0)), 3),
                                              "below": round(float(np.mean(v < 0)), 3)}  # fmt: skip
    leads = {}
    for src, dst, within in LEADS:
        xs, ys = [], []
        for d in by.get(dst, []):
            before = [x for x in by.get(src, []) if 0 < d["at"] - x["at"] <= within * 86400]
            if before:
                xs.append(before[-1]["z"])
                ys.append(d["z"])
        leads[f"{src} -> {dst}"] = _rho(xs, ys)
    return {"series": series, "pooled": _rho([a for a, _ in pairs], [b for _, b in pairs]),
            "leads": leads, "leads_tried": len(LEADS)}  # fmt: skip


LEADS = (  # (earlier, later, days apart at most): every pair tried, written before measuring
    ("adp nonfarm employment change", "nonfarm payrolls", 4),
    ("initial jobless claims", "nonfarm payrolls", 8),
    ("ism manufacturing employment", "nonfarm payrolls", 6),
    ("ism non-manufacturing employment", "nonfarm payrolls", 4),
    ("jolts job openings", "nonfarm payrolls", 5),
    ("ny empire state manufacturing index", "ism manufacturing pmi", 25),
    ("philadelphia fed manufacturing index", "ism manufacturing pmi", 20),
    ("s&p global us manufacturing pmi", "ism manufacturing pmi", 12),
    ("s&p global services pmi", "ism non-manufacturing pmi", 12),
    ("core cpi mom", "core ppi mom", 5),
    ("core cpi mom", "core pce price index mom", 25),
    ("core ppi mom", "core pce price index mom", 20),
    ("cpi mom", "ppi mom", 5),
    ("ism manufacturing prices", "core cpi mom", 20),
    ("ism non-manufacturing prices", "core cpi mom", 15),
    ("average hourly earnings mom", "core cpi mom", 10),
    ("retail sales mom", "michigan consumer sentiment", 10),
)


def more(data_dir: Path) -> dict:
    """The overnight straddles on the exploring years, and the surprises on 2023 to the check's
    end (the releases alone, no market)."""
    nights = overnight(data_dir, *EXPLORE)
    groups = {"big release next morning": lambda r: r["big"] is not None,
              "cpi": lambda r: r["big"] == "cpi", "payrolls": lambda r: r["big"] == "payrolls",
              "cpi, payrolls, ppi, pce": lambda r: r["big"] in ("cpi", "payrolls", "ppi", "pce"),
              "nothing before the open": lambda r: not r["any_before_open"],
              "every weeknight": lambda r: True}  # fmt: skip
    found = {}
    for name, g in groups.items():
        rs = [r for r in nights if g(r)]
        found[name] = {k: _cautious([r[k] for r in rs if k in r], 1.0)
                       for k in ("bought", "sold", "fly_5", "fly_10")}  # fmt: skip
    out = {"overnight": found, "overnight_span": [d.isoformat() for d in EXPLORE],
           "surprises": surprises(data_dir, EXPLORE[0], CHECK[1])}  # fmt: skip
    path = data_dir / MORE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--check", action="store_true", help="the rules' one check")
    parser.add_argument("--more", action="store_true", help="overnight straddles, surprises")
    args = parser.parse_args()
    if args.more:
        print(json.dumps(more(args.data), indent=1)[:6000])
        return
    if args.check:
        found = check(args.data)
        print(json.dumps(found["rules"], indent=1))
        return
    found = explore(args.data)
    print(json.dumps(found["groups"], indent=1)[:4000])
    print(json.dumps(found["rules"], indent=1))


if __name__ == "__main__":
    main()
