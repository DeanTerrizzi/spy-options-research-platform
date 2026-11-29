"""Does the order book tell SPY's next move? (docs/ORDER-BOOK.md, its plan written first;
2026-11-28, the owner's "yes" to testing Level 2.)

SPY's book on NYSE Arca, one row a second (databento_book.py's summaries, 2026-05-15 to
2026-11-20). At the end of every minute from 9:45 to 3:30, five readings from the 5 minutes before
it only, each signed so plus means buyers (`readings`): the imbalance at the best prices and over
ten levels, the largest resting orders each side, orders pulled, and who traded in a hurry. Each
is set against SPY's midpoint move over the next 5, 15 and 30 minutes, from one second after the
reading (`moves`). That's 15 tests, judged by each day's rank correlation (`day_rhos`), the days'
average against zero (`judge`). It explores on `EXPLORE` and checks finalists once on `CHECK`
(refused once run), both at 0.05 / 15 and the same sign. It only measures.

    uv run python -m spy0dte.order_book --explore | --check
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import date
from pathlib import Path

import numpy as np
from scipy.stats import spearmanr

from spy0dte.databento_book import DATASET, FOLDER

LEVELS = 10
WINDOW = 300  # seconds a reading looks back
FIRST, LAST = 15 * 60, 360 * 60  # 9:45 and 3:30, in seconds after 9:30
SESSION = 390 * 60
HORIZONS = (5, 15, 30)  # minutes
READINGS = ("top", "depth", "walls", "pulled", "hurry")
TRIED = len(READINGS) * len(HORIZONS)
ALPHA = 0.05
EXPLORE = (date(2026, 5, 15), date(2026, 8, 31))
CHECK = (date(2026, 9, 1), date(2026, 11, 20))
OUT = Path("research") / "order-book"
EXPLORE_FILE, CHECK_FILE = OUT / "explore.json", OUT / "check.json"


def _ratio(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    total = a + b
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(total > 0, (a - b) / total, np.nan)


def session_seconds(z, open_epoch: int) -> dict[str, np.ndarray]:
    """A day's rows laid on every second of the session: the book carried forward from the
    last change, the trades, offers and cancels zero where none came."""
    at = (np.asarray(z["second"], dtype=np.int64) - open_epoch).astype(int)
    keep = (at >= 0) & (at < SESSION)
    at = at[keep]
    out = {}
    for name in z.files:
        if name == "second":
            continue
        column = np.asarray(z[name])[keep]
        if name.startswith(("traded_", "added_", "cancelled_", "changes")):
            full = np.zeros(SESSION)
            full[at] = column
        else:
            full = np.full(SESSION, np.nan)
            full[at] = column
            filled = np.maximum.accumulate(np.where(~np.isnan(full), np.arange(SESSION), 0))
            full = full[filled]
            full[: at.min() if len(at) else SESSION] = np.nan
        out[name] = full
    bid, ask = out["bid_px_00"], out["ask_px_00"]
    good = (bid > 0) & (ask > bid) & (ask < bid * 1.01)
    out["mid"] = np.where(good, (bid + ask) / 2, np.nan)
    return out


def _window_mean(x: np.ndarray, ends: np.ndarray) -> np.ndarray:
    c = np.concatenate([[0.0], np.nancumsum(x)])
    n = np.concatenate([[0], np.cumsum(~np.isnan(x))])
    total, count = c[ends] - c[ends - WINDOW], n[ends] - n[ends - WINDOW]
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(count > 0, total / count, np.nan)


def _window_sum(x: np.ndarray, ends: np.ndarray) -> np.ndarray:
    c = np.concatenate([[0.0], np.cumsum(np.nan_to_num(x))])
    return c[ends] - c[ends - WINDOW]


def readings(s: dict[str, np.ndarray], ends: np.ndarray | None = None
             ) -> tuple[np.ndarray, dict[str, np.ndarray]]:  # fmt: skip
    """The minute ends 9:45 to 3:30 (seconds after 9:30), or the `ends` given, and each reading
    there, from the WINDOW seconds before each end only."""
    ends = np.arange(FIRST, LAST + 1, 60) if ends is None else ends
    bids = np.stack([s[f"bid_sz_{k:02d}"] for k in range(LEVELS)])
    asks = np.stack([s[f"ask_sz_{k:02d}"] for k in range(LEVELS)])
    top = _ratio(s["bid_sz_00"], s["ask_sz_00"])
    depth = _ratio(np.nansum(bids, axis=0), np.nansum(asks, axis=0))
    walls = _ratio(np.nanmax(bids, axis=0), np.nanmax(asks, axis=0))
    return ends, {
        "top": _window_mean(top, ends),
        "depth": _window_mean(depth, ends),
        "walls": _window_mean(walls, ends),
        "pulled": _ratio(
            _window_sum(s["cancelled_ask"], ends), _window_sum(s["cancelled_bid"], ends)
        ),  # fmt: skip
        "hurry": _ratio(_window_sum(s["traded_bid"], ends), _window_sum(s["traded_ask"], ends)),
    }


def moves(mid: np.ndarray, ends: np.ndarray, minutes: int) -> np.ndarray:
    """SPY's midpoint move over the next `minutes`, from one second after each end."""
    start, stop = ends + 1, ends + 1 + minutes * 60
    out = np.full(len(ends), np.nan)
    inside = stop < SESSION
    out[inside] = mid[stop[inside]] - mid[start[inside]]
    return out


