"""What changed on the site, newest first. This is the one place to edit: the /changelog page is drawn from this list.

To announce an update, add an entry at the top. Each change is ``(kind, text)`` where kind is one of ``KINDS``. Text is
plain words (no HTML); put names of blocks in quotes.

A change about the FluxerHost partnership is written ``(kind, text, "partnership")``. Those lines are only shown on a
site that shows the partnership (``SHOW_PARTNERSHIP_TEXT``), so a copy of the project that doesn't carry it never
reads about it. An entry whose changes are all of that kind is left out with them.
"""

from __future__ import annotations

import datetime
from typing import Any

#: kind -> the label shown on the page
KINDS = {"new": "New", "improved": "Improved", "fixed": "Fixed", "docs": "Docs"}

ENTRIES: list[dict[str, Any]] = [
    {
        "date": "2026-12-24",
        "title": "Timers run even with a “forever” in “when the bot is ready”, and “every” can count seconds",
        "summary": "A bot whose start block held a “forever” loop never ran its timers. That is fixed. And “every” now offers seconds as well as minutes and hours.",
        "changes": [
            (
                "fixed",
                "A “forever” loop inside “when the bot is ready” no longer keeps the timers from starting. The start block never finishes, and the list of timers was started after it, so every “every …” and “when the clock reaches …” block in the bot stayed still: that is what stopped the azkar bot on 3 December. The timers are started first now, so they keep running while the start block loops.",
            ),
            (
                "new",
                "“every …” can count seconds: pick seconds, minutes or hours. The wait is at least 1 second and at most 7 days, as before.",
            ),
            (
                "improved",
                "The warning on a “forever” inside “when the bot is ready” now says what really happens: the rest of that script never runs and the bot stops answering messages, but the timers still run.",
            ),
        ],
    },
    {
        "date": "2026-12-03",
        "title": "A Christmas theme",
        "summary": "Pine-green nights, cranberry buttons, twinkling lights and falling snow, from 1 December to 6 January. Switch it with the tree button in the header.",
        "changes": [
            (
                "new",
                "A Christmas theme: a deep pine-green look with cranberry and gold, a string of twinkling lights under the header, a Santa hat on the logo and soft snow that falls in three depths and swirls when you move the mouse.",
            ),
            (
                "new",
                "The tree button in the header turns the theme on or off, and your choice is remembered in this browser. By default it is on from 1 December to 6 January.",
            ),
            (
                "improved",
                "The editor keeps its normal look, so the theme never gets in the way of your blocks. With “reduce motion” turned on, the snow stands still and the lights stop twinkling.",
            ),
        ],
    },
    {
        "date": "2026-12-01",
        "title": "Remember variables, send embeds anywhere and reply to your own messages",
        "summary": "A bot can keep its variables after it stops, send an embed to any channel and reply to its own messages. The site now uses Fluxer's new address, fluxer.com.",
        "changes": [
            (
                "new",
                "A “remember … even after the bot restarts” block (in Variables). The variable or list it names keeps its value when the bot stops and gets it back the next time the bot runs, so a coin counter that reached 100 still says 100 after a restart. Without the block a variable starts again from 0.",
            ),
            (
                "new",
                "A Saved variables box at the bottom of the Files tab. It shows what your bot remembers and how much room is left, and it lets you forget one value or all of them while the bot is stopped.",
            ),
            (
                "new",
                "“send embed … to channel …”: send an embed, with all of its Card options, to any channel by its ID. You are no longer limited to the channel a message came from.",
            ),
            (
                "new",
                "“reply to message … in channel … saying …”: reply to one message by its ID, so the reply shows which message it answers. It works on your bot's own messages too. Send a message with “and save the message ID”, then reply to that ID, and the bot replies to itself.",
            ),
            (
                "improved",
                "Fluxer has moved to fluxer.com: the site, the runner, the docs and every link now use fluxer.com, with the API at fluxer.com/api/v1 and the web app at fluxer.com. People who run their own Fluxer can still point the site at it in the settings.",
            ),
            (
                "improved",
                "A pop-up after you download your code about hosting your bot 24/7 on FluxerHost, and a new page, /fluxerhost, that shows what happens when you press Run on the runner (which runs on FluxerHost) and how to host your own bot there.",
                "partnership",
            ),
            (
                "docs",
                "The guide has a new section on remembering variables. The privacy page lists what a bot remembers, and the README in the folder you download explains the file where the values are kept.",
            ),
        ],
    },
    {
        "date": "2026-11-19",
        "title": "The editor fits your window",
        "summary": "The block editor now fills the whole browser window, with no empty strip at the side or the bottom.",
        "changes": [
            (
                "fixed",
                "On some browsers and tablets the editor left an empty strip at the right or the bottom of the page. It is now pinned to the window and follows it when the window, the toolbar or the screen's direction changes.",
            ),
        ],
    },
    {
        "date": "2026-11-18",
        "title": "Fewer surprises: warnings, a quiet stop and clearer problems",
        "summary": "The editor now warns about blocks that make a bot misbehave, and stopping a bot is clean.",
        "changes": [
            (
                "new",
                "A warning on “forever” when it sits in “when the bot is ready” (it stops the start from ever finishing) or inside a command or event (it never ends). The message points to the “every … minutes” block instead.",
            ),
            (
                "fixed",
                "Stopping a bot while it was still waiting inside “when the bot is ready” no longer fills the console with a long error. The bot just stops.",
            ),
            (
                "improved",
                "When your blocks can't be turned into Python yet, the Python tab lists what to fix (click one to jump to its block) instead of saying nothing was written.",
            ),
            (
                "fixed",
                "The site's visit counter now loads from the right address, so the browser no longer refuses it.",
            ),
        ],
    },
    {
        "date": "2026-11-13",
        "title": "Share a bot with an invite link",
        "summary": "Let friends help build your bot with a link, without ever giving them your token.",
        "changes": [
            (
                "new",
                "Share button in the editor: make an invite link with an expiry, a number of uses and a checklist of what the person may do (edit blocks, manage files, start and stop, see the console, export). You can cancel links, change permissions and remove people.",
            ),
            (
                "new",
                "Bots shared with you appear under “Shared with me”. Helpers can leave a bot at any time and never see its token.",
            ),
            (
                "fixed",
                "The “argument” block now fits number sockets, like the minutes of the timeout block.",
            ),
        ],
    },
    {
        "date": "2026-11-12",
        "title": "Command arguments, permission locks and schedules",
        "summary": "Commands can take arguments and be locked to a permission, and your bot can now act by itself at a time of day in any time zone.",
        "changes": [
            (
                "new",
                "Arguments on the command block: write names like “user reason” and use what people typed as $argUser and $argReason, or with the new “argument” block. The last argument takes the rest of the message, and a command with a missing argument tells people how to use it.",
            ),
            (
                "new",
                "“Who can use it” on the command block locks a command to people with a permission (manage messages, kick members, ban members and more). Everyone else is told they can't use it. Administrators and the community owner always can.",
            ),
            (
                "new",
                "“when the clock reaches …” runs at a time of day, on the days you pick, in the time zone you pick (with summer time handled for you). “every … minutes or hours” runs again and again.",
            ),
            (
                "new",
                "“current time in …” gives the time, date, day of the week, hour or minute in a time zone.",
            ),
            (
                "improved",
                "The warning about moderation blocks that anyone could use no longer appears when the command is locked to a permission.",
            ),
            (
                "docs",
                "Two new guide sections: “Commands: arguments and locks” and “Schedules and time zones”. Exporting and importing your blocks (Get code menu) was added earlier and is explained under “Save and load your blocks”.",
            ),
        ],
    },
    {
        "date": "2026-10-25",
        "title": "Change a nickname with a block",
        "summary": "A new block in the Messages family sets or removes a person's nickname.",
        "changes": [
            (
                "new",
                "“change the nickname of the person” sets someone's nickname in your community. Leave the nickname empty to remove it. The bot needs the Manage Nicknames permission and a role above theirs.",
            ),
        ],
    },
    {
        "date": "2026-10-18",
        "title": "The editor stays where you are while you add blocks",
        "summary": "Two fixes for the editor jumping back to the top and refusing new blocks after a save.",
        "changes": [
            (
                "fixed",
                "The editor no longer jumps back to the top while you are adding blocks. After a save it only reloads your blocks when the server really had to remove some, and then it keeps your place and zoom.",
            ),
            (
                "fixed",
                "Your blocks are never replaced while you are holding a block you are dragging, which could leave the editor unable to pick up more blocks.",
            ),
            (
                "fixed",
                "When the editor can't open the saved copy of your blocks, it leaves its own settings as they were, so you can keep adding blocks, and the message says what differed.",
            ),
        ],
    },
    {
        "date": "2026-10-17",
        "title": "Your blocks no longer disappear after a refresh",
        "summary": "A fix for the editor losing everything when the page was refreshed after it had gone wrong.",
        "changes": [
            (
                "fixed",
                "If the editor couldn't open the copy of your blocks that was just saved, it could end up empty, and refreshing the page then saved that empty editor over your real blocks. Opening blocks now either works completely or leaves exactly what you had on screen.",
            ),
            (
                "fixed",
                "An editor with no blocks at all is never saved any more. It says “Not saved” and your last saved blocks stay untouched, so a refresh brings them back.",
            ),
            (
                "improved",
                "If the saved copy can't be reopened, a message now says so (and why) while your own blocks stay on screen.",
            ),
        ],
    },
    {
        "date": "2026-10-17",
        "title": "Join event, status emoji and an emoji picker",
        "summary": "Greet new communities, put an emoji in your bot's status, and add emoji to cards without leaving the editor.",
        "changes": [
            (
                "new",
                "“When the bot joins a community” event, with “community name” and “community ID” blocks (and the codename $communityName) to use inside it.",
            ),
            (
                "new",
                "“Set custom status” has an emoji box: type or paste any normal emoji, or a community emoji written the way the emoji picker writes it.",
            ),
            (
                "new",
                "An Emoji button under the text of a card (in Card options), with a search box, ordinary emoji, and the custom emoji of every community your bot is in.",
            ),
            ("docs", "The guide describes the emoji picker, and the new event is in the Events list."),
        ],
    },
    {
        "date": "2026-10-17",
        "title": "Search for blocks",
        "summary": "Find the block you want by typing its name instead of opening family after family.",
        "changes": [
            (
                "new",
                "A search box at the top of the workspace, next to undo and redo. Type a word, press Enter, and the block is added in the middle of your workspace. Press / or Ctrl+K to jump into it.",
            ),
            (
                "new",
                "A search box inside every family: open Messages, type “reaction”, and only the blocks about reactions are shown.",
            ),
            ("docs", "A new “Finding a block by typing” part in the guide."),
        ],
    },
    {
        "date": "2026-10-16",
        "title": "Channels, roles, threads and forums",
        "summary": "Your bot can now build and tidy up a community, not only talk in it. Two new block families bring all of it.",
        "changes": [
            (
                "new",
                "“Channels and roles” family: make a text, voice, announcement, forum, media or link channel, and delete a channel.",
            ),
            (
                "new",
                "Make a role (with a colour, and choices for showing it apart and letting people mention it) and delete a role.",
            ),
            (
                "new",
                "“Threads and forums” family: start a public or private thread, start one from a message, write inside it, and close, reopen or lock it.",
            ),
            (
                "new",
                "Publish a post in a forum or media channel, with a title, text, tags and a picture (an uploaded file or a web address).",
            ),
            ("new", "Add and remove the tags of a forum or media channel, and read the list of tags it has."),
            (
                "new",
                "“ID of the channel / role / thread I just made” blocks, and the codenames $newChannelID, $newRoleID and $newThreadID.",
            ),
            (
                "improved",
                "Blocks that change the community warn you when anyone could use them, so you can put them behind a staff-role check.",
            ),
            ("docs", "The guide has two new block families, and the safety notes for them."),
        ],
    },
    {
        "date": "2026-10-16",
        "title": "A better colour picker and a livelier home page",
        "summary": "Picking a colour is now quick and looks the same in every browser.",
        "changes": [
            (
                "new",
                "A new colour picker in Card options: a shade square, a rainbow slider, red, green and blue boxes, a code box, and the colours you used lately.",
            ),
            (
                "new",
                "“Pick from screen” copies a colour from anywhere on your screen (in browsers that have an eyedropper, such as Chrome and Edge).",
            ),
            (
                "improved",
                "The home page moves: soft blocks drift behind the title, sections rise into view as you scroll, and the blocks of a family pop in when you pick it. Nothing moves if your system asks for less motion.",
            ),
            ("new", "This changelog page."),
        ],
    },
    {
        "date": "2026-10-16",
        "title": "Codenames",
        "summary": "Put a value inside your text without a join block: write Coins Balance: $varCoins and the bot fills it in.",
        "changes": [
            (
                "new",
                "Codenames for your variables and lists: $varName is the value, $listName is every item, $countName is how many items.",
            ),
            (
                "new",
                "Codenames for the blocks that have no sockets: $authorName, $authorID, $messageID, $channelID, $communityID, $memberID, $botPing and more.",
            ),
            ("new", "“Insert a codename…” menu under the text boxes in Card options."),
            (
                "improved",
                "Codenames work in every text box, and in the card's author and footer. Write $$ for a plain dollar sign.",
            ),
            ("docs", "A beginner-friendly “Codenames” section in the guide, with a table of every codename."),
        ],
    },
    {
        "date": "2026-10-15",
        "title": "Card options for embeds",
        "summary": "Everything about a card is now in one window, with a preview.",
        "changes": [
            (
                "new",
                "“Card options” button on the embed blocks: colour, link, big picture, small picture, author, footer and the time.",
            ),
            ("new", "Pictures can be a web address or one of the pictures you uploaded on the Files tab."),
            ("improved", "A live preview of the card changes as you type."),
            ("improved", "Cards made before this update keep their colour."),
            ("docs", "A new “Cards (embeds)” section in the guide, with a picture of the window."),
        ],
    },
    {
        "date": "2026-10-15",
        "title": "Bots keep running",
        "summary": "A bot no longer stops by itself after a few hours.",
        "changes": [
            ("improved", "Bots run with no time limit: they stay online until you press Stop."),
            ("fixed", "Pictures in the guide were missing on the live site."),
            ("docs", "The guide no longer mentions a time limit."),
        ],
    },
    {
        "date": "2026-10-15",
        "title": "Open source",
        "summary": "Anyone can run their own copy of the site, even on a self-hosted Fluxer.",
        "changes": [
            ("new", "The project is open source under the MIT license."),
            (
                "docs",
                "A new README with the whole setup: your computer, a server, the runner, and a self-hosted Fluxer, with every link.",
            ),
        ],
    },
]


