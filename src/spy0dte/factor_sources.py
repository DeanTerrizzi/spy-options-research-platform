"""More of the owner's list's data, for the ThetaData years (docs/MARKET-FACTORS.md, 2026-11-08:
"keep searching for data based on all those screenshots ... from the years I mentioned"). All free
and keyless, each from a source that serves automated downloads (CNN's Fear & Greed and AAII's
survey refuse them, and are left alone):

- corporate earnings: each day's reports, their EPS against the forecast (Nasdaq's calendar);
- institutional flows: SPY's shares outstanding each day (State Street's history);
- positioning: asset managers', hedge funds' and dealers' S&P 500 futures (the CFTC, weekly);
- geopolitics: the Geopolitical Risk index (Caldara and Iacoviello), daily;
- policy: the Economic Policy Uncertainty index (Baker, Bloom and Davis), daily;
- inflation expected: the Treasury's real (TIPS) yields, so the breakeven against nominal ones;
- the Fed: every speech, with its time and speaker (the Fed's own list).

Each is used only from when it was known (`facts`). It only describes."""

from __future__ import annotations

import csv
import io
import json
import re
import subprocess
import time as time_module
import zipfile
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

import numpy as np

SOURCES = Path("history") / "sources"
FIRST = date(2019, 10, 1)  # a few months before 2020, for the facts that look back
AGENT = "spy0dte-research"


def _get(url: str, headers: dict | None = None) -> bytes:
    import urllib.request

    request = urllib.request.Request(url, headers={"User-Agent": AGENT} | (headers or {}))
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


# --- corporate earnings (Nasdaq's calendar, a day a request) ---

EARNINGS_URL = "https://api.nasdaq.com/api/calendar/earnings?date={day}"
EARNINGS = SOURCES / "earnings"  # a file a year: no day in a name, so the safe copy passes it by


def _money(text: str | None) -> float | None:
    if not text or text in ("N/A", "--"):
        return None
    neg = "(" in text
    try:
        v = float(re.sub(r"[^\d.]", "", text))
    except ValueError:
        return None
    return -v if neg or text.strip().startswith("-") else v


def fetch_earnings(data_dir: Path, first: date = FIRST, last: date | None = None,
                   get: Callable = _get, pause: float = 0.4, log=print) -> int:  # fmt: skip
    """Every weekday's reports: the time (before the open or after the close), the company, its
    market value, its EPS and the forecast's. Kept a year a file; a day once."""
    last = last or date.today() - timedelta(days=1)
    folder = data_dir / EARNINGS
    folder.mkdir(parents=True, exist_ok=True)
    have = {d for path in folder.glob("*.jsonl") for d in _earnings_days(path)}
    kept, day = 0, first
    while day <= last:
        if day.weekday() < 5 and day.isoformat() not in have:
            body = get(EARNINGS_URL.format(day=day), {"Accept": "application/json"})
            try:
                raw = json.loads(body)
            except ValueError:  # a page instead of data ("Maintenance" for a few days): skipped
                log(f"  earnings: {day} didn't come (not data), skipped")
                day += timedelta(days=1)
                continue
            rows = ((raw.get("data") or {}).get("rows")) or []
            out = [{"time": r.get("time"), "symbol": r.get("symbol"),
                    "cap": _money(r.get("marketCap")), "eps": _money(r.get("eps")),
                    "forecast": _money(r.get("epsForecast"))} for r in rows]  # fmt: skip
            with (folder / f"{day.year}.jsonl").open("a") as f:
                f.write(json.dumps({"day": day.isoformat(), "rows": out}) + "\n")
            kept += 1
            if kept % 100 == 0:
                log(f"  earnings: {kept} days, to {day}")
            time_module.sleep(pause)
        day += timedelta(days=1)
    return kept


def _earnings_days(path: Path) -> list[str]:
    return [json.loads(line)["day"] for line in path.read_text().splitlines() if line.strip()]


def earnings(data_dir: Path) -> dict[str, list[dict]]:
    out = {}
    for path in sorted((data_dir / EARNINGS).glob("*.jsonl")):
        for line in path.read_text().splitlines():
            if line.strip():
                d = json.loads(line)
                out[d["day"]] = d["rows"]
    return out


# --- SPY's shares outstanding (State Street) ---

