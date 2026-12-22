# Day reviews

A look back at a trading day from every side: the market, the forecast, the bot's running, its
paper trades, live against the backtest, and what else could have been done. The newest day is
first.

**From 2026-12-22 the evening run writes each day's review itself** (`day_review.py`, the step
"review the day", at the owner's asking: "in the future I want the analysis and research
automated"). It's kept in `data/reviews/DAY.json` and shown on the app's Today page, under the
day's result ("The day's review"; the Yesterday tab or the day stepper for earlier days). Every
live day from 10/28 has one. Each part is read from what the bot and the evening run already saved,
none typed by hand. The reviews written by hand below keep their numbers in
`data/reviews/by-hand/DAY.json`. This document keeps what a stretch of days says together.

**How to read "could have done better":** a *like for like* line replays the same recording
through the same backtest with one thing changed. A *hindsight* line uses something known only at
the close: it describes the day, it isn't a rule. A review never changes a rule. An idea from one
day is tested over the years, and on days it hasn't seen, before anything trades it.

## December 3 to 21, 2026: thirteen days, +$64,632

Each day's own review is on the Today page. These are the 13 trading days after the last review by
hand, from the reviews the evening run now writes.

| Day | SPY | Moved, low to high | The straddle | 9:45 flag | Paper | Own exits instead, like for like |
|---|---|---|---|---|---|---|
| Thu 12/3 | +0.03% | 1.05% | +$19 | quiet | **−$1,966** | +$833 |
| Fri 12/4 | −1.48% | 1.43% | +$159 | quiet | **+$191** | −$380 |
| Mon 12/7 | −0.97% | 0.92% | −$206 | quiet | **−$1,950** | +$123 |
| Tue 12/8 | +0.46% | 0.90% | −$249 | quiet | **−$3,482** | +$2,042 |
| Wed 12/9 | +0.04% | 1.81% | −$56 | usual | **−$2,439** | +$1,587 |
| Thu 12/10 | −2.93% | 3.15% | +$1,142 | big | **+$29,432** | −$20,961 |
| Fri 12/11 | +0.28% | 1.37% | −$218 | usual | **−$7,334** | +$3,898 |
| Mon 12/14 | −1.12% | 2.03% | +$540 | quiet | **+$21,688** | −$18,221 |
| Tue 12/15 | −1.28% | 1.93% | +$379 | quiet | **+$5,135** | −$3,894 |
| Wed 12/16 | +1.10% | 1.58% | +$147 | quiet | **+$1,324** | +$389 |
| Thu 12/17 | +3.30% | 2.07% | +$521 | quiet | **+$14,518** | −$9,390 |
| Fri 12/18 | +1.14% | 1.91% | +$432 | quiet | **+$15,186** | −$8,495 |
| Mon 12/21 | +0.58% | 0.70% | −$229 | quiet | **−$5,671** | +$4,743 |

*SPY* is the change from the close before. *The straddle* is one at-the-money call and put bought at
the ask at 9:46 and sold at the bid at 3:45. *Own exits instead* is what the strategies' own exits
would have changed, replayed on the same recording: plus means they'd have done better.

### What the thirteen days say together

**Four days made it all.** The paper accounts made $64,632 and were green on 7 of the 13 days.
12/10, 12/14, 12/17 and 12/18 made $80,824 between them. The other nine lost $16,192.

**Mid-December was the busiest stretch the bot has recorded.** From 12/9 to 12/18, eight sessions
in a row moved 1.37% or more from low to high, each busier than 80% of days since 2023. SPY fell 5.0%
from the 12/9 close to the 12/15 close ($724.64 to $688.53), then rose 5.6% to $727.32 by 12/18.
Chips led both ways (SMH −4.2% on 12/10, +3.8% on 12/17).

**Still about 22 straddles.** The straddle paid on 8 of the 13 days and the bot was green on 7 of
those 8. The exception is 12/3, when the straddle made $19, about even. It lost on the 5 days the
straddle didn't pay. Over all 37 live days with both, the bot moved like 23.2 straddles (correlation
0.90). It was green or red with the straddle on 35 of 37 days. What's left over is +$1,430 a day,
give or take $1,121: no more than luck.

**How the money was made: early entries held to the close.**
- **Trades held to the day's end** made $105,407 (472 trades, 340 won).
- **Trades stopped out** lost $53,690 (1,167 trades). Those that reached a target made $11,807.
- **By entry time:** entered 9:30 to 10:59, +$58,741; from 11:00 on, +$5,893.
- **Puts against calls:** puts made $45,767 and calls $19,643.
- **By the Greeks:** direction +$74,390, gamma +$32,495, time decay −$40,750, volatility +$4,496.
  The spread cost $2,693 and fees $2,384.

The puts held all day on 12/10, 12/14 and 12/15 and the calls held all day on 12/17 and 12/18 made
the money. That's the same shape as 11/5, 11/17 and 11/20.

