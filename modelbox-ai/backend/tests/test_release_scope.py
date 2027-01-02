"""`scripts/check_release_scope.py` names a changed product file, and only that.

Each case is a real git repository holding this one's own copy of the file,
tagged as the base release; the script then runs as CI runs it. One line is
changed in a file of each part a delivery release leaves alone: the definition
rules, the gateway to AI providers, the mapping code and the router file.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "modelbox-ai" / "scripts" / "check_release_scope.py"
WATCHED = (
    "modelbox-ai/backend/app/services/definition_rules.py",
    "modelbox-ai/backend/app/services/llm_gateway.py",
    "modelbox-ai/backend/app/services/mapping.py",
    "modelbox-ai/config/model_router.yaml",
)
#: One file for each other protected part, so that the base holds them all.
OTHERS = (
    "modelbox-ai/backend/alembic/env.py",
    "modelbox-ai/backend/alembic.ini",
    "modelbox-ai/backend/requirements.txt",
    "modelbox-ai/backend/requirements.lock",
    "modelbox-ai/docker/docker-compose.appliance.yml",
    "modelbox-ai/frontend/package.json",
    "modelbox-ai/frontend/public/content/USER_GUIDE.md",
    "modelbox-ai/docs/USER_GUIDE.md",
)
TAG = "v0.0.1"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
                    "-c", "core.autocrlf=false", *args], cwd=repo, check=True, capture_output=True)


def _commit(repo: Path) -> None:
    _git(repo, "add", "--all")
    _git(repo, "commit", "--quiet", "-m", "change")


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    for name in (*WATCHED, *OTHERS):
        copy = tmp_path / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes((REPO / name).read_bytes())
    _git(tmp_path, "init", "--quiet")
    _commit(tmp_path)
    _git(tmp_path, "tag", TAG)
    return tmp_path


def _scope(repo: Path, base: str = TAG) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo), "--base", base],
                          capture_output=True, text=True, check=False)


def _append(path: Path) -> None:
    path.write_bytes(path.read_bytes() + b"# one line\n")


def test_a_guide_and_its_served_copy_are_within_the_release(repo: Path) -> None:
    _append(repo / "modelbox-ai/docs/USER_GUIDE.md")
    _append(repo / "modelbox-ai/frontend/public/content/USER_GUIDE.md")
    _commit(repo)
    done = _scope(repo)
    assert done.returncode == 0, done.stderr
    assert "2 files differ" in done.stdout and "1 under a protected part" in done.stdout


@pytest.mark.parametrize("name", WATCHED)
def test_one_changed_line_in_the_product_is_named(repo: Path, name: str) -> None:
    _append(repo / name)
    _commit(repo)
    done = _scope(repo)
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr.splitlines()[1:] == [f"  {name}"]


MODELS = "modelbox-ai/backend/app/models/metadata_store.py"


def _without_the_allowed_line() -> tuple[str, str]:
    """This repository's file as it was before its allowed lines, and those lines."""
    source = (REPO / MODELS).read_text(encoding="utf-8")
    added = ('    "USER_CREATED",', '    "USER_DEACTIVATED",', '    "USER_REACTIVATED",')
    lines = "".join(text for text in source.splitlines(keepends=True) if text.startswith(added))
    assert source.count(lines) == 1 and lines.count("\n") == 3, "precondition: three lines, together"
    return source.replace(lines, ""), lines


@pytest.mark.parametrize(("change", "code"), [
    ("the allowed line", 0), ("another line", 1), ("the allowed line and another", 1),
    ("the allowed line in place of one", 1)])
def test_three_lines_are_allowed_in_the_models_and_nothing_else(repo: Path, change: str, code: int) -> None:
    before, line = _without_the_allowed_line()
    path = repo / MODELS
    path.parent.mkdir(parents=True)
    path.write_text(before, encoding="utf-8", newline="\n")
    _commit(repo)
    _git(repo, "tag", "v0.0.3")
    last = '    "PASSWORD_RESET",\n'
    after = {"the allowed line": before.replace(last, last + line),
             "another line": before.replace(last, last + '    "SOMETHING_ELSE",\n'),
             "the allowed line and another": before.replace(last, last + line) + "# one line\n",
             "the allowed line in place of one": before.replace(last, line)}[change]
    assert after != before, "precondition: the file changes"
    path.write_text(after, encoding="utf-8", newline="\n")
    _commit(repo)
    done = _scope(repo, base="v0.0.3")
    assert done.returncode == code, done.stdout + done.stderr
    assert code == 0 or done.stderr.splitlines()[1:] == [f"  {MODELS}"]


@pytest.mark.parametrize(("old", "new", "code"), [
    ('"version": "1.', '"version": "91.', 0),
    ('"name": "', '"name": "x', 1),
    ('"version": "1.', '"added": 1, "version": "91.', 1)])
def test_a_version_may_change_and_nothing_beside_it(repo: Path, old: str, new: str, code: int) -> None:
    name = "modelbox-ai/frontend/package.json"
    text = (repo / name).read_text(encoding="utf-8")
    assert text.count(old) == 1, "precondition: one place to change"
    (repo / name).write_text(text.replace(old, new), encoding="utf-8", newline="\n")
    _commit(repo)
    done = _scope(repo)
    assert done.returncode == code, done.stdout + done.stderr
    assert code == 0 or done.stderr.splitlines()[1:] == [f"  {name}"]


def test_a_new_a_removed_and_a_moved_file_are_named(repo: Path) -> None:
    services = "modelbox-ai/backend/app/services"
    (repo / services / "new_rules.py").write_text("RULES = ()\n", encoding="utf-8")
    (repo / WATCHED[0]).unlink()
    (repo / WATCHED[2]).rename(repo / services / "mapping_rules.py")
    _commit(repo)
    done = _scope(repo)
    assert done.returncode == 1
    assert sorted(line.strip() for line in done.stderr.splitlines()[1:]) == sorted(
        [f"{services}/new_rules.py", f"{services}/mapping_rules.py", WATCHED[0], WATCHED[2]])


def test_a_base_that_cannot_be_read_is_an_error(repo: Path) -> None:
    done = _scope(repo, base="v9.9.9")
    assert done.returncode == 2 and "cannot compare with v9.9.9" in done.stderr


def test_a_protected_part_the_base_does_not_hold_is_an_error(repo: Path) -> None:
    (repo / "modelbox-ai/config/model_router.yaml").unlink()
    _commit(repo)
    _git(repo, "tag", "v0.0.2")
    done = _scope(repo, base="v0.0.2")
    assert done.returncode == 2 and "modelbox-ai/config/" in done.stderr
