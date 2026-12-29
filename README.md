# XAUUSD Signal Bot

A Python bot that looks for trade setups in gold (XAUUSD), sends them as signals, and backtests its own strategies. Three engines feed one signal stream:

- **Zones** — institutional supply/demand zones (DBR/RBR/RBD/DBD), fresh
  retests only, one-shot per zone. Low frequency.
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

This is a project I work on in my spare time. Anyone is welcome to improve it: see [Contributing](#contributing).

## What the backtests show

Default setup (1h entries, 4h trend filter):

| Window | Signals | Win rate | Expectancy |
|---|---|---|---|
| 30 days (June 2026) | 6 | 83% | +1.50R |
| 90 days | 27 | 48.1% | +0.44R |
| 180 days | 62 | 35.5% | +0.06R |

**The edge shrinks as the sample grows, and is close to breakeven over 180 days.** The strong 30-day figure is six signals in a favourable month. The scalper was also net-negative after spread, slippage and commission, so it is off by default.

The full write-up, including failed variants and a data bug that skewed an early result, is in [docs/RESEARCH.md](docs/RESEARCH.md).

> This is a research project, not financial advice. The bot never places trades.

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

# Scalper (opt-in, defaults to 5m): see docs/RESEARCH.md first,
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

## Contributing

Ideas, bug reports and pull requests are all welcome. Open an issue to discuss a larger change first. If you change a strategy, please include backtest results over at least 90 days, since shorter windows have been misleading here.

## License

[MIT](LICENSE)
