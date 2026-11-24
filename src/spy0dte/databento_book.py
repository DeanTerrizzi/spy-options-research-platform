"""SPY's order book bought from Databento (2026-11-23, the owner: "buy as much level 2 SPY data from
the free $125 in credits ... working our way backwards from today's date").

Each trading day's regular hours, 9:30 AM to 4:00 PM, of SPY's order book on one exchange: every
change to its top ten price levels (MBP-10), about 18 million changes and 570 MB on a busy day.
Days are bought from the latest Databento has, backwards. Each day's price is asked first
(`metadata.get_cost`, which is free), and a day is bought only while everything bought stays
within `BUDGET`: the $125 of credits less a margin, so the card on file is never charged. A day
is written to the ledger before its download, so one whose download fails is never bought again
without the owner saying so (`--retry`).

Each day bought is settled (`settle`) before the next: summed up to one row a second (`condense`:
the book's ten levels each side at the second's last change, and the second's trades, new orders
and cancels by side) in data/databento/<exchange>/book-1s/, then the raw file goes to the owner's
Google Drive (`ARCHIVE`), is checked there byte for byte, and only then leaves this Mac, whose
disk couldn't hold them all.

The key is in the bot's `.env` as DATABENTO_API_KEY, set by `--key` from a hidden prompt: never
read or print it, as with `.env` itself. Bought data can't be had again for free, so
data/databento/ is out of the nightly safe copy (`safe_copy.NOT_COPIED`) and archived by hand,
as ThetaData's is.

    uv run python -m spy0dte.databento_book --key      # paste the API key, hidden
    uv run python -m spy0dte.databento_book --price    # what a day costs, exchange by exchange
    uv run python -m spy0dte.databento_book --buy      # buy days back from the latest
    uv run python -m spy0dte.databento_book --settle   # settle days bought but not yet settled
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import subprocess
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from spy0dte import holidays
from spy0dte.models import ET

KEY_NAME = "DATABENTO_API_KEY"
SYMBOL = "SPY"
SCHEMA = "mbp-10"
DATASETS = ("ARCX.PILLAR", "XNAS.ITCH")  # NYSE Arca (SPY's own exchange) and Nasdaq
DATASET = "ARCX.PILLAR"
BUDGET = 120.0  # dollars of the $125 credits: never past this, so the card isn't charged
FOLDER = Path("databento")
LEDGER = FOLDER / "ledger.json"
OPEN, CLOSE = time(9, 30), time(16, 0)
ARCHIVE = "gdrive:SPY bot purchased data/databento"  # where the raw days are kept, off this Mac
LEVELS = 10
MAX_TRIES = 3  # cut-off downloads of one day, in all, before it's left
BAD_DAYS = 3  # days set aside in a row before the buying stops
STOP_AT = time(8, 30)  # no new day begun after this in the morning: the session's line stays clear


class Stopped(Exception):
    """Buying stopped for a reason the owner should see."""


def session(day: date) -> tuple[str, str]:
    """The day's regular hours in UTC, on 10-minute marks (Databento prices those exactly)."""
    start = datetime.combine(day, OPEN, tzinfo=ET).astimezone(UTC)
    end = datetime.combine(day, CLOSE, tzinfo=ET).astimezone(UTC)
    return start.isoformat(), end.isoformat()


def day_file(data_dir: Path, dataset: str, day: date, schema: str = SCHEMA) -> Path:
    return data_dir / FOLDER / dataset / schema / f"{day}.dbn.zst"


def load_ledger(data_dir: Path) -> dict:
    path = data_dir / LEDGER
    return json.loads(path.read_text()) if path.exists() else {"bought": []}


def _save_ledger(data_dir: Path, ledger: dict) -> None:
    path = data_dir / LEDGER
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps(ledger, indent=1))
    os.replace(scratch, path)


def spent(ledger: dict) -> float:
    """Every day bought or begun, at its price when asked."""
    return round(sum(b["cost"] for b in ledger["bought"]), 4)


def make_client(key: str | None = None):
    import databento as db

    if key is None:
        from spy0dte.recorder import load_env

        load_env()
        key = os.environ.get(KEY_NAME, "").strip()
    if not key:
        raise Stopped("no Databento key yet: run  uv run python -m spy0dte.databento_book --key")
    return db.Historical(key)


