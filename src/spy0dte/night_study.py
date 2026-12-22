"""SPY's night and the 9:45 big-day flag (docs/OVERNIGHT-SESSION.md, its facts and its one
judgment written first; 2026-12-22, the owner's "do 6").

Since 2026-12-06 SPY trades through the night. From each trading day's file in data/overnight/
(overnight_session.py: SPY's minutes from the last close to 9:30), the facts known by 9:30
(`raw`): the night's range, volume and size (8 PM to 4 AM), the whole span's range, and the
volume before the open (4:00 to 9:30). Each is set against its mean over the `USUAL` nights
before (at least `LEAST`; the night's own facts only from nights that traded), in `facts_from`.

They're judged once (`judge`) as the futures are (futures_morning.py, whose fitting and scoring
this uses): the flag's chance with the night's range and volume (`MODEL`) against the flag alone,
by AUC on whether the day was big, the gain's cautious end by a paired bootstrap of days. It runs
the evening the `JUDGE_DAYS`-th day from `JUDGED_FROM` has the facts and the flag's record, and is
refused after. Only days to come can test it: no year of history has a night session. It only
measures.

    uv run python -m spy0dte.night_study       # where it stands
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import random
from datetime import UTC, date, datetime
from pathlib import Path

from spy0dte.models import ET

OVERNIGHT = Path("overnight")
JUDGED_FILE = Path("research") / "night-study-judged.json"
USUAL, LEAST = 20, 15  # nights before for the usual; at least this many
JUDGE_DAYS, FIT_FROM = 60, 30
JUDGED_FROM = date(2026, 12, 23)  # the first trading day after the plan was written
FACTS = ("N_night_range", "N_night_volume", "N_night_size", "N_span_range", "N_pre_volume")
MODEL = ("N_night_range", "N_night_volume")  # with the flag's chance, fixed before looking
NIGHT_FACTS = {"night_range", "night_volume", "night_size"}  # need a night that traded
OPENERS = ("gap-and-go", "gap-fill", "orb-5", "orb-30", "orb-day", "orb-htf", "orb-failure")
NIGHTS_BEGAN = date(2026, 12, 7)  # the first trading day with a night session


def _part(moment: datetime) -> str:
    from spy0dte.overnight_session import part_of

    return part_of(moment)


def raw(path: Path) -> dict | None:
    """SPY's night from one day's file: the facts' raw values, and what the app shows."""
    rows = []
    with contextlib.suppress(OSError), path.open(newline="") as f:
        for r in csv.DictReader(f):
            if r["symbol"] == "SPY":
                rows.append((datetime.fromisoformat(r["start"]), float(r["open"]),
                             float(r["high"]), float(r["low"]), float(r["close"]),
                             float(r["volume"])))  # fmt: skip
    if not rows or rows[0][1] <= 0:
        return None
    rows.sort()
    ref = rows[0][1]  # the first price after the last close
    night = [r for r in rows if _part(r[0]) == "night"]
    pre = [r for r in rows if _part(r[0]) == "before the open"]
    out = {
        "ref": ref,
        "night_minutes": len(night),
        "night_volume": sum(r[5] for r in night),
        "night_range": (max(r[2] for r in night) - min(r[3] for r in night)) / ref
        if night
        else 0.0,
        "night_size": abs(night[-1][4] / ref - 1) if night else 0.0,
        "span_range": (max(r[2] for r in rows) - min(r[3] for r in rows)) / ref,
        "pre_volume": sum(r[5] for r in pre),
        "last": rows[-1][4],
        "last_at": rows[-1][0].astimezone(ET).strftime("%H:%M"),
    }
    if night:
        hi = max(night, key=lambda r: r[2])
        lo = min(night, key=lambda r: r[3])
        out |= {"night_high": hi[2], "night_high_at": hi[0].astimezone(ET).strftime("%H:%M"),
                "night_low": lo[3], "night_low_at": lo[0].astimezone(ET).strftime("%H:%M"),
                "night_close": night[-1][4]}  # fmt: skip
    return out


