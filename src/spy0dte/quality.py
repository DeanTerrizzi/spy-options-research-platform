"""Data quality: a closer look at each recorded day than `coverage.py`, which only asks
whether each kind of data is there. This checks inside the session: minutes with no SPY
price, prices that are impossible or jump, 5-second candles that are missing or disagree
with the quotes, how often the options nearest SPY's price had a fresh quote (the ones the
strategies buy), and the gaps in option snapshots, order flow, and related markets. And
one thing no file shows: how late each minute's candle reached the live bot (from its own
log), since a candle that arrives late is saved with its true time.

Tuning, a few weeks from now, rests on these days: a flaw found now can be explained, or
the day set aside, instead of quietly skewing a result.

    uv run spy0dte-quality              # every recorded day
    uv run spy0dte-quality 2026-10-01   # one day, in detail

Each day's check is saved in `data/quality/DAY.json` and redone when the day's files
change (the backup recorder can fill them). The nightly run checks new days; the Data page
shows them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from spy0dte.models import ET
from spy0dte.recorder import CONTEXT_SYMBOLS, REGULAR_CLOSE, load_sessions, occ_symbol

QUALITY_DIR = "quality"
VERSION = 5  # bump when the checks change, so saved days are checked again (5: candle lengths)
MARKET_OPEN = time(9, 30)
INDEXES = ("VIX",)
JUMP = 0.003  # SPY's mid moving this much (0.3%, about $2) from one quote to the next
WIDE_SPY = 0.10  # dollars: SPY's spread is nearly always a cent or two
FRESH = timedelta(minutes=2)  # an option quote older than this is stale
BAR_MISMATCH = 0.25  # dollars between a candle's close and SPY's quote then
LATE = timedelta(seconds=2)  # a row stamped this long before the one before it
CROSSED_OK = 0.001  # option quotes with the bid above the ask: a few are the feed's
FAR_OK = 5  # candles far from the quotes: one or two happen (a late print)
LATE_CANDLES = timedelta(minutes=2)  # the live bot's candles this late (the day's middle one)
CANDLE_LINE = re.compile(r"^(\d\d):(\d\d):(\d\d)  (\d\d):(\d\d) candle  SPY ")
# Grades: the share of the session's minutes with SPY quotes, near-the-money option
# quotes, and 5-second candles.
GOOD, USABLE = 0.99, 0.90


def session(data_dir: Path, day: date) -> tuple[datetime, datetime]:
    """The day's regular session in New York time (an early close if recorded)."""
    hours = load_sessions(data_dir).get(day)
    opened, closed = hours if hours else (MARKET_OPEN, REGULAR_CLOSE)
    return datetime.combine(day, opened, tzinfo=ET), datetime.combine(day, closed, tzinfo=ET)


def _key(moment: datetime) -> str:
    """A time's minute as the files stamp it: UTC, to the minute."""
    return moment.astimezone(UTC).isoformat()[:16]


def _gaps(minutes: list[str], have: set[str], at_least: int = 2) -> list[list[str]]:
    """Runs of `at_least` or more session minutes missing from `have`, as [first, last]
    in New York time ("10:03")."""
    runs, start, last = [], None, None
    for m in [*minutes, None]:
        if m is not None and m not in have:
            start = start or m
            last = m
            continue
        if start is not None:
            length = minutes.index(last) - minutes.index(start) + 1
            if length >= at_least:
                runs.append([_et(start), _et(last)])
            start = None
    return runs


def _et(key: str) -> str:
    return datetime.fromisoformat(key + ":00+00:00").astimezone(ET).strftime("%H:%M")


def _share(have: int, total: int) -> float:
    return round(have / total, 4) if total else 0.0


def _lines(path: Path):
    """A CSV's fields, row by row, minus a cut-off last line."""
    if not path.exists():
        return
    with open(path) as f:
        next(f, None)
        for line in f:
            if line.endswith("\n"):
                yield line[:-1].split(",")


