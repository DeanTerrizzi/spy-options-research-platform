"""Event odds (docs/EVENT-ODDS.md, its plan written first, 2026-11-09: "when it's an economic day
or breaking news hits ... statistics on how the price will move ... depending on the history and
price action of a similar past"). Every release and every breaking-news jolt since 2020 with what
SPY did after it; for a new one, its closest past matches and what they did. Live, the service
runs `--tick` each minute of the session: it makes a card for each new event and tells the owner.
It informs and records; it trades nothing."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import numpy as np

from spy0dte import factors, holidays
from spy0dte.models import ET

FIRST = date(2020, 1, 1)
TABLE = Path("research") / "event-odds.json"  # every past event and how the cards did
CARDS = Path("event-cards")  # the live cards, a file a day, and the record of how they went
USUAL_DAYS = 14
JOLT = 0.25  # percent within JOLT_WINDOW: the live bot's sharp move (moves.MoveWatcher)
JOLT_WINDOW = 5  # minutes
JOLT_COOLDOWN = 15  # minutes
JOLT_FROM, JOLT_UNTIL = time(9, 35), time(15, 30)
AFTER_RELEASE = 10  # minutes after a release in which a jolt is the release's own
NEWS_BEFORE = 15  # minutes before a jolt whose headlines can name it
CARD_AFTER = 5  # minutes after a jolt its card is made: when its headlines are usable
PRE_OPEN_CARD = time(9, 32)
HORIZONS = (30, 60)  # minutes
K_RELEASE, K_JOLT = 15, 25
MIN_FAMILY = 8  # earlier events of a family before its own are used; else its group's
TOPICS = ("fed", "inflation", "jobs", "tariffs", "geopolitics", "banks", "oil", "yields",
          "megacaps", "earnings")  # the order a jolt's topic is taken in  # fmt: skip
LEAN = 0.65  # a card leaning this far one way (a share of its matches)


# --- the past: each day's minutes and each event's aftermath ---


def _usuals(
    data_dir: Path, first: date, last: date
) -> dict[date, tuple[list[tuple], float, float]]:
    """Each trading day's minutes, its usual range in dollars (the 14 days before), and the
    close before."""
    out, ranges, prev_close = {}, [], None
    d = first - timedelta(days=30)
    while d <= last:
        if holidays.is_trading_day(d):
            bars = factors._minutes(data_dir, "SPY", d)
            if len(bars) >= 300:
                o, hi, lo, c = (
                    bars[0][1],
                    max(b[2] for b in bars),
                    min(b[3] for b in bars),
                    bars[-1][4],
                )
                if d >= first and len(ranges) >= USUAL_DAYS and prev_close:
                    out[d] = (bars, float(np.mean(ranges[-USUAL_DAYS:])) * o, prev_close)
                ranges.append((hi - lo) / o)
                prev_close = c
        d += timedelta(days=1)
    return out


def _minute(t: time) -> int:
    return (t.hour - 9) * 60 + t.minute - 30


def _clock(m: int) -> time:
    m += 9 * 60 + 30
    return time(m // 60, m % 60)


def aftermath(bars: list[tuple], usual: float, card: int, side: int) -> dict | None:
    """From the minute after `card` (minutes from 9:30), the move the event's way in the usual
    range and in percent, over each horizon and to the close, and how far it went each way within
    the hour."""
    p0 = factors._at(bars, card + 1)
    close = bars[-1][4]
    if p0 is None or not side:
        return None
    out = {"from": p0}
    for h in HORIZONS:
        p = factors._at(bars, min(card + 1 + h, 390))
        if p is not None:
            out[f"cont_{h}"] = (p - p0) * side / usual
            out[f"pct_{h}"] = (p / p0 - 1) * side * 100
    out["cont_close"] = (close - p0) * side / usual
    out["pct_close"] = (close / p0 - 1) * side * 100
    hour = [b for b in bars if card + 1 <= b[0] < card + 61]
    if hour:
        out["best_60"] = max((b[2] - p0) * side if side > 0 else (p0 - b[3]) for b in hour) / usual
        out["worst_60"] = min((b[3] - p0) * side if side > 0 else (p0 - b[2]) for b in hour) / usual
    return out


def _option(
    data_dir: Path, day: date, card: int, side: int, spot: float, close: float, cache: dict
):
    """The same-day option at the money bought the event's way a minute after the card, at the
    ask; sold at the bid 30 and 60 minutes later and at 3:55, with tastytrade's fees."""
    from spy0dte import event_study as es

    if day not in cache:
        cache.clear()
        cache[day] = es._options(data_dir, day)
    opts = cache[day]
    if opts is None:
        return {}
    entry = _clock(card + 1)
    strikes = np.unique(opts["strikes"])
    k = float(strikes[np.argmin(np.abs(strikes - spot))])
    bought = es._quote(opts, day, entry, k, side > 0)
    if bought is None:
        return {}
    out = {}
    for name, m in (
        ("option_30", card + 31),
        ("option_60", card + 61),
        ("option_close", _minute(es.EXIT)),
    ):
        if m > _minute(es.EXIT):
            m = _minute(es.EXIT)
        sold = es._quote(opts, day, _clock(m), k, side > 0)
        value = sold[0] if sold else max(side * (close - k), 0.0)
        out[name] = (value - bought[1]) * 100 - es._fees()
    return out


