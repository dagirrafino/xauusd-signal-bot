"""Paper-trading simulation with an explicit cost model.

A scalp backtest that ignores costs is fiction. Targets here are a few ATR
tenths wide, and spread + slippage + commission are charged on every single
round turn, so the cost drag is a first-order term rather than a rounding
error. Everything below reports gross and net side by side precisely so the
difference stays visible.

Fill assumptions, deliberately pessimistic:
  - Entry fills on the NEXT candle's open (the signal candle has closed by
    the time the bot sees it), plus slippage, plus half the spread.
  - Exits pay the other half of the spread plus slippage.
  - When a candle's range covers both the stop and the target, the STOP is
    assumed to have been hit first. Intrabar sequence is unknowable from
    OHLC, so the simulation takes the losing branch.
  - Commission is charged per round turn.

None of this makes a backtest true. It only stops it from being flattering.
"""

from dataclasses import dataclass, field

import pandas as pd

from .config import BotConfig


@dataclass
class PaperTrade:
    side: str
    entry_time: pd.Timestamp
    entry: float           # net fill, after slippage and half-spread
    stop_loss: float
    tp1: float
    signal_entry: float    # the price the signal asked for, pre-costs
    risk: float            # per-unit risk at the net fill
    exit_time: pd.Timestamp | None = None
    exit: float | None = None
    reason: str = ""       # TP1 / SL / TIME / EOD
    gross_r: float = 0.0
    net_r: float = 0.0
    cost: float = 0.0


@dataclass
class PaperResult:
    trades: list = field(default_factory=list)
    skipped_no_fill: int = 0

    @property
    def closed(self) -> list:
        return [t for t in self.trades if t.exit is not None]


def _net_fill(price: float, side: str, ccfg, entering: bool) -> float:
    """Apply half-spread + slippage in whichever direction hurts."""
    penalty = ccfg.spread / 2 + ccfg.slippage
    if entering:
        return price + penalty if side == "BUY" else price - penalty
    return price - penalty if side == "BUY" else price + penalty


def simulate(
    df: pd.DataFrame,
    signal_indices: list[tuple[int, object]],
    cfg: BotConfig,
) -> PaperResult:
    """Walk each signal forward candle by candle, charging real costs.

    `signal_indices` is a list of (candle_index, Signal). The signal candle
    has closed, so entry is attempted on candle_index + 1.
    """
    ccfg = cfg.costs
    scfg = cfg.scalper
    result = PaperResult()

    for t, signal in signal_indices:
        fill_idx = t + 1
        if fill_idx >= len(df):
            result.skipped_no_fill += 1
            continue

        raw_entry = float(df["open"].iloc[fill_idx])
        entry = _net_fill(raw_entry, signal.side, ccfg, entering=True)

        # Re-anchor stop and target on the actual fill: the signal's levels
        # were computed off the signal candle's close, and the open gapped.
        if signal.side == "BUY":
            risk = entry - signal.stop_loss
        else:
            risk = signal.stop_loss - entry
        # The open can gap toward the stop, leaving a risk smaller than the
        # cost of trading it. Nobody scalps a stop tighter than the spread,
        # and dividing by a near-zero denominator manufactures absurd R
        # multiples in both directions. Skip as unfillable.
        if risk <= ccfg.round_turn_cost * scfg.min_fill_risk_cost_mult:
            result.skipped_no_fill += 1
            continue

        if signal.side == "BUY":
            stop, target = signal.stop_loss, entry + scfg.tp1_rr * risk
        else:
            stop, target = signal.stop_loss, entry - scfg.tp1_rr * risk

        trade = PaperTrade(
            side=signal.side,
            entry_time=df["time"].iloc[fill_idx],
            entry=entry,
            stop_loss=stop,
            tp1=target,
            signal_entry=signal.entry,
            risk=risk,
        )

        last = min(fill_idx + scfg.max_hold_candles, len(df) - 1)
        for f in range(fill_idx, last + 1):
            hi, lo = float(df["high"].iloc[f]), float(df["low"].iloc[f])
            hit_stop = lo <= stop if signal.side == "BUY" else hi >= stop
            hit_tp = hi >= target if signal.side == "BUY" else lo <= target

            if hit_stop:
                trade.exit, trade.reason = stop, "SL"
            elif hit_tp:
                trade.exit, trade.reason = target, "TP1"
            if trade.exit is not None:
                trade.exit_time = df["time"].iloc[f]
                break

        if trade.exit is None:
            trade.exit = float(df["close"].iloc[last])
            trade.exit_time = df["time"].iloc[last]
            trade.reason = "TIME"

        gross_exit = trade.exit
        net_exit = _net_fill(gross_exit, signal.side, ccfg, entering=False)
        direction = 1 if signal.side == "BUY" else -1

        gross_pnl = direction * (gross_exit - raw_entry)
        net_pnl = direction * (net_exit - entry) - ccfg.commission

        trade.gross_r = gross_pnl / risk
        trade.net_r = net_pnl / risk
        trade.cost = gross_pnl - net_pnl
        result.trades.append(trade)

    return result


def summarize(result: PaperResult, starting_equity: float, risk_per_trade: float) -> dict:
    """Aggregate stats. Equity is simulated at a fixed risk fraction per
    trade, so R multiples compound into a currency curve."""
    closed = result.closed
    wins = [t for t in closed if t.net_r > 0]
    losses = [t for t in closed if t.net_r <= 0]

    gross_r = sum(t.gross_r for t in closed)
    net_r = sum(t.net_r for t in closed)

    equity = starting_equity
    peak = starting_equity
    max_dd = 0.0
    curve = [equity]
    for t in closed:
        equity += equity * risk_per_trade * t.net_r
        curve.append(equity)
        peak = max(peak, equity)
        if peak > 0:
            max_dd = max(max_dd, (peak - equity) / peak)

    won = sum(t.net_r for t in wins)
    lost = abs(sum(t.net_r for t in losses))

    return {
        "trades": len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": 100 * len(wins) / len(closed) if closed else 0.0,
        "gross_r": gross_r,
        "net_r": net_r,
        "gross_exp": gross_r / len(closed) if closed else 0.0,
        "net_exp": net_r / len(closed) if closed else 0.0,
        "cost_r": gross_r - net_r,
        "profit_factor": won / lost if lost > 0 else float("inf") if won > 0 else 0.0,
        "equity": equity,
        "return_pct": 100 * (equity - starting_equity) / starting_equity,
        "max_dd_pct": 100 * max_dd,
        "curve": curve,
        "time_stops": sum(1 for t in closed if t.reason == "TIME"),
    }
