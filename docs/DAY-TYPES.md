# Telling the day's type in advance

The owner's goal (2026-11-08): "to be able to tell what is going to be a trending day and what is
going to be an ordinary day, or a choppy day ... with certainty ... or at least have a good idea
statistically what kind of day it might be. So I want you to research extensively what we can do
to achieve this. It doesn't matter how long it takes."

This plan was written on 2026-11-08, before any of the new facts below was gathered or measured,
and is kept as written. Changes after a stage's result are added below with their date, never
by editing what's here. Certainty isn't possible: much of a day's move comes from what happens
during it. The question is how good the odds can get, how early, and whether those odds pay.

## What a day is

From SPY's regular session, 9:30 AM to 4:00 PM:

- **Size:** the day's range (high minus low) against the average of the 14 trading days before.
- **Shape:** how far it went, open to close, as a share of its range (1.0: from one end to the
  other; near 0: back where it started).
- **Its type**, from those two:
  - **Trend day** (up or down): docs/TREND-DAYS.md's rule, unchanged. It opens in one quarter
    of its range and closes in the opposite quarter, and its size is at least 1.
  - **Choppy day:** size at least 1, but not a trend day. It moved a lot and went nowhere.
  - **Quiet day:** size under 1.

## The days (The One's split, as before)

- **Explore: 2023-2024.** Everything below is measured here, as often as needed.
- **Check: 2025 to 2026-11-04,** once, for the one model chosen while exploring, and only when
  the owner says to spend it.
- **Kept apart: 2020-2022,** once, only for a model that passed its check.

## New facts to gather

Each fact is used only from the moment it was known.

**Before the open:**

1. **Dealer positioning.** Every SPY option's open interest at the start of the day, across all
   expirations, from ThetaData (one request a day), with each option's gamma worked out from the
   day before's end-of-day prices. From that: the dealers' net gamma, using the usual assumption
   that dealers are short the puts and long the calls the public trades (an assumption, not a
   fact, so it's measured, not trusted); how far SPY is from the price where net gamma changes
   sign; the share in same-day options; the strikes with the most open interest above and below.
   This is the facts' main lead: Baltussen, Da, Lammers and Martens (Journal of Financial
   Economics, 2021) found the market's moves carry on through the day when dealers are short
   gamma, and don't when they're long.
2. **The market's own forecast of today's size:** the same-day at-the-money straddle's price
   (call plus put, the cost of betting on a move either way) at the day before's close for
   today's expiry, and at 9:31 from ThetaData's minutes; VIX1D's open; VIX9D and VIX (Cboe's
   daily files) for the slope of expectations.
3. **The recent days:** the size of the day before, of the last 5 and the last 22 (the usual
   volatility forecast, HAR); their shapes; NR7 and inside days; the gap.
4. **Pre-market:** SPY's range and volume from 4:00 to 9:30 AM (Alpaca), against the days before.
5. **Breadth before the open:** from every US stock's daily candles (already kept): the share of
   the 500 most traded above their 20- and 50-day averages, the day before's advancers against
   decliners, new highs against new lows.
6. **Scheduled news and the calendar:** from docs/WHY-TREND-DAYS.md.

**During the morning (at 9:45, 10:00, 10:30 and 11:00):**

7. **Breadth:** the 500 most traded stocks by the day before (by dollar volume over 20 days) by
   the minute: the share above their own open, a TICK-like count (stocks up on the minute less
   those down), its running total, and how many move with SPY.
8. **How much of the expected move is used:** the move and range so far against the 9:31
   straddle.
9. **Options trading:** same-day call against put volume so far, against the 14 days before; the
   straddle's price now against at 9:31 (whether the market expects more).
10. **Other markets so far:** junk bonds (HYG), small companies (IWM), Treasuries (TLT, IEF), the
    dollar (UUP), chips (SMH), banks (XLF), each against its own usual.
11. **SPY itself:** docs/WHY-TREND-DAYS.md's morning facts (the move, the range, one-sidedness,
    the opening drive, volume, the day before's high or low).

## How it's judged

