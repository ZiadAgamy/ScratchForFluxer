"""The FluxerHost partnership in a real browser: the pop-up after a download, the /fluxerhost page and the little astronaut.

The server and the page both run for real, so these check what a person actually gets: when the pop-up comes (and
when it doesn't), that it can be closed every way a person would try, what it looks like on a phone, and that
nothing at all shows up when the site isn't set up to show the partnership. Skipped automatically when
Playwright/Chromium isn't installed.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest
from fluxer_mock import OWNER_FLUXER_ID, TOKEN
from playwright.sync_api import expect
from test_editor_browser import ADD_A_BLOCK, WATCH_THE_POLICY, assert_quiet, field_centre, wait_until_ready
from test_runner_browser import PHONE

from scratch_fluxer import config, deps

pytestmark = pytest.mark.browser

HEADLINE = "Want to host your bot 24/7 hours?"
LINE = "FluxerHost gives free bot hosting, and you can host your own Fluxer bot."
NOTE = "Scratch For Fluxer uses FluxerHost too. :)"
HOST = "https://fluxer.host"

#: What the browser reports for FluxerHost's colours.
PISTACHIO = "rgb(113, 216, 122)"
NIGHTLY = "rgb(6, 33, 17)"
WHITE = "rgb(255, 255, 255)"

POPUP = "dialog.fh-dialog"
EGG = ".fh-egg"


def make_site(name: str, partnership: bool):
    """A fixture that gives ``visit(path, username=None, ...)`` and ``editor(...)`` on a site that does or doesn't show
    the partnership. The settings are in place before the first page is asked for."""

    @pytest.fixture(name=name)
    def site(monkeypatch, fluxer, new_page, live_server, make_user):
        monkeypatch.setenv("SHOW_PARTNERSHIP_TEXT", "true" if partnership else "false")
        config.reset_settings_cache()
        deps.reset_singletons()
        counter = iter(range(1, 10_000))

        def visit(path: str, username: str | None = None, viewport=None, **options):
            cookies = None
            if username:
                _, _, cookies = make_user(
                    fluxer_id=str(910_000_000_000_000 + next(counter)), username=username, global_name=username
                )
            page = new_page(cookies=cookies, viewport=viewport, **options)
            page.add_init_script(WATCH_THE_POLICY)
            page.goto(f"{live_server}{path}")
            return page

        def editor(viewport=None, **options):
            _, csrf, cookies = make_user(fluxer_id=OWNER_FLUXER_ID, username="agamy", global_name="AGAMY")
            page = new_page(cookies=cookies, viewport=viewport, **options)
            page.add_init_script(WATCH_THE_POLICY)
            added = page.request.post(
                f"{live_server}/api/bots",
                data={"token": TOKEN},
                headers={"X-CSRF-Token": csrf, "Origin": live_server},
            )
            assert added.status == 201, added.text()
            page.bot_id = added.json()["bot"]["id"]
            page.goto(f"{live_server}/bots/{page.bot_id}/edit")
            wait_until_ready(page)
            return page

        return SimpleNamespace(visit=visit, editor=editor)

    return site


# The settings have to be in place before the server answers, so the site comes first in every list of fixtures.
partnership_site = make_site("partnership_site", True)
plain_site = make_site("plain_site", False)


def download(page, which: str = "#get-py"):
    page.click("#ed-get summary")
    with page.expect_download() as taken:
        page.click(which)
    return taken.value


def style(page, selector: str, prop: str) -> str:
    return page.eval_on_selector(selector, "(node, prop) => getComputedStyle(node)[prop]", prop)


def wait_a_moment(page, ms: int = 1700) -> None:
    """Longer than the pop-up's own delay, for a test that expects it NOT to come."""
    page.wait_for_timeout(ms)


