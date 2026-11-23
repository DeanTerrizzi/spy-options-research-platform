# Spotting the days that pay

The owner, 2026-11-16, after the big-day strategies' result (docs/BIG-DAYS.md): "that's our number
one priority, I want you to do extensive research for hours, or days, or a month, I don't care how
long it takes, but we need to find out how best we can spot these big days."

This is the plan, written and committed before any of it was run. The research is
`src/spy0dte/surprise_days.py`. It only measures: nothing here trades.

## The question

The strategies make their money on days SPY runs further than its options priced, in time to ride
it. The 9:45 flag finds wide days but not those: its hits made +$2,685 a day for the big-day
strategies on 2025-2026, the big days it missed +$7,081. So the question is **how early, and how
well, can a day be told that will move further than its options price, from the moment it's told
to 3:45 PM?** Not "a big day", which is told well already, but a big day the options didn't
expect.

big_days.py found that coin flip from 9:31 to 11:00 with the usual facts (VIX and its family, the
calendar, releases, dealer gamma at the open, the morning's range, volume, repricing and realized
volatility). This study looks where it didn't: later in the day, the options' own behavior through
the morning, other markets, the shape of SPY's move, the news, the volatility regime, dealer gamma
as SPY moves, and breadth.

## The targets, fixed

At each decision time T (`TIMES`: 9:45, 10:00, 10:30, 11:00, 11:30, 12:00, 12:30, 1:00):

- **Pays**: the same-day at-the-money straddle bought at T at the ask and sold at 3:45 at the bid
  makes money after fees (real quotes, ThetaData's minutes, 2020 on). This is what a day that ran
  further than priced looks like to an option buyer.
- **Runs**: SPY's net move from T to 3:45, either way, is larger than the straddle's midpoint at T.
  One-way runs are what the strategies ride; a day that swings both ways can pay a straddle and
  still lose for them.
- **The money** (2023 on, the real-price replay): every replayable strategy's trades entered from
  T, one contract each, as kept by once_a_day.py, the day's total.
- **Priced by VIX** (every day from 2016): the same two targets with the straddle estimated from
  VIX at the close before (`approx_straddle`), its ratio to the real straddle and the real spread
  measured on the exploring days alone. This is for the check years, which have no option quotes.

## The facts, by family (each known at T, from data that existed then)

Each family is fixed here; its facts are added to `FACTS` before it's run.

- **Base**: big_days.py's facts, as its rows hold them, so a new family is judged on what it adds.
- **A. The options' own behavior** (2020 on): the at-the-money implied volatility at T against the
  open's; the straddle's decay so far against what time alone would have taken; the skew (a put
  and a call a straddle's width away, their mids against each other) and its change; the calls'
  and puts' quotes widening. Do the options under-react as a run starts?
- **B. Other markets** (2016 on, Alpaca's minutes: QQQ, IWM, DIA, RSP, XLF, XLK, SMH, TLT, IEF,
  HYG, GLD, UUP): each one's move since the open and since the close before, against its usual;
  how many of them agree with SPY's direction; the equal-weighted against the cap-weighted (RSP
  against SPY), small against large (IWM), credit (HYG), bonds (TLT), the dollar (UUP).
- **C. The shape of SPY's move so far** (2016 on): how efficient it is (the net move over the path
  traveled), how many new highs or lows of the day it's made and how lately, the share of minutes
  on one side of VWAP, the opening range's break and when, the first half hour's return (the
  published intraday momentum: the first half hour tells the last), the run of one-minute moves
  the same way.
- **D. News flow** (2016 on, Alpaca's headlines, each from 5 minutes after it's published): the
  count of headlines tagged SPY or the index's largest companies since the close before and in
  the last hour, against the usual; the share with words of alarm fixed here (`ALARM`: war,
  attack, sanctions, tariff, default, crash, emergency, halt, downgrade, bankruptcy, recession,
  plunge, surge, shock, crisis).
- **E. The volatility regime** (1990 on, daily): realized volatility over 1, 5 and 20 days against
  VIX the day before it (how often the options have been too cheap lately), the last 5 and 20 days'
  surprises (days moving further than VIX priced), VIX's change over 1 and 5 days.
- **F. Dealer gamma as SPY moves** (2020 on): the morning's open interest, gamma reckoned at SPY's
  price at T, its sign and size against the usual, and how far SPY is from the gamma flip.
- **G. Breadth** (2023 on, 500 stocks by the minute): the share up on the day at T, its change
  over the last half hour, the spread between the share up and SPY's move.

## How it's told, walk-forward only

- **One fact at a time**: each fact's AUC for each target at each time, every day forecast only by
  how the fact sorted the days before (rank against the training days), Bonferroni across every
  fact, target and time tried (`TRIED`), and the same sign in both halves of the days.
- **By family and all together**: plain logistic regression and gradient-boosted trees, each day
  forecast by a model fitted on the days before only (refit every 21 trading days), the strongest
  facts chosen on the training days alone, as big_days.py does.
- **As the day goes** (`nowcast`): every minute from 10:00 to 1:00, the chance from the model of
  the last time passed; a day is flagged the first minute its chance passes the cutoff (the top
  fifth of the forecasts of the 250 days before at that time).

## How it's judged

- **Explore** on 2020-01-01 to 2024-12-31, as often as needed: real option prices, the money on
  2023-2024.