SPY_NAV_URL = ("https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/etfs/"
               "us/navhist-us-en-spy.xlsx")  # fmt: skip
SPY_NAV = SOURCES / "spy-nav.csv"


def xlsx_rows(raw: bytes) -> list[list[str]]:
    """A workbook's first sheet as rows of text, read without any library beyond Python's own."""
    z = zipfile.ZipFile(io.BytesIO(raw))
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ElementTree.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
    sheet = sorted(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))[0]
    rows = []
    for row in ElementTree.fromstring(z.read(sheet)).iter(f"{{{ns['m']}}}row"):
        cells = {}
        for c in row.findall("m:c", ns):
            col = re.match(r"[A-Z]+", c.get("r"))[0]
            v = c.find("m:v", ns)
            text = "" if v is None else v.text or ""
            if c.get("t") == "s" and text:
                text = shared[int(text)]
            elif c.get("t") == "inlineStr":
                text = "".join(t.text or "" for t in c.iter(f"{{{ns['m']}}}t"))
            cells[col] = text
        width = max((ord(k[-1]) - 64 for k in cells), default=0)
        rows.append([cells.get(chr(65 + i), "") for i in range(width)])
    return rows


def fetch_spy_nav(data_dir: Path, get: Callable = _get) -> int:
    """SPY's daily NAV and shares outstanding since 1993."""
    rows = xlsx_rows(get(SPY_NAV_URL))
    out = []
    for r in rows:
        if len(r) >= 3 and re.match(r"\d{2}-[A-Za-z]{3}-\d{4}", r[0] or ""):
            try:
                out.append((datetime.strptime(r[0], "%d-%b-%Y").date(), float(r[1]), float(r[2])))
            except ValueError:
                continue
    path = data_dir / SPY_NAV
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        f.write("day,nav,shares\n")
        for d, nav, shares in sorted(out):
            f.write(f"{d},{nav},{shares:.0f}\n")
    return len(out)


# --- futures positioning (the CFTC's Traders in Financial Futures, weekly) ---

COT_URL = "https://www.cftc.gov/files/dea/history/fut_fin_txt_{year}.zip"
COT = SOURCES / "cot-es.csv"
ES_CODE = "13874A"  # the CME's E-mini S&P 500
COT_FIELDS = {"open_interest": "Open_Interest_All",
              "dealer_long": "Dealer_Positions_Long_All",
              "dealer_short": "Dealer_Positions_Short_All",
              "asset_long": "Asset_Mgr_Positions_Long_All",
              "asset_short": "Asset_Mgr_Positions_Short_All",
              "lev_long": "Lev_Money_Positions_Long_All",
              "lev_short": "Lev_Money_Positions_Short_All"}  # fmt: skip


def fetch_cot(data_dir: Path, first: int = FIRST.year, last: int | None = None,
              get: Callable = _get) -> int:  # fmt: skip
    """Each week's E-mini S&P 500 positions by trader kind, as of the Tuesday they report."""
    last = last or date.today().year
    found = {}
    for year in range(first, last + 1):
        z = zipfile.ZipFile(io.BytesIO(get(COT_URL.format(year=year))))
        with z.open(z.namelist()[0]) as f:
            for r in csv.DictReader(io.TextIOWrapper(f, encoding="latin-1")):
                if (r.get("CFTC_Contract_Market_Code") or "").strip() != ES_CODE:
                    continue
                day = (r.get("Report_Date_as_YYYY-MM-DD") or "").strip()[:10]
                found[day] = {k: float(r[v]) for k, v in COT_FIELDS.items()}
    path = data_dir / COT
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        f.write("day," + ",".join(COT_FIELDS) + "\n")
        for day in sorted(found):
            f.write(day + "," + ",".join(f"{found[day][k]:.0f}" for k in COT_FIELDS) + "\n")
    return len(found)


# --- the indexes of geopolitical risk and policy uncertainty ---

GPR_URL = "https://www.matteoiacoviello.com/gpr_files/data_gpr_daily_recent.xls"
GPR = SOURCES / "gpr-daily.csv"
EPU_URL = "https://www.policyuncertainty.com/media/All_Daily_Policy_Data.csv"
EPU = SOURCES / "epu-daily.csv"


