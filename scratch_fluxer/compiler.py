"""Turns a Blockly workspace (the JSON the editor saves) into a fluxer.py script.

The compiler is a whitelist. It knows each block in ``catalogue.py`` and writes a fixed piece of Python for it.
Whatever a person types only ever ends up in one of four places, and each one is made safe on the way in:

* a string literal (written with ``json.dumps``, so quotes, backslashes and new lines can't break out of it),
* a number literal (parsed and checked to be a finite number),
* a name (variables and commands are reduced to plain identifiers and never clash with the names the file uses),
* a menu choice (it must be one of the options the block offers).

There is no block that carries raw code, so there is nothing to inject. ``compile_workspace`` never raises: problems
come back as ``Diagnostic`` entries, and the result also says which lines each block wrote (for the code panel).
"""

from __future__ import annotations

import builtins
import json
import keyword
import logging
import math
import re
import unicodedata
import warnings
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from . import assets as assetlib
from . import catalogue, codecheck, embeds, helpers_manage, saved

log = logging.getLogger("scratch_fluxer.compiler")

# --------------------------------------------------------------------------------------------- limits
MAX_BLOCKS = 4000
MAX_DEPTH = 60  # how deeply blocks may sit inside other blocks (sockets and C-shaped blocks together)
MAX_TEXT = 2000
MAX_NAME = 40
MAX_PREFIX = 8
MAX_COMMAND = 24
MAX_CODE = 400_000
MAX_NUMBER = 10**15  # the biggest number a number box may hold (bigger ones can't be written back exactly anyway)
MAX_LOOP_NESTING = 15  # Python refuses a file with more than 20 loops inside each other
MAX_MESSAGES = 200  # errors and warnings kept (each kind) so a damaged workspace can't produce a huge reply
MAX_REMEMBERED = saved.MAX_VARIABLES  # variables the "remember" blocks may keep
#: Blocks that are settings of the whole bot, lying on their own outside every script.
SETTING_TYPES = frozenset({"sff_remember"})
#: The blocks that give a variable or a list a new value, and the field that says which one. After each of them the
#: variables a "remember" block keeps are saved (see ``Generator.keep_after``).
CHANGES_VARIABLE = {
    "sff_set_variable": "VAR",
    "sff_change_variable": "VAR",
    "sff_send_here_save_id": "VAR",
    "sff_send_channel_save_id": "VAR",
    "sff_json_load": "VAR",
    "sff_for_each": "VAR",
    "sff_list_add": "LIST",
    "sff_list_delete": "LIST",
    "sff_list_clear": "LIST",
    "sff_list_set": "LIST",
}
JOIN_AS_LIST_FROM = 12  # a join of more pieces than this is written as "".join([...]) so the code stays flat

# --------------------------------------------------------------------------------------------- precedence
P_TERNARY, P_OR, P_AND, P_NOT, P_CMP, P_ADD, P_MUL, P_UNARY, P_ATOM = 1, 2, 3, 4, 5, 7, 8, 9, 11

#: Everything the generated file defines or imports at module level, plus the local names its functions use.
GENERATED_NAMES = frozenset(
    {
        "bot",
        "fluxer",
        "os",
        "asyncio",
        "json",
        "logging",
        "math",
        "random",
        "datetime",
        "time",
        "STARTED",
        "edit_message",
        "reply_to_message",
        "delete_message",
        "ping_ms",
        "uptime_seconds",
        "uptime_text",
        "send_webhook",
        "split_args",
        "time_in",
        "keep_schedule",
        "start_schedules",
        "start_schedules_when_ready",
        "SCHEDULE_TASKS",
        "zoneinfo",
        "as_id",
        "SAVED_FILE",
        "SAVED_TEMP",
        "SAVE_WARNED",
        "recall_variables",
        "remember_variables",
        "keep_variables",
        "remembered",
        "moderate",
        "has_role",
        "reaction_matches",
        "first_mention",
        "event",
        "Path",
        "ASSETS",
        "log",
        "presence",
        "update_presence",
        "made",
        "make_channel",
        "remove_channel",
        "make_role",
        "remove_role",
        "make_thread",
        "thread_from_message",
        "send_in_thread",
        "change_thread",
        "forum_tags",
        "forum_post",
        "forum_tag_add",
        "forum_tag_remove",
        "to_number",
        "same",
        "has_item",
        "word",
        "json_get",
        "item_of",
        "delete_item",
        "random_item",
        "random_number",
        "ctx",
        "message",
        "member",
        "text",
        "channel",
        "embed",
        "user",
        "guild",
        "joined",
        "data",
        "x",
    }
)

#: Names a variable or command function must not take, or it would shadow something the file relies on.
RESERVED_NAMES = frozenset(set(keyword.kwlist) | set(keyword.softkwlist) | set(dir(builtins)) | GENERATED_NAMES)

HAT_LABELS = {
    "ready": "when the bot is ready",
    "message": "when a message is received",
    "command": "when the command is used",
    "member_join": "when someone joins a community",
    "member_leave": "when someone leaves a community",
    "bot_join": "when the bot joins a community",
    "reaction_add": "when someone adds a reaction",
    "reaction_remove": "when someone removes a reaction",
}

# --------------------------------------------------------------------------------------------- diagnostics


@dataclass(frozen=True)
class Diagnostic:
    level: str  # "error" stops the bot from running, "warning" is only a heads-up
    message: str
    block: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"level": self.level, "message": self.message, "block": self.block}


@dataclass
class CompileResult:
    code: str
    diagnostics: list[Diagnostic] = field(default_factory=list)
    #: block id -> [first line, last line] (1-based, inclusive) of the Python that block wrote, nested blocks included
    lines: dict[str, list[int]] = field(default_factory=dict)
    #: names of the uploaded files the blocks use
    assets: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(d.level == "error" for d in self.diagnostics)

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "ok": self.ok,
            "diagnostics": [d.as_dict() for d in self.diagnostics],
            "lines": self.lines,
            "assets": self.assets,
        }


