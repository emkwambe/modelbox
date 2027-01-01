"""Run a guide's commands exactly as they are printed.

A guide is tested by running its own lines, not a copy of them: this reads the
Markdown, and gives each ``bash`` block, in order, to one shell that stays open,
as it does for a person who pastes them one after another.

**Every fenced block runs, or says why it does not.** The line above a block may
hold one marker, which a reader of the page does not see:

* ``<!-- example: reason -->``: shown, not run. The reason is required.
* ``<!-- set: NAME -->``: the block is one line, ``NAME=value``, which the
  reader changes to suit their server. A test changes it in the same way, and
  may change nothing else.

A block that is neither ``bash`` nor an example is refused, so a command cannot
be added to a guide without being run.

**A command that fails is reported even in the middle of a block**, where the
shell goes on to the next one: an ERR trap records each, with its status. A
block reads nothing from standard input, and a pipe fails if any part of it does.

**A command that asks a question is run at a terminal**, if the test gives answers:
each is typed when its question has appeared, and one that is never asked fails.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Self

_FENCE = re.compile(r"^(?P<indent> *)(?P<ticks>`{3,})(?P<language>[^`]*)$")
_HEADING = re.compile(r"^#{1,6}\s+(?P<title>.+?)\s*$")
_MARKER = re.compile(r"^<!--\s*(?P<kind>example|set)\s*:\s*(?P<value>.*?)\s*-->$")
_ASSIGNMENT = re.compile(r"^(?P<name>[A-Z][A-Z0-9_]*)=\S.*$")


class GuideError(Exception):
    """The guide holds a block this cannot account for."""


@dataclass(frozen=True)
class Block:
    """One fenced block, where it stands in the guide."""

    heading: str
    line: int
    language: str
    text: str
    example: str | None = None
    sets: str | None = None

    def __str__(self) -> str:
        return f"{self.heading!r}, line {self.line}"


@dataclass(frozen=True)
class Failure:
    status: int
    command: str


@dataclass(frozen=True)
class Result:
    block: Block
    output: str
    failures: list[Failure] = field(default_factory=list)


def read_blocks(text: str) -> list[Block]:
    """Every fenced block of a guide, in order, or :class:`GuideError`."""
    blocks: list[Block] = []
    heading, above = "", ""
    lines = iter(enumerate(text.splitlines(), start=1))
    for number, line in lines:
        fence = _FENCE.match(line)
        if fence is None:
            if title := _HEADING.match(line):
                heading = title["title"]
            above = line.strip() or above
            continue
        body: list[str] = []
        for _, inner in lines:
            if inner.strip() == fence["ticks"]:
                break
            body.append(inner.removeprefix(fence["indent"]))
        else:
            raise GuideError(f"{heading!r}, line {number}: the block has no end")
        blocks.append(_block(heading, number, fence["language"].strip(), "\n".join(body) + "\n", above))
        above = ""
    return blocks


def _block(heading: str, line: int, language: str, text: str, above: str) -> Block:
    marker = _MARKER.match(above)
    kind, value = (marker["kind"], marker["value"]) if marker else (None, "")
    where = f"{heading!r}, line {line}"
    if kind == "example":
        if not value:
            raise GuideError(f"{where}: an example must say why it is not run")
        return Block(heading, line, language, text, example=value)
    if language != "bash":
        raise GuideError(f"{where}: a block marked {language or 'nothing'!r} is not run; mark it bash, or an example")
    if kind == "set":
        assignment = _ASSIGNMENT.match(text.rstrip("\n"))
        if assignment is None or text.count("\n") != 1 or assignment["name"] != value:
            raise GuideError(f"{where}: a block that sets {value} holds that one assignment and nothing else")
        return Block(heading, line, language, text, sets=value)
    return Block(heading, line, language, text)


def find_bash() -> str | None:
    """bash, and on Windows the one that comes with Git, never the WSL one."""
    if os.name != "nt":
        return shutil.which("bash")
    git = shutil.which("git")
    for parent in Path(git).resolve().parents if git else ():
        candidate = parent / "bin" / "bash.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _open_terminal(output: Path, answers: Sequence[tuple[str, str]]) -> tuple[str, Callable[[], list[str]]]:
    """A terminal that types each answer when its question appears, and keeps
    what is shown in ``output``. Returns its name, and what to call at the end,
    which returns the questions that never came."""
    import pty  # not on Windows

    ours, theirs = pty.openpty()
    waiting = list(answers)

    def serve() -> None:
        shown = b""
        with output.open("wb") as kept:
            while True:
                try:
                    read = os.read(ours, 4096)
                except OSError:  # the other side has closed
                    return
                if not read:
                    return
                kept.write(read)
                kept.flush()
                shown += read
                if waiting and waiting[0][0].encode() in shown:
                    shown = b""
                    os.write(ours, waiting.pop(0)[1].encode() + b"\n")

    reader = threading.Thread(target=serve, daemon=True)
    reader.start()

    def finish() -> list[str]:
        os.close(theirs)
        reader.join(timeout=10)
        os.close(ours)
        return [question for question, _ in waiting]

    return os.ttyname(theirs), finish


class Terminal:
    """One shell that stays open, so a variable or a `cd` holds for later blocks."""

    def __init__(self, cwd: Path, scratch: Path, *, timeout: float = 900, env: dict[str, str] | None = None) -> None:
        bash = find_bash()
        if bash is None:
            raise GuideError("bash is not installed")
        self._scratch, self._timeout, self._count = scratch, timeout, 0
        self._errors = scratch / "errors"
        self._shell = subprocess.Popen(
            [bash, "--noprofile", "--norc"], cwd=cwd, env={**os.environ, **(env or {})}, text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8")
        self._send("set -o pipefail")
        # Quoted so that each failure is read when it happens, by its own status.
        self._send(f"trap 'printf \"%s\\t%s\\0\" \"$?\" \"$BASH_COMMAND\" >> {self._path(self._errors)}' ERR")

    @staticmethod
    def _path(path: Path) -> str:
        return shlex.quote(path.as_posix())

    def _send(self, line: str) -> None:
        assert self._shell.stdin is not None
        self._shell.stdin.write(line + "\n")
        self._shell.stdin.flush()

    def run(self, block: Block, value: str | None = None, answers: Sequence[tuple[str, str]] = ()) -> Result:
        """Run one block. ``value`` replaces what a ``set`` block assigns, and
        ``answers`` are typed, each after the question it goes with."""
        if block.example is not None:
            raise GuideError(f"{block} is an example, and is not run")
        if value is not None and block.sets is None:
            raise GuideError(f"{block} is not a block whose value a reader sets")
        text = block.text if value is None else f"{block.sets}={shlex.quote(value)}\n"
        self._count += 1
        script, output = self._scratch / f"block-{self._count}.sh", self._scratch / f"output-{self._count}"
        script.write_text(text, encoding="utf-8", newline="\n")
        self._errors.write_bytes(b"")
        command = f"source {self._path(script)}"
        killer = threading.Timer(self._timeout, self._shell.kill)
        killer.start()
        unasked: list[str] = []
        try:
            if answers:
                name, finish = _open_terminal(output, answers)
                self._send(f"{command} < {name} > {name} 2>&1")
            else:
                self._send(f"{command} < /dev/null > {self._path(output)} 2>&1")
            self._send("echo finished")
            assert self._shell.stdout is not None
            finished = self._shell.stdout.readline().strip() == "finished"
            if answers:
                unasked = finish()
        finally:
            killer.cancel()
        printed = output.read_text(encoding="utf-8", errors="replace") if output.exists() else ""
        if not finished:
            return Result(block, printed, [Failure(-1, "the block ended the shell, or ran out of time")])
        records = [r.split("\t", 1) for r in self._errors.read_text(encoding="utf-8").split("\0") if r]
        # A block whose last command fails makes `source` fail too: the same failure.
        failures = [Failure(int(status), what) for status, what in records if not what.startswith(command)]
        if records and not failures:
            failures = [Failure(int(records[0][0]), "the block could not be read")]
        failures += [Failure(-1, f"never asked: {question!r}") for question in unasked]
        return Result(block, printed, failures)

    def close(self) -> None:
        if self._shell.stdin is not None:
            self._shell.stdin.close()
        try:
            self._shell.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._shell.kill()
            self._shell.wait()
        if self._shell.stdout is not None:
            self._shell.stdout.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class Guide:
    """A guide, and which of its blocks have been run."""

    def __init__(self, path: Path) -> None:
        self.blocks = read_blocks(path.read_text(encoding="utf-8"))
        self._run: set[int] = set()

    def section(self, heading: str) -> list[Block]:
        found = [b for b in self.blocks if b.heading == heading and b.example is None]
        if not found:
            raise GuideError(f"the guide has no command under {heading!r}")
        return found

    def follow(self, terminal: Terminal, heading: str, values: dict[str, str] | None = None,
               answers: Sequence[tuple[str, str]] = ()) -> list[Result]:
        """Run every block of a section, in order, whether or not one fails.
        ``answers`` go to the section's one command that is not a value to set."""
        blocks, given = self.section(heading), dict(values or {})
        unknown = sorted(set(given) - {b.sets for b in blocks if b.sets})
        if unknown:
            raise GuideError(f"{heading!r} does not ask the reader to set {', '.join(unknown)}")
        if answers and len([b for b in blocks if b.sets is None]) != 1:
            raise GuideError(f"{heading!r} has more than one command, so it is not clear which one asks")
        results = []
        for block in blocks:
            results.append(terminal.run(block, given.get(block.sets)) if block.sets
                           else terminal.run(block, answers=answers))
            self._run.add(block.line)
        return results

    def not_run(self) -> list[Block]:
        """The commands that no test has run: a guide is tested when this is empty."""
        return [b for b in self.blocks if b.example is None and b.line not in self._run]
