"""The switching account, on paper from January 2027 (docs/SWITCHING.md, its plan written first;
2026-12-23, the owner: "refine our best strategies to where they change with the market over
time"). Each month it holds the `TOP` strategies that made the most over the last `MEMORY` days
replayed at real option prices (day_kinds.py), and on a day the 9:45 flag calls quiet it opens
nothing from when the flag was made. It's set against not switching: `TOP` average strategies
of the month's list, sitting out the same hours. A second version, `every day`, sits nothing out on
either side. Both are judged.

Its results are worked out from the bot's own paper fills. The evening step (`evening`) makes a
month's choice from the days before it, books each finished day once, and judges the account once
(`judge`) at the `JUDGE_DAYS`th day counted, the owner told then. It changes no trade.

    uv run python -m spy0dte.switching
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from datetime import date, datetime, timedelta
from pathlib import Path

from spy0dte import big_days, day_kinds, history, holidays
from spy0dte.models import ET

SINCE = date(2027, 1, 4)  # the first day: the plan was written before it
TOP = 10
MEMORY = 120  # trading days replayed
STARTED = 0.9  # of the month's list, for a day to count
JUDGE_DAYS = 500
JUDGE_BY = date(2029, 12, 31)  # judged then on fewer, if there are LEAST
LEAST = 250
# Each version: the account's result and ten average strategies', as a day keeps them
VERSIONS = {
    "quiet days sat out": ("switching", "average"),
    "every day": ("switching_all", "average_all"),
}
SIDE = 1 - 0.025 / len(VERSIONS)  # each range's one-sided confidence
SETTLED = timedelta(minutes=5)  # after the close, before a day's fills are read
FILE = Path(history.HISTORY_DIR) / "switching.json"
VERDICT_FILE = Path(history.HISTORY_DIR) / "switching-verdict.json"
TITLE = "SPY bot: the switching account"


# --- the month's ten ---


def _month(day: date) -> str:
    return f"{day:%Y-%m}"


def first_day(month: str) -> date:
    """A month's first trading day."""
    first = date.fromisoformat(f"{month}-01")
    return first if holidays.is_trading_day(first) else holidays.next_trading_day(first)


def _over(day: date, now: datetime) -> bool:
    return now >= holidays.session_close(day) + SETTLED


def ranked(days: list[dict], names: list[str]) -> list[tuple[str, float]]:
    """Every strategy of `names` that traded on `days` (as day_kinds keeps them), by what its
    trades made in all, the most first; a tie goes by name."""
    made: dict[str, float] = {}
    for d in days:
        for k, _opened, _closed, pnl in d["trades"]:
            made[d["names"][k]] = made.get(d["names"][k], 0.0) + pnl
    listed = set(names)
    rows = [(n, round(v, 2)) for n, v in made.items() if n in listed]
    return sorted(rows, key=lambda r: (-r[1], r[0]))


def listed(data_dir: Path, before: date) -> list[str]:
    """The strategies to choose from: replayable, and started by the paper trader on the last day
    before `before` that it ran."""
    from spy0dte.picker import load_trading
    from spy0dte.real_prices import replayable

    day = holidays.previous_trading_day(before)
    for _ in range(10):
        if started := load_trading(data_dir, day):
            return sorted(set(replayable(data_dir)) & set(started))
        day = holidays.previous_trading_day(day)
    return []


def choose(data_dir: Path, month: str, now: datetime) -> tuple[dict | None, str]:
    """The month's ten, from the days before it only; or None and what it waits for."""
    from spy0dte.real_prices import days_to_replay

    first = first_day(month)
    past = [d for d in days_to_replay(data_dir, day_kinds.SINCE) if d < first]
    kept = [(d, day_kinds.kept(data_dir, d)) for d in past[-MEMORY - 30 :]]
    if missing := [str(d) for d, k in kept if k is None]:
        return None, f"{month} waits for the replay of {', '.join(missing[-3:])}"
    days = [k for _, k in kept if "trades" in k][-MEMORY:]
    if len(days) < MEMORY:
        return None, f"{month} has only {len(days)} of the {MEMORY} days it's chosen from"
    names = listed(data_dir, first)
    rows = ranked(days, names)
    if len(rows) < 2 * TOP:
        return None, f"{month} has only {len(rows)} strategies to choose from"
    return {
        "made": now.isoformat(timespec="seconds"),
        "from": days[0]["day"],
        "through": days[-1]["day"],
        "names": [n for n, _ in rows[:TOP]],
        "past": {n: v for n, v in rows[:TOP]},
        "list": names,
    }, ""


# --- a day of the account ---


def quiet_from(data_dir: Path, day: date) -> datetime | None:
    """When the account stopped opening trades: the 9:45 flag's moment on a day it called quiet."""
    path = big_days.flag_path(data_dir, day)
    made = json.loads(path.read_text()) if path.exists() else {}
    return datetime.fromisoformat(made["made_at"]) if made.get("flag") == "quiet" else None