def _vix(data_dir: Path) -> dict[date, float]:
    return factors._cboe(data_dir / "history" / "cboe" / "VIX.csv")


def _vix_before(vix: dict[date, float], days: list[date], day: date) -> float | None:
    import bisect

    i = bisect.bisect_left(days, day) - 1
    return vix[days[i]] if i >= 0 else None


def releases(
    data_dir: Path, days: dict, first: date, last: date, vix: dict, log=print
) -> list[dict]:
    """Every release moment with a card: before the open at 9:32 from the gap, in the session 5
    minutes after from SPY's first 5 minutes."""
    from spy0dte import event_study as es

    vix_days = sorted(vix)
    out, cache = [], {}
    for m in es.moments(data_dir, first, last):
        day = date.fromisoformat(m["day"])
        if day not in days:
            continue
        bars, usual, prev_close = days[day]
        at = time.fromisoformat(m["at"])
        if at < time(9, 30):
            card = _minute(PRE_OPEN_CARD)
            reaction = (bars[0][1] - prev_close) / usual
            when = "before the open"
        elif at <= time(15, 0):
            card = _minute(at) + 5
            start, end = factors._at(bars, _minute(at)), factors._at(bars, card)
            if start is None or end is None:
                continue
            reaction = (end - start) / usual
            when = "in the session"
        else:
            continue
        side = int(np.sign(reaction))
        after = aftermath(bars, usual, card, side)
        if after is None:
            continue
        row = {"day": m["day"], "at": m["at"], "kind": "release", "family": m["family"],
               "group": group_of(m), "z": m["z"], "high": m["high"], "when": when,
               "card": _clock(card).strftime("%H:%M"), "reaction": reaction, "side": side,
               "vix": _vix_before(vix, vix_days, day), "series": m["series"][:4]}  # fmt: skip
        row |= after
        row |= _option(data_dir, day, card, side, after["from"], bars[-1][4], cache)
        out.append(row)
    log(f"  {len(out)} releases")
    return out


def group_of(m: dict) -> str:
    from spy0dte import event_study as es

    if m["family"] in es.FED:
        return "fed"
    if m["at"] < "09:30":
        return (
            "big before the open" if m["family"] in es.BIG_BEFORE_OPEN else "other before the open"
        )
    return "important in the session" if m["high"] else "minor in the session"


def topic_of(headlines: list[str]) -> str:
    from spy0dte.trend_why import SUBJECTS

    if not headlines:
        return "no headline"
    text = " ".join(headlines).lower()
    counts = {t: len(re.findall(SUBJECTS[t], text)) for t in TOPICS}
    best = max(TOPICS, key=lambda t: (counts[t], -TOPICS.index(t)))
    return best if counts[best] else "other news"


