"""Every declared audit action is emitted, with its scope, and appliance events have one reader.

* **Every action in `AUDIT_ACTIONS` is emitted by a code path.** Each has a
  trigger below that exercises the real path, over HTTP with real credentials
  where there is a route. The trigger map must cover exactly the declared set,
  so declaring an action with no path fails here.
* **Every event carries a workspace, or none with scope `appliance`.**
* **Appliance-scope events are read by the appliance owner** (the
  `is_appliance_owner` flag `create-owner` sets), through `/audit/appliance-events`
  and `/audit/appliance-export`. A workspace OWNER is not the appliance owner:
  every personal workspace makes its creator an OWNER.

Negative controls: a vocabulary with an extra, never-emitted action fails the
coverage check; with `holds_appliance_ownership` patched to accept anyone, a
plain workspace OWNER reads appliance events.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import cli
from app.api.v1 import dependencies
from app.api.v1.dependencies import get_llm_gateway
from app.api.v1.endpoints import scim
from app.core.config import Settings
from app.models.metadata_store import (
    AUDIT_ACTIONS,
    AuditEvent,
    DataModel,
    WorkspaceMember,
)
from app.schemas.data_model import ColumnSchema, EntitySchema, SynthesizedModel
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)

PASSWORD = "a-long-enough-password"
SCIM_TOKEN = "s" * 40
APPLIANCE_ACTIONS = {
    "AUTH_LOGIN",
    "AUTH_LOGIN_FAILED",
    "USER_PROVISIONED",
    "USER_DEPROVISIONED",
    "APPLIANCE_OWNER_DESIGNATED",
    "PASSWORD_RESET",
    "USER_DEACTIVATED",
    "USER_REACTIVATED",
}


class _Gateway:
    async def structured_completion(self, *args: Any, **kwargs: Any) -> SynthesizedModel:
        return SynthesizedModel(
            paradigm="3NF",
            entities=[
                EntitySchema(
                    entity_name="customers",
                    # Explicit: the field's default is an enum member that is
                    # never validated into its value (flagged separately).
                    entity_type="TABLE",
                    description="People who buy.",
                    columns=[ColumnSchema(name="customer_id", data_type="INT", is_primary_key=True)],
                )
            ],
        )


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


@pytest_asyncio.fixture
async def world(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    owner = await cli.create_owner(session, "owner@example.com", PASSWORD, "Org")
    admin = await make_user(session, "admin@example.com")
    workspace = await make_workspace(session, "W", {admin: "ADMIN"})
    spare = DataModel(workspace_id=workspace.workspace_id, title="to delete", target_dialect="postgres")
    session.add(spare)
    await session.commit()
    monkeypatch.setattr(
        scim, "get_settings", lambda: Settings(_env_file=None, scim_token=SCIM_TOKEN)  # type: ignore[call-arg]
    )
    return {"owner": owner, "admin": admin, "ws": workspace, "spare": spare, "session": session}


def _client(session: AsyncSession) -> AsyncClient:
    return real_client(session, {get_llm_gateway: lambda: _Gateway()})


Trigger = Callable[[AsyncClient, dict[str, Any]], Awaitable[None]]


async def _ok(response: Any, *codes: int) -> Any:
    assert response.status_code in codes, f"{response.request.url}: {response.status_code} {response.text[:300]}"
    return response


async def _login(c: AsyncClient, w: dict[str, Any]) -> None:
    await _ok(await c.post("/api/v1/auth/token", data={"username": "owner@example.com", "password": PASSWORD}), 200)


async def _login_failed(c: AsyncClient, w: dict[str, Any]) -> None:
    await _ok(await c.post("/api/v1/auth/token", data={"username": "owner@example.com", "password": "wrong"}), 401)


async def _password_reset(c: AsyncClient, w: dict[str, Any]) -> None:
    """For an account of its own: a reset ends the sessions the other triggers use."""
    locked_out = await make_user(w["session"], "locked-out@example.com")
    await w["session"].commit()
    async with w["session"].info["maker"]() as fresh:
        await cli.reset_password(fresh, locked_out.email, PASSWORD)


async def _user_created(c: AsyncClient, w: dict[str, Any]) -> None:
    await w["session"].commit()
    async with w["session"].info["maker"]() as fresh:
        await cli.create_user(fresh, "made-on-the-server@example.com", PASSWORD, role="VIEWER", created_by="Dana",
                              workspace=str(w["ws"].workspace_id))


async def _user_deactivated(c: AsyncClient, w: dict[str, Any]) -> None:
    leaver = await make_user(w["session"], "deactivated@example.com")
    await w["session"].commit()
    async with w["session"].info["maker"]() as fresh:
        await cli.deactivate_user(fresh, leaver.email, "Dana")


async def _user_reactivated(c: AsyncClient, w: dict[str, Any]) -> None:
    returning = await make_user(w["session"], "reactivated@example.com")
    returning.is_active = False
    await w["session"].commit()
    async with w["session"].info["maker"]() as fresh:
        await cli.reactivate_user(fresh, returning.email, "Dana")


async def _key_created(c: AsyncClient, w: dict[str, Any]) -> None:
    r = await _ok(
        await c.post(
            "/api/v1/auth/api-keys",
            json={"name": "ci", "workspace_id": str(w["ws"].workspace_id)},
            headers=bearer(w["admin"]),
        ),
        201,
    )
    w["key_id"] = r.json()["api_key_id"]


async def _key_revoked(c: AsyncClient, w: dict[str, Any]) -> None:
    if "key_id" not in w:
        await _key_created(c, w)
    await _ok(await c.delete(f"/api/v1/auth/api-keys/{w['key_id']}", headers=bearer(w["admin"])), 204)


async def _member_added(c: AsyncClient, w: dict[str, Any]) -> None:
    """Through the members API (Sprint 8 Step 6): an ADMIN adds an existing user."""
    if "joiner" not in w:
        w["joiner"] = await make_user(w["session"], "joiner@example.com")
        await w["session"].commit()
    await _ok(await c.post(f"/api/v1/workspaces/{w['ws'].workspace_id}/members",
                           json={"email": "joiner@example.com", "role": "MEMBER"}, headers=bearer(w["admin"])), 201)


async def _member_role_changed(c: AsyncClient, w: dict[str, Any]) -> None:
    if "joiner" not in w:
        await _member_added(c, w)
    await _ok(await c.patch(f"/api/v1/workspaces/{w['ws'].workspace_id}/members/{w['joiner'].user_id}",
                            json={"role": "VIEWER"}, headers=bearer(w["admin"])), 200)


async def _member_removed(c: AsyncClient, w: dict[str, Any]) -> None:
    if "joiner" not in w:
        await _member_added(c, w)
    await _ok(await c.delete(f"/api/v1/workspaces/{w['ws'].workspace_id}/members/{w['joiner'].user_id}",
                             headers=bearer(w["admin"])), 204)


async def _model_created(c: AsyncClient, w: dict[str, Any]) -> None:
    r = await _ok(
        await c.post(
            "/api/v1/model/synthesize",
            json={
                "source_type": "natural_language",
                "content": "customers",
                "workspace_id": str(w["ws"].workspace_id),
            },
            headers=bearer(w["admin"]),
        ),
        201,
    )
    w["model_id"] = r.json()["model_id"]


async def _model_updated(c: AsyncClient, w: dict[str, Any]) -> None:
    if "model_id" not in w:
        await _model_created(c, w)
    await _ok(
        await c.patch(f"/api/v1/model/{w['model_id']}", json={"title": "Renamed"}, headers=bearer(w["admin"])),
        200,
    )


async def _model_deleted(c: AsyncClient, w: dict[str, Any]) -> None:
    await _ok(await c.delete(f"/api/v1/model/{w['spare'].model_id}", headers=bearer(w["admin"])), 204)


async def _model_approved(c: AsyncClient, w: dict[str, Any]) -> None:
    if "model_id" not in w:
        await _model_created(c, w)
    await _ok(await c.post(f"/api/v1/model/{w['model_id']}/approve", headers=bearer(w["admin"])), 204)


async def _artifact_generated(c: AsyncClient, w: dict[str, Any]) -> None:
    if "model_id" not in w:
        await _model_created(c, w)
    await _ok(
        await c.get(f"/api/v1/model/{w['model_id']}/export", params={"format": "ddl"}, headers=bearer(w["admin"])),
        200,
    )


async def _user_provisioned(c: AsyncClient, w: dict[str, Any]) -> None:
    r = await _ok(
        await c.post(
            "/api/v1/scim/v2/Users",
            json={"userName": "scim@example.com"},
            headers={"Authorization": f"Bearer {SCIM_TOKEN}"},
        ),
        201,
    )
    w["scim_id"] = r.json()["id"]


async def _user_deprovisioned(c: AsyncClient, w: dict[str, Any]) -> None:
    if "scim_id" not in w:
        await _user_provisioned(c, w)
    await _ok(
        await c.delete(f"/api/v1/scim/v2/Users/{w['scim_id']}", headers={"Authorization": f"Bearer {SCIM_TOKEN}"}),
        204,
    )


async def _appliance_owner_designated(c: AsyncClient, w: dict[str, Any]) -> None:
    """The real command, on an install in the upgraded state: owners, no flag."""
    session: AsyncSession = w["session"]
    owner = await session.get(type(w["owner"]), w["owner"].user_id)
    owner.is_appliance_owner = False
    await session.commit()
    code = await cli.run(
        ["designate-appliance-owner", "--email", "owner@example.com"], session.info["maker"]
    )
    assert code == 0, "designate-appliance-owner refused"


async def _field_status_changed(c: AsyncClient, w: dict[str, Any]) -> None:
    """A person supplies a business name (its first status, not a change),
    then clears it: the field's status goes with its value."""
    if "model_id" not in w:
        await _model_created(c, w)
    graph = (await _ok(await c.get(f"/api/v1/model/{w['model_id']}", headers=bearer(w["admin"])), 200)).json()
    for business_name in ("Customer email", None):
        graph["entities"][0]["columns"][0]["business_name"] = business_name
        await _ok(await c.put(f"/api/v1/model/{w['model_id']}/graph",
                              json={"entities": graph["entities"], "relationships": graph["relationships"]},
                              headers=bearer(w["admin"])), 200)


