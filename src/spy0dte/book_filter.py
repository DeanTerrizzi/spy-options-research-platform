"""The order book as a filter on the strategies (docs/BOOK-FILTER.md, its plan written first;
2026-11-28, the owner: "implement level 2 in addition to some of the other strategies").

Every replayable strategy is replayed through the bot's own engine at real option prices on the
bought days of SPY's book (`record_day`, each at its exits on `AS_OF`), and each trade is kept
with the minute it opened, its way (`way_of`) and its result. Its five book readings
(order_book.py's) come from the 5 minutes ending at the start of that minute (`minute_readings`).
Each reading is tried four ways (`TESTS`: follow or fade the book, any lean or a clear one, the
clear one at least the usual size of the 20 bought days before, `usual`). Each is judged by day
against skipping as many trades at random (skip_entries.edge), at the bar for `TRIED`: these 20
and order_book.py's 15. All the bought days are for exploring; a finalist is judged on days to
come. It only measures.

    uv run python -m spy0dte.book_filter --replay | --explore | --full
"""

from __future__ import annotations

import argparse
import json
import statistics
import types
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, time
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from spy0dte import order_book as ob
from spy0dte.databento_book import DATASET
from spy0dte.databento_book import FOLDER as BOUGHT
from spy0dte.models import ET, parse_option_symbol

METHOD = 1  # raise when what's replayed or kept changes
FOLDER = Path("research") / "book-filter"
DAYS = FOLDER / "days"
EXPLORE_FILE = FOLDER / "explore.json"
FULL_FILE = FOLDER / "explore-full.json"
AS_OF = date(2026, 11, 27)  # the exits each strategy trades on this day: as they trade now
FIRST_DAY, LAST_DAY = date(2026, 5, 15), date(2026, 11, 20)
EARLIEST = 5  # minutes after 9:30 before a reading has its 5 minutes
WAYS = ("follow", "fade")
LEANS = ("any", "clear")
TESTS = [(r, w, lean) for r in ob.READINGS for w in WAYS for lean in LEANS]
TRIED = len(TESTS) + ob.TRIED  # 35: the same readings asked about the same days
USUAL_DAYS, USUAL_LEAST = 20, 10  # the clear lean's size: from the bought days before
BIG_SHARE = 0.2  # described: the biggest fifth of days by SPY's range


def book_path(data_dir: Path, day: date) -> Path:
    return data_dir / BOUGHT / DATASET / "book-1s" / f"{day}.npz"


def bought_days(data_dir: Path) -> list[date]:
    found = sorted((data_dir / BOUGHT / DATASET / "book-1s").glob("*.npz"))
    return [date.fromisoformat(p.stem) for p in found]


# --- a trade's way ---


def way_of(symbol: str, credit: bool) -> int:
    """+1 for a trade that wins when SPY rises, -1 when it falls, 0 for neither (calls and puts
    together). A credit spread's way is its sold side's: a put spread sold is +1."""
    rights = set()
    for leg in symbol.split("/"):
        parsed = parse_option_symbol(leg)
        if parsed is None:
            return 0
        rights.add(parsed[1])
    if len(rights) != 1:
        return 0
    up = rights == {"C"}
    if credit and "/" in symbol:
        up = not up
    return 1 if up else -1


def _credit(name: str) -> bool:
    from spy0dte.strategies import STRATEGIES

    s = STRATEGIES[name]().s
    return s.style == "spread"


# --- the replay ---


def _minute(ts: datetime) -> int:
    local = ts.astimezone(ET)
    return local.hour * 60 + local.minute - (9 * 60 + 30)


def record_day(data_dir: Path, day: date, names: list[str], chosen: dict) -> dict | None:
    """Every strategy's trades on `day` as [strategy index, minute opened, way, P&L after fees];
    None if the day can't be replayed. Strategies that read the VIX family sit out a day without
    its levels, as once_a_day.py's do."""
    from spy0dte import exits, history
    from spy0dte.backtest import FreshEachDay, run_many
    from spy0dte.real_prices import _context, day_events

    built = day_events(data_dir, day)
    if built is None:
        return None
    events, have_vix, source = built
    ran = [n for n in names if have_vix or not history.reads_vix(n)]
    makes = [exits.maker(n, chosen.get(n)) for n in ran]
    results = run_many(events, [FreshEachDay(m) for m in makes], **_context(data_dir, day))
    trades = []
    for k, (name, r) in enumerate(zip(ran, results, strict=True)):
        credit = _credit(name)
        for t in sorted(r.trades, key=lambda t: t.opened):
            trades.append([k, _minute(t.opened), way_of(t.symbol, credit), round(t.pnl, 2)])
    return {"day": str(day), "source": source, "vix": have_vix, "asked": list(names),
            "names": ran, "trades": trades}  # fmt: skip


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-b{METHOD}"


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


