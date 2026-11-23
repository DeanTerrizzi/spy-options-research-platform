"""The TradingView indicators, combined (docs/TRADINGVIEW-COMBOS.md: the owner's 2026-11-09 "do some
extensive research on combining the tradingview indicators with other indicators to find a
profitable combination. That includes maybe combining them with each other as well"): the paired
search (tv_pairs.py) with all nine TradingView ports' signals, and seven TradingView readings beside
its seven, so each indicator can confirm another's signal. Searched on the exploring days
(2023-2024) with the same tester; each indicator's best scalp and day trade is then built as a
strategy and checked once through the bot's engine. It only measures.

    uv run python -m spy0dte.tv_combos --prepare     # signals and readings, by candle size
    uv run python -m spy0dte.tv_combos --search
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import pickle
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from spy0dte import indicators as ind
from spy0dte import tv_pairs as tp
from spy0dte import tv_tuning as tt
from spy0dte.models import Bar

FOLDER = Path("research") / "tv-combos"
CANDLES = tp.CANDLES
NEW_KINDS = {"lux": ("cross",), "thermal": ("bounce", "break"), "swingpoc": ("bounce", "break"),
             "flux": ("bias",), "channels": ("breakout",)}  # fmt: skip
KINDS = {**tp.KINDS, **NEW_KINDS}
INDICATORS = tuple(KINDS)

# The readings: the paired search's 14, then the TradingView ones, (family, state) numbered
# family * 2 + state.
TV_FAMILIES = ("lux", "flux", "thermal", "swingpoc", "rolling", "channels", "demark")
READINGS = tp.READINGS + [(f, s) for f in TV_FAMILIES for s in ("with it", "against it")]
FAMILIES = len(READINGS) // 2
FILTERS: list[tuple[int, ...]] = [()] + [(r,) for r in range(len(READINGS))] + [
    (2 * a + x, 2 * b + y) for a, b in itertools.combinations(range(FAMILIES), 2)
    for x in (0, 1) for y in (0, 1)]  # fmt: skip
MEMBERS = np.zeros((len(FILTERS), len(READINGS)), dtype=np.int32)
for _f, _readings in enumerate(FILTERS):
    MEMBERS[_f, list(_readings)] = 1

ENTRIES, DIRECTIONS, HOURS = tp.ENTRIES, tp.DIRECTIONS, tp.HOURS
MOSTS, STRIKES, EXITS, SCALP_EXITS = tp.MOSTS, tp.STRIKES, tp.EXITS, tp.SCALP_EXITS
VERSIONS = list(itertools.product(range(len(FILTERS)), range(len(ENTRIES)), range(len(DIRECTIONS)),
                                  range(len(HOURS)), range(len(MOSTS)), range(len(STRIKES)),
                                  range(len(EXITS))))  # fmt: skip
V = np.array(VERSIONS, dtype=np.int32)
V_FILTER, V_ENTRY, V_DIR, V_HOURS, V_MOST, V_STRIKE, V_EXIT = V.T
MOST_V = np.array(MOSTS)[V_MOST]
BY_MODE = {(m, d): np.flatnonzero((V_ENTRY == m) & (V_DIR == d))  # noqa: SIM300 (arrays)
           for m in range(len(ENTRIES)) for d in range(len(DIRECTIONS))}  # fmt: skip
KEEP, JOB_KEEP = 300, 80

FLUX_TFS = (1, 5, 15, 60, 240)  # the script's intraday rows (a row under the chart's is left out)
FLUX_WEIGHTS = {1: 1, 5: 1, 15: 2, 60: 2, 240: 2, "D": 3, "W": 4}


# --- the new ports' signals and readings, on one candle size, counted straight through ---


def lux(bars, where) -> tuple[dict, np.ndarray]:
    """LuxAlgo's 9/21 EMA cross (lux-ema-cross), the stop 1.5 ATRs; and each candle's gap."""
    fast, slow, atr = ind.EMA(9), ind.EMA(21), ind.ATR(14)
    out, gaps, gap = {"cross": []}, np.full(len(bars), np.nan), None
    for c, (b, (day, end)) in enumerate(zip(bars, where, strict=True)):
        f, s, a = fast.update(b.close), slow.update(b.close), atr.update(b)
        if f is None or s is None:
            continue
        now = f - s
        gaps[c] = now
        cross = 0 if gap is None else 1 if now > 0 >= gap else -1 if now < 0 <= gap else 0
        gap = now
        if cross and a:
            out["cross"].append(
                tt.Signal(day, end, b.close, a, [(None, cross, b.close - cross * 1.5 * a)])
            )
    return out, gaps


def thermal(bars, where) -> tuple[dict, np.ndarray, np.ndarray]:
    """BigBeluga's thermal map: thermal-bounce's and thermal-break's signals (their own rules),
    and each candle's busiest band (bottom, top)."""
    from spy0dte import tradingview as tv

    bounce, brk = tv.ThermalBounce(), tv.ThermalBreak()
    m, atr = ind.ThermalMap(), ind.ATR(14)
    out = {"bounce": [], "break": []}
    bottoms, tops = np.full(len(bars), np.nan), np.full(len(bars), np.nan)
    before = None
    for c, (b, (day, end)) in enumerate(zip(bars, where, strict=True)):
        band, a = m.update(b), atr.update(b)
        if band is not None:
            bottoms[c], tops[c] = band[0], band[1]
            if a and before is not None:
                for name, rule in (("bounce", bounce), ("break", brk)):
                    found = rule._signal(b, before, band[0], band[1], a)
                    if found and abs(b.close - found[1]) <= 3 * a:
                        out[name].append(tt.Signal(day, end, b.close, a, [(None, *found)]))
        before = b.close
    return out, bottoms, tops


