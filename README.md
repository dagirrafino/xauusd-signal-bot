# XAUUSD Supply & Demand Signal Bot

A **signal-only** trading agent for XAUUSD (Gold vs USD). Three engines feed
one signal stream:

- **Zones** — institutional supply/demand zones (DBR/RBR/RBD/DBD), fresh
  retests only, one-shot per zone. Patient, high conviction.
- **Levels** — session-open S&R bounces: horizontal levels built from 2+
  swing-point clusters, traded on wick-rejection candles during the Tokyo,
  London and New York open windows, **with the higher-timeframe flow only**.
  Higher frequency.
- **Scalper** — momentum-burst continuation on 1m/5m: stacked EMA ribbon,
  pullback to the fast EMA, then an ATR-sized burst candle. Tight stop,
  tight target (1:1.2), hard time stop. Ships with a **paper-trading
  simulator and an explicit spread/slippage/commission model**, because a
  scalp backtest that ignores costs is fiction.

Every signal carries entry, stop-loss and two take-profits. The bot
**never places trades** — it only sends signals (the scalper's paper mode
simulates fills for measurement, it does not touch a broker).

## ⚠️ Honest disclaimer (read this first)

**No trading strategy has 99% accuracy.** Anyone claiming that is lying to
you. Markets are probabilistic. What this bot does instead is implement the
*spirit* of "no mistakes": it uses a strict confluence checklist and **refuses
to signal at all** unless every condition lines up. Most of the time it says
nothing — that silence is the risk management. Expect losing trades; the edge
comes from risk:reward (minimum 1:2) and selectivity, not from being right
every time.

**This is not financial advice. Trade at your own risk. Never risk money you
cannot afford to lose.**

## Walk-forward results (June 2026, honest numbers)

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

### Longer horizons (90d / 180d, 1h entries / 4h trend)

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

Honest read: the edge shrinks as the sample grows, and 30 days of 6 signals
is too small to trust on its own — it just happened to land in a stretch
that suited the strategy. 90d and 180d, with more signals, land closer to
breakeven than the headline 30d number suggests. Treat all three as one
strategy's behavior across different windows of the same few months, not
independent proof of an edge — re-run `--backtest --days N` yourself before
trusting any of these numbers going forward.

### News blackout filter (opt-in, off by default)

`signals.py` can suppress signals during recurring UTC time windows via
`SignalConfig.news_blackout` / `news_blackout_windows` (`--news-blackout` on
the CLI). There is no live economic calendar in this environment, so the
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

### Scalper: built, measured, and **negative net of costs**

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

## How the strategies work

Classic supply & demand zone theory:

1. **Find the base.** A cluster of small-bodied candles (consolidation) where
   big players accumulated orders.
2. **Classify the pattern** around the base:
   - **Drop-Base-Rally (DBR)** → demand zone (reversal)
   - **Rally-Base-Rally (RBR)** → demand zone (continuation)
   - **Rally-Base-Drop (RBD)** → supply zone (reversal)
   - **Drop-Base-Drop (DBD)** → supply zone (continuation)
3. **Score the zone** on:
   - *Departure strength* — how explosively price left the zone
   - *Time at base* — fewer candles = better (unfilled orders)
   - *Freshness* — untouched zones only; a zone is consumed after first retest
4. **Signal on retest.** When price returns and *touches* a fresh,
   high-scoring zone (limit-order style entry at the proximal line) AND the
   confluence filters agree, the bot calls out a signal:
   - Higher-timeframe trend should align with the trade direction;
     counter-trend reversal setups are allowed only for elite zones
     (score ≥ min score + 1.5, tunable via `counter_trend_penalty`)
   - RSI must not contradict the entry (no buying overbought, no selling oversold)
   - Risk:reward to the first target must be at least 1:2
   - Every zone is **one-shot**: once it fires a signal it is consumed,
     win or lose — no revenge entries on the same level

If any check fails → **no signal**. Quality over quantity. Default
timeframes are 1h entries with a 4h trend filter; `--timeframe 15m` gives
more (noisier) setups.

### Levels engine (session-open S&R)

1. **Build levels** from fractal swing highs/lows: 2+ swings clustering at
   the same price (within 0.35 ATR) form a level; more touches = higher score.
2. **Wait for the open.** Signals only fire in the Tokyo (00–03 UTC),
   London (07–10 UTC) and New York (13–16 UTC) open windows
   (`sessions.py`, tunable; set `session_only=False` for 24/7).
3. **Trade the rejection, with the flow.** The candle must pierce the
   level, close back on the right side, and leave a meaningful wick — and
   the 4h trend picks the side: uptrend → BUY support only, downtrend →
   SELL resistance only, flat → both.
4. **First touch after a clean approach** only — no grinding entries. RSI
   guard applies, stop goes beyond the rejection wick, targets at 1:2 / 1:3.

Unlike zones, levels can fire again on a later clean approach.

### Scalper engine (momentum burst, 1m/5m)

Scalping is not the swing engines with smaller numbers — the setup, the
holding time and the cost arithmetic are all different:

1. **Ribbon trend.** EMA 8/13/21 must be stacked (`fast > mid > slow` for
   longs, inverted for shorts) *on the entry timeframe itself*. On 5m the
   only "higher timeframe" that matters is a few candles ago.
2. **Pullback first.** Price must have returned to within 0.35 ATR of the
   fast EMA in the last 6 candles. Entering a move that already ran is the
   fastest way to buy the exact top of a scalp.
3. **Burst trigger.** The signal candle re-accelerates with the ribbon:
   body ≥ 0.7 ATR, closing in the top (or bottom) 65% of its own range. A
   big candle with a weak close is a rejection, not a continuation.
