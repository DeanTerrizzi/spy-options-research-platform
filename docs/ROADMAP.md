# Roadmap

What to build next, one step at a time. Started on 2026-10-29, when the owner asked for "an
enterprise app to make this start working ... build off of it a little at a time". Update it
as steps finish or the plan changes.

## Where it stands

The bot is already a research and paper-trading platform: 114 strategies paper trading live,
each in its own account; every recorded day backtested each evening with pessimistic fills;
three and a half years of SPY's minutes (2023 on) plus seven years kept apart for checking
(2016 to 2022); exits chosen from each strategy's past; a nightly test of cheaper fills; machine
learning; the report card; a backup recorder (the Pi); the app; and a fixed bar for real money
(`readiness.py`).

What it has found, honestly: no strategy makes money after costs. The strategies' calls on
SPY's direction are a coin flip (right by 0.04 cents a trade on average, over 951 days of
minutes). For the scalps, costs (about $2.25 a round trip) are the whole loss. A day is mostly
decided by how far SPY moves, and no signal tells a quiet day from a busy one in advance. At
real option prices over 957 days (2026-11-06) the same holds: every strategy, credit spreads
included, loses, and cutting losses sooner doesn't change that.

Why, measured on 2026-11-21: the same-day at-the-money straddle bought at 9:46 and sold at 3:45
came out at +$3.90 a day at the midpoint (give or take $8.40) over 968 days since 2023. The
session's options are priced about right, so neither buying nor selling them has anything to
collect, and whoever trades pays the spread (about $5.80 a straddle) and fees. Overnight the same
holds (docs/EVENTS.md: buyers lose, sellers keep about nothing after the spreads). The bot's day
moves with about 23 of those straddles (correlation 0.90 over its first 40 paper days). Those
days made +$142,211 on paper, all of it on four days of a 10% fall in SPY ($768 to $691); the
other 36 lost $259 together. For a straddle, only 1% of the 40-day stretches since 2023 had done
as well (the best: February to April 2025).

Doing the opposite of every strategy loses more (2026-11-22, the minute history's 521,789 entries
since 2023, each priced as the candle test prices a trade): -$2.65 a trade, against -$1.83 as
traded, because the calls are a coin flip and both sides pay the same costs. Of the 88 strategies
that lost money, 4 made money done the other way, none beyond luck; the nearest, exhaustion-9 the
other way, is the TradingView search's finalist that failed its check.

So the steps below are about finding an edge (research) and getting ready to trade one safely
(reliability, data, execution). A bigger app won't make it profitable by itself.

## Rules that stay

- One change at a time, judged on days it never saw: walk-forward, years kept apart, the bar
  raised for every try. Never tune on the years kept apart.
- Paper first. Nothing trades real money until `readiness.py`'s bar is met, and the bar is never
  lowered.
- Record more than today's strategies need.

## Step 1: years of real option prices (the biggest research unlock)

Why: only the 24-odd recorded days have real option prices. Everything over the years is
estimated from SPY's minutes, and the option-selling strategies (spreads, condors) can't be
tested over years at all. Selling options is where the best-documented structural edge lives
(the options market tends to price more movement than comes), though the bot's own measure of
it so far is thin and unproven.

What: buy minute-level history of SPY's (and perhaps SPX's) same-day option quotes for several
years from a data vendor, keep it like the minute history, and check it against the bot's own
recordings on the days both have before trusting it.

First move (free): compare vendors' current prices and coverage, and test a free sample
against the recorded days. Then the owner chooses a subscription.

Vendors compared on 2026-10-29, for bid and ask quotes of every SPY option, by the minute or
finer, over years (prices from their own pages that day; check again before buying):

