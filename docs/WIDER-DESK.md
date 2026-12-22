# The wider desk

The owner, 2026-12-22: "give the shares and swing rules more room to prove themselves", after the
answer that the same-day bot has no edge of its own and that the slow rules held for days are where
a real chance might still be.

This is the plan, written before any of its days, and before its code. The code is
`src/spy0dte/wider_desk.py`. It only measures: nothing trades.

## Why

The shares desk (docs/SHARES-DESK.md) and the swing desk (swing.py) are the forward tests of the
one pattern the research found holding up over decades: the S&P 500 bouncing after a fall. Its own
plan says the shares desk has little room to show it:

- It's judged at its 100th trade, about 35 weekly bets, in about a year and a half. The decades put
  the edge at a few tenths of a percent a trade, and a trade held a few days moves about 2.5% either
  way. So the likely verdict there is "unclear", whether or not the edge is real.
- Its nine rules trade SPY only.
- The swing desk's other four rules (turn-of-month, pre-holiday, opex-week, breakout-20) are kept
  only as month-out options, whose spread and time decay hide a small edge, and nothing judges them.
- The swing desk loses its price whenever SPY moves far from where its option was bought: the
  recorder keeps the strikes near SPY each day, so an option left far behind isn't recorded on the
  day it's sold. Three of its trades went unpriced that way (sold 11/20, 11/23 and 12/21, after SPY
  moved 2.4% to 8.6%). Those are the big moves, so its record without them is biased.

Both desks stay exactly as they are: their rules, records and judgment don't change. This is a
second forward test beside them, with more rules, more markets and more time, and a fix for the
swing desk's missing prices.

## The rules

Thirteen, each exactly as already coded, none changed or tuned, in two families judged apart and
one rule described:

- **The dips** (judged): the shares desk's nine, `rsi2-dip`, `double-7s`, `fear-spike`,
  `percent-b`, `rsi-25-75`, `cumulative-rsi`, `multiple-days-down`, `turnaround-tuesday` and
  `bad-week`.
- **The calendar** (judged): the swing desk's `turn-of-month` (McConnell & Xu), `pre-holiday`
  (Ariel) and `opex-week` (Stivers & Sun), which buy on dates fixed in advance. Most of the
  thirty's calendar rules (the seasons, the Fed's calendar) didn't beat owning SPY over the
  decades; these three weren't among them.
- **`breakout-20`** (described, judged by nothing): the swing desk's trend rule, which buys a close
  above the last 20 days' and sells short a close below them. Trend rules were behind chance over
  the decades (docs/SWING-IDEAS.md), so judging it would spend the bar on a rule the evidence
  already doubts. It's kept so every swing rule has a record in shares.

## The markets

Four: SPY, QQQ (the Nasdaq 100), IWM (the Russell 2000's smaller companies) and DIA (the Dow), the
US index funds the bot records by the minute (data/context/). Each rule trades each market with its
own $10,000. `fear-spike` reads VIX for every market. The calendar rules buy the same days in all
four.

The prices:

- **SPY:** its minute history, as both desks read it (`swing.days`).
- **The other three:** their 3:55 PM price and close each day from Alpaca's five-minute candles
  since 2016, fetched each evening (`fetch_market`).
- **Checked against the bot's own recording:** a market's new days are refused unless, on the days
  the bot also recorded, their 3:55 PM prices agree within two cents on at least 80% of them. On
  2026-09-30 to 11-06 they agreed on 88% to 100% of days; shifted a minute, on 4% to 26%. Only the
  3:55 price is checked: the bot's recording misses the 4:00 closing auction (QQQ's close was 68
  cents apart on 9/30), and Alpaca's includes it.

## How a trade is booked

As on the shares desk:

- **The decision:** each rule decides at 3:55 PM (12:55 on a half day) from what's known then: the
  closes before, and the 3:55 price standing for the day's close (VIX only up to the day before's
  close).
- **A buy:** whole shares of $10,000, bought a cent above the 3:55 PM price and sold a cent below
  it at 3:55 PM the day the rule lets go, less the SEC's and FINRA's fees on the sale (tastytrade
  charges no commission on shares).
