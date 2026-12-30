"""`python -m app.cli reset-password`: how a forgotten password is replaced.

It runs in the backend container, so whoever controls the host can run it, and
nothing else can: no route sets the password of an account that exists. The
tests run the real command against the test database, with the password on
standard input, and sign in through the real `/auth/token`.

What a reset does: the new password works and the old one does not, every
session open for the account ends, its API keys are left alone, and one
`PASSWORD_RESET` event is committed with the change or neither is.

Every check that could pass by seeing nothing has a negative control that takes
away what it looks for, or puts in what it must find.
"""

from __future__ import annotations

import ast
import datetime
import io
import json
import logging
import os
import re
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from fastapi import FastAPI
from jose import jwt
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import cli
from app.api.v1 import dependencies
from app.api.v1.endpoints import scim
from app.core.config import Settings, get_settings
from app.models.metadata_store import Base, User
from tests._real_auth import make_user, make_workspace, real_client, sqlite_session
from tests.test_route_policy import _served

BACKEND = Path(__file__).resolve().parents[1]
EMAIL = "owner@example.com"
OLD = "Plinthwaite-Before-Reset"
NEW = "Zorblatquince-After-Reset"
SCIM_TOKEN = "s" * 40


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> AsyncIterator[AsyncSession]:
    # The tests' own SQLite driver, which the appliance does not have, logs
    # every statement's values at DEBUG.
    caplog.set_level(logging.INFO, logger="aiosqlite")
    async for s in sqlite_session(monkeypatch):
        yield s


@pytest_asyncio.fixture
async def owner(session: AsyncSession) -> User:
    return await cli.create_owner(session, EMAIL, OLD, "Org")


async def _command(session: AsyncSession, monkeypatch: pytest.MonkeyPatch, password: str = NEW,
                   email: str = EMAIL, *options: str) -> int:
    """The real command, with the password piped to it. Returns its exit code."""
    await session.commit()
    monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
    code = await cli.run(["reset-password", "--email", email, *options], session.info["maker"])
    # The requests below share this session. What it had read is out of date now.
    session.expire_all()
    return code


async def _sign_in(client: Any, password: str, email: str = EMAIL) -> Any:
    return await client.post("/api/v1/auth/token", data={"username": email, "password": password})


async def _me(client: Any, token: str) -> int:
    return (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})).status_code


async def _database(session: AsyncSession) -> dict[str, list[str]]:
    """Every row of every table, read in a session of its own."""
    async with session.info["maker"]() as fresh:
        return {t.name: sorted(repr(tuple(row)) for row in (await fresh.execute(t.select())).all())
                for t in Base.metadata.sorted_tables}


async def _hashes(session: AsyncSession) -> dict[str, str | None]:
    async with session.info["maker"]() as fresh:
        return {str(e): h for e, h in (await fresh.execute(text("SELECT email, hashed_password FROM users"))).all()}


async def _events(session: AsyncSession) -> list[Any]:
    async with session.info["maker"]() as fresh:
        found = await fresh.execute(text(
            "SELECT action, outcome, scope, actor_user_id, actor_email, resource_type, resource_id, detail, "
            "occurred_at FROM audit_event WHERE action = 'PASSWORD_RESET'"))
        return list(found.mappings().all())


# --- The password -----------------------------------------------------------------