| Vendor | Plan | A month | Bid/ask history |
|---|---|---|---|
| ThetaData | Value | $40 | 1-minute, from 2020-01-01 |
| ThetaData | Standard | $80 | every quote, from 2016-01-01 |
| ThetaData | Pro | $160 | every quote, from 2012-06-01 |
| ThetaData | Free | $0 | none: end-of-day data only, from 2023-06-01 |
| Massive (was Polygon) | Options Advanced | $199 | quotes, 5+ years (Developer at $79 has trades only) |
| Databento | Standard | $199 | 1-minute and finer, the last 12 months only (3 years: $1,750 a month), or paid by the gigabyte |
| ORATS | Trading Tools | $99 | 1-minute, from 2020, but only inside its own web backtester |

The pick: ThetaData. Value ($40) covers every day the minute history tests (2023 on) and
2020-2022 of the years kept apart; Standard ($80) would add 2016-2019. A month or two is
enough to download what's needed. Its data comes through the Theta Terminal, a small Java
program (Java 21) run on this Mac with the owner's ThetaData login. Before paying, the free
account's end-of-day prices can be set against the recorded days' closing quotes; the real
test, its 1-minute quotes against the recorded days, needs the paid month.

That check is `uv run python -m spy0dte.thetadata --check`, with the Theta Terminal running
(~/ThetaTerminal: `login.sh` once, then `start.sh`).

