"""Horizontal support & resistance levels from swing points.

Unlike supply/demand zones (one-shot, consumed on first retest), S&R levels
are validated BY repeated touches: a price where 2+ swing highs/lows cluster
is a level the market respects. The strategy trades the bounce: price comes
back to a level after being away, pierces it with a wick, and closes back on
the right side — a rejection.
"""

from dataclasses import dataclass, field

import pandas as pd

from .config import LevelConfig
from .indicators import atr


@dataclass
class Level:
    price: float
    touches: int             # number of swing points forming the level
    last_swing: int          # iloc index of the most recent forming swing
    swing_prices: list = field(default_factory=list)

    @property
    def score(self) -> float:
        """0-10: touch count dominates; 2 touches = 5, each extra +1.5."""
        return round(min(10.0, 5.0 + 1.5 * (self.touches - 2)), 1)


def _swing_points(df: pd.DataFrame, k: int) -> tuple[list, list]:
    """Fractal swings: bar whose high/low is the extreme of k bars each side."""
    highs, lows = [], []
    h, l = df["high"].values, df["low"].values
    for i in range(k, len(df) - k):
        if h[i] == h[i - k : i + k + 1].max():
            highs.append((i, float(h[i])))
        if l[i] == l[i - k : i + k + 1].min():
            lows.append((i, float(l[i])))
    return highs, lows


def detect_levels(df: pd.DataFrame, cfg: LevelConfig) -> list[Level]:
    """Cluster swing highs and lows into horizontal levels."""
    if len(df) < 2 * cfg.swing_lookback + 5:
        return []
    df = df.reset_index(drop=True)
    cur_atr = float(atr(df).iloc[-1])
    if not cur_atr or pd.isna(cur_atr):
        return []

    highs, lows = _swing_points(df, cfg.swing_lookback)
    swings = sorted(highs + lows, key=lambda s: s[1])
    if not swings:
        return []

    # Cluster against the running cluster mean (not the last member) so
    # nearby swings merge without chaining across the whole range.
    tol = cfg.cluster_atr_mult * cur_atr
    levels: list[Level] = []
    cluster: list[tuple] = [swings[0]]
    for s in swings[1:]:
        mean = sum(p for _, p in cluster) / len(cluster)
        if abs(s[1] - mean) <= tol:
            cluster.append(s)
        else:
            levels.append(_make_level(cluster))
            cluster = [s]
    levels.append(_make_level(cluster))

    n = len(df)
    return [
        lv
        for lv in levels
        if lv.touches >= cfg.min_touches
        and n - lv.last_swing <= cfg.max_level_age_candles
    ]


def _make_level(cluster: list[tuple]) -> Level:
    prices = [p for _, p in cluster]
    return Level(
        price=sum(prices) / len(prices),
        touches=len(cluster),
        last_swing=max(i for i, _ in cluster),
        swing_prices=prices,
    )


def is_rejection(candle: pd.Series, level: float, side: str, wick_ratio: float) -> bool:
    """Did this candle pierce the level and close back on the right side?

    side='BUY'  : support bounce — low pierces level, close back above it,
                  lower wick is a meaningful share of the candle range.
    side='SELL' : resistance rejection, mirrored.
    """
    rng = float(candle["high"]) - float(candle["low"])
    if rng <= 0:
        return False
    body_lo = min(float(candle["open"]), float(candle["close"]))
    body_hi = max(float(candle["open"]), float(candle["close"]))
    if side == "BUY":
        pierced = float(candle["low"]) <= level
        closed_back = float(candle["close"]) > level
        wick = (body_lo - float(candle["low"])) / rng
    else:
        pierced = float(candle["high"]) >= level
        closed_back = float(candle["close"]) < level
        wick = (float(candle["high"]) - body_hi) / rng
    return pierced and closed_back and wick >= wick_ratio


def approached_fresh(df: pd.DataFrame, level: float, side: str, lookback: int) -> bool:
    """True if price stayed away from the level for `lookback` candles before
    the current one — filters out grinding along a level (only the first
    touch after a clean approach is a tradeable bounce)."""
    if len(df) < lookback + 2:
        return False
    window = df.iloc[-(lookback + 1) : -1]
    if side == "BUY":
        return bool((window["low"] > level).all())
    return bool((window["high"] < level).all())
