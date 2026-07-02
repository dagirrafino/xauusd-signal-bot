"""Orchestration: one-shot analysis, live polling loop, and a simple
walk-forward backtest of the zone engine."""

import logging
import time
from datetime import datetime, timezone

import pandas as pd

from .config import BotConfig
from .data_feed import fetch_candles
from .notifier import send_signal
from .signals import evaluate
from .zones import detect_zones

log = logging.getLogger("xauusd_bot")


def run_once(cfg: BotConfig, consumed: set | None = None) -> bool:
    """Analyse the current market once. Returns True if a signal fired."""
    ltf = fetch_candles(cfg.data, cfg.data.interval)
    htf = fetch_candles(cfg.data, cfg.data.htf_interval)
    signal, reasons = evaluate(ltf, htf, cfg, exclude=consumed)

    now = datetime.now(timezone.utc)
    price = float(ltf["close"].iloc[-1])
    if signal:
        send_signal(signal.format())
        if consumed is not None:
            consumed.add(signal.key)
        return True

    print(f"[{now:%Y-%m-%d %H:%M} UTC] XAUUSD {price:.2f} — NO SIGNAL")
    for r in reasons:
        print(f"  reason: {r}")
    return False


def run_live(cfg: BotConfig) -> None:
    """Poll forever; call out signals as they appear, honour cooldown."""
    print("XAUUSD S/D signal bot — live mode (signals only, Ctrl-C to stop)")
    consumed: set = set()
    while True:
        try:
            fired = run_once(cfg, consumed)
            if fired:
                cooldown = cfg.signals.signal_cooldown_min * 60
                sleep_for = max(cfg.poll_seconds, cooldown)
            else:
                sleep_for = cfg.poll_seconds
        except Exception as exc:
            log.error("cycle failed: %s", exc)
            sleep_for = cfg.poll_seconds
        time.sleep(sleep_for)


def run_backtest(cfg: BotConfig, days: int = 60) -> None:
    """Walk-forward replay: at each candle, would the bot have signalled?
    Then measure whether TP1 or SL was hit first. This is a sanity check on
    the zone engine, NOT a promise of future performance."""
    cfg.data.lookback_days = days
    ltf = fetch_candles(cfg.data, cfg.data.interval)
    htf = fetch_candles(cfg.data, cfg.data.htf_interval)

    warmup = 200
    results = []
    consumed: set = set()
    open_until = -1
    for t in range(warmup, len(ltf) - 1):
        if t <= open_until:
            continue
        window = ltf.iloc[: t + 1]
        htf_cut = htf[htf["time"] <= window["time"].iloc[-1]]
        if len(htf_cut) < cfg.signals.htf_ema_slow:
            continue
        signal, _ = evaluate(window, htf_cut, cfg, exclude=consumed)
        if not signal:
            continue
        consumed.add(signal.key)

        outcome, closed_at = "OPEN", len(ltf) - 1
        for f in range(t, len(ltf)):
            hi, lo = float(ltf["high"].iloc[f]), float(ltf["low"].iloc[f])
            if signal.side == "BUY":
                if lo <= signal.stop_loss:
                    outcome, closed_at = "LOSS", f
                    break
                # On the fill candle only the stop check is safe: the TP may
                # have been reached before the limit entry filled.
                if f > t and hi >= signal.tp1:
                    outcome, closed_at = "WIN", f
                    break
            else:
                if hi >= signal.stop_loss:
                    outcome, closed_at = "LOSS", f
                    break
                if f > t and lo <= signal.tp1:
                    outcome, closed_at = "WIN", f
                    break
        results.append((signal, outcome))
        open_until = closed_at

    wins = sum(1 for _, o in results if o == "WIN")
    losses = sum(1 for _, o in results if o == "LOSS")
    closed = wins + losses
    print(f"\nBacktest over ~{days} days of {cfg.data.interval} candles")
    print(f"  signals fired : {len(results)}")
    print(f"  wins (TP1)    : {wins}")
    print(f"  losses (SL)   : {losses}")
    if closed:
        wr = 100 * wins / closed
        # Expectancy per trade in R units at 1:2 risk:reward on TP1.
        expectancy = (wins * cfg.signals.tp1_rr - losses) / closed
        print(f"  win rate      : {wr:.1f}%")
        print(f"  expectancy    : {expectancy:+.2f}R per trade at 1:{cfg.signals.tp1_rr:.0f} RR")
    for strat in cfg.strategies:
        sw = sum(1 for s, o in results if s.strategy.startswith(strat[:-1]) and o == "WIN")
        sl = sum(1 for s, o in results if s.strategy.startswith(strat[:-1]) and o == "LOSS")
        if sw + sl:
            print(f"  {strat:14s}: {sw}W / {sl}L ({100 * sw / (sw + sl):.0f}%)")
    print("  (past performance does not guarantee future results)")

    for sig, outcome in results[-10:]:
        print(
            f"  {sig.time:%m-%d %H:%M} {sig.side:4s} [{sig.strategy:5s}] @ {sig.entry:.2f} "
            f"SL {sig.stop_loss:.2f} TP1 {sig.tp1:.2f} -> {outcome}"
        )


def show_zones(cfg: BotConfig) -> None:
    """Print the current fresh zones and S&R levels — for manual analysis."""
    from .levels import detect_levels

    ltf = fetch_candles(cfg.data, cfg.data.interval)
    zones = detect_zones(ltf, cfg.zones)
    price = float(ltf["close"].iloc[-1])
    print(f"XAUUSD {price:.2f} — zone map ({cfg.data.interval})")
    fresh = [z for z in zones if z.fresh]
    if not fresh:
        print("  no fresh zones in lookback window")
    for z in sorted(fresh, key=lambda z: -z.score):
        print(
            f"  {z.kind:6s} {z.pattern}  score {z.score:>4}/10  "
            f"proximal {z.proximal:.2f}  distal {z.distal:.2f}"
        )

    levels = detect_levels(ltf, cfg.levels)
    print(f"\nS&R levels ({len(levels)}):")
    for lv in sorted(levels, key=lambda l: -l.price):
        marker = "<-- price" if abs(lv.price - price) < 0.005 * price else ""
        print(f"  {lv.price:9.2f}  {lv.touches} touches  score {lv.score:>4}/10  {marker}")