def _run(data_dir: Path, day: date, names: list[str], chosen: dict):
    try:
        return day, record_day(data_dir, day, names, chosen)
    except Exception as e:  # one bad day mustn't stop the rest
        return day, {"error": f"{type(e).__name__}: {e}"}


def days_to_replay(data_dir: Path) -> list[date]:
    from spy0dte.real_prices import days_to_replay as priced

    have = set(priced(data_dir, FIRST_DAY, LAST_DAY))
    return [d for d in bought_days(data_dir) if d in have]


def strategies(data_dir: Path) -> tuple[list[str], dict]:
    from spy0dte import exits
    from spy0dte.real_prices import replayable

    names = sorted(replayable(data_dir))
    found = exits.in_force(data_dir, AS_OF)
    return names, {n: found.get(n) for n in names}


def replay(data_dir: Path, log=print, processes: int = 6) -> int:
    """Replays and keeps every bought day with real prices not kept for this code."""
    names, chosen = strategies(data_dir)
    current = version()
    todo = [
        d for d in days_to_replay(data_dir) if _load(_path(data_dir, d), current, names) is None
    ]
    if not todo:
        return 0
    log(f"Replaying {len(names)} strategies on {len(todo)} days...")
    (data_dir / DAYS).mkdir(parents=True, exist_ok=True)
    args = ([data_dir] * len(todo), todo, [names] * len(todo), [chosen] * len(todo))
    done = 0
    with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
        for n, (day, found) in enumerate(pool.map(_run, *args), 1):
            if found is not None and "error" in found:
                log(f"  {day}: {found['error']}")
            elif found is not None:
                _path(data_dir, day).write_text(json.dumps(found | {"version": current}))
                done += 1
            if n % 10 == 0 or n == len(todo):
                log(f"  {n} of {len(todo)} days")
    return done


# --- the book at each minute ---


def minute_readings(s: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Each reading at the start of every minute from `EARLIEST` (index: minutes after 9:30,
    NaN before), from the 5 minutes before it only."""
    minutes = np.arange(EARLIEST, ob.SESSION // 60)
    _, read = ob.readings(s, minutes * 60)
    out = {}
    for name, values in read.items():
        full = np.full(ob.SESSION // 60, np.nan)
        full[minutes] = values
        out[name] = full
    return out


def day_book(data_dir: Path, day: date) -> tuple[dict[str, np.ndarray], float | None]:
    """A bought day's readings by minute, and SPY's range that day as a share of its first
    midpoint (described only)."""
    opened = int(datetime.combine(day, time(9, 30), tzinfo=ET).timestamp())
    s = ob.session_seconds(np.load(book_path(data_dir, day)), opened)
    mid = s["mid"][~np.isnan(s["mid"])]
    moved = float((mid.max() - mid.min()) / mid[0]) if len(mid) else None
    return minute_readings(s), moved


def usual(sizes: dict[str, list[np.ndarray]], name: str) -> float | None:
    """The middle of a reading's size over the bought days before (at most `USUAL_DAYS`, at
    least `USUAL_LEAST`): the clear lean's threshold, from the readings alone."""
    before = sizes[name][-USUAL_DAYS:]
    if len(before) < USUAL_LEAST:
        return None
    values = np.abs(np.concatenate(before))
    values = values[~np.isnan(values)]
    return float(np.median(values)) if len(values) else None


# --- judged ---


def skipped(value: float, way: int, follow: bool, at_least: float) -> bool:
    """Whether a filter skips a trade of `way` when the book reads `value`: following the book
    skips what it leans against, fading it what it leans with, by at least `at_least` (0 for any
    lean). A trade with no way or no reading is never skipped."""
    if way == 0 or value is None or np.isnan(value):
        return False
    lean = value * way
    if follow:
        return lean < 0 and -lean >= at_least
    return lean > 0 and lean >= at_least


