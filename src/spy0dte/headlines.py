"""Market news headlines, collected through the day, scored as bullish or bearish.

The background service collects headlines from free news feeds (CNBC, Google News,
Investing.com) every few minutes from 4 AM on weekdays, before the market opens, and
saves them in `data/headlines/YYYY-MM-DD.csv`. Only headlines about the market as a whole
(stocks, the Fed, rates, inflation, jobs, oil, ...) are scored, each from -1 (bearish) to
+1 (bullish) with a finance word list, and averaged into a news "mood":

- the pre-market mood: headlines from the previous close up to the open, and
- the recent mood: the last hour's headlines.

The mood goes into the pre-market briefing, the machine-learning features, the optional
mood filter (skip trades against the morning's news), and the news-mood strategy.

A headline counts only from the moment the bot saw it (plus a minute), never from its
publish time, so backtests can't know news before the live bot could have.

Word-list scoring is crude: it can't read sarcasm or context ("stocks fall less than
feared"), and free feeds report news minutes after professional ones, so SPY has often
moved already. Research finds media pessimism predicts small, short-lived market moves
(Tetlock, 2007), not reliable intraday signals. Treat the mood as context to test.

    uv run spy0dte-headlines             # the news mood now, and the latest headlines
    uv run spy0dte-headlines --collect   # fetch the feeds once (the service does this)
    uv run spy0dte-headlines --history   # pre-market mood vs. SPY's day, on recorded days
"""

from __future__ import annotations

import argparse
import bisect
import csv
import fcntl
import re
import urllib.request
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

from spy0dte.models import ET, Bar

FEEDS = {
    "cnbc-top": "https://www.cnbc.com/id/100003114/device/rss/rss.html",
    "cnbc-markets": "https://www.cnbc.com/id/10000664/device/rss/rss.html",
    "cnbc-economy": "https://www.cnbc.com/id/20910258/device/rss/rss.html",
    "google-markets": "https://news.google.com/rss/search?q=stock+market+when:1d"
    "&hl=en-US&gl=US&ceid=US:en",
    "google-futures": "https://news.google.com/rss/search?q=%22stock+futures%22+when:1d"
    "&hl=en-US&gl=US&ceid=US:en",
    "investing": "https://www.investing.com/rss/news_25.rss",
}
HEADLINES_DIR = "headlines"
#: A headline is usable this long after the bot saw it: the live trader re-reads the file
#: every 30 seconds, and backtests wait just as long.
HEADLINE_DELAY = timedelta(minutes=1)
MIN_HEADLINES = 5  # a mood needs at least this many scored headlines
MARKET_OPEN, MARKET_CLOSE = time(9, 30), time(16, 0)


# --- scoring ---

# Headlines about the market as a whole; single-company news is left out.
MARKET_TERMS = (
    "stocks", "stock market", "s&p", "dow", "nasdaq", "wall street", "futures", "equities",
    "fed", "federal reserve", "interest rate", "interest rates", "rate cut", "rate cuts",
    "rate hike", "inflation", "cpi", "pce", "jobs report", "payrolls", "unemployment",
    "jobless", "treasury", "treasuries", "yields", "bond market", "recession", "economy",
    "economic", "gdp", "tariff", "tariffs", "trade war", "trade deal", "oil prices", "crude",
    "shutdown", "debt ceiling", "sell-off", "selloff", "volatility", "vix", "markets",
)  # fmt: skip


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


