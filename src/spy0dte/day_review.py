"""The day's review, made every evening (2026-12-22, the owner: "analyze today ... and in the
future I want the analysis and research automated").

What docs/DAY-REVIEWS.md did by hand from 11/9 to 12/2, done by the evening step "review the day"
from what the bot and the evening run already saved, none of it typed by hand:
- **The market:** SPY's day, its legs, the related markets, the headlines' themes, and what the
  same-day straddle cost against what SPY did (big_move_days.case).
- **The night before:** SPY's overnight session against the nights before (night_study.reading).
- **What the morning said:** the 9:12 forecast, the 9:45 big-day flag beside what came, dealers'
  gamma, the level breaks, the event cards and the briefing.
- **The paper trades:** sorted every way (side, how they ended, first or later, half hour, chosen
  exit), split by the Greeks (costs.py), the best and worst strategies.
- **Live against the backtest** (the reconcile step's file).
- **Could it have done better?** Like for like: each strategy's own exits, replayed on the same
  recording (exits_live.own_of). Hindsight: every option held to 3:45 with no stop, and the trades
  after a quiet 9:45 flag.
- **The live days so far** (`so_far`): the bot against the straddle, the flag's calls, the chosen
  exits against own, live against the backtest, from every review kept since `FIRST`.
- **The running:** the data's grade, the evening run's troubles so far, the day's messages.

Kept in data/reviews/DAY.json (`FORMAT`); its words (`sections`) are made from those facts when
read, for the app's Today page and the evening summary. It only reads and describes: a hindsight
line uses what was known only at the close, a review never changes a rule, and an idea from one
day is tested over the years, and on days it hasn't seen, before anything trades it.

    uv run python -m spy0dte.day_review 2026-12-21      # (re)make one day's review
    uv run python -m spy0dte.day_review --missing       # every live day without one, in order
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from spy0dte.models import ET

FOLDER = Path("reviews")
FORMAT = 1  # raise when what's kept changes
FIRST = date(2026, 10, 28)  # the live days counted "so far": from the chosen exits' first day
FLAG_JUDGED_AT = 40  # the 9:45 flag's forward test is judged once at 40 quiet days
HELD_FEES = 1.24  # an option bought and sold: the fees of a round trip, as the reviews took them

THEME_WORDS = {"ai_chips": "AI and chips", "fed_rates": "the Fed and rates",
               "inflation_jobs": "inflation and jobs", "tariffs_trade": "tariffs and trade",
               "politics": "politics", "war": "war", "credit_banks": "credit and banks",
               "earnings": "earnings", "oil": "oil"}  # fmt: skip
MARKET_WORDS = {"SMH": "chips (SMH)", "QQQ": "the Nasdaq 100 (QQQ)", "IWM": "small caps (IWM)",
                "DIA": "the Dow (DIA)", "TLT": "long Treasuries (TLT)", "GLD": "gold (GLD)",
                "XLF": "banks (XLF)", "XLK": "tech (XLK)", "HYG": "high-yield bonds (HYG)",
                "RSP": "the equal-weight S&P (RSP)", "UUP": "the dollar (UUP)"}  # fmt: skip


def path_of(data_dir: Path, day: date) -> Path:
    return data_dir / FOLDER / f"{day}.json"


def _money(x: float | None) -> str:
    if x is None:
        return "?"
    return f"{'+' if x >= 0 else '−'}${abs(x):,.0f}"


def _pct(x: float | None, digits: int = 2) -> str:
    return "?" if x is None else f"{'+' if x >= 0 else '−'}{abs(x):.{digits}f}%"


def _s(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


# --- the facts ---


def market(data_dir: Path, day: date) -> dict | None:
    """SPY's day from its case file (big_move_days.case), how it moved against the years, and
    when it made its high and low."""
    from spy0dte import big_move_days as bm
    from spy0dte import history
    from spy0dte.app.server import candles_of
    from spy0dte.holidays import previous_trading_day
    from spy0dte.paper import moved_words
    from spy0dte.the_one import session_minutes

    ranges, d = {}, day - timedelta(days=45)
    while d < day:
        rows = session_minutes(data_dir, d) if d.weekday() < 5 else None
        if rows is not None and len(rows) == 390:
            ranges[d] = max(r[1] for r in rows) - min(r[2] for r in rows)
        d += timedelta(days=1)
    if not ranges:
        return None
    usual = statistics.fmean(ranges[s] for s in sorted(ranges)[-20:])
    before = previous_trading_day(day)
    case = bm.case(data_dir, day, before, usual, bm.load_futures(data_dir))
    if not case:
        return None
    keep = ("prev_close", "open", "high", "low", "close", "change", "open_to_close", "range",
            "range_vs_usual", "gap", "open_place", "close_place", "straddle", "straddle_at_345",
            "straddle_pnl", "net_move", "ran", "paid", "markets", "events")  # fmt: skip
    out = {k: case.get(k) for k in keep}
    out["before"] = str(before)
    moved = history.how_quiet(data_dir, day)
    out["moved"] = moved_words(*moved) if moved else None
    out["moved_more"] = round(moved[1], 3) if moved else None  # the share of days that moved more
    out["themes"] = {k: v for k, v in case["session_themes"].items() if v}
    out["legs"] = [{"from": leg["from"], "to": leg["to"], "min": leg["minutes"],
                    "pct": leg["pct"], "heads": leg["headlines"][:3]}
                   for leg in case["legs"]]  # fmt: skip
    bars = candles_of(data_dir, day)
    if bars:
        hi, lo = max(bars, key=lambda b: b.high), min(bars, key=lambda b: b.low)
        out["high_at"] = hi.start.astimezone(ET).strftime("%H:%M")
        out["low_at"] = lo.start.astimezone(ET).strftime("%H:%M")
    return out


def night(data_dir: Path, day: date) -> dict | None:
    """The night before `day`, as the Today page's card reads it; None before nights traded."""
    from spy0dte import night_study

    r = night_study.reading(data_dir, day)
    if not r.get("found") or not (r.get("night") or {}).get("minutes"):
        return None
    return {k: r.get(k) for k in ("move", "night", "vs_usual", "pre_volume", "nights_behind")}