def _stories(data_dir: Path, day: date) -> list[tuple[datetime, str]]:
    from spy0dte import news_history

    seen, out = set(), []
    for d in (day - timedelta(days=1), day):
        for s in news_history.load(data_dir, d):
            if s.get("id") in seen:
                continue
            seen.add(s.get("id"))
            made = datetime.fromisoformat(s["created_at"].replace("Z", "+00:00")).astimezone(ET)
            out.append((made, s.get("headline") or ""))
    return sorted(out)


def jolts_of(bars: list[tuple]) -> list[tuple[int, int, float, float]]:
    """The live bot's sharp moves on a day's minutes: 0.25% from any price of the last 5 minutes,
    one per 15 minutes; (start minute, end minute, from price, to price)."""
    out, last = [], None
    closes = {b[0] + 1: b[4] for b in bars}  # a minute's close is known at its end
    lo, hi = _minute(JOLT_FROM), _minute(JOLT_UNTIL)
    for m in range(lo, hi + 1):
        if m not in closes or (last is not None and m - last < JOLT_COOLDOWN):
            continue
        window = [(k, closes[k]) for k in range(m - JOLT_WINDOW, m) if k in closes]
        if not window:
            continue
        k, first = max(window, key=lambda kp: abs(closes[m] - kp[1]))
        if abs(closes[m] - first) / first * 100 >= JOLT:
            out.append((k, m, first, closes[m]))
            last = m
    return out


def jolts(data_dir: Path, days: dict, first: date, last: date, vix: dict, release_list: list[dict],
          log=print) -> list[dict]:  # fmt: skip
    """Every sharp move outside a release's first 10 minutes, its topic from the headlines
    published from 15 minutes before it to its end, and what came after."""
    vix_days = sorted(vix)
    near_release = defaultdict(list)
    for r in release_list:
        near_release[r["day"]].append(
            _minute(time.fromisoformat(r["at"])) if r["at"] >= "09:30" else None
        )
    out, cache = [], {}
    for day, (bars, usual, _) in sorted(days.items()):
        found = jolts_of(bars)
        if not found:
            continue
        stories = _stories(data_dir, day)
        for start, end, p0, p1 in found:
            if any(r is not None and 0 <= end - r <= AFTER_RELEASE for r in near_release[str(day)]):
                continue
            # a headline counts from 5 minutes after it's published (news_history.usable_from),
            # so the card is made 5 minutes after the move, from what was usable by then
            card = end + CARD_AFTER
            t0 = datetime.combine(day, _clock(start), ET) - timedelta(minutes=NEWS_BEFORE)
            t1 = datetime.combine(day, _clock(card), ET) - timedelta(minutes=5)
            heads = [h for made, h in stories if t0 <= made <= t1]
            side = 1 if p1 > p0 else -1
            after = aftermath(bars, usual, card, side)
            at_card = factors._at(bars, card)
            if after is None or at_card is None:
                continue
            row = {"day": str(day), "at": _clock(end).strftime("%H:%M"), "kind": "jolt",
                   "topic": topic_of(heads), "headlines": heads[-3:], "size": abs(p1 - p0) / usual,
                   "pct": (p1 / p0 - 1) * 100, "side": side, "minute": end,
                   "since": (at_card - p1) * side / usual,
                   "vix": _vix_before(vix, vix_days, day),
                   "card": _clock(card).strftime("%H:%M")}  # fmt: skip
            row |= after
            row |= _option(data_dir, day, card, side, after["from"], bars[-1][4], cache)
            out.append(row)
    log(f"  {len(out)} breaking-news jolts")
    return out


# --- the analogs: a new event's closest past matches, and what they did ---


def _features(e: dict) -> np.ndarray:
    if e["kind"] == "release":
        return np.array([e["z"] if e.get("z") is not None else 0.0, e["reaction"]])
    return np.array([e["size"], e["minute"] / 60, (e.get("vix") or 20) / 10])