def fetch_gpr(data_dir: Path, get: Callable = _get) -> int:
    """The daily Geopolitical Risk index (its threats and acts too). It comes only as an old Excel
    file, so it's read once with a reader fetched for that alone (uv's --with), as Shiller's."""
    folder = data_dir / SOURCES
    folder.mkdir(parents=True, exist_ok=True)
    raw = folder / "gpr-daily.xls"
    raw.write_bytes(get(GPR_URL))
    out = data_dir / GPR
    script = ("import pandas as pd, sys; x = pd.read_excel(sys.argv[1]);"
              "x[['date','GPRD','GPRD_ACT','GPRD_THREAT']].dropna(subset=['GPRD'])"
              ".to_csv(sys.argv[2], index=False)")  # fmt: skip
    reader = ["uv", "run", "--no-project", "--with", "xlrd", "--with", "pandas", "python", "-I"]
    subprocess.run([*reader, "-c", script, str(raw), str(out)], check=True, capture_output=True)
    return out.read_text().count("\n") - 1


def fetch_epu(data_dir: Path, get: Callable = _get) -> int:
    raw = get(EPU_URL).decode()
    if not raw.startswith("day,month,year"):
        raise ValueError("the policy uncertainty file didn't come")
    path = data_dir / EPU
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(raw)
    return raw.count("\n") - 1


# --- real yields (the Treasury's TIPS curve) ---

REAL_URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
            "daily-treasury-rates.csv/{year}/all?type=daily_treasury_real_yield_curve"
            "&field_tdr_date_value={year}&page&_format=csv")  # fmt: skip
REAL = SOURCES / "real-yields"


def fetch_real(data_dir: Path, first: int = FIRST.year, last: int | None = None,
               get: Callable = _get) -> int:  # fmt: skip
    last = last or date.today().year
    folder = data_dir / REAL
    folder.mkdir(parents=True, exist_ok=True)
    for year in range(first, last + 1):
        path = folder / f"{year}.csv"
        if path.exists() and year < date.today().year:
            continue
        path.write_bytes(get(REAL_URL.format(year=year)))
    return last - first + 1


# --- the Fed's speeches ---

SPEECHES_URL = "https://www.federalreserve.gov/json/ne-speeches.json"
SPEECHES = SOURCES / "fed-speeches.json"


def fetch_speeches(data_dir: Path, get: Callable = _get) -> int:
    raw = json.loads(get(SPEECHES_URL).decode("utf-8-sig"))
    out = [
        {"at": s.get("d"), "speaker": s.get("s"), "title": s.get("t")} for s in raw if s.get("d")
    ]
    path = data_dir / SPEECHES
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=0))
    return len(out)


# --- Bitcoin, open every hour of every day: risk appetite overnight and over weekends ---

CRYPTO_URL = "https://data.alpaca.markets/v1beta3/crypto/us/bars"
CRYPTO = SOURCES / "btc-hourly.csv"  # Alpaca's, from 2021 (none before)


def fetch_crypto(data_dir: Path, first: date = date(2021, 1, 1), keys=None, get=None) -> int:
    """Bitcoin's hourly closes in dollars, from Alpaca (the owner's keys, never printed)."""
    import urllib.parse

    from spy0dte import day_types as dt
    from spy0dte import history

    keys = keys or history.alpaca_keys()
    get = get or history._alpaca_get
    rows, token = [], None
    while True:
        query = {"symbols": "BTC/USD", "timeframe": "1Hour", "limit": 10000,
                 "start": f"{first}T00:00:00Z"}  # fmt: skip
        if token:
            query["page_token"] = token
        url = CRYPTO_URL + "?" + urllib.parse.urlencode(query)
        raw = dt._ask(url, keys, get)  # waits out "too many requests"
        rows += [(b["t"], b["c"]) for b in raw.get("bars", {}).get("BTC/USD", [])]
        token = raw.get("next_page_token")
        if not token:
            break
    path = data_dir / CRYPTO
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        f.write("hour,close\n")
        for t, c in rows:
            f.write(f"{t},{c}\n")
    return len(rows)