def trades_of(data_dir: Path, day: date) -> list[dict]:
    """Every paper trade of the day, with how it ended (the plan's reason)."""
    from spy0dte.app.server import day_report

    out = []
    for r in day_report(data_dir, day)["strategies"]:
        plans = {}
        p = data_dir / "paper" / r["name"] / f"plans-{day}.jsonl"
        if p.exists():
            for line in p.read_text().splitlines():
                x = json.loads(line)
                plans[datetime.fromisoformat(x["opened"])] = x
        for t in r["trade_list"]:
            opened = datetime.fromisoformat(t["opened"])
            option = t["option"]
            side = ("spread" if ("spread" in option or "condor" in option or "/" in option)
                    else "call" if option.endswith("call") else "put")  # fmt: skip
            out.append({"strategy": r["name"], "opened": opened.astimezone(ET).strftime("%H:%M:%S"),
                        "side": side, "pnl": t["pnl"], "minutes": t["minutes"],
                        "reason": plans.get(opened, {}).get("reason", "?")})  # fmt: skip
    return out


def ending(reason: str) -> str:
    """How a trade ended, in four kinds."""
    r = reason.lower()
    if "target" in r or "kept" in r:
        return "target"
    if "stop" in r or "loss" in r or "is down" in r:
        return "stopped"
    if "closed by the bot" in r or "day's end" in r or "close" in r:
        return "day's end"
    return "other"


def group(trades: list[dict], key) -> dict:
    g: dict = defaultdict(lambda: [0, 0, 0.0])
    for t in trades:
        x = g[key(t)]
        x[0] += 1
        x[1] += t["pnl"] > 0
        x[2] = round(x[2] + t["pnl"], 2)
    return dict(sorted(g.items()))


def half_hour(opened: str) -> str:
    return opened[:2] + (":00" if opened[3:5] < "30" else ":30")


def paper(data_dir: Path, day: date, trades: list[dict]) -> dict | None:
    from spy0dte import exits
    from spy0dte.picker import load_trading
    from spy0dte.risk import RiskLimits

    if not trades:
        return None
    by: dict[str, list[dict]] = defaultdict(list)
    for t in sorted(trades, key=lambda t: t["opened"]):
        by[t["strategy"]].append(t)
    chosen = exits.in_force(data_dir, day)

    def kind(name: str) -> str:
        c = chosen.get(name)
        if c is None:
            return "own exits"
        target = c.get("target")
        if target is None:
            return "no target"
        return f"{target:g}:1" if isinstance(target, (int, float)) else c.get("label", str(target))

    greeks: dict[str, float] = defaultdict(float)
    try:
        costs = json.loads((data_dir / "costs" / f"{day}.json").read_text())["strategies"]
    except (OSError, ValueError, KeyError):
        costs = {}
    for s in costs.values():
        for k, v in (s.get("greeks") or {}).items():
            if isinstance(v, (int, float)):
                greeks[k] += v
    limit = RiskLimits().max_daily_loss
    totals = {n: sum(t["pnl"] for t in v) for n, v in by.items()}
    return {
        "trading": len(load_trading(data_dir, day) or []),
        "traded": len(by), "trades": len(trades), "won": sum(t["pnl"] > 0 for t in trades),
        "pnl": round(sum(t["pnl"] for t in trades), 2),
        "green": sum(v > 0 for v in totals.values()),
        "loss_limit": limit,
        "at_loss_limit": sum(v <= -0.975 * limit for v in totals.values()),
        "greeks": {k: round(v, 2) for k, v in greeks.items()},
        "by_side": group(trades, lambda t: t["side"]),
        "by_ending": group(trades, lambda t: ending(t["reason"])),
        "by_side_ending": group(trades, lambda t: f"{t['side']} {ending(t['reason'])}"),
        "by_half_hour": group(trades, lambda t: half_hour(t["opened"])),
        "by_chosen_exit": group(trades, lambda t: kind(t["strategy"])),
        "first": [len(by), round(sum(v[0]["pnl"] for v in by.values()), 2)],
        "later": [sum(len(v) - 1 for v in by.values()),
                  round(sum(t["pnl"] for v in by.values() for t in v[1:]), 2)],
        "best": sorted(((round(totals[n], 2), n, len(v)) for n, v in by.items()), reverse=True)[:5],
        "worst": sorted((round(totals[n], 2), n, len(v)) for n, v in by.items())[:5],
    }  # fmt: skip


