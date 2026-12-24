"""What a bot remembers, on the runner: put in the bot's folder before it starts, read back while it runs and when it
stops, and sent on to the site.

The bots here are plain scripts (the manager is given a code check that lets them through) that write the file the way
generated code does; ``test_saved_variables.py`` tests the real generated code, and ``test_runner_e2e.py`` both together.
"""

from __future__ import annotations

import asyncio
import os
import signal
import time
from pathlib import Path

import pytest
from test_runner_manager import bot_id, finished, request, script, texts, until

from scratch_fluxer import saved
from scratch_fluxer.config import Settings
from scratch_fluxer.runner import manager as manager_module
from scratch_fluxer.runner import sandbox
from scratch_fluxer.runner.manager import RunnerManager

URL = f"https://scratch.example/api/runner/saved/{bot_id(1)}"
WRITES_NINE = script("""
    from pathlib import Path
    (Path(__file__).parent / "saved_variables.json").write_text('{"coins": 9}')
""")
SHOWS_ITS_FILE = script("""
    from pathlib import Path
    path = Path(__file__).parent / "saved_variables.json"
    print(path.read_text() if path.exists() else "no file")
""")
SLEEPS = script("""
    import time
    print("up", flush=True)
    time.sleep(60)
""")
WRITES_THREE_AND_WAITS = script("""
    import time
    from pathlib import Path
    (Path(__file__).parent / "saved_variables.json").write_text('{"coins": 3}')
    print("written", flush=True)
    time.sleep(60)
""")


class FakeSink:
    """Stands in for the site: writes down what it is sent."""

    def __init__(self) -> None:
        self.pushes: list[tuple[str, str | None, dict, int]] = []
        self.fail = False
        self.closed = False

    async def push(self, bot: str, url: str | None, values: dict, taken_ms: int) -> bool:
        self.pushes.append((bot, url, values, taken_ms))
        return not self.fail

    async def close(self) -> None:
        self.closed = True


def asking(code: str, n: int = 1, *, saved_text: str | None = None, taken: int = 0, url: str | None = URL):
    made = request(code, n)
    made.saved, made.saved_taken, made.save_url = saved_text, taken, url
    return made


@pytest.fixture
def sink() -> FakeSink:
    return FakeSink()


@pytest.fixture
async def manager(tmp_path, sink):
    settings = Settings(_env_file=None, runner_mode="local", runner_max_concurrent=3, runner_max_per_user=2)
    made = RunnerManager(settings, check=lambda code: None, base=tmp_path / "runs", saved_sink=sink)
    yield made
    await made.shutdown()


async def sent(sink: FakeSink, count: int = 1, seconds: float = 20.0) -> None:
    end = time.monotonic() + seconds
    while len(sink.pushes) < count:
        if time.monotonic() > end:
            raise AssertionError(f"the site was sent {len(sink.pushes)} times, not {count}")
        await asyncio.sleep(0.05)


# --------------------------------------------------------------------------------------------- the first run
class TestWhatTheBotStartsWith:
    async def test_the_values_it_remembered_are_in_its_folder(self, manager):
        await manager.start(asking(SHOWS_ITS_FILE, saved_text='{"coins": 7, "tags": ["a"]}'))
        assert texts(await finished(manager), "info", "print") == ['{"coins":7,"tags":["a"]}']

    async def test_a_bot_that_remembered_nothing_has_no_file(self, manager):
        await manager.start(asking(SHOWS_ITS_FILE))
        assert texts(await finished(manager), "info", "print") == ["no file"]
        await manager.start(asking(SHOWS_ITS_FILE, saved_text="{}"))
        assert texts(await finished(manager), "info", "print") == ["no file"]

    async def test_only_clean_values_are_put_in_the_folder(self, manager):
        await manager.start(asking(SHOWS_ITS_FILE, saved_text='{"ok": 1, "obj": {"a": 1}, "bad name": 2}'))
        assert texts(await finished(manager), "info", "print") == ['{"ok":1}']

    async def test_values_that_cannot_be_read_are_left_out_and_the_bot_still_starts(self, manager):
        await manager.start(asking(SHOWS_ITS_FILE, saved_text="not json at all"))
        snap = await finished(manager)
        assert texts(snap, "info", "print") == ["no file"] and snap["state"] == "stopped"

    async def test_the_file_belongs_to_the_bot_alone(self, manager, tmp_path):
        await manager.start(asking(SLEEPS, saved_text='{"coins": 1}'))
        await until(manager, lambda snap: texts(snap, "info", "print"))
        path = tmp_path / "runs" / bot_id(1) / saved.FILE_NAME
        assert path.read_text() == '{"coins":1}' and path.stat().st_mode & 0o777 == 0o600