1. **Each fact alone:** how well it sorts trend days from the rest (AUC: 0.5 is a coin, 1.0 is
   perfect), and how it lines up with size and with shape, the bar raised for every fact and
   time tried (Bonferroni).
2. **All of them together,** a model at each time (9:30, 9:45, 10:00, 10:30, 11:00), fitted
   walk-forward inside the explore years: on the days before only, refitted every 21 trading
   days, first tested once 120 days are behind it. Two kinds: a plain logistic regression and a
   small gradient-boosted model. For each:
   - AUC on the days it was tested on;
   - the Brier skill score: how much better its probabilities are than always saying the usual
     rate (0: no better; 1: perfect);
   - calibration: of the days it gave about 40%, did about 40% trend?
   - at a fixed share of days flagged (the top 10%, 20% and 30%): how many flagged days were trend
     days, and how many trend days were flagged.
   The same for the three types at once, and for size alone (how much of it is predictable).
3. **Whether it pays,** only once a model's flagged days are trend days often enough to pay on
   paper: on the explore years, the break-even share comes from what trend-following strategies
   make on trend days and lose on others (docs/TREND-DAYS.md, re-measured on 2023-2024 alone).
   Then the strategies trade only on flagged days, from the moment of the flag, through the bot's
   engine at real prices, against flagging as many days at random.

## The check, once

The model, the time and the threshold chosen on the explore years are written down here first.
On 2025 to 2026-11-04 it passes if its AUC's cautious end (one-sided, the bar raised for the
number of times of day tried) is above 0.5, its Brier skill score is above 0, and its flagged
days are trend days more often than the usual rate in both halves of those days by date. If a
trading version was chosen, it must also make money beyond luck by day, against as many random
days, in both halves. Only then 2020-2022, once.

It only measures. Nothing in the bot changes unless the owner asks, after a check is passed.

## What exploring found (2023-2024, run 2026-11-08)

475 days: 86 trend days, 112 choppy days, 277 quiet days. Every model was tested walk-forward on
the 355 days from mid-2023 on, each day forecast only by a model fitted on the days before it.
All of it is in `data/research/day-types.json` (`uv run python -m spy0dte.day_types`).

### 1. The size of the day is predictable. Its shape mostly isn't.

| How much of the day's size is foretold (R², walk-forward; 0 is none, 1 is all) | |
|---|---|
| The usual volatility forecast (the last day, week and month) | 0.11 |
| That, with VIX's expected move and VIX1D at the open | 0.25 |
| Every fact known before the open | 0.26 |
| At the open (with the 9:31 straddle) | 0.34 |
| By 10:30 | 0.43 |
| By 11:00 | 0.48 |

The market prices the day's size, and fairly well. On the fifth of days when the 9:31 same-day
straddle was dearest against recent days' ranges, 77% were big days (29% trend, 47% choppy),
averaging 1.47 times the usual range. On the cheapest fifth, 15% were (7% trend, 7% choppy).
Before the open the size forecast leans on VIX's expected move against recent ranges, today's
options' volatility at the close before, VIX9D against VIX (near-term fear above longer-term),
pre-market volume and range, and new highs against new lows.

Whether a big day trends or chops is close to a coin flip. Among the 198 big days, no fact told
trend days from choppy ones beyond luck. The best were stocks moving together early (a low
dispersion at 9:45: AUC 0.61), the early TICK (0.59) and open interest bunched near the price
(0.59).

### 2. Dealer gamma does what the research says, mostly through size

| Dealers' net gamma before the open (fifths) | Trend days | Choppy days | Size | Shape |
|---|---|---|---|---|
| Most short (−$17.6 to −$8.9 billion per 1% move) | 25% | 33% | 1.18 | 0.49 |
| | 20% | 25% | 1.07 | 0.48 |
| | 22% | 21% | 1.00 | 0.48 |
| | 12% | 22% | 0.93 | 0.46 |
| Most long (+$1.3 to +$13.7 billion) | 12% | 17% | 0.97 | 0.43 |

When dealers were short gamma, days were bigger and trended twice as often, as Baltussen, Da,
Lammers and Martens (2021) found. But choppy days rose too, and SPY's distance below the price
where gamma flips told the same story. Alone, gamma sorted trend days at an AUC of 0.61, not
beyond luck with 157 facts tried.

