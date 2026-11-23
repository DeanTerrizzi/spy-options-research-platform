# What works for people online

The owner, 2026-11-14, after their EMA, VWAP and RSI strategy lost (docs/EMA-VWAP-RSI.md): "is
there anything you can do to modify it to where it makes money? ... Try to modify it in every
scenario. Don't just go by what I say maybe start looking into what works for people on online
forums such as on the daytrading sub reddit. but it doesn't have to be limited to that."

This is the plan, written and committed before any day was replayed. The code is
`src/spy0dte/online_ideas.py`. Each idea is The One's (docs/THE-ONE.md): the same days, the same
rule for passing, and the bar rises with every idea. It only measures.

## What the research says

Reddit blocks Claude's research tools, and the project's rule is not to route around that. So
this comes from the sites, papers and backtests that forum traders cite. It was read on
2026-11-14, before any idea here was tested.

- **Buyers of same-day options lose; sellers earn a little.** Beckmeyer, Branger and Gayda
  ("Retail Traders Love 0DTE Options... But Should They?", 2023) found retail traders lost
  about $358,000 a day on 0DTE options after daily expirations began, most of it trading costs.
  Long positions lost on average; short positions made money after fees.
- **The premium for selling is small at natural prices.** Vilkov ("0DTE Trading Rules", SSRN
  4641356, code at github.com/vilkovgr/0dte-strategies): SPX 0DTE options 2016-2026, sold at 10 AM
  and held to the close, half the spread paid on each leg. Unconditionally, straddles lost
  (Sharpe −0.51) and iron butterflies and condors lost more (−0.96). Timed by a model, some made
  money out of sample (put ratio spreads, net Sharpe 0.93; straddles 0.39).
- **It pays more in calm states.** Almeida, Freire and Hizmeri ("0DTE Asset Pricing", 2025):
  selling index options earned an after-cost Sharpe of about 0.4 to 0.47 when realized volatility
  was low, and about nothing when it was high. This project already has that calm-day forecast
  (the 9:45 flag, docs/BIG-DAYS.md). Selling condors on the days it flags quiet was explored
  there and not built, because the bot buys everything back at 3:45 PM.
- **Most "profitable" public backtests don't pay the spread.** Options Cafe's 5-minute opening
  range backtest fills at each minute's last price and says it leaves out the bid/ask spread and
  commissions. Several others don't say what they assume. This project's fills are the ask to buy
  and the bid to sell, which is what a trader actually pays.
- **The common forum advice** (trade less, take only the best setups, cut losers fast, let
  winners run, mind the news) has been tested here already: once a day (docs/ONCE-A-DAY.md),
  stops, targets and time stops (docs/EXIT-CHOICES.md), break-even stops (BREAKEVEN.md), giving
  back gains (GIVEBACK.md) and the news rule (EMA-VWAP-RSI.md). None made money.

## The ideas, each as its source describes it

Sizes are scaled from SPX to SPY: SPY is about a tenth of SPX, so an SPX spread 15 points wide
is about $1.50 in SPY. SPY's strikes are $1 apart, so that's $2 here. Every idea trades one
contract (or one spread), a day at most, unless it says otherwise.

### 1. The opening range's breakout, sold as a credit spread (`orb-credit-spread`)

Option Alpha's SPX research, as written up by Quantish ("Profitably Trading the SPX Opening Range
with Option Credit Spreads", 2025). They report an 88% win rate and a profit factor of 1.5,
July 2022 to July 2025.
- **The range:** SPY's high and low from 9:30 to 10:30. It must be at least 0.2% of SPY.
- **The breakout:** the first 5-minute candle closing beyond it, from 10:30 to noon. Only the
  first; one after noon means no trade.
- **The trade:** above the range, sell a put spread with the sold strike at the range's low
  (the nearest strike at or under it). Below the range, sell a call spread with the sold strike
  at its high. $2 wide.
- **Out:** held to the close (no target, no stop). In the bot, that's the 3:45 PM sale.
- **Skipped:** the Fed's decision days.

### 2. The 5-minute opening range, bought (`orb-5-options-cafe`)

Options Cafe ("0DTE Opening Range Breakout: Rules & Backtest", 2026). They report +59% on
$25,000, February 2024 to March 2026, filled at each minute's last price with no spread or
commissions.
- **The range:** SPY's high and low from 9:30 to 9:35.
- **The trade:** the first 1-minute candle closing above it buys the call at the strike nearest
  SPY, or below it the put. One a day.
- **Out:** at +100% of what was paid, −50%, or 3:30 PM.
- **Days:** Mondays, Wednesdays and Fridays only.
- **Differences:** one contract instead of $500's worth. A candle closing beyond the range
  instead of touching it.

### 3. The 1:45 PM iron butterfly (`iron-fly-145`)

Theta Profits ("Two 0DTE strategies for SPX: One buys premium, the other sells"). They report a
58% win rate and 44% a year over about 300 trades.
- **The trade:** at 1:45 PM, sell the put nearest SPY (about 50 delta) and the call about 40
  delta, each with protection $2 further out.
- **Only when** VIX is under 20. Not on Wednesdays.
- **Difference:** VIX is the day's opening level (Cboe's daily file), known by 9:30. The past
  years' minute data has no VIX, so its 1:45 level can't be read.
- **Out:** held to the close. In the bot, that's 3:45 PM.

### 4 and 5. The owner's signal, sold instead of bought

