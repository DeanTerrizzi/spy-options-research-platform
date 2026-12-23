# SPY Options Research Platform

[![Tests](https://github.com/DeanTerrizzi/spy-options-research-platform/actions/workflows/tests.yml/badge.svg)](https://github.com/DeanTerrizzi/spy-options-research-platform/actions/workflows/tests.yml)

A system that records the market for same-day SPY options (0DTE), paper trades about 130
strategies on it live, backtests every recorded day each evening, and runs a research program
on years of real option prices. It has a native Mac app, a background service, and a
Raspberry Pi that records alongside it as a backup.

It trades on paper only: no code here sends a real order. The research question is whether any
strategy makes money after trading costs. So far the honest answer is no. Most of the
engineering below exists so that answer can be trusted.

![A trading day in the app: the morning's plan, the day's paper result, related markets, and SPY's chart with every entry and exit](docs/screenshots/trading-day.png)

## At a glance

| | |
|---|---|
| **Built** | September to December 2026, 400+ commits |
| **Code** | About 76,000 lines of Python in 158 modules, plus 11,000 of HTML, CSS and JavaScript |
| **Tests** | About 1,190 tests (23,000 lines), run by GitHub Actions on every push |
| **Live data** | Every quote of SPY's same-day options, 15 strikes each side, since Sept 28, 2026 |
| **History** | SPY's minute candles since 2016; same-day option quotes by the minute, 2020 to Dec 2, 2026 (1,469 days) |
| **Strategies** | About 130: scalps, day trades, credit spreads, each paper trading in its own account |
| **Stack** | Python 3.12, FastAPI, pywebview, scikit-learn, the tastytrade API, vanilla JS, launchd, systemd, uv, ruff, pytest |

## What it does

- **Records the market.** It streams SPY, its same-day options, the VIX family, related
  markets, and SPY's order flow. When SPY moves near the edge of the strikes it watches, it
  follows to new strikes. It also saves pre-market data, news headlines with the time each
  was first seen, and economic releases.
- **Paper trades every strategy live.** Each strategy has its own simulated account, filled
  against live quotes with pessimistic assumptions. A risk guard enforces daily limits,
  pauses around high-impact news, and closes everything before the close.
- **Re-tests everything every evening.** A run of 47 named steps scores each strategy on
  every recorded day, picks the next day's strategies by walk-forward rules, grades data
  quality, fills gaps from the backup recorder, runs the research studies, writes a review of
  the day, and copies the day's data off the machine.
- **Runs a research program.** Each question has a plan written and committed before any
  result is seen, and is answered on years of real option prices (from ThetaData) replayed
  through the same trading engine.
- **Shows it all in a desktop app.** About twenty pages cover the day's plan, live positions,
  performance, a scoreboard, research findings, data health, a glossary, and a help page.

## Architecture

```mermaid
flowchart LR
  TT[tastytrade API<br/>streaming quotes] --> REC[Recorder]
  REC --> DATA[(data/<br/>CSV, JSON, npz by day)]
  REC --> ENG[Trading engine<br/>strategies, risk guard,<br/>simulated broker]
  ENG --> PAPER[Paper accounts<br/>one per strategy]
  PAPER --> DATA
  PI[Raspberry Pi<br/>backup recorder] -- Syncthing --> DATA
  SVC[launchd service] --> REC
  SVC --> NIGHT[Evening run<br/>47 recorded steps]
  DATA --> NIGHT
  NIGHT --> SCORE[Scoreboard, picker,<br/>report card]
  NIGHT --> RES[Research studies]
  THETA[ThetaData<br/>option history] --> RES
  NIGHT --> SAFE[Daily copy to<br/>Google Drive, verified]
  DATA --> API[FastAPI, read-only,<br/>localhost only]
  API --> APP[Mac app<br/>pywebview]
  API --> MENU[Menu bar item]
```

The trading code is `strategy.py`, `engine.py`, `risk.py` and the simulated broker. Backtests,
paper trading and any future live trading all use it, so a backtest and a live day differ only
in where their data comes from. The operator's manual is [docs/OPERATING.md](docs/OPERATING.md).

## Technical decisions

**One engine for backtests and paper trading.** There's no mode-specific strategy logic,
because a backtest that takes a different code path from live is the usual way backtests lie.
Over 29 days, a live paper trade came out $0.41 worse than the backtest of the same day.

**Fills are pessimistic on purpose.** Orders buy at the ask and sell at the bid, after 250 ms of
latency, with fees on every fill. Candles reach a strategy as late as they do live. A rosier
backtest would only produce false confidence.

**No look-ahead, by construction.** Indicators update one candle at a time. A headline counts
only from when the bot first saw it, plus a delay, never from its publish time. Every outside
feed (option flows, related markets, order flow) becomes usable a minute after its timestamp.
Research replays are held by tests to the full engine's own results.

**Research is pre-registered.** Each study's plan, with its rule and its bar, is committed
before any of its days are tested. Data is split by date into exploring years, checking years
and held-out years. A check runs once, and its result is kept and never re-run. Every extra
idea tried raises the bar for "beyond luck" (Bonferroni). Anything that skips trades is judged
against skipping as many at random, by day, because while the average trade loses, any filter
"improves" profit just by trading less.

**Results are cached against a fingerprint of the trading code.** Every saved result carries a
hash of the code that decides trades. Changing a report doesn't trigger re-scoring; changing a
strategy does, in parallel processes. A freeze on the trading code (`freeze.json`) is enforced by
a test, so a change can't slip in during a comparison period.

**Files, not a database.** Each day is a set of CSV, JSON and NumPy files: easy to inspect,
diff, back up and restore. Each finished day is zipped to Google Drive every night, and each
week two days are fetched back and compared byte for byte.

**Reliability on a laptop.** The bot runs as a launchd service on a Mac that sleeps. It handles
macOS's "dark wake" (the machine half awake with its processes paused) and tells a real wake
from a seconds-long one by a heartbeat. A Raspberry Pi records the same data as a backup, fills
the Mac's gaps each evening, and alerts a phone (ntfy) if the Mac goes quiet during the session.

**A desktop app with no build step.** A FastAPI server answers only on 127.0.0.1 and only to
this machine's host names, reads data only, and never touches credentials. The page is vanilla
HTML, CSS and JavaScript in a pywebview window. The Mac runs macOS 12, whose WebKit is years
behind Chrome, so a checker lays out every page in that engine at two window sizes. It reports
anything that overflows, any CSS the engine can't parse, and any script error.

**Written for an operator who isn't a developer.** Every alert, checklist warning and
notification has a Help entry saying what it means and what to do, and tests read the alerts
out of the code so none goes undocumented. Every term in the app has a glossary entry, and
tests check that each one exists.

**A public copy that can't leak.** This repository is a cleaned mirror of a private one
([`public_copy.py`](src/spy0dte/public_copy.py)). Each private commit is carried over with its
message and date, and nothing is pushed if the files or the message contain a credential's
value, anything shaped like a key, an email address, or a home folder.

## Testing

- About 1,190 pytest tests, written alongside the code: strategies, the engine and its fills,
  risk limits, every research study's rules, the evening run, the backup recorder's gap
  filling, the app's API, and the publishing check above.
- GitHub Actions runs `ruff format --check`, `ruff check` and the full suite on Linux from a
  clean checkout, with the exact dependency versions locked (`uv sync --locked`). A test may
  use only what's in the repository: no market data, no credentials, no network. Outside
  services are passed in, so tests can't reach them.
- Tests build New York times from one helper, so trading-day logic doesn't depend on the
  machine's time zone.
- `spy0dte-app --check` lays out the app in the target WebKit, as described above.

## What the research found

All at real option prices, after fees, judged out of sample:

| Question | Finding |
|---|---|
| Does any strategy make money? | No. The 116 strategies that can be replayed lost $174,013 together over 2023 to 2026, at one contract a trade. None made money beyond luck. ([report](docs/REPORT-2023-2026.md)) |
| Do they work on another market? | No. Unchanged on QQQ's same-day options over 2023 to 2026, the same strategies lost $488,632 together, in the same shape: the big days paid and the rest lost more. ([QQQ](docs/QQQ.md)) |
| Why not? | Same-day options are priced about right. An at-the-money straddle held from 9:46 to 3:45 came out about even at the midpoint over 968 days. Whoever trades pays the spread and fees. |
| What about the paper profits? | Forty paper days made +$142,000, all of it on four days of a 10% fall in SPY. The other 36 days lost $259 together. The bot behaves like about 23 straddles. |
| Can a big day be spotted early? | Partly. A 9:45 AM forecast is right about 7 times in 10, against 3 in 10 for any day, but the options already price it in. ([big days](docs/BIG-DAYS.md)) |
| Do better exits fix it? | No. On 2023 to 2024 at real prices, 350 exit rules (targets, stops, time stops, break-even stops) and each strategy's own choice from its past found nothing beyond luck. |
| Does machine learning help? | No. Its walk-forward trade filter has done no better than skipping as many trades at random. |
| What do broker fees do? | They cost $1.24 a round trip. That's about half of what the average replayed trade lost at the strategies' own exits ($2.60), and all of it at the exits traded now ($0.98), which were chosen partly from the same days. Without a commission the trades lose $1.44 or about break even, so cheaper fees aren't an edge. ([fees](docs/BROKER-FEES.md)) |
| Do published stock patterns still work? | Mostly not. The typical one of 207 made 0.41% a month in its paper's years, 0.17% after publication and 0.14% since 2016, in bigger stocks and before any costs. ([patterns](docs/PUBLISHED-PATTERNS.md)) |
| Is there money in trades somebody has to make? | A little at most. Treasuries held over each month's last three trading days passed their one check: +0.15% a month after costs over 95 months. About half of it came in 2019 and 2020, and since 2021 it's within luck. Trading ahead of fund rebalancing made nothing after costs since its paper's data ended in March 2023. ([forced flows](docs/FORCED-FLOWS.md)) |
| One profitable strategy? | Twelve ideas, each written down before testing. Eleven failed on the exploring or checking years. The one that passed its check lost money in every held-out year (2020 to 2022). ([The One](docs/THE-ONE.md)) |

The [roadmap](docs/ROADMAP.md) says what comes next. The shares desk, a forward test of nine
published dip-buying rules held for days in SPY's shares (where costs are tiny), started on
Nov 23, 2026. The [wider desk](docs/WIDER-DESK.md) gives those rules and the calendar rules
more room from Dec 23, 2026: four index funds, each family judged once in December 2030. Each
rule was written before its first day, and the plan says the likely verdict is "unclear".

## Screenshots

| | |
|---|---|
| ![Performance page](docs/screenshots/performance.png) **Performance**: every paper trade after fees, and the fixed bar for real money | ![Strategies page](docs/screenshots/strategies.png) **Strategies**: the report card, look-alike groups, and whether past winners keep winning |
| ![Exit lab](docs/screenshots/exit-lab.png) **Exit lab**: 840 exits replayed on every entry signal | ![Calculator](docs/screenshots/calculator.png) **Calculator**: what an account would have become, cash constraints included |
| ![Data and service](docs/screenshots/data-and-service.png) **Data & service**: each day's recording, backup and evening run at a glance | |

## How it was built

I built this with [Claude Code](https://claude.com/claude-code), Anthropic's AI coding agent,
as the main programmer. My part was the direction:
- what to build and in what order;
- the research questions and what counts as evidence;
- the rules the project is held to;
- reviewing results;
- running the system every trading day.

Claude Code wrote most of the code and tests, to those rules. [CLAUDE.md](CLAUDE.md) is the
rulebook the agent works from: what's off limits (look-ahead, rosier fills, loosening a bar
after the results are in), how research is judged, and how each part of the system works.
Commits it co-wrote say so.

## Not included

- Credentials (`.env`: the broker's OAuth tokens, data-vendor keys, notification topic) and
  personal settings.
- Recorded market data (`data/`) and the purchased option history, which is licensed.

The tests run without any of it:

```sh
uv sync
uv run pytest
```

Paper trading live needs a tastytrade account. Nothing here is investment advice.