### 3. A trend day's chance, all facts together

| Known by | AUC (walk-forward) | Of the top fifth of days flagged, trend days | Brier skill |
|---|---|---|---|
| Before the open | 0.63 | 31% (22 of 71) | +0.013 |
| The open | 0.63 | 27% | +0.018 |
| 9:45 | 0.63 | 27% | +0.018 |
| 10:00 | 0.62 | 27% | +0.017 |
| 10:30 | 0.66 | 32% | +0.028 |
| 11:00 | 0.66 to 0.68 | 32% to 37% | +0.024 |

The usual rate is 18%. The chances it gave were honest (of the days it gave 30-40%, 31-37%
trended), but it almost never gave more than 40%. The best it does is pick out days about twice
as likely as usual to trend, and that's the most these facts can say. Gradient-boosted models did
no better than the plain one, and using every fact at once (rather than the 8 strongest, chosen
on the training days) did no better either.

**What comes after the morning isn't foretold.** From each time of the morning to the close,
SPY's further move in the way it had gone was unpredictable (R² below 0 at every time). On
average it added a little at 10:30 (+0.06 of a usual range) and nothing at the other times.

### 4. Whether it pays

The trend-followers, chosen on 2023-2024 alone (11 strategies: `data/research/
trend-followers-explore.json`), were replayed on every day at real prices: all day, and entering
only after each time in the way SPY had moved by then (`data/research/day-types-replay/`).

| Entering | A trend day | Another day | Every day | Flags must be right at least |
|---|---|---|---|---|
| All day | +$483 | −$172 | −$54 | 26% |
| From 9:45, the move's way | +$332 | −$141 | −$56 | 30% |
| From 10:00 | +$338 | −$120 | −$37 | 26% |
| From 10:30 | +$362 | −$102 | −$18 | 22% |
| From 11:00 | +$278 | −$112 | −$42 | 29% |

No way of flagging days made money beyond luck. The closest:

- **Trading all day, on the days whose size was forecast biggest before the open** (the top
  fifth): +$64 a day (plain model) and +$78 (boosted), against −$41 for every day. It was ahead
  in every version tried (both models; the top 10%, 20% and 30%), but each cautious end was
  below zero (−$94 to −$110 for the top fifth).
- Flagging by a trend day's chance did less well. Flagging later in the morning and entering
  then lost, at almost every time and share.

These flatter the strategies a little, since the 11 were chosen on these same days' trend days.

## Where it stands (2026-11-08)

- **Certainty isn't there.** The best odds are about 1 in 3 that a flagged day trends, against 1
  in 5.5 for any day. Nothing here gives more than about 40% on any day.
- **A day's size is the part that can be known,** before the open, from what options and the
  pre-market already show.
- **The one lead worth checking:** trading the trend-followers only on days forecast to be big,
  decided before the open. On these years it was ahead in every version, but not beyond luck.
- The check years (2025 to 2026-11-04) are still unseen. Spending them is the owner's call.

## More facts: the news, the economy, the calendar, the world (2026-11-08, second round)

The owner asked to keep going: "maybe we can come up with some probabilities for every day based
on news and the economy and any other factor that tends to move or not move markets." Added, each
from when it was known, still on 2023-2024 only:

- **Economic surprises:** every release headline giving the number against its estimate (4,676
  since 2016: CPI, PPI, PCE, payrolls, jobless claims, retail sales, GDP, ISM, PMIs, consumer
  sentiment and more; `releases`, kept in `data/research/releases.json`), each surprise measured
  against the same series' earlier surprises. The 8:30 ones are known before the open, the 10:00
  ones from 10:05.
- **Overnight news by subject:** the stories from the close to 9:25 about inflation, the Fed,
  jobs, earnings, the biggest companies, tariffs, banks, yields, war and oil.
- **The calendar:** monthly and quarterly option expirations, VIX's expiry, the month's first day,
  the quarter's end, the days before and after a Fed decision, the Fed's quiet period, the day
  after a holiday.
