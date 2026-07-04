"""Signal delivery: console always, Telegram if env vars are set.

Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to receive push alerts. Telegram
gets its own compact, mobile-friendly layout (Signal.format_telegram) rather
than the console's fixed-width ASCII box, which wraps badly on a phone.
"""

import logging
import os

log = logging.getLogger("xauusd_bot.notify")


def send_signal(signal) -> None:
    print(signal.format(), flush=True)
    _send_telegram(signal.format_telegram())


def _send_telegram(text: str) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return
    try:
        import requests

        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": "Markdown"},
            timeout=15,
        )
        if resp.status_code != 200:
            log.warning("telegram push failed: %s %s", resp.status_code, resp.text)
    except Exception as exc:
        log.warning("telegram push error: %s", exc)
