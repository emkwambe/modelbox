"""The runner that tests a guide by its own lines (`tests/blackbox/printed.py`).

What it must not do is pass a guide it did not run: a block it cannot account
for is refused, and a command that fails in the middle of a block is reported.
The guides themselves run against a live appliance, in `tests/blackbox`.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType

import pytest

APP = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("printed", APP / "tests" / "blackbox" / "printed.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["printed"] = module  # dataclasses look their module up by name
    spec.loader.exec_module(module)
    return module


printed = _load()


def _guide(tmp_path: Path, text: str) -> tuple[object, Path]:
    path = tmp_path / "GUIDE.md"
    path.write_text(text, encoding="utf-8", newline="\n")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    return printed.Guide(path), scratch


def _follow(tmp_path: Path, text: str, heading: str = "Do it", **kwargs: object) -> list:
    guide, scratch = _guide(tmp_path, text)
    with printed.Terminal(tmp_path, scratch, timeout=60) as terminal:
        return guide.follow(terminal, heading, **kwargs)


def test_bash_is_here() -> None:
    """Precondition: without a shell, nothing below would test anything."""
    assert printed.find_bash() is not None


def test_a_variable_and_a_directory_hold_for_the_next_block(tmp_path: Path) -> None:
    (tmp_path / "inner").mkdir()
    results = _follow(tmp_path, "# Do it\n\n```bash\nNAME=value\ncd inner\n```\n\ntext\n\n"
                                "```bash\necho \"$NAME $(basename \"$PWD\")\"\n```\n")
    assert [r.failures for r in results] == [[], []]
    assert results[1].output == "value inner\n"


def test_a_failure_in_the_middle_of_a_block_is_reported(tmp_path: Path) -> None:
    [result] = _follow(tmp_path, "# Do it\n\n```bash\necho before\nls no-such-file\necho after\n```\n")
    assert [(f.command, f.status != 0) for f in result.failures] == [("ls no-such-file", True)]
    assert "before" in result.output and "after" in result.output, "the block goes on, as in a terminal"


def test_a_failure_at_the_end_of_a_block_is_reported_once(tmp_path: Path) -> None:
    [result] = _follow(tmp_path, "# Do it\n\n```bash\nfalse\n```\n")
    assert [(f.status, f.command) for f in result.failures] == [(1, "false")]


def test_a_failure_inside_a_pipe_is_reported(tmp_path: Path) -> None:
    [result] = _follow(tmp_path, "# Do it\n\n```bash\nfalse | cat\n```\n")
    assert len(result.failures) == 1


def test_a_block_that_cannot_be_read_is_reported(tmp_path: Path) -> None:
    [result] = _follow(tmp_path, "# Do it\n\n```bash\nif true; then\n```\n")
    assert len(result.failures) == 1


def test_a_block_that_ends_the_shell_is_reported(tmp_path: Path) -> None:
    [result] = _follow(tmp_path, "# Do it\n\n```bash\nexit 0\n```\n")
    assert [f.status for f in result.failures] == [-1]


def test_a_block_that_waits_for_an_answer_gets_none(tmp_path: Path) -> None:
    [result] = _follow(tmp_path, "# Do it\n\n```bash\nread -r answer\n```\n")
    assert len(result.failures) == 1


@pytest.mark.skipif(os.name == "nt", reason="Windows has no pseudo-terminal; CI runs this on Linux")
def test_a_command_that_asks_is_answered_at_a_terminal(tmp_path: Path) -> None:
    text = ("# Do it\n\n```bash\ntest -t 0 && test -t 1\nread -r -s -p 'Name: ' one\nread -r -s -p 'Again: ' two\n"
            "echo \"$one and $two\"\n```\n")
    [result] = _follow(tmp_path, text, answers=[("Name: ", "first"), ("Again: ", "second")])
    assert result.failures == []
    assert result.output.endswith("first and second\n")


@pytest.mark.skipif(os.name == "nt", reason="Windows has no pseudo-terminal; CI runs this on Linux")
def test_an_answer_to_a_question_that_never_comes_fails(tmp_path: Path) -> None:
    [result] = _follow(tmp_path, "# Do it\n\n```bash\necho nothing to ask\n```\n", answers=[("Name: ", "first")])
    assert [f.command for f in result.failures] == ["never asked: 'Name: '"]


def test_a_reader_sets_a_value_and_nothing_else(tmp_path: Path) -> None:
    text = "# Do it\n\n<!-- set: PLACE -->\n```bash\nPLACE=/srv/one\n```\n\n```bash\necho \"$PLACE\"\n```\n"
    results = _follow(tmp_path, text, values={"PLACE": "/srv/it's another"})
    assert results[1].output == "/srv/it's another\n"


def test_setting_a_value_the_guide_does_not_offer_is_refused(tmp_path: Path) -> None:
    with pytest.raises(printed.GuideError, match="does not ask the reader to set OTHER"):
        _follow(tmp_path, "# Do it\n\n```bash\ntrue\n```\n", values={"OTHER": "x"})


def test_what_was_not_run_is_known(tmp_path: Path) -> None:
    guide, scratch = _guide(tmp_path, "# One\n\n```bash\ntrue\n```\n\n# Two\n\n```bash\ntrue\n```\n\n"
                                      "<!-- example: what it prints -->\n```\nok\n```\n")
    with printed.Terminal(tmp_path, scratch, timeout=60) as terminal:
        guide.follow(terminal, "One")
        assert [b.heading for b in guide.not_run()] == ["Two"]
        guide.follow(terminal, "Two")
    assert guide.not_run() == []


@pytest.mark.parametrize(("text", "why"), [
    ("# A\n\n```sh\ntrue\n```\n", "marked 'sh' is not run"),
    ("# A\n\n```\ntrue\n```\n", "marked 'nothing' is not run"),
    ("# A\n\n<!-- example: -->\n```bash\ntrue\n```\n", "must say why"),
    ("# A\n\n<!-- set: A -->\n```bash\nA=1\nrm x\n```\n", "that one assignment and nothing else"),
    ("# A\n\n<!-- set: A -->\n```bash\nB=1\n```\n", "that one assignment and nothing else"),
    ("# A\n\n```bash\ntrue\n", "has no end"),
])
def test_a_block_the_runner_cannot_account_for_is_refused(text: str, why: str) -> None:
    with pytest.raises(printed.GuideError, match=why):
        printed.read_blocks(text)


def test_a_heading_inside_a_block_is_a_comment(tmp_path: Path) -> None:
    blocks = printed.read_blocks("# A\n\n```bash\n# not a heading\ntrue\n```\n\n```bash\ntrue\n```\n")
    assert [b.heading for b in blocks] == ["A", "A"]