- **The biggest companies' gaps at the open** (earnings and other company news).
- **Markets abroad overnight:** funds for Japan, China, emerging markets and Europe, Treasuries,
  gold, oil, the dollar and junk bonds, from the close before to 9:29 (`fetch_world`).
- **How the day before ended:** its last hour, where it closed in its range, VIX's change.
- **Who traded the same-day options in the morning** (`option_flow`): each minute's trades
  against that minute's quote, buyer or seller, weighted by delta and gamma. That's the public's
  net delta and gamma bought by each time.

### What they added

| Facts | With the day's size | Telling trend days |
|---|---|---|
| Economic surprises (8:30) | bigger days (+0.20) | AUC 0.56 |
| Economic surprises by 10:30 | bigger days (+0.24) | AUC 0.59 |
| Days with an important release | bigger days (+0.22) | AUC 0.54 |
| The biggest overnight move abroad | bigger days (+0.18) | AUC 0.55 |
| Overnight news, by subject | little (jobs news +0.17) | AUC 0.45 to 0.58 |
| The calendar (expirations, Fed days and quiet period, quarter end, holidays) | nothing | AUC 0.49 to 0.52 |
| The biggest companies' gaps | bigger days (+0.13) | AUC 0.50 to 0.52 |
| How the day before ended | little | AUC 0.49 to 0.51 |
| Option buyers and sellers in the morning | some | AUC 0.36 to 0.53 |

None of them told trend days apart beyond luck (216 facts tried), and the models didn't improve.
The news, the economy and markets abroad all go with how big a day is, which the options already
price. They don't say whether it will trend.

**The direction can't be told before 10:30.** A model of whether SPY closes above its open sorted
days at AUC 0.52 before the open and at the open, and only reached 0.65 by 10:30, when the
morning's move is already part of the answer.

**The option buyers trade against the morning.** When SPY has risen, the public has been selling
calls and buying puts, and the other way round (net delta bought against the day's direction:
−0.17 by 9:45, −0.44 by 11:00). What they did said nothing about what SPY did after (correlation
with the rest of the day under 0.09 at every time).

### The probabilities for every day

Each day of 2023-2024 from mid-2023 now has the forecast it would have had, made from the days
before only, before the open, at the open and at 10:30: the chance of a quiet, choppy and trend
day, of closing above the open, and the expected size (`data/research/day-forecasts.json`).

How honest they were (at the open; of the days given each chance, how many it came true on):

| Chance given | Quiet | Choppy | Trend |
|---|---|---|---|
| 0-10% | 8% of 12 days | 8% of 73 | 8% of 85 |
| 10-20% | 40% of 15 | 24% of 100 | 19% of 131 |
| 20-30% | 20% of 30 | 25% of 72 | 20% of 98 |
| 30-40% | 37% of 35 | 31% of 45 | 23% of 30 |
| 40-50% | 55% of 40 | 43% of 30 | 40% of 10 |
| 50-60% | 52% of 44 | 47% of 17 | |
| 60-70% | 53% of 47 | 38% of 8 | |
| 70-80% | 77% of 56 | 50% of 8 | |
| 80-90% | 75% of 56 | | |
| 90-100% | 95% of 20 | | |

**A quiet day can be told, often with confidence.** Its chance spans the whole range and comes
true about as often as it says. A choppy day's chance reaches about 50%. A trend day's rarely
passes 40%. The expected size held too:

| Size expected at the open | Days | Size came | Big days |
|---|---|---|---|
| Under 0.8 | 102 | 0.73 | 21% |
| 0.8 to 0.95 | 86 | 0.94 | 31% |
| 0.95 to 1.1 | 76 | 1.13 | 54% |
| 1.1 to 1.3 | 48 | 1.28 | 69% |
| 1.3 and over | 43 | 1.57 | 79% |

### Trading on them (still not beyond luck)

- **Sitting out the days most likely quiet:** trading only the 30% of days least likely quiet
  (decided before the open), the trend-followers made +$37 a day, against −$41 on every day
  ($3,909 in all against −$14,648). For all 85 option buyers it lost less than every day, by
  $113 to $302 a day against as many days at random. That held in every version (before the open
  and at it; 30%, 50% and 70% of days), but no cautious end was above zero, and the 85 still lost
  on the days traded.
