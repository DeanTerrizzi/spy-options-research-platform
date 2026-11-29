"""Fear in the market (docs/FEAR.md, its plan written first; 2026-11-28, the owner: "research on the
fear in the market and backtesting based on it").

The fear gauge (`gauge`): a daily 0 (extreme fear) to 100 (extreme greed), built as CNN's Fear &
Greed Index is described, from seven parts each worked out at a close from that day and the days
before only (`parts`): SPY against its 125-day average, stocks at 52-week closing highs minus lows,
20 days of rising against falling volume, the 5-day put/call ratio, VIX against its 50-day average,
SPY against long Treasuries over 20 days, and junk bonds against 7-10 year Treasuries over 20 days.
Each part is scored by where today ranks among the 252 trading days to today (fear parts turned
round), and the gauge is their average (at least five). CNN's bands: under 25 extreme fear, under
45 fear. A close's gauge is used for the session after it.

Three questions, each fearful days against the rest (`questions`): did the strategies' calls or
puts go further their way (the minute history's entries), did the strategies and each family make
more or less (once_a_day.py's replay at real prices), and what did SPY do over the next 1, 5 and 20
sessions. Explored on `EXPLORE`, checked once on `CHECK` for finalists only, both at 0.05 /
`tried()` and the same sign. It only measures.

The app's Today page shows the gauge as information (`reading`): the evening step "keep the fear
gauge" (`keep`) fetches the four funds' daily candles again, adds the newest days of every stock's
(`extend_stocks`, its own copy in `STOCK_FILE`, started from the stock-news study's), and keeps the
recent readings (`GAUGE_FILE`). The put/call part ends with ThetaData's file (2026-11-06): the
recorder's own put/call file was never written, so the live gauge has six parts.

    uv run python -m spy0dte.fear --fetch     # SPY, TLT, HYG and IEF's daily candles (Alpaca)
    uv run python -m spy0dte.fear --explore | --check
    uv run python -m spy0dte.fear --keep      # the evening's part, now
"""

from __future__ import annotations

import argparse
import csv
import json
import urllib.parse
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from spy0dte import history

FUNDS = ("SPY", "TLT", "HYG", "IEF")
FETCH_FROM = date(2019, 1, 1)
FOLDER = Path("research") / "fear"
RANK_DAYS = 252
MIN_PARTS = 5
EXTREME_FEAR, FEAR = 25.0, 45.0
BANDS = {"fear": FEAR, "extreme": EXTREME_FEAR}
HORIZONS = (1, 5, 20)
ALPHA = 0.05
EXPLORE = (date(2023, 1, 3), date(2024, 12, 31))
CHECK = (date(2025, 1, 2), date(2026, 11, 20))
STOCKS = Path(history.HISTORY_DIR) / history.ALPACA / "news-stocks" / "daily.npz"
PUT_CALL = Path("research") / "swing-ideas" / "daily.csv"
MIN_PRICE = 5.0
STOCK_FILE = FOLDER / "stocks.npz"  # every stock's closes and volumes, kept up to date
GAUGE_FILE = FOLDER / "gauge.json"
KEEP_DAYS = 130  # recent readings kept for the app
# Each part, and whether a higher value means fear (so its score is turned round).
PARTS = {"momentum": False, "strength": False, "breadth": False, "put_call": True,
         "volatility": True, "safe_haven": False, "junk": False}  # fmt: skip


# --- the data ---


