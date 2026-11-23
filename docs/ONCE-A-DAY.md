# Once a day

The owner, 2026-11-13: "can you do some research on if every strategy traded only once a day,
would any of them make decent money?"

This is the plan, written and committed before any day is replayed. The code is
`src/spy0dte/once_a_day.py`. Like the other studies, it only measures: no trade changes. If
something passes, switching it on is the owner's call.

## What's known already

- At real option prices, no strategy makes money as it trades (docs/ROADMAP.md, real_prices.py),
  and changing its exits doesn't change that (docs/GIVEBACK.md, BREAKEVEN.md, EXIT-CHOICES.md).
- Entries only from 9:45 to 11:00 failed their test (docs/MORNING-WINDOW.md). No half hour of
  the day pays after costs (timeofday.py).
- Every strategy already has a daily limit, `max_trades_per_day`. Of the 116 tested here, 23
  are already at 1, 25 at 2, 8 at 3, 4 at 4 and 56 at 6 (the default).

What's new here: each strategy's first trade of the day alone, at real prices over two years.

## What "once a day" means

Each strategy takes its first trade of the day and no more. That's exactly what
`max_trades_per_day` = 1 would trade, for two reasons:
- the bot counts a trade only when its entry fills;
- nothing after the first entry changes the first trade.

A test holds that on a made-up day. On about one day in ten, the strategies are also run at
`max_trades_per_day` = 1, and any strategy whose result differs from its first trade is counted
and reported.

Before this plan was committed, one exploring day (2023-03-15) was replayed to time it and to try
the self-check: about 22 seconds a day on one core. 114 strategies ran that day (two read the VIX
family), they made 201 trades, and all 114 matched at once a day. Only those counts were looked
at, not any result.

## The strategies

These are the 116 strategies that can be replayed over the years (`real_prices.replayable`): the
candle test's strategies and the credit spreads.

The other 21 decide from things the bot only has on its own recorded days (since September
2026): option flows, other markets, breadth, headlines, dealer gamma and the straddle. Those are
too few days to judge. They're left out: absorption-fade, breadth-breakout,
combo-breadth-htf-vwap, combo-vix-vwap-ema, early-move, early-move-candle,
expected-move-breakout, expected-move-fade, flow-vwap-break, flux-bias, gamma-fade, gamma-walls,
news-mood, option-volume-surge, put-call-fade, risk-divergence, shock-fade, shock-follow,
skew-shift, tech-leads, vix-divergence.

## How it's priced

Each day is replayed once through the bot's own engine, limits, fills and fees, at real option
prices (`real_prices.day_events`: ThetaData's minutes, else the bot's own recordings). Every
strategy is at its exits as it trades on 2026-11-13 (`exits.in_force`, `exits.maker`):
- its reward : risk target chosen from its past, or 2:1;
- its own stop;
- the close at 3:45 PM;
- the strategies that keep their own exits (the spreads, the baseline, the forward tests) keep
  them.

Every trade is kept: the strategy, when it opened and closed, and its result after fees. One run
gives both "once a day" (each strategy's first trade) and "as it trades now" (all its trades).

The targets trading now were chosen from days that include these, from the minute history's
estimates of all of each strategy's trades, not these prices or its first trades. That's one
ratio out of five for each strategy, a small choice, but it flatters these days a little.

## The days

As giveback.py's, breakeven.py's and exit_choices.py's:

- **Explore:** 2023-01-01 to 2024-12-31.
- **Check:** 2025-01-01 to 2026-11-04, once, for the finalists only. It's refused once run.
- The bot's own recorded days after that are shown with the check, described, not judged.
- 2020-2022 are not used.

## What's judged

Each strategy, trading once a day, by real_prices.py's own rule for "makes money":

- **the cautious end of its average trade is above zero,** with the bar set for every strategy
  version judged at real prices on these days (Bonferroni, `reward_risk._judged`). That's these
  116 and the 434 that real_prices.py judged (each strategy as it is and with its three ways of
  cutting losses), so 550 in all;
- **and both halves of its days were up.**

That's a **finalist**. Only finalists go to the check, which is judged by the same rule, the bar
allowing for the finalists.

With one trade a day, a trade and a day are the same thing. A day it didn't trade counts as
nothing.

## Described, not judged

"Decent money" is described for every strategy, at one contract:

- its trades, how many won, the average trade, the two years' total and a year's;
- its worst and best trade, and how much of its total came from its best five trades;
- when its first trade usually came;
- its trades and total as it trades now, for comparison.

All 116 together, by day:

- **once a day against as they trade now.** While the average trade loses, any way of trading
  less loses less. So this says how much less is traded, not whether the first trade is any
  good;
- **the first trade against a trade of the same strategy that day at random** (the average of
  its trades that day). This says whether the day's first signal is better than the others, and
  it's the fair way to judge trading less (report_card.low_end's rule).

## The exploring years, 2023-2024 (2026-11-13)

All 497 days (data/research/once-a-day/explore.json). The self-check ran on 50 days: all 5,700
strategy-days at `max_trades_per_day` = 1 made exactly their first trade.

**No strategy makes money once a day: no finalist of the 116.** For none of them is the cautious
end of its average trade above zero at the bar for 550 tried. So the check had nothing to run
(check.json), and 2025 to 2026-11-04 stay unspent for once a day.

