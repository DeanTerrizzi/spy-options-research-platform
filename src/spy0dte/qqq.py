"""The strategies on QQQ (docs/QQQ.md, its plan written first; 2026-11-28, the owner's "sure" to
testing the ideas from a ChatGPT review: SPY and QQQ "tested separately").

QQQ is a market none of the strategies was built, tuned or chosen on. Every replayable strategy,
unchanged, at its exits on `AS_OF`, is replayed through the bot's own engine at QQQ's real option
prices (real_prices.py's replay, through book_filter.record_day) on a data folder of its own
(`DATA`) where QQQ stands in for SPY: its candles saved under SPY's name (`fetch_minutes`), its
options under SPY's symbols at QQQ's strikes (`prepare`), and the VIX family's minutes and the
economic calendar linked from the bot's own folder. The trading code and the bot's own data are
untouched. Each strategy is judged once on `CHECK` (`check`, refused once run), by real_prices.py's
rule allowing for every strategy judged; one that passes is judged once more on QQQ's 2020-2022
(`holdout`). It only measures.

    uv run python -m spy0dte.qqq --minutes | --prepare | --replay | --check | --holdout
"""

from __future__ import annotations

import argparse
import json
import statistics
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, time, timedelta
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from spy0dte import history, thetadata
from spy0dte.models import ET

METHOD = 1  # raise when what's replayed or kept changes
FOLDER = Path("research") / "qqq"
DATA = FOLDER / "data"  # laid out as a data folder, QQQ standing in for SPY
DAYS = FOLDER / "days"
CHECK_FILE = FOLDER / "check.json"
HOLDOUT_FILE = FOLDER / "holdout.json"
AS_OF = date(2026, 11, 27)  # the exits each strategy trades on this day: as they trade now
CHECK = (date(2023, 1, 3), date(2026, 11, 25))
HOLDOUT = (date(2020, 1, 1), date(2022, 12, 31))  # Mondays, Wednesdays and Fridays then
MINUTES_FROM = date(2019, 10, 1)  # the look-back's first days, before the first replayed
MIN_TRADES = 100
BIG_SHARE = 0.2  # described: the biggest fifth of days by QQQ's range
LINKED = (*history.INDEXES,)  # the VIX family's minutes, the bot's own


def data_dir_of(data_dir: Path) -> Path:
    return data_dir / DATA


# --- the data folder ---


def fetch_minutes(data_dir: Path, keys=None, get=None, log=print) -> int:
    """QQQ's minutes from Alpaca (split-adjusted, as SPY's), from `MINUTES_FROM`, saved under
    SPY's name in the QQQ folder. Returns the days saved there."""
    keys = keys or history.alpaca_keys()
    if keys is None:
        log("No Alpaca keys: set them up with spy0dte-history --alpaca-keys.")
        return 0
    out = data_dir_of(data_dir)
    saved = history.saved_days(out, "SPY", history.ALPACA)
    first = saved[-1] if saved and saved[0] <= MINUTES_FROM + timedelta(days=7) else MINUTES_FROM
    begin = datetime.combine(first, time(0), tzinfo=ET)
    end = datetime.now(ET) - history.ALPACA_LATEST
    extra = {"get": get} if get else {}
    for bars in history.alpaca_pages("QQQ", begin, end, keys, adjustment="split", **extra):
        if bars:
            history.save_minutes(out, "SPY", bars, history.ALPACA)
    days = len(history.saved_days(out, "SPY", history.ALPACA))
    log(f"QQQ: {days} days of minutes saved.")
    return days


def as_spy(symbol: str) -> str:
    """A QQQ option's symbol written as SPY's (QQQ230315C00247000 -> SPY230315C00247000)."""
    return "SPY" + symbol[3:] if symbol.startswith("QQQ") else symbol


def prepare(data_dir: Path, log=print) -> int:
    """Lays out the QQQ folder: QQQ's kept option minutes under SPY's symbols, and links to the
    bot's own VIX family minutes and economic calendar. Returns the option days written."""
    out = data_dir_of(data_dir)
    for name in LINKED:
        link, target = out / history.HISTORY_DIR / name, data_dir / history.HISTORY_DIR / name
        link.parent.mkdir(parents=True, exist_ok=True)
        if not link.exists() and target.exists():
            link.symlink_to(target.resolve())
    events = data_dir / "events.csv"
    if events.exists() and not (out / "events.csv").exists():
        (out / "events.csv").symlink_to(events.resolve())
    source = data_dir / thetadata.QQQ_FOLDER
    folder = out / thetadata.FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    written = 0
    for path in sorted(source.glob("*.npz")):
        target = folder / path.name
        if target.exists():
            continue
        with np.load(path, allow_pickle=False) as z:
            symbols = np.array([as_spy(str(s)) for s in z["symbols"]])
            partial = target.with_suffix(".part.npz")
            np.savez_compressed(partial, symbols=symbols, minutes=z["minutes"], quotes=z["quotes"])
        partial.replace(target)
        written += 1
    log(f"{written} days of QQQ's options laid out.")
    return written


# --- the replay ---


