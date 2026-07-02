"""Every tunable strategy parameter, in one place.

The defaults are deliberately strict: the bot is designed to stay silent
unless a setup scores highly on every confluence check. Loosen these and you
will get more signals of lower quality.
"""

from dataclasses import dataclass, field


@dataclass
class DataConfig:
    # yfinance tickers tried in order. GC=F (gold futures) has the most
    # reliable intraday data; XAUUSD=X is spot gold.
    tickers: tuple = ("GC=F", "XAUUSD=X")
    # Trading timeframe used to detect zones and entries. 1h gives fewer,
    # higher-quality callouts; drop to 15m for more (noisier) setups.
    interval: str = "1h"
    # Higher timeframe used for trend confluence.
    htf_interval: str = "4h"
    # How much history to pull for zone detection.
    lookback_days: int = 30
    # Optional CSV fallback (columns: time, open, high, low, close, volume).
    csv_path: str | None = None


@dataclass
class ZoneConfig:
    # A candle is a "base" candle when its body is <= this fraction of its
    # total range (small body = indecision = orders being accumulated).
    base_body_ratio: float = 0.40
    # Max number of candles allowed in a base. Long bases leak orders.
    max_base_candles: int = 5
    # A leg-in / leg-out candle must have a body >= this multiple of ATR
    # to count as an impulsive move.
    impulse_atr_mult: float = 1.0
    # The leg-out must travel at least this multiple of the zone height
    # before we call it a valid departure.
    min_departure_mult: float = 1.5
    # Zones taller than this multiple of ATR are too sloppy to trade.
    max_zone_height_atr: float = 2.5
    # Zones older than this many candles are stale and dropped.
    max_zone_age_candles: int = 400


@dataclass
class SignalConfig:
    # Minimum zone quality score (0-10) required to even consider a signal.
    min_zone_score: float = 7.0
    # RSI guards: no BUY above rsi_buy_max, no SELL below rsi_sell_min.
    rsi_period: int = 14
    rsi_buy_max: float = 60.0
    rsi_sell_min: float = 40.0
    # Higher-timeframe trend filter: EMA fast must be on the right side of
    # EMA slow for the trade direction.
    htf_ema_fast: int = 21
    htf_ema_slow: int = 50
    # Require HTF trend alignment. DBR/RBD are reversal patterns, so at the
    # moment of retest the trend is usually still against the trade; with
    # this False, counter-trend signals are allowed but must clear a higher
    # zone-score bar (min_zone_score + counter_trend_penalty).
    require_htf_trend: bool = False
    counter_trend_penalty: float = 1.5
    # Stop-loss buffer beyond the distal line, in ATR multiples.
    sl_atr_buffer: float = 0.25
    # Take-profit targets as risk:reward multiples.
    tp1_rr: float = 2.0
    tp2_rr: float = 3.0
    # Cooldown: after signalling on a zone it is consumed; also do not
    # signal more than once per this many minutes overall.
    signal_cooldown_min: int = 60
    # A zone whose first retest happened within the last N candles still
    # counts as signal-eligible (retests often wick in between polls).
    retest_grace_candles: int = 2


@dataclass
class BotConfig:
    data: DataConfig = field(default_factory=DataConfig)
    zones: ZoneConfig = field(default_factory=ZoneConfig)
    signals: SignalConfig = field(default_factory=SignalConfig)
    # Live-mode polling interval in seconds.
    poll_seconds: int = 300


DEFAULT_CONFIG = BotConfig()
