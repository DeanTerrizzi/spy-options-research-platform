"""The wider desk (2026-12-22, the owner: "give the shares and swing rules more room to prove
themselves"; docs/WIDER-DESK.md, its plan written first): a second forward test of the slow rules
held for days, beside the shares desk and the swing desk, which stay as they are.

Thirteen rules, none changed: the shares desk's nine that buy after a fall (`FAMILIES["dips"]`)
and the swing desk's three on fixed dates (`FAMILIES["calendar"]`), each family judged once, and
the swing desk's trend rule, breakout-20, kept and described (`DESCRIBED`). Each trades each of
four markets (`MARKETS`) with its own $10,000 of shares from 2026-12-23, decided and traded at
3:55 PM as the shares desk does (shares_desk.trades and swing.trades, the same code), a short
(breakout-20's) sold a cent below and bought back a cent above (`result`). Each trade is set
against the same money in the same market held as long from every day of the record
(`chance_of`). Each family is judged once (`judge`): at `JUDGE_BETS` bets, or when the prices
reach `JUDGE_BY`, each at 0.05 / `JUDGMENTS`; the owner is told, and the verdict is kept and never
redone. A bet is the trades open on the same days or bought in the same week (`_bets`). It only
measures: nothing trades.

SPY's days are swing.py's. The other markets' are each day's 3:55 PM price and close since 2016,
from Alpaca (`fetch_market`), as swing.py keeps SPY's older days. A fund's new days are refused
unless they line up with the bot's own recording of it (data/context/), so a source stamped a
minute off can't let a rule peek: each evening's day minute for minute (`history.lined_up`), the
years by the 3:55 PM price. Closes aren't checked: the recording's last candle misses the closing
auction (on 2026-09-30 QQQ's close was 68 cents apart), while Alpaca's includes it.

    uv run python -m spy0dte.wider_desk [--fetch]
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

from spy0dte import history, shares_desk, swing
from spy0dte.models import ET, Bar
from spy0dte.report_card import low_end
from spy0dte.the_one import share_fee

MARKETS = ("SPY", "QQQ", "IWM", "DIA")  # SPY from swing.days; the others kept here
FROM = date(2016, 1, 4)  # as far back as Alpaca's free history goes (swing.OLDER_FROM)
FOLDER = Path(history.HISTORY_DIR) / "wider-desk"
MINUTES = (
    5  # Alpaca's candles' length for the years: the two prices wanted, a fifth of the download
)
RECENT = timedelta(days=21)  # a fetch this short takes one-minute candles, each day checked
LINED_UP = 0.021  # dollars: the years' check, Alpaca's 3:55 PM price and the bot's this close...
ALIGNED = 0.8  # ...on this share of the days both have (9/30 to 12/22: 89 to 100%)
MIN_CHECKED = 5  # days both have, before the years' check says anything
ALPACA_LAG = timedelta(minutes=16)  # the free plan serves every exchange's trades 15 min late

SINCE = date(2026, 12, 23)  # the first session after the plan was written: no day already seen
STAKE = shares_desk.STAKE  # dollars a rule a market
SLIP = shares_desk.SLIP  # a cent a share worse each way
FAMILIES = {
    "dips": tuple(shares_desk.RULES),  # the shares desk's nine
    "calendar": ("turn-of-month", "pre-holiday", "opex-week"),  # the swing desk's, on dates
}
DESCRIBED = ("breakout-20",)  # the swing desk's trend rule: kept, judged by nothing
RULES = {rule: shares_desk.RULES.get(rule) or swing.RULES[rule]
         for rule in (*FAMILIES["dips"], *FAMILIES["calendar"], *DESCRIBED)}  # fmt: skip
JUDGE_BETS = 120  # bets (`_bets`), before a family's judgment...
JUDGE_BY = date(2030, 12, 20)  # ...or once the prices reach this day, whatever there is
MIN_BETS = 40  # fewer on that day: too few to tell
JUDGMENTS = 3  # of these ideas: the shares desk's and these two
LEVEL = 1 - 0.05 / JUDGMENTS  # one-sided
FILE = Path(history.HISTORY_DIR) / "wider-desk.json"
VERDICT_FILE = Path(history.HISTORY_DIR) / "wider-desk-verdict.json"
TITLE = "SPY bot: the wider desk"


def _path(data_dir: Path, symbol: str) -> Path:
    return data_dir / FOLDER / f"{symbol}.csv"


def load_market(data_dir: Path, symbol: str) -> list[swing.Day]:
    """A market's whole days, oldest first (SPY's are swing.py's)."""
    if symbol == "SPY":
        return swing.days(data_dir)
    path = _path(data_dir, symbol)
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return [swing.Day(date.fromisoformat(r["day"]), float(r["decide"]), float(r["close"]))
                for r in csv.DictReader(f)]  # fmt: skip