def fetch(data_dir: Path, keys=None, get=None, log=print, today: date | None = None) -> int:
    """SPY, TLT, HYG and IEF's daily candles since `FETCH_FROM`, adjusted for dividends."""
    keys = keys or history.alpaca_keys()
    if keys is None:
        raise SystemExit("No Alpaca keys: run  uv run spy0dte-history --alpaca-keys")
    get = get or history._alpaca_get
    today = today or date.today()
    out = data_dir / FOLDER
    out.mkdir(parents=True, exist_ok=True)
    for symbol in FUNDS:
        rows, token = [], None
        while True:
            query = {"symbols": symbol, "timeframe": "1Day", "start": f"{FETCH_FROM}T00:00:00Z",
                     "end": f"{today}T00:00:00Z", "limit": 10000, "adjustment": "all",
                     "feed": "sip", "sort": "asc"}  # fmt: skip
            if token:
                query["page_token"] = token
            data = get(f"{history.ALPACA_URL}?{urllib.parse.urlencode(query)}", keys)
            for b in (data.get("bars") or {}).get(symbol, []):
                rows.append((b["t"][:10], b["o"], b["h"], b["l"], b["c"], b["v"]))
            token = data.get("next_page_token")
            if not token:
                break
        with open(out / f"{symbol}.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["day", "open", "high", "low", "close", "volume"])
            w.writerows(rows)
        log(f"  {symbol}: {len(rows)} days")
    return len(FUNDS)


def _fund(data_dir: Path, symbol: str) -> pd.Series:
    df = pd.read_csv(data_dir / FOLDER / f"{symbol}.csv", parse_dates=["day"])
    return df.set_index("day")["close"]


def _vix(data_dir: Path) -> pd.Series:
    from spy0dte.swing_ideas import _cboe

    vix = _cboe(data_dir, "VIX")
    return pd.Series({pd.Timestamp(d): v[1] for d, v in vix.items()}).sort_index()


def _put_call(data_dir: Path) -> pd.Series:
    path = data_dir / PUT_CALL
    if not path.exists():
        return pd.Series(dtype=float)
    df = pd.read_csv(path, parse_dates=["day"])
    return df.set_index("day")["put_call"].dropna()


def extend_stocks(data_dir: Path, keys=None, get=None, today: date | None = None,
                  log=print) -> int:  # fmt: skip
    """Add the days since the last kept to every stock's closes and volumes (`STOCK_FILE`,
    started from the stock-news study's file, which stays as it is). Returns the days added."""
    from datetime import time as clock_time
    from datetime import timedelta

    from spy0dte import holidays, in_play

    path = data_dir / STOCK_FILE
    source = path if path.exists() else data_dir / STOCKS
    z = np.load(source, allow_pickle=True)
    symbols = [str(x) for x in z["symbols"]]
    days = [str(d) for d in z["days"]]
    close, volume = z["close"].astype(np.float32), z["volume"].astype(np.float32)
    today = today or date.today()
    first = date.fromisoformat(days[-1]) + timedelta(days=1)
    last = holidays.previous_trading_day(today)
    if first > last:
        if not path.exists():
            _save_stocks(path, symbols, days, close, volume)
        return 0
    keys = in_play._keys(keys)
    found: dict[str, dict[str, tuple[float, float]]] = {}
    start, end = in_play._at(first, clock_time(0)), in_play._at(last, clock_time(23, 59))
    for k in range(0, len(symbols), in_play.DAILY_BATCH):
        query = in_play._query(symbols[k : k + in_play.DAILY_BATCH], "1Day", start, end)
        for page in in_play.bars_pages(query, keys, get):
            for symbol, bars in page.items():
                for b in bars:
                    found.setdefault(str(in_play._day_of(b)), {})[symbol] = (b["c"], b["v"])
    new_days = sorted(d for d in found if d > days[-1] and holidays.is_trading_day(
        date.fromisoformat(d)))  # fmt: skip
    if new_days:
        row = {s_: i for i, s_ in enumerate(symbols)}
        add_c = np.full((len(symbols), len(new_days)), np.nan, dtype=np.float32)
        add_v = np.full((len(symbols), len(new_days)), np.nan, dtype=np.float32)
        for j, d in enumerate(new_days):
            for symbol, (c, v) in found[d].items():
                if symbol in row:
                    add_c[row[symbol], j], add_v[row[symbol], j] = c, v
        close = np.concatenate([close, add_c], axis=1)
        volume = np.concatenate([volume, add_v], axis=1)
        days += new_days
    _save_stocks(path, symbols, days, close, volume)
    log(f"  stocks: {len(new_days)} days added, to {days[-1]}")
    return len(new_days)


def _save_stocks(path: Path, symbols, days, close, volume) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, symbols=np.array(symbols), days=np.array(days), close=close,
                        volume=volume)  # fmt: skip


