"""Orchestration: one-shot analysis, live polling loop, and a simple
walk-forward backtest of the zone engine."""

import logging
import time
from datetime import datetime, timezone

import pandas as pd

from . import journal
from .config import BotConfig
from .data_feed import fetch_candles
from .notifier import send_signal
from .signals import evaluate, walk_outcome
from .zones import detect_zones

log = logging.getLogger("xauusd_bot")


def run_once(cfg: BotConfig, consumed: set | None = None, log_journal: bool = True) -> bool:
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
        if log_journal:
            journal.record(signal)
        return True

    print(f"[{now:%Y-%m-%d %H:%M} UTC] XAUUSD {price:.2f} — NO SIGNAL")
    for r in reasons:
        print(f"  reason: {r}")
    return False


def run_live(cfg: BotConfig, log_journal: bool = True) -> None:
    """Poll forever; call out signals as they appear, honour cooldown."""
    print("XAUUSD S/D signal bot — live mode (signals only, Ctrl-C to stop)")
    consumed: set = set()
    while True:
        try:
            fired = run_once(cfg, consumed, log_journal=log_journal)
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

        outcome, _, closed_at = walk_outcome(ltf, t, signal.side, signal.stop_loss, signal.tp1)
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


def show_status(cfg: BotConfig) -> None:
    """Resolve outstanding journal entries against fresh candles and print a
    dashboard: open signals, recently resolved wins/losses, and running
    stats computed purely from the journal — the real signal-stream
    track record, distinct from --backtest's replay numbers."""
    ltf = fetch_candles(cfg.data, cfg.data.interval)
    entries = journal.resolve(ltf)
    if not entries:
        print(f"Journal is empty ({journal.JOURNAL_PATH}) — run --once or --live first.")
        return

    open_entries = [e for e in entries if e["status"] == "OPEN"]
    resolved = [e for e in entries if e["status"] in ("WIN", "LOSS")]

    print(f"XAUUSD signal journal — {len(entries)} entries ({journal.JOURNAL_PATH})")

    print(f"\nOpen signals ({len(open_entries)}):")
    for e in open_entries:
        print(
            f"  {e['time'][:16]} {e['direction']:4s} [{e['engine']:5s}] @ {e['entry']:.2f} "
            f"SL {e['stop_loss']:.2f} TP1 {e['tp1']:.2f} TP2 {e['tp2']:.2f}  {e['setup']}"
        )
    if not open_entries:
        print("  none")

    print(f"\nRecently resolved ({min(10, len(resolved))} of {len(resolved)}):")
    for e in resolved[-10:]:
        print(
            f"  {e['time'][:16]} {e['direction']:4s} [{e['engine']:5s}] @ {e['entry']:.2f} "
            f"-> {e['status']} ({e['tp_hit'] or 'SL'})  resolved {e['resolved_at'][:16]}"
        )
    if not resolved:
        print("  none yet")

    s = journal.stats(entries, cfg.signals.tp1_rr)
    print("\nRunning stats (real signal stream — not a backtest):")
    print(f"  total logged : {s['total']}")
    print(f"  open         : {s['open']}")
    print(f"  closed       : {s['closed']}  ({s['wins']}W / {s['losses']}L)")
    if s["closed"]:
        print(f"  win rate     : {s['win_rate']:.1f}%")
        print(f"  expectancy   : {s['expectancy']:+.2f}R per trade at 1:{cfg.signals.tp1_rr:.0f} RR")
    print("  (small sample sizes early on — treat with caution)")
