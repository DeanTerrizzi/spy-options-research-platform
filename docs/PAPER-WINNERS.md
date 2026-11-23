# The paper winners over the years (2026-11-10)

The owner asked: "out of all the profitable strategies we have so far in the paper trade bot, can
you test all of them from prior years from the data we have?"

**The paper winners:** 81 strategies were ahead in paper trading (2026-09-28 to 2026-11-10, from
their fills). 19 of them are retired look-alikes; of the 62 still trading, 58 can be replayed from
SPY's candles and the options' real prices. Many have only a handful of trades: 30 days of paper
trading is mostly luck.

**What was used** (all through the bot's own engine at real bid and ask, with its fills and
fees):
- **2023 to 2026-11-09:** the nightly replay's kept results (each strategy's own exits), and the
  reward-risk study's walk-forward record with exits chosen from each day's past (the way they
  trade now; priced from SPY's candles, not real quotes).
- **2020-2022, the holdout:** the owner chose to spend it on all of them. Replayed by hand on
  ThetaData's real quotes and the fresh years' minutes (479 days with same-day options), each
  strategy with its own exits and with the exits it trades now (the latest choice, made on
  2023-2026, so out of sample there). Kept in `data/research/paper-winners/`.
- **2020-2022 are now spent for these 58.** A changed version of one is a new strategy, judged on
  days to come.

## What came

| | Made money | Beyond luck |
|---|---|---|
| 2023-2026, own exits, real prices (53 with results) | 8 | none |
| 2023-2026, exits chosen walk-forward (estimate) | 13 | none |
| 2020-2022, the exits they trade now, real prices (57) | 6 | none (no t above 1.645, even alone) |

**The biggest paper winners lost over the years.** On 2020-2022 with the exits they trade now:
- `combo-cci-ema-volume` (+$2,900 on paper) lost $4.67 a trade;
- `obv-breakout` (+$2,357) lost $5.67;
- `cci-breakout` (+$2,204) lost $6.78;
- `elder-impulse` (+$1,951) lost $5.16.

Most lost $3 to $7 a trade in each of the three years. Their paper gains came from a few big-move
days since 10/30. The years say what those days are: rare, and not enough to cover the rest.

**The closest to something:** `gap-and-go` (a big opening gap breaking out of the first 5
minutes' range, traded with it). At real prices, own exits:

| | Trades | A trade |
|---|---|---|
| 2020 | 42 | +$9.97 |
| 2021 | 15 | +$33.09 |
| 2022 | 52 | +$20.09 |
| 2023 | 36 | +$1.76 |
| 2024 | 25 | -$0.28 |
| 2025 | 40 | +$8.33 |
| 2026 | 35 | +$25.16 |
| All | 245 | **+$13.18** (+$3,230), t +1.21 |

Up in 6 of 7 years, but rare (about 35 trades a year) and nowhere near beyond luck. Allowing for
the 57 tried takes a t above 3.13; alone it would need 1.645. `noise-area` was next: +$2.56 a trade
on 1,549 trades, t +0.94. Both keep paper trading as they are. The forward record is the only test
left that none of this has seen.
