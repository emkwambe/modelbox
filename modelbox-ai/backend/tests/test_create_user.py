"""`python -m app.cli create-user`: how a second person gets an account on the server.

The tests run the real command against the test database, with the password on
standard input, and sign in through the real `/auth/token`. An account, its
membership and its `USER_CREATED` event are committed together, or none is.

`test_password_reset.py` holds the same checks for the reset, and the helpers
that read every place a password could be left.
"""

from __future__ import annotations

import io
import json
import logging
import os
import uuid
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import cli
from app.models.metadata_store import User
from tests._real_auth import make_user, make_workspace, real_client
from tests.test_password_reset import (
    _database,
    _places,
    _sign_in,
    _Terminal,
    session,  # noqa: F401  the fixture
)

BACKEND = Path(__file__).resolve().parents[1]
OWNER, OWNERS = "owner@example.com", "Thistlewick-The-Owner"
EMAIL, PASSWORD = "second@bank.local", "Marrowgate-The-Second"
BY = "Dana of Operations"


@pytest_asyncio.fixture
async def owner(session: AsyncSession) -> User:  # noqa: F811
    return await cli.create_owner(session, OWNER, OWNERS, "Org")


async def _command(session: AsyncSession, monkeypatch: pytest.MonkeyPatch, *, password: str = PASSWORD,  # noqa: F811
                   email: str = EMAIL, role: str = "APPROVER", by: str = BY, options: tuple[str, ...] = ()) -> int:
    await session.commit()
    monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
    code = await cli.run(["create-user", "--email", email, "--role", role, "--created-by", by, *options],
                         session.info["maker"])
    session.expire_all()
    return code


async def _created(session: AsyncSession) -> list[dict[str, Any]]:  # noqa: F811
    """Every USER_CREATED event, by raw SQL in a session of its own."""
    async with session.info["maker"]() as fresh:
        rows = (await fresh.execute(text(
            "SELECT outcome, scope, workspace_id, actor_user_id, actor_email, resource_type, resource_id, detail, "
            "occurred_at FROM audit_event WHERE action = 'USER_CREATED'"))).mappings().all()
    return [{**r, "detail": r["detail"] if isinstance(r["detail"], dict) else json.loads(r["detail"])} for r in rows]


# --- What it makes ------------------------------------------------------------


@pytest.mark.parametrize("role", ["VIEWER", "MEMBER", "APPROVER", "ADMIN"])
async def test_the_account_signs_in_with_the_role_it_was_given(session, owner, monkeypatch, capsys, role) -> None:  # noqa: F811
    async with real_client(session) as client:
        assert (await _sign_in(client, PASSWORD, EMAIL)).status_code == 401, "precondition: no such account"
        assert await _command(session, monkeypatch, role=role) == 0
        signed_in = await _sign_in(client, PASSWORD, EMAIL)
        headers = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}
        [home] = (await client.get("/api/v1/workspaces", headers=headers)).json()
        members = await client.get(f"/api/v1/workspaces/{home['workspace_id']}/members", headers=headers)
    assert {m["email"]: m["role"] for m in members.json()} == {OWNER: "OWNER", EMAIL: role}
    assert capsys.readouterr().out == f"Created {EMAIL} as {role} in workspace 'Org'.\n"


async def test_it_is_one_audit_event_with_the_role_and_who_is_said_to_have_run_it(
    session, owner, monkeypatch  # noqa: F811
) -> None:
    assert await _command(session, monkeypatch) == 0
    [event] = await _created(session)
    async with session.info["maker"]() as fresh:
        [(user_id, workspace_id)] = (await fresh.execute(text(
            "SELECT m.user_id, m.workspace_id FROM workspace_members m JOIN users u ON u.user_id = m.user_id "
            "WHERE u.email = :e"), {"e": EMAIL})).all()
    assert (event["outcome"], event["scope"], event["resource_type"]) == ("SUCCESS", "workspace", "user")
    assert uuid.UUID(event["resource_id"]) == uuid.UUID(str(user_id))
    assert (event["workspace_id"], bool(event["occurred_at"])) == (workspace_id, True)
    # Nobody was signed in, and the name is what was typed: the event says both.
    assert (event["actor_user_id"], event["actor_email"]) == (None, None)
    assert event["detail"] == {
        "account": EMAIL, "role": "APPROVER", "workspace": "Org", "via": "create-user",
        "credential": "server_command", "created_by": BY, "created_by_checked": False}


