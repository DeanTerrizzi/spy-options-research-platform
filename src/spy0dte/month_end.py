"""Treasuries at the month's end, kept on paper from December 2026 (docs/MONTH-END.md, its plan
written first; 2026-12-23): the one rule that passed forced_flows.py's check, unchanged. IEF, a
fund of 7- to 10-year Treasuries, is bought at 3:56 PM three trading days before a month's last and
sold at 3:56 PM on the last, $10,000 of whole shares, counted by that study's own arithmetic
(`forced_flows._held`: after costs, less what Treasury bills would have earned).

The evening step (`evening`) fetches the prices of the days it needs from Alpaca and keeps the
record; a month once booked never changes. Judged once (`judge`) at the `JUDGE_MONTHS`th month,
the owner told then. It only measures: nothing trades.

    uv run python -m spy0dte.month_end
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import statistics
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from pathlib import Path

from spy0dte import factors, history, holidays
from spy0dte import forced_flows as ff
from spy0dte.models import ET

FUND = "IEF"
SINCE = (2026, 12)  # the first month: bought December 28, after the plan was written
JUDGE_MONTHS = 60
Z = statistics.NormalDist().inv_cdf(0.95)
STALE = timedelta(days=10)  # a Treasury bill's yield older than this isn't used
GIVE_UP = timedelta(days=7)  # after a month's sale: a price still missing then never comes
FILE = Path(history.HISTORY_DIR) / "month-end.json"
VERDICT_FILE = Path(history.HISTORY_DIR) / "month-end-verdict.json"
TITLE = "SPY bot: Treasuries at the month's end"


def dates_of(key: tuple[int, int]) -> tuple[date, date]:
    """The days the rule buys and sells in a month (year, month)."""
    first = date(*key, 1)
    days = [d for n in range(31) if (d := first + timedelta(days=n)).month == first.month
            and holidays.is_trading_day(d)]  # fmt: skip
    return days[-1 - ff.HOLD], days[-1]


def _next(key: tuple[int, int]) -> tuple[int, int]:
    return (key[0] + 1, 1) if key[1] == 12 else (key[0], key[1] + 1)


def _closes(day: date) -> datetime:
    return datetime.combine(day, time(13) if history.early_close(day) else time(16), tzinfo=ET)


def _over(day: date, now: datetime) -> bool:
    """Whether a day's candles are all to be had: Alpaca's free ones come 15 minutes late."""
    return now >= _closes(day) + history.ALPACA_LATEST


def price_on(day: date, keys, get=None) -> ff.Day | None:
    """The fund's day at the prices the rule uses, or None if Alpaca has no whole one."""
    extra = {} if get is None else {"get": get}
    opens = datetime.combine(day, time(9, 30), tzinfo=ET)
    pages = history.alpaca_pages(FUND, opens, _closes(day), keys, **extra)
    return ff.day_of(day, [b for page in pages for b in page])


