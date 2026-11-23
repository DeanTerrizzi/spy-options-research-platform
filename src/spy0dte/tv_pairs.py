"""The TradingView indicators, paired (docs/TRADINGVIEW-PAIRS.md: the owner's 2026-11-09 "pair them
with one or two indicators and vary the entry and exit based on strength and weakness in one
direction. then experiment with scalping and intraday trading"): each TradingView signal at its
published settings, filtered by one or two readings of strength or weakness in the trade's
direction, entered at once or on confirmation, and traded as scalps and as day trades, searched on
the exploring days (2023-2024) with tv_tuning's tester (the real option quotes, bought at the ask at
a candle's end, sold at the bid, the stop first within a minute, tastytrade's fees). Each
indicator's best scalp and day trade is then built as a strategy and checked once through the bot's
engine. It only measures.

    uv run python -m spy0dte.tv_pairs --search
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from spy0dte import indicator_search as arrays
from spy0dte import indicators as ind
from spy0dte import tv_tuning as tt

FOLDER = Path("research") / "tv-pairs"
FLAT = tt.FLAT
CANDLES = (1, 3, 5, 15)
INDICATORS = ("demark", "rolling", "levels", "wyckoff")
PUBLISHED = {  # each indicator at its published settings
    "demark": {"look_back": 4},
    "rolling": {"anchor": 21, "look": 60, "dominance": 0.25, "bands": 7},
    "levels": {"swing": 5, "lookback": 600, "score": 30, "buffer": 0.10},
    "wyckoff": {"pivot": 4, "strictness": "Standard", "events": True},
}
KINDS = {"demark": ("perfected-9", "sequential-13", "combo-13"), "rolling": ("signal",),
         "levels": ("bounce", "break"), "wyckoff": ("entry-standard", "events")}  # fmt: skip
EVENTS = ("test", "strength", "lps", "phase-e")  # Wyckoff's events, first of them on a candle

# The readings: (family, state), numbered family * 2 + state.
READINGS = [("adx", "strong with it"), ("adx", "weak"), ("rsi", "with it"),
            ("rsi", "stretched against it"), ("ema", "with it"), ("ema", "against it"),
            ("vwap", "with it"), ("vwap", "against it"), ("macd", "with it"),
            ("macd", "against it"), ("day", "with it"), ("day", "against it"),
            ("chop", "trending"), ("chop", "choppy")]  # fmt: skip
FILTERS: list[tuple[int, ...]] = [()] + [(r,) for r in range(14)] + [
    (2 * a + x, 2 * b + y) for a, b in itertools.combinations(range(7), 2)
    for x in (0, 1) for y in (0, 1)]  # fmt: skip
MEMBERS = np.zeros((len(FILTERS), 14), dtype=np.int32)
for _f, _readings in enumerate(FILTERS):
    MEMBERS[_f, list(_readings)] = 1

ENTRIES = ("at once", "confirmed")
CONFIRM_WITHIN = 3
DIRECTIONS = (1, -1)
HOURS = {"all": (20, 330), "morning": (20, 120)}  # minutes after 9:30 at the candle's end
MOSTS = (1, 3)
STRIKES = (0, 1)
FADES = ("ema", "vwap", "rsi", "macd", "di")
EXITS = ([("scalp", s, t, m) for s in (0.5, 1.0) for t in (0.5, 1.0) for m in (5, 15, 30)]
         + [("rr", s, t, None) for s in (1.0, 1.5) for t in (1.0, 2.0, 3.0, None)]
         + [("fade", s, f, None) for s in (1.0, 1.5) for f in FADES])  # fmt: skip
SCALP_EXITS = 12  # the first 12 are scalps, the rest day trades

VERSIONS = list(itertools.product(range(len(FILTERS)), range(len(ENTRIES)), range(len(DIRECTIONS)),
                                  range(len(HOURS)), range(len(MOSTS)), range(len(STRIKES)),
                                  range(len(EXITS))))  # fmt: skip
V = np.array(VERSIONS, dtype=np.int32)
V_FILTER, V_ENTRY, V_DIR, V_HOURS, V_MOST, V_STRIKE, V_EXIT = V.T
MOST_V = np.array(MOSTS)[V_MOST]
BY_MODE = {(m, d): np.flatnonzero((V_ENTRY == m) & (V_DIR == d))  # noqa: SIM300 (arrays)
           for m in range(len(ENTRIES)) for d in range(len(DIRECTIONS))}  # fmt: skip
KEEP = 300  # rows kept for each indicator and style, best first
JOB_KEEP = 80


# --- the readings, on the same candles ---


def readings(bars) -> dict[str, np.ndarray]:
    """Each candle's ADX and DIs, RSI, EMA (20) and its value 3 candles back, the day's VWAP,
    MACD's histogram and its last value, the day's open and the Choppiness Index (NaN until
    ready)."""
    adx, rsi, ema, vwap = ind.ADX(14), ind.RSI(14), ind.EMA(20), ind.VWAP()
    macd, chop = ind.MACD(), ind.Choppiness(14)
    keys = ("close", "high", "low", "adx", "pdi", "mdi", "rsi", "ema", "ema3", "vwap", "hist",
            "hist1", "open_day", "chop")  # fmt: skip
    out = {k: np.full(len(bars), np.nan) for k in keys}
    emas: list[float] = []
    last_day, day_open, hist_prev = None, None, np.nan
    for c, b in enumerate(bars):
        out["close"][c], out["high"][c], out["low"][c] = b.close, b.high, b.low
        day = b.start.astimezone(tt.ET).date()
        if day != last_day:
            last_day, day_open = day, b.open
        out["open_day"][c] = day_open
        a = adx.update(b)
        if a is not None:
            out["adx"][c], out["pdi"][c], out["mdi"][c] = a
        r = rsi.update(b.close)
        out["rsi"][c] = np.nan if r is None else r
        e = ema.update(b.close)
        emas.append(np.nan if e is None else e)
        out["ema"][c] = emas[-1]
        out["ema3"][c] = emas[-4] if len(emas) >= 4 else np.nan
        w = vwap.update(b)
        out["vwap"][c] = np.nan if w is None else w
        m = macd.update(b.close)
        h = np.nan if m is None else m[2]
        out["hist"][c], out["hist1"][c], hist_prev = h, hist_prev, h
        x = chop.update(b)
        out["chop"][c] = np.nan if x is None else x
    return out


def states(r: dict[str, np.ndarray]) -> np.ndarray:
    """(side: up then down, candle, reading): each reading's state against each side."""
    n = len(r["close"])
    out = np.zeros((2, n, 14), dtype=bool)
    with np.errstate(invalid="ignore"):
        for si, s in enumerate(DIRECTIONS):
            di = (r["pdi"] - r["mdi"]) * s
            out[si, :, 0] = (r["adx"] >= 25) & (di > 0)
            out[si, :, 1] = r["adx"] < 20
            out[si, :, 2] = (r["rsi"] - 50) * s > 0
            out[si, :, 3] = r["rsi"] <= 30 if s > 0 else r["rsi"] >= 70
            out[si, :, 4] = ((r["close"] - r["ema"]) * s > 0) & ((r["ema"] - r["ema3"]) * s > 0)
            out[si, :, 5] = (r["close"] - r["ema"]) * s < 0
            out[si, :, 6] = (r["close"] - r["vwap"]) * s > 0
            out[si, :, 7] = (r["close"] - r["vwap"]) * s < 0
            out[si, :, 8] = (r["hist"] * s > 0) & ((r["hist"] - r["hist1"]) * s > 0)
            out[si, :, 9] = r["hist"] * s < 0
            out[si, :, 10] = (r["close"] - r["open_day"]) * s > 0
            out[si, :, 11] = (r["close"] - r["open_day"]) * s < 0
            out[si, :, 12] = r["chop"] < 50
            out[si, :, 13] = r["chop"] > 61.8
    return out