# Words for moving up or down. After things that hurt stocks when they rise (yields, oil,
# inflation...), they flip: "yields jump" is bearish, "inflation cools" bullish.
MOVES_UP = _words(
    "rise rises rising rose climb climbs climbed climbing gain gains gained jump jumps jumped "
    "surge surges surged surging soar soars soared soaring rally rallies rallied rallying "
    "spike spikes spiked rebound rebounds rebounded advance advances advanced"
)
MOVES_DOWN = _words(
    "fall falls falling fell drop drops dropped dropping slide slides slid sliding sink sinks "
    "sank sinking tumble tumbles tumbled plunge plunges plunged plunging slump slumps slumped "
    "decline declines declined dip dips dipped retreat retreats retreated cool cools cooled "
    "cooling ease eases eased easing slip slips slipped"
)
INVERTED = _words(
    "yield yields inflation oil crude prices unemployment claims jobless vix volatility "
    "rates layoffs"
)
STOCK_WORDS = _words("stocks stock s&p dow nasdaq futures equities markets market shares")
# Words that are good or bad for stocks whatever comes before them.
TONE_UP = _words(
    "optimism optimistic upbeat strong stronger strength beat beats boost boosts lift lifts "
    "deal truce breakthrough bullish upgrade upgrades relief recovery recovers stimulus"
)
TONE_DOWN = _words(
    "selloff rout crash crashes fear fears worry worries worried concern concerns recession "
    "weak weaker weakness miss misses missed weigh weighs weighed hurt hurts drag drags "
    "pressure slowdown stall stalls contraction downgrade downgrades bearish war tension "
    "tensions uncertainty turmoil panic shutdown default layoffs warns warning threat "
    "threats problem problems sticky"
)
PHRASES_UP = ("record high", "all-time high", "rate cut", "rate cuts", "soft landing")
PHRASES_DOWN = ("sell-off", "rate hike", "rate hikes", "hot inflation")

_WORD = re.compile(r"[a-z&']+(?:-[a-z]+)?")


def _has_term(text: str, term: str) -> bool:
    return re.search(rf"(?<![a-z]){re.escape(term)}(?![a-z])", text) is not None


def is_market_news(title: str) -> bool:
    text = title.lower()
    return any(_has_term(text, term) for term in MARKET_TERMS)


def _moves_something_inverted(words: list[str], i: int) -> bool:
    """Whether the move word at `i` is about something that hurts stocks as it rises: the
    nearest subject in the 3 words before it ("oil prices jump"), or else the next two
    ("surging Treasury yields")."""
    for w in reversed(words[max(0, i - 3) : i]):
        if w in INVERTED:
            return True
        if w in STOCK_WORDS:
            return False
    return any(w in INVERTED for w in words[i + 1 : i + 3])


def score(title: str) -> float:
    """-1 (bearish) to +1 (bullish) for stocks; 0 when no scored words appear."""
    text = title.lower()
    ups = sum(_has_term(text, p) for p in PHRASES_UP)
    downs = sum(_has_term(text, p) for p in PHRASES_DOWN)
    words = _WORD.findall(text)
    for i, word in enumerate(words):
        if word in TONE_UP:
            ups += 1
        elif word in TONE_DOWN:
            downs += 1
        elif word in MOVES_UP or word in MOVES_DOWN:
            up = (word in MOVES_UP) != _moves_something_inverted(words, i)
            ups, downs = (ups + 1, downs) if up else (ups, downs + 1)
    total = ups + downs
    return (ups - downs) / total if total else 0.0


# --- headlines and where they're saved ---


@dataclass(frozen=True, slots=True)
class Headline:
    seen: datetime  # when the bot first saw it
    published: datetime  # when the source says it was published (or `seen` if it didn't)
    source: str
    title: str
    link: str = ""

    @property
    def available(self) -> datetime:
        """When the bot may use it, live or in a backtest."""
        return self.seen + HEADLINE_DELAY

    @property
    def market(self) -> bool:
        return is_market_news(self.title)

    @property
    def score(self) -> float:
        return score(self.title)


def headline_key(title: str) -> str:
    """For spotting the same story from two feeds: Google News appends " - Source"."""
    base = re.sub(r"\s+-\s+[^-]{1,40}$", "", title.strip())
    return re.sub(r"[^a-z0-9]+", " ", base.lower()).strip()


