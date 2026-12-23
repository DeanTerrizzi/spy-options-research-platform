# A stock's own news

The owner, 2026-11-15: "I want to transition it into being a scanner for all stock market
tickers. See if we can trade certain tickers based on news, still trading options", and then
"we're more focused on the ticker's individual news that affects them."

This is the plan, written and committed before any day was tested. The research is
`src/spy0dte/stock_news.py`; the live scanner (the app's Scanner page) is `src/spy0dte/scanner.py`.
Neither trades: the research only measures, and the scanner only watches and records.

## The question

When a company has news of its own (its earnings, an analyst's rating, a drug trial, a deal, a
share offering) and its stock jolts, can buying its options, the jolt's way or against it, make
money after the real bid and ask and fees?

## What's known already

- **The published stocks-in-play rule lost here** (in_play.py, 2026-11-06): the 5-minute opening
  range breakout on the day's busiest stocks, in shares, lost every month of 2023-2024.
- **For SPY, leaning on news was a coin flip** (event_odds.py), and options priced the releases
  right (event_study.py). Those were the market's news; a company's own news is new here.
- **Single stocks' options cost more to trade** than SPY's: wider spreads, a larger share of the
  option's price. That's what decides most of SPY's results already.
- **News that's scheduled is priced in.** Before earnings an option is priced for the move; after
  it, its price falls even when the stock moves (the "IV crush"). The test is at real prices, so
  this is counted, not assumed.

## The data (downloaded first, 2020-01-01 to 2026-11-13)

- **News:** every story on Alpaca's news feed (Benzinga's), with the symbols it's tagged with
  (`fetch_news`, data/history/news-stocks/, out of the safe copy: Alpaca has it again). A story is
  known only from 5 minutes after it's published (news_history.DELAY), never earlier.
- **The stocks:** every listed stock's daily candles from Alpaca, as traded (in_play.py's; corrected
  2026-12-23: its list leaves out most companies that have since merged or failed, 27 of 35 checked
  by name in docs/NIGHT-AND-DAY.md, so their news was never tested here), and the
  minutes 9:30 to 4 PM of every stock with news that day (`fetch_minutes`,
  data/history/alpaca/news-stocks/).
- **The options:** ThetaData's bid and ask by the minute for each of those stocks, the nearest
  expiration after the day, every strike between the day's low and high and three more each side
  (`fetch_options`, data/thetadata/stocks/). ThetaData's subscription ends about 2026-12-10, and
  bought data can't be fetched again, so it's downloaded in order of need: the stocks that jolted
  (the only ones traded) on 2023-2024, then 2025-2026, then 2020-2022; then the other stocks with
  news, as time allows. It's kept with the rest of ThetaData's as one archive off this disk.

## The stocks and the news

- **The stocks:** each day, from the 20 sessions before it only: listed stocks (in_play.stock:
  NYSE, Nasdaq or NYSE American, not a fund), the last close at least $10, average volume at least
  1,000,000 shares a day, traded on all 20. A stock's typical move is its 14-day average true range
  (ATR), from the same days.
- **Its own news:** a story tagged with that one stock and no other.
- **The moment, one a stock a day, its first:**
  - **Overnight:** a story from the close the session before (4 PM, or 1 PM after a half day) to
    9:25 AM. Decided at 9:35 from the first
    five minute candles. The move: 9:35's price against the close before.
  - **In the session:** a story from 9:30 AM to 2:50 PM, for a stock without an overnight moment
    that day. Decided at the first whole minute at least 5 minutes after it was published, from the
    candles ended by then. The move: that price against the price when the story came out (the
    close of the last candle ended by then; the 9:30 open for a story in the first minute).
- **A jolt:** a move of at least a quarter of the stock's ATR in the session, or half of it
  overnight.
- **Half days** (1 PM closes) aren't traded.
- **The kind of news,** from the story's headline, by the first of these that matches (words fixed
  now, case aside; `KINDS`):
  1. **earnings:** EPS, earnings, revenue, "sales $", quarterly results
  2. **guidance:** guidance, outlook, sees FY, sees Q, raises FY, lowers FY
  3. **rating:** upgrade, downgrade, initiates coverage, price target, maintains, reiterates
  4. **health:** FDA, phase 1, phase 2, phase 3, trial, clinical
  5. **deal:** acquire, acquisition, merger, to buy, buyout, takeover
  6. **offering:** offering, private placement, shelf
  7. **other:** anything else

## The trades

- **Two rules:** **follow** (buy the call if the stock jolted up, the put if it jolted down) and
  **fade** (the other way).
