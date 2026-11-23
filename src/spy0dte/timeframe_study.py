"""Patterns on every timeframe, judged (docs/TIMEFRAMES.md, its plan written first; 2026-11-23, the
owner: "research on every single time frame ... from 1 minute charts to monthly charts and yearly
charts").

The Every timeframe card's eleven patterns (`timeframes.flags_of`), two questions, 143 tests:
1. Does a pattern tell its own timeframe's next bar? The next bar's change after a flagged bar
   against after any other: 1, 5 and 15 minutes, an hour and a day from SPY's minutes since 2016
   (an intraday bar's next in the same session; a session's bars one cluster), weeks and months
   from the S&P 500's closes since 1975.
2. Does a pattern on the last finished day, week or month before a session tell how big (its
   range from 9:45 to 3:45 against the 20 sessions before, logged) or how straight (its net move
   over the distance travelled minute by minute) the session runs?

Each test explores on the earlier years (`EXPLORE`) and, only if its p is under 0.05 / `TRIED`
there, is checked once on the later ones (`--check`, refused once run): a pass needs the same
bar and the same sign. Made stricter after the explore (2026-11-23, said in docs/TIMEFRAMES.md):
a session's size is like its neighbors', and a week's or month's pattern covers all its
sessions, so question 2 must also pass with a month's sessions counted together (`strict_p`).
It only measures: nothing trades on it.

    uv run python -m spy0dte.timeframe_study --explore | --check
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from spy0dte import timeframes as tf

TRIED = 143
ALPHA = 0.05
OWN_FRAMES = ("1m", "5m", "15m", "1h", "day", "week", "month")
BEFORE_FRAMES = ("day", "week", "month")
TARGETS = ("size", "straightness")
SPY_EXPLORE = (date(2016, 1, 1), date(2020, 12, 31))
SPY_CHECK = (date(2021, 1, 1), date(2026, 11, 20))
SPX_EXPLORE = (date(1975, 1, 1), date(2000, 12, 31))
SPX_CHECK = (date(2001, 1, 1), date(2026, 11, 20))
WINDOW = (15, 375)  # minutes after 9:30: 9:45 to 3:45
USUAL_OF = 20
MIN_CLUSTERS = 10  # fewer separate clusters on either side: too few to judge
FOLDER = Path("research") / "timeframe-study"
EXPLORE_FILE = FOLDER / "explore.json"
CHECK_FILE = FOLDER / "check.json"


def compare(values: np.ndarray, flagged: np.ndarray, cluster: np.ndarray) -> dict:
    """Flagged against the rest: the difference of means, its standard error with each cluster's
    values counted together, and the two-sided p."""
    ok = ~np.isnan(values)
    v, f, c = values[ok], flagged[ok], pd.factorize(cluster[ok])[0]
    out = {"n_flagged": int(f.sum()), "n_other": int((~f).sum())}
    if out["n_flagged"] < 2 or out["n_other"] < 2:
        return out | {"p": 1.0}
    means, variances = [], []
    for group in (f, ~f):
        sums = np.bincount(c[group], weights=v[group], minlength=c.max() + 1)
        counts = np.bincount(c[group], minlength=c.max() + 1)
        clusters = int((counts > 0).sum())
        if clusters < MIN_CLUSTERS:  # a spread from a handful of clusters says nothing
            return out | {"p": 1.0, "clusters": clusters}
        m = sums.sum() / counts.sum()
        means.append(m)
        spread = ((sums - m * counts) ** 2).sum() / counts.sum() ** 2
        variances.append(float(spread) * clusters / (clusters - 1))
    d = means[0] - means[1]
    se = math.sqrt(variances[0] + variances[1])
    z = d / se if se else 0.0
    return out | {
        "flagged_mean": round(float(means[0]), 5),
        "other_mean": round(float(means[1]), 5),
        "difference": round(float(d), 5),
        "z": round(z, 3),
        "p": float(math.erfc(abs(z) / math.sqrt(2))),
    }


# --- the bars ---


def _spy(data_dir: Path) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """SPY's intraday bars by timeframe (with each one's session) and its sessions (OHLC, and
    the 9:45-to-3:45 size and straightness)."""
    frames: dict[str, list] = {k: [] for k in tf.INTRADAY}
    sessions = []
    for path in tf._minute_files(data_dir):
        m = tf._session_minutes(path)
        if m is None:
            continue
        day = path.stem
        win = m[(m["minute"] >= WINDOW[0]) & (m["minute"] <= WINDOW[1])]
        whole = len(win) and win["minute"].iloc[-1] >= WINDOW[1] - 1
        path_len = win["close"].diff().abs().sum() if whole else np.nan
        sessions.append({
            "day": day, "open": m.open.iloc[0], "high": m.high.max(), "low": m.low.min(),
            "close": m.close.iloc[-1],
            "range": (win.high.max() - win.low.min()) / m.open.iloc[0] if whole else np.nan,
            "straightness": abs(win.close.iloc[-1] - win.close.iloc[0]) / path_len
            if whole and path_len else np.nan,
        })  # fmt: skip
        for key, size in tf.INTRADAY.items():
            bars = tf.intraday_bars(m, size)
            bars["day"] = day
            frames[key].append(bars)
    days = pd.DataFrame(sessions)
    usual = days["range"].shift(1).rolling(USUAL_OF, min_periods=USUAL_OF // 2).median()
    days["size"] = np.log(days["range"] / usual)
    return {k: pd.concat(v, ignore_index=True) for k, v in frames.items()}, days


def _flags(bars: pd.DataFrame) -> dict[str, np.ndarray]:
    return tf.flags_of(*(bars[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close")))


def _in(days: pd.Series, span: tuple[date, date]) -> np.ndarray:
    d = pd.to_datetime(days).dt.date
    return ((d >= span[0]) & (d <= span[1])).to_numpy()


def _own(bars: pd.DataFrame, cluster: np.ndarray, grouped: bool) -> tuple[dict, np.ndarray]:
    c = bars["close"].to_numpy(dtype=float)
    change = tf._next_change(c, cluster if grouped else None)
    return _flags(bars), change


def tests(data_dir: Path, years: str) -> list[dict]:
    """Every test of the plan on its explore ("explore") or check ("check") years."""
    out = []
    intraday, days = _spy(data_dir)
    spy_span = SPY_EXPLORE if years == "explore" else SPY_CHECK
    spx_span = SPX_EXPLORE if years == "explore" else SPX_CHECK
    # 1. a pattern and its own timeframe's next bar
    for key in tf.INTRADAY:
        bars = intraday[key]
        group = pd.factorize(bars["day"])[0]
        flags, change = _own(bars, group, grouped=True)
        inside = _in(bars["day"], spy_span)
        for name, flag in flags.items():
            out.append({"question": "own", "frame": key, "pattern": name, "target": "next bar"}
                       | compare(change[inside], flag[inside], group[inside]))  # fmt: skip
    flags, change = _own(days, np.arange(len(days)), grouped=False)
    inside = _in(days["day"], spy_span)
    for name, flag in flags.items():
        test = {"question": "own", "frame": "day", "pattern": name, "target": "next bar"}
        out.append(test | compare(change[inside], flag[inside], np.arange(inside.sum())))
    spx_days, spx = tf.spx_closes(data_dir)
    for key in ("week", "month"):
        bars = tf.period_bars(spx_days, spx, key).iloc[:-1]
        flags, change = _own(bars, np.arange(len(bars)), grouped=False)
        inside = _in(bars["last"], spx_span)
        for name, flag in flags.items():
            alone = np.arange(inside.sum())
            test = {"question": "own", "frame": key, "pattern": name, "target": "next bar"}
            out.append(test | compare(change[inside], flag[inside], alone))
    # 2. a pattern known before the open and the session after it
    known = before_the_open(days)
    inside = _in(days["day"], spy_span)
    months = days["day"].str[:7].to_numpy()[inside]
    for key, flags in known.items():
        for name, flag in flags.items():
            for target in TARGETS:
                values = days[target].to_numpy(dtype=float)
                test = {"question": "before", "frame": key, "pattern": name, "target": target}
                test |= compare(values[inside], flag[inside], np.arange(inside.sum()))
                # stricter (added after the explore, 2026-11-23): a session's size is like its
                # neighbors', and a week's or month's pattern covers all its sessions, so the
                # sessions of one month counted together as well
                test["strict_p"] = round(compare(values[inside], flag[inside], months)["p"], 6)
                out.append(test)
    for t in out:
        t["p"] = round(t["p"], 6)
        t["finalist"] = t["p"] < ALPHA / TRIED
    return out


def before_the_open(days: pd.DataFrame) -> dict[str, dict[str, np.ndarray]]:
    """Each session's patterns known before its open: the day before's, and the last finished
    week's and month's (from SPY's own closes)."""
    out = {}
    daily = _flags(days)
    out["day"] = {k: np.concatenate([[False], v[:-1]]) for k, v in daily.items()}
    when = [date.fromisoformat(d) for d in days["day"]]
    closes = days["close"].to_numpy(dtype=float)
    for key in ("week", "month"):
        bars = tf.period_bars(when, closes, key)
        flags = _flags(bars)
        period = tf.PERIOD_KEY[key]
        index = {period(b): i for i, b in enumerate(bars["last"])}
        out[key] = {}
        for name, flag in flags.items():
            # the session's own period is still going: the one before it is the last finished
            out[key][name] = np.array([index[period(d)] > 0 and bool(flag[index[period(d)] - 1])
                                       for d in when])  # fmt: skip
    return out


def explore(data_dir: Path) -> dict:
    found = tests(data_dir, "explore")
    result = {"tried": TRIED, "bar": ALPHA / TRIED, "tests": found,
              "finalists": [t for t in found if t["finalist"]]}  # fmt: skip
    path = data_dir / EXPLORE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1))
    return result