def parse_rss(source: str, xml: bytes, seen: datetime) -> list[Headline]:
    headlines = []
    for item in ElementTree.fromstring(xml).iter("item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "")
            if published.tzinfo is None:
                published = published.replace(tzinfo=UTC)
        except (TypeError, ValueError):
            published = seen
        link = (item.findtext("link") or "").strip()
        headlines.append(Headline(seen, min(published, seen), source, title, link))
    return headlines


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / HEADLINES_DIR / f"{day}.csv"


def load_day(data_dir: Path, day: date) -> list[Headline]:
    path = _path(data_dir, day)
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return [
            Headline(
                datetime.fromisoformat(r["seen"]),
                datetime.fromisoformat(r["published"]),
                r["source"],
                r["title"],
                r["link"],
            )
            for r in csv.DictReader(f)
        ]


def load_headlines(data_dir: Path, days: list[date] | None = None) -> list[Headline]:
    """Saved headlines for `days`, or for every saved day."""
    if days is None:
        days = [date.fromisoformat(p.stem) for p in (data_dir / HEADLINES_DIR).glob("*.csv")]
    return sorted((h for d in days for h in load_day(data_dir, d)), key=lambda h: h.seen)


def save_new(data_dir: Path, fetched: list[Headline]) -> list[Headline]:
    """Append headlines not already saved today or yesterday; returns the new ones."""
    if not fetched:
        return []
    today = fetched[0].seen.astimezone(ET).date()
    known = {
        headline_key(h.title)
        for d in (today - timedelta(days=1), today)
        for h in load_day(data_dir, d)
    }
    new = []
    for h in fetched:
        key = headline_key(h.title)
        if key not in known:
            known.add(key)
            new.append(h)
    if new:
        path = _path(data_dir, today)
        path.parent.mkdir(parents=True, exist_ok=True)
        fresh = not path.exists()
        with open(path, "a", newline="") as f:
            writer = csv.writer(f)
            if fresh:
                writer.writerow(["seen", "published", "source", "title", "link"])
            for h in new:
                writer.writerow(
                    [
                        h.seen.astimezone(UTC).isoformat(),
                        h.published.astimezone(UTC).isoformat(),
                        h.source,
                        h.title,
                        h.link,
                    ]
                )
    return new


def fetch(source: str, url: str, now: datetime, timeout: float = 15) -> list[Headline]:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 spy0dte-bot"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return parse_rss(source, response.read(), now)


def collect(data_dir: Path, now: datetime | None = None) -> tuple[int, list[str]]:
    """Fetch every feed once and save new headlines. Returns (new count, problems)."""
    now = now or datetime.now(UTC)
    fetched, problems = [], []
    for source, url in FEEDS.items():
        try:
            fetched += fetch(source, url, now)
        except (OSError, ValueError, ElementTree.ParseError) as e:
            problems.append(f"{source}: {e}")
    lock_path = data_dir / HEADLINES_DIR / ".lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # one writer at a time
        new = save_new(data_dir, fetched)
    return len(new), problems


def collect_interval(now: datetime) -> timedelta:
    """Often from 4 AM to the close on weekdays; now and then otherwise."""
    local = now.astimezone(ET)
    if local.weekday() < 5 and time(4, 0) <= local.time() < MARKET_CLOSE:
        return timedelta(minutes=5)
    return timedelta(minutes=30)


def collect_if_due(data_dir: Path, now: datetime | None = None) -> str | None:
    """Collect if the last collection is older than `collect_interval`. Returns a one-line
    summary when it collected, else None."""
    now = now or datetime.now(UTC)
    stamp = data_dir / HEADLINES_DIR / ".last-collect"
    try:
        since = now - datetime.fromisoformat(stamp.read_text().strip())
        if timedelta(0) <= since < collect_interval(now) - timedelta(seconds=20):
            return None
    except (OSError, ValueError):
        pass  # never collected, or an unreadable stamp: collect now
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(now.isoformat())
    new, problems = collect(data_dir, now)
    if len(problems) == len(FEEDS):
        stamp.unlink(missing_ok=True)  # nothing worked (e.g. just woke, offline): retry soon
    summary = f"{new} new headlines" + (f"; problems: {'; '.join(problems)}" if problems else "")
    with open(data_dir / HEADLINES_DIR / "collect.log", "a") as f:
        f.write(f"{now.astimezone(ET):%Y-%m-%d %H:%M:%S}  {summary}\n")
    return summary


# --- the news mood ---


@dataclass(frozen=True, slots=True)
class Mood:
    score: float  # the average score, -1 to +1
    count: int  # scored market headlines behind it

    @property
    def label(self) -> str:
        if self.score >= 0.15:
            return "leaning bullish"
        if self.score <= -0.15:
            return "leaning bearish"
        return "mixed"

    def describe(self) -> str:
        return f"{self.label} ({self.score:+.2f} from {self.count} headlines)"


def previous_close(day: date) -> datetime:
    """4 PM on the weekday before `day`."""
    prev = day - timedelta(days=1)
    while prev.weekday() >= 5:
        prev -= timedelta(days=1)
    return datetime.combine(prev, MARKET_CLOSE, tzinfo=ET)


class HeadlineStore:
    """The headlines the bot knows about, and the moods they add up to at any moment."""

    def __init__(self, headlines: list[Headline] = ()) -> None:
        self._all: list[Headline] = []
        self._keys: set[tuple[str, str]] = set()
        self.add(headlines)

    def add(self, headlines: list[Headline]) -> None:
        for h in headlines:
            key = (h.seen.isoformat(), h.title)
            if key not in self._keys and h.market:
                self._keys.add(key)
                self._all.append(h)
        self._all.sort(key=lambda h: h.available)
        self._available = [h.available for h in self._all]
        self._scores = [h.score for h in self._all]

    def known(self, now: datetime) -> list[Headline]:
        """Market headlines usable at `now`, oldest first."""
        return self._all[: bisect.bisect_right(self._available, now)]

    def everything(self) -> list[Headline]:
        """Every market headline loaded, including ones seen too recently to trade on."""
        return list(self._all)

    def mood(self, now: datetime, start: datetime, end: datetime) -> Mood | None:
        """The mood of headlines published in [start, end) and usable at `now`."""
        n = bisect.bisect_right(self._available, now)
        scores = [
            s
            for h, s in zip(self._all[:n], self._scores[:n], strict=True)
            if start <= h.published < end and s != 0
        ]
        if len(scores) < MIN_HEADLINES:
            return None
        return Mood(sum(scores) / len(scores), len(scores))

    def premarket_mood(self, now: datetime) -> Mood | None:
        """The mood of headlines published from the previous close to today's open."""
        day = now.astimezone(ET).date()
        open_at = datetime.combine(day, MARKET_OPEN, tzinfo=ET)
        return self.mood(now, previous_close(day), open_at)

    def recent_mood(self, now: datetime, window: timedelta = timedelta(hours=1)) -> Mood | None:
        return self.mood(now, now - window, now + timedelta(seconds=1))

    def flow(self, now: datetime, window: timedelta = timedelta(hours=1)) -> int:
        """How many market headlines were published in the last `window`: how busy the news is."""
        return sum(1 for h in self.known(now) if now - window <= h.published <= now)


class LiveHeadlines(HeadlineStore):
    """A store that re-reads today's file as the collector adds to it."""

    def __init__(self, data_dir: Path, now: datetime) -> None:
        day = now.astimezone(ET).date()
        days = [day - timedelta(days=n) for n in range(4, -1, -1)]  # back past a weekend
        super().__init__(load_headlines(data_dir, days))
        self.data_dir, self._day = data_dir, day
        self._mtime = 0.0
        self._checked = now

    def refresh(self, now: datetime, force: bool = False) -> None:
        """Pick up new headlines, at most every 30 seconds unless `force`."""
        if not force and now - self._checked < timedelta(seconds=30):
            return
        self._checked = now
        path = _path(self.data_dir, self._day)
        if path.exists() and path.stat().st_mtime != self._mtime:
            self._mtime = path.stat().st_mtime
            self.add(load_day(self.data_dir, self._day))


# --- reports ---


def briefing(store: HeadlineStore, now: datetime, top: int = 5) -> str:
    """The news mood now, with the latest market headlines."""
    lines = []
    local = now.astimezone(ET)
    if local.weekday() >= 5 or local.time() >= MARKET_CLOSE:  # building toward the next open
        close = datetime.combine(local.date(), MARKET_CLOSE, tzinfo=ET)
        since = close if local.weekday() < 5 else previous_close(local.date())
        overnight = store.mood(now, since, now + timedelta(seconds=1))
        text = overnight.describe() if overnight else "not enough headlines yet"
        lines.append(f"News mood since the close: {text}")
    else:
        pre = store.premarket_mood(now)
        lines.append(f"Pre-market news mood: {pre.describe() if pre else 'not enough headlines'}")
    if local.weekday() < 5 and MARKET_OPEN <= local.time() < MARKET_CLOSE:
        recent = store.recent_mood(now)
        text = recent.describe() if recent else "too few headlines"
        lines.append(f"Last hour's mood:     {text}")
    scored = [h for h in store.known(now) if h.score != 0]
    latest = sorted(scored, key=lambda h: h.published, reverse=True)[:top]
    if latest:
        lines.append("Latest scored market headlines:")
        for h in latest:
            when = h.published.astimezone(ET)
            lines.append(f"  {h.score:+.2f}  {when:%a %H:%M}  {h.title}")
    return "\n".join(lines)


def history(store: HeadlineStore, bars_by_day: dict[date, list[Bar]]) -> str:
    """Each recorded day's pre-market mood next to what SPY did after the open."""
    rows, agree, called = [], 0, 0
    for day, bars in sorted(bars_by_day.items()):
        open_at = datetime.combine(day, MARKET_OPEN, tzinfo=ET)
        mood = store.premarket_mood(open_at)
        regular = [b for b in bars if MARKET_OPEN <= b.start.astimezone(ET).time() < MARKET_CLOSE]
        if not regular:
            continue
        first_hour = [b for b in regular if b.start < open_at + timedelta(hours=1)]
        day_move = regular[-1].close - regular[0].open
        hour_move = first_hour[-1].close - first_hour[0].open
        text = mood.describe() if mood else "too few headlines"
        rows.append(f"  {day}  {text:<40}  first hour {hour_move:+6.2f}   day {day_move:+6.2f}")
        if mood and mood.label != "mixed":
            called += 1
            agree += (mood.score > 0) == (day_move > 0)
    if not rows:
        return "No recorded days with headlines yet."
    summary = (
        f"\nThe mood leaned one way on {called} days and matched SPY's direction on {agree}."
        if called
        else ""
    )
    return "\n".join(rows) + summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Market news headlines and their mood.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--collect", action="store_true", help="fetch the news feeds once")
    parser.add_argument(
        "--history", action="store_true", help="pre-market mood vs. SPY on recorded days"
    )
    args = parser.parse_args()
    now = datetime.now(UTC)
    if args.collect:
        new, problems = collect(args.data, now)
        print(f"Saved {new} new headlines.")
        for p in problems:
            print(f"Couldn't read {p}")
        return
    if args.history:
        from spy0dte.backtest import load_bars_csv

        bars_by_day = {
            date.fromisoformat(p.stem): list(load_bars_csv(p))
            for p in sorted((args.data / "bars").glob("*.csv"))
        }
        print("Pre-market news mood vs. what SPY did (dollars, from the open):\n")
        print(history(HeadlineStore(load_headlines(args.data)), bars_by_day))
        return
    print(briefing(LiveHeadlines(args.data, now), now, top=10))


if __name__ == "__main__":
    main()