async def _mapping_created(c: AsyncClient, w: dict[str, Any]) -> str:
    """A mapping from the model to itself: the smallest document there is."""
    if "model_id" not in w:
        await _model_created(c, w)
    created = await _ok(await c.post(f"/api/v1/model/{w['model_id']}/mappings", headers=bearer(w["admin"]),
                                     json={"source_model_id": w["model_id"], "title": "M"}), 201)
    return created.json()["document"]["document_id"]


async def _mapping_deleted(c: AsyncClient, w: dict[str, Any]) -> None:
    document = await _mapping_created(c, w)
    await _ok(await c.delete(f"/api/v1/mappings/{document}", headers=bearer(w["admin"])), 204)


async def _mapping_decided(c: AsyncClient, w: dict[str, Any]) -> None:
    """A person declares a target column explicitly unmapped."""
    document = await _mapping_created(c, w)
    await _ok(await c.post(f"/api/v1/mappings/{document}/entries", headers=bearer(w["admin"]),
                           json={"target": {"entity": "customers", "column": "customer_id"},
                                 "kind": "not_yet_mapped"}), 201)


async def _suggestion_decided(c: AsyncClient, w: dict[str, Any]) -> None:
    """An import with an e-mail column; the rules suggest it; a person rejects."""
    ddl = b"CREATE TABLE contacts (contact_id integer PRIMARY KEY, email varchar(100));\n"
    imported = await _ok(await c.post(
        "/api/v1/import/ddl", params={"workspace_id": str(w["ws"].workspace_id)},
        files={"file": ("contacts.sql", ddl, "application/sql")}, data={"dialect": "postgres"},
        headers=bearer(w["admin"])), 201)
    model = imported.json()["model_id"]
    run = await _ok(await c.post(f"/api/v1/model/{model}/suggestions", headers=bearer(w["admin"])), 200)
    email = next(s for s in run.json()["suggestions"] if s["column"] == "email")
    await _ok(await c.post(f"/api/v1/model/{model}/suggestions/{email['suggestion_id']}/reject",
                           headers=bearer(w["admin"])), 200)


