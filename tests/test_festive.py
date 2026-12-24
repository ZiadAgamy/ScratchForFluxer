"""The Christmas theme on the server side: the season, the setting, and what the page carries."""

from __future__ import annotations

from datetime import date

import pytest

from scratch_fluxer import config, festive


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 11, 30), False),
        (date(2026, 12, 1), True),
        (date(2026, 12, 25), True),
        (date(2027, 1, 6), True),
        (date(2027, 1, 7), False),
        (date(2027, 7, 4), False),
    ],
)
def test_auto_follows_the_season(day, expected):
    assert festive.default_on("auto", day) is expected


def test_on_and_off_ignore_the_calendar():
    assert festive.default_on("on", date(2027, 7, 4)) is True
    assert festive.default_on("off", date(2026, 12, 25)) is False


@pytest.mark.parametrize(
    ("raw", "mode"), [("on", "on"), (" OFF ", "off"), ("", "auto"), ("banana", "auto"), ("auto", "auto")]
)
def test_setting_never_crashes_startup(monkeypatch, raw, mode):
    monkeypatch.setenv("CHRISTMAS_THEME", raw)
    config.reset_settings_cache()
    assert config.get_settings().christmas_theme == mode


def test_page_carries_theme_hooks_when_on(monkeypatch, client):
    monkeypatch.setenv("CHRISTMAS_THEME", "on")
    config.reset_settings_cache()
    html = client.get("/").text
    assert 'data-festive="on"' in html
    assert 'name="festive-default" content="on"' in html
    assert "css/festive.css" in html and "js/festive.js" in html
    assert 'id="festive-toggle"' in html


def test_page_is_plain_when_off(monkeypatch, client):
    monkeypatch.setenv("CHRISTMAS_THEME", "off")
    config.reset_settings_cache()
    html = client.get("/").text
    assert "data-festive" not in html.replace('name="festive-default"', "")
    assert 'name="festive-default" content="off"' in html


def test_old_winter_theme_is_gone(client):
    html = client.get("/").text.lower()
    assert "winter" not in html