def setup_key(env_file: Path = Path(".env"), ask_hidden=getpass.getpass, make=make_client,
              log=print) -> bool:  # fmt: skip
    """Ask for the API key, try it on Databento's free list of datasets, and save it in `.env`
    only if it works. It's never shown or logged."""
    from spy0dte.history import save_keys

    try:
        key = ask_hidden("Databento API key (it stays hidden as you paste it): ").strip()
    except (EOFError, KeyboardInterrupt):
        key = ""
    if not key:
        log("Nothing was saved: no key was pasted.")
        return False
    try:
        datasets = make(key).metadata.list_datasets()
    except Exception as e:  # noqa: BLE001 - the reason is shown, the key never is
        log(f"Nothing was saved: Databento didn't accept it ({type(e).__name__}).")
        return False
    save_keys(env_file, {KEY_NAME: key})
    log(f"The key works ({len(datasets)} datasets open to it) and is saved in {env_file}.")
    return True


def latest_day(client, dataset: str, schema: str = SCHEMA) -> date:
    """The latest trading day whose whole session Databento has."""
    found = _asked(lambda: client.metadata.get_dataset_range(dataset))
    end = found.get("schema", {}).get(schema, {}).get("end") or found["end"]
    until = datetime.fromisoformat(str(end).replace("Z", "+00:00")).astimezone(ET)
    day = until.date()
    if until < datetime.combine(day, CLOSE, tzinfo=ET) or not holidays.is_trading_day(day):
        day = holidays.previous_trading_day(day)
    return day


def _asked(ask, tries: int = 4, wait=None):
    """A free question to Databento, asked again after a passing server error (a 502 stopped
    the first night's buying). Downloads are never retried: a failed one may have been charged."""
    import time as clock

    wait = wait or clock.sleep
    for k in range(tries):
        try:
            return ask()
        except Exception as e:  # noqa: BLE001 - only the server's passing errors are retried
            passing = type(e).__name__ in ("BentoServerError", "ConnectionError", "TimeoutError")
            if not passing or k == tries - 1:
                raise
            wait(30 * (k + 1))
    return None


def price(client, dataset: str, day: date, schema: str = SCHEMA) -> dict:
    start, end = session(day)
    what = {"dataset": dataset, "start": start, "end": end, "symbols": [SYMBOL], "schema": schema}
    cost = _asked(lambda: client.metadata.get_cost(**what))
    size = _asked(lambda: client.metadata.get_billable_size(**what))
    return {"cost": round(float(cost), 4), "bytes": int(size)}