# --------------------------------------------------------------------------------------------- helpers a file may need
#: Small functions the generated file defines when a block needs them. A helper's own ``needs`` are written first.
HELPERS: dict[str, dict[str, Any]] = {
    "to_number": {
        "imports": (),
        "needs": (),
        "source": '''def to_number(value):
    """Turn text like "12" into a number. Numbers stay as they are. Anything else becomes 0."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value if value == value and abs(value) != float("inf") else 0
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return 0
        return number if number == number and abs(number) != float("inf") else 0
''',
    },
    "same": {
        "imports": (),
        "needs": (),
        "source": '''def same(a, b):
    """True if two values are equal. Text that looks like a number equals that number, so "5" equals 5."""
    if a == b:
        return True
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return False
''',
    },
    "has_item": {
        "imports": (),
        "needs": ("same",),
        "source": '''def has_item(items, value):
    """True if the list has this item. Text that looks like a number matches that number."""
    return isinstance(items, list) and any(same(item, value) for item in items)
''',
    },
    "word": {
        "imports": (),
        "needs": ("to_number",),
        "source": '''def word(text, number):
    """The Nth word of some text (counting from 1), or "" if there isn't one."""
    words = str(text).split()
    index = int(to_number(number))
    return words[index - 1] if 0 < index <= len(words) else ""
''',
    },
    "json_get": {
        "imports": (),
        "needs": (),
        "source": '''def json_get(data, path):
    """Dig into JSON data, for example json_get(data, "users.0.name"). Missing keys give ""."""
    for key in str(path).split("."):
        if key == "":
            continue
        try:
            data = data[int(key)] if isinstance(data, list) else data[key]
        except (KeyError, IndexError, ValueError, TypeError):
            return ""
    return "" if data is None else data
''',
    },
    "item_of": {
        "imports": (),
        "needs": ("to_number",),
        "source": '''def item_of(items, number):
    """Item number N of a list (counting from 1), or "" if there isn't one."""
    index = int(to_number(number))
    return items[index - 1] if isinstance(items, list) and 0 < index <= len(items) else ""
''',
    },
    "delete_item": {
        "imports": (),
        "needs": ("to_number",),
        "source": '''def delete_item(items, number):
    """Delete item number N from a list (counting from 1). A number with no item does nothing."""
    index = int(to_number(number))
    if isinstance(items, list) and 0 < index <= len(items):
        del items[index - 1]
''',
    },
    "random_item": {
        "imports": ("random",),
        "needs": (),
        "source": '''def random_item(items):
    """A random item from a list, or "" if the list is empty."""
    return random.choice(items) if isinstance(items, list) and items else ""
''',
    },
    "random_number": {
        "imports": ("random",),
        "needs": (),
        "source": '''def random_number(low, high):
    """A random whole number from low to high, both included. The order of the two numbers doesn't matter."""
    low, high = sorted((int(low), int(high)))
    return random.randint(low, high)
''',
    },
    "as_id": {
        "imports": (),
        "needs": (),
        "source": '''def as_id(value):
    """A user or role ID from text. A mention like <@123> works too. Anything else gives 0."""
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    return int(digits) if digits else 0
''',
    },
    "split_args": {
        "imports": (),
        "needs": (),
        "source": '''def split_args(text, count):
    """The words written after a command as exactly `count` pieces; the last piece keeps the rest of the text."""
    words = str(text).split(None, count - 1) if count > 1 else [str(text).strip()]
    result = []
    for word in words:
        result.append(word.strip())
    while len(result) < count:
        result.append("")
    return result
''',
    },
    "time_in": {
        "imports": ("datetime", "zoneinfo"),
        "needs": (),
        "source": '''def time_in(zone, part):
    """The time, date or day of the week right now in a time zone (the zone is one of the names in the blocks)."""
    now = datetime.datetime.now(zoneinfo.ZoneInfo(zone))
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    if part == "weekday":
        return days[now.weekday()]
    if part == "hour":
        return str(now.hour)
    if part == "minute":
        return str(now.minute)
    if part == "day":
        return str(now.day)
    if part == "month":
        return str(now.month)
    if part == "year":
        return str(now.year)
    date = str(now.year) + "-" + str(now.month).zfill(2) + "-" + str(now.day).zfill(2)
    if part == "date":
        return date
    return str(now.hour).zfill(2) + ":" + str(now.minute).zfill(2)
''',
    },
    "keep_schedule": {
        "imports": ("asyncio", "datetime", "zoneinfo"),
        "needs": (),
        "source": '''SCHEDULE_TASKS = []


async def keep_schedule(job, mode, days, at, zone, seconds):
    """Runs `job` again and again: at a time of day in a time zone, or every few seconds. A problem is printed."""
    done = ""
    while True:
        try:
            if mode == "every":
                await asyncio.sleep(seconds)
                await job()
            else:
                now = datetime.datetime.now(zoneinfo.ZoneInfo(zone))
                clock = str(now.hour).zfill(2) + ":" + str(now.minute).zfill(2)
                stamp = str(now.toordinal()) + " " + clock
                if clock == at and stamp != done and str(now.weekday()) in days:
                    done = stamp
                    await job()
                await asyncio.sleep(10)
        except Exception:
            print("A scheduled block had a problem. It will run again at its next time.")
            await asyncio.sleep(10)


def start_schedules(jobs):
    """Starts every scheduled block, once (the bot can connect to Fluxer more than once)."""
    if SCHEDULE_TASKS:
        return
    for job in jobs:
        SCHEDULE_TASKS.append(asyncio.create_task(keep_schedule(job[0], job[1], job[2], job[3], job[4], job[5])))
''',
    },
    "first_mention": {
        "imports": (),
        "needs": (),
        "source": '''def first_mention(message):
    """The ID of the first person mentioned in the message, or "" if nobody was."""
    return str(message.mentions[0].id) if message.mentions else ""
''',
    },
    "reaction_matches": {
        "imports": (),
        "needs": (),
        "source": '''def reaction_matches(event, message_id, emoji):
    """True if the reaction is on the chosen message and is the chosen emoji. A blank choice accepts anything."""
    if message_id.strip() and str(event.message_id) != message_id.strip():
        return False
    wanted = emoji.strip().replace("\\ufe0f", "")
    if not wanted:
        return True
    name = str(event.emoji.name or "").strip(":")
    options = [str(event.emoji.unicode or "").replace("\\ufe0f", ""), name, ":" + name + ":", str(event.emoji.id or "")]
    return wanted in options
''',
    },
    "has_role": {
        "imports": (),
        "needs": ("as_id",),
        "source": '''async def has_role(guild_id, user, role):
    """True if the person has the role. False when anything is missing or goes wrong."""
    if not guild_id or not as_id(user) or not as_id(role):
        return False
    try:
        guild = await bot.fetch_guild(str(guild_id))
        member = await guild.fetch_member(as_id(user))
        return as_id(role) in member.roles
    except Exception:
        return False
''',
    },
    "moderate": {
        "imports": ("datetime",),
        "needs": ("as_id",),
        "source": '''async def moderate(guild_id, action, user, extra=0, reason=""):
    """Run one moderation block. A problem (no community, a bad ID, a missing permission) is printed, never a crash."""
    target = as_id(user)
    if not guild_id or not target:
        print("Moderation skipped: it needs a community and a valid user ID.")
        return
    if target == bot.user.id:
        print("Moderation skipped: the bot will not do this to itself.")
        return
    why = str(reason).strip() or None
    try:
        guild = await bot.fetch_guild(str(guild_id))
        if action == "kick":
            await guild.kick(target, reason=why)
        elif action == "ban":
            await guild.ban(target, reason=why)
        elif action == "unban":
            await guild.unban(target, reason=why)
        else:
            member = await guild.fetch_member(target)
            if action == "timeout":
                minutes = int(extra)
                minutes = 1 if minutes < 1 else minutes
                minutes = 40320 if minutes > 40320 else minutes
                until = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=minutes)
                await member.timeout(until=until.isoformat(), reason=why)
            elif action == "untimeout":
                await member.timeout(until=None, reason=why)
            elif action == "add_role":
                await member.add_role(as_id(extra), reason=why)
            elif action == "remove_role":
                await member.remove_role(as_id(extra), reason=why)
            elif action == "nick":
                nick = str(extra).strip()
                if len(nick) > 32:
                    print("Nickname skipped: a nickname can be at most 32 letters.")
                    return
                await member.edit(nick=nick, reason=why)
    except Exception:
        print("Moderation failed (" + action + "). Check the bot's permissions and that its role is above the person's.")
''',
    },
    "edit_message": {
        "imports": (),
        "needs": ("as_id",),
        "source": '''async def edit_message(channel_id, message_id, text):
    """Change the text of one of the bot's own messages. A problem is printed, never a crash."""
    if not as_id(channel_id) or not as_id(message_id):
        print("Edit failed. Give the channel ID and the message ID.")
        return
    try:
        message = await bot.fetch_message(str(as_id(channel_id)), str(as_id(message_id)))
        await message.edit(str(text))
    except Exception:
        print("Edit failed. The bot can only edit its own messages. Check the channel ID and the message ID.")
''',
    },
    "recall_variables": {
        "imports": ("json", "pathlib"),
        "needs": (),
        "source": '''def recall_variables(plain, lists):
    """What the bot remembered the last time it ran: a number or text for each name in `plain`, a list for each in `lists`."""
    try:
        saved = json.loads(SAVED_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}
    found = {}
    if isinstance(saved, dict):
        for name in plain:
            if name in saved and isinstance(saved[name], (int, float, str)):
                found[name] = saved[name]
        for name in lists:
            if name in saved and isinstance(saved[name], list):
                found[name] = saved[name]
    return found
''',
    },
    "remember_variables": {
        "imports": ("json", "pathlib"),
        "needs": (),
        "source": '''def remember_variables(values):
    """Keep the values of the remembered variables in a file next to the bot. A problem is printed once, never a crash."""
    try:
        text = json.dumps(values, allow_nan=False)
        if len(text) <= 250000:
            SAVED_TEMP.write_text(text, encoding="utf-8")
            SAVED_TEMP.replace(SAVED_FILE)
            return
    except Exception:
        pass
    if not SAVE_WARNED:
        SAVE_WARNED.append(True)
        print("The bot could not remember its variables. It may be keeping too much (the limit is 250,000 characters).")
''',
    },
    "reply_to_message": {
        "imports": (),
        "needs": ("as_id",),
        "source": '''async def reply_to_message(channel_id, message_id, text):
    """Reply to one message by its IDs. It can be one of the bot's own. A problem is printed, never a crash."""
    if not as_id(channel_id) or not as_id(message_id):
        print("Reply failed. Give the channel ID and the message ID.")
        return
    try:
        message = await bot.fetch_message(str(as_id(channel_id)), str(as_id(message_id)))
        await message.reply(str(text))
    except Exception:
        print("Reply failed. Check the channel ID and the message ID, and that the bot can see that channel.")
''',
    },
    "delete_message": {
        "imports": (),
        "needs": ("as_id",),
        "source": '''async def delete_message(channel_id, message_id):
    """Delete a message by its IDs. A problem is printed, never a crash."""
    if not as_id(channel_id) or not as_id(message_id):
        print("Delete failed. Give the channel ID and the message ID.")
        return
    try:
        await bot.delete_message(str(as_id(channel_id)), str(as_id(message_id)))
    except Exception:
        print("Delete failed. Check the IDs and that the bot may manage messages.")
''',
    },
    "ping_ms": {
        "imports": ("time",),
        "needs": (),
        "source": '''async def ping_ms():
    """How long Fluxer takes to answer the bot, in milliseconds (0 if it didn't answer)."""
    started = time.monotonic()
    try:
        await bot.fetch_user(str(bot.user.id))
    except Exception:
        return 0
    return round((time.monotonic() - started) * 1000)
''',
    },
    "uptime_seconds": {
        "imports": ("time",),
        "needs": (),
        "source": '''STARTED = time.monotonic()


def uptime_seconds():
    """How many seconds the bot has been running."""
    return int(time.monotonic() - STARTED)
''',
    },
    "uptime_text": {
        "imports": (),
        "needs": ("uptime_seconds",),
        "source": '''def uptime_text():
    """The time the bot has been running, like 1d 2h 3m 4s."""
    seconds = uptime_seconds()
    pieces = (
        (int(seconds / 86400), "d"),
        (int(seconds % 86400 / 3600), "h"),
        (int(seconds % 3600 / 60), "m"),
        (seconds % 60, "s"),
    )
    shown = []
    for amount, unit in pieces:
        if amount or unit == "s" or shown:
            shown.append(str(amount) + unit)
    return " ".join(shown)
''',
    },
    "send_webhook": {
        "imports": (),
        "needs": (),
        "source": '''async def send_webhook(url, content=None, embed=None, username=""):
    """Post a message through a webhook. The URL (or just ID/token) is read for its last two parts."""
    parts = str(url).strip().split("?")[0].strip("/").split("/")
    if len(parts) < 2 or not parts[-2].isdigit() or not parts[-1].replace("-", "").replace("_", "").isalnum():
        print("Webhook skipped: paste the whole webhook URL.")
        return
    try:
        await bot._http.execute_webhook(
            parts[-2],
            parts[-1],
            content=content,
            embeds=[embed.to_dict()] if embed else None,
            username=str(username).strip() or None,
        )
    except Exception:
        print("Webhook failed. Check that the URL is right and the webhook still exists.")
''',
    },
    "update_presence": {
        "imports": (),
        "needs": (),
        "source": '''presence = {"status": "online", "custom_text": "", "custom_emoji": ""}


async def update_presence(**changes):
    """Tell Fluxer what to show next to the bot's name.

    fluxer.py has no helper for a custom status yet, so the presence message is sent straight to the gateway.
    """
    presence.update(changes)
    custom = None
    emoji = str(presence["custom_emoji"]).strip()
    if presence["custom_text"] or emoji:
        custom = {"text": presence["custom_text"] or None}
        if emoji.startswith("<") and ">" in emoji:
            # a community emoji, written <:name:123> (or <a:name:123> when it moves)
            parts = emoji.strip("<>").split(":")
            if len(parts) == 3 and parts[1] and parts[2].isdigit():
                custom["emoji_id"] = parts[2]
                custom["emoji_name"] = parts[1]
        elif emoji:
            custom["emoji_name"] = emoji
    payload = fluxer.gateway.GatewayPayload(
        op=fluxer.GatewayOpcode.PRESENCE_UPDATE,
        d={"since": None, "activities": [], "status": presence["status"], "afk": False, "custom_status": custom},
    )
    await bot._gateway._send(payload)
''',
    },
}
HELPERS.update(helpers_manage.HELPERS)
#: Helpers are written in this order.
HELPER_ORDER = [
    "to_number",
    "same",
    "has_item",
    "word",
    "json_get",
    "item_of",
    "delete_item",
    "random_item",
    "random_number",
    "as_id",
    "first_mention",
    "split_args",
    "time_in",
    "keep_schedule",
    "reaction_matches",
    "has_role",
    "moderate",
    "edit_message",
    "reply_to_message",
    "delete_message",
    "ping_ms",
    "uptime_seconds",
    "uptime_text",
    "send_webhook",
    "update_presence",
    "recall_variables",
    "remember_variables",
    *helpers_manage.ORDER,
]

STDLIB_IMPORT_ORDER = ["asyncio", "datetime", "json", "logging", "math", "os", "random", "time", "zoneinfo"]


# --------------------------------------------------------------------------------------------- small utilities


def python_string(value: str) -> str:
    """A double-quoted Python string literal for ``value``. JSON string syntax is valid Python for everything we keep."""
    return json.dumps(value, ensure_ascii=False).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


_BIDI = "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"


def clean_text(value: Any, limit: int = MAX_TEXT) -> str:
    """Text for a literal: no control characters (except new lines and tabs), no bidi overrides, no lone surrogates."""
    if value is None or isinstance(value, dict | list | tuple | set):
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and math.isfinite(value) and value == int(value):
        value = int(value)
    try:
        text = value if isinstance(value, str) else str(value)
    except ValueError:  # a whole number with thousands of digits
        return ""
    kept = (ch for ch in text[: limit * 2] if ch not in _BIDI and (ch in "\n\t" or unicodedata.category(ch) != "Cc"))
    return "".join("\ufffd" if "\ud800" <= ch <= "\udfff" else ch for ch in kept)[:limit]  # lone surrogates -> U+FFFD


#: ``$$``, ``${any words}`` or ``$name``: see ``Generator.codetext``.
_CODENAME = re.compile(r"\$(?:(\$)|\{([^{}$\n]{1,80})\}|([^\W\d]\w*))")


def _squash(name: str) -> str:
    return re.sub(r"[\s_\-]+", "", name).lower()


_SIMPLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*")


def is_simple_name(code: str) -> bool:
    """A plain name, or names joined by dots (``score``, ``message.author.display_name``)."""
    return _SIMPLE_NAME.fullmatch(code) is not None


_NUMERIC_TEXT = re.compile(r"-?(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,10})?")


def numeric_literal(text: str) -> int | float | None:
    """The number a piece of text spells in its plainest form ("5", "-2.5"), else None.

    "007", "1e3", "2.50" and IDs with many digits stay text, so they come out exactly as they were typed.
    """
    if _NUMERIC_TEXT.fullmatch(text) is None:
        return None
    number = float(text) if "." in text else int(text)
    if repr(number) != text or (number == 0 and text.startswith("-")):
        return None
    return number


def _identifier_safe(text: str) -> str:
    """Replaces every character that can't be part of a Python name with an underscore."""
    if text.isidentifier():
        return text
    return "".join(ch if ("x" + ch).isidentifier() else "_" for ch in text)


def clean_command_name(raw: Any) -> str:
    """What a person typed as a command: letters, digits, underscores, hyphens and single spaces."""
    text = re.sub(r"\s+", " ", clean_text(raw, 200))
    kept = "".join(ch for ch in text if ch in "_- " or unicodedata.category(ch)[0] in "LNM")
    return re.sub(r" +", " ", kept).strip()[:MAX_COMMAND].strip()


def command_function_name(name: str) -> tuple[str, bool]:
    """The Python function name for a command, and whether the command needs ``name="..."`` to keep its exact text.

    The landing page's demo follows the same rules (it gets ``RESERVED_NAMES`` from here).
    """
    ident = re.sub(r"[\s\-]+", "_", unicodedata.normalize("NFKC", name))
    if not ident or not ident[0].isalpha():  # digits and underscores can't start the name (nor can "__")
        ident = "cmd_" + ident
    if ident in RESERVED_NAMES or ident.startswith("on_"):
        ident += "_cmd"
    ident = _identifier_safe(ident)
    return ident, ident != name


def clean_prefix(raw: Any) -> str | None:
    text = clean_text(raw, 200).replace("\n", "").replace("\t", " ")[:MAX_PREFIX]
    return text if text.strip() else None


def variable_identifier(name: str) -> str:
    """A safe Python name for a variable: lower-case words joined by underscores, never one the file already uses."""
    text = unicodedata.normalize("NFKC", clean_text(name, 200)).strip().lower()
    text = re.sub(r"[\s\-]+", "_", text)
    text = "".join(ch if (ch == "_" or ch.isalnum()) else "_" for ch in text)
    text = re.sub(r"_+", "_", text).strip("_")[:MAX_NAME]
    if not text:
        return "variable"
    if not (text[0].isalpha() or text[0] == "_"):
        text = "v_" + text
    text = _identifier_safe(text)
    if text in RESERVED_NAMES or text.startswith("on_") or text.startswith("arg_"):
        text += "_"
    return text