def matches(event: dict, past: list[dict]) -> tuple[list[dict], str]:
    """The earlier events most like `event`: of its family (or, with too few, its group) for a
    release, of its topic (or any) for a jolt; nearest by `_features`, each in its own spread.
    Returns them and what they were drawn from."""
    if event["kind"] == "release":
        same = [p for p in past if p["kind"] == "release" and p["family"] == event["family"]]
        pool, label = (same, event["family"]) if len(same) >= MIN_FAMILY else (
            [p for p in past if p["kind"] == "release" and p["group"] == event["group"]],
            event["group"])  # fmt: skip
        k = K_RELEASE
    else:
        same = [p for p in past if p["kind"] == "jolt" and p["topic"] == event["topic"]]
        pool, label = (same, event["topic"]) if len(same) >= K_JOLT else (
            [p for p in past if p["kind"] == "jolt"], "any news")  # fmt: skip
        k = K_JOLT
    if not pool:
        return [], label
    x = np.array([_features(p) for p in pool])
    spread = x.std(axis=0) + 1e-9
    d = np.sqrt((((x - _features(event)) / spread) ** 2).sum(axis=1))
    return [pool[i] for i in np.argsort(d)[:k]], label


def card(event: dict, past: list[dict]) -> dict:
    """What the closest past matches did after their own cards."""
    found, label = matches(event, past)
    out = {"matches": len(found), "drawn_from": label}
    if not found:
        return out
    for h in ("30", "60", "close"):
        v = np.array([m[f"cont_{h}"] for m in found if m.get(f"cont_{h}") is not None])
        pct = np.array([m[f"pct_{h}"] for m in found if m.get(f"pct_{h}") is not None])
        if len(v):
            out[f"kept_going_{h}"] = round(float(np.mean(v > 0)), 3)
            out[f"typical_{h}"] = round(float(np.median(pct)), 3)
            out[f"range_{h}"] = [round(float(np.quantile(pct, 0.25)), 3),
                                 round(float(np.quantile(pct, 0.75)), 3)]  # fmt: skip
    opt = [m["option_60"] for m in found if m.get("option_60") is not None]
    if opt:
        out["option_60_typical"] = round(float(np.median(opt)), 1)
        out["option_60_won"] = round(float(np.mean(np.array(opt) > 0)), 3)
    out["examples"] = [{"day": m["day"], "at": m["at"], "pct_60": round(m.get("pct_60", 0), 3)}
                       for m in found[:5]]  # fmt: skip
    return out


def evaluate(events: list[dict], first: str = "2021-01-01") -> dict:
    """How the cards would have done, walk-forward: each event's matches from earlier days
    only; how often a card's lean over the hour came true, against the plain rate of its kind;
    and following a strong lean with the option."""
    events = sorted(events, key=lambda e: (e["day"], e["card"]))
    out = {}
    for kind in ("release", "jolt"):
        rows = []
        for i, e in enumerate(events):
            if e["kind"] != kind or e["day"] < first or e.get("cont_60") is None:
                continue
            past = [p for p in events[:i] if p["day"] < e["day"]]
            c = card(e, past)
            if "kept_going_60" not in c:
                continue
            plain = np.mean([p["cont_60"] > 0 for p in past if p["kind"] == kind
                             and p.get("cont_60") is not None])  # fmt: skip
            rows.append((c["kept_going_60"], e["cont_60"] > 0, plain, e.get("option_60")))
        if not rows:
            continue
        lean = np.array([r[0] for r in rows])
        came = np.array([r[1] for r in rows])
        plain = np.array([r[2] for r in rows])
        strong = np.abs(lean - 0.5) >= LEAN - 0.5
        right = (lean > 0.5) == came
        # the option bought the event's way, on the cards whose matches mostly kept going
        bought = [r[3] for r in rows if r[0] >= LEAN and r[3] is not None]
        out[kind] = {"cards": len(rows), "kept_going": round(float(came.mean()), 3),
                     "right": round(float(right.mean()), 3),
                     "plain_right": round(float(((plain > 0.5) == came).mean()), 3),
                     "strong": int(strong.sum()),
                     "right_when_strong": round(float(right[strong].mean()), 3)
                     if strong.any() else None,
                     "brier": round(float(np.mean((lean - came) ** 2)), 4),
                     "brier_plain": round(float(np.mean((plain - came) ** 2)), 4),
                     "option_when_leaning_on": round(float(np.mean(bought)), 1) if bought else None,
                     "option_when_leaning_on_won": round(float(np.mean(np.array(bought) > 0)), 3)
                     if bought else None, "option_trades": len(bought)}  # fmt: skip
    return out


