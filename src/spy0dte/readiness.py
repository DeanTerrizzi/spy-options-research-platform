"""Ready for real money? The bar, set before the results are in.

The bot paper trades. Whether it should ever trade real money has to rest on evidence, and
the honest way to weigh evidence is to say what would count before seeing it: after a lucky
fortnight, any bar looks met. So the bar is fixed here, in code, as of `SET_ON`, and isn't
to be lowered once results are in. The only numbers the owner chooses are their own: how
much to start with and the most they'd accept losing (`data/readiness.json`). Every line
must hold:

- `days`: enough days recorded well enough to test on.
- `passes`: a strategy graded "promising" by the report card: even the cautious end of its
  average day is a gain, allowing for how many strategies were tried.
- `holds`: it kept making money on the days after it first passed. The strict test allows
  for picking the best of many; this guards against a run that ended as it was noticed.
- `history`: the years of minute candles don't say the opposite. A strategy the candle test
  calls losing over hundreds of days has probably just been lucky lately.
- `live`: the paper trader's own fills match the backtest's, so the backtest's results are
  what the bot would really have got.
- `account`: one account following those strategies, taking each option once, would have
  made money and stayed within the most the owner would lose.
- `steady`: the bot ran through the hours it can hold positions on each of the latest days.
  With real money, a Mac that sleeps mid-session leaves real positions unwatched.
- `limits`: the owner has set their two numbers.
- `orders`: the bot can place real orders. It can't: no such code exists, on purpose, and
  it's built only when the owner asks, after the lines above hold.

It only measures, from what the nightly run already keeps. Nothing here trades.

`ahead` is the same counts read forwards: when each thing the app is waiting for should
come (the first grades, the machine-learning filter's first verdict worth trusting, enough
compared days, the end of the code's freeze), if every trading day from now is recorded.
Dates that slip mean a day was missed.

    uv run spy0dte-ready
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import date, datetime, time
from pathlib import Path

from spy0dte.models import ET

SET_ON = date(2026, 10, 4)  # when the bar below was fixed: before any of it was met
MIN_DAYS = 40  # recorded days graded usable or better
CONFIRM_DAYS = 10  # scored days after a strategy first passes, over which it must stay ahead
COMPARED_DAYS = 10  # days of paper trading compared with the backtest
LIVE_SHORTFALL = 1.0  # dollars: how much worse than the backtest a matched live trade may be
STEADY_DAYS = 10  # the latest recorded days, each without a gap while positions can be open
HOLDING = (time(9, 30), time(15, 45))  # no trade opens before, and the bot is flat after
SETTINGS_FILE = "readiness.json"
SUGGESTED = {"starting_money": 2000.0, "max_loss": 500.0}  # offered until the owner sets theirs


@dataclass(frozen=True, slots=True)
class Line:
    key: str
    label: str
    met: bool | None  # None: can't be said yet (it waits on a line above)
    detail: str


@dataclass(frozen=True, slots=True)
class Passed:
    name: str
    passed_on: date  # the first day its grade, from the days up to it, was "promising"
    days_since: int  # scored days after that one
    since: float  # what it made over them, after fees

    @property
    def confirmed(self) -> bool:
        return self.days_since >= CONFIRM_DAYS and self.since > 0


def _money(x: float) -> str:
    return f"{'-' if x < 0 else ''}${abs(x):,.0f}"


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _names(names: list[str]) -> str:
    return names[0] + (f" (and {len(names) - 1} more)" if len(names) > 1 else "")


# --- the owner's own numbers ---


def limits(data_dir: Path) -> dict:
    """The owner's numbers: {"starting_money", "max_loss", "set_at"}, each None until set."""
    try:
        kept = json.loads((data_dir / SETTINGS_FILE).read_text())
    except (OSError, ValueError):
        kept = {}
    return {k: kept.get(k) for k in ("starting_money", "max_loss", "set_at")}