def facts_from(raws: list[tuple[str, dict]]) -> dict[str, dict]:
    """Each day's facts, every raw value over its mean of the nights before (the night's own only
    from nights that traded); None where too few nights stand behind it."""

    def mean(values: list[float]) -> float | None:
        return sum(values) / len(values) if values else None

    out: dict[str, dict] = {}
    for i, (day, now) in enumerate(raws):
        facts: dict = {}
        for key in ("night_range", "night_volume", "night_size", "span_range", "pre_volume"):
            before = [r[key] for _, r in raws[:i]
                      if key not in NIGHT_FACTS or r["night_minutes"] > 0][-USUAL:]  # fmt: skip
            usual = mean(before) if len(before) >= LEAST else None
            usable = key not in NIGHT_FACTS or now["night_minutes"] > 0
            facts[f"N_{key}"] = now[key] / usual if usual and usable else None
        out[day] = facts
    return out


def raws_of(data_dir: Path) -> list[tuple[str, dict]]:
    out = []
    for path in sorted((data_dir / OVERNIGHT).glob("????-??-??.csv")):
        if (found := raw(path)) is not None:
            out.append((path.stem, found))
    return out


def all_facts(data_dir: Path) -> dict[str, dict]:
    return facts_from(raws_of(data_dir))


def table(data_dir: Path) -> list[dict]:
    """Each judged day with the facts, the flag's chance and what came, in order."""
    from spy0dte import big_days

    forward = {}
    with contextlib.suppress(OSError, ValueError):
        forward = json.loads((data_dir / big_days.FORWARD).read_text())
    facts = all_facts(data_dir)
    out = []
    for day in sorted(facts):
        f, flag = facts[day], forward.get(day) or {}
        if day < str(JUDGED_FROM) or not all(f.get(k) is not None for k in MODEL):
            continue
        if "big" in flag and "chance" in flag:
            out.append({"day": day, "chance": flag["chance"], "big": int(flag["big"])} | f)
    return out


def openers(data_dir: Path) -> dict:
    """Described: the opening strategies' backtested result a trade before and after the nights
    began, from the scoreboard's recorded days."""
    from spy0dte.scoreboard import load_saved

    table_ = load_saved(data_dir)
    out = {}
    for name in OPENERS:
        parts = {"before": [0, 0.0], "after": [0, 0.0]}
        for day, scores in table_.items():
            if name in scores:
                side = parts["after" if day >= NIGHTS_BEGAN else "before"]
                side[0] += scores[name].trades
                side[1] += scores[name].pnl
        out[name] = {k: {"trades": v[0], "per_trade": round(v[1] / v[0], 2) if v[0] else None}
                     for k, v in parts.items()}  # fmt: skip
    return out