# --- The decision ledger -------------------------------------------------------
# Over HTTP, as the admin, with the owner (made a VIEWER of the workspace) as
# the person a decision is recorded for, who then attests or rejects it.


async def _decision(c: AsyncClient, w: dict[str, Any], **body: Any) -> str:
    r = await _ok(await c.post(f"/api/v1/workspaces/{w['ws'].workspace_id}/decisions",
                               json={"question": "What is a customer?", **body}, headers=bearer(w["admin"])), 201)
    return str(r.json()["decision_id"])


async def _with_proposal(c: AsyncClient, w: dict[str, Any]) -> tuple[str, str]:
    decision = await _decision(c, w)
    r = await _ok(await c.post(f"/api/v1/decisions/{decision}/proposals", json={"hypothesis": "one row per person"},
                               headers=bearer(w["admin"])), 200)
    return decision, str(r.json()["events"][-1]["event_id"])


async def _recorded_for_owner(c: AsyncClient, w: dict[str, Any]) -> str:
    """Decided by the owner in a workshop, recorded by the admin."""
    if "owner_viewer" not in w:
        w["session"].add(WorkspaceMember(workspace_id=w["ws"].workspace_id, user_id=w["owner"].user_id,
                                         role="VIEWER"))
        await w["session"].commit()
        w["owner_viewer"] = True
    decision, proposal = await _with_proposal(c, w)
    await _ok(await c.post(f"/api/v1/decisions/{decision}/decide", headers=bearer(w["admin"]), json={
        "accepts": proposal, "actor": {"user_id": str(w["owner"].user_id)}, "channel": "workshop"}), 200)
    return decision


