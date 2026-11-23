"""Level breaks with dealers short gamma: a phone alert when SPY breaks a tight cluster of the
game plan's levels while dealers are short gamma (2026-11-20, at the owner's asking, after
11/17's fall through the pre-market low, S1 and the put wall; docs/LEVEL-BREAKS.md, its rule
and its one judgment written first).

The levels are the game plan's as it stood at 9:45 (`plan.past_plan`): the last day's high, low
and close, the pivots, the pre-market's range, the expected move's ends and dealers' gamma flip
and walls. A cluster is `SIZE` or more of them within `WITHIN` of SPY's 9:45 price of each other
(`clusters`); a break is a 1-minute candle ending `FROM` to `UNTIL` that closes beyond one
after the candle before didn't (`breaks`). Every break is kept with the day's gamma in
data/level-watch/DAY.json; one with dealers short gamma (net below 0 at 9:45) is also sent
(`TITLE`). Live, the service runs `--tick` once a minute while the bot trades, in its own
process, from the bot's own recording, a candle counting once its minute is over and
`recorder.LIVE_BAR_DELAY` has passed.

It's news only: nothing trades on it. It's judged once (`judge`), at the `JUDGE_AT`th break with
dealers short gamma from `LIVE_FROM`: does SPY run further its way in the 30 minutes after than
after the breaks with dealers long gamma?

    uv run python -m spy0dte.level_watch --describe   # the recorded days, in hindsight
    uv run python -m spy0dte.level_watch --judge      # once, at JUDGE_AT short-gamma breaks
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from spy0dte.models import ET

FOLDER = Path("level-watch")
JUDGED_FILE = FOLDER / "judged.json"
TITLE = "SPY bot: level break"
WITHIN = 0.0015  # of SPY's 9:45 price: a cluster's levels are this close together
SIZE = 3  # levels in a cluster, at least
MADE_FROM = time(9, 46)  # the 9:45 levels and gamma are known from here
FROM, UNTIL = time(9, 46), time(15, 30)  # a break candle ends in this window
CLOSE_AT = time(15, 45)  # "to the close": the bot flattens here
GIVE_UP = time(10, 15)  # no 9:45 straddle or gamma by now: no clusters today
FRESH = timedelta(minutes=5)  # a break older than this when first seen (a late start) isn't sent
JUDGE_AT = 30
LIVE_FROM = date(2026, 11, 23)
FIRST_GAMMA = date(2026, 9, 28)  # the first recorded day with dealers' gamma


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / FOLDER / f"{day}.json"


def _read(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


# --- the morning's clusters ---


def named_levels(found: dict) -> list[tuple[str, float]]:
    """The game plan's levels by name, as it stood at 9:45."""
    levels, out = found.get("levels") or {}, []
    if prior := levels.get("prior"):
        out += [("yesterday's high", prior["high"]), ("yesterday's low", prior["low"]),
                ("yesterday's close", prior["close"])]  # fmt: skip
    names = {"P": "the pivot", "R1": "R1", "R2": "R2", "S1": "S1", "S2": "S2"}
    out += [(names[k], v) for k, v in (levels.get("pivots") or {}).items() if k in names]
    if pre := levels.get("premarket"):
        out += [("the pre-market high", pre["high"]), ("the pre-market low", pre["low"])]
    if (move := levels.get("expected")) and "low" in move:
        out += [
            ("the expected move's high", move["high"]),
            ("the expected move's low", move["low"]),
        ]
    gamma = found.get("gamma") or {}
    for key, name in (("flip", "the gamma flip"), ("put_wall", "the put wall"),
                      ("call_wall", "the call wall")):  # fmt: skip
        if gamma.get(key) is not None:
            out.append((name, gamma[key]))
    return [(name, round(float(price), 2)) for name, price in out]


def clusters(levels: list[tuple[str, float]], spot: float, within: float = WITHIN,
             size: int = SIZE) -> list[dict]:  # fmt: skip
    """Runs of `size` or more levels within `within` of `spot` of each other: from the lowest
    up, each run from one level to the last within reach of it, a level in one at most."""
    ordered, out, i = sorted(levels, key=lambda x: x[1]), [], 0
    reach = within * spot
    while i < len(ordered):
        j = i
        while j + 1 < len(ordered) and ordered[j + 1][1] - ordered[i][1] <= reach + 1e-9:
            j += 1
        if j - i + 1 >= size:
            run = ordered[i : j + 1]
            out.append({"low": run[0][1], "high": run[-1][1], "levels": [list(x) for x in run]})
            i = j + 1
        else:
            i += 1
    return out