def strategies(data_dir: Path) -> tuple[list[str], dict]:
    from spy0dte import exits
    from spy0dte.real_prices import replayable

    names = sorted(replayable(data_dir))
    found = exits.in_force(data_dir, AS_OF)
    return names, {n: found.get(n) for n in names}


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-q{METHOD}"


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / DAYS / f"{day}.json"


def _load(path: Path, current: str, names: list[str]) -> dict | None:
    try:
        kept = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if kept.get("version") != current or not set(names) <= set(kept.get("asked", ())):
        return None
    return kept


def _run(qqq_dir: Path, day: date, names: list[str], chosen: dict):
    from spy0dte.book_filter import record_day

    try:
        found = record_day(qqq_dir, day, names, chosen)
        if found is not None:
            found["range"] = day_range(qqq_dir, day)
        return day, found
    except Exception as e:  # one bad day mustn't stop the rest
        return day, {"error": f"{type(e).__name__}: {e}"}


def day_range(qqq_dir: Path, day: date) -> float | None:
    return history.day_range(history.spy_minutes(qqq_dir, day)[1])


def days_in(data_dir: Path, span: tuple[date, date]) -> list[date]:
    from spy0dte.real_prices import days_to_replay

    return days_to_replay(data_dir_of(data_dir), *span)


def replay(data_dir: Path, span: tuple[date, date] = CHECK, log=print, processes: int = 6) -> int:
    """Replays and keeps every QQQ day of `span` not kept for this code."""
    names, chosen = strategies(data_dir)
    current = version()
    todo = [d for d in days_in(data_dir, span) if _load(_path(data_dir, d), current, names) is None]
    if not todo:
        return 0
    log(f"Replaying {len(names)} strategies on {len(todo)} QQQ days...")
    (data_dir / DAYS).mkdir(parents=True, exist_ok=True)
    qqq_dir = data_dir_of(data_dir)
    args = ([qqq_dir] * len(todo), todo, [names] * len(todo), [chosen] * len(todo))
    done = 0
    with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
        for n, (day, found) in enumerate(pool.map(_run, *args), 1):
            if found is not None and "error" in found:
                log(f"  {day}: {found['error']}")
            elif found is not None:
                _path(data_dir, day).write_text(json.dumps(found | {"version": current}))
                done += 1
            if n % 25 == 0 or n == len(todo):
                log(f"  {n} of {len(todo)} days")
    return done


def kept_days(data_dir: Path, span: tuple[date, date]) -> list[dict]:
    names, _ = strategies(data_dir)
    current = version()
    out = []
    for day in days_in(data_dir, span):
        if (kept := _load(_path(data_dir, day), current, names)) is not None:
            out.append(kept)
    return out


# --- judged ---


def _halves(values: list[float]) -> list[float | None]:
    half = len(values) // 2
    return [round(statistics.fmean(p), 2) if p else None for p in (values[:half], values[half:])]


def by_strategy(days: list[dict]) -> dict[str, list[tuple[str, int, float]]]:
    """Each strategy's days, in order: (day, trades, total after fees), a day it ran but didn't
    trade counting as 0."""
    out: dict[str, list[tuple[str, int, float]]] = {}
    for d in days:
        counts: dict[int, list[float]] = {}
        for k, _minute, _way, pnl in d["trades"]:
            counts.setdefault(k, []).append(pnl)
        for k, name in enumerate(d["names"]):
            pnls = counts.get(k, [])
            out.setdefault(name, []).append((d["day"], len(pnls), round(sum(pnls), 2)))
    return out


def judge(days: list[dict], spy: dict[str, dict[str, float]] | None = None) -> dict:
    """Every strategy judged by real_prices.py's rule, allowing for every strategy judged, with
    at least `MIN_TRADES`; all of them together, by year, and the biggest fifth of days
    described; each beside its SPY result on the same days where `spy` has it."""
    from spy0dte.reward_risk import _judged

    rows = by_strategy(days)
    tried = len(rows)
    ranges = sorted(d["range"] for d in days if d.get("range") is not None)
    big = ranges[int(len(ranges) * (1 - BIG_SHARE))] if ranges else None
    is_big = {d["day"]: big is not None and (d.get("range") or 0) >= big for d in days}
    out = []
    for name, series in sorted(rows.items()):
        per_day = [p for _, _, p in series]
        trades = sum(n for _, n, _ in series)
        row = {"name": name} | _judged(per_day, tried)
        row["halves"] = _halves(per_day)
        row["trades"] = trades
        row["net"] = round(sum(per_day), 2)
        row["per_trade"] = round(sum(per_day) / trades, 2) if trades else None
        up = all(h is not None and h > 0 for h in row["halves"])
        row["makes money"] = bool(row["verdict"] == "helps" and trades >= MIN_TRADES and up)
        row["big_days"] = round(sum(p for d, _, p in series if is_big.get(d)), 2)
        row["by_year"] = {}
        for d, _, p in series:
            row["by_year"][d[:4]] = round(row["by_year"].get(d[:4], 0.0) + p, 2)
        if spy is not None and name in spy:
            row["spy_same_days"] = round(sum(spy[name].get(d, 0.0) for d, _, _ in series), 2)
        out.append(row)
    totals = [sum(t[3] for t in d["trades"]) for d in days]
    together = {
        "per_day": round(statistics.fmean(totals), 2) if totals else None,
        "net": round(sum(totals), 2),
        "green": round(sum(t > 0 for t in totals) / len(totals), 3) if totals else None,
        "big_days": round(sum(t for t, d in zip(totals, days, strict=True) if is_big[d["day"]]), 2),
        "by_year": {},
    }  # fmt: skip
    for t, d in zip(totals, days, strict=True):
        together["by_year"][d["day"][:4]] = round(together["by_year"].get(d["day"][:4], 0.0) + t, 2)
    if spy is not None:
        on = [sum(v.get(d["day"], 0.0) for v in spy.values() if d["day"] in v) for d in days]
        together["spy_same_days"] = round(sum(on), 2)
    return {"days": len(days), "first": days[0]["day"] if days else None,
            "last": days[-1]["day"] if days else None, "tried": tried,
            "together": together, "strategies": out,
            "passed": [r["name"] for r in out if r["makes money"]]}  # fmt: skip