async def _check_the_new_password_replaces_the_old(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    async with real_client(session) as client:
        assert (await _sign_in(client, OLD)).status_code == 200, "precondition: the old password signs in"
        assert (await _sign_in(client, NEW)).status_code == 401, "precondition: the new one does not"
        assert await _command(session, monkeypatch) == 0
        old, new = (await _sign_in(client, OLD)).status_code, (await _sign_in(client, NEW)).status_code
    assert (old, new) == (401, 200), f"after the reset the old password got {old} and the new one {new}"


async def test_the_old_password_fails_and_the_new_one_signs_in(session, owner, monkeypatch) -> None:
    await _check_the_new_password_replaces_the_old(session, monkeypatch)


async def test_negative_control_a_reset_that_keeps_the_old_password_fails_the_check(
    session, owner, monkeypatch
) -> None:
    real = cli.hash_password
    monkeypatch.setattr(cli, "hash_password", lambda _password: real(OLD))
    with pytest.raises(AssertionError, match="the old password got 200 and the new one 401"):
        await _check_the_new_password_replaces_the_old(session, monkeypatch)


@pytest.mark.parametrize(("length", "character", "accepted"), [
    (11, "x", False), (12, "x", True), (64, "x", True), (65, "x", False),
    # 2 bytes each: bcrypt reads 72 bytes, so 36 fit and 37 do not.
    (36, "é", True), (37, "é", False)])
async def test_every_way_of_setting_a_password_has_one_rule(
    session, monkeypatch, length, character, accepted
) -> None:
    """At each edge of the length, sign-up, create-owner and reset-password give one answer."""
    password = character * length
    monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
    created = await cli.run(["create-owner", "--email", EMAIL, "--password-stdin"], session.info["maker"])
    if created != 0:  # before sign-up, which makes an owner of its own
        await cli.create_owner(session, EMAIL, OLD, "Org")
    async with real_client(session) as client:
        signed_up = await client.post(
            "/api/v1/auth/register", json={"email": "newcomer@example.com", "password": password})
    assert signed_up.status_code in (201, 422), "precondition: sign-up is open and judged the password"
    reset = await _command(session, monkeypatch, password)
    answers = {"create-owner": created == 0, "sign-up": signed_up.status_code == 201, "reset-password": reset == 0}
    assert answers == dict.fromkeys(answers, accepted), f"{length} characters: {answers}"


@pytest.mark.parametrize(("character", "longest"), [("x", 64), ("é", 36), ("漢", 24), ("🔑", 18)])
async def test_every_character_of_the_longest_password_counts(
    session, owner, monkeypatch, character, longest
) -> None:
    for length in range(129, 11, -1):
        if await _command(session, monkeypatch, character * length) == 0:
            break
    async with real_client(session) as client:
        whole = (await _sign_in(client, character * length)).status_code
        changed = (await _sign_in(client, character * (length - 1) + "!")).status_code
    assert (whole, changed) == (200, 401), f"{length} accepted; with its last character changed: {changed}"
    assert length == longest


@pytest.mark.parametrize(("password", "why"), [
    pytest.param("x" * 65, "The password must be 12 to 64 characters.", id="65-characters"),
    pytest.param("é" * 37, "The password is too long: it takes 74 bytes, and 72 is the most.", id="74-bytes")])
async def test_a_password_that_is_too_long_is_told_why(session, owner, monkeypatch, capsys, password, why) -> None:
    assert await _command(session, monkeypatch, password) == 1
    assert why in capsys.readouterr().err
    async with real_client(session) as client:
        answer = await client.post("/api/v1/auth/register", json={"email": "n@example.com", "password": password})
    [error] = answer.json()["detail"]
    assert (error["loc"], error["msg"].startswith(why)) == (["body", "password"], True), error["msg"]


async def test_a_shorter_password_set_before_the_rule_still_signs_in(session) -> None:
    session.add(User(email="earlier@example.com", hashed_password=cli.hash_password("sixsix")))
    await session.commit()
    async with real_client(session) as client:
        assert (await _sign_in(client, "sixsix", "earlier@example.com")).status_code == 200
        assert (await _sign_in(client, "sixsiy", "earlier@example.com")).status_code == 401


def test_the_password_is_never_an_argument() -> None:
    cli._parser().parse_args(["reset-password", "--email", EMAIL])  # precondition: the command exists
    with pytest.raises(SystemExit):
        # Not NEW: the parser repeats an argument that it does not know.
        cli._parser().parse_args(["reset-password", "--email", EMAIL, "--password", "typed-by-mistake"])


class _Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


# Named, because an id is printed and the first value is the password.
@pytest.mark.parametrize(("second", "code"), [
    pytest.param(NEW, 0, id="the-same-twice"), pytest.param("something-else-entirely", 1, id="a-mismatch")])
async def test_a_person_is_asked_twice_and_a_mismatch_changes_nothing(
    session, owner, monkeypatch, capsys, second, code
) -> None:
    before = await _hashes(session)
    answers = iter([NEW, second])
    monkeypatch.setattr("sys.stdin", _Terminal())
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: next(answers))
    assert await cli.run(["reset-password", "--email", EMAIL], session.info["maker"]) == code
    assert next(answers, None) is None, "the password was not asked for twice"
    assert (await _hashes(session) == before) is (code == 1)
    assert ("did not match" in capsys.readouterr().err) is (code == 1)