SUMMARY = Path("research") / "event-odds-summary.json"  # small, for the app
CALENDAR = (  # the economic calendar's names (news.py, ForexFactory's) to the table's families
    (r"non-farm employment|nonfarm payrolls", "payrolls"), (r"\bcpi\b", "cpi"),
    (r"\bppi\b", "ppi"), (r"\bpce\b", "pce"), (r"retail sales", "retail sales"),
    (r"\bgdp\b", "gdp"), (r"ism manufacturing pmi", "ism manufacturing"),
    (r"ism services pmi", "ism services"), (r"jolts", "jolts"),
    (r"unemployment claims", "jobless claims"), (r"\badp\b", "adp"),
    (r"cb consumer confidence", "consumer confidence"), (r"uom consumer sentiment", "michigan"),
    (r"flash (manufacturing|services) pmi|final (manufacturing|services) pmi", "s&p pmi"),
    (r"philly fed|empire state|richmond|chicago pmi", "regional fed"),
    (r"durable goods", "durable goods"),
    (r"housing starts|building permits|new home sales|existing home sales|pending home sales|nahb",
     "housing"),
    (r"fomc statement|federal funds rate", "fomc"), (r"fomc meeting minutes", "fomc minutes"),
    (r"fomc press conference", "fomc presser"),
)  # fmt: skip


def family_of_calendar(name: str) -> str | None:
    for pattern, family in CALENDAR:
        if re.search(pattern, name, re.I):
            return family
    return None


def summarize(table: dict) -> dict:
    """Each release family's and news topic's history, and how the cards did: the app's."""
    out: dict = {"how_cards_did": table.get("how_cards_did", {}), "last": table.get("last"),
                 "families": {}, "topics": {}}  # fmt: skip
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for e in table["events"]:
        if e.get("pct_60") is None:
            continue
        key = ("families", e["family"]) if e["kind"] == "release" else ("topics", e["topic"])
        groups[key].append(e)
    for (where, name), es in groups.items():
        out[where][name] = {
            "events": len(es),
            "kept_going_60": round(float(np.mean([e["cont_60"] > 0 for e in es])), 3),
            "typical_size_60": round(float(np.median([abs(e["pct_60"]) for e in es])), 3),
            "up_60": round(float(np.mean([e["pct_60"] * e["side"] > 0 for e in es])), 3),
        }
    return out


def _keep_summary(data_dir: Path, table: dict) -> None:
    path = data_dir / SUMMARY
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summarize(table)))


def build(data_dir: Path, last: date | None = None, log=print) -> dict:
    """Every event since 2020 and how the cards would have done; kept in `TABLE`."""
    last = last or date.today() - timedelta(days=1)
    days = _usuals(data_dir, FIRST, last)
    vix = _vix(data_dir)
    rel = releases(data_dir, days, FIRST, last, vix, log)
    jo = jolts(data_dir, days, FIRST, last, vix, rel, log)
    events = sorted(rel + jo, key=lambda e: (e["day"], e["card"]))
    found = {"made": datetime.now(UTC).isoformat(), "first": str(FIRST), "last": str(last),
             "events": events, "how_cards_did": evaluate(events)}  # fmt: skip
    path = data_dir / TABLE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, default=float))
    _keep_summary(data_dir, found)
    return found


# --- live: each minute of the session, a card for each new event ---

