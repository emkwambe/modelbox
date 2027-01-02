"""`deactivate-user` and `reactivate-user`: closing an account when someone leaves.

The tests run the real commands against the test database, and use the account as
its owner would: a password at the real `/auth/token`, an open session, an API
key. Each must work before, so that a refusal afterwards means something.

The gateway and its ledger are real where a draft is asked for. Only the provider
is a fake, which records each call made to it.

What sign-up being closed means for a workspace is here too: nobody is given one
of their own, and an account in no workspace is told whom to ask. So is
`list-accounts-to-review`, which finds the accounts an earlier release left open.
"""

from __future__ import annotations

import datetime
import json
import uuid
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient
from jose import jwt
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import cli
from app.__version__ import __version__
from app.core.config import Settings, get_settings
from app.models.metadata_store import ApiKey, FederatedIdentity, User, Workspace
from app.services.llm_gateway import LLMGateway, get_llm_gateway
from tests._egress_doubles import StubProviderClient
from tests._real_auth import make_user, make_workspace, real_client
from tests.test_password_reset import session  # noqa: F401  the fixture
from tests.test_worker_jobs import _ROUTER, _synthesized

BACKEND = Path(__file__).resolve().parents[1]
OWNER, EMAIL = "owner@example.com", "leaver@example.com"
PASSWORD = "pw-for-tests"  # what make_user gives
BY = "Dana of Operations"
SCIM = "s" * 40
DRAFT = {"content": "A shop has customers."}


@pytest.fixture
def sign_up_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """As the appliance is installed."""
    monkeypatch.setattr(get_settings(), "environment", "production")
    monkeypatch.setattr(get_settings(), "allow_registration", False)


async def _people(session: AsyncSession, role: str = "ADMIN") -> tuple[str, str]:  # noqa: F811
    owner, leaver = await make_user(session, OWNER), await make_user(session, EMAIL)
    workspace = await make_workspace(session, "Org", {owner: "OWNER", leaver: role})
    await session.commit()
    return str(workspace.workspace_id), str(leaver.user_id)


async def _run(session: AsyncSession, done: str, email: str = EMAIL, by: str = BY) -> int:  # noqa: F811
    await session.commit()
    code = await cli.run([f"{done.removesuffix('d')}-user", "--email", email, f"--{done}-by", by],
                         session.info["maker"])
    session.expire_all()
    return code


async def _sign_in(client: AsyncClient, email: str = EMAIL) -> tuple[int, dict[str, str]]:
    r = await client.post("/api/v1/auth/token", data={"username": email, "password": PASSWORD})
    return r.status_code, {"Authorization": f"Bearer {r.json().get('access_token')}"}


async def _credentials(client: AsyncClient, workspace: str) -> dict[str, dict[str, str]]:
    status, held = await _sign_in(client)
    assert status == 200, "precondition: the account signs in"
    made = await client.post("/api/v1/auth/api-keys", headers=held,
                             json={"name": "theirs", "workspace_id": workspace, "role_cap": "MEMBER"})
    return {"session": held, "API key": {"X-API-Key": made.json()["api_key"]}}


async def _works(client: AsyncClient, held: dict[str, dict[str, str]]) -> dict[str, int]:
    """What each way in answers now; a password by signing in."""
    return {"password": (await _sign_in(client))[0],
            **{name: (await client.get("/api/v1/auth/me", headers=h)).status_code for name, h in held.items()}}


async def _events(session: AsyncSession, action: str) -> list[dict[str, Any]]:  # noqa: F811
    async with session.info["maker"]() as fresh:
        rows = (await fresh.execute(text(
            "SELECT scope, actor_email, resource_id, detail FROM audit_event WHERE action = :a"), {"a": action}
        )).mappings().all()
    # SQLite gives the detail as text. PostgreSQL gives it decoded, and None for an event without one.
    return [{**r, "detail": json.loads(r["detail"]) if isinstance(r["detail"], str) else r["detail"]} for r in rows]