def reading(data_dir: Path, day: date) -> dict:
    """What the app's Today page shows of the night before `day`: the evening's whole file, or the
    morning's fetch before then (overnight_session.morning). Its move and parts, the night's
    range, high and low, and each against the usual once `LEAST` nights stand behind it.
    Information only: the judgment says whether it tells anything."""
    from spy0dte.overnight_session import MORNING, parts

    whole = data_dir / OVERNIGHT / f"{day}.csv"
    early = data_dir / OVERNIGHT / MORNING / f"{day}.csv"
    path, source = (whole, "evening") if whole.exists() else (early, "morning")
    now = raw(path) if path.exists() else None
    if now is None:
        return {"day": str(day), "found": False, "nights_began": str(NIGHTS_BEGAN)}
    rows = []
    with path.open(newline="") as f:
        rows = [r for r in csv.reader(f)][1:]
    spy = sorted((r for r in rows if r[0] == "SPY"), key=lambda r: r[1])
    before = [(d, r) for d, r in raws_of(data_dir) if d < str(day)]
    facts = facts_from([*before, (str(day), now)])[str(day)]
    nights = [r for _, r in before if r["night_minutes"] > 0][-USUAL:]
    step = max(1, len(spy) // 120)
    path_ = [round((float(r[5]) / now["ref"] - 1) * 100, 3) for r in spy[::step]]
    night = {k: now.get(f"night_{k}") for k in ("minutes", "volume", "range", "size", "high",
                                                  "high_at", "low", "low_at", "close")}  # fmt: skip
    return {
        "day": str(day), "found": True, "source": source, "as_of": now["last_at"],
        "move": round(now["last"] / now["ref"] - 1, 5), "ref": now["ref"], "last": now["last"],
        "night": night, "span_range": round(now["span_range"], 5),
        "pre_volume": now["pre_volume"], "minutes": parts(rows),
        "vs_usual": {k: round(facts[f"N_{k}"], 2) if facts.get(f"N_{k}") else None
                     for k in ("night_range", "night_volume", "pre_volume")},
        "nights_behind": len(nights), "usual_from": LEAST, "path": path_,
        "nights_began": str(NIGHTS_BEGAN), "judge_at": JUDGE_DAYS,
    }  # fmt: skip


def judge(data_dir: Path, rounds: int = 5000, seed: int = 0) -> dict:
    """Once, at JUDGE_DAYS days: the flag's chance with the night (fitted on the days before
    each day only, from its FIT_FROM-th) against the flag alone, by AUC, the gain's cautious end
    by a paired bootstrap of days. Refused once run."""
    from spy0dte.futures_morning import _fit, _logit, _standard, auc

    if (data_dir / JUDGED_FILE).exists():
        raise SystemExit("judged already: it's judged once")
    rows = table(data_dir)
    if len(rows) < JUDGE_DAYS:
        return {"too_early": True, "days": len(rows), "judge_at": JUDGE_DAYS}
    rows = rows[:JUDGE_DAYS]
    xs = [[_logit(r["chance"]), *(r[k] for k in MODEL)] for r in rows]
    ys = [r["big"] for r in rows]
    with_n, alone, kept = [], [], []
    for i in range(FIT_FROM, len(rows)):
        if len(set(ys[:i])) < 2:
            continue
        means, sds = _standard(xs[:i])
        z = [[(x - m) / s for x, m, s in zip(row, means, sds, strict=True)] for row in xs[: i + 1]]
        w = _fit(z[:i], ys[:i])
        with_n.append(w[0] + sum(a * b for a, b in zip(w[1:], z[i], strict=True)))
        alone.append(rows[i]["chance"])
        kept.append(ys[i])
    gain = (auc(with_n, kept) or 0.5) - (auc(alone, kept) or 0.5)
    rng, idx, gains = random.Random(seed), list(range(len(kept))), []
    for _ in range(rounds):
        pick = [rng.choice(idx) for _ in idx]
        a = auc([with_n[i] for i in pick], [kept[i] for i in pick])
        b = auc([alone[i] for i in pick], [kept[i] for i in pick])
        if a is not None and b is not None:
            gains.append(a - b)
    gains.sort()
    low = gains[int(0.05 * len(gains))] if gains else None
    raws = dict(raws_of(data_dir))
    began = str(NIGHTS_BEGAN)
    pre = {"before": [r["pre_volume"] for d, r in raws.items() if d < began],
           "after": [r["pre_volume"] for d, r in raws.items() if d >= began]}  # fmt: skip
    result = {
        "judged_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "days": len(rows), "judged_days": len(kept),
        "auc_flag": auc(alone, kept), "auc_with_night": auc(with_n, kept),
        "gain": round(gain, 3), "cautious_end": round(low, 3) if low is not None else None,
        "adds": low is not None and low > 0,
        "described": {
            "facts_auc": {k: auc([r[k] for r in rows], ys) for k in FACTS
                          if all(r.get(k) is not None for r in rows)},
            "openers": openers(data_dir),
            "pre_volume_mean": {k: round(sum(v) / len(v)) if v else None for k, v in pre.items()},
        },
    }  # fmt: skip
    path = data_dir / JUDGED_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1))
    return result


def said(result: dict) -> str:
    if result.get("too_early"):
        return (f"SPY's night and the 9:45 flag: {result['days']} of {result['judge_at']} days "
                "in; judged once they're all in.")  # fmt: skip
    verdict = "adds to it" if result["adds"] else "doesn't add to it, beyond luck"
    return (
        f"SPY's night {verdict}: over {result['judged_days']} days the flag's AUC "
        f"{result['auc_flag']:.2f}, with the night {result['auc_with_night']:.2f} (the gain's "
        f"cautious end {result['cautious_end']:+.3f}). News only: nothing trades on it."
    )


def evening(data_dir: Path, tell=None) -> str:
    """The evening step: where it stands, and the one judgment the first evening it's due."""
    if (data_dir / JUDGED_FILE).exists():
        return "SPY's night and the 9:45 flag: judged already."
    result = judge(data_dir)
    words = said(result)
    if not result.get("too_early"):
        if tell is None:
            from spy0dte.notify import notify as tell
        tell("SPY bot: SPY's night and the big-day flag", words)
    return words


def main() -> None:
    parser = argparse.ArgumentParser(description="SPY's night and the 9:45 big-day flag")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    rows = table(args.data)
    print(f"{len(rows)} of {JUDGE_DAYS} judged days have the facts and the flag's record.")


if __name__ == "__main__":
    main()