def buy(data_dir: Path, client, dataset: str = DATASET, budget: float = BUDGET, log=print,
        retry: bool = False, first: date | None = None, settle_each=None,
        stop_at: datetime | None = None, now=lambda: datetime.now(ET)) -> dict:  # fmt: skip
    """Buy days back from the latest (or `first`), each priced first, while all bought stays
    within `budget`, settling each (`settle_each`) before the next. A download that fails stays in
    the ledger as "failed" at its full price, as if it had all been charged, so buying the day
    again can never take the total past `budget`. A day is tried twice a run and `MAX_TRIES` times
    in all, then set aside for the day before; `BAD_DAYS` days set aside in a row (something
    wrong beyond one day) stop the buying. Stops too at the first day that wouldn't fit, and at
    `stop_at` (no new day begun after it). One left "pending" by a stop in the middle needs
    `retry`."""
    ledger = load_ledger(data_dir)
    pending = [b for b in ledger["bought"] if b.get("status") == "pending"]
    if pending and not retry:
        raise Stopped(
            f"the download of {pending[0]['day']} was cut off and may have been charged; it "
            "counts at its full price either way: run again with --retry"
        )
    for b in pending:
        b["status"] = "failed"  # still counted in what's spent
    if pending:
        _save_ledger(data_dir, ledger)
    have = {(b["dataset"], b["day"]) for b in ledger["bought"] if b.get("status") == "done"}
    tried = Counter(b["day"] for b in ledger["bought"]
                    if b["dataset"] == dataset and b.get("status") == "failed")  # fmt: skip
    day = first or latest_day(client, dataset)
    bought, stopped, this_run, bad_days = [], None, Counter(), 0
    while True:
        if (dataset, str(day)) in have:
            day = holidays.previous_trading_day(day)
            continue
        if tried[str(day)] >= MAX_TRIES:
            log(f"  {day}: set aside, {tried[str(day)]} downloads were cut off")
            day = holidays.previous_trading_day(day)
            continue
        if stop_at is not None and now() >= stop_at:
            stopped = f"it's {stop_at:%-I:%M %p}, when no new day is begun; run it again tonight"
            break
        found = price(client, dataset, day)
        if found["bytes"] == 0:
            stopped = f"Databento has nothing for {day} on {dataset}: the start of its history"
            break
        if spent(ledger) + found["cost"] > budget:
            stopped = (f"{day} would cost ${found['cost']:.2f}, and ${spent(ledger):.2f} of the "
                       f"${budget:.0f} is spent")  # fmt: skip
            break
        entry = {"day": str(day), "dataset": dataset, "schema": SCHEMA, "symbol": SYMBOL,
                 "cost": found["cost"], "bytes": found["bytes"], "status": "pending",
                 "at": datetime.now(ET).isoformat(timespec="seconds")}  # fmt: skip
        ledger["bought"].append(entry)
        _save_ledger(data_dir, ledger)  # before the download: never bought twice by mistake
        target = day_file(data_dir, dataset, day)
        target.parent.mkdir(parents=True, exist_ok=True)
        scratch = target.with_suffix(".part")
        scratch.unlink(missing_ok=True)  # what a cut-off download left
        start, end = session(day)
        try:
            client.timeseries.get_range(dataset=dataset, start=start, end=end, symbols=[SYMBOL],
                                        schema=SCHEMA, path=scratch)  # fmt: skip
        except Exception as e:  # noqa: BLE001 - counted, told, and tried once more
            entry["status"] = "failed"
            entry["why"] = f"{type(e).__name__}: {str(e)[:200]}"
            _save_ledger(data_dir, ledger)
            scratch.unlink(missing_ok=True)
            tried[str(day)] += 1
            this_run[str(day)] += 1
            log(f"  {day}: the download was cut off ({entry['why']}); counted at "
                f"${found['cost']:.2f}")  # fmt: skip
            if this_run[str(day)] >= 2 or tried[str(day)] >= MAX_TRIES:
                bad_days += 1
                if bad_days >= BAD_DAYS:
                    stopped = f"{BAD_DAYS} days in a row couldn't be downloaded, the last {day}"
                    break
                log(f"  {day}: set aside for now")
                day = holidays.previous_trading_day(day)
            continue
        bad_days = 0
        os.replace(scratch, target)
        entry["status"] = "done"
        entry["file_bytes"] = target.stat().st_size
        _save_ledger(data_dir, ledger)
        bought.append(entry)
        log(f"  {day}: ${found['cost']:.2f}, {target.stat().st_size / 1e6:,.0f} MB "
            f"(${spent(ledger):.2f} of ${budget:.0f})")  # fmt: skip
        if settle_each is not None:
            settle_each(data_dir, entry)
            _save_ledger(data_dir, ledger)
        day = holidays.previous_trading_day(day)
    return {"bought": bought, "spent": spent(ledger), "stopped": stopped}


# --- settling a day: one row a second here, the raw file on the Drive ---


def condense_chunks(chunks: Iterable[np.ndarray]) -> pd.DataFrame:
    """MBP-10 records, in order, as one row a second (by when Databento received each): the
    book's ten levels each side at the second's last change, and the second's changes, trades,
    new orders and cancels by side, in shares."""
    parts = []
    book = [f"{side}_{what}_{k:02d}" for k in range(LEVELS) for side in ("bid", "ask")
            for what in ("px", "sz", "ct")]  # fmt: skip
    for chunk in chunks:
        if not len(chunk):
            continue
        df = pd.DataFrame({name: chunk[name] for name in book})
        df["second"] = chunk["ts_recv"] // 1_000_000_000
        action, side, size = chunk["action"], chunk["side"], chunk["size"].astype(np.int64)
        for a, label in ((b"T", "traded"), (b"A", "added"), (b"C", "cancelled")):
            for s_, word in ((b"B", "bid"), (b"A", "ask")):
                df[f"{label}_{word}"] = np.where((action == a) & (side == s_), size, 0)
        df["changes"] = 1
        sums = [c for c in df.columns if c.startswith(("traded_", "added_", "cancelled_"))]
        g = df.groupby("second", sort=True)
        parts.append(pd.concat([g[book].last(), g[[*sums, "changes"]].sum()], axis=1))
    if not parts:
        return pd.DataFrame()
    whole = pd.concat(parts)
    g = whole.groupby(level=0, sort=True)  # a second split across two chunks: one row
    sums = [
        c for c in whole.columns if c.startswith(("traded_", "added_", "cancelled_", "changes"))
    ]
    out = pd.concat([g[[c for c in whole.columns if c not in sums]].last(), g[sums].sum()], axis=1)
    for c in out.columns:
        if c.endswith(tuple(f"px_{k:02d}" for k in range(LEVELS))):
            out[c] = (out[c] / 1e9).astype(np.float64)
    return out