- **Dealer gamma as a switch:** the trend-followers about broke even on the fifth of days most
  short of gamma (+$3 a day) and lost most on the fifth most long (−$147). The strategies betting
  on a turn lost in every fifth (−$125 to −$199 a day), most when dealers were long gamma, so
  gamma isn't a switch to them.
- **Buying the straddle when it's cheap:** the at-the-money same-day straddle, bought at 9:31 at
  the ask and sold at 3:45 at the bid (real quotes, every day), lost $20.87 a time (8% of its $257
  cost) and won on 36% of days. Its result couldn't be forecast (R² below 0 in every model): the
  straddle prices the day's size about as well as all these facts together.

## Where it stands (2026-11-08, after the second round)

- **The size of the day is knowable, and quiet days with confidence.** That comes mostly from
  what options already price, sharpened a little by the economy's surprises, markets abroad and
  the pre-market.
- **Trend or chop, and up or down, aren't knowable from any of this before 10:30.** That covers
  news, the economy, the calendar, markets abroad, breadth, dealer gamma and option trading.
- **The one practical lead is staying out of the days forecast quiet.** It was better than as
  many random days in every version tried on these years, but never beyond luck: 355 days aren't
  enough to tell an edge this size from chance. The check years, or a forward record, would.

## The check: staying out of the days forecast quiet (written 2026-11-08, before it ran)

The owner chose (2026-11-08) both to check the lead once and to show the forecast every
morning. This is the rule, chosen on 2023-2024 alone and written down before any day of the
check years was forecast or judged. It runs once (`uv run python -m spy0dte.day_types --check`,
kept in `data/research/day-types-check.json`, never run again).

- **The days:** every whole trading day from 2025-01-02 to 2026-11-04 that the bot's engine can
  replay at ThetaData's real prices (half days left out).
- **The forecast:** each day's chance of a quiet day, before the open, made as on the explore
  years: `walk(rows, facts_known(rows, "before"), "type", "linear", 8)`. That's the plain model
  (multinomial logistic regression) on the 8 before-the-open facts chosen on its training days
  alone, fitted on every day from 2023 to the day before, refitted every 21 trading days. The
  facts are `facts_of` as of this commit.
- **The flag, decided before the open:** a day is traded when its chance of not being quiet is
  at or above the 70th percentile of the same chances given on the 250 trading days before it.
  That's the 30% of days least likely quiet, by a cutoff any morning could know.
- **The trading:** the 11 trend-followers chosen on 2023-2024 (`data/research/
  trend-followers-explore.json`), all day, with the 2:1 exits, through the bot's engine at real
  prices (`replay_day`'s "all"). On other days nothing trades. Shown beside it, not judged: the
  85 option buyers' result on the same days (`data/morning/first`).
- **It passes only if all four hold** (one-sided, at 95%: one rule, one check):
  1. it makes money: the flagged days' average result, less 1.645 times its standard error,
     is above zero;
  2. it beats as many check days at random: each flagged day's result less the average check
     day's, the same way, is above zero;
  3. both halves of the check days, by date, make money on their flagged days;
  4. the forecast is honest: its quiet chances sort quiet days from the rest better than a coin
     (Mann-Whitney, one-sided p under 0.05), and its Brier skill against the training days' usual
     rate is above zero.
- **If it passes:** 2020-2022, once, only for it. Either way the forecast is shown in the app as
  information, and it changes no trade unless the owner asks.

## The morning forecast in the app (from 2026-11-09)

The owner's choice: show the day's odds every morning, as information, while the check runs.

- **When:** each trading morning from 9:12 AM, before the bot starts, the service makes it once
  (`daily.forecast_due`, `uv run python -m spy0dte.day_types --morning`), into
  `data/forecasts/DAY.json`. The game plan's card "The day's odds" shows it.
- **What it says:** the chances of a quiet, choppy and trend day; the expected size (times the
  usual range, and in dollars); the chance of closing above the open; and how often past days
  given the same chance came true.
- **From what:** only what the bot can always get, so it doesn't change when ThetaData's plan
  ends: the recent days, Cboe's VIX family, the calendar, the news and economic releases (to
  9:10), the pre-market and markets abroad (to 8:55, since Alpaca's free minutes come 15 minutes
  late). On 2023-2024 these forecast as well as all the before-the-open facts (quiet days sorted
  at AUC 0.70 against 0.69; size R² 0.24 against 0.26).