# --- What it ends, and what it does not bring back ------------------------------


async def test_a_deactivated_account_has_no_way_in(session, capsys) -> None:  # noqa: F811
    workspace, leaver = await _people(session)
    async with real_client(session) as client:
        held = await _credentials(client, workspace)
        assert await _works(client, held) == {"password": 200, "session": 200, "API key": 200}, "precondition"
        assert await _run(session, "deactivated") == 0
        assert await _works(client, held) == {"password": 401, "session": 401, "API key": 401}
    assert capsys.readouterr().out.splitlines() == [
        f"Deactivated {EMAIL}. It cannot sign in, and every open session has ended.",
        "API keys of this account revoked: 1."]
    [event] = await _events(session, "USER_DEACTIVATED")
    assert (event["scope"], event["actor_email"], uuid.UUID(event["resource_id"])) == (
        "appliance", None, uuid.UUID(leaver))
    assert event["detail"] == {
        "account": EMAIL, "via": "deactivate-user", "credential": "server_command", "deactivated_by": BY,
        "deactivated_by_checked": False, "api_keys_revoked": 1}
    # A refused sign-in is recorded as one, and not as a sign-in.
    assert len(await _events(session, "AUTH_LOGIN_FAILED")) == 1


async def test_reactivating_brings_back_the_password_and_neither_session_nor_key(session, capsys) -> None:  # noqa: F811
    workspace, _ = await _people(session)
    async with real_client(session) as client:
        held = await _credentials(client, workspace)
        assert await _run(session, "deactivated") == 0
        assert await _run(session, "reactivated") == 0
        assert await _works(client, held) == {"password": 200, "session": 401, "API key": 401}
        _, again = await _sign_in(client)
        [home] = (await client.get("/api/v1/workspaces", headers=again)).json()
    assert (home["workspace_id"], home["role"]) == (workspace, "ADMIN")
    assert "Its API keys stay revoked." in capsys.readouterr().out
    [event] = await _events(session, "USER_REACTIVATED")
    assert event["detail"] == {"account": EMAIL, "via": "reactivate-user", "credential": "server_command",
                               "reactivated_by": BY, "reactivated_by_checked": False}


def _gateway(tmp_path: Path) -> tuple[LLMGateway, StubProviderClient]:
    config = tmp_path / "router.yaml"
    config.write_text(yaml.safe_dump(_ROUTER), encoding="utf-8")
    gateway = LLMGateway(Settings(model_router_config_path=str(config), allow_provider_calls=True))  # type: ignore[call-arg]
    provider = StubProviderClient([_synthesized() for _ in range(8)])
    gateway._client = provider
    return gateway, provider


async def test_a_deactivated_person_triggers_no_provider_call(session, tmp_path) -> None:  # noqa: F811
    workspace, _ = await _people(session)
    gateway, provider = _gateway(tmp_path)

    async def drafts(client: AsyncClient, held: dict[str, dict[str, str]]) -> dict[str, int]:
        return {name: (await client.post("/api/v1/model/synthesize", headers=h, json=DRAFT)).status_code
                for name, h in held.items()}

    async with real_client(session, {get_llm_gateway: lambda: gateway}) as client:
        held = await _credentials(client, workspace)
        assert await drafts(client, held) == {"session": 201, "API key": 201}
        assert len(provider.calls) == 2, "precondition: each draft calls the provider"
        assert await _run(session, "deactivated") == 0
        assert await drafts(client, held) == {"session": 401, "API key": 401}
    assert len(provider.calls) == 2


# --- What it refuses, and what it says -------------------------------------------


