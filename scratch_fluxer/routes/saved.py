"""What a bot remembers between runs: the runner sends it here, the editor shows it and can forget it.

* The runner (a service of its own, on another machine) sends the values with a call signed by ``RUNNER_SECRET``, the
  same way the site signs what it sends to the runner. Nothing else can put values here.
* A person who may run the bot, see its files or read its console can look at the values; a person who may run it can
  forget them (and only while the bot is stopped: a running bot would save them again).
* Whatever arrives is cleaned by ``saved.clean`` first, so only numbers, text, true/false and lists are ever kept.
"""

from __future__ import annotations

import re
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from .. import access as acl
from .. import saved, saved_store
from ..config import MIN_SECRET_LENGTH, get_settings
from ..db import db_run
from ..deps import AuthUser, parse_json, read_body, require_csrf, require_user, user_rate_limit
from ..models import iso_utc
from ..runner import service
from ..runner.protocol import BOT_ID_RE, NotAllowed, RunnerError, Verifier

router = APIRouter()
read_limit = user_rate_limit("saved-read", 120, 60)
change_limit = user_rate_limit("saved-change", 20, 60)

MAX_BODY = saved.MAX_CHARS * 2 + 4096
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")
_FUTURE_MS = 10 * 60 * 1000  # a reading time later than this is not a clock that is right
_verifier: tuple[str, Verifier] | None = None


def _verifier_for(secret: str) -> Verifier:
    global _verifier
    if _verifier is None or _verifier[0] != secret:
        _verifier = (secret, Verifier(secret))
    return _verifier[1]


# --------------------------------------------------------------------------- from the runner
@router.put("/api/runner/saved/{bot_id}")
async def runner_sends_values(bot_id: str, request: Request) -> JSONResponse:
    """The values a bot remembers, read by the runner from the bot's folder."""
    secret = get_settings().runner_secret
    if not secret or len(secret) < MIN_SECRET_LENGTH or not BOT_ID_RE.fullmatch(bot_id):
        raise HTTPException(status_code=404, detail="Not found.")
    body = await read_body(request, MAX_BODY)
    try:
        _verifier_for(secret).check("PUT", request.url.path, body, request.headers)
    except NotAllowed as exc:
        raise HTTPException(status_code=401, detail=exc.message) from None
    sent = parse_json(body)
    taken = sent.get("taken") if isinstance(sent, dict) else None
    if (
        not isinstance(taken, int)
        or isinstance(taken, bool)
        or not 0 < taken < int(time.time() * 1000) + _FUTURE_MS
        or not isinstance(sent.get("data"), dict)
    ):
        raise HTTPException(status_code=422, detail="That request wasn't valid.")
    try:
        values = saved.clean(sent["data"])
    except saved.Invalid as exc:
        raise HTTPException(status_code=413 if exc.too_big else 422, detail=exc.message) from None
    result = await db_run(saved_store.keep, bot_id, values, taken)
    return JSONResponse({"ok": True, "result": result})


# --------------------------------------------------------------------------- from the editor
def _look(db: Session, user_id: str, bot_id: str) -> dict:
    bot = acl.get_access(db, user_id, bot_id, ("files", "run", "console")).bot
    return {
        "values": saved.describe(saved_store.read(db, bot.id)),
        "updated_at": iso_utc(saved_store.updated(db, bot.id)),
        "limit": saved.MAX_CHARS,
    }


def _forget(db: Session, user_id: str, bot_id: str, names: list[str] | None) -> int:
    bot = acl.get_access(db, user_id, bot_id, "run").bot
    return saved_store.forget(db, bot.id, names)


async def _only_while_stopped(bot_id: str) -> None:
    runner = service.get_runner()
    if runner.mode == "off":
        return
    try:
        state = (await runner.status(bot_id)).get("state")
    except RunnerError:
        return  # a runner that can't be reached isn't running the bot in a way that would save the values again
    if state in ("starting", "running", "stopping"):
        raise HTTPException(
            status_code=409,
            detail="Stop the bot first. While it runs it keeps its values and would save them again.",
        )


@router.get("/api/bots/{bot_id}/saved", dependencies=[Depends(read_limit)])
async def what_the_bot_remembers(bot_id: str, user: AuthUser = Depends(require_user)) -> JSONResponse:
    return JSONResponse(await db_run(_look, user.id, bot_id))


@router.delete("/api/bots/{bot_id}/saved", dependencies=[Depends(change_limit)])
async def forget_everything(bot_id: str, user: AuthUser = Depends(require_csrf)) -> JSONResponse:
    await db_run(acl.get_access, user.id, bot_id, "run")  # a stranger's bot is still a 404
    await _only_while_stopped(bot_id)
    forgotten = await db_run(_forget, user.id, bot_id, None)
    return JSONResponse({"forgotten": forgotten, **await db_run(_look, user.id, bot_id)})


@router.delete("/api/bots/{bot_id}/saved/{name}", dependencies=[Depends(change_limit)])
async def forget_one_value(bot_id: str, name: str, user: AuthUser = Depends(require_csrf)) -> JSONResponse:
    if not _NAME.fullmatch(name):
        raise HTTPException(status_code=422, detail="That isn't the name of a variable.")
    await db_run(acl.get_access, user.id, bot_id, "run")
    await _only_while_stopped(bot_id)
    forgotten = await db_run(_forget, user.id, bot_id, [name])
    return JSONResponse({"forgotten": forgotten, **await db_run(_look, user.id, bot_id)})