- **Fitted each evening** on every day so far (`keep_live`, the evening run's step "fit the
  morning's day-type forecast"), which also writes what came beside each forecast, the day
  after. The card keeps the record: how often the likeliest type came true.
- **It trades nothing.** No strategy reads it.

## The check's verdict (run 2026-11-08): it didn't pass

459 days, 2025-01-02 to 2026-11-04, run once (`data/research/day-types-check.json`). One change
after the rule was written, disclosed here: `facts_of` was reorganized so the morning forecast
could share it. The facts were identical on every day compared, except that a run's first days
now have their overnight moves and pre-market volume measured against warm-up days (only the
first days of 2023 differ, which are training days here).

| The rule's tests | Needed | Came |
|---|---|---|
| 1. The flagged days make money | cautious end above $0 | −$141.99 a day (cautious −$251.10) |
| 2. Better than as many days at random | cautious end above $0 | −$68.89 a day (cautious −$178.01) |
| 3. Both halves make money | both above $0 | −$27.14 and −$214.95 a day |
| 4. The quiet forecast is honest | AUC better than a coin, Brier skill above 0 | **AUC 0.768 (p < 10⁻²²), Brier skill 0.186** |

**The forecast held; the trading on it didn't.** On days it had never seen, the chance of a quiet
day sorted quiet days better than on the explore years. But trading the trend-followers only on
the 139 days least likely quiet lost more a day (−$142) than trading every day (−$73). The 85
option buyers did the same (−$835 a day on the flagged days, against −$668 on all).

Why, by what the flagged days turned out to be:

| | Of the flagged days | Trend-followers a day | The same kind, not flagged |
|---|---|---|---|
| Trend days | 21% | +$377 | +$681 |
| Choppy days | 48% | −$76 | +$205 |
| Quiet days after all | 31% | −$595 | −$243 |

On days the market expects to be big, options cost more, because it expects the move too. A
trend day paid less than an unexpected one, and a big day that came quiet cost more than twice
as much. Knowing a day's size gives no edge, since the options already price it (as the straddle
showed on the explore years). An edge would need to tell trend from chop, and nothing here does.

It didn't pass, so 2020-2022 stay unlooked at. The morning forecast stays in the app as
information: its quiet chances held up on unseen days, and it trades nothing.

## SPY's largest holdings (2026-11-08, explore years only)

The owner asked for data on the companies inside SPY that move it most. Gathered: State Street's
holdings file (`data/research/spy-holdings.json`, as of 2026-11-05: 504 holdings, the 10 largest
40% of the fund); the 40 largest by the minute from 4 AM to the close since November 2022
(`fetch_megacaps`); and the 10 largest's news, from which each one's earnings dates are read
(`earnings_dates`: the "EPS $X beats $Y estimate" headline about that company alone). A
holding's weight on a past day is its shares times that day's price, with stock splits found
from the prices (Walmart's, NVIDIA's and Broadcom's in 2024). Each day's facts (`megacap_facts`),
from when each was known: before the open, the giants' weighted pre-market move, the biggest
one's, how many moved 3% or more, how far apart they moved, their pre-market trading, and how
many reported since the close or report tonight; during the morning, how much of SPY's move is
theirs, how much of their weight went SPY's way, and the 10 largest against the other stocks.

What they said on 2023-2024 (`data/research/day-types-megacaps.json`, 241 facts tried):

| | Days | Trend | Choppy | Quiet | Size |
|---|---|---|---|---|---|
| **One of the 10 largest reported since the close** | 42 | **38%** | 36% | 26% | 1.34 |
| None did | 433 | 16% | 22% | 61% | 1.00 |
| One of the 10 largest 4% or more from its close before the open | 46 | 28% | 33% | 39% | 1.29 |
| One reports after today's close | 36 | 25% | 33% | 42% | 1.09 |

- **Earnings mornings were the strongest sign of a trend day known before the open** found here:
  38% against 16% (one-sided Fisher p = 0.001), and quiet 26% against 61% (p = 0.00001). With
  241 facts tried, that's not beyond luck by itself. On those days the 11 trend-followers made
  +$179 a day (57% green) against −$77 on the others, and the straddle was barely dearer (0.62 of
  the usual range against 0.56): the options didn't seem to price it all.
- **Broad moves trended more than narrow ones.** By 10:30, when the giants carried about half of
  SPY's move, 32% of days trended. When they carried nearly all of it, 13% did.
- **The giants moving SPY's way by 10:30** sorted trend days at AUC 0.63 (beyond luck). When
  most of their weight went SPY's way, 31% trended, against 17% when little did.
- **Added to the models, they changed little** (a trend day's AUC 0.605 to 0.609 before the open,
  0.651 to 0.665 at 10:30). Most days, the giants say what SPY's own facts already do.
- One caution: the 10 largest are today's. NVIDIA and Broadcom are among them partly because
  they grew in these years.

## A second check: the giants' earnings mornings (written 2026-11-08, before it ran)

A new rule, so its own check, on the same check years. They've been used once (for the quiet
days), so the bar is raised: each test at 97.5% one-sided (1.96 standard errors) instead of 95%.
Nothing about earnings mornings on the check years has been looked at: their news wasn't fully
downloaded when this was written.