@pytest.mark.parametrize("errors", ["strict", "surrogateescape"])
async def test_input_that_is_not_utf8_is_refused_and_changes_nothing(
    session, owner, monkeypatch, capsys, errors
) -> None:
    before = await _database(session)
    piped = io.BytesIO(b"Zorblat\xffquince\n")
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(piped, encoding="utf-8", errors=errors))
    assert await cli.run(["reset-password", "--email", EMAIL], session.info["maker"]) == 1
    assert "UTF-8" in capsys.readouterr().err
    assert await _database(session) == before


# --- Open sessions and API keys ------------------------------------------------------


async def _check_open_sessions_end(session: AsyncSession, monkeypatch: pytest.MonkeyPatch, owner: User) -> None:
    other = await make_user(session, "other@example.com")
    await session.commit()
    # As v1.15.0 issued them: no session number.
    hour = datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1)
    earlier = jwt.encode({"sub": str(owner.user_id), "exp": hour}, get_settings().jwt_secret, algorithm="HS256")
    async with real_client(session) as client:
        open_ones = {"one": (await _sign_in(client, OLD)).json()["access_token"],
                     "issued by v1.15.0": earlier}
        others = (await _sign_in(client, "pw-for-tests", other.email)).json()["access_token"]
        assert {await _me(client, t) for t in (*open_ones.values(), others)} == {200}, "precondition: all are open"
        for password in (NEW, OLD, NEW):  # each reset ends the sessions of the one before it
            assert await _command(session, monkeypatch, password) == 0
            still = [name for name, t in open_ones.items() if await _me(client, t) != 401]
            assert still == [], f"sessions still open after the reset: {still}"
            fresh = (await _sign_in(client, password)).json()["access_token"]
            assert await _me(client, fresh) == 200, "a sign-in after the reset does not work"
            open_ones[f"after {password}"] = fresh
        assert await _me(client, others) == 200, "another account's session ended"


async def test_every_open_session_ends_at_a_reset(session, owner, monkeypatch) -> None:
    await _check_open_sessions_end(session, monkeypatch, owner)


async def test_negative_control_without_the_session_check_they_stay_open(session, owner, monkeypatch) -> None:
    monkeypatch.setattr(dependencies, "session_is_current", lambda claims, current: True)
    with pytest.raises(AssertionError, match="still open after the reset: \\['one', 'issued by v1.15.0'\\]"):
        await _check_open_sessions_end(session, monkeypatch, owner)


