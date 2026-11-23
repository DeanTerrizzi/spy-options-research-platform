"""The overlap map: how many separate ideas the strategies really are.

Over a hundred strategies trade, but many read the same candles the same way and end up in
the same trade: on one early day a dozen bought the same call in the same minute. That
matters twice. Their paper results add up to more than one account could make (portfolio.py
deals with that), and each near-copy is one more thing tried, which raises the bar every
strategy must clear to stand out from luck without adding a new idea.

So each strategy's backtested trades (the scoreboard's records) are set against every other
strategy's:

- Two trades are the same trade when they face the same way on the same day (both calls,
  both puts, or the same kind of spread) and are held together for at least half of the
  shorter one.
- Two strategies are `alike` by the share of their trades that had such a counterpart in
  the other: 0 if they're never in a trade together, 1 if always.
- Strategies are grouped while the groups are alike enough on average (`ALIKE`), so a chain
  of loosely related ones doesn't become one group. Each group is one idea. The member that
  `stands_for` it is the one most like the rest, chosen without looking at what any of them
  made: picking a group's best performer would be picking by luck.

It only measures: nothing is pruned and no grade changes. It says which strategies there's
no point keeping more than one of, for when the list is next gone through.

    uv run spy0dte-overlap
"""

from __future__ import annotations

import argparse
import hashlib
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

from spy0dte.models import ET

OVERLAP_FILE = "overlap.json"
MIN_TRADES = 10  # backtested trades before a strategy can be placed
ALIKE = 0.5  # groups merge while their strategies share this much of their trades on average
TOGETHER = 0.5  # of the shorter trade: held together at least this long, two trades are one
ASSUMED_HOLD = timedelta(minutes=10)  # for a trade saved without its close (as portfolio.py)
PAIRS = 12  # the most alike pairs, listed
NEAR = 0.3  # sharing this much of their trades, two strategies are worth naming to each other
NEIGHBORS = 5  # ...the nearest few, on a strategy's own page


def side(symbol: str) -> str:
    """Which way a trade faces: "C" or "P" for one option, and the legs' kinds in order for
    a spread ("PP" a put spread, "PPCC" an iron condor). The bot's spreads are all sold, so
    the same legs mean the same view."""
    return "".join(leg[-9] for leg in symbol.split("/") if len(leg) >= 15)


def together(a: tuple[float, float], b: tuple[float, float]) -> bool:
    """Whether two holding periods (start, end, in seconds) overlap for at least `TOGETHER`
    of the shorter one. A trade over in an instant counts if it falls inside the other."""
    shared = min(a[1], b[1]) - max(a[0], b[0])
    return shared >= 0 and shared >= TOGETHER * min(a[1] - a[0], b[1] - b[0])


def shared_trades(records: list) -> tuple[Counter, dict[str, Counter]]:
    """How many trades each strategy made, and for each pair (A, B) how many of A's trades
    had a counterpart in B: the same way round on the same day, held together."""
    made: Counter = Counter()
    by: dict[tuple, list] = defaultdict(list)
    for r in records:
        if r.opened is None or not r.symbol:
            continue
        made[r.strategy] += 1
        closed = r.closed or r.opened + ASSUMED_HOLD
        by[(r.day, side(r.symbol))].append(((r.opened.timestamp(), closed.timestamp()), r.strategy))
    shared: dict[str, Counter] = defaultdict(Counter)
    for trades in by.values():
        trades.sort(key=lambda t: t[0][0])
        for i, (held, name) in enumerate(trades):
            met = set()
            for j in range(i - 1, -1, -1):  # those opened before it (any may still be open)
                other, theirs = trades[j]
                if theirs != name and together(held, other):
                    met.add(theirs)
            for other, theirs in trades[i + 1 :]:
                if other[0] > held[1]:
                    break  # opened after this one closed, as do all the later ones
                if theirs != name and together(held, other):
                    met.add(theirs)
            for theirs in met:
                shared[name][theirs] += 1
    return made, shared