# ================================================================================================== the pop-up
class TestThePopUp:
    def test_it_comes_after_a_download_and_says_what_it_was_asked_to_say(self, partnership_site):
        page = partnership_site.editor()
        expect(page.locator(POPUP)).to_have_count(0)  # nothing before a download
        file = download(page)
        assert file.suggested_filename == "main.py"
        popup = page.locator(POPUP)
        expect(popup).to_be_visible(timeout=5000)
        expect(popup.locator("h2")).to_have_text(HEADLINE)
        expect(popup.locator(".fh-pop-text")).to_have_text(LINE)
        expect(popup.locator(".fh-pop-note")).to_have_text(NOTE)
        button = popup.locator("a.fh-btn")
        expect(button).to_have_text("Try FluxerHost")
        assert button.get_attribute("href") == HOST
        assert button.get_attribute("target") == "_blank"
        assert "noopener" in button.get_attribute("rel") and "noreferrer" in button.get_attribute("rel")
        assert_quiet(page)

    def test_it_is_a_proper_dialog_for_people_who_cannot_see_it(self, partnership_site):
        page = partnership_site.editor()
        download(page)
        expect(page.locator(POPUP)).to_be_visible(timeout=5000)
        labelled = page.get_attribute(POPUP, "aria-labelledby")
        described = page.get_attribute(POPUP, "aria-describedby")
        assert page.inner_text(f"#{labelled}") == HEADLINE
        assert page.inner_text(f"#{described}") == LINE
        assert page.evaluate("() => document.querySelector('dialog.fh-dialog').matches(':modal')")
        # the focus starts on the close button, never on a link
        assert page.evaluate("() => document.activeElement.className") == "fh-pop-close"
        assert page.get_attribute(".fh-pop-close", "aria-label") == "Close"

    def test_the_folder_download_brings_it_up_too(self, partnership_site):
        page = partnership_site.editor()
        file = download(page, "#get-zip")
        assert file.suggested_filename.endswith(".zip")
        expect(page.locator(POPUP)).to_be_visible(timeout=5000)

    def test_it_waits_for_the_blocks_to_be_saved_and_still_comes(self, partnership_site):
        page = partnership_site.editor()
        page.evaluate(ADD_A_BLOCK)  # something the server hasn't got yet: the download waits for the save
        download(page)
        expect(page.locator(POPUP)).to_be_visible(timeout=8000)
        expect(page.locator(POPUP)).to_have_count(1)

    def test_it_is_not_shown_for_a_download_that_was_refused(self, partnership_site):
        page = partnership_site.editor()
        x, y = field_centre(page, "command", "NAME")  # an unnamed command is a problem: nothing can be downloaded
        page.mouse.click(x, y)
        page.wait_for_selector(".blocklyHtmlInput")
        page.keyboard.press("Control+a")
        page.keyboard.press("Backspace")
        page.keyboard.press("Enter")
        page.wait_for_function("() => !document.getElementById('ed-problems-pill').hidden", timeout=8000)
        page.click("#ed-get summary")
        page.click("#get-py", force=True)
        page.wait_for_selector(".toast:has-text('Fix the problems')")
        wait_a_moment(page)
        expect(page.locator(POPUP)).to_have_count(0)

    def test_it_comes_once_per_visit(self, partnership_site):
        page = partnership_site.editor()
        download(page)
        expect(page.locator(POPUP)).to_be_visible(timeout=5000)
        page.click(".fh-pop-close")
        expect(page.locator(POPUP)).to_have_count(0)
        download(page, "#get-zip")
        wait_a_moment(page)
        expect(page.locator(POPUP)).to_have_count(0)

    def test_a_new_visit_gets_it_again(self, partnership_site):
        page = partnership_site.editor()
        download(page)
        expect(page.locator(POPUP)).to_be_visible(timeout=5000)
        page.click(".fh-pop-close")
        page.reload()
        wait_until_ready(page)
        download(page)
        expect(page.locator(POPUP)).to_be_visible(timeout=5000)

    def test_the_x_escape_and_a_click_outside_all_close_it(self, partnership_site):
        page = partnership_site.editor()
        for how in ("x", "escape", "outside"):
            page.reload()
            wait_until_ready(page)
            download(page)
            expect(page.locator(POPUP)).to_be_visible(timeout=5000)
            if how == "x":
                page.click(".fh-pop-close")
            elif how == "escape":
                page.keyboard.press("Escape")
            else:
                page.mouse.click(4, 4)  # on the dimmed page behind it
            expect(page.locator(POPUP)).to_have_count(0)
        assert_quiet(page)

    def test_it_can_be_switched_off_for_good(self, partnership_site):
        page = partnership_site.editor()
        download(page)
        expect(page.locator(POPUP)).to_be_visible(timeout=5000)
        page.click(".fh-pop-skip")
        expect(page.locator(POPUP)).to_have_count(0)
        assert page.evaluate("() => localStorage.getItem('sff.fluxerhost-popup')") == '"off"'
        page.reload()
        wait_until_ready(page)
        download(page)
        wait_a_moment(page)
        expect(page.locator(POPUP)).to_have_count(0)

    def test_the_big_button_opens_fluxerhost_in_a_new_tab(self, partnership_site):
        page = partnership_site.editor()
        page.context.route(
            f"{HOST}/**", lambda route: route.fulfill(status=200, content_type="text/html", body="<h1>FluxerHost</h1>")
        )
        download(page)
        expect(page.locator(POPUP)).to_be_visible(timeout=5000)
        with page.context.expect_page() as opened:
            page.click("a.fh-btn")
        tab = opened.value
        tab.wait_for_load_state()
        assert tab.url == f"{HOST}/"
        assert page.url.endswith("/edit")  # the editor is still where it was
        expect(page.locator(POPUP)).to_have_count(0)  # and the pop-up has done its job

    def test_how_does_it_work_opens_the_page(self, partnership_site):
        page = partnership_site.editor()
        download(page)
        expect(page.locator(POPUP)).to_be_visible(timeout=5000)
        with page.context.expect_page() as opened:
            page.click(".fh-pop-foot a")
        tab = opened.value
        tab.wait_for_load_state()
        assert tab.url.endswith("/fluxerhost")
        expect(tab.locator("h1")).to_contain_text("FluxerHost")


