"""Which published patterns still work (docs/PUBLISHED-PATTERNS.md): the list, the months judged,
the bar and the one run."""

import json
import random
from datetime import date

import pandas as pd
import pytest

from spy0dte import published_patterns as pp

HEADER = ("Acronym,Cat.Signal,Authors,Year,LongDescription,Cat.Data,SampleStartYear,SampleEndYear,"
          "Portfolio Period\n")  # fmt: skip


def _list(*names: str, year: int = 2010) -> str:
    return HEADER + "".join(f"{n},Predictor,Someone,{year},A pattern,Price,1990,2005,1.0\n"
                            for n in names)  # fmt: skip


def _ends(first: int, last: int) -> list[date]:
    return [d.date() for d in pd.date_range(f"{first}-01-31", f"{last}-12-31", freq="ME")]


def _save(tmp_path, text: str, series: dict[str, dict[str, list[float]]], days: list[date]):
    """The dataset's files as it lays them out: one wide, two with a row for each portfolio."""
    folder = tmp_path / pp.FOLDER
    folder.mkdir(parents=True)
    (folder / pp.LIST).write_text(text)
    for version, kept in pp.KEPT.items():
        if version == pp.LIST:
            continue
        if version == pp.PUBLISHED:
            table = pd.DataFrame({"date": days} | series[version])
        else:
            table = pd.concat([pd.DataFrame({"signalname": n, "port": port, "date": days, "ret": r})
                               for n, v in series[version].items()
                               for port, r in (("LS", v), ("01", [99.0] * len(v)))])  # fmt: skip
        table.to_parquet(folder / kept)


def test_the_list_keeps_only_what_its_papers_found():
    text = HEADER + ("Mom12m,Predictor,Jegadeesh and Titman,1993,Momentum,Price,1964,1989,3.0\n"
                     "BM,Predictor,Stattman,1980,Value,Accounting,1964,1979,12.0\n"
                     "DivSeason,Predictor,Hartzmark,2013,Dividend months,Event,1927,2011,1.0\n"
                     "Dud,Placebo,Nobody,2000,Nothing,Price,1990,1999,\n")  # fmt: skip
    got = pp.patterns(text)
    assert [(p.name, p.year, p.sample, p.every, p.rebuildable) for p in got] == [
        ("Mom12m", 1993, (1964, 1989), 3, True),
        ("BM", 1980, (1964, 1979), 12, False),
        ("DivSeason", 2013, (1927, 2011), 1, True),
    ]


def test_only_months_after_the_paper_count():
    months = {d: float(d.year) for d in reversed(_ends(2009, 2012))}
    assert pp.after(months, 2010) == [2011.0] * 12 + [2012.0] * 12


def test_the_bar_is_split_between_the_one_named_and_the_rest():
    assert pp.bar(0.025) == pytest.approx(1.96, abs=0.001)
    assert pp.bar(0.025 / 211) == pytest.approx(3.68, abs=0.01)


@pytest.mark.parametrize(
    ("bigger", "by_size", "want"),
    [
        ({"t": 3.8, "halves": [0.5, 0.1]}, {"t": 1.7}, True),
        ({"t": 3.6, "halves": [0.5, 0.1]}, {"t": 1.7}, False),  # not beyond luck
        ({"t": 3.8, "halves": [0.9, -0.1]}, {"t": 1.7}, False),  # gone in the second half
        ({"t": 3.8, "halves": [0.5, 0.1]}, {"t": 1.6}, False),  # only in the smaller ones
    ],
)
def test_a_survivor_meets_all_three_conditions(bigger, by_size, want):
    assert pp.survives(bigger, by_size, 3.68) is want


def test_the_run_judges_the_months_since_each_paper(tmp_path):
    days, rng = _ends(1990, 2025), random.Random(3)
    noise = [rng.gauss(0, 1) for _ in days]
    steady = [0.5 + e for e in noise]  # goes on
    faded = [(2.0 if d.year <= 2010 else 0.0) + e for d, e in zip(days, noise, strict=True)]
    names = {pp.NAMED: steady, "Faded": faded, "Small": steady}
    big = names | {"Small": noise}
    _save(tmp_path, _list(*names), {pp.PUBLISHED: names, pp.BIGGER: big, pp.BY_SIZE: big}, days)
    found = pp.run(tmp_path)
    rows = {r["name"]: r for r in found["patterns"]}
    assert found["survivors"] == [pp.NAMED] and found["judged"] == 3
    assert rows[pp.NAMED][pp.BIGGER]["months"] == 15 * 12
    assert rows["Faded"][pp.BIGGER]["in its paper's years"] > 1.5
    assert abs(rows["Faded"][pp.BIGGER]["mean"]) < 0.3 and not rows["Faded"]["survives"]
    assert rows["Small"][pp.PUBLISHED]["t"] > 3 and not rows["Small"]["survives"]
    # The one named has half of the bar to itself; the other two share the other half.
    assert rows[pp.NAMED]["bar"] == round(pp.bar(0.025), 2)
    assert rows["Faded"]["bar"] == round(pp.bar(0.0125), 2)
    assert rows[pp.NAMED]["passes the shared bar"]
    assert rows["Faded"]["until"] == "2025-12-31" and found["end before December 2025"] == {}


def test_a_pattern_with_too_few_months_isnt_judged(tmp_path):
    days = _ends(1990, 2014)
    rng = random.Random(1)
    v = {n: [rng.gauss(0.5, 1) for _ in days] for n in (pp.NAMED, "Late")}
    text = _list(pp.NAMED, year=2005) + _list("Late", year=2012).removeprefix(HEADER)
    _save(tmp_path, text, dict.fromkeys(pp.FILES, v), days)
    found = pp.run(tmp_path)
    assert found["too few months"] == ["Late"] and found["judged"] == 1
    assert found["end before December 2025"] == {pp.NAMED: "2014-12-31"}


def test_a_pattern_too_short_to_judge_still_counts_against_the_bar(tmp_path):
    days, rng = _ends(1990, 2014), random.Random(1)
    v = {n: [rng.gauss(0.5, 1) for _ in days] for n in (pp.NAMED, "Long", "Late")}
    text = _list(pp.NAMED, "Long", year=2005) + _list("Late", year=2012).removeprefix(HEADER)
    _save(tmp_path, text, dict.fromkeys(pp.FILES, v), days)
    rows = {r["name"]: r for r in pp.run(tmp_path)["patterns"]}
    assert set(rows) == {pp.NAMED, "Long"}
    assert rows["Long"]["bar"] == round(pp.bar(0.0125), 2)  # shared by Long and Late


def test_files_are_fetched_once(tmp_path):
    asked = []

    def get(url):
        asked.append(url)
        return b"x"

    pp.fetch(tmp_path, get, log=lambda _: None)
    pp.fetch(tmp_path, get, log=lambda _: None)
    assert len(asked) == 4 and all(u.startswith(pp.RELEASE) for u in asked)


def test_it_runs_once(tmp_path, monkeypatch):
    path = tmp_path / pp.FOLDER / "result.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({}))
    monkeypatch.setattr("sys.argv", ["published_patterns", "--data", str(tmp_path), "--run"])
    with pytest.raises(SystemExit, match="once"):
        pp.main()
