"""The evening summary: the day in plain English, written by Claude, for the owner's phone
(2026-11-29, the owner: "build ... the evening summary").

The last step of the evening run (`picker.evening`) gathers the day's facts as the app reads
them (`facts`): SPY's day, the paper results, the morning's plan and forecasts, the day's
messages, the run's own record, the data's grade, the checklist, and tomorrow's calendar. It
asks Claude once to put them in a few sentences (`write`) and sends that through `notify` as
"SPY bot: the evening summary". It describes the day; it never trades, and nothing reads it
back.

It's kept honest by how it's built:
- Claude sees only the facts and is told to use only them: no causes they don't show, no
  advice, no forecasts, and no judging a strategy by one day (`SYSTEM`).
- Every dollar figure in its words is looked for among the facts (`unmatched`). One that isn't
  there is noted on the message, and kept with the summary.
- The owner's name and this Mac's home folder are taken out of the facts before they're sent
  (`scrub`). The strategy's own name is put back in the words that come back.

Each summary is kept in data/summaries/DAY.json: the words, the facts sent, the model and the
tokens it took. The key is ANTHROPIC_API_KEY in `.env`, set by `--key` from a hidden prompt:
never read or print it. Without one the step says so and sends nothing.

    uv run spy0dte-summary --key              # paste the key (it stays hidden)
    uv run spy0dte-summary --day 2026-11-25   # write a day's summary and print it
    uv run spy0dte-summary --day 2026-11-25 --send   # ...and send it to the phone
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from spy0dte.models import ET

TITLE = "SPY bot: the evening summary"
FOLDER = "summaries"
KEY_NAME = "ANTHROPIC_API_KEY"
MODEL = "claude-opus-5-5"
EFFORT = "medium"  # a short description of facts given: no need for more thought
BETAS = ["server-side-fallback-2026-07-01"]  # a declined request is answered by another model
PRICE = {"input": 4.00, "output": 20.00}  # dollars a million tokens, claude-opus-5-5 (11/2026)
MOST_WORDS = 150
MOST_MESSAGES = 16  # the day's notifications passed on
EACH_KIND = 3  # ...of each title, the first
LATE = datetime(2000, 1, 1, 15, 44).time()  # a trade closed from here was held to the close
CLOSED = datetime(2000, 1, 1, 16, 0).time()  # a trading day is summed up from its close
HEADLINES = 3  # the morning's leaning headlines passed on
FILL_TITLE = re.compile(r"^SPY bot \(.+, paper\)$")  # a single strategy's fills: left out
# Taken out of what's sent, and the slug put back in what comes back (the owner's own name)
PRIVATE = (("Dean's Strategy", "the owner's strategy"), ("deans-strategy", "owners-strategy"))

SYSTEM = f"""You write the evening summary of a trading bot's day for its owner, who reads it \
on their phone. The bot trades SPY's same-day options on paper only: simulated fills, no real \
money. The owner is newer to trading, so explain a trading term in a few words when you use one.

Write only from the facts you're given, and nothing else:
- Use only figures that appear in the facts, written as they are there. Don't work out new ones.
- Give a reason for something only when the facts show it (a release, a headline, a message). \
Otherwise say what happened without a reason.
- Don't advise trades or changes to strategies, and don't forecast.
- Don't call a strategy good or bad from one day. This bot's research found that a day is mostly \
decided by how far SPY moves, and one day says almost nothing about a strategy.
- A gain or loss always shows its sign, like +$1,234 or -$567.
- The day's review's "like for like" and "hindsight" lines describe the day: never present them as \
what the bot should have done or should do.

