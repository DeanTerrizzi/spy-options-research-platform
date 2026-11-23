# Trend days: which strategies win on them

The owner's question (2026-11-08): "On trending days, do any of these strategies make money?"
Then: "keep these winning strategies in mind for trending days." This is the record of that
answer, to come back to.

## What a trend day is here

Written down on 2026-11-08 before any day was sorted by it:

- SPY's regular session, 9:30 AM to 4:00 PM, from its minute candles.
- **Up trend day:** it opens in the bottom quarter of the day's range (high to low) and
  closes in the top quarter. **Down trend day:** the other way round.
- The day's range is at least the average range of the 14 trading days before, so a small
  drift doesn't count.

This is known only at the close. It sorts days after the fact; it can't be traded as it is.

## What was sorted

The real-price results already kept by the morning-window test
(`data/morning/first/DAY.json`, "all"). Those are 86 option-buying strategies run through the
bot's own engine, fills and fees, at ThetaData's real bid and ask by the minute. The days run
from 2023-01-03 to 2026-11-04, and every strategy was set to 2:1 (stop 1R, target 2R, or the
close). Each strategy was judged on the trend days by day, with the bar raised for trying 86
at once (Bonferroni), and both halves of the days by date had to agree.

## What happened by kind of day

| Kind of day | Days | All strategies together, a day | A trade |
|---|---|---|---|
| Up trend | 79 | +$1,164 | +$5.78 |
| Down trend | 80 | +$1,152 | +$5.62 |
| Wide range, not a trend | 235 | +$72 | +$0.35 |
| Narrow range | 548 | −$1,430 | −$7.24 |

That's 159 trend days of 942, about 3 or 4 a month. On them 63 of the 86 strategies made
money. Added up over every strategy they made +$184,000 on trend days and lost $767,000 on
the rest.

## The trend-day winners (beyond luck, both halves)

| Strategy | Trades | On trend days | A trend day | Up days | Down days | All other days |
|---|---|---|---|---|---|---|
| donchian-breakout | 252 | +$12,489 | +$78.55 | +$6,487 | +$6,001 | −$15,477 |
| hull-turn | 760 | +$10,242 | +$64.41 | +$4,652 | +$5,590 | −$21,992 |
| supertrend | 107 | +$9,701 | +$61.01 | +$4,032 | +$5,669 | −$9,047 |
| elder-impulse | 858 | +$8,416 | +$52.93 | +$3,519 | +$4,897 | −$20,325 |
| obv-breakout | 512 | +$8,398 | +$52.82 | +$3,578 | +$4,820 | −$15,828 |
| noise-area | 317 | +$7,884 | +$49.58 | +$4,597 | +$3,287 | −$10,615 |
| cci-breakout | 745 | +$6,964 | +$43.80 | +$2,694 | +$4,271 | −$18,491 |
| combo-stoch-vwap-ema | 743 | +$6,775 | +$42.61 | +$3,562 | +$3,212 | −$20,867 |
| triple-screen | 885 | +$6,398 | +$40.24 | +$2,260 | +$4,137 | −$13,357 |
| combo-structure-vwap-volume | 606 | +$6,149 | +$38.67 | +$3,117 | +$3,032 | −$14,622 |
| cmf-trend | 710 | +$6,141 | +$38.62 | +$2,790 | +$3,351 | −$16,847 |
| ema-ribbon | 803 | +$5,835 | +$36.70 | +$3,097 | +$2,739 | −$17,597 |
| ema-clouds | 208 | +$5,570 | +$35.03 | +$2,529 | +$3,041 | −$5,633 |
| prev-day-breakout | 94 | +$5,452 | +$34.29 | +$2,373 | +$3,079 | −$8,771 |
| macd-momentum | 453 | +$5,340 | +$33.59 | +$3,127 | +$2,213 | −$18,105 |
| keltner-breakout | 450 | +$5,166 | +$32.49 | +$2,485 | +$2,681 | −$6,714 |
| psar-flip | 237 | +$4,632 | +$29.13 | +$1,476 | +$3,156 | −$8,328 |
| orb-30 | 92 | +$4,624 | +$29.08 | +$1,564 | +$3,059 | −$8,797 |
| orb-30-day | 92 | +$4,624 | +$29.08 | +$1,564 | +$3,059 | −$8,797 |
| trend-day-rider | 42 | +$4,624 | +$29.08 | +$2,619 | +$2,005 | −$5,989 |
| aroon-trend | 375 | +$4,416 | +$27.77 | +$2,249 | +$2,167 | −$13,200 |
| vortex-cross | 475 | +$4,263 | +$26.81 | +$1,744 | +$2,519 | −$14,586 |
| heikin-ashi | 91 | +$3,968 | +$24.96 | +$1,721 | +$2,247 | −$5,061 |
| volume-spike | 152 | +$2,069 | +$13.01 | +$954 | +$1,116 | −$3,743 |

Nearly all of them buy a breakout or follow the trend, and they win on up and down trend days
alike. The ones that bet on a turn lost even on trend days: fisher-turn −$8,368, mfi-reversal
−$7,296, vwap-fade −$6,224, bollinger-reversion −$5,653.

## What it means, and what it doesn't

- **Every one of these lost more on the other days than it made on trend days.** Only
  turn-of-month-dip made money on both kinds of day, on 23 trades, which proves nothing.
- **The list depends on knowing the day at the close.** It's a list to use once trend days
  can be told early, not a way to trade now.
- **Telling them early hasn't worked yet.** The morning-window test's rule
  (docs/MORNING-WINDOW.md) decides at 11:00 from the morning's move and VWAP. It caught only 44
  of these 159 trend days, and flagged 66 days that weren't. Its trend-day trades after 11 lost
  about $4.56 each.
- **Next, if the owner wants it:** a rule fixed before it's run that spots a trend day early
  enough, with only these strategies trading on the days it flags. It would be judged as The
  One judges an idea, and against skipping as many days at random.