**The 9:45 flag called quiet on 10 of the 13 days. On four of them, SPY moved about 2%.** On 12/14,
12/15, 12/17 and 12/18 SPY moved more than on 93% of days since 2023. By the flag's own measure
those days weren't big: the rest of the day's size wasn't above the 70th percentile of the 250 days
before. So the flag counts itself right. But the straddle paid on
7 of the 10 quiet calls, and the bot's trades after those calls made $41,898.
- **Its one test** asks whether skipping the bot's trades on quiet-flagged days beats skipping as
  many days at random. Over its 13 quiet calls so far, skipping would have cost $30,910. It's judged
  once, at 40 quiet calls.
- **What it shows:** the flag measures a day's size against the past year. What pays the bot is the
  move against what the options priced at 9:46. They aren't the same thing. The research found the
  same over the years (big_days.py, surprise_days.py): a big day can be told by 9:45 about 7 times in
  10, but a day that moves more than the options priced can't.
- **What it doesn't show:** this is a description, not a verdict, and no rule changes.

**The chosen exits again won the busy days and lost the rest.** Like for like over the 13 days, the
chosen exits made $58,667 and the strategies' own $10,941. The chosen ones did better on 6 days
(12/4, 12/10, 12/14, 12/15, 12/17, 12/18): the six SPY ended furthest from the close before, 1.12% or
more, and each a day the straddle paid. Own did better on the other 7, by up to $4,743 a day
(12/21). docs/EXITS-LIVE.md has all 38 live days.

**Live beat the backtest on 10 of 13 days**, by $6,096 together. The biggest gaps were 12/18
(+$2,644), 12/16 (+$1,330), 12/10 (+$868) and 12/14 (+$830). The trades both made matched closely
(within $323 on any day; $4 on 12/18), so most of the difference came from trades only one of them
made. The backtest allows each candle a second longer than live on purpose, and on 11/17 and 12/1
that was why it missed fills live got; these days weren't looked at trade by trade. Over all 38
live days live is $7,102 ahead.

**The losing days.**
- **12/11, −$7,334, the worst:** the day after the CPI fall. VIX was 26 before the open. SPY rallied 1.26%
  from 9:46 to 11:34, then gave most of it back. Calls lost $5,550 (66 trades, 6 won), and 25
  strategies hit their $200 daily loss limit, the most of these 13 days.
- **12/21, −$5,671:** a quiet day (0.70%, quieter than 69% of days since 2023). 158 trades were stopped
  out and none of them won. The strategies' own exits would have lost $4,743 less.
- **12/9, −$2,439, the Fed's decision:** SPY swung 1.81% and closed flat. It fell 1.43% from 10:09 to
  2:19, through the 2:00 decision. Then it swung up 0.71%, down 0.93% to its low at 3:21, and up
  1.29% into the close. The straddle lost $56.
- **12/7 and 12/8:** quiet and choppy. The flag called both quiet, and the straddle lost both days.

**12/10, +$29,432, the best:** CPI at 8:30, then SPY fell all day, −2.93% to $703.42 at 3:59, a range
of 3.15% (busier than 99% of days since 2023). The flag said big (48%), and it was right. 89 puts made
$30,762; the 39 trades entered 10:00 to 10:29 made $16,822. The straddle made $1,142, 3.05 times
its price.

**SPY's night (23-hour trading from 12/7):** each night traded 250 to 353 minutes between 8 PM and
4 AM, 155,000 to 435,000 shares (the most the night before CPI). That's a fraction of the 2 million or
so before the open. The study of whether the night tells the day starts counting 12/23
(docs/OVERNIGHT-SESSION.md).

**The running:** the Mac was awake and on the charger at 8:00 every morning, and every day's data
graded good. It went on battery mid-afternoon on 12/4 (80%), 12/10, and 12/16 (100%), and the
bot still ran to the close. The evening run's DNS failure on 12/3 (the night's futures and SPY's
night) was caught up the next evening. The backup recorder's Friday copy was missing on 12/4 and
has been whole since. Only the evening summary waits, for its Anthropic key.

## Wednesday, December 2, 2026: a rotation that left SPY flat, −$5,414

### The market

SPY opened at $737.91, a little under Tuesday's close ($739.13). It made its low ($736.75) at 9:40
and its high ($741.32) at 9:56, then spent six hours inside that range in seven legs of 0.2 to 0.5%,
and closed at $738.82, flat on the day (−0.04%).
- **How far it moved:** 0.62% from low to high, a third of the usual (0.34), quieter than 77% of days
  since 2023.
- **A rotation underneath:** chips fell (SMH −1.0%) while the Dow (+0.4%) and small caps (IWM +0.6%)
  rose, so SPY went nowhere. The headlines said the same: "Dow Surges While Nasdaq Slides as
  Investors Flee Tech Stocks", hawkish Fed bets, and investors mourning Warren Buffett.