4. **Volatility floor, in cost units.** ATR must exceed 4× the round-turn
   cost. If a typical candle cannot pay the spread several times over, no
   scalp on it can have an edge, so the engine stays silent instead of
   donating to the spread. This is what makes it refuse 1m almost entirely.
5. **Tight stop, tight target, hard time stop.** Stop just beyond the burst
   candle's origin (+0.15 ATR), target at 1:1.2, and the position is closed
   after 12 candles regardless — a continuation that hasn't continued is
   wrong, and holding it only pays more spread.

### Cost model & paper trading

`paper.py` simulates fills rather than assuming them, with deliberately
pessimistic conventions:

- Entry fills at the **next** candle's open (the signal candle has closed by
  the time the bot sees it), plus slippage, plus half the spread.
- Exits pay the other half of the spread plus slippage; commission is
  charged per round turn.
- When one candle's range covers both the stop and the target, **the stop is
  assumed to have been hit first** — intrabar sequence is unknowable from
  OHLC, so the simulation always takes the losing branch.
- If the entry gaps to within 1.5× the round-turn cost of the stop, the
  trade is dropped as unfillable rather than booked with a near-zero risk
  denominator that would manufacture absurd R multiples in both directions.

Every result prints **gross and net side by side**. The gap between them is
the entire question for a scalping strategy, and in this repo's testing that
gap is what killed it.

## Signal format

```
============================================
  XAUUSD SIGNAL — BUY (demand zone retest)
============================================
  Pattern      : Drop-Base-Rally (fresh zone)
  Zone score   : 8.4 / 10
  Entry        : 2372.50
  Stop loss    : 2364.10   (below distal line)
  Take profit 1: 2389.30   (RR 1:2)
  Take profit 2: 2397.70   (RR 1:3)
  Confluence   : HTF trend UP ✓ | RSI 41 ✓ | zone fresh ✓
============================================
```

## Quick start

```bash
pip install -r requirements.txt

# One-shot analysis of current market
python run_bot.py --once

# Live mode: poll every 5 minutes, call out signals as they appear
python run_bot.py --live --interval 300

# Show the current fresh zone map (for manual analysis)
python run_bot.py --zones

# Backtest the zone engine on recent history
python run_bot.py --backtest --days 30

# Longer walk-forward windows (paginates Kraken/OKX automatically)
python run_bot.py --backtest --days 90
python run_bot.py --backtest --days 180

# Resolve the signal journal and show the real-world track record
python run_bot.py --status

# Scalper (opt-in, defaults to 5m). See the honest results above first:
# this engine is NET-NEGATIVE after costs on the data tested.
python run_bot.py --scalp-backtest --days 45   # paper-trade through the cost model
python run_bot.py --scalp --once               # one-shot scalp check
python run_bot.py --scalp --live --interval 60 # live scalp polling
```

## Signal journal & --status

`--once` and `--live` append every signal they fire to a local journal
(`data/signal_journal.jsonl`, one JSON object per line, dedup'd so the same
signal is never logged twice — pass `--no-journal` to opt out). `--status`
walks fresh candle data forward against every still-open journal entry to
see whether it has since hit TP1/TP2 (win) or its stop-loss (loss), updates
the journal in place, and prints a dashboard: open signals, recently
resolved wins/losses, and win rate / expectancy computed purely from
journaled signals.

This is the bot's **real signal-stream track record**, separate from the
`--backtest` numbers above: the backtest replays the strategy over history in
one pass, while the journal only ever contains signals that were actually
called out live, resolved against what the market really did afterwards.
The journal file is runtime state, not source — it's gitignored.

## Data sources (free, no API key)

The feed tries each source in order and uses the first that responds:

1. **yfinance** — `GC=F` gold futures, then `XAUUSD=X` spot
2. **Kraken** — PAXG/USD OHLC (PAXG is tokenized gold; it tracks spot XAU
   within a fraction of a percent and trades 24/7)
3. **OKX** — PAXG/USDT candles

Kraken's OHLC endpoint only ever returns the most recent ~720 bars for a
given interval (no way to page further back), so for `--days` requests
beyond that single call it's skipped in favor of OKX, whose
`history-candles` endpoint genuinely paginates back through PAXG's listed
history. If a request asks for more history than the exchange actually has,
the bot uses what's available and logs how far back it got instead of
lying about the requested range.

For offline use or testing, pass `--csv path/to/data.csv` with columns
`time, open, high, low, close, volume`.

## Telegram alerts (optional)

Set two environment variables and every signal is also pushed to Telegram:

```bash
export TELEGRAM_BOT_TOKEN="123456:ABC-your-bot-token"
export TELEGRAM_CHAT_ID="your-chat-id"
```

## Configuration

All strategy knobs live in `xauusd_bot/config.py` — timeframes, zone scoring
weights, minimum score to signal, RSI bounds, risk:reward targets, ATR
filters.

## Project layout

```
xauusd_bot/
  config.py      # every tunable parameter, documented
  data_feed.py   # candles via yfinance -> Kraken -> OKX, CSV fallback
  indicators.py  # ATR, RSI, EMA — no external TA lib needed
  zones.py       # supply/demand zone detection + scoring
  levels.py      # swing-cluster S&R levels + rejection detection
  scalper.py     # momentum-burst scalp engine (1m/5m, opt-in)
  paper.py       # paper-trading simulator + spread/slippage/commission model
  sessions.py    # Tokyo / London / New York open windows
  signals.py     # confluence engine: setup -> signal or silence
  notifier.py    # console + optional Telegram push
  journal.py     # persistent signal journal + win/loss resolution
  bot.py         # orchestration: once / live / zones / backtest / status / scalp
run_bot.py       # CLI entry point
```