def turns(r: dict[str, np.ndarray], day_of: np.ndarray) -> np.ndarray:
    """(side, fade, candle): the next candle of the same day on which that reading has turned
    against the side (-1 if none)."""
    n = len(r["close"])
    out = np.full((2, len(FADES), n), -1, dtype=np.int64)
    with np.errstate(invalid="ignore"):
        for si, s in enumerate(DIRECTIONS):
            against = {
                "ema": (r["close"] - r["ema"]) * s < 0,
                "vwap": (r["close"] - r["vwap"]) * s < 0,
                "rsi": (r["rsi"] - 50) * s < 0,
                "macd": r["hist"] * s < 0,
                "di": (r["pdi"] - r["mdi"]) * s < 0,
            }
            for fi, fade in enumerate(FADES):
                flags, nxt = against[fade], -1
                for c in range(n - 1, -1, -1):
                    out[si, fi, c] = nxt if nxt >= 0 and day_of[nxt] == day_of[c] else -1
                    if flags[c]:
                        nxt = c
    return out


# --- each candidate entry, under every strike and exit ---


def outcome(book: tt.Book, day: int, end: int, spot: float, side: int, stop: float, atr: float,
            fade_at: np.ndarray, ends: np.ndarray) -> np.ndarray:  # fmt: skip
    """(strike, exit, (exit quote, dollars)) for an entry at the candle ending at minute `end`;
    NaN where it can't trade. `fade_at[f]` is the candle each fade exit closes on (-1: none)."""
    d = book.d
    res = np.full((len(STRIKES), len(EXITS), 2), np.nan)
    start = end + 1
    base = (spot - stop) * side
    if base <= 0 or start >= FLAT:
        return res
    highs, lows = d.spy[day, start:FLAT, 1], d.spy[day, start:FLAT, 2]
    n = len(highs)
    q = 0 if side > 0 else 1
    asks = []
    for off in STRIKES:
        k = round(spot) - side * off - int(d.centres[day]) + arrays.STRIKES
        ask = d.quotes[day, q, k, start, 1] if 0 <= k <= 2 * arrays.STRIKES else np.nan
        asks.append((float(ask), book.bids(day, q, k)) if ask > 0 else None)

    def first(hit: np.ndarray) -> int:
        return int(np.argmax(hit)) if hit.any() else n

    stops: dict[float, int] = {}
    for e, (kind, scale, x, minutes) in enumerate(EXITS):
        risk = base * scale
        if risk > tt.MAX_RISK_ATR * atr:
            continue
        if scale not in stops:
            level = spot - side * risk
            stops[scale] = first(lows <= level if side > 0 else highs >= level)
        stop_at = stops[scale]
        target_at = other_at = n
        if kind in ("scalp", "rr") and x is not None:
            level = spot + side * x * risk
            target_at = first(highs >= level if side > 0 else lows <= level)
        if kind == "scalp":
            other_at = min(n, minutes) - 1 if minutes <= n else n
        elif kind == "fade":
            c = int(fade_at[FADES.index(x)])
            if c >= 0:
                other_at = int(ends[c]) - start
        j = min(stop_at, target_at, other_at)
        exit_q = FLAT if j >= n else min(start + j + 1, FLAT)
        for ki, found in enumerate(asks):
            if found is not None:
                ask, bids = found
                res[ki, e] = (
                    exit_q,
                    (bids[exit_q] - ask) * 100 - arrays.OPEN_FEE - arrays.CLOSE_FEE,
                )
    return res


