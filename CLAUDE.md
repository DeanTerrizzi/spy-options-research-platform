# Notes for Claude

A bot that scalps 0DTE SPY options. Read README.md for what it does and how it runs.

## Current state

- It paper trades only: `SimBroker` fills simulated orders against live tastytrade data.
  No code sends real orders. Don't add any without the owner explicitly asking for it.
- A launchd service (`src/spy0dte/daily.py`, label `com.spy0dte.daily`) runs the paper
  trader on weekdays during market hours. After changing code it runs, apply the change
  with `uv run spy0dte-daily install`, which restarts it. Check it with
  `uv run spy0dte-daily status`. It runs `spy0dte-paper --auto`: the strategies in
  `data/picks.json`, each in its own account. After the close it runs `spy0dte-pick`, which
  backtests the day for every strategy (`scoreboard.py`, cached by code fingerprint) and
  picks the next day's by walk-forward rules (`picker.py`). The report card
  (`report_card.py`) grades each strategy from the scoreboard's days; with every strategy
  trading, the ones graded losing are skipped once its own walk-forward check trusts it.
- The Mac is a laptop that sleeps, and the bot only runs while it's fully awake. The owner
  set it to wake itself on weekdays at 8:00 (System Preferences, not ours to change); the
  service holds an awake Mac from 7:00 until the bot starts (`awake_until_start`), and
  wakes one that's only half awake, a "dark wake", from 8:00 to the close (`wake_fully`,
  before the lock, since `caffeinate -i` doesn't hold a dark wake open: 2026-10-12). Judge
  a morning by the Mac's own log (`pmset -g log`: "Wake" against "DarkWake"), not by
  whether the service's lines are there. `spy0dte-daily wake-test` arms one real trial.
  A sleeping Mac also wakes for seconds looking fully awake (a notification lights the
  screen; Siri mishearing did it three times in half an hour), so the service goes by how
  long it has started every minute without a break (`beat`): one that has only just woken
  is woken fully too, and only one awake a few minutes (`UP_FOR`) says it's up to the
  backup recorder (`up_for_the_day`), which tells the owner's phone at 8:15 if it hasn't:
  see The backup recorder. At that moment the Mac also tells the owner it's up, once a
  morning, and whether it's on the charger (`_say_up`): they aren't always beside it, and
  silence was the only sign. While the bot runs launchd starts no second copy, so the
  running one looks instead (`_watch_health`, at once after a sleep: `_nap`). Tests run
  as if not on a Mac (`conftest.not_this_mac`): one of the waking says it is, and hands in
  what the Mac would answer.

## The evening run

