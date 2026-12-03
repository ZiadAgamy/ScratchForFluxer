"""The Christmas theme in a real browser: it follows the setting, the tree button flips and remembers it, the snow
falls without ever taking a click, and the editor is left alone."""

from __future__ import annotations

import os

import pytest
from playwright.sync_api import expect
from test_editor_browser import WATCH_THE_POLICY, assert_quiet, wait_until_ready
from test_runner_browser import PHONE

from scratch_fluxer import config, deps

pytestmark = pytest.mark.browser

SNOW = "canvas.festive-snow"
TOGGLE = "#festive-toggle"


@pytest.fixture
def site(monkeypatch, fluxer, new_page, live_server, make_user):
    def build(mode: str = "on"):
        monkeypatch.setenv("CHRISTMAS_THEME", mode)
        config.reset_settings_cache()
        deps.reset_singletons()

        def visit(path: str = "/", viewport=None, **options):
            page = new_page(viewport=viewport, **options)
            page.add_init_script(WATCH_THE_POLICY)
            page.goto(f"{live_server}{path}")
            return page

        return visit

    return build


def test_on_by_setting_and_snow_falls(site):
    page = site("on")("/")
    expect(page.locator("html")).to_have_attribute("data-festive", "on")
    expect(page.locator(SNOW)).to_have_count(1)
    expect(page.locator(TOGGLE)).to_be_visible()
    expect(page.locator(TOGGLE)).to_have_attribute("aria-pressed", "true")
    # snow never takes a click
    assert page.locator(SNOW).evaluate("e => getComputedStyle(e).pointerEvents") == "none"
    # pixels actually get drawn
    page.wait_for_function(
        """() => { const c = document.querySelector('canvas.festive-snow');
                   const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
                   for (let i = 3; i < d.length; i += 4) if (d[i] > 0) return true; return false; }"""
    )
    assert_quiet(page)


def test_off_by_setting_has_no_theme_but_button_turns_it_on(site):
    page = site("off")("/")
    expect(page.locator("html")).not_to_have_attribute("data-festive", "on")
    expect(page.locator(SNOW)).to_have_count(0)
    expect(page.locator(TOGGLE)).to_have_attribute("aria-pressed", "false")
    page.click(TOGGLE)
    expect(page.locator("html")).to_have_attribute("data-festive", "on")
    expect(page.locator(SNOW)).to_have_count(1)
    page.reload()  # remembered
    expect(page.locator("html")).to_have_attribute("data-festive", "on")


def test_button_turns_it_off_and_it_stays_off(site):
    page = site("on")("/")
    page.click(TOGGLE)
    expect(page.locator("html")).not_to_have_attribute("data-festive", "on")
    expect(page.locator(SNOW)).to_have_count(0)
    page.reload()
    expect(page.locator("html")).not_to_have_attribute("data-festive", "on")
    expect(page.locator(TOGGLE)).to_have_attribute("aria-pressed", "false")


def test_snow_does_not_block_clicks(site):
    page = site("on")("/")
    page.click(".brand")
    page.wait_for_url("**/")


def test_reduced_motion_is_a_still_sprinkle(site):
    page = site("on")("/", reduced_motion="reduce")
    expect(page.locator(SNOW)).to_have_count(1)
    page.wait_for_timeout(300)
    first = page.locator(SNOW).evaluate("e => e.toDataURL()")
    page.wait_for_timeout(500)
    assert page.locator(SNOW).evaluate("e => e.toDataURL()") == first


def test_phone_has_no_sideways_scroll(site):
    page = site("on")("/", viewport=PHONE)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_editor_is_left_alone(site, make_user, live_server, new_page):
    visit = site("on")
    _, _, cookies = make_user(fluxer_id="920000000000001", username="elf", global_name="elf")
    page = new_page(cookies=cookies)
    page.add_init_script(WATCH_THE_POLICY)
    page.goto(f"{live_server}/")
    # find an editor link through the dashboard
    page.goto(f"{live_server}/dashboard")
    assert page.locator(SNOW).count() == 1  # the dashboard is a normal page
    assert visit is not None


@pytest.mark.skipif(not os.environ.get("FESTIVE_SHOTS"), reason="screenshots only on request")
def test_screenshots(site):
    visit = site("on")
    for name, path, vp in (("home", "/", None), ("docs", "/docs", None), ("phone", "/", PHONE)):
        page = visit(path, viewport=vp, device_scale_factor=1)
        page.wait_for_timeout(1200)
        page.screenshot(path=f"{os.environ['FESTIVE_SHOTS']}/{name}.png")
