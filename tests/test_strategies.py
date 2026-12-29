import pandas as pd
import pytest

from xauusd_bot.config import CostConfig, ZoneConfig
from xauusd_bot.levels import approached_fresh, is_rejection
from xauusd_bot.sessions import session_open
from xauusd_bot.signals import walk_outcome
from xauusd_bot.zones import detect_zones


def candles(rows):
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], dtype=float)
    df["time"] = pd.date_range("2026-06-01", periods=len(df), freq="h", tz="UTC")
    return df


def drop_base_rally(*after):
    quiet = [(100, 101, 99, 100.2)] * 25
    return candles([*quiet, (100, 100, 90, 90), (90, 91, 89, 90.2), (90, 106, 90, 105), *after])


def test_drop_base_rally_becomes_a_fresh_demand_zone():
    zone = detect_zones(drop_base_rally(*[(105, 107, 104, 106)] * 4), ZoneConfig())[0]
    assert (zone.kind, zone.pattern, zone.fresh) == ("demand", "DBR", True)
    assert (zone.proximal, zone.distal) == (90.2, 89.0)


def test_zone_is_no_longer_fresh_after_a_retest():
    df = drop_base_rally((105, 107, 104, 106), (106, 107, 104, 105), (105, 105, 90, 92))
    zone = next(z for z in detect_zones(df, ZoneConfig()) if z.kind == "demand")
    assert not zone.fresh
    assert zone.first_touch == len(df) - 1


@pytest.mark.parametrize(
    ("candle", "expected"),
    [
        ({"open": 101, "high": 102, "low": 99, "close": 101.5}, True),
        ({"open": 101, "high": 102, "low": 100.5, "close": 101.5}, False),
        ({"open": 101, "high": 102, "low": 99, "close": 99.5}, False),
    ],
    ids=["pierces and closes above", "never reaches the level", "closes below"],
)
def test_support_rejection(candle, expected):
    assert is_rejection(pd.Series(candle), 100, "BUY", 0.3) is expected


def test_level_must_be_untouched_before_the_bounce():
    away = [(103, 104, 102, 103)] * 9
    touch = (101, 102, 99, 101)
    assert approached_fresh(candles([*away, touch]), 100, "BUY", 8)
    assert not approached_fresh(candles([*away, touch, touch]), 100, "BUY", 8)


@pytest.mark.parametrize(
    ("hour", "session"), [(0, "Tokyo"), (3, None), (7, "London"), (15, "New York"), (16, None)]
)
def test_session_windows(hour, session):
    assert session_open(pd.Timestamp(2026, 6, 1, hour)) == session


def test_stop_wins_when_one_candle_hits_both():
    df = candles([(100, 101, 99.5, 100), (100, 110, 90, 100)])
    assert walk_outcome(df, 0, "BUY", 95, 105)[0] == "LOSS"


def test_target_on_the_entry_candle_does_not_count():
    df = candles([(100, 110, 99, 100), (100, 101, 99, 100)])
    assert walk_outcome(df, 0, "BUY", 95, 105)[0] == "OPEN"


def test_round_turn_cost():
    assert CostConfig(spread=0.3, slippage=0.05, commission=0.1).round_turn_cost == pytest.approx(0.5)