def _key(t: dict) -> tuple:
    return t["question"], t["frame"], t["pattern"], t["target"]


def check(data_dir: Path) -> dict:
    """The finalists, once, on the checking years: the same bar and the same sign."""
    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run already ({path}): it's never run again.")
    explored = json.loads((data_dir / EXPLORE_FILE).read_text())
    finalists = {_key(t): t for t in explored["finalists"]}
    checked = []
    if finalists:
        for t in tests(data_dir, "check"):
            if (was := finalists.get(_key(t))) is None:
                continue
            same = np.sign(t.get("difference", 0)) == np.sign(was["difference"])
            strict = t.get("strict_p", 0.0) < ALPHA / TRIED
            checked.append(t | {"explored": was, "passed": bool(t["finalist"] and same and strict)})
    result = {"tried": TRIED, "bar": ALPHA / TRIED, "checked": checked,
              "passed": [c for c in checked if c["passed"]]}  # fmt: skip
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1))
    return result


# --- the forward record of what passed (written 2026-11-23, after the check, before any of its
# days): each session from FORWARD_FROM, its day-before patterns that passed and how big and how
# straight it ran; judged once at FORWARD_DAYS sessions, each pattern at 0.05 / the number that
# passed, both ways of counting, the same sign as before. It only measures.