Plain text, no markdown or bullet symbols, at most {MOST_WORDS} words, in this order:
1. Only if something needs the owner (a failed step of the evening run, a problem, a checklist \
line at "warn" or "bad"): what it is, and the app's page the facts name. Otherwise leave this out.
2. The day: how SPY moved, the bot's result, and what made it (which strategies, calls or puts, \
when the trades were opened).
3. Tomorrow, in one line: the next trading day and anything on its calendar."""


class NoKey(Exception):
    """No Anthropic key in `.env` yet."""


# --- the facts, as the app reads them ---


def _money(x: float) -> str:
    return f"{'+' if x >= 0 else '-'}${abs(x):,.0f}"


def _pct(x: float) -> str:
    return f"{x:+.2%}"


def _clock(moment: datetime) -> str:
    return moment.astimezone(ET).strftime("%I:%M %p").lstrip("0")


def _spy(data_dir: Path, day: date) -> dict | None:
    from spy0dte.app.plan import prior_day
    from spy0dte.app.server import candles_of

    bars = candles_of(data_dir, day)
    if not bars:
        return None
    high = max(bars, key=lambda b: b.high)
    low = min(bars, key=lambda b: b.low)
    out: dict = {
        "open": round(bars[0].open, 2),
        "close": round(bars[-1].close, 2),
        "high": round(high.high, 2),
        "high_at": _clock(high.start),
        "low": round(low.low, 2),
        "low_at": _clock(low.start),
    }
    if (prior := prior_day(data_dir, day)) and prior.get("close"):
        out["previous_close"] = round(prior["close"], 2)
        out["change_from_previous_close"] = _pct(bars[-1].close / prior["close"] - 1)
    out["price_at"] = {_clock(at): price for at, price in _half_hours(bars).items()}
    moved = None
    with contextlib.suppress(Exception):  # the minute history may not reach the day
        from spy0dte.history import how_quiet
        from spy0dte.paper import moved_words

        if moved := how_quiet(data_dir, day):  # the close's own words, so the two agree
            out["how_far_it_moved"] = moved_words(*moved)
    if not moved:
        out["low_to_high"] = f"{high.high / low.low - 1:.2%}"
    return out


def _half_hour(moment: datetime) -> datetime:
    """The end of the half hour `moment` falls in: 9:30 to 9:59 is 10:00."""
    local = moment.astimezone(ET)
    return local.replace(minute=local.minute // 30 * 30, second=0, microsecond=0) + timedelta(
        minutes=30
    )


def _half_hours(bars: list) -> dict[datetime, float]:
    """SPY's last price in each half hour, by the time it ends."""
    found: dict[datetime, float] = {}
    for b in bars:
        found[_half_hour(b.start)] = round(b.close, 2)
    return found


def _kind(option: str) -> str:
    if "spread" in option or "condor" in option:
        return "spreads"
    return "calls" if option.endswith("call") else "puts" if option.endswith("put") else "other"


def _paper(data_dir: Path, day: date) -> dict | None:
    from spy0dte.app.server import day_report
    from spy0dte.picker import load_trading

    rows = day_report(data_dir, day)["strategies"]
    if not rows:
        return None
    trades = [t for r in rows for t in r["trade_list"]]
    kinds: dict[str, list[float]] = {}
    halves: dict[datetime, list[float]] = {}
    at_close = 0
    for t in trades:
        kinds.setdefault(_kind(t["option"]), []).append(t["pnl"])
        opened = datetime.fromisoformat(t["opened"]).astimezone(ET)
        halves.setdefault(_half_hour(opened) - timedelta(minutes=30), []).append(t["pnl"])
        closed = datetime.fromisoformat(t["closed"]).astimezone(ET)
        at_close += closed.time() >= LATE
    hours = {
        f"{_clock(k)} to {_clock(k + timedelta(minutes=29))}": halves[k] for k in sorted(halves)
    }
    ranked = sorted((r for r in rows if r["trades"]), key=lambda r: r["pnl"], reverse=True)
    started = load_trading(data_dir, day)

    def row(r: dict) -> dict:
        return {"strategy": r["name"], "result": _money(r["pnl"]), "trades": r["trades"]}

    def grouped(found: dict[str, list[float]]) -> dict:
        return {k: {"trades": len(v), "result": _money(sum(v))} for k, v in found.items()}

    return {
        "strategies_trading": len(started) if started is not None else None,
        "strategies_that_traded": len(ranked),
        "trades": len(trades),
        "result_after_fees": _money(sum(r["pnl"] for r in rows)),
        "fees": _money(-sum(r["fees"] for r in rows)),
        "strategies_up": sum(r["pnl"] > 0 for r in ranked),
        "strategies_down": sum(r["pnl"] < 0 for r in ranked),
        "best": [row(r) for r in ranked[:5]],
        "worst": [row(r) for r in ranked[::-1][:5] if r["pnl"] < 0],
        "by_kind": grouped(kinds),
        "by_half_hour_opened": grouped(hours),
        "trades_held_to_the_close": at_close,
        "still_open": [r["name"] for r in rows if r["open"]],
    }


