"""XAUUSD candle feed with a fallback chain of free, keyless sources:

  1. yfinance  — GC=F gold futures, then XAUUSD=X spot (best when reachable)
  2. Kraken    — PAXG/USD OHLC (PAXG is tokenized gold, tracks spot XAU
                 within a fraction of a percent, trades 24/7)
  3. OKX       — PAXG/USDT candles

A CSV path in the config short-circuits everything (offline / testing).
"""

import logging
from datetime import datetime, timezone

import pandas as pd

from .config import DataConfig

log = logging.getLogger("xauusd_bot.data")

_COLS = ["time", "open", "high", "low", "close", "volume"]

# yfinance caps intraday history: ~60d for 15m/1h bars.
_MAX_INTRADAY_DAYS = {"1m": 7, "5m": 59, "15m": 59, "30m": 59, "1h": 59}
_INTERVAL_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240, "1d": 1440}


def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    df = df.reset_index()
    df.columns = [str(c[0] if isinstance(c, tuple) else c).lower() for c in df.columns]
    time_col = next(c for c in df.columns if c in ("datetime", "date", "time", "index"))
    df = df.rename(columns={time_col: "time"})
    if "volume" not in df.columns:
        df["volume"] = 0
    df = df[_COLS].dropna(subset=["open", "high", "low", "close"])
    df["time"] = pd.to_datetime(df["time"], utc=True)
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = pd.to_numeric(df[col])
    return df.sort_values("time").reset_index(drop=True)


def _fetch_yfinance(cfg: DataConfig, interval: str) -> pd.DataFrame | None:
    try:
        import yfinance as yf
    except ImportError:
        return None
    days = min(cfg.lookback_days, _MAX_INTRADAY_DAYS.get(interval, cfg.lookback_days))
    for ticker in cfg.tickers:
        try:
            raw = yf.download(
                ticker,
                period=f"{days}d",
                interval=interval,
                progress=False,
                auto_adjust=False,
            )
            if raw is not None and len(raw) > 50:
                log.info("yfinance: %d %s candles from %s", len(raw), interval, ticker)
                return _normalize(raw)
        except Exception as exc:
            log.warning("yfinance %s failed: %s", ticker, exc)
    return None


def _fetch_kraken(interval: str) -> pd.DataFrame | None:
    """Kraken public OHLC for PAXG/USD. Returns up to 720 bars, no key."""
    minutes = _INTERVAL_MINUTES.get(interval)
    if minutes is None:
        return None
    try:
        import requests

        resp = requests.get(
            "https://api.kraken.com/0/public/OHLC",
            params={"pair": "PAXGUSD", "interval": minutes},
            timeout=20,
        )
        payload = resp.json()
        if payload.get("error"):
            log.warning("kraken error: %s", payload["error"])
            return None
        rows = next(v for k, v in payload["result"].items() if k != "last")
        df = pd.DataFrame(
            [
                {
                    "time": datetime.fromtimestamp(r[0], tz=timezone.utc),
                    "open": float(r[1]),
                    "high": float(r[2]),
                    "low": float(r[3]),
                    "close": float(r[4]),
                    "volume": float(r[6]),
                }
                for r in rows
            ]
        )
        if len(df) > 50:
            log.info("kraken: %d %s candles (PAXG/USD gold proxy)", len(df), interval)
            return _normalize(df.set_index("time"))
    except Exception as exc:
        log.warning("kraken failed: %s", exc)
    return None


def _fetch_okx(interval: str) -> pd.DataFrame | None:
    """OKX public candles for PAXG/USDT, paginated to ~900 bars, no key."""
    bar = {"1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m", "1h": "1H", "4h": "4H", "1d": "1D"}.get(interval)
    if bar is None:
        return None
    try:
        import requests

        rows, before = [], None
        for _ in range(3):  # 3 pages x 300 candles
            params = {"instId": "PAXG-USDT", "bar": bar, "limit": "300"}
            if before:
                params["after"] = before  # OKX 'after' pages to older data
            resp = requests.get(
                "https://www.okx.com/api/v5/market/candles", params=params, timeout=20
            )
            data = resp.json().get("data", [])
            if not data:
                break
            rows.extend(data)
            before = data[-1][0]
        if len(rows) <= 50:
            return None
        df = pd.DataFrame(
            [
                {
                    "time": datetime.fromtimestamp(int(r[0]) / 1000, tz=timezone.utc),
                    "open": float(r[1]),
                    "high": float(r[2]),
                    "low": float(r[3]),
                    "close": float(r[4]),
                    "volume": float(r[5]),
                }
                for r in rows
            ]
        )
        log.info("okx: %d %s candles (PAXG/USDT gold proxy)", len(df), interval)
        return _normalize(df.set_index("time"))
    except Exception as exc:
        log.warning("okx failed: %s", exc)
    return None


def fetch_candles(cfg: DataConfig, interval: str | None = None) -> pd.DataFrame:
    """Return an OHLCV DataFrame (time, open, high, low, close, volume)."""
    interval = interval or cfg.interval

    if cfg.csv_path:
        df = pd.read_csv(cfg.csv_path)
        df.columns = [c.lower() for c in df.columns]
        return _normalize(df.set_index("time"))

    for source in (
        lambda: _fetch_yfinance(cfg, interval),
        lambda: _fetch_kraken(interval),
        lambda: _fetch_okx(interval),
    ):
        df = source()
        if df is not None:
            return df

    raise RuntimeError(
        "Could not fetch XAUUSD data from any source (yfinance, Kraken, OKX). "
        "Check network access or provide --csv data."
    )