FORWARD_FROM = date(2026, 11, 24)
FORWARD_DAYS = 250
FORWARD_FILE = FOLDER / "forward.json"
VERDICT_FILE = FOLDER / "forward-verdict.json"


def _passed(data_dir: Path) -> list[dict]:
    path = data_dir / CHECK_FILE
    if not path.exists():
        return []
    return [t for t in json.loads(path.read_text())["passed"] if t["question"] == "before"]


def forward(data_dir: Path) -> str:
    """The evening's part: the record kept, and its one judgment once it's due."""
    passed = _passed(data_dir)
    if not passed:
        return "nothing passed to follow"
    _, days = _spy(data_dir)
    known = before_the_open(days)
    on = _in(days["day"], (FORWARD_FROM, date(2100, 1, 1)))
    rows = []
    for k in np.nonzero(on)[0]:
        rows.append({
            "day": days["day"].iloc[k],
            "size": None if np.isnan(days["size"].iloc[k])
            else round(float(days["size"].iloc[k]), 4),
            "straightness": None if np.isnan(days["straightness"].iloc[k])
            else round(float(days["straightness"].iloc[k]), 4),
            "flags": [t["pattern"] for t in passed if bool(known[t["frame"]][t["pattern"]][k])],
        })  # fmt: skip
    path = data_dir / FORWARD_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"from": str(FORWARD_FROM), "days": rows}, indent=1))
    if len(rows) < FORWARD_DAYS:
        return f"the day-before patterns' forward record: {len(rows)} of {FORWARD_DAYS} sessions"
    if (data_dir / VERDICT_FILE).exists():
        return "the day-before patterns' forward record is judged"
    return judge_forward(data_dir, rows, passed)