def _recorded_bars(data_dir: Path, symbol: str, day: date) -> list[Bar]:
    """`symbol`'s one-minute candles on `day` as the bot recorded them (data/context/)."""
    path = data_dir / "context" / f"{day}.csv"
    if not path.exists():
        return []
    bars = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            if r.get("symbol") != symbol:
                continue
            try:
                start, end = datetime.fromisoformat(r["start"]), datetime.fromisoformat(r["end"])
                prices = [float(r[k]) for k in ("open", "high", "low", "close")]
                volume = float(r.get("volume") or 0)
            except (KeyError, TypeError, ValueError):
                continue
            bars.append(Bar(symbol, start, end, *prices, volume))
    return bars


def recorded(data_dir: Path, symbol: str, day: date) -> swing.Day | None:
    """`symbol`'s 3:55 PM price and close on `day` from the bot's own recording of it, or
    None unless the day is whole there."""
    bars = _recorded_bars(data_dir, symbol, day)
    return swing.day_of(day, bars) if bars else None


def _closes_at(day: date) -> datetime:
    return datetime.combine(
        day, history.EARLY_CLOSE if history.early_close(day) else history.CLOSE, ET
    )


def fetch_market(
    data_dir: Path, symbol: str, keys=None, get=None, now: datetime | None = None, log=print
) -> int:
    """Add `symbol`'s whole days since the last kept (or since `FROM`) from Alpaca: a day
    only once its closing candle is in and the close is `ALPACA_LAG` past. Nothing is added
    unless the new days line up with the bot's own recording of the fund: a short fetch (the
    evening's) takes one-minute candles, and each new day the bot recorded must agree with it
    better minute for minute than shifted a minute either way (`history.lined_up`); the years
    (five-minute candles) must agree at 3:55 PM within `LINED_UP` on `ALIGNED` of the days
    both have. Returns the days added."""
    keys = keys or history.alpaca_keys()
    if keys is None:
        raise ValueError("No Alpaca keys in .env (uv run spy0dte-history --alpaca-keys)")
    now = now or datetime.now(ET)
    kept = load_market(data_dir, symbol)
    first = kept[-1].day + timedelta(days=1) if kept else FROM
    start = datetime.combine(first, history.OPEN, ET)
    end = now - ALPACA_LAG
    if end <= start:
        return 0
    minutes = 1 if end - start <= RECENT else MINUTES
    by_day: dict[date, list] = {}
    extra = {} if get is None else {"get": get}
    for page in history.alpaca_pages(symbol, start, end, keys, minutes=minutes, **extra):
        for b in page:
            by_day.setdefault(b.start.astimezone(ET).date(), []).append(b)
    found = {}
    for day, bars in by_day.items():
        if day < first:  # kept already
            continue
        closes = _closes_at(day)
        whole = closes + ALPACA_LAG <= now and any(b.end == closes for b in bars)
        if whole and (d := swing.day_of(day, bars, minutes)) is not None:
            found[day] = d
    if not found:
        return 0
    if minutes == 1:
        checked = {
            day: history.lined_up(_recorded_bars(data_dir, symbol, day), history.session(bars))
            for day, bars in by_day.items() if day in found
        }  # fmt: skip
        off = sorted(day for day, ok in checked.items() if ok is False)
        if off:
            raise ValueError(f"{symbol}: Alpaca's minutes aren't stamped as the bot's own "
                             f"recording on {', '.join(map(str, off))}")  # fmt: skip
        told = f"stamped alike minute for minute on the {sum(v is True for v in checked.values())}"
        told += " the bot recorded too"
    else:
        own = {day: d for day in found if (d := recorded(data_dir, symbol, day)) is not None}
        agree = sum(abs(found[day].decide - d.decide) <= LINED_UP for day, d in own.items())
        if len(own) >= MIN_CHECKED and agree < ALIGNED * len(own):
            raise ValueError(f"{symbol}: Alpaca's 3:55 PM prices don't line up with the bot's "
                             f"own recording (only {agree} of {len(own)} days agree)")  # fmt: skip
        told = f"the 3:55 PM price within {LINED_UP * 100:.0f} cents of the bot's own on {agree}"
        told += f" of {len(own)}"
    path = _path(data_dir, symbol)
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    with open(scratch, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["day", "decide", "close"])
        for d in [*kept, *(found[day] for day in sorted(found))]:
            writer.writerow([d.day.isoformat(), d.decide, d.close])
    os.replace(scratch, path)
    log(f"{symbol} from Alpaca: {len(found):,} day{'' if len(found) == 1 else 's'} added, to "
        f"{max(found)}; {told}.")  # fmt: skip
    return len(found)