def _read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def morning(data_dir: Path, day: date) -> dict:
    """What was said before and early in the session, and what came of it."""
    out: dict = {}
    if x := _read(data_dir / "forecasts" / f"{day}.json"):
        out["forecast"] = {k: x.get(k) for k in ("chances", "size", "up")}
    if x := _read(data_dir / "forecasts" / f"big-{day}.json"):
        out["flag"] = {"flag": x.get("flag"), "chance": x.get("chance")}
        came = (_read(data_dir / "research" / "big-days-forward.json") or {}).get(str(day)) or {}
        if "big" in came:
            out["flag"]["big"] = came["big"]
    if x := _read(data_dir / "briefings" / f"{day}.json"):
        out["briefing"] = {k: (round(x[k], 2) if isinstance(x.get(k), float) else x.get(k))
                           for k in ("after_hours", "premarket", "futures", "vix", "vix1d",
                                     "headline_mood")}  # fmt: skip
    if x := _read(data_dir / "level-watch" / f"{day}.json"):
        out["gamma"] = {"net": x.get("gamma"), "short": x.get("short")}
        out["breaks"] = [(b["at"][11:16], b["way"]) for b in x.get("breaks", [])]
    if x := _read(data_dir / "event-cards" / f"{day}.json"):
        out["cards"] = [(c["event"].get("at"), c["event"].get("kind"), c["event"].get("topic"),
                         (c.get("came") or {}).get("lean_right"))
                        for c in x.get("cards", [])]  # fmt: skip
    return out


def messages(data_dir: Path, day: date) -> list[list[str]]:
    """The day's notifications, without the per-fill ones: [time, title, message]."""
    path = data_dir / "messages" / f"{day}.jsonl"
    out = []
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if "(paper)" in m.get("title", "") and "day done" not in m.get("title", ""):
                continue
            out.append([m["at"][11:16], m.get("title", ""), m.get("message", "")[:200]])
    return out


def running(data_dir: Path, day: date, record: dict | None) -> dict:
    out: dict = {"messages": messages(data_dir, day)}
    if q := _read(data_dir / "quality" / f"{day}.json"):
        out["grade"] = q.get("grade")
    record = record or _read(data_dir / "nightly" / f"{day}.json")
    if record:  # the steps done so far (this one is still running)
        steps = [s for s in record.get("steps") or [] if s.get("status") != "running"]
        out["steps"] = len(steps)
        out["troubles"] = [[s["doing"], s["status"], str(s.get("detail"))[:160]]
                           for s in steps if s.get("status") not in ("ok", "running")]  # fmt: skip
    return out


def live_vs_backtest(data_dir: Path, day: date) -> dict | None:
    r = _read(data_dir / "reconcile" / f"{day}.json")
    if not r:
        return None
    s = r["strategies"]
    return {"live": round(sum(x["live_pnl"] for x in s), 2),
            "backtest": round(sum(x["backtest_pnl"] for x in s), 2),
            "matched": sum(x["matched"] for x in s),
            "matched_diff": round(sum(x["matched_diff"] for x in s), 2),
            "only_live": sum(len(x["only_live"]) for x in s),
            "only_backtest": sum(len(x["only_backtest"]) for x in s)}  # fmt: skip


def own_exits(data_dir: Path, day: date, processes: int = 3) -> dict | None:
    """Like for like: the strategies whose chosen exit differs, with their own exits (replayed
    once and kept, exits_live.own_of) against the chosen ones (the scoreboard's backtest)."""
    from spy0dte import exits_live
    from spy0dte.scoreboard import _load, code_version

    own = exits_live.own_of(data_dir, day, processes)
    scored = _load(data_dir, day, code_version())
    if not own or scored is None:
        return None
    names = [n for n in own if n in scored]
    return {"strategies": len(names),
            "own": [sum(own[n][0] for n in names), round(sum(own[n][2] for n in names), 2)],
            "chosen": [sum(scored[n].trades for n in names),
                       round(sum(scored[n].pnl for n in names), 2)]}  # fmt: skip


