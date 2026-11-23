"""Conditions: when trades have worked, by everything known at the moment of entry.

Every backtested trade is saved with the facts at its entry (features.py: the chart, the
indicators, the time of day, the news and headlines, VIX, the bigger picture, related
markets and order flow, the calendar). This groups the trades by each of those, e.g. "with
the 30-minute trend" against "against it", and asks of each group: did its trades do
better or worse than the other trades on the same days?

Comparing on the same days keeps the day itself out of it (a good day lifts every group).
The comparison is judged by days, not trades (trades on one day move together), with a
range allowing for luck across every group compared at once (Bonferroni: with a hundred
comparisons, about five would look real at 95% by chance). A finding must also point the
same way in the earlier and the later half of the days: a pattern that held once and
then vanished is likely noise.

A finding is a lead to test with a full backtest (the `hint`, e.g. `spy0dte-compare
--htf`), never a rule to adopt from here: the groups overlap, and the strategies trade
differently.

    uv run spy0dte-conditions [--strategy NAME | --style scalp]
"""

# ruff: noqa: E501 - the table of conditions reads best one condition to a line

from __future__ import annotations

import argparse
import functools
import math
import statistics
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

MIN_TRADES = 20  # in a group, to compare it
MIN_DAYS = 5  # days with trades both in and out of the group
CONFIDENCE = 0.95  # two-sided, before allowing for the number of comparisons
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")

Record = object  # ml.TradeRecord: day, strategy, features, pnl


def _f(name: str, default: float = 0.0) -> Callable:
    return lambda r: r.features.get(name, default)


def _recorded(name: str) -> Callable:
    """A related-markets fact: exactly 0 means it wasn't recorded (before 9/30/2026)."""
    return lambda r: r.features.get(name, 0.0) != 0.0