def _review(data_dir: Path, day: date) -> dict | None:
    """The evening's own review of the day (day_review.py): what could have been done better,
    like for like and in hindsight, and the live days so far."""
    from spy0dte import day_review

    r = day_review.read(data_dir, day)
    if not r["found"]:
        return None
    want = ("Could it have done better?", "The live days so far")
    return {"headline": r["title"],
            **{s["title"]: s["lines"] for s in r["sections"] if s["title"] in want}}  # fmt: skip


def _morning(data_dir: Path, day: date) -> dict | None:
    from spy0dte.app.plan import past_plan

    p = past_plan(data_dir, day)
    out: dict = {}
    if b := p.get("briefing"):
        out["before_the_open"] = {
            k: round(v, 2) if isinstance(v, float) else v
            for k, v in b.items()
            if k in ("premarket", "futures", "vix", "vix1d", "label") and v is not None
        }
        out["before_the_open"]["note"] = "premarket and futures are percent moves"
    if (expected := (p.get("levels") or {}).get("expected")) and expected.get("move"):
        out["options_priced_a_move_of"] = f"${expected['move']:.2f} ({expected['pct']:.2f}%)"
    if g := p.get("gamma"):
        out["dealers_at_945"] = "short gamma (moves tend to run)" if g["net"] < 0 else (
            "long gamma (moves tend to be damped)"
        )  # fmt: skip
    out["releases"] = [
        {"at": _clock(datetime.fromisoformat(e["time"])), "name": e["name"],
         "impact": e["impact"], "what_it_is": e.get("explain")}
        for e in p.get("events") or []
    ]  # fmt: skip
    out["calendar"] = [n["name"] for n in p.get("calendar") or []]
    if p.get("mood"):
        out["headlines_mood"] = p["mood"]["label"]
    out["headlines"] = [h["title"] for h in (p.get("headlines") or [])[:HEADLINES]]
    forecast = p.get("forecast") or {}
    if today := forecast.get("today"):
        out["morning_forecast"] = {"chances": today["chances"], "size_against_usual": today["size"]}
    if (big := forecast.get("big")) and big.get("today"):
        out["big_day_flag_at_945"] = big["today"].get("flag")
    return {k: v for k, v in out.items() if v not in (None, [], {})} or None


def _messages(data_dir: Path, day: date) -> list[str]:
    """The day's notifications, oldest first: at most `EACH_KIND` of each title (a busy day's
    sharp moves would crowd out the rest), `MOST_MESSAGES` in all."""
    from spy0dte.notify import sent

    found, seen = [], {}
    for m in reversed(sent(data_dir, day, days=0)):  # oldest first
        at = datetime.fromisoformat(m["at"]).astimezone(ET)
        if at.date() != day or FILL_TITLE.match(m["title"]) or m["title"] == TITLE:
            continue
        kind = m["title"].replace(" (news update)", "")
        seen[kind] = seen.get(kind, 0) + 1
        if seen[kind] <= EACH_KIND:
            found.append(f"{_clock(at)} {m['title']}: {m['message'][:240]}")
    found = found[:MOST_MESSAGES]
    if (more := sum(seen.values()) - len(found)) > 0:
        found.append(f"(and {more} more messages like these)")
    return found


def _data(data_dir: Path, day: date) -> dict | None:
    from spy0dte import quality

    r = quality.load(data_dir, day)
    if r is None:
        return None
    return {"grade": quality.grade(r), "problems": [p["text"] for p in quality.problems(r)][:5]}


def _tomorrow(data_dir: Path, day: date) -> dict:
    from spy0dte import holidays
    from spy0dte.app.plan import calendar_notes, events_of
    from spy0dte.history import early_close

    nxt = holidays.next_trading_day(day)
    events, every, loaded = events_of(data_dir, nxt)
    return {
        "day": f"{nxt:%A, %B} {nxt.day}",
        "half_day": early_close(nxt),
        "releases": [
            f"{_clock(datetime.fromisoformat(e['time']))} {e['name']} ({e['impact']})"
            for e in events
        ],  # fmt: skip
        "calendar": [n["name"] for n in calendar_notes(nxt, every)],
        "calendar_loaded": loaded,
    }