def hindsight(data_dir: Path, day: date, trades: list[dict]) -> dict:
    """Known only at the close: every option bought, held to 3:45 with no stop (sold at the bid
    then), and the trades after the 9:45 flag was made."""
    cut = datetime.combine(day, time(15, 45), ET).astimezone(UTC).isoformat()
    buys = []
    for folder in (data_dir / "paper").iterdir() if (data_dir / "paper").exists() else []:
        f = folder / f"{day}.csv"
        if f.exists():
            with f.open(newline="") as fh:
                for r in csv.DictReader(fh):
                    if r["side"] == "buy" and "/" not in r["symbol"]:
                        buys.append((r["symbol"], float(r["price"])))
    out: dict = {}
    quotes = data_dir / "quotes" / f"{day}.csv"
    if buys and quotes.exists():
        want, last = {b[0] for b in buys}, {}
        with quotes.open(newline="") as f:
            for r in csv.DictReader(f):
                if r["ts"] > cut:
                    break
                if r["symbol"] in want:
                    last[r["symbol"]] = float(r["bid"])
        held = [(last[s] - p) * 100 - HELD_FEES for s, p in buys if s in last]
        out["held_to_345_no_stop"] = [len(held), round(sum(held), 2)]
    after = [t for t in trades if t["opened"] >= "09:47"]
    out["after_flag"] = [len(after), round(sum(t["pnl"] for t in after), 2)]
    return out


def _fit(xs: list[float], ys: list[float]) -> dict | None:
    """Least squares of ys on xs: slope, intercept and its standard error, correlation."""
    n = len(xs)
    if n < 3:
        return None
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sxx
    intercept = my - slope * mx
    resid = [y - intercept - slope * x for x, y in zip(xs, ys, strict=True)]
    s2 = sum(r * r for r in resid) / (n - 2)
    se = math.sqrt(s2 * (1 / n + mx * mx / sxx))
    try:
        corr = statistics.correlation(xs, ys)
    except statistics.StatisticsError:
        corr = None
    return {"beta": round(slope, 1), "alpha": round(intercept), "alpha_se": round(se),
            "corr": None if corr is None else round(corr, 3)}  # fmt: skip


def so_far(data_dir: Path, day: date, this: dict) -> dict:
    """The live days from `FIRST` through `day`, from the reviews kept (and `this` one)."""
    kept = {}
    for p in sorted((data_dir / FOLDER).glob("????-??-??.json")):
        d = date.fromisoformat(p.stem)
        if FIRST <= d < day and (r := _read(p)) and r.get("format") == FORMAT:
            kept[d] = r
    kept[day] = this
    days = sorted(kept)
    pnl = {d: (kept[d].get("paper") or {}).get("pnl") for d in days}
    out: dict = {"from": str(days[0]), "days": len(days),
                 "paper": round(sum(v for v in pnl.values() if v is not None), 2),
                 "green": sum((v or 0) > 0 for v in pnl.values())}  # fmt: skip
    pairs = [((kept[d].get("market") or {}).get("straddle_pnl"), pnl[d]) for d in days]
    pairs = [(x, y) for x, y in pairs if x is not None and y is not None]
    if fit := _fit([x for x, _ in pairs], [y for _, y in pairs]):
        fit["days"] = len(pairs)
        fit["agree"] = sum((x > 0) == (y > 0) for x, y in pairs)
        out["as_straddles"] = fit
    own = [kept[d]["own_exits"] for d in days if kept[d].get("own_exits")]
    if own:
        out["exits"] = {"days": len(own), "own": round(sum(o["own"][1] for o in own), 2),
                        "chosen": round(sum(o["chosen"][1] for o in own), 2),
                        "chosen_better": sum(o["chosen"][1] > o["own"][1]
                                             for o in own)}  # fmt: skip
    live = [kept[d]["live_vs_backtest"] for d in days if kept[d].get("live_vs_backtest")]
    if live:
        out["live_minus_backtest"] = round(sum(x["live"] - x["backtest"] for x in live), 2)
        out["live_days"] = len(live)
    forward = _read(data_dir / "research" / "big-days-forward.json") or {}
    flags: dict[str, list] = defaultdict(lambda: [0, 0.0, 0])  # days, after the flag, green
    for d, r in forward.items():
        if d <= str(day) and r.get("flag") and r.get("bot"):
            after = (r["bot"].get("after") or [0, 0.0])[1]
            x = flags[r["flag"]]
            x[0] += 1
            x[1] = round(x[1] + after, 2)
            x[2] += after > 0
    if flags:
        out["flags"] = dict(flags)
    return out


def day_of(now: datetime) -> date:
    """The trading day an evening run at `now` reviews: the latest one that has closed."""
    from spy0dte import evening_summary

    return evening_summary.day_of(now)