@pytest.mark.parametrize(("done", "given", "why"), [
    ("deactivated", {"email": "nobody@example.com"}, "No account for nobody@example.com"),
    ("deactivated", {"by": " "}, "--deactivated-by must name who is deactivating"),
    ("reactivated", {}, "is not deactivated"),
    ("reactivated", {"by": ""}, "--reactivated-by must name who is reactivating"),
])
async def test_what_it_refuses_changes_nothing(session, capsys, done, given, why) -> None:  # noqa: F811
    await _people(session)
    assert await _run(session, done, **given) == 1
    said = capsys.readouterr()
    assert why in said.err and "Nothing was changed" in said.err and said.out == ""
    assert await _events(session, f"USER_{done.upper()}") == []
    async with real_client(session) as client:
        assert (await _sign_in(client))[0] == 200


async def test_deactivating_twice_is_refused(session, capsys) -> None:  # noqa: F811
    await _people(session)
    assert await _run(session, "deactivated") == 0
    assert await _run(session, "deactivated") == 1
    assert "already deactivated" in capsys.readouterr().err
    assert len(await _events(session, "USER_DEACTIVATED")) == 1


@pytest.mark.parametrize("done", ["deactivated", "reactivated"])
async def test_a_change_that_cannot_be_recorded_is_not_made(session, capsys, done) -> None:  # noqa: F811
    await _people(session)
    if done == "reactivated":
        assert await _run(session, "deactivated") == 0
    async with session.info["maker"]() as fresh:
        before = (await fresh.execute(text("SELECT email, is_active, session_version FROM users ORDER BY 1"))).all()
        await fresh.execute(text("DROP TABLE audit_event"))
        await fresh.commit()
    assert await _run(session, done) == 1
    assert f"{done.removesuffix('d')}-user failed" in capsys.readouterr().err
    async with session.info["maker"]() as fresh:
        assert (await fresh.execute(
            text("SELECT email, is_active, session_version FROM users ORDER BY 1"))).all() == before


async def test_it_names_what_is_left_without_an_owner(session, capsys) -> None:  # noqa: F811
    """Not refused: an owner can leave as anyone can. It says what then needs doing."""
    owner = await make_user(session, OWNER)
    leaver = await make_user(session, EMAIL)
    leaver.is_appliance_owner = True
    await make_workspace(session, "Shared", {owner: "OWNER", leaver: "OWNER"})
    await make_workspace(session, "Alone", {leaver: "OWNER", owner: "ADMIN"})
    assert await _run(session, "deactivated") == 0
    said = capsys.readouterr().out
    assert "Workspaces left with no active owner: Alone.\n" in said
    assert "This was the appliance owner." in said
    # And what it says to do works: the flag of a closed account stops nobody.
    await session.commit()
    assert await cli.run(["designate-appliance-owner", "--email", OWNER], session.info["maker"]) == 0


def test_no_route_makes_either_event() -> None:
    writers = [p.relative_to(BACKEND).as_posix() for p in BACKEND.glob("app/**/*.py")
               if "USER_DEACTIVATED" in (source := p.read_text(encoding="utf-8")) or "USER_REACTIVATED" in source]
    assert sorted(writers) == ["app/cli.py", "app/models/metadata_store.py"]


# --- The same through SCIM ---------------------------------------------------------


async def _scim_active(client: AsyncClient, user_id: str, active: bool) -> None:
    done = await client.patch(f"/api/v1/scim/v2/Users/{user_id}", headers={"Authorization": f"Bearer {SCIM}"},
                              json={"Operations": [{"op": "replace", "path": "active", "value": active}]})
    assert done.json()["active"] is active


