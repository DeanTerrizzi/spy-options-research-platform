# Spotting a big day early

The owner (2026-11-10): "spot a big move day early, I think that's going to be our top priority,
doesn't have to be perfect but should be at least somewhat accurate." Their choices that night:
- **Both kinds of big:** a day that's simply big, and a day bigger than the options priced,
  measured side by side, with trading judged only on "bigger than priced".
- **The years:** explore on 2020-2024, check once on 2025-2026.

This plan was written on 2026-11-10, before any of it was run, and is kept as written. Results are
added below it with their date. `big_days.py` does it. It only measures.

## Why "bigger than priced"

The day-type study (docs/DAY-TYPES.md) found a day's size can be forecast before the open: its
quiet-day chance held on unseen days (AUC 0.77). But trading the trend-followers on the days
forecast big lost more than trading every day. The market expects those days to be big too, so
the options cost more. An option buyer is paid only for a move bigger than what the options
charged.

One version of that hasn't been tested: **by mid-morning, has SPY already moved more than the
opening options priced, and does the rest of that day keep outrunning what options cost by then?**
Option prices react as the morning goes. The question is whether they react enough.

## The days

Every day with same-day SPY options in ThetaData's minutes (`data/thetadata/minutes/`).
- Until mid-2022 SPY's daily options expired only on Mondays, Wednesdays and Fridays, so 2020 to
  mid-2022 has those days only.
- SPY's minutes come from the minute history: Alpaca's, in `data/history/fresh/` through 2022 and
  `data/history/` from 2023.
- Half days are left out.

| | |
|---|---|
| **Explore: 2020-01-02 to 2024-12-31** (about 980 days) | The first 250 only train the models; every later day is forecast walk-forward. |
| **Check: 2025-01-02 to 2026-11-06** | Once. |
| **Forward** | From the day after the check, for anything that passes. |

## The decision times

Before the open (9:31, with the open known), 9:45, 10:00, 10:30 and 11:00. Each fact is used only
from the minute it was known.

## The targets, at each decision time T

- **Simply big:** SPY's range from T to 3:45 PM (its high less its low) against its usual for that
  part of the day (the average of the same window over the 20 days before). A day is **big** when
  that's above the 70th percentile of the 250 days before it, so about 30% of days.
- **Bigger than priced:** the same-day at-the-money straddle (the call and the put at the strike
  nearest SPY), bought at T at the ask and sold at 3:45 PM at the bid, ThetaData's real quotes, less
  tastytrade's fees (`the_one.fee`):
  - in dollars, for one straddle;
  - as a share of what it cost;
  - **bigger than priced** when it makes money after costs.

  The same at the midpoints (no spread, no fees) is shown beside it, to separate the forecast from
  the costs.

## The facts (only ones that exist on every day since 2020)

- **Before the open:**
  - the usual volatility forecast: the last day's, 5 days' and 22 days' ranges against the usual;
  - VIX, VIX9D against VIX, VIX3M against VIX, VVIX and SKEW, at the close before (Cboe);
  - the calendar (`day_types.calendar_of`): option expiry, the Fed's meeting day and the days
    around it, month and quarter ends, the day after a holiday;
  - whether a high-impact economic release came out at 8:30 (`day_types.releases`);
  - dealer gamma and the distance to its flip (`day_types.positioning`, from ThetaData's chain);
  - the opening gap.
- **At the open:** the 9:31 straddle against the usual range (what the options price for the day).
- **At each later time T:**
  - SPY's range and move so far against the usual and against what the opening straddle priced
    (**the surprise so far**);
  - where the close sits in the range so far;
  - volume so far against the usual at that time;
  - the straddle at T against the opening one scaled for the time left (whether the options have
    repriced);
  - realized volatility so far (one-minute moves) against the opening straddle's implied.

## The models, walk-forward

- Every day from the 251st is forecast by models fitted only on the days before it, refitted every
  21 trading days.
- The 8 strongest facts are chosen on the training days alone (`day_types._strongest`).
- Two kinds, as in the day-type study: plain (logistic and linear regression) and gradient-boosted.
- They forecast both targets: big or not, and the straddle's return.

**Reported on the exploring days**, at each time:
- how well each target is told (AUC, Brier skill against the usual rate, R²);
- how honest the chances are;
- **of the days flagged** (the top 10%, 20% and 30% by each forecast, by a cutoff from the 250
  days before), how many were big and how many bigger than priced, against the usual share.

## Trading on it, judged on the exploring days

On each flagged day the straddle is bought at T and sold at 3:45 PM, as above. It's judged by day
(every forecast day counted, $0 when not flagged) against every day, and against as many days at
random.

The single rule taken to the check is chosen on the exploring days. It's the decision time, the
model, the forecast flagged on, and the share flagged with the highest cautious end of its mean day
(the mean less 1.645 standard errors). It must also have made money in both halves of the
exploring forecast days and beaten as many random days. If none does, nothing is checked, and that
is the result.

## The check, once

The chosen rule, written into this file before it runs, over 2025-01-02 to 2026-11-06. It passes
only if all four hold:
1. **It makes money:** the flagged days' mean straddle result, less 2.13 standard errors (one-sided
   95%, allowing for the 3 day-type rules judged on these days: the two before and this one), is
   above zero.