- **The days:** every whole trading day from 2025-01-02 to 2026-11-04 that the bot's engine can
  replay at real prices.
- **An earnings morning:** a day whose session is the first to trade on a report by one of SPY's
  10 largest holdings (the 2026-11-05 list, Alphabet once), from `earnings_dates` and
  `reaction_day` as of this commit.
- **The trading:** the 11 trend-followers, all day, 2:1 exits, at real prices (`replay_day`'s
  "all"), on earnings mornings only.
- **It passes only if all four hold:**
  1. the earnings mornings make money: their average, less 1.96 standard errors, above zero;
  2. they beat as many check days at random the same way (each earnings morning's result less
     the average check day's);
  3. both halves of the check days, by date, make money on their earnings mornings;
  4. earnings mornings were trend days more often than other days (one-sided Fisher, p under
     0.025).
- **If it passes:** 2020-2022 once, then it's the owner's call whether anything trades on it.

## The second check's verdict (run 2026-11-08): it didn't pass

459 days, 43 of them earnings mornings (`data/research/day-types-check-earnings.json`).

| The rule's tests (at 97.5%) | Needed | Came |
|---|---|---|
| 1. Earnings mornings make money | cautious end above $0 | +$31.60 a morning (cautious −$191.34) |
| 2. Better than as many days at random | cautious end above $0 | +$104.70 a day (cautious −$118.25) |
| 3. Both halves make money | both above $0 | +$31.90 and +$31.31 a morning |
| 4. More trend days on earnings mornings | Fisher p under 0.025 | 18.6% against 15.4% (p = 0.36) |

The trend lift seen on 2023-2024 (38% against 16%) was mostly luck: on the days after, earnings
mornings trended little more than other days. What did hold, in both spans, is that they're
big days: quiet on 30% of them against 61% of other days (26% against 61% before). The
trend-followers made money on them in both halves of the check years, +$32 a morning against
−$73 on every day, but far from enough to tell from chance on 43 days.

Nothing passed, so 2020-2022 stay unlooked at. The giants' earnings mornings are worth watching
forward as big days, not as trend days.

**Does one giant lead the market?** (2023-2024.) For each of the 40 largest, how far it ran
ahead of SPY by 10:00 and by 10:30, set against SPY's further move to the close. 80 tries; none
beyond luck. The closest was Mastercard by 10:30: the further it ran ahead of SPY, the less SPY
went on (rank correlation −0.15, p = 0.001, not enough for 80 tries). The loose pattern was
defensive and financial names ahead (Mastercard, Coca-Cola, Johnson & Johnson, Exxon, Visa,
JPMorgan) before weaker afternoons, and tech names ahead (Microsoft, Netflix, Amazon, Palo Alto)
before slightly stronger ones. That's no more than a lead to watch.
