"""`scripts/backup.sh` and `scripts/restore.sh` refuse before they change anything.

A stand-in for `docker` answers as the appliance would and records every call,
so each refusal is checked against what was asked of Docker: a backup that is
cut off, changed, made with another key or from a later release reaches no
command that stops a container or removes a volume. The same scripts run
against a live appliance, from the guide's printed lines, in
`tests/blackbox/test_printed_guide.py`.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

import pytest

from tests.test_init_env import _interpreter

ROOT = Path(__file__).resolve().parents[2]
KEY = "5e" * 32
REVISION = "0039_user_deactivated_actions"
DUMP = (
    "-- PostgreSQL database dump\n\n"
    "COPY public.alembic_version (version_num) FROM stdin;\n"
    f"{REVISION}\n\\.\n\n"
    "--\n-- PostgreSQL database dump complete\n--\n\n\\unrestrict x\n"
)

#: Answers from files beside it, so a test changes an answer by writing one.
DOCKER = r"""#!/bin/sh
here=$(dirname -- "$0")
printf '%s\n' "$*" >> "$here/calls"
case "$*" in
    *pg_dump*) cat "$here/dump"; exit "$(cat "$here/dump-status")" ;;
    *'alembic show'*) case "$*" in *" $(cat "$here/known")") exit 0 ;; *) exit 1 ;; esac ;;
    *'count(*)'*) echo 0 ;;
    *'SELECT version_num'*) cat "$here/known" ;;
    *' config') printf 'name: a-project\nservices: {}\n' ;;
    'volume ls'*) echo a-project_pgdata ;;
    *'-o /dev/null'*) cat > "$here/loaded" ;;