- **A short** (`breakout-20` only): sold a cent below and bought back a cent above, with the same
  fees on the short sale. Borrowing these funds for a few days is left out: it costs about a
  hundredth of a percent.
- **Dividends** are left out, as on the shares desk. A fund's drop on the day it goes ex-dividend
  counts against a trade held over it, and against chance's holds over it alike.
- **One position at a time** for each rule in each market, and a rule that sells doesn't buy again
  that day.
- **From Wednesday 2026-12-23:** a trade counts only if its rule bought on or after that day. A
  position opened before then is followed to its end, so the rule's next trade comes when it would
  have, but it isn't counted.
- **An open trade** is valued at the latest 3:55 PM price, less a cent and the fees.

## Against chance

Each trade is set against the same $10,000 in the same market bought (or sold short) at 3:55 PM on
every day of the record and held as many days, with the same costs. The funds rise most years, so
anything that buys looks good; what counts is what a rule adds to holding as long.

## The judgment, once for each family

- **A bet:** the family's trades bought in the same week (Monday to Friday), in any market and by
  any rule, count as one bet, their results against chance averaged. Several rules and markets
  buying the same fall are one bet, not several.
- **When:** the first evening the family has 120 weekly bets, or the first evening its prices reach
  2030-12-20, whichever comes first.
- **It passes only if all three hold:**
  1. the cautious end (one-sided, at 1 − 0.05/3, about 98.3%) of the average bet against chance is
     above zero. The bar allows for three judgments of these ideas: the shares desk's and these two;
  2. its trades made money in total, after costs;
  3. the first half of its trades and the second half (by the day bought) each made money.
- **Too few:** on 2030-12-20 with fewer than 40 bets, the verdict is "too few to tell".
- **Only the families are judged.** Each rule and each market is described the same way beside them,
  and judged by nothing.
- **The owner is told** that evening ("SPY bot: the wider desk"). Each family's verdict is kept
  (data/history/wider-desk-verdict.json) and never judged again.
- **Passing trades nothing:** what comes next is the owner's call. Not passing means the edge is too
  small to tell from luck on these days.

## The swing desk, priced when sold

From 2026-12-23, at the minute the rules decide (3:55 PM, or 12:55 on a half day), the service asks
tastytrade for the bid and ask of every option the swing desk holds and keeps them
(data/swing/held/DAY.csv, read only: it never sends an order). The swing desk prices a trade from
the recorder's file, or from these when the recorder no longer keeps its option. Nothing else about
the swing desk changes. The three trades already unpriced stay so: nothing recorded their prices.

## Described beside it

- Each family and each rule in each market: trades, money made, against chance.
- The same $10,000 held in each market from the record's first day.
- The shares desk and the swing desk, as they are.

## What it can't tell

- **It's slow.** Counted on 2017-2026 across the four markets (trades and weeks only, not their
  results):

  | Family | Trades a year | Weeks a year | SPY alone |
  |---|---|---|---|
  | The dips | about 290 | about 36 | 73 trades in 25 weeks |
  | The calendar | about 130 | about 29 | 33 trades in 29 weeks |
  | `breakout-20` | about 40 | about 23 | 10 trades in 10 weeks |

  So the dips reach 120 weekly bets in about three and a third years (spring 2030), and the
  calendar has about 116 by 2030-12-20. The other three markets add about 11 weeks a year in which
  SPY's dip rules don't buy.
- **It has little power.** The decades put the dip rules' edge at about 0.2% to 1% a trade beyond
  chance (docs/SWING-IDEAS.md), and a few days' hold moves about 2% to 2.5% either way. At 120
  weekly bets and this bar, the cautious end clears zero only if the edge is about 0.4% to 0.5% a
  trade or more. A smaller edge, even a real one, will read as "unclear".
- **The four markets move together** (IWM least), so they add trades more than they add
  independent evidence. A bet averages them, which steadies it a little.
- It tests the patterns with $10,000 of shares a rule, nothing about leverage, options or more
  money.