def _date(value: str) -> datetime.date:
    return datetime.date.fromisoformat(value)


PARTNERSHIP = "partnership"


def _visible(entry: dict[str, Any], partnership: bool) -> list[tuple[str, str]]:
    """The ``(kind, text)`` of an entry's changes, without the partnership ones unless they are wanted."""
    kept = []
    for change in entry["changes"]:
        kind, text = change[0], change[1]
        tag = change[2] if len(change) > 2 else ""
        if tag == PARTNERSHIP and not partnership:
            continue
        kept.append((kind, text))
    return kept


def entries(partnership: bool = False) -> list[dict[str, Any]]:
    """The entries newest first, with the date written out (``16 October 2026``) and a stable id for a link.

    ``partnership`` says whether the lines about the FluxerHost partnership are shown (they are not, unless the site is
    set up to show it).
    """
    shown = []
    for entry in sorted(ENTRIES, key=lambda e: e["date"], reverse=True):
        changes = _visible(entry, partnership)
        if not changes:
            continue
        day = _date(entry["date"])
        shown.append(
            {
                **entry,
                "day": day.isoformat(),
                "pretty": f"{day.day} {day.strftime('%B %Y')}",
                "latest": not shown,
                "changes": [{"kind": kind, "label": KINDS[kind], "text": text} for kind, text in changes],
            }
        )
    return shown


def by_date(partnership: bool = False) -> list[dict[str, Any]]:
    """The same entries grouped under their date, newest first: ``[{"day", "pretty", "entries": [...]}]``."""
    groups: list[dict[str, Any]] = []
    for entry in entries(partnership):
        if groups and groups[-1]["day"] == entry["day"]:
            groups[-1]["entries"].append(entry)
        else:
            groups.append({"day": entry["day"], "pretty": entry["pretty"], "entries": [entry]})
    return groups