class TestHowThePopUpLooks:
    def test_it_wears_fluxerhosts_colours(self, partnership_site):
        page = partnership_site.editor()
        download(page)
        expect(page.locator(POPUP)).to_be_visible(timeout=5000)
        assert style(page, POPUP, "backgroundColor") == NIGHTLY
        assert style(page, f"{POPUP} h2", "color") == WHITE
        assert style(page, ".fh-pop-note", "color") == PISTACHIO
        assert style(page, "a.fh-btn", "backgroundColor") == PISTACHIO
        assert style(page, "a.fh-btn", "color") == NIGHTLY
        assert style(page, ".fh-mark-host", "color") == PISTACHIO
        assert style(page, ".fh-mark", "color") == WHITE
        assert style(page, ".fh-pop-badge", "backgroundColor") == PISTACHIO

    def test_it_moves_in_when_that_is_fine(self, partnership_site):
        page = partnership_site.editor()
        download(page)
        expect(page.locator(POPUP)).to_be_visible(timeout=5000)
        assert style(page, POPUP, "animationName") == "fh-pop-in"

    def test_it_just_appears_when_the_person_asked_for_less_motion(self, partnership_site):
        page = partnership_site.editor(reduced_motion="reduce")
        download(page)
        expect(page.locator(POPUP)).to_be_visible(timeout=5000)
        assert style(page, POPUP, "animationName") == "none"

    @pytest.mark.parametrize("viewport", [PHONE, {"width": 320, "height": 568}], ids=["phone", "small-phone"])
    def test_it_fits_a_phone(self, partnership_site, viewport):
        page = partnership_site.editor(viewport=viewport)
        download(page)
        expect(page.locator(POPUP)).to_be_visible(timeout=5000)
        page.wait_for_timeout(400)  # after it has finished moving in
        box = page.locator(POPUP).bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= viewport["width"] + 1
        assert box["y"] >= 0 and box["y"] + box["height"] <= viewport["height"] + 1
        button = page.locator("a.fh-btn").bounding_box()
        assert button["height"] >= 44 and button["width"] >= 160  # big enough for a thumb
        close = page.locator(".fh-pop-close").bounding_box()
        assert close["width"] >= 32 and close["height"] >= 32
        assert page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1")

    def test_the_headline_never_runs_out_of_the_box(self, partnership_site):
        page = partnership_site.editor(viewport={"width": 320, "height": 568})
        download(page)
        expect(page.locator(POPUP)).to_be_visible(timeout=5000)
        assert page.evaluate(
            "() => [...document.querySelectorAll('dialog.fh-dialog *')].every(n => n.scrollWidth <= n.clientWidth + 1 || getComputedStyle(n).display === 'inline')"
        )


