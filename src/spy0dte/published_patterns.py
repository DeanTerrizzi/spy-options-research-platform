"""Which published stock patterns still work? (docs/PUBLISHED-PATTERNS.md, its plan written first;
2026-12-22, the owner: "extensive research on this bot ... possibly find an edge"). 212 patterns,
rebuilt from their papers by Chen and Zimmermann ("Open Source Cross-Sectional Asset Pricing",
their October 2026 release), each judged on the months after its paper came out, in companies big
enough to trade. Returns are before costs. It only measures: nothing here trades.

    uv run python -m spy0dte.published_patterns --fetch   # about 40 MB, no account needed
    uv run python -m spy0dte.published_patterns --run
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import statistics
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from spy0dte.models import ET

FOLDER = Path("research") / "published-patterns"
RELEASE = "https://huggingface.co/datasets/OpenSourceAP/CrossSection/resolve/Data-Release-2026.10"
LIST = "SignalDoc.csv"
PUBLISHED, BIGGER, BY_SIZE = "as published", "bigger stocks", "by size"
FILES = {
    PUBLISHED: "Portfolios/Full%20Sets%20OP/PredictorLSretWide.parquet",
    BIGGER: "Portfolios/Full%20Sets%20Alt/PredictorAltPorts_LiqScreen_ME_gt_NYSE20pct.parquet",
    BY_SIZE: "Portfolios/Full%20Sets%20Alt/PredictorAltPorts_LiqScreen_VWforce.parquet",
}
KEPT = {LIST: LIST, **{v: f"{v.replace(' ', '-')}.parquet" for v in FILES}}

NAMED = "DivSeason"  # dividend months, named before any return was looked at
SHARE = 0.025  # of the bar, for the one named and for all the others together
LEAST = 60  # months after publication
RECENT = date(2016, 1, 1)
# What this project has for ten thousand stocks: their prices, volumes and dividends.
FROM_PRICES = ("Price", "Trading")
DIVIDENDS = ("DivSeason", "DivInit", "DivOmit", "DivYieldST", "DivYieldAnn")


@dataclass(frozen=True)
class Pattern:
    name: str
    title: str
    authors: str
    year: int  # the paper came out
    sample: tuple[int, int]  # its own first and last years
    made_of: str
    every: int  # months between the times it's made again

    @property
    def rebuildable(self) -> bool:
        return self.made_of in FROM_PRICES or self.name in DIVIDENDS


def patterns(text: str) -> list[Pattern]:
    """The patterns in the dataset's own list (its other rows are ones no paper called useful)."""
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        if r["Cat.Signal"] == "Predictor":
            out.append(Pattern(r["Acronym"], r["LongDescription"], r["Authors"], int(r["Year"]),
                               (int(r["SampleStartYear"]), int(r["SampleEndYear"])), r["Cat.Data"],
                               int(float(r["Portfolio Period"] or 1))))  # fmt: skip
    return out


# --- the data ---


def _download(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url), timeout=300) as r:
        return r.read()


def _path(data_dir: Path, name: str) -> Path:
    return data_dir / FOLDER / name


def fetch(data_dir: Path, get: Callable[[str], bytes] = _download, log=print) -> None:
    for name, kept in KEPT.items():
        path = _path(data_dir, kept)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(get(f"{RELEASE}/{FILES.get(name, name)}"))
            log(f"  {kept}: {path.stat().st_size / 1e6:.1f} MB")


def load(data_dir: Path, version: str) -> dict[str, dict[date, float]]:
    """{pattern: {month's end: the long side's return less the short side's, percent}}."""
    import pandas as pd

    table = pd.read_parquet(_path(data_dir, KEPT[version]))
    if "signalname" in table.columns:
        table = table[table["port"] == "LS"].pivot(index="date", columns="signalname", values="ret")
    else:
        table = table.set_index("date")
    out = {}
    for name in table.columns:
        kept = table[name].dropna()
        out[str(name)] = {pd.Timestamp(d).date(): float(v) for d, v in kept.items()}
    return out


# --- judging ---


def after(months: dict[date, float], year: int) -> list[float]:
    """A pattern's months from January of the year after its paper came out, in order."""
    return [months[d] for d in sorted(months) if d.year > year]


