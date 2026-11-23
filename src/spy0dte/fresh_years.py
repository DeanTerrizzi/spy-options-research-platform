"""Every strategy's entries on years none of them was built or tuned on: 2016 to 2022.

Asked for 2026-10-28, when 950 days of the minute history (2023 on) and a month of paper
trading had found no strategy whose entries beat their costs beyond luck, and four trend
followers ahead without being sure of it. A strategy chosen, tuned or kept by looking at
some days can look good on them by luck; on days nobody looked at, luck shows as luck.
Alpaca's free history of SPY's minutes goes back to 2016, and nothing here was built from
the minutes of the seven years before 2023 (the swing rules read their 3:55 PM prices and
closes, not their minutes), so they test every strategy the minute history can replay.

The test is the minute history's own, unchanged (`history.test`): each day replayed through
the strategies, each entry followed to the strategy's own exit a minute at a time, valued as
an option bought on it (delta times SPY's move its way, less a round trip's costs and the
drag measured on the recorded days), and graded as the report card grades, by day. The years
are kept in a folder of their own laid out as a data folder (`FOLDER`), so history.py reads
them as it reads its own: apart from the nightly test, and out of the safe copy (Alpaca has
them).

What it can't see, beyond what the minute history can't: the VIX family's minutes (Alpaca
has no indexes), so the strategies that read VIX during the day sit these years out; the
news calendar, so no strategy pauses for a release (as on the minute history's days before
the bot's calendar began); and SPY's options as they were, when 0DTE ones expired three days
a week. It asks whether the entries knew where SPY was going, which needs only SPY.

The rule, fixed on 2026-10-28 before any of these years was tested (`RULE_SET`). Two
questions share the report card's 5% (Bonferroni): the four `LEADS`, named for being ahead
by over $1.50 a trade over 2023 on, each judged as one of 8; and every strategy, each as one
of twice as many as there are. A strategy holds up only if
- the report card grades it "promising" so: even the cautious end of its average day here is
  a gain;
- its average day was a gain in at least `YEARS_UP` of the 7 years; and
- its average day over the minute history's own years (2023 on) was a gain too.
The rest don't, however close. It only measures: nothing here changes a trade.

The years stay fresh only while nothing is tuned on them. So they're run by hand, not
nightly, and a strategy changed after its result here is judged on the days after (paper
trading's), never on these again: each look at them spends some of what they can tell.

    uv run spy0dte-fresh-years             # fetch what's missing, test the days, and report
    uv run spy0dte-fresh-years --no-fetch  # only test and report
"""

from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from spy0dte import history
from spy0dte.models import ET

FOLDER = Path(history.HISTORY_DIR) / "fresh"  # laid out as a data folder of its own
RESULT_FILE = Path(history.HISTORY_DIR) / "fresh-years.json"  # the test as last worked out
FIRST, LAST = date(2016, 1, 4), date(2022, 12, 30)  # the years before the minute history's
RULE_SET = date(2026, 10, 28)  # the rule above, fixed that day before any of it was tested
LEADS = ("donchian-breakout", "supertrend", "trend-pullback", "noise-area")
QUESTIONS = 2  # the leads, and every strategy: each question is given half the 5%
YEARS_UP = 5  # of the 7, a strategy's average day must be a gain in at least this many


def folder(data_dir: Path) -> Path:
    return data_dir / FOLDER