class Candidate:
    __slots__ = ("day", "end", "mode", "direction", "key", "passes", "res")

    def __init__(self, day, end, mode, direction, key, passes, res):
        self.day, self.end, self.mode, self.direction = day, end, mode, direction
        self.key, self.passes, self.res = key, passes, res


def entries(sigs: list[tt.Signal], index: dict, r: dict, st: np.ndarray,
            day_of: np.ndarray) -> list[tuple]:  # fmt: skip
    """Each signal's entries: (signal, mode, direction index, entry candle, side, stop, the
    filters that pass there), at once and confirmed, as meant and reversed (its strongest choice:
    a level traded once a day)."""
    out = []
    for sig in sigs:
        _, side0, stop0 = sig.choices[0]
        c0 = index[(sig.day, sig.end)]
        for di, way in enumerate(DIRECTIONS):
            side = side0 * way
            stop = stop0 if way > 0 else sig.spot + (sig.spot - stop0)
            entry = {0: c0}
            for c in range(c0 + 1, min(c0 + 1 + CONFIRM_WITHIN, len(day_of))):
                if day_of[c] != sig.day:
                    break
                beyond = r["close"][c] > r["high"][c0] if side > 0 else r["close"][c] < r["low"][c0]
                if beyond:
                    entry[1] = c
                    break
            si = 0 if side > 0 else 1
            for mode, c in entry.items():
                fails = MEMBERS @ (~st[si, c]).astype(np.int32)
                out.append((sig, mode, di, c, side, stop, fails == 0))
    return out