async def _decision_opened(c: AsyncClient, w: dict[str, Any]) -> None:
    await _decision(c, w)


async def _decision_proposed(c: AsyncClient, w: dict[str, Any]) -> None:
    await _with_proposal(c, w)


async def _decision_commented(c: AsyncClient, w: dict[str, Any]) -> None:
    await _ok(await c.post(f"/api/v1/decisions/{await _decision(c, w)}/comments", json={"text": "Finance disagrees"},
                           headers=bearer(w["admin"])), 200)


async def _decision_recorded(c: AsyncClient, w: dict[str, Any]) -> None:
    await _recorded_for_owner(c, w)


async def _decision_attested(c: AsyncClient, w: dict[str, Any]) -> None:
    await _ok(await c.post(f"/api/v1/decisions/{await _recorded_for_owner(c, w)}/attest",
                           headers=bearer(w["owner"])), 200)


async def _decision_attestation_rejected(c: AsyncClient, w: dict[str, Any]) -> None:
    await _ok(await c.post(f"/api/v1/decisions/{await _recorded_for_owner(c, w)}/reject",
                           headers=bearer(w["owner"])), 200)


async def _decision_changed(c: AsyncClient, w: dict[str, Any]) -> None:
    await _ok(await c.put(f"/api/v1/decisions/{await _decision(c, w)}/assignee",
                          json={"assignee_user_id": str(w["admin"].user_id)}, headers=bearer(w["admin"])), 200)


async def _decision_superseded(c: AsyncClient, w: dict[str, Any]) -> None:
    await _ok(await c.post(f"/api/v1/decisions/{await _decision(c, w)}/supersede",
                           json={"question": "What is a household?"}, headers=bearer(w["admin"])), 201)


async def _decision_signed_off(c: AsyncClient, w: dict[str, Any]) -> None:
    """Decided by the admin, signed off by an approver who did not shape it.

    In a workspace of its own: in ``ws`` the admin is the only approver, which
    is what lets the single-operator trigger below be granted.
    """
    if "second" not in w:
        w["approver"] = await make_user(w["session"], "approver@example.com")
        w["second"] = await make_workspace(w["session"], "Second", {w["admin"]: "ADMIN", w["approver"]: "APPROVER"})
        await w["session"].commit()
    admin = bearer(w["admin"])
    opened = await _ok(await c.post(f"/api/v1/workspaces/{w['second'].workspace_id}/decisions",
                                    json={"question": "What is an order?"}, headers=admin), 201)
    decision = opened.json()["decision_id"]
    proposed = await _ok(await c.post(f"/api/v1/decisions/{decision}/proposals",
                                      json={"hypothesis": "one row per order"}, headers=admin), 200)
    await _ok(await c.post(f"/api/v1/decisions/{decision}/decide", headers=admin,
                           json={"accepts": proposed.json()["events"][-1]["event_id"]}), 200)
    await _ok(await c.post(f"/api/v1/decisions/{decision}/sign-off", headers=bearer(w["approver"])), 200)