async def _check_every_key_of_the_account_is_revoked(session, owner, monkeypatch, capsys, *options: str) -> None:
    other = await make_user(session, "other@example.com")
    await make_workspace(session, "Theirs", {other: "OWNER"})
    await session.commit()
    keys: dict[str, str] = {}
    async with real_client(session) as client:
        for email, password, names in ((EMAIL, OLD, ("first", "second")), (other.email, "pw-for-tests", ("theirs",))):
            signed_in = {"Authorization": f"Bearer {(await _sign_in(client, password, email)).json()['access_token']}"}
            workspace = (await client.get("/api/v1/workspaces", headers=signed_in)).json()[0]["workspace_id"]
            for name in names:
                made = await client.post("/api/v1/auth/api-keys", headers=signed_in,
                                         json={"name": name, "workspace_id": workspace})
                keys[name] = made.json()["api_key"]

        async def answers() -> dict[str, int]:
            return {name: (await client.get("/api/v1/auth/me", headers={"X-API-Key": key})).status_code
                    for name, key in keys.items()}

        assert await answers() == dict.fromkeys(keys, 200), "precondition: every key works"
        assert await _command(session, monkeypatch, NEW, EMAIL, *options) == 0
        after = await answers()
    assert after == {"first": 401, "second": 401, "theirs": 200}, f"after the reset: {after}"
    assert "API keys of this account revoked: 2." in capsys.readouterr().out
    [event] = await _events(session)
    detail = event["detail"] if isinstance(event["detail"], dict) else json.loads(event["detail"])
    assert (detail["api_keys_revoked"], detail["api_keys_still_valid"]) == (2, 0)


async def test_a_reset_can_revoke_every_api_key_of_the_account(session, owner, monkeypatch, capsys) -> None:
    await _check_every_key_of_the_account_is_revoked(session, owner, monkeypatch, capsys, "--revoke-api-keys")


async def test_negative_control_without_the_option_the_keys_are_not_revoked(
    session, owner, monkeypatch, capsys
) -> None:
    with pytest.raises(AssertionError, match="after the reset: {'first': 200, 'second': 200, 'theirs': 200}"):
        await _check_every_key_of_the_account_is_revoked(session, owner, monkeypatch, capsys)


async def test_a_refused_reset_revokes_nothing(session, owner, monkeypatch) -> None:
    before = await _database(session)
    assert await _command(session, monkeypatch, "short", EMAIL, "--revoke-api-keys") == 1
    assert await _database(session) == before


async def test_api_keys_survive_a_reset_and_are_counted(session, owner, monkeypatch, capsys) -> None:
    """The decision in docs/AVAILABILITY.md: a key is a credential of its own, and
    a reset leaves it unless asked. The command says how many are left."""
    async with real_client(session) as client:
        signed_in = {"Authorization": f"Bearer {(await _sign_in(client, OLD)).json()['access_token']}"}
        workspace = (await client.get("/api/v1/workspaces", headers=signed_in)).json()[0]["workspace_id"]
        expired = "2020-01-01T00:00:00Z"
        kept, revoked, _ = [
            (await client.post("/api/v1/auth/api-keys", headers=signed_in,
                               json={"name": name, "workspace_id": workspace, "expires_at": expires})).json()
            for name, expires in (("kept", None), ("revoked", None), ("expired", expired))]
        await client.delete(f"/api/v1/auth/api-keys/{revoked['api_key_id']}", headers=signed_in)
        assert await _command(session, monkeypatch) == 0
        works = await client.get("/api/v1/auth/me", headers={"X-API-Key": kept["api_key"]})
        # Control: a key that is gone is refused, so the 200 above says the kept one is not.
        gone = await client.get("/api/v1/auth/me", headers={"X-API-Key": revoked["api_key"]})
    assert (works.status_code, gone.status_code) == (200, 401)
    assert "API keys of this account that still work: 1." in capsys.readouterr().out


# --- What it refuses -----------------------------------------------------------------


async def test_an_unknown_email_changes_nothing(session, owner, monkeypatch, capsys) -> None:
    before = await _database(session)
    assert any(before.values()), "precondition: the rows of the database were read"
    assert await _command(session, monkeypatch, email="nobody@example.com") == 1
    out = capsys.readouterr()
    assert out.err.strip() == "reset-password refused: No account for nobody@example.com. Nothing was changed."
    assert out.out == ""
    assert await _database(session) == before
    # Control: the same comparison sees a reset that happens.
    assert await _command(session, monkeypatch) == 0
    assert await _database(session) != before


@pytest.mark.parametrize(("values", "why"), [
    ({"hashed_password": None}, "has no password here"), ({"is_active": False}, "is deactivated")])