def day_trades(kept: dict, book: dict[str, np.ndarray]) -> list[tuple]:
    """A day's trades as (strategy, minute opened, way, P&L, {reading: value})."""
    out = []
    for k, opened, way, pnl in kept["trades"]:
        at = {n: (float(v[opened]) if 0 <= opened < len(v) else float("nan"))
              for n, v in book.items()}  # fmt: skip
        out.append((kept["names"][k], opened, way, pnl, at))
    return out


def _family() -> dict[str, str]:
    from spy0dte.app.server import FAMILIES
    from spy0dte.strategies import STRATEGIES

    out = {}
    for name, make in STRATEGIES.items():
        module = type(make()).__module__.rsplit(".", 1)[-1]
        out[name] = FAMILIES.get(module, "Other")
    return out


def judge(days: list[dict], families: dict[str, str] | None = None) -> dict:
    """Each test, judged by day against skipping as many trades at random; each family and
    strategy described."""
    from spy0dte.reward_risk import _judged
    from spy0dte.skip_entries import edge

    families = families or {}
    spreads = sorted(d["range"] for d in days if d["range"] is not None)
    big = spreads[int(len(spreads) * (1 - BIG_SHARE))] if spreads else None
    out = []
    for reading, way, lean in TESTS:
        edges, kept_pnl, skipped_pnl = [], [], []
        by_family: dict[str, list[float]] = {}
        by_name: dict[str, list[float]] = {}
        big_edges, other_edges = [], []
        for d in days:
            at_least = 0.0 if lean == "any" else d["usual"].get(reading)
            if at_least is None:
                continue  # too few days before for the clear lean's size
            trades = d["trades"]
            flags = [skipped(t[4][reading], t[2], way == "follow", at_least) for t in trades]
            e, _saved = edge(trades, flags)
            edges.append(e)
            (big_edges if big is not None and (d["range"] or 0) >= big else other_edges).append(e)
            for t, f in zip(trades, flags, strict=True):
                (skipped_pnl if f else kept_pnl).append(t[3])
            for group, key in ((by_family, lambda t: families.get(t[0], "Other")),
                               (by_name, lambda t: t[0])):  # fmt: skip
                sorted_trades: dict[str, list[int]] = {}
                for i, t in enumerate(trades):
                    sorted_trades.setdefault(key(t), []).append(i)
                for g, idx in sorted_trades.items():
                    ge, _ = edge([trades[i] for i in idx], [flags[i] for i in idx])
                    group.setdefault(g, []).append(ge)
        found = _judged(edges, TRIED)
        half = len(edges) // 2
        halves = [statistics.fmean(p) if p else 0.0 for p in (edges[:half], edges[half:])]
        found |= {
            "reading": reading, "way": way, "lean": lean,
            "halves": [round(h, 2) for h in halves],
            "finalist": bool(found["low"] is not None and found["low"] > 0
                             and all(h > 0 for h in halves)),
            "skipped": len(skipped_pnl), "kept": len(kept_pnl),
            "skipped_average": round(statistics.fmean(skipped_pnl), 2) if skipped_pnl else None,
            "kept_average": round(statistics.fmean(kept_pnl), 2) if kept_pnl else None,
            "big_days": round(statistics.fmean(big_edges), 2) if big_edges else None,
            "other_days": round(statistics.fmean(other_edges), 2) if other_edges else None,
            "families": {g: {"total": round(sum(v), 2), "days": len(v),
                             "better": sum(x > 0 for x in v), "worse": sum(x < 0 for x in v)}
                         for g, v in sorted(by_family.items())},
            "strategies": {g: round(sum(v), 2) for g, v in sorted(by_name.items())},
        }  # fmt: skip
        out.append(found)
    total = [sum(t[3] for t in d["trades"]) for d in days]
    return {"days": len(days), "first": days[0]["day"] if days else None,
            "last": days[-1]["day"] if days else None, "tried": TRIED,
            "trades": sum(len(d["trades"]) for d in days),
            "per_day": round(statistics.fmean(total), 2) if total else None,
            "with_way": sum(t[2] != 0 for d in days for t in d["trades"]),
            "tests": out}  # fmt: skip


