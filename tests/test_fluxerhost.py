"""The FluxerHost partnership: a pop-up after a download, the /fluxerhost page, a footer link and a few lines in the docs
and the changelog, all behind one switch.

``SHOW_PARTNERSHIP_TEXT`` is off unless the person who runs the site turns it on. That matters because this project is
open source: someone who copies it and pulls our updates must not suddenly get another service's pop-up. So the
switch is checked from both sides: with it off the site says nothing at all about the partnership (and the page is
a plain "page not found"), and with it on every piece shows up and says what it was asked to say.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

import pytest

from scratch_fluxer import changelog, config

ROOT = Path(__file__).resolve().parent.parent
CSS = (ROOT / "public" / "static" / "css" / "fluxerhost.css").read_text(encoding="utf-8")
POPUP_JS = (ROOT / "public" / "static" / "js" / "editor" / "fluxerhost.js").read_text(encoding="utf-8")
EGG_JS = (ROOT / "public" / "static" / "js" / "fluxerhost.js").read_text(encoding="utf-8")

HEADLINE = "Want to host your bot 24/7 hours?"
LINE = "FluxerHost gives free bot hosting, and you can host your own Fluxer bot."
NOTE = "Scratch For Fluxer uses FluxerHost too. :)"
BUTTON = "Try FluxerHost"
HOST = "https://fluxer.host"

#: FluxerHost's own colours.
PISTACHIO, NIGHTLY, WHITE, BLACK = "#71d87a", "#062111", "#ffffff", "#000000"

ASTRO = "astromahdi"


@pytest.fixture
def on(monkeypatch):
    """The site as the official one runs it: the partnership is shown."""
    monkeypatch.setenv("SHOW_PARTNERSHIP_TEXT", "true")
    config.reset_settings_cache()


def person(make_user, client, username: str, fluxer_id: str = "900000000000777"):
    _, _, cookies = make_user(fluxer_id=fluxer_id, username=username, global_name=username.title())
    client.cookies.update(cookies)
    return client


def tags(text: str, name: str) -> list[str]:
    return re.findall(rf"<{name}\b[^>]*>", text)


# ================================================================================================== the switch
class TestTheSwitch:
    def test_it_is_off_unless_it_is_turned_on(self, settings):
        assert settings.show_partnership_text is False

    @pytest.mark.parametrize(
        ("value", "shown"),
        [
            ("true", True),
            ("TRUE", True),
            ("True", True),
            ("1", True),
            ("yes", True),
            ("on", True),
            (" true ", True),
            ("false", False),
            ("0", False),
            ("no", False),
            ("off", False),
            ("", False),
            ("   ", False),
            ("maybe", False),
            ("ture", False),
        ],
    )
    def test_how_the_setting_is_read(self, monkeypatch, value, shown):
        monkeypatch.setenv("SHOW_PARTNERSHIP_TEXT", value)
        config.reset_settings_cache()
        assert config.get_settings().show_partnership_text is shown

    def test_a_blank_or_mistyped_line_never_stops_the_site_from_starting(self, monkeypatch, client):
        # Copying env.example and leaving the value empty, or a typo, is not worth a site that won't start.
        for value in ("", "tru"):
            monkeypatch.setenv("SHOW_PARTNERSHIP_TEXT", value)
            config.reset_settings_cache()
            assert client.get("/").status_code == 200
            assert client.get("/fluxerhost").status_code == 404

    def test_the_example_settings_and_the_readme_say_it_is_off(self):
        example = (ROOT / "env.example").read_text(encoding="utf-8")
        assert re.search(r"(?m)^SHOW_PARTNERSHIP_TEXT=false\b", example)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        row = next(line for line in readme.splitlines() if "SHOW_PARTNERSHIP_TEXT" in line)
        assert "`false`" in row and "/fluxerhost" in row


# ================================================================================================== switched off
class TestWhenItIsOff:
    def test_the_page_is_not_there_and_answers_like_any_other_missing_page(self, client):
        mine = client.get("/fluxerhost")
        other = client.get("/there-is-nothing-here")
        assert mine.status_code == other.status_code == 404
        assert mine.text == other.text
        assert "Page not found" in mine.text and "That page doesn't exist." in html.unescape(mine.text)
        assert mine.headers["content-type"] == other.headers["content-type"]

    @pytest.mark.parametrize("path", ["/fluxerhost/", "/fluxerhost?x=1", "/FluxerHost", "/fluxerhost.html"])
    def test_no_other_spelling_of_it_works_either(self, client, path):
        assert client.get(path, follow_redirects=True).status_code == 404

    def test_it_is_a_missing_page_for_a_person_who_is_logged_in_too(self, me):
        r = me.get("/fluxerhost")
        assert r.status_code == 404 and "Page not found" in r.text

    def test_it_is_a_missing_page_even_for_astromahdi(self, client, make_user):
        person(make_user, client, ASTRO)
        assert client.get("/fluxerhost").status_code == 404

    def test_only_get_ever_asked_for_it(self, client):
        assert client.post("/fluxerhost").status_code in (404, 405)

    @pytest.mark.parametrize("path", ["/", "/docs", "/changelog", "/privacy", "/login"])
    def test_no_public_page_mentions_it(self, client, path):
        page = client.get(path).text.lower()
        for word in ("fluxerhost", "fluxer.host", ASTRO, "fh-egg", "partnership"):
            assert word not in page, (path, word)

    def test_the_editor_has_none_of_it(self, me, new_bot):
        page = me.get(f"/bots/{new_bot()}/edit").text
        lowered = page.lower()
        assert "data-partnership" not in page
        for word in ("fluxerhost", "fluxer.host", ASTRO, "fh-egg"):
            assert word not in lowered, word
        assert "js/editor/saved.js" in page  # the rest of the editor is all there

    def test_the_bots_page_does_not_greet_astromahdi(self, client, make_user):
        person(make_user, client, ASTRO)
        page = client.get("/bots").text.lower()
        assert "fh-egg" not in page and "fluxerhost" not in page

    def test_the_changelog_leaves_out_what_is_about_the_partnership(self, client):
        page = client.get("/changelog").text
        assert changelog.entries()[0]["title"] in page
        assert "FluxerHost" not in page
        assert "/fluxerhost" not in page


# ================================================================================================== switched on
class TestWhenItIsOn:
    def test_the_page_is_public(self, on, client):
        r = client.get("/fluxerhost")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
        assert "<title>FluxerHost - Scratch For Fluxer</title>" in r.text

    def test_it_works_for_a_person_who_is_logged_in(self, on, me):
        assert me.get("/fluxerhost").status_code == 200

    def test_it_says_what_it_was_asked_to_say(self, on, client):
        page = client.get("/fluxerhost").text
        assert BUTTON in page
        assert NOTE in page
        assert "FluxerHost gives free bot hosting" in page
        heading = re.sub(r"<[^>]+>", "", page.split("<h1>")[1].split("</h1>")[0])
        assert heading == "Keep your bot online with FluxerHost"

    def test_it_explains_how_run_works_and_how_to_host_your_own(self, on, client):
        page = client.get("/fluxerhost").text
        assert 'id="how"' in page and 'id="host-your-own"' in page
        assert page.count('class="fh-step') == 4 and 'class="fh-step is-host"' in page
        for word in ("runner", "signed", "FLUXER_TOKEN", "main.py", "requirements.txt", "saved_variables.json"):
            assert word in page, word
        # FluxerHost deploys from a repository after you apply, so the page must not say you upload files there.
        assert "Bot Hosting" in page and "repository" in page
        assert "Upload the files" not in page

    def test_every_link_to_fluxerhost_opens_safely_in_a_new_tab(self, on, client):
        page = client.get("/fluxerhost").text
        links = [tag for tag in tags(page, "a") if f'href="{HOST}"' in tag]
        assert len(links) >= 3
        for tag in links:
            assert 'target="_blank"' in tag and "noopener" in tag and "noreferrer" in tag, tag

    def test_the_name_is_written_as_text_and_not_drawn(self, on, client):
        page = client.get("/fluxerhost").text
        assert '<span class="fh-mark">Fluxer<span class="fh-mark-host">Host</span></span>' in page
        assert "<img" not in page.split('<div class="fh"')[1].split("</main>")[0]

    def test_it_uses_its_own_files_and_nothing_inline(self, on, client):
        page = client.get("/fluxerhost").text
        assert "/static/css/fluxerhost.css" in page and "/static/js/fluxerhost.js" in page
        for tag in tags(page, "script"):
            assert "src=" in tag, tag
        assert "onclick" not in page.lower() and "javascript:" not in page.lower()

    def test_it_has_a_title_a_description_and_link_previews(self, on, client):
        page = client.get("/fluxerhost").text
        assert '<link rel="canonical" href="http://testserver/fluxerhost">' in page
        assert 'property="og:title" content="FluxerHost - Scratch For Fluxer"' in page
        assert re.search(r'<meta name="description" content="FluxerHost gives free bot hosting', page)
        assert 'content="noindex' not in page  # it is a public page

    def test_the_footer_of_every_page_links_to_it(self, on, client):
        for path in ("/", "/docs", "/changelog", "/privacy"):
            assert '<a href="/fluxerhost">FluxerHost</a>' in client.get(path).text, path

    def test_the_guide_points_to_it(self, on, client):
        docs = client.get("/docs").text
        assert docs.count('href="/fluxerhost"') >= 3  # the footer and two places in the guide
        assert "Free hosting on FluxerHost." in docs

    def test_the_changelog_tells_about_it(self, on, client):
        page = client.get("/changelog").text
        assert "/fluxerhost" in page and "24/7 on FluxerHost" in page

    def test_the_editor_loads_the_pop_up_and_says_so(self, on, me, new_bot):
        page = me.get(f"/bots/{new_bot()}/edit").text
        assert 'data-partnership="yes"' in page
        assert "/static/css/fluxerhost.css" in page and "/static/js/editor/fluxerhost.js" in page
        assert (
            page.index("js/editor/dialogs.js") < page.index("js/editor/fluxerhost.js") < page.index("js/editor/main.js")
        )
        assert 'id="get-py"' in page and 'id="get-zip"' in page  # the downloads it listens to

    def test_the_other_pages_load_no_partnership_files(self, on, client):
        for path in ("/", "/docs", "/privacy"):
            page = client.get(path).text
            assert "fluxerhost.css" not in page and "fluxerhost.js" not in page, path


class TestTheAstronaut:
    def test_he_waits_on_the_page_for_everybody(self, on, client):
        page = client.get("/fluxerhost").text
        anchor = tags(page, "div")
        egg = next(tag for tag in anchor if 'id="fh-egg"' in tag)
        assert "data-greet" not in egg and "astronaut.svg" in egg and "hidden" in egg

    @pytest.mark.parametrize(
        ("username", "greeted"),
        [
            ("astromahdi", True),
            ("AstroMahdi", True),
            ("ASTROMAHDI", True),
            ("astromahdi2", False),
            ("notastromahdi", False),
            ("astro", False),
            ("agamy", False),
        ],
    )
    def test_only_astromahdi_is_greeted(self, on, client, make_user, username, greeted):
        person(make_user, client, username)
        egg = next(tag for tag in tags(client.get("/fluxerhost").text, "div") if 'id="fh-egg"' in tag)
        assert ('data-greet="owner"' in egg) is greeted

    def test_he_is_also_there_when_astromahdi_opens_his_bots(self, on, client, make_user):
        person(make_user, client, ASTRO)
        page = client.get("/bots").text
        assert 'id="fh-egg"' in page and 'data-greet="owner"' in page
        assert "/static/js/fluxerhost.js" in page and "/static/css/fluxerhost.css" in page

    def test_he_is_not_there_when_somebody_else_opens_their_bots(self, on, client, make_user):
        person(make_user, client, "agamy")
        page = client.get("/bots").text
        assert "fh-egg" not in page and "fluxerhost.js" not in page and "fluxerhost.css" not in page

    def test_the_greeting_is_not_something_a_visitor_can_ask_for(self, on, client):
        # There is no way to put "owner" on the page from the address or a header.
        egg = next(
            tag
            for tag in tags(client.get("/fluxerhost?greet=owner", headers={"X-Greet": "owner"}).text, "div")
            if 'id="fh-egg"' in tag
        )
        assert "data-greet" not in egg

    def test_his_picture_is_ours_and_is_the_only_one_in_the_folder(self):
        folder = ROOT / "public" / "static" / "img" / "fluxerhost"
        assert sorted(path.name for path in folder.iterdir()) == ["astronaut.svg"]
        svg = (folder / "astronaut.svg").read_text(encoding="utf-8")
        assert svg.startswith("<svg") and "<script" not in svg and "href=" not in svg.lower()


# ================================================================================================== what it says
class TestTheWords:
    def test_the_pop_up_says_exactly_what_it_was_asked_to_say(self):
        for words in (HEADLINE, LINE, NOTE, BUTTON, HOST):
            assert words in POPUP_JS, words

    def test_the_pop_up_goes_to_fluxerhost_and_to_nowhere_else(self):
        addresses = set(re.findall(r"https?://[^\s\"')]+", re.sub(r"/\*.*?\*/", "", POPUP_JS, flags=re.S)))
        assert addresses == {HOST}
        assert "/fluxerhost" in POPUP_JS  # "How does it work?" is the page here

    def test_the_astronaut_talks_to_nobody(self):
        code = re.sub(r"/\*.*?\*/", "", EGG_JS, flags=re.S)
        assert not re.search(r"https?://|fetch\(|XMLHttpRequest|sendBeacon|WebSocket", code)

    def test_the_astronaut_knows_whose_he_is(self):
        assert f'var NAME = "{ASTRO}"' in EGG_JS
        assert "reduce" in EGG_JS and "prefers-reduced-motion" in EGG_JS

    def test_the_pop_up_never_takes_the_focus_to_a_link(self):
        # The close button is the one that gets the focus, so a key still held down from the download can't follow a link.
        focus = POPUP_JS.split('"data-autofocus": true')[0]
        assert focus.rstrip().endswith('"aria-label": TEXT.close,')
        assert POPUP_JS.count('"data-autofocus"') == 1

    def test_it_can_be_switched_off_for_good_and_is_shown_once_per_visit(self):
        assert 'E.store.set(STORE_KEY, "off")' in POPUP_JS
        assert "shownThisVisit" in POPUP_JS


# ================================================================================================== how it looks
def luminance(hex_colour: str) -> float:
    def channel(value: int) -> float:
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hex_colour[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def mix(first: str, share: float, second: str) -> str:
    """Like CSS ``color-mix(in srgb, first share%, second)``."""
    a = [int(first[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(second[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x * share + y * (1 - share)):02x}" for x, y in zip(a, b, strict=True))


class TestTheColours:
    def test_the_four_colours_are_FluxerHosts_own(self):
        values = dict(re.findall(r"--fh-([a-z]+):\s*(#[0-9a-fA-F]{6})\s*;", CSS))
        assert {name: value.lower() for name, value in values.items()} == {
            "pistachio": PISTACHIO,
            "nightly": NIGHTLY,
            "white": WHITE,
            "black": BLACK,
        }

    def test_nothing_else_is_painted_in_another_colour(self):
        body = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
        found = {value.lower() for value in re.findall(r"#[0-9a-fA-F]{3,8}\b", body)}
        found = {"#000000" if value == "#000" else value for value in found}
        assert found <= {PISTACHIO, NIGHTLY, WHITE, BLACK}, found

    @pytest.mark.parametrize(
        ("text", "background", "least"),
        [
            (WHITE, NIGHTLY, 7),  # headings and the pop-up's headline
            (PISTACHIO, NIGHTLY, 7),  # the note, the links and the name
            (NIGHTLY, PISTACHIO, 7),  # the button
            (WHITE, BLACK, 7),  # code boxes
            (PISTACHIO, BLACK, 7),
        ],
    )
    def test_the_pairs_are_easy_to_read(self, text, background, least):
        assert contrast(text, background) >= least

    def test_the_softer_text_is_still_readable(self):
        soft = mix(WHITE, 0.82, NIGHTLY)  # --fh-soft
        assert "color-mix(in srgb, var(--fh-white) 82%, var(--fh-nightly))" in CSS
        assert contrast(soft, NIGHTLY) >= 7
        on_card = mix(WHITE, 0.04, NIGHTLY)  # a card sits on the page a touch lighter
        assert contrast(soft, on_card) >= 7

    def test_the_pop_up_and_the_page_respect_reduced_motion(self):
        # Every animation sits inside a "no preference" query, so with reduced motion nothing moves.
        outside = re.sub(r"@media \(prefers-reduced-motion: no-preference\) \{.*?\n\}\n", "", CSS, flags=re.S)
        assert "animation:" not in outside.replace("@keyframes", "")
        assert CSS.count("prefers-reduced-motion: no-preference") >= 2


# ================================================================================================== the files
class TestTheFiles:
    @pytest.mark.parametrize(
        ("path", "kind"),
        [
            ("/static/css/fluxerhost.css", "text/css"),
            ("/static/js/fluxerhost.js", "javascript"),
            ("/static/js/editor/fluxerhost.js", "javascript"),
            ("/static/img/fluxerhost/astronaut.svg", "image/svg+xml"),
        ],
    )
    def test_they_are_served(self, client, path, kind):
        r = client.get(path)
        assert r.status_code == 200 and kind in r.headers["content-type"]

    def test_the_page_is_not_listed_where_a_site_without_it_would_list_it(self, client):
        spec = client.get("/openapi.json")
        assert "/fluxerhost" not in spec.text


# ================================================================================================== the changelog lines
class TestTheChangelogLines:
    def test_a_line_about_the_partnership_only_shows_where_the_partnership_does(self):
        # The newest entry is not always the one with a partnership line, so check the newest one that has it.
        plain = {entry["date"]: entry["changes"] for entry in changelog.entries()}
        with_it = next(e for e in changelog.entries(partnership=True) if len(e["changes"]) > len(plain[e["date"]]))
        without = plain[with_it["date"]]
        assert len(with_it["changes"]) == len(without) + 1
        extra = [c["text"] for c in with_it["changes"] if c not in without]
        assert len(extra) == 1 and "FluxerHost" in extra[0]
        blob = " ".join(c["text"] for c in without)
        assert "FluxerHost" not in blob and "partnership" not in blob.lower()

    def test_the_title_and_the_summary_never_name_it(self):
        newest = changelog.entries()[0]
        assert "fluxerhost" not in (newest["title"] + newest["summary"]).lower()

    def test_an_entry_that_is_only_about_it_is_left_out_with_its_lines(self, monkeypatch):
        monkeypatch.setattr(
            changelog,
            "ENTRIES",
            [
                {"date": "2026-12-05", "title": "Only", "summary": "s", "changes": [("new", "Host", "partnership")]},
                {"date": "2026-12-01", "title": "Other", "summary": "s", "changes": [("new", "Thing")]},
            ],
        )
        assert [e["title"] for e in changelog.entries()] == ["Other"]
        assert changelog.entries()[0]["latest"] is True  # the newest one that is shown is the latest
        assert [e["title"] for e in changelog.entries(partnership=True)] == ["Only", "Other"]
        assert [g["day"] for g in changelog.by_date()] == ["2026-12-01"]

    def test_a_change_may_have_two_parts_or_three(self, monkeypatch):
        monkeypatch.setattr(
            changelog,
            "ENTRIES",
            [
                {
                    "date": "2026-12-05",
                    "title": "T",
                    "summary": "s",
                    "changes": [("new", "A"), ("fixed", "B", "partnership")],
                }
            ],
        )
        assert [c["text"] for c in changelog.entries()[0]["changes"]] == ["A"]
        assert [c["text"] for c in changelog.entries(partnership=True)[0]["changes"]] == ["A", "B"]


# ================================================================================================== the old address
class TestTheOldAddressIsGone:
    """Fluxer has a new address (fluxer.com). Nothing in the project should still point at, or talk about, the old one."""

    OLD = re.compile(r"fluxer\.app(?![a-z])", re.I)  # the old address; "fluxer.apps" is something else
    SKIP = {"node_modules", ".venv", "vendor", "__pycache__", ".git", ".pytest_cache", "dist", "build"}
    SUFFIXES = {
        ".py",
        ".html",
        ".js",
        ".css",
        ".md",
        ".txt",
        ".json",
        ".toml",
        ".yml",
        ".yaml",
        ".example",
        ".cfg",
        ".svg",
    }

    def files(self):
        for path in ROOT.rglob("*"):
            if not path.is_file() or self.SKIP & set(path.relative_to(ROOT).parts):
                continue
            if path.suffix in self.SUFFIXES or path.name in {"Dockerfile", ".env.example", "env.example"}:
                yield path

    def test_no_file_mentions_the_old_address(self):
        found = []
        for path in self.files():
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for number, line in enumerate(text.splitlines(), 1):
                if self.OLD.search(line):
                    found.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()[:100]}")
        assert not found, "\n".join(found)

    def test_the_defaults_are_the_new_address(self, settings):
        # Fluxer's docs put every path under /v1 below the api_public address from /.well-known/fluxer
        # (https://fluxer.com/api), so https://fluxer.com/api/v1 is the base every call starts from.
        assert settings.fluxer_api_url == "https://fluxer.com/api/v1"
        assert settings.fluxer_web_url == "https://fluxer.com"
        for name in (
            "fluxer_oauth_authorize_url",
            "fluxer_oauth_token_url",
            "fluxer_oauth_userinfo_url",
            "fluxer_oauth_revoke_url",
        ):
            assert getattr(settings, name).startswith("https://fluxer.com/api/v1/oauth2/"), name

    def test_the_site_links_to_the_new_one(self, client):
        page = client.get("/").text
        assert "https://fluxer.com" in page and not self.OLD.search(page)
