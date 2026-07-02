# XAUUSD Supply & Demand Signal Bot

A **signal-only** trading agent for XAUUSD (Gold vs USD). It watches price,
detects institutional supply and demand zones, and calls out **BUY / SELL
signals** with entry, stop-loss and take-profit levels. It **never places
trades** — it only sends signals.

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

## How the strategy works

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
```

## Data sources (free, no API key)

The feed tries each source in order and uses the first that responds:

1. **yfinance** — `GC=F` gold futures, then `XAUUSD=X` spot
2. **Kraken** — PAXG/USD OHLC (PAXG is tokenized gold; it tracks spot XAU
   within a fraction of a percent and trades 24/7)
3. **OKX** — PAXG/USDT candles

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
  data_feed.py   # XAUUSD candles via yfinance (GC=F / XAUUSD=X), CSV fallback
  indicators.py  # ATR, RSI, EMA — no external TA lib needed
  zones.py       # supply/demand zone detection + scoring
  signals.py     # confluence engine: zone retest -> signal or silence
  notifier.py    # console + optional Telegram push
  bot.py         # orchestration: once / live / backtest modes
run_bot.py       # CLI entry point
```
