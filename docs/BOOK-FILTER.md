# The order book as a filter on the strategies

Asked by the owner on 2026-11-28: "we gotta be able to implement level 2 in addition to some of
the other strategies we've created", and "yes start the test". This plan was written and committed
before any of its numbers were worked out. Code: `src/spy0dte/book_filter.py`.

## The question

When a strategy opens a trade, does it do better if the order book leans the trade's way? If so,
skipping the trades the book leans against would improve the strategies. The question can also go
the other way round: maybe the trades the book leans against do better.

## The data

**The strategies' trades.** Every replayable strategy (`real_prices.replayable`) is replayed
through the bot's own engine at real option prices, on every bought day the options' prices exist
for. Each strategy trades:
- in its own account;
- at the exits in force on 2026-11-27 (`exits.in_force`), as the strategies trade now.

Each trade is kept with:
- the minute it opened;
- its way: +1 for a call bought, −1 for a put bought;
- its result after fees.

A spread whose legs are all puts is +1 (a put credit spread wins when SPY holds up). One whose legs
are all calls is −1. Spreads mixing calls and puts, like iron condors, have no way and are never
skipped.

**The book.** SPY's order book on NYSE Arca, bought from Databento: 132 days, 2026-05-15 to
2026-11-20 (`databento_book.py`'s one row a second).

## The readings

These are order_book.py's five readings, unchanged. Each is signed so that plus means buyers:
- the imbalance at the best prices;
- the imbalance over ten levels;
- the largest resting orders each side;
- orders pulled;
- who traded in a hurry.

Each trade's readings come from the 5 minutes ending at the start of the minute it opened. That's
before the candle that set it off had closed, so they were all known when it was entered. Trades
opened before 9:35 have no reading and are never skipped.

## The filters

Each reading is tried four ways:

| | Skips the trades the book leans… |
|---|---|
| **Follow, any lean** | against (reading × way < 0) |
| **Fade, any lean** | with (reading × way > 0) |
| **Follow, clear lean** | against, by at least the usual size |
| **Fade, clear lean** | with, by at least the usual size |

"The usual size" is the middle of that reading's size (ignoring its sign) at every minute from 9:35
to 3:59 over the 20 bought days before. It's set from the readings alone, never from trade results.
It needs at least 10 days before, so the first 10 days are left out of the clear-lean tests.

That's 5 readings × 4 ways = **20 tests**. The bar allows for 35: these 20 and order_book.py's 15,
which asked the same readings about the same days.

## How it's judged

The same way as anything that skips trades (`skip_entries.edge`, CLAUDE.md's rule):
- Each day's number is what the kept trades made, minus what keeping as many at random would have
  made that day.
- While the average trade loses, any skipping looks like it helps, so losing less isn't evidence.
- The days' numbers are judged by `reward_risk._judged` at the bar for 35.

A **finalist** has to pass two things:
- its low end above zero;
- both halves of the days ahead.

**Described as well, never judged:**
- how many trades each filter skips;
- the kept and skipped trades' averages;
- the biggest fifth of days by SPY's range, against the rest;
- each strategy family and each strategy under the four any-lean and clear-lean follows and fades.

## No checking days are left

order_book.py's check spent September to November for these readings. So all 132 days are for
exploring, and a finalist is judged only on days to come.

A finalist first runs through the full engine on the same days with the filter wrapped around each
strategy (study code, not the trading code). That's needed because a skipped entry can let a
strategy enter again later, which the trades alone can't show. If it still passes, its forward
test gets its own written plan:
- filtered twins of the strategies paper trade beside the originals, which stay unchanged;
- they're fed the live book: Schwab's (being set up), tastytrade's top of book (`data/book/`)
  for the best-price reading, and the bot's own order-flow estimate for who's in a hurry;
- those live books aren't Arca's, so the forward test judges the live version on its own days.

It only measures. Nothing trades on it.

## Explored (2026-11-28): one finalist, and it failed the full engine

**What was replayed.** 116 strategies on 132 days (2026-05-15 to 2026-11-20). That came to 21,076
trades, 20,790 of them with a way. As they trade now, the strategies made +$1,200 a day on these
days.

**The bar.** p < 0.05 / 35 = 0.0014, with the low end of each test's range above zero.

**The 20 tests.** One was a finalist: **following the ten-level book when it leans clearly**,
skipping the trades the book leans clearly against.

| Test | Against skipping as many at random, a day | Its range | Halves |
|---|---|---|---|
| Ten levels, follow, clear lean | +$563 | +$27 to +$1,099 | +$350, +$777 |
| Ten levels, follow, any lean | +$484 | −$268 to +$1,236 | −$20, +$987 |
| Best prices, fade, any lean | +$395 | −$339 to +$1,128 | +$75, +$715 |
| Ten levels, fade, any lean | −$539 | −$1,333 to +$256 | −$5, −$1,072 |

The other 16 were nearer nothing either way. Fading the ten levels is the mirror image of following
them, so it came out about as far below zero.

**Where the finalist's gain came from:**
- **The trades it skipped** averaged −$9.93, against +$14.76 for those it kept.
- **The biggest fifth of days** gave nearly all of it: +$2,542 a day there, +$0.73 on the rest.
- **Five days** (11/5, 6/5, 11/20, 10/16 and 8/4) gave $40,142 of its $68,701.
- **Every family** gained except the trend pullbacks and the credit spreads.

On a big day the deep book leans with the move, so trades against it are mostly trades against the
day. That's a big-day effect, and earlier research found big days can't be told early enough to
use it.

**Through the full engine** the filter stops each entry the book leans clearly against. The
strategy may then enter again later, as it would live. With a threshold no reading can reach, it
matched the replay to the cent.

| | Full engine | The trades alone |
|---|---|---|
| Against keeping as many at random, a day | **+$392** | +$563 |
| Its range | −$48 to +$833 | +$27 to +$1,099 |
| Halves | +$288, +$496 | +$350, +$777 |
| Trades | 17,647, against 19,462 as now | 15,813 kept |
| Biggest fifth of days | +$1,691 a day | +$2,542 |
| The rest | +$23 a day | +$0.73 |

It didn't pass: the low end is below zero. The full engine made 1,834 more trades than the
trades alone kept, mostly entries a skipped signal let through later. With them the gain fell by
about a third. As traded, the filtered strategies made $1,807 a day against $1,617 without it,
which is within luck.

So by this plan there's no forward test. These 132 days are spent for these filters: a book filter
built from these results is a new idea, judged on days to come. The nearest, following the ten
levels when they lean clearly, can only be judged live, from Schwab's book once it's set up. Schwab's
book isn't Arca's, so it would start its own record.