def check_quotes(data_dir: Path, day: date, minutes: list[str]) -> dict:
    """SPY's and VIX's minutes, bad and jumping prices, late rows, and how often the
    options nearest SPY's price were fresh."""
    in_session = set(minutes)
    spy_minutes, index_minutes = set(), set()
    spy_crossed = crossed = nonpositive = wide = late = rows = options = 0
    jumps, mids = [], {}  # SPY's last mid in each minute
    last_seen: dict[str, datetime] = {}  # each option's (and VIX's) latest quote
    fresh = 0
    previous_mid = latest = None
    current = None  # the minute being read

    def close_minute(key: str) -> None:
        """At a minute's end: were VIX, and both options at SPY's nearest strike, fresh?"""
        nonlocal fresh
        if key not in in_session:
            return
        end = datetime.fromisoformat(key + ":00+00:00") + timedelta(minutes=1)
        if all((seen := last_seen.get(i)) and end - seen <= FRESH for i in INDEXES):
            index_minutes.add(key)  # it changes only now and then, so fresh counts
        if previous_mid is None:
            return
        strike = round(previous_mid)
        if all(
            (seen := last_seen.get(occ_symbol(day, right, strike))) and end - seen <= FRESH
            for right in ("C", "P")
        ):
            fresh += 1

    for parts in _lines(data_dir / "quotes" / f"{day}.csv"):
        if len(parts) != 4:
            continue
        try:
            ts = datetime.fromisoformat(parts[0])
            bid, ask = float(parts[2]), float(parts[3])
        except ValueError:
            continue
        rows += 1
        if latest is not None and ts < latest - LATE:
            late += 1
        latest = ts if latest is None or ts > latest else latest
        key = _key(latest)
        if key != current:
            if current is not None:
                close_minute(current)
            current = key
        symbol = parts[1]
        if symbol == "SPY":
            if bid > ask:
                spy_crossed += 1
            if bid <= 0 or ask <= 0:
                nonpositive += 1
                continue
            if ask - bid > WIDE_SPY and key in in_session:
                wide += 1
            mid = (bid + ask) / 2
            if previous_mid and abs(mid / previous_mid - 1) > JUMP and key in in_session:
                jumps.append({"at": latest.astimezone(ET).strftime("%H:%M:%S"),
                              "from": round(previous_mid, 2), "to": round(mid, 2)})  # fmt: skip
            previous_mid = mid
            spy_minutes.add(key)
            mids[key] = mid
        elif symbol in INDEXES:
            last_seen[symbol] = latest
        else:
            options += 1
            if bid > ask:
                crossed += 1
            if ask <= 0 or bid < 0:
                nonpositive += 1
            last_seen[symbol] = latest
    if current is not None:
        close_minute(current)
    total = len(minutes)
    return {
        "rows": rows,
        "spy": _share(len(spy_minutes & in_session), total),
        "spy_gaps": _gaps(minutes, spy_minutes),
        "vix": _share(len(index_minutes & in_session), total),
        "near_money": _share(fresh, total),
        "spy_crossed": spy_crossed,
        "crossed": crossed,  # options'
        "options": options,
        "nonpositive": nonpositive,
        "wide_spy": wide,
        "jumps": jumps[:20],
        "jump_count": len(jumps),
        "late_rows": late,
        "_mids": mids,
        "_spy_minutes": spy_minutes,
    }


def check_bars(
    data_dir: Path, day: date, minutes: list[str], mids: dict[str, float], live: list[str]
) -> dict:
    """The 5-second candles: missing, impossible, or far from SPY's quotes."""
    in_session = set(minutes)
    have, bad, far = set(), 0, []
    seconds = 0
    for parts in _lines(data_dir / "bars" / f"{day}.csv"):
        if len(parts) != 7:
            continue
        try:
            o, h, low, c = (float(x) for x in parts[2:6])
        except ValueError:
            continue
        key = parts[0][:16]
        if key not in in_session:
            continue
        if parts[0][:19] not in have:
            have.add(parts[0][:19])
            seconds += 1
        if h < max(o, c) or low > min(o, c) or low <= 0:
            bad += 1
        # The candle ending a minute against SPY's last quote in that minute
        mid = mids.get(key) if parts[1][17:19] == "00" else None
        if mid is not None and abs(c - mid) > BAR_MISMATCH:
            far.append({"at": _et(key), "close": c, "quote": round(mid, 2)})
    expected = len(minutes) * 12
    covered = {k[:16] for k in have}
    return {
        "bars": _share(seconds, expected),
        "bar_gaps": _gaps(live, covered),
        "bad_bars": bad,
        "far_from_quotes": far[:20],
        "far_count": len(far),
    }