# --------------------------------------------------------------------------------------------- sending it on
class TestSendingItOn:
    async def test_what_the_bot_remembered_is_sent_when_it_stops(self, manager, sink, tmp_path):
        before = int(time.time() * 1000)
        await manager.start(asking(WRITES_NINE))
        await finished(manager)
        assert [(b, u, v) for b, u, v, _t in sink.pushes] == [(bot_id(1), URL, {"coins": 9})]
        assert before <= sink.pushes[0][3] <= int(time.time() * 1000)
        assert not (tmp_path / "runs" / bot_id(1)).exists()  # the folder is gone, the values are not

    async def test_it_is_sent_while_the_bot_runs(self, manager, sink, monkeypatch):
        monkeypatch.setattr(manager_module, "SAVE_EVERY_SECONDS", 0.3)
        await manager.start(asking(WRITES_THREE_AND_WAITS))
        await sent(sink)
        assert sink.pushes[0][2] == {"coins": 3}
        assert manager.snapshot(bot_id(1))["state"] in ("starting", "running")  # nobody stopped it
        await manager.stop(bot_id(1))
        assert len(sink.pushes) == 1  # nothing changed since, so stopping sends nothing new

    async def test_a_bot_that_changed_nothing_sends_nothing(self, manager, sink):
        await manager.start(asking(SHOWS_ITS_FILE, saved_text='{"coins": 7}'))
        await finished(manager)
        assert sink.pushes == []

    async def test_a_bot_that_is_killed_still_sends_what_it_had_saved(self, manager, sink):
        await manager.start(asking(WRITES_THREE_AND_WAITS))
        await until(manager, lambda snap: texts(snap, "info", "print"))
        manager._send(manager.run_of(bot_id(1)), signal.SIGKILL)  # noqa: SLF001
        await finished(manager)
        assert sink.pushes[-1][2] == {"coins": 3}

    async def test_a_file_that_cannot_be_used_is_ignored_and_the_old_values_stay(self, manager, sink):
        garbage = script("""
            from pathlib import Path
            (Path(__file__).parent / "saved_variables.json").write_text("{ this is not json")
        """)
        await manager.start(asking(garbage, saved_text='{"coins": 7}'))
        await finished(manager)
        assert sink.pushes == []
        assert manager.run_of(bot_id(1)).saved_text == '{"coins":7}'

    async def test_an_address_that_is_not_for_this_bot_is_not_used(self, manager, sink):
        await manager.start(asking(WRITES_NINE, url="http://evil.example/steal"))
        await finished(manager)
        assert sink.pushes[0][1] is None  # the runner would not have sent it there
        await manager.start(asking(WRITES_NINE, url=f"https://scratch.example/api/runner/saved/{bot_id(2)}"))
        await finished(manager)
        assert sink.pushes[1][1] is None  # an address for another bot is not this bot's

    async def test_stopping_closes_the_connection_to_the_site(self, manager, sink):
        await manager.shutdown()
        assert sink.closed


