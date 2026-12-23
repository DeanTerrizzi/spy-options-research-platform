# What the broker charges

The owner, 2026-12-22: "let's do some extensive research on this bot and see how we can improve it
and possibly find an edge."

This one isn't a test of a rule. It's arithmetic on trades already replayed (docs/ONCE-A-DAY.md's days) and
brokers' own price lists, read on 2026-12-23. Nothing about the bot changes with it.

**In short:** tastytrade's fees come to $1.24 a round trip. At the exits the strategies were built with, that's
about half of what the average replayed trade loses ($2.60). At the exits the bot trades now it's all of it
($0.98), but those exits were chosen partly from these same days, which flatters them. At a broker that charges
no commission, the same trades would have lost $1.44 each, or about broken even. **Neither is an edge.** It's the
largest saving found here, if that broker fills orders as well.

*(Reworded on 2026-12-23, the day it was written, after the auditor's look. It first gave only the exits traded
now, and called the fee the whole of the loss.)*

## The numbers

From January 2023 to November 13, 2026, the 105 strategies that buy options were replayed at one contract a trade,
buying at the ask and selling at the bid. They made 233,804 trades at their own exits, and 153,368 at the exits
traded now, which hold longer. The average trade, after all fees:

| Broker | Commission on SPY options | A round trip, all fees | At their own exits | At the exits traded now |
| --- | --- | --- | --- | --- |
| Interactive Brokers | $0.65 a contract, $1 an order at least, each way | $2.09 | −$3.45 (−$807,000 in all) | −$1.83 (−$280,000) |
| tastytrade (what the bot counts) | $1.00 to open, free to close | $1.24 | −$2.60 (−$608,000) | −$0.98 (−$150,000) |
| Tradier Pro | none, for $10 a month | $0.20 | −$1.56 (−$365,000) | +$0.06 (+$10,000) |
| Alpaca | none | $0.08 | −$1.44 (−$338,000) | +$0.18 (+$28,000) |
| Public, orders by API | none, and 6 cents a contract back | about −$0.03 | −$1.33 (−$311,000) | +$0.29 (+$45,000) |
| No fees at all | | $0 | −$1.36 (−$318,000) | +$0.26 (+$40,000) |

A round trip is one contract bought and sold. What's left where there's no commission is what the exchanges, the
clearing house and the regulators charge everyone. Monthly charges aren't in the table: over these years Tradier's
$10 a month comes to about $460, and Alpaca's option prices, about $99 a month when last listed, to about $4,600.

**How sure is it that this isn't an edge?**

- **At their own exits** the strategies lose before any fee at all, and by more than luck (t −5.2). 22 of the 105
  would have been ahead over the four years at Alpaca, against 16 at tastytrade.
- **At the exits traded now,** Alpaca's fees leave $29 on an average day, and an ordinary day swings by $6,700.
  That's nothing you could tell from luck (t 0.1). 59 of the 105 would have been ahead instead of 39, and still
  none beyond luck. Even with no fees the same trades lose in two years of the four: −$31,000 in 2023, +$36,000
  in 2024, −$34,000 in 2025 and +$70,000 in 2026.

## The catches

- **The fill can be worse where the commission is free.** Two professors sent the same option orders to six
  brokers with their own money, about 7,000 trades in 2024. The share of the gap between bid and ask they got back
  went from 51.5% (Vanguard) and 40.5% (Fidelity) to 7.2% (Robinhood). The more a broker was paid for its customers'
  orders, the worse the price. None of the brokers above was among the six. On an ordinary option with a gap of
  $1.30, the best and the worst would be $1.15 apart a round trip: **as much as the commission saves.**
- **SPY leaves less room for that.** At the option buyers' 22,626 paper fills so far (to December 22), the option
  was quoted one cent apart 87% of the time, so there was no price in between to win or lose. The average gap was
  1.27 cents. On the rest, the best and the worst broker would differ by about $0.35 a round trip at most, averaged
  over every trade. And the bot's count already assumes the worst fill, the ask and the bid. What no recording can
  show is how each broker really fills, so the test below still comes first.
- **Trading a lot costs extra.** A customer who sends 390 or more option orders a day, averaged over a month, is
  counted as a professional, and Alpaca then charges $0.40 a contract. All the strategies together make about 160
  round trips a day, 320 orders, plus the ones that never fill. A handful of strategies wouldn't come close.
- **Same-day options near the close.** Alpaca takes no new SPY same-day trades after 3:30 PM and may start selling
  what's still open at 3:45, the very minute the bot sells.
- **Prices.** The bot's live option prices come free with the tastytrade account. Alpaca's cost extra (about $99 a
  month when last listed). Using tastytrade's prices to trade somewhere else is a question for tastytrade.

## What to do with it

- **Nothing now.** The owner chose on October 25 to stay with tastytrade for now, and that stands. Paper trades go on
  paying its fees. That's the harder test, and the results stay comparable. The bar for real money
  (docs/ROADMAP.md, the app's Ready for real money page) doesn't move.
- **When a strategy does meet the bar**, the broker is worth deciding again before any order code is written, with
  these figures at hand. The fair test then is to send the same one-contract order to two brokers a few dozen times
  and compare the prices. That costs little and answers the first catch for SPY.
- **Interactive Brokers**, the second broker the owner had in mind, is the dearest here for one contract at a time,
  because of its $1 minimum an order.

## Where the numbers are from

- Alpaca's [fee schedule](https://alpaca.markets/disclosures), revised December 11, 2026: no commission; $0.015 and
  $0.025 a contract passed through each way; the 390-order rule. Its
  [same-day option times](https://docs.alpaca.markets/us/docs/options-expiration-0-dte-faq).
- Public's [fee schedule](https://public.com/disclosures/customer-fee-schedule/) and
  [API page](https://public.com/api): the rebate is $0.06 a contract through the API, for those who enroll.
- [Tradier's prices](https://tradier.com/individuals/pricing): $0.0775 a contract for clearing and $0.02 for
  the regulator, each way.
- tastytrade's [commissions and fees](https://tastytrade.com/commissions-and-fees), and Interactive Brokers' as the
  bot has them (`fees.py`, September 2026).
- Huang and Schwarz's letters on their paper "Some Anonymous Trades Are More Equal than Others": to the
  [SEC](https://www.sec.gov/comments/4-887/4887-753447-2321514.pdf) (April 2026, the table of brokers) and to
  [FINRA](https://www.finra.org/sites/default/files/NoticeComment/FINRA_Notice_26-15_signed.pdf) (September 2026).