class TestWhenTheSiteDoesNotShowIt:
    def test_a_download_shows_nothing_at_all(self, plain_site):
        page = plain_site.editor()
        file = download(page)
        assert file.suggested_filename == "main.py"  # the download itself is as it always was
        wait_a_moment(page)
        expect(page.locator("dialog")).to_have_count(0)
        assert page.evaluate("() => typeof window.sffEditor.fluxerhost") == "undefined"
        assert page.evaluate("() => document.documentElement.outerHTML.toLowerCase().includes('fluxerhost')") is False
        assert_quiet(page)

    def test_the_page_is_a_plain_page_not_found(self, plain_site):
        page = plain_site.visit("/fluxerhost")
        expect(page.locator("h1")).to_have_text("Page not found")
        assert page.evaluate("() => document.body.innerText.toLowerCase().includes('fluxerhost')") is False

    def test_nobody_gets_an_astronaut(self, plain_site):
        page = plain_site.visit("/bots", username="astromahdi")
        wait_a_moment(page)
        page.keyboard.type("astromahdi")
        wait_a_moment(page, 900)
        expect(page.locator(EGG)).to_have_count(0)
        assert_quiet(page)


# ================================================================================================== the page
class TestThePage:
    def test_it_looks_the_way_it_should(self, partnership_site):
        page = partnership_site.visit("/fluxerhost")
        expect(page.locator("h1")).to_have_text("Keep your bot online with FluxerHost")
        assert style(page, ".fh-hero", "backgroundColor") == NIGHTLY
        assert style(page, "h1 .fh-mark-host", "color") == PISTACHIO
        assert style(page, "h1", "color") == WHITE
        assert style(page, ".fh-hero a.fh-btn", "backgroundColor") == PISTACHIO
        assert style(page, ".fh-hero a.fh-btn", "color") == NIGHTLY
        assert style(page, ".fh-step.is-host", "borderTopColor") == PISTACHIO
        assert_quiet(page)

    def test_the_way_from_the_blocks_to_the_bot_is_four_steps_and_one_is_on_fluxerhost(self, partnership_site):
        page = partnership_site.visit("/fluxerhost")
        expect(page.locator(".fh-step")).to_have_count(4)
        expect(page.locator(".fh-step.is-host .fh-tag")).to_have_text("On FluxerHost")
        # every step has its number badge (drawn by the page's own counter)
        badges = page.eval_on_selector_all(
            ".fh-step",
            "nodes => nodes.map(n => getComputedStyle(n, '::before').counterIncrement + '|' + getComputedStyle(n, '::before').display)",
        )
        assert badges == ["none|grid"] * 4
        assert (
            page.eval_on_selector_all(".fh-step", "nodes => nodes.map(n => getComputedStyle(n).counterIncrement)")
            == ["fh-step 1"] * 4
        )

    def test_try_fluxerhost_leads_to_fluxerhost(self, partnership_site):
        page = partnership_site.visit("/fluxerhost")
        page.context.route(
            f"{HOST}/**", lambda route: route.fulfill(status=200, content_type="text/html", body="<h1>FluxerHost</h1>")
        )
        with page.context.expect_page() as opened:
            page.click(".fh-hero a.fh-btn")
        tab = opened.value
        tab.wait_for_load_state()
        assert tab.url == f"{HOST}/"

    def test_how_run_works_scrolls_to_the_steps(self, partnership_site):
        page = partnership_site.visit("/fluxerhost", viewport={"width": 1280, "height": 600})
        page.click(".fh-btn-ghost")
        page.wait_for_function("() => location.hash === '#how'")
        # the page may glide there, so wait for it to arrive
        page.wait_for_function("() => document.getElementById('how').getBoundingClientRect().top < 300", timeout=6000)

    def test_the_footer_leads_to_it_from_the_home_page(self, partnership_site):
        page = partnership_site.visit("/")
        page.click(".footer-links a[href='/fluxerhost']")
        page.wait_for_url("**/fluxerhost")
        expect(page.locator("h1")).to_contain_text("FluxerHost")

    @pytest.mark.parametrize("viewport", [PHONE, {"width": 320, "height": 568}], ids=["phone", "small-phone"])
    def test_nothing_sticks_out_on_a_phone(self, partnership_site, viewport):
        page = partnership_site.visit("/fluxerhost", viewport=viewport)
        assert page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1")
        wide = page.evaluate(
            "() => [...document.querySelectorAll('.fh *')].filter(n => n.getBoundingClientRect().right > window.innerWidth + 1 && !n.closest('pre')).map(n => n.className || n.tagName)"
        )
        assert wide == []
        button = page.locator(".fh-hero a.fh-btn").bounding_box()
        assert button["height"] >= 44

    def test_the_folder_listing_can_be_scrolled_instead_of_breaking_the_page(self, partnership_site):
        page = partnership_site.visit("/fluxerhost", viewport={"width": 320, "height": 568})
        assert style(page, ".fh-files", "overflowX") in ("auto", "scroll")


