"""Tuning the TradingView indicators (docs/TRADINGVIEW-TUNING.md: the owner's 2026-11-09 "optimize
them based on our data we've collected"): each indicator's own settings, the candle size, the
direction, the hours, the option and the R : R exits, searched on the exploring days (2023-2024)
at real option prices (ThetaData's bid and ask by the minute: The One's exploring arrays,
indicator_search.load). Each indicator's best version is then built as a strategy and checked once
through the bot's own engine. It only measures.

Every indicator is the one indicators.py runs, its settings changed by subclassing. Signals come
on finished candles counted on through the days; an entry buys at the ask of the quote at the
candle's end and sells at the bid; the stop and target are watched on SPY's minutes, the stop first
when both come in one minute; tastytrade's fees on every fill.

    uv run python -m spy0dte.tv_tuning --fidelity    # the tester against the engine's replays
    uv run python -m spy0dte.tv_tuning --search      # every version on the exploring days
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np

from spy0dte import indicator_search as arrays
from spy0dte import indicators as ind
from spy0dte.models import ET, Bar

FOLDER = Path("research") / "tv-tuning"
MINUTES = 390
FLAT = 375  # the quote at 3:45 PM: everything is out by then, as the bot is
CANDLES = (1, 2, 3, 5, 10, 15)
HOURS = {"all": (time(9, 50), time(15, 0)), "morning": (time(9, 50), time(11, 30)),
         "afternoon": (time(13, 0), time(15, 0))}  # fmt: skip
MOSTS = (1, 2, 4)
STRIKES = (0, 1, 2)  # dollars into the money
STOP_SCALES = (0.5, 1.0, 1.5)
TARGETS = (1.0, 1.5, 2.0, 3.0, None)
DIRECTIONS = (1, -1)  # as the indicator means it, or the reverse
MAX_RISK_ATR = 3.0
MIN_TRADES = 100
Z = 1.645  # the cautious end a finalist is chosen by
KEEP = 400  # versions kept for each indicator, best first

# Every version around a signal: (direction, hours, most, strike, stop scale, target), by index.
VERSIONS = list(itertools.product(range(len(DIRECTIONS)), range(len(HOURS)), range(len(MOSTS)),
                                  range(len(STRIKES)), range(len(STOP_SCALES)),
                                  range(len(TARGETS))))  # fmt: skip
V_DIR, V_HOURS, V_MOST, V_STRIKE, V_SCALE, V_TARGET = (
    np.array(c) for c in zip(*VERSIONS, strict=True)
)


@dataclass
class Signal:
    """A finished candle's signal: its day, the index of its last minute, SPY at its close, the
    candles' ATR then, and the choices it offers in order of preference: (key, side, stop). A key
    (a level's id) can be traded once a day; None has no such limit."""

    day: int
    end: int
    spot: float
    atr: float
    choices: list[tuple[int | None, int, float]]


# --- the candles ---


def candles(d: arrays.Days, minutes: int) -> tuple[list[Bar], list[tuple[int, int]]]:
    """Every exploring day's regular-hours candles of `minutes`, in order, and each one's (day,
    the index of its last minute)."""
    bars, where = [], []
    for day, text in enumerate(d.days):
        start = datetime.combine(date.fromisoformat(text), time(9, 30), tzinfo=ET)
        spy = d.spy[day]
        for i in range(0, MINUTES, minutes):
            block = spy[i : i + minutes]
            t = start + timedelta(minutes=i)
            bars.append(Bar("SPY", t, t + timedelta(minutes=minutes), float(block[0, 0]),
                            float(block[:, 1].max()), float(block[:, 2].min()),
                            float(block[-1, 3]), float(block[:, 4].sum())))  # fmt: skip
            where.append((day, i + minutes - 1))
    return bars, where


# --- each indicator's signals, by its settings ---


def demark(bars, where, look_back: int) -> dict[str, list[Signal]]:
    """DeMARK's 9-13 with the setup's look-back changed: each kind of signal, stop at its risk."""
    count = type("Tuned", (ind.ExhaustionCount,), {"LOOK_BACK": look_back})()
    atr = ind.ATR(14)
    out: dict[str, list[Signal]] = {"perfected-9": [], "any-9": [], "sequential-13": [],
                                    "combo-13": []}  # fmt: skip
    for b, (day, end) in zip(bars, where, strict=True):
        a = atr.update(b)
        events = count.update(b)
        if a is None:
            continue
        seen = set()
        for ev in events:
            if ev[0] == "setup":
                kinds = ["any-9"] + (["perfected-9"] if ev[2] else [])
            else:
                kinds = ["sequential-13" if ev[0] == "sequential" else "combo-13"]
            for k in kinds:
                if k not in seen:
                    seen.add(k)
                    out[k].append(Signal(day, end, b.close, a, [(None, ev[1], ev[-1])]))
    return out


def rolling(bars, where, anchor: int, look: int, dominance: float, bands: int) -> dict:
    """Zeiierman's Rolling Candle Profile with its settings changed: its BUY and SELL, stop past
    the lower (higher) of its anchor and the last 5 candles' extreme by a tenth of an ATR."""
    settings = {"ANCHOR": anchor, "LOOK": look, "DOMINANCE": dominance, "MIN_BANDS": bands}
    profile = type("Tuned", (ind.RollingCandleProfile,), settings)()
    atr = ind.ATR(14)
    out: dict[str, list[Signal]] = {"signal": []}
    for b, (day, end) in zip(bars, where, strict=True):
        a = atr.update(b)
        side = profile.update(b)
        if not side or profile.anchor is None or a is None:
            continue
        if side > 0:
            stop = min(profile.anchor, min(profile.hist["low"][-5:])) - 0.1 * a
        else:
            stop = max(profile.anchor, max(profile.hist["high"][-5:])) + 0.1 * a
        out["signal"].append(Signal(day, end, b.close, a, [(None, side, stop)]))
    return out


def levels(bars, where, swing: int, lookback: int, score: float, buffer: float) -> dict:
    """Zeiierman's profile-guided levels with their settings changed, traded as sr-bounce and
    sr-break do: a bounce off an active level (the strongest not yet traded that day) or the
    strongest level broken, stop the break buffer past the level."""
    settings = {"SWING": swing, "LOOKBACK": lookback, "SCORE_MIN": score, "BREAK_ATR": buffer,
                "KEEP": lookback + swing + 10, "ABS_RAD": min(3, swing)}  # fmt: skip
    lv = type("Tuned", (ind.ProfileLevels,), settings)()
    out: dict[str, list[Signal]] = {"bounce": [], "break": []}
    prev = None
    for b, (day, end) in zip(bars, where, strict=True):
        before = {x.id: x.p for x in lv.levels}
        lv.update(b)
        a = lv.atr.value
        if a is not None and prev is not None:
            buf = buffer * a
            bounce = []
            for x in lv.levels:
                if before.get(x.id) != x.p:
                    continue
                if x.supp and prev.close > x.p >= b.low and b.close > x.p:
                    bounce.append((x.sc, x.id, 1, min(b.low, x.p) - buf))
                elif not x.supp and prev.close < x.p <= b.high and b.close < x.p:
                    bounce.append((x.sc, x.id, -1, max(b.high, x.p) + buf))
            if bounce:
                bounce.sort(key=lambda c: -c[0])
                out["bounce"].append(Signal(day, end, b.close, a, [c[1:] for c in bounce]))
            broken = [(x.sc, -1 if x.supp else 1, x.p + buf if x.supp else x.p - buf)
                      for x in lv.broken]  # fmt: skip
            if broken:
                best = max(broken, key=lambda c: c[0])
                out["break"].append(Signal(day, end, b.close, a, [(None, best[1], best[2])]))
        prev = b
    return out


def wyckoff(bars, where, pivot: int, strictness: str, events: bool) -> dict:
    """theUltimator5's Wyckoff with its pivot width and strictness changed: its own entry, and
    (with `events`) every Phase C test, SOS/SOW, LPS/LPSY and Phase E as each is confirmed.
    Stops: a test's or LPS's swing by a tenth of an ATR; an SOS/SOW's or Phase E's range middle."""
    engine = type("Tuned", (ind.Wyckoff,), {"PIVOT_LEN": pivot, "STRICTNESS": strictness})()
    out: dict[str, list[Signal]] = {f"entry-{strictness.lower()}": []}
    if events:
        out.update({"test": [], "strength": [], "lps": [], "phase-e": []})
    for b, (day, end) in zip(bars, where, strict=True):
        engine.update(b)
        a = engine.hist["a"][-1]
        s = engine.s
        if engine.entry is not None:
            side, kind, price = engine.entry
            stop = price if kind == engine.ENTRY_STRENGTH else price - side * 0.1 * a
            out[f"entry-{strictness.lower()}"].append(
                Signal(day, end, b.close, a, [(None, side, stop)])
            )
        if not events:
            continue
        mid = None
        if s.range_high is not None and s.range_low is not None:
            mid = (s.range_high + s.range_low) / 2.0
        found = set(engine.events)
        if found & {"TEST", "CTEST"} and s.outcome and s.test_price is not None:
            stop = s.test_price - s.outcome * 0.1 * a
            out["test"].append(Signal(day, end, b.close, a, [(None, s.outcome, stop)]))
        for name, side in (("SOS", 1), ("SOW", -1)):
            if name in found and mid is not None:
                out["strength"].append(Signal(day, end, b.close, a, [(None, side, mid)]))
                break
        if found & {"LPS", "LPSY"} and s.outcome and s.lps_price is not None:
            stop = s.lps_price - s.outcome * 0.1 * a
            out["lps"].append(Signal(day, end, b.close, a, [(None, s.outcome, stop)]))
        if "E" in found and s.outcome and mid is not None:
            out["phase-e"].append(Signal(day, end, b.close, a, [(None, s.outcome, mid)]))
    return out


def settings_of(indicator: str) -> list[dict]:
    """Every setting the plan tries for `indicator`, without the candle size."""
    if indicator == "demark":
        return [{"look_back": k} for k in (2, 3, 4, 5)]
    if indicator == "rolling":
        return [{"anchor": a, "look": k, "dominance": d, "bands": n}
                for a in (9, 21, 50) for k in (30, 60, 120) for d in (0.15, 0.25, 0.40)
                for n in (5, 7, 9)]  # fmt: skip
    if indicator == "levels":
        return [{"swing": s, "lookback": k, "score": c, "buffer": b}
                for s in (3, 5, 8) for k in (300, 600) for c in (30, 50, 70)
                for b in (0.05, 0.10, 0.25)]  # fmt: skip
    if indicator == "wyckoff":
        return [{"pivot": p, "strictness": s, "events": s == "Standard"}
                for p in (2, 4, 6) for s in ("Conservative", "Standard", "Aggressive")]  # fmt: skip
    raise ValueError(indicator)


RUNNERS = {"demark": demark, "rolling": rolling, "levels": levels, "wyckoff": wyckoff}


# --- what each signal would have made, under every exit ---


class Book:
    """The exploring days' option quotes, the bids carried over gaps once per option."""

    def __init__(self, d: arrays.Days) -> None:
        self.d = d
        self._bids: dict[tuple[int, int, int], np.ndarray] = {}

    def bids(self, day: int, side: int, k: int) -> np.ndarray:
        key = (day, side, k)
        if key not in self._bids:
            raw = self.d.quotes[day, side, k, :, 0].astype(np.float64)
            idx = np.where(~np.isnan(raw), np.arange(len(raw)), 0)
            np.maximum.accumulate(idx, out=idx)
            filled = raw[idx]
            filled[np.isnan(filled)] = 0.0
            self._bids[key] = filled
        return self._bids[key]


def outcomes(book: Book, sig: Signal) -> list[np.ndarray]:
    """For each of the signal's choices: (exit quote, dollars) under every direction, strike, stop
    scale and target, NaN where it can't trade (no room to the stop, a stop over 3 ATRs away, no
    option offered)."""
    d = book.d
    start = sig.end + 1  # the quote at the candle's end
    out = []
    for _, side0, stop0 in sig.choices:
        res = np.full((len(DIRECTIONS), len(STRIKES), len(STOP_SCALES), len(TARGETS), 2), np.nan)
        base = (sig.spot - stop0) * side0
        if base <= 0 or start >= FLAT:
            out.append(res)
            continue
        highs = d.spy[sig.day, start:FLAT, 1]
        lows = d.spy[sig.day, start:FLAT, 2]
        n = len(highs)
        for di, way in enumerate(DIRECTIONS):
            side = side0 * way
            asks = []
            for k_off in STRIKES:
                k = round(sig.spot) - side * k_off - int(d.centres[sig.day]) + arrays.STRIKES
                if not 0 <= k <= 2 * arrays.STRIKES:
                    asks.append(None)
                    continue
                q = 0 if side > 0 else 1
                ask = d.quotes[sig.day, q, k, start, 1]
                asks.append((float(ask), book.bids(sig.day, q, k)) if ask > 0 else None)
            for si, scale in enumerate(STOP_SCALES):
                risk = base * scale
                if risk > MAX_RISK_ATR * sig.atr:
                    continue
                stop = sig.spot - side * risk
                hit = lows <= stop if side > 0 else highs >= stop
                stop_at = int(np.argmax(hit)) if hit.any() else n
                for ti, target in enumerate(TARGETS):
                    reach = n
                    if target is not None:
                        level = sig.spot + side * target * risk
                        got = highs >= level if side > 0 else lows <= level
                        reach = int(np.argmax(got)) if got.any() else n
                    j = stop_at if stop_at <= reach else reach  # the stop first in one minute
                    exit_q = min(start + j + 1, FLAT) if j < n else FLAT
                    for ki, found in enumerate(asks):
                        if found is None:
                            continue
                        ask, bids = found
                        pnl = (bids[exit_q] - ask) * 100 - arrays.OPEN_FEE - arrays.CLOSE_FEE
                        res[di, ki, si, ti] = (exit_q, pnl)
        out.append(res)
    return out


def scan(d: arrays.Days, sigs: list[Signal], results: list[list[np.ndarray]]) -> dict:
    """Every version (VERSIONS) traded through the signals in order, one position at a time:
    each day's dollars, and the trades."""
    n_v, n_days = len(VERSIONS), len(d.days)
    day_pnl = np.zeros((n_v, n_days))
    trades = np.zeros(n_v, dtype=np.int64)
    count = np.zeros(n_v, dtype=np.int64)
    busy = np.full(n_v, -1.0)
    most_v = np.array(MOSTS)[V_MOST]
    windows = [((h0.hour - 9) * 60 + h0.minute - 30, (h1.hour - 9) * 60 + h1.minute - 30)
               for h0, h1 in HOURS.values()]  # fmt: skip
    current, traded, columns = -1, np.zeros((n_v, 0), dtype=bool), {}
    for sig, res in zip(sigs, results, strict=True):
        if sig.day != current:
            current, columns = sig.day, {}
            count[:] = 0
            busy[:] = -1.0
            traded = np.zeros((n_v, 0), dtype=bool)
        end_minute = sig.end + 1  # minutes after 9:30 at the candle's end
        in_hours = np.array([lo <= end_minute <= hi for lo, hi in windows])[V_HOURS]
        free = (count < most_v) & in_hours & (sig.end + 1 > busy)
        if not free.any():
            continue
        chosen = np.full(n_v, -1)
        for c, (key, _, _) in enumerate(sig.choices):
            avail = free & (chosen < 0)
            if key is not None and key in columns:
                avail &= ~traded[:, columns[key]]
            chosen[avail] = c
        for c, (key, _, _) in enumerate(sig.choices):
            idx = np.flatnonzero(chosen == c)
            if not len(idx):
                continue
            got = res[c][V_DIR[idx], V_STRIKE[idx], V_SCALE[idx], V_TARGET[idx]]
            ok = ~np.isnan(got[:, 1])
            idx, got = idx[ok], got[ok]
            if not len(idx):
                continue
            day_pnl[idx, sig.day] += got[:, 1]
            trades[idx] += 1
            count[idx] += 1
            busy[idx] = got[:, 0]
            if key is not None:
                if key not in columns:
                    columns[key] = traded.shape[1]
                    traded = np.hstack([traded, np.zeros((n_v, 1), dtype=bool)])
                traded[idx, columns[key]] = True
    return {"day_pnl": day_pnl, "trades": trades}


def scored(day_pnl: np.ndarray, trades: np.ndarray) -> dict[str, np.ndarray]:
    """Each version's mean day, its cautious end, both halves and total."""
    n = day_pnl.shape[1]
    mean = day_pnl.mean(axis=1)
    sd = day_pnl.std(axis=1, ddof=1)
    half = n // 2
    return {"trades": trades, "mean": mean, "low": mean - Z * sd / math.sqrt(n),
            "first": day_pnl[:, :half].mean(axis=1), "second": day_pnl[:, half:].mean(axis=1),
            "total": day_pnl.sum(axis=1)}  # fmt: skip


def describe(v: int) -> dict:
    di, hi, mi, ki, si, ti = VERSIONS[v]
    return {"direction": "as meant" if DIRECTIONS[di] > 0 else "reversed",
            "hours": list(HOURS)[hi], "most": MOSTS[mi], "strike": STRIKES[ki],
            "stop_scale": STOP_SCALES[si], "target": TARGETS[ti]}  # fmt: skip


# --- the search, one indicator setting and candle size a job ---

_DAYS: dict[str, arrays.Days] = {}


def _days(data_dir: str, name: str) -> arrays.Days:
    if name not in _DAYS:
        _DAYS[name] = arrays.load(Path(data_dir), name)
    return _DAYS[name]


JOB_KEEP = 60  # rows a job hands back, best first: an indicator's best is some job's best


def job(args: tuple) -> dict:
    """One indicator setting on one candle size: every signal kind it gives under every version.
    Counts of the versions that traded, made money and qualify, and the best rows."""
    data_dir, name, indicator, settings, minutes = args
    d = _days(data_dir, name)
    book = Book(d)
    bars, where = candles(d, minutes)
    rows, counts = [], {"versions": 0, "positive": 0, "qualifying": 0}
    for kind, sigs in RUNNERS[indicator](bars, where, **settings).items():
        if not sigs:
            continue
        results = [outcomes(book, s) for s in sigs]
        found = scan(d, sigs, results)
        score = scored(found["day_pnl"], found["trades"])
        traded = score["trades"] > 0
        good = (score["trades"] >= MIN_TRADES) & (score["first"] > 0) & (score["second"] > 0)
        counts["versions"] += int(traded.sum())
        counts["positive"] += int((traded & (score["mean"] > 0)).sum())
        counts["qualifying"] += int(good.sum())
        order = np.lexsort((-score["low"], ~good))  # qualifying first, then the cautious end
        for v in [int(v) for v in order if traded[v]][:JOB_KEEP]:
            rows.append({"indicator": indicator, "settings": settings, "minutes": minutes,
                         "kind": kind, "signals": len(sigs), **describe(v),
                         **{k: round(float(x[v]), 2) for k, x in score.items()}})  # fmt: skip
    return {"indicator": indicator, "counts": counts, "rows": rows}


def jobs(data_dir: Path, name: str, indicators: list[str]) -> Iterator[tuple]:
    for indicator in indicators:
        for settings in settings_of(indicator):
            for minutes in CANDLES:
                yield (str(data_dir), name, indicator, settings, minutes)


def qualifies(row: dict) -> bool:
    return row["trades"] >= MIN_TRADES and row["first"] > 0 and row["second"] > 0


def search(data_dir: Path, indicators: list[str], processes: int = 6, log=print) -> dict:
    """Every version of `indicators` on the exploring days; each indicator's finalist and its best
    versions kept in data/research/tv-tuning/explore-INDICATOR.json."""
    todo = list(jobs(data_dir, "explore", indicators))
    log(f"{len(todo)} jobs ({len(VERSIONS)} versions around each signal kind).")
    kept: dict[str, dict] = {i: {"versions": 0, "positive": 0, "qualifying": 0, "best": []}
                             for i in indicators}  # fmt: skip
    with ProcessPoolExecutor(processes) as pool:
        for k, done in enumerate(pool.map(job, todo, chunksize=1)):
            box = kept[done["indicator"]]
            for key, n in done["counts"].items():
                box[key] += n
            box["best"] += done["rows"]
            for box in kept.values():  # keep the lists short as they grow
                if len(box["best"]) > 4 * KEEP:
                    box["best"].sort(key=lambda r: (not qualifies(r), -r["low"]))
                    del box["best"][KEEP:]
            if (k + 1) % 25 == 0:
                log(f"{k + 1} of {len(todo)} jobs done.")
    out = data_dir / FOLDER
    out.mkdir(parents=True, exist_ok=True)
    for indicator, box in kept.items():
        box["best"].sort(key=lambda r: (not qualifies(r), -r["low"]))
        del box["best"][KEEP:]
        box["finalist"] = box["best"][0] if box["best"] and qualifies(box["best"][0]) else None
        (out / f"explore-{indicator}.json").write_text(json.dumps(box, indent=1))
        log(f"{indicator}: {box['versions']} versions with trades, {box['positive']} made money,"
            f" {box['qualifying']} qualify; finalist {json.dumps(box['finalist'])}")  # fmt: skip
    return kept


# --- the tester against the engine ---

DEFAULTS = {  # each port as it trades: (indicator, settings, kind), on 5-minute candles
    "exhaustion-9": ("demark", {"look_back": 4}, "perfected-9"),
    "exhaustion-13": ("demark", {"look_back": 4}, "sequential-13"),
    "exhaustion-13-strict": ("demark", {"look_back": 4}, "combo-13"),
    "rolling-profile": (
        "rolling",
        {"anchor": 21, "look": 60, "dominance": 0.25, "bands": 7},
        "signal",
    ),
    "sr-bounce": ("levels", {"swing": 5, "lookback": 600, "score": 30, "buffer": 0.10}, "bounce"),
    "sr-break": ("levels", {"swing": 5, "lookback": 600, "score": 30, "buffer": 0.10}, "break"),
}
READY = time(10, 30)  # the bot's own 5-minute ATR has the day's 14 candles (from 9:20) by then


def fidelity(data_dir: Path, replays: Path, log=print) -> dict:
    """The default ports through the tester (5-minute candles, 2 a day, the nearest strike, 2 : 1,
    entries from when the bot's own ATR is ready to 3:00 PM) against their real-price replays
    through the engine on the exploring days (`replays`: the replays' per-trade JSON)."""
    d = _days(str(data_dir), "explore")
    book = Book(d)
    bars, where = candles(d, 5)
    engine = json.loads(replays.read_text())
    v = VERSIONS.index((0, 0, 1, 0, 1, 2))  # as meant, all day, 2 a day, nearest, 1R, 2R
    ready = (READY.hour - 9) * 60 + READY.minute - 30
    out = {}
    cache: dict = {}
    for name, (indicator, settings, kind) in DEFAULTS.items():
        key = (indicator, json.dumps(settings))
        if key not in cache:
            cache[key] = RUNNERS[indicator](bars, where, **settings)
        sigs = [s for s in cache[key][kind] if s.end + 1 >= ready]
        found = scan(d, sigs, [outcomes(book, s) for s in sigs])
        tester = found["day_pnl"][v]
        trades = int(found["trades"][v])
        days = set(d.days)
        theirs = [t["pnl"] for day, r in engine.items() if day in days and r
                  for t in r.get(name, [])]  # fmt: skip
        mine = round(float(tester.sum()) / max(trades, 1), 2)
        out[name] = {"tester": {"trades": trades, "mean": mine},
                     "engine": {"trades": len(theirs),
                                "mean": round(sum(theirs) / max(len(theirs), 1), 2)}}  # fmt: skip
        log(f"{name}: tester {out[name]['tester']}, engine {out[name]['engine']}")
    path = data_dir / FOLDER / "fidelity.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--fidelity", type=Path, help="the engine's replays (per-trade JSON)")
    parser.add_argument("--search", nargs="*", help="indicators (default: all four)")
    parser.add_argument("--processes", type=int, default=6)
    args = parser.parse_args()
    say = lambda s: print(s, flush=True)  # noqa: E731
    if args.fidelity:
        fidelity(args.data, args.fidelity, log=say)
    if args.search is not None:
        search(args.data, args.search or list(RUNNERS), args.processes, log=say)


if __name__ == "__main__":
    main()