# Each condition: key, title, the question it answers, the filter to test it with (or
# None), and its groups as (label, test). A trade can fall in no group (e.g. not recorded).
CONDITIONS: list[tuple[str, str, str, str | None, list[tuple[str, Callable]]]] = [
    ("time", "Time of day", "When was the trade opened?", "spy0dte-compare --hours morning", [
        ("9:30–10:00", lambda r: _f("minutes_since_open")(r) < 30),
        ("10:00–11:30", lambda r: 30 <= _f("minutes_since_open")(r) < 120),
        ("11:30–1:30", lambda r: 120 <= _f("minutes_since_open")(r) < 240),
        ("1:30–3:00", lambda r: 240 <= _f("minutes_since_open")(r) < 330),
        ("After 3:00", lambda r: _f("minutes_since_open")(r) >= 330),
    ]),
    ("htf", "The 30-minute trend", "Was the trade with the bigger picture?", "spy0dte-compare --htf", [
        ("With it", lambda r: _f("htf_trend")(r) > 0),
        ("Unclear", lambda r: _f("htf_trend")(r) == 0),
        ("Against it", lambda r: _f("htf_trend")(r) < 0),
    ]),
    ("chop", "Choppiness", "Was the market trending or going sideways?", "spy0dte-compare --chop 61.8", [
        ("Trending (under 38.2)", lambda r: _f("choppiness", 50)(r) < 38.2),
        ("In between", lambda r: 38.2 <= _f("choppiness", 50)(r) <= 61.8),
        ("Choppy (over 61.8)", lambda r: _f("choppiness", 50)(r) > 61.8),
    ]),
    ("ema", "The EMAs (9 and 21)", "Did the short-term trend point the trade's way?", None, [
        ("With it", lambda r: _f("trend_strength")(r) > 0.3),
        ("Flat", lambda r: -0.3 <= _f("trend_strength")(r) <= 0.3),
        ("Against it", lambda r: _f("trend_strength")(r) < -0.3),
    ]),
    ("vwap", "VWAP", "Was price on the trade's side of VWAP?", None, [
        ("On its side", lambda r: _f("vwap_distance")(r) > 0),
        ("The other side", lambda r: _f("vwap_distance")(r) < 0),
    ]),
    ("rsi", "RSI", "How far had momentum run the trade's way?", None, [
        ("Stretched its way (over 70 / under 30)", lambda r: _f("rsi_momentum")(r) > 20),
        ("Its way", lambda r: 0 < _f("rsi_momentum")(r) <= 20),
        ("Against it", lambda r: _f("rsi_momentum")(r) <= 0),
    ]),
    ("volume", "Volume", "How busy was the entry candle?", None, [
        ("Heavy (1.5x usual)", lambda r: _f("volume_ratio", 1)(r) > 1.5),
        ("Normal", lambda r: 0.7 <= _f("volume_ratio", 1)(r) <= 1.5),
        ("Light", lambda r: _f("volume_ratio", 1)(r) < 0.7),
    ]),
    ("day_move", "SPY's day so far", "Had SPY already moved the trade's way today?", None, [
        ("Already moved its way (1+ ATR)", lambda r: _f("day_move")(r) > 1),
        ("Little either way", lambda r: -1 <= _f("day_move")(r) <= 1),
        ("Moved against it (1+ ATR)", lambda r: _f("day_move")(r) < -1),
    ]),
    ("move_used", "The expected move", "How much of today's expected move had SPY used?", None, [
        ("Under half", lambda r: 0 < _f("move_used")(r) < 0.5),
        ("Half to all", lambda r: 0.5 <= _f("move_used")(r) <= 1),
        ("More than all", lambda r: _f("move_used")(r) > 1),
    ]),
    ("news", "Economic news", "Was there big economic news?", "spy0dte-compare --no-news-pause", [
        ("High-impact news day", lambda r: _f("news_day")(r) > 0),
        ("Within 30 min after news", lambda r: _f("news_recent")(r) > 0),
        ("Quiet day", lambda r: _f("news_day")(r) == 0),
    ]),
    ("mood", "The headlines", "Did the pre-market headlines lean the trade's way?", "spy0dte-compare --mood 0.3", [
        ("With the trade", lambda r: _f("premarket_mood")(r) > 0.2),
        ("Mixed", lambda r: -0.2 <= _f("premarket_mood")(r) <= 0.2),
        ("Against it", lambda r: _f("premarket_mood")(r) < -0.2),
    ]),
    ("overnight", "Overnight", "Did the futures move the trade's way overnight?", None, [
        ("With the trade", lambda r: _f("futures_overnight")(r) > 0.2),
        ("Little change", lambda r: -0.2 <= _f("futures_overnight")(r) <= 0.2),
        ("Against it", lambda r: _f("futures_overnight")(r) < -0.2),
    ]),
    ("gap", "The opening gap", "Did SPY open away from yesterday's close the trade's way?", None, [
        ("Gapped its way", lambda r: _f("gap")(r) > 0.1),
        ("Little gap", lambda r: -0.1 <= _f("gap")(r) <= 0.1),
        ("Gapped against it", lambda r: _f("gap")(r) < -0.1),
    ]),
    ("vix", "VIX term structure", "Did the market expect a calm or a stressed day?", "spy0dte-compare --regime calm", [
        ("Calm (VIX1D/VIX9D under 0.85)", lambda r: 0 < _f("vix_term")(r) < 0.85),
        ("Normal", lambda r: 0.85 <= _f("vix_term")(r) <= 1.1),
        ("Stressed (over 1.1)", lambda r: _f("vix_term")(r) > 1.1),
    ]),
    ("vix_move", "VIX in the last 15 minutes", "Was the fear gauge moving the trade's way?", "spy0dte-compare --vix 0.02", [
        ("With the trade (falling for calls)", lambda r: _f("vix_move")(r) > 0.5),
        ("Little change", lambda r: -0.5 <= _f("vix_move")(r) <= 0.5),
        ("Against it (rising for calls)", lambda r: _f("vix_move")(r) < -0.5),
    ]),
    ("vix_together", "SPY and VIX", "Were SPY and VIX moving the same way (a warning)?", None, [
        ("The same way", lambda r: _f("vix_divergence")(r) > 0),
        ("As usual", lambda r: _f("vix_divergence")(r) == 0),
    ]),
    ("breadth", "The average stock (RSP)", "Was the broad market moving the trade's way?", "spy0dte-compare --breadth", [
        ("With the trade", lambda r: _recorded("breadth")(r) and _f("breadth")(r) > 0.1),
        ("Flat", lambda r: _recorded("breadth")(r) and -0.1 <= _f("breadth")(r) <= 0.1),
        ("Against it", lambda r: _recorded("breadth")(r) and _f("breadth")(r) < -0.1),
    ]),
    ("tech", "Big tech (QQQ)", "Were the big tech stocks moving the trade's way?", None, [
        ("With the trade", lambda r: _recorded("tech_move")(r) and _f("tech_move")(r) > 0.1),
        ("Flat", lambda r: _recorded("tech_move")(r) and -0.1 <= _f("tech_move")(r) <= 0.1),
        ("Against it", lambda r: _recorded("tech_move")(r) and _f("tech_move")(r) < -0.1),
    ]),
    ("bonds", "The bond market", "Did riskier bonds against Treasuries lean the trade's way?", None, [
        ("With the trade", lambda r: _recorded("bonds_mood")(r) and _f("bonds_mood")(r) > 0.05),
        ("Even", lambda r: _recorded("bonds_mood")(r) and -0.05 <= _f("bonds_mood")(r) <= 0.05),
        ("Against it", lambda r: _recorded("bonds_mood")(r) and _f("bonds_mood")(r) < -0.05),
    ]),
    ("flow", "Order flow", "Had the last 15 minutes' volume traded the trade's way?", None, [
        ("With the trade (55%+)", lambda r: _recorded("order_flow")(r) and _f("order_flow")(r) > 0.05),
        ("Even", lambda r: _recorded("order_flow")(r) and -0.05 <= _f("order_flow")(r) <= 0.05),
        ("Against it", lambda r: _recorded("order_flow")(r) and _f("order_flow")(r) < -0.05),
    ]),
    ("side", "Calls or puts", "Which way was the trade?", None, [
        ("Calls", lambda r: _f("is_call")(r) > 0),
        ("Puts", lambda r: _f("is_call")(r) == 0),
    ]),
    ("weekday", "Weekday", "Which day of the week?", None, [
        (name, lambda r, i=i: r.day.weekday() == i) for i, name in enumerate(WEEKDAYS)
    ]),
    ("calendar", "The calendar", "Was it a special day?", None, [
        ("Fed decision day", lambda r: _f("fed_day")(r) > 0),
        ("Turn of the month", lambda r: _f("turn_of_month")(r) > 0),
        ("Monthly options expiration", lambda r: _f("monthly_expiration")(r) > 0),
    ]),
    ("price", "The option's price", "How much did the option cost?", "spy0dte-compare --strike 1", [
        ("Under $0.50", lambda r: 0 < _f("option_price")(r) < 0.5),
        ("$0.50–$1.50", lambda r: 0.5 <= _f("option_price")(r) <= 1.5),
        ("Over $1.50", lambda r: _f("option_price")(r) > 1.5),
    ]),
    ("spread", "The bid/ask spread", "How wide was the option's spread?", "spy0dte-compare --mid", [
        ("1¢", lambda r: _f("spread_cents")(r) <= 1.5),
        ("2–3¢", lambda r: 1.5 < _f("spread_cents")(r) <= 3.5),
        ("4¢ or more", lambda r: _f("spread_cents")(r) > 3.5),
    ]),
    ("reward", "Target against stop", "How far was the target, in risks?", None, [
        ("Under 1.5x", lambda r: 0 < _f("reward_risk")(r) < 1.5),
        ("1.5x–2.5x", lambda r: 1.5 <= _f("reward_risk")(r) <= 2.5),
        ("Over 2.5x", lambda r: _f("reward_risk")(r) > 2.5),
    ]),
]  # fmt: skip