def booked(data_dir: Path, day: date, choice: dict) -> dict:
    """The account's day beside ten average strategies', from the paper fills; or why the day
    doesn't count ("left_out")."""
    from spy0dte.picker import load_trading
    from spy0dte.report import day_result, strategy_logs

    everyone, ten = choice["list"], choice["names"]
    started = set(load_trading(data_dir, day) or ()) & set(everyone)
    out = {"day": str(day), "month": _month(day)}
    if len(started) < STARTED * len(everyone):
        return out | {"left_out": f"the paper trader started {len(started)} of the "
                      f"{len(everyone)} strategies"}  # fmt: skip
    since = quiet_from(data_dir, day)
    logs = strategy_logs(data_dir)
    whole, sat = dict.fromkeys(everyone, 0.0), dict.fromkeys(everyone, 0.0)
    trades = 0
    for name in started & set(logs):
        for t in day_result(logs[name], day).trades:
            whole[name] += t.pnl
            if since is None or t.opened < since:
                sat[name] += t.pnl
                trades += name in ten
    return out | {
        "quiet_from": since and since.isoformat(timespec="seconds"),
        "switching": round(sum(sat[n] for n in ten), 2),
        "average": round(TOP * statistics.fmean(sat.values()), 2),
        "trades": trades,
        "by": {n: round(sat[n], 2) for n in ten},
        "switching_all": round(sum(whole[n] for n in ten), 2),
        "average_all": round(TOP * statistics.fmean(whole.values()), 2),
    }


# --- the one judgment ---


def _side(values: list[float]) -> tuple[float, float]:
    """An average's margin at `SIDE` from separate `values`, and the average."""
    from scipy.stats import t

    n = len(values)
    margin = float(t.ppf(SIDE, n - 1)) * statistics.stdev(values) / math.sqrt(n)
    return margin, statistics.fmean(values)


def reading(days: list[dict], of) -> dict:
    """The average day of `of`, its range (the wider of the one by day and the one by month), and
    each half's average."""
    values = [of(d) for d in days]
    by_day, average = _side(values)
    months: dict[str, float] = {}
    for d, v in zip(days, values, strict=True):
        months[d["month"]] = months.get(d["month"], 0.0) + v - average
    # A month's sum of what its days had beyond the average: their spread is the average's, however
    # the days inside a month hang together (months of unlike length need no weighing).
    m = len(months)
    from scipy.stats import t

    spread = math.sqrt(sum(v * v for v in months.values()) * m / (m - 1)) / len(values)
    margin = max(by_day, float(t.ppf(SIDE, m - 1)) * spread)
    half = len(values) // 2
    halves = [statistics.fmean(values[:half]), statistics.fmean(values[half:])]
    low, high = average - margin, average + margin
    return {
        "per_day": round(average, 2),
        "low": round(low, 2),
        "high": round(high, 2),
        "halves": [round(h, 2) for h in halves],
        "passes": low > 0 and min(halves) > 0,
    }


def judge(days: list[dict], today: date) -> dict:
    """The one judgment, of each version, on the first `JUDGE_DAYS` days counted."""
    days = days[:JUDGE_DAYS]
    versions = {}
    for name, (mine, average) in VERSIONS.items():
        account = reading(days, lambda d, a=mine: d[a])
        gap = reading(days, lambda d, a=mine, b=average: d[a] - d[b])
        verdict = (
            "it works" if account["passes"] and gap["passes"]
            else "switching helps, but it doesn't pay" if gap["passes"]
            else "no better than not switching" if gap["per_day"] <= 0
            else "unclear"
        )  # fmt: skip
        versions[name] = {"account": account, "gap": gap, "verdict": verdict}
    return {"judged": str(today), "days": len(days), "through": days[-1]["day"],
            "versions": versions}  # fmt: skip


def due(days: list[dict], today: date) -> bool:
    return len(days) >= JUDGE_DAYS or (today >= JUDGE_BY and len(days) >= LEAST)


def _dollars(x: float) -> str:
    return f"{'−' if x < 0 else '+'}${abs(x):,.0f}"


def verdict_words(v: dict) -> str:
    """Each version's verdict in a sentence, with its averages."""
    said = [f"Over {v['days']} days of switching each month to the {TOP} best lately."]
    for name, x in v["versions"].items():
        made, ahead = _dollars(x["account"]["per_day"]), _dollars(x["gap"]["per_day"])
        said.append(f"{name.capitalize()}: {x['verdict']} ({made} a day, {ahead} against {TOP} "
                    "average strategies).")  # fmt: skip
    if any(x["verdict"] == "it works" for x in v["versions"].values()):
        said.append("The bar for real money is unchanged.")
    elif all(x["verdict"] == "unclear" for x in v["versions"].values()):
        said.append("That's within luck, so it proves nothing either way.")
    return " ".join(said)


# --- kept each evening ---