2. **It beats random days:** each day's result less the average day's, the same way, is above zero.
3. **Both halves of the check days**, by date, make money on their flagged days.
4. **The forecast is honest:** it sorts "bigger than priced" days from the rest better than a coin
   (Mann-Whitney, one-sided p under 0.05).

If it passes, it's shown in the app each morning as information and paper trades from the next day
(a straddle strategy, on paper only). If it fails, the size forecast stays as it is, and nothing
trades on it.

## What "somewhat accurate" will mean here

At each time the doc will say plainly: of the days flagged, how many really were big, and how many
bigger than priced, against how many usually are. That's the accuracy the owner asked for, whether
or not it's enough to trade.

## What exploring found (2020-2024, run 2026-11-10)

975 days with same-day options (2020-01-03 to 2024-12-31). The first 250 only train; the 725 from
2021-08-18 on are each forecast by models fitted on the days before
(`data/research/big-days.json`, `uv run python -m spy0dte.big_days --explore`).

### 1. A big day can be told, from before the open on, and well

| Decision time | "Simply big": AUC, Brier skill (plain model) | Of the top 10% flagged, big | Of the top 20%, big | Usually big |
|---|---|---|---|---|
| Before the open (9:31) | 0.79, +0.25 | 79% | 67% | 31% |
| 9:45 | 0.78, +0.24 | 79% | 67% | 31% |
| 10:00 | 0.78, +0.25 | 77% (79% boosted) | 70% | 31% |
| 10:30 | 0.80, +0.27 | 75% | 70% | 32% |
| 11:00 | 0.79, +0.27 | 79% | 71% | 31% |

On days it hadn't seen, the forecast sorted big rest-of-days from the rest at an AUC near 0.8.
- **Of the 10% of days it flagged, about 4 in 5 were big**, against fewer than 1 in 3 usually.
- **Of the top 20%, about 2 in 3.**

That's the "somewhat accurate" the owner asked for, and then some. Waiting for the morning adds
little: most of it is known before the open (recent ranges, the VIX family, the opening
straddle).

### 2. Bigger than the options priced can't be told

| Decision time | "Bigger than priced": AUC (plain, boosted) | Straddle's return: rank correlation | Usually bigger than priced |
|---|---|---|---|
| 9:31 | 0.53, 0.48 | +0.02 | 37% |
| 9:45 | 0.53, 0.53 | +0.07 | 38% |
| 10:00 | 0.53, 0.49 | +0.04 | 37% |
| 10:30 | 0.49, 0.52 | +0.03 | 34% |
| 11:00 | 0.52, 0.51 | +0.03 | 33% |

**A coin flip at every time.** Even when SPY has already moved more by 10:00 than the opening
options priced, the rest of the day's straddle, at its 10:00 price, doesn't pay more often. The
options reprice as the morning goes.

### 3. The straddle on the flagged days

- **Bought every day,** the same-day straddle lost $15 to $21 a day (won 33-38% of days; at the
  midpoints, without the spread and fees, it lost 19-26% of its cost).