@dataclass(frozen=True, slots=True)
class Group:
    label: str
    trades: int
    days: int  # days with trades both in and out of the group (the comparison's sample)
    per_trade: float  # its average trade, after fees
    win_rate: float
    diff: float | None  # per trade, against the other trades on the same days
    low: float | None  # the range of `diff`, allowing for luck across every comparison
    high: float | None
    verdict: str  # "better", "worse", "no clear difference", "too few", or "all trades"
    held: bool | None  # the difference pointed the same way in both halves of the days


@dataclass(frozen=True, slots=True)
class Condition:
    key: str
    title: str
    question: str
    hint: str | None
    groups: list[Group]


@functools.lru_cache(maxsize=512)
def _t(p: float, df: int) -> float:
    from scipy.stats import t

    return float(t.ppf(p, df))


def _paired(records: list, inside: list[bool]) -> dict[date, float]:
    """Each day's average trade in the group minus the average of the others that day,
    for days with both."""
    sums: dict[date, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
    for r, yes in zip(records, inside, strict=True):
        s = sums[r.day]
        if yes:
            s[0] += r.pnl
            s[1] += 1
        else:
            s[2] += r.pnl
            s[3] += 1
    return {d: s[0] / s[1] - s[2] / s[3] for d, s in sums.items() if s[1] and s[3]}


def analyze(records: list) -> dict:
    """Every condition's groups compared, and the findings that stand out from luck."""
    raw = []
    for key, _title, _question, _hint, groups in CONDITIONS:
        for label, test in groups:
            inside = [bool(test(r)) for r in records]
            chosen = [r for r, yes in zip(records, inside, strict=True) if yes]
            diffs = _paired(records, inside)
            raw.append((key, label, chosen, diffs))
    testable = [x for x in raw if len(x[2]) >= MIN_TRADES and len(x[3]) >= MIN_DAYS]
    k = max(len(testable), 1)
    groups: dict[str, list[Group]] = defaultdict(list)
    for key, label, chosen, diffs in raw:
        trades = len(chosen)
        per_trade = sum(r.pnl for r in chosen) / trades if trades else 0.0
        win_rate = sum(r.pnl > 0 for r in chosen) / trades if trades else 0.0
        diff = low = high = held = None
        verdict = "all trades" if trades == len(records) and trades else "too few"
        if trades >= MIN_TRADES and len(diffs) >= MIN_DAYS:
            values = [diffs[d] for d in sorted(diffs)]
            n = len(values)
            diff = statistics.fmean(values)
            se = statistics.stdev(values) / math.sqrt(n) if n > 1 else 0.0
            crit = _t(1 - (1 - CONFIDENCE) / 2 / k, n - 1)
            low, high = diff - crit * se, diff + crit * se
            half = n // 2
            first, second = statistics.fmean(values[:half]), statistics.fmean(values[half:])
            held = (first > 0) == (second > 0) == (diff > 0)
            verdict = "better" if low > 0 else "worse" if high < 0 else "no clear difference"
        groups[key].append(
            Group(
                label,
                trades,
                len(diffs),
                round(per_trade, 2),
                round(win_rate, 3),
                _r(diff),
                _r(low),
                _r(high),
                verdict,
                held,
            )  # fmt: skip
        )
    conditions = [
        Condition(key, title, question, hint, groups[key])
        for key, title, question, hint, _ in CONDITIONS
    ]
    days = {r.day for r in records}
    findings = []
    for c in conditions:
        for g in c.groups:
            if g.verdict in ("better", "worse") and g.held:
                findings.append(
                    {
                        "condition": c.title, "group": g.label, "verdict": g.verdict,
                        "diff": g.diff, "trades": g.trades, "days": g.days, "hint": c.hint,
                        "text": f"{c.title}, {g.label.lower()}: {_money(g.diff)} a trade against "
                        f"the other trades on the same days ({g.trades} trades over "
                        f"{g.days} days), in both halves of them.",
                    }
                )  # fmt: skip
    findings.sort(key=lambda f: -abs(f["diff"]) * math.sqrt(f["trades"]))
    return {
        "trades": len(records),
        "days": len(days),
        "per_trade": round(sum(r.pnl for r in records) / len(records), 2) if records else 0.0,
        "comparisons": len(testable),
        "min": {"trades": MIN_TRADES, "days": MIN_DAYS},
        "conditions": [asdict(c) for c in conditions],
        "findings": findings,
    }


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 2)


