# What moves SPY: every factor, every day

The owner's ask (2026-11-08), from a list of what moves the market: the Fed, inflation, jobs,
corporate earnings, institutional trading, sentiment, geopolitics, positioning and liquidity; the
10-year Treasury yield, the VIX, the largest tech stocks, options positioning; what matters over
minutes, hours, days and months; expectations against reality; and, for a trend, its catalyst,
price confirmation (higher highs and lows, above VWAP, levels broken) and participation (volume,
breadth, volatility). "Do a TON of research on all of these topics ... gather all these topics from
every day throughout the years in regards to all the data we have."

This plan was written on 2026-11-08, before any of the new facts below was set against SPY, and is
kept as written; results are added below it with their date. `factors.py` does the measuring. It
describes and changes no trade: a description is a probability, never an edge until a rule built
on it passes a check on days it wasn't found on.

## The days

- **Recent: 2023-01 to 2026-11-06,** with every source by the minute (SPY and related markets,
  the 40 largest stocks, 500 stocks' breadth, every same-day option, the headlines). These days
  were spent by the day-type and event checks, so here they're described freely; a lead found on
  them is checked on other days.
- **Decades: 1990 to 2015, by the day,** from what is free and goes back that far: the S&P 500's
  close (Cboe, from 1975), the VIX (Cboe, from 1990), Treasury yields of every maturity (the
  Treasury, from 1990), and monthly and weekly economic series (the Federal Reserve's FRED). No
  test in this project has used them. **Explore: 1990-2004,** as often as needed. **Check:
  2005-2015,** once, for the leads written down below before it runs.
- **2016-2022: kept apart.** Other plans keep them for checks (fresh_years.py, The One, day
  types). Describing them here would spend them; that's the owner's call, so not until they say.

## What a day did (the outcomes)

- **Recent:** the open-to-close move and its sign; the day's size (its range against the 14 days
  before), shape and type (trend, choppy, quiet, as in docs/DAY-TYPES.md); the rest of the day
  after 10:00, 10:30 and 11:00 (its way and size); the next day's, next 5 days' and next 20 days'
  moves (close to close).
- **Decades:** the close-to-close move (its sign, and its size against the 20 days before, the
  daily stand-in for a day's size without its high and low), the next day's, 5 days' and 20
  days' moves, and how much SPY swung over the next 5 and 20 days.

## The topics, and the facts measured for each

Every fact is used only from when it was known: before the open, at the open, by 10:00, 10:30 or
11:00, or at the close for what came after.

1. **The Fed:** decision days, the days around them, the quiet period; the cycle (raising,
   cutting or holding, from the target rate's changes); what the market expects of it (the 2-year
   yield's change over 1, 5 and 20 days); recent: headlines about Fed officials.
2. **Inflation:** CPI, PPI and PCE days and their surprises (recent); the inflation rate's level
   and its trend (FRED, from when each month's number came out).
3. **Jobs:** payrolls, claims and unemployment days and surprises (recent); the unemployment
   rate's trend (FRED, as above).
4. **Corporate earnings:** the largest companies' report mornings and how many of the 40 largest
   moved 4% or more before the open (recent); earnings season (the weeks most companies report).
5. **Institutional trading:** SPY's volume against its usual, the month's last and first days,
   the quarter's end, monthly and quarterly expirations (index rebalancing), the last half hour's
   share of the day's volume and its move (closing orders).
6. **Sentiment:** the VIX's level, change and place in its last year, its term (VIX9D, VIX3M),
   VVIX, SKEW, the put/call ratio of volume and of open interest, the tone of the overnight
   headlines, days up or down in a row, how far SPY is from its high.
7. **Geopolitics:** overnight headlines about war, tariffs, sanctions, elections, a shutdown or
   the debt ceiling; oil, gold and the dollar overnight (recent).
8. **Positioning and liquidity:** dealer gamma and the point where it flips; the strikes with
   the most open interest near SPY (where a "pin" would be) and where SPY closed against them;
   the same-day options' share of volume; how far SPY moves for its volume (liquidity); credit
   (high-yield bonds against Treasuries).
9. **Treasury yields:** the 10-year's level and its change over 1, 5 and 20 days; the curve
   (10-year less 2-year); how stocks and bonds have been moving together lately.
10. **The VIX on its own:** its spikes (up 20% or more in a day) and what came after.
11. **The largest tech stocks:** QQQ, XLK and SMH against SPY; the 40 largest's moves before the
    open and how many agree; the equal-weight S&P 500 (RSP) against SPY (a narrow or broad rally).
12. **Momentum:** SPY against its 20-, 50- and 200-day averages; its 5- and 20-day moves; the
    day before's type and where it closed in its range; the gap; the first half hour against the
    rest of the day.
13. **Price confirmation:** higher highs and higher lows through the morning, SPY above or below
    VWAP (the day's average price by volume), breaking the day before's high or low, the
    opening range's high or low, and round numbers: how often each kept going by the close.
14. **Participation:** breadth (the share of 500 stocks up by 10:00, 10:30, 11:00), SPY's volume
    so far against its usual, and how much it has swung.
15. **Expectations against reality:** the releases' surprises (docs/EVENTS.md, done).

## How each is measured

- Each fact is cut into fifths of its own range (or its categories), and each fifth set beside
  every day: the share up, the share of trend and quiet days, the mean move. Spearman's rho with
  each outcome, its p, and the bar raised for every fact and outcome tried in that span
  (Bonferroni).
- **Held** means: the same sign in each half of the recent days and, where the decades can
  measure it, in the decades' exploring years too, and past the raised bar where pooled.
- Deeper looks where fifths can't tell enough: price confirmation by time of day; the pin; the
  stock-bond relationship; the VIX's spikes; the Fed's cycle; earnings season; the headlines.
- **Leads** (what could become a rule) are written below before the decades' check. Leads that
  need minutes can only be checked on days to come, or on 2016-2022 if the owner says so.

## The data gathered (2026-11-08)

- **The S&P 500's close since 1975** (Cboe's free file), **the VIX since 1990** (open, high, low and
  close), VIX9D (2011), VIX3M (2009), VVIX (2006), SKEW (1990), all from Cboe.
- **Treasury yields of every maturity, daily since 1990** (the Treasury's own yearly files).
- **The Fed:** 300 meetings and calls (1990 to 2019, its history pages; 2020 on as trend_why
  has them) and 110 changes of its target rate (1990 on, its two open market pages).
- **Inflation and jobs, monthly since 1988** (the Bureau of Labor Statistics' keyless API: CPI,
  core CPI, unemployment, payrolls), each used only from a day after it always comes out (CPI from
  the 20th of the next month, the jobs numbers from the 12th), since the Bureau's archive of
  release dates refuses automated readers and FRED refuses this computer's downloads.
- **Weekly jobless claims since 1986** (the Labor Department's file, the states' summed), each
  used from the Friday after its week.
- **The recent days' table** (`recent_rows`): 936 days, 2023-01-24 to 2026-11-06, 230 facts each:
  the decades' daily facts, the day-type study's facts known before and at the open, and new ones
  (the overnight headlines' tone, the strikes with the most open interest, yesterday's last half
  hour, liquidity), and at 10:00, 10:30, 11:00, 12:00, 1:00 and 2:00: where SPY was against VWAP,
  the opening half hour's range and yesterday's high or low, its higher highs and lows, breadth,
  QQQ, the equal-weight index, small caps, chips, banks, bonds and credit against SPY, and its
  volume so far.

## Explore: the decades, 1990-2004 (2026-11-08)

3,783 days, 58 facts, 406 tests: the bar for one is p under 0.000123. Facts as of the close
before; the day's move close to close.

- **Which way: nothing past the bar,** not for the day, the next 5 or the next 20 days. Closest:
  - **The month's first trading day:** up 62% of the time, +0.30% on average (other days 52%,
    +0.03%; p 0.0002).
  - **The Fed's decision days:** up 59%, +0.21% (121 days; p 0.01).
  - **The VIX high for its last year:** the next month +1.55% in the top fifth, -0.19% in the
    bottom (p 0.007).
  - **A bad week:** the next 5 days +0.64% after the worst fifth, -0.01% after the best (p 0.0007).
  - **Monthly expiry:** -0.12% that day and -0.29% over the next 5 (p 0.005).
  - September -0.05% a day; the days around Christmas +0.20%; small samples.
- **The economy tells nothing of the next month's way:** CPI's level and trend, core CPI,
  unemployment and its rise (the Sahm rule's measure), payrolls, claims against a year before, the
  real 2-year yield, the curve, the 10-year's level and changes, how long since the Fed moved: all
  p over 0.1, none steady across its fifths. The Fed's cycle: the next month +1.12% while it was
  raising, +0.76% cutting, -0.34% in the year after it stopped (413 days).
- **How big: clear, and steady in both halves:**
  - **The VIX against the swings SPY has had:** rho +0.18 with the day's size.
  - **After falls:** a bad week (-0.15), down days in a row (-0.12) and below the 20-day average
    (-0.15) mean bigger days.
  - **The next weeks' swings:** the VIX (rho +0.68 with the next 5 days', +0.80 with the next 20
    days'), the swings already seen (+0.63, +0.73), and how far SPY is below its high (-0.48, -0.50).

## Explore: the recent days, 2023-2026 (2026-11-08)

936 days. Each stage is measured with its own bar (Bonferroni over its tests).

- **Before the open (1,330 tests), which way: nothing.** Neither the open-to-close move nor the
  next 5 or 20 days (from the open) had any fact past p 0.003, out of 133. (Close to close it
  looked otherwise: the pre-market's move "foretold" the day with rho +0.51, but a close-to-close
  move holds the overnight gap the pre-market already showed: a leak, so the day is measured from
  the open.)
- **Before the open, how big: 34 facts held for the day's size, 24 for a quiet day,** led by the
  pre-market's range and volume (rho +0.40), the last 5 days (-0.38: after falls, bigger), the VIX
  against the swings SPY has had (+0.37), the options' price for the day (+0.28), and dealer
  gamma (+0.25 with a quiet day: dealers long gamma dampen moves). Trend days: only two facts held,
  weakly (rho about 0.15).
- **At the open:** the straddle against the usual range is the strongest single fact for the
  day's size (rho +0.59), as the day types found. How far the biggest call open interest sits
  above SPY also held (+0.24: a far call wall, a bigger day).
- **The next week's swings:** VIX9D (rho +0.48), VIX9D against VIX (+0.40), the straddle (+0.44),
  dealer gamma (-0.38) and how far SPY is from the gamma flip (-0.40).
- **Price confirmation tells nothing of the rest of the day.** At 10:00, 10:30, 11:00, 12:00, 1:00
  and 2:00 the close finished beyond that time's price, the morning's way, 50-55% of days, and none
  of 14-16 facts at each moved it past p 0.02: not being above VWAP, not breaking the opening range
  or yesterday's high or low, not higher highs and lows, not breadth, not bonds or credit. For
  example, at 10:30 the close kept going 55% of days; above VWAP by the most, 53%; with breadth
  most behind the move, 54%; after breaking yesterday's level, 54%. The only steady hint, past no
  bar: a move QQQ was leading kept going a little more (rho +0.08 at 10:00, 10:30 and 11:00;
  the equal-weight index leading, -0.07).

## The leads, fixed before the decades' check (2026-11-08)

Twelve (`LEADS`), each a fact, an outcome and the sign expected, all from the explores above:

| Lead | Fact | Against | Sign |
|---|---|---|---|
| The month's first trading day is up more | first_day_of_month | the day | + |
| A Fed decision day is up more | fed_today | the day | + |
| A high VIX for its year, a better next month | vix_place_1y | next 20 days | + |
| A high VIX for its year, a better next week | vix_place_1y | next 5 days | + |
| A bad week, a better next week | ret_5d | next 5 days | - |
| Monthly expiry, a worse next week | opex | next 5 days | - |
| VIX above realized swings, a bigger day | vix_less_rv20 | the day's size | + |
| A bad week, a bigger day | ret_5d | the day's size | - |
| Down days in a row, a bigger day | streak | the day's size | - |
| A high VIX, a swingier month | vix | next 20 days' swings | + |
| Further from the high, a swingier month | drawdown | next 20 days' swings | - |
| VIX9D above VIX, a swingier week (from the recent days) | vix9d_vs_vix | next 5 days' swings | + |

**The check:** 2005-01-01 to 2015-12-31, once (`decades_check`). A lead holds if its one-sided p,
with the days counted only as far as both series' persistence leaves them independent, is under 1
in 20 divided by 12 (0.0042), and both halves of the days go the sign expected. The VIX9D lead has
only 2011-2015 there. Nothing trades on a lead that holds: the six about direction would still need
a rule and a check on days to come; the six about size are probabilities for the morning forecast.

## The decades' check: seven of twelve held (2026-11-08)

Run once on 2005-2015 (2,769 days; `research/factors-decades-check.json`). The bar: one-sided p
under 0.0042, both halves the sign expected.

| Lead | rho | One-sided p | Halves | Held |
|---|---|---|---|---|
| The month's first trading day is up more | +0.043 | 0.012 | +0.054, +0.033 | no |
| A Fed decision day is up more | +0.042 | 0.014 | +0.065, +0.018 | no |
| A high VIX for its year, a better next month | +0.064 | 0.18 | -0.047, +0.205 | no |
| A high VIX for its year, a better next week | +0.078 | 0.013 | +0.012, +0.163 | no |
| **A bad week, a better next week** | **-0.112** | **0.0002** | -0.108, -0.117 | **yes** |
| Monthly expiry, a worse next week | -0.021 | 0.14 | -0.030, -0.008 | no |
| **VIX above realized swings, a bigger day** | **+0.216** | <0.0001 | +0.170, +0.266 | **yes** |
| **A bad week, a bigger day** | **-0.209** | <0.0001 | -0.187, -0.230 | **yes** |
| **Down days in a row, a bigger day** | **-0.158** | <0.0001 | -0.131, -0.184 | **yes** |
| **A high VIX, a swingier month** | **+0.713** | <0.0001 | +0.816, +0.480 | **yes** |
| **Further from the high, a swingier month** | **-0.615** | <0.0001 | -0.699, -0.488 | **yes** |
| VIX9D above VIX, a swingier week | +0.399 | <0.0001 | none, +0.399 | no |

- **Every lead about size held, stronger than where it was found.** The VIX9D lead was strong on
  2011-2015 but fails the rule as written: VIX9D began in 2011, so the first half had none of it.
- **Of the six about direction, one held: a bad week is followed by a better one.** After the
  worst fifth of weeks, the next 5 days gained +0.64% (1990-2004), +0.46% (2005-2015) and +0.73%
  (2023-2026, described after the check), against +0.19%, +0.12% and +0.37% after any week. After
  the worst tenth (a fall of 2-2.7% or more), the next 5 days rose 61%, 61% and 66% of the time.
  This is the short-term reversal the literature knows, and the swing desk's three "dip" rules
  (rsi2-dip, double-7s, fear-spike) trade it: on 2016-2026 they lean the right way (+0.21% to
  +0.35% a trade beyond chance) without passing their bar. It's a days-long effect, not an
  intraday one.
- **The calendar's direction didn't hold:** the month's first day, the Fed's days and the high VIX
  went the same way but too weakly, and the expiry week not at all.

## Every condition, in three spans (2026-11-08)

With the check run, the decades are described freely. Each line: the day (close to close), how
often up, the next 20 days, and the day's size against the 20 days before (`conditions`).

| Condition | 1990-2004 | 2005-2015 | 2023-2026 |
|---|---|---|---|
| Every day | +0.04%, 52% up, 20d +0.75%, size 1.04 | +0.03%, 55%, +0.46%, 1.06 | +0.07%, 55%, +1.47%, 1.05 |
| VIX up 20%+ the day before | +0.26%, 62%, +0.00%, 1.36 (16) | +0.58%, 67%, -0.17%, 1.26 (52) | -0.05%, 62%, +3.78%, 1.54 (16) |
| VIX3M under VIX (fear peaking) | (no VIX3M) | +0.14%, 62%, +2.26%, 1.38 (123) | +0.13%, 57%, +4.09%, 1.60 (49) |
| 5+ down days in a row | +0.66%, 72%, +1.89%, 1.30 (57) | +0.59%, 64%, +2.99%, 1.63 (33) | +0.78%, 83%, +4.65%, 1.81 (6) |
| 5+ up days in a row | +0.07%, 48%, size 0.95 | -0.16%, 41%, size 0.77 | +0.16%, 58%, size 0.65 |
| A 2%+ fall the day before | +0.27%, 62%, size 1.15 | +0.20%, 58%, size 0.99 | +0.06%, 53%, size 1.17 |
| A 2%+ rise the day before | +0.16%, 55%, size 0.72 | -0.19%, 48%, size 0.73 | +0.19%, 75%, size 0.69 |
| Within 1% of the year's high | size 0.95 | size 0.94 | size 0.94 |
| A Fed decision day | +0.21%, 59%, size 1.06 | +0.44%, 58%, size 1.32 | -0.12%, 39%, size 1.37 |
| The Fed cutting (last year) | 20d +0.76% | 20d -3.17% | 20d +1.26% |
| The month's first trading day | +0.30%, 62% | +0.12%, 59% | -0.02%, 57% |
| The day before a holiday | 48% up, size 0.92 | 59%, size 0.88 | 66%, size 0.70 |
| Monthly expiry day | -0.12%, 53% | +0.06%, 61% | -0.08%, 46% |
| September | -0.05%, 50% | +0.02%, 53% | +0.00%, 50% |

- **What held in all three:** after 5 or more down days, the next day rose (72%, 64%, 83%; few days)
  and was big; after a 2%+ rise or a run of up days, a smaller day; near the year's high and before
  holidays, smaller days; a VIX spike, a bigger day.
- **What faded:** the Fed's day was up 59% and 58% of the time, then 39% since 2023 (the
  "pre-Fed drift" published in 2015 has gone, as others found). The month's first day went from
  +0.30% to -0.02%. The Fed cutting was bad news when it cut into a crisis (2007-2008).
- **The economy:** inflation over 4%, a rising unemployment rate, an inverted curve: each went with
  a good next month in one span and a bad one in another. None tells the direction.

## Deeper looks, recent days (2026-11-08)

- **No pin.** SPY isn't drawn to the same-day strike with the most open interest: from noon, 2:00
  or 3:30, the pull toward it against the rest of the day, rho -0.03, -0.01, +0.02 (p over 0.4),
  no different from yesterday's expired strike (-0.02, -0.01, +0.04), nor near it, nor on expiry
  days (43).
- **Dealer gamma is the one positioning fact that matters, and only for size.** In its lowest fifth
  (dealers short gamma, chasing moves): a size of 1.28, 39% quiet, 24% trend days; in its highest
  (long gamma, leaning against moves): 0.89, 76% quiet, 10% trend days. The direction: 52% and 44%
  up, no pattern. Put/call ratios told nothing; VVIX, VIX9D against VIX and the options' week
  against their month told size.
- **The last half hour leans against the day:** from 3:30 it kept the day's way 45% of days (rho
  -0.08, p 0.01), at quarter ends 73% (15 days).
- **Yields and stocks:** when the 10-year rose 5 basis points or more in a day, stocks fell 73%,
  54% and 63% of the time (the three spans) if the last 60 days' stocks and yields had moved
  opposite ways, and only 39%, 27% and 53% if they'd moved together; and one 60 days' correlation
  told the next one's (rho +0.77, +0.51). A rate scare hits stocks only in its regime, and the
  regime lasts.
- **Headlines:** how many overnight stories were about war, tariffs, oil, the Fed, the banks, the
  giants or their earnings told nothing of the day's size or way. Many jobs and inflation stories
  (a release morning) and many stories at all went with bigger days; the most negative overnight
  tone with a size of 1.24 against 0.96 for the most positive, but no direction (58% up with the
  most negative).
- **The owner's framework (catalyst, price confirming, participation):** at 10:30, with all three
  the close kept going 51% of days (96), with none 55% (178); at 11:00, 58% (97) against 41% (145).
  Together they don't tell the rest of the day either.
- **Volume so far:** at every checkpoint, the close kept going 45-58% of days in each fifth of
  relative volume (rho -0.01 to +0.04).
- **Order flow, seconds to minutes** (26 recorded days, 9,784 minutes): a minute's buying against
  selling moved with SPY in that minute (rho +0.17), and told nothing of the next minute (-0.01) or
  the next five (-0.00).

## What it all says (2026-11-08)

1. **Which way SPY goes can't be told from anything on the list.** Not before the open (the Fed,
   inflation, jobs, earnings, headlines, the VIX, yields, positioning, the calendar, over 35 years
   of days), not through the day (VWAP, levels broken, higher highs, breadth, volume, tech leading,
   bonds, credit, order flow), not by the three-part framework. A morning's move keeps going about
   half the time whatever confirms it. The checks and the day-type and event studies say the same.
2. **How big it goes can be told, and steadily,** over 35 years: the VIX against recent swings,
   recent falls, dealer gamma, the options' own price, the pre-market. Options already charge for
   it (docs/DAY-TYPES.md's check), so it's a forecast, not an edge.
3. **One direction held on days nobody had touched: a bad week tends to be followed by a better
   one.** It works over days, not minutes, and the swing desk's dip rules already trade it on paper
   (its forward record is the next test). A same-day option can't hold it.
4. **Context worth having:** a yield spike hurts stocks most when stocks and bonds have been
   moving apart; Fed days are bigger but no longer reliably up; a day after a big rise is calmer.

## Months to years: valuation and earnings (2026-11-08)

The list's longest frame (earnings growth, valuations, rates, cycles), from Robert Shiller's free
monthly S&P 500 data since 1871 (`long_run`; data/history/shiller/monthly.csv, converted once from
his spreadsheet with a reader used for that alone: `uv run --no-project --with xlrd --with pandas`),
1881-2015 (2016 on kept apart), each month against the next 12 months' and next 10 years' real
total return. Earnings are used a quarter after they end. Ten-year outcomes overlap, so 1,620
months count as about 18 separate decades.

| Fact | Next 12 months by fifth (cheap or low to dear or high) | Next 10 years, a year | rho, 12 months / 10 years |
|---|---|---|---|
| CAPE (price against 10 years' earnings) | +15.7%, +11.3%, +6.6%, +4.7%, +2.6% | +10.8%, +7.2%, +6.4%, +5.6%, +2.9% | -0.21 (p 0.005) / -0.49 (p 0.04) |
| CAPE's excess yield over real bonds | +1.5% ... +16.4% | +4.0% ... +12.2% | +0.24 (p 0.002) / +0.53 (p 0.03) |
| Earnings growth over the year | no pattern | no pattern | -0.09 / -0.08 |
| The 10-year rate | no steady pattern | no steady pattern | -0.09 / -0.11 |
| Inflation over the year | +12.8% ... +3.5% | no pattern | -0.17 (p 0.02) / +0.20 |
| The last 12 months' trend, the 10-month average | no pattern | no pattern | -0.05, +0.08 |

Cheap markets returned more over the next decade, the one thing this frame tells, steady in both
halves. It says nothing about a day, and little about a year.

## The owner's call: the past ten years (2026-11-08)

"I think we should just focus on the past 10 years, don't go that far back." From here the study
describes **2016 to 2026-11-06**, every day by the minute where the data has it:
- SPY and the related funds' minutes from 2016 (the fresh years' folder before 2023);
- the options' gamma, open interest and the opening straddle from 2020 (ThetaData);
- the headlines from 2016;
- the pre-market, overseas markets and 500 stocks' breadth from late 2022.

The decades' explore and check above stay as recorded and aren't extended.

**What it spends:** 2016-2022 were kept apart by this plan and others (fresh_years.py, The One,
the day types, the events) for checking a rule after it passed elsewhere. Described here, they're
seen: a rule built from anything learned in this study can be checked only on days still to come.
The other plans' own checks already run on those years stand.

## The ten years by the day, 2016-2026 (2026-11-08)

2,728 days, 441 tests (the bar for one: p under 0.00011), each fact also in each half (2016-2020,
2021-2026); facts as of the close before, the day close to close.

- **Which way: nothing held,** for the day, the next 5 or the next 20 days. Closest: the 2-year
  yield's last 20 days (rho -0.07; falling rates, a slightly better day).
- **How big: 15 facts held for the day's size, 18 for the next week's swings, 14 for the next
  month's,** led by SPY against its 20-day average (-0.26), the VIX against realized swings (+0.25),
  the last 5 days (-0.23), VIX9D (+0.69 with the next week's swings), the VIX's term (VIX3M against
  VIX, -0.57) and the distance from the high (-0.58).

Every condition over the ten years and each half (the day, how often up, the next 20 days, the
day's size against the 20 days before; days in brackets):

| Condition | 2016-2026 | 2016-2020 | 2021-2026 |
|---|---|---|---|
| Every day | +0.05%, 55% up, 20d +1.12%, size 1.06 | +0.06%, 56%, +1.20%, 1.07 | +0.05%, 54%, +1.06%, 1.06 |
| VIX 30 or more | +0.25%, 54%, **20d +5.24%**, 1.29 (154) | 58%, +5.39% (85) | 49%, +5.06% (69) |
| VIX3M under VIX (fear peaking) | +0.13%, 56%, **20d +3.11%**, **1.52** (202) | +2.60%, 1.53 (136) | +4.18%, 1.50 (66) |
| VIX up 20%+ the day before | +0.31%, 59%, 20d +1.20%, **1.58** (64) | 56%, 1.79 (36) | 64%, 1.31 (28) |
| VIX under 13 | 56%, 20d +0.88%, 0.95 (499) | 56%, 0.96 | 62%, 0.87 |
| A 2%+ fall the day before | +0.45%, 60%, 20d +2.65%, 1.42 (93) | 70% up (50) | 49% up (43) |
| A 2%+ rise the day before | -0.58%, 42%, 0.91 (67) | 30% up (30) | 51% up (37) |
| 5+ down days in a row | +0.44%, 65%, 2.13 (34) | 50% up (18) | 81% up (16) |
| 5+ up days in a row | 52%, **size 0.71** (108) | 0.77 | 0.68 |
| Within 1% of the year's high | 54%, 20d +0.49%, 0.96 (1,117) | 0.99 | 0.92 |
| **The day before a holiday** | +0.14%, **68% up**, **size 0.79** (102) | 70%, 0.88 (46) | 66%, 0.72 (56) |
| **The month's first trading day** | +0.12%, **61% up** (131) | 63% (60) | 59% (71) |
| **Monthly expiry day** | -0.08%, **44% up** (126) | 44% (59) | 43% (67) |
| **A Fed decision day** | +0.03%, **43% up**, size 1.21 (83) | 44% (36) | 43% (47) |
| The Fed cutting (last year) | 57% up, 20d +1.53% (907) | +1.80% | +1.35% |
| Unemployment rising (the Sahm rule's 0.5) | 58% up, 20d +2.63% (317) | +2.94% | +2.31% |
| Inflation over 4% | 50% up, 20d +0.41% (577) | (none) | +0.41% |
| September | -0.06%, 50% up, 20d -0.12% (225) | 55% | 46% |
| Monday / Friday | 58% / 55% up | 56% / 56% | 60% / 55% |

- **Steady in both halves:** the day before a holiday is up two times in three and calm; the
  month's first day is up three in five; expiry days and Fed days are up less than usual (44%,
  43%: the old Fed-day rally is gone this decade); after a VIX of 30 or more, or with the VIX's term
  inverted, the next month gained 3-5% (a handful of fear episodes: 2018, 2020, 2022, 2025, so few
  separate cases); a run of up days, a smaller day.
- **Not steady:** after a 2%+ fall or rise, or 5+ down days, the next day went one way in one half
  and the other way in the other.
- **Stocks and bonds:** with the 10-year up 5 basis points or more in a day, stocks fell 62% of
  the time when the last 60 days' stocks and yields had moved apart (156 days, nearly all since
  2021), 41% when they'd moved together (232); one 60 days' correlation told the next (rho +0.61).

## The owner's call again: as far back as ThetaData's options (2026-11-08)

"Or actually just go far back with the thetadata we have." The focus is now **2020-01 to
2026-11-06** (`THETA_YEARS`), the years ThetaData's options cover by the minute, so every options
fact is there every day: dealer gamma and open interest (its chain), the opening straddle and the
options' implied volatility, the strikes with the most open interest, and who bought the same-day
options by each morning checkpoint (`day_types.option_flow`: the public's net delta and gamma
bought, the calls' share). Halves: 2020-2022 and 2023-2026. The ten-year tables above stay as
recorded.

## The ThetaData years, 2020-2026 (2026-11-08)

1,684 days by the minute (2020-01-23 to 2026-11-06), with every options fact; halves 2020-2022
(734 days) and 2023-2026 (950). `research/factors.json` keeps it all.

**Before the open (133 facts, 1,330 tests):**
- **Which way: nothing held** for the session, the next 5 or 20 days, or the last half hour.
- **How big: 39 facts held for the day's size, 33 for a quiet day, 31 for the next week's swings,**
  in both halves. **Trend days: 6, weakly** (rho about 0.12: the VIX above realized swings, dealer
  gamma short, a bad week, more open interest near SPY).

**The options before the open, by fifth (lowest to highest), the same in both halves:**

| Fact | Size | Quiet days | Trend days |
|---|---|---|---|
| Opening straddle against the usual range | 0.69, 0.84, 1.00, 1.07, 1.55 | 87%, 74%, 66%, 50%, 17% | 6%, 14%, 14%, 24%, ... |
| Dealer gamma (short to long) | 1.22, 1.11, 1.04, 0.95, 0.89 | 42%, 50%, 57%, 68%, 74% | 21%, 21%, 15%, 15%, 9% |
| The week's options against the month's | 0.91 ... 1.26 | 70% ... 43% | 12% ... |
| The biggest call open interest above SPY (near to far) | 0.90 ... 1.25 | 70% ... 41% | 13% ... |
| Put/call open interest | no pattern | no pattern | no pattern |

**Through the day:** at 10:00, 10:30, 11:00, 12:00, 1:00, 2:00 and 3:30, of 15-22 facts each, one
held once (QQQ leading at noon, rho +0.08 with the close finishing beyond noon's price). Who bought
the same-day options by 10:00, 10:30 and 11:00 (the public's net delta, signed the morning's way;
its net gamma; the calls' share; the share bought) told nothing of the rest of the day: every rho
under 0.06, none past p 0.03. No pin (the pull toward the most open interest against the rest of
the day, rho -0.05, -0.03, -0.03 from noon, 2:00, 3:30: if anything away from it). The last half
hour: rho -0.02.

**Stocks and bonds:** with the 10-year up 5 basis points or more, stocks fell 69% and 63% of the
time (the halves) when stocks and yields had been moving apart, 41% and 52% when together.

**Conditions** (the day, how often up, the next 20 days, the day's size; 2020-2022 | 2023-2026):

| Condition | 2020-2026 | 2020-2022 | 2023-2026 |
|---|---|---|---|
| Every day | +0.06%, 54% up, 20d +1.1%, 1.06 | 52%, +0.7% | 55%, +1.5% |
| The day before a holiday | +0.21%, **68%**, size **0.71** (65) | 70%, 0.73 | 66%, 0.70 |
| Monthly expiry day | -0.13%, **44%** (79) | 43% | 46% |
| 5+ up days in a row | 56%, size **0.68** (73) | 0.74 | 0.65 |
| Within 1% of the year's high | 53%, size **0.93** (681) | 0.90 | 0.94 |
| A Fed decision day | 44%, size **1.34** (54) | 52%, 1.31 | 39%, 1.37 |
| VIX 30 or more | 53%, **20d +5.1%** (149) | +4.6% | +10.0% (15) |
| VIX3M under VIX | 54%, **20d +3.7%**, size 1.49 (119) | +3.5% | +4.1% |
| 5+ down days in a row | **74%** up, size 1.60 (19) | 69% (13) | 83% (6) |
| The month's first trading day | 63% (83) | 69% | 57% |
| A 2%+ rise the day before | 41% (56) | 32% (44) | 75% (12) |
| Monday | 61% (321) | 54% | 66% |

Steady: holidays' eves up and calm, expiry days weak, Fed days big, runs of up days and days near
the high calm, fear peaks followed by a good month (few episodes). The rest changed between the
halves.

## Where the research stands (2026-11-08)

Over the ThetaData years, as over the ten years and 1990-2015: what's on the owner's list tells
**how big** a day will be (the options' own price best of all, then dealer gamma, recent falls, the
VIX against realized swings, the pre-market), and nothing on it tells **which way** it will go,
before the open or during the day: not the news, the economy, the Fed, positioning, price
confirmation, breadth, volume, option flow or order flow. The handful of steady calendar odds
(holidays' eves, expiry days) are a few days a year each. A rule built from any of it can be
judged only on days still to come.

## More data for the ThetaData years (2026-11-08)

The owner: "let's keep searching for data based on all those screenshots I sent, from the years I
mentioned." Gathered by `factor_sources.py` into data/history/sources/ (out of the safe copy: it
can be fetched again), each used only from when it was public:

| Topic | Data | From | Used from |
|---|---|---|---|
| Corporate earnings | Every company's report each weekday: before the open or after the close, its market value, EPS and the forecast's (Nasdaq's earnings calendar) | 2019-10 | Last evening's and this morning's reports at the open; a day's schedule from its morning |
| Institutional flows | SPY's shares outstanding each day: shares created as money comes in, redeemed as it leaves (State Street) | 2006 | The day before's |
| Positioning | Asset managers', hedge funds' and dealers' E-mini S&P 500 futures (the CFTC's Traders in Financial Futures, weekly) | 2019 | The Monday after the Friday it's published |
| Geopolitics | The Geopolitical Risk index, its threats and its acts (Caldara and Iacoviello, daily) | 1985 | The day before's |
| Policy | The Economic Policy Uncertainty index (Baker, Bloom and Davis, daily) | 1985 | The day before's |
| Inflation expected | The Treasury's real (TIPS) 10-year yield, and the breakeven against the nominal one | 2019 | The day before's |
| The Fed | Every speech by a Fed official, its time and speaker (the Fed's own list) | 2017 | Known in advance (the Fed's calendar) |
| Sentiment around the clock | Bitcoin by the hour (Alpaca) | 2021 | Its last hour ended by 4:00 PM and by 9:00 AM |
| The largest stocks | The 40 largest holdings by the minute (Alpaca), now from 2019-12 (2022-11 before) | 2019-12 | The pre-market until 9:25; each checkpoint |

Not gathered: CNN's Fear & Greed index and AAII's sentiment survey refuse automated downloads
(left alone). The Treasury's auction results (TreasuryDirect, Fiscal Data) failed their security
certificate check from this computer after one good answer; not worked around. Breadth over 500
stocks before 2023 would need every stock's daily history first: left for later.

## What the new data says, 2020-2026 (2026-11-08)

1,684 days (2020-01-23 to 2026-11-06), 38 new facts known before the open, 304 tests: the bar for
one is p under 0.00016; each also in each half (2020-2022, 2023-2026). The earnings calendar's
reports mostly don't say whether they came before the open or after the close (98,724 of 99,090),
so each counts from the next session's open, when it was public either way (and a day's schedule
from its morning). One day of it (2026-02-19) Nasdaq's calendar served a maintenance page for, and
it's missing.

- **Which way: nothing held,** for the session, the next 5 or 20 days. Not the earnings (the share
  that beat their forecasts, the surprise weighted by company size, how many reported, a day's
  schedule), SPY's flows (1, 5, 20 days), the futures positioning of asset managers, hedge funds or
  dealers (and their change over 4 weeks), geopolitical risk (threats, acts, against its month),
  policy uncertainty, the Fed's speeches, real yields and expected inflation, Bitcoin overnight and
  over 24 hours, or the giants' pre-market move. Closest: expected inflation's level against the
  next 5 and 20 days (rho -0.13, -0.25, p 0.002 and 0.004, both halves): higher expected inflation, a
  weaker few weeks; past no bar.
- **How big: four held,** in both halves:
  - **The biggest pre-market move among the 10 largest stocks:** rho +0.15 with the day's size and
    -0.11 with a quiet day; +0.24 with the next week's swings. A giant's earnings or news morning
    is a bigger day.
  - **Expected inflation falling over the week:** -0.14 with the day's size, +0.13 with a quiet day
    (the risk-off weeks again).
  - **The giants' pre-market move down:** -0.13 with the next week's swings.
  - Weaker, past no bar: Bitcoin falling overnight (-0.09 with the size), the Fed's chair speaking
    that day (+0.07), fewer of the 40 up before the open (-0.08).
- **Told nothing at all:** earnings, SPY's flows, futures positioning, geopolitical risk, policy
  uncertainty. Even a heavy earnings day (by how many report) wasn't a bigger day.
- **The giants through the morning:** when they led SPY the morning's way (a narrow move), the close
  kept going a little more often (58% in the top fifth at 10:30 against 50% in the bottom; rho +0.05
  at 10:00, 10:30 and 11:00, p 0.02-0.06), but only in 2023-2026 (about 0 in 2020-2022) and past no
  bar. How many of the 40 moved SPY's way told nothing.

The answer is the one every study here has given: what's public before or during the day tells how
big it will be, never which way.

## Educated guesses: the plan (2026-11-08, written before it ran)

The owner: "we're not looking at a 100% certainty. We're just hoping the data can give us an
educated guess in the way SPY will move ... make the best educated guesses we can. That way we can
deploy the appropriate strategy." No single fact passed its bar for direction; many weak ones
together might still tilt the odds. `odds.py` asks two things, each walk-forward (every guess from a
model fitted only on the days before it):

1. **The guess itself.** On the 2020-2026 table, five chances, each from every fact known by then:
   the session up (at the open); the rest of the day up from 10:00, 10:30, 11:00, 12:00 and 2:00;
   and the day's type (a trend day, a quiet day) at the open. The model: logistic regression
   (C 0.1, facts standardized, gaps filled with the training days' median) on the 20 facts that
   ranked most with the outcome in the training days alone; refitted every 21 days; first guess
   after 500 days (from early 2022). Judged on its guesses: AUC, Brier skill against the training
   days' base rate, how often its 60%s and 40%s came true (calibration by fifths), and how often it
   was right when it leaned 5 points or more; each half of the guessed days. **An educated guess
   is one whose AUC's cautious end (one-sided 95%) is above 0.5 and whose two halves are both
   above 0.5.**
2. **The appropriate strategy.** From the real-price replay's day-by-day results (2023-2026, each
   strategy as it trades, `real_prices`), whether trading the trend-followers on days guessed
   likelier to trend and the credit spreads on days guessed quiet beats trading both every day and
   beats as many days picked at random, by day. Written in full below before it runs.

These days are all seen; anything that looks good here is a rule to watch on days to come, not a
proven edge.

**Part 2's rule, written before it ran:** two families of the real-price replay (each strategy at its
own exits, ThetaData's real bid and ask, every day 2023-01 to 2026-11): **the trend-followers** (the
11 of research/trend-followers-explore.json, chosen on 2023-2024 for winning on trend days) and
**the premium sellers** (afternoon-spread, breakeven-condor, calm-condor, daily-put-spread,
fade-spread, iron-butterfly, pin-butterfly, post-news-condor, vrp-condor: they win when SPY stays
put). Each morning, part 1's walk-forward chances of a trend day and a quiet day; a day is picked
for the followers when its trend chance is in the top third of the 250 guessed days before it, for
the sellers when its quiet chance is. Each family's day is the sum of its strategies' results. It
**helps** if the picked days' mean beats 95% of 10,000 picks of as many days at random from the
same span, by day; judged on 2025-2026 (after the followers were chosen) and shown for 2023-2024.

## Educated guesses: what came (2026-11-08)

`research/odds.json`. Guessed days: 2022-01 to 2026-11-06 (about 1,180), each from a model fitted on
the days before it only, out of 179 to 299 facts known by then.

| Guess | AUC (cautious end; halves) | Right | Right when leaning 5+ points | Its chances by fifth, and what came |
|---|---|---|---|---|
| Session up | 0.525 (0.497; 0.53, 0.51) | 53% | 53% (697 days) | 37%->49%, 48%->51%, 53%->56%, 58%->54%, 67%->54% |
| Rest of day up from 10:00 | 0.500 (0.472) | 51% | 51% | flat |
| ... from 10:30 | 0.510 (0.482) | 51% | 55% (743) | uneven |
| ... from 11:00 | 0.485 (0.457) | 50% | 49% | flat |
| ... from 12:00 | 0.520 (0.492) | 52% | 52% | uneven |
| ... from 2:00 | 0.506 (0.478) | 51% | 51% | flat |
| **A trend day** | **0.613 (0.576; 0.61, 0.61)** | | | 7%->9%, 12%->13%, 16%->20%, 21%->20%, 33%->25% |
| **A quiet day** | **0.754 (0.731; 0.73, 0.78)** | | | 20%->25%, 44%->46%, 62%->59%, 74%->73%, 88%->86% |

- **Which way: not an educated guess.** All of the facts together tilted the session to 53% right
  (its cautious end just under even), and its chances overreached: the days it gave 67% up were up
  54% of the time, the days it gave 37%, 49%. Through the day, 49-52%.
- **What kind of day: educated guesses, both,** and the quiet day's chances are honest ones: of the
  days it gave 88%, 86% were quiet; of those it gave 20%, 25%. The trend day's top fifth trended
  25% of the time against 9% in its bottom fifth.

**The appropriate strategy (Part 2):**

| Family on its guessed days | Picked days' mean | Every day's | Beats random picks | Helps |
|---|---|---|---|---|
| Trend-followers, 2025-2026 | -$61.67 (176 days) | -$54.90 | 45% | no |
| Trend-followers, 2023-2024 (they were chosen then) | -$13.28 (137) | -$58.84 | 93% | no |
| **Premium sellers, 2025-2026** | **-$16.65 (144)** | **-$29.32** | **99.3%** | **yes** |
| Premium sellers, 2023-2024 | -$10.79 (169) | -$15.54 | 91% | no |

- **Selling premium on the days guessed quiet loses about half as much** as selling it every day,
  in both spans (past the bar in 2025-2026), nearly all of it from the iron butterfly (-$3.46 on
  picked days against -$15.25 on the others in 2025-2026; -$0.19 against -$4.31 in 2023-2024) and
  the breakeven condor. **It still loses.** The guess picks the better days for it; it doesn't make
  it pay.
- **The trend guess doesn't pick the followers' days** on the days after they were chosen: its top
  third still trends only about a quarter of the time, and the followers lose on the other three.

**So for deploying a strategy:** the morning's quiet-day chance is the one guess worth acting on,
and only to keep premium selling to the days it's likeliest to work (and keep it off the rest).
Which way SPY goes stays a coin flip on everything gathered. A rule built on the quiet guess is
judged on days to come.

**More tries at direction (2026-11-08, written before they ran):** three variants of the model,
each on the session up and on the next 5 days up (from the open), six tries in all, so each must
clear an AUC cautious end at 1 in 20 divided by six, one-sided (2.39 standard errors), and both
halves above 0.5: gradient-boosted trees (depth 3, 200 rounds at 0.05, on the same 20 facts chosen
in each training window); the logistic one shrunk ten times harder (C 0.01) on its 10 best facts;
and the two first ones' chances averaged.

**The six tries (2026-11-08):** none an educated guess.

| Try | AUC (raised cautious end; halves) | Right | Brier skill |
|---|---|---|---|
| Session up, trees | 0.518 (0.478; 0.536, 0.489) | 51% | -0.064 |
| Session up, shrunk | 0.525 (0.485; 0.535, 0.509) | 53% | -0.006 |
| Session up, average | 0.525 (0.484; 0.536, 0.499) | 52% | -0.027 |
| Next 5 days up, trees | 0.540 (0.499; 0.572, 0.501) | 57% | -0.068 |
| Next 5 days up, shrunk | 0.522 (0.481; 0.589, 0.449) | 57% | -0.011 |
| Next 5 days up, average | 0.539 (0.499; 0.581, 0.494) | 57% | -0.038 |

The next 5 days came closest (AUC 0.54), all of it from 2022-2024; 2024-2026 was even. Every try's
chances did worse than the plain share of up days (Brier skill below nothing), and 57% "right" is
the share of up weeks (59%).

**The bad week, on 2020-2026:** after the worst fifth of weeks the next 5 days gained +0.43%
(+0.24% after any), up 59% of the time as after any week; the next session was up 55% (54%). The
lean is in how far the bounces go, not how often they come, and in 2020-2022 the worst tenth's
next 5 days were +0.16%.

**Where the guesses stand:** for direction, every fact gathered and three kinds of model give a
coin flip, at the session and over the next week; for the kind of day, the quiet-day chance is
honest and strong and the trend-day chance real but weaker. The strategy to deploy is chosen by
the second, not the first.
