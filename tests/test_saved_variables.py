"""Variables a bot remembers: the block, the code it makes, and what ``saved.py`` lets through.

The bot-in-the-test is run twice in the same folder, the way a bot is run twice on somebody's own computer: what the
first run remembered must be what the second run starts with.
"""

from __future__ import annotations

import ast
import json
import math

import bot_harness
import pytest
from blocks import block, command, reply, variable, workspace

from scratch_fluxer import codecheck, saved
from scratch_fluxer.compiler import compile_workspace

COINS = {"id": "var-coins"}
TAGS = {"id": "var-tags"}
VARIABLES = [("coins", ""), ("tags", "List"), ("temp", "")]


def remember(var: dict[str, str]) -> dict:
    return block("sff_remember", fields={"VAR": var})


def give(amount: int = 5) -> dict:
    return command(
        "give",
        block("sff_change_variable", fields={"VAR": COINS}, inputs={"BY": amount}),
        reply(variable("coins")),
    )


def tag() -> dict:
    return command("tag", block("sff_list_add", fields={"LIST": TAGS}, inputs={"ITEM": "x"}), reply("ok"))


def build(*top: dict, variables=VARIABLES):
    result = compile_workspace(workspace(*top, variables=variables))
    assert result.ok, [d.message for d in result.diagnostics]
    return result


def run(result, folder):
    return bot_harness.start(result.code, folder)


# --------------------------------------------------------------------------------------------- the code
class TestTheCode:
    def test_a_bot_without_a_remember_block_has_none_of_it(self):
        code = build(give()).code
        for word in ("SAVED_FILE", "recall_variables", "remember_variables", "keep_variables", "saved_variables"):
            assert word not in code

    def test_a_remembered_variable_is_restored_and_saved_after_each_change(self):
        code = build(remember(COINS), give()).code
        assert 'SAVED_FILE = Path(__file__).parent / "saved_variables.json"' in code
        assert 'remembered = recall_variables(["coins"], [])' in code
        assert 'if "coins" in remembered:\n    coins = remembered["coins"]' in code
        assert 'remember_variables({"coins": coins})' in code
        assert code.index("coins += 5") < code.index("\n    keep_variables()\n", code.index("coins += 5"))

    def test_lists_are_told_apart_from_other_variables(self):
        code = build(remember(COINS), remember(TAGS), tag(), give()).code
        assert 'recall_variables(["coins"], ["tags"])' in code
        assert 'remember_variables({"coins": coins, "tags": tags})' in code

    def test_only_blocks_that_change_a_remembered_variable_save(self):
        other = command("other", block("sff_set_variable", fields={"VAR": {"id": "var-temp"}}, inputs={"VALUE": 3}))
        code = build(remember(COINS), give(), other).code
        assert code.count("\n    keep_variables()\n") == 1  # the one in "give": "temp" is not remembered

    def test_a_variable_cannot_take_a_name_the_code_uses(self):
        ws = workspace(
            remember({"id": "var-remembered"}),
            command("keep_variables", reply("x")),
            variables=[("remembered", ""), ("saved file", "")],
        )
        result = compile_workspace(ws)
        assert result.ok, [d.message for d in result.diagnostics]
        assert "remembered_ = 0" in result.code  # the person's variable got another name...
        assert 'recall_variables(["remembered_"], [])' in result.code
        assert "\nremembered = recall_variables(" in result.code  # ...and the code kept its own

    def test_a_block_with_no_variable_is_an_error_and_two_blocks_for_one_variable_warn(self):
        empty = compile_workspace(workspace(block("sff_remember"), give()))
        assert not empty.ok
        twice = compile_workspace(workspace(remember(COINS), remember(COINS), give(), variables=VARIABLES))
        assert twice.ok
        assert any("already remembered" in d.message for d in twice.diagnostics)
        assert twice.code.count("remember_variables({") == 1

    def test_a_disabled_remember_block_remembers_nothing(self):
        off = remember(COINS)
        off["disabledReasons"] = ["MANUALLY_DISABLED"]
        assert "recall_variables" not in build(off, give()).code

    def test_a_remember_block_needs_no_event_and_raises_no_warning(self):
        result = build(remember(COINS), give())
        assert not [d for d in result.diagnostics if "isn't under an event" in d.message]

    def test_the_code_passes_the_safety_check(self):
        codecheck.check(build(remember(COINS), remember(TAGS), give(), tag()).code)