esac
"""
#: What only a restore that goes ahead may ask of Docker.
CHANGES = re.compile(r"\b(rm --stop|volume rm|up -d|down|psql)\b")


class Appliance:
    def __init__(self, root: Path) -> None:
        self.root, self.bin, self.backups = root / "modelbox-ai", root / "bin", root / "backups"
        for folder in (self.root / "scripts", self.root / "config", self.bin):
            folder.mkdir(parents=True)
        for name in ("backup.sh", "restore.sh"):
            text = (ROOT / "scripts" / name).read_bytes().replace(b"\r\n", b"\n")
            (self.root / "scripts" / name).write_bytes(text)
        self.write(self.root / ".env", f"JWT_SECRET=x\nENCRYPTION_KEY={KEY}\n")
        self.write(self.root / "config" / "model_router.yaml", "providers: {}\n")
        self.write(self.bin / "docker", DOCKER)
        (self.bin / "docker").chmod(0o755)
        for name, answer in (("dump", DUMP), ("dump-status", "0"), ("known", REVISION)):
            self.write(self.bin / name, answer)

    @staticmethod
    def write(path: Path, text: str) -> None:
        path.write_text(text, encoding="utf-8", newline="\n")

    def run(self, script: str, *args: str) -> subprocess.CompletedProcess[str]:
        env = {k: v for k, v in os.environ.items() if k != "COMPOSE_FILE"}
        env["PATH"] = f"{self.bin}{os.pathsep}{env['PATH']}"
        return subprocess.run([*_interpreter("sh"), (self.root / "scripts" / script).as_posix(), *args],
                              env=env, capture_output=True, text=True, check=False, timeout=60)

    def backup(self) -> Path:
        done = self.run("backup.sh", self.backups.as_posix())
        assert done.returncode == 0, f"setup: {done.stderr}"
        [folder] = self.backups.iterdir()
        (self.bin / "calls").unlink()
        return folder

    def restore(self, folder: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return self.run("restore.sh", folder.as_posix(), *args)

    def calls(self) -> list[str]:
        calls = self.bin / "calls"
        return calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []


@pytest.fixture()
def appliance(tmp_path: Path) -> Appliance:
    return Appliance(tmp_path)


def _sign_again(folder: Path) -> None:
    names = ("database.sql", "env", "model_router.yaml")
    Appliance.write(folder / "SHA256SUMS", "".join(
        f"{hashlib.sha256((folder / n).read_bytes()).hexdigest()}  {n}\n" for n in names))


# --- Backing up ---------------------------------------------------------------


def test_a_backup_holds_the_database_the_keys_and_the_router_file(appliance: Appliance) -> None:
    folder = appliance.backup()
    assert re.fullmatch(r"modelbox-\d{8}T\d{6}Z", folder.name)
    assert sorted(p.name for p in folder.iterdir()) == ["SHA256SUMS", "database.sql", "env", "model_router.yaml"]
    assert (folder / "database.sql").read_text(encoding="utf-8") == DUMP
    assert (folder / "env").read_bytes() == (appliance.root / ".env").read_bytes()
    if os.name != "nt":
        assert folder.stat().st_mode & 0o077 == 0, "only the user who ran it can read it"
        assert all(p.stat().st_mode & 0o077 == 0 for p in folder.iterdir())


@pytest.mark.parametrize(("dump", "status", "why"), [
    ("", "1", "the database could not be read"),
    (DUMP, "1", "the database could not be read"),
    ("", "0", "the copy of the database is not complete"),
    (DUMP[:60], "0", "the copy of the database is not complete"),
])
def test_a_backup_that_does_not_finish_leaves_nothing(appliance: Appliance, dump: str, status: str, why: str) -> None:
    appliance.write(appliance.bin / "dump", dump)
    appliance.write(appliance.bin / "dump-status", status)
    done = appliance.run("backup.sh", appliance.backups.as_posix())
    assert done.returncode == 1 and why in done.stderr
    assert list(appliance.backups.iterdir()) == []


# --- Restoring ----------------------------------------------------------------


def test_checking_a_backup_changes_nothing(appliance: Appliance) -> None:
    done = appliance.restore(appliance.backup())
    assert done.returncode == 0, done.stderr
    assert f"The backup is complete. Database version: {REVISION}." in done.stdout
    assert "Nothing was changed" in done.stdout
    assert appliance.calls() and not [c for c in appliance.calls() if CHANGES.search(c)]


def test_a_restore_replaces_the_database_of_this_appliance(appliance: Appliance) -> None:
    """In order, and the volume removed is the one Compose labels as its own.
    It is also what shows that the refusals below look for the right calls."""
    done = appliance.restore(appliance.backup(), "--replace-database")
    assert done.returncode == 0, done.stderr
    changes = [c for c in appliance.calls() if CHANGES.search(c)]
    steps = [next((i for i, c in enumerate(changes) if step in c), -1)
             for step in ("rm --stop", "volume rm -- a-project_pgdata", "up -d --wait postgres-db", "-o /dev/null")]
    assert -1 not in steps and steps == sorted(steps), changes
    assert changes[-1].endswith("up -d")
    assert (appliance.bin / "loaded").read_text(encoding="utf-8") == DUMP


def _cut_off(appliance: Appliance, folder: Path) -> None:
    appliance.write(folder / "database.sql", DUMP[:120])


def _cut_off_before_it_was_signed(appliance: Appliance, folder: Path) -> None:
    _cut_off(appliance, folder)
    _sign_again(folder)


def _another_key(appliance: Appliance, folder: Path) -> None:
    appliance.write(appliance.root / ".env", f"JWT_SECRET=x\nENCRYPTION_KEY={'a1' * 32}\n")


def _no_env(appliance: Appliance, folder: Path) -> None:
    (appliance.root / ".env").unlink()


def _a_later_release(appliance: Appliance, folder: Path) -> None:
    appliance.write(appliance.bin / "known", "0036_an_earlier_one")


def _a_file_short(appliance: Appliance, folder: Path) -> None:
    (folder / "env").unlink()


def _a_sum_short(appliance: Appliance, folder: Path) -> None:
    lines = (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines(keepends=True)
    appliance.write(folder / "SHA256SUMS", "".join(line for line in lines if "database.sql" not in line))


@pytest.mark.parametrize(("spoil", "why"), [
    (_cut_off, "a file is not the one that was backed up"),
    (_cut_off_before_it_was_signed, "the copy of the database is not complete"),
    (_another_key, "ENCRYPTION_KEY in .env is not the backup's"),
    (_no_env, ".env does not exist"),
    (_a_later_release, f"could not read database version {REVISION}"),
    (_a_file_short, "has no env"),
    (_a_sum_short, "does not name database.sql"),
])
def test_a_restore_is_refused_before_anything_is_removed(appliance: Appliance, spoil, why: str) -> None:
    folder = appliance.backup()
    spoil(appliance, folder)
    done = appliance.restore(folder, "--replace-database")
    assert done.returncode == 1 and why in done.stderr, done.stdout + done.stderr
    assert "Nothing was changed." in done.stderr
    assert not [c for c in appliance.calls() if CHANGES.search(c)]
    assert KEY not in done.stdout + done.stderr and "a1a1a1" not in done.stdout + done.stderr


def test_an_option_it_does_not_know_is_refused(appliance: Appliance) -> None:
    done = appliance.restore(appliance.backup(), "--replace")
    assert done.returncode == 1 and appliance.calls() == []