def swingpoc(bars, where) -> tuple[dict, np.ndarray]:
    """BigBeluga's swing profile: swing-poc-bounce's (a POC once a day: its key) and
    swing-poc-break's signals, from the POC standing before the candle; and each candle's POC."""
    from spy0dte import tradingview as tv

    bounce, brk = tv.SwingPocBounce(), tv.SwingPocBreak()
    sp, atr = ind.SwingProfile(), ind.ATR(14)
    out, pocs, before = {"bounce": [], "break": []}, np.full(len(bars), np.nan), None
    for c, (b, (day, end)) in enumerate(zip(bars, where, strict=True)):
        poc = sp.poc
        sp.update(b)
        a = atr.update(b)
        pocs[c] = np.nan if sp.poc is None else sp.poc
        if poc is not None and a and before is not None:
            for name, rule in (("bounce", bounce), ("break", brk)):
                found = rule._signal(b, before, poc, a)
                if found and abs(b.close - found[1]) <= 3 * a:
                    key = poc if name == "bounce" else None
                    out[name].append(tt.Signal(day, end, b.close, a, [(key, *found)]))
        before = b.close
    return out, pocs


def channels(bars, where) -> tuple[dict, np.ndarray]:
    """AlgoAlpha's breakout channels (breakout-channels); and each candle's latest breakout."""
    bc, atr = ind.BreakoutChannels(), ind.ATR(14)
    out, last, latest = {"breakout": []}, np.zeros(len(bars)), 0
    for c, (b, (day, end)) in enumerate(zip(bars, where, strict=True)):
        bc.update(b)
        a = atr.update(b)
        if (bc.up is None) != (bc.down is None):
            side = 1 if bc.up is not None else -1
            latest = side
            if a:
                stop = bc.up - 0.1 * a if side > 0 else bc.down + 0.1 * a
                if abs(b.close - stop) <= 3 * a:
                    out["breakout"].append(tt.Signal(day, end, b.close, a, [(None, side, stop)]))
        last[c] = latest
    return out, last