def alike(a: str, b: str, made: Counter, shared: dict[str, Counter]) -> float:
    """The share of the two strategies' trades that had a counterpart in the other."""
    total = made[a] + made[b]
    return (shared[a][b] + shared[b][a]) / total if total else 0.0


def groups_of(names: list[str], made: Counter, shared: dict[str, Counter]) -> list[list[str]]:
    """The strategies in groups of look-alikes (average linkage: two groups join while
    their strategies are `ALIKE` on average). Each group's first member stands for it: the
    one most like the rest. Largest group first; a strategy like no other is a group of one."""
    if len(names) < 2:
        return [[n] for n in names]
    from scipy.cluster.hierarchy import fcluster, linkage

    far = [1 - alike(a, b, made, shared) for i, a in enumerate(names) for b in names[i + 1 :]]
    labels = fcluster(linkage(far, "average"), 1 - ALIKE, "distance")
    found: dict[int, list[str]] = defaultdict(list)
    for name, label in zip(names, labels, strict=True):
        found[int(label)].append(name)

    def likeness(name: str, members: list[str]) -> float:
        return sum(alike(name, m, made, shared) for m in members if m != name)

    out = [sorted(g, key=lambda n, g=g: (-likeness(n, g), -made[n], n)) for g in found.values()]
    return sorted(out, key=lambda g: (-len(g), g[0]))


def _minute(r) -> tuple:
    return (r.day, r.symbol, r.opened.astimezone(ET).strftime("%H:%M"))


def summary(records: list) -> dict:
    """The map, for the app: the totals, the groups of look-alikes, the strategies that
    stand alone, and the pairs most alike."""
    records = [r for r in records if r.opened is not None and r.symbol]
    made, shared = shared_trades(records)
    placed = sorted(n for n in made if made[n] >= MIN_TRADES)
    found = groups_of(placed, made, shared)
    bets = Counter(_minute(r) for r in records)
    piled: dict[tuple, set] = defaultdict(set)
    for r in records:
        piled[_minute(r)].add(r.strategy)
    biggest = max(piled.items(), key=lambda kv: (len(kv[1]), kv[0]), default=None)
    pnl: Counter = Counter()
    for r in records:
        pnl[r.strategy] += r.pnl
    groups = []
    for members in (g for g in found if len(g) > 1):
        inside = [
            alike(a, b, made, shared) for i, a in enumerate(members) for b in members[i + 1 :]
        ]
        among = set(members)
        theirs = [r for r in records if r.strategy in among]
        groups.append(
            {
                "stands_for": members[0],
                "members": members,
                "alike": round(sum(inside) / len(inside), 3),
                "trades": len(theirs),
                "different": len({_minute(r) for r in theirs}),
                "pnl": round(sum(pnl[m] for m in members), 2),
            }
        )
    every = sorted(
        ((alike(a, b, made, shared), a, b) for i, a in enumerate(placed) for b in placed[i + 1 :]),
        reverse=True,
    )
    pairs = every[:PAIRS]
    near: dict[str, list[dict]] = {}  # each strategy's nearest look-alikes, the most alike first
    for x, a, b in every:
        if x < NEAR:
            break
        for one, other in ((a, b), (b, a)):
            if len(near.setdefault(one, [])) < NEIGHBORS:
                near[one].append({"name": other, "alike": round(x, 3)})
    days = sorted({r.day for r in records})
    s = {
        "days": len(days),
        "first": str(days[0]) if days else None,
        "last": str(days[-1]) if days else None,
        "trades": len(records),
        "different": len(bets),
        "strategies": len(made),
        "placed": len(placed),
        "ideas": len(found),
        "groups": groups,
        "alone": sorted(g[0] for g in found if len(g) == 1),
        "thin": sorted(n for n in made if made[n] < MIN_TRADES),
        "biggest": None,
        "pairs": [{"a": a, "b": b, "alike": round(x, 3)} for x, a, b in pairs if x > 0],
        "near": near,
        "min_trades": MIN_TRADES,
        "alike": ALIKE,
    }
    if biggest and len(biggest[1]) > 1:
        (day, symbol, minute), names = biggest
        s["biggest"] = {"day": str(day), "time": minute, "symbol": symbol, "strategies": len(names)}
    s["verdict"] = verdict(s)
    return s