def stock_parts(data_dir: Path) -> pd.DataFrame:
    """Strength and breadth from every listed stock's daily candles."""
    path = data_dir / STOCK_FILE
    z = np.load(path if path.exists() else data_dir / STOCKS, allow_pickle=True)
    days = pd.to_datetime(z["days"])
    close = pd.DataFrame(z["close"].T.astype(float), index=days)
    volume = pd.DataFrame(z["volume"].T.astype(float), index=days)
    whole = close.notna().rolling(RANK_DAYS, min_periods=RANK_DAYS).sum() == RANK_DAYS
    counted = whole & (close >= MIN_PRICE)
    high = close >= close.rolling(RANK_DAYS, min_periods=RANK_DAYS).max()
    low = close <= close.rolling(RANK_DAYS, min_periods=RANK_DAYS).min()
    n = counted.sum(axis=1)
    strength = ((high & counted).sum(axis=1) - (low & counted).sum(axis=1)) / n.where(n > 0)
    change = close.diff()
    up = volume.where(change > 0, 0.0).sum(axis=1)
    down = volume.where(change < 0, 0.0).sum(axis=1)
    total = volume.where(change.notna(), 0.0).sum(axis=1)
    breadth = (up.rolling(20).sum() - down.rolling(20).sum()) / total.rolling(20).sum()
    return pd.DataFrame({"strength": strength, "breadth": breadth})


def parts(data_dir: Path) -> pd.DataFrame:
    """Each day's seven parts at its close, from that day and the days before only."""
    spy, tlt = _fund(data_dir, "SPY"), _fund(data_dir, "TLT")
    hyg, ief = _fund(data_dir, "HYG"), _fund(data_dir, "IEF")
    vix, pc = _vix(data_dir), _put_call(data_dir)
    out = pd.DataFrame(index=spy.index)
    out["momentum"] = spy / spy.rolling(125).mean() - 1
    out["safe_haven"] = spy.pct_change(20) - tlt.reindex(spy.index).pct_change(20)
    out["junk"] = hyg.reindex(spy.index).pct_change(20) - ief.reindex(spy.index).pct_change(20)
    v = vix.reindex(spy.index)
    if len(v) and np.isnan(v.iloc[-1]):  # Cboe's file can lag a day or two: the bot's own
        from spy0dte.big_days import _recorded_vix  # recording has the close's level

        for day in v.index[-5:]:
            if np.isnan(v[day]) and (level := _recorded_vix(data_dir, day.date())) is not None:
                v[day] = level
    out["volatility"] = v / v.rolling(50).mean() - 1
    out["put_call"] = pc.reindex(spy.index).rolling(5).mean()
    if (data_dir / STOCK_FILE).exists() or (data_dir / STOCKS).exists():
        out = out.join(stock_parts(data_dir), how="left")
    return out[list(PARTS)]


def scores(p: pd.DataFrame) -> pd.DataFrame:
    """Each part's rank among the `RANK_DAYS` to its day, 0 to 100, 0 always fear."""
    out = pd.DataFrame(index=p.index)
    for name, fearful in PARTS.items():
        rank = p[name].rolling(RANK_DAYS, min_periods=RANK_DAYS // 2).rank(pct=True) * 100
        out[name] = 100 - rank if fearful else rank
    return out


def gauge(p: pd.DataFrame) -> pd.Series:
    s = scores(p)
    enough = s.notna().sum(axis=1) >= MIN_PARTS
    return s.mean(axis=1).where(enough)


def band_of(value: float) -> str | None:
    if value is None or np.isnan(value):
        return None
    if value < EXTREME_FEAR:
        return "extreme fear"
    if value < FEAR:
        return "fear"
    if value < 55:
        return "neutral"
    return "greed" if value < 75 else "extreme greed"


# --- the app's reading ---


def keep(data_dir: Path, keys=None, get=None, today: date | None = None, log=print) -> str:
    """The evening's part: the funds and the stocks brought up to date, and the recent
    readings kept for the app."""
    fetch(data_dir, keys=keys, get=get, log=lambda s_: None, today=today)
    added = extend_stocks(data_dir, keys=keys, get=get, today=today, log=lambda s_: None)
    p = parts(data_dir)
    s_ = scores(p)
    g = gauge(p)
    rows = []
    for day in g.dropna().index[-KEEP_DAYS:]:
        rows.append({"day": day.strftime("%Y-%m-%d"), "gauge": round(float(g[day]), 1),
                     "band": band_of(float(g[day])),
                     "scores": {k: None if np.isnan(v) else round(float(v))
                                for k, v in s_.loc[day].items()},
                     "values": {k: None if np.isnan(v) else round(float(v), 5)
                                for k, v in p.loc[day].items()}})  # fmt: skip
    path = data_dir / GAUGE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"made": date.today().isoformat(), "days": rows}))
    if not rows:
        return "no reading yet"
    last = rows[-1]
    return (f"the fear gauge at {last['day']}'s close: {last['gauge']:.0f}, {last['band']} "
            f"({added} stock days added)")  # fmt: skip