- **The option:** the strike nearest the stock's price at the decision (the lower one on a tie), in
  the nearest expiration after the day (never one expiring that day), within 45 days. No trade if
  at the decision it isn't quoted, its bid is zero, its spread is more than 10% of its midpoint, or
  one contract costs more than $2,000.
- **Size:** $1,000 of option a trade: as many contracts as $1,000 buys at the ask, at least one.
- **Fills, pessimistic:** bought at the worse ask of the decision minute's quote and the next
  minute's; sold at the worse bid of the two at the exit. No quote at the exit: the first one after;
  none by 4 PM: worth nothing. Fees as tastytrade charges (the_one.fee).
- **The risk, R:** the jolt's own size in the stock's dollars. Follow's stop is the stock back where
  it was when the story came out; fade's is the stock a further R the jolt's way. Checked on the
  stock's minute candles from the one after the decision, the stop before the target within a
  candle; out at the end of the candle that reached it.
- **Two exits:** **held**, to the stop or 3:55 PM; and **2:1**, a target 2R the trade's way, the
  same stop, 3:55 otherwise.
- So **64 versions:** 2 rules × 2 moments (overnight, in the session) × 8 kinds of news (all of
  them, or each of the 7) × 2 exits.

## How it's judged

- **Makes money:** by day (each session of the period, zero where a version didn't trade), the
  cautious end of its average day above zero at the bar for 64 tried (reward_risk._judged), both
  halves of the days up, and at least 30 trades. A version that does on the exploring days is a
  finalist.
- **Explore:** 2023 and 2024.
- **The check, once:** 2025-01-01 to 2026-11-04, the finalists only, judged by the same rule at the
  bar for their number. Refused once run, and refused until those days' data are in (at most 2% of
  sessions missing), since it can't be run again.
