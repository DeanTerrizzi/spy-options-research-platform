"""Educated guesses (docs/MARKET-FACTORS.md, 2026-11-08: "we're not looking at a 100% certainty
... an educated guess in the way SPY will move ... so we can deploy the appropriate strategy").
Every fact known by a moment, combined, walk-forward: each day's chance from a model fitted only on
the days before it. It only measures; nothing trades on a guess."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import numpy as np

from spy0dte import factors

FIRST_GUESS = 500  # days of the table before the first guess (2020-01 to about 2022-01)
REFIT = 21  # days between fittings
KEEP = 20  # facts kept each fitting: those ranking most with the outcome in its training days
C = 0.1
LEAN = 0.05  # a guess leaning this far from even counts as a lean
FILE = Path("research") / "odds.json"

# (name, the outcome, it's 1 when, the moment its facts are known by)
GUESSES = (
    ("session up", "out_up_oc", lambda v: v, "open"),
    ("rest of day up from 10:00", "out_rest_1000", lambda v: v > 0, "1000"),
    ("rest of day up from 10:30", "out_rest_1030", lambda v: v > 0, "1030"),
    ("rest of day up from 11:00", "out_rest_1100", lambda v: v > 0, "1100"),
    ("rest of day up from 12:00", "out_rest_1200", lambda v: v > 0, "1200"),
    ("rest of day up from 2:00", "out_rest_1400", lambda v: v > 0, "1400"),
    ("a trend day", "out_trend", lambda v: v, "open"),
    ("a quiet day", "out_quiet", lambda v: v, "open"),
)
ORDER = ("before", "open", "0945", "1000", "1030", "1100", "1200", "1300", "1400", "1530")


def known_by(rows: list[dict], moment: str) -> list[str]:
    """The facts known by `moment`: before the open, at it, or at a checkpoint up to it."""
    upto = set(ORDER[: ORDER.index(moment) + 1])
    return [f for f in factors.facts_in(rows) if factors.stage(f) in upto]


def _logistic(c: float = C):
    from sklearn.linear_model import LogisticRegression

    return LogisticRegression(C=c, max_iter=2000)


def walk(rows: list[dict], names: list[str], target: list[float | None], make=None,
         keep: int = KEEP) -> list[float | None]:  # fmt: skip
    """Each day's chance of `target`, from a model fitted on the days before it only (`make`
    builds it: the logistic one unless told otherwise), on the `keep` facts ranking most with the
    outcome in those days."""
    from scipy.stats import spearmanr

    make = make or _logistic

    x = np.array([[np.nan if r.get(n) is None else float(r[n]) for n in names] for r in rows])
    y = np.array([np.nan if t is None else float(t) for t in target])
    out: list[float | None] = [None] * len(rows)
    model = cols = med = mean = sd = None
    for i in range(FIRST_GUESS, len(rows)):
        if (i - FIRST_GUESS) % REFIT == 0:
            ok = np.isfinite(y[:i])
            xt, yt = x[:i][ok], y[:i][ok]
            usable = np.nonzero(np.mean(np.isfinite(xt), axis=0) >= 0.7)[0]
            ranks = []
            for j in usable:
                col = xt[:, j]
                good = np.isfinite(col)
                if good.sum() > 50 and np.nanstd(col) > 0:
                    rho = spearmanr(col[good], yt[good]).statistic
                    if np.isfinite(rho):
                        ranks.append((abs(rho), j))
            cols = np.array([j for _, j in sorted(ranks, reverse=True)[:keep]], int)
            if not len(cols) or len(np.unique(yt)) < 2:
                model = None
                continue
            med = np.nanmedian(xt[:, cols], axis=0)
            filled = np.where(np.isfinite(xt[:, cols]), xt[:, cols], med)
            mean, sd = filled.mean(axis=0), filled.std(axis=0) + 1e-12
            model = make().fit((filled - mean) / sd, yt)
        if model is not None:
            today = np.where(np.isfinite(x[i, cols]), x[i, cols], med)
            out[i] = float(model.predict_proba(((today - mean) / sd)[None, :])[0, 1])
    return out


def _auc(p: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """AUC and its standard error (Hanley and McNeil)."""
    from scipy.stats import mannwhitneyu

    pos, neg = p[y == 1], p[y == 0]
    if not len(pos) or not len(neg):
        return float("nan"), float("nan")
    a = mannwhitneyu(pos, neg).statistic / (len(pos) * len(neg))
    q1, q2 = a / (2 - a), 2 * a * a / (1 + a)
    se = np.sqrt((a * (1 - a) + (len(pos) - 1) * (q1 - a * a) + (len(neg) - 1) * (q2 - a * a))
                 / (len(pos) * len(neg)))  # fmt: skip
    return float(a), float(se)


def judge(rows: list[dict], chances: list, target: list) -> dict:
    """How the guesses went: AUC and its cautious end, Brier skill against the base rate known
    then, calibration by fifths of the chance, the hit rate when leaning, each half."""
    days = [i for i, c in enumerate(chances) if c is not None and target[i] is not None]
    p = np.array([chances[i] for i in days])
    y = np.array([float(target[i]) for i in days])
    base = np.array([np.nanmean([float(t) for t in target[:i] if t is not None]) for i in days])
    auc, se = _auc(p, y)
    brier, brier0 = float(np.mean((p - y) ** 2)), float(np.mean((base - y) ** 2))
    lean = np.abs(p - 0.5) >= LEAN
    right = (p > 0.5) == (y == 1)
    edges = np.quantile(p, [0.2, 0.4, 0.6, 0.8])
    fifth = np.digitize(p, edges)
    half = len(days) // 2
    halves = [_auc(p[:half], y[:half])[0], _auc(p[half:], y[half:])[0]]
    cautious = auc - 1.645 * se
    by_fifth = [{"chance": round(float(p[fifth == k].mean()), 3),
                 "came": round(float(y[fifth == k].mean()), 3), "days": int((fifth == k).sum())}
                for k in range(5)]  # fmt: skip
    return {"days": len(days), "first": rows[days[0]]["day"], "last": rows[days[-1]]["day"],
            "base": round(float(y.mean()), 3), "auc": round(auc, 4),
            "auc_cautious": round(cautious, 4), "auc_halves": [round(h, 4) for h in halves],
            "brier_skill": round(1 - brier / brier0, 4) if brier0 else None,
            "right": round(float(right.mean()), 4), "leaning_days": int(lean.sum()),
            "right_when_leaning": round(float(right[lean].mean()), 4) if lean.any() else None,
            "by_fifth": by_fifth,
            "educated": bool(cautious > 0.5 and min(halves) > 0.5)}  # fmt: skip


def run(rows: list[dict], log=print) -> dict:
    out = {"made": datetime.now().isoformat(), "days": len(rows), "guesses": {}}
    for name, outcome, test, moment in GUESSES:
        target = [None if r.get(outcome) is None else int(bool(test(r[outcome]))) for r in rows]
        names = known_by(rows, moment)
        chances = walk(rows, names, target)
        found = judge(rows, chances, target)
        found["facts_offered"] = len(names)
        out["guesses"][name] = found
        pairs = zip(rows, chances, strict=True)
        out.setdefault("chances", {})[name] = {r["day"]: c for r, c in pairs if c is not None}
        log(f"  {name}: AUC {found['auc']} (cautious {found['auc_cautious']}, halves "
            f"{found['auc_halves']}), right {found['right']}, when leaning "
            f"{found['right_when_leaning']} on {found['leaning_days']} days"
            f"{'  EDUCATED' if found['educated'] else ''}")  # fmt: skip
    return out


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    rows = factors.recent_rows(args.data)
    found = run(rows)
    found["strategy_pick"] = strategy_pick(args.data, found)
    path = args.data / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found))
    print(f"kept {path}")


# --- part 2: the appropriate strategy, picked by the guessed type of day ---

FOLLOWERS_FILE = Path("research") / "trend-followers-explore.json"
SELLERS = ("afternoon-spread", "breakeven-condor", "calm-condor", "daily-put-spread", "fade-spread",
           "iron-butterfly", "pin-butterfly", "post-news-condor", "vrp-condor")  # fmt: skip
PICK_SHARE = 1 / 3  # the top third of the chances
PICK_MEMORY = 250  # guessed days behind each day's cut
SHUFFLES = 10_000


def family_days(data_dir: Path, names: list[str] | tuple[str, ...]) -> dict[str, float]:
    """Each replayed day's result for a family of strategies (each at its own exits)."""
    out = {}
    for path in sorted((data_dir / "real-prices").glob("2*.json")):
        day = json.loads(path.read_text())
        own = day["results"]["own"]
        out[day["day"]] = float(sum(own[s][2] for s in names if s in own))
    return out


