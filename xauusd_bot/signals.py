"""Confluence engine: turn a setup into a signal — or silence.

Two engines feed one Signal type:

ZONES (patient, one-shot):
  1. Price touches a FRESH supply or demand zone (limit entry at proximal)
  2. Zone quality score >= min_zone_score
  3. HTF trend agrees, or the zone is elite enough for counter-trend
  4. RSI does not contradict the entry
  5. A zone that fires is consumed forever, win or lose

LEVELS (session-open S&R bounces, higher frequency):
  1. Inside a Tokyo / London / New York open window (configurable)
  2. Price bounces off a level formed by 2+ swing points: pierce + wick
     rejection + close back on the right side
  3. First touch after a clean approach (no grinding along the level)
  4. RSI guard, same as zones

Any failure -> no signal. The bot's edge is selectivity, not clairvoyance.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone

import pandas as pd

from .config import BotConfig
from .indicators import atr, ema, rsi
from .levels import approached_fresh, detect_levels, is_rejection
from .sessions import session_open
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
    strategy: str            # "zone" or "level"
    setup: str               # human description of the setup
    score: float             # setup quality 0-10
    price: float
    entry: float
    stop_loss: float
    tp1: float
    tp2: float
    key: tuple               # dedup identity (consumed after firing)
    rsi_value: float
    htf_trend: str
    time: datetime
    confluence: list = field(default_factory=list)

    def format(self) -> str:
        lines = [
            "=" * 46,
            f"  XAUUSD SIGNAL — {self.side}",
            "=" * 46,
            f"  Time         : {self.time:%Y-%m-%d %H:%M} UTC",
            f"  Setup        : {self.setup}",
            f"  Score        : {self.score} / 10",
            f"  Entry        : {self.entry:.2f}",
            f"  Stop loss    : {self.stop_loss:.2f}",
            f"  Take profit 1: {self.tp1:.2f}   (RR 1:2)",
            f"  Take profit 2: {self.tp2:.2f}   (RR 1:3)",
            f"  Confluence   : {' | '.join(self.confluence)}",
            "=" * 46,
            "  Signal only — not financial advice. Manage your own risk.",
        ]
        return "\n".join(lines)


def walk_outcome(
    df: pd.DataFrame,
    t: int,
    side: str,
    stop_loss: float,
    tp1: float,
    tp2: float | None = None,
) -> tuple[str, str | None, int]:
    """Walk candles forward from index t: has price since hit stop-loss
    (LOSS) or a take-profit (WIN), or is it still OPEN? Shared by
    --backtest's scoring and the journal's --status resolution.

    On the entry candle (index t) only the stop check is safe: the target
    may have already been reached before the limit/market entry filled.
    """
    for f in range(t, len(df)):
        hi, lo = float(df["high"].iloc[f]), float(df["low"].iloc[f])
        if side == "BUY":
            if lo <= stop_loss:
                return "LOSS", None, f
            if f > t:
                if tp2 is not None and hi >= tp2:
                    return "WIN", "TP2", f
                if hi >= tp1:
                    return "WIN", "TP1", f
        else:
            if hi >= stop_loss:
                return "LOSS", None, f
            if f > t:
                if tp2 is not None and lo <= tp2:
                    return "WIN", "TP2", f
                if lo <= tp1:
                    return "WIN", "TP1", f
    return "OPEN", None, len(df) - 1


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
    return ("zone", zone.kind, round(zone.proximal, 2), round(zone.distal, 2))


def _candle_time(current: pd.Series) -> datetime:
    ts = current.get("time")
    if not isinstance(ts, (datetime, pd.Timestamp)):
        ts = datetime.now(timezone.utc)
    return ts


def _rsi_guard(side: str, ltf_df: pd.DataFrame, scfg, context: str) -> tuple[float, str | None]:
    rsi_val = float(rsi(ltf_df["close"], scfg.rsi_period).iloc[-1])
    if side == "BUY" and rsi_val > scfg.rsi_buy_max:
        return rsi_val, f"{context} but RSI {rsi_val:.0f} > {scfg.rsi_buy_max:.0f} (overbought) — skipping"
    if side == "SELL" and rsi_val < scfg.rsi_sell_min:
        return rsi_val, f"{context} but RSI {rsi_val:.0f} < {scfg.rsi_sell_min:.0f} (oversold) — skipping"
    return rsi_val, None


def _targets(side: str, entry: float, stop: float, scfg) -> tuple[float, float, float]:
    if side == "BUY":
        risk = entry - stop
        return risk, entry + scfg.tp1_rr * risk, entry + scfg.tp2_rr * risk
    risk = stop - entry
    return risk, entry - scfg.tp1_rr * risk, entry - scfg.tp2_rr * risk


def evaluate(
    ltf_df: pd.DataFrame,
    htf_df: pd.DataFrame,
    cfg: BotConfig,
    exclude: set | None = None,
) -> tuple[Signal | None, list[str]]:
    """Run every enabled strategy. Returns (signal_or_None, reasons).

    `reasons` explains why the bot stayed silent, for transparency.
    `exclude` holds Signal.key values that already fired.
    """
    exclude = exclude or set()
    reasons: list[str] = []

    for strategy in cfg.strategies:
        if strategy == "zones":
            sig, why = evaluate_zones(ltf_df, htf_df, cfg, exclude)
        elif strategy == "levels":
            sig, why = evaluate_levels(ltf_df, htf_df, cfg, exclude)
        else:
            continue
        if sig:
            return sig, []
        reasons.extend(f"[{strategy}] {r}" for r in why)
    return None, reasons


def evaluate_zones(
    ltf_df: pd.DataFrame,
    htf_df: pd.DataFrame,
    cfg: BotConfig,
    exclude: set,
) -> tuple[Signal | None, list[str]]:
    scfg = cfg.signals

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
        nearest = min(eligible, key=lambda z: abs(price - z.proximal))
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

    rsi_val, veto = _rsi_guard(side, ltf_df, scfg, f"in {zone.kind} zone")
    if veto:
        return None, [veto]
    confluence.append(f"RSI {rsi_val:.0f} ✓")

    # Risk model: limit entry at the proximal line, stop beyond the distal
    # line with an ATR buffer, targets at fixed risk:reward multiples.
    cur_atr = float(atr(ltf_df).iloc[-1])
    buffer = scfg.sl_atr_buffer * cur_atr
    entry = zone.proximal
    stop = zone.distal - buffer if side == "BUY" else zone.distal + buffer
    risk, tp1, tp2 = _targets(side, entry, stop, scfg)
    if risk <= 0:
        return None, ["degenerate risk (entry beyond stop) — skipping"]

    return (
        Signal(
            side=side,
            strategy="zone",
            setup=f"{PATTERN_NAMES.get(zone.pattern, zone.pattern)} (fresh zone retest)",
            score=zone.score,
            price=price,
            entry=round(entry, 2),
            stop_loss=round(stop, 2),
            tp1=round(tp1, 2),
            tp2=round(tp2, 2),
            key=zone_key(zone),
            rsi_value=rsi_val,
            htf_trend=trend,
            time=_candle_time(current),
            confluence=confluence,
        ),
        [],
    )


def evaluate_levels(
    ltf_df: pd.DataFrame,
    htf_df: pd.DataFrame,
    cfg: BotConfig,
    exclude: set,
) -> tuple[Signal | None, list[str]]:
    lcfg = cfg.levels
    scfg = cfg.signals

    current = ltf_df.iloc[-1]
    price = float(current["close"])
    ts = _candle_time(current)

    session = session_open(ts)
    if lcfg.session_only and session is None:
        return None, [f"outside session-open windows ({ts:%H:%M} UTC)"]

    # Levels are built from history excluding the live candle so the bounce
    # candle itself doesn't create the level it trades.
    history = ltf_df.iloc[:-1].reset_index(drop=True)
    levels = detect_levels(history, lcfg)
    if not levels:
        return None, ["no S&R levels with enough touches in lookback window"]

    # With-the-flow only: in a downtrend sell resistance, in an uptrend buy
    # support. FLAT allows both sides.
    trend = htf_trend_direction(htf_df, cfg)
    allowed_sides = {"UP": ("BUY",), "DOWN": ("SELL",), "FLAT": ("BUY", "SELL")}[trend] if lcfg.trend_filter else ("BUY", "SELL")

    cur_atr = float(atr(ltf_df).iloc[-1])
    candidates = []
    for lv in levels:
        for side in allowed_sides:
            if not is_rejection(current, lv.price, side, lcfg.rejection_wick_ratio):
                continue
            if not approached_fresh(ltf_df, lv.price, side, lcfg.fresh_approach_candles):
                continue
            key = ("level", side, round(lv.price, 1), len(history))
            if any(k[:3] == key[:3] and len(history) - k[3] < lcfg.fresh_approach_candles for k in exclude if k[0] == "level"):
                continue
            candidates.append((lv, side, key))

    if not candidates:
        nearest = min(levels, key=lambda l: abs(price - l.price))
        return None, [
            f"no {'/'.join(allowed_sides)} rejection at any level "
            f"(HTF {trend}); nearest level {nearest.price:.2f} "
            f"({nearest.touches} touches)"
        ]

    lv, side, key = max(candidates, key=lambda c: c[0].score)

    rsi_val, veto = _rsi_guard(side, ltf_df, scfg, f"bounce at {lv.price:.2f}")
    if veto:
        return None, [veto]

    role = "support" if side == "BUY" else "resistance"
    confluence = [
        f"{role} {lv.price:.2f} ({lv.touches} touches) ✓",
        "rejection candle ✓",
        f"HTF trend {trend} ✓",
        f"RSI {rsi_val:.0f} ✓",
    ]
    if session:
        confluence.insert(0, f"{session} open ✓")

    # Market entry at the rejection close; stop beyond the rejection wick.
    entry = price
    buffer = lcfg.sl_atr_buffer * cur_atr
    if side == "BUY":
        stop = min(float(current["low"]), lv.price) - buffer
    else:
        stop = max(float(current["high"]), lv.price) + buffer
    risk, tp1, tp2 = _targets(side, entry, stop, scfg)
    if risk <= 0:
        return None, ["degenerate risk (entry beyond stop) — skipping"]

    return (
        Signal(
            side=side,
            strategy="level",
            setup=f"{role} bounce at {lv.price:.2f}"
            + (f" — {session} open" if session else ""),
            score=lv.score,
            price=price,
            entry=round(entry, 2),
            stop_loss=round(stop, 2),
            tp1=round(tp1, 2),
            tp2=round(tp2, 2),
            key=key,
            rsi_value=rsi_val,
            htf_trend=trend,
            time=ts,
            confluence=confluence,
        ),
        [],
    )