def judge_forward(data_dir: Path, rows: list[dict], passed: list[dict]) -> str:
    """Once: does each pattern that passed still tell the session's size on days to come?"""
    bar = ALPHA / len(passed)
    values = np.array([np.nan if r["size"] is None else r["size"] for r in rows])
    months = np.array([r["day"][:7] for r in rows])
    verdicts = []
    for t in passed:
        flag = np.array([t["pattern"] in r["flags"] for r in rows])
        alone = compare(values, flag, np.arange(len(rows)))
        together = compare(values, flag, months)
        held = (alone["p"] < bar and together["p"] < bar
                and np.sign(alone.get("difference", 0)) == np.sign(t["difference"]))  # fmt: skip
        verdicts.append({"pattern": t["pattern"], "held": bool(held), "alone": alone,
                         "together": together})  # fmt: skip
    path = data_dir / VERDICT_FILE
    path.write_text(json.dumps({"sessions": len(rows), "bar": bar, "verdicts": verdicts}, indent=1))
    held = [v["pattern"] for v in verdicts if v["held"]]
    names = ", ".join(held) or "none"
    return f"the day-before patterns judged on {len(rows)} sessions: {len(held)} held ({names})"


# --- round 2: a pattern that agrees with a trade (docs/TIMEFRAMES.md, written first) ---

PAIRS = {"trend": ("trend_up", "trend_down"), "streak": ("up_streak", "down_streak"),
         "extreme": ("high_20", "low_20"), "rsi": ("rsi_high", "rsi_low")}  # fmt: skip
AGREE_FRAMES = ("1m", "5m", "15m", "1h", "day", "week", "month")
AGREE_TRIED = len(PAIRS) * len(AGREE_FRAMES)
AGREE_EXPLORE = (date(2023, 1, 1), date(2024, 12, 31))
AGREE_CHECK = (date(2025, 1, 1), date(2026, 11, 20))
AGREE_EXPLORE_FILE = FOLDER / "agree-explore.json"
AGREE_CHECK_FILE = FOLDER / "agree-check.json"


def entries(data_dir: Path) -> pd.DataFrame:
    """Every entry the minute history keeps: its day, minute after 9:30 (its candle's close),
    direction and SPY's move its way by the exit, in dollars."""
    from spy0dte import edge
    from spy0dte.models import ET

    parts = []
    for path in sorted((data_dir / edge.LEARN_DIR).glob("*.npz")):
        z = np.load(path, allow_pickle=False)
        t = pd.to_datetime(z["time"], unit="s", utc=True).tz_convert(ET)
        parts.append(pd.DataFrame({
            "day": path.stem, "minute": ((t.hour * 60 + t.minute - 570) + t.second / 60).to_numpy(),
            "direction": z["direction"].astype(int), "move": z["move"].astype(float),
        }))  # fmt: skip
    return pd.concat(parts, ignore_index=True)


def at_entry(trades: pd.DataFrame, intraday: dict[str, pd.DataFrame],
             days: pd.DataFrame) -> dict[str, dict[str, np.ndarray]]:  # fmt: skip
    """Each frame's flags as they stood when each entry's candle closed: an intraday frame's last
    bar finished by then (the session before's last, early on), the day before, and the last
    week and month finished."""
    out = {}
    order = {d: i for i, d in enumerate(sorted(set(days["day"])))}
    trade_day = np.array([order.get(d, -1) for d in trades["day"]])
    for key, size in tf.INTRADAY.items():
        bars = intraday[key]
        flags = _flags(bars)
        # each bar's end as one sortable number (session, then minutes): the last bar ended by
        # an entry's moment is the one before it, in that session or the one before
        ends = np.array([order[d] for d in bars["day"]]) * 10_000 + bars["start"].to_numpy() + size
        moment = trade_day * 10_000 + trades["minute"].to_numpy()
        index = np.searchsorted(ends, moment, side="right") - 1
        ok = (trade_day >= 0) & (index >= 0)
        out[key] = {n: np.where(ok, f[np.clip(index, 0, None)], False) for n, f in flags.items()}
    known = before_the_open(days)
    row = {d: i for i, d in enumerate(days["day"])}
    at = np.array([row.get(d, -1) for d in trades["day"]])
    for key in ("day", "week", "month"):
        out[key] = {n: np.where(at >= 0, f[np.clip(at, 0, None)], False)
                    for n, f in known[key].items()}  # fmt: skip
    return out