TITLE = "SPY bot: event odds"
SESSION_END = time(16, 5)


def _live_minutes(data_dir: Path, day: date) -> list[tuple]:
    """The live recorder's 5-second bars (data/bars/) as minutes: (minute from 9:30, open, high,
    low, close, volume)."""
    import csv

    path = data_dir / "bars" / f"{day}.csv"
    if not path.exists():
        return []
    by: dict[int, list] = {}
    with path.open() as f:
        for r in csv.DictReader(f):
            t = datetime.fromisoformat(r["start"]).astimezone(ET)
            m = (t.hour - 9) * 60 + t.minute - 30
            if not 0 <= m < 390:
                continue
            o, h, lo, c, v = (float(r[k]) for k in ("open", "high", "low", "close", "volume"))
            if m not in by:
                by[m] = [m, o, h, lo, c, v]
            else:
                b = by[m]
                b[2], b[3], b[4], b[5] = max(b[2], h), min(b[3], lo), c, b[5] + v
    return [tuple(b) for _, b in sorted(by.items())]


def _usual_live(data_dir: Path, day: date) -> tuple[float, float] | None:
    """The usual range in dollars (the 14 trading days before `day`) and the close before."""
    ranges, d, prev_close = [], day - timedelta(days=1), None
    while len(ranges) < USUAL_DAYS and d > day - timedelta(days=40):
        if holidays.is_trading_day(d):
            bars = factors._minutes(data_dir, "SPY", d) or _live_minutes(data_dir, d)
            if len(bars) >= 300:
                o = bars[0][1]
                ranges.append((max(b[2] for b in bars) - min(b[3] for b in bars)) / o)
                if prev_close is None:
                    prev_close = bars[-1][4]
        d -= timedelta(days=1)
    if len(ranges) < USUAL_DAYS or prev_close is None:
        return None
    return float(np.mean(ranges)) * prev_close, prev_close


def live_events(day: date, now: datetime, bars: list[tuple], usual: float, prev_close: float,
                stories: list[dict], vix: float | None,
                moments: list[dict]) -> list[dict]:  # fmt: skip
    """Today's events whose cards are due by `now`, as the past table's (same measures):
    `moments` are today's releases (event_study.moments, with the live stories)."""
    out = []
    m_now = _minute(now.time())
    release_minutes = []
    for m in moments:
        at = time.fromisoformat(m["at"])
        e = {"day": str(day), "at": m["at"], "kind": "release", "family": m["family"],
             "group": group_of(m), "z": m["z"], "high": m["high"], "vix": vix,
             "series": m["series"][:4]}  # fmt: skip
        if at < time(9, 30):
            card = _minute(PRE_OPEN_CARD)
            if not bars or m_now < card:
                continue
            e |= {"when": "before the open", "reaction": (bars[0][1] - prev_close) / usual}
        elif at <= time(15, 0):
            release_minutes.append(_minute(at))
            card = _minute(at) + 5
            start, end = factors._at(bars, _minute(at)), factors._at(bars, card)
            if m_now < card or start is None or end is None:
                continue
            e |= {"when": "in the session", "reaction": (end - start) / usual}
        else:
            continue
        e |= {"side": int(np.sign(e["reaction"])), "card": _clock(card).strftime("%H:%M")}
        if e["side"]:
            out.append(e)
    heads = []
    for s in stories:
        made = datetime.fromisoformat(s["created_at"].replace("Z", "+00:00")).astimezone(ET)
        heads.append((made, s.get("headline") or ""))
    for start, end, p0, p1 in jolts_of(bars):
        card = end + CARD_AFTER
        if m_now < card or any(0 <= end - r <= AFTER_RELEASE for r in release_minutes):
            continue
        t0 = datetime.combine(day, _clock(start), ET) - timedelta(minutes=NEWS_BEFORE)
        t1 = datetime.combine(day, _clock(card), ET) - timedelta(minutes=5)
        named = [h for made, h in heads if t0 <= made <= t1]
        out.append({"day": str(day), "at": _clock(end).strftime("%H:%M"), "kind": "jolt",
                    "topic": topic_of(named), "headlines": named[-3:], "size": abs(p1 - p0) / usual,
                    "pct": (p1 / p0 - 1) * 100, "side": 1 if p1 > p0 else -1, "minute": end,
                    "vix": vix, "card": _clock(card).strftime("%H:%M")})  # fmt: skip
    return out


