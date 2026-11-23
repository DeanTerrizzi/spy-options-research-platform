"""News over the years (2026-11-07, the owner's: "download any of the data that might help"):
the stories Alpaca's news feed (Benzinga's) tagged with SPY or the other broad index funds
(`SYMBOLS`), from 2016, one file a day in data/history/news/ (out of the safe copy: Alpaca has
them again).

Each story has only the time it was published (`created_at`), not when the bot would have seen
it. Anything that tests on these must treat a story as known only from `usable_from` (its
publish time plus `DELAY`, longer than the live collector's `headlines.HEADLINE_DELAY`), never
earlier, or a backtest would know the news before the live bot could. Nothing trades on them;
they're for research.

    uv run python -m spy0dte.news_history     # every day not kept yet, newest first
"""

from __future__ import annotations

import argparse
import json
import urllib.parse
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from spy0dte import history

URL = "https://data.alpaca.markets/v1beta1/news"
FOLDER = Path("history") / "news"
SYMBOLS = ("SPY", "QQQ", "DIA", "IWM")
FIRST = date(2016, 1, 1)
DELAY = timedelta(minutes=5)  # a published story counts as known this long after
KEPT = ("id", "created_at", "updated_at", "headline", "summary", "source", "symbols")


def usable_from(story: dict) -> datetime:
    """When a research test may first know of `story`."""
    return datetime.fromisoformat(story["created_at"].replace("Z", "+00:00")) + DELAY


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / FOLDER / f"{day}.jsonl"


def stories(day: date, keys: tuple[str, str], get: Callable = history._alpaca_get,
            wait: Callable | None = None) -> Iterator[dict]:  # fmt: skip
    """`day`'s stories (by UTC date), oldest first, a page at a time."""
    import time

    wait = wait or time.sleep
    query = {"symbols": ",".join(SYMBOLS), "start": f"{day}T00:00:00Z",
             "end": f"{day + timedelta(days=1)}T00:00:00Z", "limit": 50, "sort": "asc",
             "include_content": "false"}  # fmt: skip
    while True:
        for tries in range(5):
            try:
                data = get(f"{URL}?{urllib.parse.urlencode(query)}", keys)
                break
            except history.AlpacaError as e:
                if e.status != 429 or tries == 4:
                    raise
                wait(20)  # too many requests (200 a minute on the free plan): pause, go on
        for story in data.get("news") or []:
            yield {k: story.get(k) for k in KEPT}
        token = data.get("next_page_token")
        if not token:
            return
        query["page_token"] = token


def fetch(data_dir: Path, first: date = FIRST, last: date | None = None, keys=None,
          get: Callable = history._alpaca_get, log=print,
          wait: Callable | None = None) -> int:  # fmt: skip
    """Keep each day from `first` to `last` (yesterday by default) not kept yet, newest first.
    Returns how many days were kept."""
    keys = keys or history.alpaca_keys()
    if keys is None:
        log("No Alpaca keys: set them up with spy0dte-history --alpaca-keys.")
        return 0
    last = last or datetime.now(UTC).date() - timedelta(days=1)
    days = [last - timedelta(days=k) for k in range((last - first).days + 1)]
    days = [d for d in days if not _path(data_dir, d).exists()]
    (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
    kept = total = 0
    for n, day in enumerate(days, 1):
        found = list(stories(day, keys, get, wait))
        path = _path(data_dir, day)
        partial = path.with_suffix(".part")
        partial.write_text("".join(json.dumps(s) + "\n" for s in found))
        partial.replace(path)  # never a half-written day; an empty one isn't asked again
        kept += 1
        total += len(found)
        if n % 100 == 0 or n == len(days):
            log(f"  {n} of {len(days)} days kept, back to {day} ({total:,} stories)")
    return kept


def load(data_dir: Path, day: date) -> list[dict]:
    """A kept day's stories, or [] if none are kept."""
    path = _path(data_dir, day)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    print(f"{fetch(args.data, log=lambda s: print(s, flush=True))} days kept.")


if __name__ == "__main__":
    main()