def spy_results(data_dir: Path) -> dict[str, dict[str, float]]:
    """Each strategy's SPY total by day from the 2023-2026 report's replay (once_a_day.py's
    kept days, whatever code they were kept for): described beside QQQ's, never judged."""
    from spy0dte import once_a_day

    out: dict[str, dict[str, float]] = {}
    for path in sorted((data_dir / once_a_day.DAYS).glob("*.json")):
        try:
            d = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        sums: dict[int, float] = {}
        for k, _opened, _closed, pnl in d["trades"]:
            sums[k] = sums.get(k, 0.0) + pnl
        for k, name in enumerate(d["names"]):
            out.setdefault(name, {})[d["day"]] = round(sums.get(k, 0.0), 2)
    return out


def check(data_dir: Path, log=print, processes: int = 6) -> dict:
    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run already ({path}): it's never run again.")
    replay(data_dir, CHECK, log, processes)
    days = kept_days(data_dir, CHECK)
    if not days:
        raise SystemExit("No QQQ days replayed: run --minutes and --prepare first.")
    result = judge(days, spy_results(data_dir)) | {"version": version(), "as_of": str(AS_OF)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1))
    return result


def holdout(data_dir: Path, log=print, processes: int = 6) -> dict:
    path = data_dir / HOLDOUT_FILE
    if path.exists():
        raise SystemExit(f"The holdout has run already ({path}): it's never run again.")
    checked = json.loads((data_dir / CHECK_FILE).read_text())
    passed = checked["passed"]
    result: dict = {"passed_check": passed}
    if passed:
        replay(data_dir, HOLDOUT, log, processes)
        days = kept_days(data_dir, HOLDOUT)
        judged = judge(days)
        rows = [r for r in judged["strategies"] if r["name"] in passed]
        result |= {"days": judged["days"], "strategies": rows}
    path.write_text(json.dumps(result, indent=1))
    return result


def words(result: dict) -> str:
    t = result["together"]
    lines = [f"{result['days']} QQQ days ({result['first']} to {result['last']}), allowing for "
             f"{result['tried']}: together ${t['net']:+,.0f} (${t['per_day']:+,.0f} a day, green "
             f"{t['green']:.0%}; SPY the same days ${t.get('spy_same_days', 0):+,.0f}); by year "
             f"{t['by_year']}; biggest fifth of days ${t['big_days']:+,.0f}"]  # fmt: skip
    rows = sorted(result["strategies"], key=lambda r: -(r["net"] or 0))
    lines.append(f"Made money (passed): {result['passed'] or 'none'}")
    for r in rows[:15] + [None] + rows[-5:]:
        if r is None:
            lines.append("  ...")
            continue
        lines.append(
            f"  {r['name']:<28} ${r['net']:+9,.0f} {r['trades']:5d} trades  "
            f"a day {r['per_day']:+7.2f} [{r['low']}, {r['high']}] halves {r['halves']}  "
            f"SPY {r.get('spy_same_days', 0):+9,.0f}"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="The strategies on QQQ (docs/QQQ.md)")
    parser.add_argument("--minutes", action="store_true", help="QQQ's minutes from Alpaca")
    parser.add_argument("--prepare", action="store_true", help="lay out the QQQ data folder")
    parser.add_argument("--replay", action="store_true", help="replay the checking days")
    parser.add_argument("--check", action="store_true", help="judge once (never again)")
    parser.add_argument("--holdout", action="store_true", help="2020-2022, for those that passed")
    parser.add_argument("--processes", type=int, default=6)
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()

    def log(s: str) -> None:
        print(s, flush=True)

    if args.minutes:
        fetch_minutes(args.data, log=log)
    if args.prepare:
        prepare(args.data, log=log)
    if args.replay:
        log(f"{replay(args.data, CHECK, log, args.processes)} days replayed")
    if args.check:
        print(words(check(args.data, log, args.processes)))
    if args.holdout:
        print(json.dumps(holdout(args.data, log, args.processes), indent=1))


if __name__ == "__main__":
    main()
