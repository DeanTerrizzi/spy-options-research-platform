"""The shares desk (2026-11-21, the owner's "sure" to a slower test in shares;
docs/SHARES-DESK.md, its plan written first): nine published rules that buy SPY after a fall,
each kept on paper with $10,000 of SPY's shares from 2026-11-23, and judged once.

The rules are the swing desk's three dip rules (swing.py: rsi2-dip, double-7s, fear-spike) and
six of the thirty (swing_ideas.py: the five that read only SPY's prices and beat chance in every
decade from the 1980s to the 2020s, and the bad week), none changed. Each decides at 3:55 PM from
what was known then (the closes before, and the 3:55 price standing for the day's close), as the
swing desk does: swing.py's own through `swing.trades`, the six through `_replay`, which a test
holds to their own code's trades when the 3:55 price is the close.

A trade buys whole shares of `STAKE` a cent above the 3:55 PM price and sells a cent below it at
3:55 PM the day its rule lets go, less the SEC's and FINRA's fees on the sale
(`the_one.share_fee`; tastytrade charges no commission on shares). Each is set against the same
money held as long from every day of the record (`chance_of`). Judged once (`judge`): at the
100th closed trade in at least 20 weekly bets, or when the prices reach `JUDGE_BY`; the owner is
told, and the verdict is kept and never redone. It only measures: nothing trades.

    uv run python -m spy0dte.shares_desk
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

import numpy as np

from spy0dte import history, swing
from spy0dte import swing_ideas as si
from spy0dte.models import ET
from spy0dte.report_card import CONFIDENCE, low_end
from spy0dte.the_one import share_fee

SINCE = date(2026, 11, 23)  # the first session after the plan was written: no day already seen
STAKE = 10_000.0  # dollars a rule
SLIP = 0.01  # dollars a share: bought a cent above the 3:55 PM price, sold a cent below
JUDGE_TRADES = 100  # closed trades...
MIN_BETS = 20  # ...in at least this many weeks, before the judgment
JUDGE_BY = date(2028, 11, 22)  # or once the prices reach this day, whatever there is
FILE = Path(history.HISTORY_DIR) / "shares-desk.json"
VERDICT_FILE = Path(history.HISTORY_DIR) / "shares-desk-verdict.json"
FROM_SWING = ("rsi2-dip", "double-7s", "fear-spike")
RULES = {
    **{rule: swing.RULES[rule] for rule in FROM_SWING},
    "percent-b": "Connors & Alvarez: Bollinger %b under 0.2 three closes in a row, above the "
    "200-day average",
    "rsi-25-75": "Connors & Alvarez: a 4-day RSI under 25, above the 200-day average",
    "cumulative-rsi": "Connors & Alvarez: two days' 2-day RSI adding up to under 35, above the "
    "200-day average",
    "multiple-days-down": "Connors & Alvarez: down on 4 of the last 5 days and under the 5-day "
    "average, above the 200-day",
    "turnaround-tuesday": "Quantified Strategies: a Monday 1% under Friday, held to Tuesday",
    "bad-week": "Lehmann (1990), Jegadeesh (1990): a week in the past year's worst fifth, held "
    "5 days",
}


# --- the six from swing_ideas.py, decided at 3:55 PM ---


def _wilder(x: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """swing_ideas.rsi, keeping its running averages of the gains and the losses after each
    value (its partial sums before the n-th) beside the RSI itself."""
    gains, losses, out = np.zeros(len(x)), np.zeros(len(x)), np.full(len(x), math.nan)
    gain = loss = 0.0
    for i in range(1, len(x)):
        d = x[i] - x[i - 1]
        if math.isnan(d):
            continue
        g, lo = max(d, 0.0), max(-d, 0.0)
        if i <= n:
            gain, loss = gain + g / n, loss + lo / n
        else:
            gain, loss = (gain * (n - 1) + g) / n, (loss * (n - 1) + lo) / n
        gains[i], losses[i] = gain, loss
        if i >= n:
            out[i] = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)
    return gains, losses, out


class _Known:
    """SPY's closes and what the six rules read from them, each computed as swing_ideas.Book
    computes it, so that a day's can be had with its 3:55 PM price standing for its close."""

    def __init__(self, closes: np.ndarray) -> None:
        self.c = closes
        self.sums = np.cumsum(np.insert(closes, 0, 0.0))  # as swing_ideas.sma adds them up
        self.wilder = {n: _wilder(closes, n) for n in (2, 4)}
        middle, sd = si.sma(closes, 20), si.rolling_std(closes, 20)
        lower, upper = middle - 2 * sd, middle + 2 * sd
        with np.errstate(invalid="ignore", divide="ignore"):
            self.pct_b = (closes - lower) / (upper - lower)
        self.ret5 = np.full(len(closes), math.nan)
        self.ret5[5:] = closes[5:] / closes[:-5] - 1

    def sma(self, n: int, i: int, p: float) -> float:
        if i < n - 1:
            return math.nan
        return ((self.sums[i] + p) - self.sums[i + 1 - n]) / n

    def above(self, i: int, p: float) -> bool:
        """Above the 200-day average (today's 3:55 price in it)."""
        long = self.sma(200, i, p)
        return not math.isnan(long) and p > long

    def rsi(self, n: int, i: int, p: float) -> float:
        if i < n:
            return math.nan
        gains, losses, _ = self.wilder[n]
        d = p - self.c[i - 1]
        g, lo = max(d, 0.0), max(-d, 0.0)
        gain, loss = gains[i - 1], losses[i - 1]
        if i <= n:
            gain, loss = gain + g / n, loss + lo / n
        else:
            gain, loss = (gain * (n - 1) + g) / n, (loss * (n - 1) + lo) / n
        return 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)

    def rsi_before(self, n: int, i: int) -> float:
        """The RSI at the day before's close."""
        return self.wilder[n][2][i - 1] if i >= 1 else math.nan

    def pct_b_now(self, i: int, p: float) -> float:
        if i < 19:
            return math.nan
        middle = self.sma(20, i, p)
        sd = float(np.std(np.append(self.c[i - 19 : i], p)))  # as swing_ideas.rolling_std
        lower, upper = middle - 2 * sd, middle + 2 * sd
        with np.errstate(invalid="ignore", divide="ignore"):
            return float(np.float64(p - lower) / np.float64(upper - lower))

    def ret5_now(self, i: int, p: float) -> float:
        return p / self.c[i - 5] - 1 if i >= 5 else math.nan


