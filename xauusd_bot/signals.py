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
from datetime import datetime, time as dt_time, timedelta, timezone

import pandas as pd

from .config import BotConfig, SignalConfig
from .indicators import atr, ema, rsi
from .levels import approached_fresh, detect_levels, is_rejection
from .sessions import session_open
from .zones import Zone, detect_zones

# Candle duration by interval string, used only to test whether a candle's
# full time span overlaps a news blackout window (not just its open time).
_INTERVAL_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240, "1d": 1440}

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

    def _rr(self, target: float) -> float:
        """Actual risk:reward of a target, derived from the signal's own
        numbers. Engines use different ratios (swing 1:2/1:3, scalp 1:1.2),
        so this must never be hardcoded."""
        risk = abs(self.entry - self.stop_loss)
        return abs(target - self.entry) / risk if risk else 0.0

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
            f"  Take profit 1: {self.tp1:.2f}   (RR 1:{self._rr(self.tp1):.1f})",
            f"  Take profit 2: {self.tp2:.2f}   (RR 1:{self._rr(self.tp2):.1f})",
            f"  Confluence   : {' | '.join(self.confluence)}",
            "=" * 46,
            "  Signal only — not financial advice. Manage your own risk.",
        ]
        return "\n".join(lines)

    def format_telegram(self) -> str:
        """Mobile-friendly layout: short header line, key numbers as a
        scannable block, one confluence check per line instead of a single
        long pipe-joined line that wraps awkwardly on a phone screen."""
        emoji = "\U0001F7E2" if self.side == "BUY" else "\U0001F534"
        lines = [
            f"{emoji} *XAUUSD {self.side}* — {self.setup}",
            f"Score {self.score}/10  ·  RSI {self.rsi_value:.0f}  ·  HTF {self.htf_trend}",
            "",
            f"Entry  `{self.entry:.2f}`",
            f"Stop   `{self.stop_loss:.2f}`",
            f"TP1    `{self.tp1:.2f}`  (1:{self._rr(self.tp1):.1f})",
            f"TP2    `{self.tp2:.2f}`  (1:{self._rr(self.tp2):.1f})",
            "",
            "Confluence:",
        ]
        for c in self.confluence:
            passed = c.endswith("✓")
            mark = "✅" if passed else "⚠️"
            lines.append(f"{mark} {c[:-1].strip() if passed else c}")
        lines += [
            "",
            f"{self.time:%Y-%m-%d %H:%M} UTC",
            "_Signal only — not financial advice._",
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


def in_news_blackout(ts: datetime, scfg: SignalConfig, interval: str = "1h") -> bool:
    """True if the candle starting at `ts` overlaps one of the configured
    recurring UTC news windows. Checks the candle's full span (ts to ts +
    interval), not just its open timestamp -- an hourly candle opening at
    13:00 still covers a 13:15-13:45 window even though 13:00 itself isn't
    inside it. Static and config-driven -- see news_blackout_windows in
    config.py; there is no live economic calendar behind this."""
    if not scfg.news_blackout:
        return False
    candle_end = ts + timedelta(minutes=_INTERVAL_MINUTES.get(interval, 60))
    for weekday, start, end in scfg.news_blackout_windows:
        if weekday is not None and ts.weekday() != weekday:
            continue
        start_dt = datetime.combine(ts.date(), dt_time.fromisoformat(start), tzinfo=ts.tzinfo)
        end_dt = datetime.combine(ts.date(), dt_time.fromisoformat(end), tzinfo=ts.tzinfo)
        if start_dt < candle_end and end_dt > ts:
            return True
    return False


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

    if cfg.signals.news_blackout:
        ts = _candle_time(ltf_df.iloc[-1])
        if in_news_blackout(ts, cfg.signals, cfg.data.interval):
            return None, [f"news blackout window ({ts:%a %H:%M} UTC) — signals suppressed"]

    for strategy in cfg.strategies:
        if strategy == "zones":
            sig, why = evaluate_zones(ltf_df, htf_df, cfg, exclude)
        elif strategy == "levels":
            sig, why = evaluate_levels(ltf_df, htf_df, cfg, exclude)
        elif strategy == "scalp":
            from .scalper import evaluate_scalp

            sig, why = evaluate_scalp(ltf_df, cfg, exclude)
        else:
            continue
        if sig:
            if cfg.signals.news_blackout:
                sig.confluence.append("outside news blackout ✓")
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
