"""Momentum-burst scalping engine (1m/5m).

Scalping is not the zone/level engines with smaller numbers. The setup is a
short, violent continuation move, and the whole trade lives inside a handful
of candles:

  1. TREND — a stacked EMA ribbon (fast > mid > slow for longs, inverted for
     shorts) on the entry timeframe itself, not a higher one. On 1m/5m the
     "higher timeframe" that matters is a few candles ago.
  2. PULLBACK — price must have pulled back to the fast EMA and be sitting
     inside a pullback band. Entering a move that has already run is the
     single fastest way to buy the exact top of a scalp.
  3. BURST — the trigger candle re-accelerates with the ribbon: a body of at
     least burst_atr_mult ATR, closing in the top (or bottom) close_pos share
     of its own range. Weak-close bursts are rejections, not continuations.
  4. VOLATILITY FLOOR — ATR must exceed a floor expressed in *cost units*
     (see CostConfig.round_turn_cost). If a typical candle cannot pay the
     spread several times over, no scalp on that candle can have an edge, so
     the engine stays silent instead of donating to the spread.

Targets are deliberately tight (default 1:1.2) with a stop just beyond the
burst candle's origin. Every scalp also carries a hard time stop: a
continuation that has not continued within max_hold_candles is wrong, and
sitting in it only pays more spread.
"""

from datetime import datetime, timezone

import pandas as pd

from .config import BotConfig
from .indicators import atr, ema, rsi
from .sessions import session_open
from .signals import Signal


def ribbon_direction(df: pd.DataFrame, cfg) -> str:
    """'UP', 'DOWN' or 'FLAT' from the stacked EMA ribbon."""
    fast = ema(df["close"], cfg.ema_fast).iloc[-1]
    mid = ema(df["close"], cfg.ema_mid).iloc[-1]
    slow = ema(df["close"], cfg.ema_slow).iloc[-1]
    if fast > mid > slow:
        return "UP"
    if fast < mid < slow:
        return "DOWN"
    return "FLAT"


def _burst_quality(candle: pd.Series, atr_val: float, side: str, cfg) -> tuple[bool, float, float]:
    """Is this a genuine momentum burst? Returns (ok, body_atr, close_pos).

    close_pos is where the candle closed within its own range: 1.0 = closed
    on the high, 0.0 = on the low.
    """
    high, low = float(candle["high"]), float(candle["low"])
    open_, close = float(candle["open"]), float(candle["close"])
    rng = high - low
    if rng <= 0 or atr_val <= 0:
        return False, 0.0, 0.0

    body_atr = abs(close - open_) / atr_val
    close_pos = (close - low) / rng
    if side == "SELL":
        close_pos = 1.0 - close_pos

    directional = close > open_ if side == "BUY" else close < open_
    ok = directional and body_atr >= cfg.burst_atr_mult and close_pos >= cfg.burst_close_pos
    return ok, body_atr, close_pos


def _pulled_back(df: pd.DataFrame, side: str, atr_val: float, cfg) -> bool:
    """Did price recently return to the fast EMA, rather than running away?

    Looks back over pullback_lookback candles (excluding the trigger) for a
    bar that traded within pullback_atr of the fast EMA.
    """
    fast = ema(df["close"], cfg.ema_fast)
    window = df.iloc[-(cfg.pullback_lookback + 1):-1]
    if window.empty:
        return False
    fast_window = fast.iloc[-(cfg.pullback_lookback + 1):-1]
    tolerance = cfg.pullback_atr * atr_val
    if side == "BUY":
        return bool((window["low"] <= fast_window + tolerance).any())
    return bool((window["high"] >= fast_window - tolerance).any())


