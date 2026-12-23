# Which published stock patterns still work?

The owner, 2026-12-22: "let's do some extensive research on this bot and see how we can improve it
and possibly find an edge."

This is the plan, written and committed before any return in it was looked at. The code is
`src/spy0dte/published_patterns.py`. It only measures: nothing here trades.

## Why this

This project has tested published ideas one at a time, and most fail. The study before this one
(docs/NIGHT-AND-DAY.md) found its pattern too small to tell from nothing, and losing after costs. So before
building another one, this asks the question of all of them at once: **which stock patterns went on
making money after their papers came out, in companies big enough to trade cheaply?** Whatever is left
is where an edge could still be. If nothing is left, that's worth knowing too.

## The data

Chen and Zimmermann, "Open Source Cross-Sectional Asset Pricing" (Critical Finance Review, 2022): two
economists rebuilt 212 published patterns from their papers, free for anyone to use. Each is a portfolio
that buys the stocks the pattern favors and sells short the ones it doesn't. Its October 2026 release
gives every month's return up to December 2025, **before any trading costs**, in several versions:

- **as published**, small companies and all;
- **bigger stocks:** the same, without the companies smaller than the smallest fifth of the New York
  Stock Exchange;
- **by size:** each company counts for as much as it's worth, so the giants count most.

## What's judged

A pattern's months **from January of the year after its paper came out, to December 2025** (at least 60).
Its authors never saw them, so they can't have been fitted to. A pattern **survives** if:

1. its average month in the bigger stocks is above zero, beyond luck at its bar (below);
2. both halves of those months made money in the bigger stocks;
3. its average month by size is above zero too, at one-sided 0.05.

**The bar.** With 212 looked at, some would look good by luck, so one-sided 0.05 is split in two:

- **Half (0.025) for one named here, before looking: dividend months** (`DivSeason`; Hartzmark and
  Solomon, "The dividend month premium", Journal of Financial Economics, 2013). Stocks do better in the
  months they're due to pay a dividend than other dividend payers do, 0.36% a month from 1927 to 2011. It
  has the clearest reason: people who want the dividend have to buy before a day known long ahead. It was
  also the steadiest in its own paper (t of 16), and a study of German stocks found it still there after
  2013.
- **Half shared by the other 211** (0.025 / 211 each). By luck alone, about one time in thirty even one of
  them would pass.

## What's described beside it

- How the typical pattern did after publication against its paper's own years, in each version.
- The last ten years alone (2016 to 2025).
- Which survivors could be rebuilt from what this project has (prices, volume, dividends), and which need
  companies' accounts.
- **Costs aren't in these returns.** A pattern re-made every month sells and buys both sides again,
  about 0.1% to 0.3% a month in big stocks. One that makes less than that isn't worth building.

## What happens next

A survivor that can be rebuilt here, and makes more than its costs, gets a study of its own: its plan
first, on this project's own prices, with real costs, and judged at the end on days nobody has looked at
(this data stops at December 2025). A survivor here is a reason to look, not an edge.

## What's known going in

- Chen and Velikov (Federal Reserve working paper, 2020) took costs off 120 such patterns after
  publication: the average one made about 0.08% a month, and the best ones 0.10% to 0.20%.
- These are long-and-short portfolios of hundreds of stocks. A small account can copy the bought side in
  fractions of shares; selling hundreds short is harder.
- None of this is about SPY's options. It would be a second thing for the bot to do, in shares.

## Settled before it ran (2026-12-23, after the research auditor's review)

- **The shared bar is divided by all 211 others**, the few with too few months to judge included. (The code
  had divided by the ones it judged, a slightly lower bar.)
- **Dividend months weren't picked blind.** A search found nothing on how they did in the US after 2013, but
  what's generally said of these patterns may have colored the choice. So they're set against the shared
  bar as well as their own, and it's said if they pass only the easier one.
- **Not every pattern runs to December 2025:** fourteen of those judged stop earlier (the ones made of
  options in January 2023, one in 2013). Each result says where its months end.
- **"Bigger stocks" isn't "easy to trade".** It leaves out only the smallest companies, and most of these
  papers count every company alike. The figure by size is the nearer one to what a small account could
  trade, so it's shown beside every survivor.
- **"Could be rebuilt here"** goes by what the dataset says a pattern is made of, which is too generous (some
  need the number of shares sold short, or how many exist). A survivor is checked by hand before
  anything is built.
