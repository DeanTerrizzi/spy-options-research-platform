"""Scheduled economic news: what's coming, when, how important it is, and how SPY reacted.

Reports like inflation (CPI), the monthly jobs report, and Federal Reserve decisions can
move the whole market within seconds. The calendar comes from ForexFactory's free weekly
feed (unofficial, so it's fetched at most a few times a day and failures are tolerated),
keeping only US events. Events are saved in `data/events.csv`, so backtests know which
news came out on each recorded day, the same way the live bot did.

What the bot does with it:
- The risk limits (risk.py) pause new trades around high-impact news during market hours,
  and close open positions as the pause begins.
- Machine learning (features.py) knows whether a trade was on a big-news day or right
  after a release.
- `uv run spy0dte-events` lists the week's events and what each one means, and measures
  how much SPY moved after the events on recorded days.
"""

from __future__ import annotations

import argparse
import csv
import json
import urllib.request
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from spy0dte.models import ET, Bar

FEED_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
EVENTS_FILE = "events.csv"
IMPACTS = ("high", "medium", "low")
MARKET_OPEN, MARKET_CLOSE = time(9, 30), time(16, 0)


@dataclass(frozen=True, slots=True)
class EconomicEvent:
    when: datetime
    name: str
    impact: str  # "high", "medium", or "low"
    forecast: str = ""
    previous: str = ""

    @property
    def local(self) -> datetime:
        return self.when.astimezone(ET)

    @property
    def day(self) -> date:
        return self.local.date()

    @property
    def during_market_hours(self) -> bool:
        return MARKET_OPEN <= self.local.time() < MARKET_CLOSE

    def describe(self) -> str:
        """E.g. "8:30 AM Core PCE Price Index m/m (high impact)"."""
        return f"{format_time(self.local)} {self.name} ({self.impact} impact)"