- **On the days flagged big, it lost much less, or made a little.** For example, at 9:45:

  | Flagged (9:45, gradient-boosted) | Days | Big | Bigger than priced | Straddle a flagged day |
  |---|---|---|---|---|
  | Top 10% | 70 | 77% | 50% | +$36.10 |
  | Top 20% | 143 | 63% | 46% | +$19.63 |
  | Top 30% | 200 | 56% | 43% | -$0.42 |
  | Every day | 725 | 31% | 38% | -$17.73 |

  The flags pick days where the straddle loses less than usual. None was ahead by more than luck:
  every cautious end of the mean day was below zero.

### The rule for the check (chosen by the plan's test, written here before it runs)

Of the 90 versions tried, one made money in both halves and beat the average day by its cautious
end: **at 9:45, flag the days in the top 20% of the gradient-boosted forecast of a big rest of the
day** (cutoff: the 80th percentile of the forecasts of up to the 250 days before), and on them
buy the same-day at-the-money straddle at 9:46's ask and sell it at 3:45 PM's bid.

| On the exploring days | |
|---|---|
| Flagged | 143 of 725 days |
| A day, every forecast day counted | +$3.87 (cautious end -$3.31) |
| A flagged day | +$19.63, against -$17.73 every day |
| Halves (a flagged day) | +$0.23, +$27.70 |
| Big, of the flagged days | 63% (usually 31%) |

Its own cautious end was below zero on the exploring days, so passing the check would take better
days than those. The check runs once (`--check`, kept in `data/research/big-days-check.json`):
- the same model, facts and refitting;
- every day from 2025-01-02 to 2026-11-06, each forecast from all the days before it;
- judged by the four tests above, at 2.13 standard errors.

## The check's verdict (run 2026-11-10): the flag held, the trading didn't

461 days, 2025-01-02 to 2026-11-06, each forecast only from the days before it, run once
(`data/research/big-days-check.json`).

| | Needed | Came |
|---|---|---|
| 1. The flagged days make money | cautious end above $0 | +$18.60 a flagged day, cautious end -$96.58 |
| 2. Better than the average day | cautious end above $0 | +$18.68, cautious end -$96.50 |
| 3. Both halves make money | both above $0 | +$76.93, then -$38.40 |
| 4. Sorts "bigger than priced" days | AUC above a coin (p < 0.05) | AUC 0.494 (p 0.59) |

**It didn't pass, so nothing trades on it.** But the flag itself held on days it had never seen:

| On the check days | Flagged at 9:45 (87 days) | Every day (461) |
|---|---|---|
| Big for the rest of the day | **70%** | 31% |
| Bigger than the options priced | 34% | 36% |
| The straddle a day | +$18.60 | -$0.07 |

- **The big-day forecast's AUC was 0.77 on these days** (0.75 to 0.80 on the exploring days). A
  9:45 flag is right about 7 times in 10, against 3 in 10 for any day. That's well beyond "somewhat
  accurate".
- **The options knew it too.** Flagged days were no more often bigger than priced (34% against
  36%), and the straddle's result swung with a handful of days: up a lot in the first half, down in
  the second.

**What it says:**
- The size of the rest of a day is knowable from 9:45, and even before the open, from recent
  ranges, the VIX family and what the opening options cost.
- Whether it moves more than the options charge isn't knowable from any of this, at any time of
  the morning.
- Buying options on a day because it will be big doesn't pay, since the price of the options
  already says the same. An edge from a big-day flag would have to come from something other
  than buying the move: what to sell, what to skip, how much to risk.
- The check days are now spent for this family (four day-type rules judged on them), and the
  exploring years 2020-2024 were used. A new rule built on the flag is judged on days to come.

## Using the flag: the plan (written 2026-11-10, before any of it was built or measured)

The owner chose all three uses: show the flag, risk less on days it calls quiet, and sell
defined-risk spreads on those days. The check days are spent, so the two trading uses are judged
only on days to come, by the rules below, fixed now.

### 1. The 9:45 flag, live