# --------------------------------------------------------------------------------------------- the next run
class TestTheNextRun:
    async def test_a_restart_gets_the_newest_values_even_if_the_site_asked_too_early(self, manager, sink):
        await manager.start(asking(WRITES_THREE_AND_WAITS, saved_text='{"coins": 1}', taken=1))
        await until(manager, lambda snap: texts(snap, "info", "print"))
        # The site read the database before the first run had sent its last values, so it still has the old ones.
        await manager.start(asking(SHOWS_ITS_FILE, saved_text='{"coins": 1}', taken=1), replace=True)
        assert texts(await finished(manager), "info", "print") == ['{"coins":3}']

    async def test_values_that_were_forgotten_on_the_site_stay_forgotten(self, manager, sink):
        await manager.start(asking(WRITES_NINE))
        await finished(manager)
        later = manager.run_of(bot_id(1)).saved_taken + 5000  # the person pressed "forget" after the bot had stopped
        await manager.start(asking(SHOWS_ITS_FILE, saved_text=None, taken=later))
        assert texts(await finished(manager), "info", "print") == ["no file"]

    async def test_newer_values_of_the_site_win_over_older_ones_of_the_runner(self, manager, sink):
        await manager.start(asking(WRITES_NINE))
        await finished(manager)
        later = manager.run_of(bot_id(1)).saved_taken + 5000
        await manager.start(asking(SHOWS_ITS_FILE, saved_text='{"coins": 42}', taken=later))
        assert texts(await finished(manager), "info", "print") == ['{"coins":42}']

    async def test_a_run_that_ended_a_moment_ago_hands_its_values_on_if_the_site_does_not_have_them(
        self, manager, sink
    ):
        sink.fail = True
        await manager.start(asking(WRITES_NINE))
        await finished(manager)
        await manager.start(asking(SHOWS_ITS_FILE))  # the site has nothing (it never got them)
        assert texts(await finished(manager), "info", "print") == ['{"coins":9}']

    async def test_two_bots_do_not_share_values(self, manager, sink):
        await manager.start(asking(WRITES_NINE, 1, url=URL))
        await manager.start(asking(SHOWS_ITS_FILE, 2, url=URL.replace(bot_id(1), bot_id(2))))
        await finished(manager, 1)
        assert texts(await finished(manager, 2), "info", "print") == ["no file"]


# --------------------------------------------------------------------------------------------- the site is down
class TestWhenTheSiteCannotBeReached:
    async def test_stopping_does_not_wait_long_and_the_values_are_sent_later(self, manager, sink, monkeypatch):
        monkeypatch.setattr(manager_module, "FINAL_PAUSE_SECONDS", 0.01)
        monkeypatch.setattr(manager_module, "RETRY_EVERY_SECONDS", 0.2)
        sink.fail = True
        started = time.monotonic()
        await manager.start(asking(WRITES_NINE))
        snap = await finished(manager)
        assert snap["state"] == "stopped" and time.monotonic() - started < 10
        assert len(sink.pushes) >= manager_module.FINAL_TRIES  # tried, and failed
        run = manager.run_of(bot_id(1))
        assert run.saved_pushed is None
        sink.fail = False  # the site is back
        end = time.monotonic() + 10
        # Polling is the only way to see it: the retry loop is inside the manager, so no event fires here.
        while run.saved_pushed is None and time.monotonic() < end:  # noqa: ASYNC110
            await asyncio.sleep(0.05)
        assert run.saved_pushed == '{"coins":9}'

    async def test_a_sink_that_breaks_does_not_break_the_run(self, manager, sink, monkeypatch):
        async def broken(*_args):
            raise RuntimeError("the sink fell over")

        monkeypatch.setattr(sink, "push", broken)
        monkeypatch.setattr(manager_module, "FINAL_PAUSE_SECONDS", 0.01)
        monkeypatch.setattr(manager_module, "RETRY_EVERY_SECONDS", 60)
        await manager.start(asking(WRITES_NINE))
        snap = await finished(manager)
        assert snap["state"] == "stopped" and "lost track" not in snap["reason"]

    async def test_a_site_that_is_too_slow_is_given_up_on(self, manager, sink, monkeypatch):
        async def slow(*_args):
            await asyncio.sleep(30)

        monkeypatch.setattr(sink, "push", slow)
        monkeypatch.setattr(manager_module, "FINAL_ATTEMPT_SECONDS", 0.2)
        monkeypatch.setattr(manager_module, "FINAL_PAUSE_SECONDS", 0.01)
        monkeypatch.setattr(manager_module, "RETRY_EVERY_SECONDS", 60)
        started = time.monotonic()
        await manager.start(asking(WRITES_NINE))
        await finished(manager)
        assert time.monotonic() - started < 8