def candidates(book: tt.Book, sigs: list[tt.Signal], index: dict, r: dict, st: np.ndarray,
               fades: np.ndarray, ends: np.ndarray,
               day_of: np.ndarray) -> list[Candidate]:  # fmt: skip
    """Each signal's entries with their outcomes, in order."""
    out = []
    for sig, mode, di, c, side, stop, passes in entries(sigs, index, r, st, day_of):
        si = 0 if side > 0 else 1
        res = outcome(book, sig.day, int(ends[c]), float(r["close"][c]), side, stop, sig.atr,
                      fades[si, :, c], ends)  # fmt: skip
        out.append(Candidate(sig.day, int(ends[c]), mode, di, sig.choices[0][0], passes, res))
    out.sort(key=lambda x: (x.day, x.end))
    return out


def scan(n_days: int, cands: list[Candidate]) -> dict[str, np.ndarray]:
    """Every version traded through the candidates in order, one position at a time: its trades,
    and its days' sum, sum of squares, and each half's sum."""
    n_v = len(VERSIONS)
    total, squares = np.zeros(n_v), np.zeros(n_v)
    halves = np.zeros((2, n_v))
    trades = np.zeros(n_v, dtype=np.int64)
    today, count, busy = np.zeros(n_v), np.zeros(n_v, dtype=np.int64), np.full(n_v, -1.0)
    half = n_days // 2
    windows = list(HOURS.values())
    current, keys = -1, {}
    traded = np.zeros((n_v, 0), dtype=bool)

    def close_day(day: int) -> None:
        total[:] += today
        squares[:] += today**2
        halves[0 if day < half else 1] += today

    for cand in cands:
        if cand.day != current:
            if current >= 0:
                close_day(current)
            current, keys = cand.day, {}
            today[:] = 0.0
            count[:] = 0
            busy[:] = -1.0
            traded = np.zeros((n_v, 0), dtype=bool)
        idx = BY_MODE[(cand.mode, cand.direction)]
        minute = cand.end + 1
        hours_ok = np.array([lo <= minute <= hi for lo, hi in windows])
        ok = (cand.passes[V_FILTER[idx]] & hours_ok[V_HOURS[idx]]
              & (count[idx] < MOST_V[idx]) & (cand.end + 1 > busy[idx]))  # fmt: skip
        if cand.key is not None and cand.key in keys:
            ok &= ~traded[idx, keys[cand.key]]
        idx = idx[ok]
        if not len(idx):
            continue
        got = cand.res[V_STRIKE[idx], V_EXIT[idx]]
        valid = ~np.isnan(got[:, 1])
        idx, got = idx[valid], got[valid]
        if not len(idx):
            continue
        today[idx] += got[:, 1]
        trades[idx] += 1
        count[idx] += 1
        busy[idx] = got[:, 0]
        if cand.key is not None:
            if cand.key not in keys:
                keys[cand.key] = traded.shape[1]
                traded = np.hstack([traded, np.zeros((n_v, 1), dtype=bool)])
            traded[idx, keys[cand.key]] = True
    if current >= 0:
        close_day(current)
    mean = total / n_days
    sd = np.sqrt(np.maximum(squares - n_days * mean**2, 0.0) / (n_days - 1))
    return {"trades": trades, "mean": mean, "low": mean - tt.Z * sd / math.sqrt(n_days),
            "first": halves[0] / half, "second": halves[1] / (n_days - half),
            "total": total}  # fmt: skip


def describe(v: int) -> dict:
    f, e, d, h, m, k, x = VERSIONS[v]
    kind, scale, value, minutes = EXITS[x]
    if kind == "scalp":
        exit_ = f"scalp: stop x{scale}, target {value}R, out after {minutes} min"
    elif kind == "rr":
        exit_ = f"day: stop x{scale}, target {'none' if value is None else f'{value}R'}"
    else:
        exit_ = f"day: stop x{scale}, out when the {value} turns against it"
    paired = " + ".join(f"{READINGS[r][0]} {READINGS[r][1]}" for r in FILTERS[f]) or "none"
    return {"paired": paired, "entry": ENTRIES[e],
            "direction": "as meant" if DIRECTIONS[d] > 0 else "reversed",
            "hours": list(HOURS)[h], "most": MOSTS[m], "strike": STRIKES[k], "exit": exit_,
            "style": "scalp" if x < SCALP_EXITS else "day"}  # fmt: skip


# --- the search: one indicator on one candle size a job ---