def save_limits(
    data_dir: Path, starting_money: float, max_loss: float, now: datetime | None = None
) -> dict:
    """Keep how much the owner would start with and the most they'd accept losing in all."""
    if not starting_money > 0:
        raise ValueError("the money to start with must be more than $0")
    if not 0 < max_loss <= starting_money:
        raise ValueError(
            "the most you'd lose must be more than $0, and no more than you start with"
        )
    kept = {
        "starting_money": round(float(starting_money), 2),
        "max_loss": round(float(max_loss), 2),
        "set_at": (now or datetime.now(ET)).isoformat(),
    }
    path = data_dir / SETTINGS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps(kept, indent=1))
    scratch.replace(path)
    return kept


# --- what has passed, and what it did afterwards ---


def passed(table: dict) -> list[Passed]:
    """The strategies graded promising now, each with the first day it passed (its grade
    from the days up to then, as the report card gave it that night) and what it has made
    on the days since. The best since first."""
    from spy0dte.report_card import MIN_DAYS as GRADED_FROM
    from spy0dte.report_card import grade, grades

    found = grades(table)
    out = []
    for name, now in found.items():
        if now.verdict != "promising":
            continue
        scored = [(d, table[d][name]) for d in sorted(table) if name in table[d]]
        first = next(
            i
            for i in range(GRADED_FROM - 1, len(scored))
            if grade(name, [s for _, s in scored[: i + 1]], len(found)).verdict == "promising"
        )
        after = [s.pnl for _, s in scored[first + 1 :]]
        out.append(Passed(name, scored[first][0], len(after), round(sum(after), 2)))
    return sorted(out, key=lambda p: (-p.confirmed, -p.since))


