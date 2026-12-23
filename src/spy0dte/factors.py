"""What moves SPY: every factor on the owner's list, every day (docs/MARKET-FACTORS.md, its plan
written first, 2026-11-08: the Fed, inflation, jobs, earnings, institutional trading, sentiment,
geopolitics, positioning and liquidity, yields, the VIX, the largest tech stocks, momentum, price
confirmation, participation). The recent days (2023 on) by the minute from every source; 1990 to
2015 by the day from free sources that go back that far (the S&P 500's close, the VIX, Treasury
yields, the Fed's meetings and rate, the Labor Department's numbers). 2016-2022 are kept apart.
It only describes: a probability here is no edge until a rule built on it passes a check."""

from __future__ import annotations

import csv
import io
import json
import re
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np

from spy0dte import holidays

FOLDER = Path("history")
TREASURY = FOLDER / "treasury"  # the Treasury's daily yields, a file a year
FED = FOLDER / "fed"  # the FOMC's meetings and the target rate's changes
BLS = FOLDER / "bls"  # monthly: CPI, core CPI, unemployment, payrolls
CLAIMS = FOLDER / "claims.csv"  # weekly initial jobless claims, the states' summed
SPX = FOLDER / "cboe" / "SPX.csv"  # the S&P 500's close, from 1975
FIRST_YEAR = 1990
AGENT = "spy0dte-research"

DECADES_EXPLORE = (date(1990, 1, 1), date(2004, 12, 31))
DECADES_CHECK = (date(2005, 1, 1), date(2015, 12, 31))
KEPT_APART = (date(2016, 1, 1), date(2022, 12, 31))
RECENT = (date(2023, 1, 1), date(2026, 11, 6))
TEN_YEARS = (date(2016, 1, 1), date(2026, 11, 6))  # the owner's focus for an hour, 2026-11-08
THETA_YEARS = (date(2020, 1, 1), date(2026, 11, 6))  # then: as far back as ThetaData's options
FRESH = Path("history") / "fresh"  # 2016-2022's minutes, laid out as a data folder


def _get(url: str, data: bytes | None = None, headers: dict | None = None) -> bytes:
    import urllib.request

    request = urllib.request.Request(
        url, data=data, headers={"User-Agent": AGENT} | (headers or {})
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def fetch_spx(data_dir: Path, get: Callable = _get) -> int:
    from spy0dte import day_types as dt

    raw = get(dt.CBOE.format(name="SPX")).decode()
    if not raw.startswith("DATE"):
        raise ValueError("Cboe's SPX file didn't come")
    path = data_dir / SPX
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(raw)
    return raw.count("\n")


TREASURY_URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                "daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve"
                "&field_tdr_date_value={year}&page&_format=csv")  # fmt: skip


def fetch_treasury(data_dir: Path, first: int = FIRST_YEAR, last: int | None = None,
                   get: Callable = _get, log=print) -> int:  # fmt: skip
    """Each year's daily yields; a past year once it's whole, the current one again each time."""
    last = last or date.today().year
    folder = data_dir / TREASURY
    folder.mkdir(parents=True, exist_ok=True)
    kept = 0
    for year in range(first, last + 1):
        path = folder / f"{year}.csv"
        if path.exists() and year < date.today().year and _whole(path, year):
            continue
        raw = get(TREASURY_URL.format(year=year)).decode()
        if not raw.startswith("Date"):
            log(f"  treasury {year}: nothing")
            continue
        path.write_text(raw)
        kept += 1
    return kept


def _whole(path: Path, year: int) -> bool:
    """Whether a year's yields run to its last weekday: a file kept during the year stops short."""
    end = date(year, 12, 31)
    end -= timedelta(days=max(0, end.weekday() - 4))
    with path.open() as f:
        return any(_mdY(row["Date"]) >= end for row in csv.DictReader(f))


FED_YEAR = "https://www.federalreserve.gov/monetarypolicy/fomchistorical{year}.htm"
FED_RATES = "https://www.federalreserve.gov/monetarypolicy/openmarket.htm"
FED_RATES_BEFORE = "https://www.federalreserve.gov/monetarypolicy/openmarket_archive.htm"
MONTH = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june",
         "july", "august", "september", "october", "november", "december"), 1)}  # fmt: skip
MEETING = re.compile(r"(January|February|March|April|May|June|July|August|September|October|"
                     r"November|December)\s+(\d{1,2})(?:-(?:(January|February|March|April|May|"
                     r"June|July|August|September|October|November|December)\s+)?(\d{1,2}))?"
                     r"\s+(Meeting|Conference Call)")  # fmt: skip


def meetings_of(html: str, year: int) -> list[dict]:
    """A year's FOMC meetings and calls from its history page: the day a decision came (a
    meeting's last day)."""
    out = []
    for m in MEETING.finditer(html):
        month = MONTH[(m[3] or m[1]).lower()]
        day = int(m[4] or m[2])
        out.append({"day": date(year, month, day).isoformat(),
                    "kind": "meeting" if m[5] == "Meeting" else "call"})  # fmt: skip
    seen: set = set()
    return [x for x in out if not (x["day"] in seen or seen.add(x["day"]))]


def rate_changes(html: str) -> list[dict]:
    """The target rate's changes from the Fed's open market page: each year's heading, then rows
    of the day, the rise and the cut in basis points, and the new level."""
    out, year = [], None
    for token in re.finditer(r"<h4[^>]*>\s*(\d{4})\s*</h4>|<tr[^>]*>(.*?)</tr>", html, re.S):
        if token[1]:
            year = int(token[1])
            continue
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>",
                 token[2] or "", re.S)]  # fmt: skip
        if year is None or len(cells) < 4:
            continue
        m = re.match(r"([A-Za-z]+)\s+(\d{1,2})", cells[0])
        if not m or m[1].lower() not in MONTH:
            continue
        up = float(cells[1]) if re.fullmatch(r"\d+(\.\d+)?", cells[1]) else 0.0
        down = float(cells[2]) if re.fullmatch(r"\d+(\.\d+)?", cells[2]) else 0.0
        out.append({"day": date(year, MONTH[m[1].lower()], int(m[2])).isoformat(),
                    "change": (up - down) / 100, "level": cells[3]})  # fmt: skip
    return sorted(out, key=lambda r: r["day"])


def fetch_fed(data_dir: Path, first: int = FIRST_YEAR, last: int = 2019, get: Callable = _get,
              log=print) -> int:  # fmt: skip
    """The FOMC's meetings from its history pages (to `last`; trend_why has 2020 on) and the
    target rate's changes."""
    folder = data_dir / FED
    folder.mkdir(parents=True, exist_ok=True)
    found = []
    for year in range(first, last + 1):
        found += meetings_of(get(FED_YEAR.format(year=year)).decode(errors="replace"), year)
    (folder / "meetings.json").write_text(json.dumps(found, indent=0))
    changes = sorted(rate_changes(get(FED_RATES).decode(errors="replace"))
                     + rate_changes(get(FED_RATES_BEFORE).decode(errors="replace")),
                     key=lambda r: r["day"])  # fmt: skip
    (folder / "rates.json").write_text(json.dumps(changes, indent=0))
    log(f"  fed: {len(found)} meetings and calls, {len(changes)} rate changes")
    return len(found)


BLS_URL = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
BLS_SERIES = {"CUSR0000SA0": "cpi", "CUSR0000SA0L1E": "core_cpi", "LNS14000000": "unemployment",
              "CES0000000001": "payrolls"}  # fmt: skip


def fetch_bls(data_dir: Path, first: int = FIRST_YEAR - 2, last: int | None = None,
              get: Callable = _get, log=print) -> int:  # fmt: skip
    """The monthly series, ten years a request (the keyless API's most)."""
    last = last or date.today().year
    found: dict[str, dict[str, float]] = defaultdict(dict)
    for start in range(first, last + 1, 10):
        body = json.dumps({"seriesid": list(BLS_SERIES), "startyear": str(start),
                           "endyear": str(min(start + 9, last))}).encode()  # fmt: skip
        answer = json.loads(get(BLS_URL, body, {"Content-Type": "application/json"}))
        if answer.get("status") != "REQUEST_SUCCEEDED":
            raise ValueError(f"BLS: {answer.get('message')}")
        for s in answer["Results"]["series"]:
            for row in s["data"]:
                if row["period"].startswith("M") and row["period"] != "M13":
                    month = f"{row['year']}-{row['period'][1:]}"
                    try:
                        found[BLS_SERIES[s["seriesID"]]][month] = float(row["value"])
                    except ValueError:
                        continue
    path = data_dir / BLS
    path.mkdir(parents=True, exist_ok=True)
    (path / "monthly.json").write_text(json.dumps(found, indent=0, sort_keys=True))
    log("  bls: " + ", ".join(f"{k} {len(v)} months" for k, v in found.items()))
    return sum(len(v) for v in found.values())


