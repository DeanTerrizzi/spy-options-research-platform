# Taking the other side in the auctions

The owner, 2026-12-22: "let's do some extensive research on this bot and see how we can improve it
and possibly find an edge."

This is the plan, written and committed before anything in it was computed. The code is
`src/spy0dte/auction_fade.py`. It only measures: nothing here trades.

## Why this

Every idea so far ran into the same wall: the edge, if any, was smaller than the cost of getting in and
out. There are two moments a day when a small order pays no spread at all: the **opening auction** at
9:30 and the **closing auction** at 4:00. Everyone in an auction gets one price. And they're the two
moments when some people have to trade whatever the price is: at the open, orders that piled up
overnight (many of them from small investors); at the close, funds that must match an index. When too
many of them are on one side, the price is pushed off course, and someone patient can be paid for taking
the other side.

**What's published:**

- **The open.** Stocks that open far from the last close partly come back during the day (Berkman, Koch,
  Tuttle and Zhang, "Paying attention", 2012: small investors' buying at the open; Della Corte, Kosowski
  and Wang, "Market closure and short-term reversal", 2015; a 2026 thesis at the University of Turku finds
  it from 2011 to 2024). They count the spread as a cost or use small companies, and I found nobody who
  tried it in heavily traded stocks at the auction's own price.
- **The close.** Bogousslavsky and Muravyev, "Who trades at the close?" (2023), on 2010 to 2018: the
  closing auction's price is on average 0.03% away from the last quotes in the largest stocks and 0.08%
  over all, and that comes back completely by the next morning. The last five minutes' move comes back
  only by about a fifth.

**A limit order set beforehand** is how a small trader can do it: "buy in the auction, but only if its
price is below this". It fills only when the auction is pushed far enough, at the auction's own price.

## The rules

