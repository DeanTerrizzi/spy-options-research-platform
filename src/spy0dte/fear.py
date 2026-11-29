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

    uv run python -m spy0dte.fear --fetch     # SPY, TLT, HYG and IEF's daily candles (Alpaca)
    uv run python -m spy0dte.fear --explore | --check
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


def stock_parts(data_dir: Path) -> pd.DataFrame:
    """Strength and breadth from every listed stock's daily candles."""
    z = np.load(data_dir / STOCKS, allow_pickle=True)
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
    out["volatility"] = v / v.rolling(50).mean() - 1
    out["put_call"] = pc.reindex(spy.index).rolling(5).mean()
    if (data_dir / STOCKS).exists():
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
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    if args.fetch:
        fetch(args.data)
        return
    print(words(check(args.data) if args.check else explore(args.data)))


if __name__ == "__main__":
    main()