def _low_pct_b(x: float) -> bool:
    return not math.isnan(x) and x < 0.2


def _enter(rule: str, k: _Known, i: int, p: float, days: list[date]) -> bool:
    """Whether `rule` buys at day i's 3:55 PM price `p` (swing_ideas.py's own conditions)."""
    c = k.c
    if rule == "percent-b":
        return (i >= 2 and k.above(i, p) and _low_pct_b(k.pct_b_now(i, p))
                and _low_pct_b(k.pct_b[i - 1]) and _low_pct_b(k.pct_b[i - 2]))  # fmt: skip
    if rule == "rsi-25-75":
        return k.above(i, p) and k.rsi(4, i, p) < 25
    if rule == "cumulative-rsi":
        return i >= 1 and k.above(i, p) and k.rsi(2, i, p) + k.rsi_before(2, i) < 35
    if rule == "multiple-days-down":
        if i < 5 or not k.above(i, p) or p >= k.sma(5, i, p):
            return False
        down = sum(c[j] < c[j - 1] for j in range(i - 4, i)) + (p < c[i - 1])
        return down >= 4
    if rule == "turnaround-tuesday":
        monday = days[i].weekday() == 0 and i >= 1 and days[i - 1].weekday() == 4
        return monday and p <= c[i - 1] * 0.99
    if rule == "bad-week":
        now = k.ret5_now(i, p)
        past = np.append(k.ret5[max(0, i - 251) : i], now)
        past = past[~np.isnan(past)]
        if len(past) < 200 or math.isnan(now):
            return False
        return now <= np.quantile(past, 0.2)
    raise ValueError(f"no such rule: {rule}")


