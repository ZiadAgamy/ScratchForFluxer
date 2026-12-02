"""The database side of saved variables: read what a bot remembers, keep what the runner sends, and forget it.

Every function takes the session first and is meant for ``db_run``. What is kept is always the result of
``saved.clean``, written by ``saved.dumps``.
"""

from __future__ import annotations

import time
from collections.abc import Iterable
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import saved
from .models import Bot, BotData, utcnow


def _now_ms() -> int:
    return int(time.time() * 1000)


def read(db: Session, bot_id: str) -> dict[str, Any]:
    """The values a bot remembers (nothing for a bot that has not kept anything, or whose copy cannot be read)."""
    row = db.get(BotData, bot_id)
    if row is None:
        return {}
    try:
        return saved.loads(row.data)
    except saved.Invalid:
        return {}


def read_text(db: Session, bot_id: str) -> str | None:
    """The same values as the text a runner puts in the bot's file (``None`` when there is nothing to put there)."""
    values = read(db, bot_id)
    return saved.dumps(values) if values else None


def read_for_start(db: Session, bot_id: str) -> tuple[str | None, int]:
    """What a runner is given when the bot starts: the values as text (``None`` if there are none) and the time they were
    read from the bot (so the runner can tell if it has newer ones of its own)."""
    row = db.get(BotData, bot_id)
    return read_text(db, bot_id), row.taken_ms if row is not None else 0


def keep(db: Session, bot_id: str, values: dict[str, Any], taken_ms: int) -> str:
    """Keep the values the runner read from a bot at ``taken_ms``.

    Returns ``"stored"``, ``"stale"`` (the site already has values that were read later, so these are not kept) or
    ``"gone"`` (there is no such bot any more, so there is nothing to keep them for). ``values`` must be clean.
    """
    if db.get(Bot, bot_id) is None:
        return "gone"
    text = saved.dumps(values)
    row = db.get(BotData, bot_id)
    if row is None:
        try:
            with db.begin_nested():
                db.add(BotData(bot_id=bot_id, data=text, taken_ms=taken_ms, updated_at=utcnow()))
            return "stored"
        except IntegrityError:  # another call kept the first copy a moment ago: this one is compared with it
            row = db.get(BotData, bot_id)
            if row is None:
                return "gone"
    if taken_ms < row.taken_ms:
        return "stale"
    row.data, row.taken_ms, row.updated_at = text, taken_ms, utcnow()
    return "stored"


def forget(db: Session, bot_id: str, names: Iterable[str] | None = None) -> int:
    """Forget some of what a bot remembers, or all of it. Returns how many values were forgotten.

    The row stays (empty) and takes the time of now, so a call from a run that was reading the old values a moment ago
    cannot bring them back."""
    row = db.get(BotData, bot_id)
    if row is None:
        return 0
    try:
        values = saved.loads(row.data)
    except saved.Invalid:
        values = {}
    wanted = set(values) if names is None else set(names) & set(values)
    for name in wanted:
        del values[name]
    row.data = saved.dumps(values)
    row.taken_ms = max(row.taken_ms, _now_ms())
    row.updated_at = utcnow()
    return len(wanted)


def updated(db: Session, bot_id: str) -> Any:
    """When the values were last kept (``None`` if never)."""
    row = db.get(BotData, bot_id)
    return row.updated_at if row is not None else None