def build(data_dir: Path, day: date, record: dict | None = None, processes: int = 3) -> dict:
    """Every part of `day`'s review; a part that can't be read says so and the rest go on."""
    trades: list[dict] = []
    out: dict = {"day": str(day), "format": FORMAT}
    try:
        trades = trades_of(data_dir, day)
    except Exception as e:  # noqa: BLE001 - one part mustn't cost the review
        out["unavailable"] = {"trades": type(e).__name__}
    parts = (("market", lambda: market(data_dir, day)), ("night", lambda: night(data_dir, day)),
             ("morning", lambda: morning(data_dir, day)),
             ("paper", lambda: paper(data_dir, day, trades)),
             ("live_vs_backtest", lambda: live_vs_backtest(data_dir, day)),
             ("own_exits", lambda: own_exits(data_dir, day, processes)),
             ("hindsight", lambda: hindsight(data_dir, day, trades)),
             ("running", lambda: running(data_dir, day, record)))  # fmt: skip
    for name, part in parts:
        try:
            got = part()
        except Exception as e:  # noqa: BLE001
            out.setdefault("unavailable", {})[name] = f"{type(e).__name__}: {e}"[:160]
            continue
        if got:
            out[name] = got
    out["so_far"] = so_far(data_dir, day, out)
    out["made_at"] = datetime.now(ET).isoformat(timespec="seconds")
    return out


# --- the words ---


def title(r: dict) -> str:
    """The day in a few words: how big, its shape, and the paper result."""
    day = date.fromisoformat(r["day"])
    m = r.get("market") or {}
    words = ""
    if m:
        more = m.get("moved_more")
        size = ("big" if more is not None and more <= 0.15 else
                "quiet" if more is not None and more >= 0.6 else "")  # fmt: skip
        op, cp, change = m.get("open_place"), m.get("close_place"), m.get("change") or 0
        trend = (None if op is None or cp is None else
                 "up" if op <= 0.25 and cp >= 0.75 else "down" if op >= 0.75 and cp <= 0.25
                 else None)  # fmt: skip
        legs = len(m.get("legs") or [])
        if trend:
            words = f"a {size + ' ' if size else ''}{trend}-trend day, {_pct(change)}"
        elif legs >= 7 and size != "big":
            words = f"a {size + ', ' if size else ''}choppy day, {_pct(change)}"
        else:
            words = f"{'an ordinary' if not size else 'a ' + size} day, {_pct(change)}"
        words = words.replace("a ordinary", "an ordinary").replace("a up-", "an up-")
    pnl = (r.get("paper") or {}).get("pnl")
    tail = ", ".join(w for w in (words, _money(pnl) if pnl is not None else "") if w)
    return f"{day:%A}, {day:%B} {day.day}, {day.year}" + (f": {tail}" if tail else "")


def _market_lines(r: dict) -> list[str]:
    m = r["market"]
    before = date.fromisoformat(m["before"]) if m.get("before") else None
    gap = m.get("gap") or 0
    gap_words = ("level with" if abs(gap) < 0.05 else
                 f"up {gap:.2f}% on" if gap > 0 else f"down {abs(gap):.2f}% from")  # fmt: skip
    since = f"{before:%A}'s close" if before else "the last close"
    lines = [f"SPY opened at ${m['open']:.2f}, {gap_words} {since} (${m['prev_close']:.2f}). "
             f"It made its low (${m['low']:.2f}) at {m.get('low_at', '?')} and its high "
             f"(${m['high']:.2f}) at {m.get('high_at', '?')}, and closed at ${m['close']:.2f}, "
             f"{_pct(m.get('change'))} on the day."]  # fmt: skip
    if m.get("moved"):
        usual = m.get("range_vs_usual")
        lines.append(m["moved"] + (f" That's {usual:.2f} of the usual over the 20 sessions "
                                   "before." if usual else ""))  # fmt: skip
    legs = m.get("legs") or []
    if legs:
        big = max(legs, key=lambda leg: abs(leg["pct"]))
        lines.append(f"It moved in {_s(len(legs), 'leg')}; the biggest was {_pct(big['pct'])} "
                     f"from {big['from']} to {big['to']}.")  # fmt: skip
    markets = sorted((m.get("markets") or {}).items(), key=lambda kv: -abs(kv[1] or 0))
    beside = [f"{MARKET_WORDS.get(s, s)} {_pct(v, 1)}" for s, v in markets[:4] if v is not None]
    if beside:
        lines.append("Beside it: " + ", ".join(beside) + ".")
    themes = sorted((m.get("themes") or {}).items(), key=lambda kv: -kv[1])[:3]
    if themes:
        lines.append(
            "The headlines were mostly about "
            + ", ".join(f"{THEME_WORDS.get(k, k)} ({v})" for k, v in themes)
            + "."
        )
    if m.get("events"):
        lines.append("High-impact releases: " + "; ".join(m["events"][:4]) + ".")
    if m.get("straddle") and m.get("straddle_pnl") is not None:
        made = "made" if m["straddle_pnl"] >= 0 else "lost"
        lines.append(
            f"What the options priced: the straddle cost ${m['straddle']:.2f} at 9:46 and SPY "
            "moved "
            f"${m.get('net_move') or 0:.2f} by 3:45 ({m.get('ran') or 0:.2f} of it). Bought at the "
            f"ask and sold at the bid it {made} ${abs(m['straddle_pnl']):,.0f}: a day that "
            f"{'paid' if m.get('paid') else 'didn’t pay'}."
        )
    return lines


