"""SPY's order book bought from Databento (2026-11-23, the owner: "buy as much level 2 SPY data from
the free $125 in credits ... working our way backwards from today's date").

Each trading day's regular hours, 9:30 AM to 4:00 PM, of SPY's order book on one exchange: every
change to its top ten price levels (MBP-10). Days are bought from the latest Databento has,
backwards. Each day's price is asked first (`metadata.get_cost`, which is free), and a day is
bought only while everything bought stays within `BUDGET`: the $125 of credits less a margin, so
the card on file is never charged. A day is written to the ledger before its download, so one
whose download fails is never bought again without the owner saying so (`--retry`).

The key is in the bot's `.env` as DATABENTO_API_KEY, set by `--key` from a hidden prompt: never
read or print it, as with `.env` itself. Bought data can't be had again for free, so
data/databento/ is out of the nightly safe copy (`safe_copy.NOT_COPIED`) and archived by hand,
as ThetaData's is.

    uv run python -m spy0dte.databento_book --key      # paste the API key, hidden
    uv run python -m spy0dte.databento_book --price    # what a day costs, exchange by exchange
    uv run python -m spy0dte.databento_book --buy      # buy days back from the latest
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
from datetime import UTC, date, datetime, time
from pathlib import Path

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
    found = client.metadata.get_dataset_range(dataset)
    end = found.get("schema", {}).get(schema, {}).get("end") or found["end"]
    until = datetime.fromisoformat(str(end).replace("Z", "+00:00")).astimezone(ET)
    day = until.date()
    if until < datetime.combine(day, CLOSE, tzinfo=ET) or not holidays.is_trading_day(day):
        day = holidays.previous_trading_day(day)
    return day


def price(client, dataset: str, day: date, schema: str = SCHEMA) -> dict:
    start, end = session(day)
    cost = client.metadata.get_cost(dataset=dataset, start=start, end=end, symbols=[SYMBOL],
                                    schema=schema)  # fmt: skip
    size = client.metadata.get_billable_size(dataset=dataset, start=start, end=end,
                                             symbols=[SYMBOL], schema=schema)  # fmt: skip
    return {"cost": round(float(cost), 4), "bytes": int(size)}


def buy(data_dir: Path, client, dataset: str = DATASET, budget: float = BUDGET, log=print,
        retry: bool = False, first: date | None = None) -> dict:  # fmt: skip
    """Buy days back from the latest (or `first`), each priced first, while all bought stays
    within `budget`. Stops at the first day that wouldn't fit, and at any failed download."""
    ledger = load_ledger(data_dir)
    pending = [b for b in ledger["bought"] if b.get("status") == "pending"]
    if pending and not retry:
        raise Stopped(
            f"the download of {pending[0]['day']} didn't finish and may have been charged: "
            "check Databento's billing page, then run again with --retry"
        )
    if retry:
        ledger["bought"] = [b for b in ledger["bought"] if b.get("status") != "pending"]
        _save_ledger(data_dir, ledger)
    have = {(b["dataset"], b["day"]) for b in ledger["bought"]}
    day = first or latest_day(client, dataset)
    bought, stopped = [], None
    while True:
        if (dataset, str(day)) in have:
            day = holidays.previous_trading_day(day)
            continue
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
        start, end = session(day)
        client.timeseries.get_range(dataset=dataset, start=start, end=end, symbols=[SYMBOL],
                                    schema=SCHEMA, path=scratch)  # fmt: skip
        os.replace(scratch, target)
        entry["status"] = "done"
        entry["file_bytes"] = target.stat().st_size
        _save_ledger(data_dir, ledger)
        bought.append(entry)
        log(f"  {day}: ${found['cost']:.2f}, {target.stat().st_size / 1e6:,.0f} MB "
            f"(${spent(ledger):.2f} of ${budget:.0f})")  # fmt: skip
        day = holidays.previous_trading_day(day)
    return {"bought": bought, "spent": spent(ledger), "stopped": stopped}


def main() -> None:
    parser = argparse.ArgumentParser(description="SPY's order book from Databento.")
    parser.add_argument("--key", action="store_true", help="paste the API key (hidden)")
    parser.add_argument("--price", action="store_true", help="what a day costs, per exchange")
    parser.add_argument("--buy", action="store_true", help="buy days back from the latest")
    parser.add_argument("--dataset", default=DATASET, choices=DATASETS)
    parser.add_argument("--budget", type=float, default=BUDGET)
    parser.add_argument("--retry", action="store_true", help="after a download that failed")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    if args.key:
        setup_key()
        return
    try:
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
            done = buy(args.data, client, args.dataset, min(args.budget, BUDGET),
                       retry=args.retry)  # fmt: skip
            print(f"Bought {len(done['bought'])} days; ${done['spent']:.2f} spent in all.")
            if done["stopped"]:
                print(f"Stopped: {done['stopped']}.")
    except Stopped as e:
        raise SystemExit(f"Nothing bought: {e}.") from None


if __name__ == "__main__":
    main()