CLAIMS_URL = "https://oui.doleta.gov/unemploy/csv/ar539.csv"


def fetch_claims(data_dir: Path, get: Callable = _get) -> int:
    """Weekly initial claims (not seasonally adjusted), the states' summed, by the week they
    reflect (the Labor Department's ar539: c2 the week, c3 the state's initial claims)."""
    weeks: dict[str, float] = defaultdict(float)
    for row in csv.DictReader(io.StringIO(get(CLAIMS_URL).decode())):
        try:
            weeks[row["c2"]] += float(row["c3"])
        except (KeyError, ValueError):
            continue
    path = data_dir / CLAIMS
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        f.write("week,initial\n")
        for week in sorted(weeks):
            f.write(f"{week},{weeks[week]:.0f}\n")
    return len(weeks)


def fetch(data_dir: Path, log=print) -> None:
    log(f"  spx: {fetch_spx(data_dir)} days")
    log(f"  treasury: {fetch_treasury(data_dir, log=log)} years fetched")
    fetch_fed(data_dir, log=log)
    fetch_bls(data_dir, log=log)
    log(f"  claims: {fetch_claims(data_dir)} weeks")


def _trading_days(first: date, last: date) -> list[date]:
    out, d = [], first
    while d <= last:
        if holidays.is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def _mdY(text: str) -> date:
    return datetime.strptime(text.strip(), "%m/%d/%Y").date()


# --- the daily series, aligned by trading day ---


def _cboe(path: Path, column: str = "CLOSE") -> dict[date, float]:
    out = {}
    if not path.exists():
        return out
    with path.open() as f:
        for row in csv.DictReader(f):
            try:
                value = float(row.get(column) or row.get(path.stem) or "nan")
            except ValueError:
                continue
            if np.isfinite(value) and value > 0:
                out[_mdY(row["DATE"])] = value
    return out


def _treasury(data_dir: Path) -> dict[date, dict[str, float]]:
    out: dict[date, dict[str, float]] = {}
    names = {"3 Mo": "y3m", "2 Yr": "y2", "10 Yr": "y10", "30 Yr": "y30"}
    for path in sorted((data_dir / TREASURY).glob("*.csv")):
        with path.open() as f:
            for row in csv.DictReader(f):
                got = {}
                for k, name in names.items():
                    try:
                        got[name] = float(row[k])
                    except (KeyError, ValueError, TypeError):
                        continue
                out[_mdY(row["Date"])] = got
    return out


def _fed(data_dir: Path) -> tuple[set[date], list[tuple[date, float]]]:
    """The days a decision came (meetings, not calls) and the target's changes, oldest first."""
    from spy0dte.trend_why import EVENTS

    path = data_dir / FED / "meetings.json"
    kept = json.loads(path.read_text()) if path.exists() else []
    days = {date.fromisoformat(m["day"]) for m in kept if m["kind"] == "meeting"}
    days |= set(EVENTS["fed"])
    rates_path = data_dir / FED / "rates.json"
    changes = json.loads(rates_path.read_text()) if rates_path.exists() else []
    return days, [(date.fromisoformat(c["day"]), c["change"]) for c in changes]


KNOWN_AFTER = {"cpi": 20, "core_cpi": 20, "unemployment": 12, "payrolls": 12}  # day of the next
# month from which a month's number is used: later than the release always comes


def _monthly(data_dir: Path) -> dict[str, list[tuple[date, float]]]:
    """Each monthly series as (the day it's used from, its value), oldest first."""
    path = data_dir / BLS / "monthly.json"
    raw = json.loads(path.read_text()) if path.exists() else {}
    out = {}
    for name, months in raw.items():
        rows = []
        for month, value in sorted(months.items()):
            y, m = map(int, month.split("-"))
            ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
            rows.append((date(ny, nm, KNOWN_AFTER[name]), value))
        out[name] = rows
    return out


def _claims(data_dir: Path) -> list[tuple[date, float]]:
    """Weekly claims as (the day used from: the Friday after the week, the day after the
    Thursday release), oldest first."""
    path = data_dir / CLAIMS
    if not path.exists():
        return []
    with path.open() as f:
        return [(date.fromisoformat(r["week"]) + timedelta(days=6), float(r["initial"]))
                for r in csv.DictReader(f)]  # fmt: skip


def _as_of(rows: list[tuple[date, float]], day: date, back: int = 0) -> float | None:
    """The latest value used from before `day` (`back` values earlier)."""
    import bisect

    i = bisect.bisect_left(rows, (day, -np.inf)) - 1 - back
    return rows[i][1] if i >= 0 else None


def _pct(values: np.ndarray, x: float) -> float:
    return float(np.mean(values < x) + 0.5 * np.mean(values == x))


