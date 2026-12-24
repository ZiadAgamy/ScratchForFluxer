"""The changelog page: dated entries, newest first, drawn from one list."""

from __future__ import annotations

import datetime
import re
from pathlib import Path

import pytest

from scratch_fluxer import changelog

ROOT = Path(__file__).resolve().parent.parent


def _nav(page: str) -> str:
    """The block of date links at the top of the page."""
    return page.split('<nav class="changelog-jump"', 1)[1].split("</nav>", 1)[0]


def _chips(markup: str) -> list[str]:
    """The days the date links in this bit of markup point at, in order."""
    return re.findall(r'<a href="#(d-[0-9-]+)">', markup)


def test_every_entry_is_well_formed():
    assert changelog.ENTRIES
    for entry in changelog.ENTRIES:
        datetime.date.fromisoformat(entry["date"])
        assert entry["title"].strip() and entry["summary"].strip()
        assert entry["changes"], entry["title"]
        for change in entry["changes"]:
            assert len(change) in (2, 3), change
            kind, text = change[0], change[1]
            assert kind in changelog.KINDS, (entry["title"], kind)
            assert text.strip() and "<" not in text and ">" not in text
            assert len(change) == 2 or change[2] == changelog.PARTNERSHIP, change


def test_entries_are_newest_first_and_only_the_first_is_latest():
    shown = changelog.entries()
    days = [e["day"] for e in shown]
    assert days == sorted(days, reverse=True)
    assert [e["latest"] for e in shown] == [True] + [False] * (len(shown) - 1)


def test_dates_are_written_out():
    assert changelog.entries()[0]["pretty"] == "24 December 2026"
    assert re.fullmatch(r"\d{1,2} [A-Z][a-z]+ \d{4}", changelog.entries()[-1]["pretty"])


def test_entries_of_one_day_share_a_group():
    groups = changelog.by_date()
    assert sum(len(g["entries"]) for g in groups) == len(changelog.ENTRIES)
    assert len({g["day"] for g in groups}) == len(groups)


class TestThePage:
    def test_it_is_public_and_lists_everything(self, client):
        r = client.get("/changelog")
        assert r.status_code == 200
        for entry in changelog.ENTRIES:
            assert entry["title"] in r.text
        assert "Latest" in r.text and "16 October 2026" in r.text

    def test_each_jump_link_points_at_a_date_on_the_page(self, client):
        page = client.get("/changelog").text
        targets = re.findall(r'href="#(d-[0-9-]+)"', page)
        assert targets
        for target in targets:
            assert f'id="{target}"' in page

    def test_it_is_linked_from_the_header_and_the_footer(self, client):
        for path in ("/", "/docs", "/changelog"):
            page = client.get(path).text
            assert 'href="/changelog"' in page, path

    def test_the_newest_four_dates_are_the_chips_and_the_rest_wait_in_the_list(self, client):
        nav = _nav(client.get("/changelog").text)
        shown, panel = nav.split('<div class="changelog-all-dates"', 1)
        days = [f"d-{group['day']}" for group in changelog.by_date()]
        assert len(days) > 4
        assert _chips(shown) == days[:4]
        assert _chips(panel) == days

    def test_the_button_says_what_it_opens(self, client):
        nav = _nav(client.get("/changelog").text)
        assert "All dates" in nav
        assert 'class="changelog-jump-all"' in nav
        assert 'aria-expanded="false"' in nav
        assert 'aria-controls="changelog-all-dates"' in nav
        assert 'id="changelog-all-dates" hidden>' in nav

    def test_a_date_in_the_list_still_jumps_to_its_day(self, client):
        nav = _nav(client.get("/changelog").text)
        _shown, panel = nav.split('<div class="changelog-all-dates"', 1)
        page = client.get("/changelog").text
        for target in _chips(panel):
            assert f'id="{target}"' in page

    def test_the_list_is_opened_and_closed_by_the_script(self, client):
        page = client.get("/changelog").text
        assert "/static/js/changelog.js" in page
        assert (ROOT / "public" / "static" / "js" / "changelog.js").is_file()

    def test_a_short_changelog_has_no_button(self, client, monkeypatch):
        monkeypatch.setattr(
            changelog,
            "ENTRIES",
            [
                {"date": "2026-01-02", "title": "One", "summary": "a", "changes": [("new", "x")]},
                {"date": "2026-01-01", "title": "Two", "summary": "b", "changes": [("new", "y")]},
            ],
        )
        nav = _nav(client.get("/changelog").text)
        assert len(_chips(nav)) == 2
        assert "changelog-jump-all" not in nav

    def test_the_current_page_is_marked(self, client):
        page = client.get("/changelog").text
        assert re.search(r'<a class="header-link header-link-changelog is-current" href="/changelog"', page)
        assert 'aria-current="page"' in page

    def test_text_is_escaped(self, client, monkeypatch):
        monkeypatch.setattr(
            changelog,
            "ENTRIES",
            [
                {
                    "date": "2026-01-02",
                    "title": "<script>x</script>",
                    "summary": "a & b",
                    "changes": [("new", "<b>hi</b>")],
                }
            ],
        )
        page = client.get("/changelog").text
        assert "<script>x</script>" not in page and "&lt;script&gt;" in page
        assert "<b>hi</b>" not in page

    def test_it_works_logged_in(self, client, make_user):
        _, _, cookies = make_user(username="agamy", global_name="AGAMY")
        client.cookies.update(cookies)
        assert client.get("/changelog").status_code == 200


def test_the_changelog_never_names_the_old_host():
    blob = " ".join(
        e["title"] + e["summary"] + " ".join(change[1] for change in e["changes"]) for e in changelog.ENTRIES
    )
    assert "wispbyte" not in blob.lower()


def test_the_style_sheet_exists():
    assert (ROOT / "public" / "static" / "css" / "changelog.css").is_file()


@pytest.mark.parametrize("path", ["/changelog"])
def test_security_headers_are_there(client, path):
    r = client.get(path)
    assert "content-security-policy" in {k.lower() for k in r.headers}
