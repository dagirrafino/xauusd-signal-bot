# XAUUSD Signal Bot

A Python bot that looks for trade setups in gold (XAUUSD), sends them as signals and backtests its own strategies. It never places trades.

This is a project I work on in my spare time. Anyone is welcome to improve it: see [Contributing](#contributing).

## Results

Default setup, 1h entries with a 4h trend filter:

| Window | Signals | Win rate | Expectancy |
|---|---|---|---|
| 30 days (June 2026) | 6 | 83% | +1.50R |
| 90 days | 27 | 48.1% | +0.44R |
| 180 days | 62 | 35.5% | +0.06R |

**Over 180 days the strategy is close to breakeven.** The 30-day figure comes from only six signals. These backtests do not include spread or commission.

The scalper does include costs and loses money after them, so it is off by default. [docs/RESEARCH.md](docs/RESEARCH.md) has the full results, including the variants that failed.

## Quick start

Needs Python 3.10 or newer.

```bash
pip install -r requirements.txt

python run_bot.py --once                  # analyse the market now
python run_bot.py --live --interval 300   # check every 5 minutes
python run_bot.py --zones                 # list current zones and levels
python run_bot.py --backtest --days 90    # replay the strategy on history
python run_bot.py --status                # results of signals sent so far
```

The scalper has its own commands:

```bash
python run_bot.py --scalp-backtest --days 45
python run_bot.py --scalp --live --interval 60
```

## Example signal

```
==============================================
  XAUUSD SIGNAL: BUY
==============================================
  Time         : 2026-06-12 08:00 UTC
  Setup        : Drop-Base-Rally (fresh zone retest)
  Score        : 8.4 / 10
  Entry        : 2372.50
  Stop loss    : 2364.10
  Take profit 1: 2389.30   (RR 1:2.0)
  Take profit 2: 2397.70   (RR 1:3.0)
  Confluence   : fresh demand zone | score 8.4/10 | HTF trend UP | RSI 41
==============================================
```

The values are made up to show the format.

## Strategies

**Zones.** Finds short consolidations between two strong moves and marks them as supply or demand zones. Each zone gets a score from 0 to 10 for departure strength, time spent in the base and tightness. The bot signals the first time price returns to a zone that scores at least 7. Trades against the 4h trend need a higher score, and each zone is used once.

**Levels.** Groups nearby swing highs and lows into support and resistance levels. It signals when a candle pierces a level and closes back on the right side, during the first hours of the Tokyo, London or New York session, and never against the 4h trend.

**Scalper (off by default).** Trades strong 1m or 5m candles that continue a short-term trend after a pullback. It skips the market when a typical candle is small compared with trading costs, and closes every trade after 12 candles.

All thresholds are in [`xauusd_bot/config.py`](xauusd_bot/config.py).

## How the scalper is tested

The paper-trading simulator in [`paper.py`](xauusd_bot/paper.py) charges spread, slippage and commission on every trade. Entries fill at the next candle's open. If one candle touches both the stop and the target, it counts as a loss.

## Data

The bot uses the first source that responds, and none of them need an API key:

1. yfinance: gold futures (`GC=F`), then spot
2. Kraken: PAXG/USD, a gold-backed token
3. OKX: PAXG/USDT, used for longer history

To work offline, pass `--csv file.csv` with the columns `time, open, high, low, close, volume`.

## Telegram alerts

Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` to receive signals on Telegram as well.

## Tests

```bash
pip install pytest
pytest
```

## Contributing

Ideas, bug reports and pull requests are welcome. Please open an issue before starting a larger change. If you change a strategy, include backtest results over at least 90 days.

## License

[MIT](LICENSE). This is a research project, not financial advice.