async def test_scim_ends_and_brings_back_the_same(session, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(get_settings(), "scim_token", SCIM)
    workspace, leaver = await _people(session)
    async with real_client(session) as client:
        held = await _credentials(client, workspace)
        assert await _works(client, held) == {"password": 200, "session": 200, "API key": 200}, "precondition"
        await _scim_active(client, leaver, False)
        assert await _works(client, held) == {"password": 401, "session": 401, "API key": 401}
        await _scim_active(client, leaver, True)
        assert await _works(client, held) == {"password": 200, "session": 401, "API key": 401}


# --- Someone who signs in through an identity provider -------------------------------


async def _idp_person(session: AsyncSession) -> User:  # noqa: F811
    person = User(email=EMAIL, hashed_password=None)
    session.add(person)
    await session.flush()
    session.add(FederatedIdentity(issuer="https://idp.example", subject="abc", user_id=person.user_id))
    await session.flush()
    return person


def _idp_token(minutes: int = 5) -> dict[str, str]:
    """A sign-in at the identity provider: each call is a new token."""
    settings = get_settings()
    claims: dict[str, Any] = {"iss": "https://idp.example", "sub": "abc", "email": EMAIL,
                              "exp": datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=minutes)}
    if settings.jwt_audience:
        claims["aud"] = settings.jwt_audience
    return {"Authorization": f"Bearer {jwt.encode(claims, settings.jwt_secret, algorithm='HS256')}"}


async def test_an_identity_providers_person_is_closed_out_by_the_command(session, tmp_path, capsys) -> None:  # noqa: F811
    """`reset-password` refuses them, for they have no password here. This does not."""
    person, owner = await _idp_person(session), await make_user(session, OWNER)
    workspace = await make_workspace(session, "Org", {owner: "OWNER", person: "ADMIN"})
    await session.commit()
    gateway, provider = _gateway(tmp_path)
    async with real_client(session, {get_llm_gateway: lambda: gateway}) as client:
        held = {"token": _idp_token()}
        made = await client.post("/api/v1/auth/api-keys", headers=held["token"], json={
            "name": "theirs", "workspace_id": str(workspace.workspace_id), "role_cap": "MEMBER"})
        held["API key"] = {"X-API-Key": made.json()["api_key"]}

        async def answers() -> dict[str, tuple[int, int]]:
            session.expire_all()
            return {name: ((await client.get("/api/v1/auth/me", headers=h)).status_code,
                           (await client.post("/api/v1/model/synthesize", headers=h, json=DRAFT)).status_code)
                    for name, h in held.items()}

        assert await answers() == {"token": (200, 201), "API key": (200, 201)}, "precondition"
        assert len(provider.calls) == 2, "precondition: each draft calls the provider"
        assert await _run(session, "deactivated") == 0
        assert "API keys of this account revoked: 1." in capsys.readouterr().out
        held["a new token"] = _idp_token(minutes=6)
        assert await answers() == dict.fromkeys(held, (401, 401))
    assert len(provider.calls) == 2


async def test_an_identity_providers_person_can_come_back(session, monkeypatch) -> None:  # noqa: F811
    """Their tokens carry no session version, so none may be added to the account."""
    monkeypatch.setattr(get_settings(), "scim_token", SCIM)
    await _idp_person(session)
    await session.commit()
    theirs = _idp_token()
    async with real_client(session) as client:
        async def answers() -> int:
            session.expire_all()
            return (await client.get("/api/v1/auth/me", headers=theirs)).status_code

        assert await answers() == 200, "precondition"
        assert await _run(session, "deactivated") == 0
        assert await answers() == 401
        assert await _run(session, "reactivated") == 0
        assert await answers() == 200
        person = (await session.execute(select(User).where(User.email == EMAIL))).scalar_one()
        await _scim_active(client, str(person.user_id), False)
        assert await answers() == 401
        await _scim_active(client, str(person.user_id), True)
        assert await answers() == 200


# --- No workspace of one's own where sign-up is closed -------------------------------