- **2025 to the present, described** (the owner, 2026-11-15, before any result: "after those dates
  do 2025 to present too"): with the check, every version is described on 2025-01-01 to 2026-11-04,
  on the days after (2026-11-05 to 11-13), and on every day from 2023 to 2026-11-13, as the
  exploring days are. So after it, 2023 to 2026-11-13 are spent for a stock's own news: a version or
  a changed rule chosen from these results is judged on days to come (the scanner's recording).
- **A version that passes** goes to 2020-2022 once before anything is said about trading it. Paper
  trading one is the owner's call, and real money waits for the bar in readiness.py.

## Described for each stretch of days (not judged)

For each kind of news and moment: how many there were, how often a jolt carried on to 30 minutes, an
hour and the close, the stock's move after in ATRs, what the option did against the stock, and how
many trades the spread rule left out.

## What 2023-2024 found (2026-11-15)

497 sessions, none missing: 82,174 moments of a stock's own news (46,781 overnight, 35,393 in the
session), 16,148 of them jolts (15,313 overnight, 835 in the session).

- **No version was a finalist.** 25 of the 64 lost beyond luck; the other 39 were within it. Six
  made money, all on few trades: following an overnight offering (+$2,823 over 20 trades, 5 won, up
  in the first half of the days and down in the second), following an overnight deal (+$1,500 over
  30, 14 won, both halves up but well within luck at the bar for 64), and fading overnight guidance
  (+$790 over 5).
- **Which way a jolted stock went next was a coin flip.** Overnight jolts carried on the same way
  49.9% of the time at 30 minutes and 49.4% at the close; jolts in the session 47.4% and 50.1%. By
  kind the leans were small: earnings 53% at 30 minutes (+0.04 of the stock's average daily range), ratings 47%, deals
  57% at the close on 193 jolts.
- **The options cost about a tenth of what was paid.** Every version with many trades lost close to
  $100 of each $1,000, following or fading: all overnight jolts followed and held, −$237,047 over
  2,608 trades (−$91 a trade, 32% won); faded, −$206,682 over 1,931 (−$107); in the session,
  −$22,764 over 253 followed and −$24,013 over 225 faded. Earnings mornings: −$106 a trade followed,
  −$156 faded.
- **Most jolts couldn't be traded by the rule.** The option nearest the money was more than 10% wide
  at the decision on most of them (on 60 days sampled, 1,547 of 1,977 overnight jolts). The middle
  spread was 25% of the option's price at 9:35, 14% at 10:00 and 10.5% by 11:30; the largest stocks'
  (Apple, Nvidia, Microsoft, Tesla) were 1-3% at 9:35. That's the market as it was, not a fault in
  the data, and buying the wide ones would have lost more.

The check runs once all of 2025 to 2026-11-13 is downloaded. With no finalists it judges none, but
describes every version on those days and on every day since 2023, as the owner asked.

## The second round: shares, and the biggest stocks' options (written 2026-11-16, before it ran)

The owner said "sure" to testing what the first round left open: the options' cost decided it, so
(a) the same trades in the stock's shares, which cost a fraction as much, and (b) the options of
only the stocks whose options are cheapest to trade. Written down, and committed, before any of it
was run and before any day of 2025-2026 was looked at for this question (the first round's check,
which describes those days, waits until this is written).

- **The moments, jolts, rules and exits are the first round's, unchanged:** the same stocks, the
  same own news, the same decision minute, follow or fade, the stop at R (the jolt's size) in the
  stock, out at 2R or held to 3:55 PM.
- **(a) Shares** (`share_trade`): $10,000 of the stock a trade, long to follow an up jolt or fade a
  down one, short otherwise (shorts are assumed borrowable at no cost for the day, which flatters
  them; the description splits long from short). Filled at the worse open of the decision minute's
  candle and the next one's, made worse again by a cent or 0.1% of the price, whichever is more
  (no stock quotes were kept, so the spread is charged as a fixed slip); out the same way at the
  exit minute. Fees: tastytrade charges no commission on shares; the SEC's and FINRA's fees on
  every sale (the_one.share_fee), a short's sale being its entry. All 8 kinds of news, both
  moments, both rules, both exits: 64 versions.
- **(b) The biggest stocks' options** (`biggest`): the first round's option trade, unchanged, on
  only the 50 stocks with the most dollars traded a day over the 20 sessions before (close times
  volume, known before the day). All news and earnings only, both moments, both rules, both exits:
  16 versions.
- **The bar:** the same rule as the first round's, allowing for 144 tried (these 80 and its 64: the
  same question of the same days).
- **Explore** on 2023-2024; **the check, once**, on 2025-01-01 to 2026-11-04 for this round's
  finalists only (`check_more`, refused once run), describing every version of this round there,
  on the days after and on every day too, as the first round's check does. 2020-2022 once, only
  for a version that passes.

## The scanner

From 2026-11-16, while the bot trades, the service runs the scanner each minute in its own process
(nothing it does can touch the trading). It keeps every new story with when it was seen
(data/scanner/news/), and for each stock with news of its own today: its price, and the bid and ask
of its options nearest the money in the nearest expiration (data/scanner/quotes/, from
tastytrade's quotes). The app's Scanner page shows today's stocks with news, by how far they've
moved. The scanner's recording is the forward record: after ThetaData's subscription ends, it's the
only source of these stocks' option prices.

## What was found, both rounds (2026-11-16)

Every version was run on 2023-2024 to explore, then once on 2025-01-01 to 2026-11-04 and the week
after (to 2026-11-13), as the owner asked: 964 sessions, none missing. No version of either round
was a finalist, so neither check judged any; what follows describes them.

- **2025 to the present told the first round's story again.** A jolted stock carried on 48.8% of
  the time (overnight, at 30 minutes and at the close), and the options lost about the same:
  following overnight jolts −$116 a trade over 2,611, fading them −$89 over 1,879. The one bright
  spot was the last week, 2026-11-05 to 11-13: following overnight jolts made +$17,456 over 69
  trades, nearly all of it on 11-05's sell-off (the halves: +$6,717 and −$674 a day).
- **Shares cost far less and still lost.** On 2023-2024 every large version lost $40 to $52 of
  each $10,000 (0.4-0.5%), following or fading alike; 26 of 64 lost beyond luck. On 2025-2026,
  $34 to $54. Following beat fading by about 0.1% on 2023-2024 and lost to it by about the same on
  2025-2026: the move after the news was a coin flip, and what was lost was the cost of getting in
  and out (the worse of two minutes' prices and the slip, about 0.45% a round trip on stocks
  moving fast). Longs and shorts lost the same.
- **The 2023-2024 leader didn't carry on.** Following an overnight share offering in shares (that
  is, shorting the stock) made +$15,888 over 240 trades on 2023-2024, both halves up, within luck;
  on 2025-2026 it lost $33,439 over 485 (−$69 a trade). Its shorts were assumed borrowable, which
  flattered it.
- **The biggest 50 stocks' options lost too**: on 2023-2024 −$75 a trade following overnight
  jolts (1,216 trades) and −$101 fading (1,079); on 2025-2026 −$90 and −$72. Their options are
  cheap to trade, but the stock's next move was still a coin flip, and an option bought after the
  news loses its time value and the spread on top.

2023 to 2026-11-13 are now spent for a stock's own news, both rounds: a rule chosen from these
results is judged on days to come (the scanner's recording). 2020-2022 stay unseen.
