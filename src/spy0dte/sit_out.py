"""Sitting out the rest of a day that won't trend (docs/SIT-OUT.md, 2026-11-23, the owner: "find
these sort of patterns that can help us determine if a day is not worth trading ... just sit
certain days out").

The bot's day is decided by how straight SPY's session runs: on the choppiest fifth of days since
2023 the strategies lost on 99 days in 100, on the straightest fifth they made money on 91. A big
opening gap says nothing about it. The one lead found on the exploring years was the morning
model's chance of a trend day by 10:30 (day_types.py): on the days it gave the least chance, the
strategies lost about $1,400 a day.

The rule, fixed in docs/SIT-OUT.md before the check:
- At 10:30, the chance of a trend day from the facts the bot can get live by then
  (`names`: day_types' 10:30 facts less `LIVE_EXCLUDED`), each day from a model fitted on the
  days before only (day_types.walk, refitted every 21 days, its 8 strongest facts chosen on the
  training days alone).
- A day is flagged when that chance is below the lowest `SHARE` of the `MEMORY` forecast days
  before it (`flags`): a cutoff set by the past alone.
- On a flagged day, no new entries from `ACT_FROM` (10:46: every 10:30 fact is in hand by then,
  even from a source that runs 15 minutes late). Trades already open, and those before, stay.

Judged on every strategy as it trades now, at real option prices (once_a_day.py's replay): the
money saved by leaving out the flagged days' trades opened from 10:46 on, against leaving out
the same trades on as many days picked at random (`judge`), since while the average trade loses
any skipping saves something. Explored on 2023-2024 (`EXPLORE`); a check on 2025 to 2026-11-13
(`check`, refused once run) at a bar raised for every version looked at and for the day-type
checks already run on those days (`TRIED`), saving more than chance in each of the two years.

Explored on 2026-11-23: not ahead of chance even there (p 0.10), so the check wasn't run and
2025-2026 stay unspent for this rule. It only measures: nothing trades on it.

    uv run python -m spy0dte.sit_out --explore | --check
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

import numpy as np

from spy0dte import day_types, once_a_day

FACTS_AT = "1030"
ACT_FROM = 76  # minutes after 9:30: 10:46
SHARE = 0.2  # the lowest fifth of trend chances
MEMORY = 250  # forecast days whose chances set the cutoff
MIN_MEMORY = 60  # fewer before: no flag
EXPLORE = (date(2023, 1, 1), date(2024, 12, 31))
CHECK = (date(2025, 1, 1), date(2026, 11, 13))
# Every version looked at on these days: 12 on 2023-2024 before this rule was fixed (2026-11-23:
# four rules at three times of the morning), this one, 3 more after it to see what weakened it,
# and the two day-type checks already run on 2025-2026.
TRIED = 18
ALPHA = 0.05
DRAWS = 10_000
FOLDER = Path("research") / "sit-out"
EXPLORE_FILE = FOLDER / "explore.json"
CHECK_FILE = FOLDER / "check.json"


def names(rows: list[dict]) -> list[str]:
    """The facts the bot can have live by 10:30."""
    return [n for n in day_types.facts_known(rows, FACTS_AT) if n not in day_types.LIVE_EXCLUDED]


def chances(rows: list[dict]) -> dict[str, float]:
    """Each day's chance of a trend day at 10:30, walk-forward (days with no forecast left out)."""
    types = day_types.walk(rows, names(rows), "type", "linear", 8)
    return {r["day"]: float(t[2]) for r, t in zip(rows, types, strict=True) if t is not None}


def flags(by_day: dict[str, float]) -> dict[str, bool]:
    """Each forecast day: is its chance below the lowest `SHARE` of the forecasts before it?"""
    days = sorted(by_day)
    out = {}
    for k, day in enumerate(days):
        before = [by_day[d] for d in days[max(0, k - MEMORY) : k]]
        if len(before) < MIN_MEMORY:
            continue
        out[day] = by_day[day] < float(np.quantile(before, SHARE))
    return out


def late_results(data_dir: Path) -> dict[str, float]:
    """Each replayed day: every strategy's trades opened from `ACT_FROM` on, added up."""
    out = {}
    for path in sorted((data_dir / once_a_day.DAYS).glob("*.json")):
        d = json.loads(path.read_text())
        out[d["day"]] = round(sum(t[3] for t in d["trades"] if t[1] >= ACT_FROM), 2)
    return out