- **What the options priced:** the straddle at 9:46 cost $3.73, and SPY moved $1.69 by 3:45 (0.46 of
  it). It lost $153: **a day that didn't pay.**

### What the morning said

The 9:12 forecast said quiet 71%, a day 0.81 of the usual size. The 9:45 big-day flag said
**quiet** (a 2% chance of big). Dealers were long gamma (+437). After the one level break (10:27, up)
SPY rose 0.37% to 11:11, then gave it back. VIX was 19.4, down from 23.7 on Monday; the fear gauge rose from extreme fear (17) to
fear (30).

### The paper trades

73 of the 121 strategies traded, 169 times, for **−$5,414**; 18 trades won and 11 strategies ended
up. 4 reached their $200 daily loss limit.

| Sorted by | Trades | Won | Result |
|---|---|---|---|
| Calls | 107 | 12 | −$2,975 |
| Puts | 59 | 4 | −$2,494 |
| Stopped out | 125 | 0 | −$4,996 |
| Held to the day's end | 33 | 11 | −$489 |
| Reached a target | 5 | 5 | +$186 |
| Entered 10:00 to 10:29 | 37 | 2 | −$1,890 |
| Each strategy's first trade | 73 | — | −$2,835 |
| Its later trades | 96 | — | −$2,579 |
| Chosen exit: no target | 139 | 10 | −$4,780 |

**Split by the Greeks:** direction −$4,429, gamma +$2,035, time decay −$2,276, volatility −$326;
spread $200 and fees $219. As on Monday, the trend-followers bought each small move just before it
turned.

### Live against the backtest

Live lost $106 more (−$5,415 against −$5,309). 165 trades matched, $91 apart.

### Could we have done better?

- **Like for like, the strategies' own exits** (the 106 whose chosen exit differs): −$878 on 226
  trades, against −$5,231 on 157 with the chosen ones: $4,353 less lost.
- **Hindsight, every option held to 3:45 with no stop:** −$11,130, twice as bad.
- **Hindsight, nothing after the 9:45 quiet flag:** 163 of the 169 trades came after it, and they lost
  $5,319.

## Tuesday, December 1, 2026: a slow climb, +$460

### The market

SPY opened at $735.58, up 0.47% on Monday's close. It fell to its low ($733.44) at 10:15, after the
10:00 manufacturing and job-openings releases, then climbed for five and a half hours to its high
($740.24) at 3:49, and closed at $739.13, up 0.96% on the day.
- **How far it moved:** 0.93% from low to high, half the usual, ordinary for the years (busier than
  54% of days since 2023).
- **The story:** chips led all day (SMH +2.2%, QQQ +1.3%), with "Nasdaq climbs nearly 1% as Nvidia
  CEO Huang says company complied with U.S. rules" at 10:56.
- **What the options priced:** the straddle cost $3.93 at 9:46 and sold for $3.70 at 3:45: −$25,
  about even. SPY ran 0.82 of its price.

### What the morning said

The 9:12 forecast said quiet 61%. The 9:45 flag said **quiet** (6%): its second quiet call. Dealers
were long gamma (+1,655). Both event cards (jumps with no headline at 10:03 and 10:57) leaned the
wrong way.

### The paper trades

70 of the 121 strategies traded, 139 times, for **+$460**; 49 trades won and 35 strategies ended up.

| Sorted by | Trades | Won | Result |
|---|---|---|---|
| **Calls held to the day's end** | **34** | **31** | **+$3,456** |
| Calls stopped out | 54 | 0 | −$2,180 |
| Puts | 40 | 7 | −$1,627 |
| Entered 10:00 to 10:59 (after the low) | 71 | 39 | +$2,697 |
| Entered 9:30 to 9:59 | 11 | 0 | −$628 |
| Entered from 11:00 on | 57 | 10 | −$1,609 |
| Chosen exit: no target | 100 | 27 | +$63 |

**Split by the Greeks:** direction +$1,126, gamma +$2,740, time decay −$2,829, volatility −$208;
spread $186 and fees $183. Time decay ate nearly all of what the climb gave.

**Why it made a little, in one line:** the strategies that bought calls on the turn after 10:15 held
them all afternoon as SPY climbed, and that just paid for everything else.

### Live against the backtest

Live made $1,353 more than the backtest (+$460 against −$893). $1,310 of it is the one-second margin
again (11/17): at 10:32:05 and 10:34:06, as SPY jumped, seven strategies' call orders filled live and
were held all day. In the backtest, which allows its candle a second longer, they missed, and those
strategies entered later and lost instead. It cuts both ways: over the 29 days counted to 11/20, live
made $2,141 less.

### Could we have done better?