def verdict(s: dict) -> str:
    """The map in a few sentences."""
    if not s["trades"]:
        return "No backtested trades yet: they're saved after the close."
    same = (
        f"The {s['strategies']} strategies that traded made {s['trades']:,} backtested trades, "
        f"but only {s['different']:,} different ones (the same option bought in the same minute "
        "counts once)."
    )
    if s["placed"] < 2:
        return f"{same} Too few have {s['min_trades']} trades yet to say which are alike."
    grouped = sum(len(g["members"]) for g in s["groups"])
    groups = f"{len(s['groups'])} group{'' if len(s['groups']) == 1 else 's'}"
    ideas = (
        f" The {s['placed']} with enough trades to place are about {s['ideas']} separate "
        f"ideas: {groups} of look-alikes ({grouped} strategies) and {len(s['alone'])} that "
        f"stand{'s' if len(s['alone']) == 1 else ''} alone."
    )
    piled = ""
    if s["biggest"]:
        b = s["biggest"]
        piled = f" The biggest pile-up: {b['strategies']} strategies in one trade."
    return same + ideas + piled


# --- kept, for the app ---


def _stamp(data_dir: Path) -> str:
    """What the map is made from: the records there are, for the current trading code, and
    this file."""
    from spy0dte.ml import RECORDS_DIR
    from spy0dte.scoreboard import code_version

    digest = hashlib.sha256(code_version().encode())
    digest.update(Path(__file__).read_bytes())
    for f in sorted((data_dir / RECORDS_DIR).glob("*.json")):
        digest.update(f"{f.name}:{f.stat().st_mtime_ns}:{f.stat().st_size}".encode())
    return digest.hexdigest()[:16]


def update(data_dir: Path, log=print) -> dict:
    """Work the map out from every recorded day's backtested trades and keep it (the nightly
    run does, after the scoring). Returns it."""
    from spy0dte.conditions import load_all
    from spy0dte.history import keep

    s = summary(load_all(data_dir))
    keep(data_dir / OVERLAP_FILE, _stamp(data_dir), s)
    log(s["verdict"])
    return s


def load(data_dir: Path) -> dict | None:
    """The kept map, if it's of the records there are now."""
    from spy0dte.history import kept

    return kept(data_dir / OVERLAP_FILE, _stamp(data_dir))


_worked: dict[str, dict] = {}


def current(data_dir: Path) -> dict:
    """The map of the records there are now, for the app: the kept one, or (the records
    changed since the nightly run kept it) worked out once and remembered while this program
    runs. Nothing is saved here."""
    from spy0dte.conditions import load_all

    found = load(data_dir)
    if found is None:
        stamp = f"{data_dir}:{_stamp(data_dir)}"
        if stamp not in _worked:
            _worked.clear()
            _worked[stamp] = summary(load_all(data_dir))
        found = _worked[stamp]
    return found


def format_report(s: dict) -> str:
    out = [s["verdict"], ""]
    for g in s["groups"]:
        rest = ", ".join(g["members"][1:])
        out.append(
            f"  {g['stands_for']}  +{len(g['members']) - 1}: {rest}\n"
            f"      {g['alike']:.0%} of their trades in common; {g['trades']:,} trades, "
            f"{g['different']:,} different"
        )
    if s["alone"]:
        out.append(f"\nAlone: {', '.join(s['alone'])}")
    if s["thin"]:
        few = f"fewer than {s['min_trades']} trades"
        out.append(f"\nNot placed ({few}): {', '.join(s['thin'])}")
    if s["pairs"]:
        out.append("\nMost alike:")
        out += [f"  {p['alike']:>4.0%}  {p['a']}  and  {p['b']}" for p in s["pairs"]]
    return "\n".join(out)


def main() -> None:
    from spy0dte.conditions import load_all

    parser = argparse.ArgumentParser(description="How many separate ideas are the strategies?")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    print(format_report(summary(load_all(args.data))))


if __name__ == "__main__":
    main()
