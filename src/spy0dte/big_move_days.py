"""Why the big days moved (docs/BIG-MOVE-DAYS.md, its plan written first; 2026-11-16, the owner:
"do extensive research on today and any other day I've recorded with the bot with these big
moves and figure out why they moved").

Every day the bot recorded gets a case file (`case`): what the straddle at 9:46 paid by 3:45, the
evening and night before (SPY after hours, S&P 500 and Nasdaq futures by the half hour, the
headlines first seen overnight), the morning briefing and its early snapshots, the pre-market,
the session cut into its legs (`legs`) with the related markets, SPY's order flow and the
headlines first seen around each, the day's events, and the story the headlines told most
(`THEMES`). `compare` sets each big day against the ordinary days whose mornings looked most
alike. It only describes: nothing here trades, and 35 days prove nothing.

    uv run python -m spy0dte.big_move_days --fetch-futures   # /ES and /NQ since the recordings
    uv run python -m spy0dte.big_move_days --cases           # every recorded day's case file
    uv run python -m spy0dte.big_move_days --compare         # the big days against the rest
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
import statistics
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from spy0dte.models import ET

FOLDER = Path("research") / "big-move-days"
FUTURES_FILE = FOLDER / "futures.csv"  # symbol, start (UTC), open, high, low, close, volume
CASES_FILE = FOLDER / "cases.json"
FIRST = date(2026, 9, 28)  # the bot's first recorded day
FUTURES = ("ES", "NQ")  # S&P 500 and Nasdaq-100 futures, the front month
BAR = timedelta(minutes=30)
LEG_SHARE = 1 / 3  # a leg turns back by a third of the day's range
BUY_AT, SELL_AT = time(9, 46), time(15, 45)
NEAR_LEG = timedelta(minutes=30)  # headlines first seen this long before a leg starts
RELATED = ("QQQ", "SMH", "XLK", "IWM", "RSP", "DIA", "XLF", "HYG", "TLT", "GLD", "UUP")

# The stories, each by fixed words, written before any day was read (docs/BIG-MOVE-DAYS.md);
# matched as whole words from 2026-11-16 (a test found "chocolate chip" counted), plurals added.
THEMES = {
    "ai_chips": (
        "nvidia",
        "chip",
        "chips",
        "chipmaker",
        "chipmakers",
        "semiconductor",
        "semiconductors",
        "ai",
        "artificial intelligence",
        "data center",
        "openai",
        "anthropic",
        "broadcom",
        "amd",
        "tsmc",
        "micron",
    ),
    "fed_rates": (
        "fed ",
        "fed's",
        "federal reserve",
        "powell",
        "warsh",
        "rate cut",
        "rate hike",
        "interest rate",
        "fomc",
        "treasury yield",
        "yields",
        "bond",
    ),
    "inflation_jobs": (
        "inflation",
        "cpi",
        "ppi",
        "pce",
        "jobs report",
        "payroll",
        "unemployment",
        "jobless",
        "wages",
        "gdp",
        "retail sales",
    ),
    "tariffs_trade": (
        "tariff",
        "trade war",
        "trade deal",
        "export control",
        "sanction",
        "chip rules",
        "restrictions",
    ),
    "politics": (
        "election",
        "congress",
        "senate",
        "shutdown",
        "trump",
        "white house",
        "democrat",
        "republican",
        "midterm",
    ),
    "war": (
        "war",
        "attack",
        "missile",
        "military",
        "strike on",
        "invasion",
        "ceasefire",
        "israel",
        "iran",
        "russia",
        "ukraine",
        "china taiwan",
    ),
    "credit_banks": (
        "bank",
        "credit",
        "default",
        "bankruptcy",
        "lender",
        "private credit",
        "liquidity",
    ),
    "earnings": ("earnings", "results", "quarterly", "guidance", "revenue", "profit"),
    "oil": ("oil", "crude", "opec", "brent", "gasoline"),
}
MARKET_WORDS = re.compile(r"stock|market|s&p|nasdaq|dow|wall st|futures|shares|equit|index",
                          re.I)  # fmt: skip


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def _at(day: date, t: time) -> datetime:
    return datetime.combine(day, t, ET)


def recorded_days(data_dir: Path) -> list[date]:
    """The days the bot recorded a whole regular session (sessions.csv), from FIRST."""
    out = []
    with (data_dir / "sessions.csv").open() as f:
        for row in csv.reader(f):
            if row and row[0][:2] == "20" and row[2] == "16:00":
                d = date.fromisoformat(row[0])
                if d >= FIRST and (data_dir / "quotes" / f"{d}.csv").exists():
                    out.append(d)
    return out


# --- the futures through the night ---


async def _fetch_futures(since: datetime) -> list[list]:
    from tastytrade import DXLinkStreamer, Session
    from tastytrade.dxfeed import Candle
    from tastytrade.instruments import Future

    from spy0dte.recorder import load_env

    load_env()
    rows: dict[tuple[str, int], list] = {}
    async with Session() as session, DXLinkStreamer(session) as streamer:
        symbols = {}
        for product in FUTURES:
            found = await Future.get(session, product_codes=[product])
            found = found if isinstance(found, list) else [found]
            live = [f for f in found if f.expiration_date >= date.today()]
            front = min(live, key=lambda f: f.expiration_date)  # December 2026 since 9/18
            symbols[front.streamer_symbol] = product
        await streamer.subscribe_candle(list(symbols), "30m", start_time=since,
                                        extended_trading_hours=True)  # fmt: skip

        async def listen() -> None:
            async for c in streamer.listen(Candle):
                if not c.open:
                    continue
                product = next(p for s, p in symbols.items() if c.event_symbol.startswith(s))
                start = datetime.fromtimestamp(c.time / 1000, UTC).isoformat()
                prices = [float(c.open), float(c.high), float(c.low), float(c.close)]
                rows[(product, c.time)] = [product, start, *prices, float(c.volume or 0)]

        task = asyncio.create_task(listen())
        await asyncio.sleep(25)
        task.cancel()
    return sorted(rows.values(), key=lambda r: (r[0], r[1]))


def fetch_futures(data_dir: Path, log=print) -> int:
    """The front month's half-hour candles of /ES and /NQ from the evening before FIRST, from
    tastytrade (read only), into FUTURES_FILE."""
    since = datetime.combine(FIRST - timedelta(days=4), time(0), UTC)
    rows = asyncio.run(_fetch_futures(since))
    (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
    with (data_dir / FUTURES_FILE).open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "start", "open", "high", "low", "close", "volume"])
        w.writerows(rows)
    log(f"{len(rows)} half-hour candles of {', '.join(FUTURES)} kept, from {rows[0][1]} "
        f"to {rows[-1][1]}.")  # fmt: skip
    return len(rows)


def load_futures(data_dir: Path) -> dict[str, list[tuple[datetime, float, float, float, float]]]:
    out: dict[str, list] = {p: [] for p in FUTURES}
    path = data_dir / FUTURES_FILE
    if not path.exists():
        return out
    with path.open() as f:
        for r in csv.DictReader(f):
            out[r["symbol"]].append((_utc(r["start"]), float(r["open"]), float(r["high"]),
                                     float(r["low"]), float(r["close"])))  # fmt: skip
    return out


def night(bars: list, start: datetime, end: datetime) -> dict | None:
    """A future's move from `start` to `end` (its last close before each), its range between,
    and its path by the half hour, percent from the close at `start`."""
    before = [b for b in bars if b[0] + BAR <= start]
    inside = [b for b in bars if start <= b[0] and b[0] + BAR <= end]
    if not before or not inside:
        return None
    base = before[-1][4]
    return {"move": 100 * (inside[-1][4] / base - 1),
            "high": 100 * (max(b[2] for b in inside) / base - 1),
            "low": 100 * (min(b[3] for b in inside) / base - 1),
            "path": [(b[0].astimezone(ET).strftime("%a %H:%M"), round(100 * (b[4] / base - 1), 2))
                     for b in inside]}  # fmt: skip


def biggest_hour(bars: list, start: datetime, end: datetime) -> dict | None:
    """The two half hours of the night with the biggest move, when it was."""
    inside = [b for b in bars if start <= b[0] and b[0] + BAR <= end]
    if len(inside) < 3:
        return None
    best = max(range(1, len(inside)), key=lambda k: abs(inside[k][4] - inside[k - 2][4]
                                                        if k >= 2 else 0))  # fmt: skip
    k = max(best, 2)
    return {"at": inside[k - 2][0].astimezone(ET).strftime("%a %H:%M"),
            "move": round(100 * (inside[k][4] / inside[k - 2][4] - 1), 2)}  # fmt: skip


# --- the headlines, by when the bot first saw them ---


def headlines(data_dir: Path, start: datetime, end: datetime) -> list[dict]:
    """Every headline first seen from `start` to `end`, once each, oldest first."""
    out, seen = [], set()
    d = start.astimezone(ET).date() - timedelta(days=1)
    while d <= end.astimezone(ET).date():
        path = data_dir / "headlines" / f"{d}.csv"
        if path.exists():
            with path.open(newline="") as f:
                for r in csv.DictReader(f):
                    at = _utc(r["seen"])
                    key = r["title"][:80].lower()
                    if start <= at < end and key not in seen:
                        seen.add(key)
                        out.append({"seen": at, "published": r["published"],
                                    "source": r["source"], "title": r["title"]})  # fmt: skip
        d += timedelta(days=1)
    return sorted(out, key=lambda h: h["seen"])


def _words(words: tuple[str, ...]) -> re.Pattern:
    return re.compile("|".join(rf"\b{re.escape(w.strip())}\b" for w in words), re.I)


THEME_WORDS = {theme: _words(words) for theme, words in THEMES.items()}


def themes_of(found: list[dict]) -> dict[str, int]:
    """How many headlines about the market told each story (whole words only)."""
    counts = dict.fromkeys(THEMES, 0)
    for h in found:
        if not MARKET_WORDS.search(h["title"]):
            continue
        for theme, words in THEME_WORDS.items():
            if words.search(h["title"]):
                counts[theme] += 1
    return counts


def market_headlines(found: list[dict], most: int = 12) -> list[str]:
    """The headlines about the market itself, for reading."""
    picked = [h for h in found if MARKET_WORDS.search(h["title"])]
    return [f"{h['seen'].astimezone(ET).strftime('%a %H:%M')} {h['title'][:140]}"
            for h in picked[:most]]  # fmt: skip


# --- the session ---


def legs(closes: list[float], share: float = LEG_SHARE) -> list[tuple[int, int]]:
    """The day's legs: from each turn to the next, a turn being where the price comes back by
    `share` of the day's range from its furthest point since the last turn (a zigzag)."""
    if len(closes) < 2:
        return []
    step = share * (max(closes) - min(closes))
    if step <= 0:
        return [(0, len(closes) - 1)]
    turns, far, way = [0], 0, 0
    for k in range(1, len(closes)):
        if way >= 0 and closes[k] > closes[far] or way <= 0 and closes[k] < closes[far]:
            if way == 0:
                way = 1 if closes[k] > closes[0] else -1
            far = k
        elif abs(closes[k] - closes[far]) >= step and way != 0:
            turns.append(far)
            way, far = -way, k
        if way == 0 and abs(closes[k] - closes[0]) >= step:
            way, far = (1 if closes[k] > closes[0] else -1), k
    turns.append(far if far != turns[-1] else len(closes) - 1)
    if turns[-1] != len(closes) - 1 and abs(closes[-1] - closes[turns[-1]]) > step / 2:
        turns.append(len(closes) - 1)
    return [(a, b) for a, b in zip(turns, turns[1:], strict=False) if b > a]