def _night_lines(r: dict) -> list[str]:
    n = r["night"]
    k = n.get("night") or {}
    vs = n.get("vs_usual") or {}
    wide = (k.get("range") or 0) * 100
    line = (f"SPY traded {k.get('minutes')} minutes through the night (8 PM to 4 AM), "
            f"{(k.get('volume') or 0):,.0f} shares, over a range of {wide:.2f}%.")  # fmt: skip
    if vs.get("night_range") and vs.get("night_volume"):
        line += (
            f" That's {vs['night_range']:.1f} times the usual range and "
            f"{vs['night_volume']:.1f} times the usual volume of the nights before."
        )
    else:
        line += f" Too few nights yet to call it usual or not ({n.get('nights_behind', 0)} of 15)."
    out = [line]
    if n.get("move") is not None:
        out.append(f"From the last close to 9:30 it moved {_pct(n['move'] * 100)}.")
    return out


def _way(w) -> str:
    """A level break's way: up or down (kept as 1 and -1)."""
    if isinstance(w, (int, float)):
        return "up" if w > 0 else "down"
    return str(w)


def _morning_lines(r: dict) -> list[str]:
    mo = r["morning"]
    out = []
    if f := mo.get("forecast"):
        ch = f.get("chances") or {}
        if ch:
            top = max(ch, key=ch.get)
            size = f" a day {f['size']:.2f} of the usual size" if f.get("size") else ""
            out.append(f"The 9:12 forecast said {top} {ch[top]:.0%}"
                       + (f",{size}." if size else "."))  # fmt: skip
    if g := mo.get("flag"):
        chance = g.get("chance") or 0
        line = f"The 9:45 big-day flag said {g.get('flag')} (a {chance:.0%} chance of big)"
        if "big" in g:
            right = (g["flag"] == "big") == g["big"] if g.get("flag") in ("big", "quiet") else None
            line += (
                f"; the rest of the day was {'big' if g['big'] else 'not big'} by its measure"
                + ("" if right is None else f", so it was {'right' if right else 'wrong'}")
            )
        out.append(line + ".")
    if (g := mo.get("gamma")) and g.get("net") is not None:
        way = "short" if g.get("short") else "long"
        breaks = mo.get("breaks") or []
        net = f"{g['net']:+,.0f}".replace("-", "−")
        line = f"Dealers were {way} gamma ({net})"
        line += (f"; {_s(len(breaks), 'level break')} ("
                 + ", ".join(f"{t} {_way(w)}" for t, w in breaks) + ")."
                 if breaks else "; no level breaks.")  # fmt: skip
        out.append(line)
    if cards := mo.get("cards"):
        scored = [c for c in cards if c[3] is not None]
        line = f"{_s(len(cards), 'event card')}"
        if scored:
            line += f"; {sum(bool(c[3]) for c in scored)} of {len(scored)} leaned the right way"
        out.append(line + ".")
    if (b := mo.get("briefing")) and b.get("vix") is not None:
        extra = f" (VIX1D {b['vix1d']:.1f})" if b.get("vix1d") is not None else ""
        out.append(f"VIX was {b['vix']:.1f} before the open{extra}; S&P futures overnight "
                   f"{_pct(b.get('futures'))}.")  # fmt: skip
    return out