@pytest.mark.parametrize(("url", "body"), [
    ("/api/v1/model/synthesize", DRAFT),
    ("/api/v1/jobs/synthesize", DRAFT),
    ("/api/v1/auth/api-keys", {"name": "k"}),
    ("/api/v1/trainer/assignments", {"title": "T", "description": "D", "expected_invariants": {}}),
    ("/api/v1/connectors", {"name": "c", "db_type": "postgresql", "connection_uri": "postgresql://u:p@db/x"}),
])
@pytest.mark.parametrize("closed", [True, False])
async def test_a_person_in_no_workspace_is_told_whom_to_ask(
    session, monkeypatch, tmp_path, url, body, closed  # noqa: F811
) -> None:
    """The control: where sign-up is open, the same request makes them a workspace."""
    workspace, leaver = await _people(session)
    if closed:
        monkeypatch.setattr(get_settings(), "environment", "production")
        monkeypatch.setattr(get_settings(), "allow_registration", False)
    from app.api.v1.endpoints.jobs import get_job_enqueuer

    gateway, provider = _gateway(tmp_path)
    queued: list[str] = []
    async with real_client(session, {get_llm_gateway: lambda: gateway,
                                     get_job_enqueuer: lambda: queued.append}) as client:
        _, owner = await _sign_in(client, OWNER)
        key = (await _credentials(client, workspace))["API key"]
        removed = await client.delete(f"/api/v1/workspaces/{workspace}/members/{leaver}", headers=owner)
        assert removed.status_code == 204
        _, theirs = await _sign_in(client)
        # A key from before the removal is no way round it: it acts as the same person.
        by_key = await client.post(url, headers=key, json=body) if closed else None
        answer = await client.post(url, headers=theirs, json=body)
        mine = (await client.get("/api/v1/workspaces", headers=theirs)).json()
    if closed:
        assert answer.status_code == 403, answer.text
        assert answer.json()["detail"] == "You are not in any workspace. Ask an owner or admin of one to add you."
        assert by_key is not None and by_key.status_code == 403, by_key
        assert (mine, provider.calls, queued) == ([], [], [])
    else:
        assert [w["role"] for w in mine] == ["OWNER"], answer.text


async def test_a_workspace_that_is_there_is_used_as_before(session, sign_up_closed) -> None:  # noqa: F811
    workspace, _ = await _people(session, "MEMBER")
    async with real_client(session) as client:
        _, theirs = await _sign_in(client)
        made = await client.post("/api/v1/trainer/assignments", headers=theirs,
                                 json={"title": "T", "description": "D", "expected_invariants": {}})
    assert (made.status_code, made.json()["workspace_id"]) == (201, workspace)


# --- Accounts that an earlier release left open ---------------------------------------


async def _review(session: AsyncSession, capsys: pytest.CaptureFixture[str]) -> dict[str, dict[str, str]]:  # noqa: F811
    """What the command prints: each account, with its lines by name."""
    await session.commit()
    capsys.readouterr()
    assert await cli.run(["list-accounts-to-review"], session.info["maker"]) == 0
    first, *accounts = capsys.readouterr().out.rstrip("\n").split("\n\n")
    assert first == f"Active accounts in no shared workspace: {len(accounts)}."
    found = {}
    for block in accounts:
        email, *lines = block.split("\n")
        found[email] = dict(line.strip().split(": ", 1) for line in lines)
    return found


@pytest.mark.parametrize("own_workspace", [True, False])
async def test_an_account_removed_before_the_upgrade_is_found_and_closed(
    session, monkeypatch, capsys, own_workspace  # noqa: F811
) -> None:
    """Made, removed from its workspace and, as up to v1.15.1, given one of its own."""
    workspace, leaver = await _people(session)
    async with real_client(session) as client:
        held = await _credentials(client, workspace)
        assert await _review(session, capsys) == {}, "control: both are in one workspace"
        _, owner = await _sign_in(client, OWNER)
        assert (await client.delete(f"/api/v1/workspaces/{workspace}/members/{leaver}",
                                    headers=owner)).status_code == 204
        if own_workspace:  # the code that made one is the code that still does where sign-up is open
            made = await client.post("/api/v1/trainer/assignments", headers=held["session"],
                                     json={"title": "T", "description": "D", "expected_invariants": {}})
            assert made.status_code == 201, made.text
        found = await _review(session, capsys)
        today = f"{datetime.datetime.now(datetime.UTC):%Y-%m-%d}"
        # The owner is now alone in the first workspace, and is listed for it.
        assert set(found) == {EMAIL, OWNER}
        assert found[EMAIL]["Workspaces"] == (
            f"{EMAIL}'s Workspace (OWNER, other members: 0)" if own_workspace else "none")
        assert found[EMAIL]["Last sign-in"].startswith(today)
        assert found[EMAIL]["API keys that still work"].startswith("1")
        assert await _run(session, "deactivated") == 0
        assert await _works(client, held) == {"password": 401, "session": 401, "API key": 401}
        assert set(await _review(session, capsys)) == {OWNER}


