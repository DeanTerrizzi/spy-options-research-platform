# The world's futures overnight and the 9:45 big-day flag

The owner, 2026-11-20: "sure do it all", to the offer of one combined morning forecast that
includes the 30 futures kept each night (night_watch.py, from 2026-11-11), after asking on
2026-11-17 to "use as much data from around the world and in the US as possible" to pinpoint big
days.

This is the plan, written and committed before any of these facts was computed. The code is
`src/spy0dte/futures_morning.py`. It only measures: nothing trades on it.

## Why it's a forward test

tastytrade gives only the last 8,000 minutes of a future's candles, so the 30 products exist from
the night before 2026-11-11 on, a day at a time. Nothing older can be had. The years can't test
these facts; only days to come can.

## What it asks

By 9:45, do the world's futures overnight add anything to the 9:45 big-day flag
(docs/BIG-DAYS.md), for its own target: SPY's range from 9:45 to the close above the 70th
percentile of the 250 days before (`big` in data/research/big-days-forward.json)?

## The facts, fixed now

For each of the 30 products (`night_watch.PRODUCTS`), from its one-minute candles from 4 PM the
trading day before to the last candle ending by 9:45 (data/futures/DAY.csv):

- its move: the last close before 9:45 against the first candle's open (about 4 PM), signed;
- its range: the high less the low over the same window, against that open;
- its volume: the sum over the same window;

each against its mean over the 20 trading days before with the product (the size of the move,
the range and the volume; at least 15 days before, else none): a ratio, 1 usual. Per product
these are described only (90 facts).

Combined, the 13 that are judged:

- `F_all_size`, `F_all_range`, `F_all_volume`: the means over the products of each ratio;
- `F_<group>_size` for 8 groups: stocks (ES NQ RTY YM), volatility (VX), Treasuries (ZT ZF ZN ZB
  UB), currencies (6J 6E 6B 6A 6C 6S 6M), metals (GC SI HG PL), energy (CL NG RB HO), crypto (BTC
  ETH), grains (ZC ZS ZW): the mean move-size ratio of the group;
- `F_es_move` and `F_vx_move`: S&P 500 and VIX futures' moves, signed.

## How it's judged, once

When 60 trading days have both the facts and the flag's forward record with `big` (about March
2027: the facts need 15 days of usual first), and not before:

- **Added to the flag:** a logistic model on three inputs fixed now (the flag's chance as a
  log-odds, `F_all_size`, `F_all_volume`), fitted on the days before each day only, from its 30th
  day; against the flag's chance alone on the same days. It adds if the AUC's gain, by a paired
  bootstrap of days, has its cautious end (one-sided 5%) above 0. With 30 judged days the test is
  weak, and a pass is a reason to keep watching, not to trade.
- **Described:** each of the 13 combined facts' AUC for `big` alone, apart.

`judge` refuses to run twice and keeps its result (data/research/futures-morning-judged.json);
the evening run calls it the first evening the days are in and tells the owner.