def flux(d, minutes: int, bars, where, daily) -> tuple[dict, np.ndarray]:
    """Flux Charts' trend bias (flux-bias) on charts of `minutes`: its rows from the chart's own
    timeframe up (a 3-minute chart reads the 5-minute row up), each fed its finished candles
    built from the minutes, and the day and the week from SPY's finished days. A call (put) as it
    becomes BULLISH (BEARISH), the stop a tenth of an ATR past the chart candles' latest swing;
    and each candle's bias."""
    from datetime import date

    tfs = [tf for tf in FLUX_TFS if tf >= minutes]
    frames = {tf: ind.FluxFrame() for tf in tfs} | {"D": ind.FluxFrame(), "W": ind.FluxFrame()}
    chart, atr = ind.FluxFrame(), ind.ATR(14)
    most = sum(FLUX_WEIGHTS[k] for k in frames) * 4
    queues = {}
    for tf in tfs:
        tbars, twhere = tt.candles(d, tf)
        queues[tf] = list(zip(twhere, tbars, strict=True))
    pos = dict.fromkeys(tfs, 0)
    days = sorted(daily._bars, key=lambda x: x.day) if daily is not None else []
    fed_d, fed_w, current = 0, set(), None
    out, bias = {"bias": []}, np.full(len(bars), np.nan)
    state = 0
    for c, (b, (day, end)) in enumerate(zip(bars, where, strict=True)):
        if day != current:
            current = day
            today = date.fromisoformat(d.days[day])
            while fed_d < len(days) and days[fed_d].day < today:
                x = days[fed_d]
                frames["D"].update(
                    Bar("SPY", b.start, b.start, x.open, x.high, x.low, x.close, x.volume)
                )
                fed_d += 1
            weeks: dict = {}
            for x in days[:fed_d]:
                weeks.setdefault(x.day.isocalendar()[:2], []).append(x)
            for week in sorted(weeks):
                if week < today.isocalendar()[:2] and week not in fed_w:
                    g = weeks[week]
                    fed_w.add(week)
                    hi, lo = max(x.high for x in g), min(x.low for x in g)
                    frames["W"].update(
                        Bar("SPY", b.start, b.start, g[0].open, hi, lo, g[-1].close, 0.0)
                    )
        for tf in tfs:
            q = queues[tf]
            while pos[tf] < len(q) and q[pos[tf]][0] <= (day, end):
                frames[tf].update(q[pos[tf]][1])
                pos[tf] += 1
        chart.update(b)
        a = atr.update(b)
        points = sum(FLUX_WEIGHTS[k] * f.score(b.close) for k, f in frames.items())
        bias[c] = points / most * 100
        was, state = state, (1 if bias[c] > 50 else -1 if bias[c] < -50 else 0)
        if state and state != was and a:
            swing = chart.swing_low if state > 0 else chart.swing_high
            if swing is not None:
                stop = swing - state * 0.1 * a
                if abs(b.close - stop) <= 3 * a:
                    out["bias"].append(tt.Signal(day, end, b.close, a, [(None, state, stop)]))
    return out, bias


def latest_side(sigs: list[tt.Signal], index: dict, n: int) -> np.ndarray:
    """Each candle's latest signal side so far (0 before the first)."""
    out, marks = np.zeros(n), {}
    for s in sigs:
        marks[index[(s.day, s.end)]] = s.choices[0][1]
    side = 0
    for c in range(n):
        side = marks.get(c, side)
        out[c] = side
    return out


def tv_states(close: np.ndarray, series: dict) -> np.ndarray:
    """(side, candle, TradingView reading): each reading's state against each side."""
    n = len(close)
    out = np.zeros((2, n, 2 * len(TV_FAMILIES)), dtype=bool)
    with np.errstate(invalid="ignore"):
        for si, s in enumerate(DIRECTIONS):
            out[si, :, 0] = series["lux"] * s > 0
            out[si, :, 1] = series["lux"] * s < 0
            out[si, :, 2] = series["flux"] * s >= 20
            out[si, :, 3] = series["flux"] * s <= -20
            above, below = close > series["top"], close < series["bottom"]
            out[si, :, 4], out[si, :, 5] = (above, below) if s > 0 else (below, above)
            out[si, :, 6] = (close - series["poc"]) * s > 0
            out[si, :, 7] = (close - series["poc"]) * s < 0
            for k, name in enumerate(("rolling", "channels", "demark")):
                out[si, :, 8 + 2 * k] = series[name] * s > 0
                out[si, :, 9 + 2 * k] = series[name] * s < 0
    return out