**The stocks**, for both: the 1,000 most traded US stocks of the month before, companies that have since
merged or failed included (docs/NIGHT-AND-DAY.md's list).

### At the open: `open`

At 9:27 each morning, for every stock:

- its **fair open** is its last close (splits and dividends allowed for) moved by as much as SPY has
  moved since its own last close;
- its **usual night** is how much its last 20 nights varied, less SPY's (one standard deviation);
- a limit order to buy in the opening auction **K** usual nights below its fair open, and one to sell short
  K above it.

What fills is sold (or bought back) in the same day's closing auction. Six versions: **K of 1, 2 and 3**,
each for every stock, and for only those **with no news of their own** (no story tagged with that stock
alone between the last close and 9:22).

### At the close: `close`

At 3:49 each afternoon, before the New York Stock Exchange stops taking such orders:

- the stock's price is its last trade before 3:49;
- its **usual finish** is how much the move from 3:49 to the closing auction varied over its last 20
  sessions;
- a limit order to buy in the closing auction **K** usual finishes below that price, and one to sell short K
  above it.

What fills is sold (or bought back) in the next morning's opening auction. Two versions: **K of 2 and 3**.

### For both

- **An order fills only if the auction's price is beyond its limit**, not merely at it, and gets the
  auction's price. An auction that traded less than $100,000 of the stock doesn't count.
- **Each fill is hedged** with the same dollars of SPY the other way, over the same hours, so the result is
  about the stock and not the market.
- **A day's money** is split equally among that day's fills, but no fill gets more than a twentieth of it.
  A day without fills makes nothing and counts.

## Costs

- A hundredth of a percent of the money on every purchase and sale (about what a broker charges for an
  auction order), the stock's and SPY's alike, and the SEC's and FINRA's fees on every sale.
- 3% a year for borrowing what's held short overnight.
- 2023-01-24 is left out: the New York Stock Exchange's opening auctions failed that morning and it
  cancelled the trades.

## The test

- **Explore: 2023 and 2024.** Eight versions, so one goes on if its average day after costs is above zero at
  one-sided 0.05 / 8 and both years made money. If several at one auction get there, only the one with the
  highest t-statistic goes on: they're the same trades.
- **Check, once: 2020 to 2022, and 2025 to 2026-12-22**, not looked at for this. It passes if its average
  day after costs is above zero at one-sided 0.05 divided by however many got there (one or two), and each
  of the two stretches made money.
- **Described beside it:** before costs; each year; buys and shorts apart; how many fills a day; and
  every version, whether it got there or not.

`check` refuses to run twice, and nothing can be fetched or explored again after it. A changed rule is a
new idea, judged on days to come.

## Settled while building

2026-12-23, after the plan was committed and before any price was fetched or any result computed:

- **"Usual" needs at least 15** of a stock's last 20 sessions; with fewer there's no order.
- **Bad prints.** An auction price outside the day's own range (by more than 0.1%) is an error in the data.
  An order never fills on it, and where a trade has to get out there, the daily candle's price is used.
- **Half days** (the market closes at 1 PM): no `close` orders, since the 3:49 rule has no meaning there. The
  news for the next morning counts from 1 PM.
- **A company that changed its symbol** keeps one line: the news filed under its old symbol counts for the
  new one.
- **A stock that never opened again** after `close` bought or shorted it counts as docs/NIGHT-AND-DAY.md
  settled: paid out at its last price when it merged, a total loss for the three banks that failed.
- **Not modeled, and each only flatters:** a stock down 10% can't be sold short at the going bid that day
  and the next (the SEC's Rule 201), some shorts can't be borrowed at all, and our own order would move a
  small auction a little.

## What's known going in

- Professionals watch both auctions closely. What's left for a patient small order could be nothing.
- A broker holds back money for every open order. A small account couldn't have a thousand of them waiting;
  it would send only the ones near their limit, which can be seen before the open (from trading before
  9:30) and before the close (from the exchanges' published imbalances). That's not modeled here.
- Two years of mornings with dozens of fills each should show an edge of about 0.1% a trade if it's there.
- 2023 to 2026-11-13 were already used for these stocks' own news (docs/STOCK-NEWS.md): trades that
  followed or faded a jolt *with* news, from 9:35. Nothing was computed there about auctions, or about
  moves without news.
- The bot trades SPY options. If a rule passes, the next step is a paper record on days to come, in shares.

## The first round: nothing got there (2026-12-23)

2023 and 2024, 502 sessions, in hundredths of a percent of the money a day:

| Version | After costs | t | Before costs | t | Fills a day | 2023 | 2024 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `open`, K = 1 | −3.3 | −1.6 | +1.3 | 0.7 | 244 | −3.7 | −2.8 |
| `open`, K = 2 | −6.0 | −2.2 | −1.6 | −0.6 | 70 | −8.2 | −3.9 |
| `open`, K = 3 | −7.1 | −2.1 | −3.3 | −1.0 | 30 | −10.4 | −3.7 |
| `open`, K = 1, no news | −2.0 | −0.9 | +2.6 | 1.3 | 200 | −3.0 | −1.0 |
| `open`, K = 2, no news | −2.8 | −1.0 | +1.2 | 0.4 | 47 | −4.4 | −1.3 |
| `open`, K = 3, no news | −2.2 | −0.8 | 0.0 | 0.0 | 14 | −3.5 | −0.8 |
| `close`, K = 2 | −2.9 | −1.7 | +2.6 | 1.5 | 67 | −1.6 | −4.2 |
| `close`, K = 3 | −0.2 | −0.1 | +2.2 | 1.5 | 13 | −1.2 | +0.8 |

*(December 23, after the audit: the code had charged for borrowing only a stock sold short, not SPY, which is short
overnight behind every stock that's bought. Charging it, as the plan says, took 0.1 to 0.5 more off each version at the
close, here and in the second round. None got there before or after.)*

- **At the open,** the thousand most traded stocks open about where they should. Of a gap of 1% beyond the
  market's, about 0.01% comes back by the close. The bigger the gap, the worse it did to stand against it.
- **The one lean the papers predict** is there before costs: shorting what opened too high, with no news, made
  0.08% a fill (t 2.8 for K = 1). Costs are 0.046%, and half of a two-sided rule picked after seeing it is no
  finding.
- **At the close,** limits set at 3:49 caught mostly ten minutes of ordinary movement. Only about 8% of that comes
  back by the next morning (give or take 3).
- **The figures were counted twice.** The research auditor counted every version of both rounds again, straight from
  the raw files with its own code. Every average after costs came within 0.04 (before SPY's borrowing was added).

## Second round: the auction's own miss (planned 2026-12-23, before its prices were fetched)

The first round's `close` isn't what the paper measured. Its finding is about how far the auction lands from the
last price **before 4:00**: 85% to 110% of that comes back by 9:45 the next morning, half of it within 20
minutes, against 19% of the last five minutes' own move. A limit set at 3:49 can't tell the two apart.

**The rule, `miss`:**

- A stock's price is its last trade before 4:00.
- Its **usual miss** is how much the closing auction's price varied around that, over its last 20 sessions.
- Buy in the closing auction when its price is more than **K** usual misses below the last trade, and sell short when
  it's as far above. Never closer than **0.10%**, since getting in and out costs about half of that.
- Out in the next morning's opening auction.
- Three versions: **K of 2, 3 and 5**. Everything else (the stocks, the hedge, the smallest auction, the split of the
  day's money, the costs, the days left out) as in the first round.

**This is the best case, not a way to trade yet.** The order would have to go in during the last seconds, sent by a
program to the stock's own exchange, where a limit order still waiting at 4:00 takes part in the closing auction. It
needs a broker that lets a customer choose the exchange. If the best case doesn't pay, nothing slower will, and
this is over. If it does, a version with its limits set at 3:59, which can also fill during the last minute,
is explored before anything is checked.

**The bar** counts all eleven versions tried on these days: one-sided 0.05 / 11, and both years up. The check is
still one check, on 2020 to 2022 and 2025 to 2026-12-22, for whatever got there in either round, one version an
auction.

## The second round: nothing got there either (2026-12-23)

2023 and 2024, 502 sessions, in hundredths of a percent of the money a day:

| Version | After costs | t | Before costs | t | Fills a day | 2023 | 2024 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `miss`, K = 2 | −2.8 | −1.2 | +1.5 | 0.6 | 19 | −0.4 | −5.2 |
| `miss`, K = 3 | −2.0 | −1.0 | +0.1 | 0.0 | 8 | +0.6 | −4.6 |
| `miss`, K = 5 | −1.0 | −0.9 | −0.4 | −0.4 | 2 | +0.9 | −2.9 |

- **None got there, and this was the best case.** By the plan that ends it: no slower version is tried.
- **The closing auction lands very near the last trade:** 0.03% away on average in these stocks, and more than
  0.10% away one time in 25.
- **When it's that far, standing against it made less than it costs.** A fill made 0.020% by the next morning's
  opening auction, give or take 0.018, and getting in and out costs 0.058%. (That leaves out First Republic, below.)
- **Something does come back, but less than the paper found.** Over every miss, large and small, it's 27% (give or
  take 9). Of those over 0.10% it's 23% (14), which could be luck, and 12% (14) without the ones over 0.5%. On 2010 to
  2018 the paper found that most of it came back. It measures from the middle of the last quotes to the middle at
  9:45, though. The last trade used here sits at the bid or the ask, and that noise makes the share look smaller.
- **No corner of it clearly pays** (looked at afterwards, so described only). In stocks listed on the New York Stock
  Exchange a fill made 0.053% (give or take 0.021), a little under its cost, and in Nasdaq's nothing (0.032). In 2023 it
  made 0.042% (0.028), and in 2024 0.004% (0.024). The listings are today's: one miss in ten, mostly of companies gone
  since, is in neither.
- **The rare, large misses did best,** also looked at afterwards. 112 auctions landed 0.5% or more away, one every
  four or five sessions among the thousand stocks. A fill there made 0.98% on average and 0.34% in the middle. Counted
  by day that's within luck: t 1.9, the best of five limits looked at, and 1.5 without Silvergate, a failed bank then
  trading near $2. Catching them would take an order waiting in each of the thousand stocks, every evening.
- **One fill made two thirds of the +1.5.** First Republic Bank was sold short at the close on the Friday before
  regulators seized it, and never opened again. The rules count that as the whole price made.

## What came of it all

**Not found.** None of eleven versions got there, so the check, run once on December 23, had nothing to judge, and 2020
to 2022 and 2025 to 2026 weren't looked at.

- **What flattered it, and it still lost.** The hedge fills in the same auction, though an order's fill is known only
  afterwards. The day's money is split by how many orders filled, which nobody knows beforehand. And a thousand
  orders wait at once, when a broker wants the money behind each of them.
- **It says "not seen to pay", not "nothing there".** A stock's night varies by about 2.5%, so 502 days can't pin down
  a few hundredths of a percent. At the very best (one-sided 95%), a fill made 0.07% to 0.09% before costs with K = 2,
  0.09% to 0.11% with K = 3 and 0.16% to 0.20% with K = 5, all above the 0.058% it costs. So these days can't rule an
  edge out, least of all in the rare, large misses. They only show none.
- **For the bot:** nothing. An auction is one of the few places where a small order pays no spread, and even there
  standing on the other side wasn't seen to pay.

2023 and 2024 are spent for these rules.