def _paper_lines(r: dict) -> tuple[list[str], list[list[str]]]:
    p = r["paper"]
    of = f" of the {p['trading']}" if p.get("trading") else ""
    lines = [f"{p['traded']}{of} strategies traded, {p['trades']} times, for {_money(p['pnl'])}; "
             f"{p['won']} trades won and {p['green']} strategies ended up."]  # fmt: skip
    if p.get("at_loss_limit"):
        lines[0] += (f" {p['at_loss_limit']} reached their ${p.get('loss_limit', 200):,.0f} "
                     "daily loss limit.")  # fmt: skip
    rows = [["Sorted by", "Trades", "Won", "Result"]]

    def row(label: str, x: list) -> None:
        rows.append([label, f"{x[0]:,}", f"{x[1]:,}", _money(x[2])])

    for side in ("call", "put", "spread"):
        if x := p["by_side"].get(side):
            row({"call": "Calls", "put": "Puts", "spread": "Credit spreads"}[side], x)
    for end, label in (("stopped", "Stopped out"), ("day's end", "Held to the day's end"),
                       ("target", "Reached a target")):  # fmt: skip
        if x := p["by_ending"].get(end):
            row(label, x)
    rows.append(["Each strategy's first trade", f"{p['first'][0]:,}", "—", _money(p["first"][1])])
    rows.append(["Its later trades", f"{p['later'][0]:,}", "—", _money(p["later"][1])])
    halves = p.get("by_half_hour") or {}
    if len(halves) > 1:
        best = max(halves, key=lambda k: halves[k][2])
        worst = min(halves, key=lambda k: halves[k][2])
        row(f"Best half hour to enter: {best}", halves[best])
        row(f"Worst half hour to enter: {worst}", halves[worst])
    for k, x in sorted((p.get("by_chosen_exit") or {}).items(), key=lambda kv: -kv[1][0])[:2]:
        row(f"Exit: {k}", x)
    g = p.get("greeks") or {}
    if g.get("delta") is not None:
        lines.append(f"Split by the Greeks: direction {_money(g.get('delta'))}, gamma "
                     f"{_money(g.get('gamma'))}, time decay {_money(g.get('time'))}, volatility "
                     f"{_money(g.get('vol'))}; the spread paid ${g.get('spread', 0):,.0f} and fees "
                     f"${g.get('fees', 0):,.0f}.")  # fmt: skip
    ahead = [(v, n, k) for v, n, k in (p.get("best") or [])[:3] if v > 0]
    if p.get("best"):
        lines.append("Best: " + ", ".join(f"{n} {_money(v)} ({_s(k, 'trade')})"
                                          for v, n, k in ahead) + "."
                     if ahead else "No strategy ended up.")  # fmt: skip
    if p.get("worst"):
        lines.append("Worst: " + ", ".join(f"{n} {_money(v)} ({_s(k, 'trade')})"
                                           for v, n, k in p["worst"][:3]) + ".")  # fmt: skip
    return lines, rows


def _live_lines(r: dict) -> list[str]:
    x = r["live_vs_backtest"]
    diff = x["live"] - x["backtest"]
    more = "made" if diff >= 0 else "lost"
    return [f"Live {more} ${abs(diff):,.0f} more than the backtest ({_money(x['live'])} against "
            f"{_money(x['backtest'])}). {x['matched']} trades matched, "
            f"${abs(x['matched_diff']):,.0f} apart; {x['only_live']} filled only live and "
            f"{x['only_backtest']} only in the "
            "backtest."]  # fmt: skip


def _better_lines(r: dict) -> list[str]:
    out = []
    if o := r.get("own_exits"):
        diff = o["own"][1] - o["chosen"][1]
        which = "the own exits would have done" if diff > 0 else "the chosen exits did"
        out.append(f"Like for like, the strategies' own exits (the {o['strategies']} whose chosen "
                   f"exit differs): {_money(o['own'][1])} on {o['own'][0]:,} trades, against "
                   f"{_money(o['chosen'][1])} on {o['chosen'][0]:,} with the chosen ones: {which} "
                   f"${abs(diff):,.0f} better.")  # fmt: skip
    h = r.get("hindsight") or {}
    if x := h.get("held_to_345_no_stop"):
        out.append(f"Hindsight, every option bought held to 3:45 with no stop: {_money(x[1])} on "
                   f"{x[0]:,}.")  # fmt: skip
    flag = ((r.get("morning") or {}).get("flag") or {}).get("flag")
    if flag == "quiet" and (x := h.get("after_flag")) and r.get("paper"):
        did = "made" if x[1] >= 0 else "lost"
        out.append(f"Hindsight, nothing after the 9:45 quiet flag: {x[0]:,} of the "
                   f"{r['paper']['trades']:,} trades came after it, and they {did} "
                   f"${abs(x[1]):,.0f}.")  # fmt: skip
    return out


def _so_far_lines(r: dict) -> list[str]:
    s = r["so_far"]
    since = date.fromisoformat(s["from"])
    out = [f"Over {_s(s['days'], 'live day')} from {since.month}/{since.day}, the paper accounts "
           f"came to {_money(s['paper'])}, green on {s['green']}."]  # fmt: skip
    if a := s.get("as_straddles"):
        luck = abs(a["alpha"]) < 2 * a["alpha_se"]
        out.append(f"The bot moved like {a['beta']:.1f} straddles (correlation {a['corr']:.2f}) "
                   f"and was green or red with the straddle on {a['agree']} of {a['days']} days. "
                   f"What's left over is {_money(a['alpha'])} a day, give or take "
                   f"${a['alpha_se']:,.0f}"
                   + (": no more than luck." if luck else "."))  # fmt: skip
    if f := s.get("flags"):
        q = f.get("quiet")
        parts = ", ".join(f"{_s(v[0], 'day')} {k}" for k, v in sorted(f.items()))
        line = f"The 9:45 flag's live calls: {parts}."
        if q:
            did = "made" if q[1] >= 0 else "lost"
            line += (
                f" The trades after its quiet calls {did} ${abs(q[1]):,.0f} together, green on "
                f"{q[2]} of {q[0]}; it's judged once at {FLAG_JUDGED_AT} quiet days."
            )
        out.append(line)
    if e := s.get("exits"):
        out.append(f"Like for like, the chosen exits came to {_money(e['chosen'])} and the "
                   f"strategies' own {_money(e['own'])} over {_s(e['days'], 'day')}, the chosen "
                   f"ahead on {e['chosen_better']}.")  # fmt: skip
    if "live_minus_backtest" in s:
        out.append(f"Live against the backtest over {_s(s['live_days'], 'day')}: "
                   f"{_money(s['live_minus_backtest'])}.")  # fmt: skip
    return out