def day_rhos(s: dict[str, np.ndarray]) -> dict[str, float]:
    """Each (reading, horizon)'s rank correlation over one day's minutes."""
    ends, read = readings(s)
    out = {}
    for h in HORIZONS:
        move = moves(s["mid"], ends, h)
        for name, value in read.items():
            ok = ~np.isnan(value) & ~np.isnan(move)
            if ok.sum() >= 30 and np.ptp(value[ok]) > 0 and np.ptp(move[ok]) > 0:
                out[f"{name}_{h}"] = float(spearmanr(value[ok], move[ok]).statistic)
    return out


def judge(per_day: dict[str, dict[str, float]]) -> list[dict]:
    """Each test: the days' average rho against zero, its p, and whether it's a finalist."""
    out = []
    for name in READINGS:
        for h in HORIZONS:
            key = f"{name}_{h}"
            r = np.array([d[key] for d in per_day.values() if key in d])
            if len(r) < 10:
                out.append({"test": key, "days": len(r), "p": 1.0, "finalist": False})
                continue
            mean, se = float(r.mean()), float(r.std(ddof=1) / math.sqrt(len(r)))
            z = mean / se if se else 0.0
            p = math.erfc(abs(z) / math.sqrt(2))
            out.append({"test": key, "days": len(r), "mean_rho": round(mean, 4),
                        "z": round(z, 2), "p": p, "up_days": round(float((r > 0).mean()), 3),
                        "finalist": p < ALPHA / TRIED})  # fmt: skip
    return out


def per_day(data_dir: Path, span: tuple[date, date]) -> dict[str, dict[str, float]]:
    from datetime import datetime, time

    from spy0dte.models import ET

    out = {}
    for path in sorted((data_dir / FOLDER / DATASET / "book-1s").glob("*.npz")):
        day = date.fromisoformat(path.stem)
        if not span[0] <= day <= span[1]:
            continue
        opened = int(datetime.combine(day, time(9, 30), tzinfo=ET).timestamp())
        out[str(day)] = day_rhos(session_seconds(np.load(path), opened))
    return out


def _save(path: Path, result: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1))


def explore(data_dir: Path) -> dict:
    days = per_day(data_dir, EXPLORE)
    result = {"days": len(days), "bar": ALPHA / TRIED, "tests": judge(days)}
    _save(data_dir / EXPLORE_FILE, result)
    return result


def check(data_dir: Path) -> dict:
    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run already ({path}): it's never run again.")
    explored = json.loads((data_dir / EXPLORE_FILE).read_text())
    finalists = {t["test"]: t for t in explored["tests"] if t["finalist"]}
    days = per_day(data_dir, CHECK) if finalists else {}
    checked = []
    for t in judge(days) if finalists else []:
        if (was := finalists.get(t["test"])) is not None:
            same = np.sign(t.get("mean_rho", 0)) == np.sign(was["mean_rho"])
            checked.append(t | {"explored": was, "passed": bool(t["finalist"] and same)})
    result = {"days": len(days), "bar": ALPHA / TRIED, "checked": checked,
              "passed": [c["test"] for c in checked if c["passed"]]}  # fmt: skip
    _save(path, result)
    return result


def words(result: dict) -> str:
    rows = result.get("tests") or result.get("checked") or []
    lines = [f"{result['days']} days, bar p < {result['bar']:.4f}"]
    for t in sorted(rows, key=lambda t: t["p"]):
        mark = ""
        if "passed" in t:
            mark = "  passed" if t["passed"] else "  failed"
        elif t.get("finalist"):
            mark = "  FINALIST"
        lines.append(
            f"  {t['test']:<10} rho {t.get('mean_rho', 0):+.4f} up on "
            f"{t.get('up_days', 0):.0%} of {t['days']} days, p {t['p']:.2g}{mark}"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Does the order book tell SPY's next move?")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    print(words(check(args.data) if args.check else explore(args.data)))


if __name__ == "__main__":
    main()