def related(data_dir: Path, day: date) -> dict[str, list[float]]:
    """The related markets' closes at each minute of the session (the recorder's candles)."""
    path = data_dir / "context" / f"{day}.csv"
    out: dict[str, dict[int, float]] = {}
    if not path.exists():
        return {}
    open_at = _at(day, time(9, 30))
    with path.open() as f:
        for r in csv.DictReader(f):
            k = int((_utc(r["start"]) - open_at).total_seconds() // 60)
            if 0 <= k < 390:
                out.setdefault(r["symbol"], {})[k] = float(r["close"])
    filled = {}
    for symbol, by in out.items():
        rows, last = [], None
        for k in range(390):
            last = by.get(k, last)
            rows.append(last)
        if rows[0] is not None or any(v is not None for v in rows):
            first = next(v for v in rows if v is not None)
            filled[symbol] = [first if v is None else v for v in rows]
    return filled


def flow(data_dir: Path, day: date) -> list[float]:
    """SPY's buy minus sell volume each minute of the session, as a share of the minute's."""
    path = data_dir / "flow" / f"{day}.csv"
    if not path.exists():
        return []
    net, total = [0.0] * 390, [0.0] * 390
    open_at = _at(day, time(9, 30))
    with path.open() as f:
        for r in csv.DictReader(f):
            k = int((_utc(r["start"]) - open_at).total_seconds() // 60)
            if 0 <= k < 390:
                b, s = float(r["buy_volume"]), float(r["sell_volume"])
                net[k] += b - s
                total[k] += b + s
    return [n / t if t else 0.0 for n, t in zip(net, total, strict=True)]


def _pct(a: float, b: float) -> float:
    return round(100 * (b / a - 1), 2)


def _clock(day: date, k: int) -> str:
    return (_at(day, time(9, 30)) + timedelta(minutes=k)).strftime("%H:%M")


def case(data_dir: Path, day: date, before: date, usual: float, futures: dict) -> dict | None:
    """One day's case file (see the module's docstring); `before` is the session before and
    `usual` SPY's average range over the 20 sessions before, in dollars."""
    from spy0dte.big_days import _fees, _quotes_at
    from spy0dte.news import load_events
    from spy0dte.the_one import session_minutes

    spy = session_minutes(data_dir, day)
    prior = session_minutes(data_dir, before)
    if spy is None or prior is None:
        return None
    closes = [r[3] for r in spy]
    prev_close = prior[-1][3]
    high, low = max(r[1] for r in spy), min(r[2] for r in spy)
    out = {"day": str(day), "weekday": day.strftime("%a"), "prev_close": prev_close,
           "open": spy[0][0], "close": closes[-1], "high": high, "low": low,
           "change": _pct(prev_close, closes[-1]), "open_to_close": _pct(spy[0][0], closes[-1]),
           "range": round(100 * (high - low) / prev_close, 2),
           "range_vs_usual": round((high - low) / usual, 2),
           "gap": _pct(prev_close, spy[0][0]),
           "gap_vs_usual": round((spy[0][0] - prev_close) / usual, 2),
           "close_place": round((closes[-1] - low) / (high - low), 2) if high > low else 0.5,
           "open_place": round((spy[0][0] - low) / (high - low), 2) if high > low
           else 0.5}  # fmt: skip
    # what it paid: the straddle at 9:46 against SPY's run
    quotes = _quotes_at(data_dir, day)
    if quotes is not None:
        bought = quotes(BUY_AT, spot=closes[14])
        sold = quotes(SELL_AT, strike=bought[0]) if bought and bought[1] else None
        if bought and bought[1] and sold:
            net = abs(closes[374] - closes[14])
            out |= {"straddle": bought[1], "straddle_mid": bought[3], "straddle_at_345": sold[2],
                    "straddle_pnl": round((sold[2] - bought[1]) * 100 - _fees(), 2),
                    "net_move": round(net, 2), "ran": round(net / bought[3], 2) if bought[3]
                    else None}  # fmt: skip
            out["paid"] = bool(out["straddle_pnl"] > 0)
    # the night: from the close before to 9:30, futures and headlines
    close_before = _at(before, time(16, 0))
    open_at = _at(day, time(9, 30))
    out["night"] = {p: night(futures.get(p, []), close_before, open_at) for p in FUTURES}
    out["night_biggest"] = {p: biggest_hour(futures.get(p, []), close_before, open_at)
                            for p in FUTURES}  # fmt: skip
    overnight = headlines(data_dir, close_before, open_at)
    out["night_headlines"] = {"count": len(overnight), "themes": themes_of(overnight),
                              "market": market_headlines(overnight, 15)}  # fmt: skip
    briefing = data_dir / "briefings" / f"{day}.json"
    if briefing.exists():
        b = json.loads(briefing.read_text())
        out["briefing"] = {k: b.get(k) for k in ("made_at", "after_hours", "premarket", "futures",
                                                  "vix", "vix_change", "vix1d", "vix9d",
                                                  "headline_mood", "score", "events")}  # fmt: skip
    # the session's legs
    others = related(data_dir, day)
    buying = flow(data_dir, day)
    out["legs"] = []
    for a, b in legs(closes):
        leg = {"from": _clock(day, a), "to": _clock(day, b + 1), "minutes": b + 1 - a,
               "move": round(closes[b] - closes[a], 2), "pct": _pct(closes[a], closes[b]),
               "share_of_range": round(abs(closes[b] - closes[a]) / (high - low), 2)}  # fmt: skip
        leg["markets"] = {s: _pct(v[a], v[b]) for s, v in others.items() if v[a] and v[b]}
        if buying:
            leg["flow"] = round(statistics.fmean(buying[a : b + 1]), 3)
        start = _at(day, time(9, 30)) + timedelta(minutes=a)
        near = headlines(data_dir, start - NEAR_LEG, start + timedelta(minutes=b + 1 - a))
        leg["themes"] = themes_of(near)
        leg["headlines"] = market_headlines(near, 10)
        out["legs"].append(leg)
    # the whole session's markets and stories
    out["markets"] = {s: _pct(v[0], v[-1]) for s, v in others.items()}
    session = headlines(data_dir, open_at, _at(day, time(16, 0)))
    out["session_themes"] = themes_of(session)
    out["events"] = [f"{e.when.strftime('%H:%M')} {e.name}" for e in load_events(data_dir)
                     if e.when.date() == day and e.impact == "high"]  # fmt: skip
    return out


def cases(data_dir: Path, log=print) -> list[dict]:
    """Every recorded day's case file, into CASES_FILE."""
    from spy0dte.the_one import session_minutes

    futures = load_futures(data_dir)
    days = recorded_days(data_dir)
    out = []
    ranges: dict[date, float] = {}
    d = days[0] - timedelta(days=40)
    while d <= days[-1]:
        rows = session_minutes(data_dir, d) if d.weekday() < 5 else None
        if rows is not None and len(rows) == 390:
            ranges[d] = max(r[1] for r in rows) - min(r[2] for r in rows)
        d += timedelta(days=1)
    sessions = sorted(ranges)
    for day in days:
        j = sessions.index(day) if day in sessions else None
        if not j or j < 20:
            continue
        usual = statistics.fmean(ranges[s] for s in sessions[j - 20 : j])
        found = case(data_dir, day, sessions[j - 1], usual, futures)
        if found:
            out.append(found)
            log(day, found["change"], found.get("straddle_pnl"), found.get("ran"))
    (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
    (data_dir / CASES_FILE).write_text(json.dumps(out, indent=1, default=str))
    return out


# --- side by side ---

COMPARE_FILE = FOLDER / "compare.json"
MORNING = ("gap", "night_es", "night_nq", "vix_change", "score")  # known by 9:30


def morning(c: dict) -> dict[str, float | None]:
    """A case's morning, as the bot knew it by 9:30."""
    b = c.get("briefing") or {}
    n = c.get("night") or {}
    return {"gap": c["gap"], "night_es": (n.get("ES") or {}).get("move"),
            "night_nq": (n.get("NQ") or {}).get("move"), "vix_change": b.get("vix_change"),
            "score": b.get("score")}  # fmt: skip


def lookalikes(found: list[dict], most: int = 3) -> list[dict]:
    """For each big day, the ordinary days whose mornings were nearest (each reading scaled by
    its spread over the days, signs kept), with what they did."""
    every = [c for c in found if "paid" in c and all(v is not None for v in morning(c).values())]
    spread = {k: statistics.pstdev([morning(c)[k] for c in every]) or 1.0 for k in MORNING}
    out = []
    for c in every:
        if not c["paid"]:
            continue
        mine = morning(c)

        def far(o: dict, mine: dict = mine) -> float:
            theirs = morning(o)
            return sum(((mine[k] - theirs[k]) / spread[k]) ** 2 for k in MORNING) ** 0.5

        near = sorted((o for o in every if not o["paid"]), key=far)[:most]
        alike = [{"day": o["day"], "distance": round(far(o), 2), "ran": o["ran"],
                  "change": o["change"], "morning": morning(o)} for o in near]  # fmt: skip
        out.append({"day": c["day"], "morning": mine, "ran": c["ran"], "change": c["change"],
                    "alike": alike})  # fmt: skip
    return out


def compare(data_dir: Path, log=print) -> dict:
    """The big days set against the ordinary days, from the kept case files: their mornings'
    medians, each big day's nearest ordinary mornings, and whether a big day followed a big day."""
    found = [c for c in json.loads((data_dir / CASES_FILE).read_text()) if "paid" in c]
    big = [c for c in found if c["paid"]]
    rest = [c for c in found if not c["paid"]]

    def median(group: list[dict], key: str) -> float | None:
        values = [abs(morning(c)[key]) for c in group if morning(c)[key] is not None]
        return round(statistics.median(values), 2) if values else None

    after = [found[k]["paid"] for k in range(1, len(found)) if found[k - 1]["paid"]]
    out = {"days": len(found), "big": len(big),
           "medians": {k: {"big": median(big, k), "ordinary": median(rest, k)} for k in MORNING},
           "big_after_big": [sum(after), len(after)],
           "lookalikes": lookalikes(found)}  # fmt: skip
    (data_dir / COMPARE_FILE).write_text(json.dumps(out, indent=1))
    log(json.dumps({k: v for k, v in out.items() if k != "lookalikes"}))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--fetch-futures", action="store_true")
    parser.add_argument("--cases", action="store_true")
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    if args.fetch_futures:
        fetch_futures(args.data)
    if args.cases:
        cases(args.data)
    if args.compare:
        compare(args.data)


if __name__ == "__main__":
    main()