def _leave(rule: str, k: _Known, i: int, p: float, entered: int) -> bool:
    if rule == "percent-b":
        return k.pct_b_now(i, p) > 0.8
    if rule == "rsi-25-75":
        return k.rsi(4, i, p) > 55
    if rule == "cumulative-rsi":
        return k.rsi(2, i, p) > 65
    if rule == "multiple-days-down":
        return p > k.sma(5, i, p)
    if rule == "turnaround-tuesday":
        return i - entered >= 1
    if rule == "bad-week":
        return i - entered >= 5
    raise ValueError(f"no such rule: {rule}")


def _replay(series: list[swing.Day], rule: str) -> tuple[list[swing.Trade], swing.Trade | None]:
    """One of the six's trades over `series`, one at a time and decided at 3:55 PM, and the one
    still open at its end (as of its last day), if any."""
    k = _Known(np.array([d.close for d in series], dtype=float))
    days = [d.day for d in series]
    found, start = [], None
    for i, here in enumerate(series):
        if start is not None:
            if _leave(rule, k, i, here.decide, start):
                found.append(swing.Trade(rule, 1, days[start], here.day, i - start,
                                         series[start].decide, here.decide))  # fmt: skip
                start = None
            continue  # a rule that sells doesn't buy again that day
        if _enter(rule, k, i, here.decide, days):
            start = i
    if start is None:
        return found, None
    last = series[-1]
    return found, swing.Trade(rule, 1, days[start], last.day, len(series) - 1 - start,
                              series[start].decide, last.decide)  # fmt: skip


def trades(
    series: list[swing.Day], rule: str, vix: dict | None = None
) -> tuple[list[swing.Trade], swing.Trade | None]:
    """`rule`'s closed trades over `series` and the one still open, if any."""
    if rule in FROM_SWING:
        still: list[swing.Trade] = []
        found = swing.trades(series, rule, vix, still_open=still)
        return found, still[0] if still else None
    return _replay(series, rule)


# --- in shares ---