def load(data_dir: Path) -> dict | None:
    """The record as last kept (None before it). A damaged one raises: it's never begun again."""
    path = data_dir / FILE
    return json.loads(path.read_text()) if path.exists() else None


def totals(days: list[dict], choices: dict[str, dict]) -> dict:
    """The record added up, in all and by month, for the app."""
    keys = ("switching", "average", "switching_all", "average_all")
    run = peak = drop = 0.0
    for d in days:
        run += d["switching"]
        peak = max(peak, run)
        drop = max(drop, peak - run)
    months = []
    for month, choice in sorted(choices.items()):
        mine = [d for d in days if d["month"] == month]
        by = {n: round(sum(d["by"][n] for d in mine), 2) for n in choice["names"]}
        months.append({"month": month, "days": len(mine), "quiet": _quiet(mine), "by": by}
                      | {k: round(sum(d[k] for d in mine), 2) for k in keys})  # fmt: skip
    return {"days": len(days), "quiet": _quiet(days), "worst_drop": round(drop, 2),
            "months": months} | {k: round(sum(d[k] for d in days), 2) for k in keys}  # fmt: skip


def _quiet(days: list[dict]) -> int:
    return sum(d["quiet_from"] is not None for d in days)


def record(data_dir: Path, now: datetime | None = None) -> tuple[dict, list[str]]:
    """The record brought up to `now`: each month chosen once its last day before is over, each
    day booked once; and what kept one from being done."""
    now = (now or datetime.now(ET)).astimezone(ET)
    found = load(data_dir) or {"choices": {}, "days": [], "left_out": []}
    done = {d["day"] for d in found["days"] + found["left_out"]}
    troubles: list[str] = []
    day = SINCE
    while _over(holidays.previous_trading_day(day), now):
        month = _month(day)
        if month not in found["choices"]:
            choice, trouble = choose(data_dir, month, now)
            if choice is None:
                troubles.append(f"The switching account: {trouble}.")
                break  # the days after wait too, in order
            found["choices"][month] = choice
        if not _over(day, now):
            break
        if str(day) not in done:
            entry = booked(data_dir, day, found["choices"][month])
            found["left_out" if "left_out" in entry else "days"].append(entry)
            if "left_out" in entry:
                troubles.append(f"The switching account leaves out {day}: {entry['left_out']}.")
        day = holidays.next_trading_day(day)
    return found | {
        "since": str(SINCE),
        "top": TOP,
        "memory": MEMORY,
        "judge": {"days": JUDGE_DAYS, "by": str(JUDGE_BY)},
        "totals": totals(found["days"], found["choices"]),
        "made": now.isoformat(timespec="seconds"),
    }, troubles


def desk_line(found: dict) -> str:
    """The record in a sentence or two."""
    if found.get("verdict"):
        return found["verdict"]["words"]
    t = found["totals"]
    if not found["choices"]:
        return f"The switching account starts {SINCE:%B} {SINCE.day}, {SINCE.year}."
    month = max(found["choices"])
    ten = ", ".join(found["choices"][month]["names"][:3])
    said = f"The switching account: {ten} and {TOP - 3} more for {first_day(month):%B}"
    if not t["days"]:
        return f"{said}; no day booked yet."
    return (f"{said}; {_dollars(t['switching'])} over {t['days']} day{'s' * (t['days'] != 1)}, "
            f"against {_dollars(t['average'])} for {TOP} average strategies.")  # fmt: skip


def evening(data_dir: Path, tell=None, now: datetime | None = None) -> tuple[str, list[str]]:
    """The evening step: the record brought up to date and kept, and the one judgment the first
    evening it's due (the owner told then). Returns the record in a sentence, and troubles."""
    now = (now or datetime.now(ET)).astimezone(ET)
    found, troubles = record(data_dir, now)
    kept = data_dir / VERDICT_FILE
    verdict = json.loads(kept.read_text()) if kept.exists() else None
    path = data_dir / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    if verdict is None and due(found["days"], now.date()):
        verdict = judge(found["days"], now.date())
        verdict["words"] = verdict_words(verdict)
        kept.write_text(json.dumps(verdict, indent=1))  # kept before telling: never twice
        if tell is None:
            from spy0dte.notify import notify as tell
        tell(TITLE, verdict["words"])
    found["verdict"] = verdict
    path.write_text(json.dumps(found, indent=1))
    return desk_line(found), troubles


def card(data_dir: Path) -> dict | None:
    """What the app's card shows: the record without its days."""
    found = load(data_dir)
    return found and {
        k: found.get(k) for k in ("since", "top", "memory", "judge", "totals", "verdict", "made")
    } | {"left_out": len(found["left_out"])}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    found = load(args.data) or record(args.data)[0] | {"verdict": None}
    for m in found["totals"]["months"]:
        print(f"{m['month']}  {m['days']} days: {_dollars(m['switching'])}, against "
              f"{_dollars(m['average'])}. {', '.join(m['by'])}")  # fmt: skip
    print(desk_line(found))


if __name__ == "__main__":
    main()
