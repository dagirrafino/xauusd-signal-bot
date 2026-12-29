# Research notes

The backtest results behind the summary in the [README](../README.md), including the experiments that failed.

## 1h compared with 15m (June 2026)

| Entries, 4h trend | Signals in 30 days | Win rate | Expectancy |
|---|---|---|---|
| 1h (default) | 6 | 83% | +1.50R |
| 15m | 24 | 50.0% | +0.50R |

**Correction, 2026-07-04.** The first version of this table showed 4 to 7 signals and a negative result for 15m. That was a data bug: a 30-day request returned only about 7.5 days of 15m candles, because the feed did not page through results. The numbers above use the full 30 days (2,940 candles).

I also tried a tighter RSI range, a required 4h trend, a higher minimum zone score and stricter level rules on 15m. The best variant required the 4h trend and gave 23 signals, a 52.2% win rate and +0.57R. That is too close to the baseline to call an improvement, so 1h stays the default.

## Longer windows

1h entries with a 4h trend, on PAXG/USDT from OKX:

| Window | Signals | Win rate | Expectancy |
|---|---|---|---|
| 30 days (June 2026) | 6 | 83% | +1.50R |
| 90 days | 27 | 48.1% | +0.44R |
| 180 days | 62 | 35.5% | +0.06R |

Expectancy falls as the sample grows. Six signals are too few to judge a strategy, and the 180-day result is close to breakeven. The windows overlap, so they are not independent tests.

## News filter

`--news-blackout` skips signals during fixed weekly windows, by default Wednesday and Friday 13:15 to 13:45 UTC.

| Setup, 30 days | Signals | Win rate | Expectancy |
|---|---|---|---|
| 1h, filter off | 6 | 80.0% | +1.40R |
| 1h, filter on | 6 | 80.0% | +1.40R |
| 15m, filter off | 4 | 50.0% | +0.50R |
| 15m, filter on | 4 | 50.0% | +0.50R |

It made no difference, because no signal fell inside a window. The 15m rows were run before the data fix and cover about 7.5 days. The filter is off by default, since fixed windows do not follow the real release calendar.

## Scalper

45 days of 5m candles (13,039 bars, 2026-06-19 to 2026-08-03):

| Spread (round turn) | Trades | Win rate | Gross per trade | Net per trade | Profit factor | Return |
|---|---|---|---|---|---|---|
| 0.20 (0.40) | 113 | 46.0% | +0.069R | -0.052R | 0.91 | -3.04% |
| 0.30 (0.50) | 102 | 44.1% | +0.038R | -0.101R | 0.83 | -5.17% |
| 0.50 (0.70) | 74 | 45.9% | +0.098R | -0.067R | 0.88 | -2.55% |
| 0.80 (1.00) | 42 | 38.1% | -0.058R | -0.288R | 0.58 | -5.93% |

- **It loses money at every spread tested.** At the default spread it earns only +0.038R per trade before costs, and costs take about 0.14R.
- **A shorter test was misleading.** The last 14 days alone (26 trades) showed a 61.5% win rate and +0.320R net. Over 45 days, the first half lost 0.193R per trade and the second half made 0.015R.
- **Tuning did not help.** I tested eight variants on the full window and on each half. All eight lost money over the full window, and none was positive in both halves. The strictest was the worst, at -0.217R per trade.
- **1m does not work with retail spreads.** Over 5 days it took 2 to 3 trades, because candles are rarely large enough to cover the costs.

The scalper stays in the project as a test bench and is off by default.