- **Like for like, own exits:** −$414 on 207 trades, against −$766 on 133 with the chosen ones.
- **Hindsight, held to 3:45 with no stop:** −$839.
- **Hindsight, nothing after the quiet flag:** those trades made +$643, so skipping them would have
  cost money this time.

## What the three days say together (Monday to Wednesday)

**Still about 22 straddles.** Over the 24 live days since 10/28, the bot moved like 22.6 straddles
(correlation 0.89). It was green or red with the straddle on 23 of 24 days. The exception is Tuesday,
when the straddle came out about even (−$25) and the bot made $460. What's left over is +$1,902 a
day, give or take $1,550: no more than luck.

**The 9:45 flag called all three quiet.** The trades after it lost $5,750, made $643, and lost $5,319.
Two red days and one slightly green one. That's what its forward test asks, judged once at 40 quiet
days. Three days say nothing yet.

**The chosen exits cost most on quiet days.** Like for like, the strategies' own exits lost less on
all three: $2,404, $352 and $4,353, together $7,109. That's the trade the research found on 10/29 and
11/9: the chosen exits hold winners all day on big days (+$6,480 more on 11/9) and are stopped out
more often on quiet ones. They're chosen walk-forward from each strategy's past every 21 trading days.
Whether they're paying off live is a question for all the live days, not three quiet ones.

**Running:** both mornings the Mac was awake and on the charger at 8:00, the bot ran the whole day,
the data graded good, and the evening runs did all 43 steps. The new step keeping SPY's night ran
both evenings (no night trading yet, as expected before 12/6). Only the evening summary waited for
its Anthropic key.

## Monday, November 30, 2026: a quiet, choppy day, −$6,181

### The market

SPY opened at $731.83, up 0.43% on Friday's half-day close ($728.72), and never chose a way. It went
in seven legs of half an hour to an hour and a half, each 0.3 to 0.6%, turning each time:
- down to the day's low, $728.83, at 10:33;
- up until 11:19, down until 11:51;
- up until 1:20, down until 2:47;
- up to the high, $735.74, at 3:52, and a last dip.

It closed at $732.88, +0.14% from the open.
- **How far it moved:** 0.94% from low to high, half the usual of the 20 sessions before (0.51 of
  it). That's ordinary for the years (busier than 56% of days since 2023), but the weeks before
  were November's big swings.
- **What the options priced:** VIX was 23.7. The straddle at 9:46 cost $5.07, a 0.69% move, and
  SPY moved 0.34% from 9:46 to 3:45. Sold at 3:45 for $2.96, the straddle lost $213: **a day that
  didn't pay.**
- **No story:** no economic release, and no headline at any of the turns. Chips (SMH) moved the
  same way as SPY in each leg. Of the session's headlines, 52 were about AI and chips, 10 or fewer
  about anything else.

### What the morning said

| Reading | What it said | What came |
|---|---|---|
| The 9:12 forecast | quiet 55%, choppy 29%, trend 16%; a usual-sized day (1.05) | quiet: half the usual |
| The 9:45 big-day flag | **quiet** (a 9% chance of big): its first quiet call since it went live 11/10 | right |
| Dealers at 9:45 | long gamma (moves tend to be damped) | the one level break (10:35, up through the levels near $729) ran $2.50 by 10:40 and gave $1 back by 11:01 |
| The night | S&P futures about +0.5%, Nasdaq +0.9% | +0.14% from the open |
| Headlines before the open | leaning bullish (+0.33) | |
| The fear gauge | extreme fear (15 out of 100), after November's fall | |

Two event cards (jumps at 9:48 and 10:38 with no headline) both leaned the right way. Their history
says that's a coin flip.

### The bot

- **Running:** awake and on the charger at 8:00 AM. It started at 9:20, logged no errors, and ran the
  whole day. Data graded **good**, with candles 5 seconds late as usual.
- **The charger:** it came off at 2:38 PM (78%). That's the third reviewed day it has come off in
  the afternoon (11/9 at 2:33, 11/17 at 3:46).
- **The evening run:** all 42 steps in 40 minutes. The evening summary noted it has no Anthropic key
  yet. The backup recorder is well (55°C) and took tonight's code.

**Found and fixed: the night after a half day was invisible.** Friday closed at 1 PM, and S&P
futures stopped at 1:15. The morning briefing ("S&P 500 futures overnight: n/a") and the backup
recorder's overnight futures watch both measured from 4 PM on the weekday before, and there was no
4 PM price, so the watch saw nothing all weekend. The futures stayed under its alert levels, so no
alert was missed. Both now measure from the last session's real close (`holidays.last_close`). The
headline mood's own window still starts at 4 PM; it's trading code, so changing it is the owner's
call.

### The paper trades

74 of the 123 strategies traded, 168 times in all, for **−$6,181**; 19 trades won and 13
strategies ended up. The spread cost $226 and fees $218. 20 strategies reached their $200 daily
loss limit.

