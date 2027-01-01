"""`scripts/diagnostics.sh` writes a fixed list, and never the value of a setting.

A stand-in for `docker` answers as the appliance would, so what it says can hold
a planted secret wherever a real answer might. The same script runs against a
live appliance, from the guide's printed lines, in
`tests/blackbox/test_printed_guide.py`.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from tests.test_init_env import _interpreter

ROOT = Path(__file__).resolve().parents[2]
#: Made here, so that this file holds nothing that reads as a credential.
SECRET = hashlib.sha256(b"no secret").hexdigest()[:20]
SESSION = ".".join(base64.urlsafe_b64encode(part).decode().rstrip("=")
                   for part in (b'{"alg":"HS256"}', b'{"sub":"42"}', b"no signature"))
API_KEY = "mb_live_" + hashlib.sha256(b"no key").hexdigest()[:16]
UUID = "0b8f5c52-6d1e-4c1b-9a53-2f8f6a1f0c77"

DOCKER = r"""#!/bin/sh
here=$(dirname -- "$0")
case "$*" in
    *' run --rm'*) [ ! -e "$here/broken" ] || { echo half; exit 1; }
                   for last; do :; done; exec "$(cat "$here/python")" -c "$last" ;;
    *' logs '*) cat "$here/logs" ;;
    *version_num*) cat "$here/error" >&2; exit 1 ;;
    *pg_tables*) echo 'users: 3' ;;
    *) echo "answer" ;;
esac
"""


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("remove_secrets", ROOT / "scripts" / "remove_secrets.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


remove_secrets = _load()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    for name in ("diagnostics.sh", "remove_secrets.py"):
        _write(tmp_path / "app" / "scripts" / name, (ROOT / "scripts" / name).read_text(encoding="utf-8"))
    _write(tmp_path / "app" / ".env.example", "JWT_SECRET=\nOPENAI_API_KEY=\nUI_PORT=3000\n")
    _write(tmp_path / "app" / ".env", f"# a comment {SECRET}\nJWT_SECRET={SECRET}\nOPENAI_API_KEY=\nUI_PORT=13000\n"
                                      f"ADDED_LATER={SECRET}\n{SECRET}=x\nlower_{SECRET}=x\n{SECRET} and a line\n")
    _write(tmp_path / "bin" / "docker", DOCKER)
    (tmp_path / "bin" / "docker").chmod(0o755)
    _write(tmp_path / "bin" / "python", Path(sys.executable).as_posix())
    _write(tmp_path / "bin" / "error", f"cannot connect with {SECRET}\n")
    _write(tmp_path / "bin" / "logs", f"backend  | started with {SECRET}\nbackend  | reading ORDERS.CUSTOMER_ID\n")
    return tmp_path


def _run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "COMPOSE_FILE"}
    env["PATH"] = f"{root / 'bin'}{os.pathsep}{env['PATH']}"
    return subprocess.run([*_interpreter("sh"), (root / "app/scripts/diagnostics.sh").as_posix(), *args],
                          env=env, capture_output=True, text=True, check=False, timeout=60)


def _pieces_of(secret: str, text: str) -> list[str]:
    return [secret[i:i + 8] for i in range(len(secret) - 7) if secret[i:i + 8] in text]


def test_it_says_whether_a_setting_has_a_value_and_never_the_value(root: Path) -> None:
    report = root / "report.txt"
    done = _run(root, report.as_posix())
    assert done.returncode == 0, done.stderr
    text = report.read_text(encoding="utf-8")
    assert text.split("== Settings in .env ==\n")[1].splitlines() == [
        "JWT_SECRET: has a value", "OPENAI_API_KEY: empty", "UI_PORT: has a value",
        "ADDED_LATER: has a value (not listed in .env.example)", "lines that are not a setting: 3"]
    assert _pieces_of(SECRET, text + done.stdout + done.stderr) == []
    assert "migration: could not be read\n" in text, "an error is not copied, because it can quote a value"
    assert "users: 3" in text and "CUSTOMER_ID" not in text


def test_with_logs_adds_them_without_secrets(root: Path) -> None:
    report = root / "report.txt"
    done = _run(root, report.as_posix(), "--with-logs")
    assert done.returncode == 0, done.stderr
    text = report.read_text(encoding="utf-8")
    assert "backend  | started with <removed>\nbackend  | reading ORDERS.CUSTOMER_ID\n" in text
    assert _pieces_of(SECRET, text) == []


def test_no_file_is_left_when_secrets_cannot_be_removed(root: Path) -> None:
    (root / "bin" / "broken").touch()
    done = _run(root, (root / "report.txt").as_posix(), "--with-logs")
    assert done.returncode == 1 and "without --with-logs" in done.stderr
    assert list(root.glob("report*")) == []


def test_it_writes_over_nothing_and_refuses_what_it_does_not_know(root: Path) -> None:
    report = root / "report.txt"
    report.write_text("mine", encoding="utf-8")
    assert "already exists" in _run(root, report.as_posix()).stderr
    assert report.read_text(encoding="utf-8") == "mine"
    for args in ((), ((root / "new.txt").as_posix(), "--all"), ("a", "--with-logs", "b")):
        assert _run(root, *args).returncode == 1
    assert not (root / "new.txt").exists()


# --- Taking secrets out of the logs ----------------------------------------------

ENV = (f"JWT_SECRET={SECRET}\nSHORT=abcd\nUI_PORT=13000\nDATABASE_URL=postgresql://owner:dbpass123@localhost/x\n"
       f'JWT_PUBLIC_KEY="-----BEGIN-----\\nMFkwEwYHKoZI\\n"\nCERT="first-part-of-it\nsecond-part-of-it"\n'
       "export QUOTED='quoted-value'\n")


@pytest.mark.parametrize(("line", "shown"), [
    (f"key {SECRET} end", "key <removed> end"),
    (f"cut {SECRET[3:14]}... end", "cut <removed>... end"),
    ("short abcd end", "short <removed> end"),
    ("one line MFkwEwYHKoZI end", "one line <removed> end"),
    ("second-part-of-it and quoted-value", "<removed> and <removed>"),
    ("uses dbpass123", "uses <removed>"),
    ("port 13000", "port 13000"),
    ("postgresql://app:unknown@db:5432/x", "postgresql://<removed>@db:5432/x"),
    ("ada.l@example.com wrote", "<removed> wrote"),
    ("GET /api/v1/x?email=ada%40example.com HTTP/1.1", "GET /api/v1/x?<removed> HTTP/1.1"),
    (f"session {SESSION} end", "session <removed> end"),
    (f"key {API_KEY} end", "key <removed> end"),
    ("Authorization: Bearer abc.def", "Authorization: <removed>"),
    ('{"password": "hunter2"}', '{"password": <removed>'),
    ("token 7d8Hk2Lq9Pz4Wn6X end", "token <removed> end"),
    (f"model {UUID} at 2027-01-01T10:20:30Z", f"model {UUID} at 2027-01-01T10:20:30Z"),
    ("Running upgrade 0038_user_created_action", "Running upgrade 0038_user_created_action"),
    ("table CUSTOMER_ORDER_LINES.UNIT_PRICE", "table CUSTOMER_ORDER_LINES.UNIT_PRICE"),
])
def test_what_is_removed_from_a_line(line: str, shown: str) -> None:
    assert remove_secrets.without_secrets(line, ENV) == shown + "\n"


def test_negative_control_without_the_patterns_an_email_remains(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(remove_secrets, "_PATTERNS", ())
    assert "ada.l@example.com" in remove_secrets.without_secrets("ada.l@example.com wrote", ENV)