def judge(flagged: dict[str, bool], late: dict[str, float], first: date, last: date,
          seed: int = 0) -> dict:  # fmt: skip
    """The money saved by leaving out the flagged days' late trades, against as many days
    picked at random, overall and by year."""
    days = [d for d in sorted(flagged) if d in late and first <= date.fromisoformat(d) <= last]
    pnl = np.array([late[d] for d in days])
    flag = np.array([flagged[d] for d in days])
    n = int(flag.sum())
    rng = np.random.default_rng(seed)
    out = {"days": len(days), "flagged": n, "from": days[0] if days else None,
           "to": days[-1] if days else None}  # fmt: skip
    if not n:
        return out | {"saved": 0.0, "p": 1.0}
    saved = float(-pnl[flag].sum())
    draws = np.array([-pnl[rng.choice(len(days), n, replace=False)].sum() for _ in range(DRAWS)])
    out |= {
        "saved": round(saved, 2),
        "random_mean": round(float(draws.mean()), 2),
        "beyond_chance": round(saved - float(draws.mean()), 2),
        "p": round(float((draws >= saved).mean()), 4),
        "flagged_day": round(float(pnl[flag].mean()), 2),
        "other_day": round(float(pnl[~flag].mean()), 2) if n < len(days) else None,
    }
    years = {}
    for year in sorted({d[:4] for d in days}):
        inside = np.array([d.startswith(year) for d in days])
        k = int((flag & inside).sum())
        if not k:
            years[year] = {"flagged": 0}
            continue
        mine = float(-pnl[flag & inside].sum())
        pool = np.nonzero(inside)[0]
        picks = [-pnl[rng.choice(pool, k, replace=False)].sum() for _ in range(DRAWS // 5)]
        years[year] = {"days": int(inside.sum()), "flagged": k, "saved": round(mine, 2),
                       "random_mean": round(float(np.mean(picks)), 2)}  # fmt: skip
    return out | {"years": years}


def _flags(data_dir: Path) -> tuple[dict[str, bool], dict[str, float]]:
    rows = json.loads((data_dir / day_types.LIVE_FACTS).read_text())
    by_day = chances(rows)
    return flags(by_day), by_day


def explore(data_dir: Path) -> dict:
    """The rule on the exploring years, as often as needed."""
    flagged, by_day = _flags(data_dir)
    result = judge(flagged, late_results(data_dir), *EXPLORE)
    result["rule"] = _rule()
    path = data_dir / EXPLORE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1))
    return result


def _rule() -> dict:
    return {"facts_at": FACTS_AT, "act_from": "10:46", "share": SHARE, "memory": MEMORY,
            "tried": TRIED, "bar": round(ALPHA / TRIED, 5)}  # fmt: skip


def passes(result: dict) -> bool:
    """Beyond chance at the raised bar, and more than chance in each year."""
    years = result.get("years", {})
    each = all(y.get("flagged") and y["saved"] > y["random_mean"] for y in years.values())
    return result.get("p", 1.0) < ALPHA / TRIED and bool(years) and each


def check(data_dir: Path) -> dict:
    """The one check, on 2025 to 2026-11-13. Refused once run."""
    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run already ({path}): it's never run again.")
    flagged, _ = _flags(data_dir)
    result = judge(flagged, late_results(data_dir), *CHECK)
    result["rule"] = _rule()
    result["passed"] = passes(result)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1))
    return result


def words(result: dict) -> str:
    if "saved" not in result:
        return "No days to judge."
    lines = [
        f"{result['days']} days from {result['from']} to {result['to']}, "
        f"{result['flagged']} flagged.",
        f"Leaving out the flagged days' trades from 10:46 saved ${result['saved']:,.0f}; as many "
        f"random days saved ${result.get('random_mean', 0):,.0f} on average (p {result['p']}).",
    ]
    if result.get("flagged_day") is not None:
        lines.append(f"Those trades made ${result['flagged_day']:,.0f} a flagged day, against "
                     f"${result['other_day']:,.0f} a day otherwise.")  # fmt: skip
    for year, y in result.get("years", {}).items():
        if y.get("flagged"):
            lines.append(
                f"  {year}: {y['flagged']} of {y['days']} days flagged, saved "
                f"${y['saved']:,.0f} against ${y['random_mean']:,.0f} at random"
            )
    if "passed" in result:
        lines.append("Passed." if result["passed"] else "Didn't pass.")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Sitting out the rest of a day that won't trend.")
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    if args.check:
        print(words(check(args.data)))
    else:
        print(words(explore(args.data)))


if __name__ == "__main__":
    main()