async def test_an_account_a_password_would_not_open_is_refused(
    session, owner, monkeypatch, capsys, values, why
) -> None:
    """An identity provider's account gets no second way in, and a deactivated
    one is not told it can sign in."""
    await session.execute(update(User).values(**values))
    await session.commit()
    before = await _database(session)
    assert await _command(session, monkeypatch) == 1
    assert why in capsys.readouterr().err
    assert await _database(session) == before


# --- The audit event ------------------------------------------------------------------


async def test_a_reset_is_one_audit_event_with_the_account_and_the_time(session, owner, monkeypatch) -> None:
    assert await _events(session) == [], "precondition: none yet"
    before, account = datetime.datetime.now(datetime.UTC), str(owner.user_id)
    assert await _command(session, monkeypatch) == 0
    [event] = await _events(session)
    assert (event["outcome"], event["scope"], event["resource_type"]) == ("SUCCESS", "appliance", "user")
    assert event["resource_id"] == account
    # The host's operator ran it, and ModelBox does not know who that is.
    assert (event["actor_user_id"], event["actor_email"]) == (None, None)
    detail = str(event["detail"])
    assert EMAIL in detail and "reset-password" in detail
    at = event["occurred_at"]
    at = at if isinstance(at, datetime.datetime) else datetime.datetime.fromisoformat(at)
    at = at if at.tzinfo else at.replace(tzinfo=datetime.UTC)
    assert abs((at - before).total_seconds()) < 60


async def test_the_appliance_owner_reads_it(session, owner, monkeypatch) -> None:
    assert await _command(session, monkeypatch) == 0
    async with real_client(session) as client:
        headers = {"Authorization": f"Bearer {(await _sign_in(client, NEW)).json()['access_token']}"}
        page = await client.get("/api/v1/audit/appliance-events", headers=headers)
    assert "PASSWORD_RESET" in {e["action"] for e in page.json()["events"]}


async def test_a_reset_that_cannot_be_recorded_does_not_happen(session, owner, monkeypatch, capfd) -> None:
    before = await _hashes(session)
    async with session.info["maker"]() as fresh:
        await fresh.execute(text("DROP TABLE audit_event"))
        await fresh.commit()
    assert await _command(session, monkeypatch) == 1
    assert await _hashes(session) == before
    said = capfd.readouterr()
    assert "reset-password failed" in said.err
    # A database error can quote the values of the statement that failed.
    assert "$2b$" not in said.out + said.err and NEW not in said.out + said.err


# --- The password appears nowhere -------------------------------------------------------


async def _places(session: AsyncSession, caplog: pytest.LogCaptureFixture,
                  capfd: pytest.CaptureFixture[str]) -> dict[str, str]:
    """Everywhere the command could have left something, by name."""
    said = capfd.readouterr()
    return {"stdout": said.out, "stderr": said.err, "log": caplog.text,
            **{f"table {name}": "\n".join(rows) for name, rows in (await _database(session)).items()}}


async def test_the_password_is_in_no_log_output_or_table(session, owner, monkeypatch, caplog, capfd) -> None:
    caplog.set_level(logging.DEBUG)
    assert await _command(session, monkeypatch) == 0
    assert await _command(session, monkeypatch, email="nobody@example.com") == 1
    places = await _places(session, caplog, capfd)
    assert "Password reset" in places["stdout"] and "PASSWORD_RESET" in places["table audit_event"], "precondition"
    assert [name for name, held in places.items() if NEW in held or OLD in held] == []
    # Its hash is in the account's row and nowhere else a person reads.
    stored = (await _hashes(session))[EMAIL]
    assert stored
    holders = [name for name, held in places.items() if stored in held and name != "log"]
    assert holders == ["table users"]


async def test_negative_control_a_password_left_in_each_place_is_found(
    session, owner, monkeypatch, caplog, capfd
) -> None:
    caplog.set_level(logging.DEBUG)
    logging.getLogger("app.cli").warning("left in the log: %s", NEW)
    os.write(1, NEW.encode())
    os.write(2, NEW.encode())
    await cli.audit_log.record(action="AUTH_LOGIN", detail={"left": NEW})
    places = await _places(session, caplog, capfd)
    assert [name for name, held in places.items() if NEW in held] == ["stdout", "stderr", "log", "table audit_event"]