def built(d, minutes: int, daily) -> dict:
    """One candle size's candles, every kind's signals, the readings, their states (the paired
    search's 14, then the TradingView 14) and the fades, on the days of `d`."""
    bars, where = tt.candles(d, minutes)
    index = {w: c for c, w in enumerate(where)}
    day_of = np.array([w[0] for w in where])
    r = tp.readings(bars)
    signals: dict[str, dict[str, list]] = {}
    for indicator in tp.INDICATORS:
        found = tt.RUNNERS[indicator](bars, where, **tp.PUBLISHED[indicator])
        if indicator == "wyckoff":
            merged: dict[tuple, tt.Signal] = {}
            for kind in tp.EVENTS:
                for s in found[kind]:
                    merged.setdefault((s.day, s.end), s)
            found = {"entry-standard": found["entry-standard"],
                     "events": sorted(merged.values(), key=lambda s: (s.day, s.end))}  # fmt: skip
        signals[indicator] = found
    any9 = tt.demark(bars, where, **tp.PUBLISHED["demark"])["any-9"]
    signals["lux"], gaps = lux(bars, where)
    found, bottoms, tops = thermal(bars, where)
    signals["thermal"] = found
    signals["swingpoc"], pocs = swingpoc(bars, where)
    signals["channels"], last_break = channels(bars, where)
    signals["flux"], bias = flux(d, minutes, bars, where, daily)
    series = {"lux": gaps, "flux": bias, "top": tops, "bottom": bottoms, "poc": pocs,
              "rolling": latest_side(signals["rolling"]["signal"], index, len(bars)),
              "channels": last_break, "demark": latest_side(any9, index, len(bars))}  # fmt: skip
    st = np.concatenate([tp.states(r), tv_states(r["close"], series)], axis=2)
    return {"minutes": minutes, "bars": bars, "where": where, "readings": r, "states": st,
            "fades": tp.turns(r, day_of), "signals": signals}  # fmt: skip


def prepare(args: tuple) -> str:
    """One candle size's signals of every kind, readings, states and fades, saved for the search
    (data/research/tv-combos/prep-MINUTES.pkl)."""
    data_dir, minutes = args
    from spy0dte import history

    d = tt._days(data_dir, "explore")
    prep = built(d, minutes, history._daily(Path(data_dir)))
    signals = prep.pop("signals")
    prep.pop("bars")
    prep["signals"] = signals
    out = Path(data_dir) / FOLDER
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"prep-{minutes}.pkl"
    path.write_bytes(pickle.dumps(prep))
    counts = {i: {k: len(v) for k, v in s.items()} for i, s in signals.items()}
    return f"{minutes}-minute candles prepared: {json.dumps(counts)}"


# --- the search, as tv_pairs' with these readings and versions ---


def entries(sigs, index, r, st, day_of) -> list[tuple]:
    """tv_pairs.entries with these filters."""
    out = []
    for sig in sigs:
        _, side0, stop0 = sig.choices[0]
        c0 = index[(sig.day, sig.end)]
        for di, way in enumerate(DIRECTIONS):
            side = side0 * way
            stop = stop0 if way > 0 else sig.spot + (sig.spot - stop0)
            entry = {0: c0}
            for c in range(c0 + 1, min(c0 + 1 + tp.CONFIRM_WITHIN, len(day_of))):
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


def candidates(book, sigs, index, r, st, fades, ends, day_of) -> list[tp.Candidate]:
    out = []
    for sig, mode, di, c, side, stop, passes in entries(sigs, index, r, st, day_of):
        si = 0 if side > 0 else 1
        res = tp.outcome(book, sig.day, int(ends[c]), float(r["close"][c]), side, stop, sig.atr,
                         fades[si, :, c], ends)  # fmt: skip
        out.append(tp.Candidate(sig.day, int(ends[c]), mode, di, sig.choices[0][0], passes, res))
    out.sort(key=lambda x: (x.day, x.end))
    return out