`picker.evening` is the run after the close: the backup recorder's gaps, the scoring and
the picks, then every analysis and the housekeeping. Each step is a `with run.step("what
it does")` of `nightly.Run`, which times it, records it in `data/nightly/DAY.json` after
every step, and catches what it raises; only steps marked `must` (the scoring, the picks)
stop the run. A new nightly job goes in as its own step, worded as what it does ("grade
the strategies"): never a bare try/except that only prints, which is how failures went
unseen. A step that handles a trouble itself reports it with `said.problem(...)` (shown,
no alarm); a raised error is a failure, and the owner is told when the run ends. After
changing the run, try it once for real (`uv run spy0dte-pick`, outside market hours).

Its last step, "write the evening summary" (`evening_summary.py`, 2026-11-29, at the owner's
asking), has Claude put the latest closed trading day in a few plain sentences for the phone
("SPY bot: the evening summary"), once a day. Its inputs and limits:
- **The facts** are read with the app's own functions (`facts`): SPY's day, the paper results,
  the morning's plan, the day's messages, the run's record, the data's grade, the checklist and
  tomorrow's calendar.
- **The model** is `MODEL`, with the owner's key ANTHROPIC_API_KEY in `.env`, set by
  `spy0dte-summary --key` from a hidden prompt: never read or print it.
- **Kept honest:** Claude is told to use only the facts, with no advice, forecasts or causes the
  facts don't show. Each dollar figure in its words is looked for among them (`unmatched`), and
  the owner's name and home folder are taken out of what's sent (`scrub`).
- **No alarm:** a missing key or a failed call is a `said.problem`. It describes and changes no
  trade. Each summary is kept in data/summaries/DAY.json.

The step before the safe copy, "review the day" (`day_review.py`, 2026-12-22, the owner: "in the
future I want the analysis and research automated"), does what docs/DAY-REVIEWS.md did by hand:
- **What it reads:** only what the bot and the run already saved (big_move_days' case, the night,
  the forecasts and the flag's forward record, the paper trades, costs, reconcile, quality,
  messages, the run's record so far).
- **Like for like:** each strategy's own exits are replayed once a day and kept (`exits_live.own_of`,
  shared among processes: the same results).
- **Kept:** data/reviews/DAY.json (`FORMAT`), worded when read (`sections`) for the Today page's
  card (`/api/review`) and the evening summary. The reviews by hand are in data/reviews/by-hand/.
- **Kept honest:** hindsight is labeled as such, and a review never changes a rule. A stretch of days
  worth writing up still goes into docs/DAY-REVIEWS.md.

## Strategies

Strategies subclass `OptionScalper` (`strategy.py`) and implement `find_setup`; the list
lives in `strategies.py`, and `uv run spy0dte-compare` backtests them all. Each has a
`style` setting: "scalp" (minutes) or "day" (`daytrade.py`, held up to hours). Trailing
stops are the shared `trail_r` setting, off by default for scalps; `--trail` on
compare/backtest tests it, `--hours` tests `entry_windows` presets (`HOURS`), and `--risk`
tests `RISK_PROFILES` built from the shared risk controls (`target_scale`, `stop_scale`,
`premium_target`, `premium_stop`, `strike_offset`, `entry_at_mid`). Credit spreads
(`spreads.py`, style "spread") trade `SpreadOrder`s: legs fill together at natural prices,
`RiskGuard.check_spread` refuses any sold option not covered further out in the same order,
the engine counts a spread's legs as one `Trade` (symbols joined with "/"), and options
still held after the close expire at intrinsic value (`TradingEngine._expire`). Keep
`vwap-pullback` unchanged as the baseline.

A day's exits can be chosen from a strategy's past (`exits.py`, from 2026-10-28, at the
owner's asking): every 21 trading days the evening run keeps reward_risk's walk-forward choice
(`choose_exits`) in `data/exits/DAY.json`, DAY the first day it trades, never changed once
that day has begun, and a day trades the latest choice made for it or before. Live
(paper.py) and every backtest of a day that's set against the scoreboard (the scoreboard
itself, cost_ideas, ml's re-runs) build strategies through `exits.in_force`/`exits.maker`,
so the two stay alike: a new one must too. The research replays (history, reward_risk,
research, edge) follow the strategies' own exits; keep it so, or the walk would judge its own
choices. Spreads, strategies built in the app, the baseline (`exits.BASELINE`) and the five
with their own `manage` keep their exits (`exits.changes`): the minute history follows only
`trail_r`. A cheaper way of trading the cost ideas switch on rides along the same way: from
its first day `exits.in_force` gives each strategy it was judged on its settings too, under
"settings" (`exits.cheaper`, applied by `maker` for every one of them, own exits or not).

From 2026-11-09 every strategy is a day trade that exits on its reward : risk (the owner's
choices of 2026-11-06 and 07: "focus less on scalping and more on day trading", and on reaching
the exit by R:R, not on how long a trade is held, for the bot and the research alike): its own
stop at 1R, a target of 1, 1.5, 2 or 3 R or none, and nothing else but the close (no time limit,
no trailing stop). The walk chooses each followable strategy's ratio from its past among those
(`reward_risk.CHOSEN_AMONG`); the rest trade 2:1 (`exits.RR_FALLBACK`, fixed before looking);
those that move their own stops keep doing so under the target. Spreads, the app's strategies,
the baseline and Dean's Strategy keep their exits. On 2026-11-07 the owner chose 2:1 for every
strategy instead; on 2026-11-08, before any day traded it, they asked for each strategy's own
chosen ratio back, so the walk's choice trades from 2026-11-09 as first planned. A new strategy is a day trade (style "day"); research ideas
are day trades in SPY's same-day options held for hours, not scalps.

`exits_live.py` (2026-12-22, at the owner's asking; docs/EXITS-LIVE.md) sets the chosen exits
against each strategy's own on every live day from 10/28, both from today's code on the same
recordings. Over the 38 days to 12/21 the chosen ones came out +$152,000 ahead, beyond luck by
day. They're the same bet made about 3.8 times bigger: more lost on most days, far more made on
the busy ones, in busy weeks. It only describes; it changes no exit.

Every indicator lives in `indicators.py`, updated one candle at a time. Every strategy
keeps the 30-minute trend (`self.htf`, a `TrendTracker` seeded each morning from earlier
days' 30-minute closes) and the Choppiness Index (`self.chop`), behind the shared filters
`htf_filter`, `max_chop`/`min_chop`, and the green-day lock `lock_profit_at`. Strategies built
around one indicator subclass `IndicatorStrategy` (`oscillators.py`): it keeps the
indicator, its value a candle back (for crossings), ADX, the trend, and a swing stop, so a
new one mostly writes `signal`. Confluence votes are in `confluence.py` (`INDICATORS`).
Each strategy needs a `- name: description` line in the `strategies.py` docstring (the
app shows it) and its module a family in `FAMILIES` (`app/server.py`). The scoreboard
scores strategies in parallel processes (`scoreboard.workers()`), since every trading-code
change rescores every recorded day. Judge changes on many trades (100+) and on days
not used for tuning; a handful of trades says almost nothing.

`internet.py` holds what traders on Reddit and the sites around it talk about most that
wasn't here (2026-10-28, at the owner's asking): the ICT Silver Bullet, the 10 AM reversal,
Turtle Soup at yesterday's high and low, Ripster's EMA clouds, and two r/thetagang spreads
(the daily put spread, Sandvand's breakeven iron condor). Each follows its most common
published description, written down before testing; keep them so (a version tuned to look
better is a new strategy, judged on days after). Reddit blocks Claude's research tools: don't
route around that (mirrors, proxies); work from sites that describe it, or posts the owner
pastes.

`tradingview.py` holds the TradingView indicators the owner sends, one at a time (2026-11-09 on;
docs/TRADINGVIEW.md): open-source ones ported line for line into `indicators.py` (credit the
author; paid ones only approximated from their descriptions, never hidden code; don't fetch
TradingView's script pages, its robots.txt forbids them), fed regular-hours candles only
(`_regular_hours`), as a chart counts them. `tv_tuning.py` and `tv_pairs.py` searched their
settings, and pairings with strength readings (`Gauges`), on the exploring years with the real
option quotes (docs/TRADINGVIEW-TUNING.md, -PAIRS.md); every finalist failed its check. The six
paired finalists (`tradingview.PAIRED`) paper trade from 2026-11-10 as a forward test, its rule
written first in -PAIRS.md: they keep the exits their search chose (`exits.PAIRED_FORWARD`, in
`OWN_EXITS`), and each is judged once, at its 100th trade or on 2027-11-09. Don't change them
meanwhile: a changed version is a new strategy. `tv_combos.py` (2026-11-10, -COMBOS.md) searched all
nine ports' signals filtered by each other's readings (`TvGauges`); its 15 finalists
(`tradingview.COMBOS`, unregistered) all failed their check, so 2025-2026 are spent for these
indicators too: a new idea needs 2020-2022 (only for a version that passes) or days to come.

## 23-hour trading

From Sunday 2026-12-06 at 9 PM ET, Nasdaq and NYSE Arca (SPY's exchange) plan to trade 23 hours a
day, five days a week, pausing 8 to 9 PM; SPY's options keep 9:30 to 4 (docs/EXTENDED-HOURS.md,
the audit, 2026-11-30, at the owner's asking). The bot trades the regular session only.
- **Its hours:** from tastytrade's regular `open_at`/`close_at`, with the extended hours kept apart
  as `close_at_ext`. `paper.early_close` refuses a close later than 4 PM.
- **The night:** the evening step "keep SPY's night" (`overnight_session.py`) keeps SPY's and QQQ's
  minutes from the last close (`holidays.last_close`) to 9:30 in data/overnight/. The minute history
  keeps only 9:00 to 4:15. From 12/7, a night without SPY trades is said as a problem.
- **Keep the old windows:** a reading built on the old hours (the pre-market from 4:00, after hours to
  8 PM) keeps its window, so it reads as it was trained.
- **New readings:** a reading of the night is new research, judged on days to come with its plan
  written first.
- **What the night tells** (`night_study.py`, docs/OVERNIGHT-SESSION.md, its plan written first,
  2026-12-22): the night's range and volume against the 20 nights before, with the 9:45 flag's
  chance, against the flag alone. It's futures_morning.py's test, judged once at 60 days from
  12/23 (about late March 2027) by the evening step "set SPY's night against the big-day flag",
  which tells the owner ("SPY bot: SPY's night and the big-day flag").
- **On the Today page:** "SPY's night" card (`/api/night`, `night_study.reading`), information only.
  It reads the evening's whole file, or before then the morning's look: the service fetches the
  night so far from 9:00 until the bot starts (`daily._night_if_due`, `overnight_session.morning`,
  into data/overnight/morning/), 15 minutes late as Alpaca's free minutes are.

## Economic news

`news.py` downloads the week's US events (ForexFactory's unofficial feed) into
`data/events.csv`; `RiskGuard` pauses entries around high-impact releases during market
hours and the engine flattens as a pause begins. Pauses less than `news_pause_join` apart
are one (`risk.pause_windows`, which the app's game plan shows too): on 2026-10-28 six
trades opened between the Fed's 2 PM pause and its 2:30 one, only to be closed at 2:25. Backtests must load the same saved
events (`run_many(news=...)`) so they pause as the live bot did.

`headlines.py` collects RSS headlines (the service does it, from 4 AM on weekdays) into
`data/headlines/`. A headline is usable only from `seen + HEADLINE_DELAY`, never from its
publish time; keep it that way, or backtests would know news before the live bot could.

`overnight.py` builds the morning briefing at paper-trader startup (futures, SPY after
hours/pre-market, VIX, headlines) into `data/briefings/`; strategies see it only from its
`made_at`. The service's pre-market snapshots (`--early`, 7:00-9:10 AM) go to
`data/briefings/early/` for the app only; keep them out of trading and backtests. `moves.py` spots sharp intraday moves and looks up headlines live; it never
affects trading directly (the shock strategies detect shocks from their own candles).
`flows.py` serves the recorder's per-minute option volume/open interest to strategies
(`ctx.flows`), each snapshot usable from a minute after its time. `markets.py` does the same
for related markets' 1-minute candles and SPY's order flow (`ctx.markets`), each usable a
minute after it ends; `cross_market.py` and `order_flow.py` trade on them, and
`option_activity.py` on the flows' volume and implied volatility (out-of-the-money bursts,
the put/call ratio, the skew between puts under SPY and calls over it). Their thresholds
were set from the readings' own range on the recorded days, never from trade results.

## Data

Record more than current strategies need: a day not recorded is gone. The live feed
(`recorder.py`) streams the same-day options of the 15 strikes each side of SPY at the start,
and the strikes nearest it again whenever it comes within `FOLLOW_AT` of their edge
(`strikes_to_add`, from 2026-11-09: on 2026-11-05 SPY fell below them all). It also
saves VIX/VIX1D/VIX9D (as quotes, bid = ask = level), per-minute option
Greeks/volume/open interest, SPY pre-market, and daily history. SPY's daily bars
are built from 30-minute candles because tastytrade's daily SPY candles skip days. The
extras are wrapped in `extras_guard`: they must never take down the price feed. For
research it also saves SPY's order flow (`data/flow/`: buy vs sell volume every 5
seconds, estimated from trade updates against the quote), its top of the book (`data/book/`, from
2026-11-24: the best bid and ask and the shares at each, once a second, `TopOfBook`; the owner
asked about Level 2, which tastytrade's feed doesn't have), its option market (`data/underlying/`: IV, put/call
volume; never written, found 2026-11-28: tastytrade's feed doesn't send the Underlying event it waits for), and related markets' 1-minute candles (`data/context/`, `CONTEXT_SYMBOLS`). For
research on swing trades (held for days; nothing trades them yet) it records the options of
the next Friday expiry at least 5 days out and the next two monthly expirations at least 14
days out, 15 strikes each side of SPY, every five minutes (`data/swing/`, `SwingStats`):
the same contracts day after day, so a trade held for days can be priced when it's sold.
Which ones is `swing_picks.py`'s to say, a small module outside the trading code (changing
it starts no new run), which the recorder imports; they're kept in their own symbol map
(`LiveFeed._swing`), so they never enter the quotes the bot trades from. The same way, from
2026-11-09 it keeps every option 1 to 7 days out, bid and ask once a minute (`data/near/`,
`NearStats`, `swing_picks.near_expiries`), for the days-to-expiry test (docs/DAYS-TO-EXPIRY.md,
dte.py, with ThetaData's since 2020 in data/thetadata/near/).
From 2026-11-17 the evening step "keep the night's futures" (`night_watch.keep`) keeps the
one-minute candles of 30 futures (`PRODUCTS`, from the owner's "as much data from around the world
and in the US as possible": US stock indexes, VIX, Treasuries from 2 to 30 years, seven currencies,
metals, energy, bitcoin and ether, grains; each its `active_month`, from tastytrade, read only) in
`data/futures/DAY.csv`: what led into that trading day and the day itself, 4 PM to 4 PM (`span`).
tastytrade gives the last 8,000 minutes (about 5½ days), so a night not kept within that is gone; a
product goes into a day once, only when the fetch covers all of it, and one added to the list is
added to the days still within reach (`REACH`).
`databento_book.py` (2026-11-23, the owner's Databento account and its $125 of free credits: "buy
as much level 2 SPY data ... working our way backwards") bought SPY's order book on NYSE Arca
(MBP-10: every change to the top ten levels, about $2.20 to $2.50 a day), regular hours only, back
from 2026-11-20 while all bought stays within `BUDGET` ($120, so the card on file is never
charged), each day priced first. A day is noted in `data/databento/ledger.json` before its
download, and one that fails stops the buying until `--retry`. Each day is settled before the
next: summed to one row a second here (`data/databento/ARCX.PILLAR/book-1s/DAY.npz`, `condense`),
and its raw file copied to the owner's Drive (`ARCHIVE`), checked by MD5 there, then deleted here.
The key is DATABENTO_API_KEY in `.env`, set from a hidden prompt (`--key`): never read or print
it. data/databento/ is out of the safe copy. Bought data: once the credits are spent, more costs
the owner money, so never buy past `BUDGET` without their word.
`quality.py` checks each finished day nightly (session gaps, stale near-the-money
options, bad or jumping prices, candles against quotes) and grades it good/usable/poor,
and measures how late the live bot's candles came (`candle_delay`, from its log: a late
candle is saved with its true time, so no file shows it). A day they came late
(`late_candles`, 2026-10-12 and 13: 15 minutes, the account had no live data) is left out of
the live-against-backtest check and the model's live record, not of the grades, which
replay the whole recording; the real-money bar's "runs the whole day" line still counts it;
`costs.py` splits each day's paper fills into the result at the midpoint, the spread paid,
and fees, from the recorded quotes, and places each trade by the option's price and by the
time it was held (`by`; raise `VERSION` when a group or what's saved changes), and splits
each trade's result at the midpoint by the Greeks, minute by minute (`greek_split`: delta,
gamma, time, vol, and `other` so the parts add up to it exactly; a sold leg counts against
it). Hold time is
a result, not a setting: describe it, never recommend from it. Both only measure; neither
touches trading.
`safe_copy.py` zips each finished day's files (anything with the day in its name, minus
what the nightly run rebuilds: `NOT_COPIED`) to a folder or an rclone remote (the owner's
Google Drive) off this disk; a new recording folder is copied without changes there,
but a derived one (rebuilt nightly) must be put in `NOT_COPIED` before it's first filled: on
2026-11-04 the time of day's folder, a file for each day since 2023, sent 911 needless zips
to the Drive. Weekly, `verify` fetches two day zips back and compares them byte for
byte with the files here (only days whose copy is current, so a difference is a real
fault); a mismatch fails the evening run's step. rclone's config
(`~/.config/rclone/rclone.conf`) holds the owner's Google token: never read or print it,
as with `.env`.

## The backup recorder

A Raspberry Pi 3 (`pi@spybot-pi.local`, the Mac's key logs in; its address is kept in
`data/backup/recorder.json`) runs `spy0dte-daily run --record-only`, and Syncthing sends its
`data/` one way into `data/backup/pi/`. `backup.py`: `update` fills the Mac's gaps from it
before the scoring, the Mac's own rows first. The evening run waits (once a day) for the
Pi's day when the Mac slept through the close, and at its end tells the owner if that day
is `short`: a day is whole only when each of its four files was written up to the close
(`closes`, from `sessions.csv`), because a copy that arrived mid-session ends earlier. A
file neither machine has, of a day the Mac recorded itself, was the feed's to send
(`fed_neither`: no order flow came on 2026-10-12): the wait still asks for all four, the
note and the Track record spare it, and `quality.py` says it of the day.
`health` (the app's checklist) goes by the Pi's last sign of life, with a few minutes'
grace after this Mac wakes (`plan.woke`). `sync_code` sends changed code each evening,
staged in `.next/` and swapped in by `place_script` only if it imports there and the Pi
isn't recording; whole files (`-W`), because this Mac's rsync 2.6.9 and the Pi's 3.x
disagree on a changed file sent as differences beside `--link-dest`. Never send `.env`:
the owner copies it by hand. The other way round, the Mac's service tells the Pi it's
running every minute of the session (`backup.say_alive` touches a file there over SSH), and
before it from 8:00 on a trading day unless it's only half awake (`daily.up_for_the_day`).
The Pi's service tells the owner's phone if there's been no word by 8:15, if the bot hasn't
started by 9:25, or if it goes quiet before 3:45 (`daily.mac_alert`). Outside the session
the Pi looks only before it, and only the 8:15 kind goes by `holidays.py`: a holiday, or
the afternoon of a half day, must not raise one. `docs/pi-looks-after-itself.sh` is what's
set up on the Pi itself (watchdog, weekly update, services off): change the Pi through it,
so a rebuilt card gets the same. Through the night (4:05 PM to 9:10 AM while futures trade) the Pi's
service also runs the futures watch every 5 minutes (`daily._night_watch_if_due`, its own process;
`night_watch.tick`): S&P futures 1% from the last close (`holidays.last_close`: 1 PM after a half
day) and each 1% beyond, Nasdaq futures 2%
and beyond, or S&P futures 0.75% within half an hour, each once a night ("SPY bot: futures
overnight", with the hour's market headlines; what it saw in `data/night-watch/DAY.json`). Those
levels were set from the recorded nights' own range, never from trade results; it's news only. Each evening `check_health` asks the Pi's machine how it
is in one SSH call (`HEALTH_SCRIPT`: read-only there): heat, the firmware's count of weak
power and slowing down (now, and since it started), room, memory, and its clock against
this Mac's.
Readings are kept (`data/backup/health.json`); `troubles` words what's wrong, the
checklist shows a line only then (`device`), and the owner is told when the troubles
change, not every evening (`tell_of_health`).

## The app

`src/spy0dte/app/`: a FastAPI server (read-only over `data/`, bound to 127.0.0.1, never
reads `.env`) plus a vanilla HTML/CSS/JS dashboard, shown in a pywebview window
(`uv run spy0dte-app`). Data from files (headlines, names) goes into the page as text, never
HTML. Colors are CSS role tokens with light and dark values; candles and P&L are blue up /
red down, and P&L always shows its sign. Chart studies (`/api/studies`) are computed by
`indicators.py`, so the chart shows what strategies see. They and the game plan's key
levels (`app/plan.py`, `/api/plan`: known by the open, except the straddle's expected move
from 9:45) are drawn in one validated hue (aqua) plus neutral dashed and dotted lines, each
labeled. `window.py` dresses the Mac window (full-height
translucent sidebar, Go/Window menus); a web view gets every click, so elements marked
`data-drag` (the headers) drag the window, minus the buttons and fields inside them, which
the page reports to the window. Keep controls inside those headers as real buttons/inputs.
`glossary.py` holds every term the app uses, each defined in a sentence or two as this bot
does it (its fills, limits and grades), for the Glossary page; a label marked
`data-term="id"` shows its entry on hover and opens it on a click (a test checks every
such id exists). When a limit, grade or rule a definition states changes, change the
definition; when the app gains a term a newcomer wouldn't know, add it. A new page's
`<section class="view">` goes inside `<main>`, or it won't scroll with the rest. A long
page's header has a "Jump to" list (`select[data-jump]`) filled from its cards' `h2`
titles, so give a new card one. The page's own files are served `no-cache`
(`FreshFiles`), so the window shows changed code as soon as it's reopened; keep it so.
`guide.py` is the Help page ("What to do when…"): for each alert, checklist warning and
email, what it means, how soon it matters and the steps, written for an owner who isn't a
developer. Each entry names what it answers for (`alerts`: the kinds given to
`daily.alert_once`; `checks`: the labels `plan.checks` adds; `titles`: notifications'
titles), and a test reads those out of the code: a new alert, checklist line or
notification needs its entry, and a changed one its entry changed. State only what the
code does (the times, the limits, the button names), and check a step works before
writing it. A checklist line at "warn" or "bad" links to its entry by its label.
The tour (`TOUR` in `app.js`) walks the pages in order with a sentence or two each; a test
checks that each step's page exists and that every page in the sidebar is on it or named in
a step. A new page needs its step, or its name in one, and a page whose purpose changes
needs its sentence changed.
The Yesterday tab (2026-11-13, at the owner's asking) is Today's page on the trading day
before (`status`'s `previous_session`, from holidays.py), not a page of its own: `openDay`
sets the day and `markDayTab` lights the tab that names the day shown. Any past day there
gets its game plan as it stood that morning (`plan.past_plan`, `/api/plan?day=`): the levels
known by the open, the 9:45 straddle and dealers' gamma, the strategies the bot started with
(`load_trading`, never today's choice), the forecasts with what came, and no checklist.
The week on a page (`server.weekly_report`, `/api/report`, the view `report`) is the one
thing meant to be printed: it gathers the weekly review, each day's costs and track
record, the week's commits and the real-money bar, and judges nothing itself. `.report`
sets the light color roles for itself, so it's a white sheet on the screen in either theme
and on paper; the print rules (under `body.on-report`, set by `show`) hide everything
else. The window prints through pywebview's own handling of `window.print()`. Check a
change to it as a printer sees it (headless Chrome's `Page.printToPDF`), not only on screen.
The Data page's Track record (`server.track_record`, `/api/track`) only gathers what the
nightly checks already found for each day (`quality.py`'s gaps and grade, `backup.py`'s
comparison and fills, `nightly.py`'s record), so it can't disagree with them: add a count
by reading a record that exists, never by judging the day again there. Its marks differ
by shape as well as color. The one thing it adds is whose gap it was: a gap in SPY's quotes
that the backup recorder has too, with prices either side, was the feed's (`_feeds_gaps`),
and the Mac's row says so and stays whole. The real-money bar's "runs the whole trading
day" line (`readiness.own_gaps`) still counts such a gap: changing that is the owner's call.
Every notification goes through `notify.notify`, which also keeps it (`record`:
`data/messages/DAY.jsonl`, only where the data folder already exists, never raising); the
Messages page lists them (`notify.sent`, with the backup recorder's own from
`data/backup/pi/messages/`) and links each to its Help entry by how it begins
(`guide.for_message`, the entries' `said`). So send through `notify`, never around it, and
when an alert's wording changes, change its entry's `said`: a test sends each real alert's
words through it.
The Swing trades page (`view-swing`, `/api/swing`) and the Performance page's cheaper-ways
card (`/api/cost-ideas`) only read what the evening run keeps (swing.py's two files,
cost_ideas.py's summary); the page has no shortcut key, as the Go menu's numbers are taken.
The Calculator page (`view-calculator`, `/api/calculator`, `app/calculator.py`; 2026-11-17, the
owner: "put in a certain amount of money ... see how much I would've made depending on the timespan
... pick the strategies, or select all or none") says what a sum of money would have become trading
the strategies chosen over the days chosen, from the replay at real option prices (day_kinds.py's
days, read as that page reads them) or the paper trading's fills: each trade's one-contract result
times the contracts asked for, the same or growing with the account (`sized`), the account stopping
for good once empty or past the most to lose (Ready for real money's two numbers stand in until
others are typed; a most to lose of all the money or more is the same as none), against SPY held
from the first open. Every trade is paid for from the free cash when it opens (`account_day`;
2026-11-20, after the owner's $1 bought options): an option ties up its cost, a credit spread its
width, until it closes, and one the cash can't pay for is bought in fewer contracts or skipped. The
replay keeps results, not prices, so a trade there costs the at-the-money option's ask that minute
(`atm_costs`: the dearer of call and put, real two-sided quotes only) times what the strategy's own
paper fills paid against it (`cost_scales`: a lotto buyer pays about 0.3 of it), both kept nightly
by the step "price the calculator's options" (`keep_costs`, `COSTS_FILE`); paper trades cost their
own fills. Each strategy shows its part of this account (`account`: its trades the money paid for,
at the contracts it could pay for; the chosen ones add up to the account's result) beside what it
made on its own, money no object; and the summary's `free` is the chosen ones' money-no-object
result and worst fall, which says why an account too small to ride that fall out ends far below
them (2026-11-21, the owner's "weird values": $2,000 at 35 contracts went all-in on every trade).
A risk budget (`risk`, in percent; 2026-11-28, from a ChatGPT review the owner shared) lets a trade risk at most that share of the balance the evening before, a contract risking what it ties up; a trade where even one contract is over it is skipped (`over_budget`). It only reads and describes. Choosing by the same days is hindsight, and the page says so; its
honest way to choose is by as many days just before (`before`, "The 10 best of the days before":
up to ten of those that made money then). Its days are picked in its own calendar (2026-11-21, the
owner: only "dates available with data", the rest "grayed out"), which offers only the source's
days (`kept["dates"]`); a first day picked after the last moves the last to the latest day kept,
and the other way round. It lives in `app/`, outside the trading code's fingerprint.
The Today page's Every timeframe card (2026-11-23, the owner: patterns "from 1 minute charts to
monthly charts and yearly charts"; `timeframes.py`, `/api/timeframes`) shows SPY on 1, 5 and 15
minutes, an hour, a day, a week, a month and a year: each one's trend (its 20- and 50-bar
averages), its last finished bar's patterns (`flags_of`, from that bar and the ones before only),
RSI, and where the bar still forming is against it. Beside each it shows how often the next bar
closed higher after the same before (`rates`, the evening step "describe every timeframe's
patterns", kept a week). A minute to a day come from SPY's minutes since 2016, weeks to years
from the S&P 500's closes since 1975 in SPY's terms. Under `TF_FEW` (30) times before it says too
few. It describes and judges nothing: whether a pattern tells anything is the research's to say.
The day row alone adds the one thing the research found (`_next_session`, from
timeframe_study.py's check): which of the six day-before patterns that passed are on, and whether
sessions after them ran bigger or smaller. It's a size, never a direction.
`menubar.py` is the bot in the Mac's menu bar, its own small program at every login
(`spy0dte-menubar install`, a launchd agent): the state, the day's paper result, the
checklist's first problem. It reads `data/` with the app's own functions (`server.status`,
`plan.checklist`) so the two can't disagree; keep it that way, and keep it to reading.
After changing it, `spy0dte-menubar install` again restarts it; quit from its menu, it
comes back when the app next opens (`menubar.ensure`). In an `NSObject` subclass,
a method that isn't one of AppKit's own messages needs `@objc.python_method`.

Everything that can be clicked shows the hand, everything else the arrow (the owner's choice,
2026-11-12): one rule at the end of `app.css` lists what's clickable (buttons, links, `tr.clickable`
rows, heat-map cells...). A new clickable thing that isn't a button, a link or a `clickable` row
needs its place in it.

The window's engine is the Mac's own WebKit: on this Mac (macOS 12) Safari 15.6's, years
behind Chrome. It drops CSS it doesn't know without a word (`color-mix()`, nesting,
container and range media queries, `text-wrap`, the `text-decoration` shorthand beyond the
line), lacks newer JavaScript (`toSorted`, `Object.groupBy`), and gives buttons, lists and
fields a 2px margin of its own (reset at the top of `app.css`; keep it). So a page checked
only in Chrome can be wrong in the app. After changing the page, run
`uv run spy0dte-app --check` (`app/check.py`): every page in a WebKit view that's never
shown, at the window's usual and smallest sizes (`SIZE`, `SMALLEST`), listing what's wider
than its page or card, what the stylesheet says that this WebKit doesn't understand, and
every script error or failed request; a test runs it on one page. A page that isn't shown
isn't drawn, so charts stay blank there: it checks layout and scripts, not pictures. For
pictures headless Chrome is still right, with the page's own scrollbars left on (they take
10px here, as in the app).

The scoreboard fits its card at any width: its name column takes what's left
(`width: 100%` under a small `max-width`) and other columns go in steps as the window
narrows (the media queries beside it), so a new column needs its place in those steps. A
strategy page's tools wrap under a long name, and `--head-h` follows a header's height.

The server listens on the app's own port (`PORT`): a web view keeps what the page remembers
(`saveSetting`, in `localStorage`) per address, port included, and on a new port at every
launch the app forgot it all. It answers only to this Mac's names (`HOSTS`), so a page
elsewhere can't talk to it by pointing a name of its own at 127.0.0.1; changes still need
the app's header as well.

## Strategies built in the app

`custom.py`: specs in `data/custom/strategies.json` become confluence strategies named
`my-...` (`strategies.reload_custom`), using only shared settings (`fixed_target_r`,
`stop_scale`, `max_hold`, `trail_r`, `direction_only`, `entry_windows`, `vix_term_range`).
Their specs are part of the code fingerprint. Tests point `SPY0DTE_DATA` elsewhere so the
owner's own strategies stay out of them.

## The exit lab

`research.py` replays each day's entry signals (strategies' `_enter` swapped for a
recorder, fed bars and index levels only) against 840 exits, from the recorded quotes.
It's for exploring; keep its fills as pessimistic as the simulated broker's (ask in,
bid out, 250 ms, fees). Confirm findings with full backtests via the shared settings
`fixed_target_r`, `stop_scale`, `max_hold`, `trail_r`, and judge them by its walk-forward
check, never by the best of 840 in hindsight.

`reward_risk.py` asks the minute history (below) the same of fewer exits, fixed before
looking: targets 1, 1.5, 2, 3 or none times the risk, each with no trailing stop, 1R or 1.5R,
at the strategy's own stop and time limit; and time limits (`HOLDS`: 30, 60, 120 minutes or
all day) at its own target or none, with its own stop and trailing stop (`EXITS`, each a
(target, trail, hold) with `OWN` for the strategy's own); its own exits beside them
(`AS_IS`). It follows the full entries the candle test keeps (`history.test_day`'s
`entries`, added 2026-10-25 without raising its METHOD: what's tested didn't change, and
edge.py's forecasts are keyed on it; every day was tested again by hand that day) as the
candle test's `follow` does (a test holds them to the same exits, candle for candle), and
prices each trade as a 0DTE option by Black and Scholes at VIX1D's open times the
time-of-day `curve` real 0DTE options were priced at on the recorded days (`day_curve`, from
the quotes), less `COST` and the drag; `checked` sets that against the recorded days' real
trades. Judged walk-forward (`walk`: each strategy's exit chosen from the days before only;
`fair`, the same against as many of its own trades, since fewer trades lose less), and for
trailing stops and time limits by group with Bonferroni, trade for trade too (each against
as many trades without it: a longer hold trades less); the best over the years is labeled
hindsight. Raise `METHOD` when the exits, the pricing or what's kept change. It only
measures, but for the walk's latest choice (`upcoming`), which trades from 2026-10-28
(`exits.py`, under Strategies).

## The minute history

`history.py` keeps SPY's (and the VIX family's) minute candles in `data/history/` (the feed
gives 8,000 candles a request, about 21 days; saved nightly, they add up) and replays each day through the strategies that decide from candles alone (`testable`),
following each entry to the strategy's own exit in SPY's terms. Its estimate (delta times
SPY's move, less costs) is kept honest against the recorded days: `fidelity` (a strategy
whose candle entries differ from its real ones is left out), and `calibration`, whose
`drag` (what the estimate overstates per trade, from unfilled entries and option pricing)
is taken off every estimate. Never let it flatter: the stop comes before the target within
a candle, and the drag is never negative. It can rule entries out; it can't prove profit.
With the owner's Alpaca keys in `.env` (`APCA_API_KEY_ID`, `APCA_API_SECRET_KEY`, set by
`spy0dte-history --alpaca-keys`; never read or print them) it also fetches SPY's minutes
since 2023 into `data/history/alpaca/`, after checking they line up with tastytrade's
(`lined_up`): a source stamped a minute off would let every strategy peek. Tests must not
reach Alpaca (`alpaca_keys` is patched out in `tests/test_history.py`).

Alpaca's candles aren't the bot's (every exchange's volume against about half; prices a
cent off), so on days that also have the bot's own candles, or before the recordings
tastytrade's, `test_day` saves every entry from both and `alike` measures how many a
strategy has in common; under `MIN_ALIKE` its row is `relative` (outlined in the app): a
near relative's result. A day is replayed from Alpaca's candles even when it's recorded,
so `calibration` measures the drag on the same candles the years are tested on. Raise
`METHOD` when what `test_day` saves changes. The nightly run keeps the summary
(`save_summary`, `data/history/summary.json`, valid while `_made_from` matches) and the
app only reads it. Half days (`early_close`) feed the daily history but aren't tested.

`fresh_years.py` gives the same test 2016 to 2022, years none of the strategies was built or
tuned on: Alpaca's minutes (`fetch`) in `data/history/fresh/`, laid out as a data folder so
history.py tests it as its own, apart from the nightly test and out of the safe copy. Its
rule (`RULE_SET`, 2026-10-28) was fixed before any of those days was tested: promising there
(the four `LEADS`, named for the minute history's results, as one of 8; the rest as one of
twice as many as are graded), a gain in `YEARS_UP` of the 7 years, and a gain over 2023 on.
Those years are a holdout, run by hand (`uv run spy0dte-fresh-years`), not nightly: never
tune anything on them, and judge a strategy changed after seeing its result there on the
days after, never on them again. It only measures.

`winners.py` walks the picker's own rule (`picker.pick`) forward over those days
(`history.day_scores`: the tested days as the scoreboard scores a day) at several memories,
nightly, and keeps the result for the app (`data/history/winners.json`). Judge any way of
picking as it does: its picks' days graded like a strategy's, and trade for trade against
as many trades of the same kind (scalp or day trade) picked at random that day. Against
random strategies, a pick looks good just by trading less.

`premium.py` asks the spreads' premise of the same years: what Cboe's VIX1D priced for
SPY's day (`fetch`: its free daily file, into `data/history/cboe/`) against what SPY did, as
variances, by day; and an at-the-money straddle priced by VIX1D's formula times what real
straddles cost of it on the recorded days (`calibration`), judged only once
`MIN_CALIBRATION` recorded days stand behind that. It measures the market, never a
particular spread, and changes no trade. Tests must not reach Cboe (`fetch` takes `get`).

`swing.py` asks the same years about swing trades held for days, before anything is built to
trade them: seven published rules, each fixed before looking (`RULES`; the last three added
2026-10-25), decided and traded at 3:55 PM from what was known then (`known`: the closes
before, and the 3:55 price for today's; VIX only up to yesterday's close, since it closes at
4:15: Cboe's free history, `fetch_vix`, nightly; the calendar rules use `holidays.py`, known
in advance). Each trade is set against every hold of the same length the same way (`chance`,
since SPY's drift flatters any rule that buys), with the bar raised for every judgment
(`JUDGED`: each rule judged on SPY's move and as an option); and, as an estimate, the
month-out option priced by Black and Scholes at VIX less the spread measured on the
recorded month-out options (`measured_spread`, data/swing/). `calibration` measures those
options' implied volatility near the money against VIX's close the day before; the estimate
prices at VIX times that ratio only once `MIN_CALIBRATION` days stand behind it. Adding a
rule raises `TRIED`. Before the minute history (2016 to 2022) it reads `OLDER_FILE`
(data/history/swing-days.csv: each day's 3:55 PM price and close from Alpaca's five-minute
candles, `fetch_older`, refused unless it matches the minute history on the days both have),
kept apart so history.py's nightly candle test doesn't grow by seven years. Nightly (the
evening run's swing step) it also keeps the swing desk (`desk`, data/history/swing-forward.json,
the app's Swing trades page): every rule's forward record from `since` (`FORWARD_SINCE`, or
`ADDED` for a rule taken on later: never a day already seen), each trade booked at the
recorded 3:55 PM prices of the month-out option nearest the money (a put for a short), the
ask when bought and the bid when sold, less fees, and sold a week before expiry (`SELL_BY`)
if the rule still holds it. It only measures; nothing trades swing positions.

`cost_ideas.py` re-tests two cheaper ways to trade the day trades each night (buying at the
midpoint, `entry_at_mid`; one strike in the money, `strike_offset`): every scored day
backtested both ways and set against the scoreboard's own result for the same strategies,
by day, kept per day with the code fingerprint (data/cost-ideas/) and shown on the
Performance page. Its verdict rule (`JUDGE_DAYS`, both ends of the range, Bonferroni for
the ways tried) was fixed before the days it judges; don't loosen it, and report the days
from `FRESH_FROM` apart. Switching a way on is the owner's call, and on 2026-10-29 they made
it ahead of the verdict for buying at the midpoint: `decide` judges it once, the first
evening `JUDGE_DAYS` days are in, and if it helps switches it on for the day trades from the
next trading day (`exits.SWITCHED`, data/cost-ideas/decision.json), otherwise leaves it off;
either way it tells the owner ("SPY bot: cheaper fills"). Never judge it again: a verdict
looked at every evening says "helps" by luck sooner or later. One strike in the money stays
a measurement.

`edge.py` searches those years for an edge a machine could learn. `history.test_day` hands
each entry to its `Noter` (`research.recorder`'s `also`), which keeps the facts known at
that moment and how the entry went, in R, in `data/history/learn/`. A gradient-boosted
model is trained every `REFIT_DAYS` on the days before, kept only if it beats the plain
average on held-out days by more than luck, and each test day is forecast by a model that
never saw it (`walk`), then traded and judged against its own kind (`summary`). Keep it
that honest: every fact must be known at entry (`lately` uses only entries already over);
a change to the facts or the model raises `RECIPE`, which redoes every forecast and raises
the bar (`TRIED`); and the days after `RECIPE_SINCE` are reported apart. It changes no trade.

## Conditions and the report card

`conditions.py` groups every backtested trade (the ML records) by each fact at entry and
compares each group with the other trades on the same days, by day, Bonferroni-corrected
across all groups, and requires the same sign in both halves of the days; findings point to
a `spy0dte-compare` filter to confirm them. `report_card.py` grades strategies the same way
(see above). Keep both that strict: with 108 strategies and dozens of conditions, loose
statistics would mostly find luck.

`timeofday.py`'s years part (`update`, nightly; the Conditions page's "Times of day over the
years" card, `/api/times`; 2026-11-04, at the owner's asking) sorts every entry of the minute
history by the half hour it went in, priced as reward_risk prices a trade (its `day_results`
follows only the `columns` asked for and tells `each` of every trade), with the strategies' own
exits and held all day. Each half hour's trades are set against the other trades of their days,
trade by trade but judged by day (`_by_day`), Bonferroni across every half hour, style and exit,
and the halves must agree; it describes and changes no trade. Its first count weighed each day
alike, as conditions.py does, and found 12:30 worse; with trades held all day one half hour's
wins on a trend day made every other half hour look worse, so a trade counts alike now and
`RUN_ONE` keeps what the first count said. Raise `METHOD` when the half hours, the exits
followed or what's kept change.

Anything that skips trades or strategies (the report card's skip-losers check, the ML
filter) must be judged against skipping as many at random, by day (`report_card.low_end`):
while the average trade loses, any skipping "improves" P&L, so losing less is not evidence.

`overlap.py` maps which strategies make the same trades (the same way round, held together)
and groups the ones that share half of them: one idea under several names. It's nightly,
kept in `data/overlap.json`, and only measures. Keep the member that `stands_for` a group
chosen by likeness, never by results; and if strategies are pruned by it, the report card's
count of strategies tried falls only for ones actually removed from the list.
On 2026-10-17 the owner agreed to take the 22 look-alikes off the list (each group's
`stands_for` kept, and vwap-pullback, the baseline); their classes stay, named in the
comment above `COMBOS`, so any can come back.

## Ready for real money

`readiness.py` is the bar for real money, fixed on `SET_ON` before any of it was met: days
recorded, a strategy graded promising that kept making money after it first passed
(`passed`), no contradiction from the candle years, live matching the backtest, one account
within the owner's limit, this Mac's own recording unbroken while positions can be open
(`own_gaps`: a gap the backup recorder filled still counts), the owner's two numbers
(`data/readiness.json`, theirs alone to set), and order code that doesn't exist. `ahead`
reads the same counts forwards, as dates (the app's "What happens when"). It only
measures. Never lower a threshold, drop a line, or add an easier route once results are in:
a bar moved after the fact is no bar. If one has to change, say so to the owner, date it,
and make it stricter, not looser.

## Machine learning

`ml.py` trains a trade filter on entry features (`features.py`) joined with trade results.
Evaluate it only walk-forward (train on days before the test day, re-simulate the test
day); never report in-sample results as performance. Features must be knowable at entry.
It `helps` only if its picks beat as many random picks by day (`summarize_walk_forward`);
raise `WALK_FORMAT` when the saved test days' contents change.
It runs nightly (`ml.update`, after the picks): the scoreboard's runs save each day's
trades with their features (`data/ml/records/`, stamped with the code fingerprint), each
new test day is walk-forward tested once (`data/ml/walkforward/`), and the model is
retrained on everything. Live it runs in shadow mode (`--ml-shadow`, the service's way):
`ShadowFilter` saves the model's opinion on every entry, stamped with the market's time
and the recipe that gave it, and blocks none; the owner turns it on in the app
(`data/ml/mode.json`).

Many strategies make the same trade, so the copies of a bet (the same option, bought in the
same minute) share one vote when it learns (`bet_weights`). From recipe 3 a model has to
earn its say: fitted to all but its latest training days (`HOLD_OUT`) at each of
`STRENGTHS`, it's `kept` only if its chances beat the plain win rate on those days by more
than luck, by day (log loss, as edge.py keeps a model); otherwise it steps aside and takes
every trade (`takes`), and the walk-forward test doesn't re-run that day. It sees each
trade's style, not a column per strategy. Each version of its facts and
model is a recipe: a change to either raises `RECIPE`, which retests every day, raises the
bar for "helps" (`TRIED`, as in edge.py), and starts a live record of its own; the days
after `RECIPE_SINCE` are reported apart (`forward`). Don't tune a recipe on the days it's
judged on. `opinions.py` judges the live opinions nightly against the paper trades that
followed (`pairs`, one opinion to a trade at most), by recipe: how often the trades it gave
each chance won (`chance_check`, shared with the walk-forward test, whose saved days keep
each trade's chance) and its picks against as many at random, by day. It only measures.
On 2026-10-16, over 10 live days, recipe 1's chances told nothing: trades it gave 7% and
89% each won about 40%.

## Running every strategy

`data/picks-manual.json` with `"all": true` trades every strategy (built-in and built in
the app) from the next start, each in its own paper account in one process. `paper.feed`
isolates each: an error retires that strategy for the day (flattening it) and never stops
the others or the recording. Per-fill notifications stop above `FILL_ALERTS_UP_TO`
strategies; the close sends one summary, with SPY's low-to-high move set against the minute
history's days (`history.how_quiet`, `paper.moved_words`): a day here is mostly decided by
how far SPY moves, and the summary describes that, never acts on it.

## Rules that keep results honest

- The engine, risk limits, strategy, and simulated broker are shared by backtests, paper
  trading, and (later) live trading. Keep it that way: no mode-specific strategy logic.
- Fills stay pessimistic: buy at the ask, sell at the bid, 250 ms latency, fees on every
  fill, bars delayed as they are live (`LIVE_BAR_DELAY`). Don't make backtests rosier.
- Never let a strategy peek at future data; indicators update one candle at a time.

## Auditing a study

`.claude/agents/research-auditor.md` (2026-11-29, at the owner's asking) is a read-only agent
that checks one study against this file's rules: the plan first, the check once, an honest bar,
no peeking, pessimistic fills, kept apart from the trading code, and a write-up that matches its
kept results. Ask it to audit each study before its one-time check, and fix what it finds
before the check spends its days; and again after the write-up. It never runs a study or edits a
file. When a rule here changes, change its checklist too.

## What's new

`changes.py` reads the project's git history for the app's What's new page and marks the
trading days that began with different trading code (`marks`) on the equity curve. The page
shows each commit's own message, so keep to the rule below: a short summary line, then a
plain-English body of what changed and why, written for the owner. A commit that changes a
file in the scoreboard's fingerprint is shown as "changes how it trades". The Performance
page's "This run" (`server.performance(run=True)`) is the days since the last mark: every
number on the page from those days alone.

`freeze.json` (top of the project) is a freeze on the trading code: its fingerprint, and
the day it holds until. While it's on, `tests/test_freeze.py` fails if the fingerprint
differs, so a trading-code change can't slip in, locally or past GitHub. Don't edit the
file to get a change through: ending or extending a freeze is the owner's call, made in
words first. A new analysis module still goes into `NOT_TRADING` before it's created.

## The public copy

From 2026-11-23 (the owner, for showing employers) a cleaned copy of this repository is public
on GitHub (`public_copy.REPO`). After every push here, run `uv run spy0dte-public`: it carries
each pushed commit over with its message and date, by GitHub's private address, and pushes
only if every one passes its check (`leaks`: no value from `.env`, nothing shaped like a key, no
email address or home folder but the allowed ones). A commit it refuses is fixed here, never
by weakening the check or pushing there by hand. Its README is `public/README.md`, the case
study, written for recruiters: keep its numbers true as results change, and its account of how
the project was built honest (Claude Code writing most of the code at the owner's direction).
Its screenshots are in `public/docs/screenshots/`; this README goes there as docs/OPERATING.md.
Wrap anything personal in a Markdown file between `<!-- private -->` and `<!-- /private -->`
lines of their own. Never write a private value in `public_copy.py` or its test: they go public
too.

## The One

`the_one.py` (2026-11-06, at the owner's asking: one strategy with a profit after fees, "every
day doesn't have to be green") searches with the days split by date before anything was looked
at: 2023-2024 to explore (`EXPLORE`, as often as needed), 2025 to 2026-11-04 to check (`CHECK`),
2020-2022 kept apart (`HOLDOUT`), and every day since from the bot's recordings (`forward`,
nightly; read as ThetaData's minutes are, a quote standing until it changes while the feed is
alive: `option_minutes`, `recorded_minutes`). An idea goes into `IDEAS` (which sets `TRIED`) before its check; `check` runs each idea
once and keeps it in `data/the-one/check.json`, never redone; `holdout` only for an idea that
passed, once. Keep it so: never re-run a check, edit a kept result, or change an idea after its
check (a changed idea is a new one, with its own check against a higher bar), and never look at
the checking or kept-apart years while exploring. Its fills are natural prices at the minute's
real quote and its fees tastytrade's as charged (`fee`: $1 to open either way; `fees.TASTYTRADE`
charges nothing to sell to open, which flatters credit spreads). An idea held in SPY's shares
(`Momentum`, idea 2: the published intraday momentum rule, unchanged) is tested on every day with
SPY's minutes (`days_for`), filled at the next minute's first trade a cent worse, with the SEC's
and FINRA's fees on every sale (`share_fee`). Markets other than SPY (`MARKETS`: gold, silver,
oil, natural gas, Treasuries and currencies through their funds, fixed before any of their days
was looked at) come from Alpaca split-adjusted (`fetch_markets`) into the minute history's Alpaca
folder beside SPY's, out of the safe copy; an idea trading them (`Momentum.symbols`) gives each
an equal share of the account, and `forward` fetches them nightly. Tests never reach Alpaca
(`fetch_markets` takes `keys` and `get`). `in_play.py` tested the published stocks-in-play
day-trading rule the same way (every US-listed stock on Alpaca's list, as traded, into
`history/alpaca/stocks/`, out of the safe copy; the list comes from Alpaca's paper trading API, a
read and never an order, and leaves out most companies that merged or failed since: 27 of 35 checked,
so a new stock study takes night_and_day.py's list instead): it failed on the exploring years, so
it was never written down. `far_options.py` (the owner's "focus on options") keeps ThetaData's
end-of-day prices of SPY's monthly expirations (data/thetadata/eod/) and sells month-out
spreads or puts daily (`Sale`): none beat holding SPY on 2023-2024. `indicator_search.py` ("the best
indicator") searched 67,248 indicator rules, setups and exits on the exploring years; its best is
idea 3 (`Indicator`, run by `run_indicator` from ThetaData's minutes). docs/THE-ONE.md is the owner's plan and record: update it with each
stage's result. It only measures.

Dean's Strategy (`deans.py`, 2026-11-07, the owner's design; docs/DEANS-STRATEGY.md): one trade
a day on a candle closing 9:45 to 11:00, one contract out at a fixed loss in dollars or twice it
(`premium_stop_dollars`, `premium_target_dollars`: the same risk every day), when two or three
basic indicators agree. `deans_search.py` chose its rule from 6.9 million versions on the
exploring years by the most green days a month, reading each indicator with deans.py's own
`Gauge` from 9:20 as the bot does (a test replay through the engine matched to the cent); it's
The One's idea 5 and failed its check. It trades on paper with its own exits (`exits.OWN_EXITS`,
never a ratio chosen from its past); a changed rule is a new idea with its own check.

## Day types

`day_types.py` (2026-11-08, the owner's "tell what is going to be a trending day ... or a choppy
day"; docs/DAY-TYPES.md, its plan written first) asks how well a day's type (trend, choppy, quiet),
size and shape can be told before the open and through the morning, from facts each used only
from when it was known: dealer gamma from every SPY option's open interest and end-of-day prices
(`thetadata.fetch_chain`, data/thetadata/chain/, one request a day for every expiration), the
straddle, VIX9D/VIX3M/VVIX/SKEW (Cboe), the pre-market (Alpaca, history/alpaca/early/), breadth
from the 500 most traded stocks by the minute (history/alpaca/breadth/, `universe` chosen from the
20 days before), and trend_why.py's facts. Models are walk-forward only, the strongest facts
chosen on each training window alone (`_strongest`), and `rest_` (what came after a time) is a
target, never a fact. The trend-followers it replays (`replay_day`, entering only after a time in
the move's way) were chosen on 2023-2024 alone (data/research/trend-followers-explore.json). It
explores on 2023-2024 only; the check (2025 to 2026-11-04) runs once (`--check`, its rule in the
doc, written first). It only measures. From 2026-11-09 it also makes the morning forecast for the
app (`forecast_morning`, about 9:12 AM, run by the service's `_forecast_if_due` into
data/forecasts/; fitted each evening by `keep_live` on every day so far, from facts the bot can
always get: `LIVE_EXCLUDED` leaves out ThetaData's chain and the stocks' daily candles, and
`LIVE_CUTS` stops the pre-market at 8:55 and the news at 9:10 for training and morning alike).
A morning's own fetched data (`morning_data`) is never kept as a day's file: those are kept whole
in the evening. Nothing trades on the forecast. SPY's largest holdings (`megacap_facts`,
`megacap_study`): State Street's holdings file (data/research/spy-holdings.json), the 40 largest by
the minute (history/alpaca/megacaps/), the 10 largest's news (history/news-megacaps/, out of the
safe copy) and their earnings dates read from it (`earnings_dates`); weights are today's shares
times each day's price, splits found from the prices (`splits_of`). Both checks of 2025 to
2026-11-04 have run and failed (quiet days, then the giants' earnings mornings): those years are
spent for day types, so a new rule needs new days (forward) or a higher bar.

## Big days

`big_days.py` (2026-11-10, the owner's top priority: "spot a big move day early"; docs/BIG-DAYS.md,
its plan written first) forecasts whether the rest of a day is big, walk-forward from facts that
exist every day since 2020. Explored on 2020-2024, checked once on 2025-2026: the flag holds (a
9:45 flag is right about 7 times in 10, against 3 in 10 for any day), but days bigger than the
options priced are a coin flip, and buying the straddle on flagged days failed its check. So
2020-2026 are spent for rules built on it: they're judged forward only.
- **Live:** the service makes the 9:45 flag at 9:47 (`daily._big_flag_if_due`, its own process)
  from the bot's own recording, into data/forecasts/big-DAY.json with `made_at`. The evening
  step "refit the 9:45 big-day flag" (`keep_live`) adds the day (data/research/
  big-days-rows-all.json), refits, and records each day's flag beside what came and the bot's
  paper results after it (`record_forward`, big-days-forward.json).
- **The forward record** is judged once, at 40 days flagged quiet: does skipping the bot's trades
  on them beat skipping as many random days (docs/BIG-DAYS.md, use 2).
- **The app's day-odds card shows the flag.** It trades nothing. The condor on quiet days was
  explored and not built: the bot flattens at 3:45, and buying back then costs more than the
  flag earns.
- **Live facts leave out** what the bot can't have live (`LIVE_EXCLUDED`). When Cboe's VIX file
  lags, the live flag takes VIX from the bot's own recording (`_recorded_vix`).

## Level breaks

`level_watch.py` (2026-11-20, the owner's "sure" to an alert after 11/17's fall; docs/LEVEL-BREAKS.md,
its rule written first) sends "SPY bot: level break" when a 1-minute candle closes beyond a cluster
of 3 or more of the game plan's 9:45 levels within 0.15% of each other (`clusters`, `breaks`) on a
day dealers were short gamma at 9:45; every break is kept (data/level-watch/DAY.json), long gamma
too. The service runs `--tick` each minute 9:46 to 3:31 (`daily._level_watch`, its own process); a
break first seen late isn't sent (`FRESH`). News only: nothing trades on it. Judged once (`judge`)
at its 30th short-gamma break from `LIVE_FROM`, against the long-gamma breaks; the recorded days
before were described in hindsight.

## Events

`event_study.py` (2026-11-08, the owner's "research on the events that move markets ... economic
data and that economic data's numbers"; docs/EVENTS.md, its plan written first) places every
release in the headlines at its minute (a moment: the releases out together, its family its most
important one's, its surprise that one's z signed so plus is hotter or stronger), and the Fed's
decisions, press conferences and minutes, and sets what SPY, TLT and the same-day straddle did
from it against the same minute on days with no event within 15 minutes. It explores on
2023-2024; its two rules (`signal`, `rule_trades`: the minor releases' first 5 minutes followed
to 3:55, in shares and in an option $2 in the money) were fixed there before their one check on
2025 to 2026-11-04 (`check`, refused once run, at `Z_CHECK`). It only measures.

## Market factors

`factors.py` (2026-11-08, the owner's "a TON of research on all of these topics": the Fed,
inflation, jobs, earnings, institutional trading, sentiment, geopolitics, positioning, yields, the
VIX, tech, momentum, price confirmation, participation; docs/MARKET-FACTORS.md, its plan written
first) measures every fact against what came, by fifths and Spearman's rho, with each p taken from
as many days as the two series' persistence leaves independent (`rho`) and the bar raised for every
test (Bonferroni). The decades (1990-2015 by the day: Cboe's S&P 500 closes and VIX, the Treasury's
yields, the Fed's meetings and rate, the BLS's CPI and jobs, the Labor Department's claims, all
keyless; FRED refuses this computer, BLS's release archive refuses robots: don't route around
either) explore on 1990-2004; its `LEADS` were fixed before their one check on 2005-2015
(`decades_check`, refused once run). The recent days (`recent_rows`) are 2023 on, by the minute.
From 2026-11-08 the owner chose to focus it on the years ThetaData's options cover (2020 on, `THETA_YEARS`; the ten years from 2016 were described once), so 2016-2022 are described and spent: a rule built from it is checked only on days to come. Each monthly number is used only
from a day after it always comes out (`KNOWN_AFTER`). It only describes.

## Educated guesses

`odds.py` (2026-11-08, the owner: "an educated guess in the way SPY will move ... so we can deploy
the appropriate strategy"; its plan in docs/MARKET-FACTORS.md) combines every fact known by a
moment (`known_by`) into walk-forward chances (`walk`: each day from a model fitted on the days
before only), judged by AUC's cautious end and both halves (`judge`), and tests picking a strategy
family by the guessed type of day against as many days picked at random (`strategy_pick`, from the
real-price replay). The quiet and trend days are educated guesses; the direction isn't. It only
measures.

## Event odds

`event_odds.py` (2026-11-09, the owner: statistics for "when it's an economic day or breaking news
hits ... depending on the history and price action of a similar past"; docs/EVENT-ODDS.md, its
plan written first) keeps every release and breaking-news jolt since 2020 with SPY's next 30 and 60
minutes, close and option (`build`, data/research/event-odds.json, a small summary beside it for
the app), and finds a new event's closest past matches (`matches`, `card`). A jolt is the live
bot's sharp move (moves.MoveWatcher's rule, `jolts_of`); its card is made 5 minutes after it, since
a headline counts from 5 minutes after it's published. Live, the service runs `--tick` each minute
while trading (`daily._event_cards`, its own process); the evening run scores the day's cards and
adds its events. On the past the matches' lean was a coin flip; cards inform, nothing trades on them.

## The paper winners' holdout

On 2026-11-10 the owner chose to spend 2020-2022 on the 58 replayable strategies that were ahead in
paper trading (docs/PAPER-WINNERS.md, `data/research/paper-winners/`). 6 made money there and none
beyond luck; `gap-and-go` was up in 6 of 7 years since 2020 (+$13 a trade, 245 trades, t 1.2).
For those 58, 2020-2022 are no longer a holdout: a changed version is judged on days to come.

## Keeping a trade's gain

`giveback.py` (2026-11-12, the owner: trades "made some money throughout the day but were held too
long"; docs/GIVEBACK.md, its plan written first) adds seven rules for keeping a gain (`RULES`:
break-even at 1R, trailing stops, keeping half of SPY's move or of the option's gain, half off at
1R, out at 3 PM) to each reward : risk exit trading now and sets each against the same exit
without it, by day, at real option prices. Each day is replayed once with no target through the
bot's engine with a recorder (`_recording`), and each target and rule follows the same trades
minute by minute (`follow`, at the minute's bid, as the engine sells); a test holds it to the full
engine trading the rule itself (`with_rule`). The re-entries an earlier exit allows change results
a lot (`fidelity`), so a finalist must also pass with the full engine on the same days, allowing
for all 31 tried (`explore_full`), before its one check (2025 to 2026-11-04, `check`, refused once
run). On 2023-2024 every rule gained on four days in five and lost it all on the biggest fifth,
where the trades held all day pay: the give-back is the runners' price. The one finalist (out at
3 PM on 1.5:1 trades) didn't pass the full engine, so the check ran with none (2026-11-13), and
2025-2026 stay unspent for these rules. It only measures.

## Break-even stops

`breakeven.py` (2026-11-13, the owner: "a trailing stop to where we'd break even"; docs/BREAKEVEN.md,
its plan written first) tests seven break-even rules (`RULES`: the stop to SPY's entry at ½, 1 or
2R; out at the option's own break-even after it's been up 25, 50 or 100%; a stop trailing 1R up to
the entry) on the 95 option buyers whose stop stays put, with giveback.py's replay (its
`record_day`, `followed` and `_engine_days` take another study's rules). The bar allows for 64
tried (its 33 and giveback's 31, the same question of the same days). On 2023-2024 none passed;
the nearest, trailing up to break-even, made +$40 a day as the strategies trade now in the
shortcut and −$3.50 with the full engine (20% more trades). The check ran with no finalists, so
2025-2026 stay unspent for these rules. A second round (`SOONER`, its own files under `sooner/`,
the bar at 74) moved the stop at ¼R and ⅒R: no finalist, and as the strategies trade now the
sooner the stop moves the worse (+$23 a day at 1R, −$47 at ⅒R). It only measures.

## Targets, stops and time stops

`exit_choices.py` (2026-11-13, the owner: "pre determined gains", "different stop losses for each
strategy", "timed stop loss if the trade is flat"; docs/EXIT-CHOICES.md, its plan written first)
follows the 94 fixed-stop buyers' trades (breakeven's, less lotto-breakout) under 350 exits
(`EXITS`: ten targets in SPY's risks or the option's gain, seven stops in the strategy's own
distance or the option's loss, five time stops), through each day's own events past its own stop
to the close's flatten, a news pause or its loss limit (`follow`; a test holds it to the full
engine, and each day to the engine's own result, `mismatched`). Fixed exits and each strategy's
own choice from its past (`walk_choices`, every 21 trading days) are judged against as traded now
(`AS_OF`), the bar allowing for 98 (these 24 and the 74 before). A finalist must pass the full
engine (`with_exit`: the option stop and the time stop are its own wrappers, never the trading
code's) before its one check. On 2023-2024 none of the 24 was a finalist (2026-11-13). Set
targets cut the large losses but lost more (the big days' runners). A ¾ stop and a 30-minute time
stop were nearest, at about +$47 a day, within luck. Each strategy's own choice did worse. The
check ran with none, so 2025-2026 stay unspent for these exits. It only measures.

## Once a day

`once_a_day.py` (2026-11-13, the owner: "if every strategy traded only once a day, would any of
them make decent money?"; docs/ONCE-A-DAY.md, its plan written first) replays the 116 replayable
strategies (`real_prices.replayable`) through the full engine at real prices, each at its exits
on `AS_OF`, and keeps every trade. Once a day is each strategy's first trade of the day, which is
what `max_trades_per_day` = 1 trades: the count rises only on a filled entry. A test holds that,
and about one day in ten runs at 1 too (`once_off`). A strategy is judged by real_prices.py's
rule, the bar allowing for 550 (these 116 and its 434). It explores on 2023-2024, then one check
on 2025 to 2026-11-04 for finalists only. Described: against as now, and the first trade against
a trade of its day at random.

On 2023-2024 (2026-11-13) none was a finalist, and the check ran with none. Once a day lost
$4,226 against $103,907 as now (+$200 a day, within luck): the second and later trades, taken
after a stop, lose most. Comparisons with trades at random are biased here, because how many
trades a day brings depends on how its first trade went. It only measures.

The group (2026-11-14, the owner: once-a-day winners at more contracts): the 32 that made money
once a day and more than as now on 2023-2024 (`GROUP_RULE`, less those chosen on those days),
judged together once on 2025 to 2026-11-04 (`group_check`, `GROUP_FILE`, refused once run). It
failed: −$2,369 over 459 days (+$33,239 on 2023-2024), 15 of 32 up, a $37,643 drop at one
contract each; still +$28 a day against as now, within luck. Those days are spent for these 32
once a day; a changed group is a new idea, judged on days to come.

## EMA, VWAP and RSI

`ema_vwap_rsi.py` (2026-11-14, the owner's design; docs/EMA-VWAP-RSI.md, its plan written first;
The One's idea 7, judged by its rule at its bar, `tried`): the 9 EMA crossing the 21 on 1-minute
candles with VWAP's and RSI's sides agreeing, a call or a put, out at a fixed amount in dollars
(`VERSIONS`, the owner's $10 / $10 first), and around big news (`BIG`, from event_study's record)
no entries from 15 minutes before until a 5-minute candle closes beyond SPY's range of the 15
minutes after (`NewsGate`), then only that way. Replayed through the bot's own engine at real
prices, every version in its own account. On 2023-2024 every version lost ($10 / $10: −$5,144,
−$2.23 a trade, 44% won, a coin flip after the spread), none passed, so nothing was checked and
2025-2026 stay unspent for it. Not in `the_one.IDEAS` (nothing was checked), but it counts as
tried. It only measures.

## What works for people online

`online_ideas.py` (2026-11-14, the owner: "look into what works for people on online forums";
docs/ONLINE-IDEAS.md, its sources and plan written first; The One's ideas 8-12, at the bar for
12, `tried`): Option Alpha's opening range breakout sold as a credit spread, Options Cafe's
5-minute opening range breakout, Theta Profits' 1:45 PM iron butterfly (VIX from Cboe's daily
open, `vix_opens`: the years' minutes have no VIX), and the owner's EMA-VWAP-RSI signal sold as a
$1 credit spread ($10 either way, or held), each as its source describes it, scaled from SPX to
SPY, through the bot's own engine at real prices with $1 for every option sold to open
(`sold_legs`). The three held to the close are also described sold at 3:59 (`LATE`). On
2023-2024 all five lost; Option Alpha's came nearest (−$683, 72% won); none passed, so nothing
was checked and 2025-2026 stay unspent for them. Published backtests that made money filled at
the minute's last price with no spread. It only measures.

## Thirty swing trades

`swing_ideas.py` (2026-11-14, the owner: "maybe 30 new strategies that are swing trades";
docs/SWING-IDEAS.md, its rules and sources written first): 30 published rules (`RULES`: Connors
and Alvarez's pullbacks, short-term reversals, trend rules, the Fed's calendar, the seasons, VIX
and put/call readings), deciding at the close, traded there two ways: the call or put nearest the
money in the first expiration 28 days out, rolled at 7 days left, at ThetaData's closing ask and
bid (`build_quotes`, from the chain, into QUOTES_FILE), and $10,000 of shares. SPY's sessions
come from Alpaca's minutes (`build_daily`, DAILY_FILE). Each trade is set against the same trade
on every day of the period held as long (`Chance`), at the bar for 60 (`TRIED`), with 20 trades
at least. On 2020-2022 none passed (most trade a few times a year), so the check ran with none.
The decades on the S&P 500's closes (`decades`, described) put the pullbacks ahead of chance in
nearly every decade since the 1980s and the trend rules behind; at real option prices on
2020-2022 the pullbacks made money only in 2021. The decades' 2020s column includes 2023-2026, so
those days are seen in total for these rules: judge them on days to come. It only measures.

## The shares desk

`shares_desk.py` (2026-11-21, the owner's "sure" to a slower test in shares; docs/SHARES-DESK.md,
its plan written first): nine rules that buy SPY after a fall, each kept on paper with $10,000 of
SPY's whole shares from `SINCE` (2026-11-23), bought a cent above the 3:55 PM price and sold a cent
below it, with the SEC's and FINRA's fees on the sale. The rules (`RULES`) are the swing desk's
rsi2-dip, double-7s and fear-spike (through `swing.trades`) and six of the thirty (`_replay`,
deciding at 3:55 PM; a test holds them to swing_ideas.py's own trades when the 3:55 price is the
close). Each trade is set against the same money held as long from any day of the record
(`chance_of`). The evening step "keep the shares desk's paper trades" keeps the record
(data/history/shares-desk.json, the Swing trades page) and judges it once (`due`, `judge`: the
100th closed trade in at least 20 weekly bets, or when the prices reach `JUDGE_BY`, 2028-11-22),
telling the owner ("SPY bot: the shares desk"); the verdict is kept (shares-desk-verdict.json) and
never redone. Don't change the rules or the judgment meanwhile: a changed version is a new forward
test. It only measures.

## The wider desk

`wider_desk.py` (2026-12-22, the owner: "give the shares and swing rules more room to prove
themselves"; docs/WIDER-DESK.md, its plan written first) is a second forward test beside the
shares desk and the swing desk, which stay as they are.
- **The rules:** the shares desk's nine dip rules and the swing desk's three calendar rules
  (`FAMILIES`, each family judged), and breakout-20 (`DESCRIBED`, kept, shorts sold in shares),
  each unchanged, through shares_desk.trades and swing.trades.
- **The funds:** SPY, QQQ, IWM and DIA (`MARKETS`), $10,000 a rule a fund from 2026-12-23, booked
  as the shares desk books (`result`; a short a cent worse each way, fees on the short sale).
  QQQ's, IWM's and DIA's days come from Alpaca's five-minute candles since 2016
  (`fetch_market`, data/history/wider-desk/; each evening's day from one-minute candles, kept only
  once its closing candle is in), refused unless they line up with the bot's own recording
  (data/context/): each evening's day minute for minute (`history.lined_up`), the years by the 3:55
  PM price on 80% of the days both have. Closes aren't checked: the recording misses the closing
  auction.
- **Judged once each** (`judge`, `evening`, the step "keep the wider desk's paper trades"): at 120
  bets or when prices reach 2030-12-20, at one-sided 1 − 0.05/3 (`LEVEL`), money made in all and in
  both halves. A bet (`_bets`) is the trades open on the same days or bought in the same week,
  whatever the fund or rule (the dips: about 12.5 a year, so likely "unclear"). The owner is told
  ("SPY bot: the wider desk"), the verdicts kept (wider-desk-verdict.json; a damaged one raises)
  and never redone. Don't change the rules, funds or judgment meanwhile: a changed version is a new
  forward test. The plan was made stricter before its first day, after the research auditor's
  review (its last section).
- **The swing desk's prices:** from 12/23 the service keeps, at the rules' minute, the bid and ask
  of every option the swing desk holds (`daily._swing_held_if_due`, `swing.keep_held`, tastytrade's
  quotes read only, data/swing/held/, stamped once they've come and dropped after 3:55:59): the
  recorder keeps only the strikes near SPY each day, so three trades sold after big moves went
  unpriced. `swing.snapshot(..., held=True)` sells by them only where the recorder kept no quote;
  never a buy or the calibration; `held_check` sets them against the recorder's. It only measures.

## Every strategy, 2023 to 2026

docs/REPORT-2023-2026.md (2026-11-14, the owner: "let's focus on 2023 to 2026 with all my
strategies"; data/research/report-2023-2026/): a report card, every strategy over 2023 to
2026-11-13 at real prices as it trades now, described. once_a_day's replay now keeps all 116 on
every day since 2023 (its days files); ema_vwap_rsi's, online_ideas' and swing_ideas' own replays
cover the same days. It used every study's unspent checking days, so verdicts on these strategies
come from days to come. The 116 together lost $174,013 at one contract each; none made money
beyond luck; four made money every year (trend-pullback, turn-of-month-dip, swing-poc-bounce,
sr-bounce-pairs-scalp).

## Worth holding all day?

`worth_holding.py` (2026-11-14, the owner: "figure out if it's not worth holding all day, VS
holding all day to produce a profit"; docs/WORTH-HOLDING.md, its plan written first): at 11:00,
12:30 or 2:00 each open trade is looked at once and kept or sold at that minute's bid, five ways
(`WAYS`: sell everything; keep if SPY's range so far is at least the middle of the 20 days
before by then, `build_facts`; if half a risk ahead; if the day is going its way; busy and
ahead), against as traded now and no target, with giveback.py's replay (`follow`, held to the
full engine by `with_rule`, which decides on the candle, never the quote before it). The bar
allows for 128 (these 30 and the 98 before). On 2023-2024 none was a finalist: a trade open by
late morning made a little more held on (the big days pay for the rest); keeping only trades
the day was going with was +$5 a trade better than those sold at 11 and 2, the other way at
12:30, within luck. The check ran with none. It only measures.

## Which entries to skip

`skip_entries.py` (2026-11-14, the owner's "sure" to looking at which entries to skip;
docs/SKIP-ENTRIES.md, its plan written first) counts four rules from the day so far on
worth_holding's trades (2023-2024, no new replay): skip after the strategy's own loss today, or
two; while SPY's range so far is under the usual by the same minute (`build_minutes`); against
SPY's move from the open. Each is judged by day against skipping as many at random (`edge`), the
bar allowing for 136. None was a finalist; the check ran with none. Against the day gained on
the biggest fifth of days and lost on the rest; the quiet rule saved most of the loss by leaving
out quiet days' trades (a day-level effect the big-day flag's forward test judges) and the trades
it kept about broke even; the after-a-loss rules are biased both ways, as once_a_day.py found.
It only measures.

## Patterns on every timeframe

`timeframe_study.py` (2026-11-23, the owner: "research on every single time frame ... from 1 minute
charts to monthly charts and yearly charts"; docs/TIMEFRAMES.md, its plan written first) judges the
Every timeframe card's eleven patterns. That's 143 tests: does a pattern tell its own timeframe's
next bar (1, 5 and 15 minutes, an hour, a day from SPY's minutes since 2016; weeks and months from
the S&P 500's closes since 1975), and does a day's, week's or month's pattern before the open tell
how big or how straight the session runs? It explored on SPY 2016-2020 and the S&P 500 1975-2000,
then checked once on the years after at 0.05 / 143. Made stricter after the explore: a session's
size is like its neighbors', so question 2 also counts a month's sessions together, and fewer
than 10 clusters a side is too few (`MIN_CLUSTERS`).

7 of 18 finalists passed. Six are day-before patterns that tell the session's size: smaller after
an NR7 day, an up streak, a 20-day high or an up trend; bigger after a down streak or a 20-day low.
The seventh is a 1-minute lean under a cent. No pattern on any timeframe told SPY's next bar
usefully, or a session's straightness, and no weekly or monthly pattern held. The six are kept
forward from 2026-11-24 (the evening step "keep the day-before patterns' forward record") and
judged once at 250 sessions. Round 2 (`--agree`, written first): do the minute history's entries
since 2023 go further their way when a directional pattern (trend, streak, 20-bar high or low,
RSI) on any of seven timeframes agrees with them? It ran 28 tests, and on 2023-2024 none reached
0.05 / 28. The nearest, trades with the 1- and 5-minute move, were +$0.025 to +$0.05 of SPY, about
$1 to $2.50 a contract. The check ran with none, so 2025-2026 stay unspent for them. It only
measures.

## The order book

`order_book.py` (2026-11-28, the owner's "yes" to testing Level 2; docs/ORDER-BOOK.md, its plan
written first) reads the 132 bought days of NYSE Arca's book (databento_book.py's one-row-a-second
summaries). Five readings are taken at each minute end from 9:45 to 3:30, from the 5 minutes before
only: top and ten-level imbalance, walls, pulled orders, and who traded in a hurry. Each is ranked
against SPY's midpoint move over the next 5, 15 and 30 minutes from one second after, each day's
rho one number, so 15 tests at 0.05 / 15. Explored on May to August: three finalists (top imbalance
at 15 and 30 minutes, depth imbalance at 30 the other way). The check on September to November-20
passed none (top +0.003, p 0.9). Those months are spent for these readings; a new order-book idea
is judged on days to come. It only measures.

`book_filter.py` (2026-11-28, the owner: "implement level 2 in addition to some of the other
strategies"; docs/BOOK-FILTER.md, its plan written first) asks whether the strategies' trades do
better when the book leans their way. Every replayable strategy was replayed at real prices on the
132 bought days, each trade kept with its way (`way_of`: a credit spread's is its sold side's). Each
of the five readings was tried four ways: follow or fade, any lean or a clear one (`TESTS`). That's
20 tests, judged by day against skipping as many at random, at the bar for 35 (with order_book's 15).
One finalist: following the ten levels when they lean clearly, +$563 a day, nearly all of it on the
biggest fifth of days. Through the full engine (`with_filter`, the research's own wrapper around
`_enter`, matched to the cent when it skips nothing), re-entries took it to +$392, within luck, so
there's no forward test. These days are spent for book filters. It only measures. A live book
(Schwab's Trader API, applied for 2026-11-28) is what a new book idea would be judged on.

## QQQ and debit spreads

Two ideas from a ChatGPT review the owner shared (2026-11-28: "sure, we can try to implement all
the ideas you think are worth trying out"), each with its plan written first. Both only measure.

- **QQQ** (`qqq.py`, docs/QQQ.md): every replayable strategy, unchanged, on a market none was built
  on, through real_prices.py's replay. Its data: ThetaData's same-day QQQ options by the minute
  (`thetadata.fetch(symbol="QQQ")`, `QQQ_FOLDER`: every day from 2023, Mondays, Wednesdays and
  Fridays in 2020-2022; bought data, on the Drive) and Alpaca's QQQ minutes. They're laid out in a
  folder where QQQ stands in for SPY (`prepare`, data/research/qqq/data/: candles under SPY's name,
  options under SPY's symbols, the VIX family and the calendar linked), so the trading code is
  untouched. The check (2023-01-03 to 2026-11-25, once) passed none: −$488,632 together, −$3.17 a
  trade against SPY's −$1.10 on the same days with spreads about alike, the big fifth of days
  +$1.39M; 20 of 116 up, none beyond luck. QQQ's 2023-2026 are spent for these strategies;
  2020-2022 stay unspent.
- **Debit spreads** (`debit_spreads.py`, docs/DEBIT-SPREADS.md): the option buyers at the trading
  code's own `debit_width` ($1, $2, $3) against single options, by day, at the bar for 5 (with
  cost_ideas' two). On 2023-2024 every width did worse (−$478, −$237, −$117 a day), the narrowest
  worst, within luck: the cap costs the big days' runners more than the cheaper entry saves. The
  check ran with none, so 2025-2026 stay unspent for debit spreads.

## Which strike to buy

`strike_ladder.py` (2026-11-30, the owner: "different strike prices in and out of the money";
docs/STRIKE-LADDER.md, its plan written first) replays the option buyers buying the option at a
delta of 0.30, 0.40, 0.60 or 0.70 instead of the one they pick (about 0.50):
- **How:** delta comes from each option's own midpoint, as the spreads work it out. It's a research
  wrapper around `_pick_option` (`with_delta`), never in the trading code.
- **The bar:** by day against as they are, allowing for 16 (with the debit spreads, cost_ideas and
  the days-to-expiry test).
- **What it found:** on 2023-2024 no delta was a finalist. Out of the money lost most (−$1.87 a
  trade at 0.30, against −$1.11). In the money was bigger both ways, and every delta lost.
- **Read with care:** every delta traded fewer trades, which flatters it while the average trade
  loses, and nothing set that against skipping at random. A later version needs that control.
- The check ran with none, so 2025-2026 stay unspent for strike choice. It only measures.

## Fear in the market

`fear.py` (2026-11-28, the owner: "research on the fear in the market and backtesting based on it";
docs/FEAR.md, its plan written first) builds a daily fear gauge, 0 extreme fear to 100 extreme
greed, as CNN's Fear & Greed Index is described. It has seven parts (`PARTS`): SPY against its
125-day average, 52-week highs against lows across every listed stock, 20 days of rising against
falling volume, the 5-day put/call ratio, VIX against its 50-day average, SPY against TLT, and HYG
against IEF over 20 days. Each is ranked against the 252 days to its close (`scores`) and averaged,
needing five (`gauge`). A close's gauge is used for the session after. Three questions on fearful
sessions (under 45, and extreme under 25) against the rest: the strategies' calls against puts
(the minute history's entries), the strategies and each family at real prices (once_a_day's
replay), and SPY over the next 1, 5 and 20 days. That's 27 tests, explored on 2023-2024 with none
under 0.05 / 27. The nearest leanings were the strategies +$598 a day after fear against −$498
(p 0.10) and SPY +0.9% over 5 days against +0.3% (p 0.10). The check ran with none, so 2025-2026
stay unspent. The Today page's Fear and greed card (`/api/fear`, `reading`) shows it as
information. The evening step "keep the fear gauge" (`keep`) fetches SPY, TLT, HYG and IEF's daily
candles, extends every stock's closes and volumes in its own copy (`extend_stocks`, `STOCK_FILE`;
the stock-news study's file stays as it is), takes VIX's latest close from the bot's recording
when Cboe's file lags, and keeps the recent readings. Put/call ends with ThetaData's file
(2026-11-06), so the live gauge has six parts.

## Sitting out a day

`sit_out.py` (2026-11-23, the owner, after a +4.9% gap and a choppy session lost $7,728: "red
flags from the past" to sit days out; docs/SIT-OUT.md). Described first on the days since 2016:
a gap's size says nothing about how straight the session runs (rank correlation 0.06), and the
strategies did better after big gaps. Straightness from 9:45 to 3:45 decides the bot's day
(choppiest fifth 1% green, straightest 91%). The morning forecast's "choppy" lean went with
better days. Its rule, fixed before it ran: no new entries from 10:46 on days the 10:30 trend
chance (the live facts, walk-forward) is in the lowest fifth of the 250 forecasts before. It's
judged against leaving out as many random days' late trades. On 2023-2024 it wasn't ahead of
chance (p 0.096), so the check wasn't run and 2025-2026 stay unspent for it (`TRIED` counts the
18 looked at). It only measures. A new sit-out rule is judged on days to come.

## Big and ordinary days

`day_kinds.py` (2026-11-14, the owner: a tab "that keeps growing as time goes on" separating the
strategies good on big days, on ordinary days, on both and on neither) sorts every replayable
strategy by its trades' total after fees on SPY's biggest fifth of days by range (`BIG_SHARE`) and
on the rest, at real option prices since 2023 (once_a_day.py's replay: its days through `SEEDED`,
its own after, each at the exits in force that day). The evening step "sort the strategies by big
days and ordinary days" adds each new day and replays at most `NIGHTLY_MOST` days kept for older
trading code a night; `sorts.json` keeps each evening's groups, so a row says when it moved. Fewer
than `MIN_TRADES` on either kind: not sorted. The days after `SEEDED` are kept apart (`fresh`, the
page's "New days"): the years before were looked at many times. The app's page (`view-kinds`,
`/api/day-kinds`) only reads the summary. It describes days gone (a day's kind is known only
after the close) and changes no trade. Every day through `SEEDED` is replayed at `SEEDED`'s exits
(`exits_day`), and its file says so (`exits`). From 2026-11-25 to 12-22 the nightly catch-up
replayed 741 of them at their own day's exits, the old scalping ones, so this page and the
calculator showed the years far too low (−$482,709 for −$185,973 on those days). A file without
the stamp isn't read, and once_a_day's replay stands until the day is replayed again.

## The switching account

`switching.py` (2026-12-23, the owner: "refine our best strategies to where they change with the market over
time. No one strategy is ever going to last forever"; docs/SWITCHING.md, its plan written first) keeps a paper
account that switches each month:
- **The choice:** before a month's first day, the ten strategies that made the most over the last 120 replayed
  days (day_kinds.py), from those the paper trader started (without the report card's losers). It uses only days
  before the month and never changes.
- **A day** is counted once from the paper fills, set against ten average strategies of the month's list. Two
  versions (`VERSIONS`): quiet days (big_days' flag) sat out from when the flag was made, and every day.
- **Kept** in data/switching/, a dated file for each choice and day, written once (`kept` raises if a month's
  choice is gone but its days are here: restore it, never choose again); record.json is made from them.
- **Judged once** (`judge`), at the 500th day from 2027-01-04, each version at one-sided 0.0125, by day and by
  month, the wider range used. It must beat average strategies sized up to swing as much, too: the ten best lately
  swing 1.8 times as much, so they win a good stretch by size alone. The owner is told ("SPY bot: the switching
  account"); the verdict is never redone. Don't change the rule or the judgment meanwhile (both were tightened on
  12/23, before the first day, after the research auditor's review).
- **Known going in:** on 2024 to 2026 eight ways of following recent winners didn't beat luck, and which day it
  switches moved the result by $13,000. Judge it on days to come only.

The evening step "keep the switching account's paper record"; a card on the Strategies page (`/api/strategies`).
It changes no trade.

## Every pair of indicators

`pair_combos.py` (2026-11-14, the owner: "combine a 2 indicator combination for every combination
possible and run it from 2023 to 2026"; docs/PAIR-COMBOS.md, its plan written first): the 190 pairs
of confluence.py's 20 votes the years can feed (`USED`: no order flow, breadth or VIX), each a
confluence strategy unchanged, at two exits (`EXITS`: 2:1 and no target), 380 versions, replayed
through the bot's own engine at real prices (once_a_day's `trades_of`), the bar allowing for 930.
On 2023-2024 none was a finalist, so the check (2026-11-15) judged none; every version was
described on 2025 to 2026-11-13 too. All 190 at 2:1 lost on every stretch; with no target 55 were
up over the four years, none beyond luck, every gain from the big days (none made money on both
kinds), and 2023-2024's order didn't carry on (rho 0.10). 2023-2026 are spent for every pair: a pair
chosen from these results is judged on days to come. It only measures.

## A stock's own news and the scanner

The owner, 2026-11-15: "transition it into being a scanner for all stock market tickers ... trade
certain tickers based on news, still trading options ... more focused on the ticker's individual
news" (docs/STOCK-NEWS.md, its plan written first).
- **The research** (`stock_news.py`): when a stock jolts on a story tagged with it alone, buying its
  option nearest the money the jolt's way or against it, $1,000 a trade at ThetaData's real bid and
  ask; 64 versions, explored on 2023-2024, checked once on 2025 to 2026-11-04 (`check`, which
  also describes every version on 2025 to 2026-11-13, as the owner asked before any result, so
  those days are spent too), 2020-2022 kept apart. On 2023-2024 (2026-11-15) none was a finalist:
  a jolted stock's next move was a coin flip (49.9% carried on overnight jolts), and every version
  with many trades lost about $100 of each $1,000 to the options' spread; most jolts' options were
  over 10% wide at the decision (the middle 25% at 9:35). A second round (2026-11-16, written
  first: the same trades in $10,000 of shares, `share_trade`, and the 50 biggest stocks' options,
  `biggest`; 80 versions at the bar for 144, `--more-explore`, `--more-check`) found none either:
  shares lost about 0.45% a trade following or fading, the cost of getting in and out. Both
  checks ran with none and described 2025 to 2026-11-13 the same way, so 2023 to 2026-11-13
  are spent for a stock's own news: a new rule is judged on the scanner's days. Its data: every
  story since 2020 (data/history/news-stocks/, out of the safe copy), every listed stock's daily
  candles and the minutes of the stocks with news (data/history/alpaca/news-stocks/), and the
  option quotes of those stocks
  (data/thetadata/stocks/: bought data, kept with ThetaData's archive), the jolted stocks first
  (`--fetch`), the rest after (`--fetch --rest`), before the subscription ends about 2026-12-10.
  It only measures.
- **The scanner** (`scanner.py`): the service keeps it running beside the bot from 9:20 AM
  (`daily._scanner_if_due`, its own process, one at a time by its lock, started again at most every
  5 minutes, stopped with the service; it ends itself at 4:01 PM). Each minute: every new story with
  when it was seen, the stocks with news of their own, their quotes and the options nearest the money
  of the `MOST` that moved most, from tastytrade's quotes (read only: it never sends an order), into
  data/scanner/ (copied off the disk nightly: after ThetaData ends, it's the only source of these
  prices). The app's Scanner page (`/api/scanner`) only reads its list.

## The days that pay

`surprise_days.py` (2026-11-16, the owner's number one priority: "we need to find out how best we
can spot these big days"; docs/SURPRISE-DAYS.md, its plan written first) asks whether a day SPY
runs further than its options priced (the same-day straddle bought at T at the ask pays by 3:45,
`pays`; SPY's net move beats its midpoint, `runs`) can be told at eight times from 9:45 to 1 PM,
from seven families of facts known by then (`FAMILIES`: the options' own behavior, other markets,
the shape of SPY's move, news, the volatility regime, dealer gamma as SPY moves, breadth) and
big_days' facts (`with_base`). Walk-forward only: one fact at a time (`screen`), by family and all
together (`models`), every minute 10:00 to 1:00 (`nowcast`). Explored on 2020-2024 at real option
prices: no finalist (the bar for 1,788). Walked on through 2025-2026 (`describe`, described): one
leader held, the 9:45 volatility-regime model, so it was checked once on 2016-2019 frozen
(`regime_check`, its rule written first, against the straddle priced by VIX: models can't be
trained on that estimate, which learns VIX's own errors) and failed (AUC 0.500). These days can't
be told from what's known by 1 PM; high gamma at the open and yesterday's surprise go with fewer
paying days. 2016-2026 are spent for these facts: a new rule is judged forward. It only measures.

`big_move_days.py` (2026-11-16, the owner: "do extensive research on today and any other day I've
recorded with the bot with these big moves and figure out why they moved"; docs/BIG-MOVE-DAYS.md,
its plan written first) makes a case file for every recorded day (`case`: the straddle at 9:46 to
3:45, the night's S&P and Nasdaq futures, `fetch_futures`, from tastytrade, read only, the
headlines by when they were first seen and their stories, `THEMES`, matched as whole words, the
session's legs, `legs`, with the related markets and order flow) and sets the big days against the
ordinary mornings nearest them (`compare`). On 36 days, 14 paid: one story (AI and chips) and one
way all day, but the same story and morning readings came as often before days that went nowhere,
and each hunch was already a fact the years found no better than luck. It only describes.

## Markets abroad and volume before the open

`foreign_markets.py` (2026-11-17, the owner: "look into foreign markets too"; docs/FOREIGN-MARKETS.md,
its plan written first) set 47 facts from abroad known by 9:45 (twelve US-listed country funds by the
minute from Alpaca, Taiwan's index from the exchange's own monthly files, VSTOXX from STOXX's free
file, Cboe's gauges abroad; Europe's index needs a login and Stooq and Yahoo forbid robots, so not
fetched) against surprise_days' targets, judged its way: no finalist on 2020-2024 (AUC 0.52 to 0.56),
the check (2025 to 2026-09-25) ran with none. Those days are spent for these facts.
`premarket_volume.py` (the same night, the owner: overnight and pre-market volume;
docs/PREMARKET-VOLUME.md) found SPY's and QQQ's volume and range from 4:00 to 9:29 against usual tell a
bigger rest of the day (`big_days._big`) at AUC about 0.66, passing its one check on 2025 to
2026-09-25; but they're a coin flip for the days that pay and add nothing to the 9:45 flag (a rule
built on the flag is judged forward only). Both only measure.
`futures_morning.py` (2026-11-20, the owner's "do it all"; docs/FUTURES-MORNING.md, written first)
sets the 30 futures kept each night (from 2026-11-11) against the 9:45 flag: each product's move,
range and volume from 4 PM to 9:45 against its usual (20 days before, at least 15), 13 combined
(`COMBINED`). The evening step "set the world's futures against the big-day flag" judges it once,
when `JUDGE_DAYS` days have the facts and the flag's forward record (about March 2027), and tells
the owner. Only days to come can test it: tastytrade keeps a few days of futures candles.

## Forced flows

`forced_flows.py` (2026-12-22, the owner: "let's do some extensive research on this bot and see how
we can improve it and possibly find an edge"; docs/FORCED-FLOWS.md, its plan written first) tests
published rules built on trades somebody has to make, exactly as published, on the days after their
papers' data. Judged once (three things, `check`, refused once run):
- **Rebalancing** (funds putting 60/40 back; Harvey, Mazzoleni and Melone), SPY against IEF: failed
  (944 days, −$0.15 a day on $25,000). The code reproduced the paper's own years first.
- **Its last-half-hour push in SPY:** failed (t 0.5): there on 2016 to March 2023, not seen since.
- **Treasuries at the month's end** (IEF bought at 3:56 PM three trading days before a month's last,
  sold on the last): passed, +0.146% a month over T-bills after costs (95 months, t 2.2), shrinking:
  about half of it came in 2019-2020, and since 2021 it's within luck (0.096%, t 1.2). Worth $5 to $15
  a month on $10,000, where a single month swings by about $66.

It only measures. Nothing here gives the bot a direction for SPY.

`month_end.py` (docs/MONTH-END.md, its plan written first) keeps that rule's paper record from
December 2026 ($10,000 of IEF a month): the evening step "keep the month-end Treasuries' paper
record", data/history/month-end.json, a card on the Swing trades page. Judged once, at its 60th
month (November 2031), telling the owner ("SPY bot: Treasuries at the month's end"); the verdict is
kept (month-end-verdict.json) and never redone. Don't change the rule or the judgment meanwhile. It
only measures.

## Many stocks: nights, days and the auctions

Two studies of the 1,000 most traded US stocks, for many small bets instead of one a day (2026-12-22
and 23, plans written first), at real auction prices. They explored on 2023-2024 and never earned a
look at 2020-2022 or 2025-2026. Their list of stocks (`nd.load_stocks`) is Alpaca's plus every symbol
the news of the time was tagged with, because Alpaca's leaves out most companies that merged or
failed: take it for any new stock study.
- **Night and day** (`night_and_day.py`, docs/NIGHT-AND-DAY.md): Lou, Polk and Skouras's overnight and
  daytime patterns, four rules. All four point the paper's way before costs (+1.2 to +3.5 hundredths
  of a percent a session, none beyond luck) and lose after them (costs 4.7 to 5.9). Not seen to pay a
  small account, and not shown to be gone.
- **Auction fade** (`auction_fade.py`, docs/AUCTION-FADE.md): limit orders waiting on the other side
  of the opening and closing auctions, hedged with SPY: eight versions, then a second round of three
  by the last trade before 4:00, the best case. None was a finalist. The closing auction lands 0.03%
  from the last trade on average. Standing against one more than 0.10% away made 0.020% a fill by the
  next open (give or take 0.018), against costs of 0.058%. Misses of 0.5% or more did best (112 in two
  years, 0.98% a fill), but by day that's within luck (t 1.9) and it was looked at afterwards: a rule on
  them needs its own plan, and to pass the explore, before any look at the unspent years.

Neither trades anything. 2023-2024 are spent for these rules.

## Which published patterns still work

`published_patterns.py` (2026-12-22, docs/PUBLISHED-PATTERNS.md, its plan written first) judges 207
published stock patterns on the years after each paper, from Chen and Zimmermann's free data
(data/research/published-patterns/, fetchable again). The typical one makes 0.17% a month in bigger
stocks after publication (0.41% in its paper's years) and 0.05% to 0.14% since 2016, before costs of
0.1% to 0.3%. Dividend months, the one named beforehand, are gone. Four passed the bar, and none is
an edge here: three made theirs decades ago, and the fourth is mostly the fee a short seller pays.
Before testing another published stock pattern, look it up there. It only measures.

## What the broker charges

docs/BROKER-FEES.md (2026-12-23) is arithmetic, not a test. tastytrade's fees are $1.24 a round trip.
Give both sets of exits when quoting what they do to the option buyers' replayed trades, because the
exits traded now were chosen partly from the same days:
- **At their own exits** (233,804 trades): −$2.60 each at tastytrade, −$1.44 with no commission (Alpaca,
  about $0.08), −$3.45 at Interactive Brokers ($2.09). They lose $1.36 before any fee.
- **At the exits traded now** (153,368 trades): −$0.98, +$0.18 (t 0.1) and −$1.83.

It's no edge, but it's the largest saving found, if another broker fills as well. Paper trades keep
paying tastytrade's fees, and the bar for real money doesn't move. The owner chose to stay with
tastytrade for now (2026-10-25): don't raise it again before it's time to write order code, and then
put the choice to them first, with small real fills at two brokers set side by side.

## The roadmap

`docs/ROADMAP.md` is the owner's plan, step by step (started 2026-10-29: real option prices
over years, an always-on machine, a research program one question at a time, then real money
once the bar is met). Read it when asked what's next, and update it as steps finish or the
owner changes it.

`thetadata.py` is step 1's start: ThetaData's option prices through the Theta Terminal, a Java
program the owner runs on this Mac from `~/ThetaTerminal` (`start.sh`; `login.sh` keeps their
ThetaData login in `creds.txt` there: never read or print it, as with `.env`). Downloading or
installing outside software (Java, the terminal) is the owner's to do. `check` sets its
end-of-day quotes against the recorded days' own last quotes (not like for like: its end of
day is 4:15 PM, the bot's last quote before 4); `check_minutes` (Value plan, 2026-11-06) sets
its quote at each minute against the bot's own `LAG` later, the days the bot's feed came late
apart, and keeps the result (`CHECK_FILE`); `fetch` keeps nothing until that `matches`. It
keeps each day's same-day options by the minute since 2020, strikes within `BAND` of SPY at
the open, in data/thetadata/minutes/ (bid and ask in cents, -1 where not quoted: a blank quote
is never a free option). The evening run keeps each new settled day while the terminal runs,
until `KEEP_UNTIL` (`keep_new`: the plan ends about then). That folder is out of the nightly
safe copy (`NOT_COPIED`: one zip a day since 2020); bought data can't be fetched again once the
subscription ends, so it's copied off this disk as one archive. Tests never reach the terminal (`get` is handed in).

`real_prices.py` (2026-11-06, at the owner's asking: "do it all") replays every day since
2023 through the bot's own engine, limits, fees and fills, fed SPY's minute candles as the
candle test is (`history.day_events`) plus the real bid and ask of each same-day option by
the minute (`book`: ThetaData's kept minutes, else the bot's own recording read a minute at a
time, so it carries on without a subscription). A minute's quote reaches the engine a `LAG`
after its time and again just after the bot would have acted on that minute's candle
(`SHOWN_AT`), so an order fills at that minute's real price, never a later one; options over
`NEAR_SPY` from SPY aren't passed on, and an unchanged quote's first showing is skipped (both
checked to change no result on a sample day). It replays `replayable` (history.testable plus
the credit spreads that need only prices), each option buyer also with the owner's two ways
to cut losses (`VARIANTS`: `stop_scale` 0.5, and `breakeven`, which exists only here as
`_with_breakeven`: never add it to the trading code to test it), always the strategies' own
exits. Its rules (the docstring) were fixed before any day was replayed: keep them. The
nightly step replays at most `NIGHTLY_MOST` new days; `--fidelity` sets it against the same
strategies replayed from the full recordings, `--holdout` replays 2020-2022 (the fresh years'
folder, ThetaData's prices from the main one) by hand, judged only for strategies that passed.
Its folder is in the safe copy's `NOT_COPIED`. It changes no trade; raise `METHOD` when what's
replayed or how it's priced changes.
Two tests use it the same way, each with its rule written down before it ran and its verdict
there: `dte.py` (docs/DAYS-TO-EXPIRY.md: options 1 to 7 days out, each shown under a same-day
symbol) and `morning.py` (docs/MORNING-WINDOW.md: entries only 9:45 to 11:00, and trend days
after, judged against leaving as many trades out at random). Neither passed on 2023 on
(2026-11-07), so neither ran on 2020-2022; a changed rule is a new test.

## Working here

```sh
uv run pytest                          # all tests; run before every commit
uv run ruff format . && uv run ruff check .
uv run spy0dte-app --check             # after changing the app's page: see The app
```

- Every push also runs those on GitHub (`.github/workflows/tests.yml`: Linux, a clean
  checkout, `uv sync --locked`). So a test may use only what's in the repository: nothing
  from `data/` or `.env`, nothing only a Mac has; one that needs a program that may be
  absent (git, rclone) skips without it.
- All trading times are New York time (`models.ET`). CSV timestamps are UTC ISO 8601.
- A weekday isn't always a trading day: count ahead with `holidays.py` (`is_trading_day`,
  `next_trading_day`, `trading_days_from`). The live bot doesn't need it (tastytrade tells
  it each day's hours); the app and anything that estimates a date do.
- Tests build New York times with `at(hour, minute, ...)` from `tests/conftest.py`.
- `data/` and `.env` are git-ignored. Never read, print, or commit `.env`: it holds the
  owner's tastytrade OAuth secret and refresh token.
- Don't run a live command (`spy0dte-paper`, `spy0dte-record`) against `data/` while the
  service runs; point test runs elsewhere with `--out`, and stop them afterwards.
- Commit messages: a short summary line, then a plain-English body of what changed.