def agree_tests(data_dir: Path, years: str) -> list[dict]:
    """The 28 tests of round 2 on its explore or check years."""
    intraday, days = _spy(data_dir)
    trades = entries(data_dir)
    span = AGREE_EXPLORE if years == "explore" else AGREE_CHECK
    trades = trades[_in(trades["day"], span)].reset_index(drop=True)
    flags = at_entry(trades, intraday, days)
    move = trades["move"].to_numpy()
    call = trades["direction"].to_numpy() > 0
    clusters = {"day": trades["day"].to_numpy(), "month": trades["day"].str[:7].to_numpy()}
    out = []
    for frame in AGREE_FRAMES:
        by = clusters["month" if frame in ("week", "month") else "day"]
        for pair, (up, down) in PAIRS.items():
            agrees = (call & flags[frame][up]) | (~call & flags[frame][down])
            opposes = (call & flags[frame][down]) | (~call & flags[frame][up])
            either = agrees | opposes
            test = {"frame": frame, "pair": pair}
            test |= compare(move[either], agrees[either], by[either])
            test["p"] = round(test["p"], 6)
            test["finalist"] = test["p"] < ALPHA / AGREE_TRIED
            out.append(test)
    return out


def explore_agree(data_dir: Path) -> dict:
    found = agree_tests(data_dir, "explore")
    result = {"tried": AGREE_TRIED, "bar": ALPHA / AGREE_TRIED, "tests": found,
              "finalists": [t for t in found if t["finalist"]]}  # fmt: skip
    path = data_dir / AGREE_EXPLORE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1))
    return result


def check_agree(data_dir: Path) -> dict:
    path = data_dir / AGREE_CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run already ({path}): it's never run again.")
    explored = json.loads((data_dir / AGREE_EXPLORE_FILE).read_text())
    finalists = {(t["frame"], t["pair"]): t for t in explored["finalists"]}
    checked = []
    if finalists:
        for t in agree_tests(data_dir, "check"):
            if (was := finalists.get((t["frame"], t["pair"]))) is None:
                continue
            same = np.sign(t.get("difference", 0)) == np.sign(was["difference"])
            checked.append(t | {"explored": was, "passed": bool(t["finalist"] and same)})
    result = {"tried": AGREE_TRIED, "bar": ALPHA / AGREE_TRIED, "checked": checked,
              "passed": [c for c in checked if c["passed"]]}  # fmt: skip
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1))
    return result


def agree_words(result: dict) -> str:
    rows = result.get("tests") or result.get("checked") or []
    lines = [f"{len(rows)} {'tests' if 'tests' in result else 'checked'}, bar {result['bar']:.5f}"]
    for t in sorted(rows, key=lambda t: t["p"]):
        lines.append(
            f"  {t['frame']:<5} {t['pair']:<8} agree {t['n_flagged']:>7,} oppose "
            f"{t['n_other']:>7,}  agree ${t.get('flagged_mean', 0):+.3f} oppose "
            f"${t.get('other_mean', 0):+.3f}  diff {t.get('difference', 0):+.3f} p {t['p']:.2g}"
            + ("  FINALIST" if t.get("finalist") else "")
            + (("  passed" if t["passed"] else "  failed") if "passed" in t else "")
        )
    return "\n".join(lines)


def words(result: dict) -> str:
    lines = []
    if "tests" in result:
        lines.append(f"{len(result['tests'])} tests, {len(result['finalists'])} under "
                     f"{result['bar']:.6f}:")  # fmt: skip
        for t in sorted(result["tests"], key=lambda t: t["p"])[:25]:
            lines.append(
                f"  {t['question']:<6} {t['frame']:<5} {t['pattern']:<11} {t['target']:<12} "
                f"flagged {t['n_flagged']:>8,} diff {t.get('difference', 0):+.5f} "
                f"z {t.get('z', 0):+.2f} p {t['p']:.2g}"
                + (f" strict {t['strict_p']:.2g}" if "strict_p" in t else "")
                + ("  FINALIST" if t["finalist"] else "")
            )
    if "checked" in result:
        lines.append(f"{len(result['checked'])} checked, {len(result['passed'])} passed.")
        for t in result["checked"]:
            strict = f" strict {t['strict_p']:.2g}" if "strict_p" in t else ""
            lines.append(f"  {_key(t)}: diff {t.get('difference', 0):+.5f} p {t['p']:.2g}{strict} "
                         f"{'passed' if t['passed'] else 'failed'}")  # fmt: skip
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Patterns on every timeframe, judged.")
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--agree", action="store_true", help="round 2: patterns and trades")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    if args.agree:
        done = check_agree(args.data) if args.check else explore_agree(args.data)
        print(agree_words(done))
        return
    print(words(check(args.data) if args.check else explore(args.data)))


if __name__ == "__main__":
    main()
