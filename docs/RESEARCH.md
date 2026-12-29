# Research notes

Full backtest results behind the summary in the [README](../README.md), including the ones that did not work.

## Walk-forward results (June 2026)

Same month, same engines, only the timeframe changed:

| Timeframe | Signals / 30d | Win rate | Expectancy |
|-----------|---------------|----------|------------|
| 1h entries, 4h trend (default) | 6 | 83% | +1.50R |
| 15m entries, 4h trend | 4–7 | 25–50% | negative |

The lesson baked into the defaults: mechanical S&R on 15m during a strong
trend catches knives; the same setups on 1h, traded only with the 4h flow,
performed close to a good discretionary session trader. Run
`python run_bot.py --backtest` to reproduce on current data — expect the
numbers to move; one month is a small sample.

**Correction (2026-07-04):** the 4–7 signal count above for 15m was itself a
data-truncation artifact — before the pagination fix below, a `--days 30`
request on 15m candles silently got whatever a single Kraken/OKX API call
returned (~7.5 days, not 30), so that "negative" verdict was drawn from a
quarter of the intended window. Re-run with genuine 30-day 15m coverage
(2,940 candles) and the picture changes: **24 signals, 50.0% win rate,
+0.50R** — close to breakeven, not clearly negative. A small tuning sweep
(tighter RSI, `require_htf_trend=True`, higher min zone score, stricter
level touches/approach) found nothing that reliably beat baseline; the best
variant (`require_htf_trend=True`, 23 signals, 52.2%, +0.57R) is within
noise of the baseline, not a robust edge. 15m stays opt-in and 1h stays the
default — 1h is still clearly better even on this corrected number — but
"negative EV" was an overstatement; "materially weaker than 1h, and not
worth the extra noise" is the honest claim.

## Longer horizons (90d / 180d, 1h entries / 4h trend)

Data feed pagination (see `data_feed.py`) now lets `--backtest` pull more
history than a single Kraken/OKX API call returns, so the same 1h/4h default
was also walked forward over the last 90 and 180 days on PAXG/USDT (OKX
`history-candles`, since neither Kraken's OHLC endpoint nor OKX's recent
`/candles` endpoint hold that much back-history):

| Window | Signals | Win rate | Expectancy |
|--------|---------|----------|------------|
| 30d (June 2026, table above) | 6 | 83% | +1.50R |
| 90d  | 27 | 48.1% | +0.44R |
| 180d | 62 | 35.5% | +0.06R |

The edge shrinks as the sample grows, and 30 days of 6 signals
is too small to trust on its own — it just happened to land in a stretch
that suited the strategy. 90d and 180d, with more signals, land closer to
breakeven than the headline 30d number suggests. Treat all three as one
strategy's behavior across different windows of the same few months, not
independent proof of an edge — re-run `--backtest --days N` yourself before
trusting any of these numbers going forward.

## News blackout filter (opt-in, off by default)

`signals.py` can suppress signals during recurring UTC time windows via
`SignalConfig.news_blackout` / `news_blackout_windows` (`--news-blackout` on
the CLI). The bot has no live economic calendar, so the
windows are a static, user-edited list — e.g. `(2, "13:15", "13:45")` for a
Wednesday CPI print around 13:30 UTC. It checks the whole candle span
against the window, not just the open timestamp, so it works on 1h candles
too (a 13:00-opening 1h candle still overlaps a 13:15-13:45 window).

Tested on the same rolling 30-day window used above, on vs. off, both
timeframes:

| Config | Signals | Win rate | Expectancy |
|---|---|---|---|
| 1h, blackout off | 6 | 80.0% | +1.40R |
| 1h, blackout on (default Wed/Fri 13:15-13:45 windows) | 6 | 80.0% | +1.40R |
| 15m, blackout off | 4 | 50.0% | +0.50R |
| 15m, blackout on (same windows) | 4 | 50.0% | +0.50R |

No measurable difference on either timeframe in this sample. (The 15m row
here was run before the pagination fix below and so only covers the same
truncated ~7.5-day window as the original 15m result — see the correction
above; the on/off comparison is still valid since both sides saw the same
data, but don't read "4 signals" as 15m's real monthly rate.) None of the
signals happened to fall on a Wednesday/Friday inside 13:15-13:45 UTC —
with only 4-6 signals in this window and a 30-minute blackout covering 2 of
7 weekdays, that's expected, not a sign the filter is inert (a synthetic
all-day, every-day window correctly suppressed every signal in a sanity
check, confirming the mechanism itself works). Left off by default: it only
pays off with a maintained, accurate release calendar, and a generic
recurring window would silence as many good signals on quiet days as it
dodges bad ones on news days. Turn it on and edit the windows for a
specific week you know has a major print.

## Scalper: built, measured, and **negative net of costs**

The momentum-burst scalp engine (`scalper.py`) works mechanically — it fires,
it manages a stop and a tight target, and `--scalp-backtest` paper-trades
every signal through a full spread/slippage/commission model. The result is
a negative one, and it is reported here rather than buried:

**45 days of 5m candles (13,039 bars, 2026-06-19 → 2026-08-03), by spread:**

| Spread (round turn) | Trades | Win rate | Gross/trade | **Net/trade** | Profit factor | Return |
|---|---|---|---|---|---|---|
| 0.20 (0.40) | 113 | 46.0% | +0.069R | **-0.052R** | 0.91 | -3.04% |
| 0.30 (0.50) | 102 | 44.1% | +0.038R | **-0.101R** | 0.83 | -5.17% |
| 0.50 (0.70) | 74 | 45.9% | +0.098R | **-0.067R** | 0.88 | -2.55% |
| 0.80 (1.00) | 42 | 38.1% | -0.058R | **-0.288R** | 0.58 | -5.93% |

Read the gross column first: **the raw signal barely has an edge before
costs at all** (+0.038R/trade at the default spread). At a 1:1.2 target you
need a 45.5% win rate just to break even gross; the engine delivers 44.1%.
Costs then subtract another ~0.14R per trade and the whole thing goes
clearly negative. This is not a cost-tuning problem — there is no edge
underneath the costs to rescue.

**A 14-day window said the opposite, and it was a mirage.** The first slice
tested (2026-07-20 → 08-03, 26 trades) returned 61.5% win rate, +0.320R net,
profit factor 1.88, +4.21%. Widening the same test to 45 days flipped the
sign. Split-half on the 45-day window confirms the instability: first half
-0.193R/trade, second half +0.015R/trade. 26 trades is not a sample.

**Nothing survived tuning.** Eight variants (wider targets, bigger burst
threshold, stricter close position, higher ATR floor, longer time stop, and
a strict combination) were run over the full window *and* both halves. Every
one is net-negative over the full window, and not one is positive in both
halves. Tightening the filters actively hurt — the strictest combination was
the worst result of the set (-0.217R/trade, PF 0.68). Defaults were left
alone rather than fitted to whichever variant looked least bad.

**1m is not viable at retail spreads.** Over 5 days of 1m candles the engine
took 2–3 trades total, because the ATR cost floor almost never clears: a
typical 1m gold candle does not span the spread several times over. That
filter is doing its job by staying silent, and the honest conclusion is that
1m XAUUSD scalping needs institutional costs, not better parameters.

So the scalper ships **opt-in and explicitly unproven** (`--scalp`,
`--scalp-backtest`). It is a working research harness and a demonstration
that the cost model earns its keep — it is not a strategy with a
demonstrated edge, and it is not wired into the default `strategies` tuple.
