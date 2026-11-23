"""The machine learning's live opinions, set against what the trades did.

In shadow mode the model gives its opinion on every live entry (`ml.ShadowFilter`, saved in
data/ml/shadow/) and blocks none. Those opinions are the one test it can't have seen: each
came from the model as trained the night before, about an entry as it happened. Joined
here with the paper trade that followed (`pairs`), they answer two questions, for each
recipe (`ml.RECIPE`) apart:

- Do its chances mean what they say? Its trades grouped by the chance it gave them, against
  how often they won, and a score against simply saying the overall rate for every trade
  (`skill`: above 0, its chances told something; at or below 0, nothing).
- Does it pick better than chance? Each day, the trades it would have taken against as many
  of that day's trades picked at random, judged by day as the walk-forward test is (the
  report card's cautious end), with the bar raised for every recipe tried (`ml.TRIED`).

A day the live bot's candles came late (`quality.late_candles`) is left out: its opinions
were given on old prices. The nightly run keeps the result in data/ml/opinions.json for the
app. It only measures: nothing here changes a trade.

    uv run python -m spy0dte.opinions
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from spy0dte.models import ET

OPINIONS_FILE = Path("ml") / "opinions.json"
MATCH_BEFORE = timedelta(minutes=3)  # an opinion comes before its entry order fills
MATCH_AFTER = timedelta(seconds=10)  # ...stamped with the market's time, a moment off


def shadow_days(data_dir: Path) -> list[date]:
    from spy0dte.ml import SHADOW_DIR

    days = []
    for path in sorted((data_dir / SHADOW_DIR).glob("*.csv")):
        try:
            days.append(date.fromisoformat(path.stem))
        except ValueError:
            continue
    return days


def pairs(data_dir: Path, day: date) -> tuple[list[dict], int]:
    """Each of `day`'s live trades with the opinion given on its entry, oldest first, and
    how many opinions were given in all (an entry that never filled has one, and no trade).
    Each opinion goes with one trade at most: the latest given before it, within minutes."""
    from spy0dte.ml import load_shadow
    from spy0dte.report import day_result, strategy_logs

    said = load_shadow(data_dir, day)
    by_strategy: dict[str, list[dict]] = {}
    for o in sorted(said, key=lambda o: o["ts"]):
        by_strategy.setdefault(o["strategy"], []).append(o)
    rows = []
    for name, fills in strategy_logs(data_dir).items():
        if name not in by_strategy or not fills.path(day).exists():
            continue
        given, used = by_strategy[name], set()
        for trade in sorted(day_result(fills, day).trades, key=lambda t: t.opened):
            since, until = trade.opened - MATCH_BEFORE, trade.opened + MATCH_AFTER
            near = [i for i, o in enumerate(given) if i not in used and since <= o["ts"] <= until]
            if not near:
                continue
            used.add(near[-1])
            o = given[near[-1]]
            rows.append(
                {"time": trade.opened, "strategy": name, "symbol": trade.symbol,
                 "take": o["take"], "win_chance": o["win_chance"], "expected": o["expected"],
                 "recipe": o["recipe"], "pnl": round(trade.pnl, 2)}
            )  # fmt: skip
    rows.sort(key=lambda r: r["time"])
    return rows, len(said)


def _totals(pnls: list[float]) -> dict:
    return {"trades": len(pnls), "wins": sum(p > 0 for p in pnls), "pnl": round(sum(pnls), 2)}


def _money(x: float) -> str:
    return f"{'−' if x < 0 else '+'}${abs(x):,.2f}"


STEPS_ASIDE_FROM = 3  # the first recipe whose model steps aside until it beats the average


def judged(recipe: int, by_day: dict[date, list[dict]], tried: int) -> dict:
    """One recipe's live opinions, over the days it gave them, judged both ways."""
    from spy0dte.ml import TRUST_DAYS, TRUST_TRADES, chance_check
    from spy0dte.report_card import CONFIDENCE, low_end

    days = {d: rows for d, rows in sorted(by_day.items()) if rows}
    every = [r for rows in days.values() for r in rows]
    n = len(every)
    chances = chance_check((r["win_chance"], r["pnl"]) for r in every)
    given = {round(r["win_chance"], 3) for r in every}
    per_day = []
    for d, rows in days.items():
        taken = [r["pnl"] for r in rows if r["take"]]
        chance = sum(r["pnl"] for r in rows) * len(taken) / len(rows)
        per_day.append(
            {"day": str(d), "trades": len(rows), "taken": len(taken), "pnl": round(sum(taken), 2),
             "chance": round(chance, 2), "edge": round(sum(taken) - chance, 2)}
        )  # fmt: skip
    edges = [x["edge"] for x in per_day]
    low = low_end(edges, 1 - (1 - CONFIDENCE) / tried)
    trusted = len(days) >= TRUST_DAYS and n >= TRUST_TRADES
    found = {
        "recipe": recipe,
        "days": len(days),
        "first": str(min(days)) if days else None,
        "last": str(max(days)) if days else None,
        "trades": n,
        "wins": sum(r["pnl"] > 0 for r in every),
        "rate": chances["rate"],
        "skill": chances["skill"],
        "bands": chances["bands"],
        "one_chance": next(iter(given)) if len(given) == 1 else None,  # the same for every trade
        "taken": _totals([r["pnl"] for r in every if r["take"]]),
        "skipped": _totals([r["pnl"] for r in every if not r["take"]]),
        "chance": round(sum(x["chance"] for x in per_day), 2),
        "edge": round(sum(edges), 2),
        "edge_low": None if low is None else round(low, 2),  # a day's, at its cautious end
        "better_days": sum(e > 0 for e in edges),
        "worse_days": sum(e < 0 for e in edges),
        "per_day": per_day,
        "trusted": trusted,
        "helps": trusted and low is not None and low > 0,
    }
    found["verdict"] = verdict(found)
    return found