def reading(data_dir: Path, day: date) -> dict:
    """What the app shows for a session: the gauge at the last close before it, its parts,
    and the readings before."""
    path = data_dir / GAUGE_FILE
    if not path.exists():
        return {"day": str(day), "latest": None, "history": []}
    kept = json.loads(path.read_text())["days"]
    before = [r for r in kept if r["day"] < str(day)]
    return {"day": str(day), "latest": before[-1] if before else None,
            "history": [{"day": r["day"], "gauge": r["gauge"]} for r in before[-90:]],
            "parts": list(PARTS), "fear_below": FEAR, "extreme_below": EXTREME_FEAR}  # fmt: skip


# --- the questions ---


def _before(g: pd.Series) -> dict[str, float]:
    """Each session's gauge as known before its open: the close before."""
    shifted = g.shift(1)
    return {d.strftime("%Y-%m-%d"): float(v) for d, v in shifted.items() if not np.isnan(v)}


def calls_minus_puts(data_dir: Path) -> dict[str, float]:
    """Each day: the calls' average move their way minus the puts', in SPY's dollars."""
    from spy0dte import edge

    out = {}
    for path in sorted((data_dir / edge.LEARN_DIR).glob("*.npz")):
        z = np.load(path, allow_pickle=False)
        d, m = z["direction"], z["move"].astype(float)
        if (d > 0).sum() >= 5 and (d < 0).sum() >= 5:
            out[path.stem] = float(m[d > 0].mean() - m[d < 0].mean())
    return out


def strategy_days(data_dir: Path) -> tuple[dict[str, float], dict[str, dict[str, float]]]:
    """Each day's total for all the replayed strategies, and for each family."""
    from spy0dte import once_a_day
    from spy0dte.app.server import FAMILIES
    from spy0dte.strategies import STRATEGIES

    family = {}
    for name, make in STRATEGIES.items():
        module = type(make()).__module__
        family[name] = FAMILIES.get(module.rsplit(".", 1)[-1], "Other")
    total, by_family = {}, {}
    for path in sorted((data_dir / once_a_day.DAYS).glob("*.json")):
        d = json.loads(path.read_text())
        names = d["names"]
        sums: dict[str, float] = {}
        for k, _opened, _closed, pnl in d["trades"]:
            fam = family.get(names[k])
            if fam:
                sums[fam] = sums.get(fam, 0.0) + pnl
        total[d["day"]] = float(sum(t[3] for t in d["trades"]))
        for fam in {family[n] for n in names if n in family}:
            by_family.setdefault(fam, {})[d["day"]] = sums.get(fam, 0.0)
    return total, by_family


def spy_ahead(data_dir: Path) -> dict[int, dict[str, float]]:
    """SPY's return over the next 1, 5 and 20 sessions after each close, in percent."""
    spy = _fund(data_dir, "SPY")
    return {h: {d.strftime("%Y-%m-%d"): float(v) for d, v in
                ((spy.shift(-h) / spy - 1) * 100).items() if not np.isnan(v)}
            for h in HORIZONS}  # fmt: skip


def tried(families: int) -> int:
    return 2 + 2 + families + 2 * len(HORIZONS)