# --------------------------------------------------------------------------------------------- running twice
class TestRunningTwice:
    async def test_a_remembered_variable_survives_a_restart(self, tmp_path):
        result = build(remember(COINS), give())
        first = run(result, tmp_path)
        await first.ready()
        await first.message("!give")
        await first.message("!give")
        assert first.texts == ["5", "10"]
        assert json.loads((tmp_path / saved.FILE_NAME).read_text()) == {"coins": 10}

        second = run(result, tmp_path)  # the bot was stopped and started again
        assert second.namespace["coins"] == 10
        await second.ready()
        await second.message("!give")
        assert second.texts == ["15"]

    async def test_a_variable_that_is_not_remembered_starts_again(self, tmp_path):
        temp = command("t", block("sff_change_variable", fields={"VAR": {"id": "var-temp"}}, inputs={"BY": 1}))
        result = build(remember(COINS), give(), temp)
        first = run(result, tmp_path)
        await first.message("!t")
        await first.message("!give")
        assert first.namespace["temp"] == 1
        second = run(result, tmp_path)
        assert second.namespace["temp"] == 0 and second.namespace["coins"] == 5

    async def test_lists_survive_too(self, tmp_path):
        result = build(remember(TAGS), tag())
        first = run(result, tmp_path)
        await first.message("!tag")
        await first.message("!tag")
        second = run(result, tmp_path)
        assert second.namespace["tags"] == ["x", "x"]
        await second.message("!tag")
        assert run(result, tmp_path).namespace["tags"] == ["x", "x", "x"]

    async def test_text_and_decimals_survive(self, tmp_path):
        steps = [
            block("sff_set_variable", fields={"VAR": COINS}, inputs={"VALUE": "héllo ✨"}),
            block("sff_set_variable", fields={"VAR": {"id": "var-temp"}}, inputs={"VALUE": 2.5}),
        ]
        result = build(remember(COINS), remember({"id": "var-temp"}), command("s", *steps))
        first = run(result, tmp_path)
        await first.message("!s")
        second = run(result, tmp_path)
        assert second.namespace["coins"] == "héllo ✨" and second.namespace["temp"] == 2.5

    async def test_values_are_saved_the_moment_they_change_not_when_the_bot_stops(self, tmp_path):
        result = build(remember(COINS), give())
        running = run(result, tmp_path)
        assert not (tmp_path / saved.FILE_NAME).exists()  # nothing has changed yet
        await running.message("!give")
        assert json.loads((tmp_path / saved.FILE_NAME).read_text()) == {"coins": 5}  # and nobody stopped the bot

    async def test_a_loop_saves_every_round(self, tmp_path):
        loop = command(
            "many",
            block(
                "sff_repeat",
                inputs={"TIMES": 3, "DO": [block("sff_change_variable", fields={"VAR": COINS}, inputs={"BY": 2})]},
            ),
        )
        result = build(remember(COINS), loop)
        first = run(result, tmp_path)
        await first.message("!many")
        assert first.namespace["coins"] == 6
        assert run(result, tmp_path).namespace["coins"] == 6

    async def test_no_half_written_file_is_left_behind(self, tmp_path):
        result = build(remember(COINS), give())
        running = run(result, tmp_path)
        await running.message("!give")
        assert sorted(path.name for path in tmp_path.iterdir() if path.is_file()) == ["main.py", saved.FILE_NAME]