def fetch(data_dir: Path, log=print) -> None:
    log(f"  SPY's shares: {fetch_spy_nav(data_dir)} days")
    log(f"  futures positions: {fetch_cot(data_dir)} weeks")
    log(f"  geopolitical risk: {fetch_gpr(data_dir)} days")
    log(f"  policy uncertainty: {fetch_epu(data_dir)} days")
    log(f"  real yields: {fetch_real(data_dir)} years")
    log(f"  Fed speeches: {fetch_speeches(data_dir)}")
    log(f"  Bitcoin: {fetch_crypto(data_dir)} hours")
    log(f"  earnings: {fetch_earnings(data_dir, log=log)} days fetched")


# --- each day's facts, each from when it was known ---

COT_KNOWN_AFTER = 4  # days: a Tuesday's positions come out the Friday after, at 3:30 PM
BIG_CAP = 200e9  # dollars: a report from a company this large or larger


def _series(rows: list[tuple[date, float]]) -> tuple[list[date], np.ndarray]:
    rows = sorted(rows)
    return [d for d, _ in rows], np.array([v for _, v in rows], float)


def _before(days: list[date], values: np.ndarray, day: date, back: int = 0) -> float | None:
    """The value of the last day before `day` (`back` days earlier)."""
    i = bisect_left(days, day) - 1 - back
    return float(values[i]) if i >= 0 else None