| Sorted by | Trades | Won | Result |
|---|---|---|---|
| Puts bought 9:50 to 10:35 (SPY falling to its low) | 36 | 1 | −$2,856 |
| Calls bought 10:35 to 11:00 (the bounce) | 25 | 1 | −$934 |
| Puts bought 10:50 to 11:45 (the next dip) | 30 | 2 | −$1,022 |
| Calls bought 11:45 to 1:30 (the climb) | 28 | 8 | +$298 |
| Stopped out (calls 60, puts 63) | 123 | 0 | −$7,058 |
| Held to the day's end | 32 | 12 | +$768 |
| Reached a target | 6 | 6 | +$346 |
| Entered 10:00 to 10:59 | 67 | 2 | −$4,009 |
| Entered from noon on | 42 | 10 | −$203 |
| Each strategy's first trade | 74 | 6 | −$4,271 |
| Its later trades | 94 | 13 | −$1,910 |
| Chosen exit: no target | 127 | 10 | −$5,089 |

**Split by the Greeks** (at the midpoint): direction (delta) −$5,708, gamma +$2,085, time decay
−$1,939, volatility −$176. The loss was the trades being on the wrong side when SPY turned, not time
running out: the trend-followers bought each $2 move just before it reversed, and their stops
caught it.

**Why it lost, in one line:** the options were priced for November's big swings, SPY moved half as
much, back and forth, and every turn stopped out the strategies that had followed the move before
it.

### The lesson from the live days: still 22 straddles

Over every live day since 10/28 (22 days), the bot was green on each day the 9:46 straddle paid, and
red on each day it didn't: **22 of 22**. Day by day it moved like 22.4 straddles (correlation 0.89),
against 22.2 over the years. What's left over is +$2,139 a day, give or take $1,683: no more than
luck. Today 22 straddles would have lost $4,697 and the bot lost $6,181.

### Live against the backtest

Live lost $203 more than the backtest (−$6,182 against −$5,978). 154 trades matched, $27 apart. Of
the 14 trades only live, 11 went in at 6 seconds past the minute. Of the 12 only in the backtest, 9
went in at 7 seconds. That's the one-second margin the backtest keeps on purpose (11/17), cutting
both ways as usual.

### Could we have done better?

**Like for like** (the same recording, through the same backtest):
- **The strategies' own exits instead of the chosen ones** (the 108 whose chosen exit differs):
  −$3,413 on 216 trades, against −$5,817 on 157. The chosen exits lost $2,404 more today and made
  $6,480 more on 11/9. That's the trade the research found on 10/29: they lose more on quiet days
  and win on busy ones.

**Hindsight** (known only at the close):
- **Every option held to 3:45 with no stop:** −$7,949, worse than −$6,181. Today the stops helped.
- **Nothing entered after the 9:45 quiet flag:** 162 of the 168 trades came after it, and they lost
  $5,750. That's the flag's forward test exactly: does skipping quiet-flagged days beat skipping as
  many days at random? It's judged once, at its 40th quiet day. This was its first, and one day says
  nothing.

**What it says:** nothing new about the strategies. Today was the bot's usual losing day, a day that
didn't pay. The new part is that the morning readings called it, for the first time live. Whether
that's worth acting on is for the forward test to say.

### To look into

- **Trading 23 hours a day from 12/6.** Nasdaq and NYSE Arca (where SPY trades) plan to trade 23
  hours a day, five days a week, from Sunday, 2026-12-06 at 9 PM, pausing 8 to 9 PM. SPY's options
  keep their hours. The briefing's after-hours and pre-market windows, the "volume before the open"
  readings and the game plan's pre-market levels all assume SPY trades 4 AM to 8 PM: check each
  before then.
- **The bot's own minute candles miss the last minute.** `history.own_minutes` builds candles from
  the 5-second bars, and the last one (3:59) never finishes, so a day read from it alone falls short
  of the close. It's used only when Alpaca's and tastytrade's minutes are both missing.
- **The charger.** Three reviewed afternoons it has come off: worth checking the cable and outlet.

### Already in the statistics

The evening run added today to the scoreboard, the report card and picks, the minute history, the
real-price replay, the cost ideas, the machine learning's records, the event cards, the forecasts'
training and the big-day flag's forward record (its first quiet day). This review adds the record
`data/reviews/2026-11-30.json`.

## Tuesday, November 17, 2026: a sell-off ahead of Nvidia's results, +$10,781

### The market

