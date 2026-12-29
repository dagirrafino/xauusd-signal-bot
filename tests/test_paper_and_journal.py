from datetime import datetime, timezone

import pandas as pd
import pytest

from xauusd_bot import journal
from xauusd_bot.config import BotConfig
from xauusd_bot.paper import simulate
from xauusd_bot.signals import Signal


def buy_signal():
    return Signal(
        side="BUY",
        strategy="scalp",
        setup="test",
        score=8.0,
        price=100.0,
        entry=100.0,
        stop_loss=95.0,
        tp1=106.0,
        tp2=110.0,
        key=("scalp", "BUY", "test"),
        rsi_value=50.0,
        htf_trend="UP",
        time=datetime(2026, 6, 1, tzinfo=timezone.utc),
        confluence=["RSI 50"],
    )


def candles(*rows):
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], dtype=float)
    df["time"] = pd.date_range("2026-06-01", periods=len(df), freq="5min", tz="UTC")
    return df


def test_costs_make_a_winner_smaller():
    df = candles((100, 100, 100, 100), (100, 120, 99, 118))
    trade = simulate(df, [(0, buy_signal())], BotConfig()).trades[0]
    assert trade.reason == "TP1"
    assert trade.net_r < trade.gross_r
    assert trade.cost == pytest.approx(BotConfig().costs.round_turn_cost)


def test_stop_is_assumed_first():
    df = candles((100, 100, 100, 100), (100, 120, 90, 118))
    assert simulate(df, [(0, buy_signal())], BotConfig()).trades[0].reason == "SL"


def test_gap_to_the_stop_is_not_filled():
    df = candles((100, 100, 100, 100), (95.2, 96, 95.1, 96))
    result = simulate(df, [(0, buy_signal())], BotConfig())
    assert result.trades == []
    assert result.skipped_no_fill == 1


def test_journal_logs_once_and_resolves(tmp_path):
    path = str(tmp_path / "journal.jsonl")
    assert journal.record(buy_signal(), path)
    assert not journal.record(buy_signal(), path)

    entries = journal.resolve(candles((100, 101, 99, 100), (100, 107, 99, 106)), path)
    assert [(e["status"], e["tp_hit"]) for e in entries] == [("WIN", "TP1")]
    assert journal.stats(entries, 2.0)["win_rate"] == 100


def test_messages_show_the_numbers():
    signal = buy_signal()
    for text in (signal.format(), signal.format_telegram()):
        assert "95.00" in text
        assert "RSI 50" in text