- **The forecast:** the checked one (9:45, gradient-boosted, a big rest of the day) from the facts
  the bot always has live. Left out:
  - dealer gamma (ThetaData's chain, whose plan ends 2026-12-10);
  - the release facts (the headline archive is fetched in the evening);
  - volume so far (the bot's feed counts about half of Alpaca's every-exchange volume, which the
    usual is made of).
- **Before it's used,** its walk-forward accuracy on every day from 2021-08 to 2026-11-06 is
  measured and written below. That's descriptive, since those days are already seen.
- **Each evening** (a step of the evening run), the day's row is added and the model is refitted
  on every day so far. The cutoffs come from the walk-forward forecasts of the 250 days before:
  - **big:** the top 20%, the checked share;
  - **quiet:** the bottom 30%, the share the day-type check's quiet flag used.
- **Each trading morning at 9:46,** the service makes the flag from the bot's own recording (SPY's
  minutes to 9:45, the same-day options' quotes at 9:31 and 9:46) into
  `data/forecasts/big-DAY.json`, stamped with when it was made.
- **The app** shows it on the game plan, beside the day's odds, with its record: of the days
  flagged big, quiet and neither, how many were big. It trades nothing itself.

### 2. Risking less on days flagged quiet (a forward measurement)

The bot's results already show what risking less would have done, so this is measured on its
paper trades, not by changing them.
- **Recorded each evening** in `data/research/big-days-forward.json`: each day's flag and chance,
  what came (big or not, the straddle's result), and the bot's paper result on the trades it
  opened after the flag was made, all strategies and by style.
- **Judged once, when 40 days flagged quiet are in:** skipping the bot's trades after 9:45 on
  those days, set against skipping as many days at random from the same days, by day
  (`report_card.low_end`'s way). It **helps** if the cautious end of what skipping saved, beyond
  random skipping, is above zero (one-sided 95%), and both halves of the days agree.
- **If it helps,** the owner is told, and whether to act on it (a size setting, or sitting those
  days out) is the owner's call.

### 3. Selling defined-risk spreads on days flagged quiet (a forward paper test)

- **First, explored on 2021-08-18 to 2024-12-31,** where every day has its walk-forward flag:
  - a same-day iron condor sold at 9:46 on days flagged quiet: the short strikes a multiple of
    the 9:46 straddle's price from SPY (0.5, 0.75, 1 or 1.25), wings $1, $2 or $3 beyond;
  - bought back at 3:45 PM, or held to the close at intrinsic value;
  - at natural prices (sell at the bid, buy at the ask) with tastytrade's fees as charged
    (`the_one.fee`: $1 a contract to open either way);
  - the quiet share 20%, 30% or 40%;
  - set against the same condor sold every day.
- **The version with the highest cautious end of its mean day** that made money in both halves
  is built as a strategy (`quiet-condor`, style "spread") reading the 9:46 flag. It paper trades
  from the next trading day after it's built, each in its own account, as every strategy does.
- **Judged once, at its 60th trade or on 2027-11-10:** the cautious end of its mean result a trade
  above zero, both halves making money, and no single loss over its credit's limit (the wing
  width) beyond what its rule allows. If none made money in both halves on the explore days,
  nothing is built, and that's the result.

## Use 1, live (2026-11-10)

The live forecast (the checked one, without gamma, the releases archive and volume), walk-forward
over every day from 2021-08-18 to 2026-11-09 (1,187 days, all already seen, so this describes):
- AUC 0.75, Brier skill +0.20;
- of the 224 days it flagged big, 66% were big; of the 320 it flagged quiet, 12.5% were; of all
  days, 31%.

It's made each trading morning from 9:47. Its first flag was 2026-11-10's, made late (12:57 PM)
since the service wasn't restarted during the session: **usual** (a 24% chance of a big rest of
the day). The service makes it at 9:47 from 2026-11-11.

## Use 3, explored: no condor to build (2026-11-10)

All 72 condor versions on the 725 exploring days with a forecast
(`data/research/big-days-condor.json`):
- **Sold every day, no version made money.**
- **On the days flagged quiet, 56 of the 72 did better than every day,** but only 8 made money,
  all of them held to the close: the best +$4.17 a trade, 85% won, worst -$261.
- **The bot can't hold to the close.** Its risk limits flatten every position at 3:45 PM,
  spreads included. Writing the "held to the close" exit into the plan was a mistake: no strategy
  of this bot could trade it. Of the 36 versions it can trade (bought back at 3:45 PM, at the
  ask), none made money (-$3.60 to -$10 a trade on the flagged days) and none was up in both
  halves.

**By the plan's rule, nothing is built.** Buying the condor back at 3:45 costs about $8 a trade
more than letting it settle, and that's more than the quiet flag earns. Letting spreads settle at
the close would mean changing the bot's risk limits for them, which is the owner's call. Even
then, the best version was break-even within luck on these days.

## Use 2: the forward record

It starts with tomorrow's 9:47 flag. Each evening the step "refit the 9:45 big-day flag" records
the day's flag and the bot's paper results after it. The judgment comes once 40 days flagged quiet
are in, by the rule above: at 30% of days, about three months.

## Trading only on days flagged big, described (2026-11-16)

The owner, 2026-11-16: "what if we only trade on big days". 2023 to 2026-11-13 are spent for rules
built on the flag, so this describes them and judges nothing: every replayable strategy's trades at
real prices (once_a_day.py's replay, one contract each, at its exits as of 2026-11-13), on each
day as the flag would have called it at 9:45 by a model that never saw that day (`forecast` with
the live facts, `flags` at the live shares), counting the trades entered from 9:47, when the flag
is made.

| Days | Days | All strategies a day | Green days |
|---|---|---|---|
| Every day | 963 | −$175 | 36% |
| Flagged big at 9:45 | 202 | −$190 | 33% |
| Flagged neither | 485 | −$217 | 36% |
| Flagged quiet | 276 | −$91 | 36% |
| Big in hindsight (the biggest fifth by SPY's range) | 193 | +$5,073 | 62% |
| Ordinary in hindsight | 770 | −$1,491 | 29% |

- **Trading only on days flagged big would have lost about as much a day as trading every day.**
  By year: −$592 a day in 2023, +$723 in 2024, +$181 in 2025, −$1,554 in 2026.
- **The flag's big isn't the strategies' big.** It forecasts that the rest of the day will range
  widely, and it's right about that 7 times in 10. But the strategies make their money on one kind
  of wide day, a trend that runs one way, and lose on wide days that swing both ways. Of the 202
  flagged days, 77 were in the biggest fifth by range (+$3,308 a day); the other 125 lost
  $2,345 a day, more than an ordinary day.
- **Most big days weren't flagged.** 116 of the 193 weren't, and they made +$6,245 a day. Several
  of the best days came flagged quiet (2026-10-16, 2026-08-04, 2024-09-03): their moves began after
  9:45.
- **Days flagged quiet lost the least.** That's the opposite of what use 2 hopes for; its forward
  record, judged once at 40 quiet days, is still the test.

Telling a trend day from a swinging one early is what's missing; day_types.py found the size of a
day predictable and its shape not (docs/DAY-TYPES.md).

### If big days could be known: the big-day strategies (described, 2026-11-16)

The owner, 2026-11-16: "what if we only traded the strategies that make money on big days and
somehow we were able to figure out what a big day is." The same replay, the strategies chosen on
2023-2024 alone and followed on 2025-2026, trades from 9:47, big meaning the biggest fifth by SPY's
range (known only after the close).

- **The big-day strategies stay big-day strategies.** 86 of the 116 made money on 2023-2024's big
  days; 80 of those did on 2025-2026's too, and the order held (rank correlation 0.91 across 107).
  But choosing barely matters: nearly every strategy buys options the way SPY moves, so every
  strategy wins on big days. The 86 made +$5,381 a big day on 2025-2026 and lost $1,651 an ordinary
  one; all 116 made +$5,175 and lost $1,723.
- **Known perfectly, it pays a lot.** Trading the 86 only on 2025-2026's 106 big days: about
  +$570,000, green 58% of those days. A detector whose mistakes were ordinary days would pay if
  right more than 23% of the time.
- **The flag's mistakes aren't ordinary days, and its hits aren't the paying days.** For the 86 on
  2025-2026: the flag's big days that were big made +$2,685 a day; the ones that weren't lost
  $3,575 a day; the big days it missed made +$7,081 a day. With mistakes like its own, a detector
  would need to be right 57% of the time; the flag was right 47%. On 2023-2024 it needed 26% and
  was right 32%.
- **What pays is the surprise.** The flag finds days that already look wild by 9:45, when the
  options are already priced for a wide day; the days that pay most are the quiet-looking ones
  that then run one way, when the options were cheap. Telling those apart in advance is the
  question section 2 found to be a coin flip: bigger than the options priced can't be told.