def _minute_set(path: Path, column: int = 0, symbol: str | None = None) -> set[str]:
    return {
        parts[column][:16]
        for parts in _lines(path)
        if len(parts) > column and (symbol is None or parts[0] == symbol)
    }


def check_extras(data_dir: Path, day: date, minutes: list[str], live: list[str]) -> dict:
    """Option snapshots, order flow, related markets, pre-market, headlines, briefing."""
    in_session = set(minutes)
    total = len(minutes)
    snapshots = _minute_set(data_dir / "options" / f"{day}.csv") & in_session
    flow = _minute_set(data_dir / "flow" / f"{day}.csv") & in_session
    context_path = data_dir / "context" / f"{day}.csv"
    context = {}
    if context_path.exists():
        by_symbol: dict[str, set[str]] = {}
        for parts in _lines(context_path):
            if len(parts) == 8 and parts[1][:16] in in_session:
                by_symbol.setdefault(parts[0], set()).add(parts[1][:16])
        context = {s: _share(len(by_symbol.get(s, ())), total) for s in CONTEXT_SYMBOLS}
    headlines = sum(1 for _ in _lines(data_dir / "headlines" / f"{day}.csv"))
    return {
        "snapshots": _share(len(snapshots), total),
        "snapshot_gaps": _gaps(live, snapshots, at_least=3),
        "flow": _share(len(flow), total),
        "context": context,
        "premarket": sum(1 for _ in _lines(data_dir / "premarket" / f"{day}.csv")),
        "headlines": headlines,
        "briefing": (data_dir / "briefings" / f"{day}.json").exists(),
    }


def _spans(gaps: list[list[str]], end: str | None = None) -> str:
    """ "10:03-10:07, 15:54 to the close" """

    def span(a: str, b: str) -> str:
        return f"{a} to the close" if b == end else a if a == b else f"{a}-{b}"

    return ", ".join(span(a, b) for a, b in gaps[:4]) + (
        f" and {len(gaps) - 4} more" if len(gaps) > 4 else ""
    )


def problems(r: dict) -> list[dict]:
    """What's wrong, worst first: {"level": "bad" | "warn", "text": ...}."""
    found = []

    def add(level: str, text: str) -> None:
        found.append({"level": level, "text": text})

    end = r["session"][2] if len(r["session"]) > 2 else None
    if r["spy"] < USABLE:
        add("bad", f"SPY quotes in only {r['spy']:.0%} of the session's minutes")
    elif r["spy_gaps"]:
        add("warn", f"No SPY quotes at {_spans(r['spy_gaps'], end)} (the Mac asleep or offline?)")
    stale = 1 - r["near_money"] / r["spy"] if r["spy"] else 0
    if stale > 1 - USABLE:
        add("bad", f"The options nearest SPY's price were stale in {stale:.0%} of the "
                   "minutes SPY was quoted")  # fmt: skip
    elif stale > 1 - GOOD:
        add("warn", f"The options nearest SPY's price were stale in {stale:.1%} of the "
                    "minutes SPY was quoted")  # fmt: skip
    if r["bars"] < USABLE:
        add("bad", f"Only {r['bars']:.0%} of the session's 5-second candles")
    elif r["bar_gaps"]:
        add("warn", f"No 5-second candles at {_spans(r['bar_gaps'], end)}")
    if r["spy_crossed"]:
        add("warn", f"{r['spy_crossed']} SPY quotes with the bid above the ask")
    if r["crossed"] > CROSSED_OK * max(r["options"], 1):
        add("warn", f"{r['crossed']} option quotes with the bid above the ask "
                    f"({r['crossed'] / r['options']:.1%})")  # fmt: skip
    if r["nonpositive"]:
        add("warn", f"{r['nonpositive']} quotes with a zero or negative price")
    if r["jump_count"]:
        first = r["jumps"][0]
        add("warn", f"SPY jumped over {JUMP:.1%} between quotes {r['jump_count']} times "
                    f"(first at {first['at']}: {first['from']} to {first['to']})")  # fmt: skip
    if r["bad_bars"]:
        add("warn", f"{r['bad_bars']} candles with impossible prices (high below low)")
    if r["far_count"] >= FAR_OK:
        add("warn", f"{r['far_count']} candles closed over ${BAR_MISMATCH:.2f} from SPY's quote")
    if r["wide_spy"] > 100:
        add("warn", f"SPY's spread was over ${WIDE_SPY:.2f} in {r['wide_spy']} quotes")
    if r["spy"] and r["vix"] / r["spy"] < GOOD:
        add("warn", f"VIX levels in {r['vix'] / r['spy']:.0%} of the minutes SPY was quoted")
    if r["snapshot_gaps"]:
        add("warn", f"No option snapshots at {_spans(r['snapshot_gaps'], end)}")
    best = max(r["context"].values(), default=None)
    if best is not None and best < USABLE:
        add("warn", f"Related markets' candles in only {best:.0%} of minutes")
    elif best is not None:  # a fund that trades thinly has no candle in quiet minutes
        thin = [s for s, share in r["context"].items() if share < best / 2]
        if thin:
            add("warn", f"Few candles for {', '.join(thin)} (missing, or hardly traded)")
    if r["spy"] and r["flow"] / r["spy"] < USABLE:
        add("warn", f"Order flow in {r['flow'] / r['spy']:.0%} of the minutes SPY was quoted")
    delay = r.get("candle_delay")
    if delay is not None and delay > LATE_CANDLES.total_seconds():
        add("warn", f"Candles reached the live bot {delay / 60:.0f} minutes late: its paper "
                    "trades decided on old prices (the recording itself is whole)")  # fmt: skip
    if not r["headlines"]:
        add("warn", "No headlines")
    if not r["briefing"]:
        add("warn", "No morning briefing")
    found.sort(key=lambda p: p["level"] != "bad")
    return found