def fetch(data_dir: Path, log=print, get=history._alpaca_get) -> int:
    """SPY's minutes of the fresh years from Alpaca, from where the last fetch stopped (a
    fetch cut off carries on from its last day). Returns the days saved."""
    keys = history.alpaca_keys()
    if keys is None:
        log("Alpaca's keys aren't set up (uv run spy0dte-history --alpaca-keys): not fetched.")
        return 0
    fresh = folder(data_dir)
    done = history.load_state(fresh).get("alpaca", {})
    if done.get("complete"):
        return 0
    first = date.fromisoformat(done["through"]) if done.get("through") else FIRST
    start = datetime.combine(first, time(0), tzinfo=ET)
    end = datetime.combine(LAST + timedelta(days=1), time(0), tzinfo=ET)
    touched: set[date] = set()
    for bars in history.alpaca_pages("SPY", start, end, keys, get=get):
        if not bars:
            continue
        touched |= set(history.save_minutes(fresh, "SPY", bars, history.ALPACA))
        through = bars[-1].start.astimezone(ET).date()
        history._save_state(
            fresh, history.load_state(fresh) | {"alpaca": {"through": str(through)}}
        )
    state = history.load_state(fresh)
    history._save_state(fresh, state | {"alpaca": state.get("alpaca", {}) | {"complete": True}})
    days = history.saved_days(fresh, source=history.ALPACA)
    span = f"{days[0]} to {days[-1]}" if days else "none"
    log(f"The fresh years from Alpaca: fetched {len(touched)} days; saved: {len(days)}, {span}.")
    return len(touched)


def test(data_dir: Path, log=print) -> int:
    """Test the fresh days not tested yet for the current code, leaving out the strategies
    the nightly test leaves out (those whose entries differ from candles alone on the
    recorded days). Returns how many were tested."""
    fresh = folder(data_dir)
    drifted = history.load_state(data_dir).get("drifted", {})
    history._save_state(fresh, history.load_state(fresh) | {"drifted": drifted})
    return history.test(fresh, log=log)


def summary(data_dir: Path) -> dict:
    """Each strategy on the fresh years, graded by the rule, beside its result over the
    minute history's own years."""
    from spy0dte import report_card as rc
    from spy0dte.research import rules_of
    from spy0dte.strategies import STRATEGIES

    fresh = folder(data_dir)
    recent = history.load_summary(data_dir) or history.summary(data_dir)
    drag = recent["drag"]
    table = history.day_scores(fresh, drag)
    days = history.tested_days(fresh)
    names = sorted({n for scores in table.values() for n in scores})
    deltas = {n: rules_of(STRATEGIES[n]()).est_delta for n in names}
    moves: dict[str, list[float]] = defaultdict(list)
    years: dict[str, dict[int, list[float]]] = {n: defaultdict(list) for n in names}
    for day, scores in table.items():
        for name, score in scores.items():
            moves[name] += [t[3] for t in days[day]["trades"][name]]
            years[name][day.year].append(score.pnl)
    before = {r["name"]: r for r in recent["strategies"]}
    rows = []
    for name in names:
        tries = QUESTIONS * (len(LEADS) if name in LEADS else len(names))
        g = rc.grade(name, [table[d][name] for d in sorted(table) if name in table[d]], tries)
        by_year = {str(y): round(sum(v) / len(v), 2) for y, v in sorted(years[name].items())}
        up = sum(v > 0 for v in by_year.values())
        then = before.get(name)
        then_day = then["per_day"] if then else None
        ms = moves[name]
        rows.append(
            {
                "name": name,
                "lead": name in LEADS,
                "tries": tries,  # judged as one of this many (Bonferroni)
                "days": g.days,
                "trades": g.trades,
                "move": sum(ms) / len(ms) if ms else None,  # SPY dollars a trade, its way
                "needs": (history.COST + drag) / (deltas[name] * 100),  # ...to break even
                "per_trade": g.pnl / g.trades if g.trades else None,
                "per_day": g.per_day,
                "low": g.low,
                "high": g.high,
                "verdict": g.verdict,
                "years": by_year,
                "years_up": up,
                "then": {
                    "per_day": then_day,
                    "per_trade": then["per_trade"],
                    "verdict": then["verdict"],
                }
                if then
                else None,  # fmt: skip
                "relative": bool(then and then.get("relative")),
                "holds": g.verdict == "promising" and up >= YEARS_UP and (then_day or 0) > 0,
            }
        )
    rows.sort(key=lambda r: (not r["holds"], rc.ORDER[r["verdict"]], -(r["per_day"] or 0)))
    tested = sorted(days)
    sat_out = sorted(n for n in history.testable(fresh) if n not in names and history.reads_vix(n))
    return {
        "rule_set": str(RULE_SET),
        "first": str(tested[0]) if tested else None,
        "last": str(tested[-1]) if tested else None,
        "days": len(tested),
        "recent": {"first": recent["first"], "last": recent["last"], "days": len(recent["days"])},
        "cost": history.COST,
        "drag": drag,
        "leads": list(LEADS),
        "strategies": rows,
        "counts": {v: sum(r["verdict"] == v for r in rows) for v in rc.ORDER},
        "holds": [r["name"] for r in rows if r["holds"]],
        "sat_out": sat_out,  # they read VIX during the day, which these years don't have
    }