def gathered(data_dir: Path, log=print) -> list[dict]:
    """Every bought day replayed for this code, with its trades' readings and the clear lean's
    sizes from the bought days before."""
    names, _ = strategies(data_dir)
    current = version()
    sizes: dict[str, list[np.ndarray]] = {n: [] for n in ob.READINGS}
    priced = set(days_to_replay(data_dir))
    out = []
    for day in bought_days(data_dir):
        book, moved = day_book(data_dir, day)
        kept = _load(_path(data_dir, day), current, names)
        if kept is not None:
            out.append({"day": str(day), "range": moved,
                        "usual": {n: usual(sizes, n) for n in ob.READINGS},
                        "trades": day_trades(kept, book)})  # fmt: skip
        elif day in priced:
            log(f"  {day}: not replayed for this code; run --replay")
        for n in ob.READINGS:
            sizes[n].append(book[n][EARLIEST:])
    return out


def explore(data_dir: Path, log=print) -> dict:
    days = gathered(data_dir, log)
    if not days:
        raise SystemExit("No replayed days: run --replay first.")
    result = judge(days, _family()) | {"bar": 0.05 / TRIED, "version": version()}
    path = data_dir / EXPLORE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1))
    return result


def words(result: dict) -> str:
    head = (f"{result['days']} days ({result['first']} to {result['last']}), "
            f"{result['trades']} trades, {result['with_way']} with a way; "
            f"as now ${result['per_day']:+,.0f} a day; allowing for {result['tried']}")  # fmt: skip
    lines = [head]
    for t in sorted(result["tests"], key=lambda t: -(t["per_day"] or 0)):
        mark = "  FINALIST" if t["finalist"] else ""
        lines.append(
            f"  {t['reading']:<6} {t['way']:<6} {t['lean']:<5} {t['per_day']:+8.2f} a day "
            f"[{t['low']}, {t['high']}] halves {t['halves']}  skips {t['skipped']} "
            f"(avg {t['skipped_average']}) keeps {t['kept']} (avg {t['kept_average']}) "
            f"big {t['big_days']} rest {t['other_days']}{mark}"
        )
    return "\n".join(lines)


# --- a finalist through the full engine ---


def with_filter(strategy, book: dict[str, np.ndarray], reading: str, follow: bool,
                at_least: float):  # fmt: skip
    """`strategy` with its entries vetted by the book: an entry the filter skips (`skipped`) is
    never sent, so the strategy may enter again later, as it would live. The way is the
    setup's (a condor's 0 is never skipped), the reading the one at the start of the minute it's
    decided in. The research's own: the trading code has no such setting."""
    enter = strategy._enter

    def vetted(self, setup, candle, snap, ctx) -> None:
        minute = _minute(ctx.now)
        values = book[reading]
        value = float(values[minute]) if 0 <= minute < len(values) else float("nan")
        way = int(np.sign(setup.direction or 0))
        if skipped(value, way, follow, at_least):
            return
        enter(setup, candle, snap, ctx)

    strategy._enter = types.MethodType(vetted, strategy)
    return strategy


def record_full(data_dir: Path, day: date, names: list[str], chosen: dict,
                wanted: list[tuple]) -> dict | None:  # fmt: skip
    """Each wanted (reading, way, lean, at_least) filter run through the full engine on `day`:
    its trades' count and total after fees, beside the strategies as they are."""
    from spy0dte import exits, history
    from spy0dte.backtest import FreshEachDay, run_many
    from spy0dte.real_prices import _context, day_events

    built = day_events(data_dir, day)
    if built is None:
        return None
    events, have_vix, _source = built
    ran = [n for n in names if have_vix or not history.reads_vix(n)]
    book, _ = day_book(data_dir, day)
    context = _context(data_dir, day)
    runs = {}
    for reading, way, lean, at_least in wanted:

        def make(name, reading=reading, way=way, at_least=at_least):
            build = exits.maker(name, chosen.get(name))
            return lambda: with_filter(build(), book, reading, way == "follow", at_least)

        results = run_many(events, [FreshEachDay(make(n)) for n in ran], **context)
        trades = [t for r in results for t in r.trades]
        runs[f"{reading} {way} {lean}"] = [
            len(trades),
            round(sum(round(t.pnl, 2) for t in trades), 2),
        ]
    return {"day": str(day), "runs": runs}


def _full_run(data_dir, day, names, chosen, wanted):
    try:
        return day, record_full(data_dir, day, names, chosen, wanted)
    except Exception as e:  # one bad day mustn't stop the rest
        return day, {"error": f"{type(e).__name__}: {e}"}


