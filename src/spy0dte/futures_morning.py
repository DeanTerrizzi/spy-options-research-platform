"""The world's futures overnight and the 9:45 big-day flag (2026-11-20, at the owner's asking;
docs/FUTURES-MORNING.md, its facts and its one judgment written first).

From the 30 futures kept each night (night_watch.py, data/futures/DAY.csv, from 2026-11-11), the
facts known by 9:45 (`raw`): each product's move from about 4 PM the trading day before to its
last candle ending by 9:45, its range and its volume, each against its mean over the `USUAL` days
before (`facts_from`, at least `LEAST`), and 13 combined (`COMBINED`). They're judged once
(`judge`), when `JUDGE_DAYS` days have them and the flag's forward record says whether the day
was big: do they add to the flag's own chance? tastytrade keeps only the last few days of futures
candles, so only days to come can test them. It only measures.

    uv run python -m spy0dte.futures_morning           # where it stands
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import math
import random
from datetime import UTC, date, datetime, time
from pathlib import Path

from spy0dte.models import ET

FUTURES = Path("futures")
JUDGED_FILE = Path("research") / "futures-morning-judged.json"
BY = time(9, 45)  # a candle counts if it ends by now
USUAL, LEAST = 20, 15  # days before for a product's usual; at least this many
JUDGE_DAYS = 60
FIT_FROM = 30  # the model forecasts a day once this many days are before it
GROUPS = {
    "stocks": ("ES", "NQ", "RTY", "YM"),
    "volatility": ("VX",),
    "treasuries": ("ZT", "ZF", "ZN", "ZB", "UB"),
    "currencies": ("6J", "6E", "6B", "6A", "6C", "6S", "6M"),
    "metals": ("GC", "SI", "HG", "PL"),
    "energy": ("CL", "NG", "RB", "HO"),
    "crypto": ("BTC", "ETH"),
    "grains": ("ZC", "ZS", "ZW"),
}
COMBINED = ("F_all_size", "F_all_range", "F_all_volume", *(f"F_{g}_size" for g in GROUPS),
            "F_es_move", "F_vx_move")  # fmt: skip
MODEL = ("F_all_size", "F_all_volume")  # with the flag's chance, fixed before looking


def raw(path: Path) -> dict[str, dict]:
    """Each product's move, range and volume from its first candle to the last ending by 9:45."""
    rows: dict[str, list] = {}
    try:
        with path.open(newline="") as f:
            for r in csv.DictReader(f):
                rows.setdefault(r["symbol"], []).append(r)
    except OSError:
        return {}
    day = date.fromisoformat(path.stem)
    cut = datetime.combine(day, BY, ET)
    out = {}
    for symbol, found in rows.items():
        found.sort(key=lambda r: r["start"])
        seen = [r for r in found
                if datetime.fromisoformat(r["start"]).astimezone(ET).timestamp() + 60
                <= cut.timestamp()]  # fmt: skip
        if not seen or float(seen[0]["open"]) <= 0:
            continue
        ref = float(seen[0]["open"])
        out[symbol] = {
            "move": float(seen[-1]["close"]) / ref - 1,
            "range": (max(float(r["high"]) for r in seen) - min(float(r["low"]) for r in seen))
            / ref,
            "volume": sum(float(r["volume"]) for r in seen),
        }
    return out


def facts_from(raws: list[tuple[str, dict]]) -> dict[str, dict]:
    """Each day's facts: every product's move size, range and volume against their means over
    the days before it with the product, and the 13 combined from them."""

    def mean(values: list[float]) -> float | None:
        return sum(values) / len(values) if values else None

    out: dict[str, dict] = {}
    for i, (day, today) in enumerate(raws):
        ratios: dict[str, dict] = {}
        for symbol, now in today.items():
            before = [r[symbol] for _, r in raws[max(0, i - USUAL) : i] if symbol in r]
            if len(before) < LEAST:
                continue
            usual = {k: mean([abs(b[k]) for b in before]) for k in ("move", "range", "volume")}
            if min(usual.values()) <= 0:
                continue
            ratios[symbol] = {"size": abs(now["move"]) / usual["move"],
                              "range": now["range"] / usual["range"],
                              "volume": now["volume"] / usual["volume"]}  # fmt: skip
        if not ratios:
            out[day] = {}
            continue
        facts: dict = {f"F_all_{k}": mean([r[k] for r in ratios.values()])
                       for k in ("size", "range", "volume")}  # fmt: skip
        for group, symbols in GROUPS.items():
            facts[f"F_{group}_size"] = mean([ratios[s]["size"] for s in symbols if s in ratios])
        facts["F_es_move"] = today["ES"]["move"] if "ES" in today else None
        facts["F_vx_move"] = today["VX"]["move"] if "VX" in today else None
        out[day] = facts
    return out


def all_facts(data_dir: Path) -> dict[str, dict]:
    paths = sorted((data_dir / FUTURES).glob("????-??-??.csv"))
    return facts_from([(p.stem, raw(p)) for p in paths])


# --- judged once ---


def _logit(p: float) -> float:
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def _fit(xs: list[list[float]], ys: list[int], steps: int = 400, rate: float = 0.1,
         ridge: float = 1.0) -> list[float]:  # fmt: skip
    """A small ridge logistic regression by gradient descent (inputs standardized)."""
    n, k = len(xs), len(xs[0])
    w = [0.0] * (k + 1)
    for _ in range(steps):
        grad = [0.0] * (k + 1)
        for x, y in zip(xs, ys, strict=True):
            z = w[0] + sum(wi * xi for wi, xi in zip(w[1:], x, strict=True))
            p = 1 / (1 + math.exp(-max(-30, min(30, z))))
            grad[0] += p - y
            for j in range(k):
                grad[j + 1] += (p - y) * x[j]
        for j in range(k + 1):
            w[j] -= rate * (grad[j] / n + (ridge * w[j] / n if j else 0))
    return w