def evaluate_scalp(
    df: pd.DataFrame,
    cfg: BotConfig,
    exclude: set | None = None,
) -> tuple[Signal | None, list[str]]:
    """Momentum-burst scalp on the entry timeframe. Returns (signal, reasons)."""
    exclude = exclude or set()
    scfg = cfg.scalper
    reasons: list[str] = []

    if len(df) < max(scfg.ema_slow, scfg.rsi_period, scfg.atr_period) + scfg.pullback_lookback + 2:
        return None, ["not enough candles for the scalp engine"]

    current = df.iloc[-1]
    ts = current.get("time")
    if not isinstance(ts, (datetime, pd.Timestamp)):
        ts = datetime.now(timezone.utc)

    if scfg.session_only and session_open(ts, scfg.session_windows) is None:
        return None, [f"outside scalp session windows ({ts:%H:%M} UTC)"]

    atr_val = float(atr(df, scfg.atr_period).iloc[-1])
    floor = scfg.min_atr_cost_mult * cfg.costs.round_turn_cost
    if atr_val < floor:
        return None, [
            f"ATR {atr_val:.2f} below cost floor {floor:.2f} "
            f"({scfg.min_atr_cost_mult:.0f}x round-turn cost) — too quiet to scalp"
        ]

    direction = ribbon_direction(df, scfg)
    if direction == "FLAT":
        return None, ["EMA ribbon not stacked — no trend to scalp"]
    side = "BUY" if direction == "UP" else "SELL"

    if not _pulled_back(df, side, atr_val, scfg):
        return None, [f"{direction} ribbon but no pullback to the fast EMA — not chasing"]

    ok, body_atr, close_pos = _burst_quality(current, atr_val, side, scfg)
    if not ok:
        return None, [
            f"{direction} ribbon, pullback done, but no burst "
            f"(body {body_atr:.2f} ATR, close {close_pos:.0%} of range)"
        ]

    rsi_val = float(rsi(df["close"], scfg.rsi_period).iloc[-1])
    if side == "BUY" and rsi_val > scfg.rsi_buy_max:
        return None, [f"burst up but RSI {rsi_val:.0f} > {scfg.rsi_buy_max:.0f} — exhausted"]
    if side == "SELL" and rsi_val < scfg.rsi_sell_min:
        return None, [f"burst down but RSI {rsi_val:.0f} < {scfg.rsi_sell_min:.0f} — exhausted"]

    entry = float(current["close"])
    buffer = scfg.sl_atr_buffer * atr_val
    if side == "BUY":
        stop = float(current["low"]) - buffer
        risk = entry - stop
    else:
        stop = float(current["high"]) + buffer
        risk = stop - entry
    if risk <= 0:
        return None, ["degenerate stop distance"]

    if risk > scfg.max_risk_atr * atr_val:
        return None, [
            f"burst too wide: risk {risk / atr_val:.1f} ATR > "
            f"{scfg.max_risk_atr:.1f} ATR cap — stop would be too far for a scalp"
        ]

    net_target = scfg.tp1_rr * risk
    if net_target <= cfg.costs.round_turn_cost * scfg.min_edge_cost_mult:
        return None, [
            f"target {net_target:.2f} too small vs round-turn cost "
            f"{cfg.costs.round_turn_cost:.2f} — no edge after costs"
        ]

    if side == "BUY":
        tp1, tp2 = entry + scfg.tp1_rr * risk, entry + scfg.tp2_rr * risk
    else:
        tp1, tp2 = entry - scfg.tp1_rr * risk, entry - scfg.tp2_rr * risk

    key = ("scalp", side, ts.isoformat())
    if key in exclude:
        return None, ["scalp already fired on this candle"]

    score = min(10.0, round(4.0 + 2.0 * body_atr + 3.0 * close_pos, 1))
    session = session_open(ts, scfg.session_windows) or "off-session"
    signal = Signal(
        side=side,
        strategy="scalp",
        setup=f"momentum burst ({body_atr:.1f} ATR body) with {direction} ribbon — {session}",
        score=score,
        price=entry,
        entry=entry,
        stop_loss=round(stop, 2),
        tp1=round(tp1, 2),
        tp2=round(tp2, 2),
        key=key,
        rsi_value=rsi_val,
        htf_trend=direction,
        time=ts,
        confluence=[
            f"ribbon {direction} ✓",
            f"pullback to fast EMA ✓",
            f"burst body {body_atr:.1f} ATR ✓",
            f"close {close_pos:.0%} of range ✓",
            f"RSI {rsi_val:.0f} ✓",
            f"ATR {atr_val:.2f} > cost floor ✓",
        ],
    )
    return signal, reasons