# --------------------------------------------------------------------------------------------- reading the workspace


@dataclass
class Node:
    type: str
    id: str
    fields: dict[str, Any]
    inputs: dict[str, Node | None]
    next: Node | None = None
    enabled: bool = True
    x: float = 0.0
    y: float = 0.0


class _TooBig(Exception):
    pass


def is_number(value: Any) -> bool:
    """True for a real, finite number (not a bool). Works on whole numbers of any size."""
    if isinstance(value, bool):
        return False
    return isinstance(value, int) or (isinstance(value, float) and math.isfinite(value))


def _number(value: Any) -> float:
    """A block's position on the page: any number is kept, anything else (or anything absurd) is 0."""
    if not is_number(value) or abs(value) > MAX_NUMBER:
        return 0.0
    return float(value)


class _Reader:
    """Reads Blockly's saved JSON into ``Node`` objects, refusing anything that is the wrong shape or too large."""

    def __init__(self) -> None:
        self.count = 0

    def block(self, raw: Any, depth: int = 0) -> Node | None:
        """A block and the stack that follows it (the chain is read in a loop, so a long stack can't overflow)."""
        head: Node | None = None
        tail: Node | None = None
        while isinstance(raw, dict):
            node = self._one(raw, depth)
            if node is None:
                break
            if tail is None:
                head = node
            else:
                tail.next = node
            tail = node
            following = raw.get("next")
            raw = following.get("block") if isinstance(following, dict) else None
        return head

    def _one(self, raw: dict[str, Any], depth: int) -> Node | None:
        if depth > MAX_DEPTH:
            raise _TooBig("Blocks are nested too deeply.")
        self.count += 1
        if self.count > MAX_BLOCKS:
            raise _TooBig(f"There are more than {MAX_BLOCKS} blocks. Remove some to continue.")
        type_ = raw.get("type")
        if not isinstance(type_, str) or len(type_) > 80:
            return None
        block_id = raw.get("id")
        block_id = block_id if isinstance(block_id, str) and 0 < len(block_id) <= 120 else f"auto-{self.count}"
        fields = raw.get("fields")
        inputs: dict[str, Node | None] = {}
        raw_inputs = raw.get("inputs")
        if isinstance(raw_inputs, dict):
            for name, slot in raw_inputs.items():
                if not isinstance(name, str) or not isinstance(slot, dict):
                    continue
                chosen = slot.get("block") if isinstance(slot.get("block"), dict) else slot.get("shadow")
                inputs[name] = self.block(chosen, depth + 1) if isinstance(chosen, dict) else None
        enabled = not (raw.get("enabled") is False or raw.get("disabled") is True or raw.get("disabledReasons"))
        return Node(
            type=type_,
            id=block_id,
            fields=fields if isinstance(fields, dict) else {},
            inputs=inputs,
            enabled=enabled,
            x=_number(raw.get("x")),
            y=_number(raw.get("y")),
        )


def _read_state(state: Any) -> tuple[list[Node], dict[str, dict[str, str]], list[Diagnostic]]:
    """The top-level blocks (each one starts a stack), the variables by id, and anything wrong with the shape."""
    top: list[Node] = []
    variables: dict[str, dict[str, str]] = {}
    if not isinstance(state, dict):
        return top, variables, [Diagnostic("error", "The workspace is empty or damaged.")]
    raw_vars = state.get("variables")
    if isinstance(raw_vars, list):
        for item in raw_vars[:500]:
            if isinstance(item, dict) and isinstance(item.get("id"), str) and isinstance(item.get("name"), str):
                kind = item.get("type") if isinstance(item.get("type"), str) else ""
                variables[item["id"]] = {"name": clean_text(item["name"], 200), "type": kind}
    blocks = state.get("blocks")
    raw_top = blocks.get("blocks") if isinstance(blocks, dict) else None
    reader = _Reader()
    if isinstance(raw_top, list):
        for raw in raw_top:
            node = reader.block(raw)
            if node is not None:
                top.append(node)
    return top, variables, []


# --------------------------------------------------------------------------------------------- expressions


@dataclass(frozen=True)
class Expr:
    """A piece of Python that has a value: its code, how tightly it binds, and what kind of value it is."""

    code: str
    prec: int
    kind: str  # text | number | boolean | list | any
    literal: Any = None  # the Python value, when the expression is a literal


def text_literal(value: str) -> Expr:
    cleaned = clean_text(value)
    return Expr(python_string(cleaned), P_ATOM, "text", cleaned)


def number_literal(value: int | float) -> Expr:
    if isinstance(value, float) and not math.isfinite(value):
        value = 0
    return Expr(repr(value), P_UNARY if value < 0 else P_ATOM, "number", value)


def wrap(expr: Expr, minimum: int) -> str:
    """The expression's code, in brackets if it binds more loosely than ``minimum``."""
    return expr.code if expr.prec >= minimum else f"({expr.code})"


def whole_number(expr: Expr) -> str:
    """Code for a whole number (loop counts, random ranges): a literal stays as it is, anything else goes through int()."""
    if isinstance(expr.literal, int | float) and not isinstance(expr.literal, bool):
        return repr(int(expr.literal))
    return f"int({expr.code})"


def plain_text_literal(expr: Expr) -> bool:
    """A text literal that can't be mistaken for a number ("hello", but not "5")."""
    return isinstance(expr.literal, str) and numeric_literal(expr.literal) is None


# --------------------------------------------------------------------------------------------- code rows


class Rows:
    """Lines of code with their indentation, and which lines each block wrote (rows, counting from 0)."""

    def __init__(self) -> None:
        self.items: list[tuple[int, str]] = []
        self.spans: dict[str, list[int]] = {}

    def __len__(self) -> int:
        return len(self.items)

    def add(self, indent: int, text: str) -> None:
        for line in text.split("\n"):
            self.items.append((indent, line))

    def mark(self, block_id: str, start: int) -> None:
        """The block wrote everything from row ``start`` to the end, nested blocks included."""
        self.spans[block_id] = [start, len(self.items) - 1]

    def extend(self, other: Rows) -> None:
        offset = len(self.items)
        self.items.extend(other.items)
        for block_id, (first, last) in other.spans.items():
            self.spans[block_id] = [first + offset, last + offset]


def _parts_of(block_type: str) -> dict[str, dict[str, Any]]:
    """The named parts of a block (inputs, fields, menus, variables, files) by name."""
    cached = _PARTS.get(block_type)
    if cached is None:
        cached = {}
        for line in catalogue.BLOCKS[block_type]["lines"]:
            for part in line:
                if isinstance(part, dict):
                    name = part.get("input") or part.get("field") or part.get("menu") or part.get("var")
                    name = name or part.get("asset") or part.get("number") or part.get("embed")
                    if name:
                        cached[name] = part
        _PARTS[block_type] = cached
    return cached


_PARTS: dict[str, dict[str, dict[str, Any]]] = {}


# --------------------------------------------------------------------------------------------- the generator


@dataclass
class Context:
    """What the script a block sits in can offer: a message (``ctx`` or ``message``), a member, command text."""

    kind: str  # ready | message | command | member_join | member_leave | bot_join | reaction_add | reaction_remove
    hat: Node
    message_var: str | None = None
    member: bool = False
    command_text: bool = False
    args: dict[str, str] = field(default_factory=dict)  # a command's argument names (squashed) -> python names
    locked: bool = False  # the command is only for people with a permission
    moderation: Node | None = None  # the first block in this script that acts on other people
    assigned: set[str] = field(default_factory=set)  # variables this script gives a value (they need ``global``)
    loops: int = 0  # how many loops the block being written sits inside

    @property
    def provides(self) -> set[str]:
        out: set[str] = set()
        if self.message_var:
            out.add("message")
        if self.kind == "command":
            out.add("command")
        if self.member:
            out.add("member")
        if self.kind.startswith("reaction"):
            out.add("reaction")
        if self.kind == "bot_join":
            out.add("community")
        return out

    @property
    def channel_code(self) -> str:
        """Python for the ID of the channel this script is running in (``None`` when there is none)."""
        if self.message_var:
            return f"{self.message_var}.channel_id"
        if self.kind.startswith("reaction"):
            return "event.channel_id"
        return "None"

    @property
    def guild_code(self) -> str:
        """Python for the ID of the community this script is running in."""
        if self.message_var:
            return f"{self.message_var}.guild_id"
        if self.member:
            return "member.guild_id"
        if self.kind == "bot_join":
            return "guild.id"
        if self.kind.startswith("reaction"):
            return "event.guild_id"
        return "None"