def result(bought: float, sold: float) -> tuple[int, float, float]:
    """Whole shares of `STAKE` bought a cent above `bought` and sold a cent below `sold`: the
    shares, the sale's fees, and the dollars made after them."""
    shares = int(STAKE // (bought + SLIP))
    value = shares * (sold - SLIP)
    fees = share_fee(value, shares)
    return shares, fees, value - shares * (bought + SLIP) - fees


def chance_of(window: list[swing.Day]) -> Callable[[int], float | None]:
    """What the same money made held `held` days from every day of `window`, on average."""
    prices = [d.decide for d in window]
    kept: dict[int, float | None] = {}

    def chance(held: int) -> float | None:
        if held not in kept:
            made = [result(prices[j], prices[j + held])[2] for j in range(len(prices) - held)]
            kept[held] = statistics.fmean(made) if made else None
        return kept[held]

    return chance


def _booked(t: swing.Trade, done: bool, chance: Callable[[int], float | None]) -> dict:
    """One trade in shares; one not yet sold is worth what selling it at the latest 3:55 PM
    price would bring."""
    shares, fees, made = result(t.entry, t.exit)
    base = chance(t.held)
    return {
        "rule": t.rule,
        "open": not done,
        "held": t.held,  # trading days
        "bought": {"day": str(t.entered), "spy": round(t.entry, 2), "shares": shares},
        "sold": {"day": str(t.left), "spy": round(t.exit, 2)},
        "spy_move": round(100 * (t.exit / t.entry - 1), 3),  # percent
        "fees": round(fees, 2),
        "pnl": round(made, 2),
        "against": None if base is None else round(made - base, 2),  # beyond chance, dollars
    }


def _bets(closed: list[dict]) -> list[float]:
    """The trades bought in the same week (Monday to Friday) as one bet: their results against
    chance averaged, week by week."""
    weeks: dict[tuple[int, int], list[float]] = {}
    for b in closed:
        if b["against"] is not None:
            week = tuple(date.fromisoformat(b["bought"]["day"]).isocalendar())[:2]
            weeks.setdefault(week, []).append(b["against"])
    return [statistics.fmean(v) for _, v in sorted(weeks.items())]


def record(data_dir: Path, series: list[swing.Day] | None = None, vix: dict | None = None) -> dict:
    """Every rule's trades since `SINCE`, in shares, and the desk's together."""
    series = swing.days(data_dir) if series is None else series
    vix = swing.load_vix(data_dir) if vix is None else vix
    window = [d for d in series if d.day >= SINCE]
    chance = chance_of(window)
    rules = []
    for rule, source in RULES.items():
        found, still = trades(series, rule, vix)
        booked = [_booked(t, True, chance) for t in found if t.entered >= SINCE]
        if still is not None and still.entered >= SINCE:
            booked.append(_booked(still, False, chance))
        closed = [b for b in booked if not b["open"]]
        against = [b["against"] for b in closed if b["against"] is not None]
        rules.append({
            "rule": rule,
            "source": source,
            "trades": booked,
            "closed": len(closed),
            "won": sum(b["pnl"] > 0 for b in closed),
            "pnl": round(sum(b["pnl"] for b in closed), 2),
            "against": round(statistics.fmean(against), 2) if against else None,
            "open": next((b for b in booked if b["open"]), None),
        })  # fmt: skip
    closed = [b for r in rules for b in r["trades"] if not b["open"]]
    held = None  # the same money in SPY from the record's first day: what it has to beat
    if len(window) > 1:
        held = {"from": str(window[0].day), "spy": round(window[0].decide, 2),
                "pnl": round(result(window[0].decide, window[-1].decide)[2], 2)}  # fmt: skip
    return {
        "made": datetime.now(ET).isoformat(),
        "since": str(SINCE),
        "through": str(series[-1].day) if series else None,
        "rules": rules,
        "closed": len(closed),
        "won": sum(b["pnl"] > 0 for b in closed),
        "pnl": round(sum(b["pnl"] for b in closed), 2),
        "bets": len(_bets(closed)),
        "open": [b for r in rules for b in r["trades"] if b["open"]],
        "held_spy": held,
        "judge": {"trades": JUDGE_TRADES, "bets": MIN_BETS, "by": str(JUDGE_BY)},
        "verdict": None,
    }


# --- judged, once ---


def due(found: dict) -> bool:
    """Whether the judgment is due: 100 closed trades in 20 weekly bets, or the prices have
    reached `JUDGE_BY`."""
    if found["through"] is None:
        return False
    enough = found["closed"] >= JUDGE_TRADES and found["bets"] >= MIN_BETS
    return enough or date.fromisoformat(found["through"]) >= JUDGE_BY


def _described(values: list[float]) -> dict:
    return {
        "average": round(statistics.fmean(values), 2) if values else None,
        "low": None if (low := low_end(values, CONFIDENCE)) is None else round(low, 2),
    }


def judge(found: dict) -> dict:
    """docs/SHARES-DESK.md's judgment: the desk's weekly bets against chance, at the cautious
    end of a one-sided 95% range, with money made in all and in both halves. Each rule is
    described the same way, and judged by nothing."""
    closed = sorted((b for r in found["rules"] for b in r["trades"] if not b["open"]),
                    key=lambda b: (b["bought"]["day"], b["rule"]))  # fmt: skip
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
    rules = {}
    for r in found["rules"]:
        done = [b for b in r["trades"] if not b["open"]]
        against = [b["against"] for b in done if b["against"] is not None]
        rules[r["rule"]] = {"trades": len(done), "pnl": r["pnl"]} | _described(against)
    out = {
        "judged": found["through"],
        "verdict": verdict,
        "trades": len(closed),
        "bets": len(bets),
        "per_bet": seen["average"],
        "low": seen["low"],
        "pnl": total,
        "halves": halves,
        "held_spy": found["held_spy"],
        "rules": rules,
    }
    return out | {"words": verdict_words(out)}


def _signed(x: float) -> str:
    return f"{'−' if x < 0 else '+'}${abs(x):,.2f}"


def verdict_words(v: dict) -> str:
    """The judgment in a few sentences, as the owner is told it."""
    n, bets = v["trades"], v["bets"]
    counted = f"{n} trade{'' if n == 1 else 's'} in {bets} weekly bet{'' if bets == 1 else 's'}"
    if v["verdict"] == "too few to tell":
        return (f"The shares desk, judged once on {v['judged']}: too few trades to tell "
                f"({counted}). Nothing trades on it.")  # fmt: skip
    first, second = (_signed(h) for h in v["halves"])
    measured = (f"a bet made {_signed(v['per_bet'])} against holding SPY as long at random (the "
                f"cautious end {_signed(v['low'])}), {_signed(v['pnl'])} in all after costs "
                f"(first half {first}, second {second})")  # fmt: skip
    if v["verdict"] == "beats chance":
        return (f"The shares desk beat chance: over {counted}, {measured}. Judged once. Nothing "
                "trades on it: what comes next is your call.")  # fmt: skip
    return (f"The shares desk's verdict is unclear: over {counted}, {measured}. Judged once. "
            "Nothing trades on it.")  # fmt: skip


def desk_line(found: dict) -> str:
    """The shares desk in a sentence."""
    if found.get("verdict"):
        return verdict_words(found["verdict"])
    n, opened = found["closed"], found["open"]
    held = ""
    if opened:
        held = f" {len(opened)} open ({', '.join(sorted({b['rule'] for b in opened}))})."
    if not n:
        return f"The shares desk since {found['since']}: no trade closed yet.{held}"
    return (f"The shares desk since {found['since']}: {n} trade{'' if n == 1 else 's'} closed, "
            f"{_signed(found['pnl'])} after costs, in {found['bets']} weekly "
            f"bet{'' if found['bets'] == 1 else 's'}.{held}")  # fmt: skip


def load(data_dir: Path) -> dict | None:
    """The shares desk as last kept (None before it)."""
    path = data_dir / FILE
    try:
        found = json.loads(path.read_text()) if path.exists() else None
    except ValueError:
        return None
    return found if isinstance(found, dict) and "rules" in found else None


def load_verdict(data_dir: Path) -> dict | None:
    path = data_dir / VERDICT_FILE
    try:
        return json.loads(path.read_text()) if path.exists() else None
    except ValueError:
        return None


def evening(data_dir: Path, tell=None) -> str:
    """The evening step: the record kept, and the one judgment the first evening it's due (the
    owner told then). Returns the desk in a sentence."""
    found = record(data_dir)
    verdict = load_verdict(data_dir)
    if verdict is None and due(found):
        verdict = judge(found)
        path = data_dir / VERDICT_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(verdict, indent=1))  # kept before telling: never twice
        if tell is None:
            from spy0dte.notify import notify as tell
        tell("SPY bot: the shares desk", verdict_words(verdict))
    found["verdict"] = verdict
    path = data_dir / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1))
    return desk_line(found)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    found = load(args.data) or record(args.data)
    for r in found["rules"]:
        opened = f"; open since {r['open']['bought']['day']}" if r["open"] else ""
        print(f"{r['rule']}: {r['closed']} closed, {_signed(r['pnl'])}{opened}")
    print(desk_line(found))
    print("It only measures; nothing trades.")


if __name__ == "__main__":
    main()
