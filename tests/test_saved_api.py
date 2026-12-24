"""What a bot remembers, on the site: the runner sends the values, the editor shows them and can forget them.

The runner is a fake here, as in ``test_runs_api.py``. ``test_runner_saved.py`` tests the real runner; the last test in
this file connects the two ends (the runner's sink, talking to this site).
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy import select
from test_runs_api import FakeRunner, run_url
from test_sharing import joined, person  # noqa: F401 - person is a fixture

from scratch_fluxer import config, saved, saved_store
from scratch_fluxer.db import _call_with_session
from scratch_fluxer.models import Bot, BotData
from scratch_fluxer.runner import service
from scratch_fluxer.runner.protocol import RunnerError, Unavailable, sign_headers
from scratch_fluxer.runner.saving import HttpSink

SECRET = "r" * 40
BIGGEST_BODY = saved.MAX_CHARS * 2 + 4096


def now_ms() -> int:
    return int(time.time() * 1000)


@pytest.fixture(autouse=True)
def runner_secret(monkeypatch):
    """The site and the runner share a secret (the real one comes from RUNNER_SECRET)."""
    monkeypatch.setenv("RUNNER_SECRET", SECRET)
    config.reset_settings_cache()


@pytest.fixture
def runner() -> FakeRunner:
    fake = FakeRunner()
    service.set_runner(fake)
    return fake


def where(bot_id: str) -> str:
    return f"/api/runner/saved/{bot_id}"


def send(client, bot_id, data=None, taken=None, *, secret=SECRET, sign_for=None, now=None, raw=None, headers=None):
    """What the runner does: a signed PUT with the values and the time they were read."""
    body = (
        raw
        if raw is not None
        else json.dumps({"taken": now_ms() if taken is None else taken, "data": data or {}}).encode()
    )
    signed = sign_headers(secret, "PUT", sign_for or where(bot_id), body, now=now) if secret else {}
    return client.put(
        where(bot_id), content=body, headers={"Content-Type": "application/json", **signed, **(headers or {})}
    )


def stored(bot_id: str):
    def _read(db):
        row = db.get(BotData, bot_id)
        return None if row is None else (json.loads(row.data), row.taken_ms)

    return _call_with_session(_read, (), {})


def values_of(person_, bot_id: str) -> dict:
    r = person_.get(f"/api/bots/{bot_id}/saved")
    assert r.status_code == 200, r.text
    return {item["name"]: item for item in r.json()["values"]}


# ================================================================================================= from the runner
class TestTheRunnerSendsValues:
    def test_what_the_runner_sends_is_kept_and_shown(self, me, new_bot):
        bot_id = new_bot()
        r = send(me, bot_id, {"coins": 5, "name": "Mo", "list": [1, "a"], "ok": True, "half": 1.5}, taken=1000)
        assert r.status_code == 200 and r.json() == {"ok": True, "result": "stored"}
        assert stored(bot_id) == ({"coins": 5, "name": "Mo", "list": [1, "a"], "ok": True, "half": 1.5}, 1000)
        shown = values_of(me, bot_id)
        assert shown["coins"]["kind"] == "number" and shown["coins"]["value"] == "5"
        assert shown["name"]["kind"] == "text" and shown["name"]["value"] == "Mo"
        assert shown["list"]["kind"] == "list" and shown["list"]["items"] == 2
        assert shown["ok"]["kind"] == "yes/no" and shown["ok"]["value"] == "true"

    def test_the_runner_needs_no_login_and_no_csrf_header(self, client, me, new_bot):
        bot_id = new_bot()
        client.cookies.clear()
        assert send(client, bot_id, {"coins": 1}).status_code == 200  # it is signed, which is what counts

    def test_newer_values_replace_older_ones(self, me, new_bot):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1}, taken=1000)
        r = send(me, bot_id, {"coins": 2, "gems": 1}, taken=2000)
        assert r.json()["result"] == "stored"
        assert stored(bot_id) == ({"coins": 2, "gems": 1}, 2000)

    def test_values_that_were_read_earlier_do_not_replace_newer_ones(self, me, new_bot):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 2}, taken=2000)
        r = send(me, bot_id, {"coins": 1}, taken=1000)
        assert r.status_code == 200 and r.json()["result"] == "stale"
        assert stored(bot_id) == ({"coins": 2}, 2000)

    def test_the_same_call_made_again_with_a_new_signature_is_fine(self, me, new_bot):
        bot_id = new_bot()
        assert send(me, bot_id, {"coins": 2}, taken=2000).json()["result"] == "stored"
        assert send(me, bot_id, {"coins": 2}, taken=2000).json()["result"] == "stored"  # a retry of the runner

    def test_values_for_a_bot_that_is_gone_are_not_kept(self, me, new_bot):
        bot_id = new_bot()
        assert me.delete(f"/api/bots/{bot_id}", headers=me.h).status_code == 200
        r = send(me, bot_id, {"coins": 1})
        assert r.status_code == 200 and r.json()["result"] == "gone"  # the runner has nothing more to do about it
        assert stored(bot_id) is None

    def test_a_bot_that_never_existed_is_the_same(self, me):
        assert send(me, "ab" * 16, {"coins": 1}).json()["result"] == "gone"

    def test_only_what_a_variable_can_hold_is_kept(self, me, new_bot):
        bot_id = new_bot()
        data = {
            "ok": 1,
            "object": {"a": 1},
            "bad name": 2,
            "1st": 3,
            "x" * (saved.MAX_NAME_CHARS + 1): 4,
            "nested": [[1, [2, [3, [4]]]], {"a": 1}, None],
            "__proto__": "fine, it is only text",
        }
        assert send(me, bot_id, data).status_code == 200
        kept, _taken = stored(bot_id)
        # A list may hold lists three deep (saved.MAX_DEPTH); what is deeper, an object or nothing at all is left out.
        assert kept == {"ok": 1, "nested": [[1, [2]]], "__proto__": "fine, it is only text"}

    def test_numbers_that_are_not_numbers_are_dropped(self, me, new_bot):
        bot_id = new_bot()
        body = b'{"taken": 5, "data": {"a": 1}}'
        assert send(me, bot_id, raw=body).status_code == 200
        assert stored(bot_id) == ({"a": 1}, 5)
        body = b'{"taken": 6, "data": {"a": NaN}}'  # NaN is not JSON: the whole call is refused
        assert send(me, bot_id, raw=body).status_code == 400
        assert stored(bot_id) == ({"a": 1}, 5)

    def test_no_values_at_all_is_a_valid_thing_to_keep(self, me, new_bot):
        bot_id = new_bot()
        assert send(me, bot_id, {}).json()["result"] == "stored"
        assert values_of(me, bot_id) == {}


class TestOnlyTheRunnerMayDoThat:
    def test_a_call_without_a_signature_is_refused(self, me, new_bot):
        bot_id = new_bot()
        r = send(me, bot_id, {"coins": 1}, secret=None)
        assert r.status_code == 401
        assert stored(bot_id) is None

    def test_a_call_signed_with_another_secret_is_refused(self, me, new_bot):
        bot_id = new_bot()
        assert send(me, bot_id, {"coins": 1}, secret="s" * 40).status_code == 401
        assert stored(bot_id) is None

    def test_the_login_of_the_owner_is_not_a_signature(self, me, new_bot):
        bot_id = new_bot()
        r = me.put(
            where(bot_id),
            json={"taken": now_ms(), "data": {"coins": 999}},
            headers=me.h,
        )
        assert r.status_code == 401 and stored(bot_id) is None

    def test_a_signature_for_another_bot_does_not_work(self, me, new_bot, fluxer):
        from fluxer_mock import TOKEN_2

        bot_id, other = new_bot(), new_bot(TOKEN_2)
        r = send(me, other, {"coins": 1}, sign_for=where(bot_id))
        assert r.status_code == 401 and stored(other) is None

    def test_a_signature_for_another_method_does_not_work(self, me, new_bot):
        bot_id = new_bot()
        body = json.dumps({"taken": now_ms(), "data": {"coins": 1}}).encode()
        headers = sign_headers(SECRET, "DELETE", where(bot_id), body)
        r = me.put(where(bot_id), content=body, headers={"Content-Type": "application/json", **headers})
        assert r.status_code == 401

    def test_a_call_that_was_changed_after_it_was_signed_is_refused(self, me, new_bot):
        bot_id = new_bot()
        signed = sign_headers(SECRET, "PUT", where(bot_id), json.dumps({"taken": 5, "data": {"coins": 1}}).encode())
        changed = json.dumps({"taken": 5, "data": {"coins": 1000000}}).encode()
        r = me.put(where(bot_id), content=changed, headers={"Content-Type": "application/json", **signed})
        assert r.status_code == 401 and stored(bot_id) is None

    def test_a_copy_of_a_call_is_refused(self, me, new_bot):
        bot_id = new_bot()
        body = json.dumps({"taken": 5, "data": {"coins": 1}}).encode()
        headers = {"Content-Type": "application/json", **sign_headers(SECRET, "PUT", where(bot_id), body)}
        assert me.put(where(bot_id), content=body, headers=headers).status_code == 200
        assert me.put(where(bot_id), content=body, headers=headers).status_code == 401  # somebody sent it again

    def test_an_old_call_is_refused(self, me, new_bot):
        bot_id = new_bot()
        r = send(me, bot_id, {"coins": 1}, now=time.time() - 3600)
        assert r.status_code == 401 and stored(bot_id) is None

    def test_the_door_is_closed_without_a_secret(self, me, new_bot, monkeypatch):
        bot_id = new_bot()
        monkeypatch.setenv("RUNNER_SECRET", "")
        config.reset_settings_cache()
        assert send(me, bot_id, {"coins": 1}, secret=SECRET).status_code == 404  # as if there were no such page
        monkeypatch.setenv("RUNNER_SECRET", "too short")
        config.reset_settings_cache()
        assert send(me, bot_id, {"coins": 1}, secret="too short").status_code == 404
        assert stored(bot_id) is None

    @pytest.mark.parametrize("bot_id", ["nope", "A" * 32, "../" + "a" * 29, "a" * 31, "a" * 33])
    def test_a_bot_id_that_cannot_be_one_is_not_found(self, me, bot_id):
        r = me.put(
            f"/api/runner/saved/{bot_id}",
            content=b"{}",
            headers={
                "Content-Type": "application/json",
                **sign_headers(SECRET, "PUT", f"/api/runner/saved/{bot_id}", b"{}"),
            },
        )
        assert r.status_code in (404, 405)

    def test_other_methods_are_not_there(self, me, new_bot):
        bot_id = new_bot()
        for method in ("get", "post", "delete", "patch"):
            r = getattr(me, method)(where(bot_id))
            assert r.status_code in (404, 405), method


class TestBadBodies:
    @pytest.mark.parametrize(
        "raw",
        [
            b"",
            b"not json",
            b"[]",
            b"5",
            b"null",
            b'"text"',
            b"{}",
            b'{"data": {}}',
            b'{"taken": 5}',
            b'{"taken": 5, "data": []}',
            b'{"taken": 5, "data": "x"}',
            b'{"taken": 5, "data": null}',
            b'{"taken": "5", "data": {}}',
            b'{"taken": 5.5, "data": {}}',
            b'{"taken": true, "data": {}}',
            b'{"taken": 0, "data": {}}',
            b'{"taken": -5, "data": {}}',
            b'{"taken": 99999999999999999999, "data": {}}',
        ],
    )
    def test_a_body_that_is_not_the_right_shape_is_refused(self, me, new_bot, raw):
        bot_id = new_bot()
        r = send(me, bot_id, raw=raw)
        assert r.status_code in (400, 422)
        assert stored(bot_id) is None

    def test_a_reading_time_far_in_the_future_is_refused(self, me, new_bot):
        bot_id = new_bot()
        # A clock that is wrong would keep every later (right) value from being kept.
        assert send(me, bot_id, {"coins": 1}, taken=now_ms() + 3_600_000).status_code == 422
        assert send(me, bot_id, {"coins": 1}, taken=now_ms() + 60_000).status_code == 200  # a little off is fine
        assert stored(bot_id)[0] == {"coins": 1}

    def test_too_many_variables_is_refused(self, me, new_bot):
        bot_id = new_bot()
        data = {f"v{i}": i for i in range(saved.MAX_VARIABLES + 1)}
        r = send(me, bot_id, data)
        assert r.status_code == 413 and str(saved.MAX_VARIABLES) in r.json()["detail"]
        assert stored(bot_id) is None

    def test_exactly_as_many_variables_as_allowed_is_fine(self, me, new_bot):
        bot_id = new_bot()
        data = {f"v{i}": i for i in range(saved.MAX_VARIABLES)}
        assert send(me, bot_id, data).status_code == 200
        assert len(stored(bot_id)[0]) == saved.MAX_VARIABLES

    def test_too_much_text_is_refused_and_says_the_limit(self, me, new_bot):
        bot_id = new_bot()
        r = send(me, bot_id, {"story": "x" * (saved.MAX_CHARS + 1)})
        assert r.status_code == 413 and f"{saved.MAX_CHARS:,}" in r.json()["detail"]
        assert stored(bot_id) is None

    def test_a_body_beyond_any_limit_is_not_even_read(self, me, new_bot):
        bot_id = new_bot()
        raw = b'{"taken": 5, "data": {"a": "' + b"x" * (BIGGEST_BODY + 10) + b'"}}'
        assert send(me, bot_id, raw=raw).status_code == 413
        assert stored(bot_id) is None

    def test_values_that_were_refused_leave_the_old_ones_alone(self, me, new_bot):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1}, taken=1000)
        assert send(me, bot_id, {"story": "x" * (saved.MAX_CHARS + 1)}, taken=2000).status_code == 413
        assert stored(bot_id) == ({"coins": 1}, 1000)

    def test_a_deeply_nested_body_is_an_error_not_a_crash(self, me, new_bot):
        bot_id = new_bot()
        raw = b'{"taken": 5, "data": {"a": ' + b"[" * 100000 + b"]" * 100000 + b"}}"
        assert send(me, bot_id, raw=raw).status_code in (400, 413, 422)


# ================================================================================================= in the editor
class TestLookingAtTheValues:
    def test_a_bot_that_remembers_nothing_shows_nothing(self, me, new_bot):
        bot_id = new_bot()
        r = me.get(f"/api/bots/{bot_id}/saved")
        assert r.status_code == 200
        assert r.json() == {"values": [], "updated_at": None, "limit": saved.MAX_CHARS}

    def test_it_says_when_they_were_kept(self, me, new_bot):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1})
        stamp = datetime.fromisoformat(me.get(f"/api/bots/{bot_id}/saved").json()["updated_at"])
        assert stamp.tzinfo is not None and abs((datetime.now(timezone.utc) - stamp).total_seconds()) < 60

    def test_long_values_are_shortened_for_the_page(self, me, new_bot):
        bot_id = new_bot()
        send(me, bot_id, {"story": "y" * 5000, "many": list(range(100))})
        shown = values_of(me, bot_id)
        assert len(shown["story"]["value"]) < 300 and shown["story"]["value"].endswith("…")
        assert shown["many"]["items"] == 100 and shown["many"]["value"].endswith(", …")
        assert len(json.dumps(shown)) < 2000  # the page never gets all of it

    def test_the_values_are_listed_in_the_same_order_every_time(self, me, new_bot):
        bot_id = new_bot()
        send(me, bot_id, {"b": 1, "a": 2, "c": 3})
        names = [item["name"] for item in me.get(f"/api/bots/{bot_id}/saved").json()["values"]]
        assert names == ["a", "b", "c"]

    def test_the_login_is_needed(self, client, me, new_bot):
        bot_id = new_bot()
        client.cookies.clear()
        assert client.get(f"/api/bots/{bot_id}/saved").status_code in (401, 403)

    def test_a_stranger_is_told_the_bot_does_not_exist(self, me, new_bot, stranger):
        bot_id = new_bot()
        send(me, bot_id, {"secret_score": 99})
        r = stranger.get(f"/api/bots/{bot_id}/saved")
        assert r.status_code == 404 and "secret_score" not in r.text
        assert (
            stranger.get(f"/api/bots/{'ab' * 16}/saved").status_code == 404
        )  # the same answer as for a bot that isn't there

    def test_a_bad_id_is_not_found(self, me):
        assert me.get("/api/bots/not-an-id/saved").status_code == 404

    @pytest.mark.parametrize(
        ("perms", "may"),
        [
            ((), False),
            (("edit",), False),
            (("export",), False),
            (("files",), True),
            (("run",), True),
            (("console",), True),
        ],
    )
    def test_a_member_may_look_if_they_may_see_the_files_or_the_console_or_run_it(
        self,
        me,
        new_bot,
        person,  # noqa: F811 - person is a fixture
        perms,
        may,
    ):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 7})
        friend = joined(me, person, bot_id, perms=perms)
        r = friend.get(f"/api/bots/{bot_id}/saved")
        assert r.status_code == (200 if may else 403)
        assert ("coins" in r.text) is may


class TestForgetting:
    def test_one_value_can_be_forgotten(self, me, new_bot):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1, "gems": 2, "name": "x"}, taken=1000)
        r = me.delete(f"/api/bots/{bot_id}/saved/coins", headers=me.h)
        assert r.status_code == 200 and r.json()["forgotten"] == 1
        assert [item["name"] for item in r.json()["values"]] == ["gems", "name"]  # the answer is the new list
        assert stored(bot_id)[0] == {"gems": 2, "name": "x"}

    def test_everything_can_be_forgotten(self, me, new_bot):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1, "gems": 2})
        r = me.delete(f"/api/bots/{bot_id}/saved", headers=me.h)
        assert r.status_code == 200 and r.json()["forgotten"] == 2 and r.json()["values"] == []
        assert stored(bot_id)[0] == {}
        assert values_of(me, bot_id) == {}

    def test_forgetting_what_is_not_there_says_so(self, me, new_bot):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1})
        assert me.delete(f"/api/bots/{bot_id}/saved/gems", headers=me.h).json()["forgotten"] == 0
        assert stored(bot_id)[0] == {"coins": 1}

    def test_a_bot_that_kept_nothing_has_nothing_to_forget(self, me, new_bot):
        bot_id = new_bot()
        r = me.delete(f"/api/bots/{bot_id}/saved", headers=me.h)
        assert r.status_code == 200 and r.json()["forgotten"] == 0 and r.json()["values"] == []
        assert stored(bot_id) is None  # asking to forget does not make a row

    @pytest.mark.parametrize("name", ["bad-name", "1abc", "a" * 81, "a%20b", "a.b", "a%2Fb", "%00", "caf%C3%A9"])
    def test_a_name_that_cannot_be_a_variable_is_refused(self, me, new_bot, name):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1})
        r = me.delete(f"/api/bots/{bot_id}/saved/{name}", headers=me.h)
        assert r.status_code in (404, 422)
        assert stored(bot_id)[0] == {"coins": 1}

    def test_it_needs_the_csrf_header(self, me, new_bot):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1})
        assert me.delete(f"/api/bots/{bot_id}/saved").status_code == 403
        assert me.delete(f"/api/bots/{bot_id}/saved/coins").status_code == 403
        assert me.delete(f"/api/bots/{bot_id}/saved", headers={"X-CSRF-Token": "wrong"}).status_code == 403
        assert stored(bot_id)[0] == {"coins": 1}

    def test_a_stranger_cannot_forget_anything(self, me, new_bot, stranger):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1})
        assert stranger.delete(f"/api/bots/{bot_id}/saved", headers=stranger.h).status_code == 404
        assert stranger.delete(f"/api/bots/{bot_id}/saved/coins", headers=stranger.h).status_code == 404
        assert stored(bot_id)[0] == {"coins": 1}

    @pytest.mark.parametrize(
        ("perms", "may"),
        [((), False), (("edit",), False), (("files",), False), (("console",), False), (("run",), True)],
    )
    def test_only_a_person_who_may_run_the_bot_may_forget(self, me, new_bot, person, perms, may):  # noqa: F811
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1})
        friend = joined(me, person, bot_id, perms=perms)
        r = friend.delete(f"/api/bots/{bot_id}/saved", headers=friend.h)
        assert r.status_code == (200 if may else 403)
        assert (stored(bot_id)[0] == {}) is may

    def test_a_late_call_cannot_bring_back_what_was_forgotten(self, me, new_bot):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1}, taken=now_ms() - 5000)
        me.delete(f"/api/bots/{bot_id}/saved", headers=me.h)
        # A run that read the old values a moment before sends them now: they are older than the forgetting.
        r = send(me, bot_id, {"coins": 1}, taken=now_ms() - 2000)
        assert r.json()["result"] == "stale"
        assert stored(bot_id)[0] == {}
        # What a bot remembers after that (read later than the forgetting) is kept as usual.
        assert send(me, bot_id, {"coins": 3}, taken=now_ms() + 1000).json()["result"] == "stored"
        assert stored(bot_id)[0] == {"coins": 3}


class TestForgettingWhileTheBotRuns:
    def test_it_is_refused_while_the_bot_runs(self, me, new_bot, runner):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1})
        assert me.post(run_url(bot_id), headers=me.h).status_code == 200
        assert runner.running
        for url in (f"/api/bots/{bot_id}/saved", f"/api/bots/{bot_id}/saved/coins"):
            r = me.delete(url, headers=me.h)
            assert r.status_code == 409 and "Stop the bot first" in r.json()["detail"]
        assert stored(bot_id)[0] == {"coins": 1}
        assert me.post(run_url(bot_id, "stop"), headers=me.h).status_code == 200
        assert me.delete(f"/api/bots/{bot_id}/saved", headers=me.h).json()["forgotten"] == 1

    @pytest.mark.parametrize("state", ["starting", "running", "stopping"])
    def test_every_state_in_which_the_bot_is_alive_counts(self, me, new_bot, runner, state, monkeypatch):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1})

        async def status(_bot_id, **_ignored):
            return runner.view(state)

        monkeypatch.setattr(runner, "status", status)
        assert me.delete(f"/api/bots/{bot_id}/saved", headers=me.h).status_code == 409

    @pytest.mark.parametrize("state", ["stopped", "crashed"])
    def test_a_bot_that_has_ended_may_be_forgotten(self, me, new_bot, runner, state, monkeypatch):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1})

        async def status(_bot_id, **_ignored):
            return runner.view(state)

        monkeypatch.setattr(runner, "status", status)
        assert me.delete(f"/api/bots/{bot_id}/saved", headers=me.h).status_code == 200

    def test_a_runner_that_cannot_be_reached_does_not_stand_in_the_way(self, me, new_bot, runner):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1})
        runner.fail_with = Unavailable("The runner is down.")
        assert me.delete(f"/api/bots/{bot_id}/saved", headers=me.h).status_code == 200

    def test_a_site_without_a_runner_can_forget(self, me, new_bot):
        bot_id = new_bot()  # the tests' own runner is off
        send(me, bot_id, {"coins": 1})
        assert me.delete(f"/api/bots/{bot_id}/saved", headers=me.h).status_code == 200

    def test_somebody_elses_bot_is_a_404_before_the_runner_is_asked(self, me, new_bot, stranger, runner):
        bot_id = new_bot()
        assert stranger.delete(f"/api/bots/{bot_id}/saved", headers=stranger.h).status_code == 404
        assert ("status", bot_id, 0, None) not in runner.calls

    def test_the_error_of_a_runner_is_a_runner_error(self):
        assert issubclass(Unavailable, RunnerError)


# ================================================================================================= starting a bot
class TestStartingARunCarriesTheValues:
    def test_the_runner_is_given_what_the_bot_remembers_and_where_to_send_it(self, me, new_bot, runner):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 9, "name": "Mo"}, taken=4242)
        assert me.post(run_url(bot_id), headers=me.h).status_code == 200
        (request,) = runner.requests
        assert json.loads(request.saved) == {"coins": 9, "name": "Mo"}
        assert request.saved == saved.dumps({"coins": 9, "name": "Mo"})
        assert request.saved_taken == 4242
        assert request.save_url == f"http://testserver{where(bot_id)}"

    def test_a_bot_that_remembers_nothing_is_given_nothing_but_the_address(self, me, new_bot, runner):
        bot_id = new_bot()
        me.post(run_url(bot_id), headers=me.h)
        (request,) = runner.requests
        assert request.saved is None and request.saved_taken == 0
        assert request.save_url == f"http://testserver{where(bot_id)}"

    def test_forgotten_values_are_not_given_but_their_time_is(self, me, new_bot, runner):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1}, taken=1000)
        me.delete(f"/api/bots/{bot_id}/saved", headers=me.h)
        me.post(run_url(bot_id), headers=me.h)
        (request,) = runner.requests
        assert request.saved is None and request.saved_taken >= now_ms() - 60_000  # newer than any run's old copy

    def test_restart_gives_them_too(self, me, new_bot, runner):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 9})
        me.post(run_url(bot_id, "restart"), headers=me.h)
        assert json.loads(runner.requests[0].saved) == {"coins": 9}

    def test_the_values_of_one_bot_never_go_to_another(self, me, new_bot, runner, fluxer):
        from fluxer_mock import TOKEN_2

        bot_id, other = new_bot(), new_bot(TOKEN_2)
        send(me, bot_id, {"coins": 9})
        me.post(run_url(other), headers=me.h)
        (request,) = runner.requests
        assert request.bot_id == other and request.saved is None
        assert request.save_url.endswith(other)

    def test_a_copy_that_cannot_be_read_is_given_as_nothing(self, me, new_bot, runner):
        bot_id = new_bot()

        def damage(db):
            db.add(BotData(bot_id=bot_id, data="{ this is not json", taken_ms=5))

        _call_with_session(damage, (), {})
        assert me.post(run_url(bot_id), headers=me.h).status_code == 200
        assert runner.requests[0].saved is None


# ================================================================================================= when things go
class TestWhenABotOrAccountGoes:
    def test_removing_the_bot_removes_what_it_remembered(self, me, new_bot):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1})
        assert stored(bot_id) is not None
        assert me.delete(f"/api/bots/{bot_id}", headers=me.h).status_code == 200
        assert stored(bot_id) is None

    def test_deleting_the_account_removes_it_too(self, me, new_bot):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1})
        assert me.request("DELETE", "/api/me", json={"confirm": "agamy"}, headers=me.h).status_code == 200
        assert stored(bot_id) is None
        rows = _call_with_session(lambda db: db.execute(select(BotData)).scalars().all(), (), {})
        assert rows == []

    def test_a_new_bot_with_the_same_token_starts_with_nothing(self, me, new_bot, fluxer):
        first = new_bot()
        send(me, first, {"coins": 1})
        me.delete(f"/api/bots/{first}", headers=me.h)
        second = new_bot()
        assert second != first and values_of(me, second) == {}

    def test_the_bot_row_does_not_hold_the_values(self, me, new_bot):
        bot_id = new_bot()
        send(me, bot_id, {"coins": 1})
        bot_columns = _call_with_session(lambda db: [c.name for c in Bot.__table__.columns], (), {})
        assert "data" not in bot_columns  # a bot is listed and copied without its values


class TestTheStore:
    """The database functions, without the web in between."""

    def run(self, fn, *args):
        return _call_with_session(fn, args, {})

    def test_two_first_copies_at_once_end_with_the_newer_one(self, me, new_bot):
        bot_id = new_bot()
        assert self.run(saved_store.keep, bot_id, {"a": 1}, 10) == "stored"
        assert self.run(saved_store.keep, bot_id, {"a": 2}, 5) == "stale"
        assert self.run(saved_store.keep, bot_id, {"a": 3}, 10) == "stored"
        assert self.run(saved_store.read, bot_id) == {"a": 3}

    def test_a_copy_that_cannot_be_read_is_read_as_nothing_and_replaced_by_the_next(self, me, new_bot):
        bot_id = new_bot()
        self.run(lambda db: db.add(BotData(bot_id=bot_id, data="[1, 2", taken_ms=5)))
        assert self.run(saved_store.read, bot_id) == {}
        assert self.run(saved_store.read_for_start, bot_id) == (None, 5)
        assert self.run(saved_store.forget, bot_id, None) == 0
        assert (
            self.run(saved_store.keep, bot_id, {"a": 1}, now_ms() + 1000) == "stored"
        )  # forgetting moved the clock on
        assert self.run(saved_store.read, bot_id) == {"a": 1}

    def test_forgetting_keeps_the_time_moving_forward(self, me, new_bot):
        bot_id = new_bot()
        far = now_ms() + 120_000  # a clock that is ahead: the forgetting must not take the time backwards
        self.run(saved_store.keep, bot_id, {"a": 1}, far)
        self.run(saved_store.forget, bot_id, None)
        assert stored(bot_id)[1] == far

    def test_forgetting_some_names_ignores_the_ones_that_are_not_there(self, me, new_bot):
        bot_id = new_bot()
        self.run(saved_store.keep, bot_id, {"a": 1, "b": 2, "c": 3}, 10)
        assert self.run(saved_store.forget, bot_id, ["a", "zzz", "c"]) == 2
        assert self.run(saved_store.read, bot_id) == {"b": 2}

    def test_read_text_is_the_text_the_runner_puts_in_the_file(self, me, new_bot):
        bot_id = new_bot()
        assert self.run(saved_store.read_text, bot_id) is None
        self.run(saved_store.keep, bot_id, {"b": 1, "a": [1]}, 10)
        assert self.run(saved_store.read_text, bot_id) == '{"a":[1],"b":1}'
        self.run(saved_store.forget, bot_id, None)
        assert self.run(saved_store.read_text, bot_id) is None  # nothing left is no file


# ================================================================================================= both ends together
class TestTheRunnersSinkTalkingToTheSite:
    """``HttpSink`` is the runner's side of the call. Here it talks to this site's real endpoint."""

    @pytest.fixture
    def sink(self, app, client):
        made = HttpSink(SECRET, transport=httpx.ASGITransport(app=app))
        yield made

    async def test_what_the_sink_sends_is_what_the_site_keeps(self, sink, me, new_bot):
        bot_id = new_bot()
        url = f"http://testserver{where(bot_id)}"
        assert await sink.push(bot_id, url, {"coins": 12, "tags": ["a", "b"], "on": False}, now_ms()) is True
        assert stored(bot_id)[0] == {"coins": 12, "tags": ["a", "b"], "on": False}
        await sink.close()

    async def test_the_site_refuses_a_sink_with_another_secret(self, app, me, new_bot, caplog):
        bot_id = new_bot()
        wrong = HttpSink("w" * 40, transport=httpx.ASGITransport(app=app))
        url = f"http://testserver{where(bot_id)}"
        with caplog.at_level(logging.ERROR, logger="scratch_fluxer.runner"):
            assert await wrong.push(bot_id, url, {"coins": 1}, now_ms()) is False
            assert await wrong.push(bot_id, url, {"coins": 2}, now_ms()) is False
        assert stored(bot_id) is None
        said = [r.getMessage() for r in caplog.records if "RUNNER_SECRET" in r.getMessage()]
        assert len(said) == 1  # said once, not once for every call
        await wrong.close()

    async def test_an_old_value_is_taken_as_done_so_it_is_not_sent_again_and_again(self, sink, me, new_bot):
        bot_id = new_bot()
        url = f"http://testserver{where(bot_id)}"
        assert await sink.push(bot_id, url, {"coins": 2}, 2000) is True
        assert await sink.push(bot_id, url, {"coins": 1}, 1000) is True  # the site says stale: nothing more to do
        assert stored(bot_id) == ({"coins": 2}, 2000)

    async def test_a_bot_that_is_gone_is_done_too(self, sink, me, new_bot):
        bot_id = new_bot()
        me.delete(f"/api/bots/{bot_id}", headers=me.h)
        assert await sink.push(bot_id, f"http://testserver{where(bot_id)}", {"coins": 1}, now_ms()) is True

    async def test_no_address_means_nowhere_to_send_it(self, sink, caplog):
        with caplog.at_level(logging.WARNING, logger="scratch_fluxer.runner"):
            assert await sink.push("a" * 32, None, {"coins": 1}, 5) is True
            assert await sink.push("a" * 32, None, {"coins": 1}, 6) is True
        assert len([r for r in caplog.records if "did not say where" in r.getMessage()]) == 1

    async def test_a_site_that_cannot_be_reached_is_tried_again_later(self, caplog):
        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("no route to host", request=request)

        down = HttpSink(SECRET, transport=httpx.MockTransport(refuse))
        with caplog.at_level(logging.WARNING, logger="scratch_fluxer.runner"):
            assert (
                await down.push("a" * 32, "https://scratch.example/api/runner/saved/" + "a" * 32, {"x": 1}, 5) is False
            )
            assert (
                await down.push("a" * 32, "https://scratch.example/api/runner/saved/" + "a" * 32, {"x": 1}, 5) is False
            )
        assert len([r for r in caplog.records if "Could not send" in r.getMessage()]) == 1
        await down.close()

    @pytest.mark.parametrize("status", [400, 404, 413, 422, 429, 500, 502, 503])
    async def test_an_answer_that_is_not_a_yes_is_a_no(self, status):
        seen = []

        def answer(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(status)

        sink = HttpSink(SECRET, transport=httpx.MockTransport(answer))
        assert await sink.push("a" * 32, "https://scratch.example/api/runner/saved/" + "a" * 32, {"x": 1}, 5) is False
        assert len(seen) == 1
        await sink.close()

    async def test_what_is_sent_is_signed_and_goes_nowhere_else(self):
        seen = []

        def answer(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            if request.url.path != "/elsewhere":
                return httpx.Response(302, headers={"Location": "https://evil.example/elsewhere"})
            return httpx.Response(200)

        sink = HttpSink(SECRET, transport=httpx.MockTransport(answer))
        url = "https://scratch.example/api/runner/saved/" + "a" * 32
        assert await sink.push("a" * 32, url, {"x": 1}, 5) is False  # a redirect is not followed, so it is not a yes
        assert len(seen) == 1
        request = seen[0]
        assert request.method == "PUT" and request.url.host == "scratch.example"
        assert json.loads(request.content) == {"taken": 5, "data": {"x": 1}}
        for header in ("x-sff-signature", "x-sff-timestamp", "x-sff-nonce"):
            assert request.headers[header]
        await sink.close()

    async def test_the_log_never_holds_what_a_bot_remembers(self, caplog):
        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("slow", request=request)

        sink = HttpSink(SECRET, transport=httpx.MockTransport(refuse))
        with caplog.at_level(logging.DEBUG):
            await sink.push(
                "a" * 32, "https://scratch.example/api/runner/saved/" + "a" * 32, {"password": "hunter2"}, 5
            )
        assert "hunter2" not in caplog.text
        await sink.close()