def _key(e: dict) -> str:
    return f"{e['kind']} {e['at']} {e.get('family') or ''}"


def say(e: dict, c: dict, how: dict) -> str:
    """The notification: the event, what its closest past matches did over the next hour, and
    how often such a lean has come true."""
    way = "up" if e["side"] > 0 else "down"
    if e["kind"] == "release":
        surprise = "" if e.get("z") is None else (
            f", {'above' if e['z'] > 0 else 'below'} forecast ({e['z']:+.1f})")  # fmt: skip
        moved = ("opened " if e["when"] == "before the open" else "first 5 min ") + way
        head = f"{e['family'].upper()} at {e['at']}{surprise}: SPY {moved}."
    else:
        head = f"SPY {way} {abs(e['pct']):.2f}% at {e['at']} ({e['topic']})."
    if not c.get("matches"):
        return head + " No past matches yet."
    kept = round(c.get("kept_going_60", 0) * c["matches"])
    typical = c.get("typical_60", 0) * e["side"]  # in SPY's own terms: up is plus
    record = how.get(e["kind"], {})
    note = (f" Leans like this came true {record['right'] * 100:.0f}% of the time."
            if record.get("right") else "")  # fmt: skip
    return (
        f"{head} Of {c['matches']} similar past {c['drawn_from']} events, {kept} kept going "
        f"over the next hour; SPY's typical hour after: {typical:+.2f}%.{note}"
    )


TOLD_TOPICS = set(TOPICS)  # a jolt named by one of these is told; the rest only kept


def tick(data_dir: Path, now: datetime | None = None, keys=None, get=None, tell=None) -> list[dict]:
    """One minute of the session: a card for each event that's new and due, kept in today's
    file and told to the owner. Returns the new cards."""
    from spy0dte import history, news_history
    from spy0dte.notify import notify

    now = now or datetime.now(ET)
    day = now.date()
    if not holidays.is_trading_day(day) or not PRE_OPEN_CARD <= now.time() <= SESSION_END:
        return []
    table_path = data_dir / TABLE
    if not table_path.exists():
        return []
    path = data_dir / CARDS / f"{day}.json"
    kept = json.loads(path.read_text()) if path.exists() else {"day": str(day), "cards": []}
    done = {_key(c["event"]) for c in kept["cards"]}
    found = _usual_live(data_dir, day)
    bars = _live_minutes(data_dir, day)
    if found is None or not bars:
        return []
    usual, prev_close = found
    keys = keys or history.alpaca_keys()
    stories = list(news_history.stories(day, keys, get or history._alpaca_get)) if keys else []
    vix_all = _vix(data_dir)
    vix = _vix_before(vix_all, sorted(vix_all), day)
    # today's releases, worked out again only when a new release headline has come
    from spy0dte import day_types as dt
    from spy0dte import event_study as es

    heads = sum(bool(dt.RELEASE.match((st.get("headline") or "").strip())) for st in stories)
    if heads != kept.get("release_headlines"):
        kept["moments"] = es.moments(data_dir, day, day, extra=stories) if heads else []
        kept["release_headlines"] = heads
        changed = True
    else:
        changed = False
    table = json.loads(table_path.read_text())
    past = [e for e in table["events"] if e["day"] < str(day)]
    new = []
    found_now = live_events(
        day, now, bars, usual, prev_close, stories, vix, kept.get("moments", [])
    )
    for e in found_now:
        if _key(e) in done:
            continue
        c = card(e, past)
        entry = {"event": e, "card": c, "told": say(e, c, table.get("how_cards_did", {})),
                 "made_at": now.isoformat()}  # fmt: skip
        kept["cards"].append(entry)
        new.append(entry)
        if e["kind"] == "release" or e.get("topic") in TOLD_TOPICS:
            (tell or notify)(TITLE, entry["told"])
    if new or changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(kept, default=float))
    return new