def _test_run(*args: str) -> str:
    """Both streams of a run of pytest that hides nothing it captured."""
    run = subprocess.run(
        [sys.executable, "-m", "pytest", *args, "-rA", "-s", "--log-level=DEBUG", "-p", "no:cacheprovider"],
        cwd=BACKEND, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, check=False)
    said, code = run.stdout + run.stderr, run.returncode
    # Counted, not printed: this message must not carry what the caller looks for.
    assert code == 0, f"the inner run exited {code} with {len(said)} characters of output"
    return said


def test_the_password_is_in_no_output_of_the_test_run() -> None:
    said = _test_run(str(Path(__file__)), "-k", "not test_run and not negative_control")
    passed = re.search(r"(\d+) passed", said)
    assert passed and int(passed.group(1)) >= 15, "precondition: the tests above ran"
    assert (NEW in said, OLD in said) == (False, False)


def test_negative_control_a_test_run_that_prints_it_is_found(tmp_path: Path) -> None:
    leaky = tmp_path / "test_leaky.py"
    leaky.write_text("from tests.test_password_reset import NEW\n\n\ndef test_leaky():\n    print(NEW)\n",
                     encoding="utf-8")
    assert NEW in _test_run(str(leaky), "--rootdir", str(BACKEND), "--import-mode=importlib")


# --- No route can do it --------------------------------------------------------------------


def _is_about_people(path: str) -> bool:
    return "/auth/" in path or "/scim/" in path or "/members" in path


async def _check_no_route_changes_a_password(session: AsyncSession, monkeypatch: pytest.MonkeyPatch, owner: User,
                                             add: Any = None) -> list[tuple[str, str]]:
    """Ask every user and auth route, as everyone, to set a password; return the routes asked."""
    monkeypatch.setattr(
        scim, "get_settings", lambda: Settings(_env_file=None, scim_token=SCIM_TOKEN))  # type: ignore[call-arg]
    target = await make_user(session, "target@example.com")
    workspace = await make_workspace(session, "W", {owner: "OWNER"})
    await session.commit()
    before = await _hashes(session)

    async with real_client(session) as client:
        app = client._transport.app  # type: ignore[attr-defined]
        assert isinstance(app, FastAPI)
        if add is not None:
            add(app)
        token = (await _sign_in(client, OLD)).json()["access_token"]
        minted = await client.post(
            "/api/v1/auth/api-keys", headers={"Authorization": f"Bearer {token}"},
            json={"name": "k", "workspace_id": str(workspace.workspace_id), "role_cap": "OWNER"})
        ids = {"user_id": str(target.user_id), "workspace_id": str(workspace.workspace_id),
               "key_id": minted.json()["api_key_id"]}
        # Not NEW: this goes in URLs, which the test's HTTP client logs.
        asked = "Quibblethorp-Asked-Of-A-Route"
        fields = {"password": asked, "new_password": asked, "hashed_password": cli.hash_password(asked)}
        plain = {"email": target.email, "role": "VIEWER"}
        body = {**fields, **ids, **plain, "username": target.email, "name": "n",
                "Operations": [{"op": "replace", "path": name, "value": value} for name, value in fields.items()]
                + [{"op": "replace", "value": fields}]}
        callers = {"nobody": {}, "the owner": {"Authorization": f"Bearer {token}"},
                   "an API key": {"X-API-Key": minted.json()["api_key"]},
                   "SCIM": {"Authorization": f"Bearer {SCIM_TOKEN}"}}
        # What adds the member goes first, and what removes one goes last.
        order = ("POST", "GET", "PUT", "PATCH", "DELETE")
        routes = sorted((k for k in _served(app) if _is_about_people(k[1])), key=lambda k: (order.index(k[0]), k))
        answers: dict[tuple[str, str], set[int]] = {}
        for method, path in routes:
            for who, headers in callers.items():
                # SCIM names a person by `userName`; a new one each time, or it answers 409.
                named = {**body, "userName": f"{who}@example.com".replace(" ", "-")}
                if "/scim/" in path:
                    named["name"] = {"formatted": "N"}
                if path.endswith("/token"):
                    bodies = [{"data": {**fields, "username": "target@example.com"}}]
                elif "/members" in path:
                    # These refuse a field they do not know, so they are asked without them too.
                    known = plain if method == "POST" else {"role": "VIEWER"}
                    bodies = [{"json": {**known, **fields}}, {"json": known}]
                else:
                    bodies = [{"json": named}]
                for sent in bodies:
                    answer = await client.request(method, path.format(**ids), headers=headers, params=fields, **sent)
                    await session.commit()
                    answers.setdefault((method, path), set()).add(answer.status_code)
                    now = await _hashes(session)
                    changed = sorted(e for e, h in before.items() if now[e] != h)
                    assert changed == [], f"{method} {path}, asked by {who}, changed the password of {changed}"
    # Precondition: each route did its work for someone, so it was not only refused.
    # Signing in with a password nobody has, and signing up again, are refused at the end.
    refused = {k: codes for k, codes in answers.items() if min(codes) >= 400}
    assert refused == {("POST", "/api/v1/auth/token"): {401}, ("POST", "/api/v1/auth/register"): {409}}
    return routes


