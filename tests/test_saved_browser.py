"""Saved variables in a real browser, with a real bot: it counts, is stopped, started again, and counts on from where it was.

The site runs its bots itself here (``RUNNER_MODE=local``, like ``test_runner_browser.py``), so the values the bot
remembers go from its folder, through the runner, into the database and onto the page. Skipped automatically when
Playwright/Chromium isn't installed.
"""

from __future__ import annotations

import pytest
from blocks import block, command, reply, var_id, variable, workspace
from playwright.sync_api import expect
from test_editor_browser import assert_quiet
from test_runner_browser import (  # noqa: F401 - mock_fluxer is a fixture
    PHONE,
    make_opener,
    mock_fluxer,
    wait_for_running,
)

pytestmark = [pytest.mark.browser, pytest.mark.e2e]

open_runner_editor = make_opener("open_runner_editor", "local")
open_editor_without_runner = make_opener("open_editor_without_runner", "off")

COINS = {"id": var_id("coins")}


def counting_bot() -> dict:
    """``!give`` adds 5 to ``coins`` and says how many there are; ``coins`` is remembered between runs."""
    return workspace(
        block("sff_remember", fields={"VAR": COINS}),
        command(
            "give", block("sff_change_variable", fields={"VAR": COINS}, inputs={"BY": 5}), reply(variable("coins"))
        ),
        variables=[("coins", "")],
    )


def open_files(page) -> None:
    page.click("#tab-files")
    expect(page.locator("#saved-box")).to_be_visible()


def rows(page):
    return page.locator("#saved-list .ed-saved-row")


def run_and_give(page, mock_fluxer, expected: list[str]) -> None:
    page.click("#run-btn")
    wait_for_running(page)
    assert mock_fluxer.wait_for(lambda: mock_fluxer.connected == 1)
    mock_fluxer.say("!give")
    assert mock_fluxer.wait_for(lambda: mock_fluxer.replies() == expected), mock_fluxer.replies()


def stop(page) -> None:
    page.click("#stop-btn")
    expect(page.locator("#run-state")).to_have_text("Stopped", timeout=20000)


class TestTheBoxItself:
    def test_a_bot_that_remembers_nothing_says_so(self, open_runner_editor):
        page = open_runner_editor(state=counting_bot())
        open_files(page)
        expect(page.locator("#saved-count")).to_have_text("0")
        expect(page.locator("#saved-empty")).to_be_visible()
        expect(page.locator("#saved-note")).to_contain_text("Nothing is saved yet")
        expect(page.locator("#saved-note")).to_contain_text("remember")
        assert rows(page).count() == 0
        assert not page.is_visible("#saved-forget-all")
        assert_quiet(page)

    def test_a_site_that_does_not_run_bots_has_no_box(self, open_editor_without_runner):
        page = open_editor_without_runner(state=counting_bot())
        page.click("#tab-files")
        assert page.locator("#saved-box").is_hidden()

    def test_the_box_can_be_folded_and_stays_folded(self, open_runner_editor):
        page = open_runner_editor(state=counting_bot())
        open_files(page)
        expect(page.locator("#saved-body")).to_be_visible()
        page.click("#saved-toggle")
        expect(page.locator("#saved-body")).to_be_hidden()
        assert page.get_attribute("#saved-toggle", "aria-expanded") == "false"
        page.reload()
        page.wait_for_selector("#editor[data-view]")
        open_files(page)
        expect(page.locator("#saved-body")).to_be_hidden()  # remembered in this browser
        page.click("#saved-toggle")
        expect(page.locator("#saved-body")).to_be_visible()

    def test_when_the_values_cannot_be_loaded_it_says_so_and_can_try_again(self, open_runner_editor):
        def fail(page):
            page.route("**/api/bots/*/saved", lambda route: route.fulfill(status=500, json={"detail": "nope"}))

        page = open_runner_editor(state=counting_bot(), before=fail)
        page.click("#tab-files")
        expect(page.locator("#saved-note")).to_have_text("The saved values couldn't be loaded.")
        expect(page.locator("#saved-note")).to_have_class("ed-muted is-error")
        expect(page.locator("#saved-retry")).to_be_visible()
        expect(page.locator("#saved-empty")).to_be_hidden()  # not "nothing is saved": nobody knows
        page.unroute("**/api/bots/*/saved")
        page.click("#saved-retry")
        expect(page.locator("#saved-note")).to_contain_text("Nothing is saved yet")
        expect(page.locator("#saved-retry")).to_be_hidden()
        expect(page.locator("#saved-empty")).to_be_visible()

    def test_a_refresh_that_fails_keeps_what_was_shown_and_says_why(self, open_runner_editor):
        page = open_runner_editor(state=counting_bot())
        page.click("#tab-files")
        expect(page.locator("#saved-note")).to_contain_text("Nothing is saved yet")
        page.route(
            "**/api/bots/*/saved", lambda route: route.fulfill(status=500, json={"detail": "The database is busy."})
        )
        page.click("#saved-refresh")
        expect(page.locator(".toast")).to_contain_text("The database is busy.", timeout=10000)
        expect(page.locator("#saved-note")).to_contain_text("Nothing is saved yet")  # what was there is still there
        expect(page.locator("#saved-retry")).to_be_hidden()