def family_of(rule: str) -> str | None:
    return next((f for f, rules in FAMILIES.items() if rule in rules), None)


# --- the trades, in shares ---


def trades(
    series: list[swing.Day], rule: str, vix: dict | None = None
) -> tuple[list[swing.Trade], swing.Trade | None]:
    """`rule`'s closed trades over a market's `series` and the one still open, if any: the
    shares desk's own code for its nine, swing.py's for the rest."""
    if rule in shares_desk.RULES:
        return shares_desk.trades(series, rule, vix)
    still: list[swing.Trade] = []
    found = swing.trades(series, rule, vix, still_open=still)
    return found, still[0] if still else None


def result(entry: float, exit: float, way: int = 1) -> tuple[int, float, float]:
    """Whole shares of `STAKE`: bought a cent above `entry` and sold a cent below `exit`, or,
    for a short (`way` -1), sold a cent below `entry` and bought back a cent above `exit`. The
    shares, the sale's fees, and the dollars made after them."""
    if way > 0:
        return shares_desk.result(entry, exit)
    shares = int(STAKE // (entry - SLIP))
    sold = shares * (entry - SLIP)
    fees = share_fee(sold, shares)
    return shares, fees, sold - shares * (exit + SLIP) - fees


def chance_of(window: list[swing.Day]) -> Callable[[int, int], float | None]:
    """What the same money made in the market bought (or sold short, `way` -1) at 3:55 PM
    on every day of `window` and held `held` days, on average."""
    prices = [d.decide for d in window]
    kept: dict[tuple[int, int], float | None] = {}

    def chance(held: int, way: int = 1) -> float | None:
        if (held, way) not in kept:
            made = [result(prices[j], prices[j + held], way)[2]
                    for j in range(len(prices) - held)]  # fmt: skip
            kept[held, way] = statistics.fmean(made) if made else None
        return kept[held, way]

    return chance


def _booked(market: str, t: swing.Trade, done: bool, chance) -> dict:
    """One trade in shares; one not yet sold is worth what selling it (or buying it back) at
    the latest 3:55 PM price would bring."""
    shares, fees, made = result(t.entry, t.exit, t.way)
    base = chance(t.held, t.way)
    return {
        "rule": t.rule,
        "market": market,
        "way": t.way,  # +1 bought, -1 sold short
        "open": not done,
        "held": t.held,  # trading days
        "bought": {"day": str(t.entered), "price": round(t.entry, 2), "shares": shares},
        "sold": {"day": str(t.left), "price": round(t.exit, 2)},
        "move": round(100 * t.move, 3),  # the market's move, the trade's way, percent
        "fees": round(fees, 2),
        "pnl": round(made, 2),
        "against": None if base is None else round(made - base, 2),  # beyond chance, dollars
    }


def _bets(closed: list[dict]) -> list[float]:
    """A family's closed trades as bets, their results against chance averaged: trades open
    on the same days (one bought before another's sale) or bought in the same week (Monday to
    Friday) are one bet, whatever the fund or rule. (Made stricter before the first day: the
    weeks alone let a fall's trades held over several weeks count as several bets.)"""
    ordered = sorted((b for b in closed if b["against"] is not None),
                     key=lambda b: (b["bought"]["day"], b["sold"]["day"]))  # fmt: skip
    bets: list[list[float]] = []
    end = week = None
    for b in ordered:
        bought, sold = date.fromisoformat(b["bought"]["day"]), date.fromisoformat(b["sold"]["day"])
        this_week = tuple(bought.isocalendar())[:2]
        if bets and (bought < end or this_week == week):
            bets[-1].append(b["against"])
            end = max(end, sold)
        else:
            bets.append([b["against"]])
            end = sold
        week = this_week
    return [statistics.fmean(v) for v in bets]


def _summed(booked: list[dict]) -> dict:
    closed = [b for b in booked if not b["open"]]
    against = [b["against"] for b in closed if b["against"] is not None]
    return {
        "closed": len(closed),
        "won": sum(b["pnl"] > 0 for b in closed),
        "pnl": round(sum(b["pnl"] for b in closed), 2),
        "against": round(statistics.fmean(against), 2) if against else None,
        "open": sum(b["open"] for b in booked),
    }


def record(data_dir: Path, markets: dict | None = None, vix: dict | None = None) -> dict:
    """Every rule's trades in every market since `SINCE`, in shares, by rule, market and
    family."""
    markets = {m: load_market(data_dir, m) for m in MARKETS} if markets is None else markets
    vix = swing.load_vix(data_dir) if vix is None else vix
    booked: list[dict] = []
    held = {}
    for market, series in markets.items():
        window = [d for d in series if d.day >= SINCE]
        chance = chance_of(window)
        for rule in RULES:
            found, still = trades(series, rule, vix)
            booked += [_booked(market, t, True, chance) for t in found if t.entered >= SINCE]
            if still is not None and still.entered >= SINCE:
                booked.append(_booked(market, still, False, chance))
        if len(window) > 1:  # the same money held from the record's first day
            first, last = window[0].decide, window[-1].decide
            held[market] = {"from": str(window[0].day), "price": round(first, 2),
                            "pnl": round(result(first, last)[2], 2)}  # fmt: skip
    booked.sort(key=lambda b: (b["bought"]["day"], b["rule"], b["market"]))
    lasts = [series[-1].day for series in markets.values() if series]
    families = {}
    for family, rules in FAMILIES.items():
        mine = [b for b in booked if b["rule"] in rules]
        bets = _bets([b for b in mine if not b["open"]])
        families[family] = _summed(mine) | {"bets": len(bets), "rules": list(rules)}
    return {
        "made": datetime.now(ET).isoformat(),
        "since": str(SINCE),
        "through": str(min(lasts)) if lasts else None,  # the last day every market has
        "markets": list(markets),
        "rules": [
            {"rule": r, "source": source, "family": family_of(r)}
            | _summed([b for b in booked if b["rule"] == r])
            | {
                "by_market": {
                    m: _summed([b for b in booked if b["rule"] == r and b["market"] == m])
                    for m in markets
                }
            }
            for r, source in RULES.items()
        ],  # fmt: skip
        "by_market": {
            m: _summed([b for b in booked if b["market"] == m]) | {"held": held.get(m)}
            for m in markets
        },  # fmt: skip
        "families": families,
        "trades": booked,
        "closed": sum(not b["open"] for b in booked),
        "pnl": round(sum(b["pnl"] for b in booked if not b["open"]), 2),
        "open": [b for b in booked if b["open"]],
        "judge": {"bets": JUDGE_BETS, "by": str(JUDGE_BY), "least": MIN_BETS, "level": LEVEL},
        "verdicts": {},
    }


# --- judged, once for each family ---


def due(found: dict, family: str) -> bool:
    """Whether `family`'s judgment is due: `JUDGE_BETS` bets, or the prices have reached
    `JUDGE_BY`."""
    if found["through"] is None:
        return False
    enough = found["families"][family]["bets"] >= JUDGE_BETS
    return enough or date.fromisoformat(found["through"]) >= JUDGE_BY


def _described(values: list[float]) -> dict:
    return {
        "average": round(statistics.fmean(values), 2) if values else None,
        "low": None if (low := low_end(values, LEVEL)) is None else round(low, 2),
    }


def judge(found: dict, family: str) -> dict:
    """docs/WIDER-DESK.md's judgment of one family: its bets (`_bets`) against chance, at the
    cautious end of a one-sided range at `LEVEL`, with money made in all and in both halves.
    Each of its rules and markets is described the same way, and judged by nothing."""
    rules = FAMILIES[family]
    closed = [b for b in found["trades"] if b["rule"] in rules and not b["open"]]
    closed.sort(key=lambda b: (b["bought"]["day"], b["rule"], b["market"]))
    bets = _bets(closed)
    half = len(closed) // 2
    halves = [round(sum(b["pnl"] for b in part), 2) for part in (closed[:half], closed[half:])]
    total = round(sum(b["pnl"] for b in closed), 2)
    seen = _described(bets)
    if len(bets) < MIN_BETS:
        verdict = "too few to tell"
    elif seen["low"] > 0 and total > 0 and min(halves) > 0:
        verdict = "beats chance"
    else:
        verdict = "unclear"

    def described(picked: list[dict]) -> dict:
        against = [b["against"] for b in picked if b["against"] is not None]
        return {"trades": len(picked), "pnl": round(sum(b["pnl"] for b in picked), 2)} | (
            _described(against)
        )

    out = {
        "family": family,
        "judged": found["through"],
        "verdict": verdict,
        "trades": len(closed),
        "bets": len(bets),
        "per_bet": seen["average"],
        "low": seen["low"],
        "level": LEVEL,
        "pnl": total,
        "halves": halves,
        "rules": {r: described([b for b in closed if b["rule"] == r]) for r in rules},
        "markets": {
            m: described([b for b in closed if b["market"] == m]) for m in found["markets"]
        },  # fmt: skip
        "held": {m: x["held"] for m, x in found["by_market"].items()},
    }
    return out | {"words": verdict_words(out)}


def _signed(x: float) -> str:
    return f"{'−' if x < 0 else '+'}${abs(x):,.2f}"


def _s(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


NAMES = {"dips": "the dips", "calendar": "the calendar rules"}


def verdict_words(v: dict) -> str:
    """A family's judgment in a few sentences, as the owner is told it."""
    name = NAMES[v["family"]]
    counted = f"{_s(v['trades'], 'trade')} in {_s(v['bets'], 'bet')}"
    if v["verdict"] == "too few to tell":
        return (f"The wider desk judged {name} once, on {v['judged']}: too few trades to tell "
                f"({counted}). Nothing trades on it.")  # fmt: skip
    first, second = (_signed(h) for h in v["halves"])
    measured = (f"a bet made {_signed(v['per_bet'])} against holding the same market as long at "
                f"random (the cautious end {_signed(v['low'])}), {_signed(v['pnl'])} in all after "
                f"costs (first half {first}, second {second})")  # fmt: skip
    if v["verdict"] == "beats chance":
        return (f"The wider desk: {name} beat chance. Over {counted}, {measured}. Judged once. "
                "Nothing trades on it: what comes next is your call.")  # fmt: skip
    return (f"The wider desk: the verdict on {name} is unclear. Over {counted}, {measured}. "
            "Judged once. Nothing trades on it.")  # fmt: skip


def desk_line(found: dict) -> str:
    """The wider desk in a sentence."""
    parts = []
    for family, f in found["families"].items():
        v = found.get("verdicts", {}).get(family)
        parts.append(f"{NAMES[family]} judged: {v['verdict']}" if v else
                     f"{NAMES[family]} {_s(f['closed'], 'trade')} closed "
                     f"({_signed(f['pnl'])}), {f['bets']} of {JUDGE_BETS} bets")  # fmt: skip
    opened = len(found["open"])
    held = f" {opened} open." if opened else ""
    closed = _s(found["closed"], "trade")
    return (f"The wider desk since {found['since']}: {'; '.join(parts)}; {closed} closed in "
            f"all, {_signed(found['pnl'])} after costs.{held}")  # fmt: skip


def load(data_dir: Path) -> dict | None:
    """The wider desk as last kept (None before it)."""
    path = data_dir / FILE
    try:
        found = json.loads(path.read_text()) if path.exists() else None
    except ValueError:
        return None
    return found if isinstance(found, dict) and "families" in found else None


def load_verdicts(data_dir: Path) -> dict:
    """The verdicts kept so far. A damaged file raises rather than read as none, so no family
    is ever judged twice."""
    path = data_dir / VERDICT_FILE
    if not path.exists():
        return {}
    found = json.loads(path.read_text())
    if not isinstance(found, dict):
        raise ValueError(f"{path} isn't the wider desk's verdicts")
    return found


def evening(data_dir: Path, tell=None, fetch=True, log=print) -> tuple[str, list[str]]:
    """The evening step: the markets' new days, the record kept, and each family's one
    judgment the first evening it's due (the owner told then). Returns the desk in a sentence
    and the troubles met (a market that couldn't be fetched keeps its days so far)."""
    troubles = []
    if fetch:
        for symbol in MARKETS[1:]:
            try:
                fetch_market(data_dir, symbol, log=log)
            except Exception as e:  # noqa: BLE001 - the days kept still serve
                troubles.append(f"Couldn't add {symbol}'s day ({type(e).__name__}: {e})"[:200])
    found = record(data_dir)
    verdicts = load_verdicts(data_dir)
    for family in FAMILIES:
        if family in verdicts or not due(found, family):
            continue
        verdicts[family] = judge(found, family)
        path = data_dir / VERDICT_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(verdicts, indent=1))  # kept before telling: never twice
        if tell is None:
            from spy0dte.notify import notify as tell
        tell(TITLE, verdicts[family]["words"])
    found["verdicts"] = verdicts
    path = data_dir / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1))
    return desk_line(found), troubles


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--fetch", action="store_true", help="add the markets' new days")
    args = parser.parse_args()
    if args.fetch:
        for symbol in MARKETS[1:]:
            fetch_market(args.data, symbol)
    found = load(args.data) or record(args.data)
    for r in found["rules"]:
        print(f"{r['rule']} ({r['family'] or 'described'}): {r['closed']} closed, "
              f"{_signed(r['pnl'])}, {r['open']} open")  # fmt: skip
    print(desk_line(found))
    print("It only measures; nothing trades.")


if __name__ == "__main__":
    main()
