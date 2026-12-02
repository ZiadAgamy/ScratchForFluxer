"""Saved variables: what a bot remembers from one run to the next.

A bot asks to remember a variable with the “remember” block. The code the compiler writes then keeps the values of those
variables in a small file next to the bot (``saved_variables.json``) every time one of them changes, and reads that file
again when the bot starts. That is all a bot needs when it is downloaded and run on somebody's own computer or host.

On this site's runner the folder of a run is thrown away when the run ends. So the runner takes the file when the bot
stops (and every few seconds while it runs), sends the values to the site, and puts the file back before the next run.

This module is what the bot, the runner and the site agree on, and it touches no database or network: the name of the
file, what a value may be, and how much all of them together may hold. Everything that comes out of a bot's file is read
through :func:`loads`, so whatever a bot (or a person who edited the file) wrote, only plain numbers, text, true/false
and lists of those are ever kept.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

#: The file the bot keeps its remembered variables in (next to ``main.py``) and the file it is written through.
FILE_NAME = "saved_variables.json"
TEMP_NAME = "saved_variables_temp.json"

#: All the remembered values of one bot, written as JSON, may not be longer than this. It is the number the person is
#: told, and the generated code stops saving (and says so) when its own file would be longer.
MAX_CHARS = 250_000
MAX_NAME_CHARS = 80
MAX_DEPTH = 3  # a list in a list in a list
MAX_VARIABLES = 200

_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class Invalid(ValueError):
    """The saved values are not something that can be kept. ``message`` is written for a person."""

    def __init__(self, message: str, *, too_big: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.too_big = too_big


def _refuse_constant(name: str) -> Any:
    raise ValueError(f"{name} is not a number")


_SKIP = object()


def _value(raw: Any, depth: int = 0) -> Any:
    """``raw`` if it is something a variable can hold and a file can keep, else ``_SKIP``."""
    if isinstance(raw, bool | str):
        return raw
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        return raw if math.isfinite(raw) else _SKIP
    if isinstance(raw, list) and depth < MAX_DEPTH:
        kept = [_value(item, depth + 1) for item in raw]
        return [item for item in kept if item is not _SKIP]
    return _SKIP


def clean(raw: Any) -> dict[str, Any]:
    """The values of ``raw`` that may be kept, under the names that are valid variable names. Raises ``Invalid`` when
    ``raw`` is not a set of names and values at all, or is too much."""
    if not isinstance(raw, dict):
        raise Invalid("The saved values must be a set of names and values.")
    kept: dict[str, Any] = {}
    for name, value in raw.items():
        if not isinstance(name, str) or len(name) > MAX_NAME_CHARS or not _NAME.match(name):
            continue
        cleaned = _value(value)
        if cleaned is _SKIP:
            continue
        kept[name] = cleaned
        if len(kept) > MAX_VARIABLES:
            raise Invalid(f"A bot can remember {MAX_VARIABLES} variables at most.", too_big=True)
    if len(dumps(kept)) > MAX_CHARS:
        raise Invalid(f"The bot remembers too much: the limit is {MAX_CHARS:,} characters.", too_big=True)
    return kept


def dumps(values: dict[str, Any]) -> str:
    """The values as JSON, always written the same way (so two copies of the same values are the same text). Plain
    ASCII, so a text that holds any character (even a null) is safe in a database column."""
    return json.dumps(values, ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def loads(text: str | bytes) -> dict[str, Any]:
    """The values in the text of a saved file, cleaned. Raises ``Invalid``."""
    if isinstance(text, bytes):
        try:
            text = text.decode("utf-8")
        except UnicodeDecodeError:
            raise Invalid("The saved values are not text.") from None
    if len(text) > MAX_CHARS * 6:  # JSON can spell a character in six; anything longer cannot fit once it is cleaned
        raise Invalid(f"The bot remembers too much: the limit is {MAX_CHARS:,} characters.", too_big=True)
    try:
        raw = json.loads(text, parse_constant=_refuse_constant)
    except (ValueError, RecursionError):  # also a number with thousands of digits
        raise Invalid("The saved values are not valid.") from None
    return clean(raw)


def describe(values: dict[str, Any]) -> list[dict[str, Any]]:
    """What the page shows for each remembered value: its name, what kind it is, and a short look at it."""
    shown = []
    for name in sorted(values):
        value = values[name]
        item: dict[str, Any] = {"name": name}
        if isinstance(value, bool):
            item.update(kind="yes/no", value="true" if value else "false")
        elif isinstance(value, int | float):
            item.update(kind="number", value=str(value))
        elif isinstance(value, str):
            item.update(kind="text", value=value[:200] + ("…" if len(value) > 200 else ""))
        else:
            first = ", ".join(_short(part) for part in value[:5])
            item.update(kind="list", items=len(value), value=first + (", …" if len(value) > 5 else ""))
        shown.append(item)
    return shown


def _short(value: Any) -> str:
    if isinstance(value, list):
        return "[…]"
    text = str(value) if not isinstance(value, bool) else ("true" if value else "false")
    return text if len(text) <= 40 else text[:40] + "…"