class TestRememberingForReal:
    def test_a_bot_counts_on_after_it_was_stopped_and_started_again(self, open_runner_editor, mock_fluxer):
        page = open_runner_editor(state=counting_bot())
        open_files(page)

        run_and_give(page, mock_fluxer, ["5"])
        stop(page)

        # The box has the value as soon as the bot has stopped, and the count on the tab says one.
        expect(rows(page)).to_have_count(1, timeout=15000)
        expect(rows(page).first.locator(".ed-saved-name")).to_have_text("coins")
        expect(rows(page).first.locator(".ed-saved-value")).to_have_text("5")
        expect(rows(page).first.locator(".ed-saved-kind")).to_have_text("Number")
        expect(page.locator("#saved-count")).to_have_text("1")
        expect(page.locator("#saved-note")).to_contain_text("starts with these values")

        run_and_give(page, mock_fluxer, ["5", "10"])  # it went on from 5, not from 0
        stop(page)
        expect(rows(page).first.locator(".ed-saved-value")).to_have_text("10", timeout=15000)
        assert_quiet(page)

    def test_the_values_are_there_after_the_page_is_opened_again(self, open_runner_editor, mock_fluxer):
        page = open_runner_editor(state=counting_bot())
        run_and_give(page, mock_fluxer, ["5"])
        stop(page)
        page.reload()
        page.wait_for_selector("#editor[data-view]")
        open_files(page)
        expect(rows(page).first.locator(".ed-saved-value")).to_have_text("5", timeout=15000)

    def test_nothing_can_be_forgotten_while_the_bot_runs(self, open_runner_editor, mock_fluxer):
        page = open_runner_editor(state=counting_bot())
        open_files(page)
        run_and_give(page, mock_fluxer, ["5"])
        stop(page)
        expect(rows(page)).to_have_count(1, timeout=15000)

        page.click("#run-btn")
        wait_for_running(page)
        expect(page.locator("#saved-note")).to_contain_text("Your bot is running")
        expect(page.locator(".ed-saved-forget-one")).to_be_disabled()
        expect(page.locator("#saved-forget-all")).to_be_disabled()
        assert page.get_attribute(".ed-saved-forget-one", "title") == "Stop the bot first"
        stop(page)
        expect(page.locator(".ed-saved-forget-one")).to_be_enabled(timeout=15000)

    def test_one_value_can_be_forgotten_and_the_bot_starts_from_the_beginning(self, open_runner_editor, mock_fluxer):
        page = open_runner_editor(state=counting_bot())
        open_files(page)
        run_and_give(page, mock_fluxer, ["5"])
        stop(page)
        expect(rows(page)).to_have_count(1, timeout=15000)

        page.click(".ed-saved-forget-one")
        expect(page.locator("dialog.dialog")).to_contain_text("Forget coins?")
        page.click("dialog.dialog button:has-text('Cancel')")
        assert rows(page).count() == 1  # saying no changes nothing

        page.click(".ed-saved-forget-one")
        page.click("dialog.dialog button.btn-danger")
        expect(rows(page)).to_have_count(0, timeout=10000)
        expect(page.locator("#saved-empty")).to_be_visible()
        expect(page.locator("#saved-count")).to_have_text("0")

        run_and_give(page, mock_fluxer, ["5", "5"])  # coins started again from 0
        stop(page)
        expect(rows(page).first.locator(".ed-saved-value")).to_have_text("5", timeout=15000)
        assert_quiet(page)

    def test_everything_can_be_forgotten_at_once(self, open_runner_editor, mock_fluxer):
        page = open_runner_editor(state=counting_bot())
        open_files(page)
        run_and_give(page, mock_fluxer, ["5"])
        stop(page)
        expect(rows(page)).to_have_count(1, timeout=15000)
        page.click("#saved-forget-all")
        expect(page.locator("dialog.dialog")).to_contain_text("Forget everything?")
        page.click("dialog.dialog button.btn-danger")
        expect(rows(page)).to_have_count(0, timeout=10000)
        expect(page.locator("#saved-forget-all")).to_be_hidden()

    def test_a_value_forgotten_while_the_page_thinks_the_bot_is_stopped_is_explained(
        self, open_runner_editor, mock_fluxer
    ):
        page = open_runner_editor(state=counting_bot())
        open_files(page)
        run_and_give(page, mock_fluxer, ["5"])
        stop(page)
        expect(rows(page)).to_have_count(1, timeout=15000)
        # The site says no (for instance because the bot was started from another tab a moment ago).
        page.route(
            "**/api/bots/*/saved/coins",
            lambda route: route.fulfill(
                status=409,
                json={"detail": "Stop the bot first. While it runs it keeps its values and would save them again."},
            ),
        )
        page.click(".ed-saved-forget-one")
        page.click("dialog.dialog button.btn-danger")
        expect(page.locator(".toast")).to_contain_text("Stop the bot first", timeout=10000)
        assert rows(page).count() == 1  # nothing was forgotten


class TestOnAPhone:
    def test_the_box_fits_the_screen(self, open_runner_editor, mock_fluxer):
        page = open_runner_editor(state=counting_bot(), viewport=PHONE)
        run_and_give(page, mock_fluxer, ["5"])
        stop(page)
        page.click('#ed-dock button[data-view="files"]')
        expect(page.locator("#saved-box")).to_be_visible()
        expect(rows(page)).to_have_count(1, timeout=15000)
        box = page.locator("#saved-box").bounding_box()
        assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= PHONE["width"] + 1
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
        forget = page.locator(".ed-saved-forget-one").bounding_box()
        assert forget is not None and forget["width"] >= 32 and forget["height"] >= 32  # big enough to press