async def _separation_exception_recorded(c: AsyncClient, w: dict[str, Any]) -> None:
    """The admin recorded it and is the workspace's only approver, so they may
    sign it off only by asking for the exception."""
    await _ok(await c.post(f"/api/v1/decisions/{await _recorded_for_owner(c, w)}/sign-off",
                           json={"single_operator_exception": True}, headers=bearer(w["admin"])), 200)


async def _records_exported(c: AsyncClient, w: dict[str, Any]) -> None:
    await _ok(await c.get(f"/api/v1/decisions/{await _decision(c, w)}/export", headers=bearer(w["admin"])), 200)


async def _prompt_refused(c: AsyncClient, w: dict[str, Any]) -> None:
    await _ok(await c.post("/api/v1/model/synthesize", headers=bearer(w["admin"]), json={
        "content": "INSERT INTO t VALUES (1);", "workspace_id": str(w["ws"].workspace_id)}), 422)


async def _classification_changed(c: AsyncClient, w: dict[str, Any]) -> None:
    await _ok(await c.post(f"/api/v1/workspaces/{w['ws'].workspace_id}/classification/levels",
                           json={"name": "Secret"}, headers=bearer(w["admin"])), 201)


TRIGGERS: dict[str, Trigger] = {
    "AUTH_LOGIN": _login,
    "AUTH_LOGIN_FAILED": _login_failed,
    "API_KEY_CREATED": _key_created,
    "API_KEY_REVOKED": _key_revoked,
    "MEMBER_ADDED": _member_added,
    "MODEL_CREATED": _model_created,
    "MODEL_UPDATED": _model_updated,
    "MODEL_DELETED": _model_deleted,
    "MODEL_APPROVED": _model_approved,
    "ARTIFACT_GENERATED": _artifact_generated,
    "USER_PROVISIONED": _user_provisioned,
    "USER_DEPROVISIONED": _user_deprovisioned,
    "APPLIANCE_OWNER_DESIGNATED": _appliance_owner_designated,
    "FIELD_STATUS_CHANGED": _field_status_changed,
    "CLASSIFICATION_CHANGED": _classification_changed,
    "MEMBER_ROLE_CHANGED": _member_role_changed,
    "MEMBER_REMOVED": _member_removed,
    "MAPPING_DOCUMENT_CREATED": _mapping_created,  # type: ignore[dict-item]
    "MAPPING_DOCUMENT_DELETED": _mapping_deleted,
    "MAPPING_DECIDED": _mapping_decided,
    "SUGGESTION_DECIDED": _suggestion_decided,
    "DECISION_OPENED": _decision_opened,
    "DECISION_PROPOSED": _decision_proposed,
    "DECISION_COMMENTED": _decision_commented,
    "DECISION_RECORDED": _decision_recorded,
    "DECISION_ATTESTED": _decision_attested,
    "DECISION_ATTESTATION_REJECTED": _decision_attestation_rejected,
    "DECISION_SIGNED_OFF": _decision_signed_off,
    "DECISION_CHANGED": _decision_changed,
    "DECISION_SUPERSEDED": _decision_superseded,
    "SEPARATION_EXCEPTION_RECORDED": _separation_exception_recorded,
    "RECORDS_EXPORTED": _records_exported,
    "PROMPT_REFUSED": _prompt_refused,
    "PASSWORD_RESET": _password_reset,
    "USER_CREATED": _user_created,
    "USER_DEACTIVATED": _user_deactivated,
    "USER_REACTIVATED": _user_reactivated,
}


async def _recorded(session: AsyncSession) -> list[AuditEvent]:
    session.expire_all()
    return list((await session.execute(select(AuditEvent))).scalars().all())


def _check_every_action_emitted(declared: tuple[str, ...], recorded: set[str]) -> None:
    """The check, shared by the test and its negative control."""
    assert set(TRIGGERS) == set(declared), (
        f"no trigger for {sorted(set(declared) - set(TRIGGERS))}; "
        f"trigger for undeclared {sorted(set(TRIGGERS) - set(declared))}"
    )
    missing = sorted(set(declared) - recorded)
    assert not missing, f"declared but never emitted: {missing}"