async def test_the_workspaces_owner_reads_it(session, owner, monkeypatch) -> None:  # noqa: F811
    assert await _command(session, monkeypatch) == 0
    [event] = await _created(session)
    async with real_client(session) as client:
        headers = {"Authorization": f"Bearer {(await _sign_in(client, OWNERS, OWNER)).json()['access_token']}"}
        page = await client.get("/api/v1/audit/events", headers=headers, params={
            "workspace_id": str(uuid.UUID(str(event["workspace_id"]))), "action": "USER_CREATED"})
    [read] = page.json()["events"]
    assert read["detail"]["created_by"] == BY


def test_no_route_makes_the_event_so_no_api_key_can() -> None:
    """The command is the only writer: an API key reaches routes, never this."""
    writers = [p.relative_to(BACKEND).as_posix() for p in BACKEND.glob("app/**/*.py")
               if "USER_CREATED" in p.read_text(encoding="utf-8")]
    assert sorted(writers) == ["app/cli.py", "app/models/metadata_store.py"]
    callers = [p.name for p in BACKEND.glob("app/api/**/*.py") if "app.cli" in p.read_text(encoding="utf-8").replace(
        "python -m app.cli", "")]
    assert callers == []


# --- Which workspace ----------------------------------------------------------


async def test_with_two_workspaces_it_asks_which_and_takes_a_name_or_an_id(
    session, owner, monkeypatch, capsys  # noqa: F811
) -> None:
    other = await make_workspace(session, "Other", {owner: "OWNER"})
    await session.commit()
    other_id, owner_id = str(other.workspace_id), owner.user_id
    before = await _database(session)
    assert await _command(session, monkeypatch) == 1
    said = capsys.readouterr().err
    assert "Name one workspace with --workspace" in said and "Org" in said and f"Other  ({other_id})" in said
    assert await _command(session, monkeypatch, options=("--workspace", "Elsewhere")) == 1
    assert "No workspace is called 'Elsewhere'" in capsys.readouterr().err
    assert await _database(session) == before

    assert await _command(session, monkeypatch, options=("--workspace", "Other")) == 0
    assert await _command(session, monkeypatch, email="third@bank.local", options=("--workspace", other_id)) == 0
    assert [e["detail"]["workspace"] for e in await _created(session)] == ["Other", "Other"]

    again = await session.get(User, owner_id)
    await make_workspace(session, "Other", {again: "OWNER"})
    assert await _command(session, monkeypatch, email="fourth@bank.local", options=("--workspace", "Other")) == 1
    assert "use its id" in capsys.readouterr().err


# --- What it refuses ----------------------------------------------------------


@pytest.mark.parametrize(("given", "why"), [
    ({"role": "OWNER"}, "does not make an OWNER"),
    ({"role": "approver"}, "'approver' is not a role"),
    ({"by": "  "}, "--created-by must name who"),
    ({"by": "x" * 121}, "--created-by must name who"),
    ({"by": "Dana\nforged line"}, "--created-by must name who"),
    ({"email": "not-an-address"}, "is not an email address"),
    ({"email": "two words@bank.local"}, "is not an email address"),
    ({"email": "OWNER@example.com"}, "already has an account"),
    ({"password": "x" * 11}, "12 to 64 characters"),
    ({"password": "é" * 37}, "72 is the most"),
])
async def test_what_it_refuses_changes_nothing(session, owner, monkeypatch, capsys, given, why) -> None:  # noqa: F811
    before = await _database(session)
    assert await _command(session, monkeypatch, **given) == 1
    said = capsys.readouterr()
    assert why in said.err and "Nothing was changed" in said.err and said.out == ""
    assert await _database(session) == before
    # Control: the same comparison sees an account that is made.
    assert await _command(session, monkeypatch) == 0
    assert await _database(session) != before