# --------------------------------------------------------------------------------------------- a file that is wrong
class TestAFileThatIsWrong:
    @pytest.mark.parametrize(
        "content",
        ["", "not json", "[]", "5", '"text"', "null", '{"coins": ', '{"coins": {"a": 1}}', '{"coins": null}'],
    )
    def test_anything_unreadable_is_ignored(self, tmp_path, content):
        (tmp_path / saved.FILE_NAME).write_text(content)
        running = run(build(remember(COINS), give()), tmp_path)
        assert running.namespace["coins"] == 0

    def test_a_list_is_not_taken_for_a_number_and_a_number_is_not_taken_for_a_list(self, tmp_path):
        (tmp_path / saved.FILE_NAME).write_text(json.dumps({"coins": [1, 2], "tags": 7}))
        running = run(build(remember(COINS), remember(TAGS), give(), tag()), tmp_path)
        assert running.namespace["coins"] == 0 and running.namespace["tags"] == []

    def test_names_the_bot_does_not_remember_are_left_alone(self, tmp_path):
        (tmp_path / saved.FILE_NAME).write_text(json.dumps({"coins": 4, "gone": 99, "temp": 7}))
        running = run(build(remember(COINS), give()), tmp_path)
        assert running.namespace["coins"] == 4 and "temp" not in running.namespace and "gone" not in running.namespace

    async def test_a_file_that_cannot_be_written_is_said_once_and_the_bot_carries_on(self, tmp_path, capsys):
        result = build(remember(COINS), give())
        running = run(result, tmp_path)
        (tmp_path / saved.TEMP_NAME).mkdir()  # something is in the way: the file can't be written
        await running.message("!give")
        await running.message("!give")
        assert running.texts == ["5", "10"]  # the commands still answered
        out = capsys.readouterr().out
        assert out.count("could not remember its variables") == 1

    async def test_too_much_is_said_once_and_the_old_values_stay(self, tmp_path, capsys):
        big = command("big", block("sff_set_variable", fields={"VAR": COINS}, inputs={"VALUE": "x" * 2000}))
        result = build(remember(COINS), give(), big)
        running = run(result, tmp_path)
        await running.message("!give")
        running.namespace["tags"] = []
        for _ in range(130):  # 130 messages of 2,000 letters in a list are more than 250,000 characters
            running.namespace["coins"] = "y" * 2000
            running.namespace["remember_variables"]({f"n{n}": "y" * 2000 for n in range(130)})
        assert json.loads((tmp_path / saved.FILE_NAME).read_text()) == {"coins": 5}
        assert capsys.readouterr().out.count("could not remember its variables") == 1

    async def test_not_a_number_is_not_saved(self, tmp_path, capsys):
        result = build(remember(COINS), give())
        running = run(result, tmp_path)
        await running.message("!give")
        running.namespace["coins"] = math.nan
        running.namespace["keep_variables"]()
        assert json.loads((tmp_path / saved.FILE_NAME).read_text()) == {"coins": 5}
        assert "could not remember" in capsys.readouterr().out


# --------------------------------------------------------------------------------------------- the safety check
BASE = build(remember(COINS), give()).code
MOVE = "            SAVED_TEMP.replace(SAVED_FILE)\n"
assert MOVE in BASE


class TestTheSafetyCheck:
    @pytest.mark.parametrize(
        "wrong",
        [
            'SAVED_FILE = Path(__file__).parent / "main.py"',
            'SAVED_FILE = Path(__file__).parent / "other.json"',
            'SAVED_FILE = Path(__file__).parent / "assets" / "x.json"',
            'SAVED_FILE = Path(__file__).parent / "saved_variables_temp.json"',
            "SAVED_FILE = ASSETS",
            "SAVED_FILE = SAVED_TEMP",
            'SAVED_FILE = SAVED_TEMP = Path(__file__).parent / "saved_variables.json"',
        ],
    )
    def test_the_saved_file_can_only_be_named_the_one_way(self, wrong):
        code = BASE.replace('SAVED_FILE = Path(__file__).parent / "saved_variables.json"', wrong)
        with pytest.raises(codecheck.UnsafeCode):
            codecheck.check(code)

    def test_the_temporary_file_can_only_be_named_the_one_way(self):
        right = 'SAVED_TEMP = Path(__file__).parent / "saved_variables_temp.json"'
        assert right in BASE
        codecheck.check(BASE)
        for wrong in (
            'SAVED_TEMP = Path(__file__).parent / "saved_variables.json"',
            'SAVED_TEMP = Path(__file__).parent / "x.json"',
        ):
            with pytest.raises(codecheck.UnsafeCode):
                codecheck.check(BASE.replace(right, wrong))

    def test_the_names_cannot_be_bound_anywhere_else(self):
        for extra in ("SAVED_FILE = 1", "SAVED_TEMP = 2", "for SAVED_FILE in [1]:\n    pass", "SAVED_FILE += 1"):
            with pytest.raises(codecheck.UnsafeCode):
                codecheck.check(BASE.replace("\n\nbot.run(", f"\n\n{extra}\n\nbot.run("))

    @pytest.mark.parametrize(
        "line",
        [
            'SAVED_FILE.write_text("x", encoding="utf-8")',
            'SAVED_TEMP.write_text("x", encoding="utf-8")',  # not a plain name
            "SAVED_TEMP.write_text(text)",
            'SAVED_TEMP.write_text(text, encoding="utf-8", errors="x")',
            'ASSETS.write_text(text, encoding="utf-8")',
            'Path(__file__).write_text(text, encoding="utf-8")',
            '(Path(__file__).parent / "x.json").write_text(text, encoding="utf-8")',
            "SAVED_FILE.replace(SAVED_TEMP)",
            "SAVED_TEMP.replace(ASSETS)",
            'SAVED_TEMP.replace("x.json")',
            "ASSETS.replace(SAVED_FILE)",
            "Path(__file__).parent.replace(SAVED_FILE)",
            "SAVED_FILE.read_text()",
            'SAVED_TEMP.read_text(encoding="utf-8")',
            'SAVED_FILE.read_text(encoding="latin-1")',
            'Path(__file__).read_text(encoding="utf-8")',
            "SAVED_FILE.unlink()",
            "SAVED_FILE.open()",
        ],
    )
    def test_nothing_else_can_be_done_to_a_file(self, line):
        code = BASE.replace(MOVE, f"{MOVE}            {line}\n", 1)
        ast.parse(code)  # it is the check that refuses it, not Python
        with pytest.raises(codecheck.UnsafeCode) as refused:
            codecheck.check(code)
        assert "doesn't parse" not in str(refused.value)

    def test_a_text_can_still_be_replaced_in(self):
        codecheck.check(BASE.replace(MOVE, f'{MOVE}            text.replace("a", "b")\n', 1))

    def test_json_can_write_text_but_nothing_else_new_is_allowed(self):
        for attr in ("dump", "load", "JSONEncoder"):
            with pytest.raises(codecheck.UnsafeCode):
                codecheck.check(BASE.replace("json.dumps(values", f"json.{attr}(values"))