class Sources:
    """Every source loaded once; `facts(day, prev)` gives a day's facts known before its open."""

    def __init__(self, data_dir: Path):
        from spy0dte import factors

        def read(path: Path) -> list[dict]:
            if not path.exists():
                return []
            with path.open() as f:
                return list(csv.DictReader(f))

        nav = read(data_dir / SPY_NAV)
        self.nav_days, self.shares = _series([(date.fromisoformat(r["day"]), float(r["shares"]))
                                              for r in nav])  # fmt: skip
        self.cot = sorted((date.fromisoformat(r["day"]), {k: float(v) for k, v in r.items()
                           if k != "day"}) for r in read(data_dir / COT))  # fmt: skip
        gpr = read(data_dir / GPR)
        columns = (("gpr", "GPRD"), ("gpr_threats", "GPRD_THREAT"), ("gpr_acts", "GPRD_ACT"))
        self.gpr = {
            k: _series([(date.fromisoformat(r["date"][:10]), float(r[col])) for r in gpr if r[col]])
            for k, col in columns
        }
        epu = read(data_dir / EPU)
        self.epu = _series([(date(int(r["year"]), int(r["month"]), int(r["day"])),
                             float(r["daily_policy_index"])) for r in epu])  # fmt: skip
        real = []
        for path in sorted((data_dir / REAL).glob("*.csv")):
            for r in read(path):
                try:
                    real.append(
                        (datetime.strptime(r["Date"], "%m/%d/%Y").date(), float(r["10 YR"]))
                    )
                except (KeyError, ValueError):
                    continue
        self.real = _series(real)
        nominal = factors._treasury(data_dir)
        self.breakeven = _series([(d, nominal[d]["y10"] - v) for d, v in real
                                  if d in nominal and "y10" in nominal[d]])  # fmt: skip
        speeches = (
            json.loads((data_dir / SPEECHES).read_text()) if (data_dir / SPEECHES).exists() else []
        )
        self.speeches: dict[date, list[dict]] = defaultdict(list)
        for s in speeches:
            try:
                at = datetime.strptime(s["at"], "%m/%d/%Y %I:%M:%S %p")
            except ValueError:  # a few older ones have only their day: no time to place them
                at = datetime.strptime(s["at"][:10].strip(), "%m/%d/%Y")
            self.speeches[at.date()].append({"at": at, "speaker": s["speaker"] or "",
                                             "timed": len(s["at"]) > 10})  # fmt: skip
        self.earnings = earnings(data_dir)
        btc = read(data_dir / CRYPTO)

        def end(r: dict) -> datetime:  # an hour's bar is known from its end
            return datetime.fromisoformat(r["hour"].replace("Z", "+00:00")) + timedelta(hours=1)

        self.btc_hours, self.btc = _series([(end(r), float(r["close"])) for r in btc])

    def _btc_at(self, at: datetime) -> float | None:
        """Bitcoin's last hourly close known at `at` (an hour's close from its end)."""
        i = bisect_right(self.btc_hours, at)  # an hour ending at `at` is known at `at`
        if not i or (at - self.btc_hours[i - 1]).total_seconds() >= 7200:
            return None
        return float(self.btc[i - 1])

    def facts(self, day: date, prev: date) -> dict:
        out: dict = {}
        now = _before(self.nav_days, self.shares, day)
        if now:
            for k, name in ((1, "spy_flow_1d"), (5, "spy_flow_5d"), (20, "spy_flow_20d")):
                then = _before(self.nav_days, self.shares, day, k)
                if then:
                    out[name] = now / then - 1  # new shares made (bought in) or redeemed
        i = bisect_left([d for d, _ in self.cot], day - timedelta(days=COT_KNOWN_AFTER - 1)) - 1
        if i >= 4:
            (_, c), (_, c4) = self.cot[i], self.cot[i - 4]
            for kind in ("asset", "lev", "dealer"):
                net = (c[f"{kind}_long"] - c[f"{kind}_short"]) / c["open_interest"]
                net4 = (c4[f"{kind}_long"] - c4[f"{kind}_short"]) / c4["open_interest"]
                out[f"futures_{kind}_net"] = net
                out[f"futures_{kind}_net_change_4w"] = net - net4
        for name, (days, values) in list(self.gpr.items()) + [("epu", self.epu)]:
            v = _before(days, values, day)
            past = [_before(days, values, day, k) for k in range(1, 31)]
            past = [p for p in past if p is not None]
            if v is not None and past:
                out[name] = v
                out[f"{name}_vs_month"] = v / float(np.mean(past)) if np.mean(past) else None
        for name, (days, values) in (("real_10y", self.real), ("breakeven_10y", self.breakeven)):
            v = _before(days, values, day)
            if v is not None:
                out[name] = v
                for k in (5, 20):
                    then = _before(days, values, day, k)
                    if then is not None:
                        out[f"{name}_change_{k}d"] = v - then
        today = self.speeches.get(day, [])
        if self.speeches:
            out["fed_speeches_today"] = len(today)
            out["fed_chair_speaks_today"] = int(
                any(re.match(r"Chair\b", s["speaker"]) for s in today)
            )
            minutes = [s["at"].hour * 60 + s["at"].minute for s in today if s["timed"]]
            out["fed_speaks_in_session"] = int(any(570 <= m < 960 for m in minutes))
            out["fed_speeches_5d"] = sum(len(self.speeches.get(day - timedelta(days=k), []))
                                         for k in range(1, 8))  # fmt: skip
        if self.btc_hours:
            from spy0dte.models import ET

            close = datetime.combine(prev, datetime.min.time().replace(hour=16), ET)
            morning = datetime.combine(day, datetime.min.time().replace(hour=9), ET)
            then, now = self._btc_at(close), self._btc_at(morning)
            day_ago = self._btc_at(morning - timedelta(hours=24))
            if then and now:
                out["btc_overnight"] = now / then - 1  # the weekend too, on a Monday
            if day_ago and now:
                out["btc_24h"] = now / day_ago - 1
        if self.earnings:
            # almost no past report says whether it came before the open or after the close, so
            # all of the day before's count (known by this open either way), and today's only when
            # they say they came before the open
            known = list(self.earnings.get(prev.isoformat(), []))
            known += [
                r for r in self.earnings.get(day.isoformat(), []) if r["time"] == "time-pre-market"
            ]
            told = [r for r in known if r["eps"] is not None and r["forecast"] is not None]
            out["earnings_reports"] = len(known)
            out["earnings_scheduled_today"] = len(self.earnings.get(day.isoformat(), []))
            out["earnings_big_reports"] = sum(1 for r in known if (r["cap"] or 0) >= BIG_CAP)
            out["earnings_cap_reported"] = sum(r["cap"] or 0 for r in known) / 1e12
            if len(told) >= 5:
                out["earnings_beat_share"] = float(
                    np.mean([r["eps"] > r["forecast"] for r in told])
                )
                caps = np.array([r["cap"] or 0 for r in told])
                surprise = np.array([np.clip((r["eps"] - r["forecast"])
                                             / max(abs(r["forecast"]), 0.05), -1, 1)
                                     for r in told])  # fmt: skip
                if caps.sum() > 0:
                    out["earnings_surprise"] = float((caps * surprise).sum() / caps.sum())
        return out