def told(values: list[float]) -> dict:
    """The average month, how many standard errors it is from nothing, and each half's average."""
    mean, half = statistics.fmean(values), len(values) // 2
    se = statistics.stdev(values) / math.sqrt(len(values))
    return {
        "months": len(values),
        "mean": round(mean, 3),
        "t": round(mean / se, 2),
        "halves": [round(statistics.fmean(v), 3) for v in (values[:half], values[half:])],
        "sharpe": round(mean / statistics.stdev(values) * math.sqrt(12), 2),
    }


def bar(share: float) -> float:
    """How many standard errors an average must be from nothing for one-sided `share`."""
    return statistics.NormalDist().inv_cdf(1 - share)


def survives(bigger: dict, by_size: dict, z: float) -> bool:
    """The plan's three conditions: beyond luck at its bar in the bigger stocks, both halves up
    there, and up beyond one-sided 0.05 by size."""
    return bigger["t"] > z and min(bigger["halves"]) > 0 and by_size["t"] > bar(0.05)


def run(data_dir: Path) -> dict:
    found = patterns(_path(data_dir, KEPT[LIST]).read_text(encoding="utf-8", errors="replace"))
    months = {v: load(data_dir, v) for v in FILES}
    rows, left_out = [], []
    for p in found:
        since = {v: after(months[v].get(p.name, {}), p.year) for v in FILES}
        if min(len(v) for v in since.values()) < LEAST:
            left_out.append(p.name)
            continue
        row = {"name": p.name, "title": p.title, "authors": p.authors, "year": p.year,
               "made of": p.made_of, "every": p.every, "rebuildable": p.rebuildable,
               "until": str(max(months[BIGGER][p.name]))}  # fmt: skip
        for v in FILES:
            own = [m for d, m in months[v][p.name].items() if p.sample[0] <= d.year <= p.sample[1]]
            late = [m for d, m in sorted(months[v][p.name].items()) if d >= max(
                RECENT, date(p.year + 1, 1, 1))]  # fmt: skip
            row[v] = told(since[v]) | {
                "in its paper's years": round(statistics.fmean(own), 3) if own else None,
                "since 2016": told(late) if len(late) >= LEAST else None,
            }
        rows.append(row)
    # Shared by every other pattern looked at, those with too few months to judge included.
    shared = bar(SHARE / max(1, len(found) - 1))
    for r in rows:
        z = bar(SHARE) if r["name"] == NAMED else shared
        r["bar"] = round(z, 2)
        r["survives"] = survives(r[BIGGER], r[BY_SIZE], z)
        r["passes the shared bar"] = survives(r[BIGGER], r[BY_SIZE], shared)
    rows.sort(key=lambda r: -r[BIGGER]["t"])
    return {
        "run": str(datetime.now(ET).date()),
        "judged": len(rows),
        "too few months": left_out,
        "end before December 2025": {r["name"]: r["until"] for r in rows if r["until"] < "2025-12"},
        "survivors": [r["name"] for r in rows if r["survives"]],
        "typical": {v: _typical(rows, v) for v in FILES},
        "patterns": rows,
    }


def _typical(rows: list[dict], version: str) -> dict:
    """The middle pattern, in its paper's years and since."""
    then = [r[version]["in its paper's years"] for r in rows]
    late = [r[version]["since 2016"]["mean"] for r in rows if r[version]["since 2016"]]
    return {
        "in its paper's years": round(statistics.median(v for v in then if v is not None), 3),
        "after publication": round(statistics.median(r[version]["mean"] for r in rows), 3),
        "since 2016": round(statistics.median(late), 3) if late else None,
        "up after publication": sum(r[version]["mean"] > 0 for r in rows),
        "t over 2": sum(r[version]["t"] > 2 for r in rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    if args.fetch:
        fetch(args.data)
    if args.run:
        result = _path(args.data, "result.json")
        if result.exists():
            raise SystemExit(f"Already run: it runs once ({result}).")
        found = run(args.data)
        result.write_text(json.dumps(found, indent=1))
        print(json.dumps({k: v for k, v in found.items() if k != "patterns"}, indent=1))


if __name__ == "__main__":
    main()