- **A finalist** is a forecast, at a time, whose walk-forward AUC for pays or runs has its cautious
  end (one-sided 95%, Bonferroni for `TRIED`) above 0.5, is above 0.5 in both halves of the days,
  agrees with the VIX-priced target on those days (AUC above 0.5 for it too, so the check years'
  estimate measures the same thing), and whose flagged days' straddle (bought at T, sold at 3:45)
  beats every day's by day; on 2023-2024 the money on flagged days is set against as many days
  picked at random, by day.
- **Described, not judged**: 2025-01-01 to 2026-11-13. Those days have been looked at for big days
  again and again (big_days.py's check, the big-day strategies), so a result there says little.
- **The check, once**, on 2016-01-01 to 2019-12-31 for the finalists that need only 2016's data
  (families B, C, D, E and the base's facts that exist then), against the VIX-priced targets
  (`check`, refused once run). factors.py described those years at the daily level for its topics
  (2026-11-08), so a finalist from family E is judged there with that said.
- **Forward**: any finalist that passes is made live by the service from the day after, and
  judged once at 60 days flagged (about a year at a fifth of days), by the same rule and the money
  on flagged days against random ones.
- **Older option prices**: ThetaData's Standard plan has SPY's options from 2016 (its Professional
  plan, from 2012). Buying it would let the check use real prices; that's the owner's call, not
  assumed here.

## What a result is for

A flag that tells the paying days would change how much the bot trades on a day, a choice that
waits for the owner and for readiness.py's bar. A result that says these days can't be told is a
result too: then what the bot needs is a way to lose less on the days it can't tell.

## What 2020-2024 found (2026-11-16)

- **One fact at a time** (1,500 tried: every fact at every time, for pays and runs): no finalist.
  The strongest, about 0.56-0.57 AUC in both halves at most times, were dealer gamma at the open
  (big_days' `gex`), SPY's distance from the gamma flip, and VIX9D against VIX. They tell the days
  that won't pay better than the days that will: in the top fifth of gamma 25% of days paid at
  10:00 against 35% of all days, while the best fifth of any fact paid 39-41%.
- **By family and all together** (272 models, the bar for 1,788): no finalist. 16 flagged days
  whose straddle beat as many random days' at 5%, about what luck gives (14).
- **As the day goes** (every minute 10:00 to 1:00, families B, C, E and the base): the flag fired
  on most days (553 and 599 of 820) and its straddle did no better than any day's at the same
  minute (+$0.15 and +$5.39 a day, within luck).
- **2025-2026, described** (the 10 models whose flagged days' straddle did best on 2020-2024,
  walked on): 7 did worse than an ordinary day. One held: the 9:45 volatility-regime model
  (family E, plain logistic, for pays), flagged days' straddle +$52.36 against -$1.11 (86 days,
  p 0.044), the strategies +$897 against -$154 (p 0.083). One of ten under 5% is about luck.
- **The VIX-priced targets can't train**: a model fitted to them learns where VIX misprices the real
  straddle (AUC 0.58 for them) and tells nothing of the days that pay (0.49). So a model for the
  check years has to be fitted on real prices.

## The regime flag's check, written before it runs (2026-11-16)

Not a finalist by the rule above, so this is a new idea chosen after seeing 2020-2026, checked on
days none of it was fitted or chosen on:

- **The model**: the plain logistic model (day_types' `linear`) on family E's nine facts at 9:45
  (`E_gap`, `E_size_1d`, `E_surprise_1d`, `_5d`, `_20d`, `E_surprised_20d`, `E_vix`,
  `E_vix_change_1d`, `_5d`), fitted once on every 2020-2024 day with real quotes for `pays`, then
  frozen (`REGIME_FACTS`, `regime_model`). What it learned: a day pays more often after VIX has
  risen over five days and after a day that moved little for what VIX priced.
- **The days**: 2016-01-01 to 2019-12-31, each day's chance from the frozen model; flagged, the
  top fifth against up to the 250 days before (at least 60), as big_days flags.
- **It passes** only if all three hold: its AUC for `pays_vix` has its cautious end (one-sided
  95%) above 0.5; it's above 0.5 in both halves of those days; and the flagged days' VIX-priced
  straddle (SPY's net move from 9:45 to 3:45 against the estimated midpoint times the measured ask,
  less fees) beats as many days at random, one-sided 5%.
- **Said first**: factors.py described those years at the daily level for its topics (2026-11-08),
  VIX's moves among them, so these days aren't wholly unseen for family E. The VIX-priced straddle
  is an estimate calibrated on 2020-2024. Run once (`--regime-check`, refused once run). If it
  passes, it's made live and judged forward at 60 flagged days by the money on them against
  random days; if not, these facts can't tell the days that pay either.

## The regime check's result (2026-11-16)

Failed. On 2016-2019's 975 days the frozen model's AUC for `pays_vix` was 0.500 (cautious end
0.466; halves 0.49 and 0.53), for `runs_vix` 0.496; its 185 flagged days' VIX-priced straddle lost
$24.38 a day against $19.77 for any day (p 0.75). What held on 2020-2026 was those years'.

## What it comes to

On every day since 2016, nothing known by 1 PM told the days SPY would run further than its
options priced: not the options' own behavior through the morning, other markets, the shape of
SPY's move, the news, the volatility regime, dealer gamma as SPY moves, or breadth; not alone, by
family, all together, or minute by minute. The options price the rest of the day about right
from what can be seen. What can be told is the other side, weakly: high dealer gamma at the open
and a big surprise the day before go with fewer paying days (the options are dearer then or SPY
is held), which is a day to trade less, not a day to trade more, and 2020-2026 are spent for
judging that here. These facts' days are spent: a new rule built from them is judged forward.