def _third_friday(y: int, m: int) -> date:
    d = date(y, m, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def calendar(day: date, days_set: list[date], i: int) -> dict:
    """What the calendar says of `day` (the i-th of the trading days `days_set`)."""
    prev, nxt = days_set[i - 1], days_set[i + 1] if i + 1 < len(days_set) else None
    opex = _third_friday(day.year, day.month)
    nm = date(day.year + day.month // 12, day.month % 12 + 1, 1)
    vix_exp = _third_friday(nm.year, nm.month) - timedelta(days=30)
    first_k = sum(
        1 for d in days_set[max(0, i - 5) : i + 1] if d.month == day.month and d.year == day.year
    )
    last = nxt is not None and nxt.month != day.month
    md = (day.month, day.day)
    season = any(date(day.year, m, 12) <= day <= date(day.year, m + 1, 10) for m in (1, 4, 7, 10))
    return {"weekday": day.weekday(), "month": day.month, "opex": int(day == opex),
            "quad_witching": int(day == opex and day.month % 3 == 0),
            "vix_expiry": int(day == vix_exp), "first_day_of_month": int(first_k == 1),
            "turn_of_month": int(last or first_k <= 3), "last_day_of_month": int(last),
            "quarter_end": int(last and day.month % 3 == 0),
            "before_holiday": int(nxt is not None
                                   and (nxt - day).days > (3 if day.weekday() == 4 else 1)),
            "after_holiday": int((day - prev).days > (3 if day.weekday() == 0 else 1)),
            "earnings_season": int(season), "santa": int(md >= (12, 24) or md <= (1, 3)),
            "september": int(day.month == 9)}  # fmt: skip


def daily_rows(data_dir: Path, first: date, last: date) -> list[dict]:
    """Every trading day from `first` to `last` with the S&P 500's close: what was known before
    its open (its facts, as of the close before) and what came (`out_*`): the day's close to
    close move, its size against the 20 days before, and the next 5 and 20 days."""
    spx = _cboe(data_dir / SPX, "SPX")
    vix = _cboe(data_dir / "history" / "cboe" / "VIX.csv")
    extra = {n: _cboe(data_dir / "history" / "cboe" / f"{n.upper()}.csv",
                      "CLOSE" if n in ("vix9d", "vix3m") else n.upper())
             for n in ("vix9d", "vix3m", "vvix", "skew")}  # fmt: skip
    yields = _treasury(data_dir)
    fed_days, changes = _fed(data_dir)
    monthly = _monthly(data_dir)
    claims = _claims(data_dir)
    days = sorted(
        d for d in spx if d >= first - timedelta(days=500) and d <= last + timedelta(days=40)
    )
    close = np.array([spx[d] for d in days])
    ret = np.concatenate([[np.nan], close[1:] / close[:-1] - 1])
    vix_days = sorted(vix)
    vix_arr = np.array([vix[d] for d in vix_days])
    out = []
    for i, day in enumerate(days):
        if not first <= day <= last or i < 260:
            continue
        p = i - 1  # the close before: everything known at the open
        c = close[: p + 1]
        r = ret[p - 19 : p + 1]
        rv20 = float(np.std(r) * np.sqrt(252))
        streak, k = 0, p
        while k > 0 and np.sign(ret[k]) == np.sign(ret[p]) and ret[p] != 0:
            streak += int(np.sign(ret[k]))
            k -= 1
        row = {"day": day.isoformat(), "ret_1d": float(ret[p]), "ret_5d": float(c[-1] / c[-6] - 1),
               "ret_20d": float(c[-1] / c[-21] - 1), "streak": streak,
               "vs_ma20": float(c[-1] / c[-20:].mean() - 1),
               "vs_ma50": float(c[-1] / c[-50:].mean() - 1),
               "vs_ma200": float(c[-1] / c[-200:].mean() - 1),
               "drawdown": float(c[-1] / c[-252:].max() - 1), "rv20": rv20,
               "rv5_vs_rv20": float(np.std(ret[p - 4 : p + 1]) * np.sqrt(252) / rv20)
               if rv20 else None}  # fmt: skip
        prev_day = days[p]
        v = vix.get(prev_day)
        if v is not None:
            j = vix_days.index(prev_day)
            v0 = vix_arr[j - 1] if j else np.nan
            row |= {"vix": v, "vix_change": float(v / v0 - 1), "vix_spike": int(v / v0 - 1 >= 0.2),
                    "vix_place_1y": _pct(vix_arr[max(0, j - 251) : j + 1], v),
                    "vix_less_rv20": float(v - rv20 * 100)}  # fmt: skip
            for n, series in extra.items():
                x = series.get(prev_day)
                if x is not None:
                    row[n] = x
                    if n in ("vix9d", "vix3m"):
                        row[f"{n}_vs_vix"] = x / v
        y_now = yields.get(prev_day, {})
        back = {k: yields.get(days[p - k], {}) for k in (1, 5, 20)}
        for name in ("y3m", "y2", "y10"):
            if name in y_now:
                row[name] = y_now[name]
                for k, b in back.items():
                    if name in b:
                        row[f"{name}_change_{k}d"] = y_now[name] - b[name]
        if "y10" in y_now and "y2" in y_now:
            row["curve_10_2"] = y_now["y10"] - y_now["y2"]
        if "y10" in y_now and "y3m" in y_now:
            row["curve_10_3m"] = y_now["y10"] - y_now["y3m"]
        row |= {"fed_today": int(day in fed_days), "fed_yesterday": int(prev_day in fed_days),
                "fed_tomorrow": int(i + 1 < len(days) and days[i + 1] in fed_days)}  # fmt: skip
        past = [(d, ch) for d, ch in changes if d < day]
        last_change = past[-1] if past else None
        recent = [ch for d, ch in past if (day - d).days <= 365]
        row["fed_cycle"] = int(np.sign(recent[-1])) if recent else 0
        row["fed_days_since_change"] = (day - last_change[0]).days if last_change else None
        for name in ("cpi", "core_cpi"):
            now, year_ago = (
                _as_of(monthly.get(name, []), day),
                _as_of(monthly.get(name, []), day, 12),
            )
            before3, year_ago3 = (
                _as_of(monthly.get(name, []), day, 3),
                _as_of(monthly.get(name, []), day, 15),
            )
            if now and year_ago:
                row[f"{name}_yoy"] = now / year_ago - 1
                if before3 and year_ago3:
                    row[f"{name}_yoy_change_3m"] = (now / year_ago - 1) - (before3 / year_ago3 - 1)
        un = monthly.get("unemployment", [])
        last3 = [_as_of(un, day, k) for k in range(3)]
        if all(x is not None for x in last3):
            row["unemployment"] = last3[0]
            avgs = [np.mean([_as_of(un, day, k + j) for j in range(3)]) for k in range(13)
                    if all(_as_of(un, day, k + j) is not None for j in range(3))]  # fmt: skip
            if len(avgs) == 13:
                row["unemployment_rise"] = float(avgs[0] - min(avgs[1:]))  # the Sahm rule's measure
        pay = monthly.get("payrolls", [])
        if all(_as_of(pay, day, k) is not None for k in range(4)):
            row["payrolls_3m"] = (_as_of(pay, day) - _as_of(pay, day, 3)) / 3
        if len(claims) and all(_as_of(claims, day, k) is not None for k in range(56)):
            now4 = np.mean([_as_of(claims, day, k) for k in range(4)])
            then4 = np.mean([_as_of(claims, day, 52 + k) for k in range(4)])
            row["claims_vs_year_ago"] = float(now4 / then4 - 1)
        if "y2" in row and "cpi_yoy" in row:
            row["real_2y"] = row["y2"] - row["cpi_yoy"] * 100
        row |= calendar(day, days, i)
        usual = float(np.mean(np.abs(ret[i - 20 : i])))
        row |= {"out_ret": float(ret[i]), "out_up": int(ret[i] > 0),
                "out_size": float(abs(ret[i]) / usual) if usual else None}  # fmt: skip
        if i + 4 < len(days):
            row["out_5d"] = float(close[i + 4] / close[p] - 1)
            row["out_swing_5d"] = float(np.std(ret[i : i + 5]) * np.sqrt(252))
        if i + 19 < len(days):
            row["out_20d"] = float(close[i + 19] / close[p] - 1)
            row["out_swing_20d"] = float(np.std(ret[i : i + 20]) * np.sqrt(252))
        out.append(row)
    return out


# --- the measuring: each fact's fifths, its rank correlation with each outcome ---

TOPICS = {  # each fact's topic, from docs/MARKET-FACTORS.md's list
    "fed": ("fed_",),
    "inflation": ("cpi", "core_cpi", "real_2y", "release_surprise", "news_inflation", "real_10y",
                  "breakeven"),
    "jobs": ("unemployment", "payrolls", "claims", "jobs", "news_jobs"),
    "earnings": ("earnings_", "mega", "news_earnings", "news_megacaps", "overnight_biggest"),
    "institutional": ("rel_volume", "pre_volume", "turn_of_month", "first_day", "last_day",
                      "quarter_end", "opex", "quad", "vix_expiry", "last_half_hour", "volume",
                      "spy_flow"),
    "sentiment": ("vix", "vvix", "skew", "put_call", "streak", "drawdown", "news_tone", "iv_"),
    "geopolitics": ("news_geopolitics", "news_tariffs", "news_oil", "overnight_uso", "gpr", "epu",
                    "overnight_gld",
                    "overnight_uup", "overnight_fxi", "overnight_ewj", "overnight_eem",
                    "overnight_efa", "overnight_news"),
    "positioning": ("gex", "flip", "oi_", "pin", "zero_dte", "liquidity", "hyg", "futures_",
                    "flow_"),
    "yields": ("y3m", "y2", "y10", "curve", "tlt", "stock_bond", "overnight_tlt", "ief"),
    "tech": ("qqq", "xlk", "smh", "rsp", "tech", "iwm"),
    "momentum": ("ret_", "vs_ma", "rv", "gap", "prior", "shape_", "size_", "trends_", "inside",
                 "last_hour", "close_place", "pre_move", "pre_range", "range_pct", "open_outside",
                 "first_half_hour"),
    "confirmation": ("vwap", "broke", "opening_range", "higher", "one_sided", "efficiency",
                     "round_number", "move_size", "range_"),
    "participation": ("breadth", "advancers", "highs_less", "tick", "risk_agree", "xlf"),
    "calendar": ("weekday", "month", "santa", "september", "before_holiday", "after_holiday",
                 "first_of_month", "cpi", "fed"),
}  # fmt: skip


def topic_of(fact: str) -> str:
    for topic, prefixes in TOPICS.items():
        if any(fact.startswith(p) for p in prefixes):
            return topic
    return "other"


def _ranks(x: np.ndarray) -> np.ndarray:
    from scipy.stats import rankdata

    return rankdata(x)


def _autocorr(x: np.ndarray, lags: int) -> np.ndarray:
    x = x - x.mean()
    denom = float(np.dot(x, x)) or 1.0
    return np.array([np.dot(x[:-k], x[k:]) / denom for k in range(1, lags + 1)])


def rho(x: list, y: list, lags: int = 20) -> dict:
    """Spearman's rho, and its p from as many days as the two series' own persistence leaves
    independent (Bartlett: n over 1 plus twice the sum of their autocorrelations' products), so
    a slow fact against an overlapping outcome isn't counted as thousands of separate days."""
    from scipy.stats import t as student

    ok = [(a, b) for a, b in zip(x, y, strict=True) if a is not None and b is not None
          and np.isfinite(a) and np.isfinite(b)]  # fmt: skip
    if len(ok) < 30:
        return {"n": len(ok)}
    rx, ry = _ranks(np.array([a for a, _ in ok])), _ranks(np.array([b for _, b in ok]))
    r = float(np.corrcoef(rx, ry)[0, 1])
    lags = min(lags, len(ok) // 4)
    inflate = 1 + 2 * float(np.sum(_autocorr(rx, lags) * _autocorr(ry, lags)))
    n_eff = max(3.0, len(ok) / max(inflate, 1.0))
    t = r * np.sqrt((n_eff - 2) / max(1e-12, 1 - r * r))
    return {"n": len(ok), "n_eff": round(n_eff), "rho": round(r, 4),
            "p": float(2 * student.sf(abs(t), n_eff - 2))}  # fmt: skip


def fifths(x: list, outcomes: dict[str, list]) -> list[dict]:
    """The fact's fifths (or its values, when it has six or fewer), each with its days and the
    mean of each outcome."""
    xs = np.array([np.nan if v is None else v for v in x], float)
    ok = np.isfinite(xs)
    values = np.unique(xs[ok])
    if len(values) <= 6:
        groups = [(float(v), float(v), xs == v) for v in values]
    else:
        edges = np.unique(np.quantile(xs[ok], [0, 0.2, 0.4, 0.6, 0.8, 1]))  # fewer when tied
        groups = []
        for k in range(len(edges) - 1):
            lo, hi = edges[k], edges[k + 1]
            last = k == len(edges) - 2
            inside = ok & (xs >= lo) & ((xs < hi) if not last else (xs <= hi))
            if inside.any():
                groups.append((float(lo), float(hi), inside))
    out = []
    for lo, hi, inside in groups:
        row = {"from": round(lo, 5), "to": round(hi, 5), "days": int(inside.sum())}
        for name, ys in outcomes.items():
            y = np.array([np.nan if v is None else v for v in ys], float)[inside]
            y = y[np.isfinite(y)]
            row[name] = round(float(y.mean()), 5) if len(y) else None
        out.append(row)
    return out


OUTCOME_LAGS = {
    "out_5d": 25,
    "out_20d": 40,
    "out_swing_5d": 25,
    "out_swing_20d": 40,
    "out_5d_open": 25,
    "out_20d_open": 40,
}


def measure(rows: list[dict], facts: list[str], outcomes: list[str]) -> dict:
    """Every fact against every outcome over `rows` (a span's days, oldest first): its fifths,
    rho and p for all the days and for each half, and whether it's past the bar raised for every
    test made here (Bonferroni)."""
    half = len(rows) // 2
    out, tests = {}, 0
    cols = {o: [r.get(o) for r in rows] for o in outcomes}
    for fact in facts:
        x = [r.get(fact) for r in rows]
        if sum(v is not None for v in x) < 60:
            continue
        found = {"topic": topic_of(fact), "fifths": fifths(x, cols), "against": {}}
        for o in outcomes:
            lags = OUTCOME_LAGS.get(o, 20)
            whole = rho(x, cols[o], lags)
            if "rho" not in whole:
                continue
            tests += 1
            whole["halves"] = [rho(x[:half], cols[o][:half], lags).get("rho"),
                               rho(x[half:], cols[o][half:], lags).get("rho")]  # fmt: skip
            found["against"][o] = whole
        out[fact] = found
    bar = 0.05 / max(tests, 1)
    for found in out.values():
        for whole in found["against"].values():
            h = whole["halves"]
            whole["past_bar"] = whole["p"] < bar
            whole["held"] = bool(whole["p"] < bar and None not in h
                                 and np.sign(h[0]) == np.sign(h[1])
                                 == np.sign(whole["rho"]))  # fmt: skip
    return {"days": len(rows), "first": rows[0]["day"], "last": rows[-1]["day"], "tests": tests,
            "bar": bar, "facts": out}  # fmt: skip


DAILY_OUTCOMES = ("out_ret", "out_up", "out_size", "out_5d", "out_20d", "out_swing_5d",
                  "out_swing_20d")  # fmt: skip


def facts_in(rows: list[dict]) -> list[str]:
    names = set().union(*[set(r) for r in rows]) if rows else set()

    def numeric(n: str) -> bool:
        first = next((r[n] for r in rows if r.get(n) is not None), None)
        return isinstance(first, (int, float))

    return sorted(n for n in names if n != "day" and not n.startswith(("out_", "meta_"))
                  and numeric(n))  # fmt: skip


# --- the recent days, by the minute ---

CHECKPOINTS = ("10:00", "10:30", "11:00", "12:00", "13:00", "14:00", "15:30")
OPENING_RANGE = 30  # minutes: the opening range's high and low
RELATED = ("QQQ", "RSP", "IWM", "SMH", "XLF", "TLT", "HYG")
NEGATIVE = re.compile(
    r"\b(falls?|fell|drops?|dropped|plunges?|plunged|slumps?|tumbles?|tumbled|"
    r"sinks?|sank|crash\w*|fears?|worr\w*|warns?|warning|loss(es)?|weak\w*|"
    r"recession|sell-?off|slides?|slid|declines?|declined|lower|downgrades?|"
    r"misses|missed|war|attack\w*|crisis|turmoil|plummet\w*|retreat\w*)\b",
    re.I,
)
POSITIVE = re.compile(r"\b(rises?|rose|rall(y|ies|ied)|surges?|surged|gains?|gained|jumps?|"
                      r"jumped|records?|beats?|strong\w*|soars?|soared|upgrades?|higher|climbs?|"
                      r"climbed|rebounds?|rebounded|tops|boost\w*|optimis\w*|advances?)\b",
                      re.I)  # fmt: skip


FED_SPEAKER = re.compile(r"\bPowell\b|\bFed's\b|Fed (Chair|Governor|President)")


def _minutes(data_dir: Path, symbol: str, day: date) -> list[tuple]:
    """A symbol's regular-session minutes from Alpaca's saved candles: (minute of the session
    from 9:30, open, high, low, close, volume)."""
    from spy0dte import history
    from spy0dte.models import ET

    path = data_dir / history.HISTORY_DIR / history.ALPACA / symbol / f"{day}.csv"
    if not path.exists():  # 2016-2022: the fresh years' folder
        path = data_dir / FRESH / history.HISTORY_DIR / history.ALPACA / symbol / f"{day}.csv"
    if not path.exists():
        return []
    out = []
    with path.open() as f:
        for r in csv.DictReader(f):
            t = datetime.fromisoformat(r["start"]).astimezone(ET)
            m = (t.hour - 9) * 60 + t.minute - 30
            if 0 <= m < 390:
                out.append((m, float(r["open"]), float(r["high"]), float(r["low"]),
                            float(r["close"]), float(r["volume"])))  # fmt: skip
    return out


def _at(bars: list[tuple], minute: int) -> float | None:
    """The last close known `minute` minutes after 9:30 (a bar's close from its end on)."""
    done = [b for b in bars if b[0] < minute]
    return done[-1][4] if done else None


def _tone(stories: list[dict]) -> float | None:
    heads = [s.get("headline") or "" for s in stories]
    words = [(len(POSITIVE.findall(h)), len(NEGATIVE.findall(h))) for h in heads]
    pos, neg = sum(p for p, _ in words), sum(n for _, n in words)
    return (pos - neg) / (pos + neg) if pos + neg >= 5 else None


def _overnight_news(data_dir: Path, day: date, prev: date) -> list[dict]:
    from spy0dte import news_history
    from spy0dte.models import ET

    since = datetime.combine(prev, datetime.min.time().replace(hour=16), ET)
    until = datetime.combine(day, datetime.min.time().replace(hour=9, minute=10), ET)
    seen, out = set(), []
    d = prev
    while d <= day:
        for s in news_history.load(data_dir, d):
            if s.get("id") in seen:
                continue
            seen.add(s.get("id"))
            if since <= news_history.usable_from(s) < until:
                out.append(s)
        d += timedelta(days=1)
    return out


def _pin(data_dir: Path, day: date, spot: float) -> dict:
    """The same-day strikes with the most open interest (calls and puts together) within 2% of
    the open, from ThetaData's day files: where a pin would be."""
    from spy0dte import day_types as dt
    from spy0dte import thetadata

    kept = thetadata.load_volume(data_dir, day)
    if kept is None:
        return {}
    symbols, _, trades, oi = kept
    _, calls, strikes = dt._parts(np.array(symbols))
    total: dict[float, float] = defaultdict(float)
    call_oi: dict[float, float] = defaultdict(float)
    put_oi: dict[float, float] = defaultdict(float)
    for k, c, o in zip(strikes.tolist(), calls.tolist(), oi.tolist(), strict=True):
        if o > 0:
            total[k] += o
            (call_oi if c else put_oi)[k] += o
    near = {k: v for k, v in total.items() if abs(k - spot) <= 0.02 * spot}
    if not near:
        return {}
    pin = max(near, key=near.get)
    above = {k: v for k, v in call_oi.items() if spot < k <= 1.02 * spot}
    below = {k: v for k, v in put_oi.items() if 0.98 * spot <= k < spot}
    volume = float(trades[:, :, 0].sum()) if trades.size else 0.0
    return {"pin": pin, "call_wall": max(above, key=above.get) if above else None,
            "put_wall": max(below, key=below.get) if below else None,
            "zero_dte_volume": volume, "zero_dte_oi": float(sum(total.values()))}  # fmt: skip


def _breadth_at(z, minute: int) -> float | None:
    closes = z["closes"][:, : max(0, minute)]
    if closes.shape[1] == 0:
        return None
    last = np.full(closes.shape[0], np.nan)
    for j in range(closes.shape[1]):
        ok = np.isfinite(closes[:, j])
        last[ok] = closes[ok, j]
    prior = z["prior_close"]
    ok = np.isfinite(last) & np.isfinite(prior) & (prior > 0)
    return float(np.mean(last[ok] > prior[ok])) if ok.sum() > 100 else None


def _hhhl(bars: list[tuple], minute: int) -> float:
    """Of the 15-minute stretches since the open, the share making a higher high and a higher
    low less the share making a lower high and a lower low."""
    blocks = []
    for start in range(0, minute - 14, 15):
        inside = [b for b in bars if start <= b[0] < start + 15]
        if inside:
            blocks.append((max(b[2] for b in inside), min(b[3] for b in inside)))
    if len(blocks) < 2:
        return 0.0
    up = sum(1 for a, b in zip(blocks, blocks[1:], strict=False) if b[0] > a[0] and b[1] > a[1])
    down = sum(1 for a, b in zip(blocks, blocks[1:], strict=False) if b[0] < a[0] and b[1] < a[1])
    return (up - down) / (len(blocks) - 1)


def recent_rows(
    data_dir: Path, first: date = THETA_YEARS[0], last: date = THETA_YEARS[1], log=print
) -> list[dict]:
    """Each recent day: the daily facts (as the decades'), the day-type study's facts known
    before and at the open, new ones (the overnight headlines' tone, the pin, yesterday's close),
    what each checkpoint showed (`*_HHMM`, signed so plus is the morning's way where it says so),
    and what came: the open to close, the day's size and type, the rest of the day after each
    checkpoint (`out_cont_HHMM`: the way it was going; `out_rest_HHMM`: up), the next days."""
    from spy0dte import day_types as dt
    from spy0dte import history
    from spy0dte.factor_sources import Sources

    daily = {r["day"]: r for r in daily_rows(data_dir, first, last)}
    sources = Sources(data_dir)
    live_path = data_dir / dt.LIVE_FACTS
    live = {r["day"]: r for r in json.loads(live_path.read_text())} if live_path.exists() else {}
    days = sorted(daily)
    out, prev_bars, ranges = [], None, []
    prev_day = None
    for key in days:
        day = date.fromisoformat(key)
        if history.early_close(day):
            prev_bars, prev_day = None, None
            continue
        bars = _minutes(data_dir, "SPY", day)
        if len(bars) < 300:
            continue
        o, c = bars[0][1], bars[-1][4]
        hi, lo = max(b[2] for b in bars), min(b[3] for b in bars)
        rng = (hi - lo) / o
        if len(ranges) < 14 or prev_bars is None:
            ranges.append(rng)
            prev_bars, prev_day = bars, day
            continue
        usual = float(np.mean(ranges[-14:])) * o  # dollars
        ranges.append(rng)
        row = dict(daily[key])
        row |= sources.facts(day, prev_day)  # flows, futures, risk indexes, the Fed, earnings
        for k, v in live.get(key, {}).items():
            if k in dt.TARGETS or k.startswith("rest_") or k == "day":
                continue
            if dt.stage_of(k) in ("before", "open") and isinstance(v, (int, float)):
                row[k] = v
        if key not in live and day >= date(2020, 1, 1):  # the day types' rows begin in 2023
            row.update(dt.positioning(data_dir, day, prev_day, prev_bars[-1][4]))
            straddle = dt._straddle(data_dir, day, time(9, 31), o)
            if straddle:
                row["straddle_open"] = straddle
                row["straddle_vs_size"] = straddle * o / usual
        if day >= date(2020, 1, 1):  # who bought the same-day options by each morning checkpoint
            iv = row.get("iv_today") or (row.get("straddle_open") or 0) / (
                0.8 * (6.5 / 8760) ** 0.5
            )
            flow = dt.option_flow(data_dir, day, o, iv or None)
            for k, v in flow.items():
                if v is None or not np.isfinite(v):
                    continue
                row[k] = v
                if k.startswith("flow_delta_") and k[-4:] in ("1000", "1030", "1100"):
                    price = _at(bars, (int(k[-4:-2]) - 9) * 60 + int(k[-2:]) - 30)
                    if price:
                        row[f"{k[:-5]}_way_{k[-4:]}"] = v * (1 if price >= o else -1)
        size = (hi - lo) / usual
        from spy0dte.trend_why import _trend

        trend = _trend(o, hi, lo, c, size >= 1)
        row |= {"_open": o, "_close": c}
        row |= {"out_oc": (c - o) / usual, "out_up_oc": int(c > o), "out_size_range": size,
                "out_trend": int(trend != 0), "out_quiet": int(size < 1),
                "out_last_half_hour": (c - _at(bars, 360)) / usual
                if _at(bars, 360) else None}  # fmt: skip
        # yesterday's close and liquidity
        p_o, p_c = prev_bars[0][1], prev_bars[-1][4]
        p_mid = _at(prev_bars, 360)
        p_vol = sum(b[5] for b in prev_bars)
        if p_mid:
            p_side = 1 if p_c >= p_o else -1
            row["last_half_hour_before"] = (p_c - p_mid) / usual * p_side
            row["last_half_hour_volume_share"] = sum(b[5] for b in prev_bars if b[0] >= 360) / p_vol
        row["liquidity_move_per_billion"] = (
            abs(p_c / prev_bars[0][1] - 1) * 100 / (p_vol * p_c / 1e9)
        )
        news = _overnight_news(data_dir, day, prev_day)
        row["news_tone"] = _tone(news)
        row["news_fed_speakers"] = sum(bool(FED_SPEAKER.search(s.get("headline") or ""))
                                       for s in news)  # fmt: skip
        pin = _pin(data_dir, day, o)
        row |= {"meta_usual": usual, "meta_open": o, "meta_close": c,
                "meta_prices": {t: _at(bars, (int(t[:2]) - 9) * 60 + int(t[3:]) - 30)
                                for t in CHECKPOINTS}}  # fmt: skip
        if pin:
            row["meta_pin"] = pin["pin"]
            row["pin_distance"] = (o - pin["pin"]) / usual
            if pin.get("call_wall"):
                row["call_wall_distance"] = (pin["call_wall"] - o) / usual
            if pin.get("put_wall"):
                row["put_wall_distance"] = (o - pin["put_wall"]) / usual
            row["out_close_to_pin"] = abs(c - pin["pin"]) / usual
            row["out_close_to_pin_vs_open"] = (abs(c - pin["pin"]) - abs(o - pin["pin"])) / usual
        related = {s: _minutes(data_dir, s, day) for s in RELATED}
        breadth = None
        bpath = data_dir / dt.BREADTH / f"{day}.npz"
        if bpath.exists():
            with np.load(bpath) as z:
                breadth = {k: z[k] for k in z.files}
        vol_by = np.cumsum([b[5] for b in bars])
        pv_by = np.cumsum([(b[2] + b[3] + b[4]) / 3 * b[5] for b in bars])
        or_hi = max(b[2] for b in bars if b[0] < OPENING_RANGE)
        or_lo = min(b[3] for b in bars if b[0] < OPENING_RANGE)
        for t in CHECKPOINTS:
            h, m = map(int, t.split(":"))
            minute = (h - 9) * 60 + m - 30
            k = t.replace(":", "")
            price = _at(bars, minute)
            done = [b for b in bars if b[0] < minute]
            if price is None or not done:
                continue
            side = 1 if price >= o else -1
            vwap = pv_by[len(done) - 1] / vol_by[len(done) - 1]
            hi_t, lo_t = max(b[2] for b in done), min(b[3] for b in done)
            row[f"move_{k}"] = (price - o) / usual
            row[f"vwap_{k}"] = (price - vwap) / usual * side
            row[f"above_vwap_{k}"] = int(price > vwap)
            if minute > OPENING_RANGE:
                way, other = (
                    (hi_t > or_hi, lo_t < or_lo) if side > 0 else (lo_t < or_lo, hi_t > or_hi)
                )
                row[f"opening_range_{k}"] = 1 if way else (-1 if other else 0)  # fmt: skip
            p_hi, p_lo = max(b[2] for b in prev_bars), min(b[3] for b in prev_bars)
            row[f"broke_yesterday_{k}"] = int(hi_t > p_hi) if side > 0 else int(lo_t < p_lo)
            row[f"higher_{k}"] = _hhhl(bars, minute) * side
            row[f"range_so_far_{k}"] = (hi_t - lo_t) / usual
            row[f"volume_so_far_{k}"] = vol_by[len(done) - 1]
            for s, sb in related.items():
                at_s, open_s = _at(sb, minute), sb[0][1] if sb else None
                if at_s and open_s:
                    rel = (at_s / open_s - 1) - (price / o - 1)
                    row[f"{s.lower()}_vs_spy_{k}"] = rel / (usual / o) * side
            if breadth is not None and minute <= 90:
                b = _breadth_at(breadth, minute)
                if b is not None:
                    row[f"breadth_{k}"] = b
                    row[f"breadth_way_{k}"] = (b - 0.5) * side
            row[f"out_cont_{k}"] = (c - price) / usual * side
            row[f"out_rest_{k}"] = (c - price) / usual
            row[f"out_beyond_{k}"] = int((c - price) * side > 0)
        out.append(row)
        prev_bars, prev_day = bars, day
    # the days after, from today's open (a close-to-close move would hold the gap, which the
    # pre-market's facts already know)
    for i, row in enumerate(out):
        o = row.pop("_open")
        for k, name in ((5, "out_5d_open"), (20, "out_20d_open")):
            if i + k - 1 < len(out):
                row[name] = out[i + k - 1]["_close"] / o - 1
    for row in out:
        row.pop("_close", None)
    # volume so far against the same checkpoint's on the 20 days before
    for i, row in enumerate(out):
        for t in CHECKPOINTS:
            k = t.replace(":", "")
            past = [r.get(f"volume_so_far_{k}") for r in out[max(0, i - 20) : i]]
            past = [v for v in past if v]
            if row.get(f"volume_so_far_{k}") and len(past) >= 10:
                row[f"rel_volume_so_far_{k}"] = row[f"volume_so_far_{k}"] / float(np.mean(past))
    for row in out:  # only once every day has been compared with the days before it
        for t in CHECKPOINTS:
            row.pop(f"volume_so_far_{t.replace(':', '')}", None)
    giants(data_dir, out)
    log(f"  {len(out)} recent days, {out[0]['day']} to {out[-1]['day']}")
    return out


GIANTS_CUT = time(9, 25)  # the pre-market until here


def giants(data_dir: Path, rows: list[dict]) -> None:
    """The 40 largest holdings (the largest tech stocks among them), from their own minutes alone
    so it reaches 2020: before the open, their pre-market move weighted by value against SPY's
    usual range, how many were up, the biggest of the 10 largest's moves; at each morning
    checkpoint, their weighted move since the open against SPY's, the morning's way (leading or
    lagging: a narrow move or a broad one), and how many moved SPY's way. Weights: today's shares
    held times each day's price, splits found from the prices (day_types.splits_of)."""
    from spy0dte import day_types as dt

    if not rows:
        return
    shares = dict(dt.megacaps(data_dir))
    top10 = list(shares)[:10]
    first, last = date.fromisoformat(rows[0]["day"]), date.fromisoformat(rows[-1]["day"])
    splits = dt.splits_of(data_dir, first - timedelta(days=10), last)

    def later(s: str, on: date) -> float:
        return float(np.prod([f for d, f in splits.get(s, {}).items() if d > str(on)] or [1.0]))

    prev_close: dict[str, float] = {}
    for row in rows:
        day = date.fromisoformat(row["day"])
        minutes = dt._mega_day(data_dir, day)
        for s, f in splits.items():
            if f.get(str(day)) and s in prev_close:
                prev_close[s] /= f[str(day)]
        usual_pct = row["meta_usual"] / row["meta_open"]
        weight = {s: shares[s] * prev_close[s] / later(s, day) for s in shares if s in prev_close}
        total = sum(weight.values())
        if total and minutes:
            pre = {}
            for s in weight:
                before = [m for m in minutes.get(s, []) if m[0] < GIANTS_CUT]
                if before:
                    pre[s] = before[-1][4] / prev_close[s] - 1
            if len(pre) >= 20:
                w = sum(weight[s] for s in pre)
                moved = sum(weight[s] * r for s, r in pre.items()) / w
                row["giants_pre_move"] = moved / usual_pct
                row["giants_pre_up_share"] = float(np.mean([r > 0 for r in pre.values()]))
                tops = [abs(pre[s]) for s in top10 if s in pre]
                row["giants_pre_biggest"] = max(tops) if tops else None
            opens = {s: next((m[1] for m in minutes.get(s, []) if m[0] >= time(9, 30)), None)
                     for s in weight}  # fmt: skip
            for t in ("10:00", "10:30", "11:00"):
                at = time.fromisoformat(t)
                spy = row["meta_prices"].get(t)
                if not spy:
                    continue
                spy_move = spy / row["meta_open"] - 1
                side = 1 if spy_move >= 0 else -1
                moves = {}
                for s, o in opens.items():
                    done = [m for m in minutes.get(s, []) if time(9, 30) <= m[0] < at]
                    if o and done:
                        moves[s] = done[-1][4] / o - 1
                if len(moves) >= 20:
                    w = sum(weight[s] for s in moves)
                    g = sum(weight[s] * r for s, r in moves.items()) / w
                    k = t.replace(":", "")
                    row[f"giants_lead_{k}"] = (g - spy_move) / usual_pct * side
                    agree = [np.sign(r) == side for r in moves.values()]
                    row[f"giants_agree_{k}"] = float(np.mean(agree))
        for s, ms in minutes.items():
            regular = [m for m in ms if time(9, 30) <= m[0] < time(16, 0)]
            if regular:
                prev_close[s] = regular[-1][4]


OPEN_FACTS = ("gap", "gap_size", "open_outside", "straddle_open", "straddle_vs_size",
              "pin_distance",
              "call_wall_distance", "put_wall_distance")  # fmt: skip
DAY_OUTCOMES = ("out_oc", "out_up_oc", "out_size_range", "out_trend", "out_quiet", "out_5d_open",
                "out_20d_open", "out_last_half_hour", "out_swing_5d", "out_swing_20d")  # fmt: skip


def stage(fact: str) -> str:
    """When a recent fact was known: before the open, at it, or at a checkpoint (its HHMM)."""
    m = re.search(r"_(\d{4})$", fact)
    if m and m[1] in {t.replace(":", "") for t in CHECKPOINTS}:
        return m[1]
    if m and m[1] in ("0945",):
        return m[1]
    if fact in OPEN_FACTS:
        return "open"
    return "before"


def measure_recent(rows: list[dict]) -> dict:
    """The recent days by stage: what was known before the open against the day and the days
    after; at the open against the day; at each checkpoint against the rest of the day."""
    facts = facts_in(rows)
    out = {"before": measure(rows, [f for f in facts if stage(f) == "before"], list(DAY_OUTCOMES)),
           "open": measure(rows, [f for f in facts if stage(f) == "open"],
                           ["out_oc", "out_up_oc", "out_size_range", "out_trend", "out_quiet",
                            "out_close_to_pin_vs_open"])}  # fmt: skip
    for t in CHECKPOINTS:
        k = t.replace(":", "")
        out[k] = measure(
            rows,
            [f for f in facts if stage(f) == k],
            [f"out_cont_{k}", f"out_rest_{k}", f"out_beyond_{k}"],
        )
    return out


# --- the decades' leads, fixed on 1990-2004 and the recent days before their one check ---

LEADS = (  # (name, fact, outcome, the sign expected), docs/MARKET-FACTORS.md
    ("first trading day of the month is up more", "first_day_of_month", "out_ret", 1),
    ("a Fed decision day is up more", "fed_today", "out_ret", 1),
    ("a high VIX for its year, a better next month", "vix_place_1y", "out_20d", 1),
    ("a high VIX for its year, a better next week", "vix_place_1y", "out_5d", 1),
    ("a bad week, a better next week", "ret_5d", "out_5d", -1),
    ("monthly expiry, a worse next week", "opex", "out_5d", -1),
    ("VIX above realized swings, a bigger day", "vix_less_rv20", "out_size", 1),
    ("a bad week, a bigger day", "ret_5d", "out_size", -1),
    ("down days in a row, a bigger day", "streak", "out_size", -1),
    ("a high VIX, a swingier month", "vix", "out_swing_20d", 1),
    ("further from the high, a swingier month", "drawdown", "out_swing_20d", -1),
    ("VIX9D above VIX, a swingier week", "vix9d_vs_vix", "out_swing_5d", 1),
)
DECADES_CHECK_FILE = Path("research") / "factors-decades-check.json"


def judge_leads(rows: list[dict]) -> list[dict]:
    """Each lead on `rows`: its rho, one-sided p (in the sign expected), each half's rho; it holds
    if p is under 1 in 20 divided by the leads' number and both halves go the sign expected."""
    bar = 0.05 / len(LEADS)
    half = len(rows) // 2
    out = []
    for name, fact, outcome, sign in LEADS:
        lags = OUTCOME_LAGS.get(outcome, 20)
        x, y = [r.get(fact) for r in rows], [r.get(outcome) for r in rows]
        whole = rho(x, y, lags)
        if "rho" not in whole:
            out.append({"lead": name, "n": whole["n"], "held": False})
            continue
        one = whole["p"] / 2 if np.sign(whole["rho"]) == sign else 1 - whole["p"] / 2
        halves = [
            rho(x[:half], y[:half], lags).get("rho"),
            rho(x[half:], y[half:], lags).get("rho"),
        ]
        ok = all(h is not None and np.sign(h) == sign for h in halves)
        out.append({"lead": name, "fact": fact, "outcome": outcome, "sign": sign, **whole,
                    "p_one_sided": one, "halves": halves,
                    "held": bool(one < bar and ok)})  # fmt: skip
    return out


def decades_check(data_dir: Path) -> dict:
    """The leads on 2005-2015, once: refused if it has run."""
    path = data_dir / DECADES_CHECK_FILE
    if path.exists():
        raise SystemExit(f"The decades' check has run ({path}): it's never run again.")
    rows = daily_rows(data_dir, *DECADES_CHECK)
    found = {"span": [d.isoformat() for d in DECADES_CHECK], "days": len(rows),
             "bar": 0.05 / len(LEADS), "leads": judge_leads(rows),
             "ran_at": datetime.now().isoformat()}  # fmt: skip
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1))
    return found


# --- deeper looks, each a description (docs/MARKET-FACTORS.md) ---


def _mean_up(values: list[float]) -> dict:
    v = np.array([x for x in values if x is not None and np.isfinite(x)], float)
    if len(v) < 5:
        return {"days": len(v)}
    se = v.std(ddof=1) / np.sqrt(len(v))
    return {"days": len(v), "mean": round(float(v.mean()), 5), "t": round(float(v.mean() / se), 2)
            if se else None, "up": round(float(np.mean(v > 0)), 3)}  # fmt: skip


def pin_study(rows: list[dict]) -> dict:
    """Whether SPY is drawn to the same-day strike with the most open interest near its open: from
    each checkpoint, the pull toward that strike against the rest of the day, beside yesterday's
    (expired, so pulling nothing) as the stand-in."""
    out = {}
    prev = None
    pairs: dict[str, list] = defaultdict(list)
    for r in rows:
        if prev is not None and "meta_pin" in r and "meta_pin" in prev:
            for t in ("12:00", "14:00", "15:30"):
                p_t = r["meta_prices"].get(t)
                if p_t:
                    u, c = r["meta_usual"], r["meta_close"]
                    pairs[t].append(((r["meta_pin"] - p_t) / u, (prev["meta_pin"] - p_t) / u,
                                     (c - p_t) / u, r["opex"]))  # fmt: skip
        prev = r
    for t, got in pairs.items():
        pull, fake, rest, opex = (list(x) for x in zip(*got, strict=True))
        near = [i for i in range(len(pull)) if abs(pull[i]) <= 0.5]
        out[t] = {"days": len(got), "pin": rho(pull, rest), "yesterdays": rho(fake, rest),
                  "pin_near": rho([pull[i] for i in near], [rest[i] for i in near]),
                  "pin_opex": rho([p for p, o in zip(pull, opex, strict=True) if o],
                                  [x for x, o in zip(rest, opex, strict=True) if o])}  # fmt: skip
    return out


def closing_study(rows: list[dict]) -> dict:
    """The last half hour (3:30 to 4:00) against the day's move by 3:30, in all, at the month's
    and quarter's end and on expiry days (closing orders, index rebalancing)."""
    out = {"all": rho([r.get("move_1530") for r in rows], [r.get("out_rest_1530") for r in rows])}
    for name in ("last_day_of_month", "quarter_end", "opex", "quad_witching"):
        sub = [r for r in rows if r.get(name)]
        out[name] = {"follows": _mean_up([r.get("out_cont_1530") for r in sub]),
                     "up": _mean_up([r.get("out_rest_1530") for r in sub])}  # fmt: skip
    out["every"] = {"follows": _mean_up([r.get("out_cont_1530") for r in rows]),
                    "up": _mean_up([r.get("out_rest_1530") for r in rows])}  # fmt: skip
    return out


def stock_bond(data_dir: Path, first: date, last: date, window: int = 60) -> dict:
    """How the S&P 500 and the 10-year yield moved together, day by day: the share of days with
    the yield up 5 basis points or more that stocks fell, by whether the last `window` days'
    correlation was positive (yields up with stocks: growth news) or negative (yields up, stocks
    down: rate fears), and how well one window's correlation tells the next one's."""
    spx = _cboe(data_dir / SPX, "SPX")
    ys = _treasury(data_dir)
    days = [d for d in sorted(spx) if first <= d <= last and d in ys and "y10" in ys[d]]
    r = np.array([spx[days[i]] / spx[days[i - 1]] - 1 for i in range(1, len(days))])
    dy = np.array([ys[days[i]]["y10"] - ys[days[i - 1]]["y10"] for i in range(1, len(days))])
    groups: dict[str, list] = {"positive": [], "negative": []}
    now, after = [], []
    for i in range(window, len(r)):
        c = float(np.corrcoef(r[i - window : i], dy[i - window : i])[0, 1])
        if dy[i] >= 0.05:
            groups["positive" if c > 0 else "negative"].append(r[i])
        if i + window <= len(r) and i % window == 0:
            now.append(c)
            after.append(float(np.corrcoef(r[i : i + window], dy[i : i + window])[0, 1]))
    out = {"days": len(r), "positive_share": None}
    for k, v in groups.items():
        a = np.array(v, float)
        out[f"yields_up_{k}"] = {"days": len(v),
                                 "stocks_down": round(float(np.mean(a < 0)), 3) if v else None,
                                 "mean": round(float(np.mean(a)), 5) if v else None}  # fmt: skip
    out["next_window"] = rho(now, after, lags=1)
    out["corr_all"] = round(float(np.corrcoef(r, dy)[0, 1]), 3)
    return out


def after_fact(
    rows: list[dict], fact: str, test, outcomes=("out_ret", "out_5d", "out_20d")
) -> dict:
    """The days `test(row[fact])` is true, and every day, by each outcome."""
    sub = [r for r in rows if r.get(fact) is not None and test(r[fact])]
    return {o: {"these": _mean_up([r.get(o) for r in sub]),
                "every": _mean_up([r.get(o) for r in rows])}
            for o in outcomes}  # fmt: skip


def framework(rows: list[dict], at: str = "1030") -> dict:
    """The owner's three-part check (a catalyst, the price confirming, participation) at `at`:
    the share of days the close kept going the morning's way when all three were there, when
    some were, and when none were."""
    groups: dict[int, list] = defaultdict(list)
    for r in rows:
        if f"out_beyond_{at}" not in r:
            continue
        catalyst = bool(r.get("releases_high_today") or r.get("fed_today") or r.get("cpi")
                        or r.get("jobs"))  # fmt: skip
        confirmed = bool(r.get(f"vwap_{at}", 0) > 0 and r.get(f"opening_range_{at}") == 1
                         and r.get(f"higher_{at}", 0) > 0)  # fmt: skip
        joined = bool(
            r.get(f"breadth_way_{at}", -1) > 0 and r.get(f"rel_volume_so_far_{at}", 0) > 1
        )
        groups[catalyst + confirmed + joined].append(r)
    return {str(k): {"days": len(v),
                     "kept_going": round(float(np.mean([r[f"out_beyond_{at}"] for r in v])), 3),
                     "rest": _mean_up([r[f"out_cont_{at}"] for r in v])}
            for k, v in sorted(groups.items())}  # fmt: skip


def order_flow(data_dir: Path) -> dict:
    """SPY's recorded buy and sell volume (data/flow/, estimated from each trade against the
    quote, from 2026-09-30) by the minute against SPY's move in that minute and after it: the
    seconds-to-minutes factor of the owner's list. Few days: a description only."""
    from spy0dte.models import ET

    now, nxt, five, five_next, days_ = [], [], [], [], 0
    for path in sorted((data_dir / "flow").glob("*.csv")):
        day = date.fromisoformat(path.stem)
        bars = {b[0]: b[4] for b in _minutes(data_dir, "SPY", day)}
        if len(bars) < 300:
            continue
        net: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0])
        with path.open() as f:
            for r in csv.DictReader(f):
                t = datetime.fromisoformat(r["start"]).astimezone(ET)
                m = (t.hour - 9) * 60 + t.minute - 30
                if 0 <= m < 390:
                    net[m][0] += float(r["buy_volume"])
                    net[m][1] += float(r["sell_volume"])
        days_ += 1
        tilt = {m: (b - s) / (b + s) for m, (b, s) in net.items() if b + s > 0}
        for m in range(6, 384):
            if all(k in bars for k in (m - 1, m, m + 1, m + 5)) and m in tilt:
                now.append((tilt[m], bars[m] / bars[m - 1] - 1))
                nxt.append((tilt[m], bars[m + 1] / bars[m] - 1))
            if all(k in tilt for k in range(m - 4, m + 1)) and m + 5 in bars and m in bars:
                five.append((float(np.mean([tilt[k] for k in range(m - 4, m + 1)])),
                             bars[m] / bars[m - 5] - 1 if m - 5 in bars else np.nan))  # fmt: skip
                five_next.append((five[-1][0], bars[m + 5] / bars[m] - 1))

    def r(pairs):
        return rho([a for a, _ in pairs], [b for _, b in pairs], lags=5)

    return {"days": days_, "same_minute": r(now), "next_minute": r(nxt),
            "last_5_with_their_move": r(five), "last_5_then_next_5": r(five_next)}  # fmt: skip