def booked(key: tuple[int, int], bought: ff.Day, sold: ff.Day, paid: dict[date, float],
           rate) -> dict:  # fmt: skip
    """A month's trade. `paid`: the fund's dividends by the day it went ex; `rate`: a day's
    Treasury bill yield."""
    paid = {d: v for d, v in paid.items() if bought.day < d <= sold.day}
    series = {d: ff.Day(d, 0, 0, 0, 0, 0, v) for d, v in paid.items()}
    series |= {bought.day: bought, sold.day: replace(sold, dividend=paid.get(sold.day, 0.0))}
    pct = ff._held(series, sorted(series), rate)
    shares = int(ff.MONTH_STAKE // (bought.fill + ff.SLIP))
    return {
        "month": f"{key[0]}-{key[1]:02d}",
        "bought": {"day": str(bought.day), "price": bought.fill},
        "sold": {"day": str(sold.day), "price": sold.fill},
        "shares": shares,
        "dividends": round(sum(paid.values()), 4),
        "pct": round(pct, 4),  # of the money, beyond Treasury bills, after costs
        "dollars": round(shares * (bought.fill + ff.SLIP) * pct / 100, 2),
    }


def record(data_dir: Path, now: datetime | None = None, keys=None, get=None,
           rate=None) -> tuple[dict, list[str]]:  # fmt: skip
    """The record brought up to `now`, and what kept a month from being booked."""
    now = now or datetime.now(ET)
    found = load(data_dir) or {"trades": [], "left_out": []}
    done = {t["month"] for t in found["trades"]} | set(found["left_out"])
    opened, troubles, key = None, [], SINCE
    while _over(dates_of(key)[0], now):
        month, (buy, sell) = f"{key[0]}-{key[1]:02d}", dates_of(key)
        this, key = key, _next(key)
        if month in done:
            continue
        keys = keys or history.alpaca_keys()
        if keys is None:
            troubles.append("No Alpaca keys in .env (uv run spy0dte-history --alpaca-keys).")
            break
        bought = price_on(buy, keys, get)
        sold = price_on(sell, keys, get) if _over(sell, now) else None
        if bought is None or (sold is None and _over(sell, now)):
            troubles.append(f"No price of {FUND}'s on {buy if bought is None else sell}.")
            if now.date() - sell > GIVE_UP:
                found["left_out"].append(month)
            continue
        if sold is None:
            opened = {"month": month, "bought": {"day": str(buy), "price": bought.fill},
                      "sells": str(sell)}  # fmt: skip
            continue
        bills = rate or _bills(data_dir, buy)
        if bills is None:
            troubles.append(f"No Treasury bill yield near {buy}: {month} waits for it.")
            continue
        paid = ff.listed(FUND, buy, keys, get or history._alpaca_get)
        found["trades"].append(booked(this, bought, sold, paid, bills))
    coming = [dates_of(k) for k in (SINCE, (now.year, now.month), _next((now.year, now.month)))]
    buy, sell = min(d for d in coming if not _over(d[0], now))
    return found | {
        "since": f"{SINCE[0]}-{SINCE[1]:02d}",
        "judge": JUDGE_MONTHS,
        "open": opened,
        "next": {"buys": str(buy), "sells": str(sell)},
        "made": now.isoformat(timespec="seconds"),
    }, troubles


def _bills(data_dir: Path, day: date):
    """The Treasury bill yields, fetched again, or None if there's none for the days before
    `day`."""
    with contextlib.suppress(Exception):  # the yields already kept may still do
        factors.fetch_treasury(data_dir, first=day.year, log=lambda _: None)
    known = [d for d in ff.bills(data_dir) if d < day]
    return ff._rate(data_dir) if known and day - max(known) <= STALE else None


def judge(found: dict, today: date) -> dict:
    """The one judgment, on the first `JUDGE_MONTHS` months."""
    values = [t["pct"] for t in found["trades"][:JUDGE_MONTHS]]
    mean, se = statistics.fmean(values), statistics.stdev(values) / math.sqrt(len(values))
    verdict = "still there" if mean > Z * se else "not seen" if mean <= 0 else "unclear"
    return {"judged": str(today), "months": len(values), "average": round(mean, 4),
            "low": round(mean - Z * se, 4), "up": sum(v > 0 for v in values),
            "verdict": verdict}  # fmt: skip


def _signed(x: float, places: int = 2) -> str:
    return f"{'−' if x < 0 else '+'}{abs(x):.{places}f}%"


def verdict_words(v: dict) -> str:
    made = (f"over {v['months']} months it made {_signed(v['average'], 3)} a month against "
            f"Treasury bills, after costs, with {v['up']} up")  # fmt: skip
    return {
        "still there": f"The rule is still there: {made}. That's beyond luck, and small.",
        "not seen": f"The rule isn't seen here: {made}. If it still works a little, luck alone "
        "could do that.",
        "unclear": f"No clear answer: {made}. That's within luck, so it proves nothing either way.",
    }[v["verdict"]]


def _day(text: str) -> str:
    d = date.fromisoformat(text)
    return f"{d:%b} {d.day}"


def desk_line(found: dict) -> str:
    """The record in a sentence or two."""
    if found.get("verdict"):
        return verdict_words(found["verdict"])
    trades, opened = found["trades"], found["open"]
    said = "Treasuries at the month's end: "
    if trades:
        n, total = len(trades), sum(t["pct"] for t in trades)
        said += (f"{n} month{'' if n == 1 else 's'} since December 2026, {_signed(total)} in all "
                 "against Treasury bills. ")  # fmt: skip
    else:
        said += "no month finished yet. "
    if opened:
        return said + f"Bought {_day(opened['bought']['day'])}, sold {_day(opened['sells'])}."
    return said + f"Next bought {_day(found['next']['buys'])}, sold {_day(found['next']['sells'])}."


def load(data_dir: Path) -> dict | None:
    """The record as last kept (None before it). A damaged one raises: it's never begun again."""
    path = data_dir / FILE
    return json.loads(path.read_text()) if path.exists() else None


def evening(data_dir: Path, tell=None, now: datetime | None = None, keys=None, get=None,
            rate=None) -> tuple[str, list[str]]:  # fmt: skip
    """The evening step: the record brought up to date and kept, and the one judgment the first
    evening it's due (the owner told then). Returns the record in a sentence, and troubles."""
    now = now or datetime.now(ET)
    found, troubles = record(data_dir, now, keys, get, rate)
    kept = data_dir / VERDICT_FILE
    verdict = json.loads(kept.read_text()) if kept.exists() else None
    path = data_dir / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    if verdict is None and len(found["trades"]) >= JUDGE_MONTHS:
        verdict = judge(found, now.date())
        kept.write_text(json.dumps(verdict, indent=1))  # kept before telling: never twice
        if tell is None:
            from spy0dte.notify import notify as tell
        tell(TITLE, verdict_words(verdict))
    found["verdict"] = verdict and verdict | {"words": verdict_words(verdict)}
    path.write_text(json.dumps(found, indent=1))
    return desk_line(found), troubles


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    found = load(args.data) or record(args.data)[0]
    for t in found["trades"]:
        print(f"{t['month']}  bought {t['bought']['day']} at {t['bought']['price']:.2f}, sold "
              f"{t['sold']['day']} at {t['sold']['price']:.2f}: {_signed(t['pct'])}")  # fmt: skip
    print(desk_line(found))


if __name__ == "__main__":
    main()