def picked(chances: dict[str, float]) -> dict[str, bool]:
    """Each day picked when its chance is in the top third of the 250 guessed days before it."""
    days = sorted(chances)
    out = {}
    for i, d in enumerate(days):
        before = [chances[x] for x in days[max(0, i - PICK_MEMORY) : i]]
        if len(before) >= 100:
            out[d] = chances[d] >= float(np.quantile(before, 1 - PICK_SHARE))
    return out


def against_chance(results: dict[str, float], picks: dict[str, bool], first: str, last: str,
                   seed: int = 7) -> dict:  # fmt: skip
    days = [d for d in sorted(picks) if first <= d <= last and d in results]
    r = np.array([results[d] for d in days])
    mask = np.array([picks[d] for d in days])
    if not mask.any() or mask.all():
        return {"days": len(days), "picked": int(mask.sum())}
    rng = np.random.default_rng(seed)
    mine = float(r[mask].mean())
    shuffled = np.array([r[rng.permutation(len(r))[: mask.sum()]].mean() for _ in range(SHUFFLES)])
    beats = float(np.mean(shuffled < mine))
    return {"days": len(days), "picked": int(mask.sum()), "picked_mean": round(mine, 2),
            "every_day_mean": round(float(r.mean()), 2),
            "unpicked_mean": round(float(r[~mask].mean()), 2),
            "beats_random": round(beats, 4), "helps": bool(beats >= 0.95)}  # fmt: skip