**Seven of the best looked as good as they do because their rules were chosen on these days.**
Dean's Strategy and the six TradingView pairs (marked † below) came out of searches of
2023-2024 (docs/DEANS-STRATEGY.md, TRADINGVIEW-PAIRS.md). All seven failed their checks on
2025-2026 already. Even here, on the days they were chosen from, none passes. Together they made
+$24,278 once a day.

### All of them together

| | Trades | Two years | A trade | Worst day | The biggest fifth of days (by SPY's move) | The rest |
|---|---|---|---|---|---|---|
| As they trade now | 82,792 | −$103,907 | −$1.25 | −$7,909 | +$4,759 a day | −$1,461 a day |
| Once a day | 39,336 | −$4,226 | −$0.11 | −$5,200 | +$2,738 a day | −$700 a day |
| Once a day, the 109 not chosen on these days | 37,661 | −$28,504 | −$0.76 | | | |
| As now, the same 109 | 80,993 | −$129,115 | −$1.59 | | | |

- **Once a day lost far less:** $4,226 over the two years, against $103,907 as they trade now.
- **The difference is +$200 a day** (−$251 to +$652 at the bar for 550), better on 338 days of
  497 and in both halves (+$170, +$231). Within luck.
- **It gave up some of the big days, and halved the loss on the rest.**

**Where the loss is: the trades after the first.**

| The day's trade | Trades | A trade | Won |
|---|---|---|---|
| First | 39,336 | −$0.11 | 27% |
| Second | 20,431 | −$2.23 | 23% |
| Third | 11,091 | −$1.82 | 23% |
| Fourth and later | 11,934 | −$2.85 | 26% |

A strategy trades again only once its trade has ended, so a second trade is usually one taken
after the first was stopped out.
- **On days with one trade,** the first trade made +$27.86 on average: it was held, and often
  ran.
- **On days with more,** the first trade lost −$25.99 on average (11% won), and the day's last
  trade made +$16.89, since the last trade is the one that can run to the close.
- **So most of the loss as they trade now (−$99,681 of −$103,907) came from trying again** on
  days that had already gone against them. On the biggest days, though, trying again paid.

### The comparison with a trade at random, and why it misleads here

The plan described the first trade against a trade of the same strategy that day at random (the
average of its trades that day), as the fair test of trading less. It came out against the first
trade: −$737 a day (−$917 to −$558), worse on 434 days of 497.

That comparison doesn't say the first signal is worse. It's built so that it can't:
- on a day with more than one trade, the first trade is, nearly always, one that was stopped out;
- the day's last trade is the one held to the close.

Skipping as many trades at random each day, across all 116, does no better as a test. Described
after the plan, once a day came out −$127 a day against it (−$322 to +$68). But it keeps
more trades on days with few trades, and those are the days the first trade ran. So it knows how
the day went.

Neither random comparison is fair here. Once a day against as they trade now compares two
things the bot could actually do, and that one is within luck.

### Each strategy

- **The best not chosen on these days made about $1,000 to $1,600 a year at one contract:**
  ema-cross (+$1,590 a year), combo-structure-vwap-volume (+$1,325), combo-macd-rsi (+$1,250).
  All three are within luck, and each won about one trade in five.
- **42 of the 109 made money once a day. For 41 of them, the best five trades made more than
  the whole:** without those five days, they lose.
- **Five lose for sure**, by the cautious end: harami-reversal, exhaustion-9 and three credit
  spreads (daily-put-spread, afternoon-spread, breakeven-condor).
- **27 already trade once a day** (their trades are the same either way).

<details>
<summary>All 116 strategies, best once a day first († chosen on these days)</summary>

| Strategy | Trades | Won | A trade | Two years | A year | Range of a trade (550 tried) | Worst / best trade | Its best five | First trade, usually | As now: trades, two years |
|---|---|---|---|---|---|---|---|---|---|---|
| deans-strategy † | 497 | 44% | +$14.84 | +$7,376 | +$3,710 | −$8.23 to +$37.91 | −$239 / +$279 | +$1,246 | 10:15 | 497, +$7,376 |
| sr-break-pairs-day † | 192 | 40% | +$25.62 | +$4,919 | +$2,474 | −$13.32 to +$64.56 | −$194 / +$509 | +$2,185 | 10:30 | 192, +$4,919 |
| rolling-profile-pairs-day † | 295 | 39% | +$15.39 | +$4,540 | +$2,284 | −$12.79 to +$43.57 | −$214 / +$621 | +$2,369 | 11:39 | 359, +$5,111 |
| exhaustion-9-pairs-day † | 214 | 40% | +$21.16 | +$4,528 | +$2,277 | −$9.81 to +$52.13 | −$142 / +$530 | +$2,103 | 12:03 | 214, +$4,528 |
| ema-cross | 492 | 19% | +$6.42 | +$3,160 | +$1,590 | −$14.56 to +$27.41 | −$121 / +$967 | +$3,892 | 10:16 | 989, +$2,567 |
| combo-structure-vwap-volume | 497 | 20% | +$5.30 | +$2,635 | +$1,325 | −$13.88 to +$24.48 | −$145 / +$865 | +$3,213 | 10:15 | 1,235, +$1,235 |
| combo-macd-rsi | 497 | 19% | +$5.00 | +$2,485 | +$1,250 | −$15.92 to +$25.92 | −$222 / +$1,039 | +$3,810 | 10:04 | 1,474, −$1,517 |
| combo-chop-supertrend-macd | 497 | 21% | +$4.68 | +$2,325 | +$1,169 | −$14.92 to +$24.27 | −$143 / +$901 | +$3,320 | 10:17 | 1,215, +$1,941 |
| noise-area | 299 | 21% | +$7.37 | +$2,203 | +$1,108 | −$12.96 to +$27.70 | −$115 / +$597 | +$2,307 | 10:30 | 545, +$652 |
| lux-ema-cross | 431 | 24% | +$4.73 | +$2,039 | +$1,025 | −$22.64 to +$32.10 | −$200 / +$1,678 | +$4,449 | 11:30 | 609, +$50 |
| keltner-breakout | 486 | 23% | +$3.70 | +$1,800 | +$906 | −$16.09 to +$23.50 | −$135 / +$865 | +$3,242 | 10:29 | 909, +$71 |
| macd-momentum | 496 | 19% | +$3.51 | +$1,739 | +$875 | −$16.55 to +$23.56 | −$159 / +$896 | +$3,496 | 10:18 | 1,083, −$1,651 |
| combo-stoch-vwap-ema | 497 | 19% | +$3.40 | +$1,689 | +$849 | −$14.84 to +$21.64 | −$117 / +$685 | +$3,110 | 9:57 | 1,408, −$797 |
| combo-psar-adx-ema | 497 | 21% | +$3.04 | +$1,513 | +$761 | −$15.53 to +$21.61 | −$176 / +$620 | +$2,962 | 10:05 | 1,310, +$204 |
| rolling-profile | 472 | 32% | +$2.78 | +$1,311 | +$659 | −$14.40 to +$19.96 | −$201 / +$534 | +$1,936 | 11:35 | 631, +$1,085 |
| combo-cci-ema-volume | 497 | 20% | +$2.51 | +$1,250 | +$629 | −$16.41 to +$21.44 | −$117 / +$865 | +$3,110 | 10:03 | 1,356, −$1,696 |
| combo-vwap-ema-rsi-macd | 497 | 18% | +$2.44 | +$1,211 | +$609 | −$16.85 to +$21.73 | −$147 / +$831 | +$3,357 | 10:06 | 1,416, −$392 |
| exhaustion-9-pairs-scalp † | 169 | 63% | +$6.91 | +$1,168 | +$588 | −$4.28 to +$18.11 | −$93 / +$84 | +$376 | 12:15 | 193, +$1,128 |
| trend-pullback | 301 | 29% | +$3.87 | +$1,164 | +$585 | −$22.66 to +$30.40 | −$178 / +$901 | +$3,210 | 12:00 | 353, +$2,047 |
| rolling-profile-pairs-scalp † | 167 | 48% | +$6.41 | +$1,071 | +$539 | −$7.71 to +$20.54 | −$92 / +$227 | +$753 | 12:35 | 203, +$1,470 |
| gap-fill | 205 | 31% | +$4.96 | +$1,018 | +$512 | −$25.21 to +$35.14 | −$166 / +$642 | +$2,015 | 9:45 | 205, +$1,018 |
| ema-ribbon | 497 | 18% | +$2.04 | +$1,012 | +$509 | −$15.06 to +$19.13 | −$114 / +$751 | +$3,049 | 10:23 | 1,488, −$1,779 |
| heikin-ashi | 213 | 25% | +$3.77 | +$804 | +$404 | −$22.91 to +$30.46 | −$126 / +$627 | +$2,312 | 11:54 | 238, +$681 |
| value-area | 442 | 16% | +$1.71 | +$757 | +$381 | −$14.29 to +$17.71 | −$138 / +$913 | +$2,792 | 11:38 | 839, −$172 |
| trend-day-rider | 70 | 31% | +$10.70 | +$749 | +$377 | −$68.96 to +$90.36 | −$205 / +$684 | +$2,351 | 10:30 | 70, +$749 |
| regression-channel | 495 | 16% | +$1.44 | +$714 | +$359 | −$14.27 to +$17.15 | −$92 / +$716 | +$2,796 | 10:16 | 1,394, −$805 |
| sr-bounce-pairs-scalp † | 141 | 55% | +$4.80 | +$676 | +$340 | −$4.37 to +$13.96 | −$70 / +$97 | +$408 | 12:20 | 141, +$676 |
| turn-of-month-dip | 49 | 29% | +$13.60 | +$666 | +$335 | −$45.16 to +$72.35 | −$95 / +$370 | +$1,239 | 10:30 | 66, +$425 |
| structure-break | 392 | 24% | +$1.62 | +$634 | +$319 | −$15.70 to +$18.94 | −$179 / +$598 | +$2,306 | 11:16 | 541, +$600 |
| elder-impulse | 497 | 18% | +$1.25 | +$621 | +$312 | −$16.76 to +$19.25 | −$125 / +$697 | +$2,956 | 9:56 | 1,512, −$1,650 |
| supertrend | 312 | 30% | +$1.97 | +$613 | +$308 | −$23.56 to +$27.49 | −$164 / +$879 | +$3,096 | 12:25 | 401, +$27 |
| orb-failure | 308 | 32% | +$1.85 | +$570 | +$287 | −$10.91 to +$14.61 | −$96 / +$293 | +$1,095 | 9:57 | 350, +$975 |
| swing-poc-break | 187 | 17% | +$2.97 | +$556 | +$280 | −$24.88 to +$30.82 | −$124 / +$612 | +$2,294 | 11:00 | 310, +$858 |
| orb-5 | 395 | 20% | +$1.37 | +$540 | +$272 | −$18.85 to +$21.58 | −$171 / +$733 | +$2,744 | 9:51 | 542, +$1,440 |
| camarilla | 351 | 20% | +$1.38 | +$486 | +$244 | −$17.06 to +$19.83 | −$117 / +$727 | +$2,264 | 10:30 | 650, −$345 |
| ema-clouds | 426 | 22% | +$1.12 | +$478 | +$240 | −$18.47 to +$20.71 | −$158 / +$1,156 | +$3,061 | 10:55 | 630, +$571 |
| swing-poc-bounce | 197 | 45% | +$1.52 | +$300 | +$151 | −$8.83 to +$11.87 | −$80 / +$130 | +$553 | 11:00 | 232, +$642 |
| soldiers-crows | 427 | 17% | +$0.64 | +$273 | +$137 | −$17.75 to +$19.02 | −$130 / +$842 | +$3,358 | 10:39 | 730, +$254 |
| triple-screen | 497 | 16% | +$0.54 | +$267 | +$134 | −$16.13 to +$17.20 | −$121 / +$685 | +$3,212 | 10:37 | 1,507, −$39 |
| inside-bar | 491 | 14% | +$0.51 | +$251 | +$126 | −$15.81 to +$16.83 | −$127 / +$831 | +$2,787 | 10:16 | 1,219, −$1,577 |
| thermal-break | 247 | 30% | +$0.98 | +$243 | +$122 | −$17.75 to +$19.72 | −$135 / +$313 | +$1,340 | 10:55 | 397, +$114 |
| orb-30 | 328 | 24% | +$0.52 | +$169 | +$85 | −$26.56 to +$27.59 | −$140 / +$865 | +$3,320 | 10:09 | 396, −$590 |
| orb-30-day | 328 | 24% | +$0.52 | +$169 | +$85 | −$26.56 to +$27.59 | −$140 / +$865 | +$3,320 | 10:09 | 396, −$590 |
| cmf-trend | 495 | 18% | +$0.26 | +$127 | +$64 | −$16.34 to +$16.86 | −$140 / +$662 | +$2,674 | 10:01 | 1,403, −$1,633 |
| gap-and-go | 61 | 30% | +$2.02 | +$123 | +$62 | −$67.47 to +$71.52 | −$127 / +$428 | +$1,725 | 9:50 | 61, +$123 |
| turtle-soup | 166 | 20% | +$0.40 | +$67 | +$34 | −$42.85 to +$43.66 | −$131 / +$967 | +$3,340 | 10:22 | 167, +$26 |
| wyckoff | 2 | 50% | +$11.76 | +$24 | +$12 | −$115,534.73 to +$115,558.25 | −$21 / +$45 | +$24 | 14:05 | 2, +$24 |
| prev-day-breakout | 224 | 46% | +$0.02 | +$5 | +$3 | −$18.00 to +$18.04 | −$182 / +$185 | +$819 | 10:48 | 234, −$89 |
| cci-breakout | 497 | 18% | +$0.01 | +$4 | +$2 | −$20.11 to +$20.13 | −$145 / +$967 | +$3,723 | 9:53 | 1,402, −$4,283 |
| calm-condor | 0 | 0% |  | $0 | $0 |  |  /  | $0 | None | 0, $0 |
| fade-spread | 0 | 0% |  | $0 | $0 |  |  /  | $0 | None | 0, $0 |
| pin-butterfly | 0 | 0% |  | $0 | $0 |  |  /  | $0 | None | 0, $0 |
| post-news-condor | 0 | 0% |  | $0 | $0 |  |  /  | $0 | None | 0, $0 |
| pre-fed-drift | 0 | 0% |  | $0 | $0 |  |  /  | $0 | None | 0, $0 |
| stressed-breakout | 0 | 0% |  | $0 | $0 |  |  /  | $0 | None | 0, $0 |
| vrp-condor | 0 | 0% |  | $0 | $0 |  |  /  | $0 | None | 0, $0 |
| stoch-pullback | 105 | 16% | −$0.06 | −$6 | −$3 | −$32.81 to +$32.69 | −$94 / +$434 | +$1,632 | 11:30 | 111, +$209 |
| combo-htf-fisher | 496 | 16% | −$0.08 | −$38 | −$19 | −$16.99 to +$16.84 | −$132 / +$662 | +$2,632 | 9:55 | 1,609, −$7,817 |
| bollinger-reversion-chop | 2 | 0% | −$20.24 | −$40 | −$20 | −$7,023.06 to +$6,982.58 | −$22 / −$18 | −$40 | 11:56 | 2, −$40 |
| vwap-fade-chop | 4 | 0% | −$20.74 | −$83 | −$42 | −$63.11 to +$21.63 | −$25 / −$17 | −$83 | 12:34 | 4, −$83 |
| pivot-breakout | 144 | 31% | −$0.81 | −$117 | −$59 | −$20.45 to +$18.83 | −$159 / +$176 | +$741 | 11:30 | 170, −$230 |
| lotto-breakout | 166 | 20% | −$1.01 | −$167 | −$84 | −$7.73 to +$5.72 | −$57 / +$195 | +$492 | 14:47 | 218, −$263 |
| vwap-trend-htf | 472 | 15% | −$0.49 | −$232 | −$117 | −$15.29 to +$14.31 | −$103 / +$685 | +$2,612 | 10:16 | 1,031, −$711 |
| combo-supertrend-ichimoku-obv-adx | 495 | 16% | −$0.49 | −$242 | −$122 | −$17.18 to +$16.20 | −$176 / +$885 | +$3,065 | 11:04 | 1,125, −$55 |
| obv-breakout | 495 | 21% | −$0.50 | −$249 | −$125 | −$18.89 to +$17.88 | −$137 / +$854 | +$3,007 | 10:16 | 1,070, −$1,255 |
| vwap-trend | 497 | 13% | −$0.53 | −$265 | −$133 | −$17.11 to +$16.04 | −$103 / +$685 | +$3,097 | 9:55 | 1,680, −$1,902 |
| kama-cross | 497 | 15% | −$0.56 | −$276 | −$139 | −$19.21 to +$18.10 | −$222 / +$897 | +$3,501 | 10:16 | 1,303, −$4,011 |
| cci-reversal | 454 | 53% | −$0.67 | −$302 | −$152 | −$5.85 to +$4.52 | −$112 / +$110 | +$406 | 11:08 | 1,169, −$2,137 |
| ten-am-reversal | 66 | 47% | −$4.86 | −$321 | −$161 | −$29.65 to +$19.92 | −$105 / +$93 | +$406 | 10:08 | 66, −$321 |
| aroon-trend | 490 | 20% | −$0.75 | −$366 | −$184 | −$17.24 to +$15.74 | −$141 / +$599 | +$2,700 | 10:24 | 976, −$2,547 |
| donchian-breakout | 493 | 26% | −$1.03 | −$506 | −$255 | −$19.32 to +$17.26 | −$128 / +$1,548 | +$3,612 | 11:50 | 782, +$497 |
| williams-r | 374 | 13% | −$1.41 | −$526 | −$264 | −$15.84 to +$13.03 | −$148 / +$448 | +$1,993 | 11:02 | 536, −$568 |
| combo-htf-structure-pattern | 494 | 17% | −$1.11 | −$548 | −$275 | −$16.82 to +$14.61 | −$122 / +$683 | +$2,719 | 10:13 | 1,299, −$3,563 |
| fvg-retest | 496 | 13% | −$1.15 | −$569 | −$286 | −$15.86 to +$13.56 | −$158 / +$731 | +$2,591 | 10:01 | 1,680, −$2,941 |
| ultimate-oscillator | 308 | 49% | −$2.27 | −$699 | −$352 | −$7.52 to +$2.98 | −$98 / +$87 | +$322 | 11:20 | 521, −$1,549 |
| power-hour | 161 | 29% | −$4.49 | −$723 | −$364 | −$17.90 to +$8.92 | −$112 / +$241 | +$715 | 15:00 | 161, −$723 |
| vwap-bounce | 284 | 48% | −$2.76 | −$784 | −$394 | −$8.02 to +$2.50 | −$67 / +$73 | +$308 | 10:37 | 434, −$850 |
| vwap-reclaim | 184 | 40% | −$4.31 | −$792 | −$398 | −$13.08 to +$4.47 | −$74 / +$97 | +$373 | 11:52 | 225, −$794 |
| combo-heikin-supertrend | 497 | 17% | −$1.65 | −$819 | −$412 | −$18.10 to +$14.80 | −$158 / +$743 | +$2,639 | 9:54 | 1,600, +$922 |
| exhaustion-13 | 214 | 22% | −$3.93 | −$840 | −$423 | −$40.83 to +$32.98 | −$163 / +$1,771 | +$3,105 | 12:50 | 225, −$788 |
| volume-spike | 346 | 38% | −$2.54 | −$879 | −$442 | −$9.09 to +$4.01 | −$76 / +$125 | +$474 | 11:46 | 547, −$1,889 |
| exhaustion-13-strict | 160 | 45% | −$5.50 | −$879 | −$442 | −$17.41 to +$6.42 | −$115 / +$137 | +$516 | 13:00 | 177, −$974 |
| bollinger-reversion | 466 | 52% | −$1.99 | −$926 | −$466 | −$6.04 to +$2.07 | −$70 / +$82 | +$309 | 10:46 | 1,477, −$4,288 |
| vwap-fade | 407 | 51% | −$2.43 | −$990 | −$498 | −$7.17 to +$2.31 | −$87 / +$66 | +$304 | 10:34 | 815, −$2,011 |
| ict-silver-bullet | 174 | 48% | −$5.77 | −$1,004 | −$505 | −$16.92 to +$5.38 | −$122 / +$60 | +$288 | 10:24 | 174, −$1,004 |
| vortex-cross | 491 | 16% | −$2.21 | −$1,086 | −$546 | −$17.69 to +$13.27 | −$158 / +$617 | +$2,363 | 10:22 | 1,081, −$4,215 |
| rsi2-pullback | 323 | 10% | −$3.40 | −$1,100 | −$553 | −$15.36 to +$8.55 | −$106 / +$588 | +$1,673 | 12:00 | 417, −$495 |
| ichimoku-tk | 482 | 15% | −$2.28 | −$1,100 | −$553 | −$17.06 to +$12.50 | −$206 / +$673 | +$2,776 | 11:24 | 969, −$2,461 |
| combo-htf-vwap-ema | 474 | 20% | −$2.38 | −$1,130 | −$568 | −$17.78 to +$13.01 | −$124 / +$685 | +$2,389 | 10:26 | 921, −$174 |
| hull-turn | 497 | 18% | −$2.28 | −$1,135 | −$571 | −$20.67 to +$16.10 | −$202 / +$697 | +$3,154 | 9:59 | 1,415, −$2,464 |
| trend-spread | 497 | 69% | −$2.38 | −$1,185 | −$596 | −$5.07 to +$0.30 | −$58 / +$24 | +$83 | 10:30 | 497, −$1,185 |
| ichimoku-breakout | 486 | 15% | −$2.48 | −$1,204 | −$605 | −$17.87 to +$12.92 | −$147 / +$813 | +$2,702 | 11:18 | 1,055, −$1,316 |
| star-reversal | 460 | 48% | −$2.65 | −$1,217 | −$612 | −$7.11 to +$1.82 | −$68 / +$87 | +$333 | 11:02 | 1,191, −$2,303 |
| harami-reversal | 298 | 45% | −$4.09 | −$1,218 | −$612 | −$7.88 to −$0.30 | −$70 / +$43 | +$194 | 11:24 | 506, −$1,275 |
| breakout-channels | 388 | 15% | −$3.14 | −$1,220 | −$614 | −$17.23 to +$10.94 | −$104 / +$507 | +$2,233 | 12:38 | 496, −$530 |
| vwap-trend-day | 453 | 46% | −$2.94 | −$1,334 | −$671 | −$7.67 to +$1.78 | −$93 / +$97 | +$404 | 10:15 | 1,429, −$3,963 |
| daily-put-spread | 461 | 78% | −$3.05 | −$1,407 | −$708 | −$5.24 to −$0.86 | −$42 / +$12 | +$39 | 10:30 | 461, −$1,407 |
| orb-htf | 213 | 20% | −$6.68 | −$1,422 | −$715 | −$31.80 to +$18.45 | −$109 / +$557 | +$1,816 | 10:02 | 214, −$1,472 |
| orb-day | 355 | 49% | −$4.01 | −$1,424 | −$716 | −$11.12 to +$3.10 | −$102 / +$101 | +$404 | 9:35 | 355, −$1,424 |
| iron-butterfly | 229 | 62% | −$6.23 | −$1,426 | −$717 | −$23.91 to +$11.46 | −$139 / +$76 | +$354 | 10:40 | 229, −$1,426 |
| afternoon-spread | 468 | 66% | −$3.12 | −$1,458 | −$734 | −$4.86 to −$1.37 | −$34 / +$12 | +$50 | 14:00 | 468, −$1,458 |
| pivot-bounce | 414 | 49% | −$3.67 | −$1,517 | −$763 | −$7.87 to +$0.54 | −$85 / +$58 | +$260 | 10:16 | 1,175, −$3,549 |
| sr-break | 468 | 12% | −$3.29 | −$1,541 | −$775 | −$16.73 to +$10.15 | −$112 / +$572 | +$2,474 | 11:40 | 789, +$989 |
| thermal-bounce | 240 | 32% | −$6.77 | −$1,626 | −$818 | −$19.54 to +$5.99 | −$140 / +$137 | +$627 | 10:55 | 370, −$2,286 |
| fisher-turn | 497 | 50% | −$3.34 | −$1,661 | −$836 | −$8.11 to +$1.43 | −$112 / +$87 | +$372 | 10:09 | 2,971, −$10,303 |
| vwap-pullback | 497 | 39% | −$3.35 | −$1,663 | −$837 | −$7.36 to +$0.66 | −$91 / +$76 | +$331 | 9:50 | 2,978, −$6,432 |
| sr-bounce | 419 | 28% | −$4.42 | −$1,851 | −$931 | −$11.54 to +$2.71 | −$103 / +$226 | +$768 | 11:45 | 670, −$3,514 |
| combo-htf-macd-volume | 495 | 17% | −$3.85 | −$1,904 | −$958 | −$19.26 to +$11.57 | −$117 / +$582 | +$2,492 | 10:17 | 1,194, −$4,431 |
| psar-flip | 389 | 26% | −$5.03 | −$1,956 | −$984 | −$14.70 to +$4.64 | −$103 / +$300 | +$1,184 | 11:39 | 631, −$2,338 |
| fib-retracement | 260 | 17% | −$7.67 | −$1,993 | −$1,003 | −$26.98 to +$11.65 | −$147 / +$336 | +$1,492 | 10:50 | 260, −$1,993 |
| trix-cross | 454 | 14% | −$4.78 | −$2,171 | −$1,092 | −$20.56 to +$11.00 | −$131 / +$787 | +$2,609 | 11:00 | 755, −$1,281 |
| squeeze | 392 | 45% | −$5.99 | −$2,348 | −$1,181 | −$12.01 to +$0.03 | −$129 / +$110 | +$386 | 10:51 | 665, −$3,145 |
| mfi-reversal | 477 | 10% | −$5.67 | −$2,706 | −$1,361 | −$20.76 to +$9.41 | −$109 / +$808 | +$2,829 | 10:39 | 1,263, −$4,093 |
| htf-pullback | 496 | 14% | −$6.66 | −$3,301 | −$1,660 | −$22.68 to +$9.36 | −$222 / +$743 | +$2,652 | 9:59 | 1,427, −$8,157 |
| breakeven-condor | 497 | 20% | −$6.75 | −$3,354 | −$1,687 | −$9.23 to −$4.27 | −$37 / +$43 | +$176 | 9:45 | 497, −$3,354 |
| exhaustion-9 | 395 | 44% | −$8.66 | −$3,419 | −$1,720 | −$16.69 to −$0.62 | −$123 / +$86 | +$408 | 12:10 | 542, −$4,745 |

</details>

"A trade" is its average and the range how far luck could move that, allowing for the 550 tried.
"A year" is the two years' total over 250 trading days.

## What it means (2026-11-13)

- **No strategy makes decent money trading once a day.** None passes. The best not chosen on
  these days made $1,000 to $1,600 a year at one contract, within luck and from a handful of
  trades.
- **Trading once a day loses much less than trading as now,** because most of the loss is in the
  second and later trades of a day, taken after the first was stopped out. But that's within
  luck here, and it still loses.
- **It also gives up some of the biggest days,** where trying again after a stop caught the move.
- **2025 to 2026-11-04 stay unspent for once a day.** A test of "once a day for every strategy,
  against as now" would be a new one: its rule written first, judged once on those days.

**Switching it on is the owner's call.** It's a change to the trading code (every strategy's
`max_trades_per_day`), with its own forward record. Nothing changes until then.

## The group's check: the plan (2026-11-14, before any of its days is replayed)

The owner, 2026-11-14, after the results above: maybe "optimize strategies that make more money
once a day, cause then we can just buy more contracts instead of just one contract per trade."
More contracts only scale a strategy that makes money, so first the one honest question: do the
strategies that looked better once a day keep making money once a day on days they weren't
picked on? Nothing is tuned: each strategy keeps its settings and the exits it traded in the
explore.

**The group, by a rule** (`GROUP_RULE`, `group_names`): every strategy that made money once a day
on 2023-2024 and more than as it trades now, less those whose rules were chosen on those days
(Dean's Strategy and the six TradingView pairs: one, exhaustion-9-pairs-scalp, met the rule).
That's 32:

camarilla, cci-breakout, cmf-trend, combo-cci-ema-volume, combo-chop-supertrend-macd,
combo-macd-rsi, combo-psar-adx-ema, combo-stoch-vwap-ema, combo-structure-vwap-volume,
combo-vwap-ema-rsi-macd, elder-impulse, ema-cross, ema-ribbon, heikin-ashi, inside-bar,
keltner-breakout, lux-ema-cross, macd-momentum, noise-area, orb-30, orb-30-day,
prev-day-breakout, regression-channel, rolling-profile, soldiers-crows, structure-break,
supertrend, thermal-break, triple-screen, turn-of-month-dip, turtle-soup, value-area.

**The days:** 2025-01-01 to 2026-11-04, once (`--group-check`, refused once run). The bot's own
recorded days after that are described, not judged. Only these 32 are replayed on those days,
so 2025-2026 stay unspent for once a day for every other strategy.

**Priced** as the explore was: the full engine at real prices, each strategy at the exits it
traded there (kept in explore.json), its first trade of each day.

**Judged,** the 32 together, by day (each day the sum of their first trades; a day none traded
counts as nothing), allowing for the two judgments (`GROUP_TRIED`):

1. **It makes money:** the cautious end of its average day is above zero, and both halves of the
   days were up. This is the question that matters for more contracts.
2. **It beats as they trade now:** the same, of once a day less as now, for the same 32.

**Described:** each strategy's own result once a day and as now (not judged, so not a reason to
keep or drop one), the group's worst drop from a high (drawdown), and each year.

**What's been seen of these days already:** real_prices.py replayed these strategies on
2025-2026 as they trade (all their trades), and the paper winners' study did too
(docs/PAPER-WINNERS.md). Their first trades on those days, alone or together, haven't been
looked at, and the 32 were picked from 2023-2024 alone.

**If it passes:** trading these 32 once a day would be a change to the trading code, the owner's
call, and would start its own paper record at one contract. More contracts only after that, and
within the real-money bar (readiness.py) and the owner's two limits. **If it fails:** 2025-2026
are spent for this group once a day, and a changed group is a new idea, judged on days to come.

## The group's check: the result (2026-11-14)

459 days, 2025-01-02 to 2026-11-04 (data/research/once-a-day/group-check.json). The self-check
ran on 44 days: all 1,408 strategy-days at `max_trades_per_day` = 1 made exactly their first
trade.

**It failed: the 32 don't make money once a day on days they weren't picked on.**

| The 32 together, one contract each | Trades | Total | A day | Worst day | Worst drop from a high |
|---|---|---|---|---|---|
| Once a day | 11,975 | −$2,369 | −$5.16 | −$4,159 | −$37,643 |
| As they trade now | 25,317 | −$15,357 | −$33.46 | −$5,679 | −$65,817 |

1. **Makes money: no.** The average day was −$5.16; luck could move that anywhere from −$228 to
   +$218. Up on 144 days, down on 315. The first half of the days made +$4.95 a day, the second
   −$15.23. By year: 2025 −$32, 2026 (to 11-04) −$2,337.
2. **Beats as now: no, within luck.** +$28 a day (−$172 to +$229), better on 290 days of 459 and
   in both halves (+$35, +$21). The same as on the exploring years: trading less loses less.

On 2023-2024 these 32 made +$33,239 once a day (each one's total there, added up). On the
checking days, two years nearly as long, they made −$2,369. **The 2023-2024 results were mostly
luck in which strategies were picked.**

- **15 of the 32 made money once a day, 17 lost.** About half, as luck would have it.
- **The best on 2023-2024 didn't stay best.** ema-cross, the best there (+$3,160), lost $1,385;
  noise-area (+$2,203) lost $3,313; lux-ema-cross (+$2,039) lost $2,029.
- **The worst drop from a high was $37,643 at one contract each,** more than they made on
  2023-2024. At ten contracts, $376,000.

Picking the ones that did well on the checking days now would be the same mistake again, one set
of days later: each strategy's result here is described, not judged.

**The bot's own days after the check** (2026-11-05 to 11-13, 7 days, described): once a day
+$14,607 against +$11,545 as now, nearly all on 11-05's sell-off. Seven days say almost nothing.

<details>
<summary>Each of the 32 on the checking days, best once a day first</summary>

| Strategy | Once a day | A trade | Won | As now (trades) |
|---|---|---|---|---|
| keltner-breakout | +$4,560 | +$10.16 | 23% | +$5,557 (843) |
| value-area | +$4,335 | +$10.63 | 14% | −$337 (773) |
| combo-vwap-ema-rsi-macd | +$3,788 | +$8.25 | 21% | −$1,260 (1,134) |
| combo-stoch-vwap-ema | +$3,418 | +$7.45 | 18% | +$2,419 (1,214) |
| regression-channel | +$3,283 | +$7.15 | 16% | −$27 (1,300) |
| combo-psar-adx-ema | +$3,198 | +$6.97 | 23% | +$2,775 (1,105) |
| turn-of-month-dip | +$2,048 | +$42.68 | 38% | +$1,981 (52) |
| macd-momentum | +$2,028 | +$4.45 | 23% | −$2,298 (946) |
| turtle-soup | +$1,455 | +$9.39 | 16% | +$1,416 (156) |
| cmf-trend | +$1,213 | +$2.64 | 18% | +$1,833 (1,202) |
| combo-macd-rsi | +$1,191 | +$2.59 | 18% | −$1,025 (1,259) |
| cci-breakout | +$834 | +$1.82 | 21% | −$816 (1,139) |
| supertrend | +$694 | +$2.59 | 31% | +$1,286 (339) |
| combo-structure-vwap-volume | +$642 | +$1.40 | 21% | +$697 (1,081) |
| camarilla | +$199 | +$0.60 | 20% | −$2,685 (629) |
| combo-cci-ema-volume | −$133 | −$0.29 | 22% | +$3,077 (1,115) |
| structure-break | −$276 | −$0.75 | 22% | −$1,222 (493) |
| elder-impulse | −$474 | −$1.03 | 19% | +$593 (1,233) |
| heikin-ashi | −$684 | −$3.45 | 25% | −$993 (217) |
| ema-ribbon | −$936 | −$2.04 | 16% | −$1,209 (1,280) |
| prev-day-breakout | −$1,248 | −$5.73 | 45% | −$1,094 (222) |
| ema-cross | −$1,385 | −$3.07 | 19% | −$5,409 (888) |
| thermal-break | −$1,581 | −$7.09 | 30% | −$801 (348) |
| triple-screen | −$1,691 | −$3.68 | 14% | +$1,904 (1,344) |
| combo-chop-supertrend-macd | −$1,793 | −$3.91 | 22% | −$2,653 (1,061) |
| lux-ema-cross | −$2,029 | −$5.15 | 25% | −$1,297 (552) |
| rolling-profile | −$2,316 | −$5.36 | 31% | −$6,061 (558) |
| inside-bar | −$2,829 | −$6.24 | 16% | +$944 (1,046) |
| noise-area | −$3,313 | −$12.45 | 16% | −$870 (516) |
| soldiers-crows | −$3,422 | −$8.58 | 15% | −$1,068 (694) |
| orb-30 | −$5,572 | −$22.65 | 22% | −$4,355 (289) |
| orb-30-day | −$5,572 | −$22.65 | 22% | −$4,355 (289) |

</details>

"A trade" is its average once a day. Not judged.

## What it means for more contracts (2026-11-14)

- **No version of "once a day" found here makes money:** not any one strategy (the explore), and
  not the group that looked better (this check).
- **More contracts wouldn't help:** they multiply a loss as much as a gain, and the drops get
  large fast (−$37,643 at one contract each over these days).
- **Trading once a day still loses less than trading as now.** Twice now, on two sets of days,
  within luck both times. It's a way to lose less, not a way to make money.
- **2025 to 2026-11-04 are spent for these 32 once a day.** A changed group is a new idea, judged
  on days to come.
