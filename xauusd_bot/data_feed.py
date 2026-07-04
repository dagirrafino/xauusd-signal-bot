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
    # Paginated fetches can overlap a boundary candle between pages.
    return df.sort_values("time").drop_duplicates(subset="time").reset_index(drop=True)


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


def _bars_needed(interval: str, days: int) -> int:
    minutes = _INTERVAL_MINUTES.get(interval, 60)
    return max(1, int(days * 1440 / minutes))


def _fetch_kraken(interval: str, days: int) -> pd.DataFrame | None:
    """Kraken public OHLC for PAXG/USD, no key.

    The endpoint always serves only the most recent ~720 bars for a given
    interval: passing an older `since` does not extend the window further
    into the past, it just gets clamped back to the same recent 720 (verified
    empirically). So there is no real pagination available here — if the
    request needs more than one call can give, bail out and let OKX's
    history-candles endpoint (which does paginate) supply the depth.
    """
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
        if len(rows) <= 50:
            return None
        needed = _bars_needed(interval, days)
        if needed > len(rows):
            log.info(
                "kraken: only %d %s candles available per call (need ~%d for "
                "%dd) — falling back to OKX for deeper history",
                len(rows), interval, needed, days,
            )
            return None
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
        log.info("kraken: %d %s candles (PAXG/USD gold proxy)", len(df), interval)
        return _normalize(df.set_index("time"))
    except Exception as exc:
        log.warning("kraken failed: %s", exc)
    return None


def _fetch_okx(interval: str, days: int) -> pd.DataFrame | None:
    """OKX public candles for PAXG/USDT, no key.

    /market/candles only keeps the most recent ~1440 bars (its own hard
    limit, pages of up to 300 via the 'after' cursor); anything older needs
    the separate /market/history-candles endpoint (pages of up to 100, but
    genuinely paginates back through PAXG's full listed history). We drain
    the fast recent endpoint first and only reach for history-candles when
    the requested range needs more than that.
    """
    bar = {"1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m", "1h": "1H", "4h": "4H", "1d": "1D"}.get(interval)
    if bar is None:
        return None
    needed = _bars_needed(interval, days)
    try:
        import requests

        rows, before = [], None
        recent_pages = 1 if needed <= 300 else min(-(-needed // 300), 5)
        for _ in range(recent_pages):
            params = {"instId": "PAXG-USDT", "bar": bar, "limit": "300"}
            if before:
                params["after"] = before
            data = requests.get(
                "https://www.okx.com/api/v5/market/candles", params=params, timeout=20
            ).json().get("data", [])
            if not data:
                break
            rows.extend(data)
            before = data[-1][0]
            if len(data) < 300:
                break

        for _ in range(400):  # sane cap: 400 x 100 = 40k bars, ~4.5y of 1h
            if len(rows) >= needed:
                break
            params = {"instId": "PAXG-USDT", "bar": bar, "limit": "100", "after": before}
            data = requests.get(
                "https://www.okx.com/api/v5/market/history-candles", params=params, timeout=20
            ).json().get("data", [])
            if not data:
                break
            rows.extend(data)
            before = data[-1][0]
            if len(data) < 100:
                break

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
        lambda: _fetch_kraken(interval, cfg.lookback_days),
        lambda: _fetch_okx(interval, cfg.lookback_days),
    ):
        df = source()
        if df is not None:
            _warn_if_short(df, cfg.lookback_days, interval)
            return df

    raise RuntimeError(
        "Could not fetch XAUUSD data from any source (yfinance, Kraken, OKX). "
        "Check network access or provide --csv data."
    )


def _warn_if_short(df: pd.DataFrame, requested_days: int, interval: str) -> None:
    """PAXG only started trading at some point on these exchanges — a
    request for more history than exists should say so, not truncate
    silently."""
    if df.empty:
        return
    got_days = (df["time"].iloc[-1] - df["time"].iloc[0]).total_seconds() / 86400
    if got_days < requested_days * 0.9:
        log.warning(
            "requested %dd of %s candles but only %.1fd available (data starts %s) "
            "— using what's available",
            requested_days, interval, got_days, df["time"].iloc[0].strftime("%Y-%m-%d"),
        )