def candle_verdicts(data_dir: Path) -> dict[str, str]:
    """Each candle-testable strategy's verdict over the years of minute candles (the kept
    summary, even if a night old); empty if the candle test hasn't run."""
    from spy0dte.history import SUMMARY_FILE

    try:
        kept = json.loads((data_dir / SUMMARY_FILE).read_text())["content"]
        return {r["name"]: r["verdict"] for r in kept["strategies"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


# --- the bot's own recording, while it could hold positions ---


def own_gaps(checked: dict | None, filled: list) -> list[tuple[str, str]]:
    """The gaps (New York "HH:MM" to "HH:MM") in this machine's own recording of a day while
    the bot could hold positions: those the quality check found in the day's file
    (`checked`), and those the backup recorder had to fill (`filled`: backup.py's windows)."""
    gaps = [tuple(g) for g in (checked or {}).get("spy_gaps", [])]
    for start, end in filled:
        a, b = (datetime.fromisoformat(t).astimezone(ET) for t in (start, end))
        gaps.append((f"{a:%H:%M}", f"{b:%H:%M}"))
    first, last = (f"{t:%H:%M}" for t in HOLDING)
    return sorted({g for g in gaps if g[0] < last and g[1] >= first})


def _clock(hhmm: str) -> str:
    return datetime.strptime(hhmm, "%H:%M").strftime("%I:%M %p").lstrip("0")


# --- the lines ---

LABELS = {
    "days": "Enough days recorded",
    "passes": "A strategy passes the strict test",
    "holds": "It keeps working after it passes",
    "history": "The years of candles don't contradict it",
    "live": "Paper trading matches the backtest",
    "account": "One account stays within your limit",
    "steady": "The bot runs the whole trading day",
    "limits": "Your own limits are set",
    "orders": "The bot can place real orders",
}


def _line(key: str, met: bool | None, detail: str) -> Line:
    return Line(key, LABELS[key], met, detail)


def _days(checks: list[dict]) -> Line:
    good = sum(1 for r in checks if r.get("grade") in ("good", "usable"))
    thin = len(checks) - good
    aside = f" ({_count(thin, 'more day')} too thin to count)" if thin else ""
    detail = f"{good} of {MIN_DAYS} days recorded well enough to test on{aside}."
    return _line("days", good >= MIN_DAYS, detail)


def _passes(table: dict, found: list[Passed]) -> Line:
    from spy0dte.report_card import grades

    if found:
        detail = (
            f"{_names([p.name for p in found])}: even the cautious end of its average day is "
            "a gain, allowing for every strategy tried."
        )
        return _line("passes", True, detail)
    verdicts = [g.verdict for g in grades(table).values()]
    if not verdicts:
        return _line("passes", False, "No day has been scored yet.")
    counts = ", ".join(f"{verdicts.count(v)} {v}" for v in ("unclear", "losing", "too early"))
    detail = f"None of the {len(verdicts)} strategies is graded promising yet ({counts})."
    return _line("passes", False, detail)


def _holds(found: list[Passed]) -> Line:
    if not found:
        return _line("holds", None, "Nothing has passed yet, so there's nothing to confirm.")
    best = found[0]
    when = f"{best.passed_on:%b %-d}"
    if best.confirmed:
        detail = (
            f"{best.name} made {_money(best.since)} over the {best.days_since} days after it "
            f"first passed ({when})."
        )
        return _line("holds", True, detail)
    if best.days_since < CONFIRM_DAYS:
        detail = (
            f"{best.name} first passed on {when}: {best.days_since} of the {CONFIRM_DAYS} "
            f"further days it needs, {_money(best.since)} so far."
        )
        return _line("holds", False, detail)
    detail = (
        f"{best.name} has lost {_money(-best.since)} over the {best.days_since} days since it "
        "first passed: the run that got it noticed hasn't continued."
    )
    return _line("holds", False, detail)


def _history(found: list[Passed], candles: dict[str, str]) -> Line:
    chosen = [p.name for p in found if p.confirmed] or [p.name for p in found]
    if not chosen:
        return _line("history", None, "Nothing has passed yet.")
    against = [n for n in chosen if candles.get(n) == "losing"]
    if against:
        detail = (
            f"{_names(against)} is graded losing over the years of minute candles: its recent "
            "results are probably luck."
        )
        return _line("history", False, detail)
    checked = [n for n in chosen if n in candles]
    if not checked:
        detail = (
            f"{_names(chosen)} can't be replayed on candles (it reads more than prices), so "
            "the years can't speak for or against it."
        )
        return _line("history", None, detail)
    detail = (
        f"{_names(checked)}: not losing over the years of minute candles "
        f"({candles[checked[0]]} there)."
    )
    return _line("history", True, detail)


def _live(found: list[Passed], data_dir: Path) -> Line:
    from spy0dte import reconcile

    r = reconcile.summary(reconcile.load_all(data_dir))
    days, each = r["compared_days"], r["per_matched_trade"]
    if each is None:
        return _line("live", False, "No day of paper trading has been compared yet.")
    worse = f"${abs(each):.2f} {'worse' if each < 0 else 'better'} than the backtest"
    seen = f"Over {_count(days, 'compared day')}, a live trade came out {worse}"
    drifting = [p.name for p in found if p.name in r["drifting"]]
    if drifting:
        detail = f"{seen}, but {_names(drifting)} is falling behind its own backtest."
        return _line("live", False, detail)
    if days < COMPARED_DAYS:
        return _line("live", False, f"{seen}; it takes {COMPARED_DAYS} days to trust that.")
    detail = f"{seen} (the bar: no more than ${LIVE_SHORTFALL:.2f} worse)."
    return _line("live", each >= -LIVE_SHORTFALL, detail)


def _account(found: list[Passed], table: dict, records: list, kept: dict) -> Line:
    from spy0dte import portfolio

    chosen = [p.name for p in found if p.confirmed]
    if not chosen:
        detail = "Nothing has passed and held up yet, so there's nothing to follow."
        return _line("account", None, detail)
    if kept["max_loss"] is None:
        return _line("account", None, "Set the most you'd accept losing, below.")
    sim = portfolio.simulate(table, records, chosen)
    detail = (
        f"One account following {_names(chosen)} would have made {_money(sim['pnl'])}, and "
        f"been down {_money(sim['max_drawdown'])} at its worst (your limit: "
        f"{_money(kept['max_loss'])})."
    )
    met = sim["pnl"] > 0 and sim["max_drawdown"] <= kept["max_loss"]
    return _line("account", met, detail)


def _steady(checks: list[dict], fills: dict) -> Line:
    latest = sorted(checks, key=lambda r: r["day"])[-STEADY_DAYS:]
    if not latest:
        return _line("steady", False, "No day has been checked yet.")
    broken = []
    for r in latest:
        gaps = own_gaps(r, fills.get(r["day"], {}).get("mac_gaps", []))
        if gaps:
            day = date.fromisoformat(r["day"])
            broken.append(f"{day:%b %-d} ({_clock(gaps[0][0])} to {_clock(gaps[0][1])})")
    hours = " to ".join(_clock(f"{t:%H:%M}") for t in HOLDING)
    days = _count(len(latest), "day")
    if broken:
        detail = (
            f"On {len(broken)} of the last {days} this Mac stopped recording while the bot "
            f"could hold positions ({hours}): {', '.join(broken[-3:])}."
        )
        return _line("steady", False, detail)
    if len(latest) < STEADY_DAYS:
        return _line("steady", False, f"The last {days} ran through; it takes {STEADY_DAYS}.")
    detail = f"The last {STEADY_DAYS} days ran through, {hours}, without a gap."
    return _line("steady", True, detail)


def _limits(kept: dict) -> Line:
    if kept["starting_money"] is None or kept["max_loss"] is None:
        detail = (
            "Not set yet: how much you'd start with, and the most you'd accept losing before "
            "stopping for good."
        )
        return _line("limits", False, detail)
    detail = (
        f"Start with {_money(kept['starting_money'])}; stop for good after losing "
        f"{_money(kept['max_loss'])}."
    )
    return _line("limits", True, detail)


def _orders() -> Line:
    detail = (
        "Not built, on purpose: the bot only paper trades. It's the last step, and only when "
        "you ask for it."
    )
    return _line("orders", False, detail)


def summary(data_dir: Path) -> dict:
    """Every line of the bar with where it stands, for the app."""
    from spy0dte import backup, quality
    from spy0dte.conditions import load_all
    from spy0dte.scoreboard import load_saved

    table = load_saved(data_dir)
    found = passed(table)
    kept = limits(data_dir)
    checks = quality.summary(data_dir)
    lines = [
        _days(checks),
        _passes(table, found),
        _holds(found),
        _history(found, candle_verdicts(data_dir)),
        _live(found, data_dir),
        _account(found, table, load_all(data_dir), kept),
        _steady(checks, backup.load_state(data_dir)),
        _limits(kept),
        _orders(),
    ]
    met = sum(1 for line in lines if line.met)
    return {
        "set_on": str(SET_ON),
        "ready": met == len(lines),
        "met": met,
        "of": len(lines),
        "headline": headline(met, lines),
        "lines": [asdict(line) for line in lines],
        "limits": kept,
        "suggested": SUGGESTED,
        "ahead": ahead(data_dir),
    }


# --- what happens when ---


def _clean_run(checks: list[dict], fills: dict) -> int:
    """How many of the latest days in a row ran through without a gap."""
    run = 0
    for r in sorted(checks, key=lambda r: r["day"], reverse=True):
        if own_gaps(r, fills.get(r["day"], {}).get("mac_gaps", [])):
            break
        run += 1
    return run


def ahead(data_dir: Path, now: datetime | None = None, project: Path | None = None) -> dict:
    """What the app is waiting for, soonest first: {"waiting": [{"key", "label", "have",
    "need", "on" (the trading day whose evening run should bring it), "detail"}], "reached":
    [labels]}. Each date assumes every trading day from now is recorded."""
    from spy0dte import backup, changes, quality, reconcile
    from spy0dte import report_card as rc
    from spy0dte.holidays import is_trading_day, next_trading_day, trading_days_from
    from spy0dte.scoreboard import load_saved

    now = now or datetime.now(ET)
    today = now.astimezone(ET).date()
    table = load_saved(data_dir)
    checks = quality.summary(data_dir)
    # The next day to count: today, if it's a trading day not yet scored
    first = today if is_trading_day(today) and today not in table else next_trading_day(today)
    try:
        ml = json.loads((data_dir / "ml" / "status.json").read_text())
        tested, trust = len(ml["walk_forward"]["test_days"]), int(ml["trust_days"])
    except (OSError, ValueError, KeyError, TypeError):
        tested, trust = 0, 10
    compared = reconcile.summary(reconcile.load_all(data_dir))["compared_days"]
    good = sum(1 for r in checks if r.get("grade") in ("good", "usable"))
    clean = _clean_run(checks, backup.load_state(data_dir))
    counts = [
        ("grades", "The report card starts grading", len(table), rc.MIN_DAYS,
         f"A strategy gets a grade once it has {rc.MIN_DAYS} scored days (and {rc.MIN_TRADES} "
         f"trades, on {rc.MIN_ACTIVE_DAYS} days it traded). Until then each reads \"too early\"."),
        ("live", "Paper trading against the backtest can be trusted", compared, COMPARED_DAYS,
         f"It takes {COMPARED_DAYS} compared days to say the backtest's results are what the "
         "bot really gets."),
        ("steady", f"{STEADY_DAYS} days in a row without a gap", clean, STEADY_DAYS,
         "This Mac recording straight through while the bot can hold positions (9:30 AM to "
         "3:45 PM). One gap starts the count again."),
        ("ml", "The machine-learning filter's first verdict worth trusting", tested, trust,
         f"Each new day is a test of a model trained only on the days before it; {trust} such "
         "days and its verdict means something."),
        ("skip", "Skipping the report card's losers is put to the test",
         len(table), rc.MIN_HISTORY + rc.MIN_TEST_DAYS,
         f"Grades from {rc.MIN_HISTORY} days, then {rc.MIN_TEST_DAYS} days to see whether the "
         "strategies graded losing really went on to do worse."),
        ("days", "Enough days for the real-money bar", good, MIN_DAYS,
         f"The bar's first line: {MIN_DAYS} days recorded well enough to test on."),
    ]  # fmt: skip
    waiting, reached = [], []
    for key, label, have, need, detail in counts:
        if have >= need:
            reached.append(label)
            continue
        on = trading_days_from(first, need - have)[-1]
        waiting.append({"key": key, "label": label, "have": have, "need": need, "on": str(on),
                        "detail": detail})  # fmt: skip
    on = changes.freeze(project or data_dir.parent, today)
    if on is not None:
        waiting.append({
            "key": "freeze", "label": "The trading code's freeze ends", "have": None,
            "need": None, "on": on["until"],
            "detail": "Until then how the bot trades stays exactly as it is, so every day can "
            "be compared with the others. After it: the review, with the days recorded.",
        })  # fmt: skip
    waiting.sort(key=lambda w: (w["on"], w["label"]))
    return {
        "waiting": waiting,
        "reached": reached,
        "today": str(today),
        "counting_from": str(first),
    }


def headline(met: int, lines: list[Line]) -> str:
    if met == len(lines):
        return "Every line holds."
    if met == len(lines) - 1 and not lines[-1].met:
        return "Every line holds but the last: the order code, built when you ask."
    return f"Not ready: {met} of {len(lines)} lines hold so far."


def format_summary(s: dict) -> str:
    out = [f"Ready for real money? {s['headline']} (The bar was set on {s['set_on']}.)", ""]
    marks = {True: "yes", False: "no ", None: " - "}
    for line in s["lines"]:
        out.append(f"  [{marks[line['met']]}] {line['label']}")
        out.append(f"        {line['detail']}")
    coming = s["ahead"]["waiting"]
    if coming:
        out += ["", "What happens when, if every trading day from now is recorded:"]
        for w in coming:
            day = date.fromisoformat(w["on"])
            count = f"  ({w['have']} of {w['need']})" if w["need"] else ""
            out.append(f"  {day:%a %b %-d}  {w['label']}{count}")
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ready for real money? The bar, and where it stands."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    print(format_summary(summary(args.data)))


if __name__ == "__main__":
    main()