def _standard(rows: list[list[float]]) -> tuple[list[float], list[float]]:
    k = len(rows[0])
    means = [sum(r[j] for r in rows) / len(rows) for j in range(k)]
    sds = [
        max(1e-9, math.sqrt(sum((r[j] - means[j]) ** 2 for r in rows) / len(rows)))
        for j in range(k)
    ]
    return means, sds


def auc(scores: list[float], ys: list[int]) -> float | None:
    pos = [s for s, y in zip(scores, ys, strict=True) if y]
    neg = [s for s, y in zip(scores, ys, strict=True) if not y]
    if not pos or not neg:
        return None
    wins = sum((p > q) + 0.5 * (p == q) for p in pos for q in neg)
    return wins / (len(pos) * len(neg))


def table(data_dir: Path) -> list[dict]:
    """Each day with the facts and the flag's chance and what came, in order."""
    from spy0dte import big_days

    forward = {}
    with contextlib.suppress(OSError, ValueError):
        forward = json.loads((data_dir / big_days.FORWARD).read_text())
    facts = all_facts(data_dir)
    out = []
    for day in sorted(facts):
        f, flag = facts[day], forward.get(day) or {}
        if f and all(f.get(k) is not None for k in MODEL) and "big" in flag and "chance" in flag:
            out.append({"day": day, "chance": flag["chance"], "big": int(flag["big"])} | f)
    return out


def judge(data_dir: Path, rounds: int = 5000, seed: int = 0) -> dict:
    """Once, at JUDGE_DAYS days: the flag's chance with the futures (fitted on the days before
    each day only, from its FIT_FROM-th) against the flag's chance alone, by AUC, the gain's
    cautious end by a paired bootstrap of days. Refused once run."""
    if (data_dir / JUDGED_FILE).exists():
        raise SystemExit("judged already: it's judged once")
    rows = table(data_dir)
    if len(rows) < JUDGE_DAYS:
        return {"too_early": True, "days": len(rows), "judge_at": JUDGE_DAYS}
    rows = rows[:JUDGE_DAYS]
    xs = [[_logit(r["chance"]), *(r[k] for k in MODEL)] for r in rows]
    ys = [r["big"] for r in rows]
    with_f, alone, kept_ys = [], [], []
    for i in range(FIT_FROM, len(rows)):
        means, sds = _standard(xs[:i])
        z = [[(x - m) / s for x, m, s in zip(row, means, sds, strict=True)] for row in xs[: i + 1]]
        if len(set(ys[:i])) < 2:
            continue
        w = _fit(z[:i], ys[:i])
        with_f.append(w[0] + sum(a * b for a, b in zip(w[1:], z[i], strict=True)))
        alone.append(rows[i]["chance"])
        kept_ys.append(ys[i])
    found = (auc(with_f, kept_ys) or 0.5) - (auc(alone, kept_ys) or 0.5)
    rng, idx, gains = random.Random(seed), list(range(len(kept_ys))), []
    for _ in range(rounds):
        pick = [rng.choice(idx) for _ in idx]
        a = auc([with_f[i] for i in pick], [kept_ys[i] for i in pick])
        b = auc([alone[i] for i in pick], [kept_ys[i] for i in pick])
        if a is not None and b is not None:
            gains.append(a - b)
    gains.sort()
    low = gains[int(0.05 * len(gains))] if gains else None
    described = {k: auc([r[k] if r.get(k) is not None else 0 for r in rows], ys) for k in COMBINED}
    result = {
        "judged_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "days": len(rows), "judged_days": len(kept_ys),
        "auc_flag": auc(alone, kept_ys), "auc_with_futures": auc(with_f, kept_ys),
        "gain": round(found, 3), "cautious_end": round(low, 3) if low is not None else None,
        "adds": low is not None and low > 0,
        "described": {k: round(v, 3) if v is not None else None for k, v in described.items()},
    }  # fmt: skip
    path = data_dir / JUDGED_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1))
    return result


def said(result: dict) -> str:
    if result.get("too_early"):
        return (f"The world's futures and the 9:45 flag: {result['days']} of {result['judge_at']} "
                "days in; judged once they're all in.")  # fmt: skip
    verdict = "add to it" if result["adds"] else "don't add to it, beyond luck"
    return (
        f"The world's futures overnight {verdict}: over {result['judged_days']} days the flag's "
        f"AUC {result['auc_flag']:.2f}, with the futures {result['auc_with_futures']:.2f} (the "
        f"gain's cautious end {result['cautious_end']:+.3f}). News only: nothing trades on it."
    )


def evening(data_dir: Path, tell=None) -> str:
    """The evening step: where it stands, and the one judgment the first evening it's due."""
    if (data_dir / JUDGED_FILE).exists():
        return "The world's futures and the 9:45 flag: judged already."
    result = judge(data_dir)
    words = said(result)
    if not result.get("too_early"):
        if tell is None:
            from spy0dte.notify import notify as tell
        tell("SPY bot: the futures and the big-day flag", words)
    return words


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    rows = table(args.data)
    print(f"{len(rows)} of {JUDGE_DAYS} days with the futures' facts and the flag's record")
    facts = all_facts(args.data)
    print(f"{sum(1 for f in facts.values() if f)} of {len(facts)} kept days have a usual yet")


if __name__ == "__main__":
    main()