# ================================================================================================== the astronaut
class TestTheAstronaut:
    def test_typing_his_name_brings_him_in(self, partnership_site):
        page = partnership_site.visit("/fluxerhost")
        expect(page.locator(EGG)).to_have_count(0)
        page.keyboard.type("astromahd")  # not quite
        wait_a_moment(page, 300)
        expect(page.locator(EGG)).to_have_count(0)
        page.keyboard.type("i")
        card = page.locator(".fh-egg-card")
        expect(card).to_be_visible()
        expect(card).to_contain_text("You found the astronaut!")
        expect(card).to_contain_text("astromahdi")
        expect(card).to_contain_text("FluxerHost")
        page.wait_for_function(
            "() => { const i = document.querySelector('.fh-egg-image'); return i.complete && i.naturalWidth > 0; }"
        )
        assert page.get_attribute(".fh-egg-image", "alt") == ""  # a picture that only decorates
        assert page.get_attribute(EGG, "role") == "status"
        assert style(page, ".fh-egg-card", "backgroundColor") == NIGHTLY
        assert_quiet(page)

    def test_the_name_does_not_have_to_be_typed_in_one_go_but_must_be_in_a_row(self, partnership_site):
        page = partnership_site.visit("/fluxerhost")
        page.keyboard.type("astro")
        page.keyboard.type("x")
        page.keyboard.type("mahdi")
        wait_a_moment(page, 500)
        expect(page.locator(EGG)).to_have_count(0)

    def test_capitals_do_not_matter(self, partnership_site):
        page = partnership_site.visit("/fluxerhost")
        page.keyboard.type("AstroMahdi")
        expect(page.locator(".fh-egg-card")).to_be_visible()

    def test_he_does_not_hear_the_name_typed_into_a_box(self, partnership_site):
        page = partnership_site.visit("/fluxerhost")
        page.evaluate(
            "() => { const box = document.createElement('input'); box.id = 'x'; document.body.appendChild(box); box.focus(); }"
        )
        page.keyboard.type("astromahdi")
        wait_a_moment(page, 500)
        expect(page.locator(EGG)).to_have_count(0)

    def test_five_taps_on_the_name_bring_him_in_and_four_do_not(self, partnership_site):
        page = partnership_site.visit("/fluxerhost")
        name = page.locator("h1 [data-egg-tap]")
        for _ in range(4):
            name.click()
        wait_a_moment(page, 400)
        expect(page.locator(EGG)).to_have_count(0)
        name.click()
        expect(page.locator(".fh-egg-card")).to_be_visible()

    def test_taps_that_are_too_slow_do_not_add_up(self, partnership_site):
        page = partnership_site.visit("/fluxerhost")
        page.clock.install()
        name = page.locator("h1 [data-egg-tap]")
        for _ in range(3):
            name.click()
        page.clock.run_for(3000)  # longer than the window for the taps
        for _ in range(3):
            name.click()
        page.clock.run_for(300)
        expect(page.locator(EGG)).to_have_count(0)

    def test_he_leaves_when_asked_and_can_come_back(self, partnership_site):
        page = partnership_site.visit("/fluxerhost")
        page.keyboard.type("astromahdi")
        expect(page.locator(".fh-egg-card")).to_be_visible()
        page.click(".fh-egg-close")
        expect(page.locator(EGG)).to_have_count(0, timeout=3000)
        page.keyboard.type("astromahdi")
        expect(page.locator(".fh-egg-card")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator(EGG)).to_have_count(0, timeout=3000)

    def test_he_leaves_by_himself_after_a_while(self, partnership_site):
        page = partnership_site.visit("/fluxerhost")
        page.clock.install()
        page.keyboard.type("astromahdi")
        expect(page.locator(".fh-egg-card")).to_be_visible()
        page.clock.run_for(13_000)
        expect(page.locator(EGG)).to_have_count(1)
        page.clock.run_for(2_000)  # 14 seconds are up, and he takes a moment to fly off
        page.clock.run_for(1_000)
        expect(page.locator(EGG)).to_have_count(0)

    def test_he_comes_only_once_at_a_time(self, partnership_site):
        page = partnership_site.visit("/fluxerhost")
        page.keyboard.type("astromahdi")
        expect(page.locator(".fh-egg-card")).to_be_visible()
        page.keyboard.type("astromahdi")
        wait_a_moment(page, 300)
        expect(page.locator(EGG)).to_have_count(1)

    def test_with_less_motion_he_simply_appears(self, partnership_site):
        page = partnership_site.visit("/fluxerhost", reduced_motion="reduce")
        page.keyboard.type("astromahdi")
        expect(page.locator(".fh-egg-card")).to_be_visible()
        assert "is-still" in page.get_attribute(EGG, "class")
        assert style(page, EGG, "animationName") == "none"
        assert style(page, ".fh-egg-image", "animationName") == "none"
        page.keyboard.press("Escape")
        expect(page.locator(EGG)).to_have_count(0, timeout=1000)  # no flying off to wait for

    def test_he_moves_when_that_is_fine(self, partnership_site):
        page = partnership_site.visit("/fluxerhost")
        page.keyboard.type("astromahdi")
        expect(page.locator(".fh-egg-card")).to_be_visible()
        assert style(page, EGG, "animationName") == "fh-arrive"

    @pytest.mark.parametrize("viewport", [PHONE, {"width": 320, "height": 568}], ids=["phone", "small-phone"])
    def test_he_fits_on_a_phone(self, partnership_site, viewport):
        page = partnership_site.visit("/fluxerhost", viewport=viewport)
        page.keyboard.type("astromahdi")
        expect(page.locator(".fh-egg-card")).to_be_visible()
        page.wait_for_timeout(1300)  # after he has arrived
        box = page.locator(EGG).bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= viewport["width"] + 1
        assert box["y"] >= 0 and box["y"] + box["height"] <= viewport["height"] + 1
        assert page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1")
        close = page.locator(".fh-egg-close").bounding_box()
        assert close["width"] >= 28 and close["height"] >= 28

    def test_five_taps_work_on_a_phone_with_a_finger(self, partnership_site):
        page = partnership_site.visit("/fluxerhost", viewport=PHONE, has_touch=True, is_mobile=True)
        name = page.locator("h1 [data-egg-tap]")
        for _ in range(5):
            name.tap()
        expect(page.locator(".fh-egg-card")).to_be_visible()