def grade(r: dict) -> str:
    """ "good" (complete, clean), "usable" (gaps worth knowing), or "poor" (set it aside)."""
    core = min(r["spy"], r["near_money"], r["bars"])
    if core < USABLE:
        return "poor"
    if core < GOOD or any(p["level"] == "bad" for p in r["problems"]):
        return "usable"
    return "good"


def candle_delay(data_dir: Path, day: date) -> float | None:
    """How late each candle reached the live bot, in seconds after it ended: the day's
    middle value, from the bot's own log ("09:31:05  09:30 candle  SPY ..." is 5 seconds
    for a minute's candle). The log names a candle by its start, so its length is the usual
    step between them: a minute, or five when the strategies trading all use 5-minute
    candles (as from 2026-10-26, when "09:35:05  09:30 candle" was on time, not 4 minutes
    late). None if the bot didn't run. On 2026-10-12 and 13 the account had no live data,
    and every candle came 15 minutes late: saved with its true time, the recording looks
    whole, and only the bot's own trades, deciding on old prices, show it."""
    path = data_dir / "logs" / f"{day}.log"
    if not path.exists():
        return None
    seen: list[tuple[int, int]] = []  # (when it arrived, when it started), seconds
    with open(path, errors="replace") as f:
        for line in f:
            m = CANDLE_LINE.match(line)
            if m:
                h, mi, s, ch, cm = (int(x) for x in m.groups())
                seen.append((h * 3600 + mi * 60 + s, ch * 3600 + cm * 60))
    if not seen:
        return None
    starts = sorted({start for _, start in seen})
    steps = Counter(later - sooner for sooner, later in zip(starts, starts[1:], strict=False))
    length = steps.most_common(1)[0][0] if steps else 60
    return float(statistics.median(arrived - start - length for arrived, start in seen))


def late_candles(data_dir: Path, day: date) -> bool:
    """Whether the live bot's candles came so late that its trades decided on old prices:
    then its paper trades that day are no test of the strategies, or of the backtest."""
    delay = candle_delay(data_dir, day)
    return delay is not None and delay > LATE_CANDLES.total_seconds()