STUDY_FILE = Path("research") / "factors.json"
CONDITIONS = (  # (a name, a fact, the test): the decades' and recent days' conditions described
    ("VIX up 20%+ the day before", "vix_spike", lambda v: v == 1),
    ("VIX 30 or more", "vix", lambda v: v >= 30), ("VIX under 13", "vix", lambda v: v < 13),
    ("VIX3M under VIX (fear peaking)", "vix3m_vs_vix", lambda v: v < 1),
    ("10%+ below the year's high", "drawdown", lambda v: v <= -0.10),
    ("within 1% of the year's high", "drawdown", lambda v: v >= -0.01),
    ("below the 200-day average", "vs_ma200", lambda v: v < 0),
    ("5+ down days in a row", "streak", lambda v: v <= -5),
    ("5+ up days in a row", "streak", lambda v: v >= 5),
    ("a 2%+ fall the day before", "ret_1d", lambda v: v <= -0.02),
    ("a 2%+ rise the day before", "ret_1d", lambda v: v >= 0.02),
    ("a Fed decision day", "fed_today", lambda v: v == 1),
    ("the day after a Fed decision", "fed_yesterday", lambda v: v == 1),
    ("the Fed raising (in the last year)", "fed_cycle", lambda v: v == 1),
    ("the Fed cutting (in the last year)", "fed_cycle", lambda v: v == -1),
    ("the Fed still a year or more", "fed_cycle", lambda v: v == 0),
    ("the curve inverted (10-year under 2-year)", "curve_10_2", lambda v: v < 0),
    ("inflation over 4%", "cpi_yoy", lambda v: v > 0.04),
    ("unemployment rising (the Sahm rule's 0.5)", "unemployment_rise", lambda v: v >= 0.5),
    ("the month's first trading day", "first_day_of_month", lambda v: v == 1),
    ("the turn of the month", "turn_of_month", lambda v: v == 1),
    ("monthly expiry day", "opex", lambda v: v == 1),
    ("the day before a holiday", "before_holiday", lambda v: v == 1),
    ("September", "september", lambda v: v == 1),
    ("Christmas to January 3", "santa", lambda v: v == 1),
    ("earnings season", "earnings_season", lambda v: v == 1),
    ("Monday", "weekday", lambda v: v == 0), ("Friday", "weekday", lambda v: v == 4),
)  # fmt: skip