class TestAstromahdisWelcome:
    def test_he_is_welcomed_on_the_page_without_doing_anything(self, partnership_site):
        page = partnership_site.visit("/fluxerhost", username="astromahdi")
        card = page.locator(".fh-egg-card")
        expect(card).to_be_visible(timeout=5000)
        expect(card).to_contain_text("Welcome, astromahdi!")
        expect(card).to_contain_text("Thank you")
        assert_quiet(page)

    def test_he_is_welcomed_when_he_opens_his_bots(self, partnership_site):
        page = partnership_site.visit("/bots", username="astromahdi")
        expect(page.locator(".fh-egg-card")).to_contain_text("Welcome, astromahdi!", timeout=5000)
        assert style(page, ".fh-egg-card", "backgroundColor") == NIGHTLY
        assert_quiet(page)

    def test_the_welcome_is_not_repeated_on_every_page_of_one_visit(self, partnership_site):
        page = partnership_site.visit("/bots", username="astromahdi")
        expect(page.locator(".fh-egg-card")).to_be_visible(timeout=5000)
        page.keyboard.press("Escape")
        expect(page.locator(EGG)).to_have_count(0, timeout=3000)
        page.goto(page.url.replace("/bots", "/fluxerhost"))
        wait_a_moment(page)
        expect(page.locator(EGG)).to_have_count(0)
        page.keyboard.type("astromahdi")  # the name still works
        expect(page.locator(".fh-egg-card")).to_contain_text("You found the astronaut!")

    def test_the_welcome_still_comes_when_the_browser_keeps_nothing(self, partnership_site):
        page = partnership_site.visit("/fluxerhost", username="astromahdi")
        expect(page.locator(".fh-egg-card")).to_be_visible(timeout=5000)

    def test_he_does_not_stay_forever_while_nobody_looks(self, partnership_site):
        page = partnership_site.visit("/fluxerhost", username="astromahdi")
        page.clock.install()
        page.clock.run_for(1500)
        expect(page.locator(".fh-egg-card")).to_be_visible()
        page.clock.run_for(16_000)
        expect(page.locator(EGG)).to_have_count(0)

    @pytest.mark.parametrize("username", ["agamy", "astromahdi2", "notastromahdi"])
    def test_nobody_else_is_welcomed(self, partnership_site, username):
        page = partnership_site.visit("/fluxerhost", username=username)
        wait_a_moment(page)
        expect(page.locator(EGG)).to_have_count(0)
        page.goto(page.url.replace("/fluxerhost", "/bots"))
        wait_a_moment(page)
        expect(page.locator(EGG)).to_have_count(0)

    def test_a_visitor_who_is_not_logged_in_is_not_welcomed(self, partnership_site):
        page = partnership_site.visit("/fluxerhost")
        wait_a_moment(page)
        expect(page.locator(EGG)).to_have_count(0)
        assert re.search(r"data-greet", page.content()) is None
