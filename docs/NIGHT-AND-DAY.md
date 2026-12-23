# Night and day: many stocks, two crowds

The owner, 2026-12-22: "let's do some extensive research on this bot and see how we can improve it
and possibly find an edge."

This is the plan, written and committed before anything in it was computed. The code is
`src/spy0dte/night_and_day.py`. It only measures: nothing here trades.

## Why this

The bot's 116 strategies are one bet: does SPY move far today? A day has one answer, so 116 strategies
learn no more from it than one does. A rule that holds a hundred stocks a night makes a hundred small
bets, and a real edge shows itself (or its absence) far sooner.

The rule is a published one with a reason behind it. Some people trade at the open (much of it retail
orders that gathered overnight), others near the close (big funds). If a stock's fans keep buying at the
open, its price is pushed up there morning after morning, and slides back during the day.

**The source:** Lou, Polk and Skouras, "A tug of war: Overnight versus intraday expected returns"
(Journal of Financial Economics, 2019), on every US stock but the smallest from 1993 to 2013. At each
month's end they rank stocks by the month's overnight returns (close to open). Over the next month the
top tenth beat the bottom tenth by 3.47% in the nights, and lost to it by 3.24% in the days. Ranked by the
month's daytime returns, the top tenth won by 2.19% in the days and lost by 1.81% in the nights.

**What's known since:** a 2024 study of S&P 500 stocks (Haghani, Ragulin and Dewey, "Night Moves") finds
it goes on, puts it down to retail buying, and says costs would eat most of it for typical investors. Most
published stock patterns earn about nothing after costs once they're known.

## The rules, as published

At each month's last session, among the stocks below, by the month just ended:

| Rule | Ranked by the month's | Held the next month | Bought | Sold short |
| --- | --- | --- | --- | --- |
| `night after nights` | overnight returns | every night | the top tenth | the bottom tenth |
| `day after nights` | overnight returns | every day | the bottom tenth | the top tenth |
| `night after days` | daytime returns | every night | the bottom tenth | the top tenth |
| `day after days` | daytime returns | every day | the top tenth | the bottom tenth |

- **The stocks:** the 1,000 most traded US stocks (the month's middle day by dollars traded), closing
  at $5 or more, traded on at least 15 of the month's sessions. No funds. The paper takes about twice as
  many; these are the ones a small account can trade cheaply.
- **Each side** is 100 stocks, the same dollars in each, set back to equal every time it's opened.
- **A month's overnight return** is its daily overnight returns multiplied together: the day's change
  from close to close (splits and dividends allowed for) with the day's own open-to-close change taken
  out, as the paper does it. The open and close are the daily candle's.

## The list of stocks

Alpaca's list of companies, which this project's two stock studies used, turns out to leave out most
companies that have since merged or failed: 27 of 35 checked by name, Twitter and Silicon Valley Bank
among them. A test on survivors looks better than life did. So the stocks here are Alpaca's list **and
every symbol the news of the time was tagged with** (data/history/news-stocks), which names all 27.
Alpaca still has their prices.

## Prices and costs

- **Every trade is at a real auction price:** the closing auction of the stock's own exchange in the
  evening, its opening auction in the morning (Alpaca keeps both, by exchange, with their sizes). Everyone
  in an auction gets the same one price, so there's no spread to pay, and an order this small doesn't
  move it. The ranking uses nothing from the month it's traded in.
- **A stock with no auction print** that day is traded at the daily candle's open or close.
- **Costs:** a hundredth of a percent of the money on every purchase and every sale (about what a
  broker charges for auction orders), the SEC's and FINRA's fees on every sale, and 3% a year for
  borrowing what's held short overnight.
- **Beside it, not judged:** crossing the spread instead. The scanner's own quotes of 1,300 stocks since
  2026-11-16 put half the spread at 2 to 3 hundredths of a percent near the close and 10 to 36 at 9:31.

## The test

- **Explore: 2023 and 2024.** A rule goes on if its average day after costs is above zero at one-sided
  0.05 / 4 and both years made money.
- **Check, once: 2020 to 2022 and 2025 to 2026-12-22**, never looked at for this. A rule passes if its
  average day after costs is above zero at one-sided 0.05 divided by however many got there, and each of
  the two stretches made money.
- **Described beside it:** before costs; each year; the bought side alone against SPY over the same
  hours (for an account that can't sell short); the 20 strongest names a side; and the worst fall.

`check` refuses to run twice and keeps what it found in data/research/night-and-day/check.json. A
changed rule is a new idea, judged on days to come.

## What's known going in

- Buying at the close and selling at the open every day means two trades a stock a day. If the edge
  before costs is under about 5 hundredths of a percent a night, there's nothing left after them.
- 2023 to 2026-11-13 were already used for these stocks' own news (docs/STOCK-NEWS.md). Nothing was
  ever computed there about nights against days.
- The bot trades SPY options. If a rule passes, the next step is a paper record on days to come, in
  shares, not money.

## Settled while building it, before any result (2026-12-22)

- **2,241 stocks** were among the 1,000 most traded of some month since December 2019; 279 of them are
  on no list of Alpaca's any more. A company that changed its symbol is there once, under its last one.
- **78 times a stock's prices ended for good** in a month it could be held. All were read by name: three
  were failed banks (Silicon Valley Bank, Signature, First Republic), counted as a total loss from their
  last close; the rest merged or changed symbols, and count as sold at their last close.
- **SPY's dividends** are counted in its nights, as the stocks' are in theirs.
- **Crossing the spread** (described only) is priced by how much the stock trades a day: half the
  spread near the close and at 9:31 is 1.7 and 10.4 hundredths of a percent over $500 million, 2.5 and
  22.4 over $100 million, 2.9 and 36.2 over $30 million, 4.4 and 68 under it.
- Only the judged result of a rule carries a verdict, and nothing can be fetched or explored again once
  the check has run.
