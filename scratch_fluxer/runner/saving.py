"""Where what a bot remembers is sent: to the site's database (see ``scratch_fluxer.saved``).

The runner reads the values from the bot's folder, and a *sink* takes them from there. ``HttpSink`` is for a runner that
is a service of its own: it sends the values to the site, signed with ``RUNNER_SECRET`` like every other call between the
two. ``DirectSink`` is for a runner inside the site's own process, which keeps them in the database itself.

``push`` says whether the values are safe now. ``False`` means they should be sent again a little later; ``True`` also
covers a bot that no longer exists on the site (there is nobody to keep them for).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx

from .protocol import sign_headers

log = logging.getLogger("scratch_fluxer.runner")

SEND_TIMEOUT = httpx.Timeout(8.0, connect=4.0)


class SavedSink(Protocol):
    async def push(self, bot_id: str, url: str | None, values: dict[str, Any], taken_ms: int) -> bool: ...

    async def close(self) -> None: ...


class HttpSink:
    """Sends what a bot remembers to the site, signed. Nothing is followed to another address."""

    def __init__(self, secret: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._secret = secret
        self._client = httpx.AsyncClient(transport=transport, timeout=SEND_TIMEOUT, follow_redirects=False)
        self._said: set[str] = set()

    def _say_once(self, key: str, level: int, message: str, *args: object) -> None:
        if key not in self._said:  # a bot that changes a value every second must not fill the log
            self._said.add(key)
            log.log(level, message, *args)

    async def push(self, bot_id: str, url: str | None, values: dict[str, Any], taken_ms: int) -> bool:
        if not url:
            self._say_once(
                "no-url",
                logging.WARNING,
                "The site did not say where to send what a bot remembers, so it is kept only until the bot stops. "
                "Update the site to the same version as the runner.",
            )
            return True
        body = json.dumps({"taken": taken_ms, "data": values}, separators=(",", ":")).encode("utf-8")
        headers = sign_headers(self._secret, "PUT", urlsplit(url).path, body)
        headers["Content-Type"] = "application/json"
        try:
            response = await self._client.put(url, content=body, headers=headers)
        except httpx.HTTPError as exc:
            # What kind of failure, never the request: it holds what a person's bot remembers.
            self._say_once(
                "unreachable",
                logging.WARNING,
                "Could not send what a bot remembers to the site: %s",
                type(exc).__name__,
            )
            return False
        if response.status_code == 200:
            self._said.discard("unreachable")
            return True
        if response.status_code in (401, 403):
            self._say_once(
                "refused",
                logging.ERROR,
                "The site refused what a bot remembers (%s). RUNNER_SECRET must be the same on the site and the runner.",
                response.status_code,
            )
        else:
            self._say_once(
                f"status-{response.status_code}",
                logging.WARNING,
                "The site answered %s to what a bot remembers.",
                response.status_code,
            )
        return False

    async def close(self) -> None:
        await self._client.aclose()


class DirectSink:
    """For a runner inside the site's own process: ``keep(bot_id, values, taken_ms)`` puts them in the database."""

    def __init__(self, keep: Callable[[str, dict[str, Any], int], Awaitable[Any]]) -> None:
        self._keep = keep

    async def push(self, bot_id: str, url: str | None, values: dict[str, Any], taken_ms: int) -> bool:
        try:
            await self._keep(bot_id, values, taken_ms)
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not keep what a bot remembers: %s", type(exc).__name__)
            return False
        return True

    async def close(self) -> None:
        return None