def _test(values: dict[str, float], fearful: dict[str, bool], span, by_month=False) -> dict:
    from spy0dte.timeframe_study import compare

    days = [
        d for d in sorted(values) if d in fearful and span[0] <= date.fromisoformat(d) <= span[1]
    ]
    v = np.array([values[d] for d in days])
    f = np.array([fearful[d] for d in days])
    cluster = np.array([d[:7] for d in days]) if by_month else np.arange(len(days))
    return {"days": len(days)} | compare(v, f, cluster)


def questions(data_dir: Path, span: tuple[date, date]) -> list[dict]:
    g = gauge(parts(data_dir))
    before = _before(g)  # for a session: the close before
    at_close = {d.strftime("%Y-%m-%d"): float(v) for d, v in g.items() if not np.isnan(v)}
    out = []
    moves = calls_minus_puts(data_dir)
    total, families = strategy_days(data_dir)
    for band, cut in BANDS.items():
        fearful = {d: v < cut for d, v in before.items()}
        out.append({"question": "calls minus puts", "band": band} | _test(moves, fearful, span))
        out.append({"question": "all strategies", "band": band} | _test(total, fearful, span))
    fearful = {d: v < FEAR for d, v in before.items()}
    for fam in sorted(families):
        out.append({"question": f"family: {fam}", "band": "fear"}
                   | _test(families[fam], fearful, span))  # fmt: skip
    ahead = spy_ahead(data_dir)
    for band, cut in BANDS.items():
        fearful = {d: v < cut for d, v in at_close.items()}
        for h in HORIZONS:
            out.append({"question": f"SPY next {h} days", "band": band}
                       | _test(ahead[h], fearful, span, by_month=h > 1))  # fmt: skip
    n = tried(len(families))
    for t in out:
        t["p"] = round(float(t["p"]), 6)
        t["finalist"] = t["p"] < ALPHA / n
    return out


def explore(data_dir: Path) -> dict:
    found = questions(data_dir, EXPLORE)
    n = tried(sum(t["question"].startswith("family:") for t in found))
    result = {"tried": n, "bar": ALPHA / n, "tests": found}
    (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
    (data_dir / FOLDER / "explore.json").write_text(json.dumps(result, indent=1))
    return result


def check(data_dir: Path) -> dict:
    path = data_dir / FOLDER / "check.json"
    if path.exists():
        raise SystemExit(f"The check has run already ({path}): it's never run again.")
    explored = json.loads((data_dir / FOLDER / "explore.json").read_text())
    finalists = {(t["question"], t["band"]): t for t in explored["tests"] if t["finalist"]}
    checked = []
    if finalists:
        for t in questions(data_dir, CHECK):
            if (was := finalists.get((t["question"], t["band"]))) is None:
                continue
            same = np.sign(t.get("difference", 0)) == np.sign(was["difference"])
            checked.append(t | {"explored": was, "passed": bool(t["finalist"] and same)})
    result = {"tried": explored["tried"], "bar": explored["bar"], "checked": checked,
              "passed": [c for c in checked if c["passed"]]}  # fmt: skip
    path.write_text(json.dumps(result, indent=1))
    return result


def words(result: dict) -> str:
    rows = result.get("tests") or result.get("checked") or []
    lines = [
        f"{len(rows)} {'tests' if 'tests' in result else 'checked'}, bar p < {result['bar']:.5f}"
    ]
    for t in sorted(rows, key=lambda t: t["p"]):
        mark = ("  passed" if t["passed"] else "  failed") if "passed" in t else (
            "  FINALIST" if t["finalist"] else "")  # fmt: skip
        lines.append(
            f"  {t['question']:<34} {t['band']:<8} fearful {t.get('n_flagged', 0):>4} days "
            f"{t.get('flagged_mean', 0):+9.3f} vs {t.get('other_mean', 0):+9.3f}  "
            f"p {t['p']:.2g}{mark}"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Fear in the market.")
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--keep", action="store_true", help="the evening's part, now")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    if args.fetch:
        fetch(args.data)
        return
    if args.keep:
        print(keep(args.data))
        return
    print(words(check(args.data) if args.check else explore(args.data)))


if __name__ == "__main__":
    main()