def verdict(j: dict) -> str:
    """One recipe's live record in a few sentences, for the app and the evening run."""
    if not j["trades"]:
        return "No live trades with its opinion yet."
    days = f"{j['days']} live day{'' if j['days'] == 1 else 's'}"
    stood_aside = j["recipe"] >= STEPS_ASIDE_FROM and j["trades"] > 1 and not j["skipped"]["trades"]
    if stood_aside and j.get("one_chance") is not None:
        return (f"Over {days} it gave all {j['trades']} trades the same chance "
                f"({round(j['one_chance'] * 100)}%) and would have let every one through "
                f"({_money(j['taken']['pnl'])}), as it does while its model hasn't beaten the "
                f"plain average: nothing to judge yet. {round(j['rate'] * 100)}% of them "
                "won.")  # fmt: skip
    picks = (
        f"its picks made {_money(j['taken']['pnl'])}, and as many trades picked at random "
        f"would have made {_money(j['chance'])} on average"
    )
    if not j["trusted"]:
        picks = f"Too early to judge its picks ({days} so far): {picks}."
    elif j["helps"]:
        picks = (
            f"Over {days} {picks}: {_money(j['edge'])} better, on {j['better_days']} of the "
            "days, which is more than luck would explain."
        )
    else:
        picks = (
            f"Over {days} {picks}. A difference of {_money(j['edge'])} could be luck: live, it "
            "hasn't shown it picks better than chance."
        )
    rate = round(j["rate"] * 100)
    high, low = j["bands"][-1], j["bands"][0]
    said = []
    if high["trades"]:
        said.append(f"of the trades it gave over {round(high['from'] * 100)}%, "
                    f"{round(high['won'] * 100)}% won")  # fmt: skip
    if low["trades"]:
        said.append(f"of those it gave under {round(low['to'] * 100)}%, "
                    f"{round(low['won'] * 100)}% won")  # fmt: skip
    if j["skill"] is None or j["skill"] <= 0:
        sense = f"its chances told nothing that saying {rate}% for every trade wouldn't have"
    elif j["skill"] < 0.05:
        sense = f"its chances were barely better than saying {rate}% for every trade"
    else:
        sense = f"its chances were better than saying {rate}% for every trade"
    chances = f"Overall {rate}% of its trades won{''.join(f'; {x}' for x in said)}: {sense}."
    return f"{picks} {chances[0].upper()}{chances[1:]}"


def summary(data_dir: Path, days: list[date] | None = None) -> dict:
    """Every recipe's live record, judged apart, the current recipe's first."""
    from spy0dte.ml import RECIPE, TRIED
    from spy0dte.quality import late_candles

    by_recipe: dict[int, dict[date, list[dict]]] = {}
    given, left_out = 0, []
    for day in shadow_days(data_dir) if days is None else days:
        if late_candles(data_dir, day):
            left_out.append(str(day))
            continue
        rows, said = pairs(data_dir, day)
        given += said
        for r in rows:
            by_recipe.setdefault(r["recipe"], {}).setdefault(day, []).append(r)
    recipes = sorted(by_recipe, key=lambda k: (k != RECIPE, -k))
    return {
        "updated_at": datetime.now(UTC).isoformat(),
        "recipe": RECIPE,
        "tried": TRIED,
        "opinions": given,
        "left_out": left_out,  # days the live bot's candles came late: opinions on old prices
        "recipes": [judged(k, by_recipe[k], TRIED) for k in recipes],
    }


def headline(found: dict) -> str:
    if not found["recipes"]:
        return "The model's live opinions: none yet."
    j = found["recipes"][0]
    return f"The model's live opinions (recipe {j['recipe']}): {j['verdict']}"


def update(data_dir: Path, log=print) -> dict:
    """The nightly step: judge every live opinion so far, and keep the result for the app."""
    found = summary(data_dir)
    path = data_dir / OPINIONS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1))
    log(headline(found))
    return found


def load(data_dir: Path) -> dict | None:
    path = data_dir / OPINIONS_FILE
    try:
        return json.loads(path.read_text()) if path.exists() else None
    except ValueError:
        return None


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Judge the machine learning's live opinions against what the trades did."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    found = update(args.data, log=lambda _: None)
    print(f"{found['opinions']:,} live opinions saved; recipe {found['recipe']} of "
          f"{found['tried']} tried.\n")  # fmt: skip
    for j in found["recipes"]:
        print(f"Recipe {j['recipe']}, {j['first']} to {j['last']}:")
        print(f"  {j['verdict']}")
        print("  What it said, against how often they won:")
        for b in j["bands"]:
            if b["trades"]:
                print(f"    {b['from']:>4.0%}-{b['to']:<4.0%} {b['trades']:>6,} trades  said "
                      f"{b['said']:>4.0%}  won {b['won']:>4.0%}  {_money(b['per_trade']):>9} a "
                      "trade")  # fmt: skip
        print(f"  Skill against saying the average every time: {j['skill']} (0 is none)\n")
    print(f"As of {datetime.now(ET):%a %-d %b, %-I:%M %p}. It only measures; no trade changes.")


if __name__ == "__main__":
    main()