Progress (2026-11-06): the owner subscribed to Value. The end-of-day check isn't like for like
(ThetaData's end of day is the last quote at 4:15 PM, the bot records until 4 PM); allowing
for SPY's move after 4 PM, they agreed. The minute check (`--check-minutes`) set its quote at
each minute against the bot's own a second later on 26 recorded days, 397,111 option-minutes:
both sides within a cent 84%, within 5 cents 98%; its spreads 0.13 cents wider than the bot's
(the cautious side), midpoints even. The two days the bot's own feed was 15 minutes late
(10/12, 10/13) line up when shifted 15 minutes. Then `--fetch` kept every day with a same-day
option since 2020 (1,451 days; 2020-2022 only Mondays, Wednesdays and Fridays had one),
strikes within $50 of SPY at the open, in data/thetadata/minutes/. The download is copied to
the owner's Google Drive (one zip, checked), and the owner has cancelled the subscription.

Done (2026-11-06): `real_prices.py` replayed every day from 2023 to 2026-11-05 (957 days) through
the bot's own engine at each option's real bid and ask by the minute: 86 option buyers, each
with its own exits and the owner's two ways to cut losses, and the 10 credit spreads. Checked
first against 29 fully recorded days: by the minute it's harsher than the full recording, never
kinder ($0.23 a trade against $0.63), and the spreads came out the same. What it found:
- The years' estimates were right: within 35 cents a trade of the real prices in every year.
- No strategy makes money. The option buyers lost $2.60 a trade together, green on 26% of days;
  9 of 96 strategies had a small gain (at most $1.91 a day), none beyond luck.
- Cutting losses doesn't fix it: a stop at half its distance, -$22 a day across the buyers;
  the stop to the entry once up half the risk, +$11 a day; both, -$39 a day; all within luck,
  and none changed how many days were green. (On the estimated years the half stop had looked
  like +$65 a day: real prices don't bear it out.)
- The credit spreads lose too: -$24.80 a day together. Five lose beyond luck, among them the
  daily put spread, which won 77% of its trades and still lost $3.68 a trade.
The 2020-2022 check (`--holdout`) is only for a strategy that passed, and none did. The evening
run replays each new day from the bot's own recording, so the record keeps growing without a
subscription.

## Step 2: run like a server (reliability)

Why: the bot runs only while the laptop is awake (sleep, battery, the lid). An always-on
machine makes the recording and paper trading dependable, and gives long research runs hours
of their own without slowing the bot.

Options (the owner's call):
- A Mac mini at home, always on and plugged in: the same software, moved over; the laptop
  becomes a screen for the app. The simplest.
- A small cloud server (Linux): always on, but the service and the app need Linux versions
  (the Pi already runs the recorder on Linux).
- Keep the laptop, plugged in, set not to sleep on the charger: free, but tied to the laptop.

Done when: a month with no gaps from sleep.

## Step 3: a research program, one question at a time

The focus from 2026-11-06 (the owner): day trades, not scalps, ending on reward : risk rather
than a clock. From Nov 9 every strategy trades as a day trade with its own stop at 1R, a target
of 1 to 3 R or none (chosen from its past; 2:1 where that can't be tested) and the 3:45 PM close
as its only exits (`exits.py`), and new research looks for day trades in SPY's same-day options
held for hours.

Each one written down before looking, judged walk-forward, confirmed on years not used:

1. The settings search (2026-10-29): do any settings beat today's? No. Each strategy's
   version chosen from its past (of 1,476, mostly narrower hours) lost less, $113 a day against
   $501 from 2023 and $389 a day less on 2016-2022, only by trading about a quarter as often:
   each trade still lost about $2, and against as many trades the choices were no better. None
   of the eight graded losing became a winner. Nothing was switched on.
2. Buying at the midpoint: judged once on 2026-11-20, over 40 days: unclear (-$53 a day against
   buying at the ask, anywhere from -$175 to +$68), so it stays off, and it's never judged again.
3. Selling premium at real prices: which spread, when, how far out, held how long. First
   answer (2026-11-06): the ten spread strategies as they are all lose at real prices over
   957 days (step 1); a new spread would need its rule written down before it's replayed.
   Now the current focus, as The One (docs/THE-ONE.md, 2026-11-06, the owner's ongoing
   project: one strategy with a profit after fees). Its first idea, an afternoon call credit
   spread held to the close, made money 2023 to 2025 and passed its check, but lost in every
   year of 2020-2022 and has faded in 2026: not The One. The owner asked to keep the research
   going (that file lists what's next).
4. Cheaper ways to hold the trend-following leads: SPY shares cost about half as much per
   dollar of exposure as same-day options, but need far more money in the account. First
   answer (2026-11-06, The One's idea 2): the published intraday momentum rule in shares made
   money in 2023 and 2024 and lost in 2025 and 2026, before costs too: not The One.
5. SPX instead of SPY for spreads: bigger contracts, so fewer fees per dollar of premium; to
   be measured.
6. Event days (CPI, the Fed): does the options market price the move fairly?
7. Swing trades: the forward records that are running. The swing desk keeps seven rules as
   month-out options from 2026-10-23. From 2026-11-23 the shares desk (docs/SHARES-DESK.md) keeps
   nine rules that buy SPY after a fall, in $10,000 of shares each, judged once at its 100th trade
   (about a year and a half) or on 2028-11-22. From 2026-12-23 the wider desk (docs/WIDER-DESK.md,
   the owner: "give the shares and swing rules more room to prove themselves") keeps those nine and
   the swing desk's other four in SPY, QQQ, IWM and DIA, the dips and the calendar rules each
   judged once at 120 bets or on 2030-12-20 (likely "unclear": the dips have about 12.5 bets a
   year when overlapping trades count as one); and the swing desk's
   held options are priced at 3:55 PM even after the recorder stops keeping their strikes.
8. Days to expiry (2026-11-07, the owner's): the same day trades bought as options 1 to 7 days
   out instead of the same day, which lose less to time decay. Rule written down before
   looking (docs/DAYS-TO-EXPIRY.md); ThetaData's minutes of those options since 2020 are being
   kept while the plan lasts.
9. Other stocks on their own news (2026-11-15, the owner: "transition it into being a scanner for
   all stock market tickers ... trade certain tickers based on news, still trading options ...
   the ticker's individual news"). The Scanner page watches about 1,400 stocks live from
   2026-11-16 and records their options; the test of trading on it (docs/STOCK-NEWS.md, written
   first) is downloading ThetaData's prices of those stocks' options since 2020 before the
   subscription ends, then explores 2023-2024.
10. Days to sit out (2026-11-23, the owner, after a 4.9% gap and a choppy day lost $7,728;
    docs/SIT-OUT.md). A big gap doesn't foretell a choppy day. How straight the session runs
    decides the bot's day, and nothing tried tells it ahead. A 10:30 rule (sit out the rest of a
    day with little chance of a trend) wasn't ahead of chance on 2023-2024, so it wasn't checked.
    Sitting out days the 9:45 flag calls quiet is the forward test that remains.
11. Patterns on every timeframe (2026-11-23, the owner: "from 1 minute charts to monthly charts
    and yearly charts"; docs/TIMEFRAMES.md). The Today page's Every timeframe card shows SPY's trend
    and patterns on each one. Of 143 tests, the day before's patterns told the session's size
    (smaller after a quiet or rising day, bigger after a falling one), held on 2021-2026, and are
    kept forward until about November 2027. Nothing told the next bar usefully or how straight a
    session runs. Round 2: no timeframe's pattern agreeing with a trade made it go meaningfully
    further its way (the nearest, about $1 to $2.50 a contract on 1 and 5 minutes, short of the bar).
12. The order book (2026-11-28, docs/ORDER-BOOK.md): 132 days of SPY's Level 2 on NYSE Arca, bought
    with Databento's free credits. Imbalance at the best prices looked like it led the next 15 to 30
    minutes over the summer (66% of days), and was gone by the autumn (55%, p 0.9). None of 15 tests
    passed its check. The bot keeps recording the top of the book for any new idea.
13. The order book as a filter on the strategies (2026-11-28, the owner: "implement level 2 in
    addition to some of the other strategies"; docs/BOOK-FILTER.md). 20 filters on 116 strategies'
    trades over the 132 bought days. Skipping trades the ten-level book leans clearly against was
    the one finalist (+$563 a day against skipping at random, nearly all on the biggest fifth of
    days). Through the full engine, re-entries took it to +$392, within luck. A live book from
    Schwab's free API is being set up (applied 11/28), so a new book idea can be judged on days to come.
14. Two ideas from a ChatGPT review (2026-11-28, the owner: "try to implement all the ideas you
    think are worth trying out"):
    - **The strategies on QQQ** (docs/QQQ.md): all 116, unchanged, on QQQ's same-day options
      2023-2026. None made money: −$3.17 a trade against SPY's −$1.10, the same shape (the big days
      pay, the rest lose more). QQQ's 2020-2022 options are kept, unspent.
    - **Debit spreads instead of single options** (docs/DEBIT-SPREADS.md): $1, $2 and $3 wide on
      2023-2024. Each did worse, the narrowest worst, though within luck: the cap costs the big
      days' runners. No finalist, so the check ran with none and 2025-2026 stay unspent for them.
    - **A risk budget on the Calculator:** a trade may risk at most a share of the account.
    - **For real money:** ask tastytrade how FINRA's new intraday margin rules (in place of the
      $25,000 pattern-day-trader minimum, from June 2026) apply to the account.
15. Which strike to buy (2026-11-30, the owner: "different strike prices in and out of the money";
    docs/STRIKE-LADDER.md). The option buyers at a delta of 0.30, 0.40, 0.60 or 0.70 instead of at
    the money, on 2023-2024. None was a finalist. Out of the money lost most, in the money was bigger
    both ways, and at the money was as good as any. The check ran with none, so 2025-2026 stay
    unspent for strike choice.
16. 23-hour trading from 12/6 (2026-11-30, the owner: "start focusing on adapting with the market
    change"; docs/EXTENDED-HOURS.md). The bot trades the options' session only, which doesn't change.
    Audited every reading of SPY outside 9:30 to 4, guarded the day's hours, and began keeping SPY's
    night each evening. Next: the first days' checks (12/7, 12/8), then a plan for what the night
    tells about the day, judged on days to come.
17. Looking for an edge somewhere new (2026-12-22 and 23, the owner: "extensive research on this bot
    ... possibly find an edge"). Not SPY's own signals this time, but trades somebody has to make, and
    many small bets instead of one a day. Each plan was written first:
    - **Forced flows** (docs/FORCED-FLOWS.md): trading ahead of funds putting their mix of stocks and
      bonds back has made nothing after costs since its paper's data ended (March 2023). Treasuries over
      a month's last three days passed their check, 0.15% a month over 95 months, but about half of it
      came in 2019 and 2020, and it's within luck since 2021: a paper record runs from December 28
      (docs/MONTH-END.md).
    - **Night and day** (docs/NIGHT-AND-DAY.md): many stocks' overnight and daytime patterns weren't seen
      to pay for trading them.
    - **Published patterns** (docs/PUBLISHED-PATTERNS.md): of 207, the typical one has made 0.05% to
      0.14% a month since 2016 in bigger stocks, before costs of 0.1% to 0.3%.
    - **The auctions** (docs/AUCTION-FADE.md): limit orders on the other side of the opening and
      closing auctions, eleven versions in two rounds, none a finalist. Standing against a closing auction
      that lands more than 0.10% off the last trade made 0.020% a fill by morning, against costs of 0.058%.
    - **The broker's fees** (docs/BROKER-FEES.md) come to $1.24 a round trip: about half of the average
      trade's loss at the strategies' own exits, and all of it at the exits traded now, which were chosen
      partly from the same days. Without a commission the trades still lose $1.44, or about break even.
      It's no edge, but it's the largest saving found, if another broker fills as well.
    - **Turned down: small-holder buyouts** ("odd-lot" tender offers), read about and not tested. The owner
      said no on 2026-12-23, so this isn't to be raised again. When a company offers to buy back some of its
      shares, the SEC's Rule 13e-4 lets it take everyone with fewer than 100 shares in full before it cuts the others back. So buying 99 shares below
      the offer and selling them to the company is one of the few trades where being small is the advantage.
      Buying before an offer's deadline and tendering made about 9% a trade on offers of 1962 to 2001, and
      [nothing any more on 2000 to 2015](https://ideas.repec.org/a/kap/rqfnac/v56y2021i4d10.1007_s11156-020-00935-4.html).
      Those abstracts don't say what a holder of under 100 shares makes, who isn't cut back. Expect little: listed
      companies make a few of these a quarter, one trade is 99 shares, tastytrade charges $50 to take part, and
      an offer can be changed or called off. The SEC's filings could answer it, but its site asks programs
      for a contact address, which was the owner's to give.
18. Strategies that change with the market (2026-12-23, the owner: "No one strategy is ever going to last
    forever"). Following recent winners month by month didn't beat luck on 2024 to 2026, eight ways. Its fair
    test is on days to come: **the switching account** (docs/SWITCHING.md), on paper from January 4, 2027,
    switches each month to the ten best of the last 120 trading days, and is judged once at its 500th day,
    about the end of 2028.

## Step 4: real money, carefully (only once the bar is met)

- Order code for tastytrade first, then IBKR (the owner asked for both on 2026-10-07). Before writing
  either, the owner decides on the broker again (they chose to stay with tastytrade for now on
  2026-10-25): at one contract a trade IBKR's fees are the dearest compared, and a broker without
  commissions would save about $1.16 a round trip if it fills as well (docs/BROKER-FEES.md, 2026-12-23).
- The smallest size, the owner's two limits, a kill switch, and every fill checked against
  the broker each evening.
- A month at the smallest size, compared with paper on the same days.

## Step 5: if it works, grow slowly

More money only after months of real results that match paper.

## Not worth building now

- A database server: files are fine at this size.
- Selling the bot, or accounts for other people: a different project.
- More strategies of the same kind: 114 already show that indicator signals on SPY's candles
  don't know where SPY is going next.
