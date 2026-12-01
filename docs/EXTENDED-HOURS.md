# 23-hour trading: what changes for the bot

Asked on 2026-11-30 by the owner ("we gotta definitely have to start focusing on adapting with the
market change and the extended trading hours"), after the day's review found the change in the
headlines. This is the audit, what was done, and what's next.

## What's changing

From **Sunday, December 6, 2026 at 9 PM ET**, Nasdaq and NYSE Arca, where SPY trades, plan to trade
US stocks 23 hours a day, five days a week:
- the week runs from Sunday 9 PM to Friday 8 PM;
- trading pauses from 8 to 9 PM each weekday for maintenance;
- the NYSE's own session doesn't change, and other exchanges (Cboe EDGX, MEMX, 24X) have rules to
  join;
- the launch depends on the consolidated market data feeds being ready, so the date could slip.

Sources: [Nasdaq](https://www.nasdaq.com/newsroom/nasdaq-explains-what-is-23-5-trading),
[K&L Gates](https://www.klgates.com/thought-leadership/23/5-Trading-Begins-Sunday-Reviewing-What-Public-Companies-Need-to-Know-11-30-2026),
[Sullivan & Cromwell](https://www.sullcrom.com/insights/memo/2026/November/Preparing-Issuers-23-5-Trading).

**What doesn't change: the options.** SPY's same-day options trade 9:30 to 4 and expire at 4 PM.
The bot trades only them, so its trading day stays 9:30 to 4. What changes is SPY itself trading
through the night: new information before the open, and readings built on the old hours (4 AM to
8 PM) that may now read differently.

## The audit (2026-11-30)

Every part of the bot that reads SPY outside 9:30 to 4:

| Part | What it reads | After 12/6 |
|---|---|---|
| The live bot's hours (`recorder.todays_hours`) | tastytrade's NYSE session: `open_at` 9:30, `close_at` 4:00. The extended hours are a separate field (`close_at_ext`, 8 PM today). | Should stay 9:30 to 4. **Guard added:** `paper.early_close` refuses a close after 4 PM and logs it, since the options expire at 4. |
| SPY's daily bars (recorder) | SPY's 30-minute regular-hours candles, added up | Safe while the feed's regular hours stay 9:30 to 4. Check on 12/7. |
| The strategies and every backtest | Regular-hours candles from 9:30 (`history.session`, the TradingView ports' `_regular_hours`) | Safe. |
| The minute history | 9:00 to 4:15 of each day (`history.KEEP_FROM`) | Safe, but the night isn't kept. **Added:** `overnight_session.py` keeps it. |
| The morning briefing (`overnight.py`) | After hours to 8 PM; "pre-market" is SPY's latest price against the last close | Same windows. "Since the close" now takes in the night's trading too, as it should. |
| The pre-market file and the game plan's levels (`data/premarket`, `plan.premarket`, `level_watch`) | 4:00 to 9:30 | Same window. The night's high and low aren't levels yet (see below). |
| The day-type forecast's live facts (`day_types`, 4:00 to 8:55) | Pre-market range and volume against the 20 days before | Same window, but trained on years without a night session. If trading moves into the night, the pre-market can read quieter than it used to. The relative readings settle after 20 days; the forecast's record before and after is worth describing. |
| Research windows (pre-market volume, foreign markets, events) | Fixed clock windows | Unchanged. They describe past years. |
| Order flow (recorder) | Trade updates from 9:20 | The note about stale trade updates before the open may stop applying. Recorded from 9:20 only, so no change. |
| The backup recorder's overnight watch | S&P and Nasdaq futures | Unchanged. SPY itself could be watched too, later. |
| The headline mood's window (`headlines.previous_close`) | From 4 PM on the weekday before | Unrelated to 23/5. It misses headlines after a half day or a holiday. No strategy uses it to trade (none sets `mood_filter`); only the machine learning's shadow features read it. It's left as it is: trading code, so changing it would rescore every recorded day and re-replay the years for no trade's sake. |

## Done on 2026-11-30

- **The night after a half day** is measured from its 1 PM close (`holidays.last_close`), in the
  briefing and the overnight futures watch. Before, both saw nothing after Friday 11/27.
- **The paper trader refuses a close later than 4 PM** from tastytrade (`paper.early_close`).
- **The bot's own minute candles keep their last minute** (`history.own_minutes`).
- **SPY's night is kept** every evening (`overnight_session.py`, the evening step "keep SPY's night
  (23-hour trading from 12/6)"). SPY's and QQQ's minutes from the last close to 9:30 go into
  data/overnight/DAY.csv, counted after hours, night and before the open. From 12/7, a night without
  SPY trades is said as a problem. On 11/30, Friday after its half day had 235 minutes after hours,
  none at night (no exchange traded then) and 310 before the open.

## Checks on the first days (Monday 12/7 and Tuesday 12/8)

1. `data/sessions.csv` says 09:30 to 16:00 for 12/7, and the bot's log has no "closes at" warning.
2. The evening step's note shows SPY minutes at night. If it says a problem, Alpaca may not carry
   the new session; then try tastytrade's own extended-hours candles.
3. The morning briefing's after-hours and "since the close" moves look sensible against the night
   file.
4. The pre-market file still runs 4:00 to 9:30, and the game plan's pre-market levels look as they
   did.
5. SPY's daily bar for 12/7 (`data/daily/SPY.csv`) matches the regular session's high and low, not
   the night's.

## What it opens, for research

These can only be judged on days to come, so each needs its plan written first, once a few weeks of
nights are kept and their facts can be measured as they really come:
- **Does the night tell the day?** The night's range and volume against the 20 nights before, set
  against the 9:45 big-day flag (as futures_morning.py does for the futures).
- **Do the opening strategies change?** If prices are found overnight, the gap at 9:30 may mean
  something else. gap-and-go, gap-fill and the opening-range strategies are worth describing before
  and after, as a description and never a verdict.
- **New levels:** the night's high and low as game-plan levels, once they've been seen.
- **The pre-market readings' drift:** the day-type forecast's pre-market facts before and after.
