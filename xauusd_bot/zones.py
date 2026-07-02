"""Supply & demand zone detection and scoring.

A zone is a consolidation ("base") sandwiched between an impulsive leg-in and
an impulsive leg-out. The four classic patterns:

    Drop-Base-Rally  (DBR) -> demand zone, reversal
    Rally-Base-Rally (RBR) -> demand zone, continuation
    Rally-Base-Drop  (RBD) -> supply zone, reversal
    Drop-Base-Drop   (DBD) -> supply zone, continuation

The zone rectangle spans the base candles: for demand, distal = lowest low,
proximal = highest body top; for supply, distal = highest high, proximal =
lowest body bottom. A zone is "fresh" until price trades back into it.
"""

from dataclasses import dataclass, field

import pandas as pd

from .config import ZoneConfig
from .indicators import atr


@dataclass
class Zone:
    kind: str                # "demand" or "supply"
    pattern: str             # "DBR", "RBR", "RBD", "DBD"
    proximal: float          # edge price touches first on retest
    distal: float            # far edge (stop-loss side)
    base_start: int          # iloc index of first base candle
    base_end: int            # iloc index of last base candle
    created_at: pd.Timestamp = None
    score: float = 0.0
    fresh: bool = True
    first_touch: int | None = None  # iloc index of first retest, if any
    notes: list = field(default_factory=list)

    @property
    def height(self) -> float:
        return abs(self.proximal - self.distal)

    def contains(self, price: float) -> bool:
        lo, hi = sorted((self.proximal, self.distal))
        return lo <= price <= hi


def _is_base_candle(row, base_body_ratio: float) -> bool:
    rng = row["high"] - row["low"]
    if rng <= 0:
        return True
    return abs(row["close"] - row["open"]) / rng <= base_body_ratio


def _is_impulse(row, candle_atr: float, impulse_atr_mult: float) -> int:
    """Return +1 for bullish impulse, -1 for bearish impulse, 0 otherwise."""
    body = row["close"] - row["open"]
    if abs(body) >= impulse_atr_mult * candle_atr:
        return 1 if body > 0 else -1
    return 0


def detect_zones(df: pd.DataFrame, cfg: ZoneConfig) -> list[Zone]:
    """Scan a candle DataFrame (open/high/low/close) for S/D zones.

    Returns zones sorted newest-first, freshness already evaluated against
    the candles that followed each zone.
    """
    if len(df) < 20:
        return []

    df = df.reset_index(drop=False)
    atr_series = atr(df)
    zones: list[Zone] = []
    n = len(df)
    i = 1

    while i < n - 2:
        candle_atr = atr_series.iloc[i]
        if pd.isna(candle_atr) or candle_atr <= 0:
            i += 1
            continue

        leg_in = _is_impulse(df.iloc[i - 1], candle_atr, cfg.impulse_atr_mult)
        if leg_in == 0 or not _is_base_candle(df.iloc[i], cfg.base_body_ratio):
            i += 1
            continue

        # Collect consecutive base candles.
        j = i
        while (
            j < n - 1
            and j - i + 1 <= cfg.max_base_candles
            and _is_base_candle(df.iloc[j], cfg.base_body_ratio)
        ):
            j += 1
        base = df.iloc[i:j]
        if len(base) == 0 or len(base) > cfg.max_base_candles or j >= n:
            i += 1
            continue

        leg_out = _is_impulse(df.iloc[j], candle_atr, cfg.impulse_atr_mult)
        if leg_out == 0:
            i += 1
            continue

        if leg_out > 0:  # departure up -> demand
            kind = "demand"
            pattern = "DBR" if leg_in < 0 else "RBR"
            distal = float(base["low"].min())
            proximal = float(base[["open", "close"]].max(axis=1).max())
        else:            # departure down -> supply
            kind = "supply"
            pattern = "RBD" if leg_in > 0 else "DBD"
            distal = float(base["high"].max())
            proximal = float(base[["open", "close"]].min(axis=1).min())

        zone = Zone(
            kind=kind,
            pattern=pattern,
            proximal=proximal,
            distal=distal,
            base_start=i,
            base_end=j - 1,
            created_at=df.iloc[j].get("time", None) or df.iloc[j].get("index", None),
        )

        if zone.height <= 0 or zone.height > cfg.max_zone_height_atr * candle_atr:
            i = j
            continue
        if n - 1 - zone.base_end > cfg.max_zone_age_candles:
            i = j
            continue

        _score_zone(zone, df, atr_series, cfg)
        _evaluate_freshness(zone, df)
        zones.append(zone)
        i = j + 1

    zones.sort(key=lambda z: z.base_end, reverse=True)
    return zones


def _score_zone(zone: Zone, df: pd.DataFrame, atr_series: pd.Series, cfg: ZoneConfig):
    """Score 0-10: departure strength (0-4), time at base (0-3), zone
    tightness relative to ATR (0-3)."""
    score = 0.0
    candle_atr = atr_series.iloc[zone.base_end]

    # Departure strength: how far did the leg-out travel vs zone height?
    after = df.iloc[zone.base_end + 1 : zone.base_end + 6]
    if len(after) > 0 and zone.height > 0:
        if zone.kind == "demand":
            travel = after["high"].max() - zone.proximal
        else:
            travel = zone.proximal - after["low"].min()
        departure_mult = travel / zone.height
        if departure_mult >= cfg.min_departure_mult:
            score += min(4.0, 4.0 * departure_mult / (2 * cfg.min_departure_mult))
            zone.notes.append(f"departure {departure_mult:.1f}x zone height")
        else:
            zone.notes.append("weak departure")

    # Time at base: 1 candle = 3 pts, decaying with each extra candle.
    base_len = zone.base_end - zone.base_start + 1
    score += max(0.0, 3.0 - (base_len - 1) * 0.75)
    zone.notes.append(f"{base_len}-candle base")

    # Tightness: thinner zones (relative to ATR) = better risk definition.
    if candle_atr > 0:
        tightness = zone.height / candle_atr
        score += max(0.0, 3.0 * (1 - tightness / cfg.max_zone_height_atr))

    zone.score = round(min(10.0, score), 1)


def _evaluate_freshness(zone: Zone, df: pd.DataFrame):
    """A zone is consumed the first time price trades back into it after the
    departure. We skip the first few candles of the leg-out itself."""
    start = zone.base_end + 3
    after = df.iloc[start:]
    if len(after) == 0:
        return
    if zone.kind == "demand":
        touches = after.index[after["low"] <= zone.proximal]
    else:
        touches = after.index[after["high"] >= zone.proximal]
    if len(touches) > 0:
        zone.fresh = False
        zone.first_touch = int(touches[0])
