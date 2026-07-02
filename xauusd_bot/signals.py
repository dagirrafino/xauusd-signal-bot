"""Confluence engine: turn a fresh-zone retest into a signal — or silence.

Checklist for a signal to fire (ALL must pass):
  1. Price is trading inside a FRESH supply or demand zone right now
  2. Zone quality score >= min_zone_score
  3. Higher-timeframe trend agrees with the trade direction (EMA fast vs slow)
  4. RSI does not contradict the entry
  5. Risk:reward to TP1 is achievable (>= tp1_rr by construction)

Any failure -> no signal. The bot's edge is selectivity, not clairvoyance.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone

import pandas as pd

from .config import BotConfig
from .indicators import atr, ema, rsi
from .zones import Zone, detect_zones

PATTERN_NAMES = {
    "DBR": "Drop-Base-Rally",
    "RBR": "Rally-Base-Rally",
    "RBD": "Rally-Base-Drop",
    "DBD": "Drop-Base-Drop",
}


@dataclass
class Signal:
    side: str                # "BUY" or "SELL"
    price: float
    entry: float
    stop_loss: float
    tp1: float
    tp2: float
    zone: Zone
    rsi_value: float
    htf_trend: str
    time: datetime
    confluence: list = field(default_factory=list)

    def format(self) -> str:
        p = PATTERN_NAMES.get(self.zone.pattern, self.zone.pattern)
        lines = [
            "=" * 46,
            f"  XAUUSD SIGNAL — {self.side} "
            f"({'demand' if self.side == 'BUY' else 'supply'} zone retest)",
            "=" * 46,
            f"  Time         : {self.time:%Y-%m-%d %H:%M} UTC",
            f"  Pattern      : {p} (fresh zone)",
            f"  Zone score   : {self.zone.score} / 10",
            f"  Entry        : {self.entry:.2f}",
            f"  Stop loss    : {self.stop_loss:.2f}",
            f"  Take profit 1: {self.tp1:.2f}   (RR 1:2)",
            f"  Take profit 2: {self.tp2:.2f}   (RR 1:3)",
            f"  Confluence   : {' | '.join(self.confluence)}",
            "=" * 46,
            "  Signal only — not financial advice. Manage your own risk.",
        ]
        return "\n".join(lines)


def htf_trend_direction(htf_df: pd.DataFrame, cfg: BotConfig) -> str:
    """'UP', 'DOWN', or 'FLAT' from higher-timeframe EMA cross."""
    fast = ema(htf_df["close"], cfg.signals.htf_ema_fast).iloc[-1]
    slow = ema(htf_df["close"], cfg.signals.htf_ema_slow).iloc[-1]
    if fast > slow * 1.0005:
        return "UP"
    if fast < slow * 0.9995:
        return "DOWN"
    return "FLAT"


def zone_key(zone: Zone) -> tuple:
    """Stable identity for a zone across re-detections."""
    return (zone.kind, round(zone.proximal, 2), round(zone.distal, 2))


def evaluate(
    ltf_df: pd.DataFrame,
    htf_df: pd.DataFrame,
    cfg: BotConfig,
    exclude: set | None = None,
) -> tuple[Signal | None, list[str]]:
    """Evaluate current market state. Returns (signal_or_None, reasons).

    `reasons` explains why the bot stayed silent, for transparency.
    `exclude` holds zone_key()s that already produced a signal — a zone is
    one-shot: once it fires it is consumed, win or lose.
    """
    reasons: list[str] = []
    scfg = cfg.signals
    exclude = exclude or set()

    # Detect zones on history EXCLUDING the live candle, so a zone whose
    # first retest is happening right now still counts as fresh.
    history = ltf_df.iloc[:-1]
    current = ltf_df.iloc[-1]
    price = float(current["close"])

    zones = detect_zones(history, cfg.zones)
    if not zones:
        return None, ["no supply/demand zones detected in lookback window"]

    # Signal-eligible: never retested, or first retest happened within the
    # grace window (a wick touch a candle or two ago still counts).
    n_hist = len(history)
    eligible = [
        z
        for z in zones
        if z.score >= scfg.min_zone_score
        and zone_key(z) not in exclude
        and (z.fresh or (z.first_touch is not None and n_hist - z.first_touch <= scfg.retest_grace_candles))
    ]
    if not eligible:
        return None, [
            f"{len(zones)} zones found, none both fresh and scoring >= "
            f"{scfg.min_zone_score}"
        ]

    # The current candle "activates" a zone when its range reaches the
    # proximal line without closing through the distal line (limit-order
    # style entry at the zone edge).
    lo, hi = float(current["low"]), float(current["high"])
    active = []
    for z in eligible:
        if z.kind == "demand":
            if lo <= z.proximal and price > min(z.proximal, z.distal):
                active.append(z)
        else:
            if hi >= z.proximal and price < max(z.proximal, z.distal):
                active.append(z)
    if not active:
        nearest = min(
            eligible, key=lambda z: abs(price - z.proximal)
        )
        return None, [
            f"price {price:.2f} not touching any fresh zone; nearest is a "
            f"{nearest.kind} zone ({nearest.pattern}, score {nearest.score}) "
            f"at {nearest.proximal:.2f}"
        ]

    zone = max(active, key=lambda z: z.score)
    side = "BUY" if zone.kind == "demand" else "SELL"
    confluence = [f"fresh {zone.kind} zone ✓", f"score {zone.score}/10 ✓"]

    # Higher-timeframe trend filter.
    trend = htf_trend_direction(htf_df, cfg)
    wants = "UP" if side == "BUY" else "DOWN"
    if trend == wants:
        confluence.append(f"HTF trend {trend} ✓")
    elif scfg.require_htf_trend:
        return None, [
            f"in fresh {zone.kind} zone but HTF trend is {trend}, "
            f"need {wants} — skipping"
        ]
    elif zone.score < scfg.min_zone_score + scfg.counter_trend_penalty:
        return None, [
            f"counter-trend setup (HTF {trend}) needs zone score >= "
            f"{scfg.min_zone_score + scfg.counter_trend_penalty:.1f}, "
            f"zone has {zone.score} — skipping"
        ]
    else:
        confluence.append(f"HTF trend {trend} (counter-trend, elite zone)")

    # RSI guard.
    rsi_val = float(rsi(ltf_df["close"], scfg.rsi_period).iloc[-1])
    if side == "BUY" and rsi_val > scfg.rsi_buy_max:
        return None, [f"in demand zone but RSI {rsi_val:.0f} > {scfg.rsi_buy_max:.0f} (overbought) — skipping"]
    if side == "SELL" and rsi_val < scfg.rsi_sell_min:
        return None, [f"in supply zone but RSI {rsi_val:.0f} < {scfg.rsi_sell_min:.0f} (oversold) — skipping"]
    confluence.append(f"RSI {rsi_val:.0f} ✓")

    # Risk model: stop beyond the distal line with an ATR buffer,
    # targets at fixed risk:reward multiples.
    cur_atr = float(atr(ltf_df).iloc[-1])
    buffer = scfg.sl_atr_buffer * cur_atr
    # Enter at the proximal line (where a limit order at the zone edge fills).
    entry = zone.proximal
    if side == "BUY":
        stop = zone.distal - buffer
        risk = entry - stop
        tp1, tp2 = entry + scfg.tp1_rr * risk, entry + scfg.tp2_rr * risk
    else:
        stop = zone.distal + buffer
        risk = stop - entry
        tp1, tp2 = entry - scfg.tp1_rr * risk, entry - scfg.tp2_rr * risk

    if risk <= 0:
        return None, ["degenerate risk (entry beyond stop) — skipping"]

    ts = current.get("time")
    if not isinstance(ts, (datetime, pd.Timestamp)):
        ts = datetime.now(timezone.utc)

    return (
        Signal(
            side=side,
            price=price,
            entry=round(entry, 2),
            stop_loss=round(stop, 2),
            tp1=round(tp1, 2),
            tp2=round(tp2, 2),
            zone=zone,
            rsi_value=rsi_val,
            htf_trend=trend,
            time=ts,
            confluence=confluence,
        ),
        [],
    )
