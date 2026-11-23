# Sitting out a day

Asked on 2026-11-23, after a day the bot lost $7,728 on paper. The owner asked for "patterns that
can help us determine if a day is not worth trading ... red flags from the past", so the bot could
sit such days out. Code: `src/spy0dte/sit_out.py`, with the scratch measurements described here.

## The day that started it

Monday, November 23, 2026. S&P futures were up 3.7% overnight, and SPY was up 4.7% in the
pre-market. It opened at $724.38, 4.9% above Friday's close of $690.44. That gap was bigger than on
99.8% of the 2,736 trading days since 2016. SPY fell to $713.54 by 9:41, rose to $727.98 by 10:32,
and spent the rest of the day between them. It crossed VWAP 23 times and finished near $722.

From 9:45 to 3:45 its range was 1.59%, 1.5 times the usual, but it got only +0.89% further.
*Straightness* is SPY's net move over the distance it travelled minute by minute: 1 is a
straight line, near 0 is back and forth. Today's was 0.051, about the middle of all days.

The 64 strategies that traded lost $7,728 together. 54 lost and 10 made money.

The forecasts weren't wrong:
- At 9:12 the morning forecast leaned choppy (quiet 35%, choppy 41%, trend 25%), with a range 1.28
  times the usual.
- At 9:45 the big-day flag said big (91%).

## What the days since 2016 say (described, not a rule)

**A big gap doesn't make a choppy day.** SPY's minute candles since 2016 show no link between the
gap's size and the session's straightness. Their rank correlation is 0.06, with bigger gaps if
anything a little straighter. The strategies did better than usual after big gaps, not worse:

| Opening gap, either way | Days | Median straightness | Range after 9:45 vs usual | Strategies' average day (2023 on) | Green |
|---|---|---|---|---|---|
| Under 0.5% | 1,942 | 0.047 | 0.95 | −$341 (696 days) | 35% |
| 0.5 to 1% | 544 | 0.049 | 1.02 | −$40 (196) | 33% |
| 1 to 2% | 201 | 0.048 | 1.12 | +$532 (60) | 38% |
| 2% or more | 49 | 0.053 | 1.80 | +$3,539 (11) | 45% |

The strategies' figures are all 116 replayable strategies, as they trade now, at real option
prices (once_a_day.py's replay), added up by day.

**Straightness decides the bot's day:**

| Days since 2023, by straightness from 9:45 to 3:45 | Days | Strategies' average day | Green |
|---|---|---|---|
| Choppiest fifth (under 0.019) | 192 | −$4,592 | 1% |
| Second | 175 | −$4,162 | 1% |
| Middle (today) | 187 | −$2,508 | 13% |
| Fourth | 201 | +$1,027 | 61% |
| Straightest fifth (over 0.092) | 208 | +$8,166 | 91% |

**A "choppy" forecast is no red flag.** day_types.py's walk-forward forecasts cover 355 days of
2023-2024. On the days the morning forecast gave choppy 40% or more, as it did today, the strategies
made +$874 a day, against −$322 on the rest. The model's "choppy" means a big day without a trend,
and big days sometimes pay.

**The lead: little chance of a trend.** On the days its 10:30 forecast gave a trend the lowest
fifth of chances, the strategies averaged −$1,384, against +$201 on the rest. Sitting those days
out saved more than sitting out as many random days (p 0.010). Twelve versions were looked at:
four rules at three times of the morning.

That look used three things a live rule can't:
- a cutoff set from all the days at once;
- facts the bot doesn't get live (ThetaData's option chain, among others);
- the whole day's trades, including those before 10:30.

## The rule

Fixed in `sit_out.py` before it was run on any day:

- **The chance.** At 10:30, the chance of a trend day comes from the facts the bot can get live
  by then: day_types' 10:30 facts, less `LIVE_EXCLUDED`. Each day's chance is forecast walk-forward
  by a model fitted on the days before only. It's refitted every 21 days, with its 8 strongest
  facts chosen on the training days alone.
- **The flag.** A day is flagged when its chance is below the lowest fifth of the 250 forecasts
  before it (at least 60).
- **The action.** On a flagged day, no new entries from 10:46. By then every 10:30 fact is in
  hand, even from a source that runs 15 minutes late. Trades already open stay open.
- **How it's judged.** It counts the money saved by leaving out the flagged days' trades opened
  from 10:46 on. That's set against leaving out the same trades on as many days picked at random
  (10,000 draws), because while the average trade loses, any skipping saves something.
- **The exploring years.** 2023-2024, as often as needed.
- **The check.** Once, on 2025 to 2026-11-13. It would pass at p below 0.05 / 18, with more saved
  than chance in each of 2025 and 2026. The bar allows for every version looked at on these days
  and for the two day-type checks already run on them.

## Explored (2026-11-23)

The live forecasts start once a model has 120 days to learn from and the cutoff has 60 forecasts
behind it. That gives 295 exploring days, from 2023-10-24 to 2024-12-31. The rule is the first row.
The others came after it, to see what made the lead weaker:

| Facts | Cutoff | Trades left out | Days flagged | Saved | As many random days | p |
|---|---|---|---|---|---|---|
| Live by 10:30 (the rule) | from the days before | from 10:46 | 67 | $44,152 | $13,722 | 0.096 |
| All research facts | from the days before | from 10:46 | 85 | $49,834 | $16,946 | 0.098 |
| Live by 10:30 | from the days before | the whole day | 67 | $69,157 | $11,586 | 0.065 |
| All research facts | from the days before | the whole day | 85 | $86,078 | $13,328 | 0.040 |
| All research facts | from these same days | the whole day | 59 | $70,368 | $9,847 | 0.048 |

On the rule's 67 flagged days, the trades from 10:46 lost $659 a day, against $70 a day otherwise.
Both years saved more than chance: 2023 (10 days flagged) $11,257 against $1,404, and 2024 (57)
$32,896 against $12,865.

On the same 295 days, even the first look's version is only at the edge of luck (p 0.048). The
rule the bot could run is further off (p 0.096). Most of that is because a decision at 10:30 can
only skip what comes after it.

## The verdict: not checked

The rule isn't ahead of chance even on the years it was found on. Checking 2025-2026 could only
spend those days, so the check wasn't run. They stay unspent for this rule, as for every study
here whose explore found no finalist.

This step wasn't written down before the explore ran. It can only keep days unspent; it can never
pass a rule.

## What stays

- **What's being tested forward.** Sitting out days the 9:45 flag calls quiet is the forward test
  in docs/BIG-DAYS.md. It's judged once, at 40 quiet-flagged days. As of today it had 9 days and
  none flagged quiet, since the market has been busy.
- **What can't be told yet.** Whether a big day will run or chop hasn't been told by anything
  tried: day_types.py, surprise_days.py, odds.py, and now this. Those years are spent for these
  facts.
- **What a new red flag needs.** It's judged on days to come, written down first.
