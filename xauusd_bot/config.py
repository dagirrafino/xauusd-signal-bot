"""Strategy parameters."""

from dataclasses import dataclass, field


@dataclass
class DataConfig:
    # yfinance tickers tried in order. GC=F (gold futures) has the most
    # reliable intraday data; XAUUSD=X is spot gold.
    tickers: tuple = ("GC=F", "XAUUSD=X")
    # Timeframe for zones, levels and entries. See docs/RESEARCH.md for how
    # 1h compares with 15m.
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
    # total range (a small body means indecision).
    base_body_ratio: float = 0.40
    # Max number of candles allowed in a base.
    max_base_candles: int = 5
    # A leg-in / leg-out candle must have a body >= this multiple of ATR
    # to count as an impulsive move.
    impulse_atr_mult: float = 1.0
    # The leg-out must travel at least this multiple of the zone height
    # before we call it a valid departure.
    min_departure_mult: float = 1.5
    # Zones taller than this multiple of ATR are ignored.
    max_zone_height_atr: float = 2.5
    # Zones older than this many candles are stale and dropped.
    max_zone_age_candles: int = 400


@dataclass
class LevelConfig:
    """Session-open support & resistance bounce strategy."""

    # Fractal swing detection: extreme of this many bars each side.
    swing_lookback: int = 3
    # Swings within this many ATRs of the cluster mean merge into one level.
    cluster_atr_mult: float = 0.35
    # A level needs at least this many swing touches to be tradeable.
    min_touches: int = 2
    # Levels whose newest forming swing is older than this are stale.
    max_level_age_candles: int = 500
    # Rejection candle: wick beyond the level must be >= this share of the
    # candle's full range.
    rejection_wick_ratio: float = 0.30
    # Price must have stayed away from the level for this many candles
    # before the bounce.
    fresh_approach_candles: int = 8
    # Only fire during Tokyo/London/New York open windows (see sessions.py).
    session_only: bool = True
    # Only trade with the higher-timeframe trend: BUY needs UP or FLAT, SELL
    # needs DOWN or FLAT.
    trend_filter: bool = True
    # Stop-loss: beyond the rejection wick, plus this many ATRs.
    sl_atr_buffer: float = 0.35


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
    counter_trend_penalty: float = 2.5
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
    # Recurring UTC blackout windows to suppress signals around scheduled
    # news such as CPI or NFP: (weekday or None for every day, start, end),
    # with 0 = Monday. The list is static, so edit it before a week with a
    # major release.
    news_blackout: bool = False
    news_blackout_windows: tuple = (
        (2, "13:15", "13:45"),  # example: Wed US CPI print, ~13:30 UTC
        (4, "13:15", "13:45"),  # example: Fri US NFP print, ~13:30 UTC
    )


@dataclass
class CostConfig:
    """Round-turn trading costs, in price units (USD per ounce for XAUUSD).

    The defaults are on the high side for a retail gold account.
    """

    # Bid/ask spread. Retail XAUUSD is typically 0.20-0.40 in normal
    # conditions and much wider around news.
    spread: float = 0.30
    # Extra adverse fill per side, beyond the spread.
    slippage: float = 0.05
    # Commission per round turn, in price units.
    commission: float = 0.10

    @property
    def round_turn_cost(self) -> float:
        """Total cost of getting in and back out once."""
        return self.spread + 2 * self.slippage + self.commission


@dataclass
class ScalperConfig:
    """Momentum-burst scalping on 1m/5m."""

    # EMA ribbon on the entry timeframe. Stacked fast>mid>slow = uptrend.
    ema_fast: int = 8
    ema_mid: int = 13
    ema_slow: int = 21
    atr_period: int = 14
    rsi_period: int = 14
    # No BUY above rsi_buy_max, no SELL below rsi_sell_min.
    rsi_buy_max: float = 75.0
    rsi_sell_min: float = 25.0
    # Trigger candle: body >= this many ATRs, closing in the top (bottom)
    # share of its own range.
    burst_atr_mult: float = 0.7
    burst_close_pos: float = 0.65
    # Require a pullback to the fast EMA within this many candles before the
    # burst.
    pullback_lookback: int = 6
    pullback_atr: float = 0.35
    # Stop beyond the burst candle's origin, plus this ATR buffer.
    sl_atr_buffer: float = 0.15
    # Reject setups whose stop is further than this many ATRs away.
    max_risk_atr: float = 1.6
    # Scalp targets.
    tp1_rr: float = 1.2
    tp2_rr: float = 2.0
    # Volatility floor: ATR must exceed this multiple of the round-turn
    # cost.
    min_atr_cost_mult: float = 4.0
    # The TP1 distance must be at least this multiple of the round-turn
    # cost, checked per signal after the stop distance is known.
    min_edge_cost_mult: float = 2.0
    # Skip a fill whose remaining risk is below this multiple of the
    # round-turn cost, which happens when the open gaps toward the stop.
    min_fill_risk_cost_mult: float = 1.5
    # Close the trade after this many candles.
    max_hold_candles: int = 12
    # Scalp only during liquid session windows (see sessions.py).
    session_only: bool = True
    session_windows: dict | None = None


@dataclass
class PaperConfig:
    """Simulated account for paper trading."""

    starting_equity: float = 10_000.0
    # Fraction of equity risked per trade (0.005 = 0.5%).
    risk_per_trade: float = 0.005


@dataclass
class BotConfig:
    data: DataConfig = field(default_factory=DataConfig)
    zones: ZoneConfig = field(default_factory=ZoneConfig)
    levels: LevelConfig = field(default_factory=LevelConfig)
    signals: SignalConfig = field(default_factory=SignalConfig)
    scalper: ScalperConfig = field(default_factory=ScalperConfig)
    costs: CostConfig = field(default_factory=CostConfig)
    paper: PaperConfig = field(default_factory=PaperConfig)
    # Which engines run: "zones", "levels" and/or "scalp".
    strategies: tuple = ("zones", "levels")
    # Live-mode polling interval in seconds.
    poll_seconds: int = 300


DEFAULT_CONFIG = BotConfig()