def conditions(rows: list[dict]) -> dict:
    out = {"every day": after_fact(rows, "day", lambda v: True, ("out_ret", "out_20d", "out_size"))}
    for name, fact, test in CONDITIONS:
        out[name] = after_fact(rows, fact, test, ("out_ret", "out_20d", "out_size"))
    return {k: {o: v[o]["these"] for o in v} for k, v in out.items()}


def study(data_dir: Path, log=print) -> dict:
    """Everything described, kept in `STUDY_FILE`: the decades' explore and every condition in
    each span, the recent days by stage, and the deeper looks."""
    spans = {"2020-2026": THETA_YEARS, "2020-2022": (THETA_YEARS[0], date(2022, 12, 31)),
             "2023-2026": (date(2023, 1, 1), THETA_YEARS[1])}  # fmt: skip
    daily = {k: daily_rows(data_dir, *v) for k, v in spans.items()}
    recent = recent_rows(data_dir, log=log)
    found = {"made": datetime.now().isoformat(), "span": [d.isoformat() for d in THETA_YEARS],
             "daily": measure(daily["2020-2026"], facts_in(daily["2020-2026"]),
                              list(DAILY_OUTCOMES)),
             "conditions": {k: conditions(v) for k, v in daily.items()},
             "recent": measure_recent(recent),
             "pin": pin_study(recent), "closing": closing_study(recent),
             "framework": {t: framework([r for r in recent if r["day"] >= "2023"], t)
                           for t in ("1030", "1100")},  # the releases' facts begin in 2023
             "stock_bond": {k: stock_bond(data_dir, *v) for k, v in spans.items()},
             "order_flow": order_flow(data_dir), "long_run": long_run(data_dir)}  # fmt: skip
    check = data_dir / DECADES_CHECK_FILE
    if check.exists():
        found["decades_check"] = json.loads(check.read_text())
    path = data_dir / STUDY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, default=float))
    return found


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--fetch", action="store_true", help="the decades' free data")
    parser.add_argument("--check", action="store_true", help="the leads' one check, 2005-2015")
    args = parser.parse_args()
    if args.fetch:
        fetch(args.data)
    elif args.check:
        found = decades_check(args.data)
        print(json.dumps(found["leads"], indent=1, default=float))
    else:
        found = study(args.data)
        print(f"kept {args.data / STUDY_FILE}: {len(found['recent'])} recent stages")


