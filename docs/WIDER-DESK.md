# The wider desk

The owner, 2026-12-22: "give the shares and swing rules more room to prove themselves", after the
answer that the same-day bot has no edge of its own and that the slow rules held for days are where
a real chance might still be.

This is the plan, written before any of its days. The code is `src/spy0dte/wider_desk.py`: its
part that fetches the funds' prices was drafted first, to count how often the rules trade (trades
and weeks only), and the rest after. It only measures: nothing trades. It was made stricter the
same evening, before its first day, after the research auditor's review (at the end).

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
  decades; these three weren't among the thirty, so the decades never tested them.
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
- **The other three:** their 3:55 PM price and close each day from Alpaca: the years since 2016
  from five-minute candles, each evening's day from one-minute candles (`fetch_market`). A day is
  kept only once its closing candle is in and the close is 16 minutes past (Alpaca's free minutes
  come 15 minutes late).
- **Checked against the bot's own recording**, so a source stamped a minute off can't let a rule
  peek:
  - Each evening's day, if the bot recorded it, must agree with the recording better minute for
    minute than shifted a minute either way, as the minute history checks Alpaca's SPY
    (`history.lined_up`). All three funds passed on every trading day from 12/8 to 12/22.
  - The years: on the days both have, their 3:55 PM prices must agree within two cents on at least
    80% of them. From 2026-09-30 to 12-22 they agreed on 89% to 100%; shifted a minute (9/30 to
    11/06), on 4% to 26%.
  - Closes aren't checked: the bot's recording misses the 4:00 closing auction (QQQ's close was 68
    cents apart on 9/30), and Alpaca's includes it.
  - A fund whose new days are refused keeps its days so far, and the evening run says so as a
    problem. Its rules trade those days once they're added (the record is rebuilt from the prices
    each evening), and the judgment waits, since the desk's prices reach only the last day every
    fund has.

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
  counts against a buy held over it, and against chance's holds over it alike. A short would owe
  the dividend, so leaving it out flatters `breakout-20`'s shorts a little; it's judged by nothing.
- **The fill** is the 3:55 PM price itself, a cent worse, as on the shares desk, not the next
  minute's first trade. Over trades held for days the difference is small.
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

- **A bet:** the family's trades that were open on the same days (one bought before another was
  sold), or bought in the same week (Monday to Friday), in any fund and by any rule, count as one
  bet, their results against chance averaged. Several rules and funds buying the same fall, and a
  fall's trades held over several weeks, are one bet, not several.
- **When:** the first evening the family has 120 bets, or the first evening its prices reach
  2030-12-20, whichever comes first.
- **It passes only if all three hold:**
  1. the cautious end (one-sided, at 1 − 0.05/3, about 98.3%) of the average bet against chance is
     above zero. Each family gets a third of 0.05, as if this desk's two judgments and the shares
     desk's shared it. The shares desk keeps its own full 0.05 (its rule was fixed first), so
     across all three the chance of a false pass is up to about 0.083;
  2. its trades made money in total, after costs;
  3. the first half of its trades and the second half (by the day bought) each made money.
- **Too few:** on 2030-12-20 with fewer than 40 bets, the verdict is "too few to tell".
- **Only the families are judged.** Each rule and each market is described the same way beside them,
  and judged by nothing.
- **Not two confirmations:** from 12/23 the dips' SPY trades are the shares desk's own trades (the
  same code on the same prices). If both pass, that is one finding seen twice, not two.
- **A damaged verdict file** stops the evening step with an error rather than being read as no
  verdict, so no family is judged twice.
- **The owner is told** that evening ("SPY bot: the wider desk"). Each family's verdict is kept
  (data/history/wider-desk-verdict.json) and never judged again.
- **Passing trades nothing:** what comes next is the owner's call. Not passing means the edge is too
  small to tell from luck on these days.

## The swing desk, priced when sold

From 2026-12-23, at the minute the rules decide (3:55 PM, or 12:55 on a half day), the service asks
tastytrade for the bid and ask of every option the swing desk holds and keeps them
(data/swing/held/DAY.csv, read only: it never sends an order):
- **Stamped when they come,** after the request returns, and not kept if that's past 3:55:59 PM.
- **Used only to sell by,** and only for an option the recorder kept no quote of that day: never to
  choose an option to buy, and never in the swing research's calibration of option prices.
- **Checked:** where both kept a quote of the same option, the evening run says how far apart they
  were.

Nothing else about the swing desk changes. The three trades already unpriced stay so: nothing
recorded their prices.

## Described beside it

- Each family and each rule in each market: trades, money made, against chance.
- The same $10,000 held in each market from the record's first day.
- The shares desk and the swing desk, as they are.

## What it can't tell

- **It's slow.** Counted on 2017-2026 across the four funds (trades, weeks and bets only, not their
  results):

  | Family | Trades a year | Weeks a year | Bets a year | SPY alone |
  |---|---|---|---|---|
  | The dips | about 290 | about 36 | about 12.5 | 73 trades in 25 weeks |
  | The calendar | about 130 | about 29 | about 26 | 33 trades in 29 weeks |
  | `breakout-20` | about 40 | about 23 | (not judged) | 10 trades in 10 weeks |

  Neither family reaches 120 bets before 2030-12-20: by then the dips have about 50 and the
  calendar about 105. The other three funds add about 11 weeks a year in which SPY's dip rules
  don't buy, but a fall's trades are held for days and overlap, so the dips' bets are few.
- **It has little power, and the likely verdict is "unclear".** The decades put six of the dip
  rules' edges at 0.12% (bad-week) to 0.97% (percent-b) a trade beyond chance, about 0.3% weighted
  by their trades (docs/SWING-IDEAS.md). A bet moves about 2% to 3% either way, likely more, since
  the dips buy in rough weeks. With about 50 bets at this bar, the dips' average bet has to come out
  about 0.6% to 0.9% ahead to pass, and passing even half the time needs a true edge that big. The
  calendar's 105 bets, held a day to a week and moving about 1.5% to 2%, need about 0.3% to 0.4%. An edge of the decades' size, even a real
  one, will most likely read as "unclear", as on the shares desk.
- **The four markets move together** (IWM least), so they add trades more than they add
  independent evidence. A bet averages them, which steadies it a little.
- It tests the patterns with $10,000 of shares a rule, nothing about leverage, options or more
  money.

## Made stricter before its first day

On 2026-12-22, after the research auditor's review of this plan and its code, and before any of its
days, these changed. Each makes the test stricter or its record cleaner; none loosens it.
- **A bet:** first, the trades bought in the same week. Now also every trade open on the same days,
  since a fall's trades held over several weeks would have counted as several bets, which makes
  the cautious end too generous. Counted this way the dips have about 12.5 bets a year, not 36.
- **The check against the bot's own recording:** first, each evening's days with the last 30 kept,
  by the 3:55 PM price, so a source gone a minute off could have let in about six days before it
  was refused. Now each evening's day is checked on its own, minute by minute.
- **A day's close:** a day is kept only once its closing candle is in.
- **The swing desk's held quotes:** first, the later of the two files' quotes was used. Now the
  recorder's comes first; the desk's own only sell an option the recorder no longer kept, are
  stamped once they've come, and never enter a buy or the calibration.
- **A damaged verdict file** now stops the step instead of reading as no verdict.
- **The wording** of the bar, the power, dividends on shorts, the fill and the calendar rules' past,
  as above.