The research's one consistent finding is that sellers do better than buyers. So these take the
owner's own entry (the 9 EMA crossing the 21, with VWAP and RSI agreeing, and the news rule: see
docs/EMA-VWAP-RSI.md) and sell a credit spread the way it points instead of buying an option. A
bullish signal sells a put spread at the strike nearest SPY, $1 wide; a bearish one sells a call
spread.
- **4, `signal-spread-10`:** out once the spread has gained $10 or lost $10, up to 6 a day: the
  owner's exits.
- **5, `signal-spread-close`:** held to the close (3:45 PM), one a day.

### Described only, never checked

How the three held to the close would do held to 3:59 PM instead of the bot's 3:45 sale. Time
decay is fastest in the last minutes, and the published tests hold to 4:00. Holding later is a
change to the trading code, and SPY's options can be exercised after 4:00, so it's the owner's
call. These show what it's worth.

## How it's priced

Each day is replayed once through the bot's own engine, limits, fills and fees at real option
prices (`real_prices.day_events`: ThetaData's minutes, else the bot's own recordings), every idea
in its own account. The bot's news pause stays on, as live.
- **Fills:** the ask to buy and the bid to sell (a spread's legs together, each at its own),
  250 ms late, fees on every fill.
- **Fees on sold options:** the bot's fee model charges nothing to sell an option to open, but
  tastytrade charges $1 (the_one.py). So $1 is taken off for every option sold to open.

## The days and the rule (The One's)

- **Explore:** 2023 and 2024, once. Nothing here is tuned.
- **Check:** 2025-01-02 to 2026-11-04, once, for an idea that passes on the exploring years only.
  Refused once run.
- **2020-2022:** once, only for an idea that passes the check.
- **Passing** means three things:
  - the cautious end of its average day is above zero, allowing for every idea The One has
    written down, EMA-VWAP-RSI, and these five (12 in all);
  - both halves of the days are up;
  - it traded on at least 100 days.
  - A day it didn't trade counts as $0.
- **Described for each:** trades, how many won, the average win and loss, the worst day, the
  biggest drop from a high, green months, each year.

## The exploring years, 2023-2024 (2026-11-14)

All 497 days (data/the-one/online-ideas/explore.json), at the bar for 12 ideas.

**None makes money: none passes, so nothing is checked.** 2025 to 2026-11-04 stay unspent for
these five.

| Idea | Trades | Won | Average win | Average loss | Two years | 2023 | 2024 | A day | Range (luck) |
|---|---|---|---|---|---|---|---|---|---|
| Opening range, sold (Option Alpha) | 362 | 72% | +$8.39 | −$28.81 | −$683 | −$559 | −$124 | −$1.37 | −$4.43 to +$1.68 |
| 5-minute range, bought (Options Cafe) | 284 | 37% | +$79.70 | −$56.11 | −$1,811 | −$1,739 | −$72 | −$3.64 | −$10.73 to +$3.45 |
| 1:45 iron butterfly (Theta Profits) | 333 | 62% | +$23.60 | −$49.63 | −$1,440 | −$953 | −$487 | −$2.90 | −$7.26 to +$1.47 |
| Owner's signal, sold, $10 either way | 1,877 | 43% | +$7.29 | −$14.66 | −$9,651 | −$5,068 | −$4,583 | −$19.42 | −$22.21 to −$16.62 |
| Owner's signal, sold, held to the close | 472 | 52% | +$27.19 | −$42.33 | −$2,946 | −$2,257 | −$689 | −$5.93 | −$10.58 to −$1.28 |

One contract or one spread a trade, after fees, with $1 for every option sold to open.

- **The two published sellers came nearest to even.** Option Alpha's opening range sold as a
  credit spread lost $683 over two years, and won 72% of its trades. Its few losses (−$28.81 on
  average) took what the wins made (+$8.39). That's the usual shape of selling options: often a
  little, now and then a lot.
- **The published backtests don't survive the bid/ask spread.** Options Cafe reports +$14,860
  from February 2024 to March 2026, filled at each minute's last price with no spread or
  commissions. Bought at the ask and sold at the bid, it lost $1,811 on 2023-2024. In 2024, the
  year both cover, it came to about even (−$72).
- **Selling the owner's signal lost too.** With $10 exits, a spread pays the bid/ask spread on
  two options each way, so it lost $5.14 a trade, for sure. Held to the close it lost $6.24 a
  trade, also beyond luck.

**Held to 3:59 PM instead of 3:45** (described, not judged):

| Idea | At 3:45 (the bot) | At 3:59 |
|---|---|---|
| Opening range, sold | −$683 | −$883 |
| 1:45 iron butterfly | −$1,440 | −$1,443 |
| Owner's signal, sold, held | −$2,946 | −$4,989 |

Holding later didn't help. The extra time decay was taken back by SPY's moves in the last
fifteen minutes.

## What it means (2026-11-14)

- **None of the five makes money at the prices a trader actually pays.** The research agrees:
  same-day option buyers lose, and sellers' small premium is mostly spent on the spread.
- **The sellers lose least.** Option Alpha's opening range spread is the nearest thing to
  even found so far, at −$1.89 a trade, within luck either way. It isn't evidence of an edge.
- **Most online backtests leave out the spread,** which is the difference between their profit
  and this loss.
- **2025 to 2026-11-04 stay unspent for these five.** The One's count of ideas tried is now 12.
