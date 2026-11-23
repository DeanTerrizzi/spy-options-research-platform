"""Selling premium (2026-11-07, The One, at the owner's asking: "let's focus on how we trade"):
SPY's monthly options sold 30-60 days out every trading day, the "insurance seller's" trade, at
ThetaData's end-of-day bid and ask (far_options.py's simulation). This picks one version on the
exploring years (2023-2024) for The One to check once on 2025 to 2026-11-04 and, only if it
passes, once on 2020-2022 (the COVID crash and the 2022 bear market).

Fixed before any of these versions was run (`VERSIONS`, 96):
- what's sold: put spreads under SPY, or iron condors (a put spread and a call spread);
- the sold option nearest 10, 16 or 30 delta (about a 10%, 16% or 30% chance of ending in the
  money); the bought one $5 or $10 further out;
- the expiration nearest 45 days away;
- bought back at half the credit kept, or not; 21 days before expiry, or not; once it costs
  twice the credit, or not; else held to expiry and settled at SPY's 4 PM price.
- one spread sold every trading day: about 30 are open at once, each its own small bet.

Fills: sold at the bid, bought at the ask (bought back the same way), marked at the midpoint
each day; tastytrade's fees, $1 to open either way. Each day's result is what the open
positions' midpoints moved, less what was paid beyond them and the fees.

Which one: the highest cautious end of its result by day (`low`, the bar raised for every idea
The One has tried and this one), among versions whose halves of the days both made money with
at least 100 spreads sold. It's then written down unchanged as The One's next idea.

What it ties up: the most the broker would hold at once (`far_options.margin_of`), and what
holding SPY with that much money would have made over the same days, are shown beside it.

    uv run python -m spy0dte.sell_search
"""

from __future__ import annotations

import argparse
import itertools
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from datetime import date, time
from multiprocessing import get_context
from pathlib import Path

from spy0dte import far_options as fo
from spy0dte import the_one

FILE = the_one.FOLDER / "sell-found.json"
VERSIONS = [
    fo.Sale(right=r, delta=d, width=w, days=45, soonest=30, latest=60, take=t, exit_days=x,
            stop=s)
    for r, d, w, t, x, s in itertools.product(
        ("P", "PC"), (0.10, 0.16, 0.30), (5.0, 10.0), (0.5, None), (21, None), (None, 2.0))
]  # fmt: skip


def measured(results: list[dict], tried: int, spy: dict[str, float] | None = None) -> dict:
    """A version's days added up: The One's judgment, and what it tied up against holding SPY
    with as much."""
    found = the_one.judged(results, tried)
    sold = sum(r.get("opened", 0) for r in results)
    peak = max((r["margin"] for r in results), default=0)
    found.update(sold=sold, most_tied_up=peak,
                 on_money=round(found["total"] / peak, 3) if peak else None)  # fmt: skip
    if spy and results:
        first, last = spy.get(results[0]["day"]), spy.get(results[-1]["day"])
        if first and last and peak:
            found["spy_with_as_much"] = round(peak * (last / first - 1), 2)
    return found


def spy_closes(data_dir: Path, days: list[str]) -> dict[str, float]:
    out = {}
    for day in days:
        price = the_one._spy(data_dir, date.fromisoformat(day)).get(time(16))
        if price:
            out[day] = price
    return out


def _one(job: tuple) -> dict:
    data_dir, i, first, last = job
    sale = VERSIONS[i]
    results = fo.run(data_dir, sale, first, last)
    return {"version": i, "sale": asdict(sale), "results": results}


def search(data_dir: Path, log=print, processes: int = 6) -> dict:
    first, last = the_one.EXPLORE
    tried = the_one.TRIED + 1
    jobs = [(data_dir, i, first, last) for i in range(len(VERSIONS))]
    rows, spy = [], None
    with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
        for n, done in enumerate(pool.map(_one, jobs), 1):
            if spy is None:
                spy = spy_closes(data_dir, [r["day"] for r in done["results"]])
            rows.append({"version": done["version"], "sale": done["sale"],
                         "judged": measured(done["results"], tried, spy)})  # fmt: skip
            if n % 12 == 0:
                log(f"{n} of {len(VERSIONS)} versions run.")
    eligible = [r for r in rows if min(r["judged"]["halves"]) > 0
                and r["judged"]["sold"] >= the_one.MIN_TRADES]  # fmt: skip
    eligible.sort(key=lambda r: -r["judged"]["low"])
    rows.sort(key=lambda r: -r["judged"]["low"])
    kept = {"first": str(first), "last": str(last), "versions": len(VERSIONS), "tried": tried,
            "made_money": sum(r["judged"]["total"] > 0 for r in rows),
            "chosen": eligible[0] if eligible else None, "all": rows}  # fmt: skip
    path = data_dir / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(kept, indent=1))
    return kept


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    kept = search(args.data, log=lambda s: print(s, flush=True))
    print(f"{kept['made_money']} of {kept['versions']} versions made money.")
    for r in kept["all"][:15]:
        j = r["judged"]
        print(
            json.dumps(r["sale"]),
            j["total"],
            j["per_day"],
            j["low"],
            j["halves"],
            j["max_drawdown"],
            j["most_tied_up"],
            j.get("spy_with_as_much"),
        )


if __name__ == "__main__":
    main()