class Generator:
    def __init__(self, assets: Mapping[str, str] | None) -> None:
        self.assets = assets
        self.diagnostics: list[Diagnostic] = []
        self.dropped = 0
        self.counts = {"error": 0, "warning": 0}
        self.variables: dict[str, dict[str, str]] = {}
        self.idents: dict[str, str] = {}  # variable id -> python name
        self.used_vars: dict[str, str] = {}  # python name -> kind, for the variables the blocks actually use
        self.remembered: dict[str, str] = {}  # python name -> kind, for the variables a "remember" block keeps
        self.keeps = False  # a block that changes a remembered variable was written
        self.imports: set[str] = set()
        self.helpers: set[str] = set()
        self.uses_assets = False
        self.uses_log = False
        self.asset_names: list[str] = []
        self.function_names: set[str] = set()
        self.variable_names: set[str] = set()
        self.name_counters: dict[str, int] = {}
        self.commands: dict[str, str] = {}
        self.event_counts: dict[str, int] = {}
        self.prefix = "!"
        self.schedules: list[str] = []  # one line each for the list the ready handler starts

    # ---- diagnostics
    def _add(self, level: str, message: str, node: Node | None) -> None:
        if self.counts[level] >= MAX_MESSAGES:
            self.dropped += 1  # a damaged workspace can't make the reply huge; the first ones are the useful ones
            return
        self.counts[level] += 1
        self.diagnostics.append(Diagnostic(level, message, node.id if node else None))

    def error(self, message: str, node: Node | None = None) -> None:
        self._add("error", message, node)

    def warn(self, message: str, node: Node | None = None) -> None:
        self._add("warning", message, node)

    def unknown_block(self, node: Node) -> None:
        self.error(f"This editor doesn't know a block called “{node.type}”.", node)

    def unique_function_name(self, base: str) -> str:
        """``base``, or ``base_2``, ``base_3``... when a function or a variable already has the name."""
        name, number = base, self.name_counters.get(base, 2)
        while name in self.function_names or name in self.variable_names:
            name, number = f"{base}_{number}", number + 1
        self.name_counters[base] = number
        self.function_names.add(name)
        return name

    # ---- variables
    def assign_variable_names(self, variables: dict[str, dict[str, str]]) -> None:
        self.variables = variables
        taken: set[str] = set()
        for var_id, info in variables.items():
            base = variable_identifier(info["name"])
            ident, number = base, 2
            while ident in taken:
                ident, number = f"{base}_{number}", number + 1
            taken.add(ident)
            self.idents[var_id] = ident
        self.variable_names = set(self.idents.values())

    def _variable_of(self, node: Node, name: str) -> tuple[str | None, dict[str, str] | None]:
        """(id, details) of the variable a block's variable field points at, or (None, None)."""
        raw = node.fields.get(name)
        var_id = raw.get("id") if isinstance(raw, dict) else None
        info = self.variables.get(var_id) if isinstance(var_id, str) else None
        if info is None and isinstance(raw, str):  # older saves keep the name instead of the id
            for key, candidate in self.variables.items():
                if candidate["name"] == raw:
                    var_id, info = key, candidate
                    break
        if info is None or not isinstance(var_id, str):
            return None, None
        return var_id, info

    def resolve_variable(self, node: Node, name: str, kinds: list[str]) -> tuple[str, str]:
        """(python name, kind) for a variable field, or a placeholder name if the field points at nothing."""
        var_id, info = self._variable_of(node, name)
        if info is None or var_id is None:
            self.error("Pick a variable in this block.", node)
            self.used_vars.setdefault("variable", "")  # a stand-in, so the code around the mistake stays readable
            return "variable", ""
        kind = info["type"]
        if kind not in kinds:
            wanted = "a list" if kinds == ["List"] else "a variable that isn't a list"
            self.warn(f"“{info['name']}” isn't {wanted}. It may not work here.", node)
        ident = self.idents[var_id]
        self.used_vars.setdefault(ident, kind)
        return ident, kind

    # ---- codenames ($authorID, $varCoins ...)
    def _find_variable(self, wanted: str, kind: str) -> tuple[str, str] | None:
        """(python name, kind) of the variable of ``kind`` whose name is ``wanted``. Case, spaces and ``_`` don't count."""
        squash = _squash(wanted)
        if not squash:
            return None
        for var_id, info in self.variables.items():
            if info["type"] == kind and (info["name"] == wanted or _squash(info["name"]) == squash):
                return self.idents[var_id], kind
        return None

    def _codename_piece(self, ref: str, node: Node, ctx: Context) -> Expr | None:
        """What ``$ref`` stands for, or None when no block or variable has that codename."""
        type_ = catalogue.CODENAMES.get(ref.lower())
        if type_ is not None:  # the same block, as if it were dropped in here
            return self.value(Node(type_, node.id, {}, {}), "raw", ctx, node)
        text = ref.strip()
        lowered = text.lower()
        for prefix, kind in (("var", ""), ("list", "List"), ("count", "List")):
            if not lowered.startswith(prefix):
                continue
            rest = text[len(prefix) :].lstrip(": ")
            if not rest:
                continue
            found = self._find_variable(rest, kind)
            if found is None:
                other = self._find_variable(rest, "List" if kind == "" else "")
                if other is not None:
                    hint = "$var" if kind == "List" else "$list"
                    self.warn(f"“{rest}” is not that kind of variable. Try {hint}{rest.replace(' ', '')}.", node)
                    return Expr("", P_ATOM, "text", "")
                continue
            ident, _kind = found
            self.used_vars.setdefault(ident, kind)
            if prefix == "var":
                return Expr(ident, P_ATOM, "any")
            if prefix == "list":
                return Expr(f'", ".join(str(item) for item in {ident})', P_ATOM, "text")
            return Expr(f"len({ident})", P_ATOM, "number")
        if lowered.startswith("arg") and ctx.args:
            ident = ctx.args.get(_squash(text[3:].lstrip(": ")))
            if ident is not None:
                return Expr(ident, P_ATOM, "text")
        return None

    def codetext(self, node: Node, ctx: Context, text: str) -> Expr:
        """Text with codenames in it (``Coins: $varCoins``) as one expression. ``$$`` writes a single ``$``."""
        if "$" not in text:
            return text_literal(text)
        pieces: list[Expr] = []
        position = 0
        warned: set[str] = set()
        for match in _CODENAME.finditer(text):
            if match.start() > position:
                pieces.append(text_literal(text[position : match.start()]))
            position = match.end()
            if match.group(1):  # $$
                pieces.append(text_literal("$"))
                continue
            ref = match.group(2) or match.group(3)
            piece = self._codename_piece(ref, node, ctx)
            if piece is None:
                if ref not in warned:
                    warned.add(ref)
                    self.warn(
                        f"I don't know the codename “${ref}”, so it is written as it is. Use $$ for a plain $.", node
                    )
                pieces.append(text_literal(match.group(0)))
            else:
                pieces.append(piece)
        if position < len(text):
            pieces.append(text_literal(text[position:]))
        return _assemble(self, pieces, node)

    # ---- field readers
    def field_text(self, node: Node, name: str) -> str:
        part = _parts_of(node.type)[name]
        value = node.fields.get(name)
        if value is None or isinstance(value, dict | list):
            return part["default"]
        return clean_text(value, part.get("max", MAX_TEXT))

    def menu_value(self, node: Node, name: str) -> str:
        part = _parts_of(node.type)[name]
        value = node.fields.get(name)
        if isinstance(value, str) and any(value == option[1] for option in part["options"]):
            return value
        self.warn(
            f"“{clean_text(value, 40)}” isn't one of the choices in this block, so “{part['default']}” is used.", node
        )
        return part["default"]

    def number_value(self, node: Node, name: str) -> int | float:
        part = _parts_of(node.type)[name]
        value = node.fields.get(name)
        if isinstance(value, str):
            try:
                value = float(value.strip())
            except ValueError:
                value = None
        if not is_number(value):
            return part["default"]
        if abs(value) > MAX_NUMBER:
            self.warn(f"That number is too big, so {part['default']} is used.", node)
            return part["default"]
        return int(value) if isinstance(value, float) and value == int(value) else value

    def asset_value(self, node: Node, name: str) -> str | None:
        part = _parts_of(node.type)[name]
        raw = node.fields.get(name)
        return self.checked_asset(node, raw if isinstance(raw, str) else "", part["kinds"])

    def checked_asset(self, node: Node, file_name: str, kinds: list[str]) -> str | None:
        """``file_name`` if it is an uploaded file this block may use, else None (and the reason is reported)."""
        self.uses_assets = True  # even when the choice is wrong, the file defines ASSETS so it stays readable
        self.imports.add("pathlib")
        if not file_name:
            self.error("Choose a file in this block. Upload one on the Files tab first.", node)
            return None
        if not assetlib.is_safe_name(file_name):
            self.error("That isn't a file name this editor can use.", node)
            return None
        if self.assets is not None:
            kind = self.assets.get(file_name)
            if kind is None:
                self.error(f"The file “{file_name}” isn't uploaded. Add it on the Files tab.", node)
                return None
            if kind not in kinds:
                self.error(f"“{file_name}” is a {kind} file, but this block needs {' or '.join(kinds)}.", node)
                return None
        if file_name not in self.asset_names:
            self.asset_names.append(file_name)
        return file_name

    def embed_options(self, node: Node, name: str = "OPTIONS") -> dict[str, Any]:
        """What the pop-up of an embed block set (colour, link, pictures, author, footer, time), checked again."""
        part = _parts_of(node.type)[name]
        raw = node.fields.get(name)
        if raw is None and "COLOR" in node.fields:  # saved before the pop-up existed: the colour was a menu
            raw = embeds.from_legacy_color(node.fields.get("COLOR"))
        return embeds.parse(raw, files=part["files"])

    # ---- blocks as values
    def value(self, node: Node | None, want: str, ctx: Context, parent: Node, *, quiet: bool = False) -> Expr:
        """The block in a socket, as an expression of the kind the socket wants.

        ``want`` is text, number, boolean, list or any (a number-looking text literal becomes a number), or raw
        (the block exactly as it is).
        """
        if node is None or not node.enabled:
            if not quiet and want == "boolean":
                self.warn("A condition is empty, so it counts as false.", parent)
            elif not quiet and want == "list":
                self.warn("A list socket is empty, so an empty list is used.", parent)
            return _EMPTY[want]
        spec = catalogue.BLOCKS.get(node.type)
        if spec is None:
            self.unknown_block(node)
            return _EMPTY[want]
        if spec["shape"] not in ("value", "boolean", "literal"):
            self.error("This block can't be used inside another block.", node)
            return _EMPTY[want]
        if not self.check_needs(node, spec, ctx):
            return _EMPTY[want]
        return self.coerce(VALUES[node.type](self, node, ctx), want, node)

    def check_needs(self, node: Node, spec: dict[str, Any], ctx: Context) -> bool:
        needs = spec["needs"]
        if not needs or any(need in ctx.provides for need in needs):
            return True
        options = " or ".join(_NEEDS_LABELS[need] for need in needs)
        label = catalogue.flat_label(node.type)
        self.error(f"“{label}” needs {options}, but “{HAT_LABELS[ctx.kind]}” doesn't have one.", node)
        return False

    def coerce(self, expr: Expr, want: str, node: Node) -> Expr:
        kind = expr.kind
        if want == "raw" or want == kind:
            return expr
        if want == "any":
            if isinstance(expr.literal, str):
                number = numeric_literal(expr.literal)
                if number is not None:
                    return number_literal(number)
            return expr
        if want == "text":
            if isinstance(expr.literal, bool):
                return text_literal("True" if expr.literal else "False")
            if kind == "number" and expr.literal is not None:
                return text_literal(str(expr.literal))
            return Expr(f"str({expr.code})", P_ATOM, "text")
        if want == "number":
            if kind == "any":
                return Expr(expr.code, expr.prec, "number")
            if kind == "text":
                if isinstance(expr.literal, str):
                    number = numeric_literal(expr.literal)
                    if number is not None:
                        return number_literal(number)
                    self.warn(f"“{clean_text(expr.literal, 30)}” isn't a number, so 0 is used.", node)
                    return number_literal(0)
                self.helpers.add("to_number")
                return Expr(f"to_number({expr.code})", P_ATOM, "number")
            if kind == "boolean":
                return Expr(f"int({expr.code})", P_ATOM, "number")
            self.warn("A list can't be used as a number, so 0 is used.", node)
            return number_literal(0)
        if want == "boolean":
            if kind == "any":
                return Expr(expr.code, expr.prec, "boolean")
            return Expr(f"bool({expr.code})", P_ATOM, "boolean")
        if want == "list":
            if kind == "any":
                return Expr(expr.code, expr.prec, "list")
            self.warn(f"A {kind} can't be used as a list, so an empty list is used.", node)
            return _EMPTY["list"]
        return expr

    def input(self, node: Node, name: str, ctx: Context) -> Expr:
        """What is in a socket, turned into the kind the socket is declared to hold."""
        return self.value(node.inputs.get(name), _parts_of(node.type)[name]["type"], ctx, node)

    def raw(self, node: Node, name: str, ctx: Context) -> Expr:
        """What is in a socket, exactly as the block (or the box in the socket) says."""
        return self.value(node.inputs.get(name), "raw", ctx, node, quiet=True)

    # ---- the pieces of a script
    def statements(self, first: Node | None, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
        """Writes a stack of blocks."""
        node = first
        while node is not None:
            if node.enabled:
                spec = catalogue.BLOCKS.get(node.type)
                start = len(rows)
                if spec is None:
                    self.unknown_block(node)
                elif spec["shape"] not in ("statement", "cap"):
                    self.error("This block can't be used as a step in a script.", node)
                elif self.check_needs(node, spec, ctx):
                    STATEMENTS[node.type](self, node, ctx, rows, indent, depth)
                    if len(rows) > start:
                        self.keep_after(node, rows, indent)
                        rows.mark(node.id, start)
                    if spec["shape"] == "cap" and node.next is not None:
                        self.warn("The blocks below this one never run, so they are left out.", node.next)
                        return
            node = node.next

    def keep_after(self, node: Node, rows: Rows, indent: int) -> None:
        """After a block that gives a remembered variable (or list) a new value, the values are saved."""
        wanted = CHANGES_VARIABLE.get(node.type)
        if wanted is None or not self.remembered:
            return
        var_id, _info = self._variable_of(node, wanted)
        if var_id is not None and self.idents.get(var_id) in self.remembered:
            self.need("remember_variables")
            self.keeps = True
            rows.add(indent, "keep_variables()")

    def body(
        self,
        first: Node | None,
        ctx: Context,
        rows: Rows,
        indent: int,
        depth: int,
        *,
        loop: bool = False,
        owner: Node | None = None,
    ) -> None:
        """The inside of a C-shaped block or a script. A loop yields to other tasks after every round."""
        if depth > MAX_DEPTH:
            raise _TooBig("Blocks are nested too deeply.")
        start = len(rows)
        if loop:
            if ctx.loops >= MAX_LOOP_NESTING:
                self.error("These loops are nested too deeply. Try fewer loops inside loops.", owner)
                rows.add(indent, "pass")
                return
            ctx.loops += 1
        self.statements(first, ctx, rows, indent, depth + 1)
        if loop:
            ctx.loops -= 1
            self.imports.add("asyncio")
            rows.add(indent, "await asyncio.sleep(0)  # let other things run")
        elif len(rows) == start:
            rows.add(indent, "pass")

    # ---- templates
    _PLACEHOLDER = re.compile(r"\{([A-Za-z_]+)(\^|!)?\}")

    def render(self, node: Node, ctx: Context, template: str) -> str:
        """Fills a template: ``{TEXT}`` is a socket, ``{TEXT^}`` a socket used as the start of a method call, ``{MENU!}``
        a menu choice written bare, ``{msg}`` the message variable and ``{VAR}`` / ``{FILE}`` the variable or file."""
        parts = _parts_of(node.type)

        def fill(match: re.Match[str]) -> str:
            name, mode = match.group(1), match.group(2)
            if name == "msg":
                return ctx.message_var or "message"
            if name == "guild":
                return ctx.guild_code
            if name == "here":
                return ctx.channel_code
            part = parts[name]
            if "input" in part:
                expr = self.input(node, name, ctx)
                return wrap(expr, P_ATOM) if mode == "^" else expr.code
            if "menu" in part:
                chosen = self.menu_value(node, name)
                return chosen if mode == "!" else python_string(chosen)
            if "field" in part:
                return python_string(self.field_text(node, name))
            if "var" in part:
                return self.resolve_variable(node, name, part["kinds"])[0]
            if "asset" in part:
                return python_string(self.asset_value(node, name) or "")
            raise KeyError(name)

        return self._PLACEHOLDER.sub(fill, template)

    def need(self, *names: str) -> None:
        for name in names:
            if name in HELPERS:
                self.helpers.add(name)
            else:
                self.imports.add(name)


_NEEDS_LABELS = {
    "message": "a message",
    "command": "a command",
    "member": "a member who joined or left",
    "community": "a community the bot just joined",
    "reaction": "a reaction",
}
_EMPTY = {
    "text": text_literal(""),
    "number": number_literal(0),
    "boolean": Expr("False", P_ATOM, "boolean", False),
    "list": Expr("[]", P_ATOM, "list"),
    "any": text_literal(""),
    "raw": text_literal(""),
}

# --------------------------------------------------------------------------------------------- statements

StatementFn = Callable[[Generator, Node, Context, Rows, int, int], None]
ValueFn = Callable[[Generator, Node, Context], Expr]
STATEMENTS: dict[str, StatementFn] = {}
VALUES: dict[str, ValueFn] = {}


def statement_template(block_type: str, template: str, *needs: str) -> None:
    def write(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
        gen.need(*needs)
        rows.add(indent, gen.render(node, ctx, template))

    STATEMENTS[block_type] = write


def value_template(block_type: str, template: str, *needs: str) -> None:
    kind = catalogue.BLOCKS[block_type]["returns"]

    def make(gen: Generator, node: Node, ctx: Context) -> Expr:
        gen.need(*needs)
        return Expr(gen.render(node, ctx, template), P_ATOM, kind)

    VALUES[block_type] = make


statement_template("sff_set_status", "await update_presence(status={STATUS})", "update_presence")
statement_template(
    "sff_set_custom_status", "await update_presence(custom_text={TEXT}, custom_emoji={EMOJI})", "update_presence"
)
statement_template("sff_console_print", "print({TEXT})")
statement_template("sff_reply", "await {msg}.reply({TEXT})")
statement_template("sff_send_here", "await {msg}.send({TEXT})")
statement_template("sff_send_channel", "channel = await bot.fetch_channel({CHANNEL})\nawait channel.send({TEXT})")
statement_template("sff_react", "await {msg}.add_reaction({EMOJI})")
statement_template("sff_delete_message", "await {msg}.delete()")
statement_template("sff_dm_author", "await {msg}.author.send({TEXT})")
statement_template("sff_dm_member", "user = await bot.fetch_user(str(member.user.id))\nawait user.send({TEXT})")
statement_template(
    "sff_give_role",
    # The member of a join event carries no connection to Fluxer, so it is fetched again through the community.
    "guild = await bot.fetch_guild(str(member.guild_id))\n"
    "joined = await guild.fetch_member(member.user.id)\n"
    "await joined.add_role(int({ROLE}))",
)
ACTS_ON_PEOPLE = frozenset(
    {
        "sff_timeout_member",
        "sff_untimeout_member",
        "sff_kick_member",
        "sff_ban_member",
        "sff_unban_member",
        "sff_give_role_to",
        "sff_take_role_from",
        "sff_set_nickname",
    }
)


def moderation_template(block_type: str, template: str) -> None:
    """A block that acts on other people. Remembers the first one in the script, so the compiler can warn if
    nobody is checked for permission."""

    def write(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
        gen.need("moderate", "as_id")
        if ctx.moderation is None:
            ctx.moderation = node
        rows.add(indent, gen.render(node, ctx, template))

    STATEMENTS[block_type] = write


moderation_template("sff_timeout_member", 'await moderate({guild}, "timeout", {USER}, {MINUTES}, {REASON})')
moderation_template("sff_untimeout_member", 'await moderate({guild}, "untimeout", {USER}, 0, {REASON})')
moderation_template("sff_kick_member", 'await moderate({guild}, "kick", {USER}, 0, {REASON})')
moderation_template("sff_ban_member", 'await moderate({guild}, "ban", {USER}, 0, {REASON})')
moderation_template("sff_unban_member", 'await moderate({guild}, "unban", {USER}, 0, {REASON})')
moderation_template("sff_set_nickname", 'await moderate({guild}, "nick", {USER}, {NICK}, {REASON})')
moderation_template("sff_give_role_to", 'await moderate({guild}, "add_role", {USER}, {ROLE})')
moderation_template("sff_take_role_from", 'await moderate({guild}, "remove_role", {USER}, {ROLE})')
statement_template(
    "sff_reaction_give_role", 'await moderate({guild}, "add_role", event.user_id, {ROLE})', "moderate", "as_id"
)
statement_template(
    "sff_reaction_take_role", 'await moderate({guild}, "remove_role", event.user_id, {ROLE})', "moderate", "as_id"
)
#: Blocks that change the community itself. Anyone who can reach them can reshape the community, so the compiler
#: warns when nobody is checked first (the same warning the moderation blocks get).
MANAGES_COMMUNITY = frozenset(
    {
        "sff_create_channel",
        "sff_delete_channel",
        "sff_create_role",
        "sff_delete_role",
        "sff_forum_tag_add",
        "sff_forum_tag_remove",
    }
)


def management_template(block_type: str, template: str, *needs: str) -> None:
    def write(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
        gen.need(*needs)
        if ctx.moderation is None:
            ctx.moderation = node
        rows.add(indent, gen.render(node, ctx, template))

    STATEMENTS[block_type] = write


management_template(
    "sff_create_channel",
    "await make_channel({guild}, {KIND!}, {NAME}, {EXTRA}, {PARENT})",
    "make_channel",
)
management_template("sff_delete_channel", "await remove_channel({ID})", "remove_channel")
management_template(
    "sff_create_role",
    "await make_role({guild}, {NAME}, {COLOR!}, {HOIST!}, {MENTION!})",
    "make_role",
)
management_template("sff_delete_role", "await remove_role({guild}, {ID})", "remove_role")
management_template("sff_forum_tag_add", "await forum_tag_add({CHANNEL}, {NAME})", "forum_tag_add")
management_template("sff_forum_tag_remove", "await forum_tag_remove({CHANNEL}, {NAME})", "forum_tag_remove")

statement_template("sff_thread_start", "await make_thread({CHANNEL} or {here}, {NAME}, {KIND})", "make_thread")
statement_template(
    "sff_thread_from_message",
    "await thread_from_message({msg}.channel_id, {msg}.id, {NAME})",
    "thread_from_message",
)
statement_template("sff_thread_send", "await send_in_thread({THREAD}, {TEXT})", "send_in_thread")
statement_template("sff_thread_change", "await change_thread({THREAD}, {ACTION})", "change_thread")
statement_template("sff_forum_post", "await forum_post({CHANNEL}, {TITLE}, {TEXT}, {TAGS})", "forum_post")
statement_template(
    "sff_forum_post_picture",
    "await forum_post({CHANNEL}, {TITLE}, {TEXT}, {TAGS}, fluxer.File(ASSETS / {FILE}))",
    "forum_post",
)
statement_template(
    "sff_forum_post_link",
    "await forum_post({CHANNEL}, {TITLE}, {TEXT}, {TAGS}, None, {PICTURE})",
    "forum_post",
)

statement_template(
    "sff_typing_here", "channel = await bot.fetch_channel(str({msg}.channel_id))\nawait channel.trigger_typing()"
)
statement_template("sff_typing_channel", "channel = await bot.fetch_channel({CHANNEL})\nawait channel.trigger_typing()")
statement_template("sff_edit_message", "await edit_message({CHANNEL}, {ID}, {TEXT})", "edit_message", "as_id")
statement_template(
    "sff_reply_to_message", "await reply_to_message({CHANNEL}, {ID}, {TEXT})", "reply_to_message", "as_id"
)
statement_template("sff_delete_message_by_id", "await delete_message({CHANNEL}, {ID})", "delete_message", "as_id")


def _send_and_save(where: str) -> StatementFn:
    """Send a message and keep its ID in a variable, so another block can edit or delete it later."""

    def write(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
        ident = gen.resolve_variable(node, "VAR", [""])[0]
        ctx.assigned.add(ident)
        text = gen.input(node, "TEXT", ctx).code
        if where == "here":
            rows.add(indent, f"{ident} = str((await {ctx.message_var}.send({text})).id)")
        else:
            rows.add(indent, f"channel = await bot.fetch_channel({gen.input(node, 'CHANNEL', ctx).code})")
            rows.add(indent, f"{ident} = str((await channel.send({text})).id)")

    return write


STATEMENTS["sff_send_here_save_id"] = _send_and_save("here")
STATEMENTS["sff_send_channel_save_id"] = _send_and_save("channel")


def _webhook_statement(with_embed: bool) -> StatementFn:
    def write(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
        gen.need("send_webhook")
        url = gen.input(node, "URL", ctx).code
        name = gen.input(node, "NAME", ctx).code
        if with_embed:
            _write_embed(gen, node, ctx, rows, indent)
            rows.add(indent, f"await send_webhook({url}, embed=embed, username={name})")
        else:
            rows.add(indent, f"await send_webhook({url}, {gen.input(node, 'TEXT', ctx).code}, username={name})")

    return write


STATEMENTS["sff_webhook_send"] = _webhook_statement(False)
STATEMENTS["sff_webhook_embed"] = _webhook_statement(True)

statement_template("sff_wait", "await asyncio.sleep({SECONDS})", "asyncio")
statement_template("sff_stop_script", "return")
statement_template("sff_list_add", "{LIST}.append({ITEM})")
statement_template("sff_list_delete", "delete_item({LIST}, {N})", "delete_item")
statement_template("sff_list_clear", "{LIST}.clear()")
statement_template("sff_reply_image", "await {msg}.reply(file=fluxer.File(ASSETS / {FILE}))")
statement_template("sff_send_image", "await {msg}.send(file=fluxer.File(ASSETS / {FILE}))")
statement_template("sff_reply_file", "await {msg}.reply(file=fluxer.File(ASSETS / {FILE}))")

value_template("sff_bot_name", "bot.user.username")
value_template("sff_bot_community_count", "len(bot.guilds)")
value_template("sff_bot_ping", "(await ping_ms())", "ping_ms")
value_template("sff_bot_uptime_seconds", "uptime_seconds()", "uptime_seconds")
value_template("sff_bot_uptime_text", "uptime_text()", "uptime_text")
value_template("sff_msg_text", "{msg}.content")
value_template("sff_msg_author_name", "{msg}.author.display_name")
value_template("sff_msg_author_mention", "{msg}.author.mention")
value_template("sff_msg_author_id", "str({msg}.author.id)")
value_template("sff_msg_channel_id", "str({msg}.channel_id)")
value_template("sff_msg_id", "str({msg}.id)")
value_template("sff_msg_author_is_bot", "{msg}.author.bot")
value_template("sff_reactor_id", "str(event.user_id)")
value_template("sff_first_mention_id", "first_mention({msg})", "first_mention")
value_template("sff_author_has_role", "(await has_role({guild}, {msg}.author.id, {ROLE}))", "has_role", "as_id")
value_template("sff_member_name", "member.display_name")
value_template("sff_member_mention", "member.mention")
value_template("sff_member_id", "str(member.user.id)")
value_template("sff_text_length", "len({TEXT})")
value_template("sff_word", "word({TEXT}, {N})", "word")
value_template("sff_replace", "{TEXT^}.replace({A}, {B})")
value_template("sff_to_number", "to_number({TEXT})", "to_number")
value_template("sff_list_item", "item_of({LIST}, {N})", "item_of")
value_template("sff_list_length", "len({LIST})")
value_template("sff_list_random", "random_item({LIST})", "random_item")
value_template("sff_list_join", "{SEP^}.join(str(x) for x in {LIST})")
value_template("sff_new_channel_id", 'made["channel"]', "made")
value_template("sff_new_role_id", 'made["role"]', "made")
value_template("sff_new_thread_id", 'made["thread"]', "made")
value_template("sff_forum_tags", "(await forum_tags({CHANNEL}))", "forum_tags", "as_id")
value_template("sff_json_get", "json_get({VAR}, {KEY})", "json_get")
value_template("sff_file_text", '(ASSETS / {FILE}).read_text(encoding="utf-8")')


def _console_log(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
    gen.uses_log = True
    gen.imports.add("logging")
    rows.add(indent, gen.render(node, ctx, "log.{LEVEL!}({TEXT})"))


def _write_embed(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int) -> list[str]:
    """Writes ``embed = fluxer.Embed(...)`` and what the pop-up added. Returns the files to send with it."""
    options = gen.embed_options(node)
    title = gen.input(node, "TITLE", ctx).code
    text = gen.input(node, "TEXT", ctx).code
    colour = f"0x{embeds.rgb(options):06X}"
    extras = {"url", "image", "thumbnail", "author", "footer", "time"} & set(options)
    if not extras:  # the plain card is one line, as it always was
        rows.add(indent, f"embed = fluxer.Embed(title={title}, description={text}, color={colour})")
        return []
    arguments = [f"title={title}", f"description={text}"]
    if "url" in options:
        arguments.append(f"url={python_string(options['url'])}")
    arguments.append(f"color={colour}")
    if options.get("time"):
        gen.imports.add("datetime")
        arguments.append("timestamp=datetime.datetime.now(datetime.timezone.utc).isoformat()")
    rows.add(indent, "embed = fluxer.Embed(")
    for argument in arguments:
        rows.add(indent + 1, argument + ",")
    rows.add(indent, ")")
    files: list[str] = []
    for key, method in (("image", "set_image"), ("thumbnail", "set_thumbnail")):
        value = options.get(key)
        if not value:
            continue
        chosen = embeds.file_name(value)
        if chosen is None:
            rows.add(indent, f"embed.{method}(url={python_string(value)})")
            continue
        if gen.checked_asset(node, chosen, ["image"]) is None:
            continue
        # The picture is sent with the message under a plain name of its own, so its address never has to be escaped.
        plain = f"{key}{assetlib.extension(chosen)}"
        rows.add(indent, f"embed.{method}(url={python_string('attachment://' + plain)})")
        files.append(f"fluxer.File(ASSETS / {python_string(chosen)}, filename={python_string(plain)})")
    if "author" in options:
        arguments = [f"name={gen.codetext(node, ctx, options['author']).code}"]
        if "author_icon" in options:
            arguments.append(f"icon_url={python_string(options['author_icon'])}")
        rows.add(indent, f"embed.set_author({', '.join(arguments)})")
    if "footer" in options:
        arguments = [f"text={gen.codetext(node, ctx, options['footer']).code}"]
        if "footer_icon" in options:
            arguments.append(f"icon_url={python_string(options['footer_icon'])}")
        rows.add(indent, f"embed.set_footer({', '.join(arguments)})")
    return files


def _embed_statement(verb: str, *, channel: bool = False) -> StatementFn:
    """An embed (a card), sent as a new message or as a reply, or sent to a channel picked by its ID."""

    def write(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
        if channel:
            rows.add(indent, f"channel = await bot.fetch_channel({gen.input(node, 'CHANNEL', ctx).code})")
        files = _write_embed(gen, node, ctx, rows, indent)
        sent = "embed=embed"
        if len(files) == 1:
            sent += f", file={files[0]}"
        elif files:
            sent += f", files=[{', '.join(files)}]"
        rows.add(indent, f"await {'channel' if channel else ctx.message_var}.{verb}({sent})")

    return write


STATEMENTS["sff_console_log"] = _console_log
STATEMENTS["sff_send_embed"] = _embed_statement("send")
STATEMENTS["sff_reply_embed"] = _embed_statement("reply")
STATEMENTS["sff_send_embed_channel"] = _embed_statement("send", channel=True)


def _set_variable(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
    ident = gen.resolve_variable(node, "VAR", [""])[0]
    ctx.assigned.add(ident)
    rows.add(indent, f"{ident} = {gen.input(node, 'VALUE', ctx).code}")


def _change_variable(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
    ident = gen.resolve_variable(node, "VAR", [""])[0]
    ctx.assigned.add(ident)
    rows.add(indent, f"{ident} += {gen.input(node, 'BY', ctx).code}")


def _list_set(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
    ident = gen.resolve_variable(node, "LIST", ["List"])[0]
    ctx.assigned.add(ident)
    source = node.inputs.get("VALUE")
    value = gen.input(node, "VALUE", ctx).code
    # Two lists must not end up being the same list (changing one would change the other), so anything that isn't
    # a brand-new list is copied.
    fresh = source is None or not source.enabled or source.type == "sff_list_split"
    rows.add(indent, f"{ident} = {value}" if fresh else f"{ident} = list({value})")


def _json_load(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
    ident = gen.resolve_variable(node, "VAR", ["", "List"])[0]
    file_name = gen.asset_value(node, "FILE")
    if file_name is None:
        return
    gen.imports.add("json")
    ctx.assigned.add(ident)
    rows.add(indent, f'{ident} = json.loads((ASSETS / {python_string(file_name)}).read_text(encoding="utf-8"))')


def _if(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
    rows.add(indent, f"if {gen.input(node, 'COND', ctx).code}:")
    gen.body(node.inputs.get("DO"), ctx, rows, indent + 1, depth)


def _if_else(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
    rows.add(indent, f"if {gen.input(node, 'COND', ctx).code}:")
    gen.body(node.inputs.get("DO"), ctx, rows, indent + 1, depth)
    rows.add(indent, "else:")
    gen.body(node.inputs.get("ELSE"), ctx, rows, indent + 1, depth)


def _has_wait(first: Node | None) -> bool:
    """True if a wait block sits anywhere in this stack (inside other blocks too)."""
    node = first
    while node is not None:
        if node.enabled and node.type == "sff_wait":
            return True
        if any(_has_wait(inner) for name, inner in node.inputs.items() if name in ("DO", "ELSE")):
            return True
        node = node.next
    return False


def _warn_without_wait(gen: Generator, node: Node) -> None:
    if not _has_wait(node.inputs.get("DO")):
        gen.warn(
            "This loop has no wait block inside, so it runs as fast as it can. Add a “wait” to slow it down.", node
        )


def _repeat(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
    rows.add(indent, f"for _ in range({whole_number(gen.input(node, 'TIMES', ctx))}):")
    gen.body(node.inputs.get("DO"), ctx, rows, indent + 1, depth, loop=True, owner=node)


def _repeat_until(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
    _warn_without_wait(gen, node)
    rows.add(indent, f"while not {wrap(gen.input(node, 'COND', ctx), P_ATOM)}:")
    gen.body(node.inputs.get("DO"), ctx, rows, indent + 1, depth, loop=True, owner=node)


def _forever(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
    _warn_without_wait(gen, node)
    if ctx.kind == "ready" and ctx.loops == 0:
        gen.warn(
            "“forever” inside “when the bot is ready” never ends, so the rest of this script never runs and the bot "
            "stops answering messages. Your timers still run; use an “every … minutes” block to repeat something.",
            node,
        )
    elif ctx.kind not in ("schedule", "interval") and ctx.loops == 0:
        gen.warn(
            "“forever” here never ends, so this script keeps running (and repeating) for every message. "
            "Remove it, or use an “every … minutes” block.",
            node,
        )
    rows.add(indent, "while True:")
    gen.body(node.inputs.get("DO"), ctx, rows, indent + 1, depth, loop=True, owner=node)


def _for_each(gen: Generator, node: Node, ctx: Context, rows: Rows, indent: int, depth: int) -> None:
    ident = gen.resolve_variable(node, "VAR", [""])[0]
    ctx.assigned.add(ident)
    rows.add(indent, f"for {ident} in {gen.input(node, 'LIST', ctx).code}:")
    gen.body(node.inputs.get("DO"), ctx, rows, indent + 1, depth, loop=True, owner=node)


STATEMENTS.update(
    {
        "sff_set_variable": _set_variable,
        "sff_change_variable": _change_variable,
        "sff_list_set": _list_set,
        "sff_json_load": _json_load,
        "sff_if": _if,
        "sff_if_else": _if_else,
        "sff_repeat": _repeat,
        "sff_repeat_until": _repeat_until,
        "sff_forever": _forever,
        "sff_for_each": _for_each,
    }
)

# --------------------------------------------------------------------------------------------- values that need more than a template


def _text_literal_block(gen: Generator, node: Node, ctx: Context) -> Expr:
    return gen.codetext(node, ctx, gen.field_text(node, "TEXT"))


def _number_literal_block(gen: Generator, node: Node, ctx: Context) -> Expr:
    return number_literal(gen.number_value(node, "NUM"))


def _boolean_block(gen: Generator, node: Node, ctx: Context) -> Expr:
    choice = gen.menu_value(node, "BOOL") == "true"
    return Expr("True" if choice else "False", P_ATOM, "boolean", choice)


def _command_text(gen: Generator, node: Node, ctx: Context) -> Expr:
    ctx.command_text = True
    return Expr("text", P_ATOM, "text")


def _time_now(gen: Generator, node: Node, ctx: Context) -> Expr:
    gen.need("time_in")
    zone = gen.menu_value(node, "ZONE")
    part = gen.menu_value(node, "PART")
    return Expr(f"time_in({python_string(zone)}, {python_string(part)})", P_ATOM, "text")


def _command_arg(gen: Generator, node: Node, ctx: Context) -> Expr:
    name = gen.field_text(node, "NAME")
    ident = ctx.args.get(_squash(name))
    if ident is None:
        if ctx.args:
            gen.warn(f"This command has no argument called “{name}”. Its arguments are written on the command block.", node)
        else:
            gen.warn("This command has no arguments yet. Write their names on the command block (for example: user reason).", node)
        return Expr('""', P_ATOM, "text", "")
    return Expr(ident, P_ATOM, "any")


def _community_id(gen: Generator, node: Node, ctx: Context) -> Expr:
    if ctx.kind == "bot_join":
        source = "guild.id"
    else:
        source = f"{ctx.message_var}.guild_id" if ctx.message_var else "member.guild_id"
    return Expr(f'str({source} or "")', P_ATOM, "text")


def _community_name(gen: Generator, node: Node, ctx: Context) -> Expr:
    return Expr('str(guild.name or "")', P_ATOM, "text")


def _variable_value(gen: Generator, node: Node, ctx: Context) -> Expr:
    return Expr(gen.resolve_variable(node, "VAR", [""])[0], P_ATOM, "any")


def _list_variable_value(gen: Generator, node: Node, ctx: Context) -> Expr:
    return Expr(gen.resolve_variable(node, "LIST", ["List"])[0], P_ATOM, "list")


def _join_pieces(
    gen: Generator, node: Node | None, ctx: Context, parent: Node, out: list[Expr], depth: int = 0
) -> None:
    """The pieces of a join, with joins inside joins flattened into one list."""
    if node is not None and node.enabled and node.type == "sff_join" and depth < MAX_DEPTH:
        _join_pieces(gen, node.inputs.get("A"), ctx, node, out, depth + 1)
        _join_pieces(gen, node.inputs.get("B"), ctx, node, out, depth + 1)
        return
    out.append(gen.value(node, "raw", ctx, parent, quiet=True))


def _literal_as_text(expr: Expr) -> str | None:
    """The text a literal piece contributes to a join, or None if the piece isn't a literal."""
    if isinstance(expr.literal, bool):
        return "True" if expr.literal else "False"
    if isinstance(expr.literal, str):
        return expr.literal
    if isinstance(expr.literal, int | float):
        return str(expr.literal)
    return None


def _join(gen: Generator, node: Node, ctx: Context) -> Expr:
    pieces: list[Expr] = []
    _join_pieces(gen, node, ctx, node, pieces)
    return _assemble(gen, pieces, node)


def _assemble(gen: Generator, pieces: list[Expr], node: Node) -> Expr:
    """The pieces written one after another as text (an f-string when every piece is a plain name)."""
    merged: list[str | Expr] = []  # literal text (as str) and everything else (as Expr)
    for piece in pieces:
        literal = _literal_as_text(piece)
        if literal is None:
            merged.append(piece)
        elif merged and isinstance(merged[-1], str):
            merged[-1] += literal  # neighbouring literals become one piece of text
        else:
            merged.append(literal)
    merged = [piece for piece in merged if piece != ""] or [""]
    if len(merged) == 1:
        only = merged[0]
        if isinstance(only, Expr):
            return gen.coerce(only, "text", node)
        return Expr(python_string(only), P_ATOM, "text", only)  # joined boxes may add up to more than one box holds
    if all(isinstance(piece, str) or is_simple_name(piece.code) for piece in merged):
        body = ""
        for piece in merged:
            if isinstance(piece, str):
                body += python_string(piece)[1:-1].replace("{", "{{").replace("}", "}}")
            else:
                body += "{" + piece.code + "}"
        return Expr(f'f"{body}"', P_ATOM, "text")
    if len(merged) > JOIN_AS_LIST_FROM:  # one flat list, so hundreds of pieces don't make Python's parser recurse
        items = [
            python_string(piece)
            if isinstance(piece, str)
            else (piece.code if piece.kind == "text" else f"str({piece.code})")
            for piece in merged
        ]
        return Expr('"".join([' + ", ".join(items) + "])", P_ATOM, "text")
    terms = []
    for piece in merged:
        if isinstance(piece, str):
            terms.append(python_string(piece))
        elif piece.kind == "text":
            terms.append(wrap(piece, P_ADD))
        else:
            terms.append(f"str({piece.code})")
    return Expr(" + ".join(terms), P_ADD, "text")


_MATH = {
    "add": ("+", P_ADD),
    "subtract": ("-", P_ADD),
    "multiply": ("*", P_MUL),
    "divide": ("/", P_MUL),
    "mod": ("%", P_MUL),
}
_COMPARE = {"eq": "==", "ne": "!=", "lt": "<", "gt": ">", "le": "<=", "ge": ">="}


def _math(gen: Generator, node: Node, ctx: Context) -> Expr:
    symbol, prec = _MATH[gen.menu_value(node, "OP")]
    left, right = gen.input(node, "A", ctx), gen.input(node, "B", ctx)
    return Expr(f"{wrap(left, prec)} {symbol} {wrap(right, prec + 1)}", prec, "number")


def _typed_number(expr: Expr, other: Expr) -> Expr:
    """A "5" typed into a box that sits next to something other than text is the number 5."""
    if isinstance(expr.literal, str) and other.kind != "text":
        number = numeric_literal(expr.literal)
        if number is not None:
            return number_literal(number)
    return expr


def _compare(gen: Generator, node: Node, ctx: Context) -> Expr:
    op = gen.menu_value(node, "OP")
    left, right = gen.raw(node, "A", ctx), gen.raw(node, "B", ctx)
    if op in ("eq", "ne"):
        left, right = _typed_number(left, right), _typed_number(right, left)
        # Plain == when it can't go wrong; otherwise `same`, which lets the text "5" equal the number 5.
        plain = plain_text_literal(left) or plain_text_literal(right)
        plain = plain or (left.kind == right.kind and left.kind in ("text", "number", "boolean"))
        if plain:
            return Expr(f"{wrap(left, P_CMP + 1)} {_COMPARE[op]} {wrap(right, P_CMP + 1)}", P_CMP, "boolean")
        gen.helpers.add("same")
        call = f"same({left.code}, {right.code})"
        return Expr(call, P_ATOM, "boolean") if op == "eq" else Expr(f"not {call}", P_NOT, "boolean")
    left, right = gen.coerce(left, "number", node), gen.coerce(right, "number", node)
    return Expr(f"{wrap(left, P_CMP + 1)} {_COMPARE[op]} {wrap(right, P_CMP + 1)}", P_CMP, "boolean")


def _logic(gen: Generator, node: Node, ctx: Context) -> Expr:
    op = gen.menu_value(node, "OP")
    prec = P_AND if op == "and" else P_OR
    left, right = gen.input(node, "A", ctx), gen.input(node, "B", ctx)
    return Expr(f"{wrap(left, prec + 1)} {op} {wrap(right, prec + 1)}", prec, "boolean")


def _not(gen: Generator, node: Node, ctx: Context) -> Expr:
    return Expr(f"not {wrap(gen.input(node, 'A', ctx), P_ATOM)}", P_NOT, "boolean")


def _lowered(expr: Expr) -> str:
    if isinstance(expr.literal, str):
        return python_string(expr.literal.lower())
    return f"{wrap(expr, P_ATOM)}.lower()"


def _contains(gen: Generator, node: Node, ctx: Context) -> Expr:
    haystack, needle = gen.input(node, "A", ctx), gen.input(node, "B", ctx)
    return Expr(f"{_lowered(needle)} in {_lowered(haystack)}", P_CMP, "boolean")


def _text_case(gen: Generator, node: Node, ctx: Context) -> Expr:
    method = gen.menu_value(node, "OP")
    return Expr(f"{wrap(gen.input(node, 'TEXT', ctx), P_ATOM)}.{method}()", P_ATOM, "text")


def _round(gen: Generator, node: Node, ctx: Context) -> Expr:
    op = gen.menu_value(node, "OP")
    number = gen.input(node, "N", ctx).code
    if op in ("floor", "ceil"):
        gen.imports.add("math")
        return Expr(f"math.{op}({number})", P_ATOM, "number")
    return Expr(f"{op}({number})", P_ATOM, "number")


def _random(gen: Generator, node: Node, ctx: Context) -> Expr:
    low, high = gen.input(node, "A", ctx), gen.input(node, "B", ctx)
    if isinstance(low.literal, int | float) and isinstance(high.literal, int | float):
        first, last = sorted((int(low.literal), int(high.literal)))
        gen.imports.add("random")
        return Expr(f"random.randint({first!r}, {last!r})", P_ATOM, "number")
    gen.helpers.add("random_number")
    return Expr(f"random_number({low.code}, {high.code})", P_ATOM, "number")


def _list_contains(gen: Generator, node: Node, ctx: Context) -> Expr:
    ident = gen.resolve_variable(node, "LIST", ["List"])[0]
    item = gen.input(node, "ITEM", ctx)
    if plain_text_literal(item):
        return Expr(f"{wrap(item, P_CMP + 1)} in {ident}", P_CMP, "boolean")
    gen.helpers.add("has_item")
    return Expr(f"has_item({ident}, {item.code})", P_ATOM, "boolean")


def _list_split(gen: Generator, node: Node, ctx: Context) -> Expr:
    receiver = wrap(gen.input(node, "TEXT", ctx), P_ATOM)
    separator = gen.input(node, "SEP", ctx)
    if isinstance(separator.literal, str):
        return Expr(f"{receiver}.split({separator.code if separator.literal else ''})", P_ATOM, "list")
    return Expr(f"{receiver}.split({wrap(separator, P_OR)} or None)", P_ATOM, "list")


VALUES.update(
    {
        "sff_text": _text_literal_block,
        "sff_number": _number_literal_block,
        "sff_boolean": _boolean_block,
        "sff_command_text": _command_text,
        "sff_command_arg": _command_arg,
        "sff_time_now": _time_now,
        "sff_community_id": _community_id,
        "sff_community_name": _community_name,
        "sff_variable": _variable_value,
        "sff_list_variable": _list_variable_value,
        "sff_join": _join,
        "sff_math": _math,
        "sff_compare": _compare,
        "sff_logic": _logic,
        "sff_not": _not,
        "sff_contains": _contains,
        "sff_text_case": _text_case,
        "sff_round": _round,
        "sff_random": _random,
        "sff_list_contains": _list_contains,
        "sff_list_split": _list_split,
    }
)

# --------------------------------------------------------------------------------------------- scripts (the hat blocks)

#: event hat -> (event name for fluxer.py, function name, parameter, kind of script)
_EVENTS = {
    "sff_event_ready": ("ready", "on_ready", None, "ready"),
    "sff_event_message": ("message", "on_message", "message", "message"),
    "sff_event_member_join": ("member_join", "on_member_join", "data", "member_join"),
    "sff_event_member_leave": ("member_remove", "on_member_remove", "data", "member_leave"),
    "sff_event_bot_join": ("guild_join", "on_guild_join", "guild", "bot_join"),
    "sff_event_reaction_add": ("raw_reaction_add", "on_raw_reaction_add", "event", "reaction_add"),
    "sff_event_reaction_remove": ("raw_reaction_remove", "on_raw_reaction_remove", "event", "reaction_remove"),
}
SCHEDULE_HATS = frozenset({"sff_event_schedule", "sff_event_interval"})
HAT_TYPES = frozenset(_EVENTS) | {"sff_event_command"} | SCHEDULE_HATS
MAX_SCHEDULES = 10
_CLOCK_TIME = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")


def _contains(first: Node | None, block_type: str, depth: int = 0) -> bool:
    """True if a block of this type sits anywhere in the stack, inside other blocks and sockets too."""
    node = first
    while node is not None and depth < MAX_DEPTH:
        if node.enabled and node.type == block_type:
            return True
        if any(_contains(inner, block_type, depth + 1) for inner in node.inputs.values()):
            return True
        node = node.next
    return False


MAX_ARGUMENTS = 8


def _command_arguments(gen: Generator, hat: Node) -> list[tuple[str, str, bool]]:
    """The arguments named on a command block: ``(name, python name, optional)``. A name ends with ``?`` if optional."""
    if "ARGS" not in hat.fields:
        return []
    found: list[tuple[str, str, bool]] = []
    seen: set[str] = set()
    for word in gen.field_text(hat, "ARGS").split():
        optional = word.endswith("?")
        name = word.rstrip("?")
        if not name or not name[0].isalpha() or not all(ch == "_" or ch.isalnum() for ch in name):
            gen.warn(f"“{clean_text(word, 30)}” can't be an argument name. Use letters, digits and _, starting with a letter.", hat)
            continue
        squashed = _squash(name)
        if squashed in seen:
            gen.warn(f"The argument “{name}” is written twice. The second one is ignored.", hat)
            continue
        if len(found) >= MAX_ARGUMENTS:
            gen.warn(f"A command can have up to {MAX_ARGUMENTS} arguments. “{name}” and the ones after it are ignored.", hat)
            break
        seen.add(squashed)
        found.append((name, "arg_" + variable_identifier(name).strip("_"), optional))
    return found


def _schedule_spec(gen: Generator, hat: Node) -> str:
    """The rest of a schedule's line in the list the ready handler starts: mode, days, time, zone and seconds."""
    if hat.type == "sff_event_interval":
        raw = gen.field_text(hat, "EVERY").strip()
        unit = gen.menu_value(hat, "UNIT")
        count = int(raw) if raw.isdigit() else 0
        per = {"seconds": 1, "hours": 3600}.get(unit, 60)  # anything else counts minutes, as it always did
        seconds = count * per
        if not 1 <= seconds <= 7 * 24 * 3600:
            gen.warn("“Every” needs a whole number of at least 1 second and at most 7 days. 30 minutes is used.", hat)
            seconds = 1800
        return f'"every", "", "", "UTC", {seconds}'
    raw = gen.field_text(hat, "TIME").strip()
    match = _CLOCK_TIME.fullmatch(raw)
    if match is None:
        gen.warn("The time must look like 09:30 (hours from 0 to 23, then minutes). 09:00 is used.", hat)
        clock = "09:00"
    else:
        clock = match.group(1).zfill(2) + ":" + match.group(2)
    days = gen.menu_value(hat, "DAYS")
    zone = gen.menu_value(hat, "ZONE")
    return f'"time", {python_string(days)}, {python_string(clock)}, {python_string(zone)}, 0'


def _script(gen: Generator, hat: Node) -> Rows | None:
    """One hat block and the stack under it, as a function."""
    decorators: list[str] = []
    preamble: list[tuple[int, str]] = []  # lines that come first inside the function
    if hat.type == "sff_event_command":
        name = clean_command_name(hat.fields.get("NAME"))
        if not name:
            gen.error("Give this command a name.", hat)
            return None
        func, renamed = command_function_name(name)
        unique = gen.unique_function_name(func)
        renamed = renamed or unique != func
        func = unique
        if name in gen.commands:
            gen.warn(f"Another script already uses the command “{name}”. Only one of them will answer.", hat)
        gen.commands[name] = hat.id
        ctx = Context("command", hat, message_var="ctx")
        decorators.append(f"@bot.command(name={python_string(name)})" if renamed else "@bot.command()")
        who = gen.menu_value(hat, "WHO") if "WHO" in hat.fields else "everyone"
        if who != "everyone":
            decorators.append(f"@fluxer.checks.has_permission(fluxer.Permissions.{who})")
            ctx.locked = True
        param = "ctx"
        arguments = _command_arguments(gen, hat)
        if arguments:
            gen.need("split_args")
            ctx.command_text = True
            names = ", ".join(ident for _name, ident, _optional in arguments)
            pick = "[0]" if len(arguments) == 1 else ""  # one argument is the text itself, not a list of one
            preamble.append((1, f"{names} = split_args(text, {len(arguments)}){pick}"))
            required = [ident for _name, ident, optional in arguments if not optional]
            for name_, ident, _optional in arguments:
                ctx.args[_squash(name_)] = ident
            if required:
                usage = f"Usage: {gen.prefix}{name} " + " ".join(
                    f"[{arg}]" if optional else f"<{arg}>" for arg, _ident, optional in arguments
                )
                preamble += [
                    (1, f"if not ({' and '.join(required)}):"),
                    (2, f"await ctx.reply({python_string(usage)})"),
                    (2, "return"),
                ]
    elif hat.type in SCHEDULE_HATS:
        if len(gen.schedules) >= MAX_SCHEDULES:
            gen.warn(f"A bot can have up to {MAX_SCHEDULES} schedule blocks. This one is ignored.", hat)
            return None
        func = gen.unique_function_name("scheduled_job")
        gen.schedules.append(f"({func}, {_schedule_spec(gen, hat)})")
        ctx = Context("schedule", hat)
        param = ""
    else:
        event, func, param_name, kind = _EVENTS[hat.type]
        gen.event_counts[event] = gen.event_counts.get(event, 0) + 1
        if gen.event_counts[event] > 1:  # a second script for the same event gets its own function name
            func = f"{func}_{gen.event_counts[event]}"
            decorators.append(f"@bot.on({python_string(event)})")
        else:
            decorators.append("@bot.event")
        ctx = Context(kind, hat, message_var="message" if kind == "message" else None, member=kind.startswith("member"))
        param = param_name or ""
        if kind == "message":
            preamble += [
                (1, "# Ignore bots (including this one), so replies can't trigger each other forever."),
                (1, "if message.author.bot:"),
                (2, "return"),
            ]
        elif ctx.member:
            preamble.append((1, "member = fluxer.GuildMember.from_data(data)"))
        elif kind.startswith("reaction"):
            message_id = gen.field_text(hat, "MESSAGE").strip()
            emoji = gen.field_text(hat, "EMOJI").strip()
            if message_id and not message_id.isdigit():
                gen.warn("The message ID is only digits, so no message will match. Copy it from Fluxer.", hat)
            gen.need("reaction_matches")
            preamble += [
                (1, "# Ignore the bot's own reactions."),
                (1, "if event.user_id == bot.user.id:"),
                (2, "return"),
                (1, f"if not reaction_matches(event, {python_string(message_id)}, {python_string(emoji)}):"),
                (2, "return"),
            ]

    body = Rows()
    gen.body(hat.next, ctx, body, 1, 0)

    if (
        ctx.moderation is not None
        and ctx.kind in ("message", "command")
        and not ctx.locked
        and not _contains(hat.next, "sff_author_has_role")
    ):
        if ctx.moderation.type in MANAGES_COMMUNITY:
            gen.warn(
                "Anyone who can type this could change your community's channels, roles or tags. Put it inside an “if” "
                "with “author has the role …” so only your staff can.",
                ctx.moderation,
            )
        else:
            gen.warn(
                "Anyone who can type this could use it on other people. Put it inside an “if” with "
                "“author has the role …” so only your staff can.",
                ctx.moderation,
            )

    if ctx.command_text:  # the text after the command arrives as a keyword argument
        param = 'ctx, *, text: str = ""'
    rows = Rows()
    for decorator in decorators:
        rows.add(0, decorator)
    rows.add(0, f"async def {func}({param}):")
    if ctx.assigned:  # a function must say it means the file's variables, not new ones of its own
        rows.add(1, "global " + ", ".join(sorted(ctx.assigned)))
    for indent, line in preamble:
        rows.add(indent, line)
    rows.extend(body)
    rows.spans[hat.id] = [0, len(rows) - 1]
    return rows


# --------------------------------------------------------------------------------------------- putting the file together


class _Document:
    """The finished file, chunk by chunk: two blank lines around functions, one between other chunks."""

    def __init__(self) -> None:
        self.rows = Rows()
        self.previous: str | None = None

    def add(self, kind: str, rows: Rows) -> None:
        if len(self.rows):
            for _ in range(2 if "def" in (kind, self.previous) else 1):
                self.rows.add(0, "")
        self.rows.extend(rows)
        self.previous = kind


def _lines(lines: list[str], block_id: str | None = None) -> Rows:
    rows = Rows()
    for line in lines:
        rows.add(0, line)
    if block_id is not None and len(rows):
        rows.mark(block_id, 0)
    return rows


def _import_lines(gen: Generator) -> list[str]:
    lines = [f"import {name}" for name in STDLIB_IMPORT_ORDER if name == "os" or name in gen.imports]
    if "pathlib" in gen.imports:
        lines.append("from pathlib import Path")
    return [*lines, "", "import fluxer"]


def _restore_lines(remembered: Mapping[str, str]) -> list[str]:
    """Give the remembered variables back the values they had when the bot last stopped."""
    plain = [name for name, kind in remembered.items() if kind != "List"]
    lists = [name for name, kind in remembered.items() if kind == "List"]
    lines = [
        "# Variables the bot remembers: what they were the last time it ran.",
        f"remembered = recall_variables({_python_list(plain)}, {_python_list(lists)})",
    ]
    for name in remembered:
        lines += [f"if {python_string(name)} in remembered:", f"    {name} = remembered[{python_string(name)}]"]
    return lines


def _keep_lines(remembered: Mapping[str, str]) -> list[str]:
    pairs = ", ".join(f"{python_string(name)}: {name}" for name in remembered)
    return [
        "def keep_variables():",
        '    """Save the variables the bot remembers, so they are still here the next time it runs."""',
        f"    remember_variables({{{pairs}}})",
    ]


def _python_list(names: list[str]) -> str:
    return "[" + ", ".join(python_string(name) for name in names) + "]"


def compile_workspace(state: Any, *, assets: Mapping[str, str] | None = None) -> CompileResult:
    """The Python for a saved workspace. ``assets`` maps each uploaded file's name to its kind (image/json/text).

    With ``assets=None`` the file names in blocks are not checked against uploads (only against the safe-name rule).
    """
    try:
        return _compile(state, assets)
    except _TooBig as exc:
        return CompileResult("", [Diagnostic("error", str(exc))])
    except Exception:  # a damaged workspace must never turn into a server error
        log.exception("The compiler failed on a workspace")
        return CompileResult("", [Diagnostic("error", "Something in this workspace couldn't be turned into code.")])


def _compile(state: Any, assets: Mapping[str, str] | None) -> CompileResult:
    top, variables, problems = _read_state(state)
    gen = Generator(assets)
    gen.diagnostics.extend(problems)
    gen.assign_variable_names(variables)

    setups = [node for node in top if node.enabled and node.type == "sff_bot_setup"]
    logins = [node for node in top if node.enabled and node.type == "sff_bot_login"]
    hats = [node for node in top if node.enabled and node.type in HAT_TYPES]
    remembers = [node for node in top if node.enabled and node.type == "sff_remember"]
    loose = [
        node
        for node in top
        if node.enabled and node.type not in HAT_TYPES | set(catalogue.LOCKED_TYPES) | SETTING_TYPES
    ]
    for extra in setups[1:]:
        gen.warn("Only one “create the bot” block is used. This one is ignored.", extra)
    for extra in logins[1:]:
        gen.warn("Only one “log in” block is used. This one is ignored.", extra)
    for node in loose:
        spec = catalogue.BLOCKS.get(node.type)
        if spec is None:
            gen.unknown_block(node)
        elif spec["shape"] in ("value", "boolean"):
            gen.warn("This block isn't plugged into anything, so it does nothing.", node)
        elif spec["shape"] != "literal":  # a stray box of text or a number is harmless
            gen.warn(
                "This block isn't under an event, so it will never run. Attach it below a yellow event block.", node
            )
    if not hats:
        gen.warn("There is no event block yet. Add a yellow one to tell your bot when to do something.")

    prefix = "!"
    if setups:
        chosen = clean_prefix(setups[0].fields.get("PREFIX"))
        if chosen is None:
            gen.warn("The command prefix was empty, so “!” is used.", setups[0])
        else:
            prefix = chosen
    gen.prefix = prefix

    for node in sorted(remembers, key=lambda n: (n.y, n.x, n.id)):  # before the scripts: they save what is kept
        ident, kind = gen.resolve_variable(node, "VAR", ["", "List"])
        if ident in gen.remembered:
            gen.warn(f"“{ident}” is already remembered by another block, so this one does nothing.", node)
        elif len(gen.remembered) >= MAX_REMEMBERED:
            gen.warn(f"A bot can remember {MAX_REMEMBERED} variables at most. This one is ignored.", node)
        else:
            gen.remembered[ident] = kind
    if gen.remembered:
        gen.need("recall_variables")

    scripts: list[Rows] = []
    for hat in sorted(hats, key=lambda n: (n.y, n.x, n.id)):  # top to bottom, as they are laid out in the editor
        rows = _script(gen, hat)
        if rows is not None:
            scripts.append(rows)

    if gen.schedules:
        gen.need("keep_schedule")
        starter = Rows()
        starter.add(0, '@bot.on("ready")')
        starter.add(0, "async def start_schedules_when_ready():")
        starter.add(1, "start_schedules([")
        for line in gen.schedules:
            starter.add(2, line + ",")
        starter.add(1, "])")
        # fluxer.py runs the ready handlers one after another, in the order they were written in the file, so this
        # one goes first: a “forever” in the person's own ready script can then no longer keep the timers from
        # starting (that is what stopped the azkar bot on 3 December).
        scripts.insert(0, starter)

    needed = set(gen.helpers)
    for name in list(needed):
        needed.update(HELPERS[name]["needs"])
    for name in needed:
        gen.imports.update(HELPERS[name]["imports"])

    doc = _Document()
    doc.add("stmt", _lines(_import_lines(gen)))
    doc.add(
        "stmt",
        _lines(
            [
                "bot = fluxer.Bot(",
                f"    command_prefix={python_string(prefix)},",
                "    intents=fluxer.Intents.default(),",
                ")",
            ],
            setups[0].id if setups else None,
        ),
    )
    if gen.uses_log:
        doc.add(
            "stmt",
            _lines(
                [
                    'logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")',
                    'log = logging.getLogger("bot")',
                ]
            ),
        )
    if gen.uses_assets:
        doc.add("stmt", _lines(['ASSETS = Path(__file__).parent / "assets"']))
    if gen.remembered:
        where = [f'SAVED_FILE = Path(__file__).parent / "{saved.FILE_NAME}"']
        if gen.keeps:
            where += [f'SAVED_TEMP = Path(__file__).parent / "{saved.TEMP_NAME}"', "SAVE_WARNED = []"]
        doc.add("stmt", _lines(where))
    if gen.used_vars:
        doc.add("stmt", _lines([f"{name} = {'[]' if kind == 'List' else '0'}" for name, kind in gen.used_vars.items()]))
    for name in HELPER_ORDER:
        if name in needed:
            doc.add("def", _lines(HELPERS[name]["source"].rstrip("\n").split("\n")))
    if gen.remembered:
        doc.add("stmt", _lines(_restore_lines(gen.remembered)))
        if gen.keeps:
            doc.add("def", _lines(_keep_lines(gen.remembered)))
    for rows in scripts:
        doc.add("def", rows)
    doc.add("stmt", _lines(['bot.run(os.environ["FLUXER_TOKEN"])'], logins[0].id if logins else None))

    lines = [("    " * indent + text) if text else "" for indent, text in doc.rows.items]
    code = "\n".join(lines) + "\n"
    spans = {block_id: [first + 1, last + 1] for block_id, (first, last) in doc.rows.spans.items()}
    if gen.dropped:
        gen.diagnostics.append(Diagnostic("warning", f"{gen.dropped} more messages are not shown."))
    result = CompileResult(code, gen.diagnostics, spans, gen.asset_names)
    if len(code) > MAX_CODE:
        result.diagnostics.append(Diagnostic("error", "The code is too long. Remove some blocks to continue."))
        return result
    try:
        codecheck.check(code)
    except codecheck.UnsafeCode as exc:
        # Code that comes with errors is never run (and may hold what the errors are about, like a file left unchosen),
        # so only a refusal of code that looked fine is a bug in the compiler: say so instead of hiding it.
        if result.ok:
            log.error("The compiler wrote code that failed the safety check: %s", exc)
            message = "The compiler wrote code that failed its safety check. Please report this."
            result.diagnostics.append(Diagnostic("error", message))
        return result
    if result.ok and not _python_reads(code):
        message = "These blocks are too complicated to turn into code. Try fewer blocks inside other blocks."
        result.diagnostics.append(Diagnostic("error", message))
    return result


def _python_reads(code: str) -> bool:
    """True if Python can compile the file (it can fail on very deep nesting, or on a compiler bug)."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(code, "<bot>", "exec", dont_inherit=True)
    except (SyntaxError, ValueError, RecursionError, MemoryError, OverflowError) as exc:
        log.error("Python could not compile the generated file: %s", exc)
        return False
    return True


# --------------------------------------------------------------------------------------------- the starting workspace


def default_workspace(
    prefix: str = "!", ready: str = "Bot is online!", command: str = "ping", reply: str = "Pong!"
) -> dict[str, Any]:
    """What a new bot starts with. It compiles to the same file the landing page's demo shows."""

    def shadow(block_id: str, text: str) -> dict[str, Any]:
        return {"shadow": {"type": "sff_text", "id": block_id, "fields": {"TEXT": text}}}

    return {
        "blocks": {
            "languageVersion": 0,
            "blocks": [
                {
                    "type": "sff_bot_setup",
                    "id": "setup",
                    "x": 40,
                    "y": 40,
                    "deletable": False,
                    "fields": {"PREFIX": prefix},
                },
                {
                    "type": "sff_event_ready",
                    "id": "ready",
                    "x": 40,
                    "y": 150,
                    "next": {
                        "block": {
                            "type": "sff_console_print",
                            "id": "print",
                            "inputs": {"TEXT": shadow("print-text", ready)},
                        }
                    },
                },
                {
                    "type": "sff_event_command",
                    "id": "command",
                    "x": 40,
                    "y": 310,
                    "fields": {"NAME": command, "WHO": "everyone", "ARGS": ""},
                    "next": {
                        "block": {
                            "type": "sff_reply",
                            "id": "reply",
                            "inputs": {"TEXT": shadow("reply-text", reply)},
                        }
                    },
                },
                {"type": "sff_bot_login", "id": "login", "x": 40, "y": 470, "deletable": False},
            ],
        },
        "variables": [],
    }