def _run(record: dict) -> dict:
    steps = [s for s in record.get("steps", []) if s["status"] != "running"]  # this one runs
    return {
        "steps": len(steps),
        "failed": [{"step": s["doing"], "error": s["detail"]} for s in steps
                   if s["status"] in ("failed", "stopped")],
        "problems": [{"step": s["doing"], "said": s["detail"]} for s in steps
                     if s["status"] == "problem"],
        "where_to_look": "the app's Data page, the card The evening run",
    }  # fmt: skip


def _checklist(data_dir: Path, now: datetime) -> list[dict]:
    from spy0dte.app.plan import checklist

    return [{"line": c["label"], "level": c["level"], "says": c["detail"],
             "where_to_look": "the app's Today page checklist, and its Help page"}
            for c in checklist(data_dir, now) if c["level"] in ("warn", "bad")]  # fmt: skip


def facts(data_dir: Path, day: date, record: dict | None = None,
          now: datetime | None = None) -> dict:  # fmt: skip
    """The day's facts, each part as the app reads it. A part that can't be read says so and
    the rest go on. `record` is the evening run's own (nightly.Run.record), `now` the moment
    for the checklist."""
    found: dict = {"day": f"{day:%A, %B} {day.day}, {day.year}"}
    parts = (("spy", _spy), ("paper_trading", _paper), ("the_morning", _morning),
             ("messages_sent_today", _messages), ("data_quality", _data),
             ("the_days_review", _review), ("tomorrow", _tomorrow))  # fmt: skip
    for name, part in parts:
        try:
            got = part(data_dir, day)
        except Exception as e:  # noqa: BLE001 - one part mustn't cost the summary
            got = {"unavailable": type(e).__name__}
        if got:
            found[name] = got
    if record is not None:
        found["evening_run"] = _run(record)
    if now is not None:
        try:
            found["checklist_warnings"] = _checklist(data_dir, now)
        except Exception as e:  # noqa: BLE001
            found["checklist_warnings"] = {"unavailable": type(e).__name__}
    return found


def scrub(text: str) -> str:
    """What's sent: without the owner's name or this Mac's home folder."""
    for private, plain in PRIVATE:
        text = text.replace(private, plain)
    return text.replace(str(Path.home()), "~")


def unscrub(text: str) -> str:
    return text.replace(PRIVATE[1][1], PRIVATE[1][0])


# --- the words ---


_DOLLARS = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s?([kK])?")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def unmatched(words: str, sent: str) -> list[str]:
    """The dollar figures in `words` that aren't among the numbers in `sent` (whole dollars,
    or to the cent; $14.9k is matched to a figure within $50 of $14,900)."""
    have = {float(n.replace(",", "")) for n in _NUMBER.findall(sent)}
    out = []
    for m in _DOLLARS.finditer(words):
        value = float(m.group(1).replace(",", ""))
        near = 50.0 if m.group(2) else 0.5
        value *= 1000 if m.group(2) else 1
        if not any(abs(value - h) <= near for h in have):
            out.append(m.group(0).strip())
    return out


def make_client(key: str | None = None):
    import anthropic

    if key is None:
        from spy0dte.recorder import load_env

        load_env()
        key = os.environ.get(KEY_NAME, "").strip()
    if not key:
        raise NoKey("no Anthropic key yet: run  uv run spy0dte-summary --key")
    return anthropic.Anthropic(api_key=key, timeout=120.0, max_retries=3)