async def test_no_user_or_auth_route_can_set_a_password(session, owner, monkeypatch) -> None:
    routes = await _check_no_route_changes_a_password(session, monkeypatch, owner)
    assert len(routes) >= 15, f"precondition: the walk finds the routes, and found {len(routes)}"


async def test_negative_control_a_route_that_sets_one_is_found(session, owner, monkeypatch) -> None:
    def add(app: FastAPI) -> None:
        @app.post("/api/v1/auth/reset")
        async def reset(payload: dict[str, Any]) -> None:
            async with session.info["maker"]() as fresh:
                await fresh.execute(update(User).where(User.email == payload["email"])
                                    .values(hashed_password=payload["hashed_password"]))
                await fresh.commit()

    with pytest.raises(AssertionError, match=r"POST /api/v1/auth/reset, asked by nobody, changed the password of "
                                             r"\['target@example.com'\]"):
        await _check_no_route_changes_a_password(session, monkeypatch, owner, add)


def _sets_a_password(source: str) -> list[int]:
    """The lines that give a password to an account that exists, or call the reset.
    A new account, `User(hashed_password=...)`, is not one of them."""
    found = []
    for node in ast.walk(ast.parse(source)):
        targets = node.targets if isinstance(node, ast.Assign) else [getattr(node, "target", None)]
        if any(isinstance(t, ast.Attribute) and t.attr == "hashed_password" for t in targets):
            found.append(node.lineno)
        if isinstance(node, ast.Call):
            called = getattr(node.func, "attr", getattr(node.func, "id", None))
            if called == "reset_password" or (
                    called != "User" and any(k.arg == "hashed_password" for k in node.keywords)):
                found.append(node.lineno)
    return found


def test_only_the_command_sets_the_password_of_an_existing_account() -> None:
    """Over the whole application, which covers every route and not only those above."""
    sources = {p.relative_to(BACKEND).as_posix(): p.read_text(encoding="utf-8") for p in BACKEND.glob("app/**/*.py")}
    assert "app/api/v1/endpoints/auth.py" in sources, "precondition: the walk finds the routes"
    assert [name for name, source in sources.items() if _sets_a_password(source)] == ["app/cli.py"]


@pytest.mark.parametrize("line", [
    "user.hashed_password = x", "update(User).values(hashed_password=x)", "await cli.reset_password(s, e, p)"])
def test_negative_control_each_way_of_setting_one_is_found(line: str) -> None:
    assert _sets_a_password(f"async def route():\n    {line}\n") == [2]