SPY opened at $738.39, a little under Monday's close ($740.04), and moved little for half an hour.
From about 10:00 it fell 1.5% in 84 minutes, to $728.88 by 10:54, with chip shares leading (SMH
−3.8% in that stretch). It spent the rest of the day sliding in steps, with four bounces of 0.6 to
0.8%, reached its low at $727.00 around 3:00 PM, and closed at $732.38, down 1.04% on the day.
- **The story:** AI and chips again. Nvidia reported after the close ("Wall Street falls, Nasdaq down
  over 1% as caution prevails ahead of Nvidia results"), with headlines about its CEO's resignation
  and US chip curbs; a Fed member said "four more rate hikes may be needed". Of the session's
  headlines, 84 were about AI and chips and 55 about earnings, against 3 or fewer for every other
  theme.
- **How far it moved:** 1.72% from low to high, 1.34 times the usual. It ran 1.25 times what the
  same-day straddle at 9:46 had priced: that straddle, bought at the ask for $5.46, sold for $6.97
  at 3:45, **+$149: a day that paid** (docs/SURPRISE-DAYS.md).

### Why it fell so fast (asked the same evening)

The sharp part wasn't at 10:00: from 10:00 to 10:30 SPY slid $3.40 (0.45%) on ordinary volume. The
fall came at **10:31:40**, when 92,000 shares were sold in five seconds, ten times the usual, and SPY
dropped $9 (1.2%) in 23 minutes on three to seven times the volume.

- **No headline at that moment.** Nothing published between 10:25 and 10:35 in any feed the bot
  reads (the market feeds, CNBC, Investing.com, and the stories tagged with one stock) would move
  the market: the nearest were CNBC's "Jensen Huang to appear before House panels Dec. 1"
  (10:22) and stories about software shares sliding (10:37). The bot's sharp-move alert at 10:32
  found no headline either.
- **A level gave way.** At 10:31:40 SPY went through three levels within 70 cents: the low before
  the open ($735.71), the pivot S1 ($735.47) and the put wall ($735, the strike with the most put
  open interest). It went on through the straddle's expected low ($732.84) and S2 ($730.89).
- **Dealers were short gamma.** Their net gamma at 9:45 was negative (−627), with SPY under the
  flip ($742.66): then they hedge by selling as SPY falls, which speeds a fall up.
- **The ground was ready.** It was the second down day (11/16: −1.88%). Chip shares had been sold
  since the open (Micron −8%, Dell and Lam Research −7%, Nvidia without its CEO, reporting after
  the close). From 10:29 to 10:53 everything fell at once: chips first and most (SMH −2.6%, Micron
  and AMD −4%), Nasdaq −1.7%, small caps, banks and bitcoin (−2.5%), while VIX futures rose 7%
  and Treasuries, gold and the yen rose: money leaving risk.

On the 36 recorded days, the 20 with dealers short gamma at 9:45 paid 10 times (range 1.41 times
the usual), the 16 long gamma 5 times (1.03). The years said the same lean (docs/SURPRISE-DAYS.md:
high gamma at the open goes with fewer paying days) and found it no better than luck at telling a
paying day. And the strategy that trades such a break, pivot-breakout, made +$374 today and lost
over 2023-2026 (docs/REPORT-2023-2026.md): most breaks of a level don't run.

### Nothing said it in the morning

| Reading | What it said | What came |
|---|---|---|
| The 9:12 forecast | quiet 70%, choppy 17%, trend 13% | a big day |
| The 9:45 big-day flag | 28%: "usual" | the rest of the day was big |
| The options at 9:45 | the straddle at 0.57 of its usual | ran 1.25 times it |
| The night (S&P futures) | −0.25%, its biggest half hour 0.5% | no overnight alert (below 1%) |
| Volume before the open | 0.69 of usual | |

The 30 futures kept overnight (the first night with all of them) were mostly quiet: the Dow's
futures fell 0.9% (Home Depot reported before the open), oil rose 1.8%, VIX futures fell 1.9%;
currencies, Treasuries and bitcoin moved less than on the four nights before. Only five nights are
kept, so that's a description, not a reading.

### The bot

Awake and on the charger at 8:00 AM; it started at 9:20 and ran the whole day. It went on battery
at 3:46 PM (91%) and finished. Data graded **good** (candles 5 seconds late, as usual). The evening
run did all 35 steps in 32 minutes, its first keeping of the 30 futures among them.

### The paper trades

98 of the 137 strategies traded, 161 times, for **+$10,781**; 71 trades won. The spread cost $301
and fees $219.

| Sorted by | Trades | Won | Result |
|---|---|---|---|
| **Puts bought 10:00 to 10:29** | **41** | **40** | **+$11,818** |
| Every other trade | 120 | 31 | −$1,037 |
| Puts held to the day's end | 45 | 36 | +$11,704 |
| Puts that reached a target | 25 | 24 | +$2,750 |
| Puts stopped out | 34 | 0 | −$2,053 |
| Calls (all) | 47 | 6 | −$1,794 |
| Entered 9:30 to 9:59 | 18 | 0 | −$833 |
| Entered from 11:00 on | 60 | 11 | −$2,232 |
| Credit spreads | 7 | 3 | −$61 |

**Why it made money, in one line:** when SPY broke under its opening range and VWAP at 10:00, 40
strategies, most of them trend-followers, bought puts within the next half hour (22 of them by
10:06), and most of them were set,
by their chosen exits, to hold with no target until the close. SPY never came back. Everything else
(the first half hour, the bounces bought with calls, the afternoon's entries) lost a little.

### The lesson from the years: the bot is about 22 straddles

Every day since 10/28 that paid (the straddle at 9:46 worth more at 3:45) was green for the bot,
and every day that didn't was red: 15 of 15. So the years were asked the same, over 963 days at
real option prices (2023-01-03 to 2026-11-13, the 116 replayable strategies at the exits they
trade now, docs/REPORT-2023-2026.md's replay):

- The bot was green on **81% of the days that paid** and **8% of the rest**, in every year (agreeing
  85 to 92% of days).
- Day by day, its result moved with one straddle bought at 9:46 and sold at 3:45 (correlation
  0.82) as if it held **22 of them**. What's left over is **−$12 a day, give or take $123**: nothing.
  22 straddles would have lost $162,000 over those days; the bot lost $174,000.
- On the 15 live days the bot did better than 22 straddles by $2,700 a day (give or take $1,100),
  most of it on the days SPY went one way (10/30, 11/2, 11/9, today). 15 days are too few to say
  that's more than luck, and the years show nothing of the kind.

**What it says:** "why did today make money?" has the same answer as on every green day: SPY went
further than its options had priced, early and one way, and the trend-followers held on. The
choice among strategies changes little; the kind of day decides. So the one question that would
change the result is the one the research keeps asking: telling a paying day early. Today none of
the readings did: they all said quiet.

### Live against the backtest

Live made $2,482 more than the backtest (+$10,780 against +$8,298; 136 trades matched, $167
apart). Most of it is one minute: ten strategies (orb-5, orb-30, orb-30-day, orb-htf and six
combos) bought the 737 put at 10:06:05 live and didn't in the backtest, and those puts were held to
the close.

**The cause (found 2026-11-20): one second, the backtest's on purpose.** The backtest saw the same
setup and sent the same order (orb-30: the 737 put, limit $2.35); it never filled. Live, the 10:05
candle reached the bot at about 10:06:05, its order could fill from about 10:06:05.3, and the
put's next quote came at 10:06:05.43 at $2.32 / $2.33: filled. The backtest assumes a candle comes
a second later than that (`LIVE_BAR_DELAY`, 6 seconds, so it never acts sooner than the live bot
could), so its order could fill only from 10:06:06.25, and an order fills only on a quote that
comes after that. The feed sends an option's quote about every 1.5 seconds (the recorder keeps
every one), and the next, at 10:06:07, asked $2.38; SPY kept falling, and the order lapsed after
its 10 seconds. The same as trend-day-rider on 11/9 (below).

It cuts both ways: over the 29 days that can be compared (to 2026-11-20, that day's session
unfinished), live made $2,141 less than the backtest, about $74 a day, with 390 entries only live
(nearly all at 5 or 6 seconds past the minute) and 311 only in the backtest (at 6 to 8). A quick
move after a candle helps live when the trade then works (11/5, 11/17) and hurts when it doesn't
(11/19). The backtest isn't kinder or harsher overall, so the one-second margin stays as it is.

## Monday, November 9, 2026: an up-trend day, +$9,842

### The market

SPY made its low in the first minute (9:30 AM, $741.02). It climbed nearly all day to $755.42 at
3:15 PM and closed at $753.00, up 1.47% from the open. It bounced back from last week's AI
sell-off. Nvidia slid at the open on news of a probe of its CEO, and the rest of the market rose
anyway.
- **How far it moved:** 1.94% from low to high, more than on 94% of days since 2023.
- **A trend day:** by the rule in docs/TREND-DAYS.md (written down before), today was an
  up-trend day. SPY opened at 7% of the way up the day's range and closed at 83%. The range,
  $14.39, beat the 14-day average of $9.82. These figures come from Alpaca's minute candles.

### The morning forecast (9:12 AM)

| | Forecast | What came |
|---|---|---|
| Kind of day | quiet 30%, choppy 50%, trend 21% | a trend day |
| Direction | up, 63% | up |
| Range | $12.28 | $14.39 |

The size and the direction were right; the kind of day wasn't. In the forecast's own past, the
days it gave a 20 to 40% chance of a trend turned out to be trend days 19% of the time.

### The bot

- **Awake and running:** the Mac was awake and on the charger at 8:00 AM. The bot started at
  9:20, ran the whole day, and logged no errors.
- **The charger:** it came off at 2:33 PM. The battery was at 100%, the alert went out, and the
  bot finished the day on battery.
- **Following SPY's price:** on the recorder's first day of following SPY to new strikes, it added
  22 options (strikes $757 to $767) at 12:09 PM, as SPY passed $752.
- **The data:** graded **good**. SPY's quotes and the near-the-money options were complete, and
  candles came 5 seconds late, as on every recent day.
- **The evening run:** 32 steps, all done, in 97 minutes. It was longer than usual because the
  morning's code change meant every past day was scored again.

### The paper trades

78 of the 122 strategies traded, 143 times in all, for **+$9,842**; 63 trades won. Priced at the
midpoint between bid and ask, the same trades made +$10,227. The difference went on the
spread ($195) and fees ($190).

| Sorted by | Trades | Won | Result |
|---|---|---|---|
| Calls (bets on up) | 97 | 49 | +$10,533 |
| Puts (bets on down) | 40 | 11 | −$638 |
| Credit spreads | 6 | 3 | −$53 |
| Held to the day's end | 39 | 37 | +$10,832 |
| Reached the target | 21 | 20 | +$879 |
| Stopped out | 75 | 1 | −$2,037 |
| Entered 9:30 AM to noon | 95 | 53 | +$9,839 |
| Entered from noon on | 48 | 10 | +$4 |
| Held over an hour | 47 | 40 | +$11,233 |
| Held under an hour | 96 | 23 | −$1,391 |
| Exit chosen from its past: no target | 76 | 38 | +$9,784 |
| Exit chosen from its past: 1:1 | 27 | 10 | −$233 |
| Own exits, 2:1, 3:1 | 40 | 15 | +$292 |

A few strategies to watch:
- **The 24 trend-day winners** (TREND-DAYS.md): 17 of them traded, 23 trades, +$4,103.
  That's $178 a trade, against $48 a trade for the rest.
- **TradingView ports:** rolling-profile made +$312. The DeMARK, sr-bounce and sr-break ports
  lost a little; Wyckoff didn't trade.
- **Dean's Strategy:** +$196.

### Live against the backtest

The nightly backtest replays the same recording through the same code. It matched 137 of the
141 trades it could compare. On those matched trades, live came out $15 worse in all.

The biggest difference was **trend-day-rider**: +$318 live, no trade in the backtest. Live, its
10:30 candle arrived at 10:30:05, and the order filled at the $1.76 ask. The backtest assumes
candles arrive a second later, on purpose, so it never flatters. By then the ask was $1.79,
above its $1.78 limit, and the order went unfilled.

### The event cards and the machine learning

- **The event cards:** three today, and one leaned right.
  - 9:35 AM jump, no headline: leaned wrong.
  - 10:00 AM wholesale inventories: leaned right.
  - 2:39 PM jump, tagged inflation: leaned wrong.

  One in three, as their history said: on past days a card's lean was a coin flip.
- **The machine-learning filter** (recipe 3): it gave every trade about the same chance, so it
  took them all. It can't tell better trades from worse yet.

### Could we have done better?

**Like for like.** The same recording, through the same backtest:
- **The strategies' own exits instead of the chosen ones:** 262 trades, +$3,164, against
  +$9,644 for the chosen exits. The chosen exits mostly hold to the close, and today that made
  $6,480 more.
- **Since the chosen exits began (10/28):** the four days SPY moved more than on 85% of days made
  +$79,196. The five other days lost $25,461. Today was one of the four.

**Hindsight** (known only at the close):
- **Every option trade held to 3:45 PM, no stop:** +$13,222 instead of +$9,895.
  - The stops cost $3,195.
  - Calls that were stopped out would have made +$5,247 held.
  - Puts that were stopped out would have lost $4,080.

  On ordinary days, wider stops or none lose more (the 11/5 cut-losses test; the 10/29 search of
  1,476 settings).
- **Calls only:** +$10,533. The puts bet against the day's trend. Trading only with the 30-minute
  trend was among the settings searched on 10/29, and it didn't pay over the years.
- **Mornings only:** +$9,839 on 95 trades; the afternoon broke even. Over the years, no half hour
  of the day pays after costs (11/4).
- **Only the trend-day winners:** +$4,103 on 23 trades. But each of them lost more on the other
  days than it made on trend days, and a trend day can't be told early yet. Today the forecast
  gave a trend 21%, and the 11:00 AM rule spots 44 of 159 trend days.

**What it says:** today was the kind of day the bot's present setup is made for. SPY went far
one way, and the strategies that followed it held to the close. Each "better" above is the trend
day itself, seen from the close. Each has been tried over the years, and each lost on the other
days. What would help is knowing such a day early: that's the open question in
docs/DAY-TYPES.md.

**The forward test's six, on this day** (replayed; their test counts from 11/10):
exhaustion-9-pairs-day +$192 and rolling-profile-pairs-day +$278. The other four didn't trade.

### Already in the statistics

The evening run added today to the scoreboard, the report card and picks, the minute history and
its trend-day sorting, the real-price replay, the cost ideas, the machine learning's records, the
event cards' record, and the forecast's training. This review adds the record
`data/reviews/2026-11-09.json`.
