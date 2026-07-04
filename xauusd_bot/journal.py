"""Persistent signal journal: append every fired signal to a durable local
log, then later resolve whether it went on to hit TP1/TP2 (win) or
stop-loss (loss) against fresh candle data. This is what --status reads to
report the bot's actual real-time signal-stream performance, as opposed to
--backtest's replay over history.
"""

import json
import os
from datetime import datetime, timezone

import pandas as pd

from .signals import Signal, walk_outcome

JOURNAL_PATH = "data/signal_journal.jsonl"


def _dedup_key(signal: Signal) -> str:
    """Stable identity for journal dedup, independent of process-local state.

    Signal.key's last element for level signals is the length of the
    history slice at fetch time (see signals.evaluate_levels), which drifts
    between polls even for the very same underlying signal. Drop it and
    anchor on the signal's candle time instead, which is fixed once a
    signal actually fires.
    """
    strategy, *rest = signal.key
    if strategy == "level":
        rest = rest[:-1]
    return "|".join(str(x) for x in (strategy, *rest, signal.time.isoformat()))


def record(signal: Signal, path: str = JOURNAL_PATH) -> bool:
    """Append a fired signal to the journal. Returns False if a signal with
    the same dedup key is already logged."""
    key = _dedup_key(signal)
    if any(e["key"] == key for e in load_entries(path)):
        return False

    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    entry = {
        "key": key,
        "time": signal.time.isoformat(),
        "logged_at": datetime.now(timezone.utc).isoformat(),
        "engine": signal.strategy,
        "direction": signal.side,
        "setup": signal.setup,
        "score": signal.score,
        "entry": signal.entry,
        "stop_loss": signal.stop_loss,
        "tp1": signal.tp1,
        "tp2": signal.tp2,
        "status": "OPEN",
        "tp_hit": None,
        "resolved_at": None,
    }
    with open(path, "a") as f:
        f.write(json.dumps(entry) + "\n")
    return True


def load_entries(path: str = JOURNAL_PATH) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def _save_entries(entries: list[dict], path: str) -> None:
    with open(path, "w") as f:
        for entry in entries:
            f.write(json.dumps(entry) + "\n")


def resolve(ltf_df: pd.DataFrame, path: str = JOURNAL_PATH) -> list[dict]:
    """Walk fresh candle data forward and update any OPEN entry whose entry
    time falls inside it. Returns the full, updated entry list."""
    entries = load_entries(path)
    if not entries:
        return entries

    times = ltf_df["time"]
    changed = False
    for entry in entries:
        if entry["status"] != "OPEN":
            continue
        entry_time = pd.Timestamp(entry["time"])
        candidates = times[times >= entry_time]
        if candidates.empty:
            continue
        t = int(candidates.index[0])
        outcome, tp_hit, closed_at = walk_outcome(
            ltf_df, t, entry["direction"], entry["stop_loss"], entry["tp1"], entry["tp2"]
        )
        if outcome == "OPEN":
            continue
        entry["status"] = outcome
        entry["tp_hit"] = tp_hit
        entry["resolved_at"] = ltf_df["time"].iloc[closed_at].isoformat()
        changed = True

    if changed:
        _save_entries(entries, path)
    return entries


def stats(entries: list[dict], tp1_rr: float) -> dict:
    """Win rate and expectancy (in R, at the TP1 risk:reward) computed
    purely from resolved journal entries — the real signal-stream track
    record, not a replay."""
    wins = sum(1 for e in entries if e["status"] == "WIN")
    losses = sum(1 for e in entries if e["status"] == "LOSS")
    closed = wins + losses
    return {
        "total": len(entries),
        "open": sum(1 for e in entries if e["status"] == "OPEN"),
        "wins": wins,
        "losses": losses,
        "closed": closed,
        "win_rate": 100 * wins / closed if closed else 0.0,
        "expectancy": (wins * tp1_rr - losses) / closed if closed else 0.0,
    }