# --------------------------------------------------------------------------------------------- saved.py
class TestWhatMayBeKept:
    def test_numbers_text_true_false_and_lists_are_kept(self):
        values = {"a": 1, "b": 2.5, "c": "text", "d": True, "e": [1, "two", [3, [4]]]}
        assert saved.clean(values) == values

    def test_anything_else_is_dropped(self):
        cleaned = saved.clean(
            {
                "ok": 1,
                "obj": {"a": 1},
                "none": None,
                "inf": math.inf,
                "nan": math.nan,
                "deep": [[[[[1]]]]],
                "mixed": [1, {"a": 1}, None, "x"],
            }
        )
        assert cleaned == {"ok": 1, "deep": [[[]]], "mixed": [1, "x"]}

    def test_names_have_to_be_names_of_variables(self):
        cleaned = saved.clean({"fine_1": 1, "1bad": 2, "with space": 3, "": 4, "x" * 81: 5, "ünï": 6, "a-b": 7})
        assert cleaned == {"fine_1": 1}

    def test_it_must_be_a_set_of_names_and_values(self):
        for raw in ([], 5, "x", None):
            with pytest.raises(saved.Invalid):
                saved.clean(raw)

    def test_how_much_may_be_kept(self):
        saved.clean({"a": "x" * 200_000})
        with pytest.raises(saved.Invalid) as big:
            saved.clean({"a": "x" * 250_001})
        assert big.value.too_big
        with pytest.raises(saved.Invalid):
            saved.clean({f"v{n}": 1 for n in range(saved.MAX_VARIABLES + 1)})

    def test_text_is_read_strictly(self):
        assert saved.loads('{"a": 1}') == {"a": 1}
        assert saved.loads(b'{"a": "\\u00e9"}') == {"a": "é"}
        for text in ("", "{", "NaN", '{"a": NaN}', '{"a": Infinity}', "[1]", b"\xff\xfe", "1" * (4400)):
            with pytest.raises(saved.Invalid):
                saved.loads(text)
        with pytest.raises(saved.Invalid):
            saved.loads('{"a": ' + "9" * 5000 + "}")  # a number with thousands of digits
        with pytest.raises(saved.Invalid):
            saved.loads("[" * 100_000)

    def test_it_is_written_the_same_way_every_time_and_in_plain_ascii(self):
        assert saved.dumps({"b": 1, "a": "é\u0000"}) == '{"a":"\\u00e9\\u0000","b":1}'
        values = saved.clean({"z": [1, "é"], "a": 2.5, "m": "\ud83d"})
        assert saved.loads(saved.dumps(values)) == values

    def test_what_a_page_shows(self):
        shown = saved.describe({"n": 5, "t": "x" * 300, "l": list(range(8)), "b": False, "f": 1.5})
        by_name = {item["name"]: item for item in shown}
        assert [item["name"] for item in shown] == sorted(by_name)
        assert by_name["n"] == {"name": "n", "kind": "number", "value": "5"}
        assert by_name["b"]["kind"] == "yes/no" and by_name["b"]["value"] == "false"
        assert by_name["t"]["value"].endswith("…") and len(by_name["t"]["value"]) == 201
        assert by_name["l"]["kind"] == "list" and by_name["l"]["items"] == 8 and by_name["l"]["value"].endswith("…")