def condense(raw: Path, out: Path) -> dict:
    """A bought day's raw file as one row a second (`condense_chunks`), saved as `out`."""
    import databento as db

    store = db.DBNStore.from_file(raw)
    seconds = condense_chunks(store.to_ndarray(count=500_000))
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, second=seconds.index.to_numpy(),
                        **{c: seconds[c].to_numpy() for c in seconds.columns})  # fmt: skip
    return {"seconds": len(seconds), "changes": int(seconds["changes"].sum())}


def _md5(path: Path) -> str:
    digest = hashlib.md5()  # noqa: S324 - matching the Drive's own checksum, not security
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def archive(raw: Path, remote: str, run=subprocess.run) -> bool:
    """Copy a raw day to the Drive and check it there by its MD5: True only if they match."""
    from spy0dte.safe_copy import rclone

    program = rclone()
    if program is None:
        raise Stopped("rclone isn't installed, so the bought days can't go to the Drive")
    copied = run([program, "copyto", str(raw), remote], capture_output=True, text=True,
                 timeout=3600, check=False)  # fmt: skip
    if copied.returncode != 0:
        return False
    there = run([program, "md5sum", remote], capture_output=True, text=True, timeout=600,
                check=False)  # fmt: skip
    return there.returncode == 0 and there.stdout.split(" ")[0].strip() == _md5(raw)


def settle(data_dir: Path, entry: dict, run=subprocess.run, condense_day=condense) -> None:
    """A bought day: its one-row-a-second summary here, its raw file on the Drive, checked, and
    only then off this Mac. Raises Stopped, keeping the raw file, if the Drive can't take it."""
    day = date.fromisoformat(entry["day"])
    raw = day_file(data_dir, entry["dataset"], day)
    out = data_dir / FOLDER / entry["dataset"] / "book-1s" / f"{day}.npz"
    if not out.exists():
        entry["condensed"] = condense_day(raw, out)
    remote = f"{ARCHIVE}/{entry['dataset']}/{SCHEMA}/{day}.dbn.zst"
    if not archive(raw, remote, run=run):
        raise Stopped(f"{day}'s raw file couldn't be copied to the Drive and checked; it's kept "
                      f"at {raw}")  # fmt: skip
    entry["archived"] = remote
    raw.unlink()
    entry["settled"] = datetime.now(ET).isoformat(timespec="seconds")


def settle_all(data_dir: Path, log=print, **how) -> int:
    """Every day bought and downloaded but not yet settled."""
    ledger = load_ledger(data_dir)
    done = 0
    for entry in ledger["bought"]:
        if entry.get("status") == "done" and not entry.get("settled"):
            settle(data_dir, entry, **how)
            _save_ledger(data_dir, ledger)
            log(f"  settled {entry['day']}")
            done += 1
    return done


def main() -> None:
    parser = argparse.ArgumentParser(description="SPY's order book from Databento.")
    parser.add_argument("--key", action="store_true", help="paste the API key (hidden)")
    parser.add_argument("--price", action="store_true", help="what a day costs, per exchange")
    parser.add_argument("--buy", action="store_true", help="buy days back from the latest")
    parser.add_argument("--dataset", default=DATASET, choices=DATASETS)
    parser.add_argument("--budget", type=float, default=BUDGET)
    parser.add_argument("--retry", action="store_true", help="after a download that failed")
    parser.add_argument("--settle", action="store_true", help="settle days not yet settled")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    if args.key:
        setup_key()
        return
    try:
        if args.settle:
            print(f"Settled {settle_all(args.data)} days.")
            return
        client = make_client()
        if args.price:
            for dataset in DATASETS:
                try:
                    day = latest_day(client, dataset)
                    found = price(client, dataset, day)
                except Exception as e:  # noqa: BLE001 - say which exchange and why
                    print(f"{dataset}: {type(e).__name__}: {str(e)[:200]}")
                    continue
                print(f"{dataset}: {day}, ${found['cost']:.2f} for a day's session, "
                      f"{found['bytes'] / 1e9:.2f} GB")  # fmt: skip
            return
        if args.buy:
            settle_all(args.data)  # anything bought before, first
            start = datetime.now(ET)
            stop = datetime.combine(start.date(), STOP_AT, tzinfo=ET)
            if stop <= start:
                stop += timedelta(days=1)
            done = buy(args.data, client, args.dataset, min(args.budget, BUDGET),
                       retry=args.retry, settle_each=settle, stop_at=stop)  # fmt: skip
            print(f"Bought {len(done['bought'])} days; ${done['spent']:.2f} spent in all.")
            if done["stopped"]:
                print(f"Stopped: {done['stopped']}.")
    except Stopped as e:
        raise SystemExit(f"Nothing bought: {e}.") from None


if __name__ == "__main__":
    main()