def strategy_pick(data_dir: Path, found: dict) -> dict:
    followers = list(json.loads((data_dir / FOLLOWERS_FILE).read_text()))
    out = {}
    for family, names, guess in (("trend-followers", followers, "a trend day"),
                                 ("premium sellers", SELLERS, "a quiet day")):  # fmt: skip
        results = family_days(data_dir, names)
        picks = picked(found["chances"][guess])
        out[family] = {span: against_chance(results, picks, a, b) for span, (a, b) in
                       (("2025-2026", ("2025-01-01", "2026-12-31")),
                        ("2023-2024", ("2023-01-01", "2024-12-31")))}  # fmt: skip
        out[family]["members"] = len(names)
    return out


if __name__ == "__main__":
    main()


# --- more tries at direction (docs/MARKET-FACTORS.md) ---

VARIANT_Z = 2.39  # six tries: 1 in 20 divided by six, one-sided


def _trees():
    from sklearn.ensemble import HistGradientBoostingClassifier

    return HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=200,
                                          l2_regularization=1.0, random_state=0)  # fmt: skip


def walk_with(rows, names, target, kind: str) -> list:
    """`walk` with another model: "trees" (gradient boosting) or "shrunk" (C 0.01, 10 facts)."""
    if kind == "trees":
        return walk(rows, names, target, make=_trees)
    return walk(rows, names, target, make=lambda: _logistic(0.01), keep=10)


def variants(rows: list[dict], log=print) -> dict:
    out = {}
    targets = {"session up": ("out_up_oc", lambda v: v),
               "next 5 days up": ("out_5d_open", lambda v: v > 0)}  # fmt: skip
    names = known_by(rows, "open")
    for tname, (outcome, test) in targets.items():
        target = [None if r.get(outcome) is None else int(bool(test(r[outcome]))) for r in rows]
        tries = {"trees": walk_with(rows, names, target, "trees"),
                 "shrunk": walk_with(rows, names, target, "shrunk")}  # fmt: skip
        plain = walk(rows, names, target)
        tries["average"] = [None if a is None or b is None else (a + b) / 2
                            for a, b in zip(plain, tries["trees"], strict=True)]  # fmt: skip
        for kind, chances in tries.items():
            found = judge(rows, chances, target)
            both = [(c, t) for c, t in zip(chances, target, strict=True)
                    if c is not None and t is not None]  # fmt: skip
            auc, se = _auc(np.array([c for c, _ in both]), np.array([t for _, t in both]))
            found["auc_cautious_raised"] = round(auc - VARIANT_Z * se, 4)
            found["educated"] = bool(auc - VARIANT_Z * se > 0.5 and min(found["auc_halves"]) > 0.5)
            out[f"{tname}, {kind}"] = found
            log(f"  {tname}, {kind}: AUC {found['auc']} (raised cautious "
                f"{found['auc_cautious_raised']}, halves {found['auc_halves']}), right "
                f"{found['right']}{'  EDUCATED' if found['educated'] else ''}")  # fmt: skip
    return out