def morning(data_dir: Path, day: date) -> dict | None:
    """The day's levels, gamma and clusters at 9:45; None until the 9:45 straddle is known."""
    from spy0dte.app import plan

    found = plan.straddle_at(data_dir, day)
    if not found:
        return None
    spot = found[1]
    the_plan = plan.past_plan(data_dir, day)
    gamma = the_plan.get("gamma") or {}
    levels = named_levels(the_plan)
    return {
        "day": str(day),
        "spot": spot,
        "gamma": gamma.get("net"),
        "short": gamma.get("net") is not None and gamma["net"] < 0,
        "levels": [list(x) for x in levels],
        "clusters": clusters(levels, spot),
        "breaks": [],
    }


# --- the breaks ---


def breaks(candles: list, found: list[dict], seen: set | None = None) -> list[dict]:
    """Each cluster's first close beyond it each way, by candles ending FROM to UNTIL."""
    seen, out = set(seen or ()), []
    for prev, c in zip(candles, candles[1:], strict=False):
        if not FROM <= c.end.astimezone(ET).time() <= UNTIL:
            continue
        for k, cl in enumerate(found):
            for way in (-1, 1):
                if (k, way) in seen:
                    continue
                edge = cl["low"] if way < 0 else cl["high"]
                if (c.close - edge) * way > 0 >= (prev.close - edge) * way:
                    seen.add((k, way))
                    out.append({"cluster": k, "way": way, "at": c.end.astimezone(ET).isoformat(),
                                "close": c.close})  # fmt: skip
    return out


def follow(candles: list, brk: dict, cluster: dict) -> dict:
    """What SPY did after a break, its way, in dollars: 30 and 60 minutes on and to 3:45, and
    whether it was back inside the cluster 30 minutes on."""
    at = datetime.fromisoformat(brk["at"])
    by_end = {c.end.astimezone(ET): c for c in candles}
    out: dict = {}
    for label, when in (("30", at + timedelta(minutes=30)), ("60", at + timedelta(minutes=60)),
                        ("close", datetime.combine(at.date(), CLOSE_AT, ET))):  # fmt: skip
        c = by_end.get(when.astimezone(ET))
        out[label] = (
            None if c is None or when <= at else round((c.close - brk["close"]) * brk["way"], 2)
        )
    later = by_end.get((at + timedelta(minutes=30)).astimezone(ET))
    out["back_inside"] = None if later is None else cluster["low"] <= later.close <= cluster["high"]
    return out


def _names(cluster: dict) -> str:
    names = [name for name, _ in sorted(cluster["levels"], key=lambda x: -x[1])]
    return ", ".join(names[:-1]) + f" and {names[-1]}" if len(names) > 1 else names[0]


def message(found: dict, brk: dict) -> str:
    cl = found["clusters"][brk["cluster"]]
    at = datetime.fromisoformat(brk["at"]) - timedelta(minutes=1)  # the candle's own minute
    way = "below" if brk["way"] < 0 else "above"
    edge = f"${cl['low']:.2f}" if brk["way"] < 0 else f"${cl['high']:.2f}"
    return (f"SPY closed {way} {edge} at {at:%-I:%M}, through {_names(cl)} "
            f"(${cl['low']:.2f} to ${cl['high']:.2f}), with dealers short gamma: moves can run "
            "further from here. News only: nothing trades on it.")  # fmt: skip


def tick(data_dir: Path, now: datetime | None = None, send: Callable | None = None) -> str:
    """Once a minute while the bot trades: the morning's clusters from 9:46, then any new break,
    each kept, and sent with dealers short gamma."""
    from spy0dte.app.server import candles_of
    from spy0dte.recorder import LIVE_BAR_DELAY

    now = (now or datetime.now(ET)).astimezone(ET)
    day = now.date()
    if not MADE_FROM <= now.time() <= (datetime.combine(day, UNTIL) + timedelta(minutes=1)).time():
        return "not now"
    path = _path(data_dir, day)
    found = _read(path)
    if found is None:
        found = morning(data_dir, day)
        if found is None:
            if now.time() < GIVE_UP:
                return "the 9:45 straddle isn't known yet"
            found = {"day": str(day), "clusters": [], "breaks": [], "why": "no 9:45 straddle"}
        found["made_at"] = now.isoformat()
        path.parent.mkdir(parents=True, exist_ok=True)
    candles = [c for c in candles_of(data_dir, day) if c.end + LIVE_BAR_DELAY <= now]
    seen = {(b["cluster"], b["way"]) for b in found["breaks"]}
    new = breaks(candles, found["clusters"], seen)
    for brk in new:
        late = now - datetime.fromisoformat(brk["at"]) > FRESH  # (a watch started late)
        brk["sent"] = bool(found.get("short")) and not late
        if brk["sent"]:
            (send or _notify)(TITLE, message(found, brk))
    found["breaks"] += new
    path.write_text(json.dumps(found, indent=1))
    return f"{len(found['clusters'])} clusters, {len(new)} new breaks"