def scan(n_days: int, cands: list[tp.Candidate]) -> dict[str, np.ndarray]:
    """tv_pairs.scan over these versions."""
    n_v = len(VERSIONS)
    total, squares, halves = np.zeros(n_v), np.zeros(n_v), np.zeros((2, n_v))
    trades = np.zeros(n_v, dtype=np.int64)
    today, count, busy = np.zeros(n_v), np.zeros(n_v, dtype=np.int64), np.full(n_v, -1.0)
    half, windows = n_days // 2, list(HOURS.values())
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
    return {"version": v, "paired": paired, "entry": ENTRIES[e],
            "direction": "as meant" if DIRECTIONS[d] > 0 else "reversed",
            "hours": list(HOURS)[h], "most": MOSTS[m], "strike": STRIKES[k], "exit": exit_,
            "style": "scalp" if x < SCALP_EXITS else "day"}  # fmt: skip


def job(args: tuple) -> dict:
    data_dir, indicator, kind, minutes = args
    d = tt._days(data_dir, "explore")
    book = tt.Book(d)
    prep = pickle.loads((Path(data_dir) / FOLDER / f"prep-{minutes}.pkl").read_bytes())
    where, r, st, fades = prep["where"], prep["readings"], prep["states"], prep["fades"]
    index = {w: c for c, w in enumerate(where)}
    ends = np.array([w[1] for w in where])
    day_of = np.array([w[0] for w in where])
    rows, counts = [], {"scalp": [0, 0, 0], "day": [0, 0, 0]}
    sigs = prep["signals"][indicator].get(kind) or []
    if sigs:
        sigs = [tt.Signal(s.day, s.end, s.spot, s.atr, s.choices[:1]) for s in sigs]
        score = scan(len(d.days), candidates(book, sigs, index, r, st, fades, ends, day_of))
        style = V_EXIT >= SCALP_EXITS
        traded = score["trades"] > 0
        good = (score["trades"] >= tt.MIN_TRADES) & (score["first"] > 0) & (score["second"] > 0)
        for name, mask in (("scalp", ~style), ("day", style)):
            counts[name][0] += int((traded & mask).sum())
            counts[name][1] += int((traded & mask & (score["mean"] > 0)).sum())
            counts[name][2] += int((good & mask).sum())
            order = np.lexsort((-score["low"], ~good))
            for v in [int(v) for v in order if traded[v] and mask[v]][:JOB_KEEP]:
                rows.append({"indicator": indicator, "kind": kind, "minutes": minutes,
                             "signals": len(sigs), **describe(v),
                             **{k: round(float(x[v]), 2) for k, x in score.items()}})  # fmt: skip
    return {
        "indicator": indicator,
        "kind": kind,
        "minutes": minutes,
        "counts": counts,
        "rows": rows,
    }


def search(data_dir: Path, processes: int = 6, log=print) -> dict:
    """Every combined version on the exploring days; each indicator's finalist scalp and day trade
    kept in data/research/tv-combos/explore-INDICATOR.json."""
    todo = [(str(data_dir), i, k, m) for m in CANDLES for i in INDICATORS for k in KINDS[i]]
    todo.sort(key=lambda a: a[3])  # the 1-minute jobs, the longest, first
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
            log(f"{done['indicator']} {done['kind']} on {done['minutes']}-minute candles done.")
    out = data_dir / FOLDER
    out.mkdir(parents=True, exist_ok=True)
    for indicator, styles in kept.items():
        for s, box in styles.items():
            box["best"].sort(key=lambda r: (not tp.qualifies(r), -r["low"]))
            del box["best"][KEEP:]
            box["finalist"] = (
                box["best"][0] if box["best"] and tp.qualifies(box["best"][0]) else None
            )
            log(f"{indicator} {s}: {box['versions']} traded, {box['positive']} made money, "
                f"{box['qualifying']} qualify; finalist {json.dumps(box['finalist'])}")  # fmt: skip
        (out / f"explore-{indicator}.json").write_text(json.dumps(styles, indent=1))
    return kept


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--search", action="store_true")
    parser.add_argument("--processes", type=int, default=6)
    parser.add_argument("--minutes", type=int, nargs="*", default=list(CANDLES))
    args = parser.parse_args()
    say = lambda s: print(s, flush=True)  # noqa: E731
    if args.prepare:
        todo = [(str(args.data), m) for m in sorted(args.minutes)]
        with ProcessPoolExecutor(min(args.processes, len(todo))) as pool:
            for line in pool.map(prepare, todo):
                say(line)
    if args.search:
        search(args.data, args.processes, log=say)


if __name__ == "__main__":
    main()