def _money(x: float) -> str:
    return f"{'−' if x < 0 else '+'}${abs(x):,.2f}"


# --- loading the trades ---

_loaded: dict[tuple, list] = {}


def load_all(data_dir: Path) -> list:
    """Every recorded day's backtested trades with their facts at entry, for the current
    code (the scoreboard saves them nightly). Read again only when the files change."""
    from spy0dte.ml import RECORDS_DIR, load_records
    from spy0dte.scoreboard import code_version

    folder = data_dir / RECORDS_DIR
    paths = sorted(folder.glob("*.json")) if folder.exists() else []
    version = code_version()
    key = (str(data_dir), version, tuple((p.name, p.stat().st_mtime) for p in paths))
    if key not in _loaded:
        _loaded.clear()
        records = []
        for p in paths:
            records += load_records(data_dir, date.fromisoformat(p.stem), version) or []
        _loaded[key] = records
    return _loaded[key]


def main() -> None:
    from spy0dte.strategies import STRATEGIES, style_of

    parser = argparse.ArgumentParser(description="When have trades worked? By every fact at entry.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--strategy", choices=list(STRATEGIES), metavar="NAME")
    group.add_argument("--style", choices=["scalp", "day", "spread"])
    args = parser.parse_args()
    records = load_all(args.data)
    if args.strategy:
        records = [r for r in records if r.strategy == args.strategy]
    elif args.style:
        records = [
            r for r in records if r.strategy in STRATEGIES and style_of(r.strategy) == args.style
        ]
    if not records:
        print("No backtested trades for the current code yet: they're saved after the close.")
        return
    a = analyze(records)
    print(f"{a['trades']} trades over {a['days']} days, {_money(a['per_trade'])} a trade on "
          f"average; {a['comparisons']} groups compared.\n")  # fmt: skip
    for c in a["conditions"]:
        print(c["title"])
        for g in c["groups"]:
            vs = f"{_money(g['diff'])} vs others" if g["diff"] is not None else ""
            held = "" if g["held"] is None else ("  held" if g["held"] else "  flipped")
            print(f"  {g['label']:<40}{g['trades']:>6} trades  {_money(g['per_trade']):>9} a "
                  f"trade  {vs:>18}  {g['verdict']}{held}")  # fmt: skip
        print()
    print("Findings (clear, and pointing the same way in both halves of the days):")
    for f in a["findings"] or [{"text": "none yet", "hint": None}]:
        print(f"  - {f['text']}" + (f"  Test: uv run {f['hint']}" if f["hint"] else ""))


if __name__ == "__main__":
    main()
