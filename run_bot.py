"""Command line entry point. Run with --help to see every option."""CLI entry point for the XAUUSD supply & demand signal bot.

Examples:
    python run_bot.py --once                 # analyse current market once
    python run_bot.py --live --interval 300  # poll every 5 minutes
    python run_bot.py --zones                # print current fresh zone map
    python run_bot.py --backtest --days 45   # replay the strategy on history
    python run_bot.py --status                # resolve & show the signal journal
"""

import argparse
import logging
import sys

from xauusd_bot.bot import (
    run_backtest,
    run_live,
    run_once,
    run_scalp_backtest,
    show_status,
    show_zones,
)
from xauusd_bot.config import DEFAULT_CONFIG


def main() -> int:
    parser = argparse.ArgumentParser(description="XAUUSD signal bot (signals only)")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true", help="analyse once and exit")
    mode.add_argument("--live", action="store_true", help="poll continuously")
    mode.add_argument("--zones", action="store_true", help="print fresh zone map")
    mode.add_argument("--backtest", action="store_true", help="replay on history")
    mode.add_argument("--status", action="store_true", help="resolve and print the signal journal")
    mode.add_argument("--scalp-backtest", action="store_true",
                      help="paper-trade the scalp engine through the cost model")
    parser.add_argument("--scalp", action="store_true",
                        help="use the momentum-burst scalp engine (with --once/--live)")
    parser.add_argument("--interval", type=int, default=None, help="live poll seconds")
    parser.add_argument("--days", type=int, default=45, help="backtest history days")
    parser.add_argument("--timeframe", default=None, help="candle interval, e.g. 15m")
    parser.add_argument("--csv", default=None, help="offline CSV with OHLCV data")
    parser.add_argument("--min-score", type=float, default=None, help="min zone score 0-10")
    parser.add_argument("--no-journal", action="store_true", help="don't log fired signals (--once/--live)")
    parser.add_argument(
        "--news-blackout", action="store_true",
        help="suppress signals during configured UTC news windows (see config.py)",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    if not args.verbose:
        # yfinance is expected to fail in restricted networks; the feed
        # falls back to Kraken/OKX silently.
        logging.getLogger("yfinance").setLevel(logging.CRITICAL)

    cfg = DEFAULT_CONFIG
    if args.interval:
        cfg.poll_seconds = args.interval
    if args.timeframe:
        cfg.data.interval = args.timeframe
    if args.csv:
        cfg.data.csv_path = args.csv
    if args.min_score is not None:
        cfg.signals.min_zone_score = args.min_score
    if args.news_blackout:
        cfg.signals.news_blackout = True
    if args.scalp or args.scalp_backtest:
        cfg.strategies = ("scalp",)
        if not args.timeframe:
            cfg.data.interval = "5m"

    if args.once:
        run_once(cfg, log_journal=not args.no_journal)
    elif args.live:
        run_live(cfg, log_journal=not args.no_journal)
    elif args.zones:
        show_zones(cfg)
    elif args.backtest:
        run_backtest(cfg, days=args.days)
    elif args.status:
        show_status(cfg)
    elif args.scalp_backtest:
        run_scalp_backtest(cfg, days=args.days)
    return 0


if __name__ == "__main__":
    sys.exit(main())