def write(found: dict, client) -> dict:
    """Claude's summary of `found`: {"text", "model", "usage", "cost", "unmatched"}. Raises
    the SDK's errors, and RuntimeError when it gives no words."""
    sent = scrub(json.dumps(found, indent=1, ensure_ascii=False))
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        betas=BETAS,
        fallbacks="default",
        output_config={"effort": EFFORT},
        system=SYSTEM,
        messages=[{"role": "user", "content": f"The day's facts:\n\n{sent}"}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("Claude declined to write it")
    text = "\n".join(b.text for b in response.content if b.type == "text").strip()
    if not text:
        raise RuntimeError(f"no words came back (it stopped: {response.stop_reason})")
    used = {"input": response.usage.input_tokens, "output": response.usage.output_tokens}
    cost = (used["input"] * PRICE["input"] + used["output"] * PRICE["output"]) / 1e6
    return {"text": unscrub(text), "model": response.model, "usage": used,
            "cost": round(cost, 4), "unmatched": unmatched(text, sent)}  # fmt: skip


def message(written: dict) -> str:
    """What's sent: the words, and a note if a figure in them isn't in the day's records."""
    text = written["text"]
    if written["unmatched"]:
        text += (f"\n\n(Not in the day's records: {', '.join(written['unmatched'])}. The app "
                 "has the exact numbers.)")  # fmt: skip
    return text


def path_of(data_dir: Path, day: date) -> Path:
    return data_dir / FOLDER / f"{day}.json"


def keep(data_dir: Path, day: date, found: dict, written: dict) -> Path:
    path = path_of(data_dir, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    made = datetime.now(ET).isoformat()
    path.write_text(json.dumps({"day": str(day), "made_at": made, **written, "facts": found},
                               indent=1, ensure_ascii=False))  # fmt: skip
    return path


def day_of(now: datetime) -> date:
    """The trading day an evening run at `now` sums up: the latest one that has closed."""
    from spy0dte import holidays

    local = now.astimezone(ET)
    if holidays.is_trading_day(local.date()) and local.time() >= CLOSED:
        return local.date()
    return holidays.previous_trading_day(local.date())


def evening(data_dir: Path, record: dict | None, now: datetime, said, tell=None,
            client=None) -> None:  # fmt: skip
    """The evening run's step: the latest trading day's summary, kept and sent (`tell`), once
    a day (the run is safe to run twice). A missing key or a refused request is said
    (`said.problem`, no alarm), since it's only a courtesy."""
    import anthropic

    day = day_of(now)
    if path_of(data_dir, day).exists():
        said.note(f"{day:%A}'s was written already")
        return
    try:
        client = client or make_client()
    except NoKey as e:
        said.problem(str(e))
        return
    found = facts(data_dir, day, record, now)
    try:
        written = write(found, client)
    except anthropic.AuthenticationError:
        said.problem("Anthropic didn't accept the key: set it again with  uv run spy0dte-summary "
                     "--key")  # fmt: skip
        return
    except (anthropic.APIStatusError, anthropic.APIConnectionError, RuntimeError) as e:
        said.problem(f"Couldn't write it tonight ({type(e).__name__}: {e})"[:200])
        return
    keep(data_dir, day, found, written)
    if tell:
        tell("SPY bot: the evening summary", message(written))  # TITLE
    said.note(f"{len(written['text'].split())} words, about ${written['cost']:.2f}")


# --- the key ---


def setup_key(env_file: Path = Path(".env"), ask_hidden=getpass.getpass, make=make_client,
              log=print) -> bool:  # fmt: skip
    """Ask for the API key, try it on Anthropic's list of models (free), and save it in `.env`
    only if it works. It's never shown or logged."""
    from spy0dte.history import save_keys

    try:
        key = ask_hidden("Anthropic API key (it stays hidden as you paste it): ").strip()
    except (EOFError, KeyboardInterrupt):
        key = ""
    if not key:
        log("Nothing was saved: no key was pasted.")
        return False
    try:
        make(key).models.retrieve(MODEL)
    except Exception as e:  # noqa: BLE001 - the reason is shown, the key never is
        log(f"Nothing was saved: Anthropic didn't accept it ({type(e).__name__}).")
        return False
    save_keys(env_file, {KEY_NAME: key})
    log(f"The key works and is saved in {env_file}.")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="The evening summary, written by Claude")
    parser.add_argument("--key", action="store_true", help="paste the API key (stays hidden)")
    parser.add_argument("--day", type=date.fromisoformat, help="write this day's summary")
    parser.add_argument("--send", action="store_true", help="also send it to the phone")
    parser.add_argument("--facts", action="store_true", help="only print what would be sent")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    if args.key:
        setup_key()
        return
    day = args.day or datetime.now(ET).date()
    now = datetime.combine(day, datetime.min.time(), tzinfo=ET) + timedelta(hours=18)
    found = facts(args.data, day, None, now)
    if args.facts:
        print(scrub(json.dumps(found, indent=1, ensure_ascii=False)))
        return
    written = write(found, make_client())
    keep(args.data, day, found, written)
    print(message(written))
    print(f"\n({written['model']}, {written['usage']} tokens, about ${written['cost']:.3f})")
    if args.send:
        from spy0dte.notify import notify

        notify("SPY bot: the evening summary", message(written))  # TITLE


if __name__ == "__main__":
    main()