def explore_full(data_dir: Path, log=print, processes: int = 6) -> dict:
    """The explore's finalists through the full engine, re-entries and all, on the same days,
    each against keeping as many of the strategies' trades as they are at random, by day, at the
    bar they were picked by (`TRIED`)."""
    from spy0dte.reward_risk import _judged

    explored = json.loads((data_dir / EXPLORE_FILE).read_text())
    finalists = [(t["reading"], t["way"], t["lean"]) for t in explored["tests"] if t["finalist"]]
    days = gathered(data_dir, log)
    found: dict = {"finalists": [" ".join(f) for f in finalists], "tried": TRIED, "passed": []}
    if finalists:
        names, chosen = strategies(data_dir)
        todo = []
        for d in days:
            wanted = []
            for reading, way, lean in finalists:
                at_least = 0.0 if lean == "any" else d["usual"].get(reading)
                if at_least is not None:
                    wanted.append((reading, way, lean, at_least))
            todo.append((date.fromisoformat(d["day"]), wanted))
        log(f"Running {len(finalists)} finalist(s) through the full engine on {len(todo)} days...")
        args = ([data_dir] * len(todo), [d for d, _ in todo], [names] * len(todo),
                [chosen] * len(todo), [w for _, w in todo])  # fmt: skip
        ran: dict[str, dict] = {}
        with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
            for n, (day, got) in enumerate(pool.map(_full_run, *args), 1):
                if got is not None and "error" in got:
                    log(f"  {day}: {got['error']}")
                elif got is not None:
                    ran[got["day"]] = got["runs"]
                if n % 10 == 0 or n == len(todo):
                    log(f"  {n} of {len(todo)} days")
        found["judged"] = []
        for f in finalists:
            key = " ".join(f)
            edges, as_now, filtered, counts = [], [], [], [0, 0]
            for d in days:
                if key not in ran.get(d["day"], {}):
                    continue
                n_f, total_f = ran[d["day"]][key]
                n_now = len(d["trades"])
                total_now = sum(t[3] for t in d["trades"])
                edges.append(total_f - (n_f / n_now * total_now if n_now else 0.0))
                as_now.append(total_now)
                filtered.append(total_f)
                counts[0] += n_f
                counts[1] += n_now
            judged = _judged(edges, TRIED)
            half = len(edges) // 2
            halves = [statistics.fmean(p) if p else 0.0 for p in (edges[:half], edges[half:])]
            judged |= {
                "test": key, "halves": [round(h, 2) for h in halves],
                "passed": bool(judged["low"] is not None and judged["low"] > 0
                               and all(h > 0 for h in halves)),
                "trades": counts[0], "trades_as_now": counts[1],
                "filtered_per_day": round(statistics.fmean(filtered), 2) if filtered else None,
                "as_now_per_day": round(statistics.fmean(as_now), 2) if as_now else None,
                "shortcut": next(t for t in explored["tests"]
                                 if (t["reading"], t["way"], t["lean"]) == f)["per_day"],
            }  # fmt: skip
            found["judged"].append(judged)
            if judged["passed"]:
                found["passed"].append(key)
        found["by_day"] = ran
    (data_dir / FULL_FILE).write_text(json.dumps(found, indent=1))
    return found


def full_words(found: dict) -> str:
    lines = [f"Finalists: {found['finalists'] or 'none'}; allowing for {found['tried']}"]
    for j in found.get("judged", []):
        lines.append(
            f"  {j['test']}: {j['per_day']:+.2f} a day against as many at random "
            f"[{j['low']}, {j['high']}] halves {j['halves']} (shortcut {j['shortcut']:+.2f}); "
            f"{j['trades']} trades against {j['trades_as_now']}; "
            f"${j['filtered_per_day']:+,.0f} a day against ${j['as_now_per_day']:+,.0f} as now"
            f"  {'PASSED' if j['passed'] else 'failed'}"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="The order book as a filter on the strategies")
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--full", action="store_true", help="the finalists through the engine")
    parser.add_argument("--processes", type=int, default=6)
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    if args.replay:
        print(f"{replay(args.data, processes=args.processes)} days replayed")
    if args.explore:
        print(words(explore(args.data)))
    if args.full:
        print(full_words(explore_full(args.data, processes=args.processes)))


if __name__ == "__main__":
    main()