# --------------------------------------------------------------------------------------------- without a site
class TestWithoutASink:
    async def test_values_are_still_kept_for_the_next_run_of_this_runner(self, tmp_path):
        settings = Settings(_env_file=None, runner_mode="local")
        made = RunnerManager(settings, check=lambda code: None, base=tmp_path / "runs")
        try:
            await made.start(asking(WRITES_NINE))
            await finished(made)
            await made.start(asking(SHOWS_ITS_FILE))
            assert texts(await finished(made), "info", "print") == ['{"coins":9}']
        finally:
            await made.shutdown()


# --------------------------------------------------------------------------------------------- reading the folder
class TestReadingTheFolder:
    def test_a_plain_file_is_read_and_written_the_same_way_every_time(self, tmp_path):
        (tmp_path / saved.FILE_NAME).write_text('{"b": 1,  "a": [1, "x"]}')
        assert sandbox.read_saved(tmp_path) == '{"a":[1,"x"],"b":1}'

    @pytest.mark.parametrize("content", ["", "nope", "[]", "5", '{"a": NaN}', '{"a": ' + "9" * 5000 + "}"])
    def test_a_file_that_is_not_values_is_not_read(self, tmp_path, content):
        (tmp_path / saved.FILE_NAME).write_text(content)
        assert sandbox.read_saved(tmp_path) is None

    def test_no_file_is_no_values(self, tmp_path):
        assert sandbox.read_saved(tmp_path) is None
        assert sandbox.read_saved(tmp_path / "missing") is None

    def test_a_link_to_another_file_is_not_followed(self, tmp_path):
        secret = tmp_path / "elsewhere.json"
        secret.write_text('{"stolen": 1}')
        folder = tmp_path / "bot"
        folder.mkdir()
        (folder / saved.FILE_NAME).symlink_to(secret)
        assert sandbox.read_saved(folder) is None

    def test_a_second_name_for_somebody_elses_file_is_not_read(self, tmp_path):
        other = tmp_path / "runner.json"
        other.write_text('{"stolen": 1}')
        folder = tmp_path / "bot"
        folder.mkdir()
        os.link(other, folder / saved.FILE_NAME)
        assert sandbox.read_saved(folder) is None

    @pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no pipes here")
    def test_a_pipe_is_not_waited_for(self, tmp_path):
        os.mkfifo(tmp_path / saved.FILE_NAME)
        started = time.monotonic()
        assert sandbox.read_saved(tmp_path) is None
        assert time.monotonic() - started < 2

    def test_a_folder_in_its_place_is_not_a_file(self, tmp_path):
        (tmp_path / saved.FILE_NAME).mkdir()
        assert sandbox.read_saved(tmp_path) is None

    def test_a_file_that_is_far_too_big_is_not_read(self, tmp_path):
        (tmp_path / saved.FILE_NAME).write_text('{"a": "' + "x" * (saved.MAX_CHARS * 6 + 10) + '"}')
        assert sandbox.read_saved(tmp_path) is None

    def test_what_is_too_much_for_the_site_is_not_read_either(self, tmp_path):
        (tmp_path / saved.FILE_NAME).write_text('{"a": "' + "x" * (saved.MAX_CHARS + 10) + '"}')
        assert sandbox.read_saved(tmp_path) is None

    def test_the_run_folder_gets_the_file_only_when_there_is_something(self, tmp_path):
        folder = sandbox.write_run_folder(tmp_path / "runs", bot_id(1), "x", [], None, '{"a":1}')
        assert Path(folder / saved.FILE_NAME).read_text() == '{"a":1}'
        folder = sandbox.write_run_folder(tmp_path / "runs", bot_id(1), "x", [], None, None)
        assert not (folder / saved.FILE_NAME).exists()