def check_day(data_dir: Path, day: date) -> dict:
    opened, closed = session(data_dir, day)
    minutes = []
    m = opened
    while m < closed:
        minutes.append(_key(m))
        m += timedelta(minutes=1)
    quotes = check_quotes(data_dir, day, minutes)
    mids = quotes.pop("_mids")
    # Gaps in the rest are counted where SPY was quoted, so one outage is reported once.
    quoted = quotes.pop("_spy_minutes")
    live = [m for m in minutes if m in quoted]
    r = {
        "day": str(day),
        # the open, the close, and the session's last minute (a gap ending there runs on)
        "session": [
            opened.strftime("%H:%M"),
            closed.strftime("%H:%M"),
            (closed - timedelta(minutes=1)).strftime("%H:%M"),
        ],  # fmt: skip
        **quotes,
        **check_bars(data_dir, day, minutes, mids, live),
        **check_extras(data_dir, day, minutes, live),
        "candle_delay": candle_delay(data_dir, day),
    }
    r["problems"] = problems(r)
    r["grade"] = grade(r)
    return r


# --- saved, and redone when the day's data changes ---

SOURCES = ("quotes", "bars", "options", "flow", "context", "premarket", "headlines", "briefings")


def _stamp(data_dir: Path, day: date) -> str:
    digest = hashlib.sha256(f"v{VERSION}".encode())
    for folder in SOURCES:
        for path in sorted((data_dir / folder).glob(f"{day}.*")):
            info = path.stat()
            digest.update(f"{path.name}|{info.st_size}|{info.st_mtime_ns}".encode())
    if (sessions := data_dir / "sessions.csv").exists():
        digest.update(str(sessions.stat().st_mtime_ns).encode())
    return digest.hexdigest()[:16]


def recorded_days(data_dir: Path) -> list[date]:
    folder = data_dir / "quotes"
    days = []
    for path in sorted(folder.glob("*.csv")) if folder.exists() else []:
        try:
            days.append(date.fromisoformat(path.stem))
        except ValueError:
            continue
    return days


def load(data_dir: Path, day: date) -> dict | None:
    path = data_dir / QUALITY_DIR / f"{day}.json"
    try:
        return json.loads(path.read_text()) if path.exists() else None
    except ValueError:
        return None


def update(data_dir: Path, now: datetime | None = None, log=print) -> list[dict]:
    """Check each finished day that's new or changed. Returns the days checked."""
    from spy0dte.scoreboard import finished

    now = now or datetime.now(ET)
    checked = []
    for day in recorded_days(data_dir):
        if not finished(day, now):
            continue
        stamp = _stamp(data_dir, day)
        saved = load(data_dir, day)
        if saved and saved.get("stamp") == stamp:
            continue
        r = {**check_day(data_dir, day), "stamp": stamp, "checked": now.isoformat()}
        path = data_dir / QUALITY_DIR / f"{day}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(r, indent=1))
        checked.append(r)
        worst = r["problems"][0]["text"] if r["problems"] else "nothing wrong"
        log(f"{day}: data {r['grade']} ({worst})")
    return checked


def summary(data_dir: Path) -> list[dict]:
    """Every checked day, newest first, for the app."""
    days = [load(data_dir, d) for d in recorded_days(data_dir)]
    return [d for d in reversed(days) if d]


def format_day(r: dict) -> str:
    lines = [
        f"{r['day']}: {r['grade'].upper()} (session {r['session'][0]}-{r['session'][1]})",
        f"  SPY quotes in {r['spy']:.1%} of minutes, near-the-money options fresh in "
        f"{r['near_money']:.1%}, 5-second candles {r['bars']:.1%}",
        f"  VIX {r['vix']:.1%}, option snapshots {r['snapshots']:.1%}, order flow "
        f"{r['flow']:.1%}, {r['premarket']} pre-market minutes, {r['headlines']} headlines",
    ]
    for p in r["problems"]:
        lines.append(f"  {'!!' if p['level'] == 'bad' else ' -'} {p['text']}")
    if not r["problems"]:
        lines.append("  Nothing wrong found.")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Check each recorded day's data quality.")
    parser.add_argument("day", nargs="?", type=date.fromisoformat, help="one day, in detail")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    if args.day:
        print(format_day(check_day(args.data, args.day)))
        return
    update(args.data, log=lambda m: None)
    days = summary(args.data)
    if not days:
        print("No finished recorded days yet.")
    for r in reversed(days):
        print(format_day(r) + "\n")


if __name__ == "__main__":
    main()
