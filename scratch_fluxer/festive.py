"""The Christmas theme: when it is on by default.

``CHRISTMAS_THEME`` is ``on`` (always), ``off`` (never) or ``auto`` (from 1 December to 6 January). Whatever the default,
every person can switch the theme with the tree button in the header and the browser remembers the choice.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

MODES = ("on", "off", "auto")


def in_season(today: date) -> bool:
    """1 December to 6 January (Epiphany), both included."""
    return today.month == 12 or (today.month == 1 and today.day <= 6)


def default_on(mode: str, today: date | None = None) -> bool:
    if mode == "on":
        return True
    if mode == "off":
        return False
    return in_season(today or datetime.now(timezone.utc).date())