SHILLER = FOLDER / "shiller" / "monthly.csv"  # Robert Shiller's free data (Yale), as CSV
LONG_RUN = (1881, 2015)  # years: 2016 on kept apart, as the daily study's
SHILLER_COLUMNS = ("Price.1", "Earnings", "CAPE", "Yield", "Rate GS10", "CPI", "Price")
EARNINGS_LAG = 3  # months: a quarter's earnings are known about this long after it ends


def long_run(data_dir: Path) -> dict:
    """Months to years (the owner's list's longest frame), from Shiller's monthly S&P 500 since
    1871: valuation (CAPE, its excess yield over real bonds), earnings growth (known a quarter
    late), the 10-year rate, inflation and the trend, against the next 12 months' and 10 years'
    real total return, all of 1881-2015 and each half."""
    path = data_dir / SHILLER
    if not path.exists():
        return {}
    rows = []
    with path.open() as f:
        for r in csv.DictReader(f):
            try:
                year, frac = r["Date"].split(".")
                month = int(frac.ljust(2, "0"))
                rows.append({"year": int(year), "month": month,
                             **{k: float(r[k]) if r[k] not in ("", "NA") else np.nan
                                for k in SHILLER_COLUMNS}})  # fmt: skip
            except (ValueError, KeyError):
                continue
    tr = np.array([r["Price.1"] for r in rows])
    real = np.array([r["Price"] for r in rows])
    earn = np.array([r["Earnings"] for r in rows])
    cpi = np.array([r["CPI"] for r in rows])
    table = []
    for i, r in enumerate(rows):
        if not LONG_RUN[0] <= r["year"] <= LONG_RUN[1] or i < 24:
            continue
        e_now, e_then = earn[i - EARNINGS_LAG], earn[i - EARNINGS_LAG - 12]
        row = {"cape": r["CAPE"], "excess_cape_yield": r["Yield"], "rate_10y": r["Rate GS10"],
               "earnings_growth": e_now / e_then - 1 if e_then > 0 else np.nan,
               "inflation": cpi[i] / cpi[i - 12] - 1, "trend_12m": real[i] / real[i - 12] - 1,
               "above_10m_average": real[i] / np.mean(real[i - 9 : i + 1]) - 1}  # fmt: skip
        if i + 12 < len(rows) and np.isfinite(tr[i + 12]):
            row["out_12m"] = tr[i + 12] / tr[i] - 1
        if i + 120 < len(rows) and np.isfinite(tr[i + 120]):
            row["out_10y"] = (tr[i + 120] / tr[i]) ** 0.1 - 1
        table.append(row)
    half = len(table) // 2
    out = {"months": len(table)}
    for fact in ("cape", "excess_cape_yield", "earnings_growth", "rate_10y", "inflation",
                 "trend_12m", "above_10m_average"):  # fmt: skip
        found = {}
        for outcome, lags in (("out_12m", 24), ("out_10y", 240)):
            x, y = [t.get(fact) for t in table], [t.get(outcome) for t in table]
            found[outcome] = rho(x, y, lags) | {
                "halves": [rho(x[:half], y[:half], lags).get("rho"),
                           rho(x[half:], y[half:], lags).get("rho")]}  # fmt: skip
        found["fifths"] = fifths([t.get(fact) for t in table],
                                 {"out_12m": [t.get("out_12m") for t in table],
                                  "out_10y": [t.get("out_10y") for t in table]})  # fmt: skip
        out[fact] = found
    return out


if __name__ == "__main__":
    main()