# --- after the close: each card against what came, and the day into the table ---


def score_day(data_dir: Path, day: date) -> dict | None:
    """Each of `day`'s cards against what came (from the live recorder's bars), and the record
    of every day's so far."""
    path = data_dir / CARDS / f"{day}.json"
    if not path.exists():
        return None
    kept = json.loads(path.read_text())
    bars = _live_minutes(data_dir, day) or factors._minutes(data_dir, "SPY", day)
    found = _usual_live(data_dir, day)
    if not bars or found is None:
        return None
    usual = found[0]
    for entry in kept["cards"]:
        e = entry["event"]
        came = aftermath(bars, usual, _minute(time.fromisoformat(e["card"])), e["side"])
        if came:
            entry["came"] = {k: v for k, v in came.items() if k.startswith(("cont", "pct"))}
            lean = entry["card"].get("kept_going_60")
            if lean is not None and came.get("cont_60") is not None:
                entry["came"]["lean_right"] = bool((lean > 0.5) == (came["cont_60"] > 0))
    path.write_text(json.dumps(kept, default=float))
    return record(data_dir)


def record(data_dir: Path) -> dict:
    """Every live card so far: how many, how often its lean over the hour came true."""
    rows = []
    for path in sorted((data_dir / CARDS).glob("2*.json")):
        for entry in json.loads(path.read_text())["cards"]:
            right = (entry.get("came") or {}).get("lean_right")
            if right is not None:
                rows.append((entry["event"]["kind"], right))
    out = {
        "cards": len(rows),
        "lean_right": round(float(np.mean([r for _, r in rows])), 3) if rows else None,
    }
    for kind in ("release", "jolt"):
        mine = [r for k, r in rows if k == kind]
        out[kind] = {
            "cards": len(mine),
            "lean_right": round(float(np.mean(mine)), 3) if mine else None,
        }
    (data_dir / CARDS).mkdir(parents=True, exist_ok=True)
    (data_dir / CARDS / "record.json").write_text(json.dumps(out))
    return out


def add_day(data_dir: Path, day: date, log=print) -> int:
    """The day's events into the table (from the minutes and headlines kept that evening)."""
    path = data_dir / TABLE
    if not path.exists():
        build(data_dir, day, log=log)
        return -1
    table = json.loads(path.read_text())
    if table["last"] >= str(day):
        return 0
    first = date.fromisoformat(table["last"]) + timedelta(days=1)
    days = _usuals(data_dir, first, day)
    if not days:  # no new day's minutes kept yet: nothing marked done, so it comes next time
        return 0
    newest = max(days)
    vix = _vix(data_dir)
    rel = releases(data_dir, days, first, newest, vix, log)
    jo = jolts(data_dir, days, first, newest, vix, rel, log)
    table["events"] = sorted(table["events"] + rel + jo, key=lambda e: (e["day"], e["card"]))
    table["last"] = str(newest)
    path.write_text(json.dumps(table, default=float))
    _keep_summary(data_dir, table)
    return len(rel) + len(jo)


def evening(data_dir: Path, day: date, log=print) -> str:
    """The evening run's step: score the day's cards, then add its events to the table."""
    found = score_day(data_dir, day)
    added = add_day(data_dir, day, log=log)
    told = f"{found['cards']} live cards so far" if found else "no live cards today"
    return f"{told}; {added} events added to the table"


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--build", action="store_true", help="every past event since 2020")
    parser.add_argument("--tick", action="store_true", help="one minute of the session's cards")
    args = parser.parse_args()
    if args.build:
        found = build(args.data)
        print(json.dumps(found["how_cards_did"], indent=1))
    elif args.tick:
        for entry in tick(args.data):
            print(entry["told"])


if __name__ == "__main__":
    main()