def _running_lines(r: dict) -> list[str]:
    g = r["running"]
    out = []
    if g.get("grade"):
        out.append(f"The day's data graded {g['grade']}.")
    if "steps" in g:
        troubles = g.get("troubles") or []
        if troubles:
            out.append("The evening run, so far: " + "; ".join(
                f"{d} ({s}: {why})" for d, s, why in troubles) + ".")  # fmt: skip
        else:
            out.append(f"The evening run's {g['steps']} steps so far all went well.")
    msgs = g.get("messages") or []
    if msgs:
        out.append(f"{_s(len(msgs), 'message')}: " + "; ".join(
            f"{t} {title.removeprefix('SPY bot: ').replace('SPY bot (paper): ', 'paper: ')}"
            for t, title, _ in msgs[:10]) + ("…" if len(msgs) > 10 else "") + ".")  # fmt: skip
    return out


def sections(r: dict) -> list[dict]:
    """The review's words, a section a part: {"title", "lines", and maybe "table"}."""
    out = []
    plan = (("market", "The market", _market_lines), ("night", "The night before", _night_lines),
            ("morning", "What the morning said", _morning_lines),
            ("paper", "The paper trades", None),
            ("live_vs_backtest", "Live against the backtest", _live_lines),
            ("better", "Could it have done better?", _better_lines),
            ("so_far", "The live days so far", _so_far_lines),
            ("running", "The running", _running_lines))  # fmt: skip
    for key, heading, make in plan:
        if key != "better" and not r.get(key):
            continue
        try:
            if key == "paper":
                lines, table = _paper_lines(r)
                out.append({"title": heading, "lines": lines, "table": table})
                continue
            lines = make(r)
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            lines = [f"(This part couldn't be worded: {type(e).__name__}.)"]
        if lines:
            out.append({"title": heading, "lines": lines})
    return out


def markdown(r: dict) -> str:
    out = [f"## {title(r)}", ""]
    for s in sections(r):
        out += [f"### {s['title']}", ""]
        out += [f"- {line}" for line in s["lines"]]
        if s.get("table"):
            t = s["table"]
            out += ["", "| " + " | ".join(t[0]) + " |", "|" + "---|" * len(t[0])]
            out += ["| " + " | ".join(row) + " |" for row in t[1:]]
        out.append("")
    return "\n".join(out)


def read(data_dir: Path, day: date) -> dict:
    """What the app shows: the day's review worded, or that there's none yet."""
    r = _read(path_of(data_dir, day))
    if not r or r.get("format") != FORMAT:
        return {"day": str(day), "found": False}
    return {"day": str(day), "found": True, "title": title(r), "sections": sections(r),
            "made_at": r.get("made_at")}  # fmt: skip


def keep(data_dir: Path, day: date, record: dict | None = None, processes: int = 3) -> str:
    """The evening step: `day`'s review, made and kept; a line for the run's record."""
    from spy0dte.backtest import recorded_days

    if day not in recorded_days(data_dir):
        return f"no recording of {day}: no review"
    r = build(data_dir, day, record, processes)
    path = path_of(data_dir, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(r, indent=1, default=str))
    missing = sorted(r.get("unavailable") or {})
    return title(r) + (f" (without: {', '.join(missing)})" if missing else "")


def live_days(data_dir: Path) -> list[date]:
    from spy0dte import exits_live

    return [d for d in exits_live.live_days(data_dir) if d >= FIRST]


def main() -> None:
    parser = argparse.ArgumentParser(description="Make a day's review")
    parser.add_argument("day", nargs="?", type=date.fromisoformat)
    parser.add_argument("--missing", action="store_true", help="every live day without one")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--processes", type=int, default=3)
    parser.add_argument("--print", action="store_true", help="print the review's words")
    args = parser.parse_args()
    if args.missing:
        days = [d for d in live_days(args.data)
                if (_read(path_of(args.data, d)) or {}).get("format") != FORMAT]  # fmt: skip
    elif args.day:
        days = [args.day]
    else:
        days = [day_of(datetime.now(ET))]
    for d in days:  # in order, so each one's "so far" counts the ones before
        print(keep(args.data, d, processes=args.processes), flush=True)
        if args.print:
            print(markdown(_read(path_of(args.data, d))))


if __name__ == "__main__":
    main()