def save(data_dir: Path) -> dict:
    """Work the summary out and keep it (`RESULT_FILE`), stamped with the code it's of."""
    found = summary(data_dir)
    path = data_dir / RESULT_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    made = datetime.now(UTC).isoformat(timespec="seconds")
    scratch.write_text(json.dumps({"version": history.version(), "made": made, **found}))
    os.replace(scratch, path)
    return found


def load(data_dir: Path) -> dict | None:
    """The kept summary, if it's of the current code."""
    try:
        saved = json.loads((data_dir / RESULT_FILE).read_text())
    except (OSError, ValueError):
        return None
    return saved if saved.get("version") == history.version() else None


def _money(x: float | None) -> str:
    return "-" if x is None else f"{'+' if x >= 0 else '-'}${abs(x):,.2f}"


def _cents(x: float | None) -> str:
    return "-" if x is None else f"{x * 100:+.1f}c"


def format_summary(s: dict) -> str:
    if not s["days"]:
        return "The fresh years aren't tested yet: no days of them saved."
    lines = [
        f"The fresh years: {s['days']} days, {s['first']} to {s['last']}, that no strategy was "
        "built or tuned on.",
        f"Beside them, the minute history's own: {s['recent']['days']} days, "
        f"{s['recent']['first']} to {s['recent']['last']}.",
        f"The rule (fixed {s['rule_set']}, before testing): graded promising here (the leads "
        f"as 1 of {QUESTIONS * len(LEADS)}, the rest as 1 of {QUESTIONS * len(s['strategies'])}), "
        f"a gain in {YEARS_UP} of the 7 years, and a gain over 2023 on.",
        "",
        "Holds up: " + (", ".join(s["holds"]) if s["holds"] else "none."),
        "",
        f"{'strategy':24} {'trades':>7} {'its way':>8} {'needs':>7} {'a trade':>9} "
        f"{'a day':>8} {'verdict':>10} {'years up':>8} {'2023 on, a day':>15}",
    ]
    for r in s["strategies"]:
        then = r["then"] or {}
        lines.append(
            f"{r['name'] + (' *' if r['lead'] else ''):24} {r['trades']:>7} "
            f"{_cents(r['move']):>8} {_cents(r['needs']):>7} {_money(r['per_trade']):>9} "
            f"{_money(r['per_day']):>8} {r['verdict']:>10} {r['years_up']:>5} of 7 "
            f"{_money(then.get('per_day')):>15}"
        )
    counts = ", ".join(f"{n} {v}" for v, n in s["counts"].items() if n)
    lines += [
        "",
        f"* a lead. Graded: {counts}. 'Its way' is how far SPY went the trade's way, a trade; "
        "'needs' is what that has to be to pay the costs.",
    ]
    if s["sat_out"]:
        lines.append(f"Sat out (they read VIX during the day): {', '.join(s['sat_out'])}.")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Every strategy's entries on 2016 to 2022, years none was built on."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--no-fetch", action="store_true", help="only test and report")
    args = parser.parse_args()
    if not args.no_fetch:
        fetch(args.data)
    tested = test(args.data)
    print(f"Tested {tested} days.")
    print(format_summary(save(args.data)))


if __name__ == "__main__":
    main()