def format_time(t: datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0")


# What common releases are, for people new to them. The first matching phrase wins.
EXPLANATIONS = [
    ("FOMC Statement", "the Federal Reserve's interest-rate decision, at 2 PM"),
    ("Federal Funds Rate", "the Fed's interest rate; changes (or surprises) move everything"),
    ("FOMC Press Conference", "the Fed chair explains the decision; moves often reverse"),
    ("FOMC Meeting Minutes", "notes from the last Fed meeting, released 3 weeks after"),
    ("Fed Chair", "the Fed chair speaking; can hint at future rate changes"),
    ("Core CPI", "consumer inflation excluding food and energy: a top market mover"),
    ("CPI", "consumer inflation: one of the biggest monthly market movers"),
    ("PPI", "wholesale (producer) inflation, often a preview of CPI"),
    ("PCE", "the Fed's preferred inflation measure"),
    ("ADP", "a private estimate of hiring, two days before the jobs report"),
    ("Non-Farm Employment", "the monthly jobs report: a top market mover"),
    ("Unemployment Rate", "part of the monthly jobs report"),
    ("Average Hourly Earnings", "wage growth, part of the monthly jobs report"),
    ("Unemployment Claims", "weekly count of new layoffs"),
    ("JOLTS", "job openings: how much demand for workers there is"),
    ("ISM Manufacturing", "survey of factory activity; above 50 means growing"),
    ("ISM Services", "survey of services, most of the economy; above 50 means growing"),
    ("Retail Sales", "how much consumers spent in stores"),
    ("GDP Price Index", "inflation across the whole economy"),
    ("GDP", "the economy's growth rate"),
    ("Consumer Confidence", "how optimistic consumers feel"),
    ("Consumer Sentiment", "how optimistic consumers feel (University of Michigan)"),
    ("Crude Oil Inventories", "weekly oil stockpiles; moves energy stocks more than SPY"),
    ("Speaks", "a Federal Reserve official speaking"),
]


def explain(name: str) -> str:
    for phrase, meaning in EXPLANATIONS:
        if phrase.lower() in name.lower():
            return meaning
    return ""


# --- fetching and saving ---


def parse_feed(items: list[dict]) -> list[EconomicEvent]:
    """US events from the ForexFactory feed's JSON."""
    events = []
    for item in items:
        impact = str(item.get("impact", "")).lower()
        if item.get("country") != "USD" or impact not in IMPACTS:
            continue  # other countries, holidays, and non-economic notes
        try:
            when = datetime.fromisoformat(item["date"]).astimezone(ET)
        except (KeyError, TypeError, ValueError):
            continue
        name = str(item.get("title", "")).strip()
        events.append(
            EconomicEvent(
                when, name, impact, item.get("forecast") or "", item.get("previous") or ""
            )
        )
    return events


def fetch_week(timeout: float = 15) -> list[EconomicEvent]:
    """This week's US events. Raises OSError or ValueError if the feed can't be read."""
    request = urllib.request.Request(FEED_URL, headers={"User-Agent": "spy0dte-bot"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return parse_feed(json.load(response))


def load_events(data_dir: Path) -> list[EconomicEvent]:
    """Every saved event, oldest first."""
    path = data_dir / EVENTS_FILE
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return [
            EconomicEvent(
                datetime.fromisoformat(r["when"]).astimezone(ET),
                r["name"],
                r["impact"],
                r["forecast"],
                r["previous"],
            )
            for r in csv.DictReader(f)
        ]


def save_events(data_dir: Path, fetched: list[EconomicEvent]) -> list[EconomicEvent]:
    """Merge newly fetched events into `data_dir/events.csv` and return everything saved.

    Fetched events replace the saved ones on the days they cover, so rescheduled or
    cancelled events don't linger; other days are kept.
    """
    covered = {e.day for e in fetched}
    events = [e for e in load_events(data_dir) if e.day not in covered] + fetched
    events.sort(key=lambda e: (e.when, e.name))
    data_dir.mkdir(parents=True, exist_ok=True)
    with open(data_dir / EVENTS_FILE, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["when", "name", "impact", "forecast", "previous"])
        for e in events:
            utc = e.when.astimezone(UTC).isoformat()
            writer.writerow([utc, e.name, e.impact, e.forecast, e.previous])
    return events


def refresh_events(data_dir: Path, max_age: timedelta = timedelta(hours=1)) -> str | None:
    """Fetch this week's events and save them, unless they were fetched within `max_age`
    (the feed blocks frequent requests). Returns an error message, or None."""
    path = data_dir / EVENTS_FILE
    if (
        path.exists()
        and datetime.now().timestamp() - path.stat().st_mtime < max_age.total_seconds()
    ):
        return None
    try:
        save_events(data_dir, fetch_week())
    except (OSError, ValueError) as e:
        return f"couldn't fetch the economic calendar ({e}); using saved events"
    return None


# --- how SPY reacted ---


@dataclass(frozen=True, slots=True)
class Reaction:
    event: EconomicEvent
    window: str  # which part of the day was measured
    move: float  # SPY's high minus low in that window, dollars
    typical: float | None  # the same window's average on recorded days without such news


REACTION_MINUTES = 15  # after a release during market hours
OPEN_MINUTES = 30  # after the open, for releases before it


def spy_range(bars: list[Bar], start: datetime, end: datetime) -> float | None:
    """SPY's high minus low over bars starting in [start, end), or None without bars."""
    inside = [b for b in bars if start <= b.start < end]
    if not inside:
        return None
    return max(b.high for b in inside) - min(b.low for b in inside)


def _window(event: EconomicEvent, day: date) -> tuple[datetime, datetime, str]:
    """The part of `day` that shows the event's effect, at the event's clock time."""
    if event.during_market_hours:
        start = datetime.combine(day, event.local.time(), tzinfo=ET)
        return start, start + timedelta(minutes=REACTION_MINUTES), f"{REACTION_MINUTES} min after"
    start = datetime.combine(day, MARKET_OPEN, tzinfo=ET)
    return start, start + timedelta(minutes=OPEN_MINUTES), f"first {OPEN_MINUTES} min"


def reactions(
    events: Iterable[EconomicEvent],
    bars_by_day: dict[date, list[Bar]],
    impacts: tuple[str, ...] = ("high", "medium"),
) -> list[Reaction]:
    """How much SPY moved after each event on a recorded day, next to what's typical for
    that time of day on recorded days without such news."""
    events = [e for e in events if e.impact in impacts]
    news_days = {e.day for e in events}
    result = []
    for event in events:
        bars = bars_by_day.get(event.day)
        if not bars:
            continue
        start, end, label = _window(event, event.day)
        move = spy_range(bars, start, end)
        if move is None:
            continue
        others = []
        for day, day_bars in bars_by_day.items():
            if day not in news_days:
                s, e, _ = _window(event, day)
                other = spy_range(day_bars, s, e)
                if other is not None:
                    others.append(other)
        typical = sum(others) / len(others) if others else None
        result.append(Reaction(event, label, move, typical))
    return result


# --- the report ---


def format_week(events: list[EconomicEvent], today: date, show_low: bool = False) -> str:
    start = today - timedelta(days=today.weekday())  # Monday
    week = [
        e
        for e in events
        if start <= e.day < start + timedelta(days=7) and (show_low or e.impact != "low")
    ]
    if not week:
        return "No saved events for this week."
    lines = []
    for day in sorted({e.day for e in week}):
        lines.append(f"{day:%a %b %d}" + ("  (today)" if day == today else ""))
        for e in (e for e in week if e.day == day):
            numbers = ", ".join(
                f"{label} {value}"
                for label, value in (("forecast", e.forecast), ("previous", e.previous))
                if value
            )
            lines.append(
                f"  {format_time(e.local):>8}  {e.impact.upper():<6}  {e.name}"
                + (f"  ({numbers})" if numbers else "")
            )
            notes = [explain(e.name)]
            if not e.during_market_hours and e.impact == "high":
                notes.append("before the open: expect a jumpy first few minutes")
            note = "; ".join(n for n in notes if n)
            if note:
                lines.append(f"{'':<20}{note}")
        lines.append("")
    return "\n".join(lines).rstrip()


def format_reactions(found: list[Reaction]) -> str:
    if not found:
        return "No medium- or high-impact news on recorded days yet."
    lines = []
    for r in found:
        typical = (
            f"typical {r.typical:.2f}, {r.move / r.typical:.1f}x"
            if r.typical
            else "no news-free days to compare yet"
        )
        lines.append(
            f"  {r.event.day}  {format_time(r.event.local):>8}  {r.event.name:<32}"
            f"  SPY moved ${r.move:.2f} in the {r.window} ({typical})"
        )
    return "\n".join(lines)


def main() -> None:
    from spy0dte.backtest import load_bars_csv, recorded_days
    from spy0dte.risk import RiskLimits

    parser = argparse.ArgumentParser(description="The week's economic news and its impact.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--all", action="store_true", help="include low-impact events")
    parser.add_argument("--no-update", action="store_true", help="don't fetch; use saved events")
    args = parser.parse_args()

    if not args.no_update:
        error = refresh_events(args.data, max_age=timedelta(minutes=5))
        if error:
            print(f"Note: {error}\n")
    events = load_events(args.data)
    today = datetime.now(ET).date()
    print("This week's US economic news (New York time; impact ratings from ForexFactory)\n")
    print(format_week(events, today, args.all))

    limits = RiskLimits()
    before = limits.news_pause_before.total_seconds() // 60
    after = limits.news_pause_after.total_seconds() // 60
    join = limits.news_pause_join.total_seconds() // 60
    print(
        f"\nDuring market hours, the bot pauses new trades from {before:.0f} minutes before "
        f"until {after:.0f} minutes after high-impact news, and closes open positions as the "
        f"pause begins. Two pauses less than {join:.0f} minutes apart are one."
    )

    bars_by_day = {}
    for day in recorded_days(args.data):
        path = args.data / "bars" / f"{day}.csv"
        if path.exists():
            bars_by_day[day] = list(load_bars_csv(path))
    print("\nHow SPY reacted to news on recorded days\n")
    print(format_reactions(reactions(events, bars_by_day)))