async def test_someone_else_in_a_personal_workspace_does_not_hide_its_owner(session, capsys) -> None:  # noqa: F811
    owner, one, other = [await make_user(session, e) for e in (OWNER, EMAIL, "other@example.com")]
    await make_workspace(session, "Org", {owner: "OWNER", other: "MEMBER"})
    await make_workspace(session, f"{EMAIL}'s Workspace", {one: "OWNER", other: "VIEWER"})
    found = await _review(session, capsys)
    assert list(found) == [EMAIL]
    assert found[EMAIL]["Workspaces"] == f"{EMAIL}'s Workspace (OWNER, other members: 1)"
    assert found[EMAIL]["Last sign-in"] == "none recorded"


async def test_the_deactivated_accounts_are_listed_when_asked(session, capsys) -> None:  # noqa: F811
    await _people(session)
    assert await _run(session, "deactivated") == 0
    session.add(User(email="idp@example.com", hashed_password=None, is_active=False))
    await session.commit()
    capsys.readouterr()
    assert await cli.run(["list-accounts-to-review", "--deactivated"], session.info["maker"]) == 0
    assert capsys.readouterr().out == (f"Deactivated accounts: 2.\nidp@example.com: signs in through an identity provider\n"
                                       f"{EMAIL}: signs in with a password\n")


async def test_what_the_list_counts(session, capsys) -> None:  # noqa: F811
    """A closed colleague is no company, an expired key does not work, and a name cannot act on the terminal."""
    person, gone, owner = await _idp_person(session), await make_user(session, "gone@example.com"), \
        await make_user(session, OWNER)
    gone.is_active, owner.is_appliance_owner = False, True
    await make_workspace(session, "Team\x1b[2J", {person: "ADMIN", gone: "OWNER"})
    now = datetime.datetime.now(datetime.UTC)
    for number, ends in enumerate((now - datetime.timedelta(days=1), now + datetime.timedelta(days=1), None)):
        session.add(ApiKey(workspace_id=(await session.execute(select(Workspace.workspace_id))).scalar_one(),
                           user_id=person.user_id, name="k", key_prefix="p", key_hash=f"{number:064d}", expires_at=ends))
    before = (await session.execute(text("SELECT count(*) FROM audit_event"))).scalar_one()
    found = await _review(session, capsys)
    assert set(found) == {EMAIL, f"{OWNER} (the appliance's owner)"}
    assert found[EMAIL]["Workspaces"] == "Team?[2J (ADMIN, other members: 0)"
    assert found[EMAIL]["Last sign-in"] == "not recorded here: they sign in through an identity provider"
    assert found[EMAIL]["API keys that still work"] == "2"
    assert (await session.execute(text("SELECT count(*) FROM audit_event"))).scalar_one() == before


def test_the_release_notes_say_to_run_it() -> None:
    """The notes of the release that brings it. Until that release they do not exist,
    and the version is then the one before it."""
    notes = BACKEND.parent / "docs" / "RELEASE_NOTES_v1.15.2.md"
    if not notes.exists():
        assert __version__ == "1.15.1", "v1.15.2 has no release notes"
        return
    upgrading = notes.read_text(encoding="utf-8").split("## Upgrading", 1)[1].split("\n## ", 1)[0]
    assert "list-accounts-to-review" in upgrading and "deactivate-user" in upgrading
