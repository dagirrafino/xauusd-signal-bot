"""Hours after each session open, in UTC.

Times are approximate and ignore daylight saving.
"""

from datetime import datetime

# session -> (start_hour, end_hour) in UTC, half-open [start, end)
DEFAULT_WINDOWS = {
    "Tokyo": (0, 3),
    "London": (7, 10),
    "New York": (13, 16),  # covers the 13:30/14:30 UTC equity open
}


def session_open(ts: datetime, windows: dict | None = None) -> str | None:
    """Return the session whose open window contains `ts`, else None."""
    windows = windows or DEFAULT_WINDOWS
    for name, (start, end) in windows.items():
        if start <= ts.hour < end:
            return name
    return None