def _notify(title: str, text: str) -> None:
    from spy0dte.notify import notify

    notify(title, text)


# --- described and judged ---


def day_breaks(data_dir: Path, day: date, kept: dict | None = None) -> list[dict]:
    """Every break of a day gone with what followed, from its kept file or worked out again."""
    from spy0dte.app.server import candles_of

    found = kept or morning(data_dir, day)
    if not found or not found.get("clusters"):
        return []
    candles = candles_of(data_dir, day)
    out = []
    for brk in found["breaks"] if kept else breaks(candles, found["clusters"]):
        cl = found["clusters"][brk["cluster"]]
        out.append(brk | {"day": str(day), "short": found["short"], "gamma": found["gamma"],
                          "names": _names(cl)} | follow(candles, brk, cl))  # fmt: skip
    return out


def describe(data_dir: Path, log=print) -> list[dict]:
    """The recorded days with dealers' gamma, through the same rule, in hindsight."""
    days = sorted(date.fromisoformat(p.stem) for p in (data_dir / "options").glob("*.csv"))
    rows = []
    for day in (d for d in days if d >= FIRST_GAMMA):
        try:
            rows += day_breaks(data_dir, day)
        except Exception as e:  # noqa: BLE001  one day's trouble mustn't stop the rest
            log(f"{day}: {type(e).__name__}: {e}")
    return rows


def _mean(values: list) -> float | None:
    values = [v for v in values if v is not None]
    return round(statistics.fmean(values), 2) if values else None


def summary(rows: list[dict]) -> dict:
    out = {}
    for label, keep in (("short", True), ("long", False)):
        mine = [r for r in rows if r["short"] is keep]
        back = [r["back_inside"] for r in mine if r["back_inside"] is not None]
        out[label] = {
            "breaks": len(mine),
            "days": len({r["day"] for r in mine}),
            "after_30": _mean([r["30"] for r in mine]),
            "after_60": _mean([r["60"] for r in mine]),
            "to_close": _mean([r["close"] for r in mine]),
            "back_inside": round(sum(back) / len(back), 2) if back else None,
        }
    return out


def judge(data_dir: Path, rounds: int = 10_000, seed: int = 0) -> dict:
    """Once, at JUDGE_AT short-gamma breaks from LIVE_FROM: the 30 minutes after, short gamma
    against long, the difference's cautious end by bootstrap of days. Refused once run."""
    if (data_dir / JUDGED_FILE).exists():
        raise SystemExit("judged already: it's judged once")
    rows = []
    for path in sorted((data_dir / FOLDER).glob("????-??-??.json")):
        day = date.fromisoformat(path.stem)
        if day >= LIVE_FROM and (kept := _read(path)):
            rows += [r for r in day_breaks(data_dir, day, kept) if r["30"] is not None]
    short = [r for r in rows if r["short"]]
    if len(short) < JUDGE_AT:
        return {"too_early": True, "short_breaks": len(short), "judge_at": JUDGE_AT}
    by_day: dict[str, list] = {}
    for r in rows:
        by_day.setdefault(r["day"], []).append(r)
    days, rng = sorted(by_day), random.Random(seed)

    def gap(chosen: list[str]) -> float | None:
        picked = [r for d in chosen for r in by_day[d]]
        s = [r["30"] for r in picked if r["short"]]
        lo = [r["30"] for r in picked if not r["short"]]
        return statistics.fmean(s) - statistics.fmean(lo) if s and lo else None

    found = gap(days)
    draws = sorted(
        g for _ in range(rounds) if (g := gap(rng.choices(days, k=len(days)))) is not None
    )
    low = draws[int(0.05 * len(draws))] if draws else None
    result = {
        "judged_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "summary": summary(rows),
        "gap_30": round(found, 2) if found is not None else None,
        "cautious_end": round(low, 2) if low is not None else None,
        "passed": low is not None and low > 0,
    }
    (data_dir / JUDGED_FILE).write_text(json.dumps(result, indent=1))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--tick", action="store_true", help="what the service runs each minute")
    parser.add_argument("--describe", action="store_true")
    parser.add_argument("--judge", action="store_true")
    args = parser.parse_args()
    if args.tick:
        print(f"{datetime.now(ET):%H:%M:%S}  level watch: {tick(args.data)}")
    if args.describe:
        rows = describe(args.data)
        print(json.dumps(summary(rows), indent=1))
        for r in rows:
            print(r["day"], r["at"][11:16], "short" if r["short"] else "long ", r["way"],
                  r["30"], r["60"], r["close"], r["back_inside"], r["names"])  # fmt: skip
    if args.judge:
        print(json.dumps(judge(args.data), indent=1))


if __name__ == "__main__":
    main()