async def test_before_the_first_owner_it_is_refused(session, monkeypatch, capsys) -> None:  # noqa: F811
    await make_user(session, "someone@example.com")
    assert await _command(session, monkeypatch) == 1
    assert "no owner yet" in capsys.readouterr().err


async def test_an_account_that_cannot_be_recorded_is_not_made(session, owner, monkeypatch, capfd) -> None:  # noqa: F811
    async with session.info["maker"]() as fresh:
        await fresh.execute(text("DROP TABLE audit_event"))
        await fresh.commit()
    assert await _command(session, monkeypatch) == 1
    async with session.info["maker"]() as fresh:
        emails = (await fresh.execute(text("SELECT email FROM users"))).scalars().all()
    assert emails == [OWNER]
    said = capfd.readouterr()
    assert "create-user failed" in said.err
    assert "$2b$" not in said.out + said.err and PASSWORD not in said.out + said.err


async def test_self_registration_is_as_it_was(session, owner, monkeypatch) -> None:  # noqa: F811
    async def ask(email: str) -> int:
        async with real_client(session) as client:
            return (await client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})).status_code

    before = await ask("a@example.com")  # makes a workspace of its own, so the command is told which
    assert await _command(session, monkeypatch, options=("--workspace", "Org")) == 0
    assert await ask("b@example.com") == before


# --- The password -------------------------------------------------------------


def test_the_password_is_never_an_argument() -> None:
    known = ["create-user", "--email", EMAIL, "--role", "VIEWER", "--created-by", BY]
    cli._parser().parse_args(known)  # precondition: the command exists
    with pytest.raises(SystemExit):
        cli._parser().parse_args([*known, "--password", "typed-by-mistake"])


@pytest.mark.parametrize(("second", "code"), [
    pytest.param(PASSWORD, 0, id="the-same-twice"), pytest.param("something-else-entirely", 1, id="a-mismatch")])
async def test_a_person_is_asked_twice(session, owner, monkeypatch, capsys, second, code) -> None:  # noqa: F811
    answers = iter([PASSWORD, second])
    monkeypatch.setattr("sys.stdin", _Terminal())
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: next(answers))
    assert await cli.run(["create-user", "--email", EMAIL, "--role", "VIEWER", "--created-by", BY],
                         session.info["maker"]) == code
    assert next(answers, None) is None, "the password was not asked for twice"
    assert len(await _created(session)) == 1 - code


async def test_nobody_is_asked_for_a_password_when_the_rest_is_refused(session, owner, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr("sys.stdin", _Terminal())
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: pytest.fail("asked for a password"))
    assert await cli.run(["create-user", "--email", OWNER, "--role", "VIEWER", "--created-by", BY],
                         session.info["maker"]) == 1


async def test_the_password_is_in_no_log_output_or_table(session, owner, monkeypatch, caplog, capfd) -> None:  # noqa: F811
    caplog.set_level(logging.DEBUG)
    assert await _command(session, monkeypatch) == 0
    assert await _command(session, monkeypatch) == 1  # and refused, the second time
    places = await _places(session, caplog, capfd)
    assert "Created " in places["stdout"] and "USER_CREATED" in places["table audit_event"], "precondition"
    assert [name for name, held in places.items() if PASSWORD in held] == []


async def test_negative_control_a_password_left_in_each_place_is_found(
    session, owner, monkeypatch, caplog, capfd  # noqa: F811
) -> None:
    caplog.set_level(logging.DEBUG)
    logging.getLogger("app.cli").warning("left in the log: %s", PASSWORD)
    os.write(1, PASSWORD.encode())
    os.write(2, PASSWORD.encode())
    assert await _command(session, monkeypatch, by=PASSWORD) == 0
    places = await _places(session, caplog, capfd)
    assert [name for name, held in places.items() if PASSWORD in held] == [
        "stdout", "stderr", "log", "table audit_event"]