def job(args: tuple) -> dict:
    data_dir, indicator, minutes = args
    d = tt._days(data_dir, "explore")
    book = tt.Book(d)
    bars, where = tt.candles(d, minutes)
    index = {w: c for c, w in enumerate(where)}
    ends = np.array([w[1] for w in where])
    day_of = np.array([w[0] for w in where])
    r = readings(bars)
    st = states(r)
    fades = turns(r, day_of)
    found = tt.RUNNERS[indicator](bars, where, **PUBLISHED[indicator])
    if indicator == "wyckoff":  # its events as one kind: the first of them on a candle
        merged: dict[tuple, tt.Signal] = {}
        for kind in EVENTS:
            for s in found[kind]:
                merged.setdefault((s.day, s.end), s)
        found = {"entry-standard": found["entry-standard"],
                 "events": sorted(merged.values(), key=lambda s: (s.day, s.end))}  # fmt: skip
    rows, counts = [], {"scalp": [0, 0, 0], "day": [0, 0, 0]}  # traded, made money, qualify
    style = np.array([x >= SCALP_EXITS for x in V_EXIT])  # True: a day trade
    for kind in KINDS[indicator]:
        sigs = found.get(kind) or []
        if not sigs:
            continue
        sigs = [tt.Signal(s.day, s.end, s.spot, s.atr, s.choices[:1]) for s in sigs]
        cands = candidates(book, sigs, index, r, st, fades, ends, day_of)
        score = scan(len(d.days), cands)
        traded = score["trades"] > 0
        good = (score["trades"] >= tt.MIN_TRADES) & (score["first"] > 0) & (score["second"] > 0)
        for name, mask in (("scalp", ~style), ("day", style)):
            counts[name][0] += int((traded & mask).sum())
            counts[name][1] += int((traded & mask & (score["mean"] > 0)).sum())
            counts[name][2] += int((good & mask).sum())
            order = np.lexsort((-score["low"], ~good))
            chosen = [int(v) for v in order if traded[v] and mask[v]][:JOB_KEEP]
            for v in chosen:
                rows.append({"indicator": indicator, "kind": kind, "minutes": minutes,
                             "signals": len(sigs), **describe(v),
                             **{k: round(float(x[v]), 2) for k, x in score.items()}})  # fmt: skip
    return {"indicator": indicator, "minutes": minutes, "counts": counts, "rows": rows}


def qualifies(row: dict) -> bool:
    return row["trades"] >= tt.MIN_TRADES and row["first"] > 0 and row["second"] > 0


def search(data_dir: Path, processes: int = 6, log=print) -> dict:
    """Every paired version on the exploring days; each indicator's finalist scalp and day trade
    kept in data/research/tv-pairs/explore-INDICATOR.json."""
    todo = [(str(data_dir), i, m) for m in CANDLES for i in INDICATORS]
    todo.sort(key=lambda a: a[2])  # the 1-minute jobs, the longest, first
    log(f"{len(todo)} jobs, {len(VERSIONS)} versions around each signal kind.")
    kept = {i: {s: {"versions": 0, "positive": 0, "qualifying": 0, "best": []}
                for s in ("scalp", "day")} for i in INDICATORS}  # fmt: skip
    with ProcessPoolExecutor(processes) as pool:
        for done in pool.map(job, todo, chunksize=1):
            for s, (n, pos, good) in done["counts"].items():
                box = kept[done["indicator"]][s]
                box["versions"] += n
                box["positive"] += pos
                box["qualifying"] += good
            for row in done["rows"]:
                kept[done["indicator"]][row["style"]]["best"].append(row)
            log(f"{done['indicator']} on {done['minutes']}-minute candles done.")
    out = data_dir / FOLDER
    out.mkdir(parents=True, exist_ok=True)
    for indicator, styles in kept.items():
        for s, box in styles.items():
            box["best"].sort(key=lambda r: (not qualifies(r), -r["low"]))
            del box["best"][KEEP:]
            box["finalist"] = box["best"][0] if box["best"] and qualifies(box["best"][0]) else None
            log(f"{indicator} {s}: {box['versions']} traded, {box['positive']} made money, "
                f"{box['qualifying']} qualify; finalist {json.dumps(box['finalist'])}")  # fmt: skip
        (out / f"explore-{indicator}.json").write_text(json.dumps(styles, indent=1))
    return kept


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--search", action="store_true")
    parser.add_argument("--processes", type=int, default=6)
    args = parser.parse_args()
    if args.search:
        search(args.data, args.processes, log=lambda s: print(s, flush=True))


if __name__ == "__main__":
    main()