async def test_every_declared_action_is_emitted_by_its_path(session, world) -> None:
    async with _client(session) as client:
        for action in AUDIT_ACTIONS:
            await TRIGGERS[action](client, world)
    events = await _recorded(session)
    _check_every_action_emitted(AUDIT_ACTIONS, {e.action for e in events})


async def test_every_event_carries_a_workspace_or_says_appliance(session, world) -> None:
    async with _client(session) as client:
        for action in AUDIT_ACTIONS:
            await TRIGGERS[action](client, world)
    events = await _recorded(session)
    assert events, "precondition: the triggers recorded something"
    for event in events:
        assert (event.scope == "workspace") == (event.workspace_id is not None), event.action
        if event.action in APPLIANCE_ACTIONS:
            assert event.scope == "appliance", event.action


def test_the_removed_actions_are_gone() -> None:
    """AUTH_LOGOUT stays out; the two member actions came back with emitters
    (Sprint 8 Step 6) and are driven above."""
    assert "AUTH_LOGOUT" not in AUDIT_ACTIONS
    assert {"MEMBER_ROLE_CHANGED", "MEMBER_REMOVED"} <= set(TRIGGERS)


# --- The appliance owner reads appliance events -----------------------------


async def _plain_owner(session: AsyncSession) -> Any:
    """A user who is OWNER of a workspace but not the appliance owner."""
    user = await make_user(session, "plain-owner@example.com")
    await make_workspace(session, "Theirs", {user: "OWNER"})
    await session.commit()
    return user


async def test_the_appliance_owner_reads_logins_and_failed_logins(session, world) -> None:
    async with _client(session) as client:
        await _login(client, world)
        await _login_failed(client, world)
        page = await client.get("/api/v1/audit/appliance-events", headers=bearer(world["owner"]))
        export = await client.get("/api/v1/audit/appliance-export", headers=bearer(world["owner"]))
    assert page.status_code == 200, page.text
    assert {"AUTH_LOGIN", "AUTH_LOGIN_FAILED"} <= {e["action"] for e in page.json()["events"]}
    assert all(e["scope"] == "appliance" for e in page.json()["events"])
    lines = [json.loads(line) for line in export.text.splitlines() if line]
    assert {"AUTH_LOGIN", "AUTH_LOGIN_FAILED"} <= {line["action"] for line in lines}


async def _check_plain_owner_refused(session: AsyncSession) -> None:
    """The check, shared by the test and its negative control."""
    user = await _plain_owner(session)
    async with _client(session) as client:
        response = await client.get("/api/v1/audit/appliance-events", headers=bearer(user))
    assert response.status_code == 403, f"a plain workspace OWNER read appliance events: {response.status_code}"


async def test_a_plain_workspace_owner_is_refused(session, world) -> None:
    await _check_plain_owner_refused(session)


async def test_the_appliance_owner_cannot_read_through_an_api_key(session, world) -> None:
    async with _client(session) as client:
        owner_ws = (
            await session.execute(select(dependencies.WorkspaceMember.workspace_id).where(
                dependencies.WorkspaceMember.user_id == world["owner"].user_id
            ))
        ).scalar_one()
        minted = await client.post(
            "/api/v1/auth/api-keys",
            json={"name": "k", "workspace_id": str(owner_ws), "role_cap": "OWNER"},
            headers=bearer(world["owner"]),
        )
        response = await client.get(
            "/api/v1/audit/appliance-events", headers={"X-API-Key": minted.json()["api_key"]}
        )
    assert response.status_code == 403


# --- Negative controls ------------------------------------------------------


def test_negative_control_an_unemitted_action_fails_the_check() -> None:
    with pytest.raises(AssertionError, match="GHOST_ACTION"):
        _check_every_action_emitted((*AUDIT_ACTIONS, "GHOST_ACTION"), set(AUDIT_ACTIONS))


async def test_negative_control_without_the_flag_check_a_plain_owner_reads(
    session, world, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dependencies, "holds_appliance_ownership", lambda user: True)
    with pytest.raises(AssertionError, match="plain workspace OWNER read"):
        await _check_plain_owner_refused(session)
